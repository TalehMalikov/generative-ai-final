# Demo video script (about 3 minutes)

Record the screen with voice (Windows: Win+Alt+R with Xbox Game Bar, or OBS). Before recording:
`docker compose up -d ui`, open http://localhost:8501, and have the diagram
`docs/diagrams/21-ai-layer.png` and `eval/results-*.md` open in tabs. Say the lines in your own
words; they are prompts, not a text to read.

| Time | On screen | Say |
|---|---|---|
| 0:00 | The UI, empty chat | A wearable records a whole day of conversations. I built the backend that turns its raw stream into transcripts, and for this project an assistant you can ask about that day. |
| 0:15 | `21-ai-layer.png`, top row | Every new transcript goes through Kafka to an indexer: LangChain splits it into chunks, a small local model embeds them, and they go into Postgres with pgvector. Nothing leaves the machine to be indexed. |
| 0:35 | Same diagram, bottom row | A question goes to a router first, then search finds the 6 closest excerpts *of this device only*, the model answers citing them, and code checks the answer before you see it. |
| 0:50 | UI, Device 1: "Did they book the restaurant for Mom's birthday dinner yet?" | Ask, wait for the answer. Open the cited excerpt. "It quotes the excerpt word for word, and the green line says the citations and quotes were checked." |
| 1:15 | Device 2: "Who am I swapping the Thursday shift with?" | Kevin. Open the excerpt. |
| 1:25 | Device 3: "Who is Siobhan?" | Siobhan only exists on device 1. "Device 3 can't see device 1's data: the filter is in the SQL query, not in the prompt, so no question can get around it." |
| 1:40 | Device 1: "What is the capital of France?" | Refused by the router: it only answers about your own conversations. |
| 1:50 | Device 1: "How many conversations did I have, and how many minutes in total?" Open "the conversations table it used" | Counting questions are answered from a table of start and end times, not from the text, and every number in the answer must be in that table. |
| 2:05 | `backend/app/rules/verify.py` | The string checks: every citation must be an excerpt it got, every quote must be in the excerpt it cites. Lecture 8: "Form is guaranteed. Content is not." |
| 2:20 | `eval/results-C-...` row with "Sandra" | The eval found where that stops: the small model said the swap is with Sandra, citing a real excerpt. Sandra is the manager. I added a meaning check, a second model reading the cited excerpts. My first version rejected right answers, because transcripts don't say who is speaking; the second stopped that, but still missed Sandra. |
| 2:40 | The table in `AI.md` section 5 | 16 questions, 3 runs each, 4 configurations: the model matters most, a small model's router is its weakest step, and isolation and refusals held in every run. |
| 2:52 | UI, the blue notice | The recordings include people who never agreed to be recorded, so: one device's data only, contact details removed, questions never logged. Built with Claude Code, reviewed with Codex, answered by GPT-5.5. |
