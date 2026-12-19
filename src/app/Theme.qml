import QtQuick

// One place for the station's look. Every screen creates its own `Theme { id: theme }` so it also
// works when a panel is loaded alone (tests, separate windows). Dark is the default; light is for
// bright sun and is chosen in Settings → Appearance (saved by uiPreferences).
//
// State vocabulary is fixed: ready / busy / attention / problem / unknown («busy»: a normal process that ends by itself,
// e.g. the dish's update or the camera's reboot by the station: blue ⟳, never red, audit 2026-12-19). A state is always shown as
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
 readonly property color busy: accent
 readonly property color busyTint: dark ? "#13273d" : "#e1eefb"

 // Over live video the look never changes: the picture behind decides the contrast.
 readonly property color overlay: "#d90a0f15"
 readonly property color overlayText: "#f4f7fb"
 readonly property color overlayDim: "#c2cfdd"
 readonly property color overlayOk: "#34d17f"
 readonly property color overlayWarn: "#f2c037"
 readonly property color overlayBad: "#ff5d5d"

 // The approved window design (owner 2026-12-15, docs/design/windows-concept/_theme.css): every side window and
 // settings window is built from the shared pieces (WindowHeader, VerdictCard, MetricTiles, UnifiedChart, ListRow,
 // KeyValueGrid, EventsList, FoldSection, ChipSwitcher) in these colours; sizes are the mockup's CSS pixels.
 readonly property color winBg: dark ? "#1b2027" : "#ffffff"           // --surface-2: the window
 readonly property color winTile: dark ? "#252b34" : "#eef1f5"         // --bg-neutral: tiles, unfolded details
 readonly property color winText: dark ? "#e8ecf1" : "#111a24"         // --text-primary
 readonly property color winText2: dark ? "#b3bdca" : "#3e4b5a"        // --text-secondary
 readonly property color winMuted: dark ? "#88919f" : "#687482"        // --text-muted
 readonly property color winBorder: dark ? Qt.rgba(1, 1, 1, 0.08) : Qt.rgba(0, 0, 0, 0.10)
 readonly property color winBorderStrong: dark ? Qt.rgba(1, 1, 1, 0.18) : Qt.rgba(0, 0, 0, 0.22)
 readonly property color winOkBg: dark ? Qt.rgba(46 / 255, 180 / 255, 110 / 255, 0.16) : "#e3f4ea"
 readonly property color winOkText: dark ? "#5fd39a" : "#137a43"
 readonly property color winOkFill: "#2eb46e"
 readonly property color winWarnBg: dark ? Qt.rgba(240 / 255, 180 / 255, 40 / 255, 0.18) : "#fbf0d4"
 readonly property color winWarnText: dark ? "#f2c14e" : "#8a5a00"
 readonly property color winWarnFill: "#f0b428"
 readonly property color winBadBg: dark ? Qt.rgba(230 / 255, 70 / 255, 70 / 255, 0.18) : "#fbe2e2"
 readonly property color winBadText: dark ? "#ff7a7a" : "#c22727"
 readonly property color winBadFill: "#e64646"
 readonly property color winAccentBg: dark ? Qt.rgba(60 / 255, 140 / 255, 240 / 255, 0.18) : "#e1edfc"
 readonly property color winAccentText: dark ? "#7db4ff" : "#0b63c9"
 readonly property color winAccentBorder: Qt.rgba(60 / 255, 140 / 255, 240 / 255, 0.5)
 readonly property color winAccentFill: "#3c8cf0"
 // The cameras' own colours (owner 2026-12-16): camera 1 keeps its green, camera 2 (the USB camera's own stream) is
 // BLUE — its badge, its preset row and its lines on every chart.
 readonly property color cam1Line: winOkFill
 readonly property color cam1Tint: okTint
 readonly property color cam2Line: winAccentFill
 readonly property color cam2Tint: dark ? Qt.rgba(60 / 255, 140 / 255, 240 / 255, 0.30) : "#d6e6fb"
 readonly property color cam2Text: winAccentText
 function camLine(number) { return number === 2 ? cam2Line : cam1Line }
 // ok / warn / bad / off (also ready / attention / problem / unknown) → the design's colours.
 function winLevel(level) {
  if (level === "ok" || level === "ready" || level === "good") return "ok"
  if (level === "warn" || level === "attention" || level === "warning" || level === "caution") return "warn"
  if (level === "bad" || level === "problem" || level === "error" || level === "danger") return "bad"
  if (level === "busy") return "busy"  // a process that ends by itself: the window's blue
  return "off"
 }
 function winFill(level) { var l = winLevel(level); return l === "busy" ? winAccentFill : l === "ok" ? winOkFill : (l === "warn" ? winWarnFill : (l === "bad" ? winBadFill : winMuted)) }
 function winTextOf(level) { var l = winLevel(level); return l === "busy" ? winAccentText : l === "ok" ? winOkText : (l === "warn" ? winWarnText : (l === "bad" ? winBadText : winText2)) }
 function winBgOf(level) { var l = winLevel(level); return l === "busy" ? winAccentBg : l === "ok" ? winOkBg : (l === "warn" ? winWarnBg : (l === "bad" ? winBadBg : winTile)) }
 // Numbers in the windows: «4,3», never «4.3» (the mockup).
 function winNum(value, digits) {
  if (value === null || value === undefined || value === "" || isNaN(Number(value))) return "—"
  return Number(value).toFixed(digits || 0).replace(".", ",")
 }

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
  if (state === "busy" || state === "updating" || state === "rebooting" || state === "working") return "busy"
  if (state === "attention" || state === "warn" || state === "warning" || state === "degraded" || state === "stale" || state === "checking" || state === "reconnecting" || state === "stalled") return "attention"
  return "unknown"
 }
 function stateColor(state) {
  var s = normalize(state)
  return s === "ready" ? ok : (s === "problem" ? bad : (s === "attention" ? warn : (s === "busy" ? busy : unknown)))
 }
 function stateTint(state) {
  var s = normalize(state)
  return s === "ready" ? okTint : (s === "problem" ? badTint : (s === "attention" ? warnTint : (s === "busy" ? busyTint : unknownTint)))
 }
 function stateIcon(state) {
  var s = normalize(state)
  return s === "ready" ? "✓" : (s === "problem" ? "✕" : (s === "attention" ? "!" : (s === "busy" ? "⟳" : "?")))
 }
 // ONE order of severity for every bar and panel (instead of a copy in each): nothing known yet (""), ready and a
 // process in progress count as nothing wrong; unknown, then attention, then problem. «worse» keeps the worse of two.
 function rank(state) {
  if (state === undefined || state === null || state === "") return 0
  var s = normalize(state)
  return s === "problem" ? 4 : (s === "attention" ? 3 : (s === "unknown" ? 2 : (s === "busy" ? 1 : 0)))
 }
 function worse(a, b) { return rank(b) > rank(a) ? b : a }
}
