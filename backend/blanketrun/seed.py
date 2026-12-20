"""Demo data: Delhi collection points and night shelters. Names are illustrative, not real partners."""
from decimal import Decimal

from .service import ITEMS

POINTS = [
    ("P1", "Lajpat Nagar RWA hall", 28.5677, 77.2433),
    ("P2", "Karol Bagh community drop box", 28.6519, 77.1909),
    ("P3", "North Campus hostel drive", 28.6880, 77.2090),
    ("P4", "Mayur Vihar Phase 1 centre", 28.6046, 77.2930),
]

# id, name, lat, lng, tonight's minimum (fallback), needs
SHELTERS = [
    ("S1", "Kashmere Gate night shelter", 28.6670, 77.2280, 4.5, {"blanket_adult": 40, "jacket_adult": 15, "thermal": 10}),
    ("S2", "Sarai Kale Khan shelter", 28.5880, 77.2560, 5.0, {"blanket_adult": 25, "blanket_child": 20, "jacket_child": 12}),
    ("S3", "Yamuna Pushta shelter", 28.6560, 77.2420, 3.8, {"blanket_adult": 60, "thermal": 20}),
    ("S4", "Nizamuddin family shelter", 28.5900, 77.2440, 5.5, {"blanket_child": 30, "jacket_child": 20, "blanket_adult": 10}),
    ("S5", "Rohini Sector 3 shelter", 28.7040, 77.1010, 6.2, {"jacket_adult": 20, "blanket_adult": 15}),
]

BUNDLES = [
    ("B-101", "P1", "blanket_adult", 10), ("B-102", "P1", "blanket_adult", 10), ("B-103", "P1", "jacket_child", 6),
    ("B-104", "P1", "thermal", 10), ("B-201", "P2", "blanket_adult", 15), ("B-202", "P2", "jacket_adult", 8),
    ("B-203", "P2", "blanket_child", 10), ("B-301", "P3", "jacket_adult", 12), ("B-302", "P3", "blanket_adult", 10),
    ("B-303", "P3", "thermal", 8), ("B-401", "P4", "blanket_child", 12), ("B-402", "P4", "jacket_child", 8),
    ("B-403", "P4", "blanket_adult", 20), ("B-404", "P4", "blanket_child", 8),
]


def _zero():
    return {k: 0 for k in ITEMS}


def seed(table):
    with table.batch_writer() as w:
        for pid, name, lat, lng in POINTS:
            w.put_item(Item={"pk": f"POINT#{pid}", "sk": "META", "id": pid, "name": name, "lat": Decimal(str(lat)), "lng": Decimal(str(lng))})
        for sid, name, lat, lng, tmin, needs in SHELTERS:
            full = _zero()
            full.update(needs)
            w.put_item(Item={
                "pk": f"SHELTER#{sid}", "sk": "META", "id": sid, "name": name,
                "lat": Decimal(str(lat)), "lng": Decimal(str(lng)), "minTempC": Decimal(str(tmin)),
                "needs": full, "open": dict(full), "pledged": _zero(), "delivered": _zero(), "version": 0,
            })
        for bid, pid, item, qty in BUNDLES:
            w.put_item(Item={"pk": f"BUNDLE#{bid}", "sk": "META", "id": bid, "pointId": pid, "item": item, "qty": qty, "status": "available"})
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
