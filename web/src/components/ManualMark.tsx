import { CHIP } from "../lib/ui";

/** The 「人工」 mark: this value was chosen by a person, not by the system. The automatic value is in the title. */
export function ManualMark({ auto }: { auto: string | null }) {
  return (
    <span
      title={`自動值：${auto ?? "無"}`}
      className={`rounded px-1.5 py-0.5 text-xs ${CHIP}`}
    >
      人工
    </span>
  );
}
