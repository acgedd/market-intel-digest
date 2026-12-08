import { useEffect, useRef } from "react";

/**
 * Login page background: a soft silver ribbon and a thin bright line flowing from bottom left to top right,
 * drawn as coarse pixels in five grays with 4x4 Bayer ordered dithering. Decoration only (aria-hidden, no pointer
 * events), no network, no images. 24 fps at most; paused while the tab is hidden; one still frame when the system
 * asks for reduced motion.
 */

/** Each pixel cell covers this many CSS pixels. */
export const CELL = 6;
const FRAME_MS = 1000 / 24;
const RESIZE_DEBOUNCE_MS = 150;
/** Field time per millisecond: a slow drift. */
const SPEED = 0.0003;
/** Field time of the first (and, with reduced motion, only) frame. */
const STILL_T = 2;

/** Five grays, darkest first. The first one is the theme's canvas color (--color-canvas in index.css). */
export const GRAYS: readonly (readonly [number, number, number])[] = [
  [0x1c, 0x1c, 0x1b],
  [0x27, 0x27, 0x26],
  [0x36, 0x36, 0x34],
  [0x52, 0x52, 0x4f],
  [0x8a, 0x89, 0x85],
];
/** ImageData as 32-bit words is little-endian on every browser: alpha, blue, green, red from the top byte. */
const PACKED = Uint32Array.from(GRAYS, ([r, g, b]) => ((255 << 24) | (b << 16) | (g << 8) | r) >>> 0);
const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5].map((n) => (n + 0.5) / 16);

interface Field {
  w: number;
  h: number;
  image: ImageData;
  pixels: Uint32Array;
  // per column / per row terms, refilled each frame, so the per-pixel work is only arithmetic
  center: Float32Array;
  invWidth2: Float32Array;
  lineShift: Float32Array;
  sinA: Float32Array;
  cosA: Float32Array;
  rowWave: Float32Array;
  sinB: Float32Array;
  cosB: Float32Array;
}

function makeField(ctx: CanvasRenderingContext2D, canvas: HTMLCanvasElement): Field {
  const w = Math.max(1, Math.ceil(window.innerWidth / CELL));
  const h = Math.max(1, Math.ceil(window.innerHeight / CELL));
  canvas.width = w;
  canvas.height = h;
  const image = ctx.createImageData(w, h);
  return {
    w, h, image,
    pixels: new Uint32Array(image.data.buffer),
    center: new Float32Array(w), invWidth2: new Float32Array(w), lineShift: new Float32Array(w),
    sinA: new Float32Array(w), cosA: new Float32Array(w),
    rowWave: new Float32Array(h), sinB: new Float32Array(h), cosB: new Float32Array(h),
  };
}

/** Brightness 0-1 per cell: a domain-warped ribbon around a rising center line, plus a thin line beside it. */
function paint(f: Field, t: number): void {
  const { w, h, pixels } = f;
  for (let x = 0; x < w; x++) {
    const u = x / w;
    f.center[x] = 0.88 - 0.78 * u + 0.07 * Math.sin(u * 3.1 + t * 0.6);
    const width = 0.09 + 0.03 * Math.sin(u * 2.2 + t * 0.4);
    f.invWidth2[x] = 1 / (width * width);
    f.lineShift[x] = 0.035 * Math.sin(u * 4.7 - t * 0.8);
    f.sinA[x] = Math.sin(u * 7 - t);
    f.cosA[x] = Math.cos(u * 7 - t);
  }
  for (let y = 0; y < h; y++) {
    const v = y / h;
    f.rowWave[y] = v + 0.05 * Math.sin(v * 4.3 + t * 0.7);
    f.sinB[y] = Math.sin(v * 5);
    f.cosB[y] = Math.cos(v * 5);
  }
  const LINE_INV2 = 1 / (0.006 * 0.006);
  for (let y = 0; y < h; y++) {
    const row = y * w;
    const wave = f.rowWave[y], sB = f.sinB[y], cB = f.cosB[y];
    const bayerRow = (y & 3) << 2;
    for (let x = 0; x < w; x++) {
      // sin(u*7 - t + v*5) split into column and row parts: the warp that makes the band ripple as it flows
      const d = wave + 0.04 * (f.sinA[x] * cB + f.cosA[x] * sB) - f.center[x];
      const ribbon = 0.55 / (1 + d * d * f.invWidth2[x]);
      const dl = d - f.lineShift[x];
      const line = 1 / (1 + dl * dl * LINE_INV2);
      const level = Math.min(4, Math.floor((ribbon + line) * 4 + BAYER[bayerRow | (x & 3)]));
      pixels[row + x] = PACKED[level];
    }
  }
}

export default function PixelFlowBackground() {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    const start = performance.now();
    let field = makeField(ctx, canvas);
    let frame = 0;
    let last = -Infinity;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const draw = (t: number) => {
      const t0 = performance.now();
      paint(field, t);
      ctx.putImageData(field.image, 0, 0);
      canvas.dataset.frameMs = (performance.now() - t0).toFixed(2);
    };
    const now = () => (reduce ? STILL_T : STILL_T + (performance.now() - start) * SPEED);
    const tick = (time: number) => {
      frame = requestAnimationFrame(tick);
      if (time - last < FRAME_MS) return; // 24 fps cap
      last = time;
      draw(STILL_T + (time - start) * SPEED);
    };
    const play = () => {
      if (!reduce && !document.hidden && !frame) frame = requestAnimationFrame(tick);
    };
    const pause = () => {
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
    };
    const onVisibility = () => (document.hidden ? pause() : play());
    const onResize = () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        field = makeField(ctx, canvas);
        draw(now());
      }, RESIZE_DEBOUNCE_MS);
    };

    draw(STILL_T);
    play();
    window.addEventListener("resize", onResize);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      pause();
      clearTimeout(timer);
      window.removeEventListener("resize", onResize);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  return (
    <canvas
      ref={ref}
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 -z-10 h-full w-full [image-rendering:pixelated]"
    />
  );
}
