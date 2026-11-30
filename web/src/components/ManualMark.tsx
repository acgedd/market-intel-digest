/** The 「人工」 mark: this value was chosen by a person, not by the system. The automatic value is in the title. */
export function ManualMark({ auto }: { auto: string | null }) {
  return (
    <span
      title={`自動值：${auto ?? "無"}`}
      className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-xs text-amber-900"
    >
      人工
    </span>
  );
}
