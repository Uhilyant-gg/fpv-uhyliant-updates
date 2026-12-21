"""cloud_api against the real worker on this PC (conftest.local_cloud): no Cloudflare, no Brevo."""

import json

import pytest

import cloud_api

EMAIL = "pilot@example.com"
PASSWORD = "very secret words"


def test_register_sign_in_and_exchange(local_cloud):
    client = cloud_api.CloudClient(local_cloud.url)
    session = client.register(EMAIL, PASSWORD)
    assert client.pull(session) == (0, None)
    assert client.push(session, 0, {"a": 1}) == 1
    other = client.login(EMAIL, PASSWORD)
    assert client.pull(other) == (1, {"a": 1})
    assert client.pull(other, since=1) == (1, None)
    with pytest.raises(cloud_api.CloudError) as stale:
        client.push(other, 0, {"a": 2})
    assert stale.value.code == "conflict"
    for call, expected in (
        (lambda: client.login(EMAIL, "another password"), "auth"),
        (lambda: client.register(EMAIL, PASSWORD), "exists"),
    ):
        with pytest.raises(cloud_api.CloudError) as error:
            call()
        assert error.value.code == expected


def test_the_password_never_leaves_the_data_goes_as_plain_json(local_cloud):
    sent = []

    def recording(method, url, body=None, token=""):
        sent.append(json.dumps(body, ensure_ascii=False))
        return cloud_api.http(method, url, body, token)

    client = cloud_api.CloudClient(local_cloud.url, transport=recording)
    session = client.register(EMAIL, PASSWORD)
    client.push(session, 0, {"camera": "cam-password-123"})
    client.login(EMAIL, PASSWORD)
    everything = "".join(sent)
    assert PASSWORD not in everything
    assert '"camera": "cam-password-123"' in everything  # scheme «Б»: the owner chose readable data in the cloud
    assert session.token not in repr(session)


def test_the_auth_key_is_slow_salted_and_fixed():
    salt = cloud_api.new_salt()
    key = cloud_api.auth_key("correct horse battery", salt)  # the real cost, once
    assert len(key) == 64 and key == cloud_api.auth_key("correct horse battery", salt)
    assert cloud_api.auth_key("correct horse battery", cloud_api.new_salt()) != key
    assert cloud_api.SCRYPT_N >= 2**17
    with pytest.raises(ValueError):
        cloud_api.auth_key("x", b"short")


def test_a_new_password_by_letter_keeps_the_data(local_cloud):
    client = cloud_api.CloudClient(local_cloud.url)
    session = client.register(EMAIL, PASSWORD)
    client.push(session, 0, {"a": 1})

    client.forgot(EMAIL)
    letter = local_cloud.mail_code()
    with pytest.raises(cloud_api.CloudError) as wrong:
        client.reset(EMAIL, "AAAAAAAA", "new password 1")
    assert wrong.value.code == "code"
    new = client.reset(EMAIL, letter, "new password 1")
    assert client.pull(new) == (1, {"a": 1})
    with pytest.raises(cloud_api.CloudError) as old:
        client.pull(session)
    assert old.value.code == "session"
    assert client.pull(client.login(EMAIL, "new password 1")) == (1, {"a": 1})


def test_changing_the_password_keeps_the_data(local_cloud):
    client = cloud_api.CloudClient(local_cloud.url)
    session = client.register(EMAIL, PASSWORD)
    client.push(session, 0, {"a": 1})
    changed = client.change_password(session, "another long one")
    assert client.pull(changed) == (1, {"a": 1})
    with pytest.raises(cloud_api.CloudError):
        client.login(EMAIL, PASSWORD)


def test_no_answer_is_offline():
    client = cloud_api.CloudClient("http://127.0.0.1:1")
    with pytest.raises(cloud_api.Offline):
        client.login(EMAIL, PASSWORD)
