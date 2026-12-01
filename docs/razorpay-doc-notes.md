# Notes on Razorpay public documentation (used for calibration)

Collected on 2026-12-02 by a research agent reading razorpay.com/docs pages. The pages were read through a summarising fetch tool, so treat field names as "verify against the live page before relying on them". Items marked Not found are not documented in the pages that were opened.

# F-d0 Razorpay settlement facts (research date 2026-12-02)

Method caveat: pages were opened with WebFetch, which returns a model-summarised view of the page, not raw bytes. "[Certain]" means the fetch of that URL returned the statement. Field names came back as code identifiers; re-verify critical names against the live page before shipping. Facts found only via WebSearch snippets are marked [Likely].

## 1. Settlement entity
Sources opened: https://razorpay.com/docs/api/settlements/fetch-with-id.md , https://razorpay.com/docs/api/settlements/fetch-all.md
- [Certain] Fields: `id`, `entity` ("settlement"), `amount` (integer, "amount to be settled", smallest currency unit), `currency`, `status`, `fees`, `tax`, `utr`, `created_at` (unix).
- [Certain] `status` values: `created`, `processed`, `failed`.
- [Certain] `fees` and `tax` docs: "Always 0 for Razorpay-settled transactions" (fee/GST are netted at payment level, not shown on the settlement entity). Example: id setl_DGlQ1Rj8os78Ec, amount 9973635, fees 0, tax 0, utr 1568176960vxp0rj.
- [Certain] Fetch-all query params: `from`, `to` (unix secs), `count` (default 10, max 100), `skip` (default 0). Envelope: `entity`="collection", `count`, `items`.
- [Certain] `amount` is net. https://razorpay.com/docs/payments/settlements/ : "Amount settled = Payment ± Adjustment - Refunds - Fee - Tax - Transfer" (Fee = Razorpay fee excl GST; Tax = GST on fee; Refunds deducted; Transfer = payouts to linked accounts). Chargebacks not covered on that page.
- [Certain] Webhook: only `settlement.processed` documented (https://razorpay.com/docs/webhooks/settlements/); payload.settlement.entity has id, entity, amount, status, fees, tax, utr, created_at. processed = transfer started; funds may take up to 3 hours to show.
- Instant settlement entity `settlement.ondemand` [Certain] (https://razorpay.com/docs/api/settlements/instant/entity/, summarised): `id` (prefix setlod_), `entity`, `amount_requested`, `amount_settled`, `amount_pending`, `amount_reversed`, `currency`, `settle_full_balance`, `description`, `notes`, `fees` (includes tax), `tax`, `created_at`, `ondemand_payouts` (each: id prefix setlodp_, utr, initiated_at, processed_at, reversed_at). Status: `created`, `initiated`, `partially_processed`, `processed`, `reversed`.

## 2. Recon report API
Source opened: https://razorpay.com/docs/api/settlements/fetch-recon.md (`GET https://api.razorpay.com/v1/settlements/recon/combined`)
- [Certain] Request: `year` (req), `month` (req), `day` (opt), `count` (1-1000), `skip`.
- [Certain] Envelope: `entity`="collection", `count`, `items`.
- [Certain] Item fields: `entity_id`, `type`, `debit`, `credit`, `amount`, `currency`, `fee`, `tax`, `on_hold`, `settled`, `created_at`, `settled_at`, `settlement_id`, `description`, `notes`, `payment_id` (null for payment rows; linked payment for refund/transfer), `settlement_utr`, `order_id`, `order_receipt`, `method`, `card_network`, `card_issuer`, `card_type`, `dispute_id`.
- [Certain] Examples also contain `posted_at` and `credit_type`, which the docs do NOT describe.
- [Certain] `type` values: `payment`, `refund`, `transfer`, `adjustment`. `method`: card, netbanking, wallet, upi, emi. `card_network`: American Express, Diners Club, Maestro, MasterCard, RuPay, Visa, unknown. `card_type`: credit, debit. `on_hold`: "whether the account settlement for the transfer is on hold".
- [Certain] Example payment row: amount 100000, fee 2900, tax 0, credit 97100, debit 0 (credit = amount - fee - tax). Whether `fee` includes GST: [Not found]/[Guessing].
- [Not found] sign/semantics of `debit`/`credit` on refund/adjustment rows; adjustment sub-reasons; dashboard CSV headers (search suggests they may differ from API names).
- Python: `client.settlement.report({"year":2020,"month":9,"day":11})`.

## 3. Timing, holidays, hold
Sources: https://razorpay.com/docs/payments/settlements/ , .../settlements/faqs/ , .../settlements/instant-settlements/
- [Certain] Domestic T+2 working days (T = capture date); international T+7 working days.
- [Certain] "Working days do not include bank holidays"; not processed on Sundays, 2nd and 4th Saturdays, public/bank holidays; credited next working day.
- [Certain] Smart Settlement T+0, 02:00-21:30, not on Jan 26, Aug 15, April 1. Instant Settlement 24x7, min Rs 100, max Rs 5 crore per request, IMPS caps Rs 5 lakh per transfer (multiple credits), daily withdrawable limit, not for international payments, must be enabled by support.
- [Certain] Instant fee: "small fee"; fee+tax deducted from requested amount; FAQ example Rs 2000 request, Rs 3 fee, Rs 1 tax -> Rs 1995 credited. [Likely, search snippets only] API example 200000 paise -> 199410 settled, fees 590, tax 90; a third-party-style guide quoted 0.20-0.30%.
- [Certain] International: "We may hold part or all of an international payment as a reserve before we settle it."
- [Certain] "Enable settlements on hold" is a Dashboard action; FAQ mentions blocked/failed settlements (emailed). [Not found] hold semantics/states for domestic merchants.

## 4. Chargebacks/disputes
Sources: https://razorpay.com/docs/payments/disputes/ , .../disputes/faqs/
- [Certain] "If you lose the dispute, the amount would be deducted from your account and is sent to the customer." International: converted at the rate on the day the dispute was created.
- [Certain] Dispute states: Open, Under Review, Won, Lost, Closed (Closed only for fraud disputes).
- [Not found] Settlement-cycle timing of the deduction, whether it appears as an `adjustment` row, reversal on win. `dispute_id` exists as a recon column [Certain]; mapping to `type` is [Guessing].

## 5. Test mode
Sources: https://razorpay.com/docs/payments/dashboard/test-live-modes/ ; .../payments/test-card-details/ ; .../payments/payments/capture-settings/
- [Certain] "Both modes provide the same functionalities, except that real payments cannot be accepted in Test mode." Sandbox replica; separate keys; test entities do not appear in live.
- [Not found] Any statement that test mode produces settlements or recon rows. WebSearch inference only: test payments do not produce bank settlements [Likely/Guessing]. Recommend synthetic fixtures for the benchmark, plus a one-time check with a real test key (GET /v1/settlements) to confirm.
- [Certain] Capture: default auto-capture; authorized payments auto-captured within 3 days by default (timeout 12 min to 3 days); manual capture via Capture API/Dashboard; uncaptured past manual timeout are auto-refunded. Test-mode capture specifics: [Not found].
- [Certain] Refunds only on `captured` payments (https://razorpay.com/docs/api/refunds/).

## 6. Python SDK (razorpay-python)
Opened: https://raw.githubusercontent.com/razorpay/razorpay-python/master/documents/{settlement,payment,refund}.md
- [Certain] `client = razorpay.Client(auth=(KEY, SECRET))`, `client.enable_retry(True)`.
- Settlements: `client.settlement.all(options)`, `client.settlement.fetch(settlementId)`, `client.settlement.report({"year","month","day"})`, `client.settlement.create_ondemand_settlement({...})`, `client.settlement.fetch_all_ondemand_settlement(options)`, `client.settlement.fetch_ondemand_settlement_id(settlementId)`.
- Payments: `client.payment.fetch(paymentId)`, `client.payment.all(option)`, `client.payment.capture(paymentId, {"amount": 1000, "currency": "INR"})`, `client.order.payments(orderId)`, `client.order.create({...})`.
- Refunds: `client.payment.refund(paymentId, {"amount","speed":"normal"|"optimum","notes","receipt"})`, `client.payment.fetch_multiple_refund(paymentId, option)`, `client.payment.fetch_refund_id(paymentId, refundId)`, `client.refund.all(options)`, `client.refund.fetch(refundId)`, `client.refund.edit(refundId, {...})`.
- Refund entity [Certain] (api/refunds/fetch-with-id.md): `id, entity, amount, currency, payment_id, created_at, batch_id, notes, receipt, acquirer_data, status, speed_requested, speed_processed`; status `pending|processed|failed`; speed_requested `normal|optimum`; speed_processed `instant|normal`.
- Payment entity [Certain, partial]: `fee` (incl GST), `tax` (GST), `status` created|authorized|captured|refunded|failed, `captured`, `amount_refunded`, `refund_status` null|partial|full.

## 7. Pricing (https://razorpay.com/pricing/)
- [Certain] Domestic flat 2% platform fee across cards, netbanking, wallets, UPI (listed zero MDR), EMI; corporate/business credit cards 2.15%; international cards up to 3%; GST 18% on the fee, not the transaction amount. Fees deducted at source; net settled T+2 or instant. Negotiated rates not published.

## Gaps summary
Not verified: dispute/chargeback mechanics in recon; debit/credit sign rules for refunds/adjustments; `posted_at`/`credit_type` meaning; hold semantics; any test-mode settlement/recon behaviour; whether recon `fee` includes GST.
