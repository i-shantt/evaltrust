# evaltrust: "is the failure real?" for coding-agent-evals

A trust layer for the public harness
[`assistant-ui/coding-agent-evals`](https://github.com/assistant-ui/coding-agent-evals),
pinned at commit `b9313404` (`upstream.lock`). It asks, for each failed check:
would this check catch a real bug, would it fail a correct app, and would it
give the same answer if you ran the same agent again?

This repo is an addition to that harness, not a critique of it. The upstream
repo has no license, so nothing from it is copied here: changes to it ship as
patches against the pinned commit (`patches/`), and `scripts/setup_upstream.sh`
clones it and applies them.

<!-- RESULTS -->

## Reproduce

```bash
scripts/setup_upstream.sh work/upstream           # clone at the pinned commit + patches
python -m pytest -q                                # unit tests (offline)
UPSTREAM_DIR=work/upstream python -m pytest -q tests/test_upstream_patches.py
python scripts/check_results.py --upstream work/upstream   # re-derive every number here
```

Paid and Docker steps (not run in CI):

```bash
# Part A: gold controls + mutants (Docker, no model calls)
python -m evaltrust.mutate --upstream work/upstream --mutants mutants --repairs repairs \
  --out work/mutation --cases g1,g2,... --controls 3
python -m evaltrust.killmatrix work/mutation --out results/killmatrix.json

# Part B: repeated trials with hard caps (ANTHROPIC_API_KEY from an env file)
python -m evaltrust.paidrun --upstream work/upstream --env-file .env --cases g1,g6,g8 \
  --surfaces none,mcp,skills --attempts 5 --trial-cap 0.60 --run-cap 5.00 --ledger work/ledger.jsonl
python -m evaltrust.noise work/upstream/jobs --out results/noise.json

# Part C: judge validation
python -m evaltrust.judge_eval extract|rules|sample|replay|score ...
```

## Layout

| path | what |
|---|---|
| `HYPOTHESES.md` | pre-registration (committed before any paid call) and a dated addendum |
| `patches/` | changes to the upstream harness, as `git am` patches against the pinned commit |
| `evaltrust/` | our code: stats, gate, noise, mutation runner, kill matrix, judge validation, cost accounting, capped runner |
| `mutants/<case>/*.toml` | mutants of the reference solutions, with expected failing checks |
| `repairs/<case>.toml` | minimal repairs to reference solutions that no longer build today |
| `results/` | raw data and derived results; `scripts/check_results.py` recomputes the latter from the former |
| `tests/`, `.github/workflows/ci.yml` | offline tests; CI uses no API keys |
