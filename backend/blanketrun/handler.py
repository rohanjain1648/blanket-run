"""Lambda entry points: one HTTP API handler and one scheduled sweeper."""
import json
import os
import re
import threading

import boto3

from . import seed as seeding
from .parse import parse_request
from .service import ServiceError, Service
from .weather import refresh_all

_service = None


def get_service():
    global _service
    if _service is None:
        table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
        _service = Service(table)
        if not seeding.is_seeded(table):
            seeding.seed(table)
    return _service


def set_service(service):
    global _service
    _service = service


def _resp(status, body):
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(body, default=str),
    }


def race(svc, body):
    """Fire two claims at the same bundle at the same instant. Exactly one may win."""
    st = svc.state()
    bundle = next((b for b in st["bundles"] if b["id"] == body.get("bundleId")), None)
    if bundle is None:
        for b in st["bundles"]:
            if b["status"] == "available" and any(s["open"][b["item"]] >= b["qty"] for s in st["shelters"]):
                bundle = b
                break
    if bundle is None:
        return {"error": "nothing_to_race", "message": "No available bundle matches an open need. Reset the demo."}
    shelter = next(s for s in st["shelters"] if s["open"][bundle["item"]] >= bundle["qty"])
    results = {}
    gate = threading.Barrier(2)

    def attempt(name):
        gate.wait()
        try:
            results[name] = {"ok": True, **svc.claim(bundle["id"], shelter["id"], name)}
        except ServiceError as err:
            results[name] = {"ok": False, **err.to_dict()}

    threads = [threading.Thread(target=attempt, args=(n,)) for n in ("Asha (race)", "Vikram (race)")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return {"bundleId": bundle["id"], "shelter": shelter["name"], "results": results}


ROUTES = [
    ("GET", r"/api/state", lambda s, b, q, m: s.state(q.get("since"))),
    ("POST", r"/api/claims", lambda s, b, q, m: s.claim(b.get("bundleId"), b.get("shelterId"), b.get("volunteer"))),
    ("POST", r"/api/claims/([\w-]+)/pickup", lambda s, b, q, m: s.pickup(m[0], b.get("volunteer"))),
    ("POST", r"/api/claims/([\w-]+)/deliver", lambda s, b, q, m: s.deliver(m[0], b.get("volunteer"))),
    ("POST", r"/api/claims/([\w-]+)/release", lambda s, b, q, m: s.release(m[0], b.get("volunteer"))),
    ("POST", r"/api/claims/([\w-]+)/redirect", lambda s, b, q, m: s.accept_redirect(m[0], b.get("volunteer"), b.get("toShelterId"))),
    ("POST", r"/api/shelters/([\w-]+)/needs", lambda s, b, q, m: s.update_need(m[0], b.get("item"), b.get("need"), b.get("source", "shelter"))),
    ("POST", r"/api/bundles", lambda s, b, q, m: s.add_bundle(b.get("pointId"), b.get("item"), b.get("qty"))),
    ("POST", r"/api/parse", lambda s, b, q, m: parse_request(b.get("text"))),
    ("POST", r"/api/weather/refresh", lambda s, b, q, m: refresh_all(s)),
    ("POST", r"/api/demo/race", lambda s, b, q, m: race(s, b)),
]


def route(method, path, body, query):
    svc = get_service()
    if method == "POST" and path == "/api/demo/reset":
        if os.environ.get("DEMO_MODE", "1") != "1":
            return 403, {"error": "forbidden", "message": "Demo reset is off"}
        seeding.wipe(svc.table)
        seeding.seed(svc.table)
        svc._emit("reset", "Demo data reset")
        return 200, {"ok": True}
    for m_name, pattern, fn in ROUTES:
        match = re.fullmatch(pattern, path)
        if match and method == m_name:
            try:
                return 200, fn(svc, body, query, match.groups())
            except ServiceError as err:
                return err.status, err.to_dict()
            except (TypeError, ValueError) as err:
                return 400, {"error": "bad_request", "message": str(err)}
    return 404, {"error": "not_found", "message": f"No route for {method} {path}"}


def http(event, _context):
    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    path = event.get("rawPath", "/")
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return _resp(400, {"error": "bad_json", "message": "Body must be JSON"})
    status, payload = route(method, path, body, event.get("queryStringParameters") or {})
    return _resp(status, payload)


def sweep(_event, _context):
    svc = get_service()
    released = svc.release_expired()
    weather = refresh_all(svc)
    return {"released": released, "weather": weather}
