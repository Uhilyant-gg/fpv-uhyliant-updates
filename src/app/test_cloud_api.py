"""cloud_api against the real worker on this PC (conftest.local_cloud): no Cloudflare, no Brevo."""

import json

import pytest

import cloud_api

EMAIL = "pilot@example.com"
PASSWORD = "very secret words"


def test_register_sign_in_and_exchange(local_cloud):
    client = cloud_api.CloudClient(local_cloud.url)
    session, code = client.register(EMAIL, PASSWORD)
    assert client.pull(session) == (0, None)
    assert client.push(session, 0, {"a": 1}) == 1
    other = client.login(EMAIL, PASSWORD)
    assert other.data_key == session.data_key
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


def test_the_password_and_the_keys_never_leave(local_cloud):
    sent = []

    def recording(method, url, body=None, token=""):
        sent.append(json.dumps(body))
        return cloud_api.http(method, url, body, token)

    client = cloud_api.CloudClient(local_cloud.url, transport=recording)
    session, code = client.register(EMAIL, PASSWORD)
    client.push(session, 0, {"camera": "cam-password-123"})
    client.login(EMAIL, PASSWORD)
    everything = "".join(sent)
    for secret in (PASSWORD, code, code.replace("-", ""), session.data_key.hex(), "cam-password-123"):
        assert secret not in everything
    assert session.token not in repr(session)


def test_a_new_password_by_letter(local_cloud):
    client = cloud_api.CloudClient(local_cloud.url)
    session, code = client.register(EMAIL, PASSWORD)
    client.push(session, 0, {"a": 1})

    client.forgot(EMAIL)
    letter = local_cloud.mail_code()
    with pytest.raises(cloud_api.CloudError) as wrong:
        client.reset(EMAIL, letter, "new password 1", "2222-2222-2222-2222-2222-2222")
    assert wrong.value.code == "recovery"
    new, shown = client.reset(EMAIL, letter, "new password 1", code)
    assert shown == "" and client.pull(new) == (1, {"a": 1})
    with pytest.raises(cloud_api.CloudError) as old:
        client.pull(session)
    assert old.value.code == "session"

    # Without the recovery code: signed in, the old data gone, a new code.
    client.forgot(EMAIL)
    empty, fresh = client.reset(EMAIL, local_cloud.mail_code(), "new password 2")
    assert fresh and fresh != code
    assert client.pull(empty) == (2, None)
    assert client.login(EMAIL, "new password 2").data_key == empty.data_key


def test_changing_the_password_keeps_the_data_and_the_code(local_cloud):
    client = cloud_api.CloudClient(local_cloud.url)
    session, code = client.register(EMAIL, PASSWORD)
    client.push(session, 0, {"a": 1})
    changed = client.change_password(session, "another long one")
    assert client.pull(changed) == (1, {"a": 1})
    client.forgot(EMAIL)
    again, shown = client.reset(EMAIL, local_cloud.mail_code(), "third password", code)
    assert shown == "" and again.data_key == session.data_key


def test_no_answer_is_offline():
    client = cloud_api.CloudClient("http://127.0.0.1:1")
    with pytest.raises(cloud_api.Offline):
        client.login(EMAIL, PASSWORD)
