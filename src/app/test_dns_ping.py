from dns_ping import measure, summary


def test_best_of_tries_and_no_answer():
    answers = {"a": iter([30.4, None, 22.6]), "b": iter([None, None, None])}
    res = measure(servers=(("A", "a"), ("B", "b")), ping=lambda host: next(answers[host]))
    assert res[0]["ms"] == 23 and res[0]["answered"] == 2
    assert res[1]["ms"] is None and res[1]["answered"] == 0
    assert summary(res) == "Інтернет є, але не всі сервери відповідають · найкраще 23 мс"


def test_summary_words():
    assert summary([]) == ""
    assert summary([{"ms": None}]).startswith("Інтернету немає")
    assert summary([{"ms": 20}, {"ms": 30}]) == "Інтернет працює · найкраще 20 мс"
    assert summary([{"ms": 220}]) == "Інтернет є, але повільний · найкраще 220 мс"
