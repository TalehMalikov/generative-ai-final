# Answers you can check: an assistant over a wearable's day

Taleh Malikov · MPCS 57200 Generative AI · final project · 2026-12-09

> Drafted with Claude Code from the repository (code, tests, evaluation files); every number was
> checked against those files. The reflection in section 9 is my own.

## 1. What it is

A wearable records voice and body sensors all day. A phone forwards the raw bytes to a backend
that repairs them, saves them and turns each conversation into text. On top, an assistant answers
questions about a wearer's day ("did they book the restaurant?") and shows the words it used.
Every answer is checked before it is shown.

![Where each part lives](architecture.png)

Run it: `bash scripts/demo.sh` (Docker), then http://localhost:8501.

## 2. The data

There is no real wearable. The system plays back a **sample day**: three made-up wearers (a
nurse, a bike courier, a gardener), 16 hours, from the emulator of a hiring challenge by NodeGlobe.
That material was provided for candidate evaluation; it is used here only to run my own code and
is not republished on the website.

| What the wearable sends | How often |
|---|---|
| Voice | 20 ms pieces, only while someone talks |
| Heart rate, steps, movement, skin temperature | once a second, all day |

## 3. How it works

| Part | What it does | Built with |
|---|---|---|
| Backend | repairs the stream, saves every frame once, finds conversations, turns voice into text | Python, Kafka, 3 Processors, 2 Transcription workers |
| Database | frames, conversations, transcripts, daily reports, and the search index | Postgres + pgvector |
| Indexer | cuts each transcript into chunks and turns them into vectors | LangChain splitter, BGE (runs locally) |
| Assistant | finds the right excerpts, asks the model, checks the answer | FastAPI, GPT-5.5 |
| Website | live view, ask, AI usage, this paper | Streamlit |

What it handles, with proof:

- **A messy stream:** broken bytes, frames sent twice or lost, reboots. On the sample day it
  dropped 52 corrupt and 97 resent frames and reported 28 gaps; the validator agreed on all 151 report rows.
- **Crashes:** killing a Processor, all three Processors, a transcription worker or Summary in
  the middle of the day loses nothing and saves nothing twice (still 151/151 and 27/27).
- **Voice to text:** 27 of 27 conversations found and transcribed.
- **102 unit tests**, and a full run from an empty database.

## 4. What GPT does behind the search (RAG)

1. **Split.** Each transcript is cut into chunks of about 600 characters (LangChain).
2. **Embed.** A small local model (BGE) turns each chunk into 384 numbers, so that similar meaning
   means a similar direction. "Who am I swapping Thursday with?" lands next to "Kevin messaged about
   Thursday". Nothing leaves the machine.
3. **Search.** The question is embedded the same way, and Postgres returns the 6 closest chunks of
   **this wearer only**. That filter is in the SQL, not in the prompt.
4. **Prompt.** GPT-5.5 gets 7 rules (use only the excerpts, cite them, quote exactly, say
   "not found" rather than guess) and the 6 excerpts in tags, then the question.
5. **Generate.** The model reads only those tokens; it has no database and no tools. It thinks
   first (reasoning effort: low to route, medium to answer), then writes the answer one token at
   a time. That is why answers vary slightly from run to run.
6. **Check.** Code checks that every citation exists and every quote is word for word. A second
   call checks the meaning. A failed answer is rewritten once, or shown with a warning.

## 5. Responsible AI

**The sensitive data.**

- **Voice:** private conversations, and a voice can identify a person. In Illinois, voiceprints
  fall under the Biometric Information Privacy Act, and recording a private conversation needs
  everyone's consent.
- **Bystanders:** everyone near the wearer is recorded, and none of them agreed.
- **Health data:** heart rate, temperature, steps and movement over a day show sleep, stress,
  illness and routine.

**What the system does about it.**

| Risk | What we do |
|---|---|
| One wearer reading another's conversations | the wearer filter is in the database query, so no question can get around it; tested in every run |
| Data leaving the machine | embeddings run locally; only the question and 6 excerpts go to OpenAI, with `store=False` (no copy kept) |
| Private details in answers | phone numbers and emails are removed before display |
| Logs | the question's text is never logged |
| Made-up answers | must cite excerpts, quotes are checked, "not found" instead of a guess |
| Prompt injection, profiling a person | refused before any search |
| People not knowing | a notice on the Ask page; every prompt and every evaluation answer is published |
| Is AI needed? | counts, filters, redaction and checks are plain code; the model only does language |

**Still missing before real data:** sign-in that ties a user to their own device, deletion and
retention rules, consent from bystanders, a test for injection *spoken aloud* into a recording,
and fairness checks: the speech model is English-only and makes more errors on some accents.

**Alignment.** The system serves the wearer, but within limits set for the people around them:
it refuses to track or profile anyone. Honesty comes before helpfulness: "not found" is always
an allowed answer. And passing a check is not the same as being right: a small model answered
"the swap is with Sandra", citing a real excerpt, and passed. Sandra is the manager. The checks
prove an answer is grounded, not that it is true.

## 6. Results

16 questions with known answers, each asked 3 times (48 answers):

| Setup | Right answers | Passed the checks |
|---|---|---|
| GPT-5.5 | 48/48 | 48/48 |
| GPT-5.5 + meaning check | 48/48 | 48/48 |
| gpt-5-nano | 37/48 | 47/48 |
| gpt-5-nano, checked by GPT-5.5 | 43/48 | 48/48 |

- The model matters most.
- Every setup kept the wearers apart and refused the off-topic question and the injection.
- Reading the answers found two bugs the scores missed: redaction removed a date from one
  answer, and the quote check paired the wrong quote marks. Both are fixed and tested.

## 7. What I took from the course

Every lecture is in the project, and so are the paths I tried and turned down.

| Lecture | Idea | In the project | Tried, changed or turned down |
|---|---|---|---|
| 1 | trust metrics, not impressions | 16 questions × 3 runs × 4 setups | one run looked perfect; reading the answers found 2 bugs |
| 2 | embeddings, distance; output is a distribution | BGE vectors, cosine distance; every question asked 3 times | one run is noise |
| 3 | encoder-decoders, like image captioning | Whisper: an audio encoder and a text decoder turn voice into text | Whisper made up "bye" at quiet ends, so the quiet end is trimmed first |
| 4a | build "together" with an agent (my HW4-1); Goodhart's law | backend first, AI layer with Claude Code, review by Codex | the keyword score marked a half answer right, so I read every answer |
| 4b | responsible AI; is AI necessary? | section 5; counts come from a table, not a model | redaction first removed dates; fixed |
| 5 | prompt rules, delimiters, RAG | 7 rules, excerpts in tags, "not found" | the right excerpt ranked 3rd in the first test, so the search returns 6, for room |
| 5 | fine-tuning | not used | turned down: the facts change every day, and a person's words can be deleted from a table but not from a model's weights |
| 5 | vector databases (my HW5: Chroma) | pgvector inside the existing Postgres | Chroma turned down: a second store, and wearers kept apart by metadata instead of SQL |
| 6 | a model is not an application; LangChain; Streamlit | indexer, API, checks, website; LangChain splitter | LangChain model wrappers turned down: each provider's own SDK, both kept |
| 7 | routing to a cheaper model; decision models (my HW7) | low-effort router; gpt-5-nano tried; my HW7 fact check became the meaning check | nano got 37/48, the router was its weakest step |
| 7 | Shaaban: "Garbage In, Confident Garbage Out" | one wearer's 6 excerpts only | the Sandra answer: confident, cited, wrong |
| 8 | output you can check; "Form is guaranteed. Content is not." | string checks, meaning check, one rewrite | meaning check v1 refused right answers; v2 still passed Sandra |

## 8. How AI was used

| AI | What it did |
|---|---|
| Claude Code (Claude Opus 5.5) | wrote most of the code, tests, docs, the website and the first draft of this paper, with me |
| Codex | reviewed the code. *[To add: what it found, what was fixed.]* |
| GPT-5.5 | answers the questions inside the app |

I chose the design and the limits, reviewed and ran every piece, read every evaluation answer, and
committed each step. Because the AI that wrote the code also drafted this paper, every number here
is in a file anyone can check (`eval/results-*.md`, the tests, the validator), and the review was
done by a different model family.

## 9. Reflection and thanks

A much simpler version of this backend, one program with no AI (the `backend` branch), was my
submission to a hiring challenge, and it helped me get hired. Thank you, Professor: because of this
course I now know how to use AI properly.

*[My own reflection.]*

## References

- MPCS 57200 lectures 1 to 8, University of Chicago, autumn 2026.
- Lewis et al., *Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks*, 2020.
- Xiao et al., *C-Pack* (the BGE models), 2023.
- Greshake et al., *Indirect Prompt Injection*, 2023.
- Koenecke et al., *Racial Disparities in Automated Speech Recognition*, PNAS, 2020.
