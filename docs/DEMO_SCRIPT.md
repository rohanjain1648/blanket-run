# Demo video script (under 3 minutes)

The rules say the video must **show** AWS in use, not just name it. The AWS moments are marked **[AWS]**.

## Before you record

1. Start a local DynamoDB if you can: `scripts/dynamodb-local.ps1` (Java) or `docker compose up -d` (LocalStack). Then `cd backend && python local_server.py`. Keep the terminal visible for a second: its first lines say which data store and which agent model it found.
2. For a cold-wave night on screen, start with `WEATHER=sample` (seeded readings, labelled "sample weather"). Without it you get tonight's live Open-Meteo forecast, labelled "Open-Meteo". Either is fine; say which one you show.
3. If you have a model, start it first (Ollama with `qwen2.5:3b`, or `AGENT_PROVIDER=bedrock` with AWS credentials). If not, skip the agent beat; the rest stands on its own.
4. Press **Reset demo** in the Coordinator tab. Browser at 1440×900. Close other tabs.

## Script

| Time | On screen | Say |
|---|---|---|
| 0:00–0:15 | Volunteer tab, the map of Delhi. Point at the header banner (coldest place tonight). | "Last winter a Delhi NGO counted around 470 homeless deaths from the cold in eight weeks. The blankets exist; they sit in drop boxes while a WhatsApp group tries to coordinate. Blanket Run gets them to the coldest people first." |
| 0:15–0:45 | Type a name, choose **Car**, press **Plan my run**. The purple route appears. Press **Claim whole run**. | "I say I have a car. The planner fills it from one drop box, up to three stops, coldest first, and tells me why. Claiming the run is one DynamoDB transaction: every bundle or none, so no one sets out for half a run." |
| 0:45–1:05 | **Picked up all**, then **Simulate drive**. Switch to **Shelter** tab signed in as that shelter: "Coming your way", ETA counting down, the 4-digit code. | "On the road, my position is live. The shelter sees who is coming and when. The caretaker has tonight's handoff code." |
| 1:05–1:25 | Back on Volunteer: type a wrong code → rejected. Type the right code → "Delivered and confirmed". | "On arrival I need that code. A wrong code changes nothing; the right one confirms delivery in the same transaction. A delivery is confirmed by the shelter, not just claimed by the driver." |
| 1:25–1:50 **[AWS]** | Shelter tab: set *Showing* to a different shelter, press **Save** on a need → "Blocked by a Cedar policy". Then show `backend/blanketrun/policies.cedar` in the editor for three seconds (the `forbid` rule on codes). | "Who may do what is decided by Cedar, AWS's open source policy language. Caretakers change only their own shelter. A forbid rule keeps codes away from drivers, which is why the volunteer screen never showed one. Every denial goes to the ledger." |
| 1:50–2:10 | Volunteer: **Report people in the cold**, click under a flyover on the map, 4 people, 2 children, send. The pulsing red spot appears with its feels-like temperature. | "People sleeping outside aren't on anyone's list. Any volunteer can pin them. It pulls that spot's weather, counts as more urgent than a shelter, and expires in three hours, because people move." |
| 2:10–2:30 | Coordinator: **Race two claims** (green and red cards), KPIs, ledger. | "Two volunteers tap the same bundle in the same instant. Condition expressions let exactly one win; the other is offered the nearest equivalent bundle. Every conflict, denial and wrong code is in the ledger." |
| 2:30–2:45 **[AWS]** | Coordinator: **Ask the dispatcher** → "Most urgent?" The answer and "Tools used: …" appear. *(If no model: show the terminal running `sam validate --lint` → "valid SAM Template" instead.)* | "The dispatcher is a Strands Agents agent, also AWS open source. It answers with live data through read-only tools; it never claims anything itself." *(Or: "The same Lambda code deploys with this AWS SAM template: functions, schedule, DynamoDB, CloudFront.")* |
| 2:45–2:58 | Terminal banner (data store), then the map. | "It runs on a laptop with AWS open source: Cedar, Strands Agents, AWS SAM and the DynamoDB API through DynamoDB local or LocalStack, with 28 tests that check the books after every step. Blanket Run: coldest first, no double claims." |

## Tips

- Say "AWS" while the AWS thing is on screen; the judges look for it.
- If something fails live, press **Reset demo** and cut. Keep it under 3:00; upload as public or unlisted on YouTube.
