# Blanket Run

**Coldest shelter first. No double claims.**

Blanket Run helps a volunteer group turn a pile of donated blankets and jackets into deliveries that reach the shelters that need them most tonight. Every volunteer sees the same live picture: what each collection point holds, what each shelter has asked for, and which runs are already on the road.

Built for **Winter Hacks** (WeMakeDevs × AWS Builder Center, Dec 17–20, 2026) on AWS Lambda, API Gateway, DynamoDB, EventBridge, Amazon Bedrock, S3 and CloudFront.

![Volunteer view: a run flagged for redirect mid-route](docs/screenshot-redirect.png)

## The problem

In a cold snap, donations pile up faster than anyone can sort them. A volunteer WhatsApp group is where it falls apart:

- Two drivers turn up at the same drop box for the same bundle. One drives home empty.
- Three cars head to the shelter that posted first, while a shelter across the river, colder tonight, gets nothing.
- A shelter gets a delivery from another group, but the volunteer already on the road doesn't hear about it until they arrive.
- Someone says "I'll take it", then goes quiet, and the bundle sits for the rest of the night.

The brief names the hard part: **keeping stock accurate when two volunteers claim the same bundle, or a shelter's needs change mid-route.** Blanket Run is built around that.

## How it handles the hard part

| Situation | What Blanket Run does | How |
|---|---|---|
| Two volunteers tap **Claim** on the same bundle at the same moment | Exactly one wins. The other gets told who has it and is offered the three nearest bundles of the same item. | One DynamoDB `TransactWriteItems` call: the bundle must still be `available`, **and** the shelter's open need must cover the quantity. Both conditions pass or nothing is written. |
| Five volunteers each claim blankets for the same shelter | The shelter is never over-promised. Once its need is covered, new claims are pointed to the next-coldest shelter. | Shelter `open` count is decremented inside the same transaction, with the condition `open >= qty`. |
| A shelter cuts its need while runs are on the road | The newest runs heading there are flagged, and each driver is offered a one-tap reroute to the coldest shelter that still needs that item. | Shelter writes use an optimistic `version` attribute. Excess pledges are flagged newest-first; reroute is one transaction across both shelters, the claim and the bundle. |
| A volunteer claims a bundle and goes quiet | After 45 minutes the hold lapses and the bundle returns to stock, with its shelter reservation released. | Claims are leases. An EventBridge rule runs a sweeper Lambda every 5 minutes. Reads also release lapsed leases. |
| Which shelter first? | Ranked by **unmet need × tonight's cold**. | Tonight's minimum temperature per shelter from Open-Meteo, refreshed by the sweeper. |
| A shelter sends "aaj raat 30 kambal chahiye bachon ke liye" | It becomes "Child blanket: 0 → 30", shown for a person to confirm before anything changes. | Amazon Bedrock (Converse API), with a rules parser for English and Hinglish as a fallback. |

Every change is written to an append-only ledger, so a coordinator can see what happened and when.

## Architecture

```mermaid
flowchart LR
  subgraph Browser
    V[Volunteer] --- SH[Shelter] --- C[Coordinator]
  end
  Browser -->|HTTPS| CF[CloudFront]
  CF -->|/*| S3[(S3: static app)]
  CF -->|/api/*| APIGW[API Gateway HTTP API]
  APIGW --> L[Lambda: API]
  L -->|transactions + conditions| DDB[(DynamoDB: single table)]
  L -->|Converse| BR[Amazon Bedrock]
  EB[EventBridge every 5 min] --> SW[Lambda: sweeper]
  SW --> DDB
  SW -->|tonight's lows| OM[Open-Meteo]
```

- **Single table** (`pk`, `sk`): `POINT#`, `BUNDLE#`, `SHELTER#`, `CLAIM#` items, a `META/SEQ` counter, and `EVT` ledger items with a 7-day TTL.
- **Live sync**: every write bumps the sequence counter. Clients poll `/api/state?since=<seq>` every 2.5 s and get a tiny "unchanged" reply when nothing moved.
- **Same code everywhere**: the local server calls the exact Lambda router. Only the DynamoDB endpoint differs.

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Run it locally (no AWS account needed)

```bash
cd backend
pip install -r requirements-dev.txt
python local_server.py          # http://localhost:8787
```

Local mode uses an in-memory DynamoDB (moto). Try this:

1. **Volunteer** tab: type a name, claim a bundle, mark it picked up.
2. **Shelter** tab: pick that shelter and lower its need. Back on the Volunteer tab, the run turns red with a reroute offer.
3. **Coordinator** tab: press **⚡ Race two claims**. Two claims hit one bundle at the same instant; one wins, one is offered alternatives.

To use Bedrock locally: `USE_BEDROCK=1 python local_server.py` (needs AWS credentials with Bedrock model access).

## Deploy to AWS

You need AWS credentials (`aws login` or `aws configure`), Node 18+, and Bedrock model access for the model below in your region.

```bash
./scripts/deploy.sh             # or scripts\deploy.ps1 on Windows
```

This bootstraps CDK, deploys the `BlanketRun` stack to `ap-south-1` (Mumbai), and prints `AppUrl`. Change the model with `npx cdk deploy -c bedrockModelId=<id>`. If Bedrock is not enabled, message reading falls back to the rules parser and says so in the UI.

Cost on the free tier is close to zero for a demo: on-demand DynamoDB, Lambda, an HTTP API, and one CloudFront distribution. `npx cdk destroy` removes everything.

## Tests

```bash
cd backend && python -m pytest -q
```

16 tests run the real DynamoDB code paths against moto, including:

- 8 threads claiming one bundle at the same instant, 5 rounds: always exactly one winner.
- A shelter can never be over-promised.
- A need cut mid-route flags the newest run, and the reroute balances both shelters' books.
- A lapsed hold returns stock, and the late volunteer can no longer pick up.
- 150 random operations (claims, pickups, deliveries, releases, need changes, reroutes, clock jumps), with the books checked after every step: each shelter's `pledged`, `delivered` and `open` must equal what the claims say, and no bundle may have two holders.
- The Lambda HTTP entry point, end to end.

## Repository

```
backend/blanketrun/   service.py (claims, leases, redirects), handler.py (Lambda), parse.py (Bedrock + rules), weather.py, seed.py
backend/tests/        moto-backed tests
backend/local_server.py
frontend/             index.html, app.js, style.css (Leaflet map, no build step)
infra/                AWS CDK stack (TypeScript)
docs/                 architecture, demo script, submission text, blog draft
```

## Honest limits

- Demo data: Delhi collection points and shelters with illustrative names, not real partners.
- Volunteers identify by name only. A real rollout would add Amazon Cognito sign-in (phone OTP) so a claim can't be acted on by someone typing the same name.
- Polling every 2.5 s is enough for a volunteer group. A city-wide rollout would move to API Gateway WebSockets.
- Distances are straight-line, not road routes.

## Disclosure

AI coding assistants (Claude Code) were used to help write this project. All code was written during the hackathon window.

## License

MIT
