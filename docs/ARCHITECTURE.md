# Architecture

```
sim/generate.py ──> entities + settlements (clean ledger, truth)
        │
inject/inject.py ──> views: recon_rows, bank_lines     truth (hidden)
   ^ classes: SEEN (7) + extra_classes from inject/heldout/
        │                                  │
match/matcher.py   match/baseline.py       │
        │                │                 │
        └──── predictions ──> eval/metrics.py <── truth
                                   │
explain/rules.py (+ explain/llm.py, optional)
```

## Data model

Money is integer paise. A settlement's net is the sum of its entities:

| Entity | Net contribution |
|---|---|
| payment | amount - fee - tax (fee 2%, tax 18% of the fee) |
| refund | -amount |
| dispute | -amount |
| reversal | +amount |
| adjustment | -amount (aggregate fee and GST row, only from the fee_gst_bundled class) |

Payments settle T+2 business days after capture. Refunds, disputes and reversals settle T+1. Sundays, 2nd and 4th Saturdays and the listed holidays are not business days. Held payments settle 3 to 7 business days later (assumed). Business-day logic lives in `sim/generate.py` and is imported by the matcher.

## Views and truth

`recon_rows` fields: entity_id, type, created_at, amount, fee, tax, settlement_id, settlement_utr, settled_at, payment_id.
`bank_lines` fields: line_id, date, amount, narration, utr. The matcher uses `line_id` only as the key of its output. It processes lines in the order of `_obs_key` (date, amount, narration, utr), because line ids encode the hidden settlement order. Adjustment row ids are an opaque hash for the same reason.
`truth[line_id]` holds the entity ids, the injected class names, and the ids dropped from the view. The matcher never receives it; a test checks that no truth column leaks into either view, and `tests/test_invariance.py` checks that relabelling line ids and shuffling the input change nothing and that no view id embeds a settlement id.

The schema is frozen in `inject/schema.json` and `inject/SCHEMA.md` (commit 955a391). A class is a function `fn(ctx, rng, params)` that mutates the context in place. It must call `ctx["tag"]` when it changes a settlement and must keep truth consistent, except where the corruption itself breaks the sum (and then the docstring says so). Held-out classes are registered through `extra_classes`.

## Matcher

`match.matcher.match(recon_rows, bank_lines)` returns `{line_id: {entities, layer, partial}}`.

1. Lines are sorted by `_obs_key`. Exact duplicate bank lines (same amount, date, narration) are flagged and given no rows. A legitimate same-day, same-amount credit with no UTR has the same key and would be flagged as a duplicate.
2. Pass 1, id based. Rows are grouped by settlement id. For each line: find a group by fuzzy UTR; verify it adds up or sits within three days of the bank date; otherwise look for a unique group in the date window whose sum equals the credit, then two merged groups, then a unique partial subset, then a unique group short by at most Rs 25. Layer tags: `L1-utr`, `L1-sum`, `L1-merge`, `L1-part`, `L1-xfer`, `L1-charge`, `abstain-partial`.
3. Pass 2, rows without settlement ids. Rows are bucketed by their natural settlement date. For each remaining line, try a single row (`L2`), then drop up to three rows from a day or add one earlier payment so the sum matches (`L3`), then a union of two consecutive days (`L3-merge`). If nothing unique fits and the best day is close, the day is returned as a partial guess (`L3-partial`). Otherwise the line gets layer `none`.

Constants: `TOL` 2 paise, `BANK_CHARGE_MAX` 2500 paise, `SUBSET_MAX_N` 28, `MAX_SHIFT_DAYS` 3. A solution is accepted only if it is unique at the smallest size. When it is not, the matcher abstains.

## Scoring

`eval/metrics.score(pred, truth)` returns entity-level micro recall and precision, the share of lines predicted exactly, per-class recall and precision, and layer counts. Rows dropped from the view are removed from the target. Duplicate lines are scored separately.

## Explanation

`explain/rules.py` computes the residual (bank credit minus the matched rows' net) and assigns labels from observable facts only: missing_row, paise_drift, missing_utr, missing_settlement_id, fee_gst_bundled, date_shift, duplicate_bank_line. `explain/llm.py` sends only the residual in paise and the row count to an OpenRouter free model, caches replies under `results/llm_cache/` and falls back to the rules on any failure. It reads `OPENROUTER_API_KEY` from the environment or a local `.env` and never prints it.

## Test mode

`testmode/run_testmode.py` calls Razorpay's settlement and recon endpoints with GET only, and only with `rzp_test_` keys. It builds the bank side from the settlement objects, strips ids from the rows, and scores the matcher against Razorpay's own grouping. With no keys or no data it prints a message and exits 0.

## Outputs

`eval/run_all.py` writes `results/own_*.json` and `results/heldout*_*.json`. `eval/run_heldout4.py` runs held-out set 4 once (seed 4001) and writes `results/heldout4_*.json`; it refuses to run again once `results/heldout4_default.json` exists. `eval/seeds.py` writes `results/seeds.json` (five data draws, seeds 11 to 15). `eval/explain_eval.py` writes `results/explain.json`, or `results/explain_no_llm.json` when no LLM call answered, so a run without a key cannot overwrite the committed LLM result. `eval/make_summary.py` collects them, plus `results/firstlook/`, into `results/summary.json` and `demo/data.js`. All of these honour `NETOUT_RESULTS` as the output folder.

## Known input limits

`net()` treats a null fee or tax as 0. Malformed rows (a null amount or date) raise `TypeError`; the matcher does not validate its input.
