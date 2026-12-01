"""Held-out corruption classes, round 2 (written without sight of the matcher).

Exports HELDOUT2_CLASSES {name: fn} and HELDOUT2_PARAMS {name: params}.

Classes
-------
misposted_utr             Bank narration/utr carries the UTR of a DIFFERENT settlement; amount is right.
refund_rounded_view       Refund rows in the recon view are rounded to whole rupees (bank is exact).
misfiled_next_settlement  One refund/dispute/reversal row is filed under the NEXT settlement's id/utr in the view.
instant_settlement        A large payment is credited on its own (instant settlement, Rs 23 fee deducted).

Shared conventions: classes run after the background classes and each checks that the settlement is
"clean enough" (not suppressed/duplicated, no dropped rows, amount not already drifted). Selection is
stratified: exactly round(per_settlement * N) among eligible settlements.
"""
import json
import os
import string
from datetime import date, timedelta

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


def _clean(ctx, s):
    sid = s.id
    if sid in ctx["suppress"] or sid in ctx["dup_of"]:
        return False
    if ctx["missing_of"].get(sid):
        return False
    if ctx["line_of"][sid]["amount"] != s.net:
        return False
    rows = ctx["rows_by_settlement"][sid]
    return bool(rows) and sum(_net(r) for r in rows) == s.net


def _pick(ctx, rng, p, ok):
    cand = [s for s in ctx["settlements"] if ok(s)]
    rng.shuffle(cand)
    return cand[:int(round(p["per_settlement"] * len(ctx["settlements"])))]


def _inherited(ctx, s):
    line = ctx["line_of"][s.id]
    out = []
    if line["date"] != s.settled_on:
        out.append("date_shift")
    if line["utr"] is None:
        out.append("missing_utr")
    rows = ctx["rows_by_settlement"][s.id]
    if rows and rows[0]["settlement_id"] is None:
        out.append("missing_settlement_id")
    return out


# ---------------------------------------------------------------------------------------
def cls_misposted_utr(ctx, rng, p):
    """The bank line for a settlement carries the UTR of ANOTHER settlement (copy-paste / misposting).

    Eligible: default line not suppressed/duplicated, has a UTR. The other settlement is drawn
    uniformly from the settlements within +/-4 positions (excluding itself). Both `utr` and
    `narration` of the bank line are replaced; recon rows and amount/date are untouched, so the
    UTR now points at a different, real settlement.
    TRUTH: unchanged (entities = this settlement's entities, amount consistent). The line's
    classes include "misposted_utr".
    """
    ss = ctx["settlements"]
    idx = {s.id: i for i, s in enumerate(ss)}
    for s in _pick(ctx, rng, p, lambda s: s.id not in ctx["suppress"] and s.id not in ctx["dup_of"]
                   and ctx["line_of"][s.id]["utr"]):
        i = idx[s.id]
        nb = [ss[j] for j in range(max(0, i - 4), min(len(ss), i + 5)) if j != i and ss[j].utr != s.utr]
        if not nb:
            continue
        other = rng.choice(nb)
        line = ctx["line_of"][s.id]
        line["utr"] = other.utr
        line["narration"] = f"NEFT CR RAZORPAY SETTLEMENT {other.utr}"
        ctx["tag"](s.id, "misposted_utr")


# ---------------------------------------------------------------------------------------
def cls_refund_rounded_view(ctx, rng, p):
    """Refund rows in the recon view show amounts rounded (half-up) to whole rupees.

    Eligible: clean settlements with >=1 refund whose amount is not a multiple of 100 paise.
    Every such refund row of the chosen settlement gets amount = round-half-up to 100 paise.
    The bank credit is the TRUE amount.
    TRUTH-BREAKING IN THE VIEW BY DESIGN: truth entities are the full settlement; sum of view-row
    nets differs from the bank amount by the total rounding error (per refund in (-50, +50] paise,
    sign: view refund larger => view net smaller). classes includes "refund_rounded_view".
    """
    def ok(s):
        return _clean(ctx, s) and any(r["type"] == "refund" and r["amount"] % 100
                                      for r in ctx["rows_by_settlement"][s.id])
    for s in _pick(ctx, rng, p, ok):
        for r in ctx["rows_by_settlement"][s.id]:
            if r["type"] == "refund" and r["amount"] % 100:
                r["amount"] = ((r["amount"] + 50) // 100) * 100
        ctx["tag"](s.id, "refund_rounded_view")


# ---------------------------------------------------------------------------------------
def cls_misfiled_next_settlement(ctx, rng, p):
    """One refund/dispute/reversal row is filed under the NEXT settlement in the recon view.

    Eligible: a clean-ish settlement (not suppressed/duplicated) that is not the last, whose rows
    include a refund/dispute/reversal with a non-null settlement_id. One such row (random) has
    settlement_id, settlement_utr and settled_at overwritten with those of the next settlement
    (in settlement order). Amounts, entity ids and the bank line are untouched.
    TRUTH: unchanged; the entity still belongs to the settlement it was netted in (the bank credit
    still includes it). Consistent. classes includes "misfiled_next_settlement" on the original
    settlement's line.
    """
    ss = ctx["settlements"]
    idx = {s.id: i for i, s in enumerate(ss)}

    def ok(s):
        if s.id in ctx["suppress"] or s.id in ctx["dup_of"] or idx[s.id] == len(ss) - 1:
            return False
        return any(r["type"] in ("refund", "dispute", "reversal") and r["settlement_id"] == s.id
                   for r in ctx["rows_by_settlement"][s.id])
    for s in _pick(ctx, rng, p, ok):
        cands = [r for r in ctx["rows_by_settlement"][s.id]
                 if r["type"] in ("refund", "dispute", "reversal") and r["settlement_id"] == s.id]
        r = rng.choice(cands)
        nxt = ss[idx[s.id] + 1]
        r["settlement_id"] = nxt.id
        r["settlement_utr"] = nxt.utr
        r["settled_at"] = nxt.settled_on
        ctx["tag"](s.id, "misfiled_next_settlement")


# ---------------------------------------------------------------------------------------
def cls_instant_settlement(ctx, rng, p):
    """A single large payment is settled instantly: its own bank line, minus a flat Rs 23 fee.

    Eligible: clean settlement without a bundled adjustment, rows with non-null settlement_id,
    >=2 rows, whose largest payment has amount >= 100000 paise (Rs 1000), such that both the
    instant credit and the remainder are positive. The settlement's default line is suppressed and
    replaced by two custom lines:
      * remainder line "bk_<sid>_rem": amount = s.net - net(P), date/utr/narration of the original
        line (inherits date_shift/missing_utr), entities = all of the settlement's entities except P;
      * instant line "bk_<sid>_inst": amount = net(P) - 2300, date = P.created_at (capture day),
        fresh UTR/narration; entities = [P]; settlement_id = "inst_<P id>".
    The recon row of P is rewritten in the view to settlement_id "inst_<P id>", that new UTR and
    settled_at = capture day.
    TRUTH: remainder line is consistent (sum nets = amount). Instant line is TRUTH-BREAKING BY
    DESIGN by exactly 2300 paise (net(P) - 2300 = bank amount). Both lines have classes
    ["instant_settlement"] (+ inherited noise on the remainder).
    """
    def ok(s):
        if not _clean(ctx, s) or ctx["truth_extra"].get(s.id):
            return False
        rows = ctx["rows_by_settlement"][s.id]
        if len(rows) < 2 or rows[0]["settlement_id"] is None:
            return False
        pays = [r for r in rows if r["type"] == "payment" and r["amount"] >= 100000]
        if not pays:
            return False
        big = max(pays, key=lambda r: r["amount"])
        return _net(big) - 2300 > 0 and s.net - _net(big) > 0
    for s in _pick(ctx, rng, p, ok):
        rows = ctx["rows_by_settlement"][s.id]
        big = max((r for r in rows if r["type"] == "payment" and r["amount"] >= 100000),
                  key=lambda r: r["amount"])
        pn = _net(big)
        base = ctx["line_of"][s.id]
        classes = ["instant_settlement"] + _inherited(ctx, s)
        utr = "".join(rng.choices(string.ascii_uppercase + string.digits, k=16))
        inst_sid = f"inst_{big['entity_id']}"
        cap = big["created_at"]
        rem = dict(base, line_id=f"bk_{s.id}_rem", amount=s.net - pn)
        inst = {"line_id": f"bk_{s.id}_inst", "date": cap, "amount": pn - 2300,
                "narration": f"IMPS CR RAZORPAY INSTANT SETTLEMENT {utr}", "utr": utr}
        ctx["suppress"].add(s.id)
        ctx["custom_lines"].append({"line": rem, "entities": [r["entity_id"] for r in rows if r is not big],
                                    "classes": classes, "settlement_id": s.id})
        ctx["custom_lines"].append({"line": inst, "entities": [big["entity_id"]],
                                    "classes": ["instant_settlement"], "settlement_id": inst_sid})
        big["settlement_id"] = inst_sid
        big["settlement_utr"] = utr
        big["settled_at"] = cap
        ctx["tag"](s.id, "instant_settlement")


HELDOUT2_CLASSES = {
    "misposted_utr": cls_misposted_utr,
    "refund_rounded_view": cls_refund_rounded_view,
    "misfiled_next_settlement": cls_misfiled_next_settlement,
    "instant_settlement": cls_instant_settlement,
}

# Mild background: seven seen classes, default params copied then thinned; then the four new classes.
HELDOUT2_PARAMS = {name: dict(params) for name, params in _DEFAULTS.items()}
for _k, _v in {"missing_utr": 0.05, "paise_drift": 0.03, "fee_gst_bundled": 0.04,
               "missing_row": 0.03, "duplicate_bank_line": 0.03, "date_shift": 0.06,
               "missing_settlement_id": 0.05}.items():
    if _k in HELDOUT2_PARAMS:
        HELDOUT2_PARAMS[_k]["per_settlement"] = _v
HELDOUT2_PARAMS.update({
    "refund_rounded_view": {"per_settlement": 0.12},
    "misfiled_next_settlement": {"per_settlement": 0.12},
    "instant_settlement": {"per_settlement": 0.12},
    "misposted_utr": {"per_settlement": 0.12},
})
