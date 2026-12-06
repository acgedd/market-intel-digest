import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FramedNotice } from "./FramedNotice";

/**
 * docs/features/csp_proxy.feature C-06: inside another site's iframe the page shows only this notice
 * and a link that opens the address in a new tab. Nothing else, no request to the backend.
 */

const HREF = "https://mir.example/curate?decision=adopted";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("FramedNotice", () => {
  it("C-06 says the page cannot be embedded", () => {
    render(<FramedNotice href={HREF} />);
    expect(screen.getByText("這個頁面不能嵌入其他網站。")).toBeInTheDocument();
  });

  it("C-06 links to the same address, in a new tab, without opener or referrer", () => {
    render(<FramedNotice href={HREF} />);
    const link = screen.getByRole("link", { name: /開啟/ });
    expect(link).toHaveAttribute("href", HREF);
    expect(link).toHaveAttribute("target", "_blank");
    const rel = (link.getAttribute("rel") ?? "").split(/\s+/);
    expect(rel).toEqual(expect.arrayContaining(["noopener", "noreferrer"]));
  });

  it("C-06 an address that is not http(s) is not made into a link", () => {
    render(<FramedNotice href="javascript:alert(1)" />);
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText("這個頁面不能嵌入其他網站。")).toBeInTheDocument();
  });

  it("C-06 shows no login form and asks the backend nothing", () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    render(<FramedNotice href={HREF} />);
    expect(screen.queryByLabelText("帳號")).toBeNull();
    expect(screen.queryByLabelText("密碼")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});
