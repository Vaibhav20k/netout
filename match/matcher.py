"""Layered settlement matcher. Reads only the two views (recon_rows, bank_lines).

L1  exact keys   : settlement UTR in the bank narration, or an id-group whose sum equals the bank credit
L2  single row   : one row whose net equals the credit (instant-settlement style)
L3  many-to-one  : choose a day's rows by the documented settlement rule, then search for a small set of
                   rows to drop (held payments) or add (late-released) so the sum equals the credit

Assumption (documented in METHOD.md): the T+N rule below is public and known to the matcher; holds are not.
"""
from datetime import date, timedelta

from sim.generate import add_business_days, next_business_day, is_business_day

TOL = 2  # paise: covers the injected rounding drift
LAG = {"payment": 2, "refund": 1, "dispute": 1, "reversal": 1, "adjustment": 0}
MAX_SHIFT_DAYS = 3


def net(r):
    k = r["type"]
    if k == "payment":
        return r["amount"] - (r["fee"] or 0) - (r["tax"] or 0)
    if k == "reversal":
        return r["amount"]
    return -r["amount"]  # refund, dispute, adjustment


def natural_date(r):
    d = date.fromisoformat(r["created_at"])
    if r["type"] == "adjustment":
        return d
    return next_business_day(add_business_days(d, LAG[r["type"]]))


def _window_dates(d):
    """Business days in [d - MAX_SHIFT_DAYS, d], closest first."""
    out = []
    for k in range(0, MAX_SHIFT_DAYS + 1):
        x = d - timedelta(days=k)
        if is_business_day(x):
            out.append(x)
    return out


def _find_subsets(vals, delta, max_k):
    """Return all index tuples (size<=max_k, increasing) from `vals` whose sum is within TOL of delta.
    Meet-in-the-middle for sizes up to 3 using a pair-sum index."""
    n = len(vals)
    sols = []
    if abs(delta) <= TOL:
        sols.append(())
    for i in range(n):
        if abs(vals[i] - delta) <= TOL:
            sols.append((i,))
    if max_k >= 2:
        pairs = {}
        for i in range(n):
            for j in range(i + 1, n):
                pairs.setdefault(vals[i] + vals[j], []).append((i, j))
        for key, lst in pairs.items():
            if abs(key - delta) <= TOL:
                sols.extend(lst)
        if max_k >= 3:
            for i in range(n):
                for off in range(-TOL, TOL + 1):
                    for (a, b) in pairs.get(delta - vals[i] + off, ()):
                        if a > i:
                            sols.append((i, a, b))
    return sols


def match(recon_rows, bank_lines):
    rows = {r["entity_id"]: r for r in recon_rows}
    used = set()
    result = {}

    # --- duplicates: identical amount, date and narration as an earlier line
    lines = sorted(bank_lines, key=lambda x: (x["date"], x["line_id"]))
    seen = {}
    todo = []
    for L in lines:
        key = (L["amount"], L["date"], L["narration"])
        if key in seen:
            result[L["line_id"]] = {"entities": [], "layer": "dup", "partial": False}
        else:
            seen[key] = L["line_id"]
            todo.append(L)

    # --- id groups
    groups = {}
    for r in recon_rows:
        if r["settlement_id"]:
            groups.setdefault(r["settlement_id"], []).append(r)
    g_by_utr = {g[0]["settlement_utr"]: sid for sid, g in groups.items() if g[0]["settlement_utr"]}
    gsum = {sid: sum(net(r) for r in g) for sid, g in groups.items()}
    gdate = {sid: date.fromisoformat(g[0]["settled_at"]) for sid, g in groups.items() if g[0]["settled_at"]}
    g_used = set()

    def take(L, ent_rows, layer, partial=False):
        for r in ent_rows:
            used.add(r["entity_id"])
        result[L["line_id"]] = {"entities": [r["entity_id"] for r in ent_rows], "layer": layer, "partial": partial}

    # pass 1: L1 exact (UTR join, or id-group sum in date window)
    pending = []
    for L in todo:
        A, D = L["amount"], date.fromisoformat(L["date"])
        sid = g_by_utr.get(L["utr"]) if L["utr"] else None
        if sid and sid not in g_used:
            g_used.add(sid)
            take(L, groups[sid], "L1-utr", partial=abs(gsum[sid] - A) > TOL)
            continue
        cands = [s for s in groups if s not in g_used and s in gdate and 0 <= (D - gdate[s]).days <= MAX_SHIFT_DAYS
                 and abs(gsum[s] - A) <= TOL]
        if len(cands) == 1:
            g_used.add(cands[0])
            take(L, groups[cands[0]], "L1-sum")
            continue
        pending.append(L)

    # pass 2: rows without ids -> L2 / L3
    pool = [r for r in recon_rows if not r["settlement_id"] and r["entity_id"] not in used]
    by_nd = {}
    for r in pool:
        by_nd.setdefault(natural_date(r), []).append(r)

    still = []
    for L in pending:
        A, D = L["amount"], date.fromisoformat(L["date"])
        done = False
        best_partial = None
        for sd in _window_dates(D):
            G = [r for r in by_nd.get(sd, []) if r["entity_id"] not in used]
            H = [r for r in pool if r["entity_id"] not in used and natural_date(r) < sd
                 and (sd - natural_date(r)).days <= 14 and r["type"] == "payment"][-25:]
            if not G and not H:
                continue
            gvals = [net(r) for r in G]
            delta = sum(gvals) - A
            # L2: one row
            if not G or len(G) > 1:
                singles = [r for r in G + H if abs(net(r) - A) <= TOL]
                if len(singles) == 1 and (len(G) <= 1):
                    take(L, singles, "L2")
                    done = True
                    break
            # L3: G minus X (<=3) plus Y (<=1 from H)
            sols = []
            for y_idx in [()] + [(h,) for h in range(len(H))]:
                y_sum = sum(net(H[h]) for h in y_idx)
                for xs in _find_subsets(gvals, delta + y_sum, 3):
                    sols.append((len(xs) + len(y_idx), xs, y_idx))
            if sols:
                m = min(s[0] for s in sols)
                best = [s for s in sols if s[0] == m]
                if len(best) == 1:
                    _, xs, y_idx = best[0]
                    chosen = [G[i] for i in range(len(G)) if i not in xs] + [H[h] for h in y_idx]
                    take(L, chosen, "L3")
                    done = True
                    break
            if len(G) >= 3 and (best_partial is None or abs(delta) < best_partial[0]):
                best_partial = (abs(delta), G)
        if done:
            continue
        if best_partial and best_partial[0] <= 0.5 * abs(A):
            take(L, best_partial[1], "L3-partial", partial=True)
        else:
            result[L["line_id"]] = {"entities": [], "layer": "none", "partial": False}
    # (pass 3 reserved: re-run `still`; kept empty on purpose, see METHOD.md)
    return result
