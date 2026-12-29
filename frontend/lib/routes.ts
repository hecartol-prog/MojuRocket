/**
 * Canonical route definitions for the entire application.
 * All navigation components MUST consume these definitions.
 * Do NOT duplicate route strings elsewhere.
 */

// ─── Public routes ───────────────────────────────────────────────────────────
export const publicRoutes = {
  home: "/",
  about: "/about",
  contact: "/contact",
  privacy: "/privacy",
  terms: "/terms",
  login: "/login",
  signup: "/signup",
  verifyEmail: "/verify-email",
  completeProfile: "/complete-profile",
} as const;

// ─── Buyer (authenticated) routes ────────────────────────────────────────────
export const appRoutes = {
  home: "/app",
  newProject: "/app/projects/new",
  settings: "/app/settings",
  billing: "/app/billing",
  /** @example appRoutes.project("abc-123") → "/app/projects/abc-123" */
  project: (id: string) => `/app/projects/${id}`,
} as const;

// ─── Supplier (authenticated) routes ──────────────────────────────────────────
export const supplierRoutes = {
  home: "/portal",
  opportunities: "/opportunities",
  quotes: "/opportunities?view=quotes",
  profile: "/portal/profile",
  /** @example supplierRoutes.opportunity("abc-123") → "/opportunities/abc-123" */
  opportunity: (id: string) => `/opportunities/${id}`,
  membership: "/portal/membership",
} as const;

// ─── Admin routes ────────────────────────────────────────────────────────────
export const adminRoutes = {
  home: "/admin",
  rfqs: "/admin/rfqs",
  /** @example adminRoutes.rfq("abc-123") → "/admin/rfqs/abc-123" */
  rfq: (id: string) => `/admin/rfqs/${id}`,
  suppliers: "/admin/suppliers",
  /** @example adminRoutes.supplier("xyz") → "/admin/suppliers/xyz" */
  supplier: (id: string) => `/admin/suppliers/${id}`,
  customers: "/admin/customers",
  files: "/admin/files",
  export: "/admin/export",
  training: "/admin/training",
  payments: "/admin/payments",
  activity: "/admin/activity",
  staff: "/admin/staff",
  settings: "/admin/settings",
  deployment: "/admin/deployment",
  taxonomy: "/admin/taxonomy",
  factoryQuotes: "/admin/factory-quotes",
} as const;

// ─── Admin navigation groups ────────────────────────────────────────────────
export type NavItem = {
  href: string;
  label: string;
  match: (pathname: string) => boolean;
};

export type NavGroup = {
  label: string;
  items: NavItem[];
};

export const adminNavGroups: NavGroup[] = [
  {
    label: "primary",
    items: [
      { href: adminRoutes.home, label: "Dashboard", match: (p) => p === adminRoutes.home },
      { href: adminRoutes.rfqs, label: "RFQs", match: (p) => p.startsWith("/admin/rfqs") },
      { href: adminRoutes.suppliers, label: "Suppliers", match: (p) => p.startsWith("/admin/suppliers") },
      { href: adminRoutes.customers, label: "Customers", match: (p) => p.startsWith("/admin/customers") },
    ],
  },
  {
    label: "operations",
    items: [
      { href: adminRoutes.files, label: "Files", match: (p) => p.startsWith("/admin/files") },
      { href: adminRoutes.factoryQuotes, label: "Factory Quotes", match: (p) => p.startsWith("/admin/factory-quotes") },
      { href: adminRoutes.export, label: "Export", match: (p) => p.startsWith("/admin/export") },
      { href: adminRoutes.training, label: "AI Training", match: (p) => p.startsWith("/admin/training") },
      { href: adminRoutes.payments, label: "Payments", match: (p) => p.startsWith("/admin/payments") },
    ],
  },
  {
    label: "system",
    items: [
      { href: adminRoutes.taxonomy, label: "Taxonomy", match: (p) => p.startsWith("/admin/taxonomy") },
      { href: adminRoutes.activity, label: "Activity", match: (p) => p.startsWith("/admin/activity") },
      { href: adminRoutes.staff, label: "Staff", match: (p) => p.startsWith("/admin/staff") },
      { href: adminRoutes.settings, label: "Settings", match: (p) => p.startsWith("/admin/settings") },
      { href: adminRoutes.deployment, label: "Deployment", match: (p) => p.startsWith("/admin/deployment") },
    ],
  },
];

/**
 * CTA href for marketing / landing pages.
 * Points unauthenticated users to signup, then to the new-project flow.
 */
export const ANALYZE_CTA_HREF = `${publicRoutes.signup}?next=${appRoutes.newProject}`;
export const BUYER_SIGNUP_HREF = `${publicRoutes.signup}?role=buyer&next=${appRoutes.newProject}`;
export const MANUFACTURER_SIGNUP_HREF = `${publicRoutes.signup}?role=manufacturer&next=${supplierRoutes.home}`;

/**
 * Manufacturer entry on public pages. There is no public self-registration,
 * so this lands on contact/invitation — not /signup or /portal.
 */
export const MANUFACTURER_CTA_HREF = `${publicRoutes.contact}#manufacturers`;

/**
 * Login fallback href used inside the app when a user needs to re-authenticate.
 */
export const LOGIN_FALLBACK_HREF = `${publicRoutes.login}?next=${appRoutes.newProject}`;
