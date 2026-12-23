"""json_store: the one place that reads the station's small files with a fallback and writes them whole."""

import json

import pytest

import json_store


def test_a_written_file_reads_back_and_leaves_no_waiting_file(tmp_path):
    path = tmp_path / "deep" / "folder" / "settings.json"
    json_store.write_json_atomic(path, {"a": "б", "n": 1}, ensure_ascii=False, indent=1)
    assert json_store.read_json(path) == {"a": "б", "n": 1}
    assert path.read_text(encoding="utf-8") == json.dumps({"a": "б", "n": 1}, ensure_ascii=False, indent=1)
    assert not json_store.temp_path(path).exists()
    assert json_store.temp_path(path).name == "settings.json.tmp"


def test_a_cut_write_keeps_the_old_file_whole(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    json_store.write_json_atomic(path, {"old": True})

    def fail(*_):
        raise OSError("power lost")

    monkeypatch.setattr(json_store.os, "replace", fail)
    with pytest.raises(OSError):
        json_store.write_json_atomic(path, {"new": True})
    assert json_store.read_json(path) == {"old": True}


@pytest.mark.parametrize("content", [None, "", "{half", b"\xff\xfe\x00"])
def test_a_missing_or_broken_file_gives_the_default(tmp_path, content):
    path = tmp_path / "settings.json"
    if isinstance(content, bytes):
        path.write_bytes(content)
    elif content is not None:
        path.write_text(content, encoding="utf-8")
    assert json_store.read_json(path) is None
    assert json_store.read_json(path, []) == []
    assert json_store.read_json_dict(path) == {}


def test_no_path_gives_the_default():
    assert json_store.read_json(None, {"x": 1}) == {"x": 1}
    assert json_store.read_json_dict(None) == {}


def test_only_an_object_counts_as_a_dict(tmp_path):
    path = tmp_path / "list.json"
    json_store.write_json_atomic(path, [1, 2])
    assert json_store.read_json(path) == [1, 2]
    assert json_store.read_json_dict(path) == {}


def test_bytes_and_text_with_own_waiting_file(tmp_path):
    path = tmp_path / "tile.png"
    tmp = tmp_path / "tile.123.tmp"
    json_store.write_bytes_atomic(path, b"\x89PNG", tmp=tmp)
    assert path.read_bytes() == b"\x89PNG" and not tmp.exists()
    text = tmp_path / "peers.txt"
    json_store.write_text_atomic(text, "peer a\n", encoding="ascii")
    assert text.read_text(encoding="ascii") == "peer a\n"


def test_threads_writing_one_file_take_turns(tmp_path):
    """Several threads save the same store at once: every write lands whole, none fails on the shared .tmp."""
    import threading

    path = tmp_path / "store.json"
    errors = []

    def writer(n):
        try:
            for i in range(50):
                json_store.write_json_atomic(path, {"writer": n, "i": i, "pad": "x" * 2000})
        except OSError as exc:  # pragma: no cover - the failure this guards against
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert json.loads(path.read_text(encoding="utf-8"))["i"] == 49
    assert not json_store.temp_path(path).exists()
    assert json_store.file_lock(path) is json_store.file_lock(str(path))


def test_a_reader_and_a_writer_at_once_never_lose_a_save_or_read_an_empty_file(tmp_path):
    # Audit 2.1.48, S13 (Windows): a file being read made its save fail, and a read during a save looked like «no
    # file». Before the retries this loop lost dozens of writes and reads.
    import threading

    import json_store

    path = tmp_path / "Налаштування" / "settings.json"
    json_store.write_json_atomic(path, {"n": 0})
    stop, failed_writes, empty_reads, reads = threading.Event(), [], [], []

    def reader():
        while not stop.is_set():
            value = json_store.read_json_dict(path)
            reads.append(1)
            if "n" not in value:
                empty_reads.append(value)

    threads = [threading.Thread(target=reader) for _ in range(3)]
    for thread in threads:
        thread.start()
    try:
        for n in range(1, 400):
            try:
                json_store.write_json_atomic(path, {"n": n})
            except OSError as error:
                failed_writes.append(error)
    finally:
        stop.set()
        for thread in threads:
            thread.join(10)
    assert reads and json_store.read_json_dict(path) == {"n": 399}
    assert failed_writes == [] and empty_reads == []


def test_a_file_that_stays_locked_still_fails_or_gives_the_default_quickly(tmp_path, monkeypatch):
    import json_store

    path = tmp_path / "settings.json"
    json_store.write_json_atomic(path, {"n": 1})
    calls = []

    def locked(*a, **k):
        calls.append(1)
        raise PermissionError(13, "in use")

    monkeypatch.setattr(json_store.os, "replace", locked)
    try:
        json_store.write_json_atomic(path, {"n": 2})
    except PermissionError:
        pass
    else:
        raise AssertionError("a save that could not be made is never reported as made")
    assert len(calls) == json_store.RETRIES + 1
    monkeypatch.setattr(json_store.Path, "read_text", locked)
    assert json_store.read_json(path, "default") == "default"
