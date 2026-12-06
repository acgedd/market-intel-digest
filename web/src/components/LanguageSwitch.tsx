import { useRef } from "react";
import { useLang, useT, type Lang } from "../lib/i18n";
import { useToasts } from "../lib/toasts";
import { BTN, CARD, SEG_ON } from "../lib/ui";

const OPTIONS: { lang: Lang; labelKey: "lang.zh" | "lang.en" }[] = [
  { lang: "zh-Hant", labelKey: "lang.zh" },
  { lang: "en", labelKey: "lang.en" },
];

/**
 * The language choice (settings page). A radio group of two buttons: the names stay 中文 and English in both
 * languages, so a person who cannot read the current language still finds the other one. A choice takes effect
 * at once and is kept in this browser only: nothing is sent to the server.
 */
export default function LanguageSwitch() {
  const t = useT();
  const [lang, setLang] = useLang();
  const toasts = useToasts();
  // a real change only: the toast is written in the new language (motion.feature M-11)
  const choose = (next: Lang) => {
    if (next === lang) return;
    setLang(next);
    toasts.success("language");
  };
  const refs = useRef<(HTMLButtonElement | null)[]>([]);

  // Arrow keys move the choice, like a native radio group (only the selected button is a tab stop).
  const onKeyDown = (event: React.KeyboardEvent, index: number) => {
    const step = event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 : event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1 : 0;
    if (step === 0) return;
    event.preventDefault();
    const next = (index + step + OPTIONS.length) % OPTIONS.length;
    choose(OPTIONS[next].lang);
    refs.current[next]?.focus();
  };

  return (
    <div className={`${CARD} mt-4 flex flex-wrap items-center gap-3`}>
      <span id="language-label" className="text-base font-semibold">
        {t("settings.language")}
      </span>
      <div role="radiogroup" aria-labelledby="language-label" className="inline-flex gap-2">
        {OPTIONS.map((option, i) => {
          const checked = option.lang === lang;
          return (
            <button
              key={option.lang}
              ref={(el) => {
                refs.current[i] = el;
              }}
              type="button"
              role="radio"
              aria-checked={checked}
              tabIndex={checked ? 0 : -1}
              lang={option.lang}
              onClick={() => choose(option.lang)}
              onKeyDown={(e) => onKeyDown(e, i)}
              // BTN gives border, hover, press and focus styles. The chosen one adds SEG_ON; the important text-canvas!
              // and hover override keep BTN's text-fg and its hover tint from clashing with SEG_ON.
              className={`${BTN} px-3 py-1.5 text-sm ${checked ? `${SEG_ON} text-canvas! enabled:hover:bg-fg!` : ""}`}
            >
              {t(option.labelKey)}
            </button>
          );
        })}
      </div>
    </div>
  );
}
