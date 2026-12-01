"""Run the matcher on REAL Razorpay test-mode objects, if your test account has any settlements.

Usage:  python -m testmode.run_testmode [YYYY-MM-DD]
Needs RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET in the environment or a local .env (git-ignored).
Safety: refuses any key that does not start with rzp_test_. Reads only (GET); creates and changes nothing.

Honest limits (docs/razorpay-doc-notes.md): the docs do not say whether test mode produces settlements. If it returns
none, this script says so and exits 0; it never fabricates rows. When rows exist, the 'bank' side is built from the
settlement objects themselves (utr, amount, date), so this checks Razorpay-vs-Razorpay consistency, not a bank.
"""
import base64
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import date

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)

from match import matcher
from eval.metrics import score

API = "https://api.razorpay.com"


def _env():
    p = os.path.join(ROOT, ".env")
    if os.path.exists(p):
        for ln in open(p, encoding="utf-8"):
            if "=" in ln and not ln.lstrip().startswith("#"):
                k, v = ln.strip().split("=", 1)
                os.environ.setdefault(k, v.strip().strip('"'))


def _get(path, params, auth):
    url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, headers={"Authorization": "Basic " + auth})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def main():
    _env()
    kid, sec = os.environ.get("RAZORPAY_KEY_ID", ""), os.environ.get("RAZORPAY_KEY_SECRET", "")
    if not kid or not sec:
        print("No RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET found. Skipping the test-mode run (this is not an error).")
        return 0
    if not kid.startswith("rzp_test_"):
        print("Refusing to run: the key is not a test-mode key (must start with rzp_test_).")
        return 2
    auth = base64.b64encode(f"{kid}:{sec}".encode()).decode()
    d = date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else date.today()
    setl = _get("/v1/settlements", {"count": 100}, auth).get("items", [])
    print(f"settlements returned by test mode: {len(setl)}")
    recon = _get("/v1/settlements/recon/combined", {"year": d.year, "month": d.month, "day": d.day, "count": 1000}, auth).get("items", [])
    print(f"recon rows returned for {d}: {len(recon)}")
    if not setl or not recon:
        print("Nothing to reconcile: test mode returned no settlements or no recon rows for that day.")
        return 0
    ts = lambda s: date.fromtimestamp(s).isoformat() if s else None
    rows, lines, truth = [], [], {}
    for s in setl:
        lines.append({"line_id": "bk_" + s["id"], "date": ts(s["created_at"]), "amount": s["amount"],
                      "narration": "SETTLEMENT " + str(s.get("utr")), "utr": s.get("utr")})
    for r in recon:
        t = r.get("type")
        if t not in ("payment", "refund", "adjustment"):
            continue
        rows.append({"entity_id": r["entity_id"], "type": t, "created_at": ts(r.get("created_at")),
                     "amount": abs(r.get("amount") or 0), "fee": r.get("fee") or 0, "tax": r.get("tax") or 0,
                     "settlement_id": None, "settlement_utr": None, "settled_at": None, "payment_id": r.get("payment_id") or ""})
        truth.setdefault("bk_" + str(r.get("settlement_id")), {"entities": [], "classes": [], "missing": []})["entities"].append(r["entity_id"])
    # hide ids on purpose: we test the id-free path against Razorpay's own grouping as the reference
    pred = matcher.match(rows, lines)
    print(json.dumps(score(pred, {k: v for k, v in truth.items() if k in {l["line_id"] for l in lines}}), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
