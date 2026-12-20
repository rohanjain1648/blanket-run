"""Run Blanket Run on your laptop: same Lambda handler, in-memory DynamoDB (moto).

    python local_server.py            -> http://localhost:8787
    USE_BEDROCK=1 python local_server.py   (needs AWS credentials with Bedrock access)
"""
import json
import mimetypes
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
os.environ["TABLE_NAME"] = "BlanketRun"
os.environ.setdefault("LEASE_SECONDS", str(45 * 60))

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT.parent / "frontend"
sys.path.insert(0, str(ROOT))


def build_service():
    if os.environ.get("USE_BEDROCK") != "1":
        os.environ.setdefault("AWS_ACCESS_KEY_ID", "local")
        os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "local")
    from moto import mock_aws

    # Only DynamoDB is mocked; Bedrock and Open-Meteo stay real when enabled.
    mock = mock_aws(config={"core": {"service_whitelist": ["dynamodb"]}})
    mock.start()
    import boto3

    from blanketrun import seed as seeding
    from blanketrun.handler import set_service
    from blanketrun.service import Service

    table = boto3.resource("dynamodb").create_table(
        TableName="BlanketRun",
        KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
        AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}, {"AttributeName": "sk", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    seeding.seed(table)
    # DynamoDB serialises transactions; the emulator needs a lock to do the same.
    set_service(Service(table, txn_lock=threading.Lock()))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        if "/api/state" not in (args[0] if args else ""):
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
        status, payload = route(method, url.path, body, query)
        self._send(status, payload)

    def do_GET(self):
        path = urlparse(self.path).path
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


if __name__ == "__main__":
    build_service()
    port = int(os.environ.get("PORT", "8787"))
    print(f"Blanket Run running at http://localhost:{port}  (Bedrock: {'on' if os.environ.get('USE_BEDROCK') == '1' else 'off, rules parser'})")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
