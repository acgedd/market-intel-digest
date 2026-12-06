import { useT } from "./i18n";
import { readerKey, relevanceKey } from "./reportFilters";

/**
 * Names of the fixed data values for display (i18n D6). The value itself (高, 業務, ...) stays what the API, the address
 * and the database use; only the text shown on screen is translated. An unknown value is shown as it is.
 */
export function useValueLabels(): { relevance: (level: string | null) => string; reader: (reader: string) => string } {
  const t = useT();
  return {
    relevance: (level) => {
      const key = relevanceKey(level);
      return key ? t(key) : (level ?? "");
    },
    reader: (reader) => {
      const key = readerKey(reader);
      return key ? t(key) : reader;
    },
  };
}
