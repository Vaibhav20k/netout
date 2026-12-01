"""Layered settlement matcher. Reads only the two views (recon_rows, bank_lines).

L1  keys         : settlement UTR (fuzzy: case/space/OCR-swap tolerant, prefix match) or an id-group whose sum
                   equals the bank credit; also two id-groups merged into one credit; or a subset of a group
                   when the bank credited only part of it (partial credit)
L2  single row   : one row whose net equals the credit (instant-settlement style)
L3  many-to-one  : choose a day's rows (or two consecutive days') by the documented settlement rule, then search
                   for a small set of rows to drop (held payments) or add (late-released) so the sum equals the credit

Assumption (documented in METHOD.md): the T+N rule below is public and known to the matcher; holds are not.
Changelog: v0 had L1 exact, L2, L3. v1 (after the first held-out look, see METHOD.md) added fuzzy UTR, partial
credit, merged groups, consecutive-day union and a small bank-charge budget.
"""
from datetime import date, timedelta

from sim.generate import add_business_days, next_business_day, is_business_day

TOL = 2                 # paise: covers rounding drift
BANK_CHARGE_MAX = 2500  # paise (Rs 25): a unique, otherwise-perfect group may be short by a small bank charge
SUBSET_MAX_N = 28       # meet-in-the-middle cap for the partial-credit search (2^14 per half)
LAG = {"payment": 2, "refund": 1, "dispute": 1, "reversal": 1, "adjustment": 0}
MAX_SHIFT_DAYS = 3
_OCR = str.maketrans("OIBSZ", "01852")


def _obs_key(line):
    """Processing order from OBSERVABLE fields only. (v0-v2 broke same-date ties by line_id, which encodes the
    hidden settlement id and therefore the generation order; removed in v2.1 after the leak audit.)"""
    return (line["date"], line["amount"], line["narration"], line["utr"] or "")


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
    out = []
    for k in range(0, MAX_SHIFT_DAYS + 1):
        x = d - timedelta(days=k)
        if is_business_day(x):
            out.append(x)
    return out


def _norm_utr(s):
    if not s:
        return ""
    return "".join(ch for ch in s.upper() if ch.isalnum()).translate(_OCR)


def _find_subsets(vals, delta, max_k):
    """Index tuples (size<=max_k, increasing) whose values sum within TOL of delta (sizes up to 3)."""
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


def _subset_equal(vals, target):
    """Indices of the UNIQUE subset of `vals` summing to target (+-TOL), else None. Meet-in-the-middle.

    Uniqueness is the point: with ~40 rows almost any amount is reachable by some subset (a bitset DP finds one
    for nearly every target, and was measured to cause false matches), so 'a subset exists' proves nothing.
    Beyond SUBSET_MAX_N rows a partial credit is not identifiable from amounts alone and we abstain."""
    n = len(vals)
    if n > SUBSET_MAX_N or n < 2:
        return None
    h = n // 2

    def sums(v):
        out = [(0, 0)]
        for i, x in enumerate(v):
            out += [(s + x, m | (1 << i)) for s, m in out]
        return out

    idx = {}
    for s, m in sums(vals[h:]):
        idx.setdefault(s, []).append(m)
    found = []
    for s, m in sums(vals[:h]):
        for off in range(-TOL, TOL + 1):
            for mr in idx.get(target - s + off, ()):
                if m or mr:
                    found.append((m, mr))
                    if len(found) > 1:
                        return None
    if len(found) != 1:
        return None
    m, mr = found[0]
    return [i for i in range(h) if m >> i & 1] + [h + i for i in range(n - h) if mr >> i & 1]


def match(recon_rows, bank_lines):
    used = set()
    result = {}

    lines = sorted(bank_lines, key=_obs_key)
    seen = {}
    todo = []
    for L in lines:
        key = (L["amount"], L["date"], L["narration"])
        if key in seen:
            result[L["line_id"]] = {"entities": [], "layer": "dup", "partial": False}
        else:
            seen[key] = L["line_id"]
            todo.append(L)

    groups = {}
    for r in recon_rows:
        if r["settlement_id"]:
            groups.setdefault(r["settlement_id"], []).append(r)
    gutr = {sid: _norm_utr(g[0]["settlement_utr"]) for sid, g in groups.items()}
    gdate = {sid: date.fromisoformat(g[0]["settled_at"]) for sid, g in groups.items() if g[0]["settled_at"]}
    g_used = set()

    def gsum(sid):
        return sum(net(r) for r in groups[sid])

    def sid_by_utr(raw):
        u = _norm_utr(raw)
        if not u:
            return None
        hits = [s for s, v in gutr.items() if s not in g_used and v and (v == u or (
            len(u) >= 10 and len(v) >= 10 and v[:10] == u[:10]))]
        return hits[0] if len(hits) == 1 else None

    def take(L, ent_rows, layer, partial=False):
        for r in ent_rows:
            used.add(r["entity_id"])
        result[L["line_id"]] = {"entities": [r["entity_id"] for r in ent_rows], "layer": layer, "partial": partial}

    def take_group(L, sid, layer):
        """Assign group `sid` to line L; if the bank credited only part of it, take the matching subset."""
        A = L["amount"]
        rows = groups[sid]
        s = gsum(sid)
        if abs(s - A) <= TOL:
            g_used.add(sid)
            take(L, rows, layer)
            return
        if s > A + TOL:
            vals = [net(r) for r in rows]
            sols = _find_subsets(vals, s - A, 3)   # the bank paid all but <=3 rows (small partial credit)
            if sols:
                m = min(len(x) for x in sols)
                best = [x for x in sols if len(x) == m]
                if m >= 1 and len(best) == 1:
                    rm = set(best[0])
                    take(L, [r for i, r in enumerate(rows) if i not in rm], layer + "-part")
                    groups[sid] = [rows[i] for i in sorted(rm)]
                    return
            sub = _subset_equal(vals, A)
            if sub is not None:
                chosen = [rows[i] for i in sub]
                take(L, chosen, layer + "-part")
                groups[sid] = [r for i, r in enumerate(rows) if i not in set(sub)]
                if not groups[sid]:
                    g_used.add(sid)
                return
        if s < A - TOL:
            # credit larger than this group: look for ONE other unused group (earlier, close in date) that makes up the rest
            comp = [c for c in groups if c != sid and c not in g_used and c in gdate and sid in gdate
                    and 0 <= (gdate[sid] - gdate[c]).days <= 5 and abs(gsum(c) + s - A) <= TOL]
            if len(comp) == 1:
                g_used.update((sid, comp[0]))
                take(L, groups[sid] + groups[comp[0]], layer + "-merge")
                return
        if s < A - TOL and sid in gdate:
            # one row belongs to this credit but was filed under a neighbouring settlement
            need = A - s
            cands = [(c, i) for c in groups if c != sid and c not in g_used and c in gdate
                     and abs((gdate[c] - gdate[sid]).days) <= 6
                     for i, r in enumerate(groups[c]) if abs(net(r) - need) <= TOL]
            if len(cands) == 1:
                c, i = cands[0]
                r = groups[c].pop(i)
                g_used.add(sid)
                take(L, rows + [r], layer + "-xfer")
                return
        if s > A + BANK_CHARGE_MAX:
            result[L["line_id"]] = {"entities": [], "layer": "abstain-partial", "partial": False}
            return  # bank paid much less than the group: likely a partial credit we could not split; do not guess
        g_used.add(sid)
        take(L, rows, layer, partial=True)

    # ---- pass 1: id-based
    pending = []
    for L in todo:
        A, D = L["amount"], date.fromisoformat(L["date"])
        sid = sid_by_utr(L["utr"])
        if sid:
            in_win = sid in gdate and 0 <= (D - gdate[sid]).days <= MAX_SHIFT_DAYS
            sum_ok = abs(gsum(sid) - A) <= TOL
            if sum_ok or in_win:
                if not sum_ok:   # a UTR whose group does not add up: prefer a unique exact-sum group in the window
                    ex = [s2 for s2 in groups if s2 not in g_used and s2 in gdate
                          and 0 <= (D - gdate[s2]).days <= MAX_SHIFT_DAYS and abs(gsum(s2) - A) <= TOL]
                    if len(ex) == 1:
                        take_group(L, ex[0], "L1-sum")
                        continue
                take_group(L, sid, "L1-utr")
                continue
            # else: the UTR points at a group that is out of window and does not add up -> do not trust it
        win = [s for s in groups if s not in g_used and s in gdate and 0 <= (D - gdate[s]).days <= MAX_SHIFT_DAYS]
        exact = [s for s in win if abs(gsum(s) - A) <= TOL]
        if len(exact) == 1:
            take_group(L, exact[0], "L1-sum")
            continue
        # two id-groups merged into one credit
        pairs = [(a, b) for i, a in enumerate(win) for b in win[i + 1:] if abs(gsum(a) + gsum(b) - A) <= TOL]
        if len(pairs) == 1 and not exact:
            a, b = pairs[0]
            g_used.update((a, b))
            take(L, groups[a] + groups[b], "L1-merge")
            continue
        # partial credit: a subset of one window group
        part = [s for s in win if gsum(s) > A + TOL]
        if len(part) >= 1 and not exact:
            hit = None
            for s in part:
                sub = _subset_equal([net(r) for r in groups[s]], A)
                if sub is not None:
                    if hit is not None:
                        hit = None
                        break
                    hit = (s, sub)
            if hit:
                s, sub = hit
                rows = groups[s]
                take(L, [rows[i] for i in sub], "L1-part")
                groups[s] = [r for i, r in enumerate(rows) if i not in set(sub)]
                if not groups[s]:
                    g_used.add(s)
                continue
        # small bank charge: unique window group short by <= BANK_CHARGE_MAX
        near = [s for s in win if 0 < gsum(s) - A <= BANK_CHARGE_MAX]
        if len(near) == 1 and not exact:
            g_used.add(near[0])
            take(L, groups[near[0]], "L1-charge", partial=True)
            continue
        pending.append(L)

    # ---- pass 2: rows without ids -> L2 / L3
    pool = [r for r in recon_rows if not r["settlement_id"] and r["entity_id"] not in used]
    by_nd = {}
    for r in pool:
        by_nd.setdefault(natural_date(r), []).append(r)

    for L in pending:
        A, D = L["amount"], date.fromisoformat(L["date"])
        done = False
        best_partial = None
        for sd in _window_dates(D):
            G = [r for r in by_nd.get(sd, []) if r["entity_id"] not in used]
            sd_prev = add_business_days(sd, -0) if False else None
            H = [r for r in pool if r["entity_id"] not in used and natural_date(r) < sd
                 and (sd - natural_date(r)).days <= 14 and r["type"] == "payment"][-25:]
            if not G and not H:
                continue
            gvals = [net(r) for r in G]
            delta = sum(gvals) - A
            if not G or len(G) > 1:
                singles = [r for r in G + H if abs(net(r) - A) <= TOL]
                if len(singles) == 1 and len(G) <= 1:
                    take(L, singles, "L2")
                    done = True
                    break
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
        # consecutive-day union (two settlements merged into one credit)
        for sd in _window_dates(D):
            prev = sd - timedelta(days=1)
            while not is_business_day(prev):
                prev -= timedelta(days=1)
            G = [r for r in by_nd.get(sd, []) + by_nd.get(prev, []) if r["entity_id"] not in used]
            if len(G) < 2:
                continue
            gvals = [net(r) for r in G]
            sols = _find_subsets(gvals, sum(gvals) - A, 3)
            if sols:
                m = min(len(s) for s in sols)
                best = [s for s in sols if len(s) == m]
                if len(best) == 1:
                    take(L, [G[i] for i in range(len(G)) if i not in best[0]], "L3-merge")
                    done = True
                    break
        if done:
            continue
        if best_partial and best_partial[0] <= 0.5 * abs(A):
            take(L, best_partial[1], "L3-partial", partial=True)
        else:
            result[L["line_id"]] = {"entities": [], "layer": "none", "partial": False}
    return result
