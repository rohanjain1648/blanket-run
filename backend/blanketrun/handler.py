"""Lambda entry points: one HTTP API handler and one scheduled sweeper.

The same `route()` serves API Gateway on AWS, `sam local start-api`, and the
local dev server. Every route is checked by Cedar before it runs.
"""
import base64
import json
import os
import re
import threading

from . import authz, db
from . import seed as seeding
from .parse import parse_request
from .service import Service, ServiceError
from .weather import for_new_spot, refresh_all

_service = None


def get_service():
    global _service
    if _service is None:
        name = os.environ.get("TABLE_NAME", "BlanketRun")
        ddb = db.resource()
        table = db.ensure_table(ddb, name) if os.environ.get("DYNAMODB_ENDPOINT") else ddb.Table(name)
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
    live = [s for s in st["shelters"] if not s.get("expired")]
    bundle = next((b for b in st["bundles"] if b["id"] == body.get("bundleId")), None)
    if bundle is None:
        for b in st["bundles"]:
            if b["status"] == "available" and any(s["open"][b["item"]] >= b["qty"] for s in live):
                bundle = b
                break
    if bundle is None:
        return {"error": "nothing_to_race", "message": "No available bundle matches an open need. Reset the demo."}
    shelter = next(s for s in live if s["open"][bundle["item"]] >= bundle["qty"])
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


def _volunteer(actor, body):
    """Volunteers act as themselves, whatever the body says. Coordinators may act for someone."""
    if actor["role"] == "volunteer":
        return actor["name"]
    return (body.get("volunteer") or "").strip()


def _state_for(svc, actor, query):
    st = svc.state(query.get("since"))
    if st.get("unchanged"):
        return st
    for sh in st["shelters"]:
        if "handoffCode" in sh:
            allowed, _ = authz.check(actor, "viewHandoffCode", "Shelter", sh["id"], {"id": sh["id"]})
            if not allowed:
                del sh["handoffCode"]
    st["you"] = {k: actor[k] for k in ("role", "id")}
    return st


def _reset(svc):
    seeding.wipe(svc.raw_table)
    seeding.seed(svc.raw_table, now=svc.clock())
    svc._emit("reset", "Demo data reset")
    return {"ok": True}


def _claim_resource(svc, claim_id):
    c = svc._get(f"CLAIM#{claim_id}")
    return ("Claim", claim_id, {"volunteer": c["volunteer"] if c else ""})


APP = ("App", "blanketrun", {})
CLAIM_ACTIONS = {"pickup": "pickup", "deliver": "deliver", "release": "release", "redirect": "reroute", "location": "shareLocation", "checkin": "checkIn"}

# method, path pattern, Cedar action (or callable on match), resource builder, handler
ROUTES = [
    ("GET", r"/api/state", "read", lambda s, m, b: APP, lambda s, a, b, q, m: _state_for(s, a, q)),
    ("GET", r"/api/digest", "read", lambda s, m, b: APP, lambda s, a, b, q, m: s.digest((q.get("base") or "")[:200])),
    ("GET", r"/api/track/([\w-]+)", "track", lambda s, m, b: ("Bundle", m[0], {}), lambda s, a, b, q, m: s.track(m[0])),
    ("GET", r"/api/agent/status", "read", lambda s, m, b: APP, lambda s, a, b, q, m: _agent_status()),
    ("POST", r"/api/plan", "planRun", lambda s, m, b: APP,
     lambda s, a, b, q, m: s.plan_run(b.get("vehicle", "scooter"), b.get("lat"), b.get("lng"), b.get("pointId"), b.get("exclude") or ())),
    ("POST", r"/api/runs", "claimRun", lambda s, m, b: APP,
     lambda s, a, b, q, m: s.claim_run(_volunteer(a, b), b.get("vehicle"), b.get("legs") or [])),
    ("POST", r"/api/claims", "claim", lambda s, m, b: ("Bundle", b.get("bundleId") or "?", {}),
     lambda s, a, b, q, m: s.claim(b.get("bundleId"), b.get("shelterId"), _volunteer(a, b))),
    ("POST", r"/api/claims/([\w-]+)/(pickup|deliver|release|redirect|location|checkin)", lambda m: CLAIM_ACTIONS[m[1]],
     lambda s, m, b: _claim_resource(s, m[0]), lambda s, a, b, q, m: _claim_op(s, a, b, m)),
    ("POST", r"/api/shelters/([\w-]+)/needs", "updateNeeds", lambda s, m, b: ("Shelter", m[0], {"id": m[0]}),
     lambda s, a, b, q, m: s.update_need(m[0], b.get("item"), b.get("need"), b.get("source", "shelter"))),
    ("POST", r"/api/shelters/([\w-]+)/code", "rotateCode", lambda s, m, b: ("Shelter", m[0], {"id": m[0]}),
     lambda s, a, b, q, m: s.rotate_code(m[0])),
    ("POST", r"/api/shelters/([\w-]+)/parse", "parseMessage", lambda s, m, b: ("Shelter", m[0], {"id": m[0]}),
     lambda s, a, b, q, m: parse_request(b.get("text"), use_ai=bool(b.get("ai", True)))),
    ("POST", r"/api/street", "reportStreet", lambda s, m, b: APP,
     lambda s, a, b, q, m: s.report_street(
         a["id"] if a["role"] != "public" else b.get("reporter"), b.get("lat"), b.get("lng"), b.get("people"),
         b.get("children", 0), b.get("landmark", ""), bool(b.get("jackets")), for_new_spot(b.get("lat"), b.get("lng")))),
    ("POST", r"/api/bundles", "logDonation", lambda s, m, b: APP,
     lambda s, a, b, q, m: s.add_bundle(b.get("pointId"), b.get("item"), b.get("qty"), b.get("donor"))),
    ("POST", r"/api/agent", "askAgent", lambda s, m, b: APP, lambda s, a, b, q, m: _ask(s, b)),
    ("POST", r"/api/weather/refresh", "runDemo", lambda s, m, b: APP, lambda s, a, b, q, m: refresh_all(s)),
    ("POST", r"/api/demo/race", "runDemo", lambda s, m, b: APP, lambda s, a, b, q, m: race(s, b)),
    ("POST", r"/api/demo/reset", "runDemo", lambda s, m, b: APP, lambda s, a, b, q, m: _demo_reset(s)),
]


def _demo_reset(svc):
    if os.environ.get("DEMO_MODE", "1") != "1":
        raise ServiceError("forbidden", "Demo reset is off")
    return _reset(svc)


def _claim_op(svc, actor, body, m):
    claim_id, op = m[0], m[1]
    vol = _volunteer(actor, body)
    if op == "pickup":
        return svc.pickup(claim_id, vol)
    if op == "deliver":
        return svc.deliver(claim_id, vol, body.get("code"))
    if op == "release":
        return svc.release(claim_id, vol)
    if op == "redirect":
        return svc.accept_redirect(claim_id, vol, body.get("toShelterId"))
    if op == "location":
        return svc.update_location(claim_id, vol, body.get("lat"), body.get("lng"))
    return svc.check_in(claim_id, vol)


def _agent_status():
    from .agent import model_ready, provider

    ok, detail = model_ready()
    return {"ready": ok, "detail": detail, "provider": provider()}


def _ask(svc, body):
    from .agent import ask

    return ask(svc, body.get("question"))


def route(method, path, body, query, headers=None):
    svc = get_service()
    actor = authz.actor_from_headers(headers)
    for m_name, pattern, action, resource_fn, fn in ROUTES:
        match = re.fullmatch(pattern, path)
        if not match or method != m_name:
            continue
        groups = match.groups()
        try:
            act = action(groups) if callable(action) else action
            rtype, rid, rattrs = resource_fn(svc, groups, body)
            allowed, policies = authz.check(actor, act, rtype, rid, rattrs)
            if not allowed:
                who = f"{actor['role']}:{actor['id']}"
                why = f"forbidden by {policies[0]}" if policies else "no policy permits it"
                svc._emit("denied", f"Cedar denied {who} → {act} on {rtype} {rid} ({why})")
                return 403, {"error": "denied", "message": f"Not allowed: {who} cannot {act} {rtype} {rid} ({why}).", "action": act, "policies": policies}
            return 200, fn(svc, actor, body, query, groups)
        except ServiceError as err:
            return err.status, err.to_dict()
        except (TypeError, ValueError, KeyError) as err:
            return 400, {"error": "bad_request", "message": str(err)}
    return 404, {"error": "not_found", "message": f"No route for {method} {path}"}


def http(event, _context):
    method = event.get("requestContext", {}).get("http", {}).get("method") or event.get("httpMethod", "GET")
    path = event.get("rawPath") or event.get("path", "/")
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8", "replace")
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        return _resp(400, {"error": "bad_json", "message": "Body must be JSON"})
    status, payload = route(method, path, body, event.get("queryStringParameters") or {}, event.get("headers") or {})
    return _resp(status, payload)


def sweep(_event, _context):
    svc = get_service()
    released = svc.release_expired()
    weather = refresh_all(svc)
    return {"released": released, "weather": weather}
