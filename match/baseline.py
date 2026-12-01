"""Naive amount-and-date baseline: no ids, no subset search.

For each bank line, predict every payment captured exactly two business days before the line's date.
Refunds, disputes, reversals and held payments are ignored. This is what a spreadsheet filter does.
"""
from datetime import date

from sim.generate import add_business_days, is_business_day
from match.matcher import net


def match(recon_rows, bank_lines):
    by_event = {}
    for r in recon_rows:
        if r["type"] == "payment":
            by_event.setdefault(r["created_at"], []).append(r)
    out = {}
    seen = set()
    for L in sorted(bank_lines, key=lambda x: (x["date"], x["line_id"])):
        key = (L["amount"], L["date"], L["narration"])
        if key in seen:
            out[L["line_id"]] = {"entities": [], "layer": "dup", "partial": False}
            continue
        seen.add(key)
        d = date.fromisoformat(L["date"])
        # find calendar days whose +2 business days equals the line date (captures weekend rolls)
        ents = []
        for ev, rows in by_event.items():
            e = date.fromisoformat(ev)
            if add_business_days(e, 2) == d or (not is_business_day(d) and False):
                ents.extend(rows)
        out[L["line_id"]] = {"entities": [r["entity_id"] for r in ents], "layer": "naive", "partial": False}
    return out
