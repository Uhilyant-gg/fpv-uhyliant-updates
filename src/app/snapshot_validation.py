"""Strict validation for portable station snapshots before transactional restore."""

import ipaddress
import json
import re

HOST_RE = re.compile(
    r"^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(?:\.(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?))*\.?$"
)


def valid_host(host):
    host = str(host).strip()
    if not host or '://' in host or '/' in host or '\\' in host or any(c.isspace() for c in host):
        return False
    try:
        ip = ipaddress.ip_address(host)
        return ip.version == 4 and not (ip.is_unspecified or ip.is_multicast)
    except ValueError:
        return bool(HOST_RE.fullmatch(host))


def _int(value, low, high, nullable=False):
    if nullable and value is None:
        return True
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


IDENTITY_BASE = {'device_id', 'verified', 'platform', 'soc', 'sensor', 'firmware', 'majestic', 'evidence'}


def _strs(value):
    return isinstance(value, list) and all(isinstance(x, str) for x in value)


def _dicts(value):
    return isinstance(value, list) and all(isinstance(x, dict) and _json_data(x) for x in value)


# What the station itself writes into a camera's record besides the base identity (devices.py), with its type.
# Before 2.0.52 every one of these made the automatic copy fail (owner, 2026-12-05: «Архів пристроїв»).
IDENTITY_EXTRA = {
    'onboardingState': lambda v: isinstance(v, str) and len(v) <= 40,
    'prepared': lambda v: isinstance(v, dict) and _json_data(v),
    'archive': lambda v: isinstance(v, dict) and _json_data(v),
    'archiveHistory': _dicts,
    'mac': lambda v: isinstance(v, str) and len(v) <= 40,
    'macs': lambda v: _strs(v) and all(len(x) <= 40 for x in v),
    'groupAddedBy': lambda v: isinstance(v, str) and len(v) <= 200,
}
EXTRA_KEY_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,63}$')
EXTRA_MAX_BYTES = 16384


def _json_data(value, depth=0):
    """Plain JSON data (what identity_json holds), not too deep."""
    if depth > 8:
        return False
    if value is None or isinstance(value, (str, bool, int, float)):
        return True
    if isinstance(value, list):
        return all(_json_data(x, depth + 1) for x in value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _json_data(v, depth + 1) for k, v in value.items())
    return False


def _extra_ok(key, value):
    """A key beyond the base identity: a known one must have its type; an unknown one (a newer station's note)
    is kept when it is a plain name with plain JSON data of a modest size."""
    check = IDENTITY_EXTRA.get(key)
    if check is not None:
        return check(value)
    if not EXTRA_KEY_RE.fullmatch(key) or not _json_data(value):
        return False
    try:
        return len(json.dumps(value, ensure_ascii=False)) <= EXTRA_MAX_BYTES
    except (TypeError, ValueError):
        return False


def validate_snapshot(value):
    required = {'devices', 'streams', 'videoProfiles', 'openipcIdentities', 'activeDeviceId'}
    # 'archivedDeviceIds' is optional so snapshots made before the archive stay valid.
    if not isinstance(value, dict) or not required <= set(value) <= required | {'archivedDeviceIds'}:
        return False
    if not all(
        isinstance(value[k], list) for k in ('devices', 'streams', 'videoProfiles', 'openipcIdentities')
    ) or not isinstance(value['activeDeviceId'], str):
        return False
    devices = value['devices']
    ids = set()
    hostports = set()
    # An archived camera may share its old address with the one there now (DHCP gave it on): both stay.
    archived_ids = (
        set(value.get('archivedDeviceIds') or []) if isinstance(value.get('archivedDeviceIds'), list) else set()
    )
    for d in devices:
        if (
            not isinstance(d, dict)
            or set(d) != {'id', 'name', 'type', 'host', 'port', 'connection', 'notes'}
            or not all(isinstance(d.get(k), str) for k in ('id', 'name', 'type', 'host', 'connection', 'notes'))
        ):
            return False
        if (
            not d['id']
            or not valid_host(d['host'])
            or not _int(d['port'], 1, 65535)
            or d['id'] in ids
            or (d['id'] not in archived_ids and (d['host'], d['port']) in hostports)
        ):
            return False
        ids.add(d['id'])
        if d['id'] not in archived_ids:
            hostports.add((d['host'], d['port']))
    if value['activeDeviceId'] and value['activeDeviceId'] not in ids:
        return False
    archived = value.get('archivedDeviceIds', [])
    if not isinstance(archived, list) or any(not isinstance(i, str) or i not in ids for i in archived):
        return False
    if len(archived) != len(set(archived)) or value['activeDeviceId'] in archived:
        return False
    profiles = set()
    names = set()
    for p in value['videoProfiles']:
        required = {'id', 'name', 'codec', 'width', 'height', 'fps', 'bitrate_kbps', 'latency_mode', 'notes'}
        if (
            not isinstance(p, dict)
            or set(p) != required
            or not all(isinstance(p.get(k), str) for k in ('id', 'name', 'codec', 'latency_mode', 'notes'))
        ):
            return False
        if (
            not p['id']
            or not p['name']
            or p['codec'] not in ('h264', 'h265')
            or p['id'] in profiles
            or p['name'] in names
        ):
            return False
        if not all(_int(p[k], 1, 1000000, True) for k in ('width', 'height', 'fps', 'bitrate_kbps')):
            return False
        profiles.add(p['id'])
        names.add(p['name'])
    stream_ids = set()
    device_kinds = set()
    for s in value['streams']:
        required = {'id', 'device_id', 'name', 'kind', 'protocol', 'port', 'path', 'video_profile_id', 'enabled'}
        if (
            not isinstance(s, dict)
            or set(s) != required
            or not all(isinstance(s.get(k), str) for k in ('id', 'device_id', 'name', 'kind', 'protocol', 'path'))
        ):
            return False
        if (
            not s['id']
            or s['device_id'] not in ids
            or not s['name']
            or s['protocol'] not in ('rtsp', 'udp', 'tcp')
            or not s['path'].startswith('/')
            or not _int(s['port'], 1, 65535)
            or not isinstance(s['enabled'], bool)
        ):
            return False
        if s['video_profile_id'] is not None and (
            not isinstance(s['video_profile_id'], str) or s['video_profile_id'] not in profiles
        ):
            return False
        if s['id'] in stream_ids or (s['device_id'], s['kind']) in device_kinds:
            return False
        stream_ids.add(s['id'])
        device_kinds.add((s['device_id'], s['kind']))
    identity_devices = set()
    for i in value['openipcIdentities']:
        if (
            not isinstance(i, dict)
            or not IDENTITY_BASE <= set(i)
            or not all(_extra_ok(k, v) for k, v in i.items() if k not in IDENTITY_BASE)
            or i.get('device_id') not in ids
            or i.get('verified') is not True
            or i['device_id'] in identity_devices
        ):
            return False
        if (
            not all(isinstance(i.get(k), str) for k in ('platform', 'soc', 'sensor', 'firmware', 'majestic'))
            or not isinstance(i.get('evidence'), list)
            or not all(isinstance(e, str) for e in i['evidence'])
        ):
            return False
        identity_devices.add(i['device_id'])
    return True
