# Lesson 8 — RAG as an Agent's Tool

Video: coming soon · Previous: Lesson 7 — Memory Systems

**Retrieval-augmented generation (RAG)** means: find the right piece of text, and hand it to the model along with the question. For an agent, that whole pipeline is **one more tool**. `search_policies` has a name, a description and one input (a query), and it returns text, exactly like `look_up_order` returns an order. The model decides **when** to search and **what** to search for. People call this *agentic RAG*.

The documents are `policies.md`, a small made-up policy handbook for the MiniDesk store. The pipeline runs on your own computer:

- **chunk**: split `policies.md` at each `## ` heading (10 chunks)
- **embed**: turn each chunk into 384 numbers with `all-MiniLM-L6-v2` (the small model from Lesson 7)
- **store**: a plain Python list (a real system uses a vector database)
- **search**: embed the query the same way and return the 3 closest chunks

For how to design this at scale (chunk sizes, hybrid search, reranking, freshness), see the RAG System Design video on the channel.

## Run it

```bash
cd lessons/lesson-08-rag-as-a-tool
pip install anthropic sentence-transformers
python try_rag.py --exp pipeline     # free: no API calls
python try_rag.py --exp all          # every experiment, about 20 small API calls
```

Needs `ANTHROPIC_API_KEY` (see the main README). The first run downloads the embedding model (about 90 MB).
`minidesk_v0.py` is the Lesson 3 agent, imported unchanged.

| experiment | what it shows |
|---|---|
| `pipeline` | chunk, embed and search, with no API calls |
| `nosearch` | the Lesson 3 agent, with no access to the policies, asked "Can I send my mouse back?" |
| `tool` | the same question with `search_policies` as a second tool |
| `always` | classic RAG (search every message) vs the tool (the agent decides): which chunks get pasted in, and the input tokens |
| `rewrite` | "Can I send it back?" in a chat: the search query the agent writes vs searching the raw message |
| `nothing` | a question the policies don't answer: "Do you offer gift wrapping?" |

## What you should see

_(filled in from the real run)_

## Try this

- Remove the "Answer policy questions only from what the search returns" rule from `RAG_RULES` and run `nothing` again.
- Add a new section to `policies.md` (say, gift cards) and ask about it. Nothing else needs to change.
