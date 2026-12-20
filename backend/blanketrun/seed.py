"""Demo data: Delhi collection points, night shelters and one street report.
Names are illustrative, not real partners. Weather values are samples until the
first live refresh from Open-Meteo replaces them."""
import secrets
import time
from decimal import Decimal

from .service import ITEMS, STREET_SECONDS

POINTS = [
    ("P1", "Lajpat Nagar RWA hall", 28.5677, 77.2433),
    ("P2", "Karol Bagh community drop box", 28.6519, 77.1909),
    ("P3", "North Campus hostel drive", 28.6880, 77.2090),
    ("P4", "Mayur Vihar Phase 1 centre", 28.6046, 77.2930),
]

# id, name, lat, lng, sample tonight min, sample feels-like min, sample min visibility (m), needs
SHELTERS = [
    ("S1", "Kashmere Gate night shelter", 28.6670, 77.2280, 4.5, 2.9, 350, {"blanket_adult": 40, "jacket_adult": 15, "thermal": 10}),
    ("S2", "Sarai Kale Khan shelter", 28.5880, 77.2560, 5.0, 3.6, 800, {"blanket_adult": 25, "blanket_child": 20, "jacket_child": 12}),
    ("S3", "Yamuna Pushta shelter", 28.6560, 77.2420, 3.8, 1.9, 150, {"blanket_adult": 60, "thermal": 20}),
    ("S4", "Nizamuddin family shelter", 28.5900, 77.2440, 5.5, 4.1, 900, {"blanket_child": 30, "jacket_child": 20, "blanket_adult": 10}),
    ("S5", "Rohini Sector 3 shelter", 28.7040, 77.1010, 6.2, 5.0, 1500, {"jacket_adult": 20, "blanket_adult": 15}),
]

BUNDLES = [
    ("B-101", "P1", "blanket_adult", 10, "Mehta family"), ("B-102", "P1", "blanket_adult", 10, None),
    ("B-103", "P1", "jacket_child", 6, "St. Mary's School Class 7B"), ("B-104", "P1", "thermal", 10, None),
    ("B-201", "P2", "blanket_adult", 15, "Karol Bagh Traders Assn"), ("B-202", "P2", "jacket_adult", 8, None),
    ("B-203", "P2", "blanket_child", 10, None), ("B-301", "P3", "jacket_adult", 12, "Hansraj NSS unit"),
    ("B-302", "P3", "blanket_adult", 10, None), ("B-303", "P3", "thermal", 8, None),
    ("B-401", "P4", "blanket_child", 12, None), ("B-402", "P4", "jacket_child", 8, "Anonymous"),
    ("B-403", "P4", "blanket_adult", 20, None), ("B-404", "P4", "blanket_child", 8, None),
]

# one live street report, so the map shows what one looks like
STREET = ("X-7Q2K", "Under Kashmere Gate ISBT flyover", 28.6676, 77.2311, 3, 1, 4.4, 2.6, 300)


def _zero():
    return {k: 0 for k in ITEMS}


def _d(x):
    return Decimal(str(x))


def seed(table, now=None):
    now = time.time() if now is None else now
    with table.batch_writer() as w:
        for pid, name, lat, lng in POINTS:
            w.put_item(Item={"pk": f"POINT#{pid}", "sk": "META", "id": pid, "name": name, "lat": _d(lat), "lng": _d(lng)})
        for sid, name, lat, lng, tmin, feels, vis, needs in SHELTERS:
            full = _zero()
            full.update(needs)
            w.put_item(Item={
                "pk": f"SHELTER#{sid}", "sk": "META", "id": sid, "kind": "shelter", "name": name,
                "lat": _d(lat), "lng": _d(lng), "minTempC": _d(tmin), "feelsMinC": _d(feels), "minVisM": _d(vis),
                "needs": full, "open": dict(full), "pledged": _zero(), "delivered": _zero(), "version": 0,
                "handoffCode": f"{secrets.randbelow(10000):04d}",
            })
        sid, name, lat, lng, people, children, tmin, feels, vis = STREET
        needs = _zero()
        needs["blanket_adult"], needs["blanket_child"] = people - children, children
        w.put_item(Item={
            "pk": f"SHELTER#{sid}", "sk": "META", "id": sid, "kind": "street", "name": name,
            "lat": _d(lat), "lng": _d(lng), "minTempC": _d(tmin), "feelsMinC": _d(feels), "minVisM": _d(vis),
            "people": people, "children": children, "reportedBy": "Night patrol (demo)",
            "needs": needs, "open": dict(needs), "pledged": _zero(), "delivered": _zero(), "version": 0,
            "createdAt": int(now), "expiresAt": int(now + STREET_SECONDS), "ttl": int(now + STREET_SECONDS + 6 * 3600),
        })
        for bid, pid, item, qty, donor in BUNDLES:
            doc = {"pk": f"BUNDLE#{bid}", "sk": "META", "id": bid, "pointId": pid, "item": item, "qty": qty, "status": "available", "loggedAt": int(now)}
            if donor:
                doc["donor"] = donor
            w.put_item(Item=doc)
        w.put_item(Item={"pk": "META", "sk": "SEQ", "seq": 0})


def wipe(table):
    keys = []
    kwargs = {"ProjectionExpression": "pk, sk"}
    while True:
        page = table.scan(**kwargs)
        keys.extend(page["Items"])
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    with table.batch_writer() as w:
        for k in keys:
            w.delete_item(Key={"pk": k["pk"], "sk": k["sk"]})


def is_seeded(table):
    return "Item" in table.get_item(Key={"pk": "META", "sk": "SEQ"})
