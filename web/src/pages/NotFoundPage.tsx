import { Link } from "react-router";
import { useT } from "../lib/i18n";
import { LINK, PAGE_TITLE } from "../lib/ui";

export default function NotFoundPage() {
  const t = useT();
  return (
    <main className="mx-auto max-w-xl p-8">
      <h1 className={PAGE_TITLE}>{t("notfound.title")}</h1>
      <p className="mt-3 text-fg-sub">{t("notfound.hint")}</p>
      <Link to="/activity" className={`${LINK} mt-4 inline-block`}>{t("notfound.back")}</Link>
    </main>
  );
}
