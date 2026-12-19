"""CI-only pytest plugin: a skipped test is a FAILED test (``-p no_skip`` with ``PYTHONPATH=<repo>/tools/ci``).

The network benches (virtual-camera-net, virtual-camera-e2e) skip themselves when their environment is missing (no
root, no WireGuard, no ``ip netns``, no VCAM_HOST ...). On a developer's PC that is right; in the CI job built to run
them it would make the job green while the bench never ran. With this plugin the skip fails the test with its reason.
"""

from __future__ import annotations

import pytest


def turn_skip_into_failure(report) -> bool:
    """True when the report is a skip of the test itself (setup or call): it must fail. An xfail is not a skip."""
    return report.skipped and not hasattr(report, "wasxfail") and report.when in ("setup", "call")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if turn_skip_into_failure(report):
        reason = report.longrepr[2] if isinstance(report.longrepr, tuple) else str(report.longrepr)
        report.outcome = "failed"
        report.longrepr = f"SKIPPED IN CI, which counts as a failure (the bench did not run): {reason}"
