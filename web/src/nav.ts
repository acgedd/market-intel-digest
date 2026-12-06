import type { MessageKey } from "./lib/i18n";

/** Left menu. `open: false` items are shown grey with a "coming soon" label and are not links. `labelKey` is a catalog key. */
export interface NavItem {
  path: string;
  labelKey: MessageKey;
  open: boolean;
}

export const NAV_ITEMS: NavItem[] = [
  { path: "/activity", labelKey: "nav.activity", open: true },
  { path: "/upload", labelKey: "nav.upload", open: true },
  { path: "/curate", labelKey: "nav.curate", open: true },
  { path: "/newsletter", labelKey: "nav.newsletter", open: true },
  { path: "/settings", labelKey: "nav.settings", open: true },
];

export const NOT_OPEN_ITEMS = NAV_ITEMS.filter((item) => !item.open);
