import pytest

import invite_code


def test_round_trip_and_tolerant_typing():
    code = invite_code.make('8056c2e21c000001', 'K3M9QP')
    assert len(code) == 23 and code.count('-') == 3
    assert invite_code.parse(code) == ('8056c2e21c000001', 'K3M9QP')
    assert invite_code.parse(' ' + code.lower().replace('-', ' ') + ' ') == ('8056c2e21c000001', 'K3M9QP')


def test_a_typo_is_caught():
    code = invite_code.make('ffffffffffffffff', invite_code.new_secret())
    wrong = code[:3] + ('A' if code[3] != 'A' else 'B') + code[4:]
    with pytest.raises(ValueError):
        invite_code.parse(wrong)
    with pytest.raises(ValueError):
        invite_code.parse('ABC')
