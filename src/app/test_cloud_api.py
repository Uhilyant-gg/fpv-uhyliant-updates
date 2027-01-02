"""cloud_api against the real worker on this PC (conftest.local_cloud): no Cloudflare, no Brevo."""

import json
import socket
import threading

import pytest

import cloud_api

EMAIL = "pilot@example.com"
PASSWORD = "very secret words"


def new_account(client, cloud, email=EMAIL, password=PASSWORD):
    client.signup(email)
    return client.register(email, cloud.mail_code(), password)


def test_register_sign_in_and_exchange(local_cloud):
    client = cloud_api.CloudClient(local_cloud.url)
    with pytest.raises(cloud_api.CloudError) as unconfirmed:
        client.register(EMAIL, "AAAAAAAA", PASSWORD)
    assert unconfirmed.value.code == "code", "no account without the letter's code"
    session = new_account(client, local_cloud)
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
        (lambda: client.signup(EMAIL), "exists"),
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
    session = new_account(client, local_cloud)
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
    session = new_account(client, local_cloud)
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
    session = new_account(client, local_cloud)
    client.push(session, 0, {"a": 1})
    with pytest.raises(cloud_api.CloudError) as wrong:
        client.change_password(session, "not this one", "another long one")
    assert wrong.value.code == "auth", "a new password needs the one until now"
    changed = client.change_password(session, PASSWORD, "another long one", keep="")
    assert changed.groups == [], "it is in no group"
    assert client.pull(changed) == (1, {"a": 1})
    with pytest.raises(cloud_api.CloudError):
        client.login(EMAIL, PASSWORD)


def test_an_answer_carries_the_clouds_own_clock(local_cloud):
    import time

    client = cloud_api.CloudClient(local_cloud.url)
    assert client.clock is None
    with pytest.raises(cloud_api.CloudError):
        client.login(EMAIL, "nobody has this one")
    assert abs(client.clock - time.time()) < 60
    assert cloud_api._date({}) is None and cloud_api._date({"Date": "soon"}) is None


def test_no_answer_is_offline():
    client = cloud_api.CloudClient("http://127.0.0.1:1")
    with pytest.raises(cloud_api.Offline) as nothing:
        client.login(EMAIL, PASSWORD)
    assert not nothing.value.sent, "surely nothing reached the cloud"


def test_a_lost_answer_is_not_the_same_as_no_connection():
    """The request went out and the connection ended without an answer: the cloud may have done what it asked."""
    server = socket.create_server(("127.0.0.1", 0))

    def swallow():
        connection, _ = server.accept()
        with connection:
            got = b""
            while b"authKey" not in got:
                got += connection.recv(65536)

    thread = threading.Thread(target=swallow, daemon=True)
    thread.start()
    client = cloud_api.CloudClient("http://127.0.0.1:%d" % server.getsockname()[1])
    with pytest.raises(cloud_api.Offline) as lost:
        client.login(EMAIL, PASSWORD)
    thread.join(5)
    server.close()
    assert lost.value.sent


def test_the_station_says_its_api_version_and_an_old_one_is_told_to_update(local_cloud, monkeypatch):
    client = cloud_api.CloudClient(local_cloud.url)
    new_account(client, local_cloud)
    monkeypatch.setattr(cloud_api, "API", 1)
    with pytest.raises(cloud_api.CloudError) as old:
        client.login(EMAIL, PASSWORD)
    assert old.value.code == "update"
    monkeypatch.setattr(cloud_api, "API", 2)  # the one before is still served (stations up to 2.1.48)
    assert client.login(EMAIL, PASSWORD).email == EMAIL


def test_an_answer_cut_in_the_middle_is_a_lost_one(monkeypatch):
    def cut(*a, **k):
        raise cloud_api.http_client.IncompleteRead(b"{")

    monkeypatch.setattr(cloud_api.urllib.request, "urlopen", cut)
    with pytest.raises(cloud_api.Offline) as lost:
        cloud_api.http("GET", "http://127.0.0.1:1")
    assert lost.value.sent
