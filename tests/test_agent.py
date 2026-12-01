import json
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sim.generate import generate
from inject.inject import build_views
from match import matcher
from match.matcher import net, _find_subsets
from eval.metrics import score
from eval import agent_eval
from explain import agent


# ------------------------------------------------------------------ helpers
def _world(seed=5, n=3000, classes=None, extra=None):
    ents, setl = generate(n, seed)
    views, truth, _ = build_views(ents, setl, seed, classes=classes if classes is not None else {}, extra_classes=extra)
    pm = matcher.match(views["recon_rows"], views["bank_lines"])
    return views, truth, pm


def _inv(views, pm, line, owner=None):
    w = agent.World(views["recon_rows"])
    lid = line["line_id"]
    owner = owner if owner is not None else {e: l for l, p in pm.items() for e in p["entities"] if l != lid}
    return agent.Investigator(w, line, pm[lid], lambda e: owner.get(e) in (None, lid))


def _flat_charge(amount_paise):
    def cls(ctx, rng, p):
        for s in ctx["settlements"]:
            if rng.random() < p["per_settlement"] and ctx["line_of"][s.id]["amount"] == s.net:
                ctx["line_of"][s.id]["amount"] -= amount_paise
                ctx["tag"](s.id, "t_flat")
    return cls


def _pct_deduction(rate):
    def cls(ctx, rng, p):
        for s in ctx["settlements"]:
            if rng.random() < p["per_settlement"] and ctx["line_of"][s.id]["amount"] == s.net and s.net >= 10000:
                ctx["line_of"][s.id]["amount"] -= int(round(rate * s.net))
                ctx["tag"](s.id, "t_pct")
    return cls


def _exact(pred, truth, tag):
    ok = tot = 0
    for lid, t in truth.items():
        if tag in t["classes"] and not t.get("duplicate_of"):
            tot += 1
            ok += set(pred[lid]["entities"]) == set(t["entities"]) - set(t["missing"])
    return ok, tot


# ------------------------------------------------------------------ guard
def test_guard_rejects_non_unique_and_out_of_bound():
    assert agent.guard(10000, 9000, 1000, 1)[0]
    assert not agent.guard(10000, 9000, 1000, 2)[0]            # not unique
    assert not agent.guard(10000, 9000, 1000, 0)[0]
    assert not agent.guard(10005, 9000, 1000, 1)[0]            # residual 5 paise
    assert agent.guard(10002, 9000, 1000, 1)[0]                # residual exactly 2 is fine
    assert not agent.guard(9000, 9000, -10, 1)[0]              # negative deduction
    # 6000 paise on a 2,000,000 credit: 0.3% -> allowed by the 1% rule; 6000 on 100,000 credit: 6% -> rejected
    assert agent.guard(2_006_000, 2_000_000, 6000, 1)[0]
    assert not agent.guard(106_000, 100_000, 6000, 1)[0]


# ------------------------------------------------------------------ tools cannot assign rows by assertion
def test_accept_only_takes_tool_produced_candidates():
    views, truth, pm = _world(classes={})
    line = next(l for l in views["bank_lines"] if pm[l["line_id"]]["entities"])
    inv = _inv(views, pm, line)
    some_ids = pm[line["line_id"]]["entities"][:2]
    for bad in (some_ids, some_ids[0], "c1", "r1", None, {"ids": some_ids}, 7):
        assert inv.dispatch("accept", {"candidate_id": bad})["accepted"] is False
    assert inv.dispatch("accept", {"rows": some_ids})["accepted"] is False
    assert inv.accepted is None
    assert inv.dispatch("nonsense", {})["error"]
    assert inv.dispatch("try_deduction", {"kind": "flat_paise", "value": "x"})["error"]
    assert inv.dispatch("try_deduction", {"kind": "bogus", "value": 5})["error"]


def test_tampered_candidate_fails_guard_on_accept():
    views, truth, pm = _world(classes={"t_flat": {"per_settlement": 0.5}}, extra={"t_flat": _flat_charge(3000)})
    hit = None
    for L in agent.residual_lines(views["bank_lines"], pm):
        inv = _inv(views, pm, L)
        r = inv.dispatch("try_deduction", {"kind": "flat_paise", "value": 3000})
        if r.get("found"):
            hit = inv, r
            break
    assert hit, "expected at least one recoverable 3000-paise charge"
    inv, r = hit
    inv.cands[r["candidate_id"]]["d"] = 0         # lie about the deduction after the fact
    assert inv.dispatch("accept", {"candidate_id": r["candidate_id"]})["accepted"] is False
    assert inv.accepted is None


# ------------------------------------------------------------------ scripted policy recovery
def test_scripted_recovers_flat_charge():
    views, truth, pm = _world(seed=5, n=6000, classes={"t_flat": {"per_settlement": 0.4}},
                              extra={"t_flat": _flat_charge(3000)})
    before = _exact(pm, truth, "t_flat")
    new, recs = agent.improve(views, pm, "scripted")
    after = _exact(new, truth, "t_flat")
    assert before[1] > 5
    assert after[0] > before[0]
    assert score(new, truth)["entity_recall"] > score(pm, truth)["entity_recall"]
    assert score(new, truth)["entity_precision"] >= score(pm, truth)["entity_precision"] - 0.005


def test_scripted_recovers_percent_deduction():
    views, truth, pm = _world(seed=6, n=6000, classes={"t_pct": {"per_settlement": 0.5}},
                              extra={"t_pct": _pct_deduction(0.009)})
    before = _exact(pm, truth, "t_pct")
    new, recs = agent.improve(views, pm, "scripted")
    after = _exact(new, truth, "t_pct")
    assert before[1] > 5
    assert after[0] > before[0]
    assert score(new, truth)["entity_precision"] >= score(pm, truth)["entity_precision"] - 0.005
    assert any(r["accepted"] for r in recs)


def test_sorted_drop_engine_agrees_with_matcher_subset_helper():
    views, truth, pm = _world(classes={})
    g = next(rows for rows in agent.World(views["recon_rows"]).groups.values() if len(rows) >= 6)[:12]
    src = agent._Source(g, max_k=3)
    vals = [net(r) for r in g]
    rng = random.Random(1)
    for _ in range(20):
        i = tuple(sorted(rng.sample(range(len(g)), 2)))
        target = sum(vals) - vals[i[0]] - vals[i[1]]
        mine = {ids for _, ids in src.lookup(target)}
        ref = {frozenset(r["entity_id"] for j, r in enumerate(g) if j not in xs)
               for xs in _find_subsets(vals, sum(vals) - target, 3) if len(xs) < len(g)}
        assert mine == ref


# ------------------------------------------------------------------ LLM loop with a mocked model (no network)
class FakeChat:
    def __init__(self, replies):
        self.replies, self.n = list(replies), 0
        self.stats = {}

    def __call__(self, system, user, validate=None):
        self.n += 1
        return self.replies.pop(0) if self.replies else None


def _any_line():
    views, truth, pm = _world(classes={})
    line = next(l for l in views["bank_lines"] if pm[l["line_id"]]["entities"])
    return _inv(views, pm, line)


def test_llm_loop_is_capped_at_five_steps():
    inv = _any_line()
    chat = FakeChat(['{"tool": "show_residual", "args": {}}'] * 20)
    out = agent.run_llm(inv, chat)
    assert out["steps"] == 5 and chat.n == 5 and not out["no_answer"]


def test_llm_noanswer_and_unparseable_are_counted_not_success():
    inv = _any_line()
    assert agent.run_llm(inv, FakeChat([None]))["no_answer"] is True
    assert agent.run_llm(inv, FakeChat(["I think it is a bank fee"]))["no_answer"] is True
    assert agent.run_llm(inv, FakeChat(['{"tool": "delete_everything"}']))["no_answer"] is True
    assert inv.accepted is None


def test_llm_cannot_accept_invented_candidate_or_rows():
    inv = _any_line()
    ids = inv.pred["entities"][:3]
    chat = FakeChat([json.dumps({"tool": "accept", "args": {"candidate_id": "c7"}}),
                     json.dumps({"tool": "accept", "args": {"row_ids": ids}}),
                     '{"tool": "give_up"}'])
    out = agent.run_llm(inv, chat)
    assert out["gave_up"] and inv.accepted is None


def test_llm_happy_path_with_mocked_replies():
    views, truth, pm = _world(classes={"t_flat": {"per_settlement": 0.5}}, extra={"t_flat": _flat_charge(3000)})
    for L in agent.residual_lines(views["bank_lines"], pm):
        inv = _inv(views, pm, L)
        r = inv.dispatch("try_deduction", {"kind": "flat_paise", "value": 3000})
        if r.get("found"):
            inv2 = _inv(views, pm, L)
            chat = FakeChat(['{"tool":"try_deduction","args":{"kind":"flat_paise","value":3000}}',
                             '{"tool":"accept","args":{"candidate_id":"c1"}}'])
            out = agent.run_llm(inv2, chat)
            assert inv2.accepted is not None and out["steps"] == 2
            return
    pytest.fail("no recoverable line found")


def test_improve_replaces_only_on_acceptance_and_never_touches_clean_lines():
    views, truth, pm = _world(classes={"t_flat": {"per_settlement": 0.4}}, extra={"t_flat": _flat_charge(3000)})
    new, recs = agent.improve(views, pm, "llm", chat=FakeChat([None] * 1000))
    assert new == pm                                    # all no_answer -> unchanged
    new2, _ = agent.improve(views, pm, "scripted")
    res = {L["line_id"] for L in agent.residual_lines(views["bank_lines"], pm)}
    for lid in pm:
        if lid not in res:
            assert new2[lid] == pm[lid]


# ------------------------------------------------------------------ one-shot guard and truth isolation
def test_test_flag_refuses_second_run(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("NETOUT_RESULTS", str(tmp_path))
    (tmp_path / "agent_test.json").write_text("{}")
    called = []
    monkeypatch.setattr(agent_eval, "evaluate", lambda *a, **k: called.append(1))
    with pytest.raises(SystemExit) as e:
        agent_eval.main(["--test"])
    assert e.value.code not in (0, None)
    assert not called
    assert (tmp_path / "agent_test.json").read_text() == "{}"


def test_test_flag_rejects_nollm_and_maxlines(tmp_path, monkeypatch):
    monkeypatch.setenv("NETOUT_RESULTS", str(tmp_path))
    monkeypatch.setattr(agent_eval, "evaluate", lambda *a, **k: pytest.fail("must not run"))
    for extra in (["--no-llm"], ["--max-lines", "3"]):
        with pytest.raises(SystemExit) as e:
            agent_eval.main(["--test"] + extra)
        assert e.value.code not in (0, None)
    assert not os.path.exists(tmp_path / "agent_test.json")


def test_agent_sources_never_mention_truth_columns():
    here = os.path.join(os.path.dirname(__file__), "..", "explain")
    for fn in ("agent.py", "agent_llm.py"):
        src = open(os.path.join(here, fn), encoding="utf-8").read().lower()
        for word in ("truth", "classes", "missing", "duplicate_of"):
            assert word not in src, (fn, word)
