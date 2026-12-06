import PageTitle from "../components/PageTitle";
import type { MessageKey } from "../lib/i18n";
import { useT } from "../lib/i18n";
import { CARD } from "../lib/ui";

export default function NotOpenPage({ labelKey }: { labelKey: MessageKey }) {
  const t = useT();
  return (
    <section className="max-w-xl">
      <PageTitle>{t(labelKey)}</PageTitle>
      <p className={`${CARD} mt-3 text-fg-sub`}>{t("nav.not_open_message")}</p>
    </section>
  );
}
