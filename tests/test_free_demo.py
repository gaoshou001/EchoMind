"""API contract, visitor isolation and retry safety for the public Vue demo."""
import asyncio
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from free_demo.api import (create_app, SESSION_TTL, MAX_SESSIONS,
                           MAX_NEW_SESSIONS_PER_MINUTE, Visitor)
from spaces_demo.engine import Answer, DemoEngine, Settings
from spaces_demo.retrieval import builtin_chunks


class FreeDemoTests(unittest.TestCase):
    def setUp(self):
        self.engine = DemoEngine(builtin_chunks(Path(__file__).resolve().parent.parent / 'demo_knowledge'),
                                 Settings(''))
        self.engine.answer = AsyncMock(return_value=Answer('测试回答', [], {
            'agent': 'general', 'routing': '规则路由', 'tool_calls': [],
            'latency_ms': 1, 'status': 'success', 'model_calls': 1}))
        self.app = create_app(self.engine)
        self.client = TestClient(self.app)

    def visitor(self):
        response = self.client.post('/demo/session')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        return {'X-EchoMind-Session': response.json()['token']}

    def chat(self, headers, request_id='request-a', message='你好', conv=None):
        return self.client.post('/chat', headers=headers, json={
            'user_id': 'u1001', 'message': message, 'conv_id': conv, 'client_request_id': request_id})

    def test_public_metadata_and_search_without_model_key(self):
        self.assertEqual(self.client.get('/health').json()['mode'], 'free_demo')
        self.assertFalse(self.client.get('/health').json()['model_configured'])
        self.assertGreater(self.client.get('/knowledge/stats').json()['total_chunks'], 0)
        results = self.client.post('/search', params={'query': '退款', 'top_k': 5}).json()['results']
        self.assertTrue(results)
        self.assertGreater(self.client.get('/skills').json()['count'], 0)
        self.assertNotIn('root_dir', self.client.get('/skills').json())
        self.engine.answer.assert_not_called()

    def test_chat_and_trace_require_server_issued_session(self):
        self.assertEqual(self.chat({}).status_code, 401)
        self.assertEqual(self.chat({'X-EchoMind-Session': 'client-chosen'}).status_code, 401)
        self.assertEqual(self.client.get('/trace/tool/anything').status_code, 401)
        self.engine.answer.assert_not_called()

    def test_same_user_id_does_not_share_history_or_traces(self):
        first, second = self.visitor(), self.visitor()
        reply = self.chat(first, message='private-first-visitor').json()
        other = self.chat(second, conv=reply['conv_id']).json()
        self.assertNotEqual(other['conv_id'], reply['conv_id'])
        self.assertEqual(self.engine.answer.call_args.args[1], [])
        self.assertFalse(self.client.get('/trace/tool/' + reply['request_id'], headers=second).json()['found'])
        self.assertTrue(self.client.get('/trace/tool/' + reply['request_id'], headers=first).json()['found'])
        self.chat(first, request_id='request-next', message='接着说', conv=reply['conv_id'])
        self.assertEqual(self.engine.answer.call_args.args[1][0]['content'], 'private-first-visitor')

    def test_duplicate_retry_returns_receipt_without_second_model_call(self):
        visitor = self.visitor()
        first = self.chat(visitor)
        retry = self.chat(visitor)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json(), retry.json())
        self.engine.answer.assert_awaited_once()
        self.assertEqual(self.chat(visitor, message='different message').status_code, 409)

    def test_expiry_and_restart_begin_new_conversation(self):
        headers = self.visitor()
        old = self.chat(headers).json()['conv_id']
        for item in self.app.state.sessions.values():
            item.touched -= SESSION_TTL + 1
        self.assertEqual(self.chat(headers, request_id='next').status_code, 401)
        result = self.chat(self.visitor(), conv=old).json()
        self.assertTrue(result['conversation_reset'])
        self.assertNotEqual(result['conv_id'], old)
        self.assertEqual(self.engine.answer.call_args.args[1], [])

    def test_bounded_memory_and_private_monitoring(self):
        headers = self.visitor()
        for i in range(12):
            self.chat(headers, request_id=str(i), message='private-prompt')
        item = next(iter(self.app.state.sessions.values()))
        self.assertLessEqual(len(item.conversations), 4)
        self.assertLessEqual(len(item.receipts), 8)
        self.assertLessEqual(len(item.traces), 8)
        summary = self.client.get('/monitor')
        self.assertNotIn('private-prompt', summary.text)
        self.assertEqual(summary.json()['agent_stats']['general']['success'], 12)

    def test_session_capacity_does_not_evict_active_visitors(self):
        self.app.state.sessions.update({str(i): Visitor() for i in range(MAX_SESSIONS)})
        self.assertEqual(self.client.post('/demo/session').status_code, 429)

    def test_session_creation_is_rate_limited(self):
        for _ in range(MAX_NEW_SESSIONS_PER_MINUTE):
            self.assertEqual(self.client.post('/demo/session').status_code, 200)
        self.assertEqual(self.client.post('/demo/session').status_code, 429)

    def test_write_eval_and_oversized_requests_are_rejected(self):
        for path in ['/knowledge/add', '/knowledge/upload', '/skills/reload', '/eval/run']:
            self.assertEqual(self.client.post(path, json={}).status_code, 403)
        headers = self.visitor()
        self.assertEqual(self.chat(headers, message=' ' * 5).status_code, 422)
        self.assertEqual(self.chat(headers, message='x' * 4001).status_code, 422)
        self.assertEqual(self.client.post('/chat', content=b'x' * 32769).status_code, 413)
        self.engine.answer.assert_not_called()

    def test_failures_do_not_expose_secrets_or_commit_history(self):
        self.engine.answer.side_effect = RuntimeError('sensitive-model-key')
        result = self.chat(self.visitor())
        self.assertEqual(result.status_code, 502)
        self.assertNotIn('sensitive-model-key', result.text)
        item = next(iter(self.app.state.sessions.values()))
        self.assertFalse(item.conversations)
        self.assertFalse(item.receipts)

    def test_cors_supports_visitor_header(self):
        result = self.client.options('/chat', headers={'Origin': 'https://demo.example',
            'Access-Control-Request-Method': 'POST',
            'Access-Control-Request-Headers': 'X-EchoMind-Session,Content-Type'})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers['access-control-allow-origin'], '*')


if __name__ == '__main__':
    unittest.main()
