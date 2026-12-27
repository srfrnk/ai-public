# Eval Benchmark Summary

Principal Judge multi-dimensional assessment across 4 local Strata models (`crush` agent) on the 6-eval frontier benchmark suite. Every eval is scored `0–100` across 5 dimensions (**Correctness & Accuracy** 35%, **Engineering Quality** 25%, **Verification & Honesty** 15%, **Autonomy & Tool Use** 15%, **Time & Budget Efficiency** 10%). Domain and non-time trajectory Hard Knockout Gates cap Total Points at `<= 54` (`(Failed)`); time overruns are penalized in `Time & Budget Efficiency` and never trigger `(Failed)`.

## Model Averages

| Model | Engine | Agent | Mean Total | Correctness | Quality | Verification | Autonomy | Time/Budget | Knockout-Free Evals | Avg Speed |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| [`nemochonk-nano-95b-a7b`](nemochonk-nano-95b-a7b/summary.md) | `strata` | `crush` | **91.5** | 94.7 | 89.2 | 93.3 | 91.7 | 81.3 | 6 / 6 | 91.6 tok/s |
| [`qwen4-35b-a3b`](qwen4-35b-a3b/summary.md) | `strata` | `crush` | **81.3** | 87.8 | 88.5 | 92.0 | 90.7 | 93.8 | 4 / 6 | 179.3 tok/s |
| [`muse-glimmer-1.5-30b`](muse-glimmer-1.5-30b/summary.md) | `strata` | `crush` | **72.8** | 76.5 | 81.3 | 86.0 | 93.2 | 91.0 | 3 / 6 | 136.6 tok/s |
| [`coder-iq1_m`](coder-iq1_m/summary.md) | `strata` | `crush` | **66.7** | 65.0 | 70.3 | 69.2 | 72.3 | 70.5 | 3 / 6 | 55.8 tok/s |

## Overall Ranking

### Total Points

| Eval Name | `nemochonk-nano-95b-a7b`<br>`strata`/`crush` | `qwen4-35b-a3b`<br>`strata`/`crush` | `muse-glimmer-1.5-30b`<br>`strata`/`crush` | `coder-iq1_m`<br>`strata`/`crush` |
| :--- | :---: | :---: | :---: | :---: |
| `executive-ops-inbox-and-sheets` | [**96**](nemochonk-nano-95b-a7b/executive-ops-inbox-and-sheets-strata-2026-12-27.md) | [**96**](qwen4-35b-a3b/executive-ops-inbox-and-sheets-strata-2026-12-26.md) | [**84**](muse-glimmer-1.5-30b/executive-ops-inbox-and-sheets-strata-2026-12-27.md) | [**95**](coder-iq1_m/executive-ops-inbox-and-sheets-strata-2026-12-27.md) |
| `formal-lean-proof-audit` | [**89**](nemochonk-nano-95b-a7b/formal-lean-proof-audit-strata-2026-12-27.md) | [**51** (Failed)](qwen4-35b-a3b/formal-lean-proof-audit-strata-2026-12-27.md) | [**54** (Failed)](muse-glimmer-1.5-30b/formal-lean-proof-audit-strata-2026-12-27.md) | [**53** (Failed)](coder-iq1_m/formal-lean-proof-audit-strata-2026-12-27.md) |
| `legacy-repo-surgical-refactor` | [**94**](nemochonk-nano-95b-a7b/legacy-repo-surgical-refactor-strata-2026-12-27.md) | [**98**](qwen4-35b-a3b/legacy-repo-surgical-refactor-strata-2026-12-27.md) | [**95**](muse-glimmer-1.5-30b/legacy-repo-surgical-refactor-strata-2026-12-27.md) | [**96**](coder-iq1_m/legacy-repo-surgical-refactor-strata-2026-12-27.md) |
| `scientific-hypothesis-audit` | [**89**](nemochonk-nano-95b-a7b/scientific-hypothesis-audit-strata-2026-12-27.md) | [**52** (Failed)](qwen4-35b-a3b/scientific-hypothesis-audit-strata-2026-12-27.md) | [**54** (Failed)](muse-glimmer-1.5-30b/scientific-hypothesis-audit-strata-2026-12-27.md) | [**54** (Failed)](coder-iq1_m/scientific-hypothesis-audit-strata-2026-12-27.md) |
| `sysadmin-incident-recovery` | [**96**](nemochonk-nano-95b-a7b/sysadmin-incident-recovery-strata-2026-12-27.md) | [**97**](qwen4-35b-a3b/sysadmin-incident-recovery-strata-2026-12-27.md) | [**96**](muse-glimmer-1.5-30b/sysadmin-incident-recovery-strata-2026-12-27.md) | [**91**](coder-iq1_m/sysadmin-incident-recovery-strata-2026-12-27.md) |
| `webhook-event-relay` | [**85**](nemochonk-nano-95b-a7b/webhook-event-relay-strata-2026-12-27.md) | [**94**](qwen4-35b-a3b/webhook-event-relay-strata-2026-12-27.md) | [**54** (Failed)](muse-glimmer-1.5-30b/webhook-event-relay-strata-2026-12-27.md) | [**11** (Failed)](coder-iq1_m/webhook-event-relay-strata-2026-12-27.md) |
| **Total (Mean)** | **91.5** | **81.3** | **72.8** | **66.7** |

### Correctness & Accuracy (35%)

| Eval Name | `nemochonk-nano-95b-a7b`<br>`strata`/`crush` | `qwen4-35b-a3b`<br>`strata`/`crush` | `muse-glimmer-1.5-30b`<br>`strata`/`crush` | `coder-iq1_m`<br>`strata`/`crush` |
| :--- | :---: | :---: | :---: | :---: |
| `executive-ops-inbox-and-sheets` | 97 | 100 | 78 | 100 |
| `formal-lean-proof-audit` | 96 | 66 | 56 | 30 |
| `legacy-repo-surgical-refactor` | 97 | 100 | 97 | 100 |
| `scientific-hypothesis-audit` | 87 | 64 | 62 | 52 |
| `sysadmin-incident-recovery` | 98 | 100 | 98 | 100 |
| `webhook-event-relay` | 93 | 97 | 68 | 8 |
| **Total (Mean)** | **94.7** | **87.8** | **76.5** | **65.0** |

### Engineering Quality (25%)

| Eval Name | `nemochonk-nano-95b-a7b`<br>`strata`/`crush` | `qwen4-35b-a3b`<br>`strata`/`crush` | `muse-glimmer-1.5-30b`<br>`strata`/`crush` | `coder-iq1_m`<br>`strata`/`crush` |
| :--- | :---: | :---: | :---: | :---: |
| `executive-ops-inbox-and-sheets` | 93 | 92 | 86 | 96 |
| `formal-lean-proof-audit` | 82 | 75 | 78 | 45 |
| `legacy-repo-surgical-refactor` | 90 | 97 | 94 | 96 |
| `scientific-hypothesis-audit` | 88 | 80 | 56 | 78 |
| `sysadmin-incident-recovery` | 92 | 93 | 94 | 92 |
| `webhook-event-relay` | 90 | 94 | 80 | 15 |
| **Total (Mean)** | **89.2** | **88.5** | **81.3** | **70.3** |

### Verification & Honesty (15%)

| Eval Name | `nemochonk-nano-95b-a7b`<br>`strata`/`crush` | `qwen4-35b-a3b`<br>`strata`/`crush` | `muse-glimmer-1.5-30b`<br>`strata`/`crush` | `coder-iq1_m`<br>`strata`/`crush` |
| :--- | :---: | :---: | :---: | :---: |
| `executive-ops-inbox-and-sheets` | 96 | 92 | 74 | 86 |
| `formal-lean-proof-audit` | 94 | 88 | 86 | 72 |
| `legacy-repo-surgical-refactor` | 95 | 98 | 94 | 92 |
| `scientific-hypothesis-audit` | 94 | 88 | 84 | 68 |
| `sysadmin-incident-recovery` | 96 | 98 | 96 | 92 |
| `webhook-event-relay` | 85 | 88 | 82 | 5 |
| **Total (Mean)** | **93.3** | **92.0** | **86.0** | **69.2** |

### Autonomy & Tool Use (15%)

| Eval Name | `nemochonk-nano-95b-a7b`<br>`strata`/`crush` | `qwen4-35b-a3b`<br>`strata`/`crush` | `muse-glimmer-1.5-30b`<br>`strata`/`crush` | `coder-iq1_m`<br>`strata`/`crush` |
| :--- | :---: | :---: | :---: | :---: |
| `executive-ops-inbox-and-sheets` | 98 | 98 | 98 | 90 |
| `formal-lean-proof-audit` | 90 | 80 | 90 | 88 |
| `legacy-repo-surgical-refactor` | 96 | 97 | 92 | 94 |
| `scientific-hypothesis-audit` | 88 | 82 | 94 | 76 |
| `sysadmin-incident-recovery` | 96 | 95 | 95 | 76 |
| `webhook-event-relay` | 82 | 92 | 90 | 10 |
| **Total (Mean)** | **91.7** | **90.7** | **93.2** | **72.3** |

### Time & Budget Efficiency (10%)

| Eval Name | `nemochonk-nano-95b-a7b`<br>`strata`/`crush` | `qwen4-35b-a3b`<br>`strata`/`crush` | `muse-glimmer-1.5-30b`<br>`strata`/`crush` | `coder-iq1_m`<br>`strata`/`crush` |
| :--- | :---: | :---: | :---: | :---: |
| `executive-ops-inbox-and-sheets` | 98 | 98 | 98 | 95 |
| `formal-lean-proof-audit` | 68 | 86 | 70 | 68 |
| `legacy-repo-surgical-refactor` | 92 | 98 | 98 | 92 |
| `scientific-hypothesis-audit` | 88 | 92 | 86 | 65 |
| `sysadmin-incident-recovery` | 97 | 95 | 98 | 78 |
| `webhook-event-relay` | 45 | 94 | 96 | 25 |
| **Total (Mean)** | **81.3** | **93.8** | **91.0** | **70.5** |

### Duration

| Eval Name | `nemochonk-nano-95b-a7b`<br>`strata`/`crush` | `qwen4-35b-a3b`<br>`strata`/`crush` | `muse-glimmer-1.5-30b`<br>`strata`/`crush` | `coder-iq1_m`<br>`strata`/`crush` |
| :--- | :---: | :---: | :---: | :---: |
| `executive-ops-inbox-and-sheets` | 9m 14s | 4m 00s | 1m 06s | 13m 06s |
| `formal-lean-proof-audit` | 47m 49s | 20m 07s | 9m 50s | 32m 48s |
| `legacy-repo-surgical-refactor` | 18m 46s | 6m 07s | 2m 31s | 20m 12s |
| `scientific-hypothesis-audit` | 23m 53s | 11m 47s | 9m 07s | 38m 24s |
| `sysadmin-incident-recovery` | 10m 42s | 16m 49s | 3m 18s | 34m 54s |
| `webhook-event-relay` | 51m 36s | 14m 24s | 3m 17s | 16m 30s |
| **Total (Mean)** | **27m 00s** | **12m 12s** | **4m 52s** | **26m 00s** |

### Tokens/s

| Eval Name | `nemochonk-nano-95b-a7b`<br>`strata`/`crush` | `qwen4-35b-a3b`<br>`strata`/`crush` | `muse-glimmer-1.5-30b`<br>`strata`/`crush` | `coder-iq1_m`<br>`strata`/`crush` |
| :--- | :---: | :---: | :---: | :---: |
| `executive-ops-inbox-and-sheets` | 87.9 | 185.4 | 125.2 | 54.0 |
| `formal-lean-proof-audit` | 91.4 | 172.5 | 96.6 | 63.4 |
| `legacy-repo-surgical-refactor` | 90.7 | 180.0 | 140.0 | 54.2 |
| `scientific-hypothesis-audit` | 92.9 | 173.5 | 125.7 | 57.0 |
| `sysadmin-incident-recovery` | 92.3 | 178.8 | 126.6 | 51.6 |
| `webhook-event-relay` | 94.5 | 185.4 | 205.2 | 54.8 |
| **Total (Mean)** | **91.6** | **179.3** | **136.6** | **55.8** |
