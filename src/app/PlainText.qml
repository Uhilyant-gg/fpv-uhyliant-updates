import QtQuick

// The one text of every window: it shows exactly the signs it is given. Qt's own Text guesses markup, and a name typed by
// somebody else is not markup. A text with markup of our own says its textFormat itself (test_qml_plain_text).
Text { textFormat: Text.PlainText }
