/**
 * Login page background: the real shader source compiles and links in a real browser. The unit tests use a fake
 * WebGL context, so only this test would catch a GLSL error. The page's own context asks to fail on software
 * rendering (and then shows the still gradient), so this test makes a separate context without that flag; headless
 * Chromium renders it in software (SwiftShader).
 */
import { expect, test } from "@playwright/test";
import { FRAGMENT_SHADER_SOURCE, VERTEX_SHADER_SOURCE } from "../src/components/flowShaders";

test.use({ launchOptions: { args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] } });

test("login background: the WebGL shaders compile and link in Chromium", async ({ page, browserName }) => {
  test.skip(browserName !== "chromium", "shader compile check runs once (Chromium)");
  await page.goto("/login");
  await expect(page.locator('canvas[aria-hidden="true"]')).toBeAttached();
  const result = await page.evaluate(
    ([vs, fs]) => {
      const gl = document.createElement("canvas").getContext("webgl");
      if (!gl) return null;
      const compile = (type: number, src: string) => {
        const s = gl.createShader(type)!;
        gl.shaderSource(s, src);
        gl.compileShader(s);
        return { ok: gl.getShaderParameter(s, gl.COMPILE_STATUS) === true, log: gl.getShaderInfoLog(s) ?? "", s };
      };
      const v = compile(gl.VERTEX_SHADER, vs);
      const f = compile(gl.FRAGMENT_SHADER, fs);
      const program = gl.createProgram()!;
      gl.attachShader(program, v.s);
      gl.attachShader(program, f.s);
      gl.linkProgram(program);
      return {
        vertex: v.ok,
        fragment: f.ok,
        linked: gl.getProgramParameter(program, gl.LINK_STATUS) === true,
        logs: [v.log, f.log, gl.getProgramInfoLog(program) ?? ""].join(" ").trim(),
      };
    },
    [VERTEX_SHADER_SOURCE, FRAGMENT_SHADER_SOURCE] as const,
  );
  test.skip(result === null, "WebGL is not available in this browser, so the shaders cannot be compiled here");
  expect(result, result?.logs).toMatchObject({ vertex: true, fragment: true, linked: true });
});
