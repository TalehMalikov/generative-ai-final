# Demo video script (about 3½ minutes)

**Before recording:** `bash scripts/demo.sh` (it starts everything and opens the site). Browser
full screen at 1920×1080, zoom 100%. Record with OBS or Win+Alt+R. Say the lines in your own
words; they are prompts, not a text to read.

| Time | On screen | Say |
|---|---|---|
| 0:00 | **Home** | A wearable records a whole day: voice, heart rate, steps, temperature. This project turns its raw bytes into answers you can check. |
| 0:12 | **Home**, scroll to the big picture | Three rows. Collect: the wearable sends frames to the phone, the phone to the gateway. Process: Kafka, three Processors, Postgres, transcription. Understand: the indexer, pgvector, the assistant. Every box is its own container. |
| 0:30 | **Live architecture**, Restart, 10 min/s | No real wearable, so this replays the practice day with the real numbers. Blue dots are sensor frames, orange is audio while someone talks. Red ones fail the checksum and die at Ingest; purple ones were sent twice and die at the Processor. |
| 0:50 | Point at Kafka's partitions | Kafka splits frames by device, so one device's frames stay in order on one Processor. Devices 2 and 3 share partition 2, so Processor 2 sits idle: partitions follow the key, not the load. |
| 1:00 | Click **Crash processor 3** | Kill a Processor: its frames wait in Kafka, Processor 2 takes over from the offsets saved in Postgres, and nothing is lost or saved twice. |
| 1:12 | Switch to 30 min/s, watch the green dots | When a conversation ends it's transcribed, split into chunks, and embedded by a small model on this machine into pgvector. That's what the assistant searches. At the end of the day each wearer gets a report. |
| 1:30 | **Ask**, Nurse, click **Restaurant booked?** | Ask about the nurse's day. The answer quotes the transcript and cites it; open the excerpt, it's word for word. |
| 1:45 | Open **How this answer was made** | This is the reasoning, step by step. GPT-5.5 sorts the question first. The question is embedded locally and Postgres returns the 6 closest excerpts of this wearer only. GPT-5.5 answers from just those, with rules: cite, quote exactly, say "not found" instead of guessing. Then code checks the citations and quotes, and a second call checks the meaning. Only those 6 excerpts ever leave the machine. |
| 2:15 | Click **Kevin? (another wearer's)** | Kevin is in the courier's day, not the nurse's. The filter is in the SQL, not in the prompt, so no question can get around it. |
| 2:25 | Gardener, click **Prompt injection** | Asking it to make up an address gets refused before any search. |
| 2:32 | Nurse, click **How many conversations?** | Counting questions don't go to the transcripts at all: they're answered from a table of times, and every number must be in it. |
| 2:42 | **AI usage**, run "gpt-5-nano, string checks", find "Sandra" | The evaluation: 16 questions, 3 runs, 4 setups. GPT-5.5 got 48 of 48, the small model 37. And this one taught me the most: "the swap is with Sandra", citing a real excerpt, passes the checks, but Sandra is the manager. Checks prove an answer is grounded, not that it's right. |
| 3:05 | **Paper**, section 7 | Responsible AI: voice and heart rate are sensitive, and bystanders never agreed. So: one wearer per question, contact details removed, questions never logged, and OpenAI keeps no copy. |
| 3:20 | **AI usage**, "Who did what" | Built with Claude Code, reviewed with Codex, answered by GPT-5.5, and every prompt and every eval run is on this page. |
