"""The catalogue of camera models (camera_models): who may be written to, and the same SSC30KQ answers as before it."""

import pytest

import camera_flash
import camera_models as cm
import camera_onboarding
import camera_presets
import camera_refind
import firmware_pin
import nor_layout


def test_only_the_checked_camera_is_supported_and_has_an_image():
    assert [m.id for m in cm.supported()] == ["ssc30kq-imx335"]
    assert {m.chip for m in cm.MODELS if m.state == cm.KNOWN} == {"ssc338q", "ssc30kd", "ssc377de", "ssc377qe"}
    assert len({m.id for m in cm.MODELS}) == len(cm.MODELS)
    for model in cm.MODELS:
        if model.state == cm.SUPPORTED:
            pin = firmware_pin.OWN[model.pin]
            assert (pin["platform"], pin["sensor"]) == (model.chip, model.sensor)
            nor_layout.check_size(model.flash_mb * nor_layout.MIB)
        else:
            assert not model.pin and model.chip not in firmware_pin.OWN
    assert set(firmware_pin.OWN) == {m.pin for m in cm.supported()}, "an image nobody may be given"


def test_the_station_says_and_does_what_it_did_for_the_ssc30kq():
    assert camera_refind.MDNS_NAMES == ("ssc30kq-imx335.local",)
    assert camera_onboarding.SUPPORTED_PROFILES == {"ssc30kq-imx335": {"platform": "ssc30kq", "sensor": "imx335"}}
    assert list(camera_presets.PRESETS) == ["ssc30kq-imx335-fpv-v1", "ssc30kq-imx335-fpv-inverted-v1"]
    inverted = camera_presets.PRESETS["ssc30kq-imx335-fpv-inverted-v1"]
    assert inverted == {
        "key": "ssc30kq-imx335-fpv-inverted-v1",
        "id": "ssc30kq-imx335-fpv-inverted",
        "version": 1,
        "name": "SSC30KQ / IMX335 FPV · перевернутий",
        "platform": "ssc30kq",
        "sensor": "imx335",
        "settings": {"role": "fpv", "orientation": "rotate_180"},
    }
    assert camera_presets.PRESETS["ssc30kq-imx335-fpv-v1"]["name"] == "SSC30KQ / IMX335 FPV"

    def reason(platform, sensor):
        identity = {"verified": True, "platform": platform, "sensor": sensor}
        return camera_onboarding.camera_onboarding({"openipc": True, "identity": identity})["reason"]

    assert reason("gk7205v300", "imx307") == (
        "Камера: gk7205v300 · imx307. Поки станція підтримує лише SSC30KQ з сенсором IMX335."
    )
    assert reason("ssc30kq", "").startswith("Не вдалося дізнатися сенсор камери (ssc30kq).")


@pytest.mark.parametrize(
    "chip, sensor, needle",
    [
        ("ssc30kq", "imx335", ""),
        ("SSC30KQ\n", "IMX335_fpv", ""),
        ("ssc338q", "imx335", "SSC338Q станція знає"),
        ("ssc30kd", "imx335", "SSC30KD станція знає"),
        ("ssc377de", "imx335", "SSC377DE станція знає"),
        ("ssc377qe", "imx415", "SSC377QE станція знає"),
        ("gk7205v300", "imx335", "GK7205V300: прошивки Uhiles для нього немає"),
        ("", "imx335", "не змогла визначити чип"),
        ("ssc33x", "imx335", "не змогла визначити чип"),
        ("ssc30kq", "", "не змогла визначити сенсор"),
        ("ssc30kq", "auto", "не змогла визначити сенсор"),
        ("ssc30kq", "imx415", "Сенсор цієї камери — IMX415"),
        ("ssc30kq", "os04a10", "Сенсор цієї камери — OS04A10"),
    ],
)
def test_who_may_be_written_to(chip, sensor, needle):
    said = cm.refusal(chip, sensor)
    assert (needle in said and "Нічого не записано" in said) if needle else said == ""


def test_names_as_the_camera_writes_them():
    assert cm.chip_name("ssc30kq\nrest") == "ssc30kq" and cm.chip_name("ssc33x") == "" and cm.chip_name("$(id)") == ""
    assert (
        cm.sensor_name("/etc/x") == "" and cm.sensor_name("sc401ai") == "sc401ai" and cm.sensor_name("jxf37") == "jxf37"
    )
    assert cm.sensors_said("env imx335\ndriver imx335\n") == {"imx335"}
    assert cm.sensors_said("env imx335\ndriver gc4653\n") == {"imx335", "gc4653"}
    assert cm.sensors_said("env \n") == set() and cm.sensors_said("driver \n") == set()
    assert cm.find("SSC338Q", "imx335").state == cm.KNOWN and cm.find("ssc338q", "imx415") is None


def test_the_sensor_is_never_probed():
    # `ipcinfo --short-sensor` hung the real camera twice (camera_inspect).
    assert "ipcinfo" not in cm.SENSOR_COMMAND


@pytest.mark.parametrize("model", [m for m in cm.MODELS if m.state != cm.SUPPORTED], ids=lambda m: m.id)
def test_the_adapter_and_the_programmer_refuse_every_model_without_a_checked_image(model):
    # Both cable paths ask check_chip before they write (test_camera_flash drives them whole).
    for env in ({"soc": model.chip}, {"soc": model.chip.upper(), "sensor": model.sensor}):
        with pytest.raises(nor_layout.FlashError, match="Нічого не записано"):
            camera_flash.check_chip(env)
    camera_flash.check_chip({})  # an emptied U-Boot must not stop the rescue of a supported camera


@pytest.mark.parametrize("sensor", ["imx415", "gc4653", "os04a10", "jxf37", "OS04A10_mipi"])
def test_the_adapter_and_the_programmer_refuse_every_other_sensor(sensor):
    # OS04A10 and JXF37 (fewer than three digits in a row) used to pass as «not named».
    for env in ({"sensor": sensor}, {"soc": "ssc30kq", "sensor": sensor}, {"soc": "ssc33x", "sensor": sensor}):
        with pytest.raises(nor_layout.FlashError, match="Нічого не записано"):
            camera_flash.check_chip(env)


def test_a_chip_word_that_cannot_be_read_is_not_silence():
    for soc in ("ssc338q-v2", "30kq", "?"):
        with pytest.raises(nor_layout.FlashError, match="не змогла визначити чип"):
            camera_flash.check_chip({"soc": soc})


def test_with_two_supported_models_a_camera_that_names_none_is_not_guessed(monkeypatch):
    kq = cm.supported()[0]
    second = cm.Model("ssc338q", "imx335", "infinity6e", cm.SUPPORTED, ram_mb=256, pin="ssc338q")
    third = cm.Model("ssc338q", "imx415", "infinity6e", cm.SUPPORTED, ram_mb=256, pin="ssc338q-415")
    monkeypatch.setattr(cm, "MODELS", (kq, second, third))
    assert cm.cable_model({"soc": "ssc30kq"}) == (kq, "")
    assert cm.cable_model({"soc": "ssc338q", "sensor": "imx335"}) == (second, "")
    assert cm.cable_model({"sensor": "imx415"}) == (third, "")
    for env, said in (
        ({}, "визначити чип"),
        ({"soc": "ssc33x", "sensor": "imx335"}, "визначити чип"),
        ({"soc": "ssc338q"}, "визначити сенсор"),
        ({"soc": "ssc30kq", "sensor": "imx415"}, "IMX415"),
        ({"sensor": "gc4653"}, "GC4653"),
    ):
        model, why = cm.cable_model(env)
        assert model is None and said in why, env
