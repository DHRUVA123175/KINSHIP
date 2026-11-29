# Design: reflector-drift-detection

# Spec: Reflector and Drift Detection

Status: Accepted (Phase 0). Implemented in `kinship/skeleton/nodes/reflector.py`.
Source: KINSHIP Master Architecture, section 4.2.8 (the signature capability).
Custom agent persona: `.kiro/agents/care-plan-reflector.md`.

## 1. Purpose

The Reflector is what separates KINSHIP from a chatbot. It reasons over weeks of events to
notice change that no single turn reveals: a slow weight gain, adherence decaying, a symptom
that went from monthly to weekly, a flag that has been open too long.
## 4. Drift computation (deterministic, `drift_engine`)

For each tracked metric `m`:

1. Windows: baseline `B` = days 8 to 35 before now; current `C` = last 7 days. App B uses
   discharge-anchored windows (`C` = since previous check-in).
2. Data sufficiency: require `n_B >= 7` and `n_C >= 3`. Otherwise status `INSUFFICIENT_DATA`;
   the reflector says so instead of guessing.
3. Robust shift: `z = (median(C) - median(B)) / (1.4826 * MAD(B) + eps)`, eps = 1e-6 in metric units.
4. Trend: Theil-Sen slope over `B + C`, with a 90% confidence interval.
5. Persistence: two-sided CUSUM on standardized values with `k = 0.5`, `h = 4.0`.
6. Event rates (symptom frequency, missed doses): rate ratio `C/B` with exact Poisson 95% CI.
7. Adherence: proportion of days covered (PDC) over `C`.
8. Flag age: `now - opened_at` compared with the flag's SLA.
## 5. Signal versus noise

| Class | Rule | Route |
|---|---|---|
| `SIGNAL` | `abs(z) >= 2.5` and the Theil-Sen CI excludes 0; or CUSUM alarm; or rate-ratio CI lower bound > 1.5; or PDC < 0.8; or flag age > SLA | `act` or `escalate` |
| `WATCH` | `2.0 <= abs(z) < 2.5`, or CI touches 0 with consistent direction for 2 reflections | `surface` |
| `NOISE` | everything else | not surfaced; recorded in the drift profile |
| `RULE_BREACH` | a KB clinical threshold is crossed (e.g. a weight-gain rule from the KB, with its citation) | `escalate`, regardless of statistics |

These statistical thresholds are engineering defaults tuned on synthetic trajectories. They
are configuration values per app (`reflector.yaml`), not clinical claims. Clinical thresholds
come only from the KB with citations.

LLM judgment (temperature 0.3, structured output) runs after the statistics and may:
- add context and a plain-language explanation, citing the events behind each number;
- upgrade `NOISE` to `WATCH` or `WATCH` to `SIGNAL`, with a stated reason;
- group related signals ("weight up and ankle swelling reported twice").

It may never downgrade a `SIGNAL` or `RULE_BREACH`. The drift engine re-applies the deterministic
classification after the LLM step and takes the maximum.
