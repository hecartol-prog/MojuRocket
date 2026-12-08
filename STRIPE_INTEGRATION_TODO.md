# Stripe Integration — Buyer Pro Setup Checklist

## Buyer Pro Product

| Field | Value |
|-------|-------|
| Product Name | MUJU Rocket Buyer Pro |
| Price | $199.00 USD |
| Recurring Interval | year |
| Stripe Mode | subscription |
| Plan Code | `buyer_pro` |

## Required Environment Variables

### Test Mode
```
STRIPE_BUYER_PRO_PRICE_ID=<test-mode-stripe-price-id>
```

### Live Mode
```
STRIPE_BUYER_PRO_PRICE_ID=<live-mode-stripe-price-id>
```

## Setup Steps

1. **Create Product in Stripe Dashboard**
   - Navigate to Products → Add Product
   - Name: `MUJU Rocket Buyer Pro`
   - Description: `Professional Sourcing Plan — $199/year for repeat buyers`

2. **Create Recurring Price**
   - Price: $199.00
   - Currency: USD
   - Billing period: Yearly
   - Copy the `price_xxx` ID

3. **Set Environment Variable**
   - Test mode: Set `STRIPE_BUYER_PRO_PRICE_ID` in `.env` to the test price ID
   - Live mode: Set `STRIPE_BUYER_PRO_PRICE_ID` in production env to the live price ID

4. **Configure Webhook Events**
   Ensure your Stripe webhook endpoint receives these events:
   - `checkout.session.completed`
   - `checkout.session.expired`
   - `customer.subscription.created`
   - `customer.subscription.updated`
   - `customer.subscription.deleted`
   - `invoice.payment_succeeded`
   - `invoice.payment_failed`

## Webhook Events Handled

| Event | Action |
|-------|--------|
| `checkout.session.completed` | Activates Buyer Pro subscription if `metadata.payment_type=buyer_pro` |
| `checkout.session.expired` | Marks subscription as expired |
| `customer.subscription.created` | Activates subscription (catches non-checkout paths) |
| `customer.subscription.updated` | Updates status, period dates, cancel_at_period_end |
| `customer.subscription.deleted` | Cancels subscription (respects cancel_at_period_end) |
| `invoice.payment_succeeded` | Renews subscription, extends current_period_end |
| `invoice.payment_failed` | Marks subscription as past_due |

## Entitlement Behavior

- **Active Buyer Pro**: Buyer can access competitive sourcing results (supplier identity, quotations, price benchmarks) for ALL their projects without per-project Quote Access payments.
- **Cancelled but within period**: Access retained through `current_period_end` when `cancel_at_period_end=true`.
- **Expired**: No access. Must re-subscribe.
- **Past due**: Access continues during Stripe's grace period. If payment recovery succeeds, status returns to `active`.
- **Payment failed after grace**: Subscription transitions to `expired` or `cancelled`.

## Buyer Pro + Quote Access Interaction

- **Buyer Pro active**: Disclosure gate returns `can_disclose=true` via `via_buyer_pro=True`. No per-project payment needed.
- **Buyer Pro inactive + Quote Access paid**: Disclosure gate returns `can_disclose=true` via `via_quote_access=True`.
- **Neither**: Disclosure gate returns `can_disclose=false`. Buyer must either pay per-project Quote Access or subscribe to Buyer Pro.
- **Both**: Buyer Pro is checked first. If active, no Quote Access needed for any project.

## Test Procedure (Stripe Test Mode)

1. Set `STRIPE_BUYER_PRO_PRICE_ID` to test-mode price ID
2. Set `ALLOW_DEV_PAYMENTS=true` for local simulation
3. Start the backend server
4. As a buyer, call `POST /buyer/pro/checkout`
5. Verify checkout session uses `mode=subscription`
6. Verify redirect to Stripe Checkout
7. Use Stripe test card `4242 4242 4242 4242` to complete payment
8. Verify webhook `checkout.session.completed` is received
9. Verify `buyer_pro_subscriptions` table has `status=active` record
10. Verify `GET /buyer/pro` returns `is_active=true`
11. Verify `GET /projects/{id}/disclosure/suppliers` returns full data (Buyer Pro entitlement)
12. Test cancellation: `POST /buyer/pro/cancel` → verify `cancel_at_period_end=true`
13. Test payment failure: Use Stripe test card `4000 0000 0000 0341`
14. Test renewal: Verify `invoice.payment_succeeded` extends period

## Production Activation Checklist

- [ ] Create live Stripe Product and Price for Buyer Pro
- [ ] Set `STRIPE_BUYER_PRO_PRICE_ID` to live price ID in production env
- [ ] Verify webhook endpoint is configured for all 7 event types
- [ ] Run database migration `20260910000000_buyer_pro_subscription.sql`
- [ ] Verify RLS policies on `buyer_pro_subscriptions` table
- [ ] Test in Stripe test mode first
- [ ] Monitor webhook delivery in Stripe Dashboard after launch
- [ ] Verify `commercial_tx_type` enum includes `buyer_pro_subscription`
- [ ] Verify `buyer_pro_status` enum exists
- [ ] Confirm no existing buyer data is affected

## Files Changed

- `backend/app/services/payments/pricing.py` — Added Buyer Pro constants
- `backend/app/services/payments/buyer_subscription.py` — New subscription service
- `backend/app/services/payments/stripe_service.py` — Subscription checkout + webhook handlers
- `backend/app/services/disclosure_gating.py` — Buyer Pro entitlement path
- `backend/app/core/config.py` — `stripe_buyer_pro_price_id` setting
- `backend/app/api/routes.py` — Buyer Pro checkout/status/cancel endpoints
- `supabase/migrations/20260910000000_buyer_pro_subscription.sql` — DB migration
- `frontend/components/landing/landing-page.tsx` — Buyer Pro pricing card
- `frontend/app/(buyer)/app/projects/[id]/page.tsx` — Buyer Pro upsell + status
- `backend/tests/test_buyer_pro_subscription.py` — 73 tests
- `.env.example` / `.env.production.example` — STRIPE_BUYER_PRO_PRICE_ID
