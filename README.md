# Blanket Run 🧣

**Donated blankets and jackets, delivered to the coldest people first, with no two volunteers chasing the same bundle.**

Built for WeMakeDevs × AWS Builder Center **Winter Hacks** (17–20 December 2026). It runs on a laptop with AWS open source: **Cedar** decides who may do what, **Strands Agents** runs the dispatcher, the **AWS SAM** template and CLI describe and run the Lambda functions, and the data layer speaks the **DynamoDB** API (LocalStack or Amazon DynamoDB local, with an in-memory emulator as the last fallback).

![Volunteer view: a planned run from a collection point to the coldest shelter](docs/screenshot-volunteer.png)

## Why this exists

Every winter, Delhi's homeless die of cold. A volunteer NGO, the Centre for Holistic Development, counted about 474 homeless deaths in Delhi between mid-November 2024 and mid-January 2025 (officials disputed the figure). Delhi's shelter board runs close to 200 night shelters, and clothing drives collect thousands of blankets. Goonj, which runs one of India's largest winter clothing campaigns, puts it simply: the cold itself doesn't kill, the lack of warm clothing does. Sources are in [docs/RESEARCH.md](docs/RESEARCH.md).

The blankets exist. The hard part is the last kilometre at 10 PM, coordinated in a WhatsApp group:

- Two people reply "on it" to the same drop box. One shelter gets three cars, a colder one gets none.
- Someone says "I'll take the jackets" and goes quiet. The jackets sit in a box all night.
- A shelter gets help from another group, but drivers are already on the way.
- Nobody knows the delivery actually reached the shelter, or that a volunteer riding in fog got home.
- People sleeping under a flyover are not on anyone's list.

## What it does

| | |
|---|---|
| **Plan my run** | Say how you travel (on foot, cycle, scooter, auto, car). The planner picks one collection point and up to three drops that fit your vehicle, coldest first, and explains why: "48 of 60 items fit your car… coldest is Sarai Kale Khan (feels 3.6 °C). About 14 km, 48 min." |
| **Claim a whole run at once** | Every bundle in the run is claimed in **one DynamoDB transaction**: all of it or none of it. If someone grabs one bundle first, nothing is held and you get a re-plan. |
| **No double claims** | A claim holds the bundle for 45 minutes and reserves it against that place's need, with condition expressions. Two claims at the same instant: exactly one wins, the other is offered the nearest equivalent bundle. Press **Race two claims** to watch it. |
| **Coldest first** | Places are ranked by unmet need × tonight's cold, from **live Open-Meteo** hourly forecasts: lowest temperature, lowest *feels-like* temperature and lowest visibility between now and 9 AM. Labels follow IMD thresholds (cold-wave level at ≤ 4 °C, severe at ≤ 2 °C) and IMD fog categories. |
| **People sleeping outside** | Any volunteer can pin people sleeping in the cold on the map. The report becomes a place with needs (blankets per person, jackets if they have none), counts 1.5× as urgent as a shelter, pulls that spot's weather, and **expires after 3 hours**, because people move. |
| **Handoff codes** | Each shelter shows its caretaker a 4-digit code for tonight. The driver types it on arrival, so a delivery is *confirmed by the shelter*, not just claimed by the driver. Drivers never see codes. |
| **Live on the road** | Drivers share live location (or press **Simulate drive** in the demo). Shelters see who is coming and the ETA. If a driver goes quiet for 40 minutes, the coordinator sees "runs gone quiet" and the driver gets an **I'm safe** button. Fog on the route shows a ride-slow warning. |
| **Mid-route changes** | If a shelter cuts its need while drivers are on the way, the newest runs heading there are flagged with a one-tap **Reroute** to the coldest place that still needs that item. |
| **Shelter messages** | Caretakers paste a WhatsApp message in Hindi, Hinglish or English ("aaj raat 30 kambal chahiye bachon ke liye, aur 10 sweater"). The Strands agent reads it into structured needs; a rules parser takes over when no model is running. Nothing changes until a person presses Apply. |
| **Donor tracking** | Logging a donation returns a link (`#track/B-…`) the donor can open to watch their bundle go from drop box to shelter, including the handoff confirmation. |
| **Coordinator** | Live KPIs, a coldest-first board, an append-only ledger (claims, conflicts, Cedar denials, wrong codes, street reports), a one-tap **WhatsApp update** for the group, and **Ask the dispatcher**, a Strands agent that answers questions with live data. |

Everything updates live: the local server pushes changes to every open screen with Server-Sent Events, and screens fall back to polling every 2 seconds.

## Where AWS fits

The rules say the project must use AWS open source or AWS services, and that local builds are judged like deployed ones. Here is exactly where AWS is in the code, and what you can see on screen.

| AWS piece | What it does here | See it |
|---|---|---|
| **[Cedar](https://www.cedarpolicy.com/)** (AWS open source, via `cedarpy`) | Every API call is checked against [`policies.cedar`](backend/blanketrun/policies.cedar) before it runs: volunteers act only on their own claims, caretakers change only their own shelter, and a `forbid` policy keeps handoff codes away from drivers. Denials are written to the ledger. | Shelter tab: sign in as one shelter, show another, press Save → "Blocked by a Cedar policy". Coordinator KPI "actions blocked by Cedar". |
| **[Strands Agents](https://strandsagents.com/)** (AWS open source) | [`agent.py`](backend/blanketrun/agent.py): a dispatcher agent with five read-only tools (tonight's overview, bundles waiting, plan a run, drivers on the road, WhatsApp update). It reads and plans; it never claims or changes anything. The same SDK reads shelter messages in [`parse.py`](backend/blanketrun/parse.py). | Coordinator tab, **Ask the dispatcher**. Needs a model: Ollama on the laptop, or Amazon Bedrock with `AGENT_PROVIDER=bedrock`. |
| **DynamoDB API** (LocalStack or Amazon DynamoDB local) | Single-table design. `TransactWriteItems` with condition expressions for claims, whole runs, reroutes and deliveries (the code check is a condition: `handoffCode = :code`). Optimistic `version` on shelters, TTL on street reports, cancellation reasons mapped back to "who got there first". | The header shows which backend is live: `localstack`, `dynamodb-local` or `in-memory`. Verified end to end on Amazon DynamoDB local 3.3.2. |
| **[AWS SAM](https://aws.amazon.com/serverless/sam/)** (AWS open source) | [`template.yaml`](template.yaml): API Lambda behind an HTTP API, a sweeper Lambda on a 5-minute EventBridge schedule, DynamoDB with TTL, and S3 + CloudFront for the page. `sam validate --lint` passes. `scripts/sam-local.sh` runs the real Lambda handler in the SAM CLI's local Lambda container (needs Docker; not run on the build machine). | `sam validate --lint` → "valid SAM Template". |
| **Amazon Bedrock** (optional) | The Strands agent's model on AWS (`apac.amazon.nova-lite-v1:0` by default). Works from a laptop with AWS credentials, no deployment needed. | `AGENT_PROVIDER=bedrock python local_server.py` |

The local server ([`local_server.py`](backend/local_server.py)) calls the same Lambda router (`blanketrun.handler.route`) that API Gateway calls in the cloud, so the code you run locally is the code you would deploy.

## Run it

You need Python 3.12.

```bash
cd backend
pip install -r requirements-dev.txt
python local_server.py          # http://localhost:8787
```

The server looks for a local DynamoDB and says which one it found:

1. **LocalStack** on `localhost:4566`: `docker compose up -d` (LocalStack images since March 2026 ask for a free auth token in `.env`).
2. **Amazon DynamoDB local** on `localhost:8000`: `scripts/dynamodb-local.ps1` or `scripts/dynamodb-local.sh` (needs Java 17+, no Docker, no account).
3. Otherwise an **in-memory emulator** (moto), so the app always opens. The header says `in-memory`.

Options: `RESET=1` reseeds the demo data, `WEATHER=sample` keeps the seeded cold-wave readings instead of live Open-Meteo (useful offline, or to show a cold-wave night), `BACKEND=dynamodb-local` refuses to fall back.

**Turn on the agent** (optional). Either install [Ollama](https://ollama.com) and `ollama pull qwen2.5:3b`, or use Amazon Bedrock:

```bash
AGENT_PROVIDER=bedrock AWS_REGION=ap-south-1 python local_server.py   # needs AWS credentials with Bedrock access
```

Without a model, the dispatcher says how to start one, and the message reader uses its rules parser.

**Deploy** (optional, not needed to judge): `scripts/deploy.sh` runs `sam validate --lint`, `sam build`, `sam deploy`, then uploads `frontend/` to the bucket.

## Try this in 3 minutes

1. **Volunteer** tab: type a name, pick *Car*, press **Plan my run**, then **Claim whole run**. Press **Picked up all**, then **Simulate drive**: the dot moves on the map and the shelter's ETA counts down.
2. **Shelter** tab: sign in as that shelter. Its handoff code is on screen. Back on the Volunteer tab, enter a wrong code (rejected, logged), then the right one: "Delivered and confirmed".
3. Still in **Shelter**: choose a *different* shelter under *Showing* and press **Save** on a need. Cedar blocks it.
4. **Volunteer** → **Report people in the cold**, click the map, send. A pulsing red spot appears with tonight's feels-like temperature, for every open screen.
5. **Coordinator**: **Race two claims** (one wins, one is offered another bundle), **Copy WhatsApp update**, log a donation and open its tracking link.

## How we know it works

`cd backend && python -m pytest -q` runs 28 tests. 26 run anywhere (on the in-memory emulator); the other two repeat the hardest cases on a real local DynamoDB, one each for LocalStack and Amazon DynamoDB local, and are skipped when that one isn't running. The DynamoDB local run passes on the build machine (LocalStack was not run there).

- an 8-thread race on one bundle, five rounds: always exactly one winner;
- whole runs are all-or-nothing, and bundles to the same place merge into one reservation;
- a shelter can never be over-pledged; a need cut mid-route flags and reroutes the newest run;
- deliveries need the shelter's code; drivers never receive codes (Cedar, through the Lambda entrypoint);
- street reports derive needs from people and expire; overdue drivers are flagged until they check in;
- 150 random operations (claims, runs, street reports, pickups, deliveries, releases, need changes, reroutes, clock jumps), checking after **every** step that every place's pledged, delivered and open counts match its claims exactly;
- on Amazon DynamoDB local: six volunteers racing for one bundle and two drivers racing for overlapping whole runs (exactly one winner each), then a wrong code rejected and the right one accepted.

## Honest limits

- Distances are straight-line × 1.35, not road routing. ETAs are estimates.
- Identity is a demo header (`x-actor: volunteer:Asha`). In production it would come from a sign-in (for example a Cognito JWT authorizer on the HTTP API) and feed the same Cedar check.
- "Cold-wave level" is a label for one place's forecast using IMD's temperature thresholds, not an IMD declaration (which also needs departures from normal, two stations and two days).
- Street reports can be wrong or stale; that is why they expire after 3 hours.
- Server push (SSE) is local only. Behind API Gateway the page polls every 2 seconds.
- Not deployed for this submission: `template.yaml` passes `sam validate --lint`, but `sam build` and `sam deploy` were not run.
- On this machine the agent was tested only in its no-model path: there was no disk space for a local model. With Ollama or Bedrock it calls the same tools the tests exercise.

## Repo map

```
backend/blanketrun/   service.py (claims, runs, codes, street, ledger), handler.py (Lambda router + Cedar),
                      authz.py + policies.cedar, agent.py (Strands), parse.py, weather.py, seed.py, db.py
backend/local_server.py   laptop server: same router, SSE push, 5-minute sweeper
backend/tests/        28 tests
frontend/             one page, Leaflet map, no build step
template.yaml         AWS SAM: Lambda, HTTP API, EventBridge schedule, DynamoDB, S3 + CloudFront
docs/                 ARCHITECTURE.md, RESEARCH.md, DEMO_SCRIPT.md, SUBMISSION.md
```

Built with Claude Code (Anthropic) as the AI coding assistant. MIT licence.
