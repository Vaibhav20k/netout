/* netout demo: renders every number from window.NETOUT (demo/data.js). No metric is hard-coded here. */
(function () {
  "use strict";

  // Stated criteria (not measurements): the pre-set bar and the "very low" threshold used for flags.
  var BAR = { recall: 0.8, precision: 0.99 };
  var LOW = 0.5;
  var MINUS = "−";

  var N = window.NETOUT;
  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function add(parent) {
    for (var i = 1; i < arguments.length; i++) { if (arguments[i]) parent.append(arguments[i]); }
    return parent;
  }
  function get(path) {
    var o = N, parts = path.split(".");
    for (var i = 0; i < parts.length; i++) { if (o == null) return undefined; o = o[parts[i]]; }
    return o;
  }
  function pct(x) { return typeof x === "number" ? (x * 100).toFixed(1) + "%" : "n/a"; }
  function pts(x) { return (x * 100).toFixed(1) + " points"; }
  function int(x) { return typeof x === "number" ? x.toLocaleString("en-IN") : "n/a"; }
  function inr(paise) {
    var neg = paise < 0, p = Math.abs(paise);
    var r = Math.floor(p / 100), q = String(p % 100).padStart(2, "0"), s = String(r);
    if (s.length > 3) {
      var rest = s.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
      s = rest + "," + s.slice(-3);
    }
    return (neg ? MINUS : "") + s + "." + q;
  }
  function rupee(p) { return (p < 0 ? MINUS : "") + "₹" + inr(Math.abs(p)); }
  function meetsBar(m) { return m.entity_recall >= BAR.recall && m.entity_precision >= BAR.precision; }
  function barText() { return pct(BAR.recall) + " recall at " + pct(BAR.precision) + " precision"; }
  function title(s) { return s.replace(/_/g, " "); }

  function fail(target, msg) {
    var box = typeof target === "string" ? $(target) : target;
    if (!box) return;
    box.replaceChildren(el("p", "err", msg));
  }

  function th(text, scope, cls) { var h = el("th", cls || "", text); h.scope = scope; return h; }
  function td(text, cls) { return el("td", cls || "num", text); }
  function wrapTable(t, label) {
    var w = el("div", "tbl-wrap");
    w.tabIndex = 0; w.setAttribute("role", "region"); w.setAttribute("aria-label", label);
    w.append(t); return w;
  }
  function caption(t, main, sub) {
    var c = el("caption", "", main);
    if (sub) c.append(el("span", "cap-sub", sub));
    t.append(c);
  }
  function headRow(cols) {
    var thead = el("thead"), tr = el("tr");
    cols.forEach(function (c, i) { tr.append(th(c, "col", i === 0 ? "l" : "")); });
    thead.append(tr); return thead;
  }

  // ---------- 1. headline ----------
  function renderHeadline() {
    var m = get("heldout3_clean_v2.default.matcher"), b = get("heldout3_clean_v2.default.baseline");
    if (!m || !b) return fail("headline-body", "Headline numbers are missing from data.js.");
    $("hl-num").textContent = pct(m.entity_recall);
    $("hl-what").textContent = "entity recall on held-out set 3, clean run, default profile, at " + pct(m.entity_precision) + " precision.";
    $("hl-base").textContent = "A naive amount-and-date baseline scores " + pct(b.entity_recall) + " recall at " + pct(b.entity_precision) + " precision on the same set. " +
      (meetsBar(m) ? "This run meets" : "This run does not meet") + " the stated bar of " + barText() + ".";
    var v0 = get("heldout1_firstlook_v0.default.matcher"), v1 = get("heldout2_firstlook_v1.default.matcher");
    if (v0 && v1) {
      $("hl-caveat").textContent = "Caveat: synthetic data, one seed. On first look the same project scored " + pct(v0.entity_recall) +
        " recall on held-out 1 and " + pct(v1.entity_recall) + " on held-out 2, and the matcher was changed after each. Both first looks are in the table below.";
    }
  }

  // ---------- 2. results ----------
  var SETS = [
    { key: "own", label: "Own set", sub: "classes the matcher was built against" },
    { key: "heldout1_firstlook_v0", label: "Held-out 1, first look", sub: "matcher v0" },
    { key: "heldout2_firstlook_v1", label: "Held-out 2, first look", sub: "matcher v1" },
    { key: "heldout3_clean_v2", label: "Held-out 3, clean run", sub: "matcher v2.1 (v2 frozen first, same headline)" },
    { key: "heldout4_human_v21", label: "Held-out 4, written by a friend", sub: "matcher v2.1, one run, class author blind to the matcher (unverified)" }
  ];

  function resultsTable(profile) {
    var t = el("table", "rtbl");
    caption(t, profile.charAt(0).toUpperCase() + profile.slice(1) + " profile",
      "Entity-level recall and precision. Bar: " + barText() + ".");
    t.append(headRow(["Set", "Matcher recall", "Matcher precision", "Baseline recall", "Baseline precision"]));
    var tb = el("tbody");
    SETS.forEach(function (s) {
      var d = get(s.key + "." + profile);
      if (!d) return;
      var tr = el("tr"), h = th(s.label, "row");
      var st = el("span", "sub", s.sub + ". ");
      var verdict = el("span", meetsBar(d.matcher) ? "" : "fail", meetsBar(d.matcher) ? "Meets the bar." : "Misses the bar.");
      st.append(verdict); h.append(st);
      tr.append(h, td(pct(d.matcher.entity_recall), "num m"), td(pct(d.matcher.entity_precision), "num m"),
        td(pct(d.baseline.entity_recall)), td(pct(d.baseline.entity_precision)));
      tb.append(tr);
    });
    t.append(tb);
    return wrapTable(t, "Results table, " + profile + " profile");
  }

  function renderResults() {
    var slot = $("results-tables");
    if (!get("own")) return fail(slot, "Results are missing from data.js.");
    slot.replaceChildren(resultsTable("default"), resultsTable("hard"));
    var own = get("own.default");
    $("res-scale").textContent = int(own.n_payments) + " payments and about " + int(own.n_settlements) +
      " settlements per set in the default profile (" + int(get("own.hard.n_settlements")) + " in the hard profile).";
  }

  // ---------- 3. walkthrough ----------
  function net(r) {
    var a = r.amount;
    if (r.type === "payment") return a - (r.fee || 0) - (r.tax || 0);
    if (r.type === "reversal") return a;
    return -a; // refund, dispute, adjustment
  }
  var LABEL_NOTES = {
    missing_utr: function (s) { return s.line.utr == null ? "The bank line carries no UTR (utr is null), so it cannot be matched on the UTR key." : "The UTR was removed from the bank line."; },
    fee_gst_bundled: function (s) {
      var p = s.rows.filter(function (r) { return r.type === "payment" && r.fee == null && r.tax == null; });
      return p.length ? "Payment rows carry null fee and tax, so the net of such a row is its amount." : "Fee and GST are not shown separately on the payment rows.";
    }
  };
  function layerNote(layer) {
    if (/^L1/.test(layer)) return "Layer 1, exact keys. This variant sums rows that share a key and checks the sum against the credit.";
    if (/^L2/.test(layer)) return "Layer 2, single row.";
    if (/^L3/.test(layer)) return "Layer 3, many-to-one subset search.";
    return "";
  }

  // Top-to-bottom tie-out: gross payments to net, compared with the bank credit.
  // Every figure is a sum over the matched rows; the last column says which rows it comes from.
  function renderTie(s, rows) {
    function sum(f) { return rows.filter(f).reduce(function (a, r) { return a + r.amount; }, 0); }
    function ids(f) { var x = rows.filter(f); return x.length ? x.length + " row" + (x.length > 1 ? "s" : "") + ": " + x.slice(0, 3).map(function (r) { return r.entity_id; }).join(", ") + (x.length > 3 ? ", ..." : "") : "none"; }
    var pay = function (r) { return r.type === "payment"; };
    var gross = sum(pay);
    var fee = rows.filter(pay).reduce(function (a, r) { return a + (r.fee || 0); }, 0);
    var gst = rows.filter(pay).reduce(function (a, r) { return a + (r.tax || 0); }, 0);
    var bundled = sum(function (r) { return r.type === "adjustment"; });
    var refunds = sum(function (r) { return r.type === "refund"; });
    var disputes = sum(function (r) { return r.type === "dispute"; });
    var reversals = sum(function (r) { return r.type === "reversal"; });
    var netTotal = gross - fee - gst - bundled - refunds - disputes + reversals;
    var diff = s.line.amount - netTotal;
    var t = el("table", "wtbl");
    caption(t, "Tie-out to the bank credit", "Gross payments to net, then against the credit. Amounts in rupees. The last column traces each line to its source rows.");
    t.append(headRow(["Line", "Amount", "Source rows"]));
    var tb = el("tbody");
    [["Gross payments", gross, pay, "+"],
     ["Platform fee on payments", -fee, pay, MINUS],
     ["GST on that fee", -gst, pay, MINUS],
     ["Fee and GST bundled in an adjustment row", -bundled, function (r) { return r.type === "adjustment"; }, MINUS],
     ["Refunds", -refunds, function (r) { return r.type === "refund"; }, MINUS],
     ["Dispute deductions", -disputes, function (r) { return r.type === "dispute"; }, MINUS],
     ["Dispute reversals", reversals, function (r) { return r.type === "reversal"; }, "+"]].forEach(function (p) {
      var tr = el("tr"), h = th(p[0], "row");
      tr.append(h, td(inr(p[1])), el("td", "small muted", ids(p[2])));
      tb.append(tr);
    });
    var tf = el("tfoot");
    [["Net from rows", netTotal, ""], ["Bank credit (UTR " + (s.line.utr == null ? "not on the statement" : s.line.utr) + ", " + s.line.date + ")", s.line.amount, ""],
     ["Difference (credit minus net from rows)", diff, ""]].forEach(function (p) {
      var tr = el("tr"); tr.append(th(p[0], "row"), td(inr(p[1]), "num m"), el("td"));
      tf.append(tr);
    });
    t.append(tb, tf);
    var wrap = wrapTable(t, "Tie-out to the bank credit");
    wrap.classList.add("wtbl-wrap");
    var msg;
    if (diff === 0) {
      msg = "The credit ties to the net from the rows exactly. Nothing is left to explain.";
    } else {
      var base = gross - refunds, tds = Math.round(base * 0.001 / 100) * 100;
      var hyp = [];
      if (Math.abs(diff) <= 50) hyp.push("GST or rupee rounding (within 50 paise)");
      if (tds && Math.abs(Math.abs(diff) - tds) <= 100) hyp.push("TDS under section 194-O at 0.1% of gross payments minus refunds (about " + rupee(tds) + ")");
      msg = "The credit is " + rupee(Math.abs(diff)) + (diff < 0 ? " short of" : " above") + " the net from the rows. " +
        (hyp.length ? "Possible explanation: " + hyp.join("; ") + ". These are hypotheses, not findings." : "No known cause fits, so the line is flagged as unexplained instead of being forced to match.");
    }
    var note = el("p", diff === 0 ? "" : "fail", msg);
    var caveat = el("p", "small muted", "netout computes the GST total from the rows. It does not compare it with the gateway's tax invoice, so do not use it to claim input tax credit without that check.");
    var box = el("div", "tie");
    box.append(wrap, note, caveat);
    return box;
  }

  function renderWalk() {
    var s = get("sample"), slot = $("walk-body");
    if (!s || !s.rows) return fail(slot, "The sample settlement is missing from data.js.");
    var rows = s.rows.slice(), total = 0;
    rows.forEach(function (r) { r._net = net(r); total += r._net; });

    $("walk-credit").textContent = rupee(s.line.amount);
    var dl = $("walk-line");
    dl.replaceChildren();
    [["Date", s.line.date], ["Narration", s.line.narration], ["UTR", s.line.utr == null ? "none (null)" : s.line.utr], ["Line id", s.line.line_id]].forEach(function (p) {
      dl.append(el("dt", "", p[0]), el("dd", "", p[1]));
    });

    var t = el("table", "wtbl");
    caption(t, "Rows matched to this credit", "Amounts in rupees. Net is computed in the browser from the net rule below.");
    t.append(headRow(["Row and date", "Amount", "Fee", "Tax", "Net"]));
    var tb = el("tbody");
    rows.forEach(function (r) {
      var tr = el("tr"), h = th(r.type, "row"); h.append(el("span", "sub", r.created_at), el("span", "sub mono", r.entity_id));
      tr.append(h, td(inr(r.amount)), td(r.fee == null ? "null" : inr(r.fee)), td(r.tax == null ? "null" : inr(r.tax)), td(inr(r._net), "num m"));
      tb.append(tr);
    });
    var tf = el("tfoot"), fr = el("tr"), fh = th("Sum of net", "row");
    fr.append(fh, el("td"), el("td"), el("td"), td(inr(total)));
    tf.append(fr); t.append(tb, tf);
    var tw = wrapTable(t, "Matched rows and net amounts");
    tw.classList.add("wtbl-wrap");

    var order = rows.slice().sort(function (a, b) { return b._net - a._net; });
    var arith = el("p", "arith");
    order.forEach(function (r, i) {
      var v = inr(Math.abs(r._net));
      arith.append(document.createTextNode(i === 0 ? (r._net < 0 ? MINUS + v : v) : " " + (r._net < 0 ? MINUS : "+") + " " + v));
    });
    arith.append(document.createTextNode(" = "), el("span", "eq", inr(total)));
    var ok = total === s.line.amount;
    var check = el("p", "", "Bank credit " + rupee(s.line.amount) + ". Rows sum to " + rupee(total) + ". " +
      (ok ? "They match to the paisa." : "They differ by " + rupee(total - s.line.amount) + ".") +
      " Residual reported by the matcher: " + rupee(s.residual_paise) + ".");
    if (!ok) check.classList.add("fail");

    var kv = el("dl", "kv");
    kv.append(el("dt", "", "Layer that matched"), el("dd", "", s.layer + ". " + layerNote(s.layer)));
    var dd = el("dd"), ul = el("ul", "chips"); ul.setAttribute("aria-label", "Diagnosis labels");
    (s.labels || []).forEach(function (l) { ul.append(el("li", "", l)); });
    dd.append(ul);
    kv.append(el("dt", "", "Diagnosis labels"), dd);
    var notes = el("div", "prose");
    (s.labels || []).forEach(function (l) {
      var f = LABEL_NOTES[l];
      if (f) notes.append(add(el("p", "small muted"), el("strong", "", title(l) + ". "), document.createTextNode(f(s))));
    });
    notes.append(el("p", "small muted", s.note || ""));

    slot.replaceChildren(renderTie(s, rows), arith, check, tw, kv, notes);
  }

  // ---------- 4. where it fails ----------
  function failBar() {
    var slot = $("fail-bar");
    var v0 = get("heldout1_firstlook_v0"), fin = get("heldout1_final");
    if (!v0) return fail(slot, "Held-out 1 data is missing.");
    var t = el("table", "rtbl");
    caption(t, "Held-out 1 against the bar", "Matcher entity recall and precision. Bar: " + barText() + ".");
    t.append(headRow(["Run", "Default recall", "Default precision", "Hard recall", "Hard precision"]));
    var tb = el("tbody");
    [["First look, matcher v0", v0], ["After the matcher was changed on it", fin]].forEach(function (p) {
      if (!p[1]) return;
      var d = p[1].default.matcher, h = p[1].hard.matcher, tr = el("tr"), hd = th(p[0], "row");
      var ok = meetsBar(d) && meetsBar(h);
      hd.append(el("span", "sub " + (ok ? "" : "fail"), ok ? "Meets the bar." : "Misses the bar."));
      tr.append(hd, td(pct(d.entity_recall), "num m"), td(pct(d.entity_precision), "num m"), td(pct(h.entity_recall), "num m"), td(pct(h.entity_precision), "num m"));
      tb.append(tr);
    });
    t.append(tb);
    var d0 = v0.default.matcher;
    var p = el("p", "prose", "The first look at held-out 1 " + (meetsBar(d0) ? "met" : "failed") + " the stated bar: " + pct(d0.entity_recall) + " recall at " + pct(d0.entity_precision) +
      " precision in the default profile, against a bar of " + barText() + ".");
    if (fin) {
      var f = fin.default.matcher;
      p.append(document.createTextNode(" After the matcher was changed using that failure it scored " + pct(f.entity_recall) + " at " + pct(f.entity_precision) +
        ", " + (meetsBar(f) ? "which meets" : "which still does not meet") + " the bar. Held-out 1 is no longer held out."));
    }
    slot.replaceChildren(p, wrapTable(t, "Held-out 1 against the stated bar"));
  }

  function failBaseline() {
    var slot = $("fail-base"), v1 = get("heldout2_firstlook_v1");
    if (!v1) return fail(slot, "Held-out 2 data is missing.");
    var t = el("table", "rtbl");
    caption(t, "Held-out 2, first look: matcher against naive baseline");
    t.append(headRow(["Profile", "Matcher recall", "Baseline recall", "Difference"]));
    var tb = el("tbody"), below = [];
    ["default", "hard"].forEach(function (pf) {
      var m = v1[pf].matcher, b = v1[pf].baseline, gap = m.entity_recall - b.entity_recall;
      if (gap < 0) below.push(pf);
      var tr = el("tr");
      tr.append(th(pf, "row"), td(pct(m.entity_recall)), td(pct(b.entity_recall)),
        td((gap < 0 ? MINUS : "+") + pts(Math.abs(gap)), "num m " + (gap < 0 ? "fail" : "")));
      tb.append(tr);
    });
    t.append(tb);
    var m = v1.default.matcher, b = v1.default.baseline;
    var p = el("p", "prose");
    p.textContent = below.length
      ? "On the first look at held-out 2, the matcher's recall (" + pct(m.entity_recall) + ") was below the naive baseline's (" + pct(b.entity_recall) + ") in the " + below.join(" and ") + " profile" + (below.length > 1 ? "s" : "") + "."
      : "On the first look at held-out 2, the matcher's recall was not below the naive baseline's.";
    var why = el("p", "prose", "The baseline guesses every payment captured two business days before the bank line, so it recovers many payments but is wrong more often: its precision was " +
      pct(b.entity_precision) + " against the matcher's " + pct(m.entity_precision) + ". The matcher left " + int(v1.default.layers["abstain-partial"] || 0) +
      " lines unmatched on purpose (layer abstain-partial) rather than guess.");
    slot.replaceChildren(p, wrapTable(t, "Held-out 2 matcher against baseline"), why);
  }

  function failSplit() {
    var slot = $("fail-split"), a = get("heldout1_firstlook_v0.default.by_class.split_partial_credit"), b = get("heldout1_final.default.by_class.split_partial_credit");
    if (!a || !b) return fail(slot, "split_partial_credit data is missing.");
    var p = el("p", "prose", "When a bank credit covers only part of a settlement, the amounts alone do not say which rows it covers. Split partial credits are not identifiable from amounts alone. " +
      "On held-out 1 (default profile) the class split_partial_credit scored " + pct(a.recall) + " recall at " + pct(a.precision) + " precision at first look. " +
      "After the matcher was changed to abstain instead of guess it scored " + pct(b.recall) + " recall at " + pct(b.precision) + ". Neither is usable on its own.");
    slot.replaceChildren(p);
  }

  function failClasses() {
    var slot = $("fail-class"), bc = get("heldout3_clean_v2.default.by_class");
    if (!bc) return fail(slot, "Per-class data is missing.");
    var names = Object.keys(bc).sort(function (x, y) { return bc[x].recall - bc[y].recall; });
    var t = el("table", "ctbl");
    caption(t, "Held-out 3, recall by corruption class, default profile", "Lowest first. Bars show recall from 0 to 100%. Classes marked low are under " + pct(LOW) + ".");
    t.append(headRow(["Class", "Lines", "Recall", "Precision"]));
    var tb = el("tbody");
    names.forEach(function (n) {
      var c = bc[n], low = c.recall < LOW, tr = el("tr"), h = th(n, "row", "l");
      h.style.overflowWrap = "anywhere";
      if (low) h.append(el("span", "sub fail", "Low recall"));
      var cell = el("td"), box = el("div", "bar-cell"), bar = el("span", "bar" + (low ? " low" : "")), fill = el("i");
      bar.setAttribute("aria-hidden", "true"); fill.style.width = (c.recall * 100).toFixed(1) + "%"; bar.append(fill);
      box.append(bar, el("span", "v num", pct(c.recall))); cell.append(box);
      tr.append(h, td(int(c.lines)), cell, td(pct(c.precision)));
      tb.append(tr);
    });
    t.append(tb);
    var tds = bc.bank_tds_percent, lines = [];
    var p = el("p", "prose");
    if (tds) {
      p.textContent = "bank_tds_percent is very low: " + pct(tds.recall) + " recall (precision " + pct(tds.precision) + "). The matcher only allows a small flat bank charge, so a percentage deduction taken from a larger settlement falls outside what it will explain, and it abstains.";
    }
    var others = names.filter(function (n) { return n !== "bank_tds_percent" && bc[n].recall < LOW; });
    if (others.length) p.append(document.createTextNode(" Also below " + pct(LOW) + ": " + others.map(function (n) { return n + " (" + pct(bc[n].recall) + ")"; }).join(", ") + "."));
    slot.replaceChildren(p, wrapTable(t, "Recall by class on held-out 3"));
  }

  // ---------- 5. LLM ----------
  function renderLLM() {
    var slot = $("llm-body"), e = get("explain.missing_row_type");
    if (!e) return fail(slot, "LLM measurement is missing from data.js.");
    var t = el("table", "rtbl");
    caption(t, "Naming the type of a missing row", int(e.cases) + " cases. The correct answer is the kind of row that is missing.");
    t.append(headRow(["Method", "Correct", "Answered", "Share of all cases"]));
    var tb = el("tbody"), r1 = el("tr"), r2 = el("tr");
    r1.append(th("Sign rule", "row"), td(int(e.rules_correct)), td(int(e.cases)), td(pct(e.rules_correct / e.cases), "num m"));
    r2.append(th("Free LLM", "row"), td(int(e.llm_correct)), td(int(e.llm_answered)), td(pct(e.llm_correct / e.cases), "num m"));
    tb.append(r1, r2); t.append(tb);
    var verdict = el("p", "prose");
    verdict.append(el("strong", "", "Result: " + e.verdict + ". "),
      document.createTextNode("The sign rule looks at the sign of the unexplained residual. The model answered " + int(e.llm_answered) + " of " + int(e.cases) +
        " cases (rate limit responses in the saved stats: " + int(e.llm_stats && e.llm_stats.http_429) + ") and was right " + int(e.llm_correct) + " times. " +
        "The model is optional phrasing. The rules decide; the model only words the explanation."));
    var list = el("ul", "prose");
    (e.samples || []).forEach(function (s) {
      var li = el("li", "");
      li.append(el("em", "", "“" + s.llm + "”"),
        document.createTextNode(" Residual " + rupee(s.residual_paise) + "; true missing type: " + s.true_kind + "."));
      list.append(li);
    });
    var h = el("h3", "", "Three samples of the model's phrasing");
    slot.replaceChildren(wrapTable(t, "LLM against sign rule"), verdict, h, list);

    var r = get("explain.rules");
    if (r) {
      var rt = el("table", "rtbl");
      caption(rt, "Rule-based diagnosis labels", "Micro precision " + pct(r.micro_precision) + ", micro recall " + pct(r.micro_recall) + " over " + int(get("explain.n_payments")) + " payments (seed " + get("explain.seed") + ").");
      rt.append(headRow(["Label", "True positive", "False positive", "False negative"]));
      var rb = el("tbody");
      Object.keys(r.per_label).forEach(function (k) {
        var c = r.per_label[k], tr = el("tr");
        tr.append(th(k, "row"), td(int(c.tp)), td(int(c.fp)), td(int(c.fn)));
        rb.append(tr);
      });
      rt.append(rb);
      slot.append(wrapTable(rt, "Diagnosis labels"));
    }
  }

  // ---------- 6. misc ----------
  function renderMethodFacts() {
    var o = get("own.default");
    if (!o) return;
    $("m-facts").textContent = "Each set holds " + int(o.n_payments) + " payments in about " + int(o.n_settlements) + " settlements. Scores are entity-level: for each bank line, which payment, refund and dispute rows the matcher says belong to it, compared with the hidden truth.";
  }

  function run() {
    if (!N) {
      document.querySelectorAll("[data-needs-data]").forEach(function (n) {
        n.replaceChildren(el("p", "err", "demo/data.js did not load, so no numbers can be shown. Run python -m eval.make_summary to regenerate it."));
      });
      return;
    }
    [renderHeadline, renderResults, renderWalk, failBar, failBaseline, failSplit, failClasses, renderLLM, renderMethodFacts].forEach(function (f) {
      try { f(); } catch (err) { if (window.console) console.error(f.name, err); }
    });
  }
  run();
})();
