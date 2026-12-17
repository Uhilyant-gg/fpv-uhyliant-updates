#version 440
// The video on this PC's graphics card: «Антитуман» (the stream's ⚙), «Чіткість відео» (Catmull-Rom enlarging +
// contrast-adaptive sharpening) and the mouse-wheel zoom. The pilot's own brightness/contrast/saturation/shadows/
// sharpness are gone (owner, 2026-12-10): set on the camera instead.
// Rebuild after a change: pyside6-qsb --glsl "100es,120,150" --hlsl 50 --msl 12 -o picture.frag.qsb picture.frag
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 texel;       // one pixel of the source
    float antifog;    // 0 or 1
    float cas;        // 0 = off; above 0 «Чіткість відео»: Catmull-Rom enlarging + contrast-adaptive sharpening (as AMD's
                      // CAS) of this strength (≤1: weaker when the camera amplifies a dark picture, camera_gain.py)
    vec2 srcTexel;    // one pixel of the layer: the stream's own pixel while the shader enlarges the video
    vec4 zoom;        // the part of the picture shown: x, y, width, height (0,0,1,1 = all; the mouse wheel)
    float pcBrightness; // camera 2 only, when its USB device cannot (owner 2026-12-17): −1…1, 0 = as sent
    float pcContrast;   // −1…1
    float pcSaturation; // −1…1 (−1 = grey)
    vec2 spin;          // the part shown turned by this (cos, sin) about its middle: the held-still zoom window's
                        // counter-roll (TargetZoom, owner 2026-12-17); (1, 0) = not turned
};
layout(binding = 1) uniform sampler2D source;

vec3 blurAt(vec2 uv, vec2 d) {
    return (texture(source, uv + vec2(d.x, 0.0)).rgb + texture(source, uv - vec2(d.x, 0.0)).rgb
          + texture(source, uv + vec2(0.0, d.y)).rgb + texture(source, uv - vec2(0.0, d.y)).rgb) * 0.25;
}

// Catmull-Rom (bicubic) enlarging in 9 bilinear reads (the layer is sampled with linear filtering): sharper
// than the video output's bilinear stretch, exact at the stream's own pixels.
vec3 catmullRom(vec2 uv) {
    vec2 size = 1.0 / srcTexel;
    vec2 pos = uv * size;
    vec2 p1 = floor(pos - 0.5) + 0.5;
    vec2 f = pos - p1;
    vec2 w0 = f * (-0.5 + f * (1.0 - 0.5 * f));
    vec2 w1 = 1.0 + f * f * (-2.5 + 1.5 * f);
    vec2 w2 = f * (0.5 + f * (2.0 - 1.5 * f));
    vec2 w3 = f * f * (-0.5 + 0.5 * f);
    vec2 w12 = w1 + w2;
    vec2 t0 = (p1 - 1.0) * srcTexel;
    vec2 t3 = (p1 + 2.0) * srcTexel;
    vec2 t12 = (p1 + w2 / w12) * srcTexel;
    vec3 r = texture(source, vec2(t0.x, t0.y)).rgb * w0.x * w0.y
           + texture(source, vec2(t12.x, t0.y)).rgb * w12.x * w0.y
           + texture(source, vec2(t3.x, t0.y)).rgb * w3.x * w0.y
           + texture(source, vec2(t0.x, t12.y)).rgb * w0.x * w12.y
           + texture(source, vec2(t12.x, t12.y)).rgb * w12.x * w12.y
           + texture(source, vec2(t3.x, t12.y)).rgb * w3.x * w12.y
           + texture(source, vec2(t0.x, t3.y)).rgb * w0.x * w3.y
           + texture(source, vec2(t12.x, t3.y)).rgb * w12.x * w3.y
           + texture(source, vec2(t3.x, t3.y)).rgb * w3.x * w3.y;
    return clamp(r, 0.0, 1.0);
}

void main() {
    // the part shown (zoom), turned about its middle in the layer's own (square) pixels
    vec2 d = (qt_TexCoord0 - 0.5) * zoom.zw / srcTexel;
    vec2 uv = zoom.xy + 0.5 * zoom.zw + vec2(spin.x * d.x - spin.y * d.y, spin.y * d.x + spin.x * d.y) * srcTexel;
    vec2 tx = texel * zoom.zw;  // one pixel of the zoomed picture
    vec4 px = texture(source, uv);
    vec3 c = cas > 0.0 ? catmullRom(uv) : px.rgb;
    if (cas > 0.0) {
        // Contrast-adaptive sharpening: the weaker the local contrast, the more it sharpens; strong edges
        // and the darkest/brightest spots are left almost alone (no halos, no clipping).
        // The neighbours one stream pixel away: sharpening at the stream's own detail, not the screen's.
        vec3 n = texture(source, uv - vec2(0.0, srcTexel.y)).rgb;
        vec3 w = texture(source, uv - vec2(srcTexel.x, 0.0)).rgb;
        vec3 e = texture(source, uv + vec2(srcTexel.x, 0.0)).rgb;
        vec3 s = texture(source, uv + vec2(0.0, srcTexel.y)).rgb;
        vec3 mn = min(c, min(min(n, w), min(e, s)));
        vec3 mx = max(c, max(max(n, w), max(e, s)));
        vec3 amp = sqrt(clamp(min(mn, 1.0 - mx) / max(mx, vec3(1e-4)), 0.0, 1.0));
        vec3 k = amp * (-1.0 / mix(8.0, 5.0, 0.6)) * min(cas, 1.0);
        c = clamp((c + (n + w + e + s) * k) / (1.0 + 4.0 * k), 0.0, 1.0);
    }
    if (pcBrightness != 0.0 || pcContrast != 0.0 || pcSaturation != 0.0) {
        // Camera 2's own picture on this PC (its device has no such settings): not in the camera's recording.
        c += pcBrightness * 0.4;
        c = (c - 0.5) * (pcContrast >= 0.0 ? 1.0 + pcContrast * 1.5 : 1.0 + pcContrast * 0.9) + 0.5;
        float g = dot(c, vec3(0.299, 0.587, 0.114));
        c = mix(vec3(g), c, 1.0 + pcSaturation);
        c = clamp(c, 0.0, 1.0);
    }
    if (antifog > 0.0) {
        // Fog is a pale veil: lift it off (black and white points), bring back local contrast and colour.
        c = (c - 0.10) / 0.82;
        c += (c - (blurAt(uv, tx * 7.0) - 0.10) / 0.82) * 0.55;
        float l = dot(c, vec3(0.299, 0.587, 0.114));
        c = mix(vec3(l), c, 1.25);
    }
    fragColor = vec4(clamp(c, 0.0, 1.0) * px.a, px.a) * qt_Opacity;
}
