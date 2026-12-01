# Held-out corruption classes (India payment settlement)

`from inject.heldout import HELDOUT_CLASSES, HELDOUT_PARAMS`

These classes were written without seeing the matcher. Each one is something a
merchant's finance team actually runs into when tying a payment-gateway
settlement report to the bank statement.

| Class | What the bank shows | Real-world cause | Truth sums |
|---|---|---|---|
| `debit_carry_forward` | A's refunds/chargebacks are netted from the next payout B. If A's net is ≤ 0, A has no bank line at all | Negative balance carried forward, or debits processed after A's payout file was cut | exact |
| `partial_hold_release` | Short credit on the day, then a later credit with a new UTR and "HOLD RELEASE" in the narration | Risk or KYC hold on some payments | exact |
| `debit_recovered_separately` | Credit is larger than the report's net, plus separate "CHBK RECOVERY" / "REFUND RECOVERY" debits (one per item or batched, blank or NACH reference) | Chargebacks recovered by e-mandate or debit authority instead of being netted | exact |
| `settlement_reinitiated` | Same amount 2–7 business days later with a **new UTR**. The report still has the old UTR | First NEFT bounced (account frozen, IFSC retired after a bank merger, name mismatch) and was paid again | exact |
| `bank_value_date_lag` | Credit posted 1–3 business days after `settled_at` | State holiday missing from the gateway's calendar, payout after the last NEFT batch, or the bank posting with next-day value date | exact |
| `utr_narration_mangle` | UTR column blank and the UTR buried in `NEFT CR-<IFSC>-<REMITTER>-<UTR>`; or UTR truncated (22→16, 16→12); or narration cut at 40 characters | Different core-banking and MT940 export formats | exact |
| `tds_194o_withheld` | Credit short by 0.1% of gross sales, rounded to the rupee | E-commerce operator TDS under s.194-O (1% before 1 Oct 2024, set `rate_bp=100` for that) | **break**: short by the TDS amount |
| `gst_aggregate_rounding` | Off by a few paise, or rounded to the whole rupee | GST worked out once on the invoice's total fee instead of per row, and/or rupee round-off | **break**: paise-level |
| `duplicate_credit_reversed` | Duplicate credit on the same day, then a "REV-DUP CR" debit 1–2 days later | Bank's core system posted the credit twice and reversed the extra one | **break**: two lines with `entities: []` that net to zero |

## Contract notes
- Structural classes (the first three) suppress the default line and put the settlement back as custom lines with explicit truth. They only touch settlements that no other class has corrupted (and that have no missing entities), so an earlier in-place edit is never lost with a suppressed line.
- In-place classes skip suppressed settlements. `duplicate_credit_reversed` is last in the dict so it copies the line's final state.
- `TRUTH_SUM_BREAKS` lists the three classes whose lines intentionally don't sum to their truth.
- Optional `ctx["holidays"]` is used for the business-day calendar. Without it, only Sundays and 2nd/4th Saturdays are skipped.
- Dates keep whatever type the line already uses (`date`, `datetime` or ISO string).

## Self-test
`python -m inject.heldout.selftest` builds a synthetic ctx following the money model and checks the following over 40 seeds: every entity lands on exactly one line, sums are exact except for the declared breaks, line ids are unique, and every corrupted settlement is tagged.
