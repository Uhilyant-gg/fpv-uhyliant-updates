import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Settings of one camera from the home screen: name, addresses for every
// connection type, firmware and moving to the archive.
Popup {
 Theme { id: theme }
 id: root
 objectName: "cameraSettingsDialog"
 signal openFirmware(string deviceId)
 property string deviceId: ""
 property var camera: ({})
 property string error: ""
 readonly property bool bindForThis: connectionsRuntime.bindStatus.deviceId === deviceId
 readonly property bool binding: bindForThis && connectionsRuntime.bindStatus.busy === true
 Connections {
  target: connectionsRuntime
  function onChanged() {
   if (root.bindForThis && !root.binding && root.opened) {
    var address = connectionsRuntime.addressFor(root.deviceId, "static")
    if (address !== "") staticField.text = address
   }
  }
 }
 property color fg: theme.text
 property color sub: theme.textDim
 property color red: theme.bad
 modal: true
 padding: 20
 width: Math.min(520, parent ? parent.width - 40 : 520)
 anchors.centerIn: parent
 background: Rectangle { color: theme.glass; border.color: theme.accent; radius: 12 }

 function show(device, focusKind) {
  deviceId = device.id
  camera = device
  nameField.text = device.name
  hostField.text = device.host
  staticField.text = connectionsRuntime.addressFor(device.id, "static")
  starlinkField.text = connectionsRuntime.addressFor(device.id, "starlink")
  ztNetworkField.text = connectionsRuntime.zerotierNetworkFor(device.id)
  ztNodeField.text = connectionsRuntime.zerotierNodeFor(device.id)
  error = ""
  open()
  if (focusKind === "cloud") ztNetworkField.forceActiveFocus()
  else if (focusKind === "starlink") starlinkField.forceActiveFocus()
  else if (focusKind === "static") staticField.forceActiveFocus()
  else nameField.forceActiveFocus()
 }

 function saveAddress(kind, text) {
  var value = text.trim()
  if (value === "") { connectionsRuntime.clearAddress(deviceId, kind); return true }
  if (value === connectionsRuntime.addressFor(deviceId, kind)) return true
  return connectionsRuntime.setAddress(deviceId, kind, value)
 }

 function save() {
  if (nameField.text.trim() !== camera.name || hostField.text.trim() !== camera.host) {
   if (!devicesModel.updateDevice(deviceId, nameField.text, hostField.text, camera.port || 80, camera.notes || "")) {
    error = "Не вдалося зберегти назву чи локальну адресу. Перевірте адресу камери."
    return
   }
  }
  if (!saveAddress("static", staticField.text)) { error = "Статична адреса має неправильний формат."; return }
  if (!saveAddress("starlink", starlinkField.text)) { error = "Адреса Starlink має бути IPv6-адресою, наприклад 2001:db8::10."; return }
  if ((ztNetworkField.text.trim() !== connectionsRuntime.zerotierNetworkFor(deviceId) || ztNodeField.text.trim() !== connectionsRuntime.zerotierNodeFor(deviceId))
    && !connectionsRuntime.setZeroTier(deviceId, ztNetworkField.text, ztNodeField.text)) {
   error = "ZeroTier: ID мережі — 16 символів (0–9, a–f), ID вузла камери — 10 символів."
   return
  }
  close()
 }

 contentItem: ColumnLayout {
  spacing: 8

  RowLayout {
   Layout.fillWidth: true
   Text { text: "Налаштування камери"; color: root.fg; font.pixelSize: 18; font.bold: true; Layout.fillWidth: true }
   Button { text: "✕"; flat: true; onClicked: root.close() }
  }

  readonly property var facts: connectionsRuntime.cameraFacts[root.deviceId] || ({})
  Text {
   objectName: "cameraFactsSummary"
   visible: text !== ""
   text: parent.facts.summary ? "Камера: " + parent.facts.summary : ""
   color: root.sub
   font.pixelSize: 12
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
  }
  // The camera's ID is given when it is added and never changes; the name is the pilot's choice.
  RowLayout {
   Layout.fillWidth: true
   spacing: 8
   Text { text: "ID камери"; color: root.sub; font.pixelSize: 12 }
   Text { objectName: "cameraCode"; text: root.camera.code || ""; color: root.fg; font.bold: true; font.pixelSize: 15; font.family: "Consolas"; font.letterSpacing: 1 }
   Text { text: "не змінюється"; color: theme.textFaint; font.pixelSize: 11; Layout.fillWidth: true }
  }
  Text { text: "Назва (необов’язково)"; color: root.sub; font.pixelSize: 12 }
  TextField { id: nameField; objectName: "cameraNameField"; Layout.fillWidth: true; maximumLength: 80; placeholderText: "Без назви — на головному екрані буде ID " + (root.camera.code || "") }

  Text { text: "Локальна мережа — адреса камери в мережі станції"; color: root.sub; font.pixelSize: 12; Layout.topMargin: 4 }
  TextField { id: hostField; objectName: "cameraHostField"; Layout.fillWidth: true; placeholderText: "192.168.1.10" }

  Text { text: "Адреса камери — її адреса в інтернеті (IPv6, напр. Starlink)" + (parent.facts.starlinkFromCamera ? " — зчитано з камери" : ""); color: root.sub; font.pixelSize: 12; Layout.topMargin: 4; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  TextField { id: starlinkField; objectName: "cameraStarlinkField"; Layout.fillWidth: true; placeholderText: "2001:db8::10" }

  Text { text: "Адреса станції — біла адреса цього ПК в інтернеті, куди камера надсилає відео"; color: root.sub; font.pixelSize: 12; Layout.topMargin: 4; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  RowLayout {
   Layout.fillWidth: true
   spacing: 8
   TextField { id: staticField; objectName: "cameraStaticField"; Layout.fillWidth: true; placeholderText: "93.170.12.5 або drone.example.net" }
   Button {
    objectName: "cameraBindNetwork"
    text: root.binding ? "Перевіряю…" : "Прив’язати до цієї мережі"
    enabled: !root.binding
    onClicked: connectionsRuntime.bindThisNetwork(root.deviceId)
    HoverHint { text: "Визначити білу адресу цього інтернету, перевірити її та відкрити порт для відео на роутері." }
   }
  }
  Text {
   objectName: "cameraBindMessage"
   visible: text !== ""
   text: root.bindForThis ? (connectionsRuntime.bindStatus.message || "") : ""
   color: root.binding ? root.sub : ({ready: theme.ok, manual: theme.warn})[connectionsRuntime.bindStatus.state] || root.red
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
   font.pixelSize: 12
  }
  readonly property var setup: connectionsRuntime.cameraSetup[root.deviceId] || ({})
  Text {
   objectName: "cameraSetupMessage"
   visible: text !== ""
   text: parent.setup.message || ""
   color: ({configured: theme.ok, already: theme.ok, working: root.sub})[parent.setup.state] || theme.warn
   wrapMode: Text.WordWrap
   Layout.fillWidth: true
   font.pixelSize: 12
  }
  RowLayout {
   visible: parent.setup.state === "no-access"
   Layout.fillWidth: true
   spacing: 8
   TextField { id: cameraPassword; objectName: "cameraPasswordField"; Layout.fillWidth: true; echoMode: TextInput.Password; placeholderText: "Пароль камери" }
   Button {
    objectName: "cameraPasswordApply"
    text: "Спробувати"
    enabled: cameraPassword.text !== ""
    onClicked: { cameraCredentials.password = cameraPassword.text; cameraPassword.text = ""; connectionsRuntime.retryCameraSetup(root.deviceId) }
   }
  }
  Text {
   // statuses is read so the text refreshes when the runtime changes (a port is assigned on binding)
   readonly property int port: connectionsRuntime.statuses && root.deviceId ? connectionsRuntime.pushPortFor(root.deviceId) : 0
   visible: port > 0
   text: "Порт для відео цієї камери: " + port + " (UDP)"
   color: root.sub
   font.pixelSize: 11
  }

  Text { text: "Через ZeroTier — ID мережі та ID вузла камери" + (parent.facts.ztFromCamera ? " — зчитано з камери" : ""); color: root.sub; font.pixelSize: 12; Layout.topMargin: 4 }
  RowLayout {
   Layout.fillWidth: true
   spacing: 8
   TextField { id: ztNetworkField; objectName: "cameraZtNetworkField"; Layout.fillWidth: true; Layout.preferredWidth: 3; placeholderText: "8056c2e21c000001" }
   TextField { id: ztNodeField; objectName: "cameraZtNodeField"; Layout.fillWidth: true; Layout.preferredWidth: 2; placeholderText: "89e92ceee5" }
  }

  // For joining a device by hand: its owner allows this PC in the device's ZeroTier network.
  RowLayout {
   visible: connectionsRuntime.zerotierNodeId !== ""
   Layout.fillWidth: true
   spacing: 8
   Text { text: "Адреса цього ПК у ZeroTier:"; color: root.sub; font.pixelSize: 12 }
   Text { objectName: "pcZerotierNode"; text: connectionsRuntime.zerotierNodeId; color: root.fg; font.pixelSize: 13; font.bold: true; font.family: "Consolas" }
   Button {
    objectName: "pcZerotierCopy"
    property bool copied: false
    text: copied ? "Скопійовано" : "Копіювати"
    flat: true
    onClicked: { pcNodeCopy.text = connectionsRuntime.zerotierNodeId; pcNodeCopy.selectAll(); pcNodeCopy.copy(); copied = true }
    HoverHint { text: "Власник пристрою дозволяє цю адресу в мережі ZeroTier пристрою — і цей ПК підключиться." }
   }
   TextEdit { id: pcNodeCopy; visible: false }
   Item { Layout.fillWidth: true }
  }
  ZeroTierStatus { problemsOnly: true; Layout.fillWidth: true }

  Text { text: "Порожнє поле — цей спосіб зв’язку не використовується."; color: root.sub; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true }
  Text { objectName: "cameraSettingsError"; visible: text !== ""; text: root.error; color: root.red; wrapMode: Text.WordWrap; Layout.fillWidth: true }

  Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; Layout.topMargin: 6; color: theme.line }

  RowLayout {
   Layout.fillWidth: true
   spacing: 8
   Button { objectName: "cameraFirmware"; text: "Прошивка камери"; onClicked: { var id = root.deviceId; root.close(); root.openFirmware(id) } }
   Button {
    objectName: "cameraArchive"
    text: "В архів"
    onClicked: { if (devicesModel.archiveDevice(root.deviceId)) root.close() }
    HoverHint { text: "Камера зникне з головного екрана. Повернути або остаточно видалити її можна в архіві." }
   }
   Item { Layout.fillWidth: true }
  }

  RowLayout {
   Layout.fillWidth: true
   Layout.topMargin: 6
   Item { Layout.fillWidth: true }
   Button { text: "Скасувати"; onClicked: root.close() }
   Button { objectName: "cameraSettingsSave"; text: "Зберегти"; font.bold: true; onClicked: root.save() }
  }
 }
}
