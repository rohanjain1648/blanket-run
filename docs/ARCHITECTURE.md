# Architecture

## Data model (one DynamoDB table)

| pk | sk | What it holds |
|---|---|---|
| `POINT#P1` | `META` | Collection point: name, lat, lng |
| `BUNDLE#B-101` | `META` | pointId, item, qty, status (`available` / `claimed` / `picked` / `delivered`), claimId, holder, leaseUntil, shelterId |
| `SHELTER#S1` | `META` | name, lat, lng, minTempC, and four maps keyed by item: `needs`, `open`, `pledged`, `delivered`; plus `version` |
| `CLAIM#C-1A2B3C` | `META` | bundleId, pointId, shelterId, volunteer, item, qty, status (`active` / `picked` / `delivered` / `released`), leaseUntil, optional `redirect` |
| `META` | `SEQ` | Global change counter for live sync |
| `EVT` | `0000000042` | Ledger entry: kind, message, time; expires after 7 days (TTL) |

The invariant the tests enforce after every operation, for every shelter and item:

```
pledged   = sum of qty over its active + picked claims
delivered = sum of qty over its delivered claims
open      = max(0, needs - pledged - delivered)
```

And every bundle has at most one live claim, which matches its `claimId`.

## Write paths

**Claim**: one transaction with three parts.
1. Bundle: `SET status = claimed …` IF `status = available`
2. Shelter: `SET open.item = open.item - q, pledged.item = pledged.item + q, version = version + 1` IF `open.item >= q`
3. Claim: `Put` IF `attribute_not_exists(pk)`

If part 1 fails, the bundle was taken: reply 409 with the holder and the three nearest available bundles of the same item. If part 2 fails, the shelter is covered: reply 409 with the coldest shelters that still need it.

**Pick up / deliver**: transactions that check the claim's status and volunteer and the bundle's `claimId`. Delivery moves `q` from `pledged` to `delivered`.

**Release** (by the volunteer, or by the sweeper when a lease lapses): read the shelter, compute the new `open` (so a need cut while the run was out doesn't inflate it), then one transaction conditioned on the shelter `version`. Retry on a version clash.

**Need change**: optimistic write on `version`. If pledged + delivered now exceeds the need, flag the newest in-flight claims (enough to cover the excess) with a `redirect` suggestion: the most urgent shelter whose `open` covers that claim.

**Reroute**: one transaction across four items: claim (`shelterId = old`), old shelter (`version` check), new shelter (`open >= q`), bundle (`claimId` check).

## Urgency

`urgency = total open need × (1 + max(0, 15 °C − tonight's minimum) / 5)`

A shelter at 4 °C with 40 open items outranks one at 8 °C with 50. The sweeper refreshes tonight's minimum from Open-Meteo every 5 minutes; if Open-Meteo is unreachable, the last reading stays.

## Live sync

Each write bumps `META/SEQ`. Clients poll `GET /api/state?since=<seq>`. If nothing changed, the reply is `{"unchanged": true}` after one consistent `GetItem`. Otherwise it is a full snapshot (one consistent scan, which is fine at the scale of one volunteer group).

## AI: reading shelter messages

`POST /api/parse` sends the message to Bedrock's Converse API with a strict system prompt: return JSON with allowed item keys only, `add` or `set` mode, and never invent quantities. The reply is validated against the item list. If Bedrock is off or fails, a rules parser handles English and Hinglish, including Hindi number words. Each change is shown as "from → to" and saved only when a person presses Apply.

## AWS resources (CDK, `infra/lib/stack.ts`)

- DynamoDB table, on demand, TTL on `ttl`
- Lambda `ApiFn` (Python 3.12, arm64, X-Ray tracing) behind an API Gateway HTTP API
- Lambda `SweeperFn` on an EventBridge 5-minute schedule
- S3 bucket (private) + CloudFront with origin access control; `/api/*` routed to the HTTP API so the app and API share one origin
- IAM: table read/write for both functions; `bedrock:InvokeModel` and `bedrock:Converse` for the API function
