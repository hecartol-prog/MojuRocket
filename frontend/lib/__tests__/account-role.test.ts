import { describe, expect, it } from "vitest";
import {
  isSupplierAccount,
  registrationRole,
  signupDestination,
  signupRole,
} from "../account-role";

describe("account roles", () => {
  it("maps the public manufacturer choice to the supplier API role and portal", () => {
    const role = signupRole("manufacturer");
    expect(registrationRole(role)).toBe("supplier");
    expect(signupDestination(role)).toBe("/portal");
  });

  it("keeps the buyer flow on the upload destination", () => {
    const role = signupRole("buyer");
    expect(registrationRole(role)).toBe("buyer");
    expect(signupDestination(role)).toBe("/app/projects/new");
  });

  it("defaults unknown public roles to buyer", () => {
    expect(signupRole("supplier")).toBe("buyer");
    expect(signupRole(null)).toBe("buyer");
  });

  it("recognizes supplier status from either authoritative status field", () => {
    expect(isSupplierAccount({ is_supplier: true, role: "buyer" })).toBe(true);
    expect(isSupplierAccount({ is_supplier: false, role: "supplier" })).toBe(true);
    expect(isSupplierAccount({ is_supplier: false, role: "buyer" })).toBe(false);
  });
});
