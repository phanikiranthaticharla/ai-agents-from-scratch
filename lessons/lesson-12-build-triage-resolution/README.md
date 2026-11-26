# Lesson 12 — Build: Triage + Resolution Agents (MiniDesk v2)

Previous: Lesson 11 — State, Coordination & Race Conditions

Lesson 10 said: add a second agent only when the work is truly different. Sorting a ticket is quick and needs no tools.
Solving it needs every tool we have. So **MiniDesk v2** is v1 plus exactly one more agent.

`minidesk_v2.py` adds three things to `minidesk_v1.py` (Lesson 9, included here unchanged):

1. **A triage agent.** One model call, no tools to run, no conversation. A forced `classify_ticket` schema
   (Lesson 5) makes it answer in a fixed shape: `refund / question / complaint`, `low / high` urgency, and a reason.
   It runs on a smaller model, because it's easy and runs on every ticket (Lesson 18).
2. **A hand-off.** `handle_ticket()` is the orchestrator: triage writes its result onto the ticket, then the
   resolution agent (MiniDesk v1's `Session`, unchanged) gets the ticket with a `[triage: ...]` line on top.
3. **A shared ticket with a version number** (Lesson 11). Every save says "only if it's still version N",
   and only the resolution agent may change a ticket's status.

## Run it

```bash
cd lessons/lesson-12-build-triage-resolution
pip install anthropic sentence-transformers
python minidesk_v2.py --race    # Lesson 11's lost update on the real TicketStore (no API key needed)
python minidesk_v2.py --demo    # three tickets through both agents, saved to v2_demo.json
python minidesk_v2.py           # type your own tickets (type quit to stop)
```

`--demo` needs `ANTHROPIC_API_KEY` (see the main README). If the triage model isn't available on your account,
the script says so and uses the main model instead.
