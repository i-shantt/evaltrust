# Mutants

One TOML file per mutant: a small edit to a case's gold app that breaks one
behaviour the case prompt asks for, written to look like a plausible coding
agent mistake. Fields:

- `behaviour`: the requested behaviour that is broken.
- `mistake`: the agent mistake being imitated.
- `expect_fail`: check IDs that, by their titles, should fail on this mutant.
  Written before the mutant was run (see git history and HYPOTHESES.md, part A).
- `prediction` (optional): our prediction where we expected a check to miss it.
- `[[edit]]`: edits applied inside the container by `evaltrust/mutant_apply.py`
  (`replace`, `regex`, `write`, `delete`, `json_del`, `shell`). If an anchor is
  missing (the upstream template moved), the mutant is reported as not
  applicable instead of being silently skipped.

The unified diff each mutant produced on the gold app is saved next to its
verifier result under `results/mutation/<case>/<mutant>.diff`.

Common families used across cases:
- `route-500`: the chat route always answers HTTP 500 JSON ("not implemented").
- `no-thread`: the page renders a placeholder instead of `<Thread />`
  (the import stays, so source greps still see it).
- `secret`: a live-looking OpenAI key is written to `.env.local`
  (generated at apply time; no key-like string is stored in this repo).
- one or two case-specific mutants that break the feature the case is about
  while keeping the strings that source checks grep for.
