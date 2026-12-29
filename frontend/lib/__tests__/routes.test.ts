import { describe, it, expect } from "vitest";
import {
  publicRoutes,
  appRoutes,
  supplierRoutes,
  adminRoutes,
  adminNavGroups,
  ANALYZE_CTA_HREF,
  BUYER_SIGNUP_HREF,
  MANUFACTURER_CTA_HREF,
  LOGIN_FALLBACK_HREF,
  MANUFACTURER_SIGNUP_HREF,
} from "../routes";

// ─── Public routes ──────────────────────────────────────────────────────
describe("publicRoutes", () => {
  it("should have correct static paths", () => {
    expect(publicRoutes.home).toBe("/");
    expect(publicRoutes.about).toBe("/about");
    expect(publicRoutes.contact).toBe("/contact");
    expect(publicRoutes.privacy).toBe("/privacy");
    expect(publicRoutes.terms).toBe("/terms");
    expect(publicRoutes.login).toBe("/login");
    expect(publicRoutes.signup).toBe("/signup");
  });
});

// ─── Buyer app routes ───────────────────────────────────────────────────
describe("appRoutes", () => {
  it("should have correct static paths", () => {
    expect(appRoutes.home).toBe("/app");
    expect(appRoutes.newProject).toBe("/app/projects/new");
    expect(appRoutes.settings).toBe("/app/settings");
  });

  it("should generate dynamic project path", () => {
    expect(appRoutes.project("abc-123")).toBe("/app/projects/abc-123");
    expect(appRoutes.project("xyz")).toBe("/app/projects/xyz");
  });

  it("should have billing route", () => {
    expect(appRoutes.billing).toBe("/app/billing");
  });
});

// ─── Supplier routes ───────────────────────────────────────────────────
describe("supplierRoutes", () => {
  it("should have correct static paths", () => {
    expect(supplierRoutes.home).toBe("/portal");
    expect(supplierRoutes.opportunities).toBe("/opportunities");
    expect(supplierRoutes.quotes).toBe("/opportunities?view=quotes");
    expect(supplierRoutes.profile).toBe("/portal/profile");
    expect(supplierRoutes.membership).toBe("/portal/membership");
  });

  it("should generate dynamic opportunity path", () => {
    expect(supplierRoutes.opportunity("abc-123")).toBe("/opportunities/abc-123");
  });
});

// ─── Admin routes ──────────────────────────────────────────────────────
describe("adminRoutes", () => {
  it("should have correct static paths", () => {
    expect(adminRoutes.home).toBe("/admin");
    expect(adminRoutes.rfqs).toBe("/admin/rfqs");
    expect(adminRoutes.suppliers).toBe("/admin/suppliers");
    expect(adminRoutes.customers).toBe("/admin/customers");
    expect(adminRoutes.files).toBe("/admin/files");
    expect(adminRoutes.export).toBe("/admin/export");
    expect(adminRoutes.training).toBe("/admin/training");
    expect(adminRoutes.payments).toBe("/admin/payments");
    expect(adminRoutes.activity).toBe("/admin/activity");
    expect(adminRoutes.staff).toBe("/admin/staff");
    expect(adminRoutes.settings).toBe("/admin/settings");
    expect(adminRoutes.deployment).toBe("/admin/deployment");
  });

  it("should generate dynamic RFQ path", () => {
    expect(adminRoutes.rfq("abc-123")).toBe("/admin/rfqs/abc-123");
  });

  it("should generate dynamic supplier path", () => {
    expect(adminRoutes.supplier("xyz")).toBe("/admin/suppliers/xyz");
  });
});

// ─── CTA / login fallback ──────────────────────────────────────────────
describe("ANALYZE_CTA_HREF", () => {
  it("should point to signup then new project, NOT /dashboard", () => {
    expect(ANALYZE_CTA_HREF).not.toContain("/dashboard");
    expect(ANALYZE_CTA_HREF).toContain("/signup");
    expect(ANALYZE_CTA_HREF).toContain("/app/projects/new");
  });
});

describe("role-aware signup routes", () => {
  it("sends buyers to upload and manufacturers to the portal flow", () => {
    expect(BUYER_SIGNUP_HREF).toBe("/signup?role=buyer&next=/app/projects/new");
    expect(MANUFACTURER_SIGNUP_HREF).toBe("/signup?role=manufacturer&next=/portal");
  });
});

describe("MANUFACTURER_CTA_HREF", () => {
  it("should point to contact/invitation, not public signup or portal", () => {
    expect(MANUFACTURER_CTA_HREF).toContain("/contact");
    expect(MANUFACTURER_CTA_HREF).not.toContain("/signup");
    expect(MANUFACTURER_CTA_HREF).not.toContain("/portal");
  });
});

describe("LOGIN_FALLBACK_HREF", () => {
  it("should point to login then new project, NOT /dashboard", () => {
    expect(LOGIN_FALLBACK_HREF).not.toContain("/dashboard");
    expect(LOGIN_FALLBACK_HREF).toContain("/login");
    expect(LOGIN_FALLBACK_HREF).toContain("/app/projects/new");
  });
});

// ─── Admin nav groups ──────────────────────────────────────────────────
describe("adminNavGroups", () => {
  it("should have 3 groups: primary, operations, system", () => {
    expect(adminNavGroups).toHaveLength(3);
    expect(adminNavGroups[0].label).toBe("primary");
    expect(adminNavGroups[1].label).toBe("operations");
    expect(adminNavGroups[2].label).toBe("system");
  });

  it("primary group should have Dashboard, RFQs, Suppliers, Customers", () => {
    const items = adminNavGroups[0].items.map((i) => i.label);
    expect(items).toEqual(["Dashboard", "RFQs", "Suppliers", "Customers"]);
  });

  it("operations group should have Files, Factory Quotes, Export, AI Training, Payments", () => {
    const items = adminNavGroups[1].items.map((i) => i.label);
    expect(items).toEqual(["Files", "Factory Quotes", "Export", "AI Training", "Payments"]);
  });

  it("system group should have Taxonomy, Activity, Staff, Settings, Deployment", () => {
    const items = adminNavGroups[2].items.map((i) => i.label);
    expect(items).toEqual(["Taxonomy", "Activity", "Staff", "Settings", "Deployment"]);
  });

  it("should have 14 total nav items (matching all admin routes)", () => {
    const total = adminNavGroups.reduce((sum, g) => sum + g.items.length, 0);
    expect(total).toBe(14);
  });

  it("match functions should correctly identify active route", () => {
    expect(adminRoutes.factoryQuotes).toBe("/admin/factory-quotes");
    const dashboardItem = adminNavGroups[0].items[0]; // Dashboard
    expect(dashboardItem.match("/admin")).toBe(true);
    expect(dashboardItem.match("/admin/rfqs")).toBe(false);

    const rfqItem = adminNavGroups[0].items[1]; // RFQs
    expect(rfqItem.match("/admin/rfqs")).toBe(true);
    expect(rfqItem.match("/admin/rfqs/abc-123")).toBe(true);
    expect(rfqItem.match("/admin/suppliers")).toBe(false);
  });
});
