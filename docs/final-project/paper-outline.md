# Reflection paper: outline and facts

Not required by the course (the slides ask only that you "show your work"), but a good place to
show it. Lecture 1's policy: "don't use AI assistance for essay questions / They are meant to
make you think and are most valuable as your opinion." So this file holds facts and structure
only; the reflection is yours to write.

## 1. What I built (facts)

- A wearable backend (Kafka, Postgres, 3 Processors, 2 Transcription workers) that turns raw
  device streams into transcripts and daily reports. Built before the course project.
- For the project, an AI layer on it ([AI.md](../../AI.md), diagram 22):
  - indexer: LangChain splitter, local BGE embeddings, pgvector;
  - assistant: router, retrieval of 6 excerpts per device, an answer citing `[n]`, string checks, a meaning check, one rewrite, redaction;
  - Streamlit UI with model comparison;
  - an eval of 16 questions × 3 runs × 4 configurations.
- Tools: Claude Code wrote the code with me (Lecture 4a's "together" method), GPT-5.5 answers
  inside the app, and Codex reviews the result.

## 2. Course idea, where it is in the project, what I tried

| Lecture | Idea from the course | Where it is | Tried / changed / rejected |
|---|---|---|---|
| 1 | "Best not to trust our impressions and use metrics and benchmarks instead" | `eval/`: fixed questions, scored, repeated 3× | One run looked perfect (16/16); reading the answers found 2 bugs the score hid |
| 2 | Embeddings, distance, the output is a distribution | Cosine distance in pgvector; answers vary run to run | Repeating each question because one run is noise |
| 3 | Encoders and latent spaces (Word2Vec, "adding that vector adds that characteristic") | Search is distance in an embedding space (BGE) | — |
| 4a | "Together": write an MVP by hand, then plan, review, simplify with an agent | The backend was hand-built first; the AI layer built with Claude Code; reviewed by Codex | Your HW4-1: "together" was fastest with the fewest bugs |
| 4a | Goodhart: "When a measure becomes a target, it ceases to be a good measure" | The eval scores keywords, so I read the answers too | The keyword score called a half answer (Siobhan) right |
| 4b | Responsible AI: privacy, transparency, robustness; "Is AI necessary?" | Consent notice; device filter in SQL; redaction; no question text in logs; counts from a table, not a model | Redaction first hid dates ("[number removed]:05"); fixed |
| 5 | Prompt engineering (delimiters, conditions, structured output) and RAG | `prompts.py`: excerpts in tags, 7 numbered rules, `NOT_FOUND`; retrieval of top 6 | Chunks first started with ". " (fixed); the dinner excerpt ranked 3rd in the first search test, so 6 for room. "Many current models do chain of thought": no CoT added, effort set instead |
| 5 | Chroma / vector DBs (your HW5: Chroma = in-memory results, 50 ms vs 1 ms) | pgvector in the existing Postgres | Chroma rejected: a second store, and isolation by metadata filter instead of SQL |
| 6 | "A model is not an application"; LangChain; Streamlit | Indexer, API, UI around the model; LangChain splitter; Streamlit UI | LangChain chat wrappers rejected: called each provider's own SDK instead (both kept switchable) |
| 7 | Routing; "Some questions need a LLM but not an expensive one"; decision models | Router at low effort; gpt-5-nano tried; your HW7 decision model that flagged invented facts led to the meaning check | nano: 37/48 right, router its weakest step (refused "mulch delivery" 3/3) |
| 7 | Shaaban: "Poor context = Garbage In, Confident Garbage Out" | Only one device's 6 excerpts, in tags | "Sandra" answer: confident, cited, wrong |
| 8 | "A model's output does not need to be trusted if it can be checked"; "Form is guaranteed. Content is not."; "Verification … moves [trust] to the specification" | String checks (form) and the meaning check (content), then one rewrite | Judge v1 rejected right answers (speakers unlabeled); v2 stopped that, still missed Sandra |

## 3. What failed (show your work)

1. Migrate ran from the old image → table missing → rebuilt.
2. The UI rebuild silently rebuilt the AI image without AI packages → a shared build definition.
3. Redaction ate dates (found by reading eval answers).
4. Quote check paired the wrong quote marks (`"milk" [3]. "bread"`).
5. The meaning check, version 1, made the system refuse right answers.
6. Half answers to two-part questions, which the keyword score marked as right.

## 4. Questions to answer in your own words

- What surprised you most: the model being the biggest factor, or the checks being weaker than they look?
- Where did the course change a decision you would otherwise have made differently?
- Responsible AI: is "one device's data, contact details removed" enough for recordings of
  people who did not consent? What would a real product need (sign-in, deletion, consent from others)?
- What would you do next: speaker labels, a stronger router, entailment models, formal specs?

## 5. AI-use note (to adapt)

"The code was written with Claude Code as a coding assistant and reviewed with Codex; the
assistant inside the app uses GPT-5.5. The prompts are in `backend/app/rules/prompts.py`, the
evaluation and every run's answers are in `eval/`, and the commit history shows each step. This
reflection is my own writing."
