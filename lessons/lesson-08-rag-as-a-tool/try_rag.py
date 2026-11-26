"""
Lesson 8 - RAG as an Agent's Tool: retrieval is just one more tool the agent calls.

Uses the Lesson 3 agent (minidesk_v0.py, imported, unchanged): its client, MODEL, MAX_STEPS, TOOLS,
look_up_order and SYSTEM_PROMPT. Nothing in minidesk_v0.py changes.

The documents are policies.md: a small, made-up policy handbook for the MiniDesk store.
A tiny RAG pipeline runs on your own computer (no extra API key):
    chunk  - split policies.md at each "## " heading (10 chunks)
    embed  - turn every chunk into 384 numbers with a small trained model (all-MiniLM-L6-v2, the one from Lesson 7)
    store  - keep the chunks and their numbers in a plain Python list (a real system uses a vector database)
    search - embed the query the same way and return the closest chunks (cosine similarity)

Experiments:
    pipeline - NO API calls. Chunk, embed, and search for "Can I send my mouse back?".
    nosearch - the Lesson 3 agent, with no access to the policies, asked "Can I send my mouse back?".
    tool     - the same question, but the agent has a second tool, search_policies. Watch it decide to call it.
    always   - "classic" RAG: search on EVERY message and paste the results in, vs. the tool: the agent decides.
               Two tickets: an order question and a policy question. Prints the input tokens of every model call.
    rewrite  - a two-turn chat: "Order A1001 arrived but I don't like it." then "Can I send it back?"
               Prints the search query the AGENT writes, and what searching the raw message would have found.
    nothing  - a question the policies don't answer: "Do you offer gift wrapping?"

usage:
    pip install sentence-transformers         # once; the first run downloads the small model (about 90 MB)
    python try_rag.py --exp pipeline           # free
    python try_rag.py --exp nosearch
    python try_rag.py --exp tool
    python try_rag.py --exp always
    python try_rag.py --exp rewrite
    python try_rag.py --exp nothing
    python try_rag.py --exp all                # everything above, about 20 small API calls

Every run is saved to rag_log.json (or --out FILE).
Note: real API calls are billed per use.
"""
import argparse
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
log_calls = []                    # every model call: its input/output tokens


# ---------------------------------------------------------------- the RAG pipeline (runs locally)
def chunk(text):
    """Split the handbook at each '## ' heading. Each chunk keeps its heading, so it makes sense on its own."""
    parts = re.split(r"\n(?=## )", text.strip())
    return [{"id": i, "title": p.splitlines()[0].lstrip("# ").strip(), "text": p.strip()}
            for i, p in enumerate(parts) if p.startswith("## ")]


class PolicyIndex:
    def __init__(self, path=HERE / "policies.md"):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError:
            raise SystemExit("This lesson needs a small embedding model: pip install sentence-transformers")
        self.model = SentenceTransformer("all-MiniLM-L6-v2")
        self.chunks = chunk(path.read_text(encoding="utf-8"))
        self.vectors = self.model.encode([c["text"] for c in self.chunks], normalize_embeddings=True)

    def search(self, query, k=3):
        q = self.model.encode([query], normalize_embeddings=True)[0]
        scores = self.vectors @ q                       # cosine similarity (the vectors are normalized)
        best = scores.argsort()[::-1][:k]
        return [{"title": self.chunks[i]["title"], "score": round(float(scores[i]), 3), "text": self.chunks[i]["text"]} for i in best]


INDEX = None


def index():
    global INDEX
    if INDEX is None:
        INDEX = PolicyIndex()
    return INDEX


def search_policies(query: str) -> str:
    """The tool. Returns the 3 closest policy chunks as plain text, with their headings and scores."""
    hits = index().search(query)
    return "\n\n".join(f"[{h['title']}] (similarity {h['score']})\n{h['text'].split(chr(10), 1)[1].strip()}" for h in hits)


SEARCH_TOOL = {
    "name": "search_policies",
    "description": (
        "Search the store's policy handbook (returns, refunds, faulty items, cancellations, shipping, "
        "changing an order, payments, price matching, warranty, privacy). Returns the 3 most relevant passages. "
        "Use this before answering any question about what the store allows. Write the query as a short, "
        "specific description of the policy you need, for example 'return policy for unused items'."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"query": {"type": "string", "description": "what to look for in the policy handbook"}},
        "required": ["query"],
    },
}

RAG_RULES = {
    "tool": (" You can also search the store's policy handbook. Answer policy questions only from what the search returns. "
             "If the search results don't answer the question, say you don't know and offer to pass it to a human. "
             "Keep answers to two or three sentences."),
    "always": (" Passages from the store's policy handbook are added in front of each customer message. Answer policy questions "
               "only from those passages. If they don't answer the question, say you don't know and offer to pass it to a human. "
               "Keep answers to two or three sentences."),
}


# ---------------------------------------------------------------- the agent: the Lesson 3 loop, with a session
import minidesk_v0 as md          # the Lesson 3 agent, imported as is (needs ANTHROPIC_API_KEY)


def create(**kw):
    r = md.client.messages.create(**kw)
    log_calls.append({"input_tokens": r.usage.input_tokens, "output_tokens": r.usage.output_tokens})
    return r


class Agent:
    """mode='none'   -> the Lesson 3 agent: look_up_order only, no policies.
       mode='tool'   -> search_policies is one more tool; the model decides when to call it.
       mode='always' -> classic RAG: every customer message is searched, and the results are pasted in front of it."""

    def __init__(self, mode):
        self.mode = mode
        self.messages = []                              # short-term memory (Lesson 7): kept between turns
        self.tools = md.TOOLS + ([SEARCH_TOOL] if mode == "tool" else [])
        self.system = md.SYSTEM_PROMPT + RAG_RULES.get(mode, "")
        self.trace = []

    def handle(self, user_message):
        content = user_message
        if self.mode == "always":
            found = search_policies(user_message)
            self.trace.append({"auto_search": user_message, "titles": re.findall(r"^\[(.*?)\]", found, re.M)})
            print(f"          (searched automatically for: {user_message!r} -> {self.trace[-1]['titles']})")
            content = f"Policy passages that may help:\n{found}\n\nCustomer message: {user_message}"
        self.messages.append({"role": "user", "content": content})
        for _ in range(md.MAX_STEPS):
            r = create(model=md.MODEL, max_tokens=400, system=self.system, tools=self.tools, messages=self.messages)
            print(f"          model call: {log_calls[-1]['input_tokens']} input tokens")
            self.messages.append({"role": "assistant", "content": r.content})
            if r.stop_reason != "tool_use":
                return "".join(b.text for b in r.content if b.type == "text").strip()
            results = []
            for b in r.content:
                if b.type != "tool_use":
                    continue
                if b.name == "look_up_order":
                    out = str(md.look_up_order(**b.input))
                elif b.name == "search_policies":
                    out = search_policies(**b.input)
                else:
                    out = f"error: unknown tool {b.name}"
                titles = re.findall(r"^\[(.*?)\]", out, re.M)
                self.trace.append({"tool": b.name, "input": b.input, "titles": titles})
                print(f"          model asks for: {b.name}({b.input})" + (f" -> {titles}" if titles else f" -> {out}"))
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": out})
            self.messages.append({"role": "user", "content": results})
        return "stopped: exceeded MAX_STEPS without a final answer"


def say(who, text):
    print(f"  {who}: {text}")


def ticket(mode, messages):
    a = Agent(mode); start = len(log_calls); turns = []
    for m in messages:
        say("customer", m); reply = a.handle(m); say("agent", reply); turns.append([m, reply])
    calls = log_calls[start:]
    return {"mode": mode, "turns": turns, "trace": a.trace, "model_calls": len(calls),
            "input_tokens": [c["input_tokens"] for c in calls], "total_input_tokens": sum(c["input_tokens"] for c in calls)}


# ---------------------------------------------------------------- experiments
Q = "Can I send my mouse back?"


def exp_pipeline():
    idx = index()
    print(f"\n=== pipeline: chunk -> embed -> store -> search ===")
    words = [len(c["text"].split()) for c in idx.chunks]
    print(f"  policies.md -> {len(idx.chunks)} chunks, {min(words)} to {max(words)} words each")
    for c in idx.chunks:
        print(f"    chunk {c['id']}: {c['title']}")
    print(f"  each chunk -> {idx.vectors.shape[1]} numbers (all-MiniLM-L6-v2)")
    print(f"  first 5 numbers of chunk 0: {[round(float(x), 3) for x in idx.vectors[0][:5]]}")
    hits = idx.search(Q, k=len(idx.chunks))
    print(f"\n  search: {Q!r}")
    for h in hits:
        print(f"    {h['score']:.3f}  {h['title']}")
    return {"chunks": [c["title"] for c in idx.chunks], "words": words, "dims": int(idx.vectors.shape[1]),
            "query": Q, "ranking": [[h["title"], h["score"]] for h in hits]}


def exp_nosearch():
    print(f"\n=== nosearch: the Lesson 3 agent, no access to the policies ===")
    return ticket("none", [Q])


def exp_tool():
    print(f"\n=== tool: search_policies is just one more tool ===")
    return ticket("tool", [Q])


TICKETS = ["Where is my order A1002?", Q]


def exp_always():
    out = {}
    for mode in ("always", "tool"):
        out[mode] = []
        for t in TICKETS:
            print(f"\n=== always vs tool / {mode} / {t!r} ===")
            out[mode].append(ticket(mode, [t]))
    print("\n  ticket                          mode     model calls  input tokens (all calls)")
    for mode in ("always", "tool"):
        for t, r in zip(TICKETS, out[mode]):
            print(f"  {t:32s}{mode:9s}{r['model_calls']:>11}  {r['total_input_tokens']:>12}")
    return out


CHAT = ["Hi, my order A1001 arrived but I don't really like it.", "Can I send it back?"]


def exp_rewrite():
    print(f"\n=== rewrite: who writes the search query? ===")
    r = ticket("tool", CHAT)
    queries = [t["input"]["query"] for t in r["trace"] if t.get("tool") == "search_policies"]
    raw = index().search(CHAT[1])
    print(f"\n  the agent searched for: {queries}")
    if queries:
        top = index().search(queries[-1])
        print(f"    -> top result: {top[0]['title']} ({top[0]['score']})")
        r["agent_query_top"] = [top[0]["title"], top[0]["score"]]
    print(f"  searching the raw message {CHAT[1]!r} would have found: {raw[0]['title']} ({raw[0]['score']})")
    r["agent_queries"] = queries
    r["raw_query_top"] = [raw[0]["title"], raw[0]["score"]]
    r["raw_query_ranking"] = [[h["title"], h["score"]] for h in raw]
    return r


def exp_nothing():
    print(f"\n=== nothing: the policies don't cover this ===")
    q = "Do you offer gift wrapping?"
    r = ticket("tool", [q])
    r["ranking"] = [[h["title"], h["score"]] for h in index().search(q)]
    print(f"  closest chunks: {r['ranking']}")
    return r


EXPS = {"pipeline": exp_pipeline, "nosearch": exp_nosearch, "tool": exp_tool, "always": exp_always,
        "rewrite": exp_rewrite, "nothing": exp_nothing}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exp", choices=list(EXPS) + ["all"], required=True)
    ap.add_argument("--out", default="rag_log.json")
    args = ap.parse_args()
    names = list(EXPS) if args.exp == "all" else [args.exp]
    result = {}
    for n in names:
        log_calls.clear()
        result[n] = EXPS[n]()
    with open(HERE / args.out, "w", encoding="utf-8") as f:
        json.dump({"model": md.MODEL, **result}, f, indent=2, default=str)
    print(f"\nfull results saved to {args.out}")


if __name__ == "__main__":
    main()
