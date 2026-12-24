"""Versioned camera presets. Presets are device configuration, never per-stream video profiles."""

from copy import deepcopy
from PySide6.QtCore import QObject, Property, Signal, Slot

import camera_models

_MOUNTS = (("fpv", "FPV", "normal"), ("fpv-inverted", "FPV · перевернутий", "rotate_180"))
PRESETS = {
    f"{model.id}-{kind}-v1": {
        "key": f"{model.id}-{kind}-v1",
        "id": f"{model.id}-{kind}",
        "version": 1,
        "name": f"{model.chip.upper()} / {model.sensor.upper()} {label}",
        "platform": model.chip,
        "sensor": model.sensor,
        "settings": {"role": "fpv", "orientation": orientation},
    }
    for model in camera_models.supported()
    for kind, label, orientation in _MOUNTS
}


def compatible(preset, identity):
    return bool(
        preset
        and identity
        and identity.get("verified") is True
        and identity.get("platform", "").lower() == preset["platform"]
        and identity.get("sensor", "").lower() == preset["sensor"]
    )


def public_preset(preset):
    if not preset:
        return {}
    p = deepcopy(preset)
    p["settings"]["applyVideoProfile"] = False
    return p


class CameraPresets(QObject):
    changed = Signal()

    def __init__(self, devices):
        super().__init__()
        self.devices = devices
        self._selected = ""
        self._device_id = ""
        self._result = {"ready": False, "reason": "Пресет не вибрано", "preset": {}, "plan": {}}

    @Property("QVariantList", constant=True)
    def items(self):
        return [public_preset(v) for v in PRESETS.values()]

    @Property("QVariantMap", notify=changed)
    def result(self):
        return deepcopy(self._result)

    def _device(self, device_id):
        return next((x for x in self.devices.items if x.get("id") == device_id), None)

    def _set_result(self, ready, reason, preset=None, plan=None):
        self._result = {
            "ready": bool(ready),
            "reason": reason,
            "preset": public_preset(preset),
            "plan": deepcopy(plan or {}),
        }
        self.changed.emit()

    @Slot(str, str, result=bool)
    def selectForDevice(self, key, device_id):
        p = PRESETS.get(key)
        d = self._device(device_id)
        identity = (d or {}).get("openipcIdentity") or {}
        ok = compatible(p, identity)
        self._selected = key if ok else ""
        self._device_id = device_id if ok else ""
        self._set_result(
            ok,
            "Пресет сумісний із підтвердженою ідентичністю пристрою"
            if ok
            else "Пресет несумісний або підтверджена апаратна ідентичність недоступна",
            p,
        )
        return ok

    @Slot(result='QVariantMap')
    def buildApplyPlan(self):
        p = PRESETS.get(self._selected)
        d = self._device(self._device_id)
        identity = (d or {}).get("openipcIdentity") or {}
        if not compatible(p, identity):
            self._selected = ""
            self._device_id = ""
            self._set_result(False, "Вибраний пресет більше не відповідає підтвердженій апаратній ідентичності", p)
            return {}
        plan = {
            "deviceId": self._device_id,
            "presetId": p["id"],
            "presetVersion": p["version"],
            "platform": p["platform"],
            "sensor": p["sensor"],
            "settings": deepcopy(p["settings"]),
            "appliesVideoProfile": False,
            "execution": "hardware-validation-pending",
        }
        self._set_result(True, "План застосування пресета камери готовий; апаратний виконавець не підключений", p, plan)
        return deepcopy(plan)
