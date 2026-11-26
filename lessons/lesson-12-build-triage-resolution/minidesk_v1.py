"""
MiniDesk v1 - Lesson 9 (build): Lessons 6, 7 and 8 in one agent.

v0 (Lesson 3) had one tool and forgot you after every message. v1 adds three things, and nothing else:
  1. memory    - a Session keeps the conversation and sends it again on every call (Lesson 7)
  2. a 2nd tool - search_policies: chunks of policies.md, embedded and searched by meaning (Lesson 8)
  3. a router   - a small dict that maps each tool name to its Python function, so adding a tool is one line

Still missing on purpose: it cannot act (no refunds, no changes), and the conversation is never trimmed,
so a long chat gets more expensive every turn. Both are later lessons.

usage:
    pip install anthropic sentence-transformers
    python minidesk_v1.py            # chat with it in the terminal (type 'quit' to stop)
    python minidesk_v1.py --demo     # the four-message conversation from the video; saves v1_demo.json
"""
import json
import os
import re
import sys
from pathlib import Path

import anthropic

MODEL = "claude-sonnet-5"
MAX_STEPS = 6
HERE = Path(__file__).resolve().parent

client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

ORDERS = {
    "A1001": {"item": "Wireless Mouse", "status": "delivered", "total": 24.99},
    "A1002": {"item": "Mechanical Keyboard", "status": "in transit", "total": 89.00},
}


def look_up_order(order_id: str) -> dict:
    return ORDERS.get(order_id, {"error": f"no order found with id {order_id}"})


# --- search_policies: Lesson 8's pipeline (chunk -> embed -> store -> search) -------------
class PolicyIndex:
    def __init__(self, path=HERE / "policies.md"):
        from sentence_transformers import SentenceTransformer
        self.model = SentenceTransformer("all-MiniLM-L6-v2")
        parts = re.split(r"\n(?=## )", path.read_text(encoding="utf-8").strip())
        self.chunks = [p.strip() for p in parts if p.startswith("## ")]
        self.vectors = self.model.encode(self.chunks, normalize_embeddings=True)

    def search(self, query, k=3):
        scores = self.vectors @ self.model.encode([query], normalize_embeddings=True)[0]
        return [self.chunks[i] for i in scores.argsort()[::-1][:k]]


_index = None


def load_index():
    """Loading PyTorch and the embedding model takes a while the first time (30-60 s on some laptops)."""
    global _index
    if _index is None:
        print("loading the policy search model (first time can take up to a minute)...", flush=True)
        _index = PolicyIndex()
        print("ready.", flush=True)
    return _index


def search_policies(query: str) -> str:
    return "\n\n".join(load_index().search(query))


# --- the tools the model can see, and the router that runs them ----------------------------
TOOLS = [
    {
        "name": "look_up_order",
        "description": (
            "Look up a single order by its exact order ID. Use this before "
            "discussing any order-specific detail like status or price."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
        },
    },
    {
        "name": "search_policies",
        "description": (
            "Search the store's policy handbook (returns, refunds, faulty items, cancellations, shipping, "
            "changing an order, payments, price matching, warranty, privacy). Returns the 3 most relevant passages. "
            "Use this before answering any question about what the store allows."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "what to look for in the policy handbook"}},
            "required": ["query"],
        },
    },
]

ROUTER = {"look_up_order": look_up_order, "search_policies": search_policies}

SYSTEM_PROMPT = (
    "You are a support agent for an online store. You can look up orders by ID and search the store's policy handbook. "
    "Answer policy questions only from what the search returns; if it isn't there, say you don't know. "
    "You cannot issue refunds, cancellations, or any other action yet. "
    "Keep answers to two or three sentences. "
    "Reply in plain text for a terminal: no Markdown, no asterisks, no bullet symbols."
)


# --- memory: the conversation lives here, between messages -----------------------------------
class Session:
    def __init__(self):
        self.messages = []            # kept between calls: short-term memory (Lesson 7)
        self.log = []                 # per model call: input tokens, and the tools it asked for

    def handle(self, user_message: str) -> str:
        self.messages.append({"role": "user", "content": user_message})

        for _ in range(MAX_STEPS):
            response = client.messages.create(
                model=MODEL,
                max_tokens=1024,
                system=SYSTEM_PROMPT,
                tools=TOOLS,
                messages=self.messages,
            )
            self.messages.append({"role": "assistant", "content": response.content})
            calls = [b for b in response.content if b.type == "tool_use"]
            self.log.append({"input_tokens": response.usage.input_tokens,
                             "tools": [{"name": b.name, "input": b.input} for b in calls]})

            if response.stop_reason != "tool_use":
                return "".join(b.text for b in response.content if b.type == "text")

            tool_results = []
            for block in calls:
                fn = ROUTER.get(block.name)
                result = fn(**block.input) if fn else {"error": f"unknown tool {block.name}"}
                tool_results.append({"type": "tool_result", "tool_use_id": block.id, "content": str(result)})
            self.messages.append({"role": "user", "content": tool_results})

        return "stopped: exceeded MAX_STEPS without a final answer"


DEMO = [
    "Hi, my order A1001 arrived but the mouse stopped working after two days.",
    "Can I get my money back instead of a new one?",
    "Also, has my keyboard order A1002 shipped yet?",
    "How much did I spend on both orders together?",
]


def demo():
    load_index()                  # load the search model up front, so turn 1 doesn't look stuck
    s = Session()
    turns = []
    for i, msg in enumerate(DEMO, 1):
        start = len(s.log)
        print(f"\n[turn {i}] customer: {msg}")
        answer = s.handle(msg)
        calls = s.log[start:]
        for c in calls:
            for t in c["tools"]:
                print(f"          tool: {t['name']}({t['input']})")
        print(f"          model calls: {len(calls)}, input tokens: {[c['input_tokens'] for c in calls]}")
        print(f"[turn {i}] agent: {answer}")
        turns.append({"turn": i, "customer": msg, "agent": answer, "calls": calls})
    with open(HERE / "v1_demo.json", "w", encoding="utf-8") as f:
        json.dump({"model": MODEL, "turns": turns}, f, indent=2)
    print("\nsaved v1_demo.json")


if __name__ == "__main__":
    if "--demo" in sys.argv:
        demo()
    else:
        load_index()
        s = Session()
        while (msg := input("you: ").strip()).lower() not in ("quit", "exit"):
            print("agent:", s.handle(msg))
