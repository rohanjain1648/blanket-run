"""Authorization with Cedar (AWS open source policy language), via cedarpy.

The actor comes from the `x-actor` header ("volunteer:Asha", "shelter:S2",
"coordinator:hq"). In this demo the header is trusted; on AWS it would be filled
from an Amazon Cognito token by the API, and the same policies would apply.
"""
import json
import re
from pathlib import Path

import cedarpy

POLICIES = (Path(__file__).with_name("policies.cedar")).read_text(encoding="utf-8")
ROLES = {"volunteer", "shelter", "coordinator"}
_POLICY_IDS = re.findall(r'@id\("([^"]+)"\)', POLICIES)


def actor_from_headers(headers):
    raw = ""
    for k, v in (headers or {}).items():
        if k.lower() == "x-actor":
            raw = (v or "").strip()
    role, _, ident = raw.partition(":")
    role, ident = role.strip().lower(), ident.strip()[:40]
    if role not in ROLES or not ident:
        return {"role": "public", "id": "anonymous", "name": "", "shelterId": ""}
    return {
        "role": role,
        "id": ident,
        "name": ident if role == "volunteer" else "",
        "shelterId": ident if role == "shelter" else "",
    }


def _uid(kind, ident):
    return {"__entity": {"type": kind, "id": str(ident)}}


def check(actor, action, resource_type="App", resource_id="blanketrun", resource_attrs=None):
    """Return (allowed, detail). `detail` names the deciding policies."""
    principal_id = f"{actor['role']}:{actor['id']}"
    entities = [
        {"uid": _uid("User", principal_id), "attrs": {"role": actor["role"], "name": actor.get("name", ""), "shelterId": actor.get("shelterId", "")}, "parents": []},
        {"uid": _uid(resource_type, resource_id), "attrs": dict(resource_attrs or {}), "parents": []},
    ]
    request = {
        "principal": f'User::{json.dumps(principal_id)}',
        "action": f'Action::{json.dumps(action)}',
        "resource": f'{resource_type}::{json.dumps(str(resource_id))}',
        "context": {},
    }
    result = cedarpy.is_authorized(request, POLICIES, entities)
    reasons = list(getattr(result.diagnostics, "reasons", []) or [])
    named = [_name(r) for r in reasons]
    return result.allowed, named


def _name(policy_ref):
    m = re.fullmatch(r"policy(\d+)", str(policy_ref))
    if m and int(m.group(1)) < len(_POLICY_IDS):
        return _POLICY_IDS[int(m.group(1))]
    return str(policy_ref)
