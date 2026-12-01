"""Rule-based diagnosis of a matched bank line: the baseline the LLM layer must beat.

Uses only observable facts (views + match result), never truth.
Labels are the injected class names so they can be scored against truth["classes"].
"""
from datetime import date

from match.matcher import net, natural_date, TOL

LABELS = ["missing_settlement_id", "missing_utr", "paise_drift", "date_shift", "fee_gst_bundled", "missing_row",
          "duplicate_bank_line"]


def diagnose(line, pred, rows_by_id, has_twin=False):
    """Return (labels, residual_paise, missing_sign) for one bank line."""
    if pred["layer"] == "dup":
        return ["duplicate_bank_line"], 0, 0
    ents = [rows_by_id[i] for i in pred["entities"]]
    extra = ["duplicate_bank_line"] if has_twin else []
    resid = line["amount"] - sum(net(r) for r in ents)
    labels = []
    if not ents:
        return labels, resid, 0
    if abs(resid) > TOL:
        labels.append("missing_row")
    elif resid != 0:
        labels.append("paise_drift")
    if line["utr"] is None:
        labels.append("missing_utr")
    if any(not r["settlement_id"] for r in ents):
        labels.append("missing_settlement_id")
    if any(r["type"] == "adjustment" for r in ents):
        labels.append("fee_gst_bundled")
    # date shift: bank date later than the settlement date implied by the rows
    ref = None
    ids = [r["settled_at"] for r in ents if r["settled_at"]]
    if ids:
        ref = date.fromisoformat(ids[0])
    else:
        nds = sorted(natural_date(r) for r in ents if r["type"] != "adjustment")
        ref = nds[len(nds) // 2] if nds else None
    if ref and date.fromisoformat(line["date"]) > ref:
        labels.append("date_shift")
    sign = 1 if resid > 0 else -1 if resid < 0 else 0
    return labels + extra, resid, sign
