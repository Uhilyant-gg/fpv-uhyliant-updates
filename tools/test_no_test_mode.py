"""The trial station's test mode never gets into a release: the check of a built package, and the workflows."""

import json
import re

import check_no_test_mode as check
import pytest
import trial_version
from test_ci_workflow import FIRST_RUN, OTA, ROOT, jobs, steps

TRIAL = (ROOT / ".github/workflows/trial-build.yml").read_text(encoding="utf-8")
PLAIN = [("json", b"code"), ("main", b"code")]


def package(tmp_path, *programs, files=()):
    for name in programs:
        (tmp_path / name).write_bytes(b"MZ")
    for name, data in files:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return tmp_path


def test_a_clean_package_passes(tmp_path):
    folder = package(tmp_path, "A.exe", files=[("_internal/x.qml", b"Item {}")])
    assert check.check(folder, lambda _exe: PLAIN) == []


@pytest.mark.parametrize("name", sorted(check.FORBIDDEN))
@pytest.mark.parametrize("form", ["{}", "pack.{}", "{}.part", "folder\\{}"])
def test_every_module_of_the_test_mode_is_found(tmp_path, name, form):
    parts = [*PLAIN, (form.format(name), b"")]
    assert check.check(package(tmp_path, "A.exe"), lambda _exe: parts)


def test_it_looks_into_every_program_and_file(tmp_path):
    inside = {"A.exe": PLAIN, "B.exe": [*PLAIN, ("other", b"..test-mode.json..")]}
    files = [
        ("_internal/trial_rules.py", b""),
        ("_internal/base_library.zip", b"trial"),
        ("x.bin", b"a test-mode.json"),
    ]
    found = check.check(package(tmp_path, *inside, files=files), lambda exe: inside[exe.name])
    assert [line.split(" ")[0] for line in sorted(found)] == ["B.exe:", "_internal/trial_rules.py", "x.bin"]


def test_what_cannot_be_read_is_never_a_pass(tmp_path, capsys):
    def broken(_exe):
        raise OSError("no archive")

    with pytest.raises(check.Unreadable):
        check.check(tmp_path)
    folder = package(tmp_path, "A.exe")
    for read in (broken, lambda _exe: [], lambda _exe: [("main", b"")]):
        with pytest.raises(check.Unreadable):
            check.check(folder, read)
    assert check.main([str(folder)]) == 2  # not a program of PyInstaller (or no PyInstaller here)
    assert check.main([]) == 2
    capsys.readouterr()


def test_the_check_knows_the_test_modes_own_names():
    assert {"trial_main", "trial_server", "trial_driver", "trial_rules"} <= check.FORBIDDEN
    server = (ROOT / "tools/trial_station/trial_server.py").read_text(encoding="utf-8")
    assert f'FILE = "{check.MARK.decode()}"' in server


def test_nothing_of_the_station_names_the_test_mode():
    """The release is made of src/: no file there may import it or name its file."""
    words = [*sorted(check.FORBIDDEN), "trial_station", check.MARK.decode()]
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, words)) + r")\b")
    for path in (ROOT / "src").rglob("*"):
        if path.suffix in {".py", ".qml", ".js", ".json", ".txt", ".toml"} and "__pycache__" not in path.parts:
            assert not pattern.search(path.read_text(encoding="utf-8", errors="replace")), path


def entry(text):
    lines = [line.strip() for line in text.splitlines() if "pyinstaller --" in line and "@qmlArgs" in line]
    assert len(lines) == 1, lines
    return lines[0]


@pytest.mark.parametrize("text", [OTA, FIRST_RUN], ids=["release", "first-run"])
def test_a_release_is_made_from_the_station_itself_and_looked_into(text):
    assert entry(text).endswith(" src/app/main.py") and "trial" not in entry(text)
    job = jobs(text)["windows" if text is OTA else "packaged-first-run"]
    order = steps(job)
    slim = next(i for i, s in enumerate(order) if "slim_package.py" in s)
    looked = [i for i, s in enumerate(order) if re.search(r"check_no_test_mode\.py dist[\\/]FPV-Uhyliant", s)]
    assert len(looked) == 1 and looked[0] > slim
    assert "if ($LASTEXITCODE -ne 0) { throw" in order[looked[0]] and "\n        if:" not in order[looked[0]]
    if text is OTA:
        packed = next(i for i, s in enumerate(order) if "7z a -tzip" in s)
        assert looked[0] < packed and not any("Copy-Item dist" in s for s in order[looked[0] :])


def test_the_release_uses_nothing_of_the_trial():
    named = re.sub(r"tools/check_no_test_mode\.py", "", OTA)
    assert not re.search(r"trial_|trial-build|rc\d", named)


def test_the_trial_is_packed_as_the_release_but_for_its_start():
    line = entry(TRIAL)
    assert line.endswith(" tools/trial_station/trial_main.py")
    line = line.replace(" --paths tools/trial_station", "").replace(
        "tools/trial_station/trial_main.py", "src/app/main.py"
    )
    assert line == entry(OTA)
    for shared in ("pyinstaller==6.11.1 pillow==13.0.0", "--require-hashes --no-deps -r src/requirements-windows.lock"):
        assert shared in TRIAL and shared in OTA


def test_the_trial_build_publishes_nothing():
    triggers = TRIAL.split("\non:\n")[1].split("\npermissions:")[0]
    assert re.findall(r"^  (\w+):", triggers, flags=re.M) == ["workflow_dispatch"]
    assert re.findall(r"permissions:.*\n((?:  .+\n)+)", TRIAL) == ["  contents: read\n"]
    for word in ("secrets.", "GITHUB_TOKEN", "git push", "git tag", "gh release", "contents: write", "sign"):
        assert word not in TRIAL, word
    # The person's input is read from the environment, never pasted into a script.
    assert not [s for s in steps(jobs(TRIAL)["trial"]) if "run:" in s and "${{ inputs" in s.split("run:", 1)[1]]


def test_the_trial_build_shows_that_the_check_sees_it():
    step = next(s for s in steps(jobs(TRIAL)["trial"]) if "check_no_test_mode.py" in s)
    assert "if ($LASTEXITCODE -ne 1) { throw" in step


def test_only_a_trial_version_is_written(tmp_path):
    code = tmp_path / "src" / "app" / "version.py"
    code.parent.mkdir(parents=True)
    source = (ROOT / "src/app/version.py").read_text(encoding="utf-8")
    code.write_text(source, encoding="utf-8")
    meta = tmp_path / "VERSION.json"
    meta.write_text((ROOT / "VERSION.json").read_text(encoding="utf-8"), encoding="utf-8")
    for bad in ("", "2.1.54", "2.1.54-rc", "2.1.54-rc1\n", 'x"; import os', "2.1-rc1", "٢.1.54-rc1", " 2.1.54-rc1"):
        with pytest.raises(ValueError):
            trial_version.write(tmp_path, bad)
    assert code.read_text(encoding="utf-8") == source
    trial_version.write(tmp_path, "2.1.54-rc2")
    made = {}
    exec(code.read_text(encoding="utf-8"), made)
    assert made["VERSION"] == "2.1.54-rc2" and json.loads(meta.read_text(encoding="utf-8"))["version"] == "2.1.54-rc2"
