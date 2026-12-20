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
from blanketrun.parse import parse_rules  # noqa: E402
from blanketrun.service import ITEMS, LEASE_SECONDS, Conflict, Service  # noqa: E402


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def env():
    with mock_aws():
        ddb = boto3.resource("dynamodb")
        table = ddb.create_table(
            TableName="BlanketRun",
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}, {"AttributeName": "sk", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        seeding.seed(table)
        clock = Clock()
        yield Service(table, clock=clock, txn_lock=threading.Lock()), clock


def shelter(svc, sid):
    return next(s for s in svc.state()["shelters"] if s["id"] == sid)


def bundle(svc, bid):
    return next(b for b in svc.state()["bundles"] if b["id"] == bid)


def check_invariants(svc):
    st = svc.state()
    claims = st["claims"]
    for sh in st["shelters"]:
        for item in ITEMS:
            pledged = sum(c["qty"] for c in claims if c["shelterId"] == sh["id"] and c["item"] == item and c["status"] in ("active", "picked"))
            delivered = sum(c["qty"] for c in claims if c["shelterId"] == sh["id"] and c["item"] == item and c["status"] == "delivered")
            assert sh["pledged"][item] == pledged, (sh["id"], item)
            assert sh["delivered"][item] == delivered, (sh["id"], item)
            assert sh["open"][item] == max(0, sh["needs"][item] - pledged - delivered), (sh["id"], item)
    for b in st["bundles"]:
        holders = [c for c in claims if c["bundleId"] == b["id"] and c["status"] in ("active", "picked", "delivered")]
        assert len(holders) <= 1, b["id"]
        if b["status"] == "available":
            assert not holders
        else:
            assert holders and holders[0]["id"] == b["claimId"]


def test_claim_reserves_shelter_need(env):
    svc, _ = env
    svc.claim("B-101", "S1", "Asha")
    sh = shelter(svc, "S1")
    assert sh["open"]["blanket_adult"] == 30
    assert sh["pledged"]["blanket_adult"] == 10
    assert bundle(svc, "B-101")["holder"] == "Asha"
    check_invariants(svc)


def test_second_claim_on_same_bundle_loses_with_alternatives(env):
    svc, _ = env
    svc.claim("B-101", "S1", "Asha")
    with pytest.raises(Conflict) as err:
        svc.claim("B-101", "S3", "Vikram")
    assert err.value.code == "bundle_taken"
    assert err.value.extra["holder"] == "Asha"
    assert err.value.extra["alternatives"][0]["bundleId"] == "B-102"  # same point, same item
    assert shelter(svc, "S3")["open"]["blanket_adult"] == 60  # loser reserved nothing
    check_invariants(svc)


def test_true_concurrent_race_has_exactly_one_winner(env):
    svc, _ = env
    for _round in range(5):
        seeding.wipe(svc.table)
        seeding.seed(svc.table)
        gate = threading.Barrier(8)
        wins, losses = [], []

        def go(n):
            gate.wait()
            try:
                svc.claim("B-201", "S3", f"vol{n}")
                wins.append(n)
            except Conflict:
                losses.append(n)

        threads = [threading.Thread(target=go, args=(n,)) for n in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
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
    assert alts[0]["shelterId"] == "S3"  # coldest first
    check_invariants(svc)


def test_need_drop_mid_route_flags_newest_run_and_redirect_moves_it(env):
    svc, clock = env
    svc.claim("B-101", "S1", "Asha")
    clock.now += 60
    svc.claim("B-102", "S1", "Vikram")
    svc.pickup(_claim_id(svc, "Vikram"), "Vikram")
    out = svc.update_need("S1", "blanket_adult", 12)  # 20 pledged, now only 12 wanted
    assert [r["claimId"] for r in out["redirects"]] == [_claim_id(svc, "Vikram")]
    suggestion = out["redirects"][0]["suggestion"]
    assert suggestion["shelterId"] == "S3"  # coldest open need
    svc.accept_redirect(_claim_id(svc, "Vikram"), "Vikram")
    assert shelter(svc, "S1")["pledged"]["blanket_adult"] == 10
    assert shelter(svc, "S1")["open"]["blanket_adult"] == 2
    assert shelter(svc, "S3")["pledged"]["blanket_adult"] == 10
    svc.deliver(_claim_id(svc, "Vikram"), "Vikram")
    assert shelter(svc, "S3")["delivered"]["blanket_adult"] == 10
    check_invariants(svc)


def _claim_id(svc, volunteer):
    return next(c["id"] for c in svc.state()["claims"] if c["volunteer"] == volunteer)


def test_expired_lease_returns_bundle_to_stock(env):
    svc, clock = env
    svc.claim("B-101", "S1", "Asha")
    clock.now += LEASE_SECONDS + 1
    st = svc.state()
    assert next(b for b in st["bundles"] if b["id"] == "B-101")["status"] == "available"
    assert next(s for s in st["shelters"] if s["id"] == "S1")["open"]["blanket_adult"] == 40
    assert any(e["kind"] == "expired" for e in st["events"])
    with pytest.raises(Conflict):
        svc.pickup(_claim_id(svc, "Asha"), "Asha")
    check_invariants(svc)


def test_release_after_need_cut_does_not_inflate_open(env):
    svc, _ = env
    svc.claim("B-101", "S1", "Asha")
    svc.update_need("S1", "blanket_adult", 5)
    svc.release(_claim_id(svc, "Asha"), "Asha")
    assert shelter(svc, "S1")["open"]["blanket_adult"] == 5
    check_invariants(svc)


def test_only_holder_can_act_on_claim(env):
    svc, _ = env
    svc.claim("B-101", "S1", "Asha")
    with pytest.raises(Conflict):
        svc.pickup(_claim_id(svc, "Asha"), "Mallory")
    with pytest.raises(Conflict):
        svc.release(_claim_id(svc, "Asha"), "Mallory")


def test_random_operations_keep_books_balanced(env):
    svc, clock = env
    rng = random.Random(7)
    vols = ["Asha", "Vikram", "Neha", "Kabir"]
    for _ in range(150):
        st = svc.state()
        op = rng.random()
        try:
            if op < 0.35:
                b = rng.choice(st["bundles"])
                svc.claim(b["id"], rng.choice(st["shelters"])["id"], rng.choice(vols))
            elif op < 0.55 and st["claims"]:
                c = rng.choice(st["claims"])
                svc.pickup(c["id"], c["volunteer"])
            elif op < 0.7 and st["claims"]:
                c = rng.choice(st["claims"])
                svc.deliver(c["id"], c["volunteer"])
            elif op < 0.78 and st["claims"]:
                c = rng.choice(st["claims"])
                svc.release(c["id"], c["volunteer"])
            elif op < 0.9:
                svc.update_need(rng.choice(st["shelters"])["id"], rng.choice(list(ITEMS)), rng.randint(0, 60))
            elif op < 0.96 and st["claims"]:
                c = rng.choice(st["claims"])
                svc.accept_redirect(c["id"], c["volunteer"])
            else:
                clock.now += LEASE_SECONDS / 2
        except Conflict:
            pass
        except Exception as exc:  # bad requests such as redirecting to the same shelter
            assert exc.__class__.__name__ in ("BadRequest", "NotFound"), exc
        check_invariants(svc)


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
    assert out["items"] == items
    assert out["mode"] == mode


def test_lambda_http_entrypoint(env):
    import json
    from blanketrun import handler

    svc, _ = env
    handler.set_service(svc)
    ev = lambda m, p, b=None: {"requestContext": {"http": {"method": m}}, "rawPath": p, "body": json.dumps(b) if b else None}
    r = handler.http(ev("GET", "/api/state"), None)
    assert r["statusCode"] == 200 and len(json.loads(r["body"])["bundles"]) == 14
    r = handler.http(ev("POST", "/api/claims", {"bundleId": "B-101", "shelterId": "S1", "volunteer": "Asha"}), None)
    assert r["statusCode"] == 200
    r = handler.http(ev("POST", "/api/claims", {"bundleId": "B-101", "shelterId": "S1", "volunteer": "Vikram"}), None)
    assert r["statusCode"] == 409 and json.loads(r["body"])["error"] == "bundle_taken"
    race = handler.http(ev("POST", "/api/demo/race", {}), None)
    results = json.loads(race["body"])["results"]
    assert sorted(v["ok"] for v in results.values()) == [False, True]
    assert handler.http(ev("GET", "/api/nope"), None)["statusCode"] == 404
