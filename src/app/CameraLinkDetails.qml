import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// One network of the camera ⚙ «Мережі камери», unfolded (owner 2026-12-16): its path, its state, why it does not work,
// «Дозволено» and only the one action it has. The station checks every way by itself; nothing here is typed.
// kind: local | starlink (IPv6) | static («Адреса станції») | cloud (WireGuard); link: connectionsRuntime.linksFor()[kind].
Rectangle {
 id: box
 property string deviceId: ""
 property string kind: ""
 property var link: ({})
 property bool allowed: true
 Theme { id: theme }
 objectName: "cameraLinkDetails-" + kind
 Layout.fillWidth: true
 implicitHeight: col.implicitHeight + 18
 radius: 10
 color: theme.winTile

 readonly property bool rtKnown: typeof connectionsRuntime !== "undefined" && connectionsRuntime !== null
 readonly property bool hubKnown: typeof wireguardHub !== "undefined" && wireguardHub !== null
 readonly property bool reachKnown: typeof stationReach !== "undefined" && stationReach !== null
 // IPv6: the direct-path check (ipv6_check: the router / Starlink firewall lets the camera's packets through).
 readonly property var v6: kind === "starlink" && rtKnown && connectionsRuntime.ipv6 ? (connectionsRuntime.ipv6[deviceId] || ({})) : ({})
 // WireGuard: through the Cloudflare relay (both ends behind CGNAT) or straight.
 readonly property var relay: kind === "cloud" && hubKnown && wireguardHub.state === "ready" ? (wireguardHub.reach, wireguardHub.relayFor(deviceId)) : ({})
 readonly property bool turnMissing: kind === "cloud" && hubKnown && wireguardHub.turnKey === "missing"
 readonly property bool outsideChecking: kind === "static" && reachKnown ? (stationReach.revision, stationReach.outsideChecking(deviceId)) : false
 // A clock for «N с тому»: ticks only while this row is open.
 property real now: Date.now() / 1000
 Timer { running: box.visible && box.kind === "cloud"; interval: 1000; repeat: true; onTriggered: box.now = Date.now() / 1000 }

 function ms(v) { return v === null || v === undefined ? "" : v + " мс" }
 function ago(at) {
  if (at === null || at === undefined) return ""
  if (at < 0) return "ще не було"
  var s = Math.max(0, Math.round(now - at))
  if (s < 90) return s + " с тому"
  if (s < 5400) return Math.round(s / 60) + " хв тому"
  return Math.round(s / 3600) + " год тому"
 }
 readonly property var rows: {
  var l = link || {}
  if (kind === "local") return [
   {k: "Камера", v: l.address || ""},
   {k: "ПК у цій мережі", v: l.pcAddress || ""},
   {k: "Затримка", v: l.ok ? ms(l.latencyMs) : ""},
   {k: "Одна підмережа", obj: "cameraLocalSubnet", v: l.sameSubnet === true ? "так" : (l.sameSubnet === false ? "ні — камера в іншій мережі" : ""), level: l.sameSubnet === false ? "warn" : ""}]
  if (kind === "starlink") return [
   {k: "IPv6 камери", v: l.address || "немає"},
   {k: "IPv6 ПК", v: l.pcAddress || "немає"},
   {k: "Затримка", v: l.ok ? ms(l.latencyMs) : ""},
   {k: "Фаєрвол роутера / Starlink", obj: "cameraIpv6Firewall", v: v6.direct === true ? "пропускає" : (v6.direct === false && v6.pc && v6.camera ? "не пропускає" : ""), level: v6.direct === false && v6.pc && v6.camera ? "warn" : ""}]
  if (kind === "static") {
   var addr = String(l.address || "")
   var cut = addr.lastIndexOf(":")
   return [
    {k: "Біла адреса ПК", v: cut > 0 ? addr.slice(0, cut) : addr},
    {k: "Порт", v: cut > 0 ? addr.slice(cut + 1) : ""},
    {k: "Роутер", obj: "cameraStaticRouterState", v: l.short || "", level: l.blocked ? "bad" : (l.level === "warn" ? "warn" : "")},
    {k: "Порт відкрито", v: l.detail || ""},
    {k: "Перевірка ззовні", obj: "cameraStaticOutside", v: outsideChecking ? "перевіряю…" : (l.outside === "ok" ? "доходить ✓" : (l.outside === "lost" ? "не доходить" : "ще не перевірено")), level: l.outside === "lost" ? "warn" : ""}]
  }
  return [
   {k: "Адреса в тунелі", v: l.address || ""},
   {k: "Рукостискання", obj: "cameraWgHandshake", v: ago(l.handshakeAt)},
   {k: "Шлях", obj: "cameraWgPath", v: relay.on ? "через ретранслятор" + (relay.ms >= 0 ? " · " + relay.ms + " мс" : "") : (l.ok ? "напряму" : "")}]
 }
 // Why it does not work now, said for whose side it is.
 readonly property string why: {
  var l = link || {}
  if (l.ok || l.state === "checking") return ""
  if (kind === "starlink") {
   if (!l.pcAddress) return "У провайдера ПК немає IPv6: цим шляхом відео не піде."
   if (!l.address) return "У мережі дрона немає IPv6 (камера не отримала адресу)."
   if (v6.direct === false) return "Обидві сторони мають IPv6, але роутер або Starlink не пропускає пакети до камери."
  }
  if (kind === "local" && l.sameSubnet === false) return "Камера в іншій підмережі, ніж цей ПК."
  return String(l.reason || l.text || "")
 }

 ColumnLayout {
  id: col
  anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
  anchors.margins: 10
  spacing: 7
  KeyValueGrid { rows: box.rows }
  PlainText {
   objectName: "cameraLinkWhy-" + box.kind
   visible: text !== ""
   text: box.why
   color: theme.winWarnText
   font.family: theme.font; font.pixelSize: 13
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }
  // Relay off until the owner adds the Cloudflare TURN key (tools/meet_worker/README_UA.md).
  PlainText {
   objectName: "cameraWgRelayOff"
   visible: box.turnMissing
   text: "Ретранслятор вимкнено: немає ключа Cloudflare TURN. Без нього WireGuard працює лише напряму."
   color: theme.winText2
   font.family: theme.font; font.pixelSize: 13
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }
  // «Адреса станції»: only when the router refuses to open the port by itself — the same help as the group's port.
  ColumnLayout {
   objectName: "cameraStaticRouterHelp"
   visible: box.kind === "static" && (box.link.steps || []).length > 0
   Layout.fillWidth: true
   spacing: 3
   Repeater {
    model: box.kind === "static" ? (box.link.steps || []) : []
    PlainText {
     required property var modelData
     required property int index
     text: (index + 1) + ". " + modelData
     color: theme.winText2
     font.family: theme.font; font.pixelSize: 13
     wrapMode: Text.WordWrap
     Layout.fillWidth: true
    }
   }
  }
  RowLayout {
   Layout.fillWidth: true
   spacing: 6
   Switch {
    id: allowedSwitch
    objectName: "cameraLinkAllowed-" + box.kind
    checked: box.allowed
    implicitHeight: 26
    text: "Дозволено"
    font.family: theme.font; font.pixelSize: 13
    onToggled: if (box.rtKnown) connectionsRuntime.setAllowed(box.deviceId, box.kind, checked)
    indicator: Rectangle {
     x: allowedSwitch.leftPadding; y: (allowedSwitch.height - height) / 2
     implicitWidth: 34; implicitHeight: 18; radius: 9
     color: allowedSwitch.checked ? theme.winAccentFill : theme.winBg
     border.color: allowedSwitch.checked ? theme.winAccentFill : theme.winBorderStrong
     Rectangle { x: allowedSwitch.checked ? parent.width - width - 2 : 2; y: 2; width: 14; height: 14; radius: 7; color: "#ffffff" }
    }
    contentItem: PlainText { leftPadding: allowedSwitch.indicator.width + 7; text: allowedSwitch.text; font: allowedSwitch.font; color: theme.winText; verticalAlignment: Text.AlignVCenter }
    HoverHint { text: allowedSwitch.checked ? "Вимкніть, щоб «Авто» ніколи не вибирало цей шлях для цієї камери." : "«Авто» не вибирає цей шлях для цієї камери." }
   }
   Item { Layout.fillWidth: true }
  }
  // The row's one action (two on «Адреса станції» when the router refuses): they wrap in a narrow window.
  Flow {
   Layout.fillWidth: true
   spacing: 6
   visible: box.kind !== "local"
   WindowButton {
    objectName: "cameraIpv6Check"
    visible: box.kind === "starlink"
    text: "Перевірити шлях"
    hint: "Станція ще раз перевірить IPv6 на ПК і на камері та чи пропускає роутер пакети."
    onClicked: connectionsRuntime.recheckKind(box.deviceId, "starlink")
   }
   WindowButton {
    objectName: "cameraStaticOutsideCheck"
    visible: box.kind === "static" && box.reachKnown
    enabled: !box.outsideChecking
    text: box.outsideChecking ? "Перевіряю…" : "Перевірити порт ззовні"
    hint: "Пакет з інтернету на білу адресу і порт цього ПК: чи доходить він сюди."
    onClicked: stationReach.checkOutside(box.deviceId)
   }
   WindowButton {
    objectName: "cameraStaticRouter"
    visible: box.kind === "static" && (box.link.steps || []).length > 0 && !!box.link.gateway
    text: "Відкрити налаштування роутера"
    onClicked: Qt.openUrlExternally("http://" + box.link.gateway + "/")
   }
   WindowButton {
    objectName: "cameraWgReconnect"
    visible: box.kind === "cloud" && box.hubKnown && wireguardHub.state === "ready"
    text: "Перепідключити тунель"
    hint: "Станція заново шукає камеру в тунелі й перевіряє порт. Відео, що йде, не обривається."
    onClicked: { wireguardHub.reconnect(); connectionsRuntime.recheckKind(box.deviceId, "cloud") }
   }
  }
 }
}
