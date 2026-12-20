"""Dispatcher agent built with Strands Agents (AWS open source).

The agent reads the live board and plans runs through tools. It never claims,
moves or edits anything: a person does that with one tap after reading the plan.

Model: Ollama on your machine by default (AGENT_PROVIDER=ollama, OLLAMA_MODEL),
or Amazon Bedrock on AWS (AGENT_PROVIDER=bedrock, BEDROCK_MODEL_ID).
"""
import json
import os
import threading

from .service import ITEMS, VEHICLES

SYSTEM = """You are the night dispatcher for Blanket Run, a volunteer group delivering donated
blankets, jackets and thermals to night shelters and to people sleeping outside in a North Indian winter.
Always call tools to get facts. Never invent shelters, bundles, numbers or temperatures.
Put the coldest unmet need first: people sleeping outside before shelters, then lower feels-like temperature.
You can only read and plan. To act, a volunteer presses Claim in the app. Say so when you propose a run.
Answer in at most 8 short lines. If asked for a WhatsApp message, keep it friendly and use Hinglish only if asked."""

_lock = threading.Lock()


def provider():
    return os.environ.get("AGENT_PROVIDER", "ollama").lower()


def _model():
    if provider() == "bedrock":
        from strands.models import BedrockModel

        return BedrockModel(model_id=os.environ.get("BEDROCK_MODEL_ID", "apac.amazon.nova-lite-v1:0"), temperature=0.2)
    from strands.models.ollama import OllamaModel

    return OllamaModel(
        host=os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434"),
        model_id=os.environ.get("OLLAMA_MODEL", "qwen2.5:3b"),
        temperature=0.2,
        keep_alive="30m",
    )


_ready_cache = {"at": 0.0, "value": None}


def model_ready():
    """Cheap check so the UI can say how to turn the agent on instead of hanging.
    Cached for 10 seconds so a busy screen does not probe Ollama on every request."""
    if provider() == "bedrock":
        return True, "Amazon Bedrock"
    import time
    import urllib.request

    if _ready_cache["value"] and time.time() - _ready_cache["at"] < 10:
        return _ready_cache["value"]
    host = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
    want = os.environ.get("OLLAMA_MODEL", "qwen2.5:3b")
    try:
        with urllib.request.urlopen(f"{host}/api/tags", timeout=2) as resp:
            names = [m["name"] for m in json.loads(resp.read()).get("models", [])]
        if not any(n == want or n.split(":")[0] == want for n in names):
            value = (False, f"Ollama is running but {want} is not pulled. Run: ollama pull {want}")
        else:
            value = (True, f"Ollama ({want})")
    except Exception:
        value = (False, f"Ollama is not running. Start it, then run: ollama pull {want}")
    _ready_cache.update(at=time.time(), value=value)
    return value


def build_tools(svc):
    from strands import tool

    @tool
    def tonight_overview() -> str:
        """Shelters and street spots ranked by urgency: open needs, tonight's feels-like low, cold-wave and fog level."""
        st = svc.state()
        rows = []
        for s in st["shelters"][:8]:
            gaps = {ITEMS[k]: v for k, v in s["open"].items() if v > 0}
            rows.append({
                "id": s["id"], "name": s["name"], "kind": s.get("kind", "shelter"), "feelsMinC": s.get("feelsMinC"),
                "coldClass": s.get("coldClass"), "fogClass": s.get("fogClass"), "openNeeds": gaps,
                "runsOnTheWay": sum(1 for c in st["claims"] if c["shelterId"] == s["id"] and c["status"] in ("active", "picked")),
            })
        return json.dumps(rows)

    @tool
    def bundles_waiting() -> str:
        """Bundles at collection points that nobody has claimed yet, grouped by point."""
        st = svc.state()
        points = {p["id"]: p["name"] for p in st["points"]}
        out = {}
        for b in st["bundles"]:
            if b["status"] == "available":
                out.setdefault(points.get(b["pointId"], b["pointId"]), []).append(f"{b['id']}: {b['qty']} x {ITEMS[b['item']]}")
        return json.dumps(out)

    @tool
    def plan_run(vehicle: str, start_point_id: str = "") -> str:
        """Plan the best run for one volunteer. vehicle is one of foot, cycle, scooter, auto, car.
        start_point_id is a collection point id like P1 to P4, or empty to let the planner choose."""
        vehicle = vehicle.lower().strip()
        if vehicle not in VEHICLES:
            vehicle = "scooter"
        plan = svc.plan_run(vehicle, point_id=start_point_id or None)
        if not plan.get("legs"):
            return plan.get("message", "Nothing to plan")
        return json.dumps({"why": plan["why"], "stops": [{"name": s["name"], "items": [f"{l['qty']} x {ITEMS[l['item']]} ({l['bundleId']})" for l in s["items"]]} for s in plan["stops"]]})

    @tool
    def volunteers_on_the_road() -> str:
        """Runs in progress, who is driving, and any that have gone quiet (overdue) and need a check-in call."""
        st = svc.state()
        names = {s["id"]: s["name"] for s in st["shelters"]}
        return json.dumps([
            {"volunteer": c["volunteer"], "status": c["status"], "to": names.get(c["shelterId"], c["shelterId"]), "items": f"{c['qty']} x {ITEMS[c['item']]}", "overdue": bool(c.get("overdue"))}
            for c in st["claims"] if c["status"] in ("active", "picked")
        ])

    @tool
    def whatsapp_update() -> str:
        """The current WhatsApp-ready group update, generated from live data."""
        return svc.digest()["text"]

    return [tonight_overview, bundles_waiting, plan_run, volunteers_on_the_road, whatsapp_update]


def ask(svc, question):
    ok, detail = model_ready()
    if not ok:
        return {"ok": False, "error": "model_unavailable", "message": detail}
    from strands import Agent

    question = (question or "").strip()[:500]
    if not question:
        return {"ok": False, "error": "empty", "message": "Ask the dispatcher something."}
    with _lock:  # one question at a time on a laptop CPU
        agent = Agent(model=_model(), tools=build_tools(svc), system_prompt=SYSTEM, callback_handler=None)
        result = agent(question)
    used = []
    for msg in agent.messages:
        for block in msg.get("content", []):
            if "toolUse" in block:
                used.append(block["toolUse"]["name"])
    return {"ok": True, "answer": str(result).strip(), "tools": used, "model": detail}
