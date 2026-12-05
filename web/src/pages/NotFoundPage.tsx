import { Link } from "react-router";
import { LINK, PAGE_TITLE } from "../lib/ui";

export default function NotFoundPage() {
  return (
    <main className="mx-auto max-w-xl p-8">
      <h1 className={PAGE_TITLE}>找不到這個頁面</h1>
      <p className="mt-3 text-fg-sub">網址可能打錯了。</p>
      <Link to="/activity" className={`${LINK} mt-4 inline-block`}>回到即時動態</Link>
    </main>
  );
}
