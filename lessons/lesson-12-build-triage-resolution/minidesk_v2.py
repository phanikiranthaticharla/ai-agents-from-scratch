"""
MiniDesk v2 - Lesson 12 (build): one agent becomes two.

Lesson 10 said: add a second agent only when the work is truly different. Sorting a ticket is quick and needs no
tools; solving it needs every tool we have. So v2 is v1 plus exactly one more agent:

  1. triage agent      - one model call, no tools to run, no conversation. It only sorts the ticket:
                         refund / question / complaint, and low / high urgency. A forced "classify_ticket" schema
                         makes the answer a fixed shape (Lesson 5).
  2. resolution agent  - MiniDesk v1's Session, unchanged (Lesson 9): memory, look_up_order, search_policies.
  3. a shared ticket   - a small TicketStore with a version number on every ticket (Lesson 11). Every save says
                         "only if it's still version N". The resolution agent is the only one allowed to change status.

handle_ticket() is the orchestrator: triage writes its result onto the ticket, then hands the ticket to resolution.

usage (keep minidesk_v1.py and policies.md in this folder):
    pip install anthropic sentence-transformers
    python minidesk_v2.py --demo    # three real tickets through both agents; saves v2_demo.json
    python minidesk_v2.py --race    # Lesson 11's lost update, replayed on the real TicketStore (no API calls)
    python minidesk_v2.py           # type your own tickets (type 'quit' to stop)
"""
import copy
import json
import sys
import time

import anthropic

import minidesk_v1 as v1
from minidesk_v1 import HERE, MODEL, client

# The triage step is easy and runs on every ticket, so it can use a smaller, cheaper model (Lesson 18's first lever).
# If this model name isn't available on your account, the script falls back to MODEL and says so.
TRIAGE_MODEL = "claude-haiku-4-5"


# --- the shared ticket, with a version number (Lesson 11) ----------------------------------------------
class VersionConflict(Exception):
    pass


class TicketStore:
    def __init__(self):
        self.tickets = {}
        self.history = []                                   # every save attempt, for the demo log

    def create(self, ticket_id, text):
        self.tickets[ticket_id] = {"id": ticket_id, "version": 1, "text": text,
                                   "triage": None, "notes": [], "status": "open"}
        self.history.append({"ticket": ticket_id, "by": "customer", "result": "created v1"})
        return copy.deepcopy(self.tickets[ticket_id])

    def read(self, ticket_id):
        return copy.deepcopy(self.tickets[ticket_id])       # every agent works on its own copy

    def save(self, ticket, by, expected_version):
        current = self.tickets[ticket["id"]]
        if current["version"] != expected_version:
            self.history.append({"ticket": ticket["id"], "by": by,
                                 "result": f"REFUSED: read v{expected_version}, it's now v{current['version']}"})
            raise VersionConflict(f"read v{expected_version}, but the ticket is now v{current['version']}")
        if ticket["status"] != current["status"] and by != "resolution":
            raise PermissionError(f"only the resolution agent may change status ({by} tried)")
        ticket["version"] = expected_version + 1
        self.tickets[ticket["id"]] = copy.deepcopy(ticket)
        self.history.append({"ticket": ticket["id"], "by": by, "result": f"saved v{ticket['version']}"})
        return ticket


# --- agent 1: triage. One call, forced into a fixed shape ----------------------------------------------
CLASSIFY_TOOL = {
    "name": "classify_ticket",
    "description": "Record how this support ticket should be handled.",
    "input_schema": {
        "type": "object",
        "properties": {
            "category": {"type": "string", "enum": ["refund", "question", "complaint"]},
            "urgency": {"type": "string", "enum": ["low", "high"]},
            "reason": {"type": "string", "description": "one short sentence"},
        },
        "required": ["category", "urgency", "reason"],
    },
}

TRIAGE_PROMPT = (
    "You sort incoming support tickets for an online store. You never answer the customer. "
    "refund = the customer wants money back. question = they want information. "
    "complaint = they are unhappy about the service itself. "
    "urgency is high if the customer is upset, has asked before, or is losing money; otherwise low."
)


def triage_agent(text):
    global TRIAGE_MODEL
    t0 = time.perf_counter()
    try:
        r = client.messages.create(model=TRIAGE_MODEL, max_tokens=200, system=TRIAGE_PROMPT, tools=[CLASSIFY_TOOL],
                                   tool_choice={"type": "tool", "name": "classify_ticket"},
                                   messages=[{"role": "user", "content": text}])
    except anthropic.NotFoundError:
        print(f"  (triage model {TRIAGE_MODEL} not available on this account; using {MODEL} instead)")
        TRIAGE_MODEL = MODEL
        return triage_agent(text)
    result = next(b.input for b in r.content if b.type == "tool_use")
    return result, {"model": TRIAGE_MODEL, "input_tokens": r.usage.input_tokens,
                    "output_tokens": r.usage.output_tokens, "ms": round((time.perf_counter() - t0) * 1000)}


# --- the orchestrator: triage -> write to the ticket -> hand off to resolution --------------------------
def handle_ticket(store, ticket_id, text, show=print):
    store.create(ticket_id, text)

    # triage reads the ticket, sorts it, and saves its result (only if the ticket is still the version it read)
    t = store.read(ticket_id)
    triage, stats = triage_agent(text)
    t["triage"] = triage
    store.save(t, by="triage", expected_version=t["version"])
    show(f"  triage     -> {triage['category']}, {triage['urgency']} urgency  ({triage['reason']})")
    show(f"               {stats['model']}, 1 call, {stats['input_tokens']} input tokens, {stats['ms']} ms, no tools")

    # hand-off: the resolution agent reads the ticket (now v2) and gets the triage result as a labelled line
    t = store.read(ticket_id)
    handoff = f"[triage: category={triage['category']}, urgency={triage['urgency']}]\n{text}"
    show(f"  hand-off   -> resolution agent reads ticket v{t['version']}")
    session = v1.Session()                                  # MiniDesk v1, unchanged
    t0 = time.perf_counter()
    answer = session.handle(handoff)
    ms = round((time.perf_counter() - t0) * 1000)
    tools = [x for c in session.log for x in c["tools"]]
    for x in tools:
        show(f"  resolution -> tool: {x['name']}({x['input']})")
    show(f"               {MODEL}, {len(session.log)} call{"s" if len(session.log) != 1 else ""}, input tokens {[c['input_tokens'] for c in session.log]}, {ms} ms")

    # only the resolution agent changes status
    t["notes"].append(answer)
    t["status"] = "answered"
    saved = store.save(t, by="resolution", expected_version=t["version"])
    show(f"  ticket     -> status: answered, v{saved['version']}")
    return {"ticket_id": ticket_id, "text": text, "triage": triage, "triage_stats": stats,
            "resolution": {"model": MODEL, "calls": session.log, "ms": ms}, "answer": answer,
            "final_version": saved["version"]}


DEMO = [
    ("T-101", "Hi, my order A1001 arrived but the mouse stopped working after two days. I'd like my money back."),
    ("T-102", "Has my keyboard order A1002 shipped yet?"),
    ("T-103", "This is the third time I'm asking. Where is my keyboard, order A1002? Nobody ever replies."),
]


def demo():
    v1.load_index()
    store, out = TicketStore(), []
    for tid, text in DEMO:
        print(f"\n[{tid}] customer: {text}")
        r = handle_ticket(store, tid, text)
        print(f"[{tid}] agent: {r['answer']}")
        out.append(r)
    with open(HERE / "v2_demo.json", "w", encoding="utf-8") as f:
        json.dump({"triage_model": TRIAGE_MODEL, "resolution_model": MODEL, "tickets": out,
                   "store_history": store.history}, f, indent=2)
    print("\nsaved v2_demo.json")


def race():
    """Lesson 11's hook, on the real TicketStore: two agents read the same version, both try to save."""
    store = TicketStore()
    store.create("T-201", "Refund for order A1001, the mouse was used.")
    a = store.read("T-201"); b = store.read("T-201")
    print(f"agent A reads ticket v{a['version']}")
    print(f"agent B reads ticket v{b['version']}")
    a["notes"].append("refund denied: item used")
    store.save(a, by="agent A", expected_version=a["version"])
    print("agent A saves its note           -> ticket is now v2")
    b["status"] = "resolved"
    try:
        store.save(b, by="resolution", expected_version=b["version"])
    except VersionConflict as e:
        print(f"agent B saves its old copy       -> REFUSED: {e}")
    b = store.read("T-201")
    print(f"agent B reads again: v{b['version']}, notes = {b['notes']}")
    b["status"] = "resolved"
    store.save(b, by="resolution", expected_version=b["version"])
    final = store.read("T-201")
    print(f"agent B saves                    -> v{final['version']}, status = {final['status']}, notes = {final['notes']}")
    with open(HERE / "v2_race.json", "w", encoding="utf-8") as f:
        json.dump({"history": store.history, "final": final}, f, indent=2)
    print("\nsaved v2_race.json")


if __name__ == "__main__":
    if "--race" in sys.argv:
        race()
    elif "--demo" in sys.argv:
        demo()
    else:
        v1.load_index()
        store, n = TicketStore(), 1
        while (msg := input("ticket: ").strip()).lower() not in ("quit", "exit"):
            r = handle_ticket(store, f"T-{n:03d}", msg)
            print("agent:", r["answer"]); n += 1
