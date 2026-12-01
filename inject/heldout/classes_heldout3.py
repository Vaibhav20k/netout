"""Held-out corruption classes, round 3 (written without sight of the matcher).

Exports HELDOUT3_CLASSES {name: fn} and HELDOUT3_PARAMS {name: params}.

Classes
-------
late_night_capture_shift  1-2 payment rows have created_at +1 day in the recon view (captured after midnight IST).
duplicate_refund_row      A refund is double-processed in the view: a phantom refund row with a new id is appended.
bank_tds_percent          Bank credits the net minus 0.1% / 0.2% (TDS-like withholding) instead of a flat charge.
neft_cutoff_batching      Bank posts the credit on the NEXT business day after cut-off, narration without UTR.

Shared conventions: classes run after the background classes. Selection is stratified: exactly
round(per_settlement * N) among eligible settlements. Eligibility always excludes settlements
that are suppressed (split/merge) or duplicated, and requires the default bank line to still
equal the clean settlement net where the class relies on that.
"""
import json
import os
from datetime import date, timedelta

from sim.generate import next_business_day

_HERE = os.path.dirname(__file__)
with open(os.path.join(_HERE, "..", "schema.json"), encoding="utf-8") as _f:
    _DEFAULTS = json.load(_f)["default_classes"]


def _net(row):
    t = row["type"]
    if t == "payment":
        return row["amount"] - (row["fee"] or 0) - (row["tax"] or 0)
    if t in ("refund", "dispute"):
        return -row["amount"]
    if t == "reversal":
        return row["amount"]
    return -row["amount"]  # adjustment


def _pick(ctx, rng, p, ok):
    cand = [s for s in ctx["settlements"] if ok(s)]
    rng.shuffle(cand)
    return cand[:int(round(p["per_settlement"] * len(ctx["settlements"])))]


def _live(ctx, s):
    return s.id not in ctx["suppress"] and s.id not in ctx["dup_of"]


# ---------------------------------------------------------------------------------------
def cls_late_night_capture_shift(ctx, rng, p):
    """Payments captured late at night are stamped with the NEXT calendar day in the recon view.

    Eligible: live settlement with >=1 payment row still present in the view. For the chosen
    settlement, 1 or 2 payment rows (random, at most the number of payments) get created_at
    moved +1 day (ISO date). Nothing else changes: ids, amounts, settlement fields, bank line.
    The settlement cycle a T+2 rule would predict from created_at is therefore off for these rows.
    TRUTH: unchanged (entities = the settlement's entities, amount consistent). classes includes
    "late_night_capture_shift".
    """
    def ok(s):
        return _live(ctx, s) and any(r["type"] == "payment" for r in ctx["rows_by_settlement"][s.id])
    for s in _pick(ctx, rng, p, ok):
        pays = [r for r in ctx["rows_by_settlement"][s.id] if r["type"] == "payment"]
        rng.shuffle(pays)
        for r in pays[:rng.choice([1, 2])]:
            r["created_at"] = (date.fromisoformat(r["created_at"]) + timedelta(days=1)).isoformat()
        ctx["tag"](s.id, "late_night_capture_shift")


# ---------------------------------------------------------------------------------------
def cls_duplicate_refund_row(ctx, rng, p):
    """A refund processed twice in the view: a phantom duplicate refund row is appended.

    Eligible: live settlement whose view still holds a refund row. One refund R is chosen; the
    phantom has entity_id "<R id>_dup" style new id ("rfnd_dup_<R id>"), same type, amount,
    payment_id and created_at as R (created_at +1 day 30% of the time). With prob 0.7 it carries
    the same settlement_id / settlement_utr / settled_at as R (so it looks attached); otherwise
    those three fields are None.
    TRUTH: the phantom is in NO truth line (not in any settlement, not in `entities`, not in
    `missing`). Bank amount and truth entities stay consistent; a matcher that attaches the
    phantom would be off by the refund amount. classes includes "duplicate_refund_row".
    """
    def ok(s):
        return _live(ctx, s) and any(r["type"] == "refund" for r in ctx["rows_by_settlement"][s.id])
    for s in _pick(ctx, rng, p, ok):
        refs = [r for r in ctx["rows_by_settlement"][s.id] if r["type"] == "refund"]
        r = rng.choice(refs)
        ph = dict(r, entity_id=f"rfnd_dup_{r['entity_id']}")
        if rng.random() < 0.3:
            ph["created_at"] = (date.fromisoformat(r["created_at"]) + timedelta(days=1)).isoformat()
        if rng.random() >= 0.7:
            ph["settlement_id"] = None
            ph["settlement_utr"] = None
            ph["settled_at"] = None
        ctx["extra_rows"].append(ph)
        ctx["tag"](s.id, "duplicate_refund_row")


# ---------------------------------------------------------------------------------------
def cls_bank_tds_percent(ctx, rng, p):
    """Bank credit is net of a TDS-like percentage withholding (0.1% or 0.2% of the net, rounded).

    Eligible: live settlement whose default line amount still equals s.net and s.net >= 10000.
    line amount -= max(1, round(rate * s.net)), rate uniform in {0.001, 0.002}. Only the bank
    amount changes.
    TRUTH-BREAKING BY DESIGN: truth entities are the full settlement, whose net exceeds the bank
    amount by round(rate*net) paise (0.1%-0.2% of the net, proportional, NOT flat). classes
    includes "bank_tds_percent".
    """
    def ok(s):
        return _live(ctx, s) and ctx["line_of"][s.id]["amount"] == s.net and s.net >= 10000
    for s in _pick(ctx, rng, p, ok):
        rate = rng.choice([0.001, 0.002])
        ctx["line_of"][s.id]["amount"] -= max(1, int(round(rate * s.net)))
        ctx["tag"](s.id, "bank_tds_percent")


# ---------------------------------------------------------------------------------------
def cls_neft_cutoff_batching(ctx, rng, p):
    """Credit lands after the NEFT cut-off: bank date = next business day, narration has no UTR.

    Eligible: live settlement whose default line date still equals settled_on and has a UTR.
    Line date becomes next_business_day(settled_on + 1 day); utr = None; narration is a batch
    text ("NEFT CR BATCH <n> RAZORPAY SETTLEMENT") with no UTR. Amount unchanged; recon rows keep
    their UTR and settled_at.
    TRUTH: unchanged (entities = the settlement's entities, amount consistent). classes
    includes "neft_cutoff_batching".
    """
    def ok(s):
        ln = ctx["line_of"][s.id]
        return _live(ctx, s) and ln["date"] == s.settled_on and ln["utr"]
    for s in _pick(ctx, rng, p, ok):
        ln = ctx["line_of"][s.id]
        d = next_business_day(date.fromisoformat(ln["date"]) + timedelta(days=1))
        ln["date"] = d.isoformat()
        ln["utr"] = None
        ln["narration"] = f"NEFT CR BATCH {rng.randint(1, 9):02d} RAZORPAY SETTLEMENT"
        ctx["tag"](s.id, "neft_cutoff_batching")


HELDOUT3_CLASSES = {
    "late_night_capture_shift": cls_late_night_capture_shift,
    "duplicate_refund_row": cls_duplicate_refund_row,
    "bank_tds_percent": cls_bank_tds_percent,
    "neft_cutoff_batching": cls_neft_cutoff_batching,
}

# Mild background: seven seen classes, default params copied then thinned; then the four new classes.
HELDOUT3_PARAMS = {name: dict(params) for name, params in _DEFAULTS.items()}
for _k, _v in {"missing_utr": 0.05, "paise_drift": 0.03, "fee_gst_bundled": 0.04,
               "missing_row": 0.03, "duplicate_bank_line": 0.03, "date_shift": 0.06,
               "missing_settlement_id": 0.05}.items():
    if _k in HELDOUT3_PARAMS:
        HELDOUT3_PARAMS[_k]["per_settlement"] = _v
HELDOUT3_PARAMS.update({
    "late_night_capture_shift": {"per_settlement": 0.12},
    "duplicate_refund_row": {"per_settlement": 0.12},
    "bank_tds_percent": {"per_settlement": 0.12},
    "neft_cutoff_batching": {"per_settlement": 0.12},
})
