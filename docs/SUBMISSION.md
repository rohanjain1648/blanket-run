# Submission text

**Project name:** Blanket Run

**One-liner:** Donated blankets and jackets, delivered to the coldest people first, with no two volunteers chasing the same bundle.

**Repo:** https://github.com/rohanjain1648/blanket-run
**Demo video:** <add YouTube link>

## The problem

Last winter a Delhi NGO, the Centre for Holistic Development, counted about 474 homeless deaths in the city in eight weeks (officials disputed the figure). Clothing drives collect thousands of blankets, but the last kilometre runs on a WhatsApp group at 10 PM: two volunteers drive to the same drop box, a colder shelter gets nothing, a promised pickup never happens, nobody confirms the delivery arrived, and people sleeping under flyovers are on no one's list. Sources: docs/RESEARCH.md.

## What we built

A live dispatch board for volunteer groups, with three screens (volunteer, shelter caretaker, coordinator) on one map:

- **Plan my run**: pick your vehicle; the planner fills it from one drop box with up to three stops, coldest first, and explains the choice. The whole run is claimed in one DynamoDB transaction, all or nothing.
- **No double claims**: claims hold a bundle for 45 minutes and reserve it against the shelter's need with condition expressions. Two claims at the same instant: exactly one wins; the other is offered the nearest equivalent bundle.
- **Coldest first**: live Open-Meteo forecasts for tonight (lowest temperature, feels-like and visibility), labelled with IMD cold-wave thresholds and fog categories.
- **Street reports**: volunteers pin people sleeping outside; the report gets needs, weather and a 3-hour expiry.
- **Handoff codes**: a delivery is confirmed by the shelter's 4-digit code, checked inside the delivery transaction.
- **Live on the road**: driver location and ETA for shelters, fog warnings, and an "I'm safe" check-in when a driver goes quiet.
- **Mid-route changes**: if a shelter cuts its need, the newest runs heading there get a one-tap reroute.
- **Shelter messages in Hinglish** read into structured needs, confirmed by a person.
- **Donor tracking links**, a **WhatsApp update** button, and an append-only **ledger**.

## Where AWS fits

We built and run it locally; local and deployed builds are judged the same.

- **Cedar** (AWS open source): every API call is authorized against `policies.cedar`. Caretakers change only their own shelter, volunteers act only on their own claims, and a `forbid` policy keeps handoff codes from drivers. Shown in the video: a blocked action and the policy file.
- **Strands Agents** (AWS open source): the coordinator's dispatcher agent with read-only tools over live data, and the shelter message reader. Model: Ollama locally or **Amazon Bedrock**.
- **DynamoDB API** via **Amazon DynamoDB local** or **LocalStack**: single-table design, `TransactWriteItems` with condition expressions for claims, runs, reroutes and code-checked deliveries; TTL for expiring street reports.
- **AWS SAM** (AWS open source): `template.yaml` defines the API Lambda, an EventBridge 5-minute sweeper, DynamoDB, S3 and CloudFront; `sam validate --lint` passes. The laptop server runs the same Lambda router.

## How we know it works

28 automated tests (26 on an in-memory emulator, plus the hardest cases repeated on Amazon DynamoDB local, and on LocalStack when it is running), including an 8-thread race on one bundle (always exactly one winner), racing whole runs, code-checked delivery, Cedar redaction through the Lambda entrypoint, and 150 random operations with the books checked after every step.

## AI tools used

Claude Code (Anthropic) was the AI coding assistant for research, code, tests and docs. Inside the product, the Strands Agents SDK calls a local Ollama model or Amazon Bedrock.

## What's next

Phone sign-in (Cognito) mapped to Cedar principals, road routing, a WhatsApp bot so shelters can message needs directly, and a pilot with one volunteer group.
