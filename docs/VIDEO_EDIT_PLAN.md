# Demo video edit plan (2:55)

The cut covers the four points the form asks for: **about the project**, **tech stack and architecture**, **how AWS is used**, and **learning and growth**. Each part has an AWS moment on screen, because the rules say AWS must be shown, not just named.

## Source clips

| Clip | File | What's in it | Use |
|---|---|---|---|
| **A** | `20261220_23_12_43_691.mp4` (66 s, 1918×1020) | Your screen: VS Code terminal starting DynamoDB local and the server (0:00–0:16), landing page scroll (0:16–0:28), one run and a street report (0:28–1:06). | **Only 0:04–0:15**, the terminal. Clip B covers the rest more cleanly, without the browser bar or the "Allow" banner. |
| **B** | `full-run-claude.mp4` (2:19, 1920×1080, 30 fps) | A clean, scripted full run: landing page, plan and claim, shelter code, Cedar block, wrong then right code, street report, Hinglish message, race, under the hood, ledger. | Most of the video. Timestamps for each step are in `full-run-claude-marks.txt`; the video runs about 0.5 s ahead of them. |
| **C** | You make it: one architecture card (see section 3). | The diagram from the README. | Tech stack and architecture section. |

Both video files are git-ignored. Upload only the final cut to YouTube.

## Look and sound

- **Palette:** frost background `#EEF3FA`, navy `#16213A`, marigold `#FFB23F`, violet `#6A4FE0`; the same as the app.
- **Type for titles:** Bricolage Grotesque Bold, with Nunito Sans for small labels; the same fonts as the site.
- **Music:** a soft, warm lo-fi or piano bed at about -22 dB under the voice. Lift it to -14 dB in the gaps without voiceover.
- **Sound effects:** keep them few and quiet (around -18 dB).
  - a soft whoosh on each section transition
  - a click on each button press
  - a short "ding" when an action succeeds (the claim, the delivery confirmed, the race winner)
  - a low "thud" or buzz when something is refused (Cedar block, wrong code)
  - wind for the first 3 seconds of the opening
- **Transitions:** one style throughout: a 10-frame slide-push between sections, and hard cuts inside a section. Avoid spins and flashy presets.
- **Zoom:** slow 1.0→1.15 zooms with ease-in-out onto whatever the voice is describing (the button, the code, the toast). This matters more than anything else in this edit, because the UI is small at 1080p.
- **Callouts:** small rounded labels in marigold with navy text, on screen for 2–3 s, pointing at the UI element. An **AWS badge** (rounded rectangle, the service name in white on navy, with a small cloud icon) slides in at the bottom-left at every AWS moment.

## Timeline

Times in **B** are clip times (mm:ss). Adjust each in-point by ±1 s to land on the action.

| # | Final time | Source | In → out | Picture and effects | Voiceover (say it slowly) |
|---|---|---|---|---|---|
| **1. About the project** |||||
| 1 | 0:00–0:06 | Title card | — | Frost background, snow particles drifting slowly. The title **"Blanket Run"** writes on, with the subtitle "Coldest first. No double claims." *SFX: wind, then a soft chime as the title lands.* | "Last winter, one Delhi NGO counted about 474 homeless deaths in eight weeks." |
| 2 | 0:06–0:14 | B | 00:00 → 00:08 | Landing hero: the scooter drives in. Zoom slowly into the live line ("feels 1.9 °C at Yamuna Pushta"). Callout: **"Live data from the board."** | "The blankets existed. They sat in drop boxes while a WhatsApp group tried to work out who was going where." |
| 3 | 0:14–0:22 | B | 00:08 → 00:13 | The problem section, five failure cards. Each card gets a small red strike-through as it's named. | "Two people drive to the same box. Promises go silent. Nobody confirms anything arrived." |
| 4 | 0:22–0:30 | B | 00:11 → 00:27 at **2× speed** | Speed ramp through the feature rows, with a light motion blur. | "Blanket Run is a live dispatch board that gets every donated blanket to the coldest person first." |
| **2. Demo: one full run** |||||
| 5 | 0:30–0:40 | B | 00:44 → 00:53 | Board opens; "Asha" is typed; choose Car; **Plan my run**. Zoom on the plan card and its one-line reason. Callout: **"Up to 3 stops, coldest first."** *SFX: click.* | "A volunteer says what they're driving. The planner fills the car from one drop box and picks stops by tonight's forecast." |
| 6 | 0:40–0:47 | B | 00:51 → 00:57 | **Claim whole run**: zoom on the button. AWS badge: **Amazon DynamoDB, transactions.** *SFX: ding.* | "Claiming is one DynamoDB transaction: every bundle, or none." |
| 7 | 0:47–0:55 | B | 00:55 → 01:03 | Picked up all, then Simulate drive: the orange line moves on the map. Picture-in-picture of the map at the top-right. | "On the road, the driver's position is live." |
| 8 | 0:55–1:04 | B | 01:03 → 01:11 | Shelter tab: zoom on the **handoff code** and **"Coming your way · ETA"**. Callout: **"Only the shelter sees this code."** | "The shelter sees who's coming and when, and holds tonight's code." |
| 9 | 1:04–1:13 | B | 01:11 → 01:19 | The caretaker tries to edit another shelter and the toast **"Blocked by a Cedar policy"** appears. Red vignette pulse. AWS badge: **Cedar.** *SFX: thud.* | "Who may do what is decided by Cedar, AWS's open source policy language. Caretakers change only their own shelter." |
| 10 | 1:13–1:20 | B | 01:19 → 01:26 | Wrong code 0000, toast "That code does not match". Screen shake, 4 px. *SFX: buzz.* | "On arrival, a wrong code changes nothing…" |
| 11 | 1:20–1:27 | B | 01:27 → 01:32 | Right code, "Delivered and confirmed". Warm glow and a few confetti flakes. *SFX: ding.* | "…and the right one confirms the delivery in the same transaction." |
| 12 | 1:27–1:37 | B | 01:32 → 01:42 | Street report: form typed, pin dropped under the flyover, red pulse on the map. | "People sleeping outside are on nobody's list. Any volunteer can pin them, and the pin expires in three hours, because people move." |
| 13 | 1:37–1:46 | B | 01:42 → 01:58 at **1.5×** | Shelter pastes "ab sirf 10 kambal chahiye", the preview shows the need changing to 10, then Apply. Callout: **"Hindi or English, WhatsApp style."** | "Caretakers don't fill in forms at midnight. They paste a message." |
| 14 | 1:46–1:56 | B | 01:58 → 02:07 | Coordinator: **Race two claims** produces one green card and one red. Split-screen wipe between the two cards. *SFX: two clicks at once, then a ding.* | "Two people tap the same bundle at the same instant. Condition expressions let exactly one win." |
| **3. Tech stack and architecture** |||||
| 15 | 1:56–2:12 | C | — | Architecture card. It builds up box by box, left to right: Browser → (HTTP and live updates) → API router (AWS Lambda handler) → **Cedar** check → **DynamoDB** single table. Beside it: **Strands Agents** (Bedrock or Ollama), Open-Meteo weather, and the **EventBridge sweeper** every 5 min. Under it all, a **AWS SAM** frame holding Lambda, HTTP API, DynamoDB, S3 + CloudFront. | "Under the hood: a plain HTML and Leaflet front end, a Python Lambda handler, Cedar on every request, and one DynamoDB table where every change is a conditional transaction. The whole stack is one AWS SAM template." |
| 16 | 2:12–2:22 | A | 00:04 → 00:15 | Your terminal: DynamoDB local starting, then the server banner. Zoom on **"data: Amazon DynamoDB local"**. AWS badge: **DynamoDB local.** | "For this demo it runs on a laptop, on Amazon DynamoDB local, the same engine." |
| **4. How we used AWS** |||||
| 17 | 2:22–2:34 | B | 02:07 → 02:15 | "Under the hood" line in the Coordinator. Four AWS badges stack in one at a time: **Cedar · DynamoDB · Strands Agents · AWS SAM**. | "Four AWS pieces: Cedar decides access, DynamoDB keeps the books honest, Strands Agents answers the coordinator from live data, and SAM deploys it all." |
| 18 | 2:34–2:42 | B | 02:15 → 02:19 | The ledger scrolls. Callout: **"28 tests check the books after every step."** | "Every claim, refusal and delivery lands in the ledger, and 28 tests check the books after every step." |
| **5. Learning and growth** |||||
| 19 | 2:42–2:52 | B | 00:34 → 00:40 (Built on AWS section), slow zoom out | Text overlay, three short lines appearing in turn: "Correctness first, not just looks" · "Policies as code with Cedar" · "Fewer clicks for tired volunteers". | "Our biggest lesson: in a crisis, correctness matters more than features. No double claims, no lost blankets." |
| 20 | 2:52–2:55 | End card | — | Logo, the GitHub link `github.com/rohanjain1648/blanket-run`, "Built for Winter Hacks 2026 with AWS open source". Snow fades out. *SFX: soft chime.* | "Blanket Run. Coldest first." |

## Recording the voiceover

- Record in one take per section and keep a second of silence at each end. About 145 words a minute fits this timeline.
- Record in a quiet room, phone close to the mouth. Apply noise reduction, a light compressor, and normalize to about -16 LUFS.
- Say "AWS" clearly in sections 9, 15, 16 and 17. Those are the moments the judges look for.

## Building it in an editor

Any editor works. These steps assume CapCut desktop (free), or DaVinci Resolve if you prefer it.

1. **Set up the project.** Make a 1920×1080, 30 fps project and import A, B, the voiceover, the music and the sound effects.
2. **Lay down the voiceover first**, then cut clips B and A to it using the timeline table.
3. **Fit clip A.** It is 1918×1020, so scale it to fill 1080 height and crop the sides. Use only 00:04–00:15.
4. **Speed changes.** Speed ramps are in rows 4 and 13. Use "smooth" or optical flow for slow-downs only.
5. **Zooms.** Add a keyframed zoom on every row that names a button or toast.
6. **Captions.** Add auto-captions in Nunito Sans, white with a 60% navy box. Many people watch without sound.
7. **Export.** H.264, 1080p, 12–16 Mbps. Upload as **Unlisted** and check it's under 3:00.
8. **Submit.** Put the link in `docs/SUBMISSION.md` and on the submission form.
