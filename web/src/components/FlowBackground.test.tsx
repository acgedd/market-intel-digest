import { act, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import FlowBackground, {
  LOOP_MS,
  LOST_WAIT_MS,
  MAX_PIXELS,
  PALETTE,
  RENDER_SCALE,
  backingSize,
  loopTheta,
} from "./FlowBackground";

// jsdom has no WebGL: a small fake context with just the calls the component makes.
function makeFakeGl(opts: { compiles?: boolean } = {}) {
  let lost = false;
  const loseContext = vi.fn(() => {
    lost = true;
  });
  const gl = {
    VERTEX_SHADER: 1,
    FRAGMENT_SHADER: 2,
    COMPILE_STATUS: 3,
    LINK_STATUS: 4,
    ARRAY_BUFFER: 5,
    STATIC_DRAW: 6,
    FLOAT: 7,
    TRIANGLE_STRIP: 8,
    createShader: vi.fn(() => ({})),
    shaderSource: vi.fn(),
    compileShader: vi.fn(),
    getShaderParameter: vi.fn(() => opts.compiles ?? true),
    getShaderInfoLog: vi.fn(() => "fake compile error"),
    deleteShader: vi.fn(),
    createProgram: vi.fn(() => ({})),
    attachShader: vi.fn(),
    linkProgram: vi.fn(),
    getProgramParameter: vi.fn(() => true),
    getProgramInfoLog: vi.fn(() => ""),
    useProgram: vi.fn(),
    deleteProgram: vi.fn(),
    createBuffer: vi.fn(() => ({})),
    bindBuffer: vi.fn(),
    bufferData: vi.fn(),
    deleteBuffer: vi.fn(),
    getAttribLocation: vi.fn(() => 0),
    enableVertexAttribArray: vi.fn(),
    vertexAttribPointer: vi.fn(),
    getUniformLocation: vi.fn((_p: unknown, name: string) => ({ name })),
    uniform1f: vi.fn(),
    uniform2f: vi.fn(),
    uniform3fv: vi.fn(),
    viewport: vi.fn(),
    drawArrays: vi.fn(),
    isContextLost: vi.fn(() => lost),
    getExtension: vi.fn((name: string) => (name === "WEBGL_lose_context" ? { loseContext } : null)),
    loseContext,
    setLost: (v: boolean) => {
      lost = v;
    },
  };
  return gl;
}

const fake2d = {
  createRadialGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
  fillRect: vi.fn(),
  fillStyle: "" as unknown,
};

let gl: ReturnType<typeof makeFakeGl> | null;
let nextId = 0;
let frameCallbacks: FrameRequestCallback[] = [];
const raf = vi.fn((cb: FrameRequestCallback) => {
  frameCallbacks.push(cb);
  return ++nextId;
});
/** Runs the newest requested animation frame at `time` (what the browser does on the next refresh). */
function runFrame(time: number) {
  const cb = frameCallbacks[frameCallbacks.length - 1];
  act(() => cb(time));
}
function thetaCalls(): number[] {
  return gl!.uniform1f.mock.calls.filter(([loc]) => (loc as { name: string }).name === "uTheta").map(([, v]) => v as number);
}
const caf = vi.fn();

function reducedMotion(reduce: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: reduce && query.includes("prefers-reduced-motion"),
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
}

function canvasOf(container: HTMLElement): HTMLCanvasElement {
  const canvas = container.querySelector("canvas");
  if (!canvas) throw new Error("no canvas");
  return canvas;
}

beforeEach(() => {
  nextId = 0;
  frameCallbacks = [];
  raf.mockClear();
  caf.mockClear();
  fake2d.createRadialGradient.mockClear();
  fake2d.fillRect.mockClear();
  gl = makeFakeGl();
  vi.stubGlobal("requestAnimationFrame", raf);
  vi.stubGlobal("cancelAnimationFrame", caf);
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(((type: string) => {
    if (type === "webgl") return gl;
    if (type === "2d") return fake2d;
    return null;
  }) as unknown as HTMLCanvasElement["getContext"]);
  Object.defineProperty(document, "hidden", { configurable: true, get: () => false });
  reducedMotion(false);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("FlowBackground", () => {
  it("(a) renders an aria-hidden canvas that takes no pointer events and is stretched smoothly", () => {
    const { container } = render(<FlowBackground />);
    const canvas = container.querySelector('canvas[aria-hidden="true"]');
    expect(canvas).not.toBeNull();
    expect(canvas).toHaveClass("pointer-events-none", "fixed", "inset-0", "-z-10", "h-full", "w-full");
    expect(canvas!.className).not.toMatch(/pixelated/);
  });

  it("(b) with prefers-reduced-motion it draws one still frame and never starts the requestAnimationFrame loop", () => {
    reducedMotion(true);
    render(<FlowBackground />);
    expect(gl!.drawArrays).toHaveBeenCalledTimes(1);
    expect(gl!.uniform1f).toHaveBeenCalledWith({ name: "uTheta" }, 0);
    expect(gl!.uniform1f).toHaveBeenCalledWith({ name: "uSeed" }, 0);
    expect(raf).not.toHaveBeenCalled();
  });

  it("(c) unmounting cancels the loop, removes the listeners and releases the GL resources", () => {
    const removeWindow = vi.spyOn(window, "removeEventListener");
    const removeDocument = vi.spyOn(document, "removeEventListener");
    const removeCanvas = vi.spyOn(HTMLCanvasElement.prototype, "removeEventListener");
    const { unmount } = render(<FlowBackground />);
    expect(gl!.drawArrays).toHaveBeenCalledTimes(1);
    expect(raf).toHaveBeenCalledTimes(1);
    unmount();
    expect(caf).toHaveBeenCalledWith(nextId);
    expect(removeWindow).toHaveBeenCalledWith("resize", expect.any(Function));
    expect(removeDocument).toHaveBeenCalledWith("visibilitychange", expect.any(Function));
    expect(removeCanvas).toHaveBeenCalledWith("webglcontextlost", expect.any(Function));
    expect(removeCanvas).toHaveBeenCalledWith("webglcontextrestored", expect.any(Function));
    expect(gl!.deleteProgram).toHaveBeenCalledTimes(1);
    expect(gl!.deleteBuffer).toHaveBeenCalledTimes(1);
    expect(gl!.loseContext).toHaveBeenCalledTimes(1);
  });

  it("(d) the loop angle is the same at 0 and 10 s and pi at 5 s, so the 10 s loop is seamless", () => {
    expect(LOOP_MS).toBe(10_000);
    const a0 = loopTheta(0) % (2 * Math.PI);
    const a10 = loopTheta(10_000) % (2 * Math.PI);
    expect(a10).toBeCloseTo(a0, 12);
    expect(loopTheta(5000)).toBeCloseTo(Math.PI, 12);
    expect(loopTheta(12_500)).toBeCloseTo(Math.PI / 2, 12);
  });

  it("(e) the palette is D, the one the user chose", () => {
    expect(PALETTE).toEqual({ base: "#121314", mid: "#2A2C2E", hi: "#D0D3D6" });
  });

  it("(f) without WebGL it draws the static 2D gradient and warns once", () => {
    gl = null;
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const { container } = render(<FlowBackground />);
    expect(fake2d.createRadialGradient).toHaveBeenCalledTimes(1);
    expect(fake2d.fillRect).toHaveBeenCalledTimes(1);
    expect(warn).toHaveBeenCalledTimes(1);
    expect(raf).not.toHaveBeenCalled();
    expect(canvasOf(container)).toHaveAttribute("aria-hidden", "true");
  });

  it("(g) a shader that does not compile also falls back to the gradient, with one warning", () => {
    gl = makeFakeGl({ compiles: false });
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    render(<FlowBackground />);
    expect(gl.drawArrays).not.toHaveBeenCalled();
    expect(fake2d.fillRect).toHaveBeenCalledTimes(1);
    expect(warn).toHaveBeenCalledTimes(1);
    expect(warn.mock.calls[0][0]).toMatch(/fake compile error/);
  });

  it("(h) a lost context stops the loop; when it is restored the program is rebuilt and the loop resumes", () => {
    const { container } = render(<FlowBackground />);
    const canvas = canvasOf(container);
    expect(gl!.createProgram).toHaveBeenCalledTimes(1);
    const lost = new Event("webglcontextlost", { cancelable: true });
    act(() => {
      gl!.setLost(true);
      canvas.dispatchEvent(lost);
    });
    expect(lost.defaultPrevented).toBe(true);
    expect(caf).toHaveBeenCalledWith(1);
    raf.mockClear();
    act(() => {
      gl!.setLost(false);
      canvas.dispatchEvent(new Event("webglcontextrestored"));
    });
    expect(gl!.createProgram).toHaveBeenCalledTimes(2);
    expect(gl!.drawArrays).toHaveBeenCalledTimes(2);
    expect(raf).toHaveBeenCalledTimes(1);
  });

  it("(i) a lost context that is not restored falls back to the gradient after a wait, with one warning", () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const { container } = render(<FlowBackground />);
    act(() => {
      gl!.setLost(true);
      canvasOf(container).dispatchEvent(new Event("webglcontextlost", { cancelable: true }));
    });
    expect(fake2d.fillRect).not.toHaveBeenCalled();
    act(() => {
      vi.advanceTimersByTime(LOST_WAIT_MS);
    });
    expect(fake2d.fillRect).toHaveBeenCalledTimes(1);
    expect(warn).toHaveBeenCalledTimes(1);
  });

  it("(j) a hidden tab pauses the loop and a visible one resumes it", () => {
    let hidden = false;
    Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
    render(<FlowBackground />);
    expect(raf).toHaveBeenCalledTimes(1);
    hidden = true;
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(caf).toHaveBeenCalledWith(1);
    hidden = false;
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(raf).toHaveBeenCalledTimes(2);
  });

  it("(k) the canvas is drawn at half the CSS size, capped at MAX_PIXELS", () => {
    expect(backingSize(1920, 1080)).toEqual({ w: 960, h: 540 });
    expect(backingSize(375, 812)).toEqual({ w: 188, h: 406 });
    const big = backingSize(5120, 2880);
    expect(big.w * big.h).toBeLessThanOrEqual(MAX_PIXELS);
    expect(big.w / big.h).toBeCloseTo(5120 / 2880, 2);
    expect(backingSize(0, 0)).toEqual({ w: 1, h: 1 });
  });

  it("(l) on a normal tick uTheta gets loopTheta of the time since start", () => {
    vi.spyOn(performance, "now").mockReturnValue(1000);
    render(<FlowBackground />);
    expect(thetaCalls()).toEqual([loopTheta(0)]);
    runFrame(1000 + 2500);
    expect(thetaCalls()[1]).toBeCloseTo(loopTheta(2500), 12);
    expect(thetaCalls()[1]).toBeCloseTo(Math.PI / 2, 12);
  });

  it("(m) on a 60 Hz screen the cap gives about 24 frames per second, not 20", () => {
    vi.spyOn(performance, "now").mockReturnValue(0);
    render(<FlowBackground />);
    const before = gl!.drawArrays.mock.calls.length;
    for (let i = 1; i <= 120; i++) runFrame((i * 1000) / 60); // two seconds of refreshes
    const drawn = gl!.drawArrays.mock.calls.length - before;
    expect(drawn).toBeGreaterThanOrEqual(47);
    expect(drawn).toBeLessThanOrEqual(49);
  });

  it("(n) a restore within the wait cancels the fallback timer", () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const { container } = render(<FlowBackground />);
    const canvas = canvasOf(container);
    act(() => {
      gl!.setLost(true);
      canvas.dispatchEvent(new Event("webglcontextlost", { cancelable: true }));
    });
    act(() => {
      vi.advanceTimersByTime(LOST_WAIT_MS - 500);
    });
    act(() => {
      gl!.setLost(false);
      canvas.dispatchEvent(new Event("webglcontextrestored"));
    });
    expect(vi.getTimerCount()).toBe(0);
    act(() => {
      vi.advanceTimersByTime(LOST_WAIT_MS * 3);
    });
    expect(fake2d.fillRect).not.toHaveBeenCalled();
    expect(warn).not.toHaveBeenCalled();
    expect(canvasOf(container)).toBe(canvas);
  });

  it("(o) a program build that fails because the context was lost waits for the restore instead of falling back", () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    gl = makeFakeGl({ compiles: false });
    gl.setLost(true);
    const { container } = render(<FlowBackground />);
    expect(fake2d.fillRect).not.toHaveBeenCalled();
    expect(warn).not.toHaveBeenCalled();
    act(() => {
      gl!.setLost(false);
      gl!.getShaderParameter.mockReturnValue(true);
      canvasOf(container).dispatchEvent(new Event("webglcontextrestored"));
    });
    expect(gl.drawArrays).toHaveBeenCalledTimes(1);
    act(() => {
      vi.advanceTimersByTime(LOST_WAIT_MS * 2);
    });
    expect(warn).not.toHaveBeenCalled();
  });

  it("(p) a resize updates the backing size only after the 150 ms debounce, then redraws", () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const size = { w: 1000, h: 600 };
    vi.spyOn(window, "innerWidth", "get").mockImplementation(() => size.w);
    vi.spyOn(window, "innerHeight", "get").mockImplementation(() => size.h);
    const { container } = render(<FlowBackground />);
    const canvas = canvasOf(container);
    expect([canvas.width, canvas.height]).toEqual([1000 * RENDER_SCALE, 600 * RENDER_SCALE]);
    size.w = 800;
    size.h = 1200;
    act(() => {
      window.dispatchEvent(new Event("resize"));
      vi.advanceTimersByTime(149);
    });
    expect(canvas.width).toBe(500);
    expect(gl!.drawArrays).toHaveBeenCalledTimes(1);
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect([canvas.width, canvas.height]).toEqual([400, 600]);
    expect(gl!.drawArrays).toHaveBeenCalledTimes(2);
    expect(gl!.viewport).toHaveBeenLastCalledWith(0, 0, 400, 600);
  });

  it("(q) after the switch to the fallback no animation frame or timer keeps running", () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    vi.spyOn(console, "warn").mockImplementation(() => {});
    const { container } = render(<FlowBackground />);
    expect(raf).toHaveBeenCalledTimes(1);
    act(() => {
      gl!.setLost(true);
      canvasOf(container).dispatchEvent(new Event("webglcontextlost", { cancelable: true }));
    });
    expect(caf).toHaveBeenCalledWith(1);
    act(() => {
      vi.advanceTimersByTime(LOST_WAIT_MS);
    });
    expect(fake2d.fillRect).toHaveBeenCalledTimes(1);
    expect(vi.getTimerCount()).toBe(0);
    expect(raf).toHaveBeenCalledTimes(1);
    expect(gl!.loseContext).toHaveBeenCalledTimes(1); // the old WebGL canvas is gone, its context freed
  });

  it("(r) asks for a context that refuses software rendering, so slow WebGL uses the still gradient", () => {
    render(<FlowBackground />);
    const call = vi.mocked(HTMLCanvasElement.prototype.getContext).mock.calls.find(([type]) => type === "webgl");
    expect(call?.[1]).toMatchObject({ failIfMajorPerformanceCaveat: true, alpha: false });
  });
});
