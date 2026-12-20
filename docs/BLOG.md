# Two volunteers, one bundle: building Blanket Run with DynamoDB transactions and Cedar

*A Winter Hacks build for the AWS Builder Center.*

At 9 PM on a cold December night, a volunteer group's WhatsApp chat is where winter relief either works or falls apart. Someone posts "Lajpat Nagar box has 20 blankets". Two people reply "on it" within the same minute. A shelter that posted first gets three cars; one across the river, colder tonight, gets none. Someone says "I'll take the jackets" and goes quiet. And the family sleeping under the flyover is on nobody's list.

Blanket Run is a live dispatch board for that night. Here is what made it work.

## One transaction, all the conditions

A claim is not only "this bundle is mine". It is also "this shelter will get these 10 blankets". Both must be true together, or neither. DynamoDB's `TransactWriteItems` does it in one call: set the bundle to `claimed` only if it is still `available`; move 10 from the shelter's open need to pledged only if at least 10 are open; create the claim only if it does not exist. If two volunteers press Claim at the same instant, one transaction passes and the other fails, and the cancellation reasons say which condition failed, so the loser hears "Asha claimed B-101 first; B-102 at the same box has the same item."

A **whole run** (a car's worth of bundles to up to three places) is the same idea, bigger: every bundle, every destination and every claim in one transaction. One catch: a transaction may touch each item only once, so bundles going to the same shelter are merged into a single update that reserves several items at once.

**Delivery** carries the shelter's handoff code as a condition: `handoffCode = :code`. A wrong code fails the transaction and nothing moves. The delivery is confirmed by the shelter, not just claimed by the driver.

## Who may do what: Cedar

Handoff codes only mean something if drivers can't see them. Rather than sprinkle `if role == ...` through the code, every route asks Cedar, AWS's open source policy language. Volunteers act only on their own claims (`resource.volunteer == principal.name`). Caretakers change only their own shelter. And one `forbid` policy, which wins over any `permit`, keeps codes away from volunteers. The state endpoint asks Cedar per shelter whether this actor may view the code and blanks it if not. Denials go to the ledger, so a coordinator can see someone trying.

## Coldest first, from real weather

Ranking is unmet need × coldness, using tonight's lowest *feels-like* temperature from Open-Meteo (wind chill matters if you sleep outside). Labels use IMD's thresholds: cold-wave level at 4 °C, severe at 2 °C. Visibility gives fog categories, which show drivers a ride-slow warning. People reported sleeping outside count one and a half times as urgent as a shelter, and the report expires after three hours, because people move.

## Leases and check-ins

"I'll take it" without a deadline is how bundles get stranded, so every claim is a 45-minute hold, released by a sweeper every five minutes. Once a driver is on the road, the risk flips: if their position hasn't moved for 40 minutes, the coordinator sees "runs gone quiet" and the driver gets an "I'm safe" button.

## An agent that reads, never acts

The coordinator can ask a Strands Agents dispatcher "which place needs help most urgently, and why?" or "what should a car at Karol Bagh take?" Its five tools only read and plan. Claiming, delivering and changing needs stay with people. The same SDK reads shelter messages like "aaj raat 30 kambal chahiye bachon ke liye", and a rules parser that knows Hindi number words takes over when no model is running.

## Checking the books

The test I trust most does 150 random operations (claims, whole runs, street reports, pickups, deliveries with codes, releases, need changes, reroutes and clock jumps) and after every one checks that each place's pledged, delivered and open counts match its claims exactly, and that no bundle has two holders.

## Stack

Python on Lambda behind an HTTP API, one DynamoDB table, an EventBridge sweeper, S3 and CloudFront, all in one AWS SAM template. On a laptop the same router runs against DynamoDB local or LocalStack, with Server-Sent Events pushing every change to every open screen.
