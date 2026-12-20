# Demo video script (under 3 minutes)

The rules say the video must **show** AWS in use, not just name it. The AWS moments are marked **[AWS]**. Feature names and numbers match the [README](../README.md).

## Before you record

1. **Start Amazon DynamoDB local:** `scripts\dynamodb-local.ps1` (or `scripts/dynamodb-local.sh`). It needs Java 17+.
2. **Start the app:** in a second terminal, `cd backend` then `python local_server.py`. Keep this terminal ready to show. Its first lines should read:
   ```
   Blanket Run on http://localhost:8787
     data:  Amazon DynamoDB local at http://localhost:8000
   ```
3. **Pick the weather.** For a cold-wave night on screen, start the server with `WEATHER=sample`; the header says "sample weather". Without it, you get tonight's live Open-Meteo forecast, and the header says "Open-Meteo". Say which one you're showing.
4. **Agent (optional).** If you have a model, start it first: Ollama with `qwen2.5:3b`, or set `AGENT_PROVIDER=bedrock` with AWS credentials. Without one, use the fallback beat at 2:30.
5. **Prepare the screen.** Open `backend/blanketrun/policies.cedar` in your editor, ready to switch to. In the browser, open http://localhost:8787/app.html, go to the Coordinator tab and press **Reset demo**. Then open http://localhost:8787 (the landing page) in the same tab so the video starts there. Set the window to 1440×900 and close other tabs.

## Script

| Time | On screen | Say |
|---|---|---|
| 0:00–0:15 | Landing page: the scooter drives in and the live line reads tonight's coldest place. Scroll once to the 474 paragraph, then press **Open the live board**. | "Last winter a Delhi NGO counted about 474 homeless deaths from the cold in eight weeks. The blankets exist. They sit in drop boxes while a WhatsApp group tries to coordinate. Blanket Run gets them to the coldest people first." |
| 0:15–0:40 | Type a name, choose **Car**, press **Plan my run**. Read the one-line reason; the purple route appears. Press **Claim whole run**. | "I say I have a car. The planner fills it from one drop box, up to three stops, coldest first, and tells me why. Claiming is one DynamoDB transaction: every bundle or none, so nobody sets out for half a run." |
| 0:40–0:55 **[AWS]** | Show the terminal for two seconds: *data: Amazon DynamoDB local*. Back to the browser; point at `dynamodb-local` in the header. | "That transaction just ran on Amazon DynamoDB local, AWS's own DynamoDB engine, on this laptop." |
| 0:55–1:10 | **Picked up all**, then **Simulate drive**. Switch to the **Shelter** tab, signed in as that shelter: *Coming your way* with a live arrival time, and the 4-digit handoff code. | "On the road, my position is live. The shelter sees who is coming and when. The caretaker has tonight's code." |
| 1:10–1:25 | Back on Volunteer: type a wrong code, rejected. Then the right code: "Delivered and confirmed". | "On arrival I need that code. A wrong code changes nothing. The right one confirms delivery inside the same transaction, so a delivery is confirmed by the shelter, not just claimed by the driver." |
| 1:25–1:50 **[AWS]** | Shelter tab: set *Showing* to a different shelter, press **Save** on a need: "Blocked by a Cedar policy". Switch to `policies.cedar` for three seconds and point at the `forbid` rule. | "Who may do what is decided by Cedar, AWS's open source policy language. Caretakers change only their own shelter. This forbid rule keeps codes away from drivers, which is why the volunteer never saw one. Every denial goes to the ledger." |
| 1:50–2:10 | Volunteer: **Report people in the cold**, tap under a flyover, enter 4 people and 2 children, tick "no warm clothes", send. The pulsing red pin appears with its feels-like temperature. | "People sleeping outside are on nobody's list. Any volunteer can pin them. The pin gets that spot's weather, counts as more urgent than a shelter, and expires in three hours, because people move." |
| 2:10–2:30 | Coordinator: **Race two claims** (one green card, one red). Pan over the KPIs, the **Under the hood** line and the ledger. | "Two volunteers tap the same bundle at the same instant. Condition expressions let exactly one win, and the other is offered the nearest equivalent bundle. Conflicts, Cedar denials and wrong codes all land in the ledger." |
| 2:30–2:45 **[AWS]** | Coordinator: **Ask the dispatcher** → **Most urgent?** The answer appears with "Tools used: …". *Fallback without a model:* terminal running `sam validate --lint`, showing "is a valid SAM Template". | "The dispatcher is a Strands Agents agent, also AWS open source. It answers from live data through read-only tools, and never claims anything itself." *Fallback:* "The same Lambda code deploys with this AWS SAM template: functions, schedule, DynamoDB and CloudFront." |
| 2:45–2:58 | Back to the map. | "Cedar, Strands Agents, AWS SAM and DynamoDB local, running on a laptop, with 28 tests that check the books after every step. Blanket Run: coldest first, no double claims." |

## Optional swap (if you have 20 seconds to spare or the street beat fails)

**Shelter tab → Paste a message instead.** Type `ab sirf 10 kambal chahiye`, press **Read message**, and the preview shows *Adult blanket: … → 10*. Press **Apply**; any run heading there turns red with a **Reroute** offer.

Say: "Shelters don't fill in forms at midnight. They paste a WhatsApp message, and drivers already on the way are offered the next coldest place."

## Tips

- Say "AWS" while the AWS piece is on screen; the judges look for it.
- If something goes wrong, press **Reset demo** and cut.
- Keep the video under 3:00 and upload it to YouTube as public or unlisted. Put the link in [SUBMISSION.md](SUBMISSION.md) and on the submission form.
