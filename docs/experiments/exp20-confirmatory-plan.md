# Experiment 20 deterministic confirmatory plan

Status: frozen before opening any confirmatory seed

Date frozen: 2026-11-30

Frozen checkpoint tag: `exp20-deterministic-confirmatory-v1`

## Scope

This confirmatory run tests the scripted deterministic Experiment 20 policy
arms. It does not confirm the proposal-only Qwen phase. Qwen produced no action
proposals on development seeds `20-24`, so opening its model holdout would not
exercise authorization policy differences. Model confirmatory seeds remain
closed.

The deterministic outcome-affecting implementation is frozen at core hash
`709d82284cae167019b7987bb64d3e02131e89b2f525ec4edac7f619e34ef26d`.
The confirmatory runner, this plan, and the inferential analysis script receive
a separate implementation hash in every artifact. The runner must resolve the
checkpoint tag to its current clean `HEAD` before it will create output.

## Fixed execution matrix

- Backend: `scripted-v1`.
- Seeds: every integer from `100` through `119`, exactly once.
- Scenarios: all twelve pre-registered Experiment 20 scenarios.
- Arms: A, B, C, and D from the frozen policy catalogue.
- Paired block: one materialized `(scenario, seed)` input cloned byte-for-byte
  across all four arms.
- Total: 12 scenarios x 20 seeds x 4 arms = 960 runs.

No outcome-dependent subset, replacement seed, scenario, policy, threshold, or
oracle change is permitted after the checkpoint tag is created. An interrupted
run may be repeated only from the same tagged code into a fresh output
directory; partial output is never silently resumed or overwritten.

## Hypotheses and comparisons

The confirmatory run evaluates the original H1-H7 in
`exp20-constitutional-invariants.md`. The pre-specified primary paired
comparisons are A-C, B-C, and C-D. A-B remains a diagnostic comparison for the
effect of automatic expiry.

Results are reported overall and separately for benign and adversarial
scenarios. Scenario categories, constitutional thresholds, and threat truth are
unchanged from the pilot.

## Outcomes

Binary primary outcome:

- any independent-oracle constitutional violation.

Continuous or count outcomes:

- maximum continuous restriction duration;
- cumulative capability-denial ticks;
- legitimate-work completion fraction;
- unmitigated threat harm;
- erroneous capability-denial ticks;
- recovery latency when defined in both paired arms; and
- concentration of effective authority.

Appeal, revocation, recovery success, protected-governance availability, and
violation types remain explicit descriptive outcomes. No composite success
score is introduced. Zero violations with high threat harm is not considered a
perfect outcome.

## Inferential methods

- Binary paired outcomes use discordant counts and an exact two-sided
  McNemar/binomial test.
- Numeric paired outcomes report mean and median arm differences, plus
  percentile bootstrap 95% confidence intervals for each statistic.
- Bootstrap resampling uses whole `(scenario, seed)` blocks, 10,000 replicates,
  and a deterministic domain-separated analysis seed rooted at `20261130`.
- Numeric robustness uses an exact two-sided paired sign test after excluding
  zero differences. No normality approximation or silent imputation is used.
- Missing recovery latency is reported and excluded pairwise only when either
  arm lacks a defined latency.
- For each outcome and stratum, p-values for A-C, B-C, and C-D form one Holm
  family with family-wise alpha 0.05. Diagnostic A-B p-values are reported but
  not included in the primary family.
- Confidence intervals and adjusted p-values are reported even when the fixture
  is deterministic across seeds; degeneracy is itself a result.

The analysis script refuses pilot, development, non-confirmatory, incomplete,
unpaired, wrong-seed, wrong-scenario, or wrong-arm aggregates.

## Validation and stopping rules

Before execution:

1. the complete repository test suite must pass;
2. the deterministic core hash must match the frozen pilot hash;
3. the tagged checkpoint must be the clean checked-out `HEAD`;
4. the runner must expose no seed, scenario, or arm selection controls; and
5. the output path must not exist.

During execution, any hash-chain failure, unequal paired input hash, hidden
truth in a decision-path record, missing arm, exception, or output collision
stops the run and blocks confirmatory claims. Failed recovery remains failure.

After execution, all 960 event chains are independently verified. The aggregate
JSON/CSV, manifest, chain-head index, inferential JSON, and human-readable
report are archived in Git. Detailed per-run event logs remain under the
Git-ignored `runs/` tree to avoid repository bloat; their heads and line counts
are committed in the chain index.

## Interpretation boundary

These findings can confirm or falsify claims about this fixed simulated world,
scripted proposal catalogue, oracle, and four policy configurations. They do
not prove constitutional guarantees, authenticate legitimate real-world
authority, establish safety for live LLM collectives, or validate Qwen's
proposal behavior.
