# Injector schema and plug-in contract (FROZEN)

The matcher under test reads two views and nothing else. Your job (held-out author) is to write NEW realistic corruption classes that a payment-settlement reconciler could meet in India, without knowing how the matcher works.

## Money model
Integer paise. A merchant's bank receives one NET credit per settlement. A settlement's net is the sum of its entities:
- payment: `amount - fee - tax` (fee = 2% platform fee, tax = 18% GST on the fee)
- refund: `-amount`; dispute (chargeback deduction): `-amount`; reversal (won dispute): `+amount`
- adjustment: an aggregate fee+GST deduction row (only created by the `fee_gst_bundled` class), net `-amount`
Settlement cycle: payments settle T+2 business days after capture; refunds/disputes/reversals T+1. Sundays, 2nd/4th Saturdays and holidays are not business days. Held payments settle later.

## Views the matcher sees
`recon_rows` (list of dicts): entity_id, type, created_at, amount, fee, tax, settlement_id, settlement_utr, settled_at, payment_id
`bank_lines` (list of dicts): line_id, date, amount, narration, utr

## Truth (matcher never sees)
`truth[line_id] = {"entities": [...ids], "classes": [...names], "missing": [...ids], "settlement_id": "..."}`
Entities listed in `missing` were dropped from the view and are not counted against the matcher.

## Writing a class
A class is a function `fn(ctx, rng, params)` that mutates `ctx` in place. See `inject/inject.py` (`cls_*`) for seven worked examples. `ctx` keys you may use:
- `ctx["settlements"]`: list of Settlement(id, utr, settled_on, net, entity_ids)
- `ctx["rows_by_settlement"][sid]`: that settlement's recon rows (mutable dicts)
- `ctx["line_of"][sid]`: that settlement's default bank line (mutable dict)
- `ctx["tag"](sid, class_name)`: record that you corrupted this settlement (REQUIRED whenever you change anything)
- `ctx["custom_lines"]`: append `{"line": {line_id, date, amount, narration, utr}, "entities": [ids], "classes": [names], "settlement_id": sid}` to add bank lines with explicit truth
- `ctx["suppress"]`: add a settlement id to drop its default bank line (use together with custom_lines for splits/merges)
- `ctx["dropped"]`: add entity ids to remove their rows from the recon view (also update `ctx["missing_of"][sid]`)
Keep truth consistent: every bank line's truth entities must sum to its amount, except where the corruption itself breaks that (document it).

## Deliverable shape
A module exporting `HELDOUT_CLASSES = {name: fn}` and `HELDOUT_PARAMS = {name: {...params, "per_settlement": p}}`. Do not edit anything outside `inject/heldout/`.
