import type { MessageKey } from "../lib/i18n";
import { useT } from "../lib/i18n";
import { CARD, PAGE_TITLE } from "../lib/ui";

export default function NotOpenPage({ labelKey }: { labelKey: MessageKey }) {
  const t = useT();
  return (
    <section className="max-w-xl">
      <h1 className={PAGE_TITLE}>{t(labelKey)}</h1>
      <p className={`${CARD} mt-3 text-fg-sub`}>{t("nav.not_open_message")}</p>
    </section>
  );
}
