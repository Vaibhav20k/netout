"""Injector: turns the clean ledger into the corrupted views a reconciler would really see.

Views (what the matcher is allowed to read):
  recon_rows : list of dicts   (Razorpay-side rows; may be missing ids, rows or fee detail)
  bank_lines : list of dicts   (bank credits; amount is the NET settlement credit)
Truth (matcher never reads it):
  truth[line_id] = {"entities": [...ids], "classes": [...injected names], "missing": [...ids dropped from view]}

The class list, probabilities and seed offsets live in inject/schema.json and are frozen.
Held-out classes are plugged in through `extra_classes` and never seen by the matcher author.
"""
import hashlib
import json
import os
import random
from datetime import date, timedelta

HERE = os.path.dirname(__file__)


def load_schema():
    with open(os.path.join(HERE, "schema.json"), encoding="utf-8") as f:
        return json.load(f)


# ---- seen-by-us corruption classes. Signature: fn(ctx, rng, p) ; mutate ctx in place. ----

def cls_missing_settlement_id(ctx, rng, p):
    for s in ctx["settlements"]:
        if rng.random() < p["per_settlement"]:
            for r in ctx["rows_by_settlement"][s.id]:
                r["settlement_id"] = None
                r["settlement_utr"] = None
                r["settled_at"] = None
            ctx["tag"](s.id, "missing_settlement_id")


def cls_missing_utr(ctx, rng, p):
    for s in ctx["settlements"]:
        if rng.random() < p["per_settlement"]:
            ctx["line_of"][s.id]["narration"] = "NEFT CR SETTLEMENT"
            ctx["line_of"][s.id]["utr"] = None
            ctx["tag"](s.id, "missing_utr")


def cls_paise_drift(ctx, rng, p):
    for s in ctx["settlements"]:
        if rng.random() < p["per_settlement"]:
            ctx["line_of"][s.id]["amount"] += rng.choice([-2, -1, 1, 2])
            ctx["tag"](s.id, "paise_drift")


def cls_date_shift(ctx, rng, p):
    for s in ctx["settlements"]:
        if rng.random() < p["per_settlement"]:
            line = ctx["line_of"][s.id]
            d = date.fromisoformat(line["date"]) + timedelta(days=rng.randint(1, p["max_days"]))
            line["date"] = d.isoformat()
            ctx["tag"](s.id, "date_shift")


def cls_fee_gst_bundled(ctx, rng, p):
    for s in ctx["settlements"]:
        if rng.random() < p["per_settlement"]:
            rows = ctx["rows_by_settlement"][s.id]
            total = 0
            for r in rows:
                if r["type"] == "payment":
                    total += r["fee"] + r["tax"]
                    r["fee"] = None
                    r["tax"] = None
            if total:
                adj = {"entity_id": "adj_" + hashlib.sha1(s.id.encode()).hexdigest()[:12], "type": "adjustment", "created_at": s.settled_on,
                       "amount": total, "fee": None, "tax": None, "settlement_id": rows[0]["settlement_id"],
                       "settlement_utr": rows[0]["settlement_utr"], "settled_at": rows[0]["settled_at"],
                       "payment_id": "", "net": None}
                ctx["extra_rows"].append(adj)
                ctx["truth_extra"].setdefault(s.id, []).append(adj["entity_id"])
                ctx["adj_net"][adj["entity_id"]] = -total
                ctx["tag"](s.id, "fee_gst_bundled")


def cls_missing_row(ctx, rng, p):
    for s in ctx["settlements"]:
        rows = ctx["rows_by_settlement"][s.id]
        if len(rows) > 1 and rng.random() < p["per_settlement"]:
            victim = rng.choice(rows)
            ctx["dropped"].add(victim["entity_id"])
            ctx["missing_of"].setdefault(s.id, []).append(victim["entity_id"])
            ctx["tag"](s.id, "missing_row")


def cls_duplicate_bank_line(ctx, rng, p):
    for s in ctx["settlements"]:
        if rng.random() < p["per_settlement"]:
            ctx["dup_of"].append(s.id)
            ctx["tag"](s.id, "duplicate_bank_line")


SEEN = {
    "missing_settlement_id": cls_missing_settlement_id,
    "missing_utr": cls_missing_utr,
    "paise_drift": cls_paise_drift,
    "date_shift": cls_date_shift,
    "fee_gst_bundled": cls_fee_gst_bundled,
    "missing_row": cls_missing_row,
    "duplicate_bank_line": cls_duplicate_bank_line,
}


def build_views(entities, settlements, seed, classes=None, extra_classes=None):
    """Return (views, truth). `classes` = {name: params}; defaults to schema.json."""
    schema = load_schema()
    classes = classes if classes is not None else schema["default_classes"]
    registry = dict(SEEN)
    registry.update(extra_classes or {})
    rng = random.Random(seed * 7919 + schema["seed_offset"])

    utr_of = {s.id: s.utr for s in settlements}
    settled_of = {s.id: s.settled_on for s in settlements}
    rows = []
    rows_by_settlement = {s.id: [] for s in settlements}
    for e in entities:
        r = {"entity_id": e.id, "type": e.kind, "created_at": e.event_date, "amount": e.amount,
             "fee": e.fee if e.kind == "payment" else 0, "tax": e.tax if e.kind == "payment" else 0,
             "settlement_id": e.settlement_id, "settlement_utr": utr_of[e.settlement_id],
             "settled_at": settled_of[e.settlement_id], "payment_id": e.parent}
        rows.append(r)
        rows_by_settlement[e.settlement_id].append(r)

    line_of = {}
    lines = []
    for s in settlements:
        line = {"line_id": f"bk_{s.id}", "date": s.settled_on, "amount": s.net,
                "narration": f"NEFT CR RAZORPAY SETTLEMENT {s.utr}", "utr": s.utr}
        line_of[s.id] = line
        lines.append(line)

    tags = {}
    ctx = {"settlements": settlements, "rows_by_settlement": rows_by_settlement, "line_of": line_of,
           "extra_rows": [], "truth_extra": {}, "adj_net": {}, "dropped": set(), "missing_of": {}, "dup_of": [], "custom_lines": [], "suppress": set(),
           "tag": lambda sid, name: tags.setdefault(sid, []).append(name)}

    for name, params in classes.items():
        registry[name](ctx, random.Random(rng.random()), params)

    final_rows = [r for r in rows if r["entity_id"] not in ctx["dropped"]] + ctx["extra_rows"]
    bank = [l for s in settlements for l in [line_of[s.id]] if s.id not in ctx["suppress"]]
    truth = {}
    for c in ctx["custom_lines"]:
        # {"line": {...bank line...}, "entities": [...], "classes": [...], "settlement_id": "..."}
        bank.append(c["line"])
        truth[c["line"]["line_id"]] = {"entities": list(c["entities"]), "classes": list(c["classes"]), "missing": [],
                                       "settlement_id": c.get("settlement_id", "")}
    for s in settlements:
        if s.id in ctx["suppress"]:
            continue
        ids = list(s.entity_ids) + ctx["truth_extra"].get(s.id, [])
        lid = line_of[s.id]["line_id"]
        truth[lid] = {"entities": ids, "classes": tags.get(s.id, []), "missing": ctx["missing_of"].get(s.id, []),
                      "settlement_id": s.id}
    for sid in ctx["dup_of"]:
        base = line_of[sid]
        dup = dict(base, line_id=base["line_id"] + "_dup")
        bank.append(dup)
        truth[dup["line_id"]] = {"entities": [], "classes": ["duplicate_bank_line"], "missing": [],
                                 "settlement_id": sid, "duplicate_of": base["line_id"]}
    views = {"recon_rows": final_rows, "bank_lines": sorted(bank, key=lambda x: (x["date"], x["line_id"]))}
    # net contribution table exposed to matchers: public Razorpay-side knowledge only (gross amount, fee, tax).
    return views, truth, ctx["adj_net"]

