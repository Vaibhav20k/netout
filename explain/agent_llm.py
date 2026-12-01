"""Chat client for the residual investigator. Follows explain/llm.py conventions.

Key from env OPENROUTER_API_KEY (or the local .env via llm._load_env); never printed or logged. Responses are cached
on disk under results/llm_cache by prompt hash (file prefix "agent_"). Pacing: at most one network call per PACE
seconds. A 429 / HTTP error / unparseable reply on every model returns None, which the caller counts as no_answer.
"""
import hashlib
import json
import os
import time
import urllib.error
import urllib.request

from explain import llm as _llm

PACE = 3.0
URL = "https://openrouter.ai/api/v1/chat/completions"


class ChatClient:
    def __init__(self, pace=PACE, models=None, timeout=60, cache_dir=None):
        _llm._load_env()
        self.key = os.environ.get("OPENROUTER_API_KEY")
        override = os.environ.get("OPENROUTER_MODEL")
        self.models = list(models) if models else ([override] if override else list(_llm.MODELS))
        self.pace, self.timeout = pace, timeout
        self.cache_dir = cache_dir or _llm.CACHE
        self.stats = {}
        self._last = 0.0
        self._dead = set()          # models that answered 401/403/404: not retried in this run
        self._fail_streak = 0
        self.daily_exhausted = False

    def _bump(self, k):
        self.stats[k] = self.stats.get(k, 0) + 1

    def _post(self, model, system, user):
        body = json.dumps({"model": model, "temperature": 0, "max_tokens": 250,
                           "messages": [{"role": "system", "content": system},
                                        {"role": "user", "content": user}]}).encode()
        req = urllib.request.Request(URL, data=body, headers={"Authorization": "Bearer " + self.key,
                                                              "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.load(r)["choices"][0]["message"].get("content") or ""

    def __call__(self, system, user, validate=None):
        """Return reply text, or None (no_answer). `validate(text)` must return a true value for a reply to count."""
        validate = validate or (lambda t: True)
        os.makedirs(self.cache_dir, exist_ok=True)
        h = hashlib.sha256((system + "\x00" + user).encode()).hexdigest()[:24]
        cp = os.path.join(self.cache_dir, "agent_" + h + ".json")
        if os.path.exists(cp):
            try:
                text = json.load(open(cp, encoding="utf-8"))["text"]
                if validate(text):
                    self._bump("cached")
                    return text
            except (ValueError, KeyError, OSError):
                pass
        if not self.key:
            self._bump("no_key")
            return None
        if self.daily_exhausted:
            self._bump("no_answer_calls")
            return None
        for m in self.models:
            if self.daily_exhausted:
                break
            if m in self._dead:
                continue
            wait = self.pace - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            if self._fail_streak >= 3:       # persistent rate limiting: back off instead of hammering
                time.sleep(30)
            self._last = time.monotonic()
            self._bump("requests")
            try:
                text = self._post(m, system, user)
            except urllib.error.HTTPError as e:
                self._bump("http_%d" % e.code)
                self._fail_streak += 1
                if e.code == 429:
                    try:
                        if b"per-day" in e.read(600):
                            self.daily_exhausted = True     # free daily quota gone: stop calling, count no_answer
                    except Exception:
                        pass
                if e.code in (401, 403, 404):
                    self._dead.add(m)
                continue
            except Exception:
                self._bump("errors")
                self._fail_streak += 1
                continue
            if not validate(text):
                self._bump("unparseable")
                self._fail_streak += 1
                continue
            self._fail_streak = 0
            self._bump("calls")
            with open(cp, "w", encoding="utf-8") as f:
                json.dump({"text": text, "model": m}, f)
            return text
        self._bump("no_answer_calls")
        return None
