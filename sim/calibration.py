"""Calibration constants for the simulator.

Every constant is tagged:
  PUBLIC  - taken from a public source (URL in the comment)
  ASSUMED - our assumption; changing it changes results, and METHOD.md says so

Nothing here comes from private Razorpay data.
"""

# Payment method mix (share of payments). ASSUMED: typical Indian merchant skew toward UPI.
METHOD_MIX = {"upi": 0.68, "card": 0.20, "netbanking": 0.07, "wallet": 0.05}

# MDR (fee) as a fraction of the payment amount. PUBLIC-ish: Razorpay's pricing page lists a flat 2% domestic
# fee (docs/razorpay-doc-notes.md; read via a summarising tool, re-check the live page). Applying it to UPI too is
# an ASSUMPTION: real UPI pricing may differ.
MDR = {"upi": 0.02, "card": 0.02, "netbanking": 0.02, "wallet": 0.02}  # Razorpay pricing page lists a flat 2% domestic fee (docs/razorpay-doc-notes.md)

# GST on fees. PUBLIC: 18% GST on payment-gateway fees (Razorpay pricing page; see docs/razorpay-doc-notes.md).
GST_ON_FEE = 0.18

# Payment amount in rupees: lognormal. ASSUMED (median ~Rs 700, long tail).
AMOUNT_LOGNORMAL_MU = 6.55
AMOUNT_LOGNORMAL_SIGMA = 1.0
AMOUNT_MIN_PAISE = 1_000        # Rs 10
AMOUNT_MAX_PAISE = 5_000_000    # Rs 50,000

# Settlement lag in business days after capture. ASSUMED T+2 (Razorpay default cycle is
# documented as T+2 business days; confirm wording in docs/razorpay-doc-notes.md).
PAYMENT_LAG_BD = 2
REFUND_LAG_BD = 1       # ASSUMED (not documented publicly)
DISPUTE_LAG_BD = 1      # ASSUMED (not documented publicly)

# Event rates. ASSUMED.
REFUND_RATE = 0.03              # share of payments refunded
PARTIAL_REFUND_SHARE = 0.4      # of refunds, share that are partial
REFUND_DELAY_DAYS = (1, 10)
DISPUTE_RATE = 0.003            # share of payments disputed
DISPUTE_DELAY_DAYS = (5, 20)
DISPUTE_WIN_SHARE = 0.25        # reversal credit later
HOLD_RATE = 0.005               # share of payments held
HOLD_DAYS = (3, 7)

# Payments per day (weekdays). ASSUMED; scaled by the dataset size argument.
WEEKEND_FACTOR = 0.6

# A few non-business days for the sample window. ASSUMED illustrative list.
HOLIDAYS = {"2026-01-26", "2026-03-04", "2026-04-03", "2026-08-15", "2026-10-02", "2026-10-20", "2026-11-09"}

# Price points: real merchants sell at round prices, which makes subset sums ambiguous.
# ASSUMED catalog; `catalog_share` of payments draw from it (0 in the default profile).
PRICE_CATALOG_PAISE = [14900, 19900, 29900, 49900, 49900, 99900, 99900, 149900, 199900, 299900]

# Difficulty profiles (all rates ASSUMED) override the rates above. "default" is the mild world, "hard" is the stress test.
PROFILES = {
    "default": {"catalog_share": 0.0, "hold_rate": HOLD_RATE, "refund_rate": REFUND_RATE, "dispute_rate": DISPUTE_RATE},
    "hard": {"catalog_share": 0.6, "hold_rate": 0.03, "refund_rate": 0.06, "dispute_rate": 0.01},
}
