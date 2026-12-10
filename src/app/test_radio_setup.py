from radio_setup import RadioSetup, is_radio_card


def test_the_script_goes_onto_the_radio_by_itself(tmp_path):
    card = tmp_path / "card"
    (card / "RADIO").mkdir(parents=True)
    (card / "MODELS").mkdir()
    other = tmp_path / "usb"
    other.mkdir()
    script = tmp_path / "uhpult.lua"
    script.write_text("return {}", encoding="utf-8")
    assert is_radio_card(card) and not is_radio_card(other)
    found = [other]
    setup = RadioSetup(find=lambda: found, script=script)
    setup.scan()
    assert setup.card == "" and not setup.installed
    found.append(card)
    setup.scan()
    assert (card / "SCRIPTS" / "FUNCTIONS" / "uhpult.lua").read_text(encoding="utf-8") == "return {}"
    assert setup.installed and "Скрипт записано" in setup.message


def test_no_radio_no_script(tmp_path):
    """No «Записати скрипт» / «Зберегти скрипт…» (owner 2026-12-10): written by itself when the radio shows up."""
    script = tmp_path / "uhpult.lua"
    script.write_text("x", encoding="utf-8")
    setup = RadioSetup(find=lambda: [], script=script)
    assert not hasattr(setup, "saveScript")
    setup.install()
    assert "не видно як флешку" in setup.message


def test_the_lua_script_is_in_the_app():
    from radio_setup import SCRIPT

    text = SCRIPT.read_text(encoding="utf-8")
    assert "getOutputValue" in text and "serialWrite" in text and '"UP"' in text
