import json
import os
import random
import threading

import boto3
import pytest
from moto import mock_aws

os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "test")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "test")

from blanketrun import seed as seeding  # noqa: E402
from blanketrun.db import TABLE_SCHEMA  # noqa: E402
from blanketrun.parse import parse_rules  # noqa: E402
from blanketrun.service import (  # noqa: E402
    ITEMS, LEASE_SECONDS, OVERDUE_SECONDS, STREET_SECONDS, BadRequest, Conflict, Service, cold_class, fog_class,
)
from blanketrun.weather import summarise  # noqa: E402


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def env():
    with mock_aws():
        table = boto3.resource("dynamodb").create_table(TableName="BlanketRun", **TABLE_SCHEMA)
        clock = Clock()
        seeding.seed(table, now=clock.now)
        yield Service(table, clock=clock, txn_lock=threading.Lock()), clock


def shelter(svc, sid):
    return next(s for s in svc.state()["shelters"] if s["id"] == sid)


def bundle(svc, bid):
    return next(b for b in svc.state()["bundles"] if b["id"] == bid)


def code(svc, sid):
    return svc._get(f"SHELTER#{sid}")["handoffCode"]


def claim_id(svc, volunteer, bundle_id=None):
    return next(c["id"] for c in svc.state()["claims"] if c["volunteer"] == volunteer and (bundle_id is None or c["bundleId"] == bundle_id))


def check_invariants(svc):
    snap = svc.snapshot()
    claims = snap["claims"]
    for sh in snap["shelters"]:
        for item in ITEMS:
            pledged = sum(int(c["qty"]) for c in claims if c["shelterId"] == sh["id"] and c["item"] == item and c["status"] in ("active", "picked"))
            delivered = sum(int(c["qty"]) for c in claims if c["shelterId"] == sh["id"] and c["item"] == item and c["status"] == "delivered")
            assert int(sh["pledged"][item]) == pledged, (sh["id"], item)
            assert int(sh["delivered"][item]) == delivered, (sh["id"], item)
            assert int(sh["open"][item]) == max(0, int(sh["needs"][item]) - pledged - delivered), (sh["id"], item)
    for b in snap["bundles"]:
        holders = [c for c in claims if c["bundleId"] == b["id"] and c["status"] in ("active", "picked", "delivered")]
        assert len(holders) <= 1, b["id"]
        if b["status"] == "available":
            assert not holders
        else:
            assert holders and holders[0]["id"] == b["claimId"]


# ---------- single claims and conflicts ----------

def test_claim_reserves_shelter_need(env):
    svc, _ = env
    svc.claim("B-101", "S1", "Asha")
    sh = shelter(svc, "S1")
    assert sh["open"]["blanket_adult"] == 30 and sh["pledged"]["blanket_adult"] == 10
    assert bundle(svc, "B-101")["holder"] == "Asha"
    check_invariants(svc)


def test_second_claim_on_same_bundle_loses_with_alternatives(env):
    svc, _ = env
    svc.claim("B-101", "S1", "Asha")
    with pytest.raises(Conflict) as err:
        svc.claim("B-101", "S3", "Vikram")
    assert err.value.code == "bundle_taken" and err.value.extra["holder"] == "Asha"
    assert err.value.extra["alternatives"][0]["bundleId"] == "B-102"  # same point, same item
    assert shelter(svc, "S3")["open"]["blanket_adult"] == 60  # loser reserved nothing
    check_invariants(svc)


def test_true_concurrent_race_has_exactly_one_winner(env):
    svc, clock = env
    for _round in range(5):
        seeding.wipe(svc.raw_table)
        seeding.seed(svc.raw_table, now=clock.now)
        gate = threading.Barrier(8)
        wins, losses, errors = [], [], []

        def go(n):
            gate.wait()
            try:
                svc.claim("B-201", "S3", f"vol{n}")
                wins.append(n)
            except Conflict:
                losses.append(n)
            except Exception as exc:  # surface anything unexpected instead of hiding it
                errors.append(repr(exc))

        threads = [threading.Thread(target=go, args=(n,)) for n in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert not errors, errors
        assert len(wins) == 1 and len(losses) == 7
        check_invariants(svc)


def test_shelter_cannot_be_over_pledged(env):
    svc, _ = env
    svc.update_need("S5", "blanket_adult", 12)
    svc.claim("B-302", "S5", "Asha")  # 10 of 12
    with pytest.raises(Conflict) as err:
        svc.claim("B-101", "S5", "Vikram")  # 10 more would overshoot
    assert err.value.code == "shelter_covered"
    alts = err.value.extra["alternatives"]
    assert alts and "S5" not in {a["shelterId"] for a in alts}
    check_invariants(svc)


def test_need_drop_mid_route_flags_newest_run_and_redirect_moves_it(env):
    svc, clock = env
    svc.claim("B-101", "S1", "Asha")
    clock.now += 60
    svc.claim("B-102", "S1", "Vikram")
    svc.pickup(claim_id(svc, "Vikram"), "Vikram")
    out = svc.update_need("S1", "blanket_adult", 12)  # 20 pledged, now only 12 wanted
    assert [r["claimId"] for r in out["redirects"]] == [claim_id(svc, "Vikram")]
    assert out["redirects"][0]["suggestion"]["shelterId"] == "S3"  # coldest open need
    svc.accept_redirect(claim_id(svc, "Vikram"), "Vikram")
    assert shelter(svc, "S1")["pledged"]["blanket_adult"] == 10
    assert shelter(svc, "S1")["open"]["blanket_adult"] == 2
    assert shelter(svc, "S3")["pledged"]["blanket_adult"] == 10
    svc.deliver(claim_id(svc, "Vikram"), "Vikram", code(svc, "S3"))
    assert shelter(svc, "S3")["delivered"]["blanket_adult"] == 10
    check_invariants(svc)


def test_expired_lease_returns_bundle_to_stock(env):
    svc, clock = env
    svc.claim("B-101", "S1", "Asha")
    clock.now += LEASE_SECONDS + 1
    st = svc.state()
    assert next(b for b in st["bundles"] if b["id"] == "B-101")["status"] == "available"
    assert next(s for s in st["shelters"] if s["id"] == "S1")["open"]["blanket_adult"] == 40
    assert any(e["kind"] == "expired" for e in st["events"])
    with pytest.raises(Conflict):
        svc.pickup(claim_id(svc, "Asha"), "Asha")
    check_invariants(svc)


def test_release_after_need_cut_does_not_inflate_open(env):
    svc, _ = env
    svc.claim("B-101", "S1", "Asha")
    svc.update_need("S1", "blanket_adult", 5)
    svc.release(claim_id(svc, "Asha"), "Asha")
    assert shelter(svc, "S1")["open"]["blanket_adult"] == 5
    check_invariants(svc)


def test_only_holder_can_act_on_claim(env):
    svc, _ = env
    svc.claim("B-101", "S1", "Asha")
    with pytest.raises(Conflict):
        svc.pickup(claim_id(svc, "Asha"), "Mallory")
    with pytest.raises(Conflict):
        svc.release(claim_id(svc, "Asha"), "Mallory")


# ---------- runs ----------

def test_plan_run_fits_vehicle_and_prefers_cold(env):
    svc, _ = env
    plan = svc.plan_run("scooter", point_id="P1")
    assert plan["legs"] and plan["load"] <= 20 and len(plan["stops"]) <= 3
    car = svc.plan_run("car", point_id="P4")
    assert car["load"] > plan["load"] and car["load"] <= 60
    for leg in car["legs"]:
        assert shelter(svc, leg["shelterId"])["open"][leg["item"]] >= leg["qty"]


def test_claim_run_is_all_or_nothing(env):
    svc, _ = env
    plan = svc.plan_run("car", point_id="P4")
    legs = [{"bundleId": l["bundleId"], "shelterId": l["shelterId"]} for l in plan["legs"]]
    assert len(legs) >= 2
    taken = legs[-1]["bundleId"]
    svc.claim(taken, legs[-1]["shelterId"], "Neha")  # someone grabs one bundle first
    before = {s["id"]: dict(s["open"]) for s in svc.state()["shelters"]}
    with pytest.raises(Conflict) as err:
        svc.claim_run("Kabir", "car", legs)
    assert err.value.code == "bundle_taken" and err.value.extra["failedBundle"] == taken
    after = {s["id"]: dict(s["open"]) for s in svc.state()["shelters"]}
    assert before == after  # nothing reserved
    assert all(bundle(svc, l["bundleId"])["status"] == "available" for l in legs[:-1])
    check_invariants(svc)


def test_claim_run_merges_same_shelter_item_and_respects_capacity(env):
    svc, _ = env
    legs = [{"bundleId": "B-101", "shelterId": "S3"}, {"bundleId": "B-102", "shelterId": "S3"}]
    out = svc.claim_run("Asha", "scooter", legs)
    assert len(out["claimIds"]) == 2
    assert shelter(svc, "S3")["pledged"]["blanket_adult"] == 20
    with pytest.raises(BadRequest):
        svc.claim_run("Asha", "foot", [{"bundleId": "B-403", "shelterId": "S3"}])  # 20 items on foot
    check_invariants(svc)


# ---------- handoff codes ----------

def test_delivery_needs_the_shelters_code(env):
    svc, _ = env
    svc.claim("B-101", "S1", "Asha")
    cid = claim_id(svc, "Asha")
    svc.pickup(cid, "Asha")
    with pytest.raises(BadRequest):
        svc.deliver(cid, "Asha")
    wrong = "0000" if code(svc, "S1") != "0000" else "1111"
    with pytest.raises(Conflict) as err:
        svc.deliver(cid, "Asha", wrong)
    assert err.value.code == "wrong_code"
    assert shelter(svc, "S1")["delivered"]["blanket_adult"] == 0
    assert svc.deliver(cid, "Asha", code(svc, "S1"))["verified"] is True
    assert shelter(svc, "S1")["delivered"]["blanket_adult"] == 10
    check_invariants(svc)


# ---------- street reports ----------

def test_street_report_needs_match_the_people(env):
    svc, _ = env
    spot = svc.report_street("Neha", 28.64, 77.22, people=4, children=1, landmark="Outside Hanuman Mandir")["spotId"]
    sh = shelter(svc, spot)
    assert sh["kind"] == "street" and sh["needs"]["blanket_adult"] == 3 and sh["needs"]["blanket_child"] == 1
    with pytest.raises(Conflict) as err:
        svc.claim("B-101", spot, "Asha")  # 10 blankets for 3 adults would be waste: covered
    assert err.value.code == "shelter_covered"
    with pytest.raises(BadRequest):
        svc.report_street("Neha", 51.5, -0.12, people=2)  # outside India


def test_street_report_claims_and_expiry(env):
    svc, clock = env
    spot = svc.report_street("Neha", 28.64, 77.22, people=12, children=0, landmark="Outside Hanuman Mandir")["spotId"]
    svc.claim("B-101", spot, "Asha")
    cid = claim_id(svc, "Asha")
    svc.pickup(cid, "Asha")
    clock.now += STREET_SECONDS + 10
    assert any(s["id"] == spot for s in svc.state()["shelters"])  # someone is on the way: keep it
    assert svc.deliver(cid, "Asha")["verified"] is False  # street handover has no caretaker code
    assert not any(s["id"] == spot for s in svc.state()["shelters"])  # stale and served: hidden
    with pytest.raises(Conflict):
        svc.claim("B-102", spot, "Vikram")
    check_invariants(svc)


# ---------- live tracking and safety ----------

def test_location_updates_bump_seq_and_overdue_flags(env):
    svc, clock = env
    svc.claim("B-101", "S1", "Asha")
    cid = claim_id(svc, "Asha")
    svc.pickup(cid, "Asha")
    before = svc.seq()
    svc.update_location(cid, "Asha", 28.60, 77.25)
    assert svc.seq() == before + 1
    with pytest.raises(Conflict):
        svc.update_location(cid, "Mallory", 28.6, 77.2)
    clock.now += OVERDUE_SECONDS + 5
    assert next(c for c in svc.state()["claims"] if c["id"] == cid)["overdue"] is True
    svc.check_in(cid, "Asha")
    assert next(c for c in svc.state()["claims"] if c["id"] == cid)["overdue"] is False


def test_track_shows_a_donors_bundle_journey(env):
    svc, _ = env
    svc.claim("B-101", "S3", "Asha")
    cid = claim_id(svc, "Asha")
    svc.pickup(cid, "Asha")
    svc.deliver(cid, "Asha", code(svc, "S3"))
    t = svc.track("B-101")
    assert t["bundle"]["donor"] == "Mehta family"
    assert t["target"]["name"] == "Yamuna Pushta shelter" and t["verified"] is True
    assert [e["kind"] for e in t["timeline"]] == ["claim", "pickup", "deliver"]


def test_digest_is_whatsapp_ready(env):
    svc, _ = env
    text = svc.digest("http://localhost:8787")["text"]
    assert "Blanket Run update" in text and "Yamuna Pushta" in text and "http://localhost:8787" in text


# ---------- weather ----------

def test_weather_summary_and_classes():
    import datetime as dt

    hourly = {
        "time": ["2026-12-20T21:00", "2026-12-21T03:00", "2026-12-21T06:00", "2026-12-21T12:00"],
        "temperature_2m": [7.0, 4.2, 3.9, 14.0],
        "apparent_temperature": [5.0, 2.0, 1.5, 13.0],
        "visibility": [2400, 900, 180, 5000],
    }
    now = dt.datetime(2026, 12, 20, 20, 30, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30))).timestamp()
    w = summarise(hourly, now=now)
    assert w == {"minTempC": 3.9, "feelsMinC": 1.5, "minVisM": 180}  # noon tomorrow is not tonight
    assert cold_class(3.9) == "cold-wave level" and cold_class(1.8) == "severe cold-wave level"
    assert fog_class(180) == "dense fog" and fog_class(40) == "very dense fog" and fog_class(5000) is None


# ---------- property test ----------

def test_random_operations_keep_books_balanced(env):
    svc, clock = env
    rng = random.Random(7)
    vols = ["Asha", "Vikram", "Neha", "Kabir"]
    for _ in range(150):
        st = svc.state()
        op = rng.random()
        try:
            if op < 0.25:
                b = rng.choice(st["bundles"])
                svc.claim(b["id"], rng.choice(st["shelters"])["id"], rng.choice(vols))
            elif op < 0.35:
                plan = svc.plan_run(rng.choice(["scooter", "auto", "car"]), point_id=rng.choice(["P1", "P2", "P3", "P4"]))
                if plan.get("legs"):
                    svc.claim_run(rng.choice(vols), plan["vehicle"], [{"bundleId": l["bundleId"], "shelterId": l["shelterId"]} for l in plan["legs"]])
            elif op < 0.5 and st["claims"]:
                c = rng.choice(st["claims"])
                svc.pickup(c["id"], c["volunteer"])
            elif op < 0.62 and st["claims"]:
                c = rng.choice(st["claims"])
                svc.deliver(c["id"], c["volunteer"], svc._get(f"SHELTER#{c['shelterId']}").get("handoffCode"))
            elif op < 0.7 and st["claims"]:
                c = rng.choice(st["claims"])
                svc.release(c["id"], c["volunteer"])
            elif op < 0.82:
                svc.update_need(rng.choice(st["shelters"])["id"], rng.choice(list(ITEMS)), rng.randint(0, 60))
            elif op < 0.9 and st["claims"]:
                c = rng.choice(st["claims"])
                svc.accept_redirect(c["id"], c["volunteer"])
            elif op < 0.94:
                svc.report_street("Neha", 28.6 + rng.random() / 10, 77.2 + rng.random() / 10, rng.randint(1, 8))
            else:
                clock.now += LEASE_SECONDS / 2
        except Conflict:
            pass
        except Exception as exc:  # bad requests such as redirecting to the same shelter
            assert exc.__class__.__name__ in ("BadRequest", "NotFound"), exc
        check_invariants(svc)


# ---------- parser ----------

@pytest.mark.parametrize(
    "text,items,mode",
    [
        ("Need 30 kambal for bachon tonight", {"blanket_child": 30}, "add"),
        ("please send 20 blankets and 10 sweaters", {"blanket_adult": 20, "jacket_adult": 10}, "add"),
        ("ab sirf 5 jacket chahiye", {"jacket_adult": 5}, "set"),
        ("bees razai aur das thermal", {"blanket_adult": 20, "thermal": 10}, "add"),
        ("12 kids jackets", {"jacket_child": 12}, "add"),
        ("aaj raat 30 kambal chahiye bachon ke liye aur 10 sweater", {"blanket_child": 30, "jacket_adult": 10}, "add"),
    ],
)
def test_rules_parser(text, items, mode):
    out = parse_rules(text)
    assert out["items"] == items and out["mode"] == mode


# ---------- the Lambda entry point, with Cedar in front ----------

def _ev(method, path, body=None, actor=None):
    headers = {"x-actor": actor} if actor else {}
    return {"requestContext": {"http": {"method": method}}, "rawPath": path, "headers": headers, "body": json.dumps(body) if body else None}


def test_lambda_http_entrypoint_with_cedar(env):
    from blanketrun import handler

    svc, _ = env
    handler.set_service(svc)
    r = handler.http(_ev("GET", "/api/state", actor="volunteer:Asha"), None)
    body = json.loads(r["body"])
    assert r["statusCode"] == 200 and len(body["bundles"]) == 14
    assert all("handoffCode" not in s for s in body["shelters"])  # drivers never see codes
    caretaker = json.loads(handler.http(_ev("GET", "/api/state", actor="shelter:S2"), None)["body"])
    assert [s["id"] for s in caretaker["shelters"] if "handoffCode" in s] == ["S2"]
    r = handler.http(_ev("POST", "/api/claims", {"bundleId": "B-101", "shelterId": "S1"}, "volunteer:Asha"), None)
    assert r["statusCode"] == 200
    r = handler.http(_ev("POST", "/api/claims", {"bundleId": "B-101", "shelterId": "S1"}, "volunteer:Vikram"), None)
    assert r["statusCode"] == 409 and json.loads(r["body"])["error"] == "bundle_taken"
    cid = claim_id(svc, "Asha")
    r = handler.http(_ev("POST", f"/api/claims/{cid}/pickup", {}, "volunteer:Vikram"), None)
    assert r["statusCode"] == 403  # Cedar: not your run
    r = handler.http(_ev("POST", "/api/shelters/S1/needs", {"item": "thermal", "need": 99}, "shelter:S2"), None)
    assert r["statusCode"] == 403 and json.loads(r["body"])["error"] == "denied"
    assert any(e["kind"] == "denied" for e in svc.state()["events"])
    r = handler.http(_ev("POST", "/api/shelters/S2/needs", {"item": "thermal", "need": 9}, "shelter:S2"), None)
    assert r["statusCode"] == 200
    r = handler.http(_ev("POST", "/api/demo/race", {}, "volunteer:Asha"), None)
    assert r["statusCode"] == 403  # only coordinators run demos
    race = json.loads(handler.http(_ev("POST", "/api/demo/race", {}, "coordinator:hq"), None)["body"])
    assert sorted(v["ok"] for v in race["results"].values()) == [False, True]
    r = handler.http(_ev("GET", "/api/track/B-101"), None)  # public, no actor
    assert r["statusCode"] == 200
    assert handler.http(_ev("GET", "/api/nope"), None)["statusCode"] == 404


# ---------- optional: the same service against a real local DynamoDB ----------
# Runs against whichever is up: LocalStack (docker compose up -d) on :4566 and/or
# Amazon DynamoDB local (scripts/dynamodb-local) on :8000. Skipped when neither is running.

def _reachable(endpoint):
    try:
        client = boto3.client(
            "dynamodb", endpoint_url=endpoint, region_name="ap-south-1", aws_access_key_id="test", aws_secret_access_key="test",
            config=__import__("botocore.config", fromlist=["Config"]).Config(connect_timeout=1, read_timeout=3, retries={"max_attempts": 0}),
        )
        client.list_tables(Limit=1)
        return True
    except Exception:
        return False


REAL_DYNAMODB = [
    pytest.param("http://localhost:4566", id="localstack",
                 marks=pytest.mark.skipif(not _reachable("http://localhost:4566"), reason="LocalStack is not running")),
    pytest.param("http://localhost:8000", id="dynamodb-local",
                 marks=pytest.mark.skipif(not _reachable("http://localhost:8000"), reason="DynamoDB local is not running")),
]


@pytest.fixture
def real_svc(request):
    import uuid

    from blanketrun.db import ensure_table

    ddb = boto3.resource("dynamodb", endpoint_url=request.param, aws_access_key_id="test", aws_secret_access_key="test", region_name="ap-south-1")
    table = ensure_table(ddb, "BlanketRunTest" + uuid.uuid4().hex[:6])
    seeding.seed(table)
    try:
        yield Service(table)  # no lock: a real DynamoDB serialises conflicting transactions itself
    finally:
        table.delete()


def _race(n, fn):
    gate = threading.Barrier(n)
    wins, losses, errors = [], [], []

    def go(i):
        gate.wait()
        try:
            fn(i)
            wins.append(i)
        except Conflict:
            losses.append(i)
        except Exception as exc:
            errors.append(repr(exc))

    threads = [threading.Thread(target=go, args=(i,)) for i in range(n)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors, errors
    return wins, losses


@pytest.mark.parametrize("real_svc", REAL_DYNAMODB, indirect=True)
def test_real_dynamodb_race_runs_and_codes(real_svc):
    svc = real_svc
    # six volunteers, one bundle, same instant: exactly one wins
    wins, losses = _race(6, lambda i: svc.claim("B-201", "S3", f"vol{i}"))
    assert len(wins) == 1 and len(losses) == 5
    check_invariants(svc)

    # two drivers claim overlapping whole runs at the same instant: one run, all or nothing
    plan = svc.plan_run("car", point_id="P4")
    legs = [{"bundleId": l["bundleId"], "shelterId": l["shelterId"]} for l in plan["legs"]]
    assert len(legs) >= 2
    wins, losses = _race(2, lambda i: svc.claim_run(f"driver{i}", "car", legs))
    assert len(wins) == 1 and len(losses) == 1
    winner = f"driver{wins[0]}"
    held = [c for c in svc.snapshot()["claims"] if c["volunteer"] == winner and c["status"] == "active"]
    assert len(held) == len(legs)
    check_invariants(svc)

    # delivery is confirmed only with the shelter's code, inside the transaction
    c = next(x for x in held if shelter(svc, x["shelterId"]).get("kind", "shelter") != "street")
    svc.pickup(c["id"], winner)
    target = shelter(svc, c["shelterId"])
    with pytest.raises(Conflict):
        svc.deliver(c["id"], winner, "0000" if target["handoffCode"] != "0000" else "1111")
    assert bundle(svc, c["bundleId"])["status"] == "picked"
    svc.deliver(c["id"], winner, target["handoffCode"])
    assert bundle(svc, c["bundleId"])["status"] == "delivered"
    check_invariants(svc)
