# Architecture

```
 phones / laptops (one page, Leaflet map)
        │  GET/POST /api/*   (x-actor: volunteer:Asha | shelter:S2 | coordinator:hq)
        │  GET /api/stream   (Server-Sent Events, local server only; polling fallback everywhere)
        ▼
 Lambda router  blanketrun.handler.route  ── same code on a laptop (local_server.py) and on AWS (API Gateway)
        │  1. Cedar: is this actor allowed this action on this resource?   (authz.py + policies.cedar)
        │  2. Service: claims, runs, codes, street reports, ledger         (service.py)
        ▼
 DynamoDB API: LocalStack · Amazon DynamoDB local · in-memory emulator · DynamoDB on AWS
        ▲
 Sweeper every 5 minutes (EventBridge on AWS, a thread locally): release lapsed holds, refresh Open-Meteo weather
 Strands Agents dispatcher (agent.py): read-only tools over the service; Ollama locally or Amazon Bedrock
```

## Data model (one table, `pk` + `sk`)

| pk | What it holds |
|---|---|
| `POINT#P1` | Collection point: name, lat, lng |
| `BUNDLE#B-101` | pointId, item, qty, donor, status (`available` / `claimed` / `picked` / `delivered`), claimId, holder, leaseUntil, shelterId |
| `SHELTER#S1` | A shelter (`kind: shelter`) or a street report (`kind: street`, people, children, reporter, `expiresAt`, `ttl`). Maps keyed by item: `needs`, `open`, `pledged`, `delivered`. Weather: `minTempC`, `feelsMinC`, `minVisM`, `weatherAt`. Shelters also hold `handoffCode` and `version`. |
| `CLAIM#C-…` | bundleId, pointId, shelterId, volunteer, item, qty, status (`active` / `picked` / `delivered` / `released`), leaseUntil, runId, vehicle, lastLat/lastLng/lastSeen, verified, optional `redirect` |
| `RUN#R-…` | volunteer, vehicle, claimIds, load |
| `META` / `SEQ` | Change counter for live sync |
| `EVT` / `<seq>` | Ledger entry: kind, message, time, bundleId/claimId; expires after 7 days (TTL) |

The invariant the tests check after every operation, for every place and item:

```
pledged   = sum of qty over its active + picked claims
delivered = sum of qty over its delivered claims
open      = max(0, needs - pledged - delivered)
```

Every bundle has at most one live claim, and it matches the bundle's `claimId`.

## Write paths (all DynamoDB transactions with condition expressions)

**Claim one bundle**: bundle `status = available` → `claimed`; place `open.item >= q` → move q from open to pledged; claim `Put` if it does not exist. A failure is mapped from `CancellationReasons` back to the part that failed: bundle taken (reply with the holder and the nearest same-item bundles) or place covered (reply with the coldest places that still need it).

**Claim a whole run**: one transaction for every bundle in the plan, one update per destination that reserves several items at once (DynamoDB allows one operation per item per transaction, so bundles going to the same place are merged), one `Put` per claim and one for the run. All or nothing.

**Pick up**: claim `status = active AND volunteer = :v`, bundle `claimId = :c`.

**Deliver**: claim `status = picked AND volunteer = :v`, bundle `claimId = :c`, and for shelters the place update carries `handoffCode = :code`. A wrong code fails the whole transaction, nothing moves, and a `badcode` entry goes to the ledger. Street reports have no code.

**Release** (by the driver, or by the sweeper when a 45-minute hold lapses): read the place, compute the new `open` so a need cut while the run was out does not inflate it, then a transaction conditioned on the place's `version`. Retried on a version clash.

**Need change**: optimistic write on `version`. If pledged + delivered now exceeds the need, the newest in-flight claims (enough to cover the excess) get a `redirect` suggestion: the most urgent place whose `open` covers that claim.

**Reroute**: claim (`shelterId = :old`), old place (`version`), new place (`open >= q`), bundle (`claimId`), in one transaction.

**Street report**: needs derived from people (one blanket each, split adult/child; jackets too if they have none), weather fetched for the spot, `expiresAt` = now + 3 hours, `ttl` for DynamoDB to clean up. Expired reports stop taking claims and disappear unless a run is still heading there.

**Location**: `lastLat/lastLng/lastSeen` on the claim, plus a bump of `SEQ` so every screen redraws the dot. A picked claim with no update for 40 minutes is `overdue` until the driver presses **I'm safe** or moves.

## Who may do what (Cedar)

`policies.cedar`, checked by `authz.py` with `cedarpy` before every route:

- anyone may read the board, track a bundle and report people in the cold;
- volunteers may claim, plan and claim runs;
- volunteers may pick up, deliver, release, reroute, share location and check in **only on their own claims** (`resource.volunteer == principal.name`);
- caretakers may update needs, see and rotate the code, and have messages read **only for their own shelter**;
- coordinators may do everything;
- `forbid`: volunteers never see handoff codes, whatever else is permitted.

The state endpoint asks Cedar `viewHandoffCode` per shelter and blanks codes the actor may not see. Denied calls return 403 and are written to the ledger with the reason.

## Ranking and planning

`urgency = open items × coldness`, where `coldness = 1 + max(0, 15 °C − tonight's feels-like minimum) / 5`, × 1.5 for people sleeping outside.

The planner (`plan_run`) is greedy and explainable: for up to three nearby collection points, take bundles largest first while they fit the vehicle's capacity, send each to the place with the best coldness per kilometre (preferring places already on the route, at most three stops), order stops by nearest neighbour, and score the run by cold-weighted items per kilometre. Distances are straight-line × 1.35; speeds per vehicle (on foot 4.5 km/h to car 22 km/h in city traffic) plus 5 minutes per stop.

## Weather

Open-Meteo hourly `temperature_2m`, `apparent_temperature` and `visibility` for each place, Asia/Kolkata time, from now until 9 AM. Labels: cold-wave level at ≤ 4 °C actual minimum, severe at ≤ 2 °C, cold night at ≤ 10 °C (IMD plains thresholds); fog by lowest visibility (very dense < 50 m, dense < 200 m, moderate < 500 m). If Open-Meteo is unreachable, the last reading stays.

## Live sync

Every write bumps `META/SEQ`. The local server watches `SEQ` four times a second and pushes the new number to every open page over SSE; pages then fetch `GET /api/state?since=<seq>`, which returns `{"unchanged": true}` after one consistent read when nothing moved. Behind API Gateway there is no stream, so pages poll every 2 seconds.

## The agent

`agent.py` builds a Strands `Agent` with a short system prompt (read and plan only, coldest first, at most 8 lines) and five tools that wrap the service: `tonight_overview`, `bundles_waiting`, `plan_run`, `volunteers_on_the_road`, `whatsapp_update`. It cannot claim, deliver or change needs; people do that. The model is Ollama (`qwen2.5:3b` by default) on a laptop or Amazon Bedrock (`AGENT_PROVIDER=bedrock`). The message reader uses the same SDK with no tools, validates the JSON against the item list, and falls back to a rules parser that knows Hinglish and Hindi number words.

## AWS resources (`template.yaml`, AWS SAM)

- DynamoDB table, on demand, TTL on `ttl`, point-in-time recovery, encryption
- `ApiFunction` (Python 3.12, X-Ray tracing) behind an HTTP API at `/api/{proxy+}`; table read/write; `bedrock:InvokeModel` for the agent
- `SweeperFunction` on a 5-minute EventBridge schedule
- Private S3 bucket + CloudFront with origin access control; `/api/*` goes to the HTTP API, so page and API share one origin
