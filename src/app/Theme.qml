import QtQuick

// One place for the station's look. Every screen creates its own `Theme { id: theme }` so it also
// works when a panel is loaded alone (tests, separate windows). Dark is the default; light is for
// bright sun and is chosen in Settings → Appearance (saved by uiPreferences).
//
// State vocabulary is fixed: ready / attention / problem / unknown. A state is always shown as
// colour + icon + word, never colour alone.
QtObject {
 id: theme
 readonly property bool dark: typeof uiPreferences === "undefined" || uiPreferences === null || uiPreferences.theme !== "light"

 // Surfaces
 readonly property color bg: dark ? "#0b1016" : "#eef1f5"
 readonly property color surface: dark ? "#121a23" : "#ffffff"
 readonly property color surface2: dark ? "#19232e" : "#f4f6f9"
 readonly property color hover: dark ? "#223040" : "#e6ebf1"
 readonly property color pressed: dark ? "#2a3a4d" : "#d8e0e9"
 readonly property color line: dark ? "#273443" : "#d3dae2"
 readonly property color lineStrong: dark ? "#3a4b5e" : "#a9b5c2"
 // Windows and menus over the video: half see-through, the flight stays visible (owner, 2026-12-02).
 readonly property color glass: Qt.rgba(surface.r, surface.g, surface.b, 0.72)
 // Denser, for a window with a lot to read over the video (the presets window).
 readonly property color glassDense: Qt.rgba(surface.r, surface.g, surface.b, 0.95)
 readonly property color scrim: dark ? "#99000000" : "#66000000"

 // Text
 readonly property color text: dark ? "#eef2f6" : "#111a24"
 readonly property color textDim: dark ? "#a3b2c2" : "#4b5a6a"
 readonly property color textFaint: dark ? "#6f8092" : "#7a8796"

 // The one primary action per screen.
 readonly property color accent: dark ? "#4aa3ff" : "#0b63c9"
 readonly property color accentHover: dark ? "#6fb6ff" : "#0a56ad"
 readonly property color onAccent: dark ? "#03111f" : "#ffffff"

 // States
 readonly property color ok: dark ? "#34d17f" : "#137a43"
 readonly property color warn: dark ? "#f2c037" : "#8a5a00"
 readonly property color bad: dark ? "#ff5d5d" : "#c22727"
 // The orange ⚠ of a choice that is not available here (a preset this camera cannot take).
 readonly property color caution: dark ? "#ff9a1f" : "#b85c00"
 readonly property color unknown: dark ? "#8a97a6" : "#66727f"
 readonly property color okTint: dark ? "#14321f" : "#e3f4ea"
 readonly property color warnTint: dark ? "#3a2f0c" : "#fbf0d4"
 readonly property color badTint: dark ? "#3d1517" : "#fbe2e2"
 readonly property color unknownTint: dark ? "#1e2731" : "#edf0f3"

 // Over live video the look never changes: the picture behind decides the contrast.
 readonly property color overlay: "#d90a0f15"
 readonly property color overlayText: "#f4f7fb"
 readonly property color overlayDim: "#c2cfdd"
 readonly property color overlayOk: "#34d17f"
 readonly property color overlayWarn: "#f2c037"
 readonly property color overlayBad: "#ff5d5d"

 // Type
 readonly property string font: "Segoe UI"
 readonly property string mono: "Consolas"
 readonly property int small: 12
 readonly property int body: 15
 readonly property int title: 22
 readonly property int display: 30

 // Geometry
 readonly property int radius: 10
 readonly property int target: 44        // smallest click/touch target (gloves)
 readonly property int sideSheet: 640    // one width for the side windows over the flight video (owner, 2026-12-02)
 readonly property int scrollGutter: 14  // room kept on the right for a vertical scroll bar (10 px) so it covers nothing
 readonly property int bigTarget: 56     // the primary action

 // ready / attention / problem / unknown, plus the older internal states mapped onto them.
 function normalize(state) {
  if (state === "ready" || state === "ok" || state === "playing" || state === "connected" || state === "available" || state === "verified") return "ready"
  if (state === "problem" || state === "error" || state === "bad" || state === "disconnected" || state === "lost") return "problem"
  if (state === "attention" || state === "warning" || state === "degraded" || state === "stale" || state === "checking" || state === "reconnecting" || state === "stalled") return "attention"
  return "unknown"
 }
 function stateColor(state) {
  var s = normalize(state)
  return s === "ready" ? ok : (s === "problem" ? bad : (s === "attention" ? warn : unknown))
 }
 function stateTint(state) {
  var s = normalize(state)
  return s === "ready" ? okTint : (s === "problem" ? badTint : (s === "attention" ? warnTint : unknownTint))
 }
 function stateIcon(state) {
  var s = normalize(state)
  return s === "ready" ? "✓" : (s === "problem" ? "✕" : (s === "attention" ? "!" : "?"))
 }
 function stateWord(state) {
  var s = normalize(state)
  return s === "ready" ? "Готово" : (s === "problem" ? "Проблема" : (s === "attention" ? "Увага" : "Невідомо"))
 }
}
