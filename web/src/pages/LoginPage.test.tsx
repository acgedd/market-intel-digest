import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ME, installFetch, json, noContent, type FakeHandler } from "../test/fakeFetch";
import { renderApp } from "../test/renderApp";

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

function setup(login: FakeHandler) {
  let loggedIn = false;
  return installFetch({
    "GET /api/auth/me": () => (loggedIn ? json(200, ME) : json(401, { detail: "請先登入" })),
    "POST /api/auth/login": async (url, init) => {
      const res = await login(url, init);
      if (res.status === 204) loggedIn = true;
      return res;
    },
  });
}

async function fillAndSubmit() {
  await userEvent.type(await screen.findByLabelText("帳號"), "tester");
  await userEvent.type(screen.getByLabelText("密碼"), "a-password-123");
  await userEvent.click(screen.getByRole("button", { name: "登入" }));
}

describe("LoginPage", () => {
  it("logs in with JSON and goes to the remembered page", async () => {
    const calls = setup(() => noContent());
    renderApp("/login?next=%2Freports%3Ftopic%3DMT-08");
    await fillAndSubmit();
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/reports?topic=MT-08"));
    const login = calls.find((c) => c.url.pathname === "/api/auth/login");
    expect(new Headers(login?.init.headers).get("content-type")).toBe("application/json");
    expect(JSON.parse(String(login?.init.body))).toEqual({ username: "tester", password: "a-password-123" });
  });

  it("wrong password: message and the password box is cleared", async () => {
    setup(() => json(401, { detail: "帳號或密碼錯誤" }));
    renderApp("/login");
    await fillAndSubmit();
    expect(await screen.findByRole("alert")).toHaveTextContent("帳號或密碼錯誤");
    expect(screen.getByLabelText("密碼")).toHaveValue("");
    expect(screen.getByTestId("where")).toHaveTextContent("/login");
  });

  it.each([
    [429, { detail: "登入失敗太多次，請 15 分鐘後再試" }, "登入失敗太多次，請 15 分鐘後再試"],
    [503, { detail: "系統忙碌，請稍後再試" }, "系統忙碌，請稍後再試"],
  ])("HTTP %i shows the backend message", async (status, body, text) => {
    setup(() => json(status, body));
    renderApp("/login");
    await fillAndSubmit();
    expect(await screen.findByRole("alert")).toHaveTextContent(text);
  });

  it("backend not running: says so", async () => {
    setup(() => {
      throw new TypeError("Failed to fetch");
    });
    renderApp("/login");
    await fillAndSubmit();
    expect(await screen.findByRole("alert")).toHaveTextContent("連不到後端，請確認後端已啟動");
  });

  it("the button is disabled while the login is being sent", async () => {
    let release: (r: Response) => void = () => {};
    setup(() => new Promise<Response>((resolve) => (release = resolve)));
    renderApp("/login");
    await fillAndSubmit();
    const button = await screen.findByRole("button", { name: "登入中…" });
    expect(button).toBeDisabled();
    release(noContent());
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/activity"));
  });
});

describe("LoginPage motion", () => {
  it("M-11 a successful login shows the toast 已登入 on the page it goes to", async () => {
    setup(() => noContent());
    renderApp("/login?next=%2Fsettings");
    await fillAndSubmit();
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/settings"));
    expect(screen.getAllByTestId("toast").map((el) => el.textContent)).toEqual(["已登入"]);
  });

  it("M-06 a wrong password has no toast", async () => {
    setup(() => json(401, { detail: "帳號或密碼錯誤", code: "auth.bad_credentials" }));
    renderApp("/login");
    await fillAndSubmit();
    await screen.findByRole("alert");
    expect(screen.queryAllByTestId("toast")).toHaveLength(0);
  });
});
