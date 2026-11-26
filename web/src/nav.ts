/** Left menu. `open: false` items are shown grey with 「尚未開放」 and are not links. */
export interface NavItem {
  path: string;
  label: string;
  open: boolean;
}

export const NAV_ITEMS: NavItem[] = [
  { path: "/activity", label: "即時動態", open: true },
  { path: "/reports", label: "最近的報告", open: true },
  { path: "/upload", label: "上傳", open: false },
  { path: "/curate", label: "挑選與歸類", open: false },
  { path: "/newsletter", label: "電子報", open: false },
  { path: "/settings", label: "設定", open: false },
];

export const NOT_OPEN_ITEMS = NAV_ITEMS.filter((item) => !item.open);
