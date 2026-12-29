import { describe, expect, it } from "vitest";
import { isDisclosureUnlocked } from "../disclosure";

describe("isDisclosureUnlocked", () => {
  it("reveals identity only when the server explicitly unlocks the project", () => {
    expect(isDisclosureUnlocked({ is_unlocked: true })).toBe(true);
    expect(isDisclosureUnlocked({ is_unlocked: false })).toBe(false);
    expect(isDisclosureUnlocked(undefined)).toBe(false);
  });

  it("ignores unrelated client entitlement fields", () => {
    expect(isDisclosureUnlocked({ is_unlocked: false, is_active: true } as never)).toBe(false);
  });
});
