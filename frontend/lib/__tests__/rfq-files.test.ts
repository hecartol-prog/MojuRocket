import { describe, expect, it } from "vitest";
import {
  RFQ_CAD_ACCEPT,
  looksLikeStep,
  prepareRfqFile,
  validateRfqFile,
} from "../rfq-files";

function makeFile(name: string, body: string, type = "application/octet-stream") {
  return new File([body], name, { type, lastModified: 1 });
}

describe("RFQ CAD picker helpers", () => {
  it("lists mixed-case CAD suffixes first so Windows can show STEP files", () => {
    expect(RFQ_CAD_ACCEPT.startsWith(".step,.stp,.p21,.STEP,.STP,.P21")).toBe(true);
    expect(RFQ_CAD_ACCEPT.includes(".pdf")).toBe(false);
  });

  it("sniffs ISO-10303-21 even when the filename is wrong", () => {
    expect(looksLikeStep("ISO-10303-21; HEADER;")).toBe(true);
    expect(looksLikeStep("\uFEFF  ISO-10303-21;")).toBe(true);
    expect(looksLikeStep("not a cad file")).toBe(false);
  });

  it("renames sniffed STEP payloads to .step and keeps real documents", async () => {
    const sniffed = await prepareRfqFile(makeFile("pieza.txt", "ISO-10303-21; HEADER; ENDSEC;"));
    expect(sniffed.issue).toBeNull();
    expect(sniffed.file.name).toBe("pieza.step");

    const p21 = await prepareRfqFile(makeFile("model.p21", "ISO-10303-21;"));
    expect(p21.issue).toBeNull();
    expect(p21.file.name).toBe("model.p21");

    const notes = await prepareRfqFile(makeFile("notes.txt", "ABS housing notes"));
    expect(notes.issue).toBeNull();
    expect(notes.file.name).toBe("notes.txt");

    const blocked = await prepareRfqFile(makeFile("malware.exe", "MZ"));
    expect(blocked.issue).toBe("typeNotAllowed");
    expect(validateRfqFile(makeFile("malware.exe", "MZ"))).toBe("typeNotAllowed");
  });
});
