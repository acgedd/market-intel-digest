export default function NotOpenPage({ label }: { label: string }) {
  return (
    <section className="max-w-xl">
      <h1 className="text-xl font-semibold">{label}</h1>
      <p className="mt-3 rounded-md border border-slate-200 bg-white p-4 text-slate-600">這個功能尚未開放。</p>
    </section>
  );
}
