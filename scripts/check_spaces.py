"""Smoke-test the running Gradio app; --live sends one small real model request.

Run with the Spaces venv, after python app.py:
    python scripts/check_spaces.py [--live] [--url http://127.0.0.1:7860]
"""
import argparse
import json
from pathlib import Path
import tempfile
import urllib.request

from gradio_client import Client, handle_file


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:7860")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    with urllib.request.urlopen(args.url, timeout=15) as response:
        assert response.status == 200
    with urllib.request.urlopen(args.url.rstrip("/") + "/config", timeout=15) as response:
        config = json.load(response)
        assert config["enable_queue"]
    first = Client(args.url, verbose=False)
    second = Client(args.url, verbose=False)
    retrieval = "仅知识检索（无需 Key）"
    _, history, sources, trace = first.predict("申请退款需要哪些信息？", [], retrieval, api_name="/chat")
    assert "订单号" in sources and trace["model_calls"] == 0 and len(history) == 2
    print("PASS page, config and queued retrieval")
    _, history, _, trace = first.predict("那需要多久？", history, retrieval, api_name="/chat")
    assert len(history) == 4 and trace["agent"] == "billing"
    print("PASS Gradio 6 multi-turn history and follow-up routing")
    with tempfile.TemporaryDirectory() as directory:
        file = Path(directory) / "session.md"
        file.write_text("# 会话测试资料\nuniquegradiopapaya 代号对应橙色纸飞机。", encoding="utf-8")
        first.predict([handle_file(str(file))], api_name="/import_documents")
        _, _, sources, _ = first.predict("uniquegradiopapaya", [], retrieval, api_name="/chat")
        assert "橙色纸飞机" in sources
        _, _, sources, _ = second.predict("uniquegradiopapaya", [], retrieval, api_name="/chat")
        assert "橙色纸飞机" not in sources
        first.predict(api_name="/reset_documents")
        _, _, sources, _ = first.predict("uniquegradiopapaya", [], retrieval, api_name="/chat")
        assert "橙色纸飞机" not in sources
    _, history, _, _ = first.predict(api_name="/clear_chat")
    assert history == []
    print("PASS uploaded RAG, cross-session isolation, document reset and chat clear")
    if args.live:
        _, history, sources, trace = first.predict("申请退款需要哪些信息？请简短回答并引用资料。", [],
                                                 "在线 Agent 对话", api_name="/chat")
        assert trace["status"] == "success" and trace["model_calls"] >= 1 and history and sources
        print("PASS live model reply: " + json.dumps(trace, ensure_ascii=True))
    else:
        print("SKIP live model (add --live to test configured API credentials)")


if __name__ == "__main__":
    main()
