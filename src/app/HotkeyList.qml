import QtQml

// Every key and mouse action of the station, the ONE list the «Гарячі клавіші» window shows (owner 2026-12-11).
// `seq` = the exact Shortcut sequences that do it (test_hotkeys_list: every Shortcut in the station's QML is here and
// everything here is a real Shortcut, so the list never goes stale); mouse actions have none. `label` is what the
// pilot reads. A new key: add its Shortcut AND a line here, else the test fails.
QtObject {
 readonly property var groups: [
  {title: "Політ", screen: "flight", keys: [
   {label: "M", seq: ["M"], text: "мапа: показати або сховати"},
   {label: "O", seq: ["O"], text: "OSD: увімкнути або вимкнути"},
   {label: "H або F10", seq: ["H", "F10"], text: "чистий екран: сховати панелі (ще раз — повернути)"},
   {label: "L", seq: ["L"], text: "імовірна зона приземлення: показати або сховати"},
   {label: "P", seq: ["P"], text: "розставити OSD мишею; ще раз — зберегти"},
   {label: "Ctrl+Z", seq: ["Ctrl+Z"], text: "під час розстановки OSD: скасувати останній крок"},
   {label: "Esc", seq: ["Esc"], text: "під час розстановки OSD: вийти, нічого не змінюючи"},
   {label: "F2", seq: ["F2"], text: "перезапустити відео"}
  ]},
  {title: "Відео і ціль", screen: "flight", keys: [
   {label: "1 … 9, 0", seq: ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"], text: "вибрати пресет відео"},
   {label: "− / +", seq: ["-", "+", "="], text: "бітрейт нижче / вище"},
   {label: "F", seq: ["F"], text: "відео: вписати або заповнити екран"},
   {label: "F11", seq: ["F11"], text: "відео на весь екран і назад"},
   {label: "Tab", seq: ["Tab"], text: "поміняти місцями головне відео й останнє вікно"},
   {label: "U", seq: ["U"], text: "камера 2 · USB: показати або закрити (закрита — камера її не надсилає)"},
   {label: "Shift+U", seq: ["Shift+U"], text: "камера 2 · USB і основне відео — помінятися місцями і назад (захват — на великому)"},
   {label: "T", seq: ["T"], text: "рамка захвату цілі: увімкнути або вимкнути"},
   {label: "Esc", seq: [], text: "відпустити ціль; далі — вікно з повного екрана назад; далі — відео"}
  ]},
  {title: "Запис і звук", screen: "flight", keys: [
   {label: "R або F9", seq: ["R", "F9"], text: "запис відео: почати або зупинити (у польоті, щоб зупинити, тримайте 1 с)"},
   {label: "S", seq: ["S"], text: "звук камери: увімкнути або вимкнути"}
  ]},
  {title: "Миша", screen: "flight", keys: [
   {label: "Права кнопка на відео", seq: [], text: "захопити ціль; ще раз — відпустити (тумблер на пульті головніший)"},
   {label: "Колесо над відео", seq: [], text: "збільшити або зменшити відео; ліва кнопка — посунути збільшене"},
   {label: "Права кнопка на мапі", seq: [], text: "поставити мітку; на мітці — прибрати її"},
   {label: "Колесо над мапою", seq: [], text: "масштаб мапи"}
  ]},
  {title: "Головний екран", screen: "home", keys: [
   {label: "F11", seq: [], text: "вікно станції на весь екран і назад"}
  ]},
  {title: "Усюди", screen: "all", keys: [
   {label: "F1 або ?", seq: ["F1", "?"], text: "цей список клавіш"},
   {label: "Esc або клік поза вікном", seq: [], text: "закрити відкрите вікно"},
   {label: "Esc", seq: [], text: "окреме вікно відео: вийти з повного екрана"},
   {label: "Ctrl+Shift+D", seq: ["Ctrl+Shift+D"], text: "«Зв’язок»: стан станції для розробника"}
  ]}
 ]
}
