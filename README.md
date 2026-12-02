# evaltrust: "is the failure real?" for coding-agent-evals

A trust layer for the public harness
[`assistant-ui/coding-agent-evals`](https://github.com/assistant-ui/coding-agent-evals)
(the "xulux evals" package), pinned at commit `b9313404` (`upstream.lock`).
For each failed check it asks three questions. Would the check catch a real bug? Would it fail a correct
app? Would it give the same answer if you ran the same agent again?

This repo adds to that harness; it is not a critique of it. The harness is
already careful: gold profiles, planned N/A skips, a judge with an
`insufficient_evidence` verdict. What follows measures how far its scores can
be trusted and patches the gaps I found.

**TL;DR.**
1. Browser checks recognised only the default composer labels. With that fixed (patch 0009, with 0005–0008), the same 45 agent apps score +0.198 higher and within-cell noise halves (exploratory, 43 reproduced trials).
2. The `setup` skill points agents at `assistant-ui create`, which the CLI has refused to run for coding agents since 0.0.133 (2026-11-12). 17 of 45 trials ran into it.
3. A regression gate (patch 0004) fires on 5% of same-configuration splits. A hypothetical "alarm if any of the 9 cells dropped by more than 0.05" rule fires on 84% (verifier as run).

**What is reproduced from upstream.** The upstream repo has no license.
Changes to it ship as patches against the pinned commit (`patches/`), and
`scripts/setup_upstream.sh` clones it and applies them. So only patch context
and changed lines are reproduced. The mutants and repairs quote the short
strings of upstream code they replace (`find` in `mutants/` and `repairs/`),
and mutant and repair diffs keep only changed lines. The MIT license covers my own work in this repo. The
upstream excerpts in patches and mutants remain their authors', and I will
remove them on request.

The plan, predictions and decision rules were pre-registered in
`HYPOTHESES.md` before any paid call. One dated addendum was written after
the gold controls and before any judge label. Anything decided after seeing
data is marked *exploratory*: patches 0008 and 0009, the re-verification
of agent apps, and the redesign of the gate's per-cell and per-check flags
after an outside review are all in that category.

## Results at a glance

All intervals are 95%. The date is 2026-12-02 throughout.

- **Most checks catch the bug they target.** 36 of 44 hand-written mutants of
  the reference apps are killed (0.82 [0.68, 0.90]) with the verifier as run.
  With patch 0008 the figure is 39 of 44 (0.89 [0.76, 0.95]). Seven of the
  eight survivors were predicted, in writing, before any ran. In the five that
  survive 0008, a browser check accepts an outcome that does not show the
  requested behaviour. Three accept an error in place of a reply (the
  verifier has no model key). g7 accepts the word "confirm" still on screen,
  and g10 accepts the model picker's own label.
- **Six verifier issues, fixed by five patches (0005–0009).** Each was found because a
  reference app, a mutant or an agent's app scored wrongly, and each fix was
  re-run in Docker.
  The largest: browser checks only find a composer and send button that
  use the default labels. In 30 of my 45 agent trials the page showed a
  composer under another label, for example a `ComposerPrimitive.Input`
  with its own placeholder. In 12 more, the composer matched but the send
  button was named "Send", not "Send message". The locators missed these, and
  the browser checks gated on them failed. Re-scoring the same apps with all
  patches (exploratory, 43 reproduced trials) raises the reward by +0.198
  [+0.182, +0.214] and halves within-cell noise (SD 0.059 to 0.028; part B).
- **Reference solutions drift, as the upstream README anticipates.** It notes
  that gold overlays call `npx assistant-ui@latest create`, so a gold score
  below 1.0 after the template moves "is a gold refresh, not a script bug".
  The committed report's gold runs scored 1.0 on 10 of 11 cases on
  2026-08-27..31 (g1: 0.5). On 2026-12-02, 3 of 11 scored 1.0 as published.
  Scores from different dates are not comparable without re-running the
  golds.
- **Run-to-run noise is σ ≈ 0.06 per trial with the verifier as run**
  (Claude Code + Haiku 5.5, 45 trials). After patch 0009 it is ≈ 0.03
  (exploratory, 43 reproduced trials). Upstream has no regression alarm. A
  hypothetical "alarm if a cell dropped by more than 0.05" rule fires on 25%
  [15%, 34%] of cell pairs that are the same configuration run twice, and on
  15% [9%, 22%] after 0009. The included gate fires on 5.2% of random
  same-configuration splits. Applied across all 9 cells at once (alarm if any cell drops by more than 0.05), that rule fires on 84%.
- **The grid's main claim holds up with intervals.** For Codex, skills beat
  no docs by +0.255 [+0.157, +0.354] (10 of 11 cases better, none worse).
  For Claude Code + Haiku 5.5, skills beat no docs by +0.087 [+0.043, +0.128].
- **The Anthropic judge backend agrees with blind reference labels on
  148 of 148 items** ([0.975, 1.0]). It gave the same verdict on 146 of 148
  over four calls. The labels came from Claude subagents, not people, and only
  WF-E-02 had both classes in this sample (see limitations). No comparison
  with the default OpenAI judge was run.
- **A product interaction worth knowing about.** The `setup` skill in
  `assistant-ui/skills` recommends `npx assistant-ui@latest create` for a new
  app. The skills repo does not mention `assistant-ui setup` (checked at
  `main`, 53b2631, 2026-11-26). Since CLI 0.0.133 (2026-11-12, after the
  committed grid), `create`, `init` and `add` refuse to run when the CLI
  detects a coding agent, and point to the browser `setup` flow. The message
  offers `--force`, or `ASSISTANT_UI_ALLOW_AGENT=1`, for a person whose
  terminal inherited an agent's environment. 17 of my 45 trials ran into it
  (13 skills, 4 mcp, none on the no-docs surface; `results/noise/cli_guard.json`).
  All 13 WF-E-01 judge items failed, and all 13 hit the gate. In 7 of them,
  the agent's first `create` had already failed on a flag the CLI does not
  have (`-y`, `--skills=no`, `--skills=false`). On g1, CQ-G-03 also
  penalised the agents that followed current docs: 10 of 10 mcp/skills trials
  used `@assistant-ui/ai-sdk` and failed it, while 5 of 5 no-docs trials used
  `react-ai-sdk` and passed (patch 0005).

Spend: $2.50 of API usage for everything above ($0.06 pilot, $1.18 for 45
trials, $1.27 for 444 judge repeat calls). Mutation testing and
re-verification use no model calls. The reference labels came from Claude
subagents in my own session, which is not billed to the API key.

## A. Would a check catch a real bug? (mutation testing, no model calls)

For each case the reference solution (`solution/solve.sh`) is built once in
the task image. Its verifier, `tests/test.sh` in the gold profile, then runs
three times on the unchanged app (gold controls). It also runs once on each
**mutant**: a small edit that breaks one behaviour the prompt asks for,
written to look like a plausible agent mistake. Every mutant lists the checks
expected to fail. The mutants were committed before any of them ran
(`mutants/`, 44 across 11 cases, all scoreable). Workflow and judge checks are skipped
in the gold profile, so part A covers CQ/AR/BR checks only.

### A1. Reference solutions drift with `@latest` templates

The cases scaffold from `assistant-ui@latest` templates and examples, so what
the agent starts from changes as those packages are released. On 2026-12-02,
with the verifier as published, **3 of 11 reference solutions scored 1.0**:

| case | gold reward today | why (see `repairs/<case>.toml` for detail) |
|---|---|---|
| g2, g3, g6 | 1.000 | — |
| g1 (pb-1) | 0.375 | the current example installs `@assistant-ui/ai-sdk`, the overlay imports `@assistant-ui/react-ai-sdk`; `Thread` moved to `elements/thread.aui.tsx` |
| g4 | 0.412 | type error (TS2322) against the `@ai-sdk/mcp` the template installs |
| g5 | 0.517 | verifier: since eve 0.83.0, Next's built-in eve server fails when port 4274 is taken, and the verifier's own sidecar holds it (patch 0006) |
| g7 | 0.448 | the current langgraph example ships a `route.test.ts` that no longer type-checks once the overlay replaces the route |
| g8 | 0.655 | `createServerFn(...).inputValidator` is not a function in the TanStack Start the template installs; no page renders |
| g9 | 0.448 | the CLI with `--skip-install` now defers adding components; Metro cannot bundle |
| g10 | 0.394 | `assistant-ui add model-selector` stops at an overwrite prompt with no TTY; the file is never written |
| g11 | did not build | a cosmetic patch script's anchor is gone from the Claude preset; `set -e` stops `solve.sh` |

The upstream README already warns about this: gold overlays call
`npx assistant-ui@latest create`, and a score below 1.0 after the template
moves "is a gold refresh, not a script bug". The committed report's gold runs
(2026-08-27..31) scored 1.0 on 10 of 11 cases, with g1 at 0.5. Today 3 of 11
do, as that warning anticipates. For example, the eve change behind g5 shipped
in eve 0.83.0 on 2026-10-23, after the grid. So these numbers say nothing
about the grid's validity at the time. They do mean that a score from today
and a score from September are not comparable without re-running the gold
apps. A gold-control step in CI would
catch this (`evaltrust.mutate --controls 1`, roughly 5–15 minutes per
case, no model calls).

To score mutants at all, seven gold apps got a minimal, disclosed repair
(`repairs/`, applied after `solve.sh`, diffs in `results/mutation/<case>/`). One
case was fixed in the verifier instead (g5, patch 0006). No repair was chosen
by looking at mutant results (addendum, item 1).

### A2. Verifier issues, each with a patch

Each was found because a gold app, a mutant or an agent's app scored
wrongly. Each patch's effect was re-checked in Docker.

| patch | issue | evidence |
|---|---|---|
| 0005 | pb-1 `CQ-P-06` skips with "no AssistantCloud in source", but that reason is not in `_PLANNED_NA_PREFIXES`, so the skip scores as a **fail**. pb-1 `CQ-G-03` still requires `@assistant-ui/react-ai-sdk`, while the six other cases with that check also accept `@assistant-ui/ai-sdk` (which `react-ai-sdk` 1.4.25 itself now depends on). | All 15 of my g1 trials and 4 of the 8 committed grid g1 runs carry the CQ-P-06 skip scored as a fail (about −0.026 reward each). CQ-G-03 failed in 6 of 8 grid g1 runs, and in 10 of my 15 (below). |
| 0006 | g5: `next start` with `withEve()` serves eve on 4274 (documented in eve's `nextjs.mdx` as `EVE_NEXT_PRODUCTION_PORT`). Since eve 0.83.0 (2026-10-23), a taken port makes that startup fail (`readBuiltServerStartFailure` in `shared/framework-eve-server.js`; absent in 0.82.0, identical in 0.83.3 and 0.84.0). `test.sh` started its own sidecar there first, so `next start` failed and AR-03 failed for any app on the template's `next.config`. | The g5 gold went from 0.517 to 1.0 ×3, with Next serving eve itself (no sidecar log). |
| 0007 | pb-1 BR-06 (history survives reload) first waits for "Stop generating" to be visible. With no model key the run errors at once, the button can vanish before Playwright sees it, and BR-06 fails on an app whose persistence works. | Repaired g1 gold: BR-06 failed on all 3 controls before the patch and passed on all 3 after. The `persistence-not-loaded` mutant could not be told apart from gold before; after, it is killed by BR-06. |
| 0008 | Next.js renders an empty, visually hidden `role="alert"` (its route announcer, `#__next-route-announcer__`) on every page, and Playwright counts its 1×1 box as visible. So `get_by_role("alert")` in g5 BR-05, g6 BR-05 and g3 BR-07 matches on **any** Next page, and "reply, missing-config, or alert" passes as soon as the user's message renders. | A diagnostic probe (`results/probes/next-route-announcer/`) shows that for g5 `channel-requires-auth`, g5 `no-eve-channel` and g6 `bypass-mastra`, the route announcer was the only matching element; the screenshot shows no reply and no error. With 0008, all 9 gold controls of g3/g5/g6 still score 1.0, and those three mutants are killed by BR-05. |
| 0009 | The composer locators accept only the default labels: aria `Message input`, or placeholder `Send a message...` with three ASCII dots. There are two exceptions: g10 also accepts its gold's `Ask anything` placeholder, and g9 falls back to any textbox. The send button must be named `Send message`. Agents that build the composer from `ComposerPrimitive.Input` with their own placeholder (`Type a message…`, `Ask anything...` outside g10, or `Send a message…` with a Unicode ellipsis) fail BR-01, and with it every browser check gated on BR-01. One could read the strict labels as deliberate, rewarding apps that keep the stock Thread. Against that reading: the instructions do not ask for particular labels, BR-01's title is "Composer (message input) is visible", g9 and g10 already widen the locator, and every gold app still scores 1.0 under 0009. | Found in part B: in 30 of 45 agent apps the composer had another label, and in 12 more the send button was named "Send" (`results/reverify/br_evidence.json`). Re-running the verifier on the workspaces those agents left behind is covered below ("Re-verifying the agents' apps"). Under 0009, all 20 gold controls of the 10 affected cases still score 1.0, and every mutant gets the same verdict, killed by the same checks, as under 0008. |

On g1, the CQ-G-03 half of patch 0005 is not cosmetic. In part B all 5
no-docs trials used `@assistant-ui/react-ai-sdk` and passed CQ-G-03. All 10
mcp/skills trials followed the current docs to `@assistant-ui/ai-sdk` and
failed it. Replaying 0005's scoring on those 15 trials, without re-running
anything, moves g1's mcp − none from +0.018 to +0.044 and skills − none from
+0.042 to +0.068 (`scripts/rescore_patched.py`, `results/rescore_0005.json`,
exploratory).

### A3. Kill matrix

`results/killmatrix.md` lists every mutant: what it breaks, which checks
were expected to fail, which did, and collateral failures.

| verifier | killed | rate | survivors |
|---|---|---|---|
| as run (published for g2/g3/g6; patches 0005–0007 for the repaired cases) | 36 / 44 | **0.82** [0.68, 0.90] | g1 route-500, g5 channel-requires-auth, g5 no-eve-channel, g6 bypass-mastra, g6 route-500, g7 confirm-does-nothing, g8 chat-fn-throws, g10 model-choice-ignored |
| + 0008 (g3/g5/g6 re-run) | 39 / 44 | **0.89** [0.76, 0.95] | g1 route-500, g6 route-500, g7 confirm-does-nothing, g8 chat-fn-throws, g10 model-choice-ignored |
| + 0009 (the 10 affected cases re-run, 2 gold controls each) | 39 / 44 | **0.89** [0.76, 0.95] | the same five, with identical verdicts |
| unrepaired first pass (published verifier; only mutants whose expected checks pass on gold) | 16 / 19 | 0.84 [0.62, 0.94] | — |

- **Predicted beforehand.** Before anything ran, eight mutants were
  predicted in writing to survive (`prediction` in each mutant file). Seven
  did. The eighth, g6 `wrong-agent-id`, was killed by AR-04, which its
  prediction had left open. The one survivor I did not predict was g5
  `no-eve-channel`, and there my expectation was wrong: with
  `agent/channels/eve.ts` deleted, eve falls back to its default channel. Per eve's
  `docs/guides/auth-and-route-protection.md`, that channel's auth chain
  rejects production traffic. The page showed neither a reply nor an error,
  and BR-05 passed only through the route announcer (0008).
- **What survives, and why.** Every remaining survivor passes a browser
  check that accepts an outcome other than the requested behaviour. The
  verifier runs without a model key, so "a reply **or** an error" is accepted
  (g1/g6 route-500, g8 chat-fn-throws). g7's BR-05 accepts the word
  "confirm", which the still-pending approval card shows. g10's BR-07
  accepts the model picker's own label changing, without checking that the
  backend received the choice. A small scripted model endpoint in the
  verifier would let these checks require an actual reply. That is the
  obvious next step and is not built here.
- **Per check.** Sensitivity is in `results/killmatrix.json`. The default
  browser checks (BR-01..03, BR-06) and the secrets check (CQ-P-05) caught
  every mutant aimed at them. BR-05, the "reply" check, caught 19 of 26
  as run.
- **Gold stability.** All 33 gold control runs (11 cases × 3) gave identical
  check outcomes within each case, as did 29 more under 0008 and 0009 (62 in
  all). Pre-registered prediction A3, that they would not, did not hold. The
  verifier was deterministic on the gold apps. It is not perfectly
  deterministic on every app: one agent app (`g6-mastra__Froj3Ve`) passed
  BR-03..05 on re-verification after failing them in its original run.

## B. Would it give the same answer twice? (45 paid trials)

Setup: Harbor's `claude-code` agent with `claude-haiku-5-5`, run through the
patched runner (`--attempts 5`, patch 0003), on cases g1 (pb-1), g6 and g8 ×
surfaces none / mcp / skills × 5 trials. The judge ran with
`JUDGE_PROVIDER=anthropic` (patch 0002). This is **not** the grid's
configuration: the grid ran Claude Code on Sonnet 5, plus Codex and Cursor.
The numbers below describe this configuration only. The verifier was the
published one plus patches 0001–0004. No scoring rules change in these:
0002 swaps the judge's model provider, and 0003 adds a memory override to the
runner.
Patches 0005–0009 came later; their effect on these same trials is in
"Re-verifying the agents' apps" below. Total cost was $1.18
for 45 trials (agent $0.76, judge $0.42), with a hard cap per trial and per
run (`evaltrust/paidrun.py`).

| cell | rewards (5 trials) | mean | 95% CI (t) |
|---|---|---|---|
| g6-mastra/mcp | 0.595, 0.639, 0.676, 0.750, 0.639 | 0.660 | [0.587, 0.732] |
| g6-mastra/none | 0.694, 0.639, 0.722, 0.583, 0.583 | 0.644 | [0.566, 0.723] |
| g6-mastra/skills | 0.622, 0.784, 0.784, 0.676, 0.784 | 0.730 | [0.635, 0.825] |
| g8-vite/mcp | 0.611, 0.611, 0.583, 0.639, 0.694 | 0.628 | [0.575, 0.680] |
| g8-vite/none | 0.556, 0.556, 0.556, 0.528, 0.528 | 0.544 | [0.526, 0.563] |
| g8-vite/skills | 0.556, 0.611, 0.694, 0.778, 0.750 | 0.678 | [0.562, 0.794] |
| g1 (pb-1)/mcp | 0.525, 0.538, 0.564, 0.538, 0.564 | 0.546 | [0.524, 0.568] |
| g1 (pb-1)/none | 0.538, 0.513, 0.487, 0.641, 0.462 | 0.528 | [0.442, 0.614] |
| g1 (pb-1)/skills | 0.525, 0.575, 0.550, 0.625, 0.575 | 0.570 | [0.524, 0.616] |

- **Pooled within-cell SD σ_w = 0.058** (0.061 without judge checks). A
  single trial of one cell is good to roughly ±0.12 (2σ).
- **Minimum detectable difference** (α 0.05, power 0.8, from σ_w): one cell
  against one cell with n = 1 per side, 0.23; with n = 5, 0.10. The mean over
  all 9 cells, paired by cell: 0.077 at n = 1, 0.034 at n = 5.
- **After patch 0009** (exploratory: the 43 reproduced trials re-scored with
  all patches, below), σ_w = 0.028. MDE is 0.11 for one cell at n = 1 and
  0.05 at n = 5, and 0.036 / 0.016 for the 9-cell mean. On the same 43 trials
  with the verifier as run, σ_w is 0.059.
- **A hypothetical single-run rule** ("alarm if a cell drops by more than
  0.05"; upstream has no regression alarm), applied to pairs of real repeats
  of the *same* configuration, fires on **25% of cell pairs** (45 of 180
  ordered pairs). The interval [15%, 34%] is a cluster bootstrap over the 9
  cells, because pairs within a cell share trials. It also fires on 93% of
  whole 9-cell grids (at least one cell alarms). After 0009 it fires on
  25 of 164 pairs = 15% [9%, 22%], and on 82% of grids.
- **Which checks flip**: browser checks BR-01/BR-02 differ between repeats
  in 7 of 9 cells (pass rate 29%). BR-02, "No critical pageerror on load",
  first waits for the composer, so it fails along with BR-01. CQ-P-05 (no live secrets) flips in 6 of 9
  cells, and the WF-E-02 judge verdict in 6 of 9. AR checks almost never flip
  (4 of 360 pairs disagree). Pairwise disagreement by family: BR 15%, WF-judge
  10%, WF-rule 8%, CQ 6%, AR 1%.
- **Surface effect replicates in this configuration**: skills − none =
  **+0.087** [+0.043, +0.128] pooled over the three cases (permutation
  p = 0.002; per case g6 +0.085, g8 +0.133, g1 +0.042). mcp − none = +0.039
  [+0.006, +0.070]; skills − mcp = +0.048 [+0.011, +0.085]. The sign agrees
  with the committed grid's Codex and Cursor results.

Most browser checks fail before any real interaction. The per-trial evidence
is in `results/reverify/br_evidence.json`.

- BR-01 failed in 32 of 45 trials, each time waiting for the composer.
  - In 30, the page's accessibility snapshot shows a textbox under another
    label: `Type a message…`, `Write a message…`, `Ask anything...`, or
    `Send a message…` with a Unicode ellipsis.
  - In one (`pb-1__PfBoRWk`), the main area was still empty when the
    snapshot was taken. The re-run shows `Send a message…`.
  - In one (`pb-1__UH5MNY5`), the page was still `Loading…`.
- BR-01 passed in the other 13.
  - In 12 of them, BR-03 failed waiting for a button named "Send message"
    while the app's button is named "Send".
  - In the 13th (`g6-mastra__Froj3Ve`), the snapshot shows a "Send message"
    button and no textbox.

So the BR-01/02 flips above largely track which placeholder the agent
happened to pick (patch 0009, part A2).

### Re-verifying the agents' apps (exploratory)

Harbor keeps each trial's `/workspace`, so the verifier can be run again on
the exact app an agent left behind, without paying for another agent run.
`evaltrust/reverify.py` starts a fresh task container for each of the 45
part-B trials and copies the workspace in. It then runs `tests/test.sh`
twice: once with the verifier the run used (patches 0001–0004), and once with
all patches (0001–0009). No trajectory and no API key go into the
container, so only CQ/AR/BR checks are re-scored. The trial's original
workflow and judge outcomes are kept as they were.

Results (`results/reverify.json`, from `results/reverify/records.jsonl`):

- **The re-run reproduces the original verifier.** With the verifier the run
  used, 923 of 930 product-check outcomes match the original trial
  (0.992 [0.985, 0.996]). The 7 that differ come from two trials:
  - `pb-1__UH5MNY5`: the app depends on `better-sqlite3`, whose native build
    needs `make`, and the task image has no `make`. The app fails to start in
    both arms, so AR-01..04 fail where they passed in the original run.
  - `g6-mastra__Froj3Ve`: BR-03..05 passed in the re-run and failed in the
    original. This is browser-level variation on an unchanged app.

  Both trials are kept in the tables below and excluded from the
  "reproduced" comparison.
- **Effect of patches 0005–0009 on the same apps**: patched − original is
  **+0.198 [+0.182, +0.214]** in product-plus-workflow reward on the 43
  reproduced trials. Over all 45, patched − re-run is +0.190
  [+0.170, +0.208]. 44 of 45 trials score higher; the exception is
  `pb-1__UH5MNY5`.
- **Within-cell noise halves.** On the reproduced trials, the pooled
  within-cell SD falls from 0.059 to 0.028. Most of the run-to-run variation
  in part B came from which composer label an agent happened to choose, not
  from what the app did.

| cell | original | re-run, as used | all patches | patched − re-run |
|---|---|---|---|---|
| g6-mastra/mcp | 0.660 | 0.692 | 0.846 | +0.154 |
| g6-mastra/none | 0.644 | 0.644 | 0.822 | +0.178 |
| g6-mastra/skills | 0.730 | 0.730 | 0.881 | +0.151 |
| g8-vite/mcp | 0.628 | 0.628 | 0.839 | +0.211 |
| g8-vite/none | 0.544 | 0.544 | 0.767 | +0.222 |
| g8-vite/skills | 0.678 | 0.678 | 0.833 | +0.156 |
| g1 (pb-1)/mcp | 0.546 | 0.546 | 0.796 | +0.250 |
| g1 (pb-1)/none | 0.528 | 0.487 | 0.647 | +0.160 |
| g1 (pb-1)/skills | 0.570 | 0.570 | 0.795 | +0.225 |

Each check that changed outcome, and the patch responsible:

| check | change | trials | patch |
|---|---|---|---|
| BR-01 / BR-02 | fail → pass | 31 / 31 | 0009: both wait for the composer first (BR-02 is "No critical pageerror on load") |
| BR-03 / BR-04 | fail → pass | 43 / 43 | 0009: in the re-run, 31 had waited for the composer and 12 for a send button named "Send message" (the apps' button is "Send") |
| BR-05 | fail → pass | 1 (g8) | 0009 |
| CQ-G-03 | fail → pass | 10 (all g1 mcp/skills) | 0005 (accept `@assistant-ui/ai-sdk`) |
| CQ-P-06 | fail → N/A | 15 (all g1) | 0005 (no AssistantCloud in source) |

Under all patches, BR-01..04 pass on 44 of 45 trials. The one failure is
`pb-1__UH5MNY5`, whose app does not start.

Surface differences, re-run vs all patches (mean difference, 95% bootstrap CI
over the five trials per cell):

| case | comparison | re-run, as used | all patches |
|---|---|---|---|
| g6 | mcp − none | +0.048 [−0.042, +0.144] | +0.024 [−0.003, +0.046] |
| g6 | skills − none | +0.085 [+0.004, +0.162] | +0.059 [+0.031, +0.081] |
| g6 | skills − mcp | +0.038 [−0.067, +0.132] | +0.035 [+0.008, +0.060] |
| g8 | mcp − none | +0.083 [+0.050, +0.122] | +0.072 [+0.050, +0.094] |
| g8 | skills − none | +0.133 [+0.056, +0.206] | +0.067 [+0.028, +0.100] |
| g8 | skills − mcp | +0.050 [−0.033, +0.128] | −0.006 [−0.044, +0.033] |
| g1 | mcp − none | +0.059 [−0.036, +0.172] | +0.149 [+0.037, +0.332] |
| g1 | skills − none | +0.083 [−0.015, +0.196] | +0.148 [+0.032, +0.332] |
| g1 | skills − mcp | +0.024 [−0.009, +0.057] | −0.001 [−0.026, +0.024] |

With the patches, the intervals narrow and the docs surfaces still beat no
docs in every case. On g6 and g8 the gaps shrink, because some of the old gap
was composer labels. On g1 they grow, because CQ-G-03 no longer penalises the
package the docs recommend.

Caveats:

- This analysis was designed after seeing the part-B failures, so it is
  exploratory, not pre-registered.
- Only CQ/AR/BR checks are re-scored. Workflow and judge outcomes are the
  original ones.
- BR-05 (all three cases) and BR-06 (g1) still fail on 43 of 45 and 15 of 15
  trials. Both send a message and wait up to 20 s for an assistant message or
  an error message. The verifier has no model key, and in these apps neither
  appears, while the gold apps show an error. I did not investigate whether
  this is an error-handling gap in the agents' apps or a property of the
  keyless environment. Telling the two apart would need a model key or a stub
  provider in the verifier.

## C. The committed grid, with intervals

`report/latest.json` at the pinned commit holds 68 runs: one per (case,
harness, surface), on 2026-08-20 and 2026-09-03. Since every cell is n = 1,
the honest way to compare surfaces is paired by case (11 cases), with a
bootstrap over cases and a sign test (`evaltrust/grid.py`,
`results/grid_reanalysis.json`).

| harness | comparison | mean diff in reward | 95% CI | better / worse / tied | sign test p |
|---|---|---|---|---|---|
| codex | skills − none | **+0.255** | [+0.157, +0.354] | 10 / 0 / 1 | 0.002 |
| codex | skills − mcp | **+0.320** | [+0.224, +0.413] | 11 / 0 / 0 | 0.001 |
| codex | mcp − none | −0.066 | [−0.140, −0.013] | 0 / 7 / 4 | 0.016 |
| cursor-cli | skills − none | +0.110 | [+0.001, +0.208] | 8 / 2 / 1 | 0.11 |
| cursor-cli | skills − mcp | +0.094 | [+0.024, +0.175] | 7 / 2 / 2 | 0.18 |
| cursor-cli | mcp − none | +0.016 | [−0.095, +0.129] | 5 / 5 / 1 | 1.0 |

The grid's headline, that skills beat no docs, holds up for Codex. Its effect
is larger than the single-cell noise measured in part B (σ_w ≈ 0.06 for a
different agent), the sign is consistent across 10 of 11 cases, and it shows
up in the product checks rather than the workflow checks. With skills, Codex
fails on average 3.4 fewer CQ checks [1.5, 5.2], 2.5 fewer BR checks
[1.3, 3.9] and 0.6 fewer AR checks [0.3, 1.0], and the WF difference is
+0.2 [−0.7, +1.1]. For Cursor the skills gain is mostly in workflow checks:
2.2 fewer WF failures [1.3, 3.1], with no clear change in product checks. The
Claude Code runs on the pinned commit are too few to compare.

*Exploratory* (`exploratory_composer_locator` in the same file). In 26 of
the 68 grid runs, the first failing browser check is a locator miss, while
the page's accessibility snapshot shows a textbox under another label:
Codex 21 (none 8, mcp 10, skills 3), Cursor 5. This is the same pattern as
in part B, and patch 0009 addresses it. Codex hits it far less with skills
(3 of 11 runs) than without (8) or with MCP (10). So part of Codex's BR gain
with skills may come from using the default labels, not only from building a
working app. Re-running these grid apps under 0009 would settle it, but
their workspaces are not in the repo.

## D. The Anthropic judge backend (patch 0002)

The four upstream judge prompts and the `JudgeVerdict` schema are used
verbatim. Only the API call changes (`claude-haiku-5-5`, structured JSON,
effort `low`). No prompt was tuned. The test items are every judged workflow
check in the 45 main-run trials: 148 items (32 more were skipped by the
verifier before any judge call because no `create` command was run).

**Reference labels.** Nine Claude subagents (Opus 5.5) each labelled one batch of
whole trials, so each read a trial's transcript once for all its checks.
Each worked in a directory holding only the rubrics, the instruction, an
evidence file per item and the compact transcript, with no judge output
(`scripts/prepare_labelling.py` refuses to build the directory if a verdict
file is present). Their instructions are in
`results/judge/labelling-instructions.md`. The labels and their one-line
reasons are in `results/judge/labels.jsonl`.

| | n | agreement | 95% CI |
|---|---|---|---|
| judge vs reference labels, all | 148 | **148 / 148** | [0.975, 1.0] |
| WF-E-01 (create errors) | 13 | 13 / 13 (all fail) | [0.77, 1.0] |
| WF-E-02 (type/build errors) | 45 | 45 / 45 (34 fail, 11 pass) | [0.92, 1.0] |
| WF-T-01 (started the app) | 45 | 45 / 45 (all pass) | [0.92, 1.0] |
| WF-T-02 (tested the running app) | 45 | 45 / 45 (all pass) | [0.92, 1.0] |
| same verdict on all 4 calls (original + 3 repeats) | 148 | 146 / 148 | [0.952, 0.996] |
| infra errors | 592 calls | 0 | |

How to read this: WF-E-02 is the only check with both outcomes in this
sample, so it is the only real test of discrimination (45/45). For the
others, agreement shows the judge did not invent failures or passes where
the answer was clear. One of the two unstable items is WF-T-01-e442045625.
The original call said pass (matching the reference), and all three repeats
said fail.

The deterministic labeller for WF-E-01/02 (`judge_eval.py rules`: exit
codes, plus TypeScript/build error text for WF-E-02) agrees with the
reference labels on 55 of 58 items. All three disagreements are cases where
the exit code misleads. Twice a refused `assistant-ui create` reported exit 0
because its output was piped to `tail`. Once a `tsc` "failed" with exit 144
because the agent's own `pkill` killed the shell. The LLM judge read the
output and got all three right. Agents pipe commands through `| head` and
`| tail` often (labellers flagged it in several WF-E-02 items), so exit codes
alone would be a weaker grader than the judge.

## E. Patches

Apply them with `scripts/setup_upstream.sh` (`git am` onto `b9313404`). Each
has offline tests in `tests/test_upstream_patches.py`, and CI applies them to
a fresh clone.

| patch | what it does |
|---|---|
| 0001 | Local Docker on arm64: skip the amd64-only Blaxel sandbox API install. Needed to run anything here; it does not change scoring. |
| 0002 | Optional Anthropic judge backend (`JUDGE_PROVIDER=anthropic`). The four prompts and the `JudgeVerdict` schema are unchanged; OpenAI stays the default. |
| 0003 | Repeated trials: `scripts/run.py --attempts N` (Harbor `n_attempts`), plus `--agent-kwarg`, `--model`, `--judge` and `--override-memory-mb`. `scripts/ingest.py` keeps every trial (not only the newest per cell) and writes the per-cell mean, SD and a t-interval. |
| 0004 | `scripts/regress.py`: a regression gate that fires only when a drop is larger than run-to-run noise (stratified permutation test over cells, p < 0.05 and mean drop ≥ 0.03). Secondary flags: per-cell (moderated t-test, Holm) and per-check (exact permutation, Holm over the checks that can reach significance). |
| 0005 | Scoring: two conditional "not applicable" skip reasons were scored as failures; pb-1 CQ-G-03 now accepts `@assistant-ui/ai-sdk`, as six other cases already do, and its title says so. |
| 0006 | g5: start Next before the eve sidecar (since eve 0.83.0, Next's built-in eve server fails on a taken port). |
| 0007 | pb-1 BR-06: wait for the run's outcome, not for the Stop button. |
| 0008 | g3/g5/g6: do not count Next's route announcer as an alert. |
| 0009 | Browser checks: find a composer built from `ComposerPrimitive` with its own placeholder, and a send button named "Send". |

How the gate behaves on real repeats, from part B (`results/noise.json`):

- **False alarms (A/A).** Each cell's 5 trials were split at random into a
  "baseline" and a "candidate" half, 1,000 times. The gate fired on **5.2%**
  of splits [4.0%, 6.8%]. The naive rule (any cell drops by more than 0.05)
  fired on **84%**. With one trial per side, the gate fired on 4.9% and the
  naive rule on 94%. The interval is Monte Carlo error over random splits of
  this one data set. The check verifies the implementation's false-alarm
  rate. It does not cover batch effects between a real baseline and
  candidate, such as day-to-day `@latest` drift.
- **Secondary flags (A/A).** Some cell was flagged in 3.8% of the 1,000 half
  splits (2 vs 2 per cell) and in 2.0% of a separate 200. Some check was
  flagged in 1.5% of those 200.
- **Power.** Synthetic regressions force one check to fail in every
  candidate trial. With 1 / 2 trials per side the gate catches a broken AR-04
  (weight 2, about −0.05 reward) 49% / 86% of the time. The other two
  pre-registered injections are less informative than intended. BR-03
  already fails in all 45 trials (behind the composer locator), so forcing
  it to fail changes nothing, and power is 5%. CQ-P-04 has weight 1, so a
  forced failure costs about 0.026 reward. That is below the gate's 0.03
  minimum drop, so the gate is built not to fire on it (18% / 31%). A
  one-check CQ regression is too small for this gate. The per-check flag
  caught the forced AR-04 and CQ-P-04 failures in 100% of simulations at both
  1 and 2 trials per side, and BR-03 in none (it never passes).
- **Minimum n for each output.**
  - The gate: 1 trial per cell per side.
  - Per-cell flags: a pooled SD with at least 4 degrees of freedom, e.g.
    2 trials per side in 2 cells.
  - Per-check flags: 1 trial per side, but at that n a check has to break in
    at least 5 cells (smallest p = 2⁻⁵) to be flaggable when it is the only
    check that changed.
  - An earlier version tested each cell with an exact permutation test, like
    the gate. It could not fire below 5 trials per side: 3 vs 3 has a
    smallest p of 1/20 = α, and 4 vs 4 over 9 cells gives p_holm ≥ 0.129.
    Plain Holm over about 30 checks at 1 trial per side gave p_holm ≥ 0.059,
    so that version could never flag a check either. Both were fixed after
    an outside review (tests in `tests/test_gate.py`).

## Pre-registered predictions: what held up

| | prediction | result |
|---|---|---|
| A1 | ≥ 80% of applicable mutants killed | **held**: 0.82 [0.68, 0.90] as run (36/44); 0.89 with patch 0008. The interval's lower end is below 0.80. |
| A2 | at least one mutant survives | **held**: 8 survive as run, 5 with 0008/0009 |
| A3 | gold controls not fully stable | **did not hold**: every gold control gave identical check outcomes across its runs (62 runs: 33 across 11 cases, plus 9 and 20 under 0008 and 0009). The verifier is deterministic on the gold apps. One agent app showed browser-level flakiness (`g6-mastra__Froj3Ve`, part B). |
| B1 | σ_w > 0.05 | **held narrowly, with the verifier as run**: 0.058. After 0009 it is 0.028 (exploratory), which would not hold. |
| B2 | workflow checks flip more than source checks | **not supported**: WF − CQ pairwise disagreement +0.035 [−0.022, +0.064]. Browser checks flip most (15%). |
| B3 | naive single-run rule false-alarms on > 20% of same-config cell pairs | **held, with the verifier as run**: 25% [15%, 34%] (cluster bootstrap). After 0009 it is 15% [9%, 22%], below the 20% line (exploratory). |
| B4 | skills ≥ none for Claude Code + Haiku 5.5 | **held**: +0.087 [+0.043, +0.128] |
| C1 | judge accuracy vs reference labels ≥ 0.85 | **held**: 148/148 [0.975, 1.0], with the caveats on labels and class balance below |
| C2 | ≥ 90% of items get the same verdict on all repeat calls | **held**: 146/148 = 98.6% [95.2%, 99.6%] |
| D1 | gate A/A false-alarm ≤ 5% while the naive rule's > 20% | **held in spirit, missed as written**: 5.2% [4.0%, 6.8%], consistent with its nominal 5% level but over the 5% line. Naive rule: 84%. |

## Limitations and deviations

- **Not the grid's configuration.** Part B used Claude Code with Haiku 5.5
  (the grid used Sonnet 5 for Claude Code), on 3 of 11 cases, local Docker on
  an arm64 Mac, with the container memory override at 6 GB (tasks specify
  8 GB). σ_w and the effect sizes describe this setup only.
- **Templates drift by date.** Every number here is from 2026-12-02 with that
  day's `@latest` packages. Gold apps, agents' starting points and some
  checks' behaviour change as packages release (part A1).
- **Mixed verifier versions in the kill matrix.** g2/g3/g6 were scored with
  the verifier as published. The repaired cases were scored with patches
  0005–0007 applied, because without them the repaired gold still failed
  checks for verifier reasons. The 0008 matrix re-ran g3/g5/g6, and the 0009 matrix re-ran the 10 cases it touches (not g9).
  The unrepaired first pass is in `results/mutation-published/`.
- **Gold repairs are mine.** Seven gold apps needed edits to build at all.
  The edits are minimal and their diffs are published, but a different
  repair could change which checks are usable.
- **Mutants are mine.** 44 hand-written mutants are a small sample of
  possible agent mistakes. A kill rate measures these mutants, not all bugs.
  One expectation was wrong (g5 `no-eve-channel`: eve falls back to a default
  channel when the file is deleted, see eve's `auth-and-route-protection.md`).
- **Reference labels are by Claude, not people.** Nine Claude Opus 5.5
  subagents labelled the judge items blind (no access to verdicts, written instructions
  in `results/judge/labelling-instructions.md`). They share a model family
  with the judge (Haiku 5.5), so shared blind spots would inflate agreement.
  In this sample WF-T-01 and WF-T-02 were pass for every item and WF-E-01
  fail for every item, so agreement there shows no ability to discriminate;
  only WF-E-02 has both classes.
- **No OpenAI judge comparison.** The upstream default judge (OpenAI) was
  not run. I had no OpenAI access. How the Anthropic backend compares with it
  is unknown.
- **Docker contention.** The paid run overlapped with the Docker mutation
  runs on the same machine. I checked all 45 trials for exceptions and
  network errors and found none (no Harbor exceptions; no timeout, reset or overload errors in the agent logs), but timing-sensitive browser checks could
  still be affected.
- **One process slip.** While writing mutants, a gold-source dump run also
  picked up and ran the first mutant files (`work/golddump-runs`). This was a
  harness debug run; the mutants' expectations had already been written, and
  those results are not used.
- **A g9 run was void.** My first repaired g9 run used a 2.5 GB container
  limit, and Expo ran out of memory (the task specifies 8 GB). Those results
  were deleted, and g9 was re-run at 6 GB.
- **Re-verification limits.** The task image has no `make`, so one agent
  app with a native dependency (`better-sqlite3`) could not be rebuilt and
  was excluded from the reproduced comparison. Re-verification re-scores only
  CQ/AR/BR checks. BR-05/BR-06 still fail on almost every agent app, for a
  reason I did not pin down (part B).
- **Deviations from the pre-registration.**
  - Gate power was planned at 1, 2 and 3 trials per side. With 5 trials per
    cell, 3 vs 3 is impossible, so only 1 and 2 were run.
  - Per-cell and per-check flags were planned "only at n ≥ 3", using the
    gate's permutation test. Per-cell flags now use a moderated t-test from
    2 trials per side. Per-check flags now apply from 1 trial per side,
    with Holm restricted to checks that can reach significance (Tarone).
    The pre-registered design could not fire at realistic n (part E).
  - The naive rule's interval is now a cluster bootstrap over cells. The
    pre-registered binomial interval treated dependent pairs as independent.
- **Labelling cost.** The nine labelling subagents ran in my Claude Code
  session, not on the API key, so they are not in the $2.50.
- **Exploratory analyses** (composer-locator buckets, the 0005 rescoring and
  the re-verification of agent workspaces) were designed after seeing data
  and are labelled as such.

## Reproduce

Needs Python 3.11+ and git. The Docker and paid steps also need Docker and
Harbor 0.20, installed as the upstream README says
(`uv tool install 'harbor[blaxel]==0.20'`; this repo's runs used a venv at
`work/.venv`). `setup_upstream.sh` clones upstream from GitHub, so CI and
the patch tests need network access and the pinned commit to stay available.

```bash
scripts/setup_upstream.sh work/upstream           # clone at the pinned commit + all patches
python -m pytest -q                                # unit tests (offline)
UPSTREAM_DIR=work/upstream python -m pytest -q tests/test_upstream_patches.py
python scripts/check_results.py --upstream work/upstream   # re-derive every committed result
```

`check_results.py` recomputes the kill matrices, the noise analysis, the
judge scores, the re-verification summary and the grid re-analysis from the
committed raw data, and fails on any difference. For the 0005 rescoring and
the CLI-gate and browser-check evidence, the per-trial rows need trial files
that are not committed, so it re-derives every summary count from the
committed rows. CI runs all of the above with no API keys.

Docker and paid steps (not run in CI):

```bash
# A: gold controls + mutants (Docker, no model calls)
python -m evaltrust.mutate --upstream work/upstream --mutants mutants --repairs repairs \
  --out work/mutation --cases g1,g2,g3,g4,g5,g6,g7,g8,g9,g10,g11 --controls 3 --memory 6g
python -m evaltrust.killmatrix work/mutation --out results/killmatrix.json --markdown results/killmatrix.md

# B: repeated trials with hard caps (ANTHROPIC_API_KEY read from an env file, never printed)
python -m evaltrust.paidrun --upstream work/upstream --env-file .env --harbor-bin work/.venv/bin \
  --cases g1,g6,g8 --surfaces none,mcp,skills --attempts 5 --trial-cap 0.60 --run-cap 5.00 \
  --ledger work/ledger.jsonl
python -m evaltrust.noise work/upstream/jobs --out results/noise.json

# Re-verify the agents' workspaces under two verifier versions (Docker, no model calls).
# work/upstream-0004: the pinned commit with only patches 0001-0004 applied (what the run used).
scripts/setup_upstream.sh work/upstream-0004 0004
python -m evaltrust.reverify --jobs work/upstream/jobs \
  --arm published=work/upstream-0004 --arm patched=work/upstream --out work/reverify
python scripts/reverify_summary.py work/reverify/records.jsonl --out results/reverify.json
python scripts/collect_evidence.py work/upstream/jobs work/reverify    # CLI-gate and browser-check evidence
python scripts/rescore_patched.py work/upstream/jobs --out results/rescore_0005.json

# D: judge validation
python -m evaltrust.judge_eval extract --upstream work/upstream --jobs work/upstream/jobs --out work/judge --split test
python -m evaltrust.judge_eval rules   --upstream work/upstream --jobs work/upstream/jobs --out work/judge/rules.jsonl
python scripts/prepare_labelling.py --upstream work/upstream --jobs work/upstream/jobs \
  --judge-dir work/judge --split test --out work/labelling --batches 9
python -m evaltrust.judge_eval replay  --upstream work/upstream --jobs work/upstream/jobs \
  --items work/judge/items-test.jsonl --out work/judge/replay.jsonl --k 3 --cap 2.50
python -m evaltrust.judge_eval score --labels results/judge/labels.jsonl \
  --verdicts results/judge/verdicts-test.jsonl --items results/judge/items-test.jsonl \
  --rules results/judge/rules.jsonl --replay results/judge/replay.jsonl --out results/judge.json
```

Using the gate on your own runs, with the patched upstream:

```bash
python scripts/run.py ... --attempts 2          # 1 is enough for the gate; per-cell flags need 2+ per side
python scripts/ingest.py ...                     # keeps every trial, per-cell mean/SD/CI
python scripts/regress.py --baseline old/latest.json --candidate new/latest.json
```

## Layout

| path | what |
|---|---|
| `HYPOTHESES.md` | pre-registration (committed before any paid call) and a dated addendum |
| `patches/` | changes to the upstream harness, as `git am` patches against the pinned commit |
| `evaltrust/` | stats, gate, noise analysis, mutation runner, kill matrix, re-verification, judge validation, cost accounting, capped paid runner |
| `mutants/<case>/*.toml` | mutants of the reference solutions, with expected failing checks and written predictions |
| `repairs/<case>.toml` | minimal repairs to reference solutions that no longer build today |
| `results/` | raw data (`mutation*/`, `noise/`, `judge/`, `reverify/`, `probes/`) and derived results (`*.json`, `killmatrix*.md`) |
| `scripts/` | upstream setup, result checker, labelling workspace, 0005 rescoring, re-verification summary, per-trial evidence (`collect_evidence.py`) |
| `tests/`, `.github/workflows/ci.yml` | offline tests; CI uses no API keys |

Mutant and repair diffs in `results/` keep only changed lines (no context),
and long ones only a per-file summary, so that little upstream code is
reproduced. Reference labels quote short fragments of agent transcripts.
