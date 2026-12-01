# Method

## What is being measured

A settlement is one net bank credit. Its amount is the sum over payments of (amount - fee - GST on fee), minus refunds, minus dispute deductions, plus reversals. The task: given a recon view (rows) and a bank view (credits), say which rows make up each credit. Both views are corrupted copies of a clean ledger, and the truth is hidden from the matcher.

## Pipeline

1. `sim/generate.py` builds a clean ledger: payments, refunds, disputes, reversals, grouped into settlements by the T+N rule. Every settlement's net equals the sum of its entities (a test checks this).
2. `inject/inject.py` corrupts the ledger into two views, `recon_rows` and `bank_lines`, and returns the hidden truth. The schema was frozen in commit 955a391. The injector's random stream is `seed * 7919 + 31337`.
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

Commit 955a391 froze the injector schema and matcher v0 before any held-out data existed. The plan was to test generalisation with corruption classes the matcher's author had not seen. Held-out sets 1 to 3 were each written by a separate AI agent that read only the schema document and the injector, never the matcher. Set 4 was written by a human, described below. The pre-set bar was at least 80% recall at at least 99% precision.

| Step | Commit | What happened |
|---|---|---|
| Set 1 written | abbc878 | Classes: split_partial_credit, merged_consecutive, bank_flat_charge, garbled_utr. |
| First look, matcher v0 | abbc878 | Default profile: recall 0.654, precision 0.883. Failed the bar. Weakest classes: split_partial_credit (recall 0.32, precision 0.44), merged_consecutive (0.38), garbled_utr (0.43). |
| Matcher changed to v1 | 57db280 | Added fuzzy UTR, partial credit, merged groups, bank-charge budget, abstain rule. Made after seeing the set 1 failures, so set 1 is no longer held out. Re-run on set 1 with v1: recall 0.753, precision 0.956. |
| Set 2 written | 57db280 | Classes: misposted_utr, refund_rounded_view, misfiled_next_settlement, instant_settlement. Same process. |
| First look, matcher v1 | 4e096a7 (results recorded) | Default: recall 0.798, precision 0.964. Failed the bar, and recall was below the naive baseline's 0.924 (baseline precision 0.867). Weakest: misfiled_next_settlement (recall 0.02), misposted_utr (0.37). |
| Matcher changed to v2 | 8e2249f | Stopped trusting a UTR whose group does not add up, added small-partial-credit removal and single-row transplant. Made after seeing set 2, so set 2 is no longer held out. Re-run on set 2: recall 0.867, precision 0.992 (kept in `results/firstlook/` under the name `..._contaminated`). |
| Set 3 written | 25efdf7 | Classes: late_night_capture_shift, duplicate_refund_row, bank_tds_percent, neft_cutoff_batching. Matcher v2 was frozen at 8e2249f first; the set 3 file and its result were committed together in 25efdf7. |
| Single run, matcher v2 | 25efdf7 | Default: recall 0.865, precision 0.998. Hard: 0.871 / 0.998. Baseline: 0.778 / 0.830 and 0.741 / 0.812. |
| Matcher changed to v2.1 | 3f2197e | QA audit fix, described below. Made without looking at any held-out failure. Set 3 on seed 3001 is unchanged. |
| Set 4 written and run once | ad9d821 | Written by a human, run once on the frozen matcher v2.1 (seed 4001). Default: recall 0.872, precision 0.9977, baseline 0.8639 / 0.83. Hard: 0.8565 / 0.9958, baseline 0.8143 / 0.7587. Matcher, simulator and injector unchanged since 3f2197e. |

### Matcher v2.1

An independent QA agent audited the pipeline for inputs the matcher should not see. It found that v0 to v2 broke same-date ties between bank lines by `line_id`. The line id encodes the hidden settlement id and so the generation order. This does not leak truth labels, but a real reconciler would not have that ordering. Adjustment row ids were also `adj_<settlement_id>`.

v2.1 orders lines by (date, amount, narration, utr) only (`_obs_key` in `match/matcher.py`; the baseline uses it too), and adjustment ids are an opaque hash. Two new tests in `tests/test_invariance.py` check that relabelling line ids and shuffling the input leaves the output unchanged, and that no view id embeds a hidden settlement id. The fix was made without looking at any held-out failure, and every result was re-run.

The held-out 3 headline did not move on seed 3001 (default 0.8654 / 0.9984, hard 0.8707 / 0.9984). The own set on the hard profile fell from 0.9897 / 0.9975 to 0.9852 / 0.993. Set 1, no longer held out, is now 0.7587 / 0.963 (default) and 0.7577 / 0.9631 (hard). Set 2 is unchanged. Across five more draws of set 3 (seeds 11 to 15), default recall averages 0.8748 (0.8617 to 0.8854) and precision 0.9966 (0.992 to 0.9986). Hard recall averages 0.8718 (0.8599 to 0.8849) and precision 0.9972 (0.9921 to 0.9988). Precision no longer falls below 0.99 on any draw. The pre-audit minimum was 0.989, kept in `results/firstlook/seeds_matcher_v2.json`.

The v2.1 code differs from the v2 code frozen at 8e2249f only in the ordering key and the ids. At that point set 3 was the only clean generalisation number; set 4 was added later (below).

### Limits of the freeze claim

Commits 8e2249f (matcher v2) and 25efdf7 (the set 3 file and its first run) are about two minutes apart in the git history. The claim that a separate agent wrote the set 3 classes without reading the matcher rests on process and on that agent's report. Nothing in the repository can confirm it. The freeze at 8e2249f shows only that the matcher code did not change between those two commits.

### Set 3 caveats

Sets 3 and 4 are the clean generalisation numbers, and the bar was met on both. Set 3 has limits:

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

## Held-out set 4 (human author)

The project owner's friend sent a zip, `heldout.zip` (sha256 f566d4db3cb5a023468e75df011b8c73238f7bf4bfd5f150e410b9f209af61aa), with nine corruption classes. The friend says the classes were written without seeing the matcher. That is unverified. It rests on trust in the friend and the friend's README, which says so.

What was checked: the zip's `classes.py` is byte-identical to `inject/heldout/classes_heldout4.py` (sha256 6de8a3679ff953748cea7c223a114aed16ffd30b1c0e87a7a52cca911f07ac91). The code was read before it ran: standard library only, no file or network access. The friend's `selftest.py` and `__init__.py` were not added, because the self-test builds its own synthetic context and uses a relative import. The friend's README is kept as `inject/heldout/HELDOUT4_README.md`.

The classes: debit_carry_forward, partial_hold_release, debit_recovered_separately, settlement_reinitiated, bank_value_date_lag, utr_narration_mangle, tds_194o_withheld, gst_aggregate_rounding and duplicate_credit_reversed. The last three deliberately break the sum of a bank line.

The set was run once with `python -m eval.run_heldout4`, which refuses to run a second time once `results/heldout4_default.json` exists. Seed 4001, 20,000 payments, matcher v2.1 frozen (matcher, simulator and injector unchanged since 3f2197e).

| Profile | Matcher recall | Matcher precision | Baseline recall | Baseline precision |
|---|---|---|---|---|
| default | 0.872 | 0.9977 | 0.8639 | 0.830 |
| hard | 0.8565 | 0.9958 | 0.8143 | 0.7587 |

The pre-set bar (80% recall at 99% precision) is met on both clean sets, 3 and 4. The recall edge over the naive baseline on set 4 is small on the default profile (0.8 points) and larger on hard (4.2 points). The precision edge is large on both. Per class, default profile:

| Class | Lines | Recall | Precision |
|---|---|---|---|
| tds_194o_withheld | 20 | 0.000 | 1.000 |
| partial_hold_release | 10 | 0.168 | 1.000 |
| settlement_reinitiated | 15 | 0.168 | 1.000 |
| debit_carry_forward | 28 | 0.546 | 0.977 |
| bank_value_date_lag | 26 | 0.721 | 1.000 |
| duplicate_credit_reversed | 18 | 0.867 | 1.000 |
| gst_aggregate_rounding | 16 | 0.890 | 1.000 |
| utr_narration_mangle | 27 | 0.933 | 1.000 |
| debit_recovered_separately | 35 | 0.975 | 0.975 |
| clean | 258 | 1.000 | 1.000 |

The matcher cannot handle percentage withholding (TDS under s.194-O is a percentage of gross sales), payouts that are held and released later or paid again under a new UTR, or value dates that lag beyond its three-day window. Set 4 is the strongest generalisation evidence here because a human wrote it. It is still one seed and one run, and the author's blindness is unverified.

## Residual investigator experiment

`docs/AGENT_PREREG.md` pre-registers an experiment on an LLM-driven investigator that calls deterministic tools on the lines the matcher left unmatched. It was committed before any agent code existed. Status: the tools, the grounding guard, a scripted policy and the LLM loop are built (`explain/agent.py`, `eval/agent_eval.py`, 14 tests with a mocked model), but no real model ever answered. The free OpenRouter models returned HTTP 429 with a daily request cap, so every LLM row in development is `no_answer` and the one-shot test on held-out 3 was not run. The only development evidence is for the scripted tools without the LLM, on sets 1 and 2 (contaminated): no recall change on set 1 and +1.8 points on set 2, with one previously correct line made wrong in each set. Whether the LLM adds anything is unknown. The outcome is "inconclusive", not "negative".

## Findings

1. Split partial credits cannot be identified from amounts alone once a settlement has more than about 28 rows. A bitset subset-sum DP found a "solution" for nearly every target and produced false matches. The matcher now uses a meet-in-the-middle search over at most 28 rows and accepts a subset only if it is unique. Otherwise it abstains (`SUBSET_MAX_N` in `match/matcher.py`).
2. A free LLM (OpenRouter) was measured on 40 missing-row cases at 60,000 payments, seed 1. It answered 29 and named the type of the missing row correctly 20 times. A sign rule (positive residual means a payment or reversal is missing, negative means a refund or dispute) got 39 of 40. Many requests were rate limited (HTTP 429; 77 in `results/explain_run.log`, 99 in `results/explain.json`, which includes a cached re-run) and 8 responses were unparseable (from the run log). So the rules do the explaining and the LLM is optional phrasing. Responses are cached under `results/llm_cache/`, which is git-ignored.
3. Rule diagnosis, scored against the injected class labels over all matched lines: micro precision 0.966, micro recall 0.974. The weakest label is missing_row (62 true positives, 29 false positives, 11 false negatives).

## Limits and assumptions

* All data is synthetic. There is no private Razorpay data in this repository.
* Duplicate-line detection keys on (amount, date, narration). Legitimate same-day, same-amount credits with no UTR share that key and could be flagged as duplicates.
* `net()` treats a null fee or tax as 0.
* Malformed rows (a null amount or date) raise `TypeError`. The matcher does not validate its input.
* Field names follow Razorpay's public documentation. The notes are in `docs/razorpay-doc-notes.md`. They were read through a summarising tool, so field names should be re-checked against the live pages. The recon fields used are entity_id, type, settlement_id, settlement_utr, settled_at, fee and tax. Settlement amounts are net. Payments settle at T+2 working days, and Sundays and the 2nd and 4th Saturdays roll forward. The 2% flat fee is from Razorpay's public pricing page.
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
python -m eval.seeds 20000
```

`NETOUT_RESULTS=<folder>` redirects the output of `run_all`, `eval.seeds`, `eval.explain_eval` and `eval.make_summary`. When no LLM call answers, `eval.explain_eval` writes `results/explain_no_llm.json`, so it never overwrites the committed `results/explain.json`.

The own set uses seed 1. Held-out sets 1, 2, 3 and 4 use seeds 1001, 2001, 3001 and 4001. Set 4 is run by `python -m eval.run_heldout4` and not by `run_all`. To reproduce a first-look file, check out the commit that produced it (`git checkout 955a391` for v0) and run `python -m eval.run_all 20000 1`. The current `run_all` writes only the final-state files, not the `firstlook/` ones.

## Reviewer feedback received

Two written replies about the demo, passed on by the project owner. I could not verify who wrote either. The first says the idea is relevant but that its author would care about accuracy, an auditable breakdown and fast discrepancy flags, and would not trust it on real settlements without testing on real exports. The second says the breakdown is how a credit should be explained, and notes that its author could only read the page text because the figures are filled in by script (so it may not come from someone who ran the demo). Both asked for a top-to-bottom tie-out (gross payments, fee, GST on fee, refunds and disputes, net, compared with the bank credit and its UTR and date), a trace from every line to its source rows, unmatched entries flagged with a reason, and, in the second, gaps explained as TDS under section 194-O, GST rounding or a hold, plus a GST total that matches the gateway's invoice so input tax credit can be claimed.

What changed in response: the demo walk-through now opens with that tie-out table, with a source-rows column and a short list of hypotheses for any gap (labelled as hypotheses). A plain results table is generated into the page for readers without scripting. What did not change: netout still runs only on synthetic data, and it does not compare its GST total with a tax invoice, so it must not be used for input tax credit claims. Both are stated on the page.
