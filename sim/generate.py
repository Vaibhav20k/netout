"""Simulator: builds a clean ledger with known ground truth.

Money is integer paise. An entity is anything that moves a merchant's settlement:
payment, refund, dispute deduction, dispute reversal. Each carries `net`, its signed
contribution to the settlement it lands in. A settlement's net is the sum of its entities.
"""
import math
import random
import string
from dataclasses import dataclass, asdict, field
from datetime import date, timedelta

from sim import calibration as C


@dataclass
class Entity:
    id: str
    kind: str            # payment | refund | dispute | reversal
    event_date: str      # ISO date the entity became real (capture, refund, deduction)
    amount: int          # gross paise
    fee: int             # paise (payments only)
    tax: int             # GST on fee, paise
    net: int             # signed paise contribution to the settlement
    method: str = ""
    parent: str = ""     # payment id for refund/dispute/reversal
    settlement_id: str = ""  # TRUTH
    held: bool = False

    def to_dict(self):
        return asdict(self)


@dataclass
class Settlement:
    id: str
    utr: str
    settled_on: str      # ISO date
    net: int = 0
    entity_ids: list = field(default_factory=list)


def is_business_day(d: date) -> bool:
    """Razorpay docs (docs/razorpay-doc-notes.md): Sundays, 2nd/4th Saturdays and bank holidays roll forward."""
    if d.weekday() == 6 or d.isoformat() in C.HOLIDAYS:
        return False
    if d.weekday() == 5 and ((d.day - 1) // 7) in (1, 3):
        return False
    return True


def add_business_days(d: date, n: int) -> date:
    while n > 0:
        d += timedelta(days=1)
        if is_business_day(d):
            n -= 1
    return d


def next_business_day(d: date) -> date:
    while not is_business_day(d):
        d += timedelta(days=1)
    return d


def _utr(rng):
    return "".join(rng.choices(string.ascii_uppercase + string.digits, k=16))


def _amount(rng, catalog_share=0.0):
    if catalog_share and rng.random() < catalog_share:
        return rng.choice(C.PRICE_CATALOG_PAISE)
    a = int(math.exp(rng.gauss(C.AMOUNT_LOGNORMAL_MU, C.AMOUNT_LOGNORMAL_SIGMA)) * 100)
    return max(C.AMOUNT_MIN_PAISE, min(C.AMOUNT_MAX_PAISE, a))


def _pick_method(rng):
    r, acc = rng.random(), 0.0
    for m, p in C.METHOD_MIX.items():
        acc += p
        if r <= acc:
            return m
    return "upi"


def generate(n_payments: int, seed: int, start: str = "2026-05-04", profile: str = "default"):
    """Return (entities, settlements) with truth assignments. Deterministic in `seed`."""
    rng = random.Random(seed)
    pf = C.PROFILES[profile]
    day0 = date.fromisoformat(start)
    n_days = max(10, n_payments // 40)  # ~40 payments/day on average
    weights = [1.0 if (day0 + timedelta(days=i)).weekday() < 5 else C.WEEKEND_FACTOR for i in range(n_days)]
    entities = []
    counter = {"pay": 0, "rfnd": 0, "disp": 0, "rev": 0}

    def eid(prefix, key):
        counter[key] += 1
        return f"{prefix}_{seed:04d}{counter[key]:07d}"

    pay_days = rng.choices(range(n_days), weights=weights, k=n_payments)
    pending = []  # (eligible_date, entity)
    for di in sorted(pay_days):
        cap = day0 + timedelta(days=di)
        method = _pick_method(rng)
        amt = _amount(rng, pf["catalog_share"])
        fee = int(round(amt * C.MDR[method]))
        tax = int(round(fee * C.GST_ON_FEE))
        p = Entity(eid("pay", "pay"), "payment", cap.isoformat(), amt, fee, tax, amt - fee - tax, method)
        lag = C.PAYMENT_LAG_BD
        elig = add_business_days(cap, lag)
        if rng.random() < pf["hold_rate"]:
            p.held = True
            elig = add_business_days(elig, rng.randint(*C.HOLD_DAYS))
        entities.append(p)
        pending.append((elig, p))

        if rng.random() < pf["refund_rate"]:
            partial = rng.random() < C.PARTIAL_REFUND_SHARE
            ramt = amt if not partial else max(100, int(amt * rng.uniform(0.1, 0.9)))
            rdate = cap + timedelta(days=rng.randint(*C.REFUND_DELAY_DAYS))
            r = Entity(eid("rfnd", "rfnd"), "refund", rdate.isoformat(), ramt, 0, 0, -ramt, method, parent=p.id)
            entities.append(r)
            pending.append((add_business_days(rdate, C.REFUND_LAG_BD), r))

        if rng.random() < pf["dispute_rate"]:
            ddate = cap + timedelta(days=rng.randint(*C.DISPUTE_DELAY_DAYS))
            d = Entity(eid("disp", "disp"), "dispute", ddate.isoformat(), amt, 0, 0, -amt, method, parent=p.id)
            entities.append(d)
            pending.append((add_business_days(ddate, C.DISPUTE_LAG_BD), d))
            if rng.random() < C.DISPUTE_WIN_SHARE:
                wdate = ddate + timedelta(days=rng.randint(10, 30))
                w = Entity(eid("rev", "rev"), "reversal", wdate.isoformat(), amt, 0, 0, amt, method, parent=p.id)
                entities.append(w)
                pending.append((add_business_days(wdate, C.DISPUTE_LAG_BD), w))

    by_date = {}
    for elig, e in pending:
        sd = next_business_day(elig)
        by_date.setdefault(sd, []).append(e)
    settlements = []
    for i, sd in enumerate(sorted(by_date)):
        s = Settlement(f"setl_{seed:04d}{i + 1:06d}", _utr(rng), sd.isoformat())
        for e in by_date[sd]:
            e.settlement_id = s.id
            s.entity_ids.append(e.id)
            s.net += e.net
        settlements.append(s)
    return entities, settlements
