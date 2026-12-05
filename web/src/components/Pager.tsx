import { BTN } from "../lib/ui";

/** 上一頁 / 下一頁 for the report tables. `page` is 1-based. */
export function Pager({ page, pages, onPage }: { page: number; pages: number; onPage: (page: number) => void }) {
  return (
    <nav aria-label="分頁" className="mt-3 flex items-center gap-2">
      <button
        type="button"
        disabled={page <= 1}
        onClick={() => onPage(page - 1)}
        className={`${BTN} px-3 py-1 text-sm`}
      >
        上一頁
      </button>
      <button
        type="button"
        disabled={page >= pages}
        onClick={() => onPage(page + 1)}
        className={`${BTN} px-3 py-1 text-sm`}
      >
        下一頁
      </button>
    </nav>
  );
}
