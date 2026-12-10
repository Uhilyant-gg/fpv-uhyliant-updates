#version 440
// The pilot's picture settings of one stream, applied on the graphics card (no delay):
// sharpness, anti-fog, brightness, contrast, saturation, shadows (gamma). In «Симуляція польотних
// показників» also how a bad link looks: blocks (lost packets) and grain (a weak signal).
// Rebuild after a change: pyside6-qsb --glsl "100es,120,150" --hlsl 50 --msl 12 -o picture.frag.qsb picture.frag
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 texel;       // one pixel of the source
    float brightness; // -0.25 .. 0.25
    float contrast;   // 0.4 .. 1.6
    float saturation; // 0 .. 2
    float gamma;      // 0.5 .. 2 (above 1: lighter shadows)
    float sharpness;  // 0 .. 1
    float antifog;    // 0 or 1
    float time;       // seconds (the simulated link)
    float blocks;     // 0..1: lost packets break bands into smeared squares
    float grain;      // 0..1: a weak signal adds grain, rolling and torn lines ("noise" is reserved)
    float aspect;     // width / height
    float soft;       // 0..1: a weak preset in the simulation, a softer picture
    float cas;        // 0 = off; above 0 «Чіткість відео»: Catmull-Rom enlarging + contrast-adaptive sharpening (as AMD's
                      // CAS) of this strength (≤1: weaker when the camera amplifies a dark picture, camera_gain.py)
    vec2 srcTexel;    // one pixel of the layer: the stream's own pixel while the shader enlarges the video
    vec4 zoom;        // the part of the picture shown: x, y, width, height (0,0,1,1 = all; the mouse wheel)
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

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }

void main() {
    vec2 uv = zoom.xy + qt_TexCoord0 * zoom.zw;
    vec2 tx = texel * zoom.zw;  // one pixel of the zoomed picture
    vec4 px = texture(source, uv);
    vec3 c = cas > 0.0 ? catmullRom(uv) : px.rgb;
    if (blocks > 0.0) {
        float tick = floor(time * 7.0);
        vec2 grid = vec2(27.0 * aspect, 27.0);
        vec2 cell = floor(uv * grid);
        float band = floor(uv.y * 9.0);
        if (hash(vec2(band, tick)) < 0.28 * blocks) {
            vec2 smear = vec2(hash(vec2(band, tick + 3.0)) * 0.06 - 0.03, 0.0);
            vec3 b = texture(source, (cell + 0.5) / grid + smear).rgb;
            b = mix(b, b * vec3(0.7, 1.15, 0.8), step(0.7, hash(cell + tick)));
            c = mix(c, b, 0.9);
        }
    }
    if (soft > 0.0)
        c = mix(c, (blurAt(uv, tx * 1.5) + blurAt(uv, tx * 3.0)) * 0.5, soft);
    if (grain > 0.0) {
        float g = hash(uv * vec2(911.0, 577.0) + time) - 0.5;
        float roll = smoothstep(0.0, 0.02, abs(fract(uv.y - time * 0.35) - 0.5) - 0.47);
        c += grain * (g * 0.35 + 0.06 * sin(uv.y * 540.0 + time * 40.0));
        c = mix(c, c * 0.55 + 0.25, grain * (1.0 - roll) * 0.6);
        float tear = step(0.985, hash(vec2(floor(uv.y * 60.0), floor(time * 12.0))));
        c = mix(c, texture(source, uv + vec2(0.04 * grain, 0.0)).rgb, tear);
    }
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
    if (sharpness > 0.0)
        c += (c - blurAt(uv, tx)) * sharpness * 1.8;
    if (antifog > 0.0) {
        // Fog is a pale veil: lift it off (black and white points), bring back local contrast and colour.
        c = (c - 0.10) / 0.82;
        c += (c - (blurAt(uv, tx * 7.0) - 0.10) / 0.82) * 0.55;
        float l = dot(c, vec3(0.299, 0.587, 0.114));
        c = mix(vec3(l), c, 1.25);
    }
    c += brightness;
    c = (c - 0.5) * contrast + 0.5;
    float luma = dot(c, vec3(0.299, 0.587, 0.114));
    c = mix(vec3(luma), c, saturation);
    c = pow(clamp(c, 0.0, 1.0), vec3(1.0 / gamma));
    fragColor = vec4(c * px.a, px.a) * qt_Opacity;
}
