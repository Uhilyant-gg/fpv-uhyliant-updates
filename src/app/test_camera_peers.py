"""The stations a camera lets in (camera_peers): what is wanted, what differs, the one command."""

import camera_peers
import pytest
from group_server import wg_node


def key(n):
    return (chr(ord('A') + n) * 43) + '='


def ssh(n):
    return 'ssh-ed25519 ' + 'AAAAC3NzaC1lZDI1NTE5AAAAI' + chr(ord('a') + n) * 43


def station(n, **more):
    return dict(
        {'node': wg_node(key(n)), 'wgKey': key(n), 'ssh': ssh(n), 'meet': f'{n:032x}', 'address': f'10.64.0.{n + 2}'},
        **more,
    )


def own(n):
    return {
        'node': wg_node(key(n)),
        'key': key(n),
        'ssh': ssh(n) + ' uhyliant-station',
        'box': f'{n:032x}',
        'address': f'10.64.0.{n + 2}',
    }


def test_what_the_camera_says_is_read():
    status = camera_peers.parse_status('pub=x\napi=2\nbox=' + 'a' * 32 + '\npending=yes\nflying=no\nstate=up\n')
    assert status == {'api': 2, 'box': 'a' * 32, 'pending': True, 'flying': False}
    assert camera_peers.parse_status('pub=x\nstate=up\n')['api'] == 0, 'a firmware before the direct tunnels'
    assert camera_peers.parse_status('api=2\nflying=unsaved\n')['flying']
    peers = camera_peers.parse_peers(
        f'peer={key(2)} allowed=10.64.0.4/32 meet={"2" * 32} endpoint=- handshake=-1\n'
        f'peer={key(1)} allowed=10.64.0.3/32 meet=- endpoint=1.2.3.4:5 handshake=4\nrubbish\n'
    )
    assert peers == [(key(1), '10.64.0.3', ''), (key(2), '10.64.0.4', '2' * 32)]


def test_the_list_is_the_cloud_s_and_a_station_outside_it_writes_nothing():
    access = {'stations': [station(1), station(2)], 'hub': {'node': wg_node(key(9)), 'ssh': ssh(9)}}
    want = camera_peers.wanted(access, own(1), hub_pc=False)
    assert want['peers'] == sorted((key(n), f'10.64.0.{n + 2}', f'{n:032x}') for n in (1, 2))
    assert want['keys'] == [f'{ssh(n)} uh-{wg_node(key(n))}' for n in (1, 2, 9)], 'the group server logs in too'
    assert camera_peers.wanted(access, own(3), hub_pc=False) is None, 'not in the list: nothing is written'
    # a line the cloud gave wrong is left out, never written
    bad = {'stations': [station(1), station(2, address='192.168.1.5'), station(4, wgKey='short')]}
    assert [p[0] for p in camera_peers.wanted(bad, own(1), hub_pc=False)['peers']] == [key(1)]


def test_the_group_server_s_pc_is_never_a_station_line():
    access = {'stations': [station(1)], 'hub': None}
    want = camera_peers.wanted(access, own(9), hub_pc=True)
    assert [p[0] for p in want['peers']] == [key(1)], 'its key is the hub\'s peer on the camera already'
    assert want['keys'][-1] == f'{ssh(9)} uh-{wg_node(key(9))}', 'its own login is never left out'


def test_a_camera_in_no_group_keeps_what_it_has():
    had = [(key(5), '10.64.0.7', '')]
    want = camera_peers.alone(had, own(1))
    assert want == {'peers': sorted(had + [(key(1), '10.64.0.3', f'{1:032x}')]), 'keys': []}
    assert camera_peers.added(want, had) == [key(1)]


def test_nothing_differs_nothing_is_written():
    access = {'stations': [station(1), station(2)]}
    want = camera_peers.wanted(access, own(1), hub_pc=False)
    keys_now = ''.join(line + '\n' for line in want['keys'])
    config = camera_peers.with_direct_address('address=10.47.0.9/16\nhub_key=x\n', '10.72.0.9')
    assert config.endswith('address=10.72.0.9/32\n') and config.count('address=10.72') == 1
    assert camera_peers.with_direct_address(config, '10.72.0.9') == config
    assert not camera_peers.differs(want, list(want['peers']), keys_now, config, config)
    assert camera_peers.differs(want, want['peers'][:1], keys_now, config, config), 'a station is missing'
    assert camera_peers.differs(want, list(want['peers']), keys_now, config, 'address=10.47.0.9/16\nhub_key=x\n')
    unnamed = ''.join(' '.join(line.split()[:2]) + ' uhyliant-station\n' for line in want['keys'])
    assert camera_peers.differs(want, list(want['peers']), unnamed, config, config), 'keys without the stations\' names'
    # the hub's part is compared and written with the camera's direct address kept
    assert camera_peers.keep_direct('address=10.47.0.9/16\nhub_key=y\n', config) == (
        'address=10.47.0.9/16\nhub_key=y\naddress=10.72.0.9/32\n'
    )
    assert camera_peers.keep_direct('address=10.47.0.9/16\n', 'address=10.47.0.9/16\n') == 'address=10.47.0.9/16\n'


def test_the_command_is_one_and_refuses_what_is_not_a_list():
    want = camera_peers.wanted({'stations': [station(1)]}, own(1), hub_pc=False)
    command = camera_peers.apply_command('address=10.47.0.9/16\n', want, wg_node(key(1)), 'f' * 32)
    assert (
        command.endswith('| /usr/bin/uhwg apply')
        and f'by={wg_node(key(1))}' in command
        and 'word=' + 'f' * 32 in command
    )
    assert f'peer={key(1)} 10.64.0.3/32 {1:032x} -' in command and f'sshkey={ssh(1)} uh-' in command
    with pytest.raises(ValueError):
        camera_peers.apply_command("address='x'\n", want, wg_node(key(1)))
    with pytest.raises(ValueError):
        camera_peers.apply_command('', want, 'not-a-node')
    assert camera_peers.kept_command(wg_node(key(1))) == f'/usr/bin/uhwg kept {wg_node(key(1))}'


def test_direct_mode_waits_for_every_station_that_was_on_lately():
    now = 20000 * 86400
    old = {'node': 'a' * 10, 'wgKey': key(3), 'at': now - 3 * 86400}
    group = {'members': [{'stations': [station(1, seen=20000), old]}], 'hub': {'node': 'c' * 10, 'ssh': ssh(9)}}
    assert not camera_peers.direct_ready(group, now), 'a station on 3 days ago does not know it'
    old['at'] = now - 15 * 86400
    assert camera_peers.direct_ready(group, now), 'silent for more than 14 days: not waited for'
    old['seen'] = 20000
    assert not camera_peers.direct_ready(group, now)
    group['members'][0]['stations'][1] = {'node': 'c' * 10, 'wgKey': key(4), 'seen': 20000}
    assert camera_peers.direct_ready(group, now), 'the group server\'s own PC is not asked'
    assert not camera_peers.direct_ready({'members': [{'stations': []}]}, now)
    del group['hub']['ssh']
    assert not camera_peers.direct_ready(group, now), 'the group server\'s PC is older: its login would go'
