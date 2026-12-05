from source_text import read_source
from pathlib import Path


def test_manual_ip_edit_invalidates_previous_evidence():
    backend = read_source(Path(__file__).with_name("devices_routeaware.py"))
    qml = Path(__file__).with_name("DevicesPanel.qml").read_text(encoding="utf-8")
    assert "def invalidateManualIp" in backend
    assert "onTextEdited: manualPopup.invalidateEvidence(text)" in qml
    assert 'self._manual_result={};self._manual_requested_host="";self._set_manual("idle","","")' in backend


def test_manual_result_is_bound_to_requested_host():
    source = read_source(Path(__file__).with_name("devices_routeaware.py"))
    assert "result_host!=requested" in source
    assert "Результат перевірки не відповідає поточній адресі" in source


def test_verified_card_and_add_require_current_verified_host():
    source = Path(__file__).with_name("DevicesPanel.qml").read_text(encoding="utf-8")
    assert 'devicesModel.manualStatus === "verified"' in source
    assert 'manualIp.text.trim() === verifiedHost' in source
    assert 'devicesModel.manualResult.camera === true' in source
    assert 'devicesModel.manualResult.openipc === true' in source
    assert 'devicesModel.manualResult.identityVerified === true' in source


def test_successful_add_has_visible_feedback():
    source = Path(__file__).with_name("DevicesPanel.qml").read_text(encoding="utf-8")
    backend = read_source(Path(__file__).with_name("devices_routeaware.py"))
    assert 'devicesModel.manualStatus === "added"' in source
    assert "Камеру додано на головний екран" in backend
    # Shown once (owner, 2026-12-05): the QML no longer repeats the text in a second box.
    assert "додано на головний екран" not in source


def _manual_popup(source):
    start = source.index("id: manualPopup")
    return source[start : source.index("id: authPopup")]


def test_manual_popup_has_one_action_button_and_none_disabled():
    """Owner's option «Б» (2026-12-05): «Перевірити» → «Додати» → «Готово», never a greyed-out button."""
    popup = _manual_popup(Path(__file__).with_name("DevicesPanel.qml").read_text(encoding="utf-8"))
    assert "enabled:" not in popup
    for label in ("Перевірити", "Додати", "Спробувати ще раз", "Готово", "Закрити", "Перевіряю…"):
        assert f'"{label}"' in popup
    assert "Перевірити готовність" not in popup
    assert '"Додано"' not in popup
    assert "onAccepted: manualPopup.primary()" in popup
    assert 'visible: manualPopup.step !== "busy"' in popup


def test_add_discovered_normalizes_and_revalidates_host():
    source = read_source(Path(__file__).with_name("devices_routeaware.py"))
    assert "address=_safe_private_host(host)" in source
    assert 'not candidate.get("openipc")' in source
    assert 'not candidate.get("identityVerified")' in source
    assert 'not identity.get("verified")' in source
