#version 440
// The pilot's picture settings of one stream, applied on the graphics card (no delay):
// sharpness, anti-fog, brightness, contrast, saturation, shadows (gamma).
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
};
layout(binding = 1) uniform sampler2D source;

vec3 blurAt(vec2 uv, vec2 d) {
    return (texture(source, uv + vec2(d.x, 0.0)).rgb + texture(source, uv - vec2(d.x, 0.0)).rgb
          + texture(source, uv + vec2(0.0, d.y)).rgb + texture(source, uv - vec2(0.0, d.y)).rgb) * 0.25;
}

void main() {
    vec4 px = texture(source, qt_TexCoord0);
    vec3 c = px.rgb;
    if (sharpness > 0.0)
        c += (c - blurAt(qt_TexCoord0, texel)) * sharpness * 1.8;
    if (antifog > 0.0) {
        // Fog is a pale veil: lift it off (black and white points), bring back local contrast and colour.
        c = (c - 0.10) / 0.82;
        c += (c - (blurAt(qt_TexCoord0, texel * 7.0) - 0.10) / 0.82) * 0.55;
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
