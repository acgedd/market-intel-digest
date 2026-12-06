import { useT } from "../lib/i18n";
import { BTN } from "../lib/ui";

/** Previous / next page buttons for the report lists. `page` is 1-based. */
export function Pager({ page, pages, onPage }: { page: number; pages: number; onPage: (page: number) => void }) {
  const t = useT();
  return (
    <nav aria-label={t("common.pagination")} className="mt-3 flex items-center gap-2">
      <button
        type="button"
        disabled={page <= 1}
        onClick={() => onPage(page - 1)}
        className={`${BTN} px-3 py-1 text-sm`}
      >
        {t("common.previous")}
      </button>
      <button
        type="button"
        disabled={page >= pages}
        onClick={() => onPage(page + 1)}
        className={`${BTN} px-3 py-1 text-sm`}
      >
        {t("common.next")}
      </button>
    </nav>
  );
}
