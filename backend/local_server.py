"""Run Blanket Run on your laptop with AWS tools.

    docker compose up -d          # LocalStack: DynamoDB on http://localhost:4566
      or  scripts/dynamodb-local  # Amazon DynamoDB local on http://localhost:8000
    python local_server.py        # http://localhost:8787

The server runs the same Lambda router (blanketrun.handler.route) that API Gateway
calls on AWS. It looks for a local DynamoDB in this order: LocalStack, then Amazon
DynamoDB local. If neither is running it falls back to an in-memory emulator so the
app still opens, and says so on screen.

It also pushes live updates to browsers with Server-Sent Events (/api/stream):
one watcher reads the change counter from DynamoDB four times a second and wakes
every open screen when it moves.

    BACKEND=memory python local_server.py    force the in-memory emulator
    BACKEND=dynamodb-local ...               insist on DynamoDB local
    RESET=1 python local_server.py           reseed demo data on start
    WEATHER=sample python local_server.py    keep the sample weather instead of live Open-Meteo
"""
import json
import mimetypes
import os
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT.parent / "frontend"
sys.path.insert(0, str(ROOT))

os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
os.environ.setdefault("TABLE_NAME", "BlanketRun")
LOCALSTACK = os.environ.get("LOCALSTACK_URL", "http://localhost:4566")
DDB_LOCAL = os.environ.get("DYNAMODB_LOCAL_URL", "http://localhost:8000")

BACKEND = "memory"
_changed = threading.Condition()
_seq = {"value": -1}


def localstack_ready():
    try:
        with urllib.request.urlopen(f"{LOCALSTACK}/_localstack/health", timeout=1.5) as resp:
            health = json.loads(resp.read())
        return health.get("services", {}).get("dynamodb") in ("available", "running")
    except Exception:
        return False


def dynamodb_local_ready():
    try:
        import boto3
        from botocore.config import Config

        client = boto3.client(
            "dynamodb", endpoint_url=DDB_LOCAL, aws_access_key_id="local", aws_secret_access_key="local",
            config=Config(connect_timeout=1, read_timeout=2, retries={"max_attempts": 0}),
        )
        client.list_tables(Limit=1)
        return True
    except Exception:
        return False


def _real_dynamodb(name, endpoint, key):
    """Point the Lambda code at a local DynamoDB API and let it create and seed its table."""
    global BACKEND
    from blanketrun import handler
    from blanketrun import seed as seeding

    BACKEND = name
    os.environ["DYNAMODB_ENDPOINT"] = endpoint
    os.environ.setdefault("AWS_ACCESS_KEY_ID", key)
    os.environ.setdefault("AWS_SECRET_ACCESS_KEY", key)
    svc = handler.get_service()  # creates the table and seeds it if empty
    if os.environ.get("RESET") == "1":
        seeding.wipe(svc.raw_table)
        seeding.seed(svc.raw_table)
    return svc


def build_service():
    global BACKEND
    from blanketrun import handler
    from blanketrun import seed as seeding

    want = os.environ.get("BACKEND", "auto")
    if want in ("auto", "localstack") and localstack_ready():
        return _real_dynamodb("localstack", LOCALSTACK, "test")
    if want == "localstack":
        sys.exit(f"LocalStack is not answering at {LOCALSTACK}. Run: docker compose up -d")
    if want in ("auto", "dynamodb-local") and dynamodb_local_ready():
        return _real_dynamodb("dynamodb-local", DDB_LOCAL, "local")
    if want == "dynamodb-local":
        sys.exit(f"DynamoDB local is not answering at {DDB_LOCAL}. Run: scripts/dynamodb-local.ps1 (or .sh)")
    BACKEND = "memory"
    os.environ.setdefault("AWS_ACCESS_KEY_ID", "local")
    os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "local")
    from moto import mock_aws

    mock = mock_aws(config={"core": {"service_whitelist": ["dynamodb"]}})
    mock.start()
    import boto3

    from blanketrun.db import TABLE_SCHEMA
    from blanketrun.service import Service

    table = boto3.resource("dynamodb").create_table(TableName=os.environ["TABLE_NAME"], **TABLE_SCHEMA)
    seeding.seed(table)
    svc = Service(table, txn_lock=threading.Lock())
    handler.set_service(svc)
    return svc


def watch(svc):
    """Read the change counter 4x a second and wake every live screen when it moves."""
    while True:
        try:
            current = svc.seq()
            if current != _seq["value"]:
                with _changed:
                    _seq["value"] = current
                    _changed.notify_all()
        except Exception:
            pass
        time.sleep(0.25)


def sweeper(svc):
    """Local stand-in for the EventBridge schedule in template.yaml: every five minutes,
    release lapsed holds and pull tonight's forecast from Open-Meteo for every place.
    WEATHER=sample keeps the seeded sample readings (useful offline)."""
    from blanketrun.handler import sweep

    while True:
        try:
            if os.environ.get("WEATHER", "live") == "sample":
                svc.release_expired()
            else:
                result = sweep(None, None)
                if not result["weather"]["updated"]:
                    sys.stderr.write("weather: Open-Meteo unreachable, keeping the last readings\n")
        except Exception as exc:  # the app must keep serving even if a sweep fails
            sys.stderr.write(f"sweeper: {exc}\n")
        time.sleep(300)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        line = args[0] if args else ""
        if "/api/state" not in line and "/api/stream" not in line and "/location" not in line:
            sys.stderr.write("%s\n" % (fmt % args))

    def _send(self, status, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
        self.send_response(status)
        self.send_header("content-type", ctype)
        self.send_header("cache-control", "no-store")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _api(self, method):
        from blanketrun.handler import route

        url = urlparse(self.path)
        length = int(self.headers.get("content-length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._send(400, {"error": "bad_json"})
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        status, payload = route(method, url.path, body, query, dict(self.headers.items()))
        if url.path == "/api/state" and isinstance(payload, dict):
            payload["backend"] = BACKEND
        self._send(status, payload)

    def _stream(self):
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("cache-control", "no-store")
        self.send_header("connection", "keep-alive")
        self.end_headers()
        last = None
        try:
            while True:
                with _changed:
                    if _seq["value"] == last:
                        _changed.wait(timeout=15)
                    current = _seq["value"]
                if current != last:
                    self.wfile.write(f"data: {json.dumps({'seq': current, 'backend': BACKEND})}\n\n".encode())
                    last = current
                else:
                    self.wfile.write(b": keep-alive\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/stream":
            return self._stream()
        if path.startswith("/api/"):
            return self._api("GET")
        target = (FRONTEND / (path.lstrip("/") or "index.html")).resolve()
        if not str(target).startswith(str(FRONTEND.resolve())) or not target.is_file():
            target = FRONTEND / "index.html"
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self._send(200, target.read_bytes(), ctype)

    def do_POST(self):
        if urlparse(self.path).path.startswith("/api/"):
            return self._api("POST")
        self._send(404, {"error": "not_found"})


class Server(ThreadingHTTPServer):
    daemon_threads = True


if __name__ == "__main__":
    service = build_service()
    threading.Thread(target=watch, args=(service,), daemon=True).start()
    threading.Thread(target=sweeper, args=(service,), daemon=True).start()
    port = int(os.environ.get("PORT", "8787"))
    if BACKEND == "localstack":
        data = f"LocalStack DynamoDB at {LOCALSTACK}"
    elif BACKEND == "dynamodb-local":
        data = f"Amazon DynamoDB local at {DDB_LOCAL}"
    else:
        data = "in-memory emulator (for real DynamoDB: docker compose up -d, or scripts/dynamodb-local)"
    from blanketrun.agent import model_ready

    ok, detail = model_ready()
    print(f"Blanket Run on http://localhost:{port}\n  data:  {data}\n  agent: {'Strands Agents with ' + detail if ok else detail}", flush=True)
    Server(("127.0.0.1", port), Handler).serve_forever()
