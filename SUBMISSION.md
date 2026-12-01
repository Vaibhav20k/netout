# netout: submission note

## Problem

Razorpay's public settlement docs and blog describe net-only settlements and missing UTRs. A merchant gets one bank credit per settlement, with fee and GST already taken out, and has to work out which payments, refunds and disputes it covers. Razorpay ships its own Settlement Reconciliation report, so I did not try to rebuild it. What I could not find was an open way to measure how well any reconciler copes when the data is messy.

## Approach

I built a simulator that makes a clean ledger with known answers, an injector that corrupts it into the two views a reconciler sees (recon rows and bank lines), and a layered matcher: keys first (fuzzy UTR, settlement id groups, merges, small partial credits), then single rows, then a many-to-one subset search. A naive amount-and-date matcher is the baseline. Scoring is entity-level recall and precision against the hidden truth. A rule-based layer explains each unmatched residual, and an optional free LLM can phrase the explanation.

All data is synthetic. No private Razorpay data was used, and netout is not affiliated with Razorpay.

## The four numbers

Recall and precision, 20,000 payments, default profile.

| Test | Matcher | Baseline | Reading |
|---|---|---|---|
| Own set (classes I wrote) | 0.996 / 1.000 | 0.843 / 0.902 | Proves little. I wrote the matcher knowing these classes. Hard profile: 0.985 / 0.993. |
| Held-out sets 1 and 2, first look | 0.654 / 0.883 and 0.798 / 0.964 | 0.612 / 0.688 and 0.924 / 0.867 | Both failed my bar of 80% recall at 99% precision. |
| Held-out set 3, one run (AI author) | 0.865 / 0.998 | 0.778 / 0.830 | Clean test. Bar met. |
| Held-out set 4, one run (human author) | 0.872 / 0.998 | 0.864 / 0.830 | Clean test. Bar met, but recall is only 0.8 points above the baseline. |

I changed the matcher after set 1 and again after set 2, so those sets are no longer held out. Set 3 was run once, on the frozen matcher. A later QA audit found that the matcher broke ties between bank lines by line id, which encodes the hidden settlement order. I removed that (v2.1), and the set 3 result on seed 3001 did not change. It is one seed and four classes written by an AI agent, which is a weaker test than a human adversary. Set 4 is that human test: a friend wrote nine classes and sent them as a zip. Hard profile on set 4: 0.857 / 0.996 against 0.814 / 0.759. I ran it once on the frozen matcher. The friend says the classes were written without seeing the matcher, and I cannot verify that. Over five more data draws with the same classes (`results/seeds.json`), recall averaged 0.875 (0.862 to 0.885) and precision 0.997 (0.992 to 0.999). On the hard profile, set 3 gives 0.871 / 0.998 against a baseline of 0.741 / 0.812. The freeze claim has limits, listed in `METHOD.md`: the matcher freeze and the first set 3 run are about two minutes apart in the git history, and that the set 3 author never read the matcher rests on my process and the agent's report.

## Where it fails

| Case | Result | Why |
|---|---|---|
| Split partial credits (set 1, first look) | recall 0.32, precision 0.44 | Amounts alone do not identify a subset once a settlement has more than about 28 rows. A subset-sum search found a match for almost any target. The matcher now needs a unique subset or abstains. |
| Row filed under the next settlement (set 2, first look) | recall 0.02 | v0 and v1 had no way to move one row between settlements. v2 added that. |
| Percentage bank deduction, bank_tds_percent (set 3) | recall 0.145 | The matcher tolerates a flat bank charge up to Rs 25, not a percentage of the credit. It leaves these unmatched. |
| Duplicate refund row, NEFT cut-off batching (set 3) | recall 0.746 and 0.740 | Partly matched. I did not investigate the misses further. |
| Background classes in set 3 (missing UTR, missing row) | recall 0.449 and 0.525 | These share lines with the new set 3 classes, and I did not break the misses down further. |
| Percentage TDS withholding (set 4) | recall 0.000 | The credit is short by a percentage of gross sales, which the matcher does not model. |
| Held or re-initiated payouts (set 4) | recall 0.168 for both | A part of the settlement arrives later, or the whole amount arrives again under a new UTR, and the matcher does not link them. |
| Debit carried forward (set 4) | recall 0.546 | Debits netted from the next payout. |
| Bank value date lag (set 4) | recall 0.721 | The credit posts further after the settlement date than the matcher's window allows. |
| Free LLM for explanations | 20 of 29 correct, rules 39 of 40 | The LLM is no better than a sign rule, so rules explain and the LLM is optional. |

## Calibrated and assumed

Taken from public sources: the 2% fee (Razorpay's pricing page), 18% GST on the fee, T+2 working-day settlement with Sundays and 2nd and 4th Saturdays rolling, and the field names in the settlement and recon views. My notes on those pages are in `docs/razorpay-doc-notes.md`. I read the pages through a summarising tool, so field names need checking against the live pages.

Assumed, and tagged ASSUMED in `sim/calibration.py`: payment-method mix, amount distribution, refund, dispute and hold rates, hold length, the holiday list and the price catalogue. Also assumed: how disputes and reversals appear as rows in real recon exports (not publicly documented) and how holds behave. The matcher knows the public T+N rule and does not know about holds.

## With real data

I would first check the assumed row mechanics for disputes and holds against a real recon export, then replace the assumed rates with measured ones. Next I would run the matcher on a merchant's actual bank statement and recon report, read every unmatched line by hand, and turn each real failure into a new injector class. Set 3 style tests need a human who handles reconciliation to write the classes. The Razorpay test-mode script exists (`testmode/run_testmode.py`, read-only, refuses non-test keys), but it is unknown whether test mode returns settlements, so it has not produced a result.

## Run it in 10 minutes

```
python -m pytest -q tests           # 23 tests, seconds
python -m eval.run_all 20000 1      # about a minute; prints recall and precision for sets 1 to 3
python -m eval.seeds 20000          # variance over five data draws, a few minutes
python -m eval.make_summary         # rebuild results/summary.json and demo/data.js
```

Python 3.11 or newer, no installs beyond pytest. Set 4 is run once by `python -m eval.run_heldout4`; its result is already committed. Open `demo/` for the static page. The method and the full history of the held-out sets are in `METHOD.md`.
