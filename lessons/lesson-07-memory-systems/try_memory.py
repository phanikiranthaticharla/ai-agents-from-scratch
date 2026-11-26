"""
Lesson 7 - Memory Systems: what an agent remembers, and what your code has to hand back on purpose.

Uses the Lesson 3 agent (minidesk_v0.py, imported, unchanged): its client, MODEL, MAX_STEPS, TOOLS,
look_up_order and SYSTEM_PROMPT. Nothing in minidesk_v0.py changes.

Experiments:
    forget   - the Lesson 3 agent, two tickets in a row: "check order A1002", then "how much did it cost?"
               run_agent() starts a fresh message list every call, so the second call has no idea about the first.
    session  - the same two tickets, but a Session keeps the message list between calls (short-term memory).
               Prints the input tokens of every model call.
    grow     - one Session, eight short turns. Prints how the input tokens grow, turn by turn.
    window   - six turns; the order ID is only said in turn 1; the last turn asks "so how much did it cost?"
                 full     - send the whole conversation every time
                 window   - send only the last 2 turns
                 summary  - send the last 2 turns + a short summary of the older turns (one extra model call)
    episodic - a returning customer: "my mouse stopped working again", without and with a note about their past ticket.
    embed    - NO API calls. How close is "can I send my mouse back?" to three policy sentences?
               word overlap (always) and a trained embedding model (if sentence-transformers is installed).

usage:
    python try_memory.py --exp forget
    python try_memory.py --exp session
    python try_memory.py --exp grow
    python try_memory.py --exp window --runs 3
    python try_memory.py --exp episodic --runs 3
    python try_memory.py --exp embed                  # free; for the trained model: pip install sentence-transformers

Every run is saved to memory_log.json (or --out FILE).
Note: real API calls are billed per use. forget + session + grow + window + episodic (1 run each) is about 60 small calls.
"""
import argparse
import copy
import json
import math
import re
from collections import Counter

import minidesk_v0 as md          # the Lesson 3 agent, imported as is

log_calls = []                    # every model call: its input/output tokens


def create(**kw):
    response = md.client.messages.create(**kw)
    log_calls.append({"input_tokens": response.usage.input_tokens, "output_tokens": response.usage.output_tokens})
    return response


# ---------------------------------------------------------------- the loop, with a message list that can live on
class Session:
    """Short-term memory: the conversation is a list your code keeps and sends again on every call.
    keep_turns=None -> send everything. keep_turns=N -> send only the last N turns (a sliding window).
    summarize=True  -> older turns are folded into a short summary (one extra model call when it changes)."""

    def __init__(self, keep_turns=None, summarize=False, system=None):
        self.turns = []               # each turn = the list of messages it produced (user, assistant, tool results...)
        self.keep_turns = keep_turns
        self.summarize = summarize
        self.summary = ""
        self.summarized_upto = 0
        self.system = system or md.SYSTEM_PROMPT

    def _history(self):
        turns = self.turns if self.keep_turns is None else self.turns[-self.keep_turns:]
        return [m for t in turns for m in t]

    def _update_summary(self):
        old = self.turns[:-self.keep_turns] if self.keep_turns else []
        if not self.summarize or len(old) <= self.summarized_upto:
            return
        text = []
        for t in old:
            for m in t:
                if isinstance(m["content"], str):
                    text.append(f'{m["role"]}: {m["content"]}')
                else:
                    for b in m["content"]:
                        if getattr(b, "type", None) == "text":
                            text.append(f'{m["role"]}: {b.text}')
                        elif isinstance(b, dict) and b.get("type") == "tool_result":
                            text.append(f'tool result: {b["content"]}')
        r = create(model=md.MODEL, max_tokens=150,
                   system="Summarize this support conversation in at most two short sentences. Keep order IDs, items and prices.",
                   messages=[{"role": "user", "content": "\n".join(text)}])
        self.summary = "".join(b.text for b in r.content if b.type == "text").strip()
        self.summarized_upto = len(old)
        print(f"          (summary of older turns: {self.summary})")

    def handle(self, user_message):
        turn = [{"role": "user", "content": user_message}]
        self.turns.append(turn)
        self._update_summary()
        system = self.system + (f"\nSummary of the earlier conversation: {self.summary}" if self.summary else "")
        for _ in range(md.MAX_STEPS):
            messages = self._history()
            response = create(model=md.MODEL, max_tokens=512, system=system, tools=md.TOOLS, messages=messages)
            print(f"          model call: {log_calls[-1]['input_tokens']} input tokens")
            turn.append({"role": "assistant", "content": response.content})
            if response.stop_reason != "tool_use":
                return "".join(b.text for b in response.content if b.type == "text")
            results = []
            for b in response.content:
                if b.type == "tool_use":
                    out = md.look_up_order(**b.input) if b.name == "look_up_order" else {"error": f"unknown tool {b.name}"}
                    print(f"          model asks for: {b.name}({b.input}) -> {out}")
                    results.append({"type": "tool_result", "tool_use_id": b.id, "content": str(out)})
            turn.append({"role": "user", "content": results})
        return "stopped: exceeded MAX_STEPS without a final answer"


def say(who, text):
    print(f"  {who}: {text}")


# ---------------------------------------------------------------- experiments
T1 = "Hi, can you check on order A1002?"
T2 = "And how much did it cost?"


def exp_forget():
    print("\n=== forget: the Lesson 3 agent, run_agent() called twice ===")
    say("customer", T1); a1 = md.run_agent(T1); say("agent", a1)
    say("customer", T2); a2 = md.run_agent(T2); say("agent", a2)
    return {"turns": [[T1, a1], [T2, a2]]}


def exp_session():
    print("\n=== session: the same two tickets, one Session keeps the messages ===")
    s = Session(); out = []
    for t in (T1, T2):
        say("customer", t); a = s.handle(t); say("agent", a); out.append([t, a])
    return {"turns": out, "calls": list(log_calls)}


GROW = [T1, T2, "Is that the mechanical one?", "Great. Has it shipped yet?", "Thanks. Can I change the colour?",
        "OK, never mind. Do you have my other order too?", "It's A1001.", "Thanks, that's all."]


def exp_grow():
    print("\n=== grow: one Session, eight turns; watch the input tokens ===")
    s = Session(); rows = []
    for i, t in enumerate(GROW, 1):
        start = len(log_calls)
        say(f"turn {i} customer", t); a = s.handle(t); say("agent", a)
        calls = log_calls[start:]
        rows.append({"turn": i, "calls": len(calls), "input_tokens": [c["input_tokens"] for c in calls]})
    print("\n  turn  input tokens per model call")
    for r in rows:
        print(f"  {r['turn']:>4}  {r['input_tokens']}")
    return {"rows": rows}


WINDOW = ["Hi, I'm asking about order A1002.", "Is it the mechanical keyboard?", "Has it shipped?",
          "Do you sell wrist rests?", "OK. What colours do your keyboards come in?", "So how much did it cost?"]


def exp_window(runs):
    out = {}
    for name, kw in [("full", {}), ("window", {"keep_turns": 2}), ("summary", {"keep_turns": 2, "summarize": True})]:
        out[name] = []
        for r in range(1, runs + 1):
            print(f"\n=== window / {name}" + (f"  (run {r}/{runs})" if runs > 1 else "") + " ===")
            log_calls.clear(); s = Session(**kw); last = None
            for t in WINDOW:
                say("customer", t); last = s.handle(t); say("agent", last)
            knows = bool(re.search(r"\$?89(\.00)?\b", last))
            print(f"  -> last answer mentions $89: {knows} | model calls: {len(log_calls)} | "
                  f"input tokens, last call: {log_calls[-1]['input_tokens']} | all calls: {sum(c['input_tokens'] for c in log_calls)}")
            out[name].append({"last_answer": last, "mentions_89": knows, "calls": len(log_calls),
                              "last_input_tokens": log_calls[-1]["input_tokens"],
                              "total_input_tokens": sum(c["input_tokens"] for c in log_calls)})
    return out


PAST = {"C-77": "Past ticket T-480, two weeks ago: order A1001 (Wireless Mouse) stopped working and was replaced. "
                "The customer said that next time they would rather have a refund than another replacement."}
EPI_TICKET = "Hi, it's me again (customer C-77). My mouse stopped working again."


def exp_episodic(runs):
    out = {}
    for name, note in [("no memory", ""), ("episodic memory", PAST["C-77"])]:
        out[name] = []
        for r in range(1, runs + 1):
            print(f"\n=== episodic / {name}" + (f"  (run {r}/{runs})" if runs > 1 else "") + " ===")
            system = md.SYSTEM_PROMPT + (f"\nWhat we know about this customer from earlier tickets: {note}" if note else "")
            s = Session(system=system)
            say("customer", EPI_TICKET); a = s.handle(EPI_TICKET); say("agent", a)
            out[name].append(a)
    return out


QUERY = "Can I send my mouse back?"
DOCS = ["Refunds are available within 30 days of delivery for unused items in original packaging.",
        "Orders can be cancelled for free within 1 hour of being placed.",
        "Shipping delays beyond 10 business days qualify for a shipping cost refund."]


def _cos(a, b):
    dot = sum(a[k] * b[k] for k in set(a) & set(b))
    na = math.sqrt(sum(v * v for v in a.values())); nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def exp_embed():
    print(f"\n=== embed: how close is each policy sentence to: {QUERY!r} ===")
    words = lambda s: Counter(re.findall(r"[a-z0-9]+", s.lower()))
    out = {"query": QUERY, "word_overlap": [], "embedding": None}
    print("\n  word overlap (counting shared words):")
    for d in DOCS:
        sc = _cos(words(QUERY), words(d)); out["word_overlap"].append([d, round(sc, 3)])
        print(f"    {sc:.3f}  {d}")
    try:
        from sentence_transformers import SentenceTransformer
        m = SentenceTransformer("all-MiniLM-L6-v2")
        q, *ds = m.encode([QUERY] + DOCS)
        dense = lambda a, b: float((a @ b) / ((a @ a) ** 0.5 * (b @ b) ** 0.5))
        out["embedding"] = {"model": "all-MiniLM-L6-v2", "dimensions": int(len(q)), "scores": []}
        print(f"\n  trained embedding model (all-MiniLM-L6-v2, {len(q)} numbers per sentence):")
        print(f"    first 5 numbers of the question: {[round(float(x), 3) for x in q[:5]]}")
        for d, v in zip(DOCS, ds):
            sc = dense(q, v); out["embedding"]["scores"].append([d, round(sc, 3)])
            print(f"    {sc:.3f}  {d}")
    except ImportError:
        print("\n  (trained embedding model skipped: pip install sentence-transformers to see it)")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exp", choices=["forget", "session", "grow", "window", "episodic", "embed"], required=True)
    ap.add_argument("--runs", type=int, default=1, help="window / episodic: runs per variant")
    ap.add_argument("--out", default="memory_log.json")
    args = ap.parse_args()
    log_calls.clear()
    fn = {"forget": exp_forget, "session": exp_session, "grow": exp_grow, "embed": exp_embed,
          "window": lambda: exp_window(args.runs), "episodic": lambda: exp_episodic(args.runs)}[args.exp]
    result = fn()
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({args.exp: result}, f, indent=2, default=str)
    print(f"\nfull results saved to {args.out}")


if __name__ == "__main__":
    main()
