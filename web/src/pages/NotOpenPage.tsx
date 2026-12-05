import { CARD, PAGE_TITLE } from "../lib/ui";

export default function NotOpenPage({ label }: { label: string }) {
  return (
    <section className="max-w-xl">
      <h1 className={PAGE_TITLE}>{label}</h1>
      <p className={`${CARD} mt-3 text-fg-sub`}>這個功能尚未開放。</p>
    </section>
  );
}
