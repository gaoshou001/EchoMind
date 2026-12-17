"""Smoke-test a running full-stack API; --live makes two billable model requests."""
import argparse
import json
import os
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import uuid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8010")
    parser.add_argument("--env-file", help="Local environment file containing a project admin token")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    values = {}
    if args.env_file:
        from dotenv import dotenv_values
        values.update(dotenv_values(args.env_file))
    values.update(os.environ)
    token = values.get("ECHOMIND_ADMIN_TOKEN", "")
    if values.get("ECHOMIND_API_TOKENS"):
        entries = json.loads(values["ECHOMIND_API_TOKENS"])
        token = next((key for key, account in entries.items() if account.get("role") == "admin"), "")
    if not token:
        parser.error("Set ECHOMIND_ADMIN_TOKEN or ECHOMIND_API_TOKENS; do not pass secrets on the command line.")

    def request(path, body=None, authenticated=True):
        headers = {"Authorization": "Bearer " + token} if authenticated else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        req = Request(args.url.rstrip("/") + path, data=None if body is None else json.dumps(body).encode(), headers=headers)
        try:
            with urlopen(req, timeout=65) as response:
                return response.status, json.load(response)
        except HTTPError as exc:
            # Only return HTTP codes on failure; don't log provider details or traces.
            return exc.code, {}

    code, health = request("/health", authenticated=False)
    assert code == 200 and health.get("status") == "ok", "Health check failed"
    assert request("/monitor", authenticated=False)[0] == 401, "Production authorization is not enforced"
    for path in ("/monitor", "/skills", "/knowledge/stats"):
        assert request(path)[0] == 200, "Admin endpoint unavailable: " + path
    print("PASS health, production authorization, monitor, Skills and knowledge statistics", flush=True)
    if args.live:
        started = time.monotonic()
        client_id = uuid.uuid4().hex
        payload = {"message": "申请退款需要哪些信息？请简短回答。", "client_request_id": client_id}
        code, first = request("/chat", payload)
        assert code == 200 and first.get("status") == "success" and first.get("response"), "Live chat did not succeed (HTTP " + str(code) + ")"
        code, receipt = request("/chat", payload)
        assert code == 200 and receipt.get("request_id") == first["request_id"], "Retry receipt was not idempotent"
        code, trace = request("/trace/tool/" + first["request_id"])
        assert code == 200 and trace.get("found"), "Persisted tool trace is missing"
        code, second = request("/chat", {"message": "继续刚才的退款问题，还需要补充什么？请简短回答。", "conv_id": first["conv_id"], "client_request_id": uuid.uuid4().hex})
        assert code == 200 and second.get("status") == "success" and second.get("conv_id") == first["conv_id"], "Second conversation turn failed"
        print("PASS real model chat, retry receipt, persisted trace and second conversation turn (" + str(round(time.monotonic() - started, 1)) + "s)", flush=True)
    else:
        print("SKIP real model requests (add --live to run)")


if __name__ == "__main__":
    main()
