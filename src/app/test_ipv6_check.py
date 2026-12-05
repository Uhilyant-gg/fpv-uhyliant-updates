"""«IPv6» in «Зв’язок»: whether the PC and the camera have IPv6 and a direct path works (only shows)."""

import socket

import ipv6_check as v6
import pytest


class FakeSocket:
    def __init__(self, address):
        self.address = address

    def __call__(self, family, kind):
        assert family == socket.AF_INET6 and kind == socket.SOCK_DGRAM
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def connect(self, target):
        if self.address is None:
            raise OSError('no IPv6 route')

    def getsockname(self):
        return (self.address, 0, 0, 0)


class Connect:
    def __init__(self, open_hosts):
        self.open, self.tried = set(open_hosts), []

    def __call__(self, target, timeout):
        self.tried.append(target)
        if target[0] not in self.open:
            raise OSError('closed')
        return FakeSocket('x')


@pytest.mark.parametrize(
    'address, expected',
    [
        ('2a0d:3344:1:2::5', True),
        ('fe80::1%12', False),
        ('fd12::1', False),
        ('::1', False),
        ('::ffff:1.2.3.4', False),
        ('x', False),
    ],
)
def test_only_public_addresses_count(address, expected):
    assert v6.is_global(address) is expected


def test_direct_path_works():
    connect = Connect({'2606:4700:4700::1111', '2a0d:3344:1:2::5'})
    r = v6.check(['2a0d:3344:1:2::5'], connect=connect, make_socket=FakeSocket('2a02:2378:1::7'))
    assert r['state'] == 'ready' and r['text'] == 'є на ПК і на камері · прямий шлях працює'
    assert ('2a0d:3344:1:2::5', 554) in connect.tried


def test_direct_path_closed_by_the_router_or_operator():
    connect = Connect({'2606:4700:4700::1111'})
    r = v6.check(['2a0d:3344:1:2::5'], connect=connect, make_socket=FakeSocket('2a02:2378:1::7'))
    assert r['state'] == 'attention' and 'закритий' in r['text']


def test_no_ipv6_on_the_pc_and_the_camera_not_read_yet():
    r = v6.check(None, connect=Connect(set()), make_socket=FakeSocket(None))
    assert r['state'] == 'none' and r['text'] == 'на ПК немає · камеру ще не перевірено'
    r = v6.check(['fe80::1'], connect=Connect(set()), make_socket=FakeSocket('fe80::2'))
    assert r['text'] == 'на ПК немає · у камери немає', 'link-local addresses are not IPv6 from the provider'


def test_pc_address_without_internet():
    r = v6.check([], connect=Connect(set()), make_socket=FakeSocket('2a02:2378:1::7'))
    assert r['text'] == 'на ПК є, але інтернету через нього немає · у камери немає'
