# Submission text

**Project name:** Blanket Run

**One-liner:** Turn donated blankets and jackets into deliveries that reach the coldest shelter first, with no two volunteers chasing the same bundle.

**Who it's for:** A volunteer group running winter clothing drives for night shelters. The moment: 9 PM, 4 °C, donations piling up in drop boxes, shelters posting requests in a WhatsApp group, and five drivers ready to go.

**What it does**
- Shows every collection point's bundles, every shelter's open need, and every run on the road, on one live map.
- Ranks shelters by unmet need × tonight's cold (Open-Meteo minimum temperature).
- A claim holds a bundle for 45 minutes and reserves it against that shelter's need in one DynamoDB transaction. If two volunteers claim the same bundle at once, exactly one wins; the other is offered the nearest equivalent bundle.
- If a shelter cuts its need mid-route, the newest runs heading there are flagged with a one-tap reroute to the coldest shelter that still needs that item.
- Forgotten holds return to stock automatically (EventBridge sweeper).
- Shelters can paste a Hindi or English message; Amazon Bedrock turns it into structured needs for a person to confirm.
- An append-only ledger shows every claim, delivery, conflict and reroute.

**Where AWS fits**
- **DynamoDB**: single table; `TransactWriteItems` with condition expressions for claims and reroutes; optimistic versioning on shelters; TTL on the ledger.
- **Lambda** (Python 3.12, arm64): API and sweeper.
- **API Gateway** HTTP API.
- **EventBridge**: 5-minute schedule for lease expiry and weather refresh.
- **Amazon Bedrock** (Converse API): reads shelter messages.
- **S3 + CloudFront**: hosts the app, with `/api/*` routed to API Gateway on the same origin.
- **AWS CDK**: the whole stack in one `cdk deploy`.

**How we know it works:** 16 automated tests against the real DynamoDB code paths (moto): an 8-thread race on one bundle (always exactly one winner), over-promise prevention, mid-route need cuts and reroutes, lease expiry, and 150 random operations with the books checked after every step.

**What's next:** Cognito phone sign-in for volunteers, road distances, WebSocket push, and a WhatsApp bot so shelters can message their needs directly.

**Repo:** https://github.com/rohanjain1648/blanket-run
**Demo video:** <add link>
**Live app:** <add AppUrl from cdk deploy>
