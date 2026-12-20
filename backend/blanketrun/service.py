"""Blanket Run core: stock, claims, runs, shelter needs, street reports and redirects
on one DynamoDB table.

Every change that can race is either a DynamoDB transaction with conditions, or a
read-compute-write guarded by a shelter `version` attribute. The service never
trusts what it read a moment ago.
"""
import contextlib
import math
import os
import secrets
import threading
import time
import uuid
from collections import defaultdict
from decimal import Decimal

from botocore.exceptions import ClientError

ITEMS = {
    "blanket_adult": "Adult blanket",
    "blanket_child": "Child blanket",
    "jacket_adult": "Adult jacket",
    "jacket_child": "Child jacket",
    "thermal": "Thermal set",
}
# capacity in items, typical night-time city speed in km/h (estimates, shown as such in the UI)
VEHICLES = {
    "foot": {"label": "On foot", "capacity": 6, "kmh": 4.5},
    "cycle": {"label": "Cycle", "capacity": 10, "kmh": 12},
    "scooter": {"label": "Scooter", "capacity": 20, "kmh": 20},
    "auto": {"label": "Auto-rickshaw", "capacity": 40, "kmh": 18},
    "car": {"label": "Car", "capacity": 60, "kmh": 22},
}
ROAD_FACTOR = 1.35          # straight-line km to rough road km
STOP_MINUTES = 5            # handling time per stop
LEASE_SECONDS = int(os.environ.get("LEASE_SECONDS", str(45 * 60)))
STREET_SECONDS = int(os.environ.get("STREET_SECONDS", str(3 * 3600)))   # people move; reports go stale
OVERDUE_SECONDS = int(os.environ.get("OVERDUE_SECONDS", str(40 * 60)))  # picked up, then silence
EVENT_TTL_SECONDS = 7 * 24 * 3600
MAX_RETRIES = 6
MAX_STOPS = 3


class ServiceError(Exception):
    status = 400

    def __init__(self, code, message, **extra):
        super().__init__(message)
        self.code = code
        self.message = message
        self.extra = extra

    def to_dict(self):
        return {"error": self.code, "message": self.message, **self.extra}


class BadRequest(ServiceError):
    status = 400


class NotFound(ServiceError):
    status = 404


class Conflict(ServiceError):
    status = 409


def plain(value):
    """Turn DynamoDB Decimals into int/float, recursively."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    return value


def dec(x, places=6):
    return Decimal(str(round(float(x), places)))


def km_between(a_lat, a_lng, b_lat, b_lng):
    r = 6371.0
    p1, p2 = math.radians(float(a_lat)), math.radians(float(b_lat))
    dp = p2 - p1
    dl = math.radians(float(b_lng) - float(a_lng))
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def km(a, b):
    return km_between(a["lat"], a["lng"], b["lat"], b["lng"])


def coldness(target):
    """1.0 on a mild night, rising as tonight's feels-like minimum drops below 15 C.
    People sleeping outside count 1.5x: a shelter at least has walls."""
    t = target.get("feelsMinC")
    if t is None:
        t = target.get("minTempC")
    base = 1.0 if t is None else 1.0 + max(0.0, 15.0 - float(t)) / 5.0
    return base * (1.5 if target.get("kind") == "street" else 1.0)


def urgency(target):
    open_total = sum(int(v) for v in target.get("open", {}).values())
    return round(open_total * coldness(target), 1)


def cold_class(min_temp_c):
    """IMD's absolute thresholds for plains stations (actual minimum temperature)."""
    if min_temp_c is None:
        return None
    t = float(min_temp_c)
    if t <= 2:
        return "severe cold-wave level"
    if t <= 4:
        return "cold-wave level"
    if t <= 10:
        return "cold night"
    return None


def fog_class(min_vis_m):
    """IMD fog categories by visibility."""
    if min_vis_m is None:
        return None
    v = float(min_vis_m)
    if v < 50:
        return "very dense fog"
    if v < 200:
        return "dense fog"
    if v < 500:
        return "moderate fog"
    if v < 1000:
        return "shallow fog"
    return None


class _Serialised:
    """Local-emulator only: moto's in-memory store is not thread-safe, so every call
    goes through one lock. Real DynamoDB (and LocalStack) need none of this."""

    def __init__(self, target, lock):
        self._target, self._lock = target, lock

    def __getattr__(self, name):
        attr = getattr(self._target, name)
        if not callable(attr):
            return attr

        def call(*args, **kwargs):
            with self._lock:
                return attr(*args, **kwargs)

        return call


class Service:
    def __init__(self, table, clock=time.time, txn_lock=None):
        self.name = table.name
        self.clock = clock
        self.raw_table = table
        if txn_lock is not None:  # in-memory emulator mode
            lock = threading.RLock()
            self.client = _Serialised(table.meta.client, lock)
            self.table = _Serialised(table, lock)
        else:
            self.client = table.meta.client
            self.table = table
        self.txn_lock = contextlib.nullcontext()

    # ---------- low-level helpers ----------

    def _key(self, pk):
        return {"pk": pk, "sk": "META"}

    def _get(self, pk):
        return self.table.get_item(Key=self._key(pk), ConsistentRead=True).get("Item")

    def _transact(self, items):
        for it in items:
            next(iter(it.values()))["TableName"] = self.name
        with self.txn_lock:
            self.client.transact_write_items(TransactItems=items)

    def _scan_all(self):
        items, kwargs = [], {"ConsistentRead": True}
        while True:
            page = self.table.scan(**kwargs)
            items.extend(page.get("Items", []))
            if "LastEvaluatedKey" not in page:
                return items
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def _bump(self):
        """Tell live clients something changed, without writing a ledger entry."""
        return int(
            self.table.update_item(
                Key={"pk": "META", "sk": "SEQ"},
                UpdateExpression="ADD seq :one",
                ExpressionAttributeValues={":one": 1},
                ReturnValues="UPDATED_NEW",
            )["Attributes"]["seq"]
        )

    def _emit(self, kind, message, **data):
        seq = self._bump()
        now = self.clock()
        self.table.put_item(
            Item={
                "pk": "EVT",
                "sk": f"{seq:010d}",
                "kind": kind,
                "message": message,
                "data": {k: v for k, v in data.items() if v is not None},
                "at": int(now),
                "ttl": int(now + EVENT_TTL_SECONDS),
            }
        )
        return seq

    def seq(self):
        item = self.table.get_item(Key={"pk": "META", "sk": "SEQ"}, ConsistentRead=True).get("Item")
        return int(item["seq"]) if item else 0

    @staticmethod
    def _cancel_codes(err):
        return [r.get("Code", "None") for r in err.response.get("CancellationReasons", [])]

    def _shelter(self, shelter_id):
        sh = self._get(f"SHELTER#{shelter_id}")
        if not sh:
            raise NotFound("no_shelter", f"Shelter {shelter_id} does not exist")
        return sh

    def _claim(self, claim_id):
        c = self._get(f"CLAIM#{claim_id}")
        if not c:
            raise NotFound("no_claim", f"Claim {claim_id} does not exist")
        return c

    @staticmethod
    def _open_for(sh, item, pledged, delivered):
        return max(0, int(sh["needs"][item]) - pledged - delivered)

    def _expired(self, target, now=None):
        now = self.clock() if now is None else now
        return target.get("kind") == "street" and int(target.get("expiresAt", now + 1)) < now

    @staticmethod
    def _clean_name(volunteer):
        volunteer = (volunteer or "").strip()[:40]
        if not volunteer:
            raise BadRequest("no_volunteer", "Tell us who you are first")
        return volunteer

    # ---------- reads ----------

    def snapshot(self):
        out = {"points": [], "bundles": [], "shelters": [], "claims": [], "runs": [], "events": []}
        for it in self._scan_all():
            pk = it["pk"]
            if pk.startswith("POINT#"):
                out["points"].append(it)
            elif pk.startswith("BUNDLE#"):
                out["bundles"].append(it)
            elif pk.startswith("SHELTER#"):
                out["shelters"].append(it)
            elif pk.startswith("CLAIM#"):
                out["claims"].append(it)
            elif pk.startswith("RUN#"):
                out["runs"].append(it)
            elif pk == "EVT":
                out["events"].append(it)
        return out

    def state(self, since=None):
        seq = self.seq()
        if since is not None and str(since).isdigit() and int(since) == seq:
            return {"seq": seq, "unchanged": True}
        if self.release_expired():
            return self.state()
        now = self.clock()
        snap = self.snapshot()
        live = {c["shelterId"] for c in snap["claims"] if c["status"] in ("active", "picked")}
        shelters = []
        for sh in snap["shelters"]:
            if self._expired(sh, now) and sh["id"] not in live:
                continue  # stale street report with nobody on the way: drop it
            sh = dict(sh)
            sh["coldClass"] = cold_class(sh.get("minTempC"))
            sh["fogClass"] = fog_class(sh.get("minVisM"))
            sh["urgency"] = urgency(sh)
            sh["expired"] = self._expired(sh, now)
            shelters.append(sh)
        for c in snap["claims"]:
            if c["status"] == "picked":
                last = max(int(c.get("lastSeen", 0)), int(c.get("pickedAt", 0)))
                c["overdue"] = now - last > OVERDUE_SECONDS
        events = sorted(snap["events"], key=lambda e: e["sk"], reverse=True)[:80]
        shelters.sort(key=lambda s: s["urgency"], reverse=True)
        return plain({
            "seq": seq, "points": snap["points"], "bundles": snap["bundles"], "shelters": shelters,
            "claims": snap["claims"], "runs": snap["runs"], "events": events,
            "serverTime": int(now), "leaseSeconds": LEASE_SECONDS, "overdueSeconds": OVERDUE_SECONDS,
            "vehicles": VEHICLES, "items": ITEMS,
        })

    def alternatives_for_bundle(self, bundle, limit=3):
        snap = self.snapshot()
        points = {p["id"]: p for p in snap["points"]}
        origin = points.get(bundle["pointId"], {"lat": 0, "lng": 0})
        options = []
        for it in snap["bundles"]:
            if it["status"] == "available" and it["item"] == bundle["item"] and it["id"] != bundle["id"]:
                p = points.get(it["pointId"], origin)
                options.append({"bundleId": it["id"], "pointId": it["pointId"], "pointName": p.get("name"), "qty": int(it["qty"]), "km": round(km(origin, p), 1)})
        options.sort(key=lambda o: o["km"])
        return options[:limit]

    def shelters_needing(self, item, qty, exclude=None, limit=3):
        now = self.clock()
        out = []
        for it in self.snapshot()["shelters"]:
            if it["id"] != exclude and not self._expired(it, now) and int(it["open"].get(item, 0)) >= qty:
                out.append({"shelterId": it["id"], "name": it["name"], "kind": it.get("kind", "shelter"), "open": int(it["open"][item]), "minTempC": plain(it.get("minTempC")), "feelsMinC": plain(it.get("feelsMinC")), "urgency": urgency(it)})
        out.sort(key=lambda s: s["urgency"], reverse=True)
        return out[:limit]

    def track(self, bundle_id):
        """A donor's view: where did this bundle go?"""
        snap = self.snapshot()
        bundle = next((b for b in snap["bundles"] if b["id"] == bundle_id), None)
        if not bundle:
            raise NotFound("no_bundle", f"Bundle {bundle_id} does not exist")
        claim_ids = {c["id"] for c in snap["claims"] if c["bundleId"] == bundle_id}
        events = [
            e for e in snap["events"]
            if e.get("data", {}).get("bundleId") == bundle_id or e.get("data", {}).get("claimId") in claim_ids
        ]
        events.sort(key=lambda e: e["sk"])
        point = next((p for p in snap["points"] if p["id"] == bundle["pointId"]), {})
        target = next((s for s in snap["shelters"] if s["id"] == bundle.get("shelterId")), None)
        delivered = next((c for c in snap["claims"] if c["bundleId"] == bundle_id and c["status"] == "delivered"), None)
        if delivered and not target:
            target = next((s for s in snap["shelters"] if s["id"] == delivered["shelterId"]), None)
        public_target = None
        if target:
            public_target = {k: target.get(k) for k in ("id", "name", "kind", "minTempC", "feelsMinC")}
            public_target["coldClass"] = cold_class(target.get("minTempC"))
        return plain({
            "bundle": {k: bundle.get(k) for k in ("id", "item", "qty", "status", "donor", "pointId")},
            "point": {"name": point.get("name")}, "target": public_target,
            "verified": bool(delivered and delivered.get("verified")),
            "timeline": [{"at": e["at"], "kind": e["kind"], "message": e["message"]} for e in events],
        })

    def digest(self, base_url=""):
        """WhatsApp-ready update for the volunteer group. Deterministic, no AI needed."""
        st = self.state()
        when = time.strftime("%I:%M %p", time.localtime(st["serverTime"])).lstrip("0")
        lines = [f"🧣 *Blanket Run update* · {when}"]
        needy = [s for s in st["shelters"] if s["urgency"] > 0 and not s.get("expired")]
        if needy:
            lines.append("")
            lines.append("*Coldest unmet needs*")
            for s in needy[:4]:
                gaps = ", ".join(f"{q} {ITEMS[k].lower()}" for k, q in s["open"].items() if q > 0)
                temp = s.get("feelsMinC", s.get("minTempC"))
                tag = f" ({s['coldClass']})" if s.get("coldClass") else ""
                where = "🛏️ street" if s.get("kind") == "street" else "🏠"
                lines.append(f"{where} {s['name']}: feels {temp}°C{tag}, needs {gaps}")
        avail = [b for b in st["bundles"] if b["status"] == "available"]
        if avail:
            pts = {p["id"]: p["name"] for p in st["points"]}
            lines.append("")
            lines.append(f"*Waiting for a driver:* {len(avail)} bundles, {sum(b['qty'] for b in avail)} items")
            by_point = defaultdict(int)
            for b in avail:
                by_point[b["pointId"]] += b["qty"]
            for pid, q in sorted(by_point.items(), key=lambda kv: -kv[1])[:4]:
                lines.append(f"📦 {pts.get(pid, pid)}: {q} items")
        trips = {c.get("runId") or c["id"] for c in st["claims"] if c["status"] in ("active", "picked")}
        delivered = sum(sum(s["delivered"].values()) for s in st["shelters"])
        lines.append("")
        lines.append(f"🚗 On the road: {len(trips)} run{'s' if len(trips) != 1 else ''} · ✅ Delivered tonight: {delivered} items")
        for level in ("very dense fog", "dense fog", "moderate fog"):
            near = [s["name"] for s in st["shelters"] if s.get("fogClass") == level and not s.get("expired")]
            if near:
                lines.append(f"🌫️ Ride slow: {level} expected near {', '.join(near[:2])} tonight")
                break
        lines.append("")
        lines.append(f"Claim a run (no double trips): {base_url or 'open Blanket Run'}")
        return {"text": "\n".join(lines)}

    # ---------- intake ----------

    def add_bundle(self, point_id, item, qty, donor=None):
        if item not in ITEMS:
            raise BadRequest("bad_item", f"Unknown item {item}")
        qty = int(qty)
        if qty <= 0 or qty > 500:
            raise BadRequest("bad_qty", "Quantity must be between 1 and 500")
        point = self._get(f"POINT#{point_id}")
        if not point:
            raise NotFound("no_point", f"Collection point {point_id} does not exist")
        bundle_id = "B-" + uuid.uuid4().hex[:5].upper()
        item_doc = {"pk": f"BUNDLE#{bundle_id}", "sk": "META", "id": bundle_id, "pointId": point_id, "item": item, "qty": qty, "status": "available", "loggedAt": int(self.clock())}
        donor = (donor or "").strip()[:40]
        if donor:
            item_doc["donor"] = donor
        self.table.put_item(Item=item_doc, ConditionExpression="attribute_not_exists(pk)")
        by = f" from {donor}" if donor else ""
        self._emit("intake", f"{qty} x {ITEMS[item]}{by} logged at {point['name']} as {bundle_id}", bundleId=bundle_id)
        return {"bundleId": bundle_id}

    # ---------- street reports ----------

    def report_street(self, reporter, lat, lng, people, children=0, landmark="", jackets=False, weather=None):
        people, children = int(people), int(children or 0)
        if not 1 <= people <= 50 or not 0 <= children <= people:
            raise BadRequest("bad_count", "People must be 1 to 50, children no more than people")
        lat, lng = float(lat), float(lng)
        if not (6 <= lat <= 37 and 68 <= lng <= 98):
            raise BadRequest("bad_location", "That location is outside India")
        reporter = (reporter or "anonymous").strip()[:40] or "anonymous"
        landmark = (landmark or "").strip()[:60]
        needs = {k: 0 for k in ITEMS}
        needs["blanket_adult"] = people - children
        needs["blanket_child"] = children
        if jackets:
            needs["jacket_adult"] = people - children
            needs["jacket_child"] = children
        now = self.clock()
        spot_id = "X-" + uuid.uuid4().hex[:4].upper()
        name = landmark or f"Street spot {spot_id}"
        doc = {
            "pk": f"SHELTER#{spot_id}", "sk": "META", "id": spot_id, "kind": "street", "name": name,
            "lat": dec(lat), "lng": dec(lng), "people": people, "children": children, "reportedBy": reporter,
            "needs": needs, "open": dict(needs), "pledged": {k: 0 for k in ITEMS}, "delivered": {k: 0 for k in ITEMS},
            "version": 0, "createdAt": int(now), "expiresAt": int(now + STREET_SECONDS), "ttl": int(now + STREET_SECONDS + 6 * 3600),
        }
        for k, v in (weather or {}).items():
            if v is not None:
                doc[k] = dec(v, 1) if isinstance(v, (int, float)) else v
        self.table.put_item(Item=doc, ConditionExpression="attribute_not_exists(pk)")
        kids = f" incl. {children} children" if children else ""
        self._emit("street", f"{reporter} reported {people} people{kids} sleeping in the cold at {name}", shelterId=spot_id)
        return {"spotId": spot_id, "expiresAt": doc["expiresAt"]}

    # ---------- claims ----------

    def claim(self, bundle_id, shelter_id, volunteer):
        volunteer = self._clean_name(volunteer)
        bundle = self._get(f"BUNDLE#{bundle_id}")
        if not bundle:
            raise NotFound("no_bundle", f"Bundle {bundle_id} does not exist")
        sh = self._shelter(shelter_id)
        if self._expired(sh):
            raise Conflict("spot_expired", f"The report at {sh['name']} is over 3 hours old. Check it is still current.")
        item, qty = bundle["item"], int(bundle["qty"])
        claim_id = "C-" + uuid.uuid4().hex[:6].upper()
        now = self.clock()
        lease = int(now + LEASE_SECONDS)
        try:
            self._transact(
                [
                    {
                        "Update": {
                            "Key": self._key(f"BUNDLE#{bundle_id}"),
                            "UpdateExpression": "SET #s = :claimed, claimId = :c, holder = :v, leaseUntil = :l, shelterId = :sh",
                            "ConditionExpression": "#s = :avail",
                            "ExpressionAttributeNames": {"#s": "status"},
                            "ExpressionAttributeValues": {":claimed": "claimed", ":avail": "available", ":c": claim_id, ":v": volunteer, ":l": lease, ":sh": shelter_id},
                        }
                    },
                    {
                        "Update": {
                            "Key": self._key(f"SHELTER#{shelter_id}"),
                            "UpdateExpression": "SET #o.#i = #o.#i - :q, #p.#i = #p.#i + :q, version = version + :one",
                            "ConditionExpression": "#o.#i >= :q",
                            "ExpressionAttributeNames": {"#o": "open", "#p": "pledged", "#i": item},
                            "ExpressionAttributeValues": {":q": qty, ":one": 1},
                        }
                    },
                    {
                        "Put": {
                            "Item": {
                                "pk": f"CLAIM#{claim_id}", "sk": "META", "id": claim_id, "bundleId": bundle_id,
                                "pointId": bundle["pointId"], "shelterId": shelter_id, "volunteer": volunteer,
                                "item": item, "qty": qty, "status": "active", "leaseUntil": lease, "createdAt": int(now),
                            },
                            "ConditionExpression": "attribute_not_exists(pk)",
                        }
                    },
                ]
            )
        except ClientError as err:
            if err.response["Error"]["Code"] != "TransactionCanceledException":
                raise
            codes = self._cancel_codes(err)
            if codes and codes[0] == "ConditionalCheckFailed":
                fresh = self._get(f"BUNDLE#{bundle_id}") or {}
                self._emit("conflict", f"{volunteer} lost {bundle_id} to {fresh.get('holder', 'someone else')}", bundleId=bundle_id)
                raise Conflict(
                    "bundle_taken",
                    f"{fresh.get('holder', 'Another volunteer')} claimed {bundle_id} first.",
                    holder=fresh.get("holder"),
                    alternatives=self.alternatives_for_bundle(bundle),
                )
            if len(codes) > 1 and codes[1] == "ConditionalCheckFailed":
                raise Conflict(
                    "shelter_covered",
                    f"{sh['name']} no longer needs {qty} x {ITEMS[item]}.",
                    alternatives=self.shelters_needing(item, qty, exclude=shelter_id),
                )
            raise Conflict("busy", "Someone else changed this at the same moment. Try again.")
        self._emit("claim", f"{volunteer} claimed {bundle_id} ({qty} x {ITEMS[item]}) for {sh['name']}", claimId=claim_id, bundleId=bundle_id)
        return {"claimId": claim_id, "leaseUntil": lease}

    # ---------- runs: plan and claim several bundles at once ----------

    def plan_run(self, vehicle, lat=None, lng=None, point_id=None, exclude=()):
        """Greedy, explainable planner: one pickup point, up to three drops, as much
        cold-weighted warmth per km as the vehicle can carry."""
        if vehicle not in VEHICLES:
            raise BadRequest("bad_vehicle", f"Vehicle must be one of {', '.join(VEHICLES)}")
        cap, speed = VEHICLES[vehicle]["capacity"], VEHICLES[vehicle]["kmh"]
        now = self.clock()
        snap = self.snapshot()
        points = {p["id"]: plain(p) for p in snap["points"]}
        targets = {s["id"]: plain(s) for s in snap["shelters"] if not self._expired(s, now)}
        if point_id and point_id in points:
            start = points[point_id]
        elif lat is not None and lng is not None:
            start = {"lat": float(lat), "lng": float(lng)}
        else:
            start = None  # no location: judge every point as if the driver were already there
        avail = [plain(b) for b in snap["bundles"] if b["status"] == "available" and b["id"] not in set(exclude)]
        pids = {b["pointId"] for b in avail}
        candidates = sorted(pids, key=lambda pid: km(start, points[pid]))[:3] if start else sorted(pids)
        best = None
        for pid in candidates:
            p = points[pid]
            origin = start or p
            open_left = {sid: dict(t["open"]) for sid, t in targets.items()}
            legs, load, chosen = [], 0, []
            for b in sorted((b for b in avail if b["pointId"] == pid), key=lambda b: -b["qty"]):
                if load + b["qty"] > cap:
                    continue
                options = [t for sid, t in targets.items() if open_left[sid].get(b["item"], 0) >= b["qty"]]
                if len(chosen) >= MAX_STOPS:
                    options = [t for t in options if t["id"] in chosen]
                if not options:
                    continue
                best_t = max(options, key=lambda t: coldness(t) / (km(p, t) * (0.6 if t["id"] in chosen else 1.0) + 0.5))
                legs.append({"bundleId": b["id"], "item": b["item"], "qty": b["qty"], "shelterId": best_t["id"]})
                open_left[best_t["id"]][b["item"]] -= b["qty"]
                load += b["qty"]
                if best_t["id"] not in chosen:
                    chosen.append(best_t["id"])
            if not legs:
                continue
            order, cur, remaining = [], p, list(chosen)
            dist = km(origin, p)
            while remaining:
                nxt = min(remaining, key=lambda sid: km(cur, targets[sid]))
                dist += km(cur, targets[nxt])
                cur = targets[nxt]
                order.append(nxt)
                remaining.remove(nxt)
            warmth = sum(l["qty"] * coldness(targets[l["shelterId"]]) for l in legs)
            road_km = dist * ROAD_FACTOR
            plan = {
                "vehicle": vehicle, "capacity": cap, "load": load, "pointId": pid, "pointName": p["name"],
                "legs": legs, "stops": [{"shelterId": sid, "name": targets[sid]["name"], "kind": targets[sid].get("kind", "shelter"),
                                         "feelsMinC": targets[sid].get("feelsMinC", targets[sid].get("minTempC")),
                                         "items": [l for l in legs if l["shelterId"] == sid]} for sid in order],
                "km": round(road_km, 1), "etaMin": round(road_km / speed * 60 + STOP_MINUTES * (len(order) + 1)),
                "warmth": round(warmth, 1), "score": round(warmth / (road_km + 1), 2),
                "path": [{"lat": origin["lat"], "lng": origin["lng"]}, {"lat": p["lat"], "lng": p["lng"]}]
                + [{"lat": targets[sid]["lat"], "lng": targets[sid]["lng"]} for sid in order],
            }
            if best is None or plan["score"] > best["score"]:
                best = plan
        if not best:
            return {"legs": [], "message": "Nothing waiting matches an open need right now."}
        coldest = min(best["stops"], key=lambda s: s["feelsMinC"] if s["feelsMinC"] is not None else 99)
        best["why"] = (
            f"{best['load']} of {cap} items fit your {VEHICLES[vehicle]['label'].lower()}. "
            f"Picks up at {best['pointName']}, {len(best['stops'])} drop{'s' if len(best['stops']) != 1 else ''}, coldest is {coldest['name']} "
            f"(feels {coldest['feelsMinC']}°C). About {best['km']} km, {best['etaMin']} min."
        )
        return best

    def claim_run(self, volunteer, vehicle, legs):
        """Claim every bundle in a planned run in one transaction: all of it or none of it."""
        volunteer = self._clean_name(volunteer)
        if vehicle not in VEHICLES:
            raise BadRequest("bad_vehicle", f"Vehicle must be one of {', '.join(VEHICLES)}")
        if not legs or len(legs) > 12:
            raise BadRequest("bad_run", "A run has 1 to 12 bundles")
        bundle_ids = [l.get("bundleId") for l in legs]
        if len(set(bundle_ids)) != len(bundle_ids):
            raise BadRequest("bad_run", "A bundle appears twice in this run")
        now = self.clock()
        lease = int(now + LEASE_SECONDS)
        bundles, per_target = {}, defaultdict(lambda: defaultdict(int))
        for l in legs:
            b = self._get(f"BUNDLE#{l['bundleId']}")
            if not b:
                raise NotFound("no_bundle", f"Bundle {l['bundleId']} does not exist")
            bundles[b["id"]] = b
            per_target[l["shelterId"]][b["item"]] += int(b["qty"])
        load = sum(int(b["qty"]) for b in bundles.values())
        if load > VEHICLES[vehicle]["capacity"]:
            raise BadRequest("over_capacity", f"{load} items will not fit a {VEHICLES[vehicle]['label'].lower()} (max {VEHICLES[vehicle]['capacity']})")
        targets = {}
        for sid in per_target:
            t = self._shelter(sid)
            if self._expired(t, now):
                raise Conflict("spot_expired", f"The report at {t['name']} is over 3 hours old.")
            targets[sid] = t
        run_id = "R-" + uuid.uuid4().hex[:5].upper()
        claim_ids = {bid: "C-" + uuid.uuid4().hex[:6].upper() for bid in bundle_ids}
        ops, index = [], []
        for l in legs:
            ops.append({"Update": {
                "Key": self._key(f"BUNDLE#{l['bundleId']}"),
                "UpdateExpression": "SET #s = :claimed, claimId = :c, holder = :v, leaseUntil = :l, shelterId = :sh, runId = :r",
                "ConditionExpression": "#s = :avail",
                "ExpressionAttributeNames": {"#s": "status"},
                "ExpressionAttributeValues": {":claimed": "claimed", ":avail": "available", ":c": claim_ids[l["bundleId"]], ":v": volunteer, ":l": lease, ":sh": l["shelterId"], ":r": run_id},
            }})
            index.append(("bundle", l["bundleId"]))
        for sid, need in per_target.items():
            names, vals, sets, conds = {"#o": "open", "#p": "pledged"}, {":one": 1}, [], []
            for n, (item, q) in enumerate(need.items()):
                names[f"#i{n}"], vals[f":q{n}"] = item, q
                sets.append(f"#o.#i{n} = #o.#i{n} - :q{n}, #p.#i{n} = #p.#i{n} + :q{n}")
                conds.append(f"#o.#i{n} >= :q{n}")
            ops.append({"Update": {
                "Key": self._key(f"SHELTER#{sid}"),
                "UpdateExpression": "SET " + ", ".join(sets) + ", version = version + :one",
                "ConditionExpression": " AND ".join(conds),
                "ExpressionAttributeNames": names, "ExpressionAttributeValues": vals,
            }})
            index.append(("shelter", sid))
        for l in legs:
            b = bundles[l["bundleId"]]
            ops.append({"Put": {"Item": {
                "pk": f"CLAIM#{claim_ids[b['id']]}", "sk": "META", "id": claim_ids[b["id"]], "bundleId": b["id"],
                "pointId": b["pointId"], "shelterId": l["shelterId"], "volunteer": volunteer, "item": b["item"],
                "qty": int(b["qty"]), "status": "active", "leaseUntil": lease, "createdAt": int(now), "runId": run_id, "vehicle": vehicle,
            }, "ConditionExpression": "attribute_not_exists(pk)"}})
            index.append(("claim", b["id"]))
        ops.append({"Put": {"Item": {
            "pk": f"RUN#{run_id}", "sk": "META", "id": run_id, "volunteer": volunteer, "vehicle": vehicle,
            "claimIds": list(claim_ids.values()), "createdAt": int(now), "load": load,
        }, "ConditionExpression": "attribute_not_exists(pk)"}})
        index.append(("run", run_id))
        try:
            self._transact(ops)
        except ClientError as err:
            if err.response["Error"]["Code"] != "TransactionCanceledException":
                raise
            codes = self._cancel_codes(err)
            failed = next((index[i] for i, c in enumerate(codes) if c == "ConditionalCheckFailed"), None)
            if failed and failed[0] == "bundle":
                fresh = self._get(f"BUNDLE#{failed[1]}") or {}
                self._emit("conflict", f"{volunteer}'s run lost {failed[1]} to {fresh.get('holder', 'someone else')}; nothing was claimed", bundleId=failed[1])
                raise Conflict("bundle_taken", f"{fresh.get('holder', 'Another volunteer')} claimed {failed[1]} first, so none of this run was claimed. Plan again.", holder=fresh.get("holder"), failedBundle=failed[1])
            if failed and failed[0] == "shelter":
                raise Conflict("shelter_covered", f"{targets[failed[1]]['name']} filled up a moment ago, so none of this run was claimed. Plan again.", failedShelter=failed[1])
            raise Conflict("busy", "Someone else changed this at the same moment. Try again.")
        stops = ", ".join(targets[sid]["name"] for sid in per_target)
        self._emit("run", f"{volunteer} claimed run {run_id} by {VEHICLES[vehicle]['label'].lower()}: {len(legs)} bundles, {load} items to {stops}", runId=run_id)
        return {"runId": run_id, "claimIds": list(claim_ids.values()), "leaseUntil": lease}

    # ---------- run progress ----------

    def pickup(self, claim_id, volunteer):
        c = self._claim(claim_id)
        now = int(self.clock())
        try:
            self._transact(
                [
                    {
                        "Update": {
                            "Key": self._key(f"CLAIM#{claim_id}"),
                            "UpdateExpression": "SET #s = :picked, pickedAt = :now, lastSeen = :now REMOVE leaseUntil",
                            "ConditionExpression": "#s = :active AND volunteer = :v",
                            "ExpressionAttributeNames": {"#s": "status"},
                            "ExpressionAttributeValues": {":picked": "picked", ":active": "active", ":v": volunteer, ":now": now},
                        }
                    },
                    {
                        "Update": {
                            "Key": self._key(f"BUNDLE#{c['bundleId']}"),
                            "UpdateExpression": "SET #s = :picked REMOVE leaseUntil",
                            "ConditionExpression": "claimId = :c",
                            "ExpressionAttributeNames": {"#s": "status"},
                            "ExpressionAttributeValues": {":picked": "picked", ":c": claim_id},
                        }
                    },
                ]
            )
        except ClientError as err:
            if err.response["Error"]["Code"] == "TransactionCanceledException":
                raise Conflict("not_active", "This claim is no longer yours to pick up (it may have expired).")
            raise
        self._emit("pickup", f"{volunteer} picked up {c['bundleId']}", claimId=claim_id, bundleId=c["bundleId"])
        return {"ok": True}

    def deliver(self, claim_id, volunteer, code=None):
        c = self._claim(claim_id)
        q, item = int(c["qty"]), c["item"]
        target = self._shelter(c["shelterId"])
        needs_code = target.get("kind", "shelter") == "shelter" and target.get("handoffCode")
        if needs_code and not code:
            raise BadRequest("code_required", f"Ask the caretaker at {target['name']} for the 4-digit handoff code.")
        shelter_update = {
            "Key": self._key(f"SHELTER#{c['shelterId']}"),
            "UpdateExpression": "SET #p.#i = #p.#i - :q, #d.#i = #d.#i + :q, version = version + :one",
            "ExpressionAttributeNames": {"#p": "pledged", "#d": "delivered", "#i": item},
            "ExpressionAttributeValues": {":q": q, ":one": 1},
        }
        if needs_code:
            shelter_update["ConditionExpression"] = "handoffCode = :code"
            shelter_update["ExpressionAttributeValues"][":code"] = str(code).strip()
        try:
            self._transact(
                [
                    {
                        "Update": {
                            "Key": self._key(f"CLAIM#{claim_id}"),
                            "UpdateExpression": "SET #s = :d, deliveredAt = :now, verified = :ver REMOVE redirect",
                            "ConditionExpression": "#s = :picked AND volunteer = :v",
                            "ExpressionAttributeNames": {"#s": "status"},
                            "ExpressionAttributeValues": {":d": "delivered", ":picked": "picked", ":v": volunteer, ":now": int(self.clock()), ":ver": bool(needs_code)},
                        }
                    },
                    {
                        "Update": {
                            "Key": self._key(f"BUNDLE#{c['bundleId']}"),
                            "UpdateExpression": "SET #s = :d",
                            "ConditionExpression": "claimId = :c",
                            "ExpressionAttributeNames": {"#s": "status"},
                            "ExpressionAttributeValues": {":d": "delivered", ":c": claim_id},
                        }
                    },
                    {"Update": shelter_update},
                ]
            )
        except ClientError as err:
            if err.response["Error"]["Code"] == "TransactionCanceledException":
                codes = self._cancel_codes(err)
                if len(codes) > 2 and codes[2] == "ConditionalCheckFailed":
                    self._emit("badcode", f"Wrong handoff code for {c['id']} at {target['name']}", claimId=claim_id, bundleId=c["bundleId"])
                    raise Conflict("wrong_code", f"That code does not match {target['name']}. Ask the caretaker again.")
                raise Conflict("not_picked", "Pick the bundle up before marking it delivered.")
            raise
        how = "verified by handoff code" if needs_code else "street handover"
        self._emit("deliver", f"{volunteer} delivered {q} x {ITEMS[item]} to {target['name']} ({how})", claimId=claim_id, bundleId=c["bundleId"])
        return {"ok": True, "verified": bool(needs_code)}

    def update_location(self, claim_id, volunteer, lat, lng):
        try:
            self.table.update_item(
                Key=self._key(f"CLAIM#{claim_id}"),
                UpdateExpression="SET lastLat = :a, lastLng = :b, lastSeen = :t",
                ConditionExpression="volunteer = :v AND #s IN (:x, :y)",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":a": dec(lat), ":b": dec(lng), ":t": int(self.clock()), ":v": volunteer, ":x": "active", ":y": "picked"},
            )
        except ClientError as err:
            if err.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise Conflict("not_yours", "Only the volunteer on an open run can share its location.")
            raise
        self._bump()
        return {"ok": True}

    def check_in(self, claim_id, volunteer):
        c = self._claim(claim_id)
        if c["volunteer"] != volunteer:
            raise Conflict("not_yours", "Only the volunteer on this run can check in.")
        self.table.update_item(Key=self._key(f"CLAIM#{claim_id}"), UpdateExpression="SET lastSeen = :t", ExpressionAttributeValues={":t": int(self.clock())})
        self._emit("safe", f"{volunteer} checked in: safe, still on {claim_id}", claimId=claim_id, bundleId=c["bundleId"])
        return {"ok": True}

    def _release(self, c, reason, expected_status="active", volunteer=None):
        """Return a claimed bundle to stock and give the reservation back to the shelter."""
        q, item = int(c["qty"]), c["item"]
        for _ in range(MAX_RETRIES):
            sh = self._get(f"SHELTER#{c['shelterId']}")
            pledged = int(sh["pledged"][item]) - q
            delivered = int(sh["delivered"][item])
            new_open = self._open_for(sh, item, pledged, delivered)
            cond = "#s = :st"
            vals = {":rel": "released", ":st": expected_status}
            if volunteer is not None:
                cond += " AND volunteer = :v"
                vals[":v"] = volunteer
            if reason == "expired":
                cond += " AND leaseUntil < :now"
                vals[":now"] = int(self.clock())
            try:
                self._transact(
                    [
                        {
                            "Update": {
                                "Key": self._key(f"CLAIM#{c['id']}"),
                                "UpdateExpression": "SET #s = :rel, releaseReason = :why REMOVE leaseUntil, redirect",
                                "ConditionExpression": cond,
                                "ExpressionAttributeNames": {"#s": "status"},
                                "ExpressionAttributeValues": {**vals, ":why": reason},
                            }
                        },
                        {
                            "Update": {
                                "Key": self._key(f"BUNDLE#{c['bundleId']}"),
                                "UpdateExpression": "SET #s = :avail REMOVE claimId, holder, leaseUntil, shelterId, runId",
                                "ConditionExpression": "claimId = :c",
                                "ExpressionAttributeNames": {"#s": "status"},
                                "ExpressionAttributeValues": {":avail": "available", ":c": c["id"]},
                            }
                        },
                        {
                            "Update": {
                                "Key": self._key(f"SHELTER#{c['shelterId']}"),
                                "UpdateExpression": "SET #p.#i = :p, #o.#i = :o, version = version + :one",
                                "ConditionExpression": "version = :ver",
                                "ExpressionAttributeNames": {"#p": "pledged", "#o": "open", "#i": item},
                                "ExpressionAttributeValues": {":p": pledged, ":o": new_open, ":one": 1, ":ver": sh["version"]},
                            }
                        },
                    ]
                )
                return True
            except ClientError as err:
                if err.response["Error"]["Code"] != "TransactionCanceledException":
                    raise
                codes = self._cancel_codes(err)
                if codes[0] == "ConditionalCheckFailed" or codes[1] == "ConditionalCheckFailed":
                    return False
                # shelter version moved: re-read and retry
        raise Conflict("busy", "The shelter kept changing. Try again.")

    def release(self, claim_id, volunteer):
        c = self._claim(claim_id)
        if not self._release(c, "volunteer", volunteer=volunteer):
            raise Conflict("not_active", "Only an active claim you hold can be released.")
        self._emit("release", f"{volunteer} released {c['bundleId']} back to stock", claimId=claim_id, bundleId=c["bundleId"])
        return {"ok": True}

    def release_expired(self):
        now = self.clock()
        released = 0
        for it in self._scan_all():
            if it["pk"].startswith("CLAIM#") and it["status"] == "active" and int(it.get("leaseUntil", now + 1)) < now:
                if self._release(it, "expired"):
                    released += 1
                    self._emit("expired", f"{it['volunteer']}'s hold on {it['bundleId']} expired; back in stock", claimId=it["id"], bundleId=it["bundleId"])
        return released

    # ---------- shelter needs and redirects ----------

    def update_need(self, shelter_id, item, need, source="shelter"):
        if item not in ITEMS:
            raise BadRequest("bad_item", f"Unknown item {item}")
        need = int(need)
        if need < 0 or need > 2000:
            raise BadRequest("bad_qty", "Need must be between 0 and 2000")
        for _ in range(MAX_RETRIES):
            sh = self._shelter(shelter_id)
            pledged, delivered = int(sh["pledged"][item]), int(sh["delivered"][item])
            old_need = int(sh["needs"][item])
            new_open = max(0, need - pledged - delivered)
            try:
                self.table.update_item(
                    Key=self._key(f"SHELTER#{shelter_id}"),
                    UpdateExpression="SET #n.#i = :n, #o.#i = :o, version = version + :one, updatedAt = :now",
                    ConditionExpression="version = :ver",
                    ExpressionAttributeNames={"#n": "needs", "#o": "open", "#i": item},
                    ExpressionAttributeValues={":n": need, ":o": new_open, ":one": 1, ":ver": sh["version"], ":now": int(self.clock())},
                )
                break
            except ClientError as err:
                if err.response["Error"]["Code"] != "ConditionalCheckFailedException":
                    raise
        else:
            raise Conflict("busy", "The shelter kept changing. Try again.")
        self._emit("needs", f"{sh['name']} now needs {need} x {ITEMS[item]} (was {old_need}) via {source}", shelterId=shelter_id)
        excess = min(pledged, pledged + delivered - need)
        flagged = self._flag_redirects(shelter_id, sh["name"], item, excess) if excess > 0 else []
        return {"ok": True, "open": new_open, "redirects": flagged}

    def _flag_redirects(self, shelter_id, shelter_name, item, excess):
        in_flight = [
            it for it in self._scan_all()
            if it["pk"].startswith("CLAIM#") and it["shelterId"] == shelter_id and it["item"] == item
            and it["status"] in ("active", "picked") and "redirect" not in it
        ]
        in_flight.sort(key=lambda c: int(c["createdAt"]), reverse=True)  # newest runs move first
        flagged = []
        for c in in_flight:
            if excess <= 0:
                break
            q = int(c["qty"])
            options = self.shelters_needing(item, q, exclude=shelter_id, limit=1)
            suggestion = options[0] if options else None
            reason = f"{shelter_name} cut its need for {ITEMS[item]}"
            self.table.update_item(
                Key=self._key(f"CLAIM#{c['id']}"),
                UpdateExpression="SET redirect = :r",
                ConditionExpression="#s IN (:a, :p)",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":r": {"reason": reason, "suggestShelterId": suggestion["shelterId"] if suggestion else None, "suggestName": suggestion["name"] if suggestion else None}, ":a": "active", ":p": "picked"},
            )
            target = f"suggested {suggestion['name']}" if suggestion else "no other shelter needs it right now"
            self._emit("redirect", f"{c['volunteer']}'s run {c['id']} flagged: {reason}; {target}", claimId=c["id"], bundleId=c["bundleId"])
            flagged.append({"claimId": c["id"], "suggestion": suggestion})
            excess -= q
        return flagged

    def accept_redirect(self, claim_id, volunteer, to_shelter_id=None):
        for _ in range(MAX_RETRIES):
            c = self._claim(claim_id)
            if c["volunteer"] != volunteer or c["status"] not in ("active", "picked"):
                raise Conflict("not_yours", "Only the volunteer on this run can redirect it.")
            q, item, old_id = int(c["qty"]), c["item"], c["shelterId"]
            target = to_shelter_id or (c.get("redirect") or {}).get("suggestShelterId")
            if not target:
                options = self.shelters_needing(item, q, exclude=old_id, limit=1)
                if not options:
                    raise Conflict("nowhere", "No other shelter needs this right now. Deliver as planned or release it.")
                target = options[0]["shelterId"]
            if target == old_id:
                raise BadRequest("same_shelter", "That is the shelter this run is already going to.")
            old = self._shelter(old_id)
            new = self._shelter(target)
            pledged = int(old["pledged"][item]) - q
            old_open = self._open_for(old, item, pledged, int(old["delivered"][item]))
            try:
                self._transact(
                    [
                        {
                            "Update": {
                                "Key": self._key(f"CLAIM#{claim_id}"),
                                "UpdateExpression": "SET shelterId = :new REMOVE redirect",
                                "ConditionExpression": "shelterId = :old AND #s IN (:a, :p)",
                                "ExpressionAttributeNames": {"#s": "status"},
                                "ExpressionAttributeValues": {":new": target, ":old": old_id, ":a": "active", ":p": "picked"},
                            }
                        },
                        {
                            "Update": {
                                "Key": self._key(f"SHELTER#{old_id}"),
                                "UpdateExpression": "SET #p.#i = :pl, #o.#i = :op, version = version + :one",
                                "ConditionExpression": "version = :ver",
                                "ExpressionAttributeNames": {"#p": "pledged", "#o": "open", "#i": item},
                                "ExpressionAttributeValues": {":pl": pledged, ":op": old_open, ":one": 1, ":ver": old["version"]},
                            }
                        },
                        {
                            "Update": {
                                "Key": self._key(f"SHELTER#{target}"),
                                "UpdateExpression": "SET #o.#i = #o.#i - :q, #p.#i = #p.#i + :q, version = version + :one",
                                "ConditionExpression": "#o.#i >= :q",
                                "ExpressionAttributeNames": {"#o": "open", "#p": "pledged", "#i": item},
                                "ExpressionAttributeValues": {":q": q, ":one": 1},
                            }
                        },
                        {
                            "Update": {
                                "Key": self._key(f"BUNDLE#{c['bundleId']}"),
                                "UpdateExpression": "SET shelterId = :new",
                                "ConditionExpression": "claimId = :c",
                                "ExpressionAttributeValues": {":new": target, ":c": claim_id},
                            }
                        },
                    ]
                )
            except ClientError as err:
                if err.response["Error"]["Code"] != "TransactionCanceledException":
                    raise
                codes = self._cancel_codes(err)
                if codes[2] == "ConditionalCheckFailed":
                    raise Conflict(
                        "shelter_covered",
                        f"{new['name']} filled up a moment ago.",
                        alternatives=self.shelters_needing(item, q, exclude=old_id),
                    )
                if codes[0] == "ConditionalCheckFailed":
                    raise Conflict("not_yours", "This run changed under you. Refresh and try again.")
                continue  # old shelter version moved: retry
            self._emit("rerouted", f"{volunteer} rerouted {c['id']} from {old['name']} to {new['name']}", claimId=claim_id, bundleId=c["bundleId"])
            return {"ok": True, "shelterId": target}
        raise Conflict("busy", "Shelters kept changing. Try again.")

    # ---------- shelter admin and weather ----------

    def rotate_code(self, shelter_id):
        sh = self._shelter(shelter_id)
        if sh.get("kind") == "street":
            raise BadRequest("no_code", "Street spots have no caretaker code")
        code = f"{secrets.randbelow(10000):04d}"
        self.table.update_item(Key=self._key(f"SHELTER#{shelter_id}"), UpdateExpression="SET handoffCode = :c", ExpressionAttributeValues={":c": code})
        self._emit("code", f"{sh['name']} issued a new handoff code", shelterId=shelter_id)
        return {"handoffCode": code}

    def set_weather(self, shelter_id, w):
        names, vals, sets, removes = {}, {":at": int(self.clock())}, ["weatherAt = :at"], []
        for n, key in enumerate(("minTempC", "feelsMinC", "minVisM")):
            names[f"#w{n}"] = key
            if w.get(key) is None:
                removes.append(f"#w{n}")
            else:
                vals[f":w{n}"] = dec(w[key], 1)
                sets.append(f"#w{n} = :w{n}")
        expr = "SET " + ", ".join(sets) + (" REMOVE " + ", ".join(removes) if removes else "")
        self.table.update_item(
            Key=self._key(f"SHELTER#{shelter_id}"),
            UpdateExpression=expr,
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=vals,
        )
