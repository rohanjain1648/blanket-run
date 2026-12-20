"""Turn a shelter's free-text message into structured needs.

Amazon Bedrock (Converse API) does the reading when USE_BEDROCK=1. A rules parser
covers English and Hinglish when Bedrock is off or fails. Either way the result is
a proposal: a person confirms it before any need changes.
"""
import json
import os
import re

from .service import ITEMS

HINDI_NUMBERS = {
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "das": 10,
    "bees": 20, "pachees": 25, "tees": 30, "chalis": 40, "chaalis": 40, "pachas": 50, "pachaas": 50, "sau": 100,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "hundred": 100,
}
KINDS = [
    ("thermal", r"thermal|inner|warmer"),
    ("jacket", r"jacket|sweater|swetar|sweatshirt|hoodie|coat|jersey"),
    ("blanket", r"blanket|kambal|kambel|razai|rajai|quilt|duvet|chadar"),
]
CHILD = r"\b(?:child\w*|kids?|bach\w*|bacch\w*|baby|babies|infants?|ladk[ie]\w*)\b"
SET_WORDS = r"\bonly\b|\bsirf\b|\bab\b|\bnow need\b|\bcancel\b|\breduce\b|\bkam\b|\bno more\b|\benough\b|\bbas\b"


def _number(token):
    if token.isdigit():
        return int(token)
    return HINDI_NUMBERS.get(token.lower())


def parse_rules(text):
    lowered = text.lower()
    items = {}
    # "30 kambal bachon ke liye aur 10 sweater": the child marker belongs to its own clause only
    for clause in re.split(r"\baur\b|\band\b|\bplus\b|[,;.\n]", lowered):
        _parse_clause(clause, items)
    mode = "set" if re.search(SET_WORDS, lowered) else "add"
    return {"items": items, "mode": mode, "parsedBy": "rules"}


def _parse_clause(clause, items):
    tokens = re.findall(r"[a-z]+|\d+", clause)
    for idx, tok in enumerate(tokens):
        kind = next((k for k, pat in KINDS if re.fullmatch(f"(?:{pat})s?", tok)), None)
        if not kind:
            continue
        qty = None
        for back in range(1, 5):  # nearest number before the noun
            if idx - back >= 0 and _number(tokens[idx - back]) is not None:
                qty = _number(tokens[idx - back])
                break
        if qty is None:
            for fwd in range(1, 3):
                if idx + fwd < len(tokens) and _number(tokens[idx + fwd]) is not None:
                    qty = _number(tokens[idx + fwd])
                    break
        if qty is None:
            continue
        window = clause
        if kind == "thermal":
            key = "thermal"
        else:
            key = f"{kind}_{'child' if re.search(CHILD, window) else 'adult'}"
        items[key] = items.get(key, 0) + qty


SYSTEM = (
    "You read messages from winter night shelters in India asking for warm clothing. "
    "Messages may mix Hindi and English. Reply with only one JSON object and nothing else: "
    '{"items": {"<item>": <int>}, "mode": "add" or "set", "note": "<short English summary>"}. '
    f"Allowed items: {', '.join(ITEMS)}. Use *_child for children or babies, *_adult otherwise. "
    "Sweaters, coats and hoodies count as jackets; razai, kambal and quilts count as blankets. "
    '"mode" is "set" when the shelter states a new total or says it needs less, and "add" when it asks for more. '
    "Leave out anything you cannot map to an allowed item. Never invent quantities."
)


def _validated(raw, parsed_by):
    match = re.search(r"\{.*\}", raw, re.S)
    data = json.loads(match.group(0))
    items = {}
    for k, v in (data.get("items") or {}).items():
        if k in ITEMS and int(v) > 0:
            items[k] = int(v)
    mode = data.get("mode") if data.get("mode") in ("add", "set") else "add"
    return {"items": items, "mode": mode, "note": str(data.get("note", ""))[:200], "parsedBy": parsed_by}


def parse_with_agent(text):
    """Strands Agents with the configured model (Ollama locally, Bedrock on AWS)."""
    from .agent import _model, model_ready

    ok, detail = model_ready()
    if not ok:
        raise RuntimeError(detail)
    from strands import Agent  # imported only when a model is there to talk to

    agent = Agent(model=_model(), tools=[], system_prompt=SYSTEM, callback_handler=None)
    return _validated(str(agent(text[:1500])), f"Strands agent · {detail}")


def parse_request(text, use_ai=True):
    text = (text or "").strip()
    if not text:
        return {"items": {}, "mode": "add", "parsedBy": "none"}
    rules = parse_rules(text)
    if use_ai:
        try:
            result = parse_with_agent(text)
            if result["items"]:
                return result
            rules["warning"] = "The model found no items; showing the rules parser's reading"
        except Exception as exc:  # never block a shelter on a model
            rules["warning"] = f"AI reader unavailable ({str(exc)[:80]}); used the rules parser"
    return rules
