import { describe, expect, it } from "vitest";
import {
  attentionVerifyFields,
  groupFieldsByProvenance,
  hasLittleExtractedInformation,
  provenanceBucket,
  summaryFoundFields,
} from "../rfq-provenance";

describe("provenanceBucket", () => {
  it("treats document text and drawings as known", () => {
    expect(provenanceBucket("text", "ABS")).toBe("known");
    expect(provenanceBucket("visual", 4)).toBe("known");
    expect(provenanceBucket("document_extracted", "P20")).toBe("known");
    expect(provenanceBucket("buyer_entered", "cover")).toBe("known");
  });

  it("does not present inferred methods as known", () => {
    expect(provenanceBucket("ai_inferred", "P20")).toBe("inferred");
  });

  it("sends missing, unknown, and unverified values to verify", () => {
    expect(provenanceBucket("text", null)).toBe("verify");
    expect(provenanceBucket("unknown", "ABS")).toBe("verify");
    expect(provenanceBucket("rejected_unverified", 8)).toBe("verify");
    expect(provenanceBucket(undefined, "ABS")).toBe("verify");
  });
});

describe("groupFieldsByProvenance", () => {
  it("groups existing spec fields without inventing confidence", () => {
    const groups = groupFieldsByProvenance(
      ["plastic_material", "mold_steel", "cavity_count"] as const,
      { plastic_material: "ABS", mold_steel: "P20", cavity_count: null },
      {
        plastic_material: { extraction_method: "text" },
        mold_steel: { extraction_method: "ai_inferred" },
      },
    );
    expect(groups.known).toEqual(["plastic_material"]);
    expect(groups.inferred).toEqual(["mold_steel"]);
    expect(groups.verify).toEqual(["cavity_count"]);
  });
});

describe("summaryFoundFields", () => {
  it("lists only known and inferred values in scan order and never invents fields", () => {
    const groups = groupFieldsByProvenance(
      ["part_name", "plastic_material", "mold_steel", "color"] as const,
      { part_name: "Cover", plastic_material: "ABS", mold_steel: "P20" },
      {
        part_name: { extraction_method: "text" },
        plastic_material: { extraction_method: "text" },
        mold_steel: { extraction_method: "ai_inferred" },
      },
    );
    expect(
      summaryFoundFields(
        ["part_name", "plastic_material", "mold_steel", "annual_volume"] as const,
        { part_name: "Cover", plastic_material: "ABS", mold_steel: "P20" },
        groups,
      ),
    ).toEqual([
      { field: "part_name", bucket: "known" },
      { field: "plastic_material", bucket: "known" },
      { field: "mold_steel", bucket: "inferred" },
    ]);
  });
});

describe("attentionVerifyFields", () => {
  it("keeps unverified values and high-impact gaps, not every empty optional field", () => {
    expect(attentionVerifyFields(["color", "cavity_count", "lifters"] as const, { color: "black" })).toEqual([
      "color",
      "cavity_count",
    ]);
  });
});

describe("hasLittleExtractedInformation", () => {
  it("is true only when nothing was found or inferred", () => {
    expect(hasLittleExtractedInformation({ known: [], inferred: [], verify: ["cavity_count"] })).toBe(true);
    expect(hasLittleExtractedInformation({ known: ["plastic_material"], inferred: [], verify: [] })).toBe(false);
  });
});
