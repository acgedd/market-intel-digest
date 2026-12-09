import { describe, expect, it } from "vitest";
import { stepName } from "../steps";
import { TOAST_KINDS, toastKeys, type ToastKind } from "../toasts";
import { translate, type MessageKey } from "./index";
import { en } from "./en";
import { zh } from "./zh";

/**
 * 「已用於電子報」 texts (docs/features/newsletter_used.feature NU-18, docs/planning/newsletter_used_plan.md section 5):
 * every key has both languages, the placeholders are the same, and English has no Chinese in it.
 */

const CJK = /[⺀-〿㐀-鿿＀-￯]/;
const KEY = (name: string) => name as MessageKey;
const zhText = (name: string) => (zh as Record<string, string>)[name];
const enText = (name: string) => (en as Record<string, string>)[name];

const TEXTS: [string, string, string][] = [
  ["newsletter.excluded.used", "已用於 {date} 電子報", "Used in the {date} newsletter"],
  ["curate.newsletter_used", "已用於 {date} 電子報", "Used in the {date} newsletter"],
  ["newsletter.add_back", "加回", "Add back"],
  ["toast.add_back", "已加回 1 篇", "Added back 1 report"],
  ["toast.add_back_n", "已加回 {n} 篇", "Added back {n} reports"],
];

describe("已用於電子報: the catalogs", () => {
  it.each(TEXTS)("NU-18 %s is 「%s」 in Chinese and 「%s」 in English", (key, chinese, english) => {
    expect(zhText(key)).toBe(chinese);
    expect(enText(key)).toBe(english);
  });

  it("NU-18 translate() fills {date} with the text it is given (the page gives MM/DD)", () => {
    expect(translate(KEY("newsletter.excluded.used"), { date: "12/08" }, "en")).toBe("Used in the 12/08 newsletter");
    expect(translate(KEY("newsletter.excluded.used"), { date: "12/08" }, "zh-Hant")).toBe("已用於 12/08 電子報");
    expect(translate(KEY("curate.newsletter_used"), { date: "01/05" }, "en")).toBe("Used in the 01/05 newsletter");
    expect(translate(KEY("toast.add_back_n"), { n: 3 }, "en")).toBe("Added back 3 reports");
    expect(translate(KEY("toast.add_back_n"), { n: 3 }, "zh-Hant")).toBe("已加回 3 篇");
  });

  it("NU-18 the English texts have no Chinese character", () => {
    for (const [key] of TEXTS) expect(enText(key), key).not.toMatch(CJK);
    expect(enText("step.newsletter_return")).not.toMatch(CJK);
  });

  it("NU-18 the toast kind add_back exists and uses toast.add_back and toast.add_back_n", () => {
    expect(TOAST_KINDS).toContain("add_back");
    expect(toastKeys("add_back" as ToastKind)).toEqual(["toast.add_back", "toast.add_back_n"]);
  });

  it("NU-18 the activity step newsletter_return has a name in both languages: 加回電子報 / Added back to newsletter", () => {
    expect(stepName("newsletter_return", (key) => translate(key, undefined, "zh-Hant"))).toBe("加回電子報");
    expect(stepName("newsletter_return", (key) => translate(key, undefined, "en"))).toBe("Added back to newsletter");
  });
});
