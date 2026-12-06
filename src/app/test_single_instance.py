"""One station per Windows user (owner's PC, 2026-12-07: two ran at once)."""

import uuid

import pytest
from PySide6.QtCore import QCoreApplication

from single_instance import SingleInstance


@pytest.fixture(scope="module", autouse=True)
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def test_a_second_station_does_not_start_and_asks_the_first_to_show(tmp_path):
    name = "fpv-uhyliant-test-" + uuid.uuid4().hex[:8]
    first, second = SingleInstance(tmp_path, name), SingleInstance(tmp_path, name)
    shown = []
    first.show.connect(lambda: shown.append(True))
    assert first.acquire()
    assert not second.acquire()
    for _ in range(50):
        QCoreApplication.processEvents()
        if shown:
            break
    assert shown, "the running station was asked to come to the front"
    first.release()
    assert second.acquire(), "after a restart (release) a new station starts"
    second.release()
