"""
Held-out corruption classes for the payment-settlement reconciler.

Written blind to the matcher. Each class models a failure a merchant's finance
team in India actually meets when tying a payment-gateway settlement report
to the bank statement. See README.md in this folder for the accounting
rationale behind each class.

Contract (FROZEN, see task spec): every class is fn(ctx, rng, params) and
mutates ctx in place. Money is integer paise.

Two kinds of class:

* in-place: edit ctx["line_of"][sid] (amount, date, utr, narration) and/or
  append extra lines with empty truth. They never suppress a default line.
* structural: suppress the default line and re-emit the settlement as one or
  more custom lines with explicit truth (splits, carry-forwards). They only
  act on settlements no other class has touched, so an earlier in-place edit
  is never silently lost with a suppressed line.

Truth-sum breaks (line amount != sum of its truth entities) are deliberate in
exactly these classes and are documented in their docstrings:
tds_194o_withheld, gst_aggregate_rounding, duplicate_credit_reversed.
"""

from __future__ import annotations

import datetime as _dt
from itertools import takewhile

# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

_DEBIT_TYPES = ("refund", "dispute", "adjustment")


def _to_date(x):
    if isinstance(x, _dt.datetime):
        return x.date()
    if isinstance(x, _dt.date):
        return x
    return _dt.date.fromisoformat(str(x)[:10])


def _like(orig, d):
    """Return date d in the same representation as orig (date/datetime/str)."""
    if isinstance(orig, _dt.datetime):
        return _dt.datetime.combine(d, orig.time(), orig.tzinfo)
    if isinstance(orig, _dt.date):
        return d
    s = str(orig)
    return d.isoformat() + s[10:]


def _holidays(ctx):
    raw = ctx.get("holidays") or ()
    out = set()
    for h in raw:
        try:
            out.add(_to_date(h))
        except (TypeError, ValueError):
            pass
    return out


def _is_business_day(d, holidays):
    if d.weekday() == 6:  # Sunday
        return False
    if d.weekday() == 5 and ((d.day - 1) // 7 + 1) in (2, 4):  # 2nd/4th Sat
        return False
    return d not in holidays


def _add_business_days(d, n, holidays):
    while n > 0:
        d = d + _dt.timedelta(days=1)
        if _is_business_day(d, holidays):
            n -= 1
    return d


def _net(row):
    t = row.get("type")
    a = int(row.get("amount") or 0)
    if t == "payment":
        return a - int(row.get("fee") or 0) - int(row.get("tax") or 0)
    if t == "reversal":
        return a
    return -a  # refund, dispute, adjustment


def _round_half_up(num, den):
    """Integer round-half-up of num/den for num >= 0, den > 0."""
    return (2 * num + den) // (2 * den)


def _add_to(container, item):
    if hasattr(container, "add"):
        container.add(item)
    else:
        if item not in container:
            container.append(item)


def _in(container, item):
    try:
        return item in container
    except TypeError:
        return False


def _registry(ctx):
    return ctx.setdefault("_heldout_touched", {})


def _claim(ctx, sid, name):
    _registry(ctx).setdefault(sid, []).append(name)
    ctx["tag"](sid, name)


def _tagged_elsewhere(ctx, sid):
    """Best effort: was this settlement corrupted by a built-in class?"""
    for key in ("tags", "classes_of", "tagged", "classes_by_settlement"):
        store = ctx.get(key)
        if store is None:
            continue
        try:
            if store.get(sid) if hasattr(store, "get") else sid in store:
                return True
        except TypeError:
            continue
    return False


def _has_missing(ctx, sid):
    mo = ctx.get("missing_of") or {}
    return bool(mo.get(sid)) if hasattr(mo, "get") else False


def _dropped(ctx):
    return ctx.get("dropped") or set()


def _live_rows(ctx, sid):
    dropped = _dropped(ctx)
    return [r for r in ctx["rows_by_settlement"].get(sid, [])
            if not _in(dropped, r["entity_id"])]


def _can_edit_line(ctx, sid):
    return (sid in ctx["line_of"]) and not _in(ctx["suppress"], sid)


def _free_for_structural(ctx, sid):
    return (_can_edit_line(ctx, sid)
            and sid not in _registry(ctx)
            and not _tagged_elsewhere(ctx, sid)
            and not _has_missing(ctx, sid))


def _all_line_ids(ctx):
    ids = {ln.get("line_id") for ln in ctx["line_of"].values()}
    ids.update(c["line"]["line_id"] for c in ctx["custom_lines"])
    return ids


def _new_line_id(ctx, base, suffix):
    ids = _all_line_ids(ctx)
    cand = f"{base}-{suffix}"
    i = 2
    while cand in ids:
        cand = f"{base}-{suffix}{i}"
        i += 1
    return cand


def _new_utr(rng, like):
    """Fresh UTR shaped like an existing one (NEFT 16, RTGS 22, IMPS RRN 12)."""
    like = str(like or "") or "XXXXN00000000000"
    prefix = "".join(takewhile(str.isalpha, like))[:5]
    body = like[len(prefix):]
    out = []
    for ch in body:
        if ch.isdigit():
            out.append(str(rng.randint(0, 9)))
        elif ch.isalpha():
            out.append(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ"))
        else:
            out.append(ch)
    new = prefix + "".join(out)
    return new if new != like else _new_utr(rng, like)


def _pick(rng, p):
    return rng.random() < p


def _settlement_order(ctx):
    return sorted(ctx["settlements"], key=lambda s: (_to_date(s.settled_on), s.id))


def _emit(ctx, sid, line, entities, classes):
    ctx["custom_lines"].append({
        "line": line,
        "entities": list(entities),
        "classes": list(classes),
        "settlement_id": sid,
    })


def _clone_line(base, **over):
    ln = {k: base.get(k) for k in ("line_id", "date", "amount", "narration", "utr")}
    ln.update(over)
    return ln


# --------------------------------------------------------------------------
# in-place classes
# --------------------------------------------------------------------------

def cls_tds_194o_withheld(ctx, rng, params):
    """Marketplace operator deducts TDS u/s 194-O before paying out.

    Rate is 0.1% of gross sales (1% before 1 Oct 2024; that legacy rate can
    be set via params["rate_bp"]=100). Base = gross payments minus refunds in
    the settlement. TDS is rounded to the nearest rupee (s.288B).

    TRUTH BREAK: the bank line is short of its truth entities by the TDS. The
    TDS is not an entity; the merchant claims it via Form 26AS, not the bank.
    """
    name = "tds_194o_withheld"
    p = params.get("per_settlement", 0.05)
    rate_bp = params.get("rate_bp", 10)  # basis points; 10 bp = 0.1%
    for s in ctx["settlements"]:
        if not _can_edit_line(ctx, s.id) or not _pick(rng, p):
            continue
        rows = ctx["rows_by_settlement"].get(s.id, [])
        base = sum(int(r["amount"]) for r in rows if r["type"] == "payment")
        base -= sum(int(r["amount"]) for r in rows if r["type"] == "refund")
        line = ctx["line_of"][s.id]
        if base <= 0:
            continue
        tds = _round_half_up(base * rate_bp, 10000 * 100) * 100  # to rupee
        # no payout to withhold from (or TDS would turn the credit negative)
        if tds <= 0 or int(line["amount"]) - tds <= 0:
            continue
        line["amount"] = int(line["amount"]) - tds
        if params.get("annotate_narration", 0.5) > rng.random():
            line["narration"] = f"{line.get('narration') or ''} LESS TDS194O".strip()
        _claim(ctx, s.id, name)


def cls_gst_aggregate_rounding(ctx, rng, params):
    """Gateway computes 18% GST once on the settlement's total fee (as on its
    tax invoice) instead of per transaction, and optionally rounds the payout
    to the whole rupee. Recon rows still carry per-row tax.

    TRUTH BREAK: line amount differs from the truth sum by a few paise
    (aggregate rounding) or up to +/-50 paise (rupee round-off).
    """
    name = "gst_aggregate_rounding"
    p = params.get("per_settlement", 0.06)
    p_rupee = params.get("p_rupee_round", 0.5)
    for s in ctx["settlements"]:
        if not _can_edit_line(ctx, s.id) or not _pick(rng, p):
            continue
        rows = ctx["rows_by_settlement"].get(s.id, [])
        pays = [r for r in rows if r["type"] == "payment"]
        if not pays:
            continue
        fee_total = sum(int(r.get("fee") or 0) for r in pays)
        row_tax = sum(int(r.get("tax") or 0) for r in pays)
        agg_tax = _round_half_up(fee_total * 18, 100)
        line = ctx["line_of"][s.id]
        old = int(line["amount"])
        new = old + (row_tax - agg_tax)
        if _pick(rng, p_rupee) or new == old:
            new = _round_half_up(new, 100) * 100 if new >= 0 else -(_round_half_up(-new, 100) * 100)
        if new == old:
            continue
        line["amount"] = new
        _claim(ctx, s.id, name)


def cls_utr_narration_mangle(ctx, rng, params):
    """Bank statement does not carry the UTR the way the gateway reports it.

    Modes (chosen per settlement):
    * in_narration: structured UTR column is blank, UTR is embedded in a
      core-banking narration "NEFT CR-<IFSC>-<REMITTER>-<UTR>".
    * truncated: 22-char RTGS UTR cut to 16 by a legacy CBS field, or a
      16-char NEFT UTR cut to its last 12 in an MT940 export.
    * narration_cut: UTR column blank and the narration is clipped at the
      bank's printed width (~40 chars), so the UTR is partly or wholly lost.
    Amounts and truth are unchanged.
    """
    name = "utr_narration_mangle"
    p = params.get("per_settlement", 0.08)
    modes = params.get("modes", {"in_narration": 0.5, "truncated": 0.3, "narration_cut": 0.2})
    remitter = params.get("remitter", "PGPAY PAYOUTS NODAL")
    width = params.get("narration_width", 40)
    keys, weights = list(modes), list(modes.values())
    for s in ctx["settlements"]:
        if not _can_edit_line(ctx, s.id) or not _pick(rng, p):
            continue
        line = ctx["line_of"][s.id]
        utr = str(line.get("utr") or s.utr or "")
        if not utr:
            continue
        mode = rng.choices(keys, weights)[0]
        ifsc = f"{utr[:4] if utr[:4].isalpha() else 'UTIB'}0{rng.randint(0, 999999):06d}"
        if mode == "in_narration":
            line["utr"] = ""
            line["narration"] = f"NEFT CR-{ifsc}-{remitter}-{utr}"
        elif mode == "truncated":
            line["utr"] = utr[:16] if len(utr) > 16 else utr[-12:]
        else:
            line["utr"] = ""
            line["narration"] = f"NEFT CR-{ifsc}-{remitter}-{utr}"[:width]
        _claim(ctx, s.id, name)


def cls_bank_value_date_lag(ctx, rng, params):
    """Credit posts 1-3 business days after the gateway's settled_at.

    Causes: a state/regional bank holiday missing from the gateway's calendar,
    a payout initiated after the last NEFT batch, or the bank's CBS posting
    with next-day value date. Recon rows keep the gateway's settled_at.
    Amount, UTR and truth are unchanged.
    """
    name = "bank_value_date_lag"
    p = params.get("per_settlement", 0.08)
    lo, hi = params.get("lag_business_days", (1, 3))
    hol = _holidays(ctx)
    for s in ctx["settlements"]:
        if not _can_edit_line(ctx, s.id) or not _pick(rng, p):
            continue
        line = ctx["line_of"][s.id]
        d = _to_date(line["date"])
        # an unlisted regional holiday on the next business day
        regional = {_add_business_days(d, 1, hol)} if _pick(rng, 0.5) else set()
        new = _add_business_days(d, rng.randint(lo, hi), hol | regional)
        line["date"] = _like(line["date"], new)
        _claim(ctx, s.id, name)


def cls_settlement_reinitiated(ctx, rng, params):
    """First NEFT bounced back to the gateway (frozen account, IFSC retired
    after a bank merger, name mismatch). The gateway re-initiates days later
    with a NEW UTR. The merchant's statement shows only the re-credit; the
    gateway report still carries the original UTR and settled_at.
    Amount and truth are unchanged.
    """
    name = "settlement_reinitiated"
    p = params.get("per_settlement", 0.04)
    lo, hi = params.get("delay_business_days", (2, 7))
    hol = _holidays(ctx)
    for s in ctx["settlements"]:
        if not _can_edit_line(ctx, s.id) or not _pick(rng, p):
            continue
        line = ctx["line_of"][s.id]
        old_utr = line.get("utr") or s.utr
        line["utr"] = _new_utr(rng, old_utr)
        line["date"] = _like(line["date"], _add_business_days(_to_date(line["date"]), rng.randint(lo, hi), hol))
        if _pick(rng, params.get("p_tag_narration", 0.6)):
            line["narration"] = f"{line.get('narration') or ''} REINIT PAYOUT".strip()
        _claim(ctx, s.id, name)


def cls_duplicate_credit_reversed(ctx, rng, params):
    """Bank posts the same credit twice (CBS retry), then reverses the
    duplicate 1-2 business days later.

    Adds two lines next to the untouched default line:
    * duplicate: same date, amount, UTR and narration as the original.
    * reversal: debit of the same amount, narration "REV-DUP CR <utr>".
    TRUTH BREAK: both added lines have entities [] but non-zero amounts; they
    net to zero against each other. Neither should absorb any entity.
    """
    name = "duplicate_credit_reversed"
    p = params.get("per_settlement", 0.03)
    hol = _holidays(ctx)
    for s in ctx["settlements"]:
        if not _can_edit_line(ctx, s.id) or not _pick(rng, p):
            continue
        base = ctx["line_of"][s.id]
        amt = int(base["amount"])
        if amt <= 0:
            continue
        utr = base.get("utr") or ""
        dup = _clone_line(base, line_id=_new_line_id(ctx, base["line_id"], "DUP"))
        _emit(ctx, s.id, dup, [], [name])
        rdate = _add_business_days(_to_date(base["date"]), rng.randint(1, 2), hol)
        rev = _clone_line(
            base,
            line_id=_new_line_id(ctx, base["line_id"], "REV"),
            date=_like(base["date"], rdate),
            amount=-amt,
            narration=f"REV-DUP CR {utr}".strip(),
            utr=utr if _pick(rng, 0.5) else "",
        )
        _emit(ctx, s.id, rev, [], [name])
        _claim(ctx, s.id, name)


# --------------------------------------------------------------------------
# structural classes (suppress + custom lines, truth sums exact)
# --------------------------------------------------------------------------

def cls_partial_hold_release(ctx, rng, params):
    """Gateway risk team holds some payments (velocity/fraud flag, KYC
    re-verification) and pays the rest. The held payments are released later
    as a separate credit with a new UTR and "HOLD RELEASE" narration. The
    gateway report still shows every payment under the original settlement
    id, UTR and settled_at.

    Truth: main line = settlement minus held payments; release line = held
    payments. Both sum exactly.
    """
    name = "partial_hold_release"
    p = params.get("per_settlement", 0.04)
    lo, hi = params.get("release_business_days", (3, 10))
    hol = _holidays(ctx)
    for s in ctx["settlements"]:
        if not _free_for_structural(ctx, s.id) or not _pick(rng, p):
            continue
        pays = [r for r in _live_rows(ctx, s.id) if r["type"] == "payment"]
        if len(pays) < 2:
            continue
        k = rng.randint(1, max(1, len(pays) // 3))
        held = rng.sample(pays, k)
        held_ids = {r["entity_id"] for r in held}
        held_net = sum(_net(r) for r in held)
        base = ctx["line_of"][s.id]
        main_amt = int(base["amount"]) - held_net
        if held_net <= 0 or main_amt <= 0:
            continue
        _add_to(ctx["suppress"], s.id)
        main = _clone_line(base, amount=main_amt, line_id=_new_line_id(ctx, base["line_id"], "A"))
        _emit(ctx, s.id, main, [e for e in s.entity_ids if e not in held_ids], [name])
        rdate = _add_business_days(_to_date(base["date"]), rng.randint(lo, hi), hol)
        rel = _clone_line(
            base,
            line_id=_new_line_id(ctx, base["line_id"], "HR"),
            date=_like(base["date"], rdate),
            amount=held_net,
            utr=_new_utr(rng, base.get("utr") or s.utr),
            narration=f"{base.get('narration') or ''} HOLD RELEASE".strip(),
        )
        _emit(ctx, s.id, rel, sorted(held_ids), [name])
        _claim(ctx, s.id, name)


def cls_debit_recovered_separately(ctx, rng, params):
    """Chargebacks (and some refunds) are not netted from the payout; the
    gateway recovers them by a separate debit to the merchant's account
    (e-mandate/NACH or debit authority). So the settlement credit is LARGER
    than the report's net and a separate debit line appears.

    Debit narration: "CHBK RECOVERY <payment_id>" or "REFUND RECOVERY ...".
    Aggregated into one debit or one debit per entity (params). UTR blank or
    an internal mandate reference. Truth sums exact on every line.
    """
    name = "debit_recovered_separately"
    p = params.get("per_settlement", 0.06)
    types = params.get("types", ("dispute", "refund"))
    p_agg = params.get("p_aggregate", 0.4)
    hol = _holidays(ctx)
    for s in ctx["settlements"]:
        if not _free_for_structural(ctx, s.id) or not _pick(rng, p):
            continue
        debits = [r for r in _live_rows(ctx, s.id) if r["type"] in types]
        if not debits:
            continue
        chosen = rng.sample(debits, rng.randint(1, len(debits)))
        ids = {r["entity_id"] for r in chosen}
        moved = sum(_net(r) for r in chosen)  # negative
        base = ctx["line_of"][s.id]
        _add_to(ctx["suppress"], s.id)
        main = _clone_line(base, amount=int(base["amount"]) - moved,
                           line_id=_new_line_id(ctx, base["line_id"], "A"))
        _emit(ctx, s.id, main, [e for e in s.entity_ids if e not in ids], [name])
        ddate = _like(base["date"], _add_business_days(_to_date(base["date"]), rng.randint(0, 2), hol))
        groups = [chosen] if (_pick(rng, p_agg) and len(chosen) > 1) else [[r] for r in chosen]
        for g in groups:
            r0 = g[0]
            label = "CHBK RECOVERY" if r0["type"] == "dispute" else "REFUND RECOVERY"
            ref = r0.get("payment_id") or r0["entity_id"]
            narr = f"{label} {ref}" if len(g) == 1 else f"{label} BATCH {len(g)} TXNS"
            utr = "" if _pick(rng, 0.5) else f"NACH{rng.randint(10**9, 10**10 - 1)}"
            ln = {
                "line_id": _new_line_id(ctx, base["line_id"], "DR"),
                "date": ddate,
                "amount": sum(_net(r) for r in g),
                "narration": narr,
                "utr": utr,
            }
            _emit(ctx, s.id, ln, [r["entity_id"] for r in g], [name])
        _claim(ctx, s.id, name)


def cls_debit_carry_forward(ctx, rng, params):
    """Debits booked against settlement A are actually deducted from the NEXT
    payout B. Two real causes:

    * negative balance: A's net is <= 0, the gateway never debits the
      merchant; A gets no bank line and its whole balance is netted into B.
    * cut-off spill-over: refunds/chargebacks the report files under A were
      processed after A's payout file was cut, so they come out of B.

    Recon rows keep settlement_id/UTR of A. Truth: B's line carries B's
    entities plus the moved A entities (settlement_id = B); sums are exact.
    """
    name = "debit_carry_forward"
    p = params.get("per_settlement", 0.05)
    p_spill = params.get("p_spillover", 0.7)
    order = _settlement_order(ctx)
    for i, a in enumerate(order):
        if not _free_for_structural(ctx, a.id):
            continue
        a_line = ctx["line_of"][a.id]
        negative = int(a_line["amount"]) <= 0
        if not negative and not _pick(rng, p_spill):
            continue
        if not _pick(rng, p):
            continue
        b = next((x for x in order[i + 1:]
                  if _to_date(x.settled_on) > _to_date(a.settled_on)
                  and _free_for_structural(ctx, x.id)), None)
        if b is None:
            continue
        b_line = ctx["line_of"][b.id]
        if negative:
            moved_ids = list(a.entity_ids)
            moved_net = int(a_line["amount"])
        else:
            debits = [r for r in _live_rows(ctx, a.id) if r["type"] in ("refund", "dispute")]
            if not debits:
                continue
            chosen = rng.sample(debits, rng.randint(1, len(debits)))
            moved_ids = [r["entity_id"] for r in chosen]
            moved_net = sum(_net(r) for r in chosen)
        new_b = int(b_line["amount"]) + moved_net
        if new_b <= 0:
            continue
        _add_to(ctx["suppress"], a.id)
        _add_to(ctx["suppress"], b.id)
        if not negative:
            a_new = _clone_line(a_line, amount=int(a_line["amount"]) - moved_net,
                                line_id=_new_line_id(ctx, a_line["line_id"], "A"))
            _emit(ctx, a.id, a_new, [e for e in a.entity_ids if e not in set(moved_ids)], [name])
        b_new = _clone_line(b_line, amount=new_b, line_id=_new_line_id(ctx, b_line["line_id"], "CF"))
        if _pick(rng, 0.4):
            b_new["narration"] = f"{b_line.get('narration') or ''} ADJ PREV".strip()
        _emit(ctx, b.id, b_new, list(b.entity_ids) + moved_ids, [name])
        _claim(ctx, a.id, name)
        _claim(ctx, b.id, name)


# --------------------------------------------------------------------------
# exports
# --------------------------------------------------------------------------

# Order matters when the harness applies them in dict order: structural
# classes first (they need untouched settlements), then in-place edits,
# duplicate last so it copies the final state of the line.
HELDOUT_CLASSES = {
    "debit_carry_forward": cls_debit_carry_forward,
    "partial_hold_release": cls_partial_hold_release,
    "debit_recovered_separately": cls_debit_recovered_separately,
    "settlement_reinitiated": cls_settlement_reinitiated,
    "bank_value_date_lag": cls_bank_value_date_lag,
    "utr_narration_mangle": cls_utr_narration_mangle,
    "tds_194o_withheld": cls_tds_194o_withheld,
    "gst_aggregate_rounding": cls_gst_aggregate_rounding,
    "duplicate_credit_reversed": cls_duplicate_credit_reversed,
}

HELDOUT_PARAMS = {
    "debit_carry_forward": {"p_spillover": 0.7, "per_settlement": 0.05},
    "partial_hold_release": {"release_business_days": (3, 10), "per_settlement": 0.04},
    "debit_recovered_separately": {"types": ("dispute", "refund"), "p_aggregate": 0.4,
                                   "per_settlement": 0.06},
    "settlement_reinitiated": {"delay_business_days": (2, 7), "p_tag_narration": 0.6,
                               "per_settlement": 0.04},
    "bank_value_date_lag": {"lag_business_days": (1, 3), "per_settlement": 0.08},
    "utr_narration_mangle": {"modes": {"in_narration": 0.5, "truncated": 0.3, "narration_cut": 0.2},
                             "remitter": "PGPAY PAYOUTS NODAL", "narration_width": 40,
                             "per_settlement": 0.08},
    "tds_194o_withheld": {"rate_bp": 10, "annotate_narration": 0.5, "per_settlement": 0.05},
    "gst_aggregate_rounding": {"p_rupee_round": 0.5, "per_settlement": 0.06},
    "duplicate_credit_reversed": {"per_settlement": 0.03},
}

# Classes whose bank lines deliberately do not sum to their truth entities.
TRUTH_SUM_BREAKS = {"tds_194o_withheld", "gst_aggregate_rounding", "duplicate_credit_reversed"}
