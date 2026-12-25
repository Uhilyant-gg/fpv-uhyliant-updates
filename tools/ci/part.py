"""pytest plugin of tools/check_touched.py: UH_PART=i/N runs every N-th test of what was collected, so that one long test
file (test_camera_agent.py: 210 s) runs as N processes side by side. All the parts together run every test once."""

import os


def part(items, text):
    if not text:
        return list(items), []
    index, total = (int(x) for x in text.split("/"))
    if not 1 <= index <= total:
        raise ValueError(f"UH_PART {text!r}: the part must be 1..{total}")
    return items[index - 1 :: total], [x for i, x in enumerate(items) if i % total != index - 1]


def pytest_collection_modifyitems(config, items):
    keep, drop = part(items, os.environ.get("UH_PART"))
    if drop:
        config.hook.pytest_deselected(items=drop)
    items[:] = keep


def pytest_sessionfinish(session, exitstatus):
    if exitstatus == 5 and os.environ.get("UH_PART"):  # fewer tests than parts: an empty part is not a failure
        session.exitstatus = 0
