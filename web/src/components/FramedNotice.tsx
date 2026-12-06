import { useT } from "../lib/i18n";
import { safeExternalUrl } from "../lib/safeUrl";
import { FOCUS_RING } from "../lib/ui";

/**
 * What the page shows inside another site's frame (docs/features/csp_proxy.feature C-06): only this notice
 * and a link that opens the same address in a new tab. The app itself is never started, so nothing asks
 * the backend and no form can be clicked through the frame.
 * It needs no LanguageProvider: `useT()` outside a provider reads the stored choice itself (i18n L-15). A frame may
 * not share the storage of the top page; then nothing is stored and the notice is English (D1).
 */
export function FramedNotice({ href }: { href: string }) {
  const t = useT();
  const url = safeExternalUrl(href);
  return (
    <main className="mx-auto max-w-xl px-6 py-16 text-fg">
      <p className="text-base">{t("framed.notice")}</p>
      {url && (
        <p className="mt-3 text-sm text-fg-sub">
          <a
            href={url}
            target="_blank"
            rel="noopener noreferrer"
            className={`rounded-sm text-fg underline underline-offset-3 ${FOCUS_RING}`}
          >
            {t("framed.open")}
          </a>
        </p>
      )}
    </main>
  );
}
