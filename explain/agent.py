"""Residual investigator agent (design fixed in docs/AGENT_PREREG.md).

Works on bank lines the frozen matcher left unmatched or partly matched. It reads ONLY the two views (recon_rows,
bank_lines) and the matcher's prediction for the line. Six deterministic tools; a grounding guard in code decides
what may be accepted; the model (or a fixed script) only chooses which tool to call next. Rows can never be assigned
by assertion: accept() takes a candidate id that a tool produced and the guard re-checks it from the rows.
"""
import bisect
import itertools
import json
import math
from datetime import date, timedelta

from match.matcher import net, natural_date, _find_subsets, _window_dates, TOL, _obs_key
from sim.generate import is_business_day

MAX_STEPS = 5
MAX_K = 3
FLAT_CAP = 5000            # paise: a deduction up to this is always allowed by the guard
PCT_CAP = 0.01             # ... or up to 1% of the credit
RESIDUAL_LAYERS = {"none", "L3-partial", "abstain-partial", "L1-charge"}
FLAT_GRID = list(range(0, 5001, 10))
PCT_GRID = [round(0.05 * i, 2) for i in range(1, 21)]
TOOLS = ("show_residual", "list_unmatched_rows", "try_deduction", "try_merge_previous_day", "try_remove_rows", "accept")


def is_residual(p):
    return bool(p) and (p["layer"] in RESIDUAL_LAYERS or p.get("partial"))


def guard(rows_sum, amount, deduction, n_solutions):
    """Grounding guard. rows_sum = sum of row nets of the proposed rows. Returns (ok, reason)."""
    if deduction < 0:
        return False, "negative deduction"
    gross = amount + deduction
    if not (deduction <= FLAT_CAP or deduction <= PCT_CAP * gross + 0.5):
        return False, "deduction above 5000 paise and above 1% of the credit"
    if n_solutions != 1:
        return False, "solution not unique (%d)" % n_solutions
    if abs(rows_sum - gross) > TOL:
        return False, "residual %d paise after the stated adjustment" % (rows_sum - gross)
    return True, "ok"


# --------------------------------------------------------------------------------------- search engine
class _Source:
    """A pool of rows from which up to max_k rows may be dropped (and one row of `ys` added). Sorted drop sums make a
    lookup for any target a few bisects, so a 500-point deduction sweep stays cheap."""

    def __init__(self, rows, ys=(), max_k=MAX_K):
        self.rows, self.ys = rows, list(ys)
        n = len(rows)
        self.vals = [net(r) for r in rows]
        self.total = sum(self.vals)
        k_max = min(max_k, max(n - 1, 0))
        if n > 200:
            k_max = min(k_max, 1)
        elif n > 45:
            k_max = min(k_max, 2)
        drops = [(0, ())]
        for k in range(1, k_max + 1):
            for comb in itertools.combinations(range(n), k):
                drops.append((sum(self.vals[i] for i in comb), comb))
        drops.sort()
        self.drops, self.keys = drops, [d[0] for d in drops]

    def lookup(self, target):
        out = []
        for y in [None] + self.ys:
            need = self.total + (0 if y is None else net(y)) - target
            lo, hi = bisect.bisect_left(self.keys, need - TOL), bisect.bisect_right(self.keys, need + TOL)
            for j in range(lo, hi):
                comb = set(self.drops[j][1])
                keep = [r["entity_id"] for i, r in enumerate(self.rows) if i not in comb]
                if y is not None:
                    keep.append(y["entity_id"])
                if keep:
                    out.append((len(comb) + (y is not None), frozenset(keep)))
        return out


class _Singles:
    def __init__(self, rows):
        self.items = sorted((net(r), r["entity_id"]) for r in rows)
        self.keys = [v for v, _ in self.items]

    def lookup(self, target):
        lo, hi = bisect.bisect_left(self.keys, target - TOL), bisect.bisect_right(self.keys, target + TOL)
        return [(1, frozenset([self.items[j][1]])) for j in range(lo, hi)]


class World:
    """Index over the recon view, built once per evaluation. Holds only view fields."""

    def __init__(self, recon_rows):
        self.by_id = {r["entity_id"]: r for r in recon_rows}
        self.nat = {r["entity_id"]: natural_date(r) for r in recon_rows}
        self.groups, self.gdate = {}, {}
        for r in recon_rows:
            if r["settlement_id"]:
                self.groups.setdefault(r["settlement_id"], []).append(r)
                if r["settled_at"]:
                    self.gdate.setdefault(r["settlement_id"], date.fromisoformat(r["settled_at"]))
        self.pool = [r for r in recon_rows if not r["settlement_id"]]
        self.by_nd = {}
        for r in self.pool:
            self.by_nd.setdefault(self.nat[r["entity_id"]], []).append(r)


def _prev_bday(d):
    p = d - timedelta(days=1)
    while not is_business_day(p):
        p -= timedelta(days=1)
    return p


class Investigator:
    """One bank line, six tools. `avail(entity_id)` says whether a row is free for this line."""

    def __init__(self, world, line, pred, avail):
        self.w, self.line, self.pred, self.avail_fn = world, line, pred, avail
        self.A = line["amount"]
        self.D = date.fromisoformat(line["date"])
        self.adj = 0                  # deduction (paise) currently under test
        self.adj_desc = "none"
        self.cands, self.accepted = {}, None
        self._rid, self._src = {}, {}

    # ---- helpers
    def _avail(self, r):
        return self.avail_fn(r["entity_id"])

    def _label(self, eid):
        if eid not in self._rid:
            self._rid[eid] = "r%d" % (len(self._rid) + 1)
        return self._rid[eid]

    def _labels(self, ids):
        r = self.w.by_id
        return [self._label(i) for i in sorted(ids, key=lambda i: (self.w.nat[i], r[i]["type"], net(r[i])))]

    def _pred_rows(self):
        return [self.w.by_id[i] for i in self.pred["entities"] if i in self.w.by_id]

    def _sources(self, mode):
        if mode in self._src:
            return self._src[mode]
        w, D, out = self.w, self.D, []
        if mode == "base":
            win = []
            for sid, g in w.groups.items():
                if sid in w.gdate and 0 <= (D - w.gdate[sid]).days <= 3:
                    rows = [r for r in g if self._avail(r)]
                    if rows:
                        win.append(rows)
                        out.append(_Source(rows))
            for i, a in enumerate(win):
                for b in win[i + 1:]:
                    out.append(_Source(a + b, max_k=0))
            singles = {}
            for sd in _window_dates(D):
                G = [r for r in w.by_nd.get(sd, []) if self._avail(r)]
                H = [r for r in w.pool if self._avail(r) and w.nat[r["entity_id"]] < sd
                     and (sd - w.nat[r["entity_id"]]).days <= 14 and r["type"] == "payment"][-25:]
                if G or H:
                    out.append(_Source(G, ys=H))
                    for r in G + H:
                        singles[r["entity_id"]] = r
            if singles:
                out.append(_Singles(list(singles.values())))
        elif mode == "merge":
            for sd in _window_dates(D):
                G = [r for r in w.by_nd.get(sd, []) + w.by_nd.get(_prev_bday(sd), []) if self._avail(r)]
                if len(G) >= 2:
                    out.append(_Source(G))
        self._src[mode] = out
        return out

    def _gross(self, d):
        return self.A + d

    def _finish(self, tool, d, sols):
        if not sols:
            return {"found": False, "reason": "no row set adds up to credit + deduction"}
        best = min(e for e, _ in sols)
        top = {s for e, s in sols if e == best}
        if len(top) != 1:
            return {"found": False, "reason": "%d equally simple row sets fit: ambiguous" % len(top)}
        ids = next(iter(top))
        return self._register(tool, d, ids, best)

    def _register(self, tool, d, ids, edits):
        ssum = sum(net(self.w.by_id[i]) for i in ids)
        ok, why = guard(ssum, self.A, d, 1)
        if not ok:
            return {"found": False, "reason": "guard rejected: " + why}
        for cid, c in self.cands.items():
            if c["ids"] == ids and c["d"] == d:
                break
        else:
            cid = "c%d" % (len(self.cands) + 1)
            self.cands[cid] = {"ids": ids, "d": d, "edits": edits, "n_sol": 1, "tool": tool, "adj": self.adj_desc}
        return {"found": True, "candidate_id": cid, "n_rows": len(ids), "rows": self._labels(ids),
                "deduction_paise": d, "rows_changed_vs_group": edits,
                "residual_after_adjustment": ssum - self._gross(d)}

    @staticmethod
    def _num(x):
        if isinstance(x, bool) or x is None:
            raise ValueError("number expected")
        v = float(x)
        if not math.isfinite(v):
            raise ValueError("finite number expected")
        return v

    # ---- the six tools
    def show_residual(self):
        rows = self._pred_rows()
        s = sum(net(r) for r in rows)
        out = {"amount_paise": self.A, "date": self.line["date"], "matcher_layer": self.pred["layer"],
               "matcher_rows": len(rows)}
        if rows:
            out.update(matcher_rows_sum=s, residual_paise=s - self.A, rows=self._labels([r["entity_id"] for r in rows]),
                       note="residual = rows sum minus bank credit; positive means rows exceed the credit")
        else:
            out["note"] = "matcher proposed no rows"
        return out

    def list_unmatched_rows(self, days=3):
        days = int(max(0, min(14, self._num(days))))
        mine = set(self.pred["entities"])
        cand = []
        for eid, r in self.w.by_id.items():
            if not self.avail_fn(eid):
                continue
            d = date.fromisoformat(r["settled_at"]) if r["settled_at"] else self.w.nat[eid]
            if abs((d - self.D).days) <= days:
                cand.append((abs((d - self.D).days), d, eid))
        cand.sort(key=lambda t: (t[0], t[1], net(self.w.by_id[t[2]]), t[2]))
        rows = [{"id": self._label(e), "type": self.w.by_id[e]["type"], "date": d.isoformat(),
                 "net": net(self.w.by_id[e]), "has_settlement_id": bool(self.w.by_id[e]["settlement_id"]),
                 "in_matcher_group": e in mine} for _, d, e in cand[:40]]
        return {"total": len(cand), "shown": len(rows), "rows": rows}

    def try_deduction(self, kind, value):
        v = self._num(value)
        if kind == "flat_paise":
            d = int(round(v))
        elif kind == "percent":
            if not 0 <= v < 100:
                raise ValueError("percent out of range")
            d = int(round(self.A / (1 - v / 100.0) * v / 100.0))
        else:
            return {"error": "kind must be flat_paise or percent"}
        if d < 0:
            return {"error": "deduction must be >= 0"}
        self.adj, self.adj_desc = d, "%s=%s" % (kind, value)
        ok, why = guard(self._gross(d), self.A, d, 1)        # cap check only: sum is exact by construction
        if not ok:
            return {"found": False, "deduction_paise": d, "reason": "guard rejected: " + why}
        sols = []
        for s in self._sources("base"):
            sols.extend(s.lookup(self._gross(d)))
        return dict(self._finish("try_deduction", d, sols), deduction_paise=d)

    def try_merge_previous_day(self):
        d = self.adj
        sols = []
        for s in self._sources("merge"):
            sols.extend(s.lookup(self._gross(d)))
        return self._finish("try_merge_previous_day", d, sols)

    def try_remove_rows(self, max_k=MAX_K):
        k = int(max(1, min(MAX_K, self._num(max_k))))
        rows = self._pred_rows()
        if len(rows) < 2:
            return {"found": False, "reason": "the matcher's group has fewer than 2 rows"}
        vals = [net(r) for r in rows]
        sols = []
        for xs in _find_subsets(vals, sum(vals) - self._gross(self.adj), k):
            keep = frozenset(r["entity_id"] for i, r in enumerate(rows) if i not in xs)
            if keep and xs:
                sols.append((len(xs), keep))
        return self._finish("try_remove_rows", self.adj, sols)

    def accept(self, candidate_id):
        c = self.cands.get(candidate_id) if isinstance(candidate_id, str) else None
        if c is None:
            return {"accepted": False, "reason": "unknown candidate_id; only ids returned by a tool can be accepted"}
        if not all(i in self.w.by_id and self.avail_fn(i) for i in c["ids"]):
            return {"accepted": False, "reason": "rows no longer available"}
        ok, why = guard(sum(net(self.w.by_id[i]) for i in c["ids"]), self.A, c["d"], c["n_sol"])
        if not ok:
            return {"accepted": False, "reason": "guard rejected: " + why}
        self.accepted = c
        return {"accepted": True}

    def dispatch(self, tool, args):
        a = args if isinstance(args, dict) else {}
        try:
            if tool == "show_residual":
                return self.show_residual()
            if tool == "list_unmatched_rows":
                return self.list_unmatched_rows(a.get("days", 3))
            if tool == "try_deduction":
                return self.try_deduction(a.get("kind"), a.get("value"))
            if tool == "try_merge_previous_day":
                return self.try_merge_previous_day()
            if tool == "try_remove_rows":
                return self.try_remove_rows(a.get("max_k", MAX_K))
            if tool == "accept":
                return self.accept(a.get("candidate_id"))
        except (TypeError, ValueError, KeyError, OverflowError):
            return {"error": "bad arguments for " + str(tool)}
        return {"error": "unknown tool; use one of " + ", ".join(TOOLS) + " or give_up"}


# --------------------------------------------------------------------------------------- policies
def run_scripted(inv):
    """Fixed order, fixed grid, no LLM. Every grid point calls the three search tools; afterwards the guard-passing
    candidates are ranked by how few rows they change, and accept() is called only if the best level is one unique set."""
    calls = 0
    grid = [("flat_paise", v) for v in FLAT_GRID] + [("percent", v) for v in PCT_GRID]
    for kind, v in grid:
        inv.dispatch("try_deduction", {"kind": kind, "value": v})
        inv.dispatch("try_merge_previous_day", {})
        inv.dispatch("try_remove_rows", {"max_k": MAX_K})
        calls += 3
    if inv.cands:
        best = min(c["edits"] for c in inv.cands.values())
        top = {c["ids"]: cid for cid, c in inv.cands.items() if c["edits"] == best}
        if len(top) == 1:
            inv.dispatch("accept", {"candidate_id": next(iter(top.values()))})
    return {"steps": calls, "no_answer": False, "gave_up": inv.accepted is None}


SYSTEM = (
    "You investigate ONE bank settlement credit (amount in paise) that an automated matcher could not fully explain. "
    "You may call one tool per step, at most 5 steps. Reply with ONLY compact JSON: {\"tool\": NAME, \"args\": {...}} "
    "or {\"tool\": \"give_up\"}.\n"
    "Tools:\n"
    "show_residual {} : the credit, its date, the matcher's current rows and the residual in paise.\n"
    "list_unmatched_rows {\"days\": int} : free rows near the credit date (ids r1.., type, date, net).\n"
    "try_deduction {\"kind\": \"flat_paise\"|\"percent\", \"value\": number} : search for rows that add up to credit + "
    "that deduction (a bank charge or a withholding percent such as 0.1).\n"
    "try_merge_previous_day {} : search the union of this settlement day and the previous one.\n"
    "try_remove_rows {\"max_k\": int} : try dropping up to max_k rows from the matcher's group.\n"
    "accept {\"candidate_id\": \"c1\"} : finalise a candidate that a tool returned. Nothing else can be accepted.\n"
    "A candidate is only accepted if, after the stated deduction, it adds up to within 2 paise, it is unique, and the "
    "deduction is at most 1% of the credit or at most 5000 paise. If rows exceed the credit by a small amount, try a "
    "deduction near that residual; if they fall short, try merge or removal. Give up when nothing fits."
)


def parse_call(text):
    """JSON {"tool":..,"args":{..}} from model text, else None."""
    if not isinstance(text, str):
        return None
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b < a:
        return None
    try:
        d = json.loads(text[a:b + 1])
    except ValueError:
        return None
    if not isinstance(d, dict) or not isinstance(d.get("tool"), str):
        return None
    if d["tool"] != "give_up" and d["tool"] not in TOOLS:
        return None
    return d["tool"], (d.get("args") if isinstance(d.get("args"), dict) else {})


def _prompt(inv, hist):
    s = "Bank credit: %d paise on %s, not fully matched.\n" % (inv.A, inv.line["date"])
    for i, (tool, args, res) in enumerate(hist, 1):
        s += "Step %d: %s %s -> %s\n" % (i, tool, json.dumps(args), json.dumps(res)[:1500])
    return s + "Step %d: reply with JSON only." % (len(hist) + 1)


def run_llm(inv, chat, max_steps=MAX_STEPS):
    """chat(system, user, validate) -> text or None. None / unparseable replies end the line as no_answer."""
    hist, out = [], {"steps": 0, "no_answer": False, "gave_up": False, "calls": 0}
    for _ in range(max_steps):
        text = chat(SYSTEM, _prompt(inv, hist), validate=lambda t: parse_call(t) is not None)
        out["calls"] += 1
        call = parse_call(text)
        if call is None:
            out["no_answer"] = True
            break
        out["steps"] += 1
        tool, args = call
        if tool == "give_up":
            out["gave_up"] = True
            break
        hist.append((tool, args, inv.dispatch(tool, args)))
        if inv.accepted:
            break
    return out


# --------------------------------------------------------------------------------------- merge into the matcher result
def residual_lines(bank_lines, pred):
    return [L for L in sorted(bank_lines, key=_obs_key) if is_residual(pred.get(L["line_id"]))]


def pick_subset(lines, max_lines):
    """Evenly strided, observable-order subset (no look at outcomes)."""
    if max_lines is None or max_lines >= len(lines):
        return list(lines)
    return [lines[int(i * len(lines) / max_lines)] for i in range(max_lines)]


def improve(views, pred, policy, chat=None, lines=None):
    """Apply `policy` ('scripted' | 'llm') to residual lines. A line's entities are replaced only if the guard accepted
    a candidate. Returns (new_pred, per_line_records)."""
    world = World(views["recon_rows"])
    owner = {e: lid for lid, p in pred.items() for e in p["entities"]}
    new = {lid: dict(p) for lid, p in pred.items()}
    todo = lines if lines is not None else residual_lines(views["bank_lines"], pred)
    recs = []
    for L in todo:
        lid = L["line_id"]
        inv = Investigator(world, L, pred[lid], lambda e, lid=lid: owner.get(e) in (None, lid))
        out = run_scripted(inv) if policy == "scripted" else run_llm(inv, chat)
        out = dict(out, line_id=lid, layer=pred[lid]["layer"], accepted=inv.accepted is not None)
        if inv.accepted:
            for e in pred[lid]["entities"]:
                owner.pop(e, None)
            ids = sorted(inv.accepted["ids"])
            for e in ids:
                owner[e] = lid
            new[lid] = {"entities": ids, "layer": "agent-" + policy, "partial": False}
            out["entities"] = ids
            out["deduction_paise"] = inv.accepted["d"]
        recs.append(out)
    return new, recs
