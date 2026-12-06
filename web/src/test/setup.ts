import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { MotionGlobalConfig } from "motion/react";
import { afterEach, beforeEach } from "vitest";

// Motion (docs/superpowers/specs/2026-12-06-motion-design.md): in unit tests every animation jumps to its end at
// once, so text is never caught half-faded and exit animations do not keep removed elements around.
MotionGlobalConfig.skipAnimations = true;

// i18n (docs/planning/i18n_plan.md 3.4): the app starts in English when nothing is stored, but the existing tests
// match Chinese text, so every test starts in zh-Hant. A test that needs English (or an empty store) sets it itself.
// Plain localStorage on purpose: this works before and after the i18n code exists.
beforeEach(() => {
  localStorage.setItem("mir.lang", "zh-Hant");
});

afterEach(() => {
  cleanup();
});
