# Lesson 9 — Build: Tools, Memory & RAG (MiniDesk v1)

Video: coming soon · Previous: Lesson 8 — RAG as an Agent's Tool

Lessons 6, 7 and 8 each tested one idea in its own script. This lesson puts them into one agent: **MiniDesk v1**.

`minidesk_v1.py` is `minidesk_v0.py` (Lesson 3, included here so you can compare) plus three things:

1. **Memory.** A `Session` keeps the conversation in `self.messages` and sends it again on every call (Lesson 7).
2. **A second tool.** `search_policies` searches `policies.md` by meaning: chunk, embed, store, search (Lesson 8).
3. **A router.** `ROUTER` maps each tool name to its Python function, so adding a tool is one line.

The loop from Lesson 3 is the same loop.

Still missing on purpose:
- It **cannot act**: no refunds, no cancellations, no changes. That needs guardrails first (later lessons).
- The conversation is **never trimmed**, so every turn costs more than the last. Lesson 7 showed the fixes (a window or a summary).

## Run it

```bash
cd lessons/lesson-09-build-tools-memory-rag
pip install anthropic sentence-transformers
python minidesk_v1.py --demo     # the four-message conversation from the video, saved to v1_demo.json
python minidesk_v1.py            # chat with it yourself (type quit to stop)
```

Needs `ANTHROPIC_API_KEY` (see the main README). The first run downloads the small embedding model (about 90 MB).

## What you should see

One real run (claude-sonnet-5). Model answers vary a little from run to run.

```
loading the policy search model (first time can take up to a minute)...
[turn 1] customer: Hi, my order A1001 arrived but the mouse stopped working after two days.
          tool: look_up_order({'order_id': 'A1001'})
          tool: search_policies({'query': 'faulty item return'})
          model calls: 2, input tokens: [773, 1190]
[turn 1] agent: ... you're covered under our faulty item policy, we can replace it or refund it, your choice ...
[turn 2] customer: Can I get my money back instead of a new one?
          model calls: 1, input tokens: [1301]
[turn 2] agent: Yes, since this is a faulty item you can choose a refund instead of a replacement ...
          ... Keep in mind I can't issue the refund myself here ...
[turn 3] customer: Also, has my keyboard order A1002 shipped yet?
          tool: look_up_order({'order_id': 'A1002'})
          model calls: 2, input tokens: [1411, 1505]
[turn 3] agent: Your keyboard order A1002 has shipped and is currently in transit ...
[turn 4] customer: How much did I spend on both orders together?
          model calls: 1, input tokens: [1562]
[turn 4] agent: Order A1001 (Wireless Mouse) was 24.99 and order A1002 (Mechanical Keyboard) was 89.00, so together that's 113.99.
```

Turn 2 and turn 4 use no tools: the answer is already in the conversation. The input tokens grow on every call.

## Try this

- Add a third tool, for example `track_shipment(order_id)`. Write the function, add its schema to `TOOLS`, and add one line to `ROUTER`.
- Chat for ten turns and watch the input tokens in `v1_demo.json`-style logs grow. Then add a sliding window from Lesson 7.
