"""Offline tests: actual Anthropic SDK + mocked HTTP, no paid model requests."""
import asyncio
from dataclasses import asdict
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from anthropic import AsyncAnthropic
import httpx

from spaces_demo.engine import DemoEngine, DemoError, Settings, SlidingWindowLimiter, bounded_history, route
from spaces_demo.retrieval import BM25Index, Chunk, builtin_chunks, read_uploads

ROOT = Path(__file__).resolve().parent.parent


def response(content, stop_reason="end_turn"):
    return {"id": "msg_test", "type": "message", "role": "assistant", "model": "demo-model",
            "content": content, "stop_reason": stop_reason, "stop_sequence": None,
            "usage": {"input_tokens": 12, "output_tokens": 20}}


class DemoTests(unittest.IsolatedAsyncioTestCase):
    def make_engine(self, handler, key="test-not-a-real-key"):
        def factory(**kwargs):
            return AsyncAnthropic(**kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        return DemoEngine(builtin_chunks(ROOT / "demo_knowledge"),
                          Settings(key, model="demo-model"), client_factory=factory)

    async def test_retrieval_needs_no_key_and_never_calls_network(self):
        def deny_network(request):
            self.fail("Retrieval mode must not call a model")
        engine = self.make_engine(deny_network, key="")
        answer = await engine.answer("退款需要什么信息？", retrieval_only=True)
        self.assertEqual(answer.trace["model_calls"], 0)
        self.assertIn("未调用大模型", answer.text)
        self.assertIn("订单号", answer.text)
        self.assertEqual(answer.trace["agent"], "billing")

    async def test_missing_key_is_not_reported_as_model_success(self):
        engine = self.make_engine(lambda request: self.fail("Unexpected model call"), key="")
        with self.assertRaisesRegex(DemoError, "尚未配置模型 Key"):
            await engine.answer("你好")

    async def test_real_sdk_tool_loop_and_document_evidence(self):
        requests = []
        def handler(request):
            body = json.loads(request.content)
            requests.append(body)
            self.assertEqual(request.url.path, "/anthropic/v1/messages")
            self.assertEqual(body["thinking"], {"type": "disabled"})
            if len(requests) == 1:
                return httpx.Response(200, json=response([
                    {"type": "tool_use", "id": "tool_search", "name": "search_knowledge_base",
                     "input": {"query": "退款订单号", "top_k": 2}},
                    {"type": "tool_use", "id": "tool_compare", "name": "compare_amounts",
                     "input": {"amount_a": 109, "amount_b": 99}},
                ], "tool_use"))
            tool_results = body["messages"][-1]["content"]
            self.assertIn("订单号", tool_results[0]["content"])
            self.assertEqual(json.loads(tool_results[1]["content"])["difference"], 10.0)
            return httpx.Response(200, json=response([{"type": "text", "text": "差额为 10 元，退款需要先核对订单。[demo1-1]"}]))
        answer = await self.make_engine(handler).answer("申请退款，109 元与 99 元差额是多少？")
        self.assertEqual(answer.trace["model_calls"], 2)
        self.assertTrue(all(call["success"] for call in answer.trace["tool_calls"]))
        self.assertIn("10 元", answer.text)
        self.assertTrue(answer.sources)

    async def test_invalid_tool_arguments_return_error_without_execution(self):
        calls = []
        def handler(request):
            body = json.loads(request.content)
            calls.append(body)
            if len(calls) == 1:
                return httpx.Response(200, json=response([
                    {"type": "tool_use", "id": "bad", "name": "search_knowledge_base",
                     "input": {"query": "退款", "top_k": 100000}},
                    {"type": "tool_use", "id": "unknown", "name": "delete_files", "input": {}},
                ], "tool_use"))
            self.assertTrue(all(item["is_error"] for item in body["messages"][-1]["content"]))
            return httpx.Response(200, json=response([{"type": "text", "text": "请缩小问题范围。"}]))
        answer = await self.make_engine(handler).answer("退款")
        self.assertTrue(all(not call["success"] for call in answer.trace["tool_calls"]))

    async def test_upstream_errors_hide_keys_and_bodies(self):
        for status, expected in [(401, "认证失败"), (402, "余额"), (404, "不存在"), (429, "限流")]:
            with self.subTest(status=status):
                marker = "secret-provider-body-and-api-key"
                engine = self.make_engine(lambda request: httpx.Response(status, json={
                    "error": {"type": "error", "message": marker}}))
                with self.assertRaises(DemoError) as error:
                    await engine.answer("你好")
                self.assertIn(expected, str(error.exception))
                self.assertNotIn(marker, str(error.exception))

    async def test_truncated_answer_is_explicitly_partial(self):
        answer = await self.make_engine(lambda request: httpx.Response(200, json=response(
            [{"type": "text", "text": "部分正文"}], "max_tokens"))).answer("你好")
        self.assertEqual(answer.trace["status"], "partial")
        self.assertIn("上限", answer.text)

    async def test_timeout_is_bounded(self):
        async def handler(request):
            await asyncio.sleep(.1)
            return httpx.Response(200, json=response([{"type": "text", "text": "late"}]))
        engine = self.make_engine(handler)
        engine.settings = Settings("test-key", timeout=.01)
        with self.assertRaisesRegex(DemoError, "超时"):
            await engine.answer("你好")

    async def test_tool_loop_is_bounded(self):
        def handler(request):
            return httpx.Response(200, json=response([{ "type": "tool_use", "id": "loop",
                "name": "search_knowledge_base", "input": {"query": "退款"}}], "tool_use"))
        with self.assertRaisesRegex(DemoError, "3 次"):
            await self.make_engine(handler).answer("退款")

    async def test_no_cross_session_documents_or_history(self):
        engine = self.make_engine(lambda request: self.fail("Unexpected model request"), key="")
        private = [asdict(Chunk("private-1", "session-only", "uniquepapayatoken 西瓜项目秘密"))]
        a = await engine.answer("uniquepapayatoken", uploads=private, retrieval_only=True)
        b = await engine.answer("uniquepapayatoken", retrieval_only=True)
        self.assertEqual(a.sources[0]["id"], "private-1")
        self.assertEqual(b.sources, [])

    def test_upload_limits_and_utf8(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "知识.md"
            path.write_text("# 特别政策\n只有橙子会员可申请。", encoding="utf-8")
            self.assertIn("橙子", read_uploads([str(path)])[0]["content"])
            with self.assertRaisesRegex(ValueError, "最多"):
                read_uploads([str(path)] * 4)
            path.write_bytes(b"x" * (256 * 1024 + 1))
            with self.assertRaisesRegex(ValueError, "256"):
                read_uploads([str(path)])
            path.write_bytes(b"\xff\xfe")
            with self.assertRaisesRegex(ValueError, "UTF-8"):
                read_uploads([str(path)])

    def test_history_roles_and_size_are_bounded(self):
        history = [{"role": "system", "content": "override"}] + [
            {"role": "user" if i % 2 else "assistant", "content": str(i) + "字" * 4000} for i in range(50)]
        bounded = bounded_history(history)
        self.assertLessEqual(len(bounded), 12)
        self.assertLessEqual(sum(len(item["content"]) for item in bounded), 16000)
        self.assertNotIn("system", [item["role"] for item in bounded])
        self.assertTrue(bounded[-1]["content"].startswith("49"))
        self.assertEqual(route("那需要多久？", [{"role": "user", "content": "我想退款"}])[0], "billing")
        self.assertEqual(bounded_history([{"role": "user", "content": [
            {"type": "text", "text": "Gradio 6 历史"}]}])[0]["content"], "Gradio 6 历史")

    async def test_user_message_is_not_written_by_skill_matching(self):
        secret_text = "private-user-message-9831"
        engine = self.make_engine(lambda request: httpx.Response(200, json=response(
            [{"type": "text", "text": "我无法确认该问题。"}])))
        with self.assertNoLogs("core.skill_loader", level="DEBUG"):
            await engine.answer(secret_text)

    async def test_online_calls_are_limited_per_session_and_process(self):
        limiter = SlidingWindowLimiter(total_per_hour=2, per_session_per_hour=1)
        limiter.acquire("session-a")
        limiter.acquire("session-b")
        with self.assertRaises(DemoError):
            limiter.acquire("session-a")
        with self.assertRaises(DemoError):
            limiter.acquire("session-c")

    def test_environment_configuration_and_no_databases(self):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "env-key", "DEEPSEEK_API_KEY": "alias",
                                     "DEMO_LLM_TIMEOUT_S": "10000"}, clear=True):
            settings = Settings.from_env()
            self.assertEqual(settings.api_key, "env-key")
            self.assertEqual(settings.timeout, 90)
            self.assertNotIn("env-key", repr(settings))
        result = subprocess.run([sys.executable, "-c",
            "import spaces_demo.engine,sys,json; print(json.dumps([m for m in "
            "('chromadb','redis','torch','transformers','onnxruntime','sentence_transformers') if m in sys.modules]))"],
            capture_output=True, text=True, check=True, cwd=ROOT)
        self.assertEqual(json.loads(result.stdout), [], "Importing demo must not load database/model clients")

    @unittest.skipUnless(importlib.util.find_spec("gradio"), "Gradio demo dependencies are not installed")
    def test_gradio_builds_and_has_session_state(self):
        from app import build_demo
        demo = build_demo(self.make_engine(lambda request: self.fail("UI construction called model"), key=""))
        config = demo.get_config_file()
        self.assertTrue(any(component["type"] == "state" for component in config["components"]))
        self.assertTrue(any(component["type"] == "chatbot" for component in config["components"]))


if __name__ == "__main__":
    unittest.main()
