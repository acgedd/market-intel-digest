/**
 * Shaders of the login page background (FlowBackground.tsx). Plain strings in their own module, so the e2e test can
 * compile the real source in a browser without loading React.
 */

export const VERTEX_SHADER_SOURCE = "attribute vec2 a; void main(){ gl_Position = vec4(a, 0.0, 1.0); }";

// The approved sample's shader, drawn on one full-screen quad (so uRes is the whole canvas and there is no tile origin).
export const FRAGMENT_SHADER_SOURCE = `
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
  float light = 1.0 - smoothstep(0.0, 1.0, length((n - vec2(0.6, 0.42)) * vec2(0.9, 1.3)));
  vec3 col = mix(uBase, uMid, v * (0.25 + 0.85 * light) * (0.55 + 0.6 * fold));
  col += uHi * (streak * 0.22 + pow(v * fold, 2.5) * 0.22) * light;
  col *= mix(0.72, 1.0, 1.0 - smoothstep(0.25, 1.15, length(n - 0.5)));
  float g = fract(sin(dot(frag + uSeed, vec2(12.9898, 78.233))) * 43758.5453);
  col += (g - 0.5) * 0.03;
  gl_FragColor = vec4(col, 1.0);
}`;
