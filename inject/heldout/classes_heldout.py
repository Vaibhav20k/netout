"""Held-out corruption classes (written without sight of the matcher).

Exports HELDOUT_CLASSES {name: fn} and HELDOUT_PARAMS {name: params}.

Classes
-------
split_partial_credit   One settlement is credited as TWO bank lines (entity partition).
merged_consecutive     Two consecutive settlements are credited as ONE bank line.
bank_flat_charge       Bank deducts a flat Rs 5.90 / Rs 11.80 charge from the credit (truth-breaking).
garbled_utr            UTR in the bank line is truncated / lower-cased+spaced / OCR-confused.

(merged_consecutive tolerates fee_gst_bundled; its truth then includes the adjustment ids.)
Shared conventions: the classes run after the background classes, so each one first checks
that the settlement is "clean enough" (not already suppressed, no dropped rows, no bundled
fee adjustment, not duplicated). Existing line-level noise (date_shift, missing_utr) is inherited by
the custom lines and recorded in their truth classes; paise_drift settlements are skipped by
split/merge so that those truth lines stay honest.
"""
import json
import os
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


def _clean(ctx, s, allow_extra=False):
    """Settlement eligible for a line-rewriting class? Returns (ok)."""
    sid = s.id
    if sid in ctx["suppress"] or sid in ctx["dup_of"]:
        return False
    if ctx["missing_of"].get(sid):
        return False
    if ctx["truth_extra"].get(sid) and not allow_extra:
        return False
    if ctx["line_of"][sid]["amount"] != s.net:  # paise_drift or bank charge already applied
        return False
    rows = ctx["rows_by_settlement"][sid]
    if not rows or sum(_net(r) for r in rows) != s.net:
        return False
    return True


def _extra_ids(ctx, s):
    return list(ctx["truth_extra"].get(s.id, []))


def _inherited(ctx, s):
    """Names of line/row-level noise already on this settlement, for honest truth class lists."""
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


def _pick(ctx, rng, p, ok):
    """Stratified selection: exactly round(per_settlement * N) settlements among the eligible ones
    (lower variance than per-settlement Bernoulli draws; the rate is still per_settlement)."""
    cand = [s for s in ctx["settlements"] if ok(s)]
    rng.shuffle(cand)
    return cand[:int(round(p["per_settlement"] * len(ctx["settlements"])))]


def _mk_utr(rng):
    import string
    return "".join(rng.choices(string.ascii_uppercase + string.digits, k=16))


# ---------------------------------------------------------------------------------------
def cls_split_partial_credit(ctx, rng, p):
    """Settlement credited as two partial bank lines (e.g. bank splits a large NEFT/RTGS).

    Entities of the settlement are partitioned into two non-empty groups A and B, both with a
    positive net. Line 1 = sum(A) on the original date/UTR, line 2 = sum(B) one to two calendar
    days later, carrying the SAME UTR 50% of the time and a fresh UTR otherwise. The original
    default line is suppressed.
    TRUTH: each custom line's `entities` is exactly its group; sum of group nets equals that
    line's amount (consistent). Both lines carry settlement_id = the original settlement.
    classes = ["split_partial_credit"] + inherited noise (date_shift / missing_utr / missing_settlement_id).
    """
    for s in _pick(ctx, rng, p, lambda s: _clean(ctx, s)):
        rows = ctx["rows_by_settlement"][s.id]
        if len(rows) < 2:
            continue
        net = {r["entity_id"]: _net(r) for r in rows}
        ids = list(net)
        part = None
        for _ in range(30):
            rng.shuffle(ids)
            k = rng.randint(max(1, len(ids) // 4), max(1, (3 * len(ids)) // 4))
            a, b = ids[:k], ids[k:]
            if a and b and sum(net[i] for i in a) > 0 and sum(net[i] for i in b) > 0:
                part = (list(a), list(b))
                break
        if part is None:
            continue
        a, b = part
        base = ctx["line_of"][s.id]
        d1 = date.fromisoformat(base["date"])
        d2 = d1 + timedelta(days=rng.randint(1, 2))
        utr2 = base["utr"] if rng.random() < 0.5 else _mk_utr(rng)
        if base["utr"] is None:
            utr2 = None
        l1 = dict(base, line_id=f"bk_{s.id}_p1", amount=sum(net[i] for i in a))
        l2 = dict(base, line_id=f"bk_{s.id}_p2", amount=sum(net[i] for i in b), date=d2.isoformat(), utr=utr2)
        if utr2 is not None:
            l2["narration"] = f"NEFT CR RAZORPAY SETTLEMENT {utr2}"
        classes = ["split_partial_credit"] + _inherited(ctx, s)
        ctx["suppress"].add(s.id)
        ctx["custom_lines"].append({"line": l1, "entities": a, "classes": list(classes), "settlement_id": s.id})
        ctx["custom_lines"].append({"line": l2, "entities": b, "classes": list(classes), "settlement_id": s.id})
        ctx["tag"](s.id, "split_partial_credit")


# ---------------------------------------------------------------------------------------
def cls_merged_consecutive(ctx, rng, p):
    """Two consecutive settlements (adjacent in settlement order) credited as ONE bank line.

    Amount = net(first) + net(second). The line takes the date, UTR and narration of the LATER
    settlement (as banks batch into the later cycle). Both default lines are suppressed; recon
    rows of both settlements keep their own ids/UTRs.
    TRUTH: entities = union of both settlements' entities; settlement_id = the later settlement's
    id; sum of net equals the credit (consistent). classes = ["merged_consecutive"] + noise
    inherited from the later line.
    """
    ss = ctx["settlements"]
    pairs = [i for i in range(len(ss) - 1) if _clean(ctx, ss[i], True) and _clean(ctx, ss[i + 1], True)]
    rng.shuffle(pairs)
    quota = int(round(p["per_settlement"] * len(ss)))
    used = set()
    for i in pairs:
        if quota <= 0:
            break
        if i in used or i + 1 in used:
            continue
        used.update((i, i + 1))
        quota -= 1
        a, b = ss[i], ss[i + 1]
        lb = ctx["line_of"][b.id]
        line = dict(lb, line_id=f"bk_{b.id}_merged", amount=a.net + b.net)
        classes = ["merged_consecutive"] + _inherited(ctx, b)
        ctx["suppress"].add(a.id)
        ctx["suppress"].add(b.id)
        ctx["custom_lines"].append({"line": line, "entities": list(a.entity_ids) + _extra_ids(ctx, a)
                                    + list(b.entity_ids) + _extra_ids(ctx, b),
                                    "classes": classes, "settlement_id": b.id})
        ctx["tag"](a.id, "merged_consecutive")
        ctx["tag"](b.id, "merged_consecutive")


# ---------------------------------------------------------------------------------------
def cls_bank_flat_charge(ctx, rng, p):
    """Receiving bank deducts a flat service charge (Rs 5.90 = 590 paise, or Rs 11.80 = 1180
    paise, i.e. 5/10 + 18% GST) from the credit, so the bank amount is net of the bank's fee.

    TRUTH-BREAKING BY DESIGN: the truth entities remain the full settlement, whose net exceeds
    the bank amount by exactly 590 or 1180 paise. classes includes "bank_flat_charge". Settlements
    already consumed by split/merge are skipped.
    """
    for s in _pick(ctx, rng, p, lambda s: s.id not in ctx["suppress"] and s.id not in ctx["dup_of"]):
        line = ctx["line_of"][s.id]
        fee = rng.choice([590, 1180])
        if line["amount"] - fee <= 0:
            continue
        line["amount"] -= fee
        ctx["tag"](s.id, "bank_flat_charge")


# ---------------------------------------------------------------------------------------
_OCR = {"O": "0", "0": "O", "I": "1", "1": "I", "B": "8", "8": "B", "S": "5", "5": "S", "Z": "2", "2": "Z"}


def _garble(rng, u):
    mode = rng.choice(["trunc10", "spaced_lower", "ocr"])
    if mode == "ocr":
        idx = [i for i, c in enumerate(u) if c in _OCR]
        if idx:
            forced = rng.choice(idx)
            return "".join((_OCR[c] if (c in _OCR and (rng.random() < 0.5 or i == forced)) else c)
                           for i, c in enumerate(u))
        mode = "trunc10"
    if mode == "trunc10":
        return u[:10]
    low = u.lower()
    return " ".join(low[i:i + 4] for i in range(0, len(low), 4))


def cls_garbled_utr(ctx, rng, p):
    """UTR on the bank side is mangled (narration and utr field both), recon rows stay intact.

    Modes (uniform): trunc10 = first 10 chars only; spaced_lower = lowercase with a space every
    4 chars; ocr = visually-confusable characters swapped (O/0, I/1, B/8, S/5, Z/2) at each
    position with prob 0.5, at least one swap forced.
    Applies to default lines and to the custom lines made by split/merge (so run it after them).
    Lines without a UTR are skipped.
    TRUTH: unchanged (amount/entities consistent). classes includes "garbled_utr" (custom lines
    get it appended to their truth classes).
    """
    targets = [("d", x) for x in ctx["settlements"]
               if x.id not in ctx["suppress"] and x.id not in ctx["dup_of"] and ctx["line_of"][x.id]["utr"]]
    targets += [("c", c) for c in ctx["custom_lines"] if c["line"]["utr"]]
    rng.shuffle(targets)
    for kind, x in targets[:int(round(p["per_settlement"] * len(ctx["settlements"])))]:
        line = ctx["line_of"][x.id] if kind == "d" else x["line"]
        new = _garble(rng, line["utr"])
        line["utr"] = new
        line["narration"] = f"NEFT CR RAZORPAY SETTLEMENT {new}"
        if kind == "d":
            ctx["tag"](x.id, "garbled_utr")
        else:
            x["classes"].append("garbled_utr")


HELDOUT_CLASSES = {
    "split_partial_credit": cls_split_partial_credit,
    "merged_consecutive": cls_merged_consecutive,
    "bank_flat_charge": cls_bank_flat_charge,
    "garbled_utr": cls_garbled_utr,
}

# Background noise = the seven seen classes with schema.json default params (copied), then the new ones.
HELDOUT_PARAMS = {name: dict(params) for name, params in _DEFAULTS.items()}
# mild background: default params copied above, then thinned for the classes that would otherwise
# starve the new classes of eligible settlements.
for _k, _v in {"missing_utr": 0.10, "paise_drift": 0.04, "fee_gst_bundled": 0.06,
               "missing_row": 0.04, "duplicate_bank_line": 0.03}.items():
    HELDOUT_PARAMS[_k]["per_settlement"] = _v
HELDOUT_PARAMS.update({
    "split_partial_credit": {"per_settlement": 0.15},
    "merged_consecutive": {"per_settlement": 0.15},
    "garbled_utr": {"per_settlement": 0.15},   # after split/merge: also garbles their custom lines
    "bank_flat_charge": {"per_settlement": 0.15},
})
