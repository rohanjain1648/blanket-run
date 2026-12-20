"""Blanket Run core: stock, claims, shelter needs and redirects on one DynamoDB table.

Every change that can race is either a DynamoDB transaction with conditions, or a
read-compute-write guarded by a shelter `version` attribute. The service never
trusts what it read a moment ago.
"""
import contextlib
import math
import os
import threading
import time
import uuid
from decimal import Decimal

from botocore.exceptions import ClientError

ITEMS = {
    "blanket_adult": "Adult blanket",
    "blanket_child": "Child blanket",
    "jacket_adult": "Adult jacket",
    "jacket_child": "Child jacket",
    "thermal": "Thermal set",
}
LEASE_SECONDS = int(os.environ.get("LEASE_SECONDS", str(45 * 60)))
EVENT_TTL_SECONDS = 7 * 24 * 3600
MAX_RETRIES = 6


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
    if isinstance(value, list):
        return [plain(v) for v in value]
    return value


def km_between(a_lat, a_lng, b_lat, b_lng):
    r = 6371.0
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp = p2 - p1
    dl = math.radians(b_lng - a_lng)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def coldness(min_temp_c):
    """1.0 on a mild night, rising as tonight's minimum drops below 15 C."""
    if min_temp_c is None:
        return 1.0
    return 1.0 + max(0.0, 15.0 - float(min_temp_c)) / 5.0


def urgency(shelter):
    open_total = sum(int(v) for v in shelter.get("open", {}).values())
    return round(open_total * coldness(shelter.get("minTempC")), 1)


class _Serialised:
    """Local-emulator only: moto's in-memory store is not thread-safe, so every call
    goes through one lock. Real DynamoDB needs none of this."""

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
        if txn_lock is not None:  # local mode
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

    def _emit(self, kind, message, **data):
        seq = int(
            self.table.update_item(
                Key={"pk": "META", "sk": "SEQ"},
                UpdateExpression="ADD seq :one",
                ExpressionAttributeValues={":one": 1},
                ReturnValues="UPDATED_NEW",
            )["Attributes"]["seq"]
        )
        now = self.clock()
        self.table.put_item(
            Item={
                "pk": "EVT",
                "sk": f"{seq:010d}",
                "kind": kind,
                "message": message,
                "data": data,
                "at": int(now),
                "ttl": int(now + EVENT_TTL_SECONDS),
            }
        )
        return seq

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

    # ---------- reads ----------

    def state(self, since=None):
        seq_item = self.table.get_item(Key={"pk": "META", "sk": "SEQ"}, ConsistentRead=True).get("Item")
        seq = int(seq_item["seq"]) if seq_item else 0
        if since is not None and int(since) == seq:
            return {"seq": seq, "unchanged": True}
        if self.release_expired():
            return self.state()
        out = {"seq": seq, "points": [], "bundles": [], "shelters": [], "claims": [], "events": []}
        for it in self._scan_all():
            pk = it["pk"]
            if pk.startswith("POINT#"):
                out["points"].append(it)
            elif pk.startswith("BUNDLE#"):
                out["bundles"].append(it)
            elif pk.startswith("SHELTER#"):
                it = dict(it)
                it["urgency"] = urgency(it)
                out["shelters"].append(it)
            elif pk.startswith("CLAIM#"):
                out["claims"].append(it)
            elif pk == "EVT":
                out["events"].append(it)
        out["events"].sort(key=lambda e: e["sk"], reverse=True)
        out["events"] = out["events"][:60]
        out["shelters"].sort(key=lambda s: s["urgency"], reverse=True)
        out["serverTime"] = int(self.clock())
        out["leaseSeconds"] = LEASE_SECONDS
        return plain(out)

    def alternatives_for_bundle(self, bundle, limit=3):
        point = self._get(f"POINT#{bundle['pointId']}") or {}
        lat, lng = float(point.get("lat", 0)), float(point.get("lng", 0))
        points = {}
        options = []
        for it in self._scan_all():
            if it["pk"].startswith("POINT#"):
                points[it["id"]] = it
        for it in self._scan_all():
            if (
                it["pk"].startswith("BUNDLE#")
                and it["status"] == "available"
                and it["item"] == bundle["item"]
                and it["id"] != bundle["id"]
            ):
                p = points.get(it["pointId"], {})
                d = km_between(lat, lng, float(p.get("lat", lat)), float(p.get("lng", lng)))
                options.append({"bundleId": it["id"], "pointId": it["pointId"], "pointName": p.get("name"), "qty": int(it["qty"]), "km": round(d, 1)})
        options.sort(key=lambda o: o["km"])
        return options[:limit]

    def shelters_needing(self, item, qty, exclude=None, limit=3):
        out = []
        for it in self._scan_all():
            if it["pk"].startswith("SHELTER#") and it["id"] != exclude and int(it["open"].get(item, 0)) >= qty:
                out.append({"shelterId": it["id"], "name": it["name"], "open": int(it["open"][item]), "minTempC": plain(it.get("minTempC")), "urgency": urgency(it)})
        out.sort(key=lambda s: s["urgency"], reverse=True)
        return out[:limit]

    # ---------- intake ----------

    def add_bundle(self, point_id, item, qty):
        if item not in ITEMS:
            raise BadRequest("bad_item", f"Unknown item {item}")
        qty = int(qty)
        if qty <= 0 or qty > 500:
            raise BadRequest("bad_qty", "Quantity must be between 1 and 500")
        point = self._get(f"POINT#{point_id}")
        if not point:
            raise NotFound("no_point", f"Collection point {point_id} does not exist")
        bundle_id = "B-" + uuid.uuid4().hex[:5].upper()
        self.table.put_item(
            Item={"pk": f"BUNDLE#{bundle_id}", "sk": "META", "id": bundle_id, "pointId": point_id, "item": item, "qty": qty, "status": "available"},
            ConditionExpression="attribute_not_exists(pk)",
        )
        self._emit("intake", f"{qty} x {ITEMS[item]} logged at {point['name']} as {bundle_id}", bundleId=bundle_id)
        return {"bundleId": bundle_id}

    # ---------- claims ----------

    def claim(self, bundle_id, shelter_id, volunteer):
        volunteer = (volunteer or "").strip()[:40]
        if not volunteer:
            raise BadRequest("no_volunteer", "Tell us who you are first")
        bundle = self._get(f"BUNDLE#{bundle_id}")
        if not bundle:
            raise NotFound("no_bundle", f"Bundle {bundle_id} does not exist")
        sh = self._shelter(shelter_id)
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
        self._emit("claim", f"{volunteer} claimed {bundle_id} ({qty} x {ITEMS[item]}) for {sh['name']}", claimId=claim_id)
        return {"claimId": claim_id, "leaseUntil": lease}

    def pickup(self, claim_id, volunteer):
        c = self._claim(claim_id)
        try:
            self._transact(
                [
                    {
                        "Update": {
                            "Key": self._key(f"CLAIM#{claim_id}"),
                            "UpdateExpression": "SET #s = :picked, pickedAt = :now REMOVE leaseUntil",
                            "ConditionExpression": "#s = :active AND volunteer = :v",
                            "ExpressionAttributeNames": {"#s": "status"},
                            "ExpressionAttributeValues": {":picked": "picked", ":active": "active", ":v": volunteer, ":now": int(self.clock())},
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
        self._emit("pickup", f"{volunteer} picked up {c['bundleId']}", claimId=claim_id)
        return {"ok": True}

    def deliver(self, claim_id, volunteer):
        c = self._claim(claim_id)
        q, item = int(c["qty"]), c["item"]
        try:
            self._transact(
                [
                    {
                        "Update": {
                            "Key": self._key(f"CLAIM#{claim_id}"),
                            "UpdateExpression": "SET #s = :d, deliveredAt = :now REMOVE redirect",
                            "ConditionExpression": "#s = :picked AND volunteer = :v",
                            "ExpressionAttributeNames": {"#s": "status"},
                            "ExpressionAttributeValues": {":d": "delivered", ":picked": "picked", ":v": volunteer, ":now": int(self.clock())},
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
                    {
                        "Update": {
                            "Key": self._key(f"SHELTER#{c['shelterId']}"),
                            "UpdateExpression": "SET #p.#i = #p.#i - :q, #d.#i = #d.#i + :q, version = version + :one",
                            "ExpressionAttributeNames": {"#p": "pledged", "#d": "delivered", "#i": item},
                            "ExpressionAttributeValues": {":q": q, ":one": 1},
                        }
                    },
                ]
            )
        except ClientError as err:
            if err.response["Error"]["Code"] == "TransactionCanceledException":
                raise Conflict("not_picked", "Pick the bundle up before marking it delivered.")
            raise
        sh = self._get(f"SHELTER#{c['shelterId']}")
        self._emit("deliver", f"{volunteer} delivered {q} x {ITEMS[item]} to {sh['name']}", claimId=claim_id)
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
                                "UpdateExpression": "SET #s = :avail REMOVE claimId, holder, leaseUntil, shelterId",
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
        self._emit("release", f"{volunteer} released {c['bundleId']} back to stock", claimId=claim_id)
        return {"ok": True}

    def release_expired(self):
        now = self.clock()
        released = 0
        for it in self._scan_all():
            if it["pk"].startswith("CLAIM#") and it["status"] == "active" and int(it.get("leaseUntil", now + 1)) < now:
                if self._release(it, "expired"):
                    released += 1
                    self._emit("expired", f"{it['volunteer']}'s hold on {it['bundleId']} expired; back in stock", claimId=it["id"])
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
            self._emit("redirect", f"{c['volunteer']}'s run {c['id']} flagged: {reason}; {target}", claimId=c["id"])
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
            self._emit("rerouted", f"{volunteer} rerouted {c['id']} from {old['name']} to {new['name']}", claimId=claim_id)
            return {"ok": True, "shelterId": target}
        raise Conflict("busy", "Shelters kept changing. Try again.")

    def set_min_temp(self, shelter_id, temp_c):
        self.table.update_item(
            Key=self._key(f"SHELTER#{shelter_id}"),
            UpdateExpression="SET minTempC = :t",
            ExpressionAttributeValues={":t": Decimal(str(round(float(temp_c), 1)))},
        )
