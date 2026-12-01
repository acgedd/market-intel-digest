/**
 * Copy with formatting: text/html plus text/plain in one clipboard item. Browsers without `ClipboardItem`
 * (or that refuse the rich write) get the plain text instead and the caller is told with "plain".
 * If even the plain copy fails this throws, so the page can show the failure.
 */
export async function copyRich(html: string, text: string): Promise<"rich" | "plain"> {
  const clip = typeof navigator === "undefined" ? undefined : navigator.clipboard;
  if (typeof ClipboardItem !== "undefined" && clip && typeof clip.write === "function") {
    try {
      await clip.write([
        new ClipboardItem({
          "text/html": new Blob([html], { type: "text/html" }),
          "text/plain": new Blob([text], { type: "text/plain" }),
        }),
      ]);
      return "rich";
    } catch (err) {
      console.error("[clipboard] rich copy failed, trying plain text", err);
    }
  }
  if (!clip || typeof clip.writeText !== "function") {
    const err = new Error("clipboard is not available");
    console.error("[clipboard] plain copy failed", err);
    throw err;
  }
  try {
    await clip.writeText(text);
  } catch (err) {
    console.error("[clipboard] plain copy failed", err);
    throw err;
  }
  return "plain";
}
