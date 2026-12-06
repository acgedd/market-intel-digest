import { useT } from "../lib/i18n";
import { CHIP } from "../lib/ui";

/** The "Manual" mark: this value was chosen by a person, not by the system. The automatic value is in the title. */
export function ManualMark({ auto }: { auto: string | null }) {
  const t = useT();
  return (
    <span
      title={t("curate.auto_value", { value: auto ?? t("curate.none") })}
      className={`rounded px-1.5 py-0.5 text-xs ${CHIP}`}
    >
      {t("curate.manual")}
    </span>
  );
}
