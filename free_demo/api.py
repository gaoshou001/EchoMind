"""API adapter for the original Vue interface on a small, ephemeral instance."""
from __future__ import annotations

import asyncio
from collections import OrderedDict, deque
from dataclasses import dataclass, field
import hashlib
import logging
import os
from pathlib import Path
import secrets
import time

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from spaces_demo.engine import DemoEngine, DemoError, bounded_history, route, safe_error
from spaces_demo.retrieval import BM25Index, builtin_chunks

ROOT = Path(__file__).resolve().parent.parent
logger = logging.getLogger(__name__)
SESSION_TTL = 3600
MAX_SESSIONS = 128
MAX_CONVERSATIONS = 4
MAX_RECEIPTS = 8
MAX_NEW_SESSIONS_PER_MINUTE = 30


class BodyLimit:
    """Bound JSON bodies before parsing, including requests without Content-Length."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope['method'] not in {'POST', 'PUT', 'PATCH'}:
            return await self.app(scope, receive, send)
        body = bytearray()
        while True:
            event = await receive()
            if event['type'] == 'http.disconnect':
                return
            body.extend(event.get('body', b''))
            if len(body) > 32 * 1024:
                return await JSONResponse({'detail': '请求超过演示大小限制（32 KiB）'}, 413)(scope, receive, send)
            if not event.get('more_body', False):
                break
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {'type': 'http.request', 'body': bytes(body), 'more_body': False}
            return await receive()

        await self.app(scope, replay, send)


@dataclass
class Visitor:
    touched: float = field(default_factory=time.monotonic)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    conversations: OrderedDict = field(default_factory=OrderedDict)
    receipts: OrderedDict = field(default_factory=OrderedDict)
    traces: OrderedDict = field(default_factory=OrderedDict)


class ChatInput(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    user_id: str = Field(default='anonymous', max_length=128)  # Display only, never an identity.
    conv_id: str | None = Field(default=None, max_length=128)
    client_request_id: str = Field(min_length=1, max_length=128)


def create_app(engine: DemoEngine | None = None) -> FastAPI:
    engine = engine or DemoEngine(builtin_chunks(ROOT / 'demo_knowledge'))
    app = FastAPI(title='EchoMind Vue 公网演示', version='1.0.0')
    app.add_middleware(BodyLimit)
    app.add_middleware(CORSMiddleware, allow_origins=['*'],
                       allow_methods=['GET', 'POST', 'OPTIONS'],
                       allow_headers=['Content-Type', 'X-EchoMind-Session'])
    sessions: dict[str, Visitor] = {}
    issued_sessions: deque[float] = deque()
    index = BM25Index(engine.chunks)
    active = 0
    stats = {role: {'total': 0, 'success': 0, 'failed': 0} for role in
             ('general', 'technical', 'billing', 'escalation')}
    app.state.sessions = sessions
    app.state.engine = engine

    def visitor(request: Request) -> tuple[str, Visitor]:
        token = request.headers.get('x-echomind-session', '')
        key = hashlib.sha256(token.encode()).hexdigest()
        item = sessions.get(key)
        if not token or item is None or (not item.lock.locked() and time.monotonic() - item.touched > SESSION_TTL):
            raise HTTPException(401, 'demo_session_expired')
        item.touched = time.monotonic()
        return key, item

    @app.get('/health')
    async def health():
        return {'status': 'ok', 'mode': 'free_demo', 'model_configured': bool(engine.settings.api_key),
                'capabilities': {'chat': True, 'search': True, 'knowledge_write': False,
                                 'evaluation': False, 'persistent_memory': False}}

    @app.post('/demo/session')
    async def session():
        now = time.monotonic()
        while issued_sessions and issued_sessions[0] <= now - 60:
            issued_sessions.popleft()
        if len(issued_sessions) >= MAX_NEW_SESSIONS_PER_MINUTE:
            raise HTTPException(429, '当前新访客数量较多，请稍后再试。')
        for key, item in list(sessions.items()):
            if not item.lock.locked() and now - item.touched > SESSION_TTL:
                del sessions[key]
        if len(sessions) >= MAX_SESSIONS:
            raise HTTPException(429, '演示访客数量已达上限，请稍后再试。')
        token = secrets.token_urlsafe(32)
        sessions[hashlib.sha256(token.encode()).hexdigest()] = Visitor()
        issued_sessions.append(now)
        return JSONResponse({'token': token, 'expires_after_idle_seconds': SESSION_TTL},
                            headers={'Cache-Control': 'no-store'})

    @app.post('/chat')
    async def chat(body: ChatInput, request: Request):
        nonlocal active
        key, item = visitor(request)
        message = body.message.strip()
        if not message:
            raise HTTPException(422, '请输入问题。')
        fingerprint = hashlib.sha256((str(body.conv_id) + '\0' + message).encode()).hexdigest()
        receipt = item.receipts.get(body.client_request_id)
        if receipt:
            if receipt[0] != fingerprint:
                raise HTTPException(409, '同一请求 ID 不能用于不同的问题。')
            return receipt[1]
        if item.lock.locked():
            raise HTTPException(409, '上一轮仍在处理，请稍后使用相同请求 ID 重试。')
        if active >= 2:
            raise HTTPException(429, '演示正在处理其他访客的问题，请稍后再试。')
        async with item.lock:
            active += 1
            try:
                # A conversation ID from another visitor never grants access to its history.
                known = body.conv_id in item.conversations
                conv_id = body.conv_id if known else secrets.token_urlsafe(24)
                history = item.conversations.get(conv_id, [])
                role, _ = route(message, history)
                stats[role]['total'] += 1
                try:
                    answer = await engine.answer(message, history, session_key=key)
                except Exception as exc:
                    stats[role]['failed'] += 1
                    logger.warning('Demo request failed: %s', type(exc).__name__)
                    detail = safe_error(exc)
                    status = 429 if isinstance(exc, DemoError) and '上限' in detail and '小时' in detail else 502
                    raise HTTPException(status, detail) from None
                stats[role]['success'] += 1
                item.conversations[conv_id] = bounded_history(history + [
                    {'role': 'user', 'content': message}, {'role': 'assistant', 'content': answer.text}])
                item.conversations.move_to_end(conv_id)
                while len(item.conversations) > MAX_CONVERSATIONS:
                    item.conversations.popitem(last=False)
                request_id = secrets.token_urlsafe(24)
                tool_calls = [{'tool_name': call['name'], 'success': call['success']}
                              for call in answer.trace['tool_calls']]
                tools_used = list(dict.fromkeys(call['tool_name'] for call in tool_calls))
                trace = {**answer.trace, 'tool_calls': tool_calls, 'tools_used': tools_used,
                         'sources': answer.sources}
                item.traces[request_id] = trace
                while len(item.traces) > MAX_RECEIPTS:
                    item.traces.popitem(last=False)
                reset = bool(body.conv_id and not known)
                prefix = '（上次演示会话已结束，本轮开始新对话。）\n\n' if reset else ''
                result = {'conv_id': conv_id, 'request_id': request_id, 'response': prefix + answer.text,
                          'intent': 'query' if role == 'general' else role, 'intent_group': role,
                          'agent_type': role, 'primary_agent': role, 'agent_types': [role],
                          'supporting_agents': [], 'tools_used': tools_used,
                          'routing_reason': answer.trace['routing'] + '；免费演示未计算置信度',
                          'routing_confidence': None, 'intent_confidence': None,
                          'escalated': False, 'handoff_suggested': role == 'escalation',
                          'latency_ms': answer.trace['latency_ms'], 'knowledge_used': bool(answer.sources),
                          'status': answer.trace['status'], 'sources': answer.sources,
                          'conversation_reset': reset, 'mode': 'free_demo'}
                item.receipts[body.client_request_id] = (fingerprint, result)
                while len(item.receipts) > MAX_RECEIPTS:
                    item.receipts.popitem(last=False)
                return result
            finally:
                active -= 1
                item.touched = time.monotonic()

    @app.get('/trace/tool/{request_id}')
    async def trace(request_id: str, request: Request):
        _, item = visitor(request)
        value = item.traces.get(request_id)
        return {'request_id': request_id, 'found': value is not None, 'trace': value or {}}

    @app.post('/search')
    async def search(query: str = Query(min_length=1, max_length=2000),
                     top_k: int = Query(default=5, ge=1, le=5)):
        return {'query': query, 'results': index.search(query, top_k), 'reranked': False, 'cached': False}

    @app.get('/knowledge/stats')
    async def knowledge_stats():
        return {'total_chunks': len(engine.chunks), 'read_only': True, 'retrieval': 'BM25'}

    @app.get('/skills')
    async def skills():
        summary = engine.skills.summary()
        return {'count': summary['count'], 'skills': [
            {k: v for k, v in skill.items() if k in {'name', 'description', 'content_chars', 'agents'}}
            for skill in summary['skills']], 'errors': []}

    @app.get('/monitor')
    async def monitor():
        return {'agent_stats': stats, 'tool_stats': {}, 'active_alerts': [], 'suggestions': [],
                'mode': 'free_demo', 'active_requests': active, 'scope': 'since_process_start'}

    @app.post('/knowledge/add')
    @app.post('/knowledge/upload')
    @app.post('/skills/reload')
    @app.post('/eval/run')
    async def unavailable():
        raise HTTPException(403, '此功能未在公共演示中开放；可体验对话、知识检索和已加载 Skills。')

    return app


app = create_app()


if __name__ == '__main__':
    import uvicorn
    # Access logs include search query strings, so disable them for public visitors.
    uvicorn.run(app, host=os.getenv('HOST', '127.0.0.1'),
                port=int(os.getenv('PORT', '10000')), access_log=False)
