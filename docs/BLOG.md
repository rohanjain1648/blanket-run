# Two volunteers, one bundle: building Blanket Run on DynamoDB transactions

*A Winter Hacks build for the AWS Builder Center.*

At 9 PM on a cold December night, a volunteer group's WhatsApp chat is where winter relief either works or falls apart. Someone posts "Lajpat Nagar box has 20 blankets". Two people reply "on it" within the same minute. A shelter that posted first gets three cars; one across the river, colder tonight, gets none. Someone says "I'll take the jackets" and then goes quiet.

Blanket Run is my answer to one question: how do you keep the stock accurate when two volunteers claim the same bundle, or a shelter's needs change while a run is on the road?

## The core move: one transaction, two conditions

A claim is not only "this bundle is mine". It is also "this shelter will get these 10 blankets". Both have to be true together, or neither.

DynamoDB's `TransactWriteItems` makes that one call:

1. Set the bundle to `claimed`, **only if** it is still `available`.
2. Subtract 10 from the shelter's open need for that item, **only if** the open need is at least 10.
3. Create the claim, **only if** it doesn't already exist.

If two volunteers press Claim at the same instant, DynamoDB serialises the transactions. One passes; the other fails on condition 1. Because the failure reasons come back in order, the API knows *why* it failed and can be helpful: "Asha claimed B-101 first. B-102 at the same drop box has the same item."

I tested it with eight threads released by a barrier, all claiming the same bundle, five rounds in a row: always exactly one winner.

## When the shelter changes its mind

Shelters get help from more than one group. When a shelter lowers its need while drivers are already on the way, Blanket Run:

- updates the shelter with an optimistic `version` check, so two coordinators can't overwrite each other;
- works out how much is now over-promised;
- flags the newest runs heading there, enough to cover the excess, with a suggestion: the coldest shelter that still needs exactly that item.

The driver sees a red card and a Reroute button. Rerouting is a four-item transaction: the claim, the old shelter (version check), the new shelter (`open >= qty`) and the bundle.

## Leases, not promises

"I'll take it" without a deadline is how bundles get stranded. Every claim is a 45-minute lease. An EventBridge rule runs a sweeper Lambda every five minutes; it returns lapsed bundles to stock and gives the reservation back to the shelter. The same sweeper refreshes each shelter's minimum temperature for tonight from Open-Meteo, which feeds the ranking: unmet need × how cold it will get.

## Reading messages, not forms

Nobody at a shelter fills a form at midnight. They send "aaj raat 30 kambal chahiye bachon ke liye aur 10 sweater". Amazon Bedrock's Converse API turns that into `child blanket +30, adult jacket +10`, using a strict prompt that allows only known item keys and never invents quantities. The change is shown as "0 → 30" and saved only when a person presses Apply. If Bedrock is unavailable, a small rules parser that knows Hinglish and Hindi number words takes over.

## Checking the books

The test I trust most does 150 random operations (claims, pickups, deliveries, releases, need changes, reroutes and clock jumps) and after every one checks that each shelter's `pledged`, `delivered` and `open` counts match its claims exactly, and that no bundle has two holders. It guards the subtle cases, such as a volunteer releasing a claim after the shelter cut its need: done naively, that would put stock back into "open" that the shelter no longer wants.

## Stack

CloudFront and S3 for the app, API Gateway HTTP API, two Python Lambdas, one DynamoDB table, EventBridge, Bedrock, all from one CDK stack. The local server runs the same Lambda router against an in-memory DynamoDB, so anyone can try it without an AWS account.
