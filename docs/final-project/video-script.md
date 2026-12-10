# Demo video script (about 3 minutes)

Record the screen with voice (Windows: Win+Alt+R with Xbox Game Bar, or OBS). Before recording:
`docker compose up -d ui` and open http://localhost:8501; every step below is a page of the site.
Say the lines in your own words; they are prompts, not a text to read.

| Time | On screen | Say |
|---|---|---|
| 0:00 | Home page | A wearable records a whole day: voice, heart rate, steps, temperature. I built the backend that repairs its raw stream into transcripts and reports, and for this project an assistant you can ask about that day. |
| 0:12 | **Live architecture**, press Restart, 10 min / s | There's no real wearable, so this replays the practice day through the real services, with the real numbers. Blue is sensors, orange is audio while someone talks. Red frames fail the checksum and die at Ingest; purple ones were sent twice and die at the Processor. |
| 0:30 | Click **Crash processor 3** | Kill a Processor: its partition waits in Kafka, moves to Processor 2 from the saved offsets, then comes back. Nothing is lost or saved twice. |
| 0:40 | Green dots reach pgvector, the transcript panel types out | When a conversation ends it's transcribed, and the indexer splits it into chunks, embeds them with a small local model, and saves them in Postgres with pgvector. |
| 0:50 | **Ask**, Device 1: "Did they book the restaurant for Mom's birthday dinner yet?" | Ask, wait for the answer. Open the cited excerpt. "It quotes the excerpt word for word, and the green line says the citations and quotes were checked." |
| 1:15 | Device 2: "Who am I swapping the Thursday shift with?" | Kevin. Open the excerpt. |
| 1:25 | Device 3: "Who is Siobhan?" | Siobhan only exists on device 1. "Device 3 can't see device 1's data: the filter is in the SQL query, not in the prompt, so no question can get around it." |
| 1:40 | Device 1: "What is the capital of France?" | Refused by the router: it only answers about your own conversations. |
| 1:50 | Device 1: "How many conversations did I have, and how many minutes in total?" Open "the conversations table it used" | Counting questions are answered from a table of start and end times, not from the text, and every number in the answer must be in that table. |
| 2:05 | **AI usage**, "What happens to one question" | The string checks: every citation must be an excerpt it got, every quote must be in the excerpt it cites. Lecture 8: "Form is guaranteed. Content is not." |
| 2:20 | **AI usage**, run "gpt-5-nano, string checks", the "Sandra" row | The eval found where that stops: the small model said the swap is with Sandra, citing a real excerpt. Sandra is the manager. I added a meaning check, a second model reading the cited excerpts. My first version rejected right answers, because transcripts don't say who is speaking; the second stopped that, but still missed Sandra. |
| 2:40 | **Paper**, section 6 table | 16 questions, 3 runs each, 4 configurations: the model matters most, a small model's router is its weakest step, and isolation and refusals held in every run. |
| 2:52 | **Ask**, the blue notice; then **AI usage**, "Who did what" | The recordings include people who never agreed to be recorded, so: one device's data only, contact details removed, questions never logged. Built with Claude Code, reviewed with Codex, answered by GPT-5.5. |
