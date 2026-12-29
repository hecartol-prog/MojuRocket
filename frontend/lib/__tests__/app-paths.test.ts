import { describe, it, expect } from "vitest";
import { isBuyerAppPath, isNewProjectPath, buyerPrefix, withBuyerPrefix } from "../app-paths";

describe("isBuyerAppPath", () => {
  it("should return true for /app", () => {
    expect(isBuyerAppPath("/app")).toBe(true);
  });

  it("should return true for /app/projects/new", () => {
    expect(isBuyerAppPath("/app/projects/new")).toBe(true);
  });

  it("should return true for /app/projects/abc-123", () => {
    expect(isBuyerAppPath("/app/projects/abc-123")).toBe(true);
  });

  it("should return false for /dashboard (legacy)", () => {
    expect(isBuyerAppPath("/dashboard")).toBe(false);
  });

  it("should return false for /dashboard/projects/new (legacy)", () => {
    expect(isBuyerAppPath("/dashboard/projects/new")).toBe(false);
  });

  it("should return false for /admin", () => {
    expect(isBuyerAppPath("/admin")).toBe(false);
  });

  it("should return false for /", () => {
    expect(isBuyerAppPath("/")).toBe(false);
  });
});

describe("isNewProjectPath", () => {
  it("should return true for /app/projects/new", () => {
    expect(isNewProjectPath("/app/projects/new")).toBe(true);
  });

  it("should return false for /dashboard/projects/new (legacy)", () => {
    expect(isNewProjectPath("/dashboard/projects/new")).toBe(false);
  });

  it("should return false for /app", () => {
    expect(isNewProjectPath("/app")).toBe(false);
  });
});

describe("buyerPrefix", () => {
  it("should always return /app regardless of input", () => {
    expect(buyerPrefix("/dashboard/something")).toBe("/app");
    expect(buyerPrefix("/app/something")).toBe("/app");
    expect(buyerPrefix("/anything")).toBe("/app");
  });
});

describe("withBuyerPrefix", () => {
  it("should prepend the prefix to a relative path", () => {
    expect(withBuyerPrefix("/projects/abc", "/app")).toBe("/app/projects/abc");
  });

  it("should handle path without leading slash", () => {
    expect(withBuyerPrefix("projects/abc", "/app")).toBe("/app/projects/abc");
  });
});
