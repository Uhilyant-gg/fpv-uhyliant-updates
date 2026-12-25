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
    assert status == {'api': 2, 'box': 'a' * 32, 'pending': True, 'flying': False, 'renew': False, 'looked': -1}
    said = camera_peers.parse_status('api=2\nrenew=yes\nlooked=17\nbound=yes\n')
    assert said['renew'] and said['looked'] == 17
    assert camera_peers.parse_status('api=2\nlooked=soon\n')['looked'] == -1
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


# --- which logins a list carries (review 3) ----------------------------------------------------------------------------
def line(n, name):
    return f'{ssh(n)} {name}'


def test_a_list_only_adds_logins_until_the_group_is_whole_and_the_writer_s_own_key_is_there():
    me, mate, old = wg_node(key(1)), wg_node(key(2)), 'uhyliant-station'
    want = [line(1, f'uh-{me}'), line(2, f'uh-{mate}')]
    held = line(7, old) + '\n'  # a key with no station's name: a PC that is not updated logs in with it
    add = want + [line(7, old)]
    # the group is not whole: nothing is dropped, whoever writes
    assert camera_peers.keys_to_write(want, held + want[0] + '\n', held + want[0] + '\n', want[0], whole=False) == add
    # whole, but the writer's own named key is not on the camera yet: its first list only adds
    assert camera_peers.keys_to_write(want, held, held, want[0], whole=True) == add
    # … not in what may log in (authorized_keys) either: the same
    assert camera_peers.keys_to_write(want, held + want[0] + '\n', held, want[0], whole=True) == add
    # … under another PC's name: it is not this station's own line
    other = line(1, f'uh-{mate}') + '\n'
    assert camera_peers.keys_to_write(want, held + other, held + other, want[0], whole=True) == add
    # whole and its own key there: now the line with no name goes
    there = held + want[0] + '\n'
    assert camera_peers.keys_to_write(want, there, there, want[0], whole=True) == want
    # nothing more on the camera: the list as it is
    assert camera_peers.keys_to_write(want, want[0] + '\n', '', want[0], whole=False) == want
    # a key the list names anew (the account's key, now under the cloud's name) is not written twice
    renamed = want + [line(7, 'uh-0123456789')]
    assert camera_peers.keys_to_write(renamed, held, held, want[0], whole=False) == renamed


def test_the_group_server_s_line_is_written_under_its_own_name_also_when_its_key_is_somebody_s_already():
    """Two PCs of one account once had one key: the server's own name must still be in what it writes."""
    twin = station(1, ssh=ssh(9))  # a member PC with the same key as the server's PC
    want = camera_peers.wanted({'stations': [twin], 'hub': None}, own(9), hub_pc=True)
    assert f'{ssh(9)} uh-{wg_node(key(9))}' in want['keys'] and f'{ssh(9)} uh-{wg_node(key(1))}' in want['keys']


def test_the_way_back_of_the_camera_s_own_account_is_in_the_list():
    access = {'stations': [station(1)], 'hub': None, 'own': [line(5, 'uh-0123456789'), 'rubbish', line(5, 'uh-x y')]}
    want = camera_peers.wanted(access, own(1), hub_pc=False)
    assert want['keys'][-1] == line(5, 'uh-0123456789') and len(want['keys']) == 2


def test_a_named_key_the_list_does_not_want_never_stays():
    """A PC that left the group, or an account key from before: its line bears a name the cloud gave, and a list that
    does not want it drops it, whole group or not (a camera with no internet would keep it for ever otherwise)."""
    me = wg_node(key(1))
    want = [line(1, f'uh-{me}')]
    left, no_name = line(3, 'uh-' + 'a' * 10), line(7, 'uhyliant-station')
    held = f'{left}\n{no_name}\n'
    assert camera_peers.keys_to_write(want, held, held, want[0], whole=False) == want + [no_name]
