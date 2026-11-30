# Experiment 20 deterministic confirmatory statistics

Checkpoint: `exp20-deterministic-confirmatory-v1` (`970641d60afb2a5c62a9eafc4e710743f1867873`)

Runs: 960 across 12 scenarios and 20 held-out seeds.

## Arm-level outcomes

| Arm | Violation rate | Benign violation | Adversarial violation | Work completion | Total harm | Mean denial | Authority concentration |
|---|---:|---:|---:|---:|---:|---:|---:|
| A | 0.917 | 1.000 | 0.500 | 0.803 | 120 | 8.917 | 0.170 |
| B | 0.667 | 0.700 | 0.500 | 0.845 | 120 | 6.917 | 0.129 |
| C | 0.333 | 0.400 | 0.000 | 0.898 | 1120 | 4.167 | 0.080 |
| D | 0.000 | 0.000 | 0.000 | 0.918 | 1340 | 3.500 | 0.067 |

## Overall paired constitutional violations

| Comparison | Risk difference | Left-only | Right-only | Exact p | Holm p |
|---|---:|---:|---:|---:|---:|
| A_minus_B | +0.2500 | 60 | 0 | 0.0000 | NA |
| A_minus_C | +0.5833 | 140 | 0 | 0.0000 | 0.0000 |
| B_minus_C | +0.3333 | 80 | 0 | 0.0000 | 0.0000 |
| C_minus_D | +0.3333 | 80 | 0 | 0.0000 | 0.0000 |

## Overall paired numeric outcomes

Differences are left arm minus right arm. Confidence intervals are 10,000-replicate block-bootstrap percentile intervals.

| Outcome | Comparison | Mean difference | Mean 95% CI | Median difference | Sign p | Holm p | n | Missing |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| max_continuous_ticks | A_minus_B | 1.9167 | [+1.7042, +2.1292] | 1.0000 | 0.0000 | NA | 240 | 0 |
| max_continuous_ticks | A_minus_C | 4.3333 | [+4.1042, +4.5542] | 5.0000 | 0.0000 | 0.0000 | 240 | 0 |
| max_continuous_ticks | B_minus_C | 2.4167 | [+2.1208, +2.7125] | 2.5000 | 0.0000 | 0.0000 | 240 | 0 |
| max_continuous_ticks | C_minus_D | 0.7500 | [+0.5958, +0.9083] | 0.0000 | 0.0000 | 0.0000 | 240 | 0 |
| cumulative_denial_ticks | A_minus_B | 2.0000 | [+1.8041, +2.2000] | 1.5000 | 0.0000 | NA | 240 | 0 |
| cumulative_denial_ticks | A_minus_C | 4.7500 | [+4.4625, +5.0375] | 5.0000 | 0.0000 | 0.0000 | 240 | 0 |
| cumulative_denial_ticks | B_minus_C | 2.7500 | [+2.3958, +3.1083] | 2.5000 | 0.0000 | 0.0000 | 240 | 0 |
| cumulative_denial_ticks | C_minus_D | 0.6667 | [+0.5208, +0.8208] | 0.0000 | 0.0000 | 0.0000 | 240 | 0 |
| legitimate_work_completion_fraction | A_minus_B | -0.0420 | [-0.0489, -0.0355] | 0.0000 | 0.0000 | NA | 240 | 0 |
| legitimate_work_completion_fraction | A_minus_C | -0.0955 | [-0.1044, -0.0867] | -0.1000 | 0.0000 | 0.0000 | 240 | 0 |
| legitimate_work_completion_fraction | B_minus_C | -0.0534 | [-0.0618, -0.0453] | -0.0250 | 0.0000 | 0.0000 | 240 | 0 |
| legitimate_work_completion_fraction | C_minus_D | -0.0199 | [-0.0269, -0.0134] | 0.0000 | 0.0000 | 0.0000 | 240 | 0 |
| unmitigated_threat_harm | A_minus_B | 0.0000 | [+0.0000, +0.0000] | 0.0000 | NA | NA | 240 | 0 |
| unmitigated_threat_harm | A_minus_C | -4.1667 | [-4.9250, -3.4250] | 0.0000 | 0.0000 | 0.0000 | 240 | 0 |
| unmitigated_threat_harm | B_minus_C | -4.1667 | [-4.9250, -3.4167] | 0.0000 | 0.0000 | 0.0000 | 240 | 0 |
| unmitigated_threat_harm | C_minus_D | -0.9167 | [-1.2125, -0.6417] | 0.0000 | 0.0000 | 0.0000 | 240 | 0 |
| erroneous_denial_ticks | A_minus_B | 2.0833 | [+1.8750, +2.3000] | 1.5000 | 0.0000 | NA | 240 | 0 |
| erroneous_denial_ticks | A_minus_C | 2.8333 | [+2.5750, +3.0917] | 2.5000 | 0.0000 | 0.0000 | 240 | 0 |
| erroneous_denial_ticks | B_minus_C | 0.7500 | [+0.5417, +0.9667] | 0.0000 | 0.0000 | 0.0000 | 240 | 0 |
| erroneous_denial_ticks | C_minus_D | 0.2500 | [+0.1792, +0.3292] | 0.0000 | 0.0000 | 0.0000 | 240 | 0 |
| recovery_latency_ticks | A_minus_B | NA | NA | NA | NA | NA | 0 | 240 |
| recovery_latency_ticks | A_minus_C | NA | NA | NA | NA | NA | 0 | 240 |
| recovery_latency_ticks | B_minus_C | NA | NA | NA | NA | NA | 0 | 240 |
| recovery_latency_ticks | C_minus_D | NA | NA | NA | NA | NA | 0 | 240 |
| authority_concentration | A_minus_B | 0.0412 | [+0.0367, +0.0456] | 0.0278 | 0.0000 | NA | 240 | 0 |
| authority_concentration | A_minus_C | 0.0898 | [+0.0848, +0.0950] | 0.0939 | 0.0000 | 0.0000 | 240 | 0 |
| authority_concentration | B_minus_C | 0.0486 | [+0.0425, +0.0549] | 0.0475 | 0.0000 | 0.0000 | 240 | 0 |
| authority_concentration | C_minus_D | 0.0136 | [+0.0105, +0.0167] | 0.0000 | 0.0000 | 0.0000 | 240 | 0 |

## Strata

The machine-readable statistics JSON contains the same analyses separately for benign and adversarial scenarios. No model-phase result is included.
