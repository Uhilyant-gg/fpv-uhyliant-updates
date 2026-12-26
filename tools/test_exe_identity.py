"""The programs' name, publisher and version, and the Defender scan of every build."""

import re
from types import SimpleNamespace as Node

import defender_scan as scan
import exe_identity as identity
import pytest
from test_ci_workflow import OTA, ROOT, jobs, steps

TRIAL = (ROOT / ".github/workflows/trial-build.yml").read_text(encoding="utf-8")
BUILDS = pytest.mark.parametrize(("text", "job"), [(OTA, "windows"), (TRIAL, "trial")], ids=["release", "trial"])


def test_the_versions_numbers():
    assert identity.numbers("2.1.54") == (2, 1, 54, 0) and identity.numbers("2.1.54-rc4") == (2, 1, 54, 4)
    with pytest.raises(ValueError):
        identity.numbers("2.1")
    assert identity.numbers(identity.station_version())


def test_a_version_file_for_every_program(tmp_path):
    identity.write(tmp_path / "new", "2.1.54-rc4")
    assert {p.stem for p in (tmp_path / "new").iterdir()} == set(identity.PROGRAMS)
    text = (tmp_path / "new" / "FPV-Uhyliant.txt").read_text(encoding="utf-8")
    compile(text, "version", "eval")
    assert "filevers=(2, 1, 54, 4)" in text and "trial build" in text and "'CompanyName', 'FPV Uhyliant'" in text
    assert "trial" not in identity.version_file("FPV-Uhyliant", "2.1.54")


def test_a_program_without_them_is_refused():
    good = identity.strings("FPV-Uhyliant", "2.1.54")
    assert identity.wrong("x/FPV-Uhyliant.exe", "2.1.54", lambda _exe: good) == []
    assert len(identity.wrong("x/FPV-Uhyliant.exe", "2.1.54", lambda _exe: {})) == len(good)
    assert identity.wrong("x/FPV-Uhyliant.exe", "2.1.55", lambda _exe: good)


def test_the_texts_are_read_beside_the_languages():
    """PyInstaller 6.11.1 gives both; the languages are numbers (the first trial build fell on them)."""
    texts = Node(kids=[Node(name="040904B0", kids=[Node(name="CompanyName", val="FPV Uhyliant")])])
    languages = Node(kids=[Node(name="Translation", kids=[1033, 1200])])
    assert identity.strings_in(Node(kids=[texts, languages])) == {"CompanyName": "FPV Uhyliant"}


@BUILDS
def test_every_packed_program_gets_its_own(text, job):
    lines = [line for line in text.splitlines() if "pyinstaller --noconfirm" in line]
    for line in lines:
        name = re.search(r"--name (\S+)", line).group(1)
        assert f"--version-file build/exe-identity/{name}.txt" in line
        assert f"dist/FPV-Uhyliant/{name}.exe" in text.split("exe_identity.py check", 1)[1].split("\n", 1)[0]
    assert len(lines) == (3 if job == "windows" else 1)


@BUILDS
def test_defender_looks_before_the_build_is_handed_over(text, job):
    order = steps(jobs(text)[job])
    looked = [i for i, s in enumerate(order) if "defender_scan.py --update dist/FPV-Uhyliant" in s]
    assert len(looked) == 1 and "\n        if:" not in order[looked[0]] and "-eq 4) { throw" in order[looked[0]]
    assert "elseif ($LASTEXITCODE -ne 0) { throw" in order[looked[0]]
    assert looked[0] < next(i for i, s in enumerate(order) if "upload-artifact" in s)
    assert (job == "windows") == ("FPV-Uhyliant-Setup-" in order[looked[0]])


def test_the_installer_has_the_same_publisher():
    text = (ROOT / "packaging/FPV-Uhyliant.iss").read_text(encoding="utf-8")
    assert f'#define MyAppPublisher "{identity.PUBLISHER}"' in text and "VersionInfoVersion={#MyAppVersion}" in text


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("Scanning C:\\a found no threats.", scan.CLEAN),
        ("Scanning C:\\a found 1 threats.", scan.FOUND),
        ("CmdTool: Failed with hr = 0x80508023.", scan.BROKEN),
        ("", scan.BROKEN),
    ],
)
def test_defenders_words(text, result):
    assert scan.verdict(text) == result


def test_the_worst_answer_counts(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(scan, "scanner", lambda: "tool")
    for answers, result in (((0, 0), 0), ((0, 4), 4), ((4, 3), 4), ((0, 3), 3)):
        left = list(answers)
        monkeypatch.setattr(scan, "scan", lambda *_a, left=left: (left.pop(0), "words"))
        assert scan.main([str(tmp_path), str(tmp_path)]) == result
    monkeypatch.setattr(scan, "scanner", lambda: None)
    assert scan.main([str(tmp_path)]) == scan.BROKEN and scan.main([]) == scan.BROKEN
    capsys.readouterr()


@pytest.mark.parametrize("error", [scan.subprocess.TimeoutExpired("x", 1), OSError("x")])
def test_a_failed_update_of_the_list_is_said_and_the_scan_goes_on(tmp_path, monkeypatch, capsys, error):
    def fails(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(scan, "scanner", lambda: "tool")
    monkeypatch.setattr(scan, "scan", lambda *_a: (scan.CLEAN, "words"))
    monkeypatch.setattr(scan.subprocess, "run", fails)
    assert scan.main(["--update", str(tmp_path)]) == scan.CLEAN
    assert "NOT updated" in capsys.readouterr().out
