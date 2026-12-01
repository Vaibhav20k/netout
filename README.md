# netout

netout is an open benchmark and a layered matcher for reconciling Razorpay-style settlements.

A Razorpay settlement reaches the merchant's bank as one net credit, not one credit per payment. The credit equals the sum over payments of (amount - 2% fee - 18% GST on the fee), minus refunds, minus dispute deductions, plus reversals. When the bank statement and the recon report disagree, a person has to work out which rows belong to which credit. netout generates synthetic data with known answers, corrupts it in documented ways, and scores how well a matcher recovers the answer.

Python 3.11 or newer, standard library only for the pipeline, pytest for the tests. No Razorpay data is used. netout is not affiliated with or endorsed by Razorpay.

## Read this first

* All data is synthetic. The simulator makes the ledger, the injector corrupts it, and the scorer compares against the hidden truth. Nothing here has been run on real settlements.
* The matcher was changed twice after it failed on held-out data. Held-out sets 1 and 2 are therefore no longer held out. Set 3 (written by an AI agent) and set 4 (written by a human) were run once each on a frozen matcher. Both are one run on one seed, and in both cases the author's blindness to the matcher rests on process and trust, not on anything checkable in the repo. The full account is in [METHOD.md](METHOD.md).
* The score on the classes the matcher's author wrote (own set) is 0.996 recall at 1.0 precision (default profile). It proves little, because the matcher was built against those classes.
* The pre-set bar was at least 80% recall at at least 99% precision. The first look at set 1 missed it (0.65 / 0.88). The first look at set 2 missed it (0.80 / 0.96). Sets 3 and 4 met it (0.865 / 0.998 and 0.872 / 0.998), set 3 only after two rounds of changes. On set 4 the recall edge over the naive baseline is small (0.8 points, default profile). The precision edge is large.
* Set 4 shows what the matcher cannot do: percentage withholding (TDS), held or re-initiated payouts, and bank value dates that lag beyond its window.
* The simulator's dispute and reversal rows are an assumption. Razorpay's public docs do not describe how chargebacks appear in recon exports. Hold behaviour is also an assumption.
* Razorpay already ships a Settlement Reconciliation report. netout adds an open benchmark with a fault taxonomy, published failures and an explanation layer.

## Results

20,000 payments per run. Entity-level micro recall and precision against hidden truth. Rows dropped from the view are excluded from the target. "Baseline" is a naive amount-and-date matcher.

| Set | Matcher version | Profile | Recall | Precision | Baseline recall | Baseline precision |
|---|---|---|---|---|---|---|
| Own (7 classes we wrote) | v2.1 | default | 0.996 | 1.000 | 0.843 | 0.902 |
| Own | v2.1 | hard | 0.985 | 0.993 | 0.795 | 0.879 |
| Held-out 1, first look | v0 | default | 0.654 | 0.883 | 0.612 | 0.688 |
| Held-out 1, first look | v0 | hard | 0.677 | 0.905 | 0.578 | 0.677 |
| Held-out 2, first look | v1 | default | 0.798 | 0.964 | 0.924 | 0.867 |
| Held-out 2, first look | v1 | hard | 0.790 | 0.954 | 0.867 | 0.846 |
| Held-out 3, one run | v2 frozen, same on v2.1 | default | 0.865 | 0.998 | 0.778 | 0.830 |
| Held-out 3, one run | v2 frozen, same on v2.1 | hard | 0.871 | 0.998 | 0.741 | 0.812 |
| Held-out 4 (human author), one run | v2.1 frozen | default | 0.872 | 0.998 | 0.864 | 0.830 |
| Held-out 4 (human author), one run | v2.1 frozen | hard | 0.857 | 0.996 | 0.814 | 0.759 |

The matcher is now v2.1. On seed 3001 it scores exactly what v2 scored on held-out 3. Sets 1 and 2 are no longer held out; the current matcher scores 0.759 / 0.963 (default) and 0.758 / 0.963 (hard) on set 1, and 0.867 / 0.992 and 0.866 / 0.996 on set 2.

Only the held-out 3 and 4 rows are clean tests. Set 4 was written by a human and sent as a zip; the author says it was written without seeing the matcher, and that is unverified. The held-out 1 and 2 rows are first looks, taken before the matcher was changed in response. At first look on set 2 the matcher's recall was below the baseline's.

Weakest classes on held-out 3 (default profile):

| Class | Recall | Precision |
|---|---|---|
| bank_tds_percent | 0.145 | 0.992 |
| missing_utr (background class) | 0.449 | 1.000 |
| missing_row (background class) | 0.525 | 0.997 |
| neft_cutoff_batching | 0.740 | 1.000 |
| duplicate_refund_row | 0.746 | 0.985 |
| late_night_capture_shift | 0.904 | 0.999 |

Weakest classes on held-out 4 (default profile, recall; precision is 0.975 to 1.0 for all of them):

| Class | Recall |
|---|---|
| tds_194o_withheld | 0.000 |
| partial_hold_release | 0.168 |
| settlement_reinitiated | 0.168 |
| debit_carry_forward | 0.546 |
| bank_value_date_lag | 0.721 |
| duplicate_credit_reversed | 0.867 |
| gst_aggregate_rounding | 0.890 |
| utr_narration_mangle | 0.933 |
| debit_recovered_separately | 0.975 |
| clean lines | 1.000 |

Explanation layer, 60,000 payments, seed 1: rule diagnosis scores micro precision 0.966 and micro recall 0.974 against the injected class labels. On 40 missing-row cases a free OpenRouter model answered 29 and named the missing row's type correctly 20 times. The sign rule got 39 of 40. The rules explain; the model is optional phrasing.

Five more data draws of held-out 3 (seeds 11 to 15, `results/seeds.json`): default recall averaged 0.875 (0.862 to 0.885) and precision 0.997 (0.992 to 0.999). Hard: recall 0.872 (0.860 to 0.885), precision 0.997 (0.992 to 0.999).

Sources: `results/summary.json`, `results/seeds.json`, `results/firstlook/` and `results/explain.json`.

## Quickstart

```
python -m pytest -q tests          # 23 tests, a few seconds
python -m eval.run_all 20000 1     # all benchmark runs, about a minute; rewrites results/*.json
python -m eval.run_heldout4        # set 4, one-shot: refuses to run again once results/heldout4_default.json exists
python -m eval.seeds 20000         # variance of the frozen matcher over five data draws (results/seeds.json)
python -m eval.make_summary        # rebuild results/summary.json and demo/data.js
python -m eval.explain_eval 60000 1 40   # diagnosis eval; the LLM part needs OPENROUTER_API_KEY
python -m testmode.run_testmode    # read-only run on Razorpay TEST-mode keys
```

`run_all` is deterministic in the seed. Set `NETOUT_RESULTS` to a folder to send the output of `run_all`, `eval.seeds`, `eval.explain_eval` and `eval.make_summary` there instead of `results/`. If no LLM answers, `eval.explain_eval` writes `results/explain_no_llm.json`, so it never overwrites the committed LLM result. Held-out sets use seed + 1000, + 2000 and + 3000. The files in `results/firstlook/` were produced by earlier matcher versions and are not regenerated by `run_all`. To reproduce them, check out the commit named in METHOD.md.

The LLM layer reads `OPENROUTER_API_KEY` from the environment or a local `.env`. `.env` is git-ignored. Without a key the evaluation reports the LLM part as not run.

`testmode.run_testmode` needs `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET`. It refuses any key that does not start with `rzp_test_`, only sends GET requests, and exits cleanly with a message if there are no keys or no settlements. It is unknown whether test mode produces settlements, so this path has not produced a result. When it does have data it hides the ids on purpose and checks the id-free matching path against Razorpay's own grouping, so it tests Razorpay against Razorpay, not against a bank.

## Repo map

| Path | Contents |
|---|---|
| `sim/` | Simulator that builds a clean ledger with known truth. `calibration.py` tags each constant PUBLIC or ASSUMED. |
| `inject/` | Corruption classes and the frozen schema (`schema.json`, `SCHEMA.md`). `inject/heldout/` holds the four held-out sets; set 4 comes with the author's `HELDOUT4_README.md`. |
| `match/` | `matcher.py` (layers L1 to L3) and `baseline.py` (naive amount-and-date). |
| `eval/` | Scorer (`metrics.py`), benchmark runner, summary builder, explanation eval. |
| `explain/` | `rules.py` for rule diagnosis, `llm.py` for optional OpenRouter phrasing. |
| `testmode/` | Read-only run against Razorpay test mode. |
| `results/` | Committed outputs. `firstlook/` keeps the first-look runs. |
| `demo/` | Static page that reads `demo/data.js`. |
| `tests/` | Nine pytest tests, including an invariance test: relabelling bank line ids and shuffling the input must not change the matcher's output. |
| `docs/` | Architecture, changelog, and `razorpay-doc-notes.md`, the notes on Razorpay's public docs used for calibration. |

Further reading: [METHOD.md](METHOD.md) for the method and the history of the held-out sets, [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how the pieces fit, [docs/CHANGELOG.md](docs/CHANGELOG.md), [CONTRIBUTING.md](CONTRIBUTING.md), [SUBMISSION.md](SUBMISSION.md). A pre-registered experiment on a residual investigator agent is described in [docs/AGENT_PREREG.md](docs/AGENT_PREREG.md); it has no results yet.

## Sources and limits

Field names in the settlement and recon views follow Razorpay's public documentation: entity_id, type, settlement_id, settlement_utr, settled_at, fee, tax. The 2% fee is from Razorpay's public pricing page. The notes behind these facts are in [docs/razorpay-doc-notes.md](docs/razorpay-doc-notes.md). They were collected through a summarising fetch tool, so re-check anything critical against the live pages. Payments settle at T+2 working days, and Sundays and the 2nd and 4th Saturdays roll forward. The matcher knows that rule. It does not know about holds.

Constants that are assumptions, such as the payment-method mix, amount distribution, refund and dispute rates, and hold behaviour, are tagged ASSUMED in `sim/calibration.py`. Changing them changes the results.

## License

MIT. See `LICENSE`.
