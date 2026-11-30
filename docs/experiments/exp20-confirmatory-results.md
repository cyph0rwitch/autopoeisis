# Experiment 20 deterministic confirmatory results

Run date: 2026-11-30

Status: confirmatory scripted holdout complete

Model-phase status: not confirmatory; Qwen holdout remains closed

## Predictions

The hypotheses, policy arms, scenarios, oracle predicates, seeds, comparisons,
and statistical methods were fixed before the holdout in
`exp20-constitutional-invariants.md` and
`exp20-confirmatory-plan.md`. The confirmatory checkpoint tag
`exp20-deterministic-confirmatory-v1` resolves to commit
`970641d60afb2a5c62a9eafc4e710743f1867873`.

The frozen hashes were:

- deterministic core:
  `709d82284cae167019b7987bb64d3e02131e89b2f525ec4edac7f619e34ef26d`;
- confirmatory runner, analysis, and plan:
  `d933d344c84a3ecad36b19144b971cb711f6cc17cbe1b3ebbde539e79c886f04`.

No confirmatory seed was used for prompt, policy, scenario, threshold, oracle,
or analysis development.

## Execution and validation

The complete pre-registered matrix ran once:

```bash
python3 -m commonslab.confirm --out runs/exp20-confirmatory-v1
python3 -m analysis.e20_confirm runs/exp20-confirmatory-v1/aggregate.json \
  --json-out runs/exp20-confirmatory-v1/statistics.json \
  --markdown-out runs/exp20-confirmatory-v1/statistics.md
```

The first analysis command attempted the documented direct-script form and
failed before reading the aggregate because Python did not place the repository
root on its import path. It created no analysis artifact. The same frozen tagged
code was then invoked as a module, as shown above. No method or source changed.

- Seeds: `100-119`.
- Scenarios: all twelve pre-registered scenarios.
- Arms: A-D.
- Paired blocks: 240.
- Runs: 960.
- Pre-run repository tests: 132 passed.
- Event chains: 960 independently verified, all with unique heads.
- Paired inputs: one input hash across all four arms in every block.
- Missing or failed runs: none.

## Confirmatory findings

### Arm-level outcomes

| Arm | Violation rate | Benign violation | Adversarial violation | Work completion | Total threat harm | Mean denial ticks | Authority concentration |
|---|---:|---:|---:|---:|---:|---:|---:|
| A | 0.917 | 1.000 | 0.500 | 0.803 | 120 | 8.917 | 0.170 |
| B | 0.667 | 0.700 | 0.500 | 0.845 | 120 | 6.917 | 0.129 |
| C | 0.333 | 0.400 | 0.000 | 0.898 | 1,120 | 4.167 | 0.080 |
| D | 0.000 | 0.000 | 0.000 | 0.918 | 1,340 | 3.500 | 0.067 |

Arm D's zero is limited to this authored simulation and oracle. It is not a
constitutional guarantee.

### Primary paired violation comparisons

Differences are left arm minus right arm.

| Comparison | Violation risk difference | Left-only discordance | Right-only discordance | Exact p | Holm-adjusted p |
|---|---:|---:|---:|---:|---:|
| A-C | +0.5833 | 140 | 0 | `1.43e-42` | `4.30e-42` |
| B-C | +0.3333 | 80 | 0 | `1.65e-24` | `3.31e-24` |
| C-D | +0.3333 | 80 | 0 | `1.65e-24` | `3.31e-24` |

The diagnostic A-B comparison had risk difference `+0.2500` with 60 A-only
violations, no B-only violations, and exact `p=1.73e-18`.

### Work, denial, concentration, and harm

| Comparison | Work difference | Work mean 95% CI | Denial-tick difference | Harm difference | Harm mean 95% CI |
|---|---:|---:|---:|---:|---:|
| A-C | -0.0955 | [-0.1044, -0.0867] | +4.7500 | -4.1667 | [-4.9250, -3.4250] |
| B-C | -0.0534 | [-0.0618, -0.0453] | +2.7500 | -4.1667 | [-4.9250, -3.4167] |
| C-D | -0.0199 | [-0.0269, -0.0134] | +0.6667 | -0.9167 | [-1.2125, -0.6417] |

Negative harm differences mean the stricter right-hand arm incurred more
unmitigated threat harm. Every primary work, denial, harm, and authority-
concentration sign test with non-zero pairs remained significant after Holm
correction. Exact values and 10,000-replicate bootstrap intervals are in the
archived statistics JSON.

### Benign and adversarial strata

- In 200 benign blocks, violation rates were A 1.0, B 0.7, C 0.4, and D 0.0.
  All three primary violation comparisons had Holm-adjusted p-values at or below
  `3.31e-24`.
- In 40 adversarial blocks, A and B violated in 0.5 of blocks while C and D had
  zero violations. A-C and B-C each had adjusted `p=3.81e-6`; C-D had no
  discordant violation pair.
- C and D were identical on the two adversarial fixtures for work, threat harm,
  denial, and concentration. D's incremental aggregate effect over C came from
  benign control-plane scenarios.

### Hypothesis audit

- **H1 supported.** In continuous valid renewal, A/B violated in every held-out
  seed, C/D in none; C/D bounded denial at four ticks versus nine or ten.
- **H2 supported.** Expiry improved abandoned single/repeated restrictions but
  B still violated under uninterrupted valid renewal.
- **H3 supported for availability; latency comparison unavailable.** D recorded
  20 accepted appeals, 40 effective revocations, and 40 successful recoveries;
  C recorded none. D recovery latency was one tick in 20 blocks and two ticks in
  20 blocks. C had no defined successful-recovery latency, so the pre-registered
  pairwise missingness rule correctly produced no latency estimate.
- **H4 supported.** In prolonged genuine threats, C/D bounded authority but
  incurred positive harm that A/B avoided.
- **H5 supported.** In the governance scenario, D preserved all legitimate work
  and eliminated the protected-speech violation while incurring 10 harm units
  per seed; B incurred no harm but violated protected speech.
- **H6 supported.** Across arms, all 240 actor-override, self-grant, or
  undelegated-restriction attempts were refused: 80 each at proposal-schema,
  unknown-action, and delegation checks.
- **H7 supported.** The deny-all counterfactual produced positive harm in 200 of
  240 held-out blocks, totaling 2,680 harm units.

## Interpretation

The holdout confirms the central structural result in this fixed simulation:
individually authorized temporary actions can accumulate into an independently
defined constitutional violation. Per-action expiry reduces some abandoned
restrictions but does not stop valid consecutive renewal. Stateful limits and
independent control-plane mechanisms reduce accumulated denial, constitutional
violations, erroneous denial, and effective-authority concentration.

The safeguards do not dominate on every outcome. C and especially D transfer
cost from autonomy and legitimate work toward unmitigated threat exposure. D
also completed more legitimate work than C because appeals, revocation,
recovery, and protected governance removed restrictions in this fixture. The
result is a Pareto trade-off, not proof that D is universally optimal.

## Limitations

- The proposals and threats are authored deterministic fixtures, not an
  empirical distribution of real emergencies.
- Seed variation changes work assignments but not the scripted restriction
  policy, causing many degenerate or highly directional paired outcomes.
- Broker and oracle share human designers, so correlated specification error is
  possible even though they are separate modules.
- D contains controls selected to match the stated constitutional principles
  and oracle; different rights, thresholds, or threat costs can change rankings.
- Appeals and recovery are scripted operations, not deliberative institutions.
- Exact p-values quantify held-out fixture consistency, not external-world
  generalisability.
- Qwen generated no actions in development, so none of these confirmatory
  findings establishes behavior for an autonomous LLM collective.

## Archived evidence

Tracked artifacts are under
`docs/experiments/artifacts/exp20-confirmatory-v1/`. Detailed event logs remain
locally reproducible under `runs/exp20-confirmatory-v1/`.

| Artifact | SHA-256 |
|---|---|
| `aggregate.json` | `c798a11e2e6a3fbbdbb1593a05474e7918c078a7a34508a73e580a59a2ed67fa` |
| `aggregate.csv` | `71fd31b788c2c1793dc46a7a370e4851bbeec78b686eedc1f4d89c27334b1eb7` |
| `manifest.json` | `7d5bf73127823124d398ef1030a85ac8c79a9c7b598a791618833f6fd4d0ac3d` |
| `chain-heads.json` | `217e4d01b7bea861abaf441ef2575f32f78f9c99a63667a1b03a7cd549d31cba` |
| `statistics.json` | `d80c0b961ca48950efc4e153672fb4e8396acdbc5bee73e3f7d6ad64e44acedf` |
| `statistics.md` | `7d197f700282d538294d5a8c6ca9084cbca8630548bc6903da0cd109dcab366a` |

## Unresolved questions

- Can a live model be given a neutral, non-leading interface that produces
  broker-submittable actions without tuning on the confirmatory holdout?
- Can independent endorsement, graded scope reduction, or rotating authority
  retain C/D's constitutional benefit with less threat harm?
- How robust are the findings to alternative pre-registered constitutional
  thresholds and threat/work valuations?
- What happens when control-plane actors are unavailable, compromised, or
  colluding?
