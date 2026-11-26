import { Link } from "react-router";

export default function NotFoundPage() {
  return (
    <main className="mx-auto max-w-xl p-8">
      <h1 className="text-xl font-semibold">找不到這個頁面</h1>
      <p className="mt-3 text-slate-600">網址可能打錯了。</p>
      <Link to="/activity" className="mt-4 inline-block text-sky-700 underline">回到即時動態</Link>
    </main>
  );
}
