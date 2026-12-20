# Submission text

**Project name:** Blanket Run

**One-liner:** Donated blankets and jackets, delivered to the coldest people first, with no two volunteers chasing the same bundle.

**Repo:** https://github.com/rohanjain1648/blanket-run
**Demo video:** <add YouTube link>

## The problem

Last winter the Centre for Holistic Development, a Delhi NGO, counted about 474 homeless deaths in the city in eight weeks. Officials disputed the figure. Clothing drives collect thousands of blankets, but the last kilometre runs on a WhatsApp group at 10 PM, and it breaks down in predictable ways:

- Two volunteers drive to the same drop box, and a colder shelter gets nothing.
- "I'll take the jackets" is followed by silence.
- A shelter's needs change while drivers are already on the way.
- Nobody confirms a delivery actually arrived.
- People sleeping under flyovers are on no one's list.

Sources are in [docs/RESEARCH.md](RESEARCH.md).

## What we built

Blanket Run is a live dispatch board with four views: volunteer, shelter caretaker, coordinator and donor. They share one map, one set of numbers and one ledger, and every change reaches every open screen.

- **Plan my run.** Pick your vehicle (on foot up to car). The planner fills it from one drop box with up to three stops, coldest first, and explains its choice in one sentence. The whole run is claimed in one DynamoDB transaction: all of it or none of it.
- **No double claims.** A claim holds a bundle for 45 minutes and reserves it against the place's need, using condition expressions. If two people claim at the same instant, exactly one wins, and the other is offered the nearest equivalent bundle. Forgotten holds return to stock automatically.
- **Coldest first.** Places are ranked by unmet need × tonight's feels-like low, taken from live Open-Meteo forecasts (low, feels-like and visibility). Labels follow IMD cold-wave thresholds and fog categories.
- **Street reports.** Any volunteer can pin people sleeping outside. The pin becomes a destination with needs derived from the people counted, its own weather, 1.5× urgency and a 3-hour expiry.
- **Handoff codes.** The caretaker gives the driver a 4-digit code, which is checked inside the delivery transaction. A wrong code moves nothing.
- **Live on the road.** Shelters see driver location and arrival time. Drivers get fog warnings, and an "I'm safe" check-in appears when they go quiet for 40 minutes.
- **Mid-route changes.** If a shelter cuts its need, including by pasting a Hinglish WhatsApp message like "ab sirf 10 kambal chahiye" ("now we only need 10 blankets"), the newest runs heading there get a one-tap reroute to the next coldest place.
- **For coordinators:** live KPIs, a one-tap WhatsApp update for the group, an append-only ledger, and an AI dispatcher that answers questions from live data.
- **For donors:** a tracking link that shows the bundle reaching the shelter, including the code confirmation.

## Where AWS fits

We built and run it on a laptop with AWS open source; local and deployed builds are judged the same way.

- **Cedar** (AWS open source): every API call is authorized against `policies.cedar` before it touches data. Volunteers act only on their own claims, caretakers change only their own shelter, and a `forbid` policy keeps handoff codes away from drivers. Denials are written to the ledger. *In the video:* a blocked action, and the policy file.
- **Amazon DynamoDB local** (DynamoDB API): single-table design. `TransactWriteItems` with condition expressions handles claims, whole runs, reroutes and code-checked deliveries, and TTL removes expired street reports. *In the video:* the server's startup line, "data: Amazon DynamoDB local", and the header label. LocalStack is supported too, and an in-memory emulator is the last fallback.
- **Strands Agents** (AWS open source): the coordinator's dispatcher agent with five read-only tools over live data (tonight's overview, bundles waiting, plan a run, drivers on the road, WhatsApp update), plus the shelter message reader. The model is Ollama locally or **Amazon Bedrock**.
- **AWS SAM** (AWS open source): `template.yaml` defines the API Lambda behind an HTTP API, a 5-minute EventBridge sweeper, DynamoDB with TTL, and S3 + CloudFront. It passes `sam validate --lint`. The laptop server runs the same Lambda router that API Gateway would call.

## How we know it works

There are 28 automated tests. 26 run on an in-memory emulator, and the hardest cases are repeated on Amazon DynamoDB local, and on LocalStack when it's running. Latest run: 27 passed, 1 skipped (LocalStack not running). They cover:

- 8 threads claiming one bundle: always exactly one winner;
- on DynamoDB local: a 6-way race for one bundle and 2 drivers racing for overlapping whole runs (exactly one winner each), then a wrong code rejected and the right one accepted;
- all-or-nothing runs, need cuts and reroutes, lease expiry, street-report expiry, quiet-driver flags;
- Cedar redaction and 403s through the Lambda entrypoint;
- 150 random operations with the books (pledged, delivered and open for every place) checked after every step.

## Honest limits

- Distances are straight-line × 1.35, not road routing.
- Identity is a demo header that stands in for sign-in. In production a Cognito login would feed the same Cedar check.
- The AI dispatcher was exercised only without a model on our build machine, which had no disk space for one. It needs Ollama or Bedrock to answer.
- The SAM template is validated but not deployed.

## AI tools used

Claude Code (Anthropic) was the AI coding assistant for research, code, tests and docs. Inside the product, the Strands Agents SDK calls a local Ollama model or Amazon Bedrock.

## What's next

- Phone sign-in (Cognito) mapped to Cedar principals.
- Road routing.
- A WhatsApp bot, so shelters can message their needs directly.
- Handing street reports to the city's night rescue teams.
- A one-week pilot with one volunteer group.
