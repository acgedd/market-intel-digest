import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Login page background: slow flowing smoke / silk in three cool grays, drawn by one WebGL fragment shader
 * (simplex noise, domain warp, fold shading, thin streaks, soft light, vignette, fine grain). The warp offsets move
 * on circles, so the picture at the end of each 10 s loop equals the start: a seamless loop.
 *
 * Decoration only (aria-hidden, no pointer events), no network, no images, no inline styles. Drawn at about half the
 * CSS resolution and stretched smoothly; 24 fps at most; paused while the tab is hidden; one still frame when the
 * system asks for reduced motion. Without WebGL (or when the context is lost for good) it draws one static 2D
 * radial gradient in the same colors instead.
 */

/** One loop of the flow, in milliseconds. */
export const LOOP_MS = 10_000;
/** Palette D (chosen by the user): base = darkest, mid = the cloth, hi = the light streaks. */
export const PALETTE = { base: "#121314", mid: "#2A2C2E", hi: "#D0D3D6" } as const;
/** Canvas pixels per CSS pixel. */
export const RENDER_SCALE = 0.5;
/** Most canvas pixels drawn per frame (large screens are scaled down further). */
export const MAX_PIXELS = 1_200_000;
/** After a lost WebGL context, wait this long for it to come back before falling back to the still gradient. */
export const LOST_WAIT_MS = 3000;
/** Where the soft light sits, as a fraction of width and height from the bottom left (as in the shader). */
const LIGHT_CENTER = [0.6, 0.42] as const;
const FRAME_MS = 1000 / 24;
const RESIZE_DEBOUNCE_MS = 150;

const CANVAS_CLASS = "pointer-events-none fixed inset-0 -z-10 h-full w-full";

/** Angle of the loop at `ms` milliseconds after start: 0 at the start of every loop, pi halfway. */
export function loopTheta(ms: number): number {
  const m = ((ms % LOOP_MS) + LOOP_MS) % LOOP_MS;
  return (2 * Math.PI * m) / LOOP_MS;
}

/** Canvas backing size for a CSS viewport: RENDER_SCALE of it, capped at MAX_PIXELS, at least 1 x 1. */
export function backingSize(cssWidth: number, cssHeight: number): { w: number; h: number } {
  let w = Math.max(1, Math.round(cssWidth * RENDER_SCALE));
  let h = Math.max(1, Math.round(cssHeight * RENDER_SCALE));
  if (w * h > MAX_PIXELS) {
    const k = Math.sqrt(MAX_PIXELS / (w * h));
    w = Math.max(1, Math.floor(w * k));
    h = Math.max(1, Math.floor(h * k));
  }
  return { w, h };
}

function rgb(hex: string): [number, number, number] {
  return [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255) as [number, number, number];
}

function prefersReducedMotion(): boolean {
  return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
}

const VS = "attribute vec2 a; void main(){ gl_Position = vec4(a, 0.0, 1.0); }";

// The approved sample's shader, drawn on one full-screen quad (so uRes is the whole canvas and there is no tile origin).
const FS = `
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif
uniform vec2 uRes; uniform float uTheta; uniform float uSeed;
uniform vec3 uBase; uniform vec3 uMid; uniform vec3 uHi;
vec3 permute(vec3 x){ return mod(((x*34.0)+1.0)*x, 289.0); }
float snoise(vec2 v){
  const vec4 C = vec4(0.211324865405187, 0.366025403784439, -0.577350269189626, 0.024390243902439);
  vec2 i = floor(v + dot(v, C.yy));
  vec2 x0 = v - i + dot(i, C.xx);
  vec2 i1 = (x0.x > x0.y) ? vec2(1.0, 0.0) : vec2(0.0, 1.0);
  vec4 x12 = x0.xyxy + C.xxzz; x12.xy -= i1;
  i = mod(i, 289.0);
  vec3 p = permute(permute(i.y + vec3(0.0, i1.y, 1.0)) + i.x + vec3(0.0, i1.x, 1.0));
  vec3 m = max(0.5 - vec3(dot(x0,x0), dot(x12.xy,x12.xy), dot(x12.zw,x12.zw)), 0.0);
  m = m*m; m = m*m;
  vec3 x = 2.0 * fract(p * C.www) - 1.0;
  vec3 h = abs(x) - 0.5; vec3 ox = floor(x + 0.5); vec3 a0 = x - ox;
  m *= 1.79284291400159 - 0.85373472095314 * (a0*a0 + h*h);
  vec3 g; g.x = a0.x*x0.x + h.x*x0.y; g.yz = a0.yz*x12.xz + h.yz*x12.yw;
  return 130.0 * dot(m, g);
}
float fbm(vec2 p){
  float s = 0.0, a = 0.55; mat2 m = mat2(1.5, 1.1, -1.1, 1.5);
  for (int i = 0; i < 3; i++){ s += a * snoise(p); p = m * p; a *= 0.45; }
  return s;
}
void main(){
  vec2 frag = gl_FragCoord.xy;
  vec2 n = frag / uRes;
  vec2 p = vec2(frag.x / uRes.y, n.y) * 0.7;
  // Offsets move on circles, so the picture at theta = 2*pi equals theta = 0: a seamless loop.
  vec2 c1 = vec2(cos(uTheta), sin(uTheta));
  vec2 c2 = vec2(cos(uTheta + 2.1), sin(uTheta + 2.1));
  vec2 q = vec2(fbm(p + 0.28*c1), fbm(p + vec2(5.2, 1.3) - 0.22*c1));
  vec2 r = vec2(fbm(p + 0.9*q + vec2(1.7, 9.2) + 0.18*c2), fbm(p + 0.9*q + vec2(8.3, 2.8) - 0.18*c2));
  float f = fbm(p + 0.8*r);
  float v = smoothstep(-0.55, 0.65, f);
  // Fold shading: light from the upper right across the warp direction.
  float fold = 0.5 + 0.5 * dot(normalize(r + 1e-4), normalize(vec2(0.55, 0.85)));
  // Silk streaks: thin wisps along the flow, only where the cloth is lit.
  float band = abs(sin((q.x * 2.2 + r.y * 1.6 + f) * 5.0));
  float streak = pow(1.0 - band, 18.0) * smoothstep(0.45, 0.85, v * fold);
  float light = smoothstep(1.0, 0.0, length((n - vec2(0.6, 0.42)) * vec2(0.9, 1.3)));
  vec3 col = mix(uBase, uMid, v * (0.25 + 0.85 * light) * (0.55 + 0.6 * fold));
  col += uHi * (streak * 0.22 + pow(v * fold, 2.5) * 0.22) * light;
  col *= mix(0.72, 1.0, smoothstep(1.15, 0.25, length(n - 0.5)));
  float g = fract(sin(dot(frag + uSeed, vec2(12.9898, 78.233))) * 43758.5453);
  col += (g - 0.5) * 0.03;
  gl_FragColor = vec4(col, 1.0);
}`;

interface GlProgram {
  program: WebGLProgram;
  shaders: WebGLShader[];
  buffer: WebGLBuffer;
  uRes: WebGLUniformLocation | null;
  uTheta: WebGLUniformLocation | null;
  uSeed: WebGLUniformLocation | null;
}

/** Compiles and links the shader, uploads the quad and the palette. Throws with the driver's log on failure. */
function buildProgram(gl: WebGLRenderingContext): GlProgram {
  const shaders: WebGLShader[] = [];
  const compile = (type: number, src: string) => {
    const s = gl.createShader(type);
    if (!s) throw new Error("createShader returned null");
    shaders.push(s);
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(`shader compile failed: ${gl.getShaderInfoLog(s)}`);
    return s;
  };
  const program = gl.createProgram();
  if (!program) throw new Error("createProgram returned null");
  try {
    gl.attachShader(program, compile(gl.VERTEX_SHADER, VS));
    gl.attachShader(program, compile(gl.FRAGMENT_SHADER, FS));
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(`program link failed: ${gl.getProgramInfoLog(program)}`);
    gl.useProgram(program);
    const buffer = gl.createBuffer();
    if (!buffer) throw new Error("createBuffer returned null");
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(program, "a");
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    gl.uniform3fv(gl.getUniformLocation(program, "uBase"), rgb(PALETTE.base));
    gl.uniform3fv(gl.getUniformLocation(program, "uMid"), rgb(PALETTE.mid));
    gl.uniform3fv(gl.getUniformLocation(program, "uHi"), rgb(PALETTE.hi));
    return {
      program,
      shaders,
      buffer,
      uRes: gl.getUniformLocation(program, "uRes"),
      uTheta: gl.getUniformLocation(program, "uTheta"),
      uSeed: gl.getUniformLocation(program, "uSeed"),
    };
  } catch (err) {
    gl.deleteProgram(program);
    shaders.forEach((s) => gl.deleteShader(s));
    throw err;
  }
}

function releaseProgram(gl: WebGLRenderingContext, p: GlProgram): void {
  gl.deleteBuffer(p.buffer);
  gl.deleteProgram(p.program);
  p.shaders.forEach((s) => gl.deleteShader(s));
}

/** The moving WebGL version. Calls onFail (once) when WebGL cannot be used; the parent then shows the still one. */
function ShaderCanvas({ onFail }: { onFail: (reason: string) => void }) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const reduce = prefersReducedMotion();
    const start = performance.now();
    let prog: GlProgram | null = null;
    let frame = 0;
    let last = -Infinity;
    let seedFrame = 0;
    let avgMs = 0;
    let resizeTimer: ReturnType<typeof setTimeout> | undefined;
    let lostTimer: ReturnType<typeof setTimeout> | undefined;
    let failed = false;
    const fail = (reason: string) => {
      if (failed) return;
      failed = true;
      pause();
      onFail(reason);
    };

    const size = () => {
      const { w, h } = backingSize(window.innerWidth, window.innerHeight);
      canvas.width = w;
      canvas.height = h;
    };
    size();
    const gl = canvas.getContext("webgl", {
      alpha: true,
      antialias: false,
      depth: false,
      stencil: false,
      preserveDrawingBuffer: false,
      powerPreference: "low-power",
    }) as WebGLRenderingContext | null;
    if (!gl) {
      fail("WebGL is not available");
      return;
    }

    const draw = (elapsed: number) => {
      if (!prog) return;
      const t0 = performance.now();
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.uniform2f(prog.uRes, canvas.width, canvas.height);
      gl.uniform1f(prog.uTheta, reduce ? 0 : loopTheta(elapsed));
      gl.uniform1f(prog.uSeed, reduce ? 0 : (seedFrame++ % 64) * 7);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      // Debug value (CPU time to submit the frame, smoothed); the GPU work itself runs after this returns.
      const ms = performance.now() - t0;
      avgMs = avgMs ? avgMs * 0.9 + ms * 0.1 : ms;
      canvas.dataset.frameMs = avgMs.toFixed(2);
    };
    const elapsed = () => performance.now() - start;
    const tick = (time: number) => {
      frame = requestAnimationFrame(tick);
      if (time - last < FRAME_MS) return; // 24 fps cap
      last = time;
      draw(time - start);
    };
    function play() {
      if (!reduce && !failed && prog && !document.hidden && !frame) frame = requestAnimationFrame(tick);
    }
    function pause() {
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
    }
    const setup = (): boolean => {
      try {
        prog = buildProgram(gl);
        return true;
      } catch (err) {
        prog = null;
        fail(err instanceof Error ? err.message : String(err));
        return false;
      }
    };

    const onVisibility = () => (document.hidden ? pause() : play());
    const onResize = () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        size();
        draw(elapsed());
      }, RESIZE_DEBOUNCE_MS);
    };
    const onLost = (event: Event) => {
      event.preventDefault(); // allows the browser to restore the context
      pause();
      prog = null; // the old handles are dead
      clearTimeout(lostTimer);
      lostTimer = setTimeout(() => fail("WebGL context lost and not restored"), LOST_WAIT_MS);
    };
    const onRestored = () => {
      clearTimeout(lostTimer);
      if (failed || !setup()) return;
      draw(elapsed());
      play();
    };

    canvas.addEventListener("webglcontextlost", onLost);
    canvas.addEventListener("webglcontextrestored", onRestored);
    window.addEventListener("resize", onResize);
    document.addEventListener("visibilitychange", onVisibility);
    if (setup()) {
      draw(reduce ? 0 : elapsed());
      play();
    }

    return () => {
      failed = true;
      pause();
      clearTimeout(resizeTimer);
      clearTimeout(lostTimer);
      canvas.removeEventListener("webglcontextlost", onLost);
      canvas.removeEventListener("webglcontextrestored", onRestored);
      window.removeEventListener("resize", onResize);
      document.removeEventListener("visibilitychange", onVisibility);
      if (prog && !gl.isContextLost()) releaseProgram(gl, prog);
      prog = null;
      // Free the GPU context only when the canvas is really gone. In development StrictMode runs this cleanup and
      // mounts again on the same canvas, which must get a working context back.
      if (!canvas.isConnected) gl.getExtension("WEBGL_lose_context")?.loseContext();
    };
  }, [onFail]);

  return <canvas ref={ref} aria-hidden="true" className={CANVAS_CLASS} />;
}

/** Fallback: one static radial gradient, the cloth color lit around the light center, the base color at the edges. */
function StillGradient() {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return; // the page's own canvas color shows through: still not a broken area
    let timer: ReturnType<typeof setTimeout> | undefined;
    const paint = () => {
      const { w, h } = backingSize(window.innerWidth, window.innerHeight);
      canvas.width = w;
      canvas.height = h;
      const cx = LIGHT_CENTER[0] * w;
      const cy = (1 - LIGHT_CENTER[1]) * h; // the shader counts y from the bottom, the 2D canvas from the top
      const gradient = ctx.createRadialGradient(cx, cy, 0, cx, cy, Math.hypot(w, h) * 0.6);
      gradient.addColorStop(0, PALETTE.mid);
      gradient.addColorStop(1, PALETTE.base);
      ctx.fillStyle = gradient;
      ctx.fillRect(0, 0, w, h);
    };
    const onResize = () => {
      clearTimeout(timer);
      timer = setTimeout(paint, RESIZE_DEBOUNCE_MS);
    };
    paint();
    window.addEventListener("resize", onResize);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("resize", onResize);
    };
  }, []);

  return <canvas ref={ref} aria-hidden="true" className={CANVAS_CLASS} />;
}

export default function FlowBackground() {
  const [still, setStill] = useState(false);
  const warned = useRef(false);
  const onFail = useCallback((reason: string) => {
    if (!warned.current) {
      warned.current = true;
      console.warn(`Login background: using the still gradient (${reason})`);
    }
    setStill(true);
  }, []);

  return still ? <StillGradient key="still" /> : <ShaderCanvas key="gl" onFail={onFail} />;
}
