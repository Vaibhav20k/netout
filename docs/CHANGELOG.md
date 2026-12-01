# Changelog

The matcher changed twice after it failed on held-out data. Entries say what was known when each change was made.

## ad9d821: held-out set 4, written by a human

The project owner's friend sent nine corruption classes as `heldout.zip` (sha256 f566d4db3cb5a023468e75df011b8c73238f7bf4bfd5f150e410b9f209af61aa), claimed to be written without seeing the matcher. That is unverified. The class file is byte-identical to the zip's `classes.py` (sha256 6de8a3679ff953748cea7c223a114aed16ffd30b1c0e87a7a52cca911f07ac91). The friend's README is `inject/heldout/HELDOUT4_README.md`. The friend's `selftest.py` and `__init__.py` were not added.

* New `eval/run_heldout4.py`: one-shot run (seed 4001, 20,000 payments) that refuses to overwrite `results/heldout4_default.json`.
* Matcher v2.1, simulator and injector unchanged since 3f2197e. No matcher change followed the run.
* Default: recall 0.872, precision 0.9977. Baseline 0.8639 / 0.83. Hard: recall 0.8565, precision 0.9958. Baseline 0.8143 / 0.7587.
* The bar (80% recall at 99% precision) is met. The recall edge over the baseline is small on default (0.8 points) and the precision edge is large.
* Weakest classes, default recall: tds_194o_withheld 0.0, partial_hold_release 0.168, settlement_reinitiated 0.168, debit_carry_forward 0.546, bank_value_date_lag 0.721.
* `docs/AGENT_PREREG.md` (commit 07996f3) pre-registers an investigator-agent experiment. It has no results yet.

## 3f2197e: matcher v2.1 after a QA audit

An independent QA agent audited the code for inputs the matcher should not have. It found that v0 to v2 broke same-date ties between bank lines by `line_id`, and `line_id` encodes the hidden settlement id, so it encodes generation order. This does not leak truth labels, but a real reconciler would not have that ordering. Adjustment row ids were also `adj_<settlement_id>`.

* Lines are ordered by `_obs_key`: (date, amount, narration, utr). The baseline uses the same key.
* Adjustment row ids are an opaque hash.
* New `tests/test_invariance.py` (2 tests): relabelling line ids and shuffling the input leaves the output unchanged, and no view id embeds a hidden settlement id. The suite has 9 tests.
* `eval.explain_eval` writes `results/explain_no_llm.json` when no LLM call answers, so it cannot overwrite the committed LLM result.
* `NETOUT_RESULTS` is honoured by `run_all`, `eval.seeds`, `eval.explain_eval` and `eval.make_summary`.
* `docs/razorpay-doc-notes.md` added; the calibration comments point to it.

The fix was made without looking at any held-out failure. Everything was re-run.

| Result | Before | After (v2.1) |
|---|---|---|
| Held-out 3, seed 3001, default | 0.8654 / 0.9984 | 0.8654 / 0.9984 |
| Held-out 3, seed 3001, hard | 0.8707 / 0.9984 | 0.8707 / 0.9984 |
| Own set, hard | 0.9897 / 0.9975 | 0.9852 / 0.993 |
| Own set, default | 0.9963 / 1.0 | 0.9963 / 1.0 |
| Held-out 1 (no longer held out), default | 0.7529 / 0.9556 (v1) | 0.7587 / 0.963 |
| Held-out 1, hard | 0.7628 / 0.9696 (v1) | 0.7577 / 0.9631 |
| Held-out 3, five draws, default | precision mean 0.996, min 0.989 | recall mean 0.8748, precision mean 0.9966, min 0.992 |
| Rule diagnosis, micro precision | 0.969 | 0.966 (recall 0.974) |

The held-out 3 headline did not move on the stated seed, and set 3 was then the only clean generalisation number. The v2.1 code differs from the v2 code frozen at 8e2249f only in the ordering key and the adjustment ids. Pre-audit v2 results are kept in `results/firstlook/` (`heldout3_*_matcher_v2_clean.json`, `seeds_matcher_v2.json`, `explain_matcher_v2.json`). LLM numbers are unchanged (29 answered, 20 correct, rules 39 of 40).

## 25efdf7: clean run on held-out set 3

Matcher v2 was already frozen. Set 3 (late_night_capture_shift, duplicate_refund_row, bank_tds_percent, neft_cutoff_batching) was run once, seed 3001.

* Default: recall 0.865, precision 0.998. Baseline 0.778 / 0.830.
* Hard: recall 0.871, precision 0.998. Baseline 0.741 / 0.812.
* Weakest class: bank_tds_percent, recall 0.145.
* The commit also added the tests (7), the test-mode script, the LLM explanation eval and the summary builder.

## 8e2249f: matcher v2

Changed after seeing held-out set 2, so set 2 is no longer held out. Re-run on set 2: recall 0.867, precision 0.992.

* Stop trusting a UTR whose group does not add up and lies outside the date window.
* Small partial credit: when the bank paid all but up to three rows, remove them.
* Single-row transplant: move a row filed under a neighbouring settlement.

## 4e096a7: first look at set 2 recorded

Matcher v1, default profile: recall 0.798, precision 0.964. Below the 80% / 99% bar, and recall was below the naive baseline's 0.924 (baseline precision 0.867).

## 57db280: matcher v1, held-out set 2 added

Changed after seeing the set 1 failures, so set 1 is no longer held out. Re-run on set 1: recall 0.753, precision 0.956.

* Fuzzy UTR matching.
* Partial credit by subset search, with a uniqueness requirement and a cap of 28 rows. An unbounded subset-sum search found a solution for nearly every target and caused false matches.
* Merged groups and consecutive-day union.
* A bank-charge budget of up to Rs 25.
* An abstain rule when the bank paid much less than a group and no unique split exists.

Set 2 (misposted_utr, refund_rounded_view, misfiled_next_settlement, instant_settlement) was added in this commit.

## abbc878: held-out set 1 and first look

Set 1 (split_partial_credit, merged_consecutive, bank_flat_charge, garbled_utr) was written by a separate AI agent that read only the schema document and the injector. Matcher v0, default profile: recall 0.654, precision 0.883. The bar of at least 80% recall at at least 99% precision was missed.

## 955a391: freeze

Injector schema (`inject/schema.json`, seed offset 31337), simulator, matcher v0 and the evaluation harness, before any held-out data existed.
