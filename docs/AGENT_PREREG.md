# Pre-registration: residual investigator agent

Written and committed BEFORE any agent code exists or runs. Do not edit after the first agent evaluation run; add a dated addendum instead.

## Question
Can an LLM-driven investigator, calling deterministic tools in a loop, recover bank lines the frozen matcher (v2.1) left unmatched or only partly matched, without lowering precision? And does the LLM add anything over a fixed script that calls the same tools in a set order?

## Scope
"Residual lines" = bank lines where the matcher layer is `none`, `L3-partial`, `abstain-partial`, or any result flagged `partial`, or `L1-charge`. The agent never touches lines the matcher resolved cleanly. The matcher code is not changed.

## Agent design (fixed now)
- Loop of at most 5 steps. Each step the LLM returns JSON `{"tool": name, "args": {...}}` or `{"tool": "give_up"}`.
- Deterministic tools only; none can read truth, classes or injected tags:
  - `show_residual()`: the line amount, date, and the current best candidate group with its residual in paise.
  - `list_unmatched_rows(days)`: unmatched recon rows (anonymised ids r1..rN, type, date, net) near the line date.
  - `try_deduction(kind, value)`: kind is `flat_paise` or `percent`; reruns the matching search on `amount + deduction`.
  - `try_merge_previous_day()`: tries the union with the previous settlement day.
  - `try_remove_rows(max_k)`: tries dropping up to max_k rows from the candidate group.
  - `accept(candidate_id)`: finalises a candidate.
- Grounding guard (code, not LLM): a candidate is accepted only if (a) after the tool's stated adjustment the residual is within 2 paise, (b) the solution is unique, (c) any deduction is at most 1% of the credit or at most 5,000 paise. The LLM cannot assign rows by assertion.
- LLM: OpenRouter free model via `explain/llm.py` conventions (cache, key from env, never printed). Rate-limit failures count as `no_answer`, never as success.

## Baselines (all in the same evaluation)
1. Matcher alone (no agent).
2. Scripted policy: the same tools called in a fixed order with a fixed parameter grid (flat charges 0 to 5,000 paise in steps of 10, percents 0.05 to 1.0 in steps of 0.05), same guard, no LLM.
3. LLM agent.

## Development vs test data
Develop and debug only on held-out sets 1 and 2 (already contaminated by matcher changes). Test ONCE on held-out set 3 (the clean set), seed 3001, default and hard profiles, 20,000 payments. No parameter changes after that run.

## Metrics and decision rule
Primary: change in overall entity recall on set 3 (default profile) versus matcher alone, with overall precision not lower by more than 0.5 points.
- Success: agent gains at least 1.0 point of recall AND beats the scripted policy by at least 0.5 points.
- Partial: agent matches the scripted policy (gain, but no LLM advantage). Report as "tools help, the LLM does not".
- Failure: no gain, or precision drops by more than 0.5 points. Report as is.
Also report: per-class recall change on set 3, LLM calls, fraction `no_answer`, steps used, and the total residual lines.

## What would change my mind later
A human-written held-out set, a paid model instead of free models, or evidence the free models rate-limited too often for a fair test (then the result is "inconclusive", not "negative").

## Addendum, 2026-12-02 (after development, before any test run)
The free OpenRouter models returned HTTP 429 "free-models-per-day" on every request, so no real model answer was obtained. The LLM loop is tested only with mocks. The one-shot `--test` on held-out set 3 has NOT been run and `results/agent_test.json` does not exist. A guard makes `--test` exit without writing the file when the daily quota is exhausted. Status under the decision rule: inconclusive. Implementation choices not fixed by the text above (all in `explain/agent.py`): the percent-deduction guard cap is measured against the pre-deduction credit; uniqueness is judged among solutions with the fewest changed rows; the scripted policy accepts only on unanimity across its sweep; per-line row caps on the drop search. Development numbers for the scripted tools (no LLM) on sets 1 and 2 are in `results/agent_dev_*.json` and are contaminated.
