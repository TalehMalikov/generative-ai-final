# Demo video script (about 3 minutes)

**Before recording:** `bash scripts/demo.sh` (it starts everything and opens the site). Browser
full screen at 1920×1080, zoom 100%. Record with OBS or Win+Alt+R. Say the lines in your own
words; they are prompts, not a text to read.

| Time | On screen | Say |
|---|---|---|
| 0:00 | **Home** | A wearable records a whole day: voice, heart rate, steps, temperature. This turns its conversations into text you can ask about, and shows where each answer came from. |
| 0:12 | **Paper**, the picture in section 1 | Where each part lives. Everything runs in Docker on one computer: the backend, Postgres with pgvector, the indexer, the assistant and this website. Only the question and 6 excerpts go to OpenAI. |
| 0:30 | **Live**, Start over | There's no real wearable, so this plays back a recorded sample day: a nurse, a courier, a gardener. Orange is voice, only while someone talks. Blue is the sensors, once a second. |
| 0:45 | Watch the red dots | Red frames are broken or sent twice. The backend removes them, so every frame is saved once. Killing a worker mid-day loses nothing; that's tested in the paper, section 3. |
| 1:00 | Click **Faster**, watch the green dots | When a conversation ends, the backend turns it into text. The indexer cuts it into chunks and turns them into vectors on this machine. That's what the assistant searches. |
| 1:15 | **Ask**, Nurse, click **Restaurant booked?** | Ask about the nurse's day. The answer quotes the transcript and cites it; open the excerpt, it's word for word. |
| 1:30 | Open **How this answer was made** | Step by step: GPT-5.5 sorts the question. The question becomes a vector, and Postgres returns the 6 closest excerpts of this wearer only. GPT-5.5 answers from just those, with rules: cite, quote exactly, say "not found" instead of guessing. Then code checks the citations and quotes, and a second call checks the meaning. |
| 2:00 | Click **Kevin? (another wearer's)** | Kevin is in the courier's day, not the nurse's. The wearer filter is in the database query, not the prompt, so no question can get around it. |
| 2:10 | Gardener, click **Prompt injection** | Asking it to make up an address gets refused before any search. |
| 2:18 | **AI usage**, open the evaluation, pick "gpt-5-nano, string checks", find "Sandra" | 16 questions, 3 runs each. GPT-5.5 got 48 of 48, the small model 37. This one taught me the most: "the swap is with Sandra" cites a real excerpt and passes the checks, but Sandra is the manager. The checks prove an answer is grounded, not that it's right. |
| 2:40 | **Paper**, section 7 | Responsible AI. Voice and health data are sensitive, and bystanders never agreed to be recorded. So: one wearer per question, contact details removed, questions never logged, and OpenAI does not keep the response. |
| 2:55 | **AI usage**, the table | Built with Claude Code, reviewed with Codex, answered by GPT-5.5. Every prompt and every evaluation answer is on this page. |
