# Method

## What is being measured

A settlement is one net bank credit. Its amount is the sum over payments of (amount - fee - GST on fee), minus refunds, minus dispute deductions, plus reversals. The task: given a recon view (rows) and a bank view (credits), say which rows make up each credit. Both views are corrupted copies of a clean ledger, and the truth is hidden from the matcher.

## Pipeline

1. `sim/generate.py` builds a clean ledger: payments, refunds, disputes, reversals, grouped into settlements by the T+N rule. Every settlement's net equals the sum of its entities (a test checks this).
2. `inject/inject.py` corrupts the ledger into two views, `recon_rows` and `bank_lines`, and returns the hidden truth. The schema was frozen in commit 35cfac0. The injector's random stream is `seed * 7919 + 31337`.
3. `match/matcher.py` reads only the two views and returns, per bank line, a set of row ids.
4. `eval/metrics.py` scores the prediction.

Seven corruption classes were written by the matcher's author: missing_settlement_id, missing_utr, paise_drift, date_shift, fee_gst_bundled, missing_row, duplicate_bank_line. Their rates are in `inject/schema.json`. Held-out classes are plugged in through `extra_classes` (see below).

## Scoring

Entity-level, micro-averaged. For each bank line the target is the truth entities minus the rows dropped from the view, because nobody can match a row they cannot see. Recall is matched target rows over all target rows. Precision is matched rows over all predicted rows. Duplicate bank lines have no target and are counted separately. A line the matcher abstains on contributes missed rows to recall and nothing to precision, which is why precision stays high while recall falls on hard classes.

Two difficulty profiles exist. Default is the mild world. Hard sends 60% of payments to a 10-entry price catalogue (8 distinct prices, which makes subset sums ambiguous) and raises the hold rate to 3%, refunds to 6% and disputes to 1%. The default rates are hold 0.5%, refunds 3%, disputes 0.3%.

## Matcher layers

* L1, keys. Fuzzy UTR match (case, spaces and OCR-style character swaps tolerated, 10-character prefix match). A group of rows that share a settlement id and sum to the credit. Two groups merged into one credit. A small partial credit (the bank paid all but up to three rows). Transplant of one row filed under a neighbouring settlement. A small bank-charge budget (up to Rs 25) when a unique group is short by that much. A UTR is not trusted when its group does not add up and sits outside the date window.
* L2, single row. One row whose net equals the credit.
* L3, many-to-one. For rows with no settlement id, take a day's rows chosen by the public T+N rule and search for a small set to remove (held payments) or add (late releases) so that the sum equals the credit. A union of two consecutive days handles merged credits. If nothing unique is found and the best group is close, it returns a partial guess.
* The matcher abstains when the bank paid much less than a group and no unique split exists.

The baseline predicts, for each bank line, every payment captured exactly two business days earlier. It ignores refunds, disputes, reversals and holds.

## History of the held-out sets

This section is the reason the numbers should be read carefully.

Commit 35cfac0 froze the injector schema and matcher v0 before any held-out data existed. The plan was to test generalisation with corruption classes the matcher's author had not seen. Each held-out set was written by a separate AI agent that read only the schema document and the injector, never the matcher. The pre-set bar was at least 80% recall at at least 99% precision.

| Step | Commit | What happened |
|---|---|---|
| Set 1 written | 54879f9 | Classes: split_partial_credit, merged_consecutive, bank_flat_charge, garbled_utr. |
| First look, matcher v0 | 54879f9 | Default profile: recall 0.654, precision 0.883. Failed the bar. Weakest classes: split_partial_credit (recall 0.32, precision 0.44), merged_consecutive (0.38), garbled_utr (0.43). |
| Matcher changed to v1 | 9f30529 | Added fuzzy UTR, partial credit, merged groups, bank-charge budget, abstain rule. Made after seeing the set 1 failures, so set 1 is no longer held out. Re-run on set 1: recall 0.753, precision 0.956. |
| Set 2 written | 9f30529 | Classes: misposted_utr, refund_rounded_view, misfiled_next_settlement, instant_settlement. Same process. |
| First look, matcher v1 | 74abcbc (results recorded) | Default: recall 0.798, precision 0.964. Failed the bar, and recall was below the naive baseline's 0.924 (baseline precision 0.867). Weakest: misfiled_next_settlement (recall 0.02), misposted_utr (0.37). |
| Matcher changed to v2 | 5cdb848 | Stopped trusting a UTR whose group does not add up, added small-partial-credit removal and single-row transplant. Made after seeing set 2, so set 2 is no longer held out. Re-run on set 2: recall 0.867, precision 0.992 (kept in `results/firstlook/` under the name `..._contaminated`). |
| Set 3 written | 04bdb2d | Classes: late_night_capture_shift, duplicate_refund_row, bank_tds_percent, neft_cutoff_batching. Matcher v2 was frozen at 5cdb848 first; the set 3 file and its result were committed together in 04bdb2d. |
| Single run, matcher v2 | 04bdb2d | Default: recall 0.865, precision 0.998. Hard: 0.871 / 0.998. Baseline: 0.778 / 0.830 and 0.741 / 0.812. |

Set 3 is the only clean generalisation number, and the bar was met only there. It has limits:

* One run, one seed (3001), 20,000 payments.
* Four classes, written by an AI agent. A human adversary who knows how reconcilers fail in practice would probably find more.
* The first-look result files are kept in `results/firstlook/` so a reader can see what each matcher version scored when it first met a set.

Per-class results on set 3, default profile:

| Class | Lines | Recall | Precision |
|---|---|---|---|
| late_night_capture_shift | 48 | 0.904 | 0.999 |
| duplicate_refund_row | 48 | 0.746 | 0.985 |
| neft_cutoff_batching | 48 | 0.740 | 1.000 |
| bank_tds_percent | 48 | 0.145 | 0.992 |

Percentage bank deductions are mostly left unmatched. The matcher only allows a flat bank charge up to Rs 25, so a credit short by 0.1% to 0.2% of a larger settlement falls outside it. The matcher abstains on those lines instead of guessing.

## Findings

1. Split partial credits cannot be identified from amounts alone once a settlement has more than about 28 rows. A bitset subset-sum DP found a "solution" for nearly every target and produced false matches. The matcher now uses a meet-in-the-middle search over at most 28 rows and accepts a subset only if it is unique. Otherwise it abstains (`SUBSET_MAX_N` in `match/matcher.py`).
2. A free LLM (OpenRouter) was measured on 40 missing-row cases at 60,000 payments, seed 1. It answered 29 and named the type of the missing row correctly 20 times. A sign rule (positive residual means a payment or reversal is missing, negative means a refund or dispute) got 39 of 40. Many requests were rate limited (HTTP 429; 77 in `results/explain_run.log`, 99 in `results/explain.json`, which includes a cached re-run) and 8 responses were unparseable (from the run log). So the rules do the explaining and the LLM is optional phrasing. Responses are cached under `results/llm_cache/`, which is git-ignored.
3. Rule diagnosis, scored against the injected class labels over all matched lines: micro precision 0.969, micro recall 0.974. The weakest label is missing_row (62 true positives, 26 false positives, 11 false negatives).

## Limits and assumptions

* All data is synthetic. There is no private Razorpay data in this repository.
* Field names follow Razorpay's public documentation. The recon fields used are entity_id, type, settlement_id, settlement_utr, settled_at, fee and tax. Settlement amounts are net. Payments settle at T+2 working days, and Sundays and the 2nd and 4th Saturdays roll forward. The 2% flat fee is from Razorpay's public pricing page.
* How disputes and chargebacks appear as rows in real recon exports is not documented publicly. The simulator's dispute and reversal rows are an assumption.
* Hold behaviour is an assumption. The matcher knows the public T+N rule and does not know about holds.
* Constants without a public source (method mix, amount distribution, refund and dispute rates, hold rate and duration, weekend factor, the holiday list, the price catalogue) are tagged ASSUMED in `sim/calibration.py`.
* The test-mode script has not produced a result, because it is unknown whether Razorpay test mode yields settlements.
* netout is not affiliated with or endorsed by Razorpay. Razorpay ships its own Settlement Reconciliation report. The contribution here is an open benchmark with a fault taxonomy, published failures and an explanation layer.

## Reproducing

```
python -m pytest -q tests
python -m eval.run_all 20000 1
python -m eval.make_summary
python -m eval.explain_eval 60000 1 40
```

The own set uses seed 1. Held-out sets 1, 2 and 3 use seeds 1001, 2001 and 3001. To reproduce a first-look file, check out the commit that produced it (`git checkout 35cfac0` for v0) and run `python -m eval.run_all 20000 1`. The current `run_all` writes only the final-state files, not the `firstlook/` ones.
