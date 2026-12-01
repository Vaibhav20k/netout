"""LLM layer: only for bank lines the matcher could not fully explain (residual beyond rounding).

Reads OPENROUTER_API_KEY (and optional OPENROUTER_MODEL) from the environment or a local .env. The key is never
printed or logged. Responses are cached on disk by prompt hash. On any failure the caller falls back to rules.
"""
import hashlib
import json
import os
import time
import urllib.request
import urllib.error

ROOT = os.path.join(os.path.dirname(__file__), "..")
CACHE = os.path.join(ROOT, "results", "llm_cache")
MODELS = ["baidu/ernie-5.5-flash-preview:free", "google/gemma-4-31b-it:free", "google/gemma-4-26b-a4b-it:free"]
TYPES = ["payment", "refund", "dispute", "reversal", "unknown"]

SYSTEM = (
    "You help a merchant understand why a bank settlement credit does not match the payment rows. "
    "You are given the unexplained difference in paise (bank credit minus sum of matched rows) and a short summary. "
    "Reply with ONLY compact JSON: {\"missing_type\": one of payment|refund|dispute|reversal|unknown, "
    "\"missing_rupees\": number or null, \"explanation\": one plain sentence for the merchant}. "
    "Rules: positive difference means the bank paid MORE than the rows explain (a payment or reversal row is missing); "
    "negative means the bank paid LESS (a refund or dispute deduction row is missing). If unsure use \"unknown\". "
    "Never invent ids."
)


def _load_env():
    p = os.path.join(ROOT, ".env")
    if os.path.exists(p):
        for ln in open(p, encoding="utf-8"):
            if "=" in ln and not ln.lstrip().startswith("#"):
                k, v = ln.strip().split("=", 1)
                os.environ.setdefault(k, v.strip().strip('"'))


def _call(model, prompt, key, timeout=60):
    body = json.dumps({"model": model, "temperature": 0, "max_tokens": 300,
                       "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=body,
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)["choices"][0]["message"].get("content") or ""


def _parse(text):
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b < 0:
        return None
    try:
        d = json.loads(text[a:b + 1])
    except ValueError:
        return None
    if d.get("missing_type") not in TYPES:
        return None
    return {"missing_type": d["missing_type"], "missing_rupees": d.get("missing_rupees"),
            "explanation": str(d.get("explanation", ""))[:300]}


def explain(summary, stats):
    """summary: text prompt (no ids, no secrets). stats: dict to count calls/failures. Returns dict or None."""
    _load_env()
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        stats["no_key"] = stats.get("no_key", 0) + 1
        return None
    os.makedirs(CACHE, exist_ok=True)
    h = hashlib.sha256(summary.encode()).hexdigest()[:24]
    cp = os.path.join(CACHE, h + ".json")
    if os.path.exists(cp):
        stats["cached"] = stats.get("cached", 0) + 1
        return json.load(open(cp, encoding="utf-8"))
    model = os.environ.get("OPENROUTER_MODEL")
    for m in ([model] if model else MODELS):
        for attempt in range(3):
            try:
                out = _parse(_call(m, summary, key))
                if out:
                    out["model"] = m
                    json.dump(out, open(cp, "w", encoding="utf-8"))
                    stats["calls"] = stats.get("calls", 0) + 1
                    return out
                stats["unparseable"] = stats.get("unparseable", 0) + 1
                break
            except urllib.error.HTTPError as e:
                stats["http_%d" % e.code] = stats.get("http_%d" % e.code, 0) + 1
                time.sleep(4 * (attempt + 1) if e.code == 429 else 1)
                if e.code in (401, 403, 404):
                    break
            except Exception:
                stats["errors"] = stats.get("errors", 0) + 1
                time.sleep(2)
    return None
