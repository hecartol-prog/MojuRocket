# MUJU ROCKET — DASHBOARD IMPLEMENTATION

## Current Commit

- **SHA**: `1ca29e652c56b8c41a70e5759b226b203c26e845`
- **Branch**: `feat/payment-forensic-hardening`
- **Working Tree**: Modified (dashboard implementation not yet committed)

---

## BUYER DASHBOARD

### Route
`/app` — Canonical buyer root, using existing Next.js App Router architecture.

### Components
| Component | File | Purpose |
|---|---|---|
| `BuyerDashboard` | `app/(buyer)/app/page.tsx` | Full buyer dashboard with hero, attention, KPIs, projects, Buyer Pro, quick actions |
| `BuyerProCard` | (inline in dashboard) | Buyer Pro status/upgrade card with real allowance data |
| `KpiCard` | (inline in dashboard) | Numeric KPI display card |
| `BillingPage` | `app/(buyer)/app/billing/page.tsx` | Full billing/subscription management page |

### Sections
1. **Hero** — Time-of-day greeting + "+ New RFQ" primary CTA
2. **Attention** — Projects requiring action (under review, quotes available, etc.) with per-project CTAs
3. **KPI Strip** — Active RFQs, In Analysis, Quotes Received, Completed (derived from `/api/v1/projects`)
4. **My Projects** — Full project list with status badges, timestamps, empty state with CTA
5. **Buyer Pro Card** — Non-Pro: $199/year proposition + upgrade CTA. Active: real remaining/allowance display + manage link
6. **Quick Actions** — New RFQ, My Projects, Billing, Settings

### APIs Consumed
| API | Data Used | Source |
|---|---|---|
| `GET /api/v1/projects` | Project list, statuses, timestamps | `rfq_projects` table |
| `GET /api/v1/buyer/pro` | is_active, allowance.remaining, allowance.allowance | `buyer_pro_subscriptions` table |

### Commercial CTA
- **Upgrade to Buyer Pro** → Links to `/app/billing` → Stripe checkout via `POST /api/v1/buyer/pro/checkout`
- **Manage Subscription** → Links to `/app/billing` → Cancel via `POST /api/v1/buyer/pro/cancel`

### Responsive Behavior
- Mobile (375px): Hero stacks vertically, KPI grid 2×2, project list single column
- Tablet (768px): KPI grid 4-column, project list full width
- Desktop (1024px+): Full layout with max-w-6xl container

### Playwright Coverage
- Unauthenticated redirect to login
- Authenticated: heading, New RFQ CTA, projects section, Buyer Pro card, $199/year, 50 unlocks, billing nav
- Pro checkout CTA reaches billing page

---

## SUPPLIER DASHBOARD

### Route
`/portal` — Canonical supplier root, using existing Next.js App Router architecture.

### Components
| Component | File | Purpose |
|---|---|---|
| `SupplierDashboard` | `app/(supplier)/portal/page.tsx` | Full supplier dashboard with hero, attention, KPIs, membership, pipeline, profile |
| `MembershipCard` | (inline in dashboard) | Membership status/upgrade card with real checkout integration |
| `KpiCard` | (inline in dashboard) | Numeric KPI display card |
| `SupplierShell` | `components/supplier-shell.tsx` | Supplier-specific navigation shell |

### Sections
1. **Hero** — Welcome + "View Opportunities" primary CTA + "Complete Factory Profile" if incomplete
2. **Attention** — Opportunities requiring action (assigned/viewed/accepted) with per-opportunity CTAs
3. **KPI Strip** — New Opportunities, Active Opportunities, Quotes Submitted (derived from `/api/v1/supplier/opportunities`)
4. **Membership Card** — Non-member: $299/year proposition + "Become a Supplier Member" CTA. Active: guarantee info + manage link
5. **Opportunity Pipeline** — All opportunities with status badges and links
6. **Factory Profile** — Completeness bar with CTA to `/portal/profile`

### APIs Consumed
| API | Data Used | Source |
|---|---|---|
| `GET /api/v1/supplier/opportunities` | Opportunity list, statuses, match scores | `rfq_opportunities` table |
| `GET /api/v1/supplier/opportunities/count` | Opportunity count for guarantee tracking | `rfq_opportunities` table |
| `GET /api/v1/supplier/membership` | has_active_membership, opportunity_count, guarantee_target | `supplier_memberships_v2` table |
| `GET /api/v1/supplier/profile` | Process capabilities, tags, experience, equipment, evidence | Multiple supplier capability tables |

### Membership CTA
- **Become a Supplier Member** → `POST /api/v1/supplier/membership/checkout` → Stripe redirect
- **Manage Membership** → Links to `/portal/membership`

### Responsive Behavior
- Mobile (375px): Hero stacks vertically, KPI grid 2+1, opportunity list single column, mobile nav bar
- Tablet (768px): KPI grid 3-column, opportunity list full width
- Desktop (1024px+): Full layout with max-w-6xl container

### Playwright Coverage
- Unauthenticated redirect to login
- Authenticated: navigation, opportunities section, membership card, $299/year, 10-opportunity guarantee, factory profile, View Opportunities CTA

---

## BILLING

### Route
`/app/billing` — Buyer billing page.

### Features
- Current plan display (Free vs Buyer Pro)
- Buyer Pro status with real allowance (remaining / total unlocks)
- Period end date (renewal or cancellation)
- Upgrade CTA → Stripe checkout
- Cancel subscription with confirmation
- Invoice list from `/api/v1/billing/invoices`

---

## FEATURES INTENTIONALLY NOT IMPLEMENTED

These were considered and deliberately deferred (P1/P2 per previous audit):

| Feature | Reason |
|---|---|
| Supplier billing page | Backend `/api/v1/billing/invoices` returns buyer invoices; supplier-specific billing not yet exposed |
| Activity feed | No `activity_log` query API for user-scoped events; would require new endpoint |
| Notification center | No notification infrastructure exists |
| Advanced search/filter | Not critical for dashboard MVP |
| Mobile-optimized tables | Current lists are card-based and work at mobile sizes |
| CI pipeline | Playwright E2E ready but needs CI credentials configuration |
| Toast/notification system | No global toast component; mutations show inline errors |
| Pricing page route | Landing page already has pricing section |

---

## COMMERCIAL VALUES — VERIFICATION

Every displayed commercial value comes from the authoritative backend source:

| Value | Frontend Display | Backend Source | File |
|---|---|---|---|
| Buyer Pro price | "$199/year" (i18n key) | `BUYER_PRO_AMOUNT_CENTS = 19900` | `pricing.py` |
| Buyer Pro unlocks | "50" (i18n key) | `BUYER_PRO_DISCLOSURE_ALLOWANCE = 50` | `pricing.py` |
| Supplier Membership price | "$299/year" (i18n key) | `SUPPLIER_MEMBERSHIP_AMOUNT_CENTS = 29900` | `pricing.py` |
| Opportunity guarantee | "10" (i18n key) | `GUARANTEE_OPPORTUNITY_TARGET = 10` | `pricing.py` |
| Disclosure fee | "0.07%" (landing page only) | `BUYER_DISCLOSURE_BPS = 7` | `pricing.py` |

**Dynamic data (allowance remaining, membership status) is fetched from API — never hardcoded.**
