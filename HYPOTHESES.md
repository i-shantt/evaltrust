# Pre-registration

Written and committed on 2026-12-02, **before any paid model call** in this
repo (the git history shows the order). Anything decided after seeing data is
labelled *exploratory* in the README. Analysis code may be fixed for bugs after
this point; the decision rules below may not change.

Upstream under test: `assistant-ui/coding-agent-evals` at
`b9313404bc41d6b435fb3fe9672c3ddc167f3ca0` (see `upstream.lock`), Harbor 0.20.0,
local Docker on an arm64 Mac (patch 0001).

## A. Check sensitivity (mutation testing). Cost: $0

Design. For each case, the gold solution (`solution/solve.sh`) is built once
in the task image and snapshotted. Each mutant is a small edit to that gold app
that breaks **one** behaviour the prompt asks for, written to look like a
plausible agent mistake. Every mutant file lists, before it is run, the check
IDs that we expect to fail (`expect_fail`). The verifier is the task's own
`tests/test.sh`, unmodified, in the gold profile (workflow and judge checks are
skipped there, so this part measures CQ/AR/BR checks only). The unmutated gold
is verified 3 times per case as a control.

Definitions (fixed now):
- A check is **unusable as a mutant detector on a case** if it fails on any of
  the 3 gold controls (it cannot distinguish broken from working there).
- A mutant is **killed** if at least one usable check that passed on all gold
  controls fails on the mutant.
- **Sensitivity** of a check = killed-by-this-check / mutants that list it in
  `expect_fail`, with a Wilson 95% CI.
- **Collateral** = usable checks that fail on a mutant but are not in its
  `expect_fail`.
- A mutant is **not applicable** if any edit anchor is missing in the gold app
  (template drift). Not-applicable mutants are reported, not counted.

Predictions:
- A1. At least 80% of applicable mutants are killed.
- A2. At least one applicable mutant survives (a requested behaviour that no
  check catches). We expect survivors mainly where a behaviour is verified only
  by a source grep.
- A3. Gold controls are not fully stable: at least one usable-looking check
  differs between the 3 gold runs of some case (verifier-level flakiness).

## B. Run-to-run noise (paid)

Configuration (fixed): Harbor `claude-code` agent, model
`anthropic/claude-haiku-5-5`, cases **g1, g6, g8**, surfaces **none, mcp,
skills**, R independent trials per (case, surface), local Docker. The judge
runs with `JUDGE_PROVIDER=anthropic` (part C). This is *not* the configuration
in the upstream grid (Claude Code there is Sonnet 5): results are reported for
this configuration only.

Sizing rule (fixed): a pilot of 2 trials (g1/none, g8/mcp) measures the mean
cost per trial `c` from token usage. Then R is the largest of 5, 4, 3 with
`9 * R * c * 1.25 <= $15` and the month staying under $80. If R = 3 does not
fit, drop g6. If that does not fit either, stop and report. Pilot trials are
**dev** data and are not pooled into any part-B estimate.

Hard caps: each trial runs with Claude Code `--max-budget-usd` (set to
`min($1.50, max($0.60, 4c))`); the runner checks spend after every job and
will not start a job whose worst case (R x per-trial cap) would push the run
past its cap.

Outcomes (fixed):
- Per-cell mean reward, SD, 95% CI (t-interval; bootstrap reported alongside).
- Pooled within-cell SD of reward, sigma_w.
- Per check: **flip rate** = fraction of cells (with that check applicable in
  at least 2 trials) whose outcomes are not all equal; and **pairwise
  disagreement** = probability that two trials of the same cell disagree.
- MDE: smallest true difference detectable at alpha 0.05 / power 0.8 for one
  cell compared with one cell, n trials each, using sigma_w; and for the mean
  over C cells (paired by cell).
- A/A false-alarm rate of a naive single-run rule ("flag a regression if a
  cell's reward drops by more than 0.05 between two runs") on pairs of
  real repeats of the same configuration.

Predictions:
- B1. sigma_w > 0.05.
- B2. Workflow checks (WF-*) have a higher pairwise disagreement rate than
  source checks (CQ-*), pooled over cells.
- B3. The naive single-run rule raises a false alarm on more than 20% of
  same-configuration cell pairs.
- B4 (replication, directional, exploratory power). Mean reward on `skills`
  is at least the mean on `none`, pooled over the three cases. Upstream found
  this for Codex and Cursor CLI; this asks whether it also holds for Claude
  Code + Haiku 5.5. A null result here is reported as "not detected at this n",
  not as a contradiction.

## C. Anthropic judge backend

The four upstream judge prompts and the `JudgeVerdict` schema are used
**verbatim**; only the API call changes (`claude-haiku-5-5`, structured JSON
output, effort `low`). No prompt tuning is planned. If any change to the
adapter is needed, it is made on **dev** items (pilot trials) only and the
headline is computed on **test** items (main-run trials).

Reference labels. For every judge item (one check on one trial) a reference
label pass/fail/insufficient_evidence is assigned from the compact transcript
and the rubric, **without looking at the judge's verdict**. For WF-E-01/WF-E-02
a deterministic labeller (exit codes of create/build commands in the parsed
transcript) gives a second reference. Who assigned the labels is stated in the
README.

Outcomes: accuracy and Cohen's kappa against reference labels with bootstrap
95% CIs; repeat-call stability (3 extra calls per test item, share of items
with identical verdicts); infra-error rate.

Predictions:
- C1. Accuracy against reference labels >= 0.85 on test items.
- C2. At least 90% of test items get the same verdict on all repeat calls.

Not run: any comparison with the upstream OpenAI judge (`gpt-5.6-luna`). We
have no OpenAI access. Agreement with that judge is unknown.

## D. Regression gate

Rule (fixed): compare a candidate run with a baseline run over the cells both
contain. D = mean over cells of (candidate cell mean - baseline cell mean).
p = one-sided stratified permutation p-value (labels shuffled within each cell,
20,000 draws). The gate **fires** iff p < 0.05 and D <= -0.03. Per-cell and
per-check flags use the same permutation within the cell, Holm-adjusted, and
are only shown when each side has n >= 3.

Evaluation: (1) false-alarm rate on A/A splits of the part-B trials (each
cell's trials randomly halved, 1,000 splits), next to the naive rule;
(2) power on synthetic regressions injected into the same data (a chosen check
forced to fail with probability q in candidate trials, reward recomputed with
upstream weights), for n = 1, 2, 3 per side.

Prediction:
- D1. The gate's A/A false-alarm rate is <= 5% while the naive rule's is
  above 20% (B3).

## Addendum, 2026-12-02 (written after the gold controls ran, before any judge labels or replays)

Changes to the plan above, and why. Nothing above is edited.

1. **Gold repairs (part A).** The first pass of gold controls showed that
   several reference solutions no longer build on today's `assistant-ui@latest`
   templates (details in the README). With a broken gold app most product
   checks fail on gold and are unusable, so the mutants could not be scored. For
   each such case a minimal, disclosed repair (`repairs/<case>.toml`, same edit
   format as the mutants, diff saved with the results) is applied after
   `solve.sh` and the kill matrix is computed on the repaired gold. The first,
   unrepaired pass is reported too. Repairs change only what is needed to make
   the reference app build and run; none was chosen by looking at mutant
   results, and the mutants were committed before either pass.
2. **Scoreable mutants (part A).** A mutant enters the kill-rate denominator
   only if at least one of its pre-registered `expect_fail` checks passes on all
   gold controls. Others are listed as unscoreable. This is decided from the
   expectations, not from outcomes.
3. **Reference labels (part C).** Labels are assigned by Claude subagents (not
   a human), each given the rubric, an evidence file per item (the commands
   relevant to that check with their exit codes and output tails, extracted by
   `evaltrust/judge_eval.py extract`) and a copy of the compact transcript, in a
   directory that holds no judge output. They are instructed not to open the
   Harbor job directories. This is weaker than human labels and is disclosed as
   such.
