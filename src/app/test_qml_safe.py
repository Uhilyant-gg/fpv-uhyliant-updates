import sys

from PySide6.QtCore import Property, QObject, Signal

from qml_safe import INT64_MAX, plain


class Holder(QObject):
    changed = Signal()

    def __init__(self, data):
        super().__init__()
        self.data = data

    @Property("QVariantMap", notify=changed)
    def status(self):
        return plain(self.data)


def test_plain_keeps_normal_values_and_turns_huge_ints_into_float():
    data = {"a": 1, "b": True, "c": None, "d": "x", "e": 1.5, "big": 2**64 - 30, "neg": -(2**70), "max": INT64_MAX}
    data["nested"] = {"list": [2**65, 3, (2**66, "y")]}
    out = plain(data)
    assert out["a"] == 1 and out["b"] is True and out["c"] is None and out["d"] == "x" and out["e"] == 1.5
    assert out["max"] == INT64_MAX and isinstance(out["max"], int)
    assert isinstance(out["big"], float) and isinstance(out["neg"], float)
    assert out["nested"]["list"][0] == float(2**65) and out["nested"]["list"][2][0] == float(2**66)


def test_qt_reads_a_map_with_a_huge_int_without_an_error(monkeypatch):
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: errors.append(exc[1]))
    value = Holder({"x": 2**64 - 30}).property("status")
    assert not errors
    assert value["x"] == float(2**64 - 30)
