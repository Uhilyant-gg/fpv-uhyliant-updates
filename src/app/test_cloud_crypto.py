import pytest

import cloud_crypto as cc

EMAIL = "pilot@example.com"


def test_the_password_gives_two_independent_keys_and_the_salt_matters():
    salt = cc.new_salt()
    auth, wrap_key = cc.derive("correct horse battery", salt)  # the real cost, once
    assert len(auth) == 64 and len(wrap_key) == 32 and bytes.fromhex(auth) != wrap_key
    assert cc.derive("correct horse battery", salt) == (auth, wrap_key)
    assert cc.derive("correct horse battery", cc.new_salt())[0] != auth
    assert cc.SCRYPT_N >= 2**17


def test_a_box_opens_only_with_its_key_its_account_and_unchanged():
    key, data = cc.new_data_key(), {"позивний": "Сокіл", "n": 1}
    box = cc.seal(key, data, EMAIL)
    assert cc.open_sealed(key, box, EMAIL) == data
    changed = box[:-6] + ("A" if box[-6] != "A" else "B") + box[-5:]
    for bad_key, text, email in ((cc.new_data_key(), box, EMAIL), (key, box, "x@example.com"), (key, changed, EMAIL)):
        with pytest.raises(cc.CloudCryptoError):
            cc.open_sealed(bad_key, text, email)
    # A wrapped key is not a data box.
    with pytest.raises(cc.CloudCryptoError):
        cc.open_sealed(key, cc.wrap(key, key, EMAIL), EMAIL)


def test_the_recovery_code_is_typed_any_way():
    code = cc.new_recovery_code()
    assert len(code) == 29 and code.count("-") == 5
    assert cc.recovery_key(code.lower().replace("-", " "), EMAIL) == cc.recovery_key(code, EMAIL)
    for bad in ("", code[:-1], code + "A", "0" * 24):
        with pytest.raises(cc.CloudCryptoError):
            cc.recovery_key(bad, EMAIL)
