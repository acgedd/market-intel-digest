import { describe, expect, it } from "vitest";
import * as ui from "./ui";

describe("shared classes (ui.ts)", () => {
  const all = Object.entries(ui);

  it("exports the names the pages use", () => {
    for (const name of [
      "BTN", "BTN_STRONG", "SEG_ON", "INPUT", "CARD", "ALERT_DANGER", "ALERT_WARN", "CHIP", "CHIP_DANGER",
      "CHIP_WARN", "CHIP_HIGH", "CHIP_MID", "LINK", "PAGE_TITLE", "FADED",
    ]) {
      expect(ui, name).toHaveProperty(name);
    }
  });

  it("the button follows the design rules", () => {
    expect(ui.BTN).toContain("border-line-strong");
    expect(ui.BTN).toContain("text-fg");
    expect(ui.BTN).toContain("hover:bg-fg/5");
    expect(ui.BTN).toContain("motion-safe:active:scale-[.97]");
    expect(ui.BTN).toContain("focus-visible:ring-focus");
    expect(ui.BTN).toContain("rounded-md");
    expect(ui.BTN).toContain("disabled:border-line");
    expect(ui.BTN_STRONG).toContain("font-semibold");
  });

  it("card, faded and selected states", () => {
    expect(ui.CARD).toBe("rounded-xl border border-line bg-surface px-5 py-[18px]");
    expect(ui.FADED).toBe("opacity-85");
    expect(ui.SEG_ON).toBe("bg-fg text-canvas");
  });

  it("only sage and sand carry the relevance colours; chips have no border", () => {
    expect(ui.CHIP_HIGH).toContain("sage");
    expect(ui.CHIP_MID).toContain("sand");
    for (const [name, value] of all) {
      if (name.startsWith("CHIP") || name.startsWith("ALERT")) {
        expect(value, name).not.toMatch(/\bborder/);
      }
      if (!["CHIP_HIGH", "CHIP_MID"].includes(name)) expect(value, name).not.toMatch(/sage|sand/);
    }
  });

  it("nothing uses the forbidden styles", () => {
    for (const [name, value] of all) {
      expect(value, name).not.toMatch(/transition-all|rounded-full|backdrop-blur|shadow-(lg|xl|2xl)|tracking-(tight|tighter)/);
      expect(value, name).not.toMatch(/slate-|red-\d|orange-|amber-|sky-|emerald-|green-|blue-|bg-white|text-black/);
    }
  });
});
