# Research behind Blanket Run

What we read before designing, and what each finding changed in the product. Figures are as reported by the sources; where sources disagree, we say so.

## The problem: cold kills people without warm clothing

- **Deaths.** The Centre for Holistic Development (CHD), an NGO working with Delhi's homeless, reported about 474–478 homeless deaths in Delhi between mid-November 2024 and about 10 January 2025, and said around 80% of unidentified bodies were homeless people. Officials disputed the count.
  - Tribune India, "Biting cold claims 478 lives this winter in Delhi: NGO": https://www.tribuneindia.com/news/delhi/biting-cold-claims-478-lives-this-winter-in-delhi-ngo
  - CHD's annexure and letter to the NHRC (via IDR): https://idronline.org/wp-content/uploads/2025/01/Delhi-Winter-Homeless-Deaths-Annexure-A.pdf and https://idronline.org/wp-content/uploads/2025/01/Letter-to-NHRC-2025-Jan-11-Homeless-Deaths-in-winter-Delhi.pdf
  - The Quint, on the claims and the official denial: https://www.thequint.com/news/india/homeless-people-deaths-delhi-cold-winter-claims-ngo-chd-dusib-denial-delhi-police
- **Clothing, not only shelter.** Goonj's winter campaign "Odha Do Zindagi" starts from the line that the cold itself doesn't kill, the lack of proper clothing does. It collects clothing through volunteer-run public collection points and asks for items in usable condition.
  - https://www.goonj.org/donate/campaign/odha-do-zindagi and https://goonj.org/odz-2023
  - Uber and Goonj winter collection drive: https://www.uber.com/en-IN/newsroom/uber-partners-with-goonj-to-spread-warmth-this-winter

**What it changed:** the product moves clothing, not just shelter beds; it treats people sleeping outside as first-class destinations (street reports), and donors get a tracking link because trust drives donations.

## The system around it: shelters, rescue teams, winter plans

- Delhi's shelter board (DUSIB) runs close to 200 night shelters (reported as 82 permanent buildings plus 115 porta-cabins), adds winter tents, and runs night rescue teams roughly 10 PM–4 AM. Reported plans and capacities differ between sources and years.
  - The Pioneer, 2025 winter plan: https://www.dailypioneer.com/2025/state-editions/government-launches-winter-plan-for-homeless.html
  - ThePrint, 400 additional tents: https://theprint.in/india/delhi-govt-to-install-400-additional-tents-to-shelter-more-of-the-capitals-homeless-during-winter/3100333/
  - Deccan Herald, winter tents: https://www.deccanherald.com/india/delhi/winter-action-plan-delhi-govt-sets-up-230-tents-for-homeless-3308534
  - Tribune India, NGO urges the winter action plan be expedited: https://www.tribuneindia.com/news/delhi/ngo-urges-delhi-govt-to-expedite-winter-action-plan-amid-forecast-of-severe-cold

**What it changed:** coordination happens at night, in WhatsApp groups, under time pressure. So: one-tap claims, a WhatsApp-ready digest, Hinglish message reading, and handoff codes a caretaker can say out loud at the door.

## Cold and fog: when is a night dangerous?

- **Cold wave (IMD, plains).** A cold wave is declared when the actual minimum temperature is ≤ 4 °C (severe at ≤ 2 °C), or when the minimum is ≤ 10 °C and 4.5–6.4 °C below normal (severe beyond 6.4 °C), with conditions such as two stations and two consecutive days.
  - IMD FAQ: https://internal.imd.gov.in/section/nhac/dynamic/faq.pdf
  - IMD definitions: https://mausam.imd.gov.in/pdfs/heatcolduser/Definition.pdf
  - IMD Pune hazard atlas, cold: https://imdpune.gov.in/hazardatlas/cold.pdf
- **Fog.** Visibility categories used in Indian forecasts: very dense below 50 m, dense 50–200 m, moderate 200–500 m, shallow 500–1,000 m.
  - Explainer: https://www.business-standard.com/india-news/winter-weather-terms-explained-cold-wave-fog-smog-visibility-126011100257_1.html

**What it changed:** places are ranked by tonight's *feels-like* minimum (wind chill matters for someone outdoors), labelled with IMD's absolute thresholds ("cold-wave level", "severe cold-wave level", "cold night" up to 10 °C), and fog categories drive a ride-slow warning for drivers. Our label applies to one place's forecast; it is not an IMD declaration.

Weather data: Open-Meteo hourly `temperature_2m`, `apparent_temperature` and `visibility`, Asia/Kolkata time, from now until 9 AM: https://open-meteo.com/en/docs

## Building on AWS locally

- The hackathon requires AWS open source or AWS services, judges local and deployed builds the same, and asks the demo video to show AWS in use.
- LocalStack's single image asks for an auth token from March 2026; the free bypass ended in April 2026. So we also support Amazon DynamoDB local (Java, no Docker, no account) and keep an in-memory emulator as a last resort.
  - https://blog.localstack.cloud/localstack-single-image-next-steps/, https://blog.localstack.cloud/the-road-ahead-for-localstack/ and https://docs.localstack.cloud/getting-started/api-key/
  - https://dev.to/peytongreen_dev/localstack-now-requires-an-account-heres-how-to-test-aws-in-python-without-one-in-2026-2153
  - DynamoDB local: https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/DynamoDBLocal.html
- Cedar (policy language and engine, AWS open source): https://www.cedarpolicy.com/
- Strands Agents (agent SDK, AWS open source): https://strandsagents.com/
- AWS SAM: https://aws.amazon.com/serverless/sam/
