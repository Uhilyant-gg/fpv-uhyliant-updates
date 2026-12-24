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
            assert nor_layout.layout_for(model.flash_mb * nor_layout.MIB)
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
        with pytest.raises(nor_layout.FlashError, match="нічого не записано"):
            camera_flash.check_chip(env)
    camera_flash.check_chip({})  # an emptied U-Boot must not stop the rescue of a supported camera
