# MUJU Rocket — Stripe Billing, Invoicing & Tax

## Commercial Stripe architecture

- **Buyer disclosure:** one-time Stripe Checkout payment. The amount is calculated server-side from the MUJU reference cost; the client never supplies the payable amount.
- **Supplier membership:** the existing application checkout remains the authoritative Year-1 membership flow at $299/year. Recurring Billing should be enabled only after the Stripe Price/product and webhook lifecycle are verified in test mode; do not infer subscription state from the success redirect.
- **Invoicing:** MUJU staff can create a one-off Stripe invoice for a company. Customers can view their invoices through MUJU; payment is handled on Stripe's hosted invoice page.
- **Tax:** `STRIPE_TAX_ENABLED=false` by default. Turn it on only after Stripe Tax is configured, the merchant's registrations/obligations are reviewed, and the relevant product tax categories are assigned.

## Tenant mapping

Each MUJU company has at most one `stripe_billing_customers` record. Stripe Customer metadata contains `muju_company_id`. Invoice records are stored in `stripe_billing_invoices` and are scoped by `company_id`.

End users receive SELECT-only access through RLS. Server-side writes use the Supabase service role only after application-level authorization.

## API

- `GET /api/v1/billing/customer` — current company's Stripe billing customer record.
- `PUT /api/v1/billing/customer` — create/update the current company's Stripe Customer and billing address.
- `GET /api/v1/billing/invoices` — current company's invoice records.
- `POST /api/v1/billing/invoices` — staff-only invoice creation; amount is supplied by the authorized server-side caller, not an end-user checkout form.

## Production checklist

1. Use Stripe test mode first; keep test/live secrets completely separate.
2. Configure the production webhook endpoint and verify its signing secret.
3. Register the MUJU domain/business details and applicable tax registrations in Stripe Tax before enabling automatic tax.
4. Create and verify Stripe Products/Prices for recurring supplier membership before migrating the checkout to subscription mode.
5. Enable Smart Retries and appropriate customer emails in Stripe Billing.
6. Treat `invoice.paid`, `invoice.payment_failed`, `charge.refunded`, `customer.subscription.updated`, and `customer.subscription.deleted` as authoritative Stripe events and keep the MUJU webhook path idempotent.
7. Never place `STRIPE_SECRET_KEY` or `STRIPE_WEBHOOK_SECRET` in frontend code or Git.
8. Do not activate production payments until the PostgreSQL integration suite and webhook retry/concurrency tests have actually executed in CI.

## Important implementation note

Stripe webhooks notify MUJU that a Stripe state changed; they do not themselves create invoices. MUJU business events trigger invoice creation through the API, and Stripe webhooks reconcile the resulting invoice/payment state back into MUJU.
