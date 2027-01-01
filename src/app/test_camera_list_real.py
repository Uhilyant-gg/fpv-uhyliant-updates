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

import hashlib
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
from cloud_groups import GroupClient, account_key_name, taken_lines
from group_server import wg_node
from licences import camera_hashes
from PySide6.QtCore import QCoreApplication
from test_camera_prepare import Passwords, make
from test_cloud_api import PASSWORD, new_account
from test_cloud_cameras import NODES, WG, Side, camera, mac

WHY = 'the camera\'s real scripts need Linux, sh, curl and the firmware (UH_FIRMWARE_DIR)'
HUB, MATE = NODES['owner'], NODES['pilot']  # the group server's PC (the hub's end on a camera) and the one member PC
# «second»: another PC of the OWNER's account. Both have the account's one key (ACC) and each its own (SSH).
WG['second'] = 'C' * 42 + 'A='
NODES['second'] = SECOND = wg_node(WG['second'])
SECRET = {'owner': '1' * 48, 'pilot': '2' * 48, 'second': '3' * 48}  # each PC's mailbox secret
BLOB = 'AAAAC3NzaC1lZDI1NTE5AAAAI'
SSH = {who: f'ssh-ed25519 {BLOB}{letter * 43}' for who, letter in (('owner', 'A'), ('pilot', 'B'), ('second', 'C'))}
ACCOUNT = {'owner': 'owner', 'second': 'owner', 'pilot': 'pilot'}
ACC = {'owner': f'ssh-ed25519 {BLOB}{"D" * 43}', 'pilot': f'ssh-ed25519 {BLOB}{"E" * 43}'}  # each ACCOUNT's key
WAY = hashlib.sha256(('uh-account-key\n' + ACC['owner']).encode()).hexdigest()[:10]  # the name the cloud gives it
OLD_LINE = ACC['owner'] + ' uhyliant-station'  # how a camera flashed before the tunnels holds the account's key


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
        mapped = mapped.replace('/usr/bin/uhkeys', f'{" ".join(self.sh)} {self.fw.UHKEYS}')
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
        names = sorted(x.split()[2][3:] for x in text.splitlines() if len(x.split()) > 2)
        return [n for n in names if n != WAY]  # (the way back of the camera's own account: ``opens``)

    def opens(self):
        """Which keys open the camera now: {the key's letter: the name on it} (authorized_keys, what dropbear reads)."""
        text = (self.root / 'etc/dropbear/authorized_keys').read_text()
        return {
            x.split()[1][-1]: (x.split() + [''])[2] for x in text.splitlines() if x.startswith('ssh-ed25519 ' + BLOB)
        }

    def flashed_before(self):
        """The camera as a station before the tunnels left it: the owner's ACCOUNT key, with no station's name."""
        (self.root / 'etc/uhyliant/station_keys').write_text(OLD_LINE + '\n')
        code, _ = self.run('/usr/bin/uhkeys apply')
        assert code == 0 and self.opens() == {'D': 'uhyliant-station'}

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

    hub_key = own_key

    def direct_own_n(self, n):
        return n == 0

    def direct_camera(self, camera_id, camera_key, box=None, n=None):
        self.direct.append((camera_key, box))
        return direct_address.address(camera_key, 'camera', n or 0)


class Keys(Passwords):
    def __init__(self, who):
        super().__init__()
        # this PC's own key, and its account's (the same on every PC of the account)
        self.pc_key = SimpleNamespace(public_line=lambda: SSH[who] + ' uhyliant-station')
        self.ssh_key = SimpleNamespace(public_line=lambda: ACC[ACCOUNT[who]] + ' uhyliant-station')


class Pc:
    """One PC of the group: its copy of the group (cloud_groups), its cameras (cloud_cameras), its preparation."""

    def __init__(self, world, who, folder):
        self.who = who
        self.side = Side(world.url, who, world.sessions[ACCOUNT[who]], world.gid, folder)
        # which PC it is, as the world's fixture said it to the group (the helper's own default is another secret)
        said = {'node': NODES[who], 'wgKey': WG[who], 'name': 'Ноут', 'v': '2.2.0', 'ssh': SSH[who]}
        self.side.group.this_station = lambda: dict(
            said, acc=ACC[ACCOUNT[who]], meet=meet.hub_id_for(WG[who], SECRET[who])
        )
        self.side.group.proof = lambda: f'{NODES[who]}.{SECRET[who]}'
        mine = ACCOUNT[who] == 'owner'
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
        'acc': ACC['owner'],
        'meet': box['owner'],
    }
    client.act(sessions['owner'], gid, 'hub', dict(said, v='2.2.0'))
    mate = {'node': MATE, 'wgKey': WG['pilot'], 'name': 'Ноут', 'v': '2.2.0', 'ssh': SSH['pilot'], 'meet': box['pilot']}
    mate['acc'] = ACC['pilot']
    mates = GroupClient(local_cloud.url)  # each PC says which one it is (its place and its mailbox secret)
    mates.station = lambda: f'{MATE}.{SECRET["pilot"]}'
    mates.join(sessions['pilot'], made['code'], 'Грім', mate)
    client.act(sessions['owner'], gid, 'decide', {'account': sessions['pilot'].token.split('.')[0], 'approve': True})
    world = SimpleNamespace(url=local_cloud.url, sessions=sessions, gid=gid, client=client, fw=fw, cloud=local_cloud)
    world.hub_said = said
    world.camera = RealCamera(fw, tmp_path / 'camera', local_cloud.url)
    world.owner = Pc(world, 'owner', tmp_path / 'owner')
    world.mate = Pc(world, 'pilot', tmp_path / 'mate')
    world.tmp = tmp_path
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
    assert world.line() == [{'text': 'Ніс: камера ще не виходила на зв’язок', 'done': False}], 'nothing heard since'
    camera.look()
    assert camera.peers() == set(), 'its tunnel end is gone'
    assert camera.logins() == [HUB], 'and its SSH key'
    camera.turn(3)
    said = world.said()
    assert (said['have'], said['keys'], said['old'], said['fly']) == ([HUB], sorted([HUB, WAY]), 0, False)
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
        assert world.said()['keys'] == sorted([HUB, MATE, WAY])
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


# --- two PCs of ONE account, with the account's one key (review 3) ---------------------------------------------------
def second_pc(world, bar=False):
    """The owner's account gets a second PC in the group; → that PC."""
    theirs = GroupClient(world.url)
    theirs.station = lambda: f'{SECOND}.{SECRET["second"]}'
    said = {'node': SECOND, 'wgKey': WG['second'], 'name': 'Другий', 'v': '2.2.0', 'ssh': SSH['second']}
    said.update(acc=ACC['owner'], meet=meet.hub_id_for(WG['second'], SECRET['second']))
    theirs.act(world.sessions['owner'], world.gid, 'station', said)
    return Pc(world, 'second', world.tmp / 'second')


def test_a_camera_flashed_before_goes_over_to_each_pcs_own_key_and_nobody_is_ever_out(world):
    """The camera holds the account's key only, with no station's name. Every step of the way to «each PC its own key»
    leaves the rightful owner a login, also when the power goes after any of them."""
    camera = world.camera
    camera.flashed_before()
    second = second_pc(world)
    # the group PC's first list only ADDS: its own named key is not on the camera yet, the old line stays
    assert world.owner.write(camera)['state'] == 'ok'
    opens = camera.opens()
    assert 'D' in opens, 'the key it came by still opens it'
    assert (opens['A'], opens['B'], opens['C']) == (f'uh-{HUB}', f'uh-{MATE}', f'uh-{SECOND}')
    camera.look()
    # … and only now, its own key being on the camera, the line with no name goes: the account's key stays as the
    # way back of the camera's own account, under the name the cloud gave it
    world.owner.write(camera)
    camera.turn(14)
    assert camera.opens() == {'A': f'uh-{HUB}', 'B': f'uh-{MATE}', 'C': f'uh-{SECOND}', 'D': f'uh-{WAY}'}
    # the second PC of the account looks at it: nothing to write, and nothing of the first PC's is touched
    wrote = len([c for c in camera.ran if c.endswith(' apply')])
    assert second.write(camera)['state'] == 'same'
    assert len([c for c in camera.ran if c.endswith(' apply')]) == wrote


def test_one_pc_of_an_account_taken_out_loses_its_own_key_and_the_other_pc_keeps_its_own(world):
    """The fault of review 3: both PCs had the same key under two names, so taking one out either removed nothing or
    locked the other out with it."""
    camera = world.camera
    camera.flashed_before()
    second = second_pc(world)
    world.owner.write(camera)
    camera.look()
    world.owner.write(camera)
    camera.turn(14)
    assert set(camera.opens()) == set('ABCD')
    # the owner takes his second PC out (that PC knows the account's key too)
    world.client.act(world.sessions['owner'], world.gid, 'unstation', {'node': SECOND})
    camera.look()
    camera.turn(14)
    opens = camera.opens()
    assert 'C' not in opens, 'its own key is gone'
    # the account's key stays: it is the owner's way back (a PC set up anew gets in by it). That PC knows it too:
    # the owner's line says so until the key is made anew (test_the_table_of_keys_and_events)
    assert opens == {'A': f'uh-{HUB}', 'B': f'uh-{MATE}', 'D': f'uh-{WAY}'}
    assert WG['second'] not in camera.peers()
    # the group PC still gets in and has nothing to repair; the PC taken out writes nothing
    wrote = len([c for c in camera.ran if c.endswith(' apply')])
    assert world.owner.write(camera)['state'] in ('same', 'ok') and set(camera.opens()) == set('ABD')
    assert second.write(camera)['state'] in ('wait', 'not-listed')
    assert len([c for c in camera.ran if c.endswith(' apply')]) <= wrote + 1


def test_while_a_pc_of_the_group_has_not_said_its_own_key_nothing_is_dropped(world):
    """A PC that is not updated yet logs in with a key that bears no name. Until the cloud says every PC of the group
    said its own key, a list only adds (the owner could end up outside otherwise: the camera has no password)."""
    camera = world.camera
    camera.flashed_before()
    keys = camera.root / 'etc/uhyliant/station_keys'
    keys.write_text(keys.read_text() + f'ssh-ed25519 {BLOB}{"F" * 43} uhyliant-station\n')  # what that PC logs in with
    assert camera.run('/usr/bin/uhkeys apply')[0] == 0
    # a PC of the owner's account that is in the group and never said a key of its own (an older station)
    old = GroupClient(world.url)
    old.station = lambda: f'{SECOND}.{SECRET["second"]}'
    said = {
        'node': SECOND,
        'wgKey': WG['second'],
        'name': 'Старий',
        'meet': meet.hub_id_for(WG['second'], SECRET['second']),
    }
    old.act(world.sessions['owner'], world.gid, 'station', said)
    for _ in range(3):
        world.mate.write(camera)  # the member's PC writes, again and again
        world.owner.write(camera)
        camera.look()
        camera.jump(125)
        camera.turn(14)
        assert camera.opens().get('F') == 'uhyliant-station', 'the key the old PC logs in with stays'
    assert {'A', 'B', 'D'} <= set(camera.opens())
    # the old PC is updated and says its key: the list is whole, the line with no name may go
    old.act(world.sessions['owner'], world.gid, 'station', dict(said, v='2.2.0', ssh=SSH['second'], acc=ACC['owner']))
    world.owner.write(camera)
    camera.look()
    world.owner.write(camera)
    camera.turn(14)
    assert camera.opens() == {'A': f'uh-{HUB}', 'B': f'uh-{MATE}', 'C': f'uh-{SECOND}', 'D': f'uh-{WAY}'}


def test_the_last_key_that_opens_the_camera_is_never_taken(world):
    """Whatever the cloud says: a camera with one login left keeps it."""
    camera = world.camera
    (camera.root / 'etc/uhyliant/station_keys').write_text(f'{SSH["pilot"]} uh-{MATE}\n')
    assert camera.run('/usr/bin/uhkeys apply')[0] == 0 and camera.opens() == {'B': f'uh-{MATE}'}
    code, _ = camera.run(f'/usr/bin/uhkeys remove {MATE}')
    assert code != 0 and camera.opens() == {'B': f'uh-{MATE}'}


# --- THE TABLE: every kind of key × every event → who can log in, and what the owner's screen says (review 4) -------
# Camera «Ніс» is the owner's. A = the group PC's own key, C = his second PC's, B = the member PC's, D = the owner's
# ACCOUNT key (every PC of his account has it), G = that key made anew. One walk through the events, on the real cloud
# and the camera's real scripts; after every event: which keys open the camera, and the line of «Доступ забрано».
def _rows(world, node):
    """The owner's lines about that PC: [text, …] ([] = nothing to show)."""
    return [x['text'] for row in taken_lines(world.owner.group()) if row['node'] == node for x in row['lines']]


@pytest.mark.parametrize('updated', [True, False], ids=['second PC said its keys', 'second PC of a station before'])
def test_the_table_of_keys_and_events(world, monkeypatch, updated):
    camera, owner = world.camera, world.sessions['owner']
    theirs = GroupClient(world.url)
    theirs.station = lambda: f'{SECOND}.{SECRET["second"]}'
    box = meet.hub_id_for(WG['second'], SECRET['second'])
    full = {'node': SECOND, 'wgKey': WG['second'], 'name': 'Другий', 'meet': box, 'v': '2.2.0', 'ssh': SSH['second']}
    full['acc'] = ACC['owner']
    # 1. flashed by a station before the tunnels: the account's key alone, with no station's name
    camera.flashed_before()
    # 2. the second PC joins (a station before said no key of its own: it logs in with D); the first list only adds
    theirs.act(
        owner, world.gid, 'station', full if updated else {k: full[k] for k in ('node', 'wgKey', 'name', 'meet')}
    )
    assert world.owner.write(camera)['state'] == 'ok'
    assert set(camera.opens()) == (set('ABCD') if updated else set('ABD'))
    # 3. the camera holds the writer's own key: every key bears its name now
    camera.look()
    world.owner.write(camera)
    camera.turn(14)
    names = {'A': f'uh-{HUB}', 'B': f'uh-{MATE}', 'D': f'uh-{WAY}'}
    assert camera.opens() == (dict(names, C=f'uh-{SECOND}') if updated else names)
    # 4. the owner takes his second PC out. The camera has not asked yet: the line says so, and the next list of a
    #    station drops that PC's own key without waiting for it
    world.client.act(owner, world.gid, 'unstation', {'node': SECOND})
    assert _rows(world, SECOND)[0] == 'Ніс: камера ще не виходила на зв’язок'
    world.owner.write(camera)
    assert camera.opens() == names, 'its own key is gone; the account key stays: the owner is never out'
    camera.look()
    camera.turn(14)
    assert camera.opens() == names
    # … and that PC knows the account's key (also one that never said anything): never «✓», and the step is named
    rows = _rows(world, SECOND)
    assert rows[0] == 'Ніс: ще відкривається ключем вашого акаунта', rows
    assert rows[-1] == 'Щоб завершити: «Акаунт» → «Вийти на всіх інших ПК»' and not any('✓' in x for x in rows)
    # 5. the group PC set up anew would sign in and have D from the cloud: D opens the camera (no dead end)
    assert camera.opens()['D'] == f'uh-{WAY}'
    # 8. the PC that was taken out comes with the session it still has, long after: not let back in
    world.cloud.later(700)
    with pytest.raises(cloud_api.CloudError) as refused:
        theirs.act(owner, world.gid, 'station', full)
    assert refused.value.code == 'password'
    assert SECOND not in [s['node'] for m in world.owner.group()['members'] for s in m['stations']]
    # 6. «Вийти на всіх інших ПК»: the account's key is made anew (G). The old one stays on the camera until the camera
    #    holds the new one: at no moment is the owner without a key of his account there
    new_key = f'ssh-ed25519 {BLOB}{"G" * 43}'
    monkeypatch.setitem(ACC, 'owner', new_key)
    new_way = account_key_name(new_key)
    world.client.act(owner, world.gid, 'hub', dict(world.hub_said, acc=new_key, v='2.2.0'))
    camera.jump(125)
    camera.look()
    camera.turn(14)
    assert camera.opens() == names, 'the new key is not on it yet: the old one is not taken'
    assert _rows(world, SECOND)[0] == 'Ніс: забирає'
    # 18. the change of keys reaches the camera as a list of stations: every PC keeps its own key
    done = world.owner.prep._rekey_session(camera.session(), 'c1', True)
    assert done['ok'] is True
    after = {'A': f'uh-{HUB}', 'B': f'uh-{MATE}', 'G': f'uh-{new_way}'}
    assert camera.opens() == after, 'D opens nothing any more: the PC that was taken out is out'
    world.cloud.later(700)  # (a word that is not simply «less» is kept by the cloud after its gap, not at once)
    camera.jump(125)
    camera.look()
    camera.turn(14)
    assert camera.opens() == after
    rows = _rows(world, SECOND)
    assert all('✓' in x or x.startswith('ПК групи') for x in rows), rows
    # 9. the owner types his password on that PC: it is his decision, it comes back with its own key
    typed = world.client.login('owner@example.com', PASSWORD)
    theirs.act(typed, world.gid, 'station', dict(full, acc=new_key))
    world.owner.write(camera)
    assert camera.opens() == dict(after, C=f'uh-{SECOND}')
    assert _rows(world, SECOND) == []
    # 10. the owner takes the member PC's access away: the camera drops it itself
    world.take_off()
    camera.jump(125)
    camera.look()
    camera.turn(14)
    assert camera.opens() == {'A': f'uh-{HUB}', 'C': f'uh-{SECOND}', 'G': f'uh-{new_way}'}
    assert _rows(world, MATE)[0] == 'Ніс: доступ забрано ✓'
    # 11. «Повернути доступ»: back with the next list
    world.client.act(owner, world.gid, 'allow', {'node': MATE, 'approve': True})
    world.owner.write(camera)
    assert camera.opens() == dict(after, C=f'uh-{SECOND}')
    assert _rows(world, MATE) == []


# --- THE TABLE, further rows (review 5): a member's own camera, the group handed over, a PC that speaks for another ---
# E = the member's ACCOUNT key. Camera «Хвіст» is the member's own where a row says so.
NEW_PASSWORD = 'zovsim-noviy-parol-77'


def _key(letter):
    return f'ssh-ed25519 {BLOB}{letter * 43}'


def _pc(world, node, secret):
    """A PC as the cloud sees its calls: which place it says it is and the mailbox secret it has."""
    client = GroupClient(world.url)
    client.station = lambda: f'{node}.{secret}'
    return client


def _refused(client, session, gid, action, body):
    with pytest.raises(cloud_api.CloudError) as refused:
        client.act(session, gid, action, body)
    return refused.value.code


def _ready(world, second=True):
    """The owner's camera with every key under its name; → (camera, his second PC)."""
    camera = world.camera
    camera.flashed_before()
    pc = second_pc(world) if second else None
    world.owner.write(camera)
    camera.look()
    world.owner.write(camera)
    camera.turn(14)
    return camera, pc


def _asks(camera, times=1):
    """The camera asks the cloud by itself, no station writes."""
    for _ in range(times):
        camera.jump(125)
        camera.look()
        camera.turn(14)


def _server_applied(world):
    """The group's own PC took the removed stations off its network."""
    gen = world.owner.group()['passwordGen']
    word = dict(world.hub_said, v='2.2.0', acc=ACC['owner'], applied=gen)
    world.client.act(world.sessions['owner'], world.gid, 'hub', word)


def _members_camera(world, flashed=True):
    """The one camera is the MEMBER's own: he put it into the group and his PC prepared it. → (his client, session)."""
    camera, item = world.camera, world.mate.side.items[0]
    hashes = camera_hashes(item)
    owner = world.sessions['owner']
    world.client._call('POST', '/v1/group/release', {'cameras': hashes[:8]}, owner.token, headers=world.client._as())
    item['openipcIdentity'].pop('groupAddedBy', None)
    world.owner.side.items[0]['openipcIdentity']['groupAddedBy'] = 'x'
    his, session = _pc(world, MATE, SECRET['pilot']), world.sessions['pilot']
    his.act(session, world.gid, 'camera', {'camera': hashes[0], 'aliases': hashes[1:8], 'name': 'Хвіст', 'bind': True})
    if flashed:
        (camera.root / 'etc/uhyliant/station_keys').write_text(ACC['pilot'] + ' uhyliant-station\n')
        assert camera.run('/usr/bin/uhkeys apply')[0] == 0
        for _ in range(3):
            world.mate.write(camera)
            camera.look()
            camera.turn(14)
        assert camera.status()['bound'] == 'yes'
    return his, session


def test_out_on_all_other_pcs_pressed_first_is_not_said_done_while_the_account_key_opens(world, monkeypatch):
    """Row 6 with nothing before it: the button itself takes the second PC out, and that PC has the account's key."""
    camera, _ = _ready(world)
    fresh = world.client.change_password(world.sessions['owner'], PASSWORD, NEW_PASSWORD, keep=HUB)
    world.sessions['owner'] = world.owner.side.session = fresh
    _asks(camera)
    assert set(camera.opens()) == set('ABD'), 'its own key went by the camera itself; the account key is still there'
    _server_applied(world)
    rows = _rows(world, SECOND)
    assert rows and rows[0] == 'Ніс: ще відкривається ключем вашого акаунта', rows
    assert not any('✓' in x for x in rows)
    # the account's new key reaches the camera: only now is that PC out
    monkeypatch.setitem(ACC, 'owner', _key('G'))
    world.client.act(fresh, world.gid, 'hub', dict(world.hub_said, acc=_key('G'), v='2.2.0'))
    assert world.owner.prep._rekey_session(camera.session(), 'c1', True)['ok'] is True
    assert set(camera.opens()) == set('ABG')
    camera.turn(3)  # (it made its mailbox anew after the removal and says the cloud's word for it)
    world.cloud.later(700)
    _asks(camera)
    assert set(camera.opens()) == set('ABG')
    rows = _rows(world, SECOND)
    assert all('✓' in x for x in rows), rows


def test_a_pc_taken_out_that_knows_an_older_account_key_is_not_said_done_while_that_key_opens(world):
    """The camera is off while the account's key is made anew; the second PC (it has the key from before) is taken
    out; the camera comes on and asks: the old key still opens it, and the line says so."""
    camera, _ = _ready(world)
    owner = world.sessions['owner']
    world.client.act(owner, world.gid, 'hub', dict(world.hub_said, acc=_key('G'), v='2.2.0'))
    world.client.act(owner, world.gid, 'unstation', {'node': SECOND})
    gen = world.owner.group()['passwordGen']
    world.client.act(owner, world.gid, 'hub', dict(world.hub_said, v='2.2.0', applied=gen))
    _asks(camera)
    world.cloud.later(100)
    _asks(camera)
    assert set(camera.opens()) == set('ABD')
    rows = _rows(world, SECOND)
    assert rows and rows[0] == 'Ніс: ще відкривається ключем вашого акаунта', rows


def test_five_new_account_keys_while_the_camera_is_off_and_the_one_it_holds_still_opens_it(world):
    camera, _ = _ready(world, second=False)
    for letter in 'GHJKL':
        word = dict(world.hub_said, acc=_key(letter), v='2.2.0')
        world.client.act(world.sessions['owner'], world.gid, 'hub', word)
    _asks(camera)
    assert set(camera.opens()) == set('ABD'), 'the key it holds is the owner\'s way in when his PC is set up anew'


def test_access_taken_from_the_owner_of_a_camera_leaves_him_his_own_camera_also_when_he_is_removed(world):
    """«Забрати доступ» takes the PC's own key; the camera is that person's, his ACCOUNT's key stays on it and goes
    with it when he is removed with his camera."""
    camera = world.camera
    _, his = _members_camera(world)
    assert set(camera.opens()) == set('ABE')
    world.take_off()
    _asks(camera)
    assert set(camera.opens()) == set('AE'), 'his PC is off it; his own camera still opens to his account'
    rows = _rows(world, MATE)
    assert rows[0] == 'Ніс: це камера пілота «Грім», ключ його акаунта лишається на ній', rows
    assert not any('✓' in x for x in rows)
    world.client.act(world.sessions['owner'], world.gid, 'remove', {'account': his.token.split('.')[0]})
    _asks(camera, 3)
    assert 'E' in camera.opens(), 'he is not shut out of his own camera'


def test_after_a_hand_over_the_new_owner_bars_a_pc_of_the_old_one_whose_own_camera_keeps_his_account(world):
    """Row 14: the camera belongs to the one who handed the group over."""
    camera, _ = _ready(world)
    owner, pilot = world.sessions['owner'], world.sessions['pilot']
    his = _pc(world, MATE, SECRET['pilot'])
    world.client.act(owner, world.gid, 'owner', {'account': pilot.token.split('.')[0]})
    his.act(pilot, world.gid, 'unstation', {'node': SECOND, 'bar': True})
    _asks(camera)
    assert set(camera.opens()) == set('ABD'), 'the barred PC\'s own key went; the camera\'s owner keeps his account key'
    # the barred PC tries to become the group's server
    second = _pc(world, SECOND, SECRET['second'])
    box = meet.hub_id_for(WG['second'], SECRET['second'])
    word = {'node': SECOND, 'key': WG['second'], 'endpoints': ['192.0.2.9:1'], 'ssh': SSH['second'], 'meet': box}
    assert _refused(second, owner, world.gid, 'hub', word) == 'barred'
    _asks(camera)
    assert set(camera.opens()) == set('ABD')
    assert his.read(pilot, world.gid)[1]['hub']['node'] == HUB


def test_a_member_of_a_station_before_who_sets_a_new_password_keeps_the_key_on_his_own_camera(world):
    """His PC never said an account key (a station before the tunnels): his camera holds it with no name. He resets
    the password on a new PC, his old PC's place goes: the group must not look whole for HIS camera."""
    camera = world.camera
    his, pilot = _members_camera(world, flashed=False)
    owner, mid = world.sessions['owner'], pilot.token.split('.')[0]
    # his station as a station before said it: out and back with its place alone
    world.client.act(owner, world.gid, 'remove', {'account': mid})
    code = world.owner.group()['code']
    his.join(pilot, code, 'Грім', {'node': MATE, 'wgKey': WG['pilot'], 'name': 'Старий'})
    world.client.act(owner, world.gid, 'decide', {'account': mid, 'approve': True})
    hashes = camera_hashes(world.mate.side.items[0])
    his.act(pilot, world.gid, 'camera', {'camera': hashes[0], 'aliases': hashes[1:8], 'name': 'Хвіст'})
    (camera.root / 'etc/uhyliant/station_keys').write_text(f'{ACC["pilot"]} uhyliant-station\n{OLD_LINE}\n')
    assert camera.run('/usr/bin/uhkeys apply')[0] == 0
    for _ in range(3):
        world.owner.write(camera)
        camera.look()
        camera.turn(14)
    assert 'E' in camera.opens()
    _pc(world, SECOND, SECRET['second']).change_password(pilot, PASSWORD, NEW_PASSWORD, keep='')
    for _ in range(3):
        world.owner.write(camera)
        _asks(camera)
    assert 'E' in camera.opens(), 'the only key he has for his own camera'


def test_a_pc_taken_out_cannot_speak_for_a_pc_that_has_said_nothing_yet(world, monkeypatch):
    """A third PC of the account is in the group and has said no mailbox (a station before). The PC that was taken
    out, with the session it still has, says a mailbox and an SSH key of its own for that place."""
    camera, _ = _ready(world)
    owner = world.sessions['owner']
    monkeypatch.setitem(WG, 'third', 'E' * 42 + 'A=')
    third = wg_node(WG['third'])
    place = {'node': third, 'wgKey': WG['third'], 'name': 'Третій'}
    _pc(world, third, '7' * 48).act(owner, world.gid, 'station', place)
    world.client.act(owner, world.gid, 'unstation', {'node': SECOND})
    world.cloud.later(900)
    liar = _pc(world, third, SECRET['second'])
    said = dict(place, v='2.2.0', ssh=SSH['second'], meet=meet.hub_id_for(WG['third'], SECRET['second']))
    assert _refused(liar, owner, world.gid, 'station', said) == 'password'
    for _ in range(2):
        world.owner.write(camera)
        _asks(camera)
    assert 'C' not in camera.opens()
    assert _refused(liar, owner, world.gid, 'access', {'camera': world.owner.group()['cameras'][0]['id']}) == 'station'
    # … nor for the group's server: its words come from the server PC alone
    second = _pc(world, SECOND, SECRET['second'])
    gen = world.owner.group()['passwordGen']
    word = {'node': HUB, 'key': WG['owner'], 'endpoints': ['203.0.113.66:1'], 'applied': gen}
    assert _refused(second, owner, world.gid, 'hub', word) == 'station'
    hub = world.owner.group()['hub']
    assert hub['endpoints'] == ['192.0.2.1:51847'] and int(hub.get('applied') or 0) < gen
    assert any(x.startswith('ПК групи ще не забрав') for x in _rows(world, SECOND))


def test_a_pc_taken_out_cannot_let_itself_in_as_a_new_member_or_do_what_the_owner_does(world):
    camera, _ = _ready(world)
    owner = world.sessions['owner']
    world.client.act(owner, world.gid, 'unstation', {'node': SECOND})
    world.cloud.later(900)
    second = _pc(world, SECOND, SECRET['second'])
    code = world.owner.group()['code']
    mate = world.sessions['pilot'].token.split('.')[0]
    for action, body in (
        ('code', {}),
        ('unstation', {'node': MATE, 'bar': True}),
        ('remove', {'account': mate}),
        ('owner', {'account': mate}),
        ('delete', {'everyone': True}),
    ):
        assert _refused(second, owner, world.gid, action, body) == 'password', action
    stranger = new_account(GroupClient(world.url), world.cloud, 'x@example.com')
    key = 'E' * 42 + 'A='
    node = wg_node(key)
    said = {'node': node, 'wgKey': key, 'name': 'x', 'v': '2.2.0', 'ssh': _key('X'), 'acc': _key('Y')}
    said['meet'] = meet.hub_id_for(key, '5' * 48)
    _pc(world, node, '5' * 48).join(stranger, code, 'Техпідтримка', said)
    request = {'account': stranger.token.split('.')[0], 'approve': True}
    assert _refused(second, owner, world.gid, 'decide', request) == 'password'
    world.owner.write(camera)
    assert set(camera.opens()) == set('ABD')
    # the owner himself, from his PC that is in the group, is asked nothing: no password, whatever the session's age
    assert world.client.act(owner, world.gid, 'code', {})['code'] != code


def test_while_a_members_pc_is_barred_his_new_pc_waits_and_the_camera_is_unchanged(world, monkeypatch):
    """Row 12."""
    camera, _ = _ready(world, second=False)
    world.take_off()
    _asks(camera)
    assert set(camera.opens()) == set('AD')
    assert _rows(world, MATE)[0] == 'Ніс: доступ забрано ✓'
    monkeypatch.setitem(WG, 'm2', 'E' * 42 + 'A=')
    node = wg_node(WG['m2'])
    typed = world.client.login('pilot@example.com', PASSWORD)
    said = {'node': node, 'wgKey': WG['m2'], 'name': 'x', 'v': '2.2.0', 'ssh': _key('M'), 'acc': ACC['pilot']}
    said['meet'] = meet.hub_id_for(WG['m2'], '8' * 48)
    assert _pc(world, node, '8' * 48).act(typed, world.gid, 'station', said).get('pending') is True
    world.owner.write(camera)
    _asks(camera)
    assert set(camera.opens()) == set('AD')
    # the barred PC itself, the password typed on it: still off
    box = meet.hub_id_for(WG['pilot'], SECRET['pilot'])
    again = {'node': MATE, 'wgKey': WG['pilot'], 'ssh': SSH['pilot'], 'meet': box}
    assert _refused(_pc(world, MATE, SECRET['pilot']), typed, world.gid, 'station', again) == 'barred'
    world.client.act(world.sessions['owner'], world.gid, 'allow', {'node': node, 'approve': True})
    world.owner.write(camera)
    assert set(camera.opens()) == set('ADM')


def test_a_member_who_sets_a_new_password_on_a_new_pc_keeps_his_own_camera_also_when_removed_then(world):
    """Row 13: he said his account key; his only PC died."""
    camera = world.camera
    _, pilot = _members_camera(world)
    assert set(camera.opens()) == set('ABE')
    _pc(world, SECOND, SECRET['second']).change_password(pilot, PASSWORD, NEW_PASSWORD, keep='')
    for _ in range(2):
        _asks(camera)
        world.owner.write(camera)
    assert set(camera.opens()) == set('AE'), 'the dead PC\'s own key went, his account key stays'
    world.client.act(world.sessions['owner'], world.gid, 'remove', {'account': pilot.token.split('.')[0]})
    _asks(camera, 3)
    assert 'E' in camera.opens()


def test_the_server_pc_is_stolen_and_the_group_made_anew_on_the_other_pc_ends_its_access(world, monkeypatch):
    """Row 15 to its end: «Вийти на всіх інших ПК» on the second PC, the group deleted and made anew there, the camera
    prepared by the new group's server: only then is the stolen PC out."""
    camera, _ = _ready(world)
    second = _pc(world, SECOND, SECRET['second'])
    fresh = second.change_password(world.sessions['owner'], PASSWORD, NEW_PASSWORD, keep=SECOND)
    assert [(g['mine'], g['here']) for g in fresh.groups] == [(True, False)], 'the server is the other PC: said'
    second.act(fresh, world.gid, 'delete', {'everyone': True})
    _asks(camera)
    assert {'A', 'D'} <= set(camera.opens()), 'deleting the group alone ends nothing on the camera'
    made = second.create(fresh, 'Нова', 'Сокіл')
    box = meet.hub_id_for(WG['second'], SECRET['second'])
    word = {'node': SECOND, 'key': WG['second'], 'endpoints': ['192.0.2.7:1'], 'ssh': SSH['second'], 'acc': _key('G')}
    second.act(fresh, made['id'], 'hub', dict(word, meet=box, v='2.2.0'))
    monkeypatch.setitem(ACC, 'owner', _key('G'))
    # the new server's own step on the camera: the camera's link goes to it
    conf = (camera.root / 'etc/uhyliant/wg.conf').read_text().replace(WG['owner'], WG['second'])
    assert camera.uhwg('set', stdin=conf).returncode == 0
    camera.uhwg('restart')
    world.sessions['owner'], world.gid = fresh, made['id']
    pc = Pc(world, 'second', world.tmp / 'second-new')
    pc.tunnel.member_now = lambda: False
    for _ in range(3):
        pc.write(camera)
        _asks(camera)
    assert set(camera.opens()) == set('CG'), 'the stolen PC\'s own key and the account key it knew open nothing'
