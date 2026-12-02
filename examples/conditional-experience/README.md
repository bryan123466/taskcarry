# A revision rule that can learn from an exception

This synthetic, local example needs Python 3.11+ and no Git repository:

```console
python -I -B examples/conditional-experience/replay.py
```

The new output is confined to `validation/local/conditional-experience-example`.
An existing output is preserved; choose another relative output with `--output`.

The example registers a writer, shares a plain document, records a task-scoped
experience about continuing the same document identity, and checks current
conditions. A counterexample from a coexisting alternative asks for review of
that exact experience revision. The writer then narrows the rule. The old result
stays with the old version, the new rule excludes an alternative, and the task
continues. A further revision adds a parallel-editing recheck condition. Without
that current value, the lesson is found but remains unknown; the response names
`reevaluate_when` as the missing group and the original task stays active.
`RESULTS.json` contains the actual comparisons and revision history.

This proves deterministic record/condition handling. It does not prove that an
AI understood a document or that a human accepted the work. In an AI chat, the
worker supplies its evidence-backed observations and decides whether to act;
the same `experience_note`, `experience_query` and `experience_feedback` engine
is available through the role-bound MCP tools.
