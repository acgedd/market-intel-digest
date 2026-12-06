import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ME, installFetch, json, noContent } from "../test/fakeFetch";
import { renderApp } from "../test/renderApp";
import { ApiError, apiFetch } from "./api";

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

describe("login state", () => {
  it("not logged in: a protected page goes to /login and remembers the page", async () => {
    installFetch({ "GET /api/auth/me": () => json(401, { detail: "請先登入" }) });
    renderApp("/reports?relevance=any");
    await waitFor(() =>
      expect(screen.getByTestId("where")).toHaveTextContent("/login?next=%2Freports%3Frelevance%3Dany"),
    );
    expect(screen.getByRole("button", { name: "登入" })).toBeInTheDocument();
  });

  it("logged in, then any API call gets 401: back to /login, remembering the page, with a notice", async () => {
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/anything": () => json(401, { detail: "請先登入" }),
    });
    renderApp("/settings?x=1");
    expect(await screen.findByText("tester")).toBeInTheDocument();
    await act(async () => {
      await expect(apiFetch("/api/anything")).rejects.toBeInstanceOf(ApiError);
    });
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/login?next=%2Fsettings%3Fx%3D1"));
    expect(screen.getByRole("status")).toHaveTextContent("登入已過期，請重新登入");
  });

  it("backend not reachable at start: full-page error with a retry button", async () => {
    let up = false;
    installFetch({
      "GET /api/auth/me": () => {
        if (!up) throw new TypeError("Failed to fetch");
        return json(200, ME);
      },
    });
    renderApp("/settings");
    expect(await screen.findByRole("alert")).toHaveTextContent("連不到後端，請確認後端已啟動");
    up = true;
    await userEvent.click(screen.getByRole("button", { name: "重試" }));
    expect(await screen.findByText("tester")).toBeInTheDocument();
  });

  it("logout: POST with JSON, then the login page", async () => {
    let loggedIn = true;
    const calls = installFetch({
      "GET /api/auth/me": () => (loggedIn ? json(200, ME) : json(401, { detail: "請先登入" })),
      "POST /api/auth/logout": () => {
        loggedIn = false;
        return noContent();
      },
    });
    renderApp("/settings");
    await userEvent.click(await screen.findByRole("button", { name: "登出" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent(/^\/login$/));
    const logout = calls.find((c) => c.url.pathname === "/api/auth/logout");
    expect(new Headers(logout?.init.headers).get("content-type")).toBe("application/json");
  });

  it("logout the server may not have received: the login page says so", async () => {
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "POST /api/auth/logout": () => {
        throw new TypeError("Failed to fetch");
      },
    });
    renderApp("/settings");
    await userEvent.click(await screen.findByRole("button", { name: "登出" }));
    expect(await screen.findByText("伺服器可能沒收到登出，請確認")).toBeInTheDocument();
  });
});

describe("auth motion", () => {
  it("M-11 signing out shows the toast 已登出 on the login page; a logout the server may not have got shows none", async () => {
    let loggedIn = true;
    installFetch({
      "GET /api/auth/me": () => (loggedIn ? json(200, ME) : json(401, { detail: "請先登入" })),
      "POST /api/auth/logout": () => {
        loggedIn = false;
        return noContent();
      },
    });
    renderApp("/settings");
    await userEvent.click(await screen.findByRole("button", { name: "登出" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent(/^\/login$/));
    expect(screen.getAllByTestId("toast").map((el) => el.textContent)).toEqual(["已登出"]);
  });

  it("M-06 a failed logout has no toast", async () => {
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "POST /api/auth/logout": () => {
        throw new TypeError("Failed to fetch");
      },
    });
    renderApp("/settings");
    await userEvent.click(await screen.findByRole("button", { name: "登出" }));
    expect(await screen.findByText("伺服器可能沒收到登出，請確認")).toBeInTheDocument();
    expect(screen.queryAllByTestId("toast")).toHaveLength(0);
  });
});
