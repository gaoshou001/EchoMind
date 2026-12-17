"""Hugging Face Gradio entry point. Run: python app.py."""
from __future__ import annotations

import html
import logging
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
# HF injects Secrets as environment variables. Never load an uploaded .env on HF.
if not (os.getenv("SPACE_ID") or os.getenv("HF_SPACE_ID")):
    local_env = ROOT / ".env.spaces"
    load_dotenv(local_env if local_env.exists() else ROOT / ".env", override=False)
os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")

import gradio as gr

from spaces_demo.engine import DemoEngine, DemoError, bounded_history, safe_error
from spaces_demo.retrieval import builtin_chunks, read_uploads

logger = logging.getLogger("echomind.spaces")
ONLINE = "在线 Agent 对话"
RETRIEVAL = "仅知识检索（无需 Key）"


def sources_markdown(rows: list[dict]) -> str:
    if not rows:
        return "本轮没有匹配的知识片段。"
    return "\n\n".join(f"**[{html.escape(row['id'])}] {html.escape(row['title'])}**\n\n"
                        + "\n".join("> " + html.escape(line) for line in row["content"].splitlines()) for row in rows)


def build_demo(engine: DemoEngine | None = None) -> gr.Blocks:
    engine = engine or DemoEngine(builtin_chunks(ROOT / "demo_knowledge"))

    async def respond(message, history, documents, mode, request: gr.Request):
        history = bounded_history(history)
        try:
            answer = await engine.answer(message, history, documents, retrieval_only=mode == RETRIEVAL,
                                         session_key=request.session_hash or "unknown")
        except Exception as exc:
            logger.warning("Demo request failed: %s", type(exc).__name__)
            # Raising a safe Gradio error preserves history and permits a retry.
            raise gr.Error(safe_error(exc)) from None
        updated = bounded_history(history + [{"role": "user", "content": message.strip()},
                                              {"role": "assistant", "content": answer.text}])
        return "", updated, sources_markdown(answer.sources), answer.trace

    def import_documents(files):
        try:
            documents = read_uploads(files)
        except (ValueError, OSError) as exc:
            message = str(exc) if isinstance(exc, ValueError) else "无法读取上传文件，请重新上传。"
            raise gr.Error(message) from None
        return documents, f"已载入 {len(documents)} 个片段，仅当前会话可见。"

    configured = bool(engine.settings.api_key)
    with gr.Blocks(title="EchoMind · Agent/RAG 演示", analytics_enabled=False,
                   delete_cache=(600, 3600)) as demo:
        gr.Markdown("# EchoMind · 智能客服演示\n"
                    "通用咨询、技术排障、账单核验与人工交接。支持中文对话和知识来源查看。\n\n"
                    "内置业务资料为虚构示例；不会执行真实退款或创建工单。在线模式会将问题、近期历史及相关片段发送给已配置的模型服务。")
        gr.Markdown("模型 Key 已配置（调用成功与否以实际请求为准）。" if configured else
                    "尚未配置模型 Key，可先使用知识检索；在线模式需要管理员配置 Secret。")
        documents = gr.State([])
        with gr.Row():
            with gr.Column(scale=3):
                mode = gr.Radio([ONLINE, RETRIEVAL], value=ONLINE if configured else RETRIEVAL, label="运行模式")
                chatbot = gr.Chatbot(label="对话", height=450, sanitize_html=True)
                message = gr.Textbox(label="你的问题", placeholder="例如：登录接口报 401，应该怎么排查？", lines=2, max_length=4000)
                with gr.Row():
                    send = gr.Button("发送", variant="primary")
                    clear = gr.Button("清空对话")
                gr.Examples([["登录接口报 401，应该怎么排查？"], ["申请退款需要哪些信息？"],
                             ["订单金额 99 元，实际支付 109 元，差额是多少？"], ["请转人工处理我的退款申请"]], inputs=message)
            with gr.Column(scale=2):
                with gr.Accordion("本会话知识库", open=True):
                    files = gr.File(label="上传 UTF-8 TXT / Markdown", file_count="multiple", file_types=[".txt", ".md"], type="filepath")
                    gr.Markdown("最多 3 个文件，每个 256 KiB；再次导入会替换本会话此前上传的知识。只上传可向模型服务提供的资料。")
                    load = gr.Button("导入选中文档")
                    reset_docs = gr.Button("移除本会话上传知识")
                    document_status = gr.Markdown("当前使用内置演示知识。")
                sources = gr.Markdown("发送问题后显示检索片段。", label="知识来源")
                with gr.Accordion("处理信息", open=False):
                    trace = gr.JSON(label="路由、工具与状态")

        common = dict(fn=respond, inputs=[message, chatbot, documents, mode],
                      outputs=[message, chatbot, sources, trace], concurrency_limit=2,
                      concurrency_id="model", trigger_mode="once")
        send.click(**common, api_name="chat")
        message.submit(**common, api_name=False)
        load.click(import_documents, inputs=files, outputs=[documents, document_status], api_name="import_documents")
        clear.click(lambda: ("", [], "对话已清空。", {}), outputs=[message, chatbot, sources, trace],
                    api_name="clear_chat", concurrency_id="model", concurrency_limit=2)
        reset_docs.click(lambda: ([], None, "已移除上传知识；内置演示知识仍可使用。"),
                         outputs=[documents, files, document_status], api_name="reset_documents")
    return demo.queue(max_size=16, default_concurrency_limit=2)


if __name__ == "__main__":
    in_space = bool(os.getenv("SPACE_ID") or os.getenv("HF_SPACE_ID"))
    build_demo().launch(
        server_name=os.getenv("GRADIO_SERVER_NAME", "0.0.0.0" if in_space else "127.0.0.1"),
        server_port=int(os.getenv("GRADIO_SERVER_PORT", "7860")), share=False, show_error=False,
        max_file_size="256kb", blocked_paths=[str(ROOT / ".env"), str(ROOT / ".env.spaces"),
                                             str(ROOT / ".git"), str(ROOT / "data"), str(ROOT / "logs")],
    )
