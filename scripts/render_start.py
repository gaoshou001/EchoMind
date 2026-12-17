"""Render startup: prepare persistent paths, validate secrets, wait for stores."""
import json
import os
from pathlib import Path
import time


def configure():
    os.environ["ECHOMIND_ENV"] = "production"
    if not os.environ.get("ECHOMIND_API_TOKENS", "").strip():
        admin = os.environ.get("ECHOMIND_ADMIN_TOKEN", "").strip()
        if len(admin) < 24:
            raise RuntimeError("Set ECHOMIND_ADMIN_TOKEN (at least 24 random characters).")
        os.environ["ECHOMIND_API_TOKENS"] = json.dumps({admin: {"user_id": "owner", "role": "admin"}})
    from core.access import identity
    identity("")
    if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
        raise RuntimeError("Set ANTHROPIC_API_KEY in Render Environment.")
    baseline = Path(os.environ.get("EVAL_BASELINE_PATH", "/var/data/eval/baseline.json"))
    baseline.parent.mkdir(parents=True, exist_ok=True)
    # Render mounts the disk at runtime, after the Docker image is built.
    # Only the application-owned directories need their ownership initialized.
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        import pwd
        account = pwd.getpwnam("echomind")
        for path in (Path("/var/data"), baseline.parent):
            if path.exists():
                os.chown(path, account.pw_uid, account.pw_gid)
        os.setgroups([])
        os.setgid(account.pw_gid)
        os.setuid(account.pw_uid)
    hostname = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip()
    if hostname:
        os.environ["MCP_ALLOWED_HOSTS"] = os.environ.get("MCP_ALLOWED_HOSTS", "localhost,localhost:*,127.0.0.1,127.0.0.1:*") + "," + hostname
        os.environ["MCP_ALLOWED_ORIGINS"] = os.environ.get("MCP_ALLOWED_ORIGINS", "http://localhost,http://localhost:*") + ",https://" + hostname


def wait_for_stores():
    import redis
    client = redis.Redis.from_url(os.environ["REDIS_URL"], socket_connect_timeout=3, socket_timeout=3)
    host = os.environ["CHROMA_HOST"]
    port = int(os.environ.get("CHROMA_PORT", "8000"))
    deadline = time.monotonic() + 180
    try:
        while True:
            try:
                client.ping()
                # Private service requests must not pass through an outbound proxy.
                from urllib.request import build_opener, ProxyHandler
                with build_opener(ProxyHandler({})).open(f"http://{host}:{port}/api/v1/heartbeat", timeout=3) as response:
                    if response.status != 200:
                        raise RuntimeError("Chroma is not ready")
                print("Redis and Chroma are ready.", flush=True)
                return
            except Exception:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Redis or Chroma did not become ready within 180 seconds; check private service settings.") from None
                print("Waiting for Redis / Chroma...", flush=True)
                time.sleep(3)
    finally:
        client.close()


def main():
    # Calling the script by path otherwise only adds scripts/ to sys.path.
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    configure()
    wait_for_stores()
    import uvicorn
    uvicorn.run("api.main:app", host="0.0.0.0", port=int(os.environ.get("PORT", "10000")), workers=1)


if __name__ == "__main__":
    main()
