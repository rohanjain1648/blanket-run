# Blanket Run 🧣

**Donated blankets and jackets, delivered to the coldest people first, with no two volunteers chasing the same bundle.**

Blanket Run is a live dispatch board for volunteer groups running winter clothing drives. Volunteers, shelter caretakers and coordinators share one map, one set of numbers and one ledger, updated on every screen as it happens.

Built for the WeMakeDevs × AWS Builder Center **Winter Hacks** (17–20 December 2026). It runs on a laptop with AWS open source:

- **Cedar** decides who may do what.
- **Strands Agents** runs the dispatcher.
- **AWS SAM** describes the Lambda functions and their infrastructure.
- The data layer speaks the **DynamoDB** API, through Amazon DynamoDB local or LocalStack.

![Volunteer view: a planned run from a collection point to the coldest shelter](docs/screenshot-volunteer.png)

---

## Contents

1. [Why this exists](#why-this-exists)
2. [One night with Blanket Run](#one-night-with-blanket-run)
3. [Features](#features)
4. [Where AWS fits](#where-aws-fits)
5. [Architecture](#architecture)
6. [How the hard parts work](#how-the-hard-parts-work)
7. [Run it locally](#run-it-locally)
8. [Configuration](#configuration)
9. [API reference](#api-reference)
10. [Testing](#testing)
11. [Deploying to AWS (optional)](#deploying-to-aws-optional)
12. [Project structure](#project-structure)
13. [Honest limits](#honest-limits)
14. [What's next](#whats-next)
15. [Credits](#credits)

---

## Why this exists

Every winter, people sleeping rough in North India die of cold.

- **Deaths.** The Centre for Holistic Development, a Delhi NGO, counted about 474 homeless deaths in the city between mid-November 2024 and mid-January 2025. Officials disputed the figure.
- **Shelters.** Delhi's shelter board runs close to 200 night shelters and adds tents and night rescue teams each winter.
- **Clothing.** Goonj, which runs one of India's largest winter clothing campaigns, puts it plainly: the cold itself doesn't kill, the lack of warm clothing does.

Every figure is sourced in [docs/RESEARCH.md](docs/RESEARCH.md).

The blankets exist; collection drives fill drop boxes across the city. What fails is the last kilometre at 10 PM, coordinated in a WhatsApp group:

| What goes wrong | What Blanket Run does |
|---|---|
| Two people reply "on it" to the same drop box. One shelter gets three cars, a colder one gets none. | Claims are DynamoDB transactions. Exactly one claim wins; the other volunteer is offered the nearest equivalent bundle. |
| "I'll take the jackets", and then silence. The jackets sit in the box all night. | Every claim is a 45-minute hold. If nobody picks the bundle up, it goes back to stock automatically. |
| Nobody knows which shelter is coldest tonight. | Places are ranked by unmet need × tonight's feels-like low, from live forecasts. |
| A shelter gets help from another group while drivers are on the way. | The newest runs heading there are flagged with a one-tap reroute to the next coldest place. |
| "Delivered!", but was it? | The shelter's caretaker gives the driver a 4-digit handoff code, checked inside the delivery transaction. |
| A volunteer riding through fog at midnight goes quiet. | Silent drivers are flagged after 40 minutes and get an "I'm safe" button. Fog on the route shows a ride-slow warning. |
| The family under the flyover is on nobody's list. | Any volunteer can pin people sleeping outside. The pin becomes a destination with its own needs and weather, and it expires after 3 hours. |

---

## One night with Blanket Run

**21:00, the Coordinator.** Priya opens the board. The header reads *"feels 1.9 °C at Yamuna Pushta shelter · cold-wave level · dense fog tonight"*. The board lists places coldest-unmet-need first. She presses **Copy WhatsApp update** and pastes it into the volunteers' group. It lists the coldest needs, what is waiting in which drop box, and the link.

**21:10, a Volunteer.** Asha has a car. She opens the link, types her name, picks *Car* and presses **Plan my run**. The planner answers in words: *"48 of 60 items fit your car. Picks up at Mayur Vihar Phase 1 centre, 1 drop, coldest is Sarai Kale Khan shelter (feels 3.6 °C). About 14 km, 48 min."* A purple route appears on the map. She presses **Claim whole run**. All four bundles are hers, or none would have been.

**21:12, someone else tries the same bundle.** Vikram taps one of those bundles a second later. He is told Asha has it and is offered the same item from another drop box.

**21:40, on the road.** Asha presses **Picked up all**. Her dot moves on everyone's map. At the shelter, the caretaker's screen shows *"Asha · 20 adult blankets, 20 child blankets, 8 child jackets · ETA 9 min"*.

**21:55, the handoff.** The caretaker reads out tonight's code. Asha types it, and the delivery is confirmed by the shelter, not just claimed by the driver. A wrong code changes nothing and is written to the ledger.

**22:20, a street report.** Driving back, Asha sees four people, two of them children, under the Moolchand flyover. She presses **Report people in the cold** and taps the map. A pulsing red pin appears on every screen with that spot's feels-like temperature and needs: four blankets, plus jackets because they have none. It outranks the shelters and will disappear at 01:20 unless someone is already on the way.

**22:30, the Shelter.** Another group drops off 30 blankets at Kashmere Gate. The caretaker pastes *"ab sirf 10 kambal chahiye"* ("now we only need 10 blankets") into **Paste a message instead**, checks the preview (*Adult blanket: 40 → 10*) and applies it. Two drivers heading there get a red card: *"Kashmere Gate no longer needs this. Take it to Nizamuddin family shelter instead?"*

**23:30, the Donor.** The Mehta family, who dropped off ten blankets in the afternoon, open their tracking link. *Delivered. The shelter confirmed it with their handoff code.*

---

## Features

### Volunteer

- **Plan my run.** Pick how you travel. The planner fills that vehicle from one collection point with up to three drops, coldest first, and explains the plan in one sentence. The route is drawn on the map.

  | Vehicle | Carries up to | Assumed speed |
  |---|---|---|
  | On foot | 6 items | 4.5 km/h |
  | Cycle | 10 | 12 km/h |
  | Scooter | 20 | 20 km/h |
  | Auto-rickshaw | 40 | 18 km/h |
  | Car | 60 | 22 km/h |

- **Claim a whole run.** One transaction for every bundle, destination and claim. If anyone took a bundle first, nothing is held and you get a **Plan again** button.
- **Claim a single bundle.** Each waiting bundle has a destination picker sorted by urgency.
- **Run card.** Bundles are grouped by stop and show the arrival time, feels-like temperature and fog warning. A hold countdown runs until pickup. Actions: **Picked up all**, **Simulate drive** (demo), **Deliver here** with the handoff code, **Release**, **Reroute**, **I'm safe**.
- **Share live location.** The browser's location is sent every 10 seconds while you are on a run.
- **Report people in the cold.** Pin the place on the map or use your location. Give the number of people and children and whether they lack warm clothes. The report expires after 3 hours.

### Shelter caretaker

- **Tonight at a glance.** Feels-like temperature, cold and fog labels, and the shelter's rank by urgency.
- **Handoff code.** A 4-digit code to tell drivers in person, with a **New code** button.
- **Coming your way.** Who is on the road, what they carry, and a live arrival time.
- **Needs table.** Need, coming, received and still open, per item, editable.
- **Paste a message instead.** Hindi, Hinglish or English. The message is read into structured changes ("Child blanket: 0 → 30") and nothing is saved until you press **Apply**.
- **Cedar demo built in.** Sign in as one shelter and view another: you can look but not change it, and its code is hidden.

### Coordinator

- **KPIs.** Items delivered (and how many were confirmed by code), items on the road, still needed, double claims stopped, street reports open, runs gone quiet, actions blocked by Cedar, live claims.
- **Coldest unmet need first.** Every place with its gaps, temperature, fog flag and a progress bar. Quiet drivers are named so you can call them.
- **Race two claims.** Fires two claims at one bundle at the same instant, to show the guarantee.
- **Copy WhatsApp update.** A ready-to-paste summary for the volunteers' group.
- **Refresh tonight's weather.** Pulls Open-Meteo for every place now. This also happens every 5 minutes.
- **Ask the dispatcher.** The Strands agent answers questions like *"Which place needs help most urgently, and why?"* or *"What run should a car at Karol Bagh do?"* using live data.
- **Log a donation.** Logs the bundle and returns a tracking link for the donor.
- **Ledger.** Every claim, run, pickup, delivery, conflict, Cedar denial, wrong code, street report, reroute and weather refresh, newest first.
- **Under the hood.** Names the data store in use, the Cedar denials tonight and the agent SDK.

### Donor

- **Tracking link** (`#track/B-…`). Shows the bundle's status, where it is going and how cold it is there, a timeline, and the shelter's code confirmation once delivered.

### Everyone

- **Live updates.** The local server pushes every change to every open screen with Server-Sent Events. Screens fall back to polling every 2 seconds, and the header shows the change counter and data store.

![Shelter view: handoff code, incoming run with live arrival time, needs table](docs/screenshot-shelter.png)

---

## Where AWS fits

The hackathon requires using AWS open source or AWS services, and asks the demo video to show it. It judges local and deployed builds the same way. Here is exactly where AWS is in the code and how to see it on screen.

| AWS piece | What it does here | How to see it |
|---|---|---|
| **[Cedar](https://www.cedarpolicy.com/)** (AWS open source, Python bindings `cedarpy`) | Authorizes every API call before it touches data, from [`policies.cedar`](backend/blanketrun/policies.cedar). Also decides, per shelter, whether the caller may see its handoff code. | Shelter tab: show another shelter and press **Save** → *"Blocked by a Cedar policy"*. KPI *actions blocked by Cedar*. Ledger entries of kind `denied`. |
| **[Strands Agents](https://strandsagents.com/)** (AWS open source) | The coordinator's dispatcher agent ([`agent.py`](backend/blanketrun/agent.py)) with five read-only tools, and the shelter message reader ([`parse.py`](backend/blanketrun/parse.py)). | Coordinator tab → **Ask the dispatcher**. The answer lists the tools it used. Needs a model (below). |
| **Amazon DynamoDB local** / **LocalStack** (DynamoDB API) | Single-table design; every state change is a `TransactWriteItems` with condition expressions; TTL expires street reports. | Startup line: *"data: Amazon DynamoDB local at http://localhost:8000"*. The header shows `dynamodb-local`. |
| **[AWS SAM](https://aws.amazon.com/serverless/sam/)** (AWS open source) | [`template.yaml`](template.yaml) covers the API Lambda (HTTP API), a sweeper Lambda on a 5-minute EventBridge schedule, DynamoDB with TTL and point-in-time recovery, and a private S3 bucket behind CloudFront. | `sam validate --lint` → *"is a valid SAM Template"*. |
| **Amazon Bedrock** (optional) | The model behind the Strands agent on AWS, or from a laptop with credentials (`AGENT_PROVIDER=bedrock`). | Agent status reads *"Strands Agents · Amazon Bedrock"*. |

The laptop server ([`local_server.py`](backend/local_server.py)) calls **the same Lambda router** (`blanketrun.handler.route`) that API Gateway would call. What you run locally is what you would deploy.

---

## Architecture

```mermaid
flowchart LR
  subgraph Browsers["Phones and laptops (one page, Leaflet map)"]
    V[Volunteer]
    S[Shelter caretaker]
    C[Coordinator]
    D[Donor tracking link]
  end

  subgraph Server["Same code: local_server.py on a laptop / Lambda behind API Gateway on AWS"]
    R["Lambda router<br/>blanketrun.handler.route"]
    Z["Cedar check<br/>authz.py + policies.cedar"]
    SV["Service<br/>claims, runs, codes, street reports, ledger"]
    AG["Strands Agents dispatcher<br/>read-only tools"]
    SW["Sweeper every 5 min<br/>release lapsed holds, refresh weather"]
  end

  DB[("DynamoDB API<br/>DynamoDB local · LocalStack · AWS")]
  OM["Open-Meteo<br/>hourly temperature, feels-like, visibility"]
  LLM["Model<br/>Ollama or Amazon Bedrock"]

  V & S & C & D -- "HTTP /api/* + x-actor" --> R
  R -- "SSE /api/stream (local)" --> V & S & C
  R --> Z --> SV --> DB
  R --> AG --> SV
  AG --> LLM
  SW --> SV
  SW --> OM
```

**Request path.** Every request names an actor (`x-actor: volunteer:Asha`, `shelter:S2`, `coordinator:hq`, or none for the public). The router maps the route to a Cedar action and resource and asks Cedar. Only then does it call the service. Denied calls return `403` with the reason and are written to the ledger.

**Data store selection** (local server): LocalStack on `:4566` if it answers, else DynamoDB local on `:8000`, else an in-memory emulator (moto), so the app always opens. It always says which one it is using.

**Live sync.** Every write bumps a counter (`META/SEQ`). The local server watches it four times a second and pushes the new number to every open page. Each page then fetches `/api/state?since=<seq>`, which returns `{"unchanged": true}` after one read when nothing moved.

### Data model (one table, `pk` + `sk`)

| `pk` | Holds |
|---|---|
| `POINT#P1` | Collection point: name, location |
| `BUNDLE#B-101` | Item, quantity, donor, status (`available` → `claimed` → `picked` → `delivered`), holder, claim, hold expiry |
| `SHELTER#S1` | A shelter (`kind: shelter`) or a street report (`kind: street`, people, children, reporter, `expiresAt`, `ttl`). Per-item maps: `needs`, `open`, `pledged`, `delivered`. Weather: `minTempC`, `feelsMinC`, `minVisM`. Shelters also hold `handoffCode` and an optimistic `version`. |
| `CLAIM#C-…` | Bundle, place, volunteer, item, quantity, status (`active` / `picked` / `delivered` / `released`), hold expiry, run, vehicle, last location and time, `verified`, optional `redirect` |
| `RUN#R-…` | Volunteer, vehicle, claims, load |
| `META` / `SEQ` | Change counter |
| `EVT` / `<seq>` | Ledger entry, kept 7 days (TTL) |

The invariant, checked by the tests after every operation, for every place and item:

```
pledged   = Σ qty of its active + picked claims
delivered = Σ qty of its delivered claims
open      = max(0, needs − pledged − delivered)
```

Every bundle has at most one live claim, and it matches the bundle's `claimId`. More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## How the hard parts work

### 1. No double claims: one transaction, all the conditions

A claim is two promises at once: *this bundle is mine* and *this place will get these items*. They succeed together or not at all:

```
TransactWriteItems
  Update BUNDLE#B-101   SET status = claimed …        IF status = available
  Update SHELTER#S3     SET open.x -= q, pledged.x += q IF open.x >= q
  Put    CLAIM#C-…                                     IF attribute_not_exists(pk)
```

When two volunteers press Claim at the same instant, DynamoDB lets one transaction through. The other is cancelled, and its `CancellationReasons` say which condition failed:

- **Bundle taken:** *"Asha claimed B-101 first"*, plus the nearest bundles of the same item.
- **Place covered:** the coldest places that still need that item.

### 2. Whole runs: all or nothing

A run puts every bundle, every destination and every claim, plus a `RUN#` record, into one transaction. DynamoDB allows only one operation per item in a transaction. So bundles going to the same place are merged into a single update that reserves several items at once, with one condition per item.

### 3. Deliveries confirmed by the shelter

The delivery transaction checks the claim (`status = picked AND volunteer = :me`) and the bundle (`claimId = :c`). For shelters it also checks `handoffCode = :code` on the place itself. A wrong code cancels everything, so nothing moves, and a `badcode` entry is logged. Street reports have no caretaker, so no code is needed there.

### 4. Who may do what: Cedar

```cedar
// Volunteers move only their own runs forward.
@id("volunteers-own-runs")
permit (principal, action in [Action::"pickup", Action::"deliver", Action::"release",
                              Action::"reroute", Action::"shareLocation", Action::"checkIn"],
        resource is Claim)
when { principal.role == "volunteer" && resource.volunteer == principal.name };

// A driver must hear the code from the caretaker in person.
@id("drivers-never-see-codes")
forbid (principal, action == Action::"viewHandoffCode", resource)
when { principal.role == "volunteer" };
```

| Who | May |
|---|---|
| Anyone | Read the board, track a bundle, report people in the cold |
| Volunteer | Plan, claim and claim runs. Pick up, deliver, release, reroute, share location and check in, **on their own claims only** |
| Caretaker | Update needs, see and rotate the code, have messages read, **for their own shelter only** |
| Coordinator | Everything, including logging donations, the agent, the weather refresh and the demo tools |
| Volunteer (forbid) | Never see a handoff code, whatever else applies |

The state endpoint asks Cedar `viewHandoffCode` for every shelter and blanks the codes the caller may not see.

### 5. Coldest first

```
coldness = 1 + max(0, 15 °C − tonight's feels-like minimum) / 5     (× 1.5 for people sleeping outside)
urgency  = open items × coldness
```

The weather comes from Open-Meteo's hourly `temperature_2m`, `apparent_temperature` and `visibility` for each place, from now until 9 AM, India time.

- **Cold labels** use the India Meteorological Department's (IMD) thresholds for the plains: *severe cold-wave level* at an actual minimum ≤ 2 °C, *cold-wave level* at ≤ 4 °C, *cold night* at ≤ 10 °C.
- **Fog labels** come from the lowest visibility: very dense < 50 m, dense < 200 m, moderate < 500 m, shallow < 1 km.

### 6. The planner

The planner is greedy and explainable rather than optimal:

1. Consider up to three collection points near the driver (every point when the driver gives no location).
2. Take bundles largest first while they fit the vehicle.
3. Send each bundle to the place with the best coldness per kilometre, preferring places already on the route, with at most three stops.
4. Order the stops by nearest neighbour.
5. Score each candidate run by cold-weighted items per kilometre and keep the best.

Distance is straight-line × 1.35. Time adds 5 minutes per stop.

### 7. Leases, mid-route changes and safety

- **Holds.** A claim holds its bundle for 45 minutes. Lapsed holds are released by the sweeper, and by any read of the board.
- **Releases.** A release reads the place first, so a need cut while the run was out doesn't wrongly re-open items. It then writes conditioned on the place's `version`, retrying on a clash.
- **Need cuts.** Cutting a need below what is already promised flags the newest runs heading there with a suggested reroute. The reroute is one transaction across the claim, both places and the bundle.
- **Quiet drivers.** A picked-up claim with no location update for 40 minutes is `overdue` until the driver moves or presses **I'm safe**.

### 8. The agent reads; people act

The dispatcher is a Strands `Agent` with a short system prompt: read and plan only, coldest first, at most 8 lines. It has five tools over the live service:

| Tool | Returns |
|---|---|
| `tonight_overview` | Places by urgency with temperatures, fog and open needs |
| `bundles_waiting` | What is waiting at each collection point |
| `plan_run(vehicle, start_point_id)` | The same planner the volunteers use |
| `volunteers_on_the_road` | Live runs, arrival times, quiet drivers |
| `whatsapp_update` | The group digest |

It cannot claim, deliver or change needs. The message reader uses the same SDK with no tools. Its JSON is validated against the item list, and a rules parser that knows Hinglish and Hindi number words takes over when no model is running.

![Coordinator view: KPIs, race result, under the hood, dispatcher](docs/screenshot-coordinator.png)

---

## Run it locally

**You need:** Python 3.12. Optionally Java 17+ (for DynamoDB local), Docker (for LocalStack), and Ollama or AWS credentials (for the agent).

```bash
git clone https://github.com/rohanjain1648/blanket-run
cd blanket-run/backend
pip install -r requirements-dev.txt
```

**1. Start a local DynamoDB** (recommended; pick one):

```bash
# Amazon DynamoDB local on :8000 (Java, no Docker, no account). Downloads it on first run.
../scripts/dynamodb-local.sh          # Windows: ..\scripts\dynamodb-local.ps1

# or LocalStack on :4566 (Docker). Images since March 2026 want a free auth token in .env.
docker compose -f ../docker-compose.yml up -d
```

Skip this step and the app still opens, on the in-memory emulator.

**2. Start the app:**

```bash
python local_server.py                # http://localhost:8787
```

```
Blanket Run on http://localhost:8787
  data:  Amazon DynamoDB local at http://localhost:8000
  agent: Ollama is not running. Start it, then run: ollama pull qwen2.5:3b
```

**3. (Optional) Turn on the agent:**

```bash
# a local model
ollama pull qwen2.5:3b                # then restart local_server.py

# or Amazon Bedrock, no deployment needed
AGENT_PROVIDER=bedrock AWS_REGION=ap-south-1 python local_server.py
```

Open http://localhost:8787 for the landing page, or go straight to the live board at http://localhost:8787/app.html. Open the board in two browser windows, for example one as a volunteer and one as a shelter, to watch changes arrive live.

### Try this in 3 minutes

1. **Volunteer:** type a name, pick *Car*, press **Plan my run**, then **Claim whole run**. Press **Picked up all**, then **Simulate drive**. The dot moves and the shelter's arrival time counts down.
2. **Shelter:** sign in as that shelter. Tonight's code is on screen. Back on Volunteer, enter a wrong code (rejected and logged), then the right one: *"Delivered and confirmed"*.
3. **Shelter:** under *Showing*, choose a different shelter and press **Save** on a need. Cedar blocks it.
4. **Volunteer:** press **Report people in the cold**, tap the map and send. A pulsing red pin appears on every screen.
5. **Coordinator:** press **Race two claims**, then **Copy WhatsApp update**. Log a donation and open its tracking link.

The full video script is in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

---

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8787` | Local server port |
| `BACKEND` | `auto` | `auto`, `localstack`, `dynamodb-local` or `memory`. A named backend refuses to fall back. |
| `LOCALSTACK_URL` | `http://localhost:4566` | Where to look for LocalStack |
| `DYNAMODB_LOCAL_URL` | `http://localhost:8000` | Where to look for DynamoDB local |
| `DYNAMODB_ENDPOINT` | *(unset)* | Set by the server for local stores; leave unset on AWS |
| `TABLE_NAME` | `BlanketRun` | DynamoDB table |
| `RESET` | *(unset)* | `1` wipes and reseeds the demo data on start |
| `WEATHER` | `live` | `sample` keeps the seeded cold-wave readings instead of Open-Meteo (offline, or to show a cold-wave night) |
| `AGENT_PROVIDER` | `ollama` | `ollama` or `bedrock` |
| `OLLAMA_HOST` / `OLLAMA_MODEL` | `http://127.0.0.1:11434` / `qwen2.5:3b` | Local model |
| `BEDROCK_MODEL_ID` | `apac.amazon.nova-lite-v1:0` | Bedrock model or inference profile |
| `DEMO_MODE` | `1` | `0` turns off **Reset demo** (the reseed endpoint) for a real night |

**Demo data:** four collection points (Lajpat Nagar, Karol Bagh, North Campus, Mayur Vihar), five Delhi night shelters, one street report under the Kashmere Gate ISBT flyover, and 14 bundles. **Reset demo** restores it.

---

## API reference

All routes are JSON. Identity comes from the `x-actor` header (`volunteer:<name>`, `shelter:<id>`, `coordinator:<id>`); without it the caller is public. The *Cedar action* column is what [`policies.cedar`](backend/blanketrun/policies.cedar) checks.

| Method and path | Cedar action | Body / query | Does |
|---|---|---|---|
| `GET /api/state` | `read` | `?since=<seq>` | Full board: points, bundles, places, claims, events, vehicles. Codes only for callers allowed to see them. |
| `GET /api/stream` | n/a | | Server-Sent Events with the change counter (local server only) |
| `GET /api/digest` | `read` | `?base=<url>` | WhatsApp-ready update |
| `GET /api/track/{bundleId}` | `track` | | Donor view: status, destination, timeline, verified |
| `GET /api/agent/status` | `read` | | Is a model available? |
| `POST /api/plan` | `planRun` | `{vehicle, lat?, lng?, pointId?}` | Proposed run with legs, stops, km, minutes and a reason |
| `POST /api/runs` | `claimRun` | `{vehicle, legs:[{bundleId, shelterId}]}` | Claim the whole run in one transaction |
| `POST /api/claims` | `claim` | `{bundleId, shelterId}` | Claim one bundle |
| `POST /api/claims/{id}/pickup` | `pickup` | | Picked up |
| `POST /api/claims/{id}/deliver` | `deliver` | `{code}` | Deliver; shelters need the handoff code |
| `POST /api/claims/{id}/release` | `release` | | Give the bundle back |
| `POST /api/claims/{id}/redirect` | `reroute` | | Accept the suggested reroute |
| `POST /api/claims/{id}/location` | `shareLocation` | `{lat, lng}` | Live position |
| `POST /api/claims/{id}/checkin` | `checkIn` | | "I'm safe" |
| `POST /api/shelters/{id}/needs` | `updateNeeds` | `{item, need}` | Change a need; may flag reroutes |
| `POST /api/shelters/{id}/code` | `rotateCode` | | New handoff code |
| `POST /api/shelters/{id}/parse` | `parseMessage` | `{text, ai}` | Read a message into proposed changes (does not save) |
| `POST /api/street` | `reportStreet` | `{lat, lng, people, children, landmark, jackets, reporter}` | Report people sleeping outside |
| `POST /api/bundles` | `logDonation` | `{pointId, item, qty, donor}` | Log a donation; returns the bundle id for tracking |
| `POST /api/agent` | `askAgent` | `{question}` | Ask the dispatcher |
| `POST /api/weather/refresh` | `runDemo` | | Pull Open-Meteo now |
| `POST /api/demo/race` | `runDemo` | | Two simultaneous claims on one bundle |
| `POST /api/demo/reset` | `runDemo` | | Reseed the demo data |

**Errors:**

- `400` bad input.
- `403` denied by Cedar (`{"error": "denied", "message": …}`).
- `404` unknown.
- `409` conflict, with the reason (`bundle_taken`, `shelter_covered`, `wrong_code`, …) and alternatives where there are any.

---

## Testing

```bash
cd backend
python -m pytest -q
```

There are 28 tests. 26 run anywhere, on the in-memory emulator. The other two repeat the hardest cases on a real local DynamoDB, one for LocalStack and one for Amazon DynamoDB local, and each is skipped when its store isn't running.

| Area | What is checked |
|---|---|
| Concurrency | 8 threads claim one bundle, five rounds: always exactly one winner. On DynamoDB local, 6 threads race for one bundle and 2 drivers race for overlapping whole runs: exactly one winner each. |
| Reservations | A place can never be over-pledged. Whole runs are all or nothing. Bundles to the same place merge and respect vehicle capacity. |
| Mid-route changes | A need cut flags the newest run and rerouting moves it. A release after a need cut does not inflate `open`. |
| Holds | Lapsed holds return bundles to stock. Only the holder can act on a claim. |
| Handoff codes | Delivery needs the shelter's code. A wrong code moves nothing. |
| Street reports | Needs follow the people counted. Reports take claims and then expire. |
| Live | Location updates bump the counter. Quiet drivers are flagged until they check in. |
| Donor and digest | Tracking shows a bundle's journey. The digest is WhatsApp-ready. |
| Weather | Summary window, cold-wave and fog classes. |
| Parser | Hinglish and Hindi number words, splitting "aur" clauses, set versus add. |
| Lambda + Cedar | Through the real entrypoint: codes hidden from volunteers, 403s for other shelters, public tracking, the race. |
| Property test | 150 random operations (claims, runs, street reports, pickups, deliveries, releases, need changes, reroutes, clock jumps), with the books checked after **every** step. |

The latest run on the build machine, with DynamoDB local up: **27 passed, 1 skipped** (LocalStack not running).

---

## Deploying to AWS (optional)

Not needed to judge or to run. With AWS credentials and Bedrock model access:

```bash
scripts/deploy.sh          # Windows: scripts\deploy.ps1
```

The script:

1. Runs `sam validate --lint`.
2. Runs `sam build` and `sam deploy`, which create the DynamoDB table, both Lambda functions, the HTTP API, the EventBridge schedule, the S3 bucket and the CloudFront distribution.
3. Uploads `frontend/` to the bucket and prints the app URL.

CloudFront sends `/api/*` to the HTTP API, so the page and the API share one origin. Behind API Gateway there is no event stream, so the page polls.

To run the real Lambda handler locally in the SAM CLI's Lambda container against LocalStack, use `scripts/sam-local.sh` (needs Docker).

---

## Project structure

```
blanket-run/
├── backend/
│   ├── blanketrun/
│   │   ├── service.py       # claims, runs, codes, street reports, reroutes, ledger, planner, digest
│   │   ├── handler.py       # Lambda router: routes → Cedar check → service; http() and sweep() entrypoints
│   │   ├── authz.py         # Cedar evaluation (cedarpy) and actor parsing
│   │   ├── policies.cedar   # who may do what
│   │   ├── agent.py         # Strands Agents dispatcher and its tools; Ollama or Bedrock
│   │   ├── parse.py         # shelter message reader: Strands agent, then rules fallback
│   │   ├── weather.py       # Open-Meteo: tonight's low, feels-like, visibility
│   │   ├── seed.py          # demo data
│   │   └── db.py            # DynamoDB connection and table creation for local stores
│   ├── local_server.py      # laptop server: same router, SSE push, 5-minute sweeper, store detection
│   ├── tests/test_service.py
│   ├── requirements.txt     # Lambda packages (cedarpy, strands-agents)
│   └── requirements-dev.txt # + boto3, moto, pytest
├── frontend/                # index.html + landing.css (landing page), app.html + app.js + style.css (live board), img/; no build step
├── template.yaml            # AWS SAM
├── docker-compose.yml       # LocalStack
├── env.local.json           # environment for sam local
├── scripts/                 # dynamodb-local, deploy, sam-local
└── docs/                    # ARCHITECTURE, RESEARCH, DEMO_SCRIPT, SUBMISSION, BLOG, screenshots
```

---

## Honest limits

- **Distances and times.** Straight-line distance × 1.35, not road routing. Arrival times are estimates.
- **Identity.** The `x-actor` header is a demo stand-in for sign-in. In production it would come from a real login, for example a Cognito JWT authorizer on the HTTP API, and feed the same Cedar check.
- **Cold labels.** *"Cold-wave level"* labels one place's forecast against IMD's temperature thresholds. It is not an IMD declaration, which also needs departures from normal, two stations and two days.
- **Street reports.** They can be wrong or stale; that's why they expire after 3 hours.
- **Live push.** Server-Sent Events work only on the local server. Behind API Gateway the page polls every 2 seconds.
- **The agent.** On the build machine it was exercised only in its no-model path: there was no disk space for a local model. With Ollama or Bedrock it calls the same service functions the tests cover.
- **Not deployed.** `template.yaml` passes `sam validate --lint`, but `sam build` and `sam deploy` were not run for this submission. LocalStack was not run either; DynamoDB local was.
- **Scale.** The board reads the whole table on each change, which is fine for one volunteer group (hundreds of items) but not for a city-wide deployment. That would need queries per area.

---

## What's next

- Phone sign-in (Cognito), mapped to Cedar principals.
- Road routing and real arrival times.
- A WhatsApp bot, so shelters can message needs without opening the app.
- Rescue-team handover: street reports routed to the city's night rescue vans.
- A pilot with one volunteer group for one cold week.

---

## Credits

- Weather: [Open-Meteo](https://open-meteo.com/). Maps: [Leaflet](https://leafletjs.com/) and © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors.
- AWS open source: [Cedar](https://www.cedarpolicy.com/), [Strands Agents](https://strandsagents.com/), [AWS SAM](https://aws.amazon.com/serverless/sam/). Local DynamoDB: [Amazon DynamoDB local](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/DynamoDBLocal.html), [LocalStack](https://www.localstack.cloud/). Tests: [moto](https://github.com/getmoto/moto).
- Research sources: [docs/RESEARCH.md](docs/RESEARCH.md).
- Built with **Claude Code** (Anthropic) as the AI coding assistant.

MIT licence.
