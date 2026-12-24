"""The station's own code, the camera's real scripts and the real cloud service, together (plan «прямі тунелі», the
bench step done as tests).

* the station: ``camera_prepare._peers_step`` with the real ``cloud_cameras.access_for`` and ``cloud_groups``;
* the camera: ``uhwg`` and ``uhkeys`` of fpv-uhyliant-firmware as they are, run by the camera's shell (BusyBox in CI),
  every command the station sends executed for real; only the kernel's WireGuard, ``ip`` and the network are the
  firmware tests' own stand-ins;
* the cloud: tools/meet_worker on this PC (conftest.local_cloud); the camera looks into it with curl itself.

The firmware comes from ``UH_FIRMWARE_DIR`` (CI checks out the ref of tools/ci/firmware_ref.txt and runs this file in a
step of its own, under sh and under BusyBox, where a skip is a failure: ``-p no_skip``). Linux only: the camera's scripts
need a POSIX shell and /proc.
"""

import importlib.util
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import camera_peers
import cloud_api
import direct_address
import meet
import pytest
from camera_agent_wire import STATION_NOTE
from cloud_groups import GroupClient, taken_lines
from PySide6.QtCore import QCoreApplication
from test_camera_prepare import Passwords, make
from test_cloud_api import new_account
from test_cloud_cameras import NODES, WG, Side, camera, mac

WHY = 'the camera\'s real scripts need Linux, sh, curl and the firmware (UH_FIRMWARE_DIR)'
HUB, MATE = NODES['owner'], NODES['pilot']  # the group server's PC (the hub's end on a camera) and the one member PC
SECRET = {'owner': '1' * 48, 'pilot': '2' * 48}  # each PC's mailbox secret
SSH = {who: 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI' + letter * 43 for who, letter in (('owner', 'A'), ('pilot', 'B'))}


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QCoreApplication.instance() or QCoreApplication([])


def firmware():
    """tools/test_uhwg.py of the firmware (its stand-ins for wg and ip, the scripts' paths)."""
    folder = os.environ.get('UH_FIRMWARE_DIR', '')
    script = Path(folder) / 'tools' / 'test_uhwg.py' if folder else None
    ready = script is not None and script.exists() and Path('/proc/uptime').exists()
    if not (ready and shutil.which('sh') and shutil.which('curl') and shutil.which('node')):
        pytest.skip(WHY)
    spec = importlib.util.spec_from_file_location('firmware_test_uhwg', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RealCamera:
    """A camera's file system in a folder, its real uhwg and uhkeys, and a clock the test moves."""

    def __init__(self, fw, folder, cloud_url):
        self.fw, self.root = fw, folder
        for name in ('etc/uhyliant', 'etc/dropbear', 'var/run', 'sys/class/net', 'bin', 'tmp'):
            (folder / name).mkdir(parents=True, exist_ok=True)
        stubs = {'wg': fw.WG_STUB, 'ip': fw.IP_STUB, 'logger': '#!/bin/sh\n', 'modprobe': '#!/bin/sh\n'}
        stubs.update(arping=fw.ARPING_STUB, udhcpc=fw.UDHCPC_STUB)
        for name, text in stubs.items():
            (folder / 'bin' / name).write_text(text, newline='\n')
            (folder / 'bin' / name).chmod(0o755)
        # two open SSH sessions beside the listener (uhkeys hangup: UH_PIDOF, UH_KILL)
        (folder / 'var/run/dropbear.pid').write_text('100\n')
        (folder / 'bin/pids').write_text('#!/bin/sh\necho 100 200 201\n', newline='\n')
        (folder / 'bin/hang').write_text(f'#!/bin/sh\necho "$1" >>"{folder}/closed"\n', newline='\n')
        for name in ('pids', 'hang'):
            (folder / 'bin' / name).chmod(0o755)
        (folder / 'etc/uhyliant/wg.key').write_text('private\n')
        (folder / 'boot_id').write_text('boot-1\n')
        self.sh = os.environ.get('UHWG_SH', 'sh').split()
        self.clock = int(float(Path('/proc/uptime').read_text().split()[0]))
        self.lost = []  # commands that do not arrive (the station's session went): substrings
        self.ran = []
        config = ['address=10.47.1.0/16', 'allowed=10.47.0.0/16', f'hub_key={WG["owner"]}', 'endpoint=192.0.2.1:51847']
        config += ['keepalive=15', 'listen=51848', f'meet={cloud_url}', f'meet_hub={"a" * 32}']
        assert self.uhwg('set', stdin='\n'.join(config) + '\n').returncode == 0
        self.uhwg('up')
        self.made = self.remade()

    def env(self):
        (self.root / 'clock').write_text(f'{self.clock}\n')
        env = dict(os.environ, UHWG_ROOT=str(self.root), UH_ROOT=str(self.root), UHWG_BOOT=str(self.root / 'boot_id'))
        env['PATH'] = f'{self.root / "bin"}{os.pathsep}{os.environ["PATH"]}'
        env['UHWG_KEYS'] = f'{" ".join(self.sh)} {self.fw.UHKEYS}'
        env['UHWG_CLOCK'] = str(self.root / 'clock')
        env['UH_PIDOF'], env['UH_KILL'] = str(self.root / 'bin/pids'), str(self.root / 'bin/hang')
        return env

    def closed(self):
        """The SSH sessions the camera closed (their process numbers)."""
        try:
            return sorted(set((self.root / 'closed').read_text().split()))
        except OSError:
            return []

    def alive(self, key):
        """That station's bytes come through its tunnel end now (the stand-in kernel's counter)."""
        self.bytes = getattr(self, 'bytes', 1000) + 100
        (self.root / 'strx').write_text(f'{key} {self.bytes}\n')

    def uhwg(self, *args, stdin=''):
        command = [*self.sh, str(self.fw.UHWG), *args]
        return subprocess.run(command, input=stdin, capture_output=True, text=True, env=self.env(), timeout=60)

    def run(self, command):
        """What the station sends over SSH, executed as it is; only the camera's paths point into the folder."""
        self.ran.append(command)
        if any(part in command for part in self.lost):
            return 255, ''
        mapped = command.replace(camera_peers.UHWG, f'{" ".join(self.sh)} {self.fw.UHWG}')
        mapped = mapped.replace('/etc/uhyliant/', f'{self.root}/etc/uhyliant/').replace(
            STATION_NOTE, f'{self.root}{STATION_NOTE}'
        )
        done = subprocess.run([*self.sh, '-c', mapped], capture_output=True, text=True, env=self.env(), timeout=60)
        return done.returncode, done.stdout

    def session(self):
        return SimpleNamespace(run=self.run)

    def turn(self, seconds=1):
        """The camera's own watch, a turn a second."""
        for _ in range(seconds):
            self.clock += 1
            self.fc()
            self.uhwg('watch-turn')

    def jump(self, seconds):
        self.clock += seconds
        self.turn()

    armed = None  # what the flight controller says through the agent: None = no agent yet

    def fc(self):
        note = self.root / 'tmp/uhagent.armed'
        if self.armed is None:
            note.unlink(missing_ok=True)
        else:
            note.write_text(f'armed={int(self.armed)}\nat={self.clock}\n')

    def look(self):
        """The camera asks the cloud now and takes the answer."""
        self.fc()
        self.uhwg('look')
        self.turn(2)

    def status(self):
        return dict(x.split('=', 1) for x in self.uhwg('status').stdout.splitlines() if '=' in x and ' ' not in x)

    def peers(self):
        """The stations' tunnel ends in the (stand-in) kernel."""
        try:
            lines = (self.root / 'wgstate/peers').read_text().splitlines()
        except OSError:
            return set()
        return {x.split()[0] for x in lines if x.split() and x.split()[0] != WG['owner']}

    def logins(self):
        """Whose SSH keys may log in, by the names on them."""
        try:
            text = (self.root / 'etc/dropbear/authorized_keys').read_text()
        except OSError:
            text = (self.root / 'etc/uhyliant/station_keys').read_text()
        return sorted(x.split()[2][3:] for x in text.splitlines() if len(x.split()) > 2)

    def remade(self):
        """How many times the link was taken down and made anew (since the camera started, once ``made`` is set)."""
        log = self.root / 'linkdel.log'
        return (len(log.read_text().split()) if log.exists() else 0) - getattr(self, 'made', 0)


class Tunnel:
    """wireguard_hub.WireGuardHub as camera_prepare uses it (Windows' WireGuard is not here), for one PC."""

    def __init__(self, who):
        self.who, self.direct = who, []

    def own_key(self):
        return WG[self.who]

    def direct_address(self):
        return direct_address.address(WG[self.who], 'station')

    def direct_box(self):
        return meet.hub_id_for(WG[self.who], SECRET[self.who])

    def member_now(self):
        return self.who != 'owner'

    def direct_own_n(self, n):
        return n == 0

    def direct_camera(self, camera_id, camera_key, box=None, n=None):
        self.direct.append((camera_key, box))
        return direct_address.address(camera_key, 'camera', n or 0)


class Keys(Passwords):
    def __init__(self, who):
        super().__init__()
        self.ssh_key = SimpleNamespace(public_line=lambda: SSH[who] + ' uhyliant-station')


class Pc:
    """One PC of the group: its copy of the group (cloud_groups), its cameras (cloud_cameras), its preparation."""

    def __init__(self, world, who, folder):
        self.who = who
        self.side = Side(world.url, who, world.sessions[who], world.gid, folder)
        # which PC it is, as the world's fixture said it to the group (the helper's own default is another secret)
        said = {'node': NODES[who], 'wgKey': WG[who], 'name': 'Ноут', 'v': '2.2.0', 'ssh': SSH[who]}
        self.side.group.this_station = lambda: dict(said, meet=meet.hub_id_for(WG[who], SECRET[who]))
        self.side.group.proof = lambda: f'{NODES[who]}.{SECRET[who]}'
        mine = who == 'owner'
        self.side.items = [camera('c1', mac(1), 'Ніс', **({} if mine else {'identity': {'groupAddedBy': 'x'}}))]
        self.tunnel = Tunnel(who)
        self.prep, self.devices = make(
            SimpleNamespace(shell=None),
            passwords=Keys(who),
            wireguard=self.tunnel,
            access=self.side.cameras.access_for,
            access_sig=self.side.cameras.access_sig,
        )
        self.side.look()

    def write(self, real_camera):
        """One look of this PC at the camera: the list written when it differs (the station's own step)."""
        self.side.look()
        noted = self.prep._peers_step(real_camera.session(), 'c1')
        self.devices.items[0]['openipcIdentity'] = {'prepared': {'peers': noted}}
        return noted

    def group(self):
        self.side.look()
        return self.side.group.group


@pytest.fixture
def world(local_cloud, tmp_path):
    fw = firmware()
    client = GroupClient(local_cloud.url)
    sessions = {
        'owner': new_account(client, local_cloud, 'owner@example.com'),
        'pilot': new_account(client, local_cloud, 'pilot@example.com'),
    }
    client.station = lambda: f'{HUB}.{SECRET["owner"]}'
    made = client.create(sessions['owner'], 'Двоє', 'Сокіл')
    gid = made['id']
    box = {who: meet.hub_id_for(WG[who], SECRET[who]) for who in WG}
    # the group server's PC: the hub's end on every camera, never a station line; it knows the direct tunnels
    said = {
        'node': HUB,
        'key': WG['owner'],
        'endpoints': ['192.0.2.1:51847'],
        'ssh': SSH['owner'],
        'meet': box['owner'],
    }
    client.act(sessions['owner'], gid, 'hub', dict(said, v='2.2.0'))
    mate = {'node': MATE, 'wgKey': WG['pilot'], 'name': 'Ноут', 'v': '2.2.0', 'ssh': SSH['pilot'], 'meet': box['pilot']}
    mates = GroupClient(local_cloud.url)  # each PC says which one it is (its place and its mailbox secret)
    mates.station = lambda: f'{MATE}.{SECRET["pilot"]}'
    mates.join(sessions['pilot'], made['code'], 'Грім', mate)
    client.act(sessions['owner'], gid, 'decide', {'account': sessions['pilot'].token.split('.')[0], 'approve': True})
    world = SimpleNamespace(url=local_cloud.url, sessions=sessions, gid=gid, client=client, fw=fw)
    world.camera = RealCamera(fw, tmp_path / 'camera', local_cloud.url)
    world.owner = Pc(world, 'owner', tmp_path / 'owner')
    world.mate = Pc(world, 'pilot', tmp_path / 'mate')
    world.take_off = lambda: client.act(sessions['owner'], gid, 'unstation', {'node': MATE, 'bar': True})
    world.said = lambda: (world.owner.group().get('cameras') or [{}])[0].get('said') or {}
    # the owner's «Доступ забрано», the line of this camera
    world.line = lambda: [
        x for row in taken_lines(world.owner.group()) for x in row['lines'] if x['text'][:4] == 'Ніс:'
    ]
    return world


def bound(world):
    """The group's own PC prepared its camera: the cloud's word went with the list, the camera said it itself."""
    noted = world.owner.write(world.camera)
    assert noted['state'] == 'ok' and noted['word'] is True, noted
    world.camera.look()
    assert world.camera.status()['bound'] == 'yes'
    return noted


def test_the_group_pc_prepares_its_camera_and_the_member_pc_gets_in(world):
    camera = world.camera
    noted = bound(world)
    assert noted['stations'] == 1 and noted['kept'] is True
    assert camera.status()['pending'] == 'no' and camera.remade() == 0, 'the link it was written over stayed up'
    assert camera.peers() == {WG['pilot']} and camera.logins() == sorted([HUB, MATE])
    # the cloud heard the camera itself: its key and mailbox are the group's, and what it holds is known
    entry = world.owner.group()['cameras'][0]
    assert entry['wg'] == world.fw.CAMERA_PUB and entry['meet'] == camera.status()['box']
    assert sorted(world.said()['have']) == sorted([HUB, MATE]) and world.said()['fly'] is False
    # nothing changed: the other PC looks, nothing is written
    wrote = len([c for c in camera.ran if c.endswith(' apply')])
    assert world.mate.write(camera)['state'] == 'same'
    assert len([c for c in camera.ran if c.endswith(' apply')]) == wrote
    assert world.mate.tunnel.direct == [(world.fw.CAMERA_PUB, camera.status()['box'])]


def test_the_member_pc_that_comes_only_through_the_group_pc_writes_the_first_list_and_keeps_it(world):
    """It has no tunnel end on the camera yet, so the camera sees no handshake of it: only its own «it is me» keeps
    the list, said over the link the list was written over."""
    camera = world.camera
    world.owner.side.look()  # the camera is in the group (the owner's PC said so), not prepared by it yet
    noted = world.mate.write(camera)
    assert noted['state'] == 'ok' and noted['kept'] is True and noted['word'] is False, noted
    assert camera.status()['pending'] == 'no' and camera.remade() == 0
    assert camera.peers() == {WG['pilot']} and camera.logins() == sorted([HUB, MATE])
    camera.jump(130)  # past the time the camera waits for its writer
    camera.turn(3)
    assert camera.peers() == {WG['pilot']} and camera.logins() == sorted([HUB, MATE]), 'nothing was taken back'


def test_the_only_member_pc_is_taken_off_by_the_camera_itself(world):
    """The owner's own set-up: the group's PC and one member PC."""
    camera = world.camera
    bound(world)
    world.take_off()
    assert world.line() == [{'text': 'Ніс: камера ще не вмикалась', 'done': False}], 'nothing heard since'
    camera.look()
    assert camera.peers() == set(), 'its tunnel end is gone'
    assert camera.logins() == [HUB], 'and its SSH key'
    camera.turn(3)
    said = world.said()
    assert (said['have'], said['keys'], said['old'], said['fly']) == ([HUB], [HUB], 0, False)
    assert world.line() == [{'text': 'Ніс: доступ забрано ✓', 'done': True}]
    assert camera.status()['renew'] == 'yes', 'its mailbox secret is made anew at the next preparation'
    # the group's PC looks at it again: an empty station list is what it should hold; a new word, a new mailbox id
    before = camera.status()['box']
    noted = world.owner.write(camera)
    assert noted['state'] == 'ok' and camera.peers() == set() and camera.logins() == [HUB], noted
    assert camera.status()['pending'] == 'no'
    assert camera.status()['box'] != before and camera.status()['renew'] == 'no'
    camera.look()
    assert world.owner.group()['cameras'][0]['meet'] == camera.status()['box'], 'the group has its new mailbox'
    # it goes on saying what it holds, with no station on it
    camera.jump(125)
    camera.turn(3)
    assert world.said()['have'] == [HUB]
    # the PC that was taken off gets nothing from the cloud and writes nothing
    wrote = len([c for c in camera.ran if c.endswith(' apply')])
    assert world.mate.write(camera)['state'] in ('wait', 'not-listed')
    assert len([c for c in camera.ran if c.endswith(' apply')]) == wrote


def test_taken_off_while_connected_is_gone_within_one_look_and_its_open_session_is_closed(world):
    """The promise: seconds, not minutes. The removed PC is connected, so the camera looks into its mailbox every
    10 s; the cloud marked it «ask now» at the removal."""
    camera = world.camera
    bound(world)
    for _ in range(25):  # the calm state: connected, on the ground
        camera.alive(WG['pilot'])
        camera.turn()
    assert camera.peers() == {WG['pilot']} and camera.closed() == []
    world.take_off()
    took = None
    for second in range(1, 31):
        camera.alive(WG['pilot'])
        camera.turn()
        if not camera.peers():
            took = second
            break
    assert took is not None and took <= 16, took  # one look hears «ask», the next one asks who goes
    assert camera.logins() == [HUB] and camera.closed() == ['200', '201'], 'its key, and the sessions that were open'
    assert camera.status()['renew'] == 'yes'


def test_taken_off_while_armed_and_connected_nothing_is_touched_until_the_landing(world):
    camera = world.camera
    bound(world)
    camera.armed = True
    camera.turn(2)
    world.take_off()
    for _ in range(140):
        camera.alive(WG['pilot'])
        camera.turn()
    assert camera.peers() == {WG['pilot']} and camera.logins() == sorted([HUB, MATE]) and camera.closed() == []
    assert world.said()['fly'] is True, (world.said(), camera.uhwg('status').stdout, world.owner.group().get('removed'))
    camera.armed = False
    took = None
    for second in range(1, 200):
        camera.alive(WG['pilot'])
        camera.turn()
        if not camera.peers():
            took = second
            break
    assert took is not None and took <= 16, (took, camera.uhwg('status').stdout, (camera.root / 'var/run').glob('*'))
    assert camera.logins() == [HUB] and camera.closed() == ['200', '201']


def test_a_key_with_no_stations_name_goes_from_the_groups_camera_on_the_ground_only(world):
    camera = world.camera
    bound(world)
    keys = camera.root / 'etc/uhyliant/station_keys'
    keys.write_text(keys.read_text() + 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIold stationkey\n')
    camera.armed = True
    camera.turn(2)
    camera.jump(125)
    camera.turn(3)
    assert 'stationkey' in keys.read_text() and camera.closed() == [], 'armed: nothing is touched'
    camera.armed = False
    camera.turn(14)
    assert 'stationkey' not in keys.read_text() and camera.logins() == sorted([HUB, MATE])
    assert camera.peers() == {WG['pilot']}, 'nobody was taken away'
    camera.jump(125)
    camera.turn(3)
    assert world.said()['old'] == 0


def test_taken_off_while_the_drone_is_flown_goes_after_the_landing(world):
    camera = world.camera
    bound(world)
    camera.armed = True
    camera.turn(2)
    assert camera.status()['flying'] == 'yes'
    world.take_off()
    camera.jump(125)
    camera.turn(3)
    said = world.said()
    assert said['fly'] is True and sorted(said['have']) == sorted([HUB, MATE]), 'said, and nobody is taken away'
    assert world.line() == [{'text': 'Ніс: забере після посадки', 'done': False}]
    assert camera.peers() == {WG['pilot']} and camera.logins() == sorted([HUB, MATE])
    # nothing is written onto it either
    assert world.owner.write(camera)['state'] == 'armed'
    camera.armed = False
    camera.turn(14)
    assert camera.peers() == set() and camera.logins() == [HUB], 'within seconds of the landing'
    camera.turn(3)
    assert world.said()['fly'] is False and world.said()['have'] == [HUB]
    assert world.line() == [{'text': 'Ніс: доступ забрано ✓', 'done': True}]


def test_a_key_the_camera_could_not_remove_is_not_said_done(world):
    """The tunnel end goes, the SSH key stays (its file cannot be written at that moment): no «✓» until it is gone."""
    camera = world.camera
    bound(world)
    world.take_off()
    keys = camera.root / 'etc/uhyliant'
    real = camera.fw.UHKEYS
    broken = camera.root / 'bin/uhkeys-broken'
    broken.write_text('#!/bin/sh\n[ "$1" = remove ] && exit 1\nexec sh ' + str(real) + ' "$@"\n', newline='\n')
    broken.chmod(0o755)
    camera.fw.UHKEYS = broken
    try:
        camera.look()
        camera.turn(3)
        assert camera.peers() == set() and MATE in camera.logins() and keys.exists()
        assert world.said()['keys'] == sorted([HUB, MATE])
        assert world.line() == [{'text': 'Ніс: забирає', 'done': False}]
    finally:
        camera.fw.UHKEYS = real
    camera.jump(125)
    camera.turn(3)
    assert camera.logins() == [HUB]
    camera.turn(3)
    assert world.line() == [{'text': 'Ніс: доступ забрано ✓', 'done': True}]


def test_a_list_its_writer_could_not_confirm_comes_back_and_is_written_again(world):
    camera = world.camera
    world.owner.side.look()
    camera.lost = [' kept ']  # the session went before «it is me» arrived
    noted = world.mate.write(camera)
    assert noted['state'] == 'unkept' and noted['tries'] == 1, noted
    assert camera.status()['pending'] == 'yes' and camera.peers() == {WG['pilot']}
    # the station is back within seconds: said, kept, nothing written again
    camera.lost = []
    wrote = len([c for c in camera.ran if c.endswith(' apply')])
    assert world.mate.write(camera)['state'] == 'same'
    assert camera.status()['pending'] == 'no' and len([c for c in camera.ran if c.endswith(' apply')]) == wrote
    # … and when it is not back in time, the camera takes the list back by itself and it is written anew
    bound(world)
    world.take_off()
    camera.look()
    assert camera.peers() == set()
    camera.lost = [' kept ']
    client, owner = world.client, world.sessions['owner']
    assert client.act(owner, world.gid, 'allow', {'node': MATE, 'approve': True})
    noted = world.mate.write(camera)
    assert noted['state'] == 'unkept' and camera.peers() == {WG['pilot']}, noted
    camera.jump(125)
    camera.turn(2)
    assert camera.status()['pending'] == 'no' and camera.peers() == set(), 'what it had came back'
    camera.lost = []
    noted = world.mate.write(camera)
    assert noted['state'] == 'ok' and camera.peers() == {WG['pilot']} and camera.status()['pending'] == 'no'


def test_a_pc_whose_place_is_another_pcs_proves_nothing(world):
    """The list for a camera is given only to a station of the group that proves which PC it is."""
    world.owner.side.look()
    stranger = GroupClient(world.url)
    stranger.station = lambda: f'{MATE}.{SECRET["owner"]}'
    with pytest.raises(cloud_api.CloudError) as refused:
        stranger.act(world.sessions['pilot'], world.gid, 'access', {'camera': world.owner.group()['cameras'][0]['id']})
    assert refused.value.code == 'station'
