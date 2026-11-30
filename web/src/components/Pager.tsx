/** 上一頁 / 下一頁 for the report tables. `page` is 1-based. */
export function Pager({ page, pages, onPage }: { page: number; pages: number; onPage: (page: number) => void }) {
  return (
    <nav aria-label="分頁" className="mt-3 flex items-center gap-2">
      <button
        type="button"
        disabled={page <= 1}
        onClick={() => onPage(page - 1)}
        className="rounded-md border border-slate-300 px-3 py-1 text-sm disabled:text-slate-400"
      >
        上一頁
      </button>
      <button
        type="button"
        disabled={page >= pages}
        onClick={() => onPage(page + 1)}
        className="rounded-md border border-slate-300 px-3 py-1 text-sm disabled:text-slate-400"
      >
        下一頁
      </button>
    </nav>
  );
}
