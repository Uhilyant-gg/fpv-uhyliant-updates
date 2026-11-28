from local_path import local_path


def test_plain_paths_and_urls_on_this_system(tmp_path):
    assert local_path(str(tmp_path)) == str(tmp_path)
    assert local_path("file://" + str(tmp_path)) == str(tmp_path)
    assert local_path("") == ""


def test_windows_spellings_become_one_path():
    expected = "C:\\Users\\pilot\\Записи"
    for value in (
        "file:///C:/Users/pilot/%D0%97%D0%B0%D0%BF%D0%B8%D1%81%D0%B8",
        "file://C:\\Users\\pilot\\Записи",
        "C:/Users/pilot/Записи",
        "/C:/Users/pilot/Записи",
        expected,
    ):
        assert local_path(value, windows=True) == expected, value
