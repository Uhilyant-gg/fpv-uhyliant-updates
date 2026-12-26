"""The virtual camera's file system: a small Linux tree with busybox, like OpenIPC's.

The station's SSH commands run there with a real busybox shell (chroot), so pipes, here-documents, md5sum, sed,
pidof, killall and start-stop-daemon behave as on the camera. A few programs that only a real SSC30KQ has are
small scripts here (cli, ipcinfo, fw_printenv/fw_setenv, majestic) and a few that would touch this computer instead of a
camera are harmless here (reboot, ifconfig up/down, ifup/ifdown, the network restart).

What the station writes stays on disk between runs, like the camera's overlay; «factory reset» rebuilds the tree
(U-Boot's settings stay).

The tree is the official OpenIPC firmware's (OFFICIAL) or OUR own image's (OURS, own_firmware): no majestic, no web
page, no password (SSH keys only), Waybeam with /etc/waybeam.json and json_cli, our agent, guard and S01uhforget in
the image, and S02uhfirstboot taking the station's key and the camera's id from U-Boot's settings at the first start. Like the official OpenIPC firmware since 2026-12 there is no factory password: until a
person sets one on the camera's page (majestic.py: /setup.html) nobody can log in.
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import os
import shutil
import subprocess
import time
from pathlib import Path

from . import majestic, waybeam

OFFICIAL, OURS = "official", "uhyliant"  # firmware.OFFICIAL / OURS
OWN_VERSION = "0.1-virtual"  # firmware_pin.VIRTUAL_OWN

# The official OpenIPC firmware since 2026-12 (the owner's SSC30KQ after «Прошивка з нуля», 2026-12-06): no
# factory password; a person sets one on the camera's page (/setup.html) first. Its host name is <chip>-<sensor>.
NODENAME = "ssc30kq-imx335"
UNCLAIMED_SHADOW = "root:*:19000:0:99999:7:::\n"  # no password: no login at all until the first setup
CMDLINE_FILE = "/etc/vcam/cmdline"  # bound over /proc/cmdline (camera._mount_all)
CMDLINE = (
    "console=ttyS0,115200 panic=20 root=/dev/mtdblock3 init=/init "
    "mtdparts=NOR_FLASH:256k(boot),64k(env),2048k(kernel),8192k(rootfs),-(rootfs_data) "
    "LX_MEM=0xFFE0000 mma_heap=mma_heap_name0,miu=0,sz=0x9E9C000 cma=2M"
)
UBOOT_ENV = "/etc/vcam/uboot.env"  # U-Boot's settings: kept across a flash and a reset (camera.build)
SHADOW_PREFIX = "vcam-pbkdf2$"  # PBKDF2-SHA256 with a salt: <salt hex>$<hash hex>
NEW_PASSWORD = "/tmp/.vcam-newpass"  # chpasswd hands a new password to the virtual camera program here
PBKDF2_ROUNDS = 100_000
AGENT_PATH = "/opt/vcam/uhagent"  # the agent's x86-64 build: runs in place of the station's ARM build
AGENT_UDP_INSIDE = 15770  # the agent listens here; the control-path link passes 5770 to it
FC_PORT = "/dev/ttyS2"  # the MAVLink flight controller (115200, streams)
MSP_PORT = "/dev/ttyS3"  # a quiet Betaflight (57600, answers only when asked)
CRSF_PORT = "/dev/ttyS4"  # Betaflight's CRSF receiver input (420000; console «crsf увімк», silent while off)
POWER_FLAG = "/tmp/.vcam-power"
RELOAD_FLAG = "/tmp/.majestic-reload"
TEMP_FILE = "/etc/vcam/temp"
COPIES = "/etc/vcam/copies"  # what uhupgrade's stand-in says of the two copies (camera.Copies writes it)
DEVICES = ("null", "zero", "random", "urandom", "tty")
# The fields and their order as on the owner's SSC30KQ (official 2.6.12.05-lite, 2026-12-07: a Buildroot build); only
# the version and build are the virtual camera's own (the official build: only a state to flash Uhiles from).
OS_RELEASE = """NAME=Buildroot
VERSION=-gvirtual
ID=buildroot
VERSION_ID=2024.02.10
PRETTY_NAME="Buildroot 2024.02.10"
OPENIPC_VERSION=2.6.virtual
GITHUB_VERSION="virtual camera, master+virtual"
BUILD_OPTION=lite
BUILD_ID=virtual-ssc30kq-lite
BUILD_SHA=0000000000000000000000000000000000000000
BUILD_PLATFORM=ssc30kq_lite
TIME_STAMP=1796497220
"""

OS_RELEASE_OURS = """NAME=Uhiles
ID=openipc
VERSION_ID=2.6
OPENIPC_VERSION=2.6.virtual
BUILD_ID=virtual-ssc30kq-uhyliant
BUILD_OPTION=uhyliant
UHYLIANT_VERSION={version}
GITHUB_VERSION="virtual camera, Uhiles (FPV Uhyliant tools)"
PRETTY_NAME="Uhiles {version} (virtual SSC30KQ)"
""".format(version=OWN_VERSION)


def os_release(kind: str = OFFICIAL, version: str = OWN_VERSION) -> str:
    return OS_RELEASE_OURS.replace(OWN_VERSION, version or OWN_VERSION) if kind == OURS else OS_RELEASE


CLI = r"""#!/bin/sh
# OpenIPC's cli (yaml-cli v0.0.4) on the virtual camera: .section.key in /etc/majestic.yaml (-g get, -s set,
# -d delete; -i / -o another file). It knows only the file: majestic keeps there just what differs from its built-in
# defaults (EMPTY on an untouched camera), so a key at its default — or a whole section — answers nothing, exit 1.
F=/etc/majestic.yaml
usage() {
  printf 'yaml-cli v0.0.4 YAML files values getter/setter/deleter\n\nOptions:\n'
  printf -- '-s, --set\t\tset value to a key\n-g, --get\t\tget key value\n-d, --del\t\tdelete a key\n'
  printf -- '-h, --help\t\tdisplay this help and exit\n-i, --input <file>\tuse input file\n'
  printf -- '-o, --output <file>\tuse output file\n-c, --canonical\t\toutput in the canonical YAML format\n'
  printf -- '-u, --unicode\t\toutput unescaped non-ASCII characters\n'
}
op=; key=; val=; out=
while [ $# -gt 0 ]; do
  case "$1" in
    -g|--get) [ $# -ge 2 ] || { usage >&2; exit 1; }; op=get; key=$2; shift 2 ;;
    -s|--set) [ $# -ge 3 ] || { usage >&2; exit 1; }; op=set; key=$2; val=$3; shift 3 ;;
    -d|--del|--delete) [ $# -ge 2 ] || { usage >&2; exit 1; }; op=del; key=$2; shift 2 ;;
    -i|--input) [ $# -ge 2 ] || { usage >&2; exit 1; }; F=$2; shift 2 ;;
    -o|--output) [ $# -ge 2 ] || { usage >&2; exit 1; }; out=$2; shift 2 ;;
    -c|--canonical|-u|--unicode) shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 1 ;;
  esac
done
[ -n "$op" ] || { usage >&2; exit 1; }
out=${out:-$F}
key=${key#.}; sec=${key%%.*}; name=${key#*.}
[ -n "$sec" ] || exit 1
[ "$sec" = "$key" ] && name=
case "$op" in
  get)
    [ -f "$F" ] || exit 1
    awk -v s="$sec" -v k="$name" '
      /^[^ #][^:]*:/ { cur = substr($0, 1, index($0, ":") - 1); next }
      k == "" && cur == s && /^  / { print; found = 1; next }
      k != "" && cur == s && index($0, "  " k ":") == 1 { v = substr($0, length(k) + 4); sub(/^ /, "", v); print v; found = 1; exit }
      END { exit !found }' "$F" ;;
  set)
    [ -n "$name" ] || exit 1
    [ -f "$F" ] || : > "$F"
    awk -v s="$sec" -v k="$name" -v val="$val" '
      function flush() { if (cur == s && !done) { print "  " k ": " val; done = 1 } }
      /^[^ #][^:]*:/ { flush(); cur = substr($0, 1, index($0, ":") - 1); print; next }
      cur == s && index($0, "  " k ":") == 1 { if (!done) print "  " k ": " val; done = 1; next }
      { print }
      END { flush(); if (!done) { print s ":"; print "  " k ": " val } }' "$F" > "$out.cli" \
      && cat "$out.cli" > "$out"; rc=$?; rm -f "$out.cli"; exit $rc ;;
  del)
    [ -f "$F" ] || exit 1
    awk -v s="$sec" -v k="$name" '
      /^[^ #][^:]*:/ { cur = substr($0, 1, index($0, ":") - 1); if (k == "" && cur == s) next; print; next }
      cur == s && (k == "" || index($0, "  " k ":") == 1) { next }
      { print }' "$F" > "$out.cli" && cat "$out.cli" > "$out"; rc=$?; rm -f "$out.cli"; exit $rc ;;
esac
"""

IPCINFO = f"""#!/bin/sh
# ipcinfo on the virtual camera, answering as on the owner's SSC30KQ + IMX335 (official 2.6.12.05-lite, 2026-12-07):
# its chip name is only the family «ssc33x» (U-Boot's «soc» says ssc30kq), the vendor in lower case.
usage() {{
  echo "Usage: ipcinfo [OPTIONS]"
  echo "Where:"
  echo "  -c, --chip-name           read chip name"
  echo "  -f, --family              read chip family"
  echo "  -v, --vendor              read chip manufacturer"
  echo "  -l, --long-sensor         read sensor model and control line"
  echo "  -s, --short-sensor        read sensor model"
  echo "  -F, --flash-type          read flash type (nor, nand)"
  echo "  -t, --temp                read chip temperature (where supported)"
  echo "  -i, --info                read chip serial (where supported)"
  echo "  -x, --xm-mac              read MAC address (for XM chips)"
  echo "  -S, --streamer            read streamer name"
  echo "  -V, --version             display version"
  echo "  -h, --help                display this help"
}}
case "$1" in
  --temp|-t) v=$(cat {TEMP_FILE} 2>/dev/null || echo 48.5); printf '%.2f\\n' "$v" ;;
  --chip-name|-c) echo ssc33x ;;
  --short-sensor|-s) echo imx335 ;;
  --long-sensor|-l) echo imx335_i2c ;;
  --family|-f) echo infinity6e ;;
  --vendor|-v) echo sigmastar ;;
  --flash-type|-F) echo nor ;;
  --info|-i) echo 000000000000 ;;
  --streamer|-S) echo majestic ;;
  --version|-V) echo "ipcinfo (virtual camera)" ;;
  --xm-mac|-x) exit 1 ;;
  -h|--help) usage ;;
  *) echo "ipcinfo: unrecognized option '$1'"; usage; exit 1 ;;
esac
"""

SET_LOGIN_SH = r"""#!/bin/sh
# chpasswd on the virtual camera: the virtual camera program stores the password's salted PBKDF2 hash in
# /etc/shadow (busybox cannot); the password waits for it in RAM (/tmp) and is gone once stored.
umask 077
while IFS=: read -r user pass; do
  [ "$user" = root ] && [ -n "$pass" ] || continue
  printf '%s' "$pass" > /tmp/.vcam-newpass.tmp && mv /tmp/.vcam-newpass.tmp /tmp/.vcam-newpass
  i=0
  while [ -e /tmp/.vcam-newpass ]; do
    i=$((i + 1)); [ $i -gt 100 ] && { rm -f /tmp/.vcam-newpass; echo "chpasswd: no answer" >&2; exit 1; }
    sleep 0.1
  done
done
"""

LOGIN_PROMPT_SH = r"""#!/bin/sh
# passwd [root] on the virtual camera: the new password twice on stdin.
read -r a; read -r b
[ -n "$a" ] && [ "$a" = "$b" ] || { echo "passwd: password mismatch" >&2; exit 1; }
printf 'root:%s\n' "$a" | chpasswd
"""

MAJESTIC = f"""#!/bin/sh
# Stands for majestic on the virtual camera: the video itself comes from the virtual camera program.
# killall -1 majestic = reload the settings, as on the camera. -v / --help / --activation answer like majestic Lite of
# the official firmware 2026-12.
case "$1" in
  -v|--version) echo "{majestic.VERSION}"; exit 0 ;;
  -h|--help)
    echo "{majestic.VERSION}"
    echo "available options:"
    printf '\\t--logfile <filepath>\\tUse specified filename for log\\n\\t--syslog\\t\\tUse syslog\\n'
    printf '\\t--activation [code]\\tShow the device code and activation state\\n'
    printf '\\t--version\\t\\tShow version\\n\\t--help\\t\\t\\tShow this help\\n'
    exit 0 ;;
  --activation) echo "Device code: VIRTUAL-0000"; echo "Not activated"; exit 1 ;;
esac
trap 'date +%s > {RELOAD_FLAG}' HUP
trap 'exit 0' TERM INT
while :; do sleep 1; done
"""

S95MAJESTIC = """#!/bin/sh
case "$1" in
  start) start-stop-daemon -S -b -q -x /usr/bin/majestic ;;
  stop) killall majestic 2>/dev/null ;;
  restart) killall majestic 2>/dev/null; sleep 1; start-stop-daemon -S -b -q -x /usr/bin/majestic ;;
esac
"""

S40NETWORK = """#!/bin/sh
# The camera's network (virtual camera: only noted, this computer's network is never touched).
echo "$(date) network $1" >> /tmp/.vcam-net.log
"""

POWER = f"""#!/bin/sh
# reboot / poweroff / halt on the virtual camera: the virtual camera program switches the power.
case "${{0##*/}}" in
  reboot) echo reboot > {POWER_FLAG} ;;
  *) echo off > {POWER_FLAG} ;;
esac
"""

UHUPGRADE = f"""#!/bin/sh
# uhupgrade on the virtual camera (our firmware with two copies of itself, camera.Copies): the same words as the real one
# (fpv-uhyliant-firmware, usr/bin/uhupgrade). The virtual camera program restarts it and decides about a trial start.
C={COPIES}
get() {{ sed -n "s/^$1=//p" $C 2>/dev/null; }}
stop() {{ echo "uhu: error=$*"; exit 1; }}
restart() {{ echo "uhu: done=$1"; echo "$2" > {POWER_FLAG}; exit 0; }}
case "$1" in
  status) cat $C; echo "up=$(($(/bin/busybox date +%s) - $(get started)))" ;;
  sysupgrade)  # an older station: sysupgrade --archive=FILE …
    for a in "$@"; do case "$a" in --archive=*) exec sh "$0" install "${{a#--archive=}}" ;; esac; done
    stop package no archive ;;
  install)
    [ "$(get state)" != trial ] || stop trial the running copy is still on trial
    if [ "$(get layout)" != ab ]; then
      [ "$(get able)" = 0 ] || stop cannot "$(get why); nothing was written"
      grep -q uhprobe=ok /proc/cmdline || restart probe probe
      echo "uhu: step=settings percent=0"
    fi
    tar tzf "$2" >/dev/null 2>&1 || stop package not a package
    for p in 0 50 100; do echo "uhu: step=write percent=$p"; sleep 1; done
    restart reboot "copies $2" ;;
  leave) [ "$(get state)" != trial ] || stop trial the running copy is still on trial; restart one-copy one-copy ;;
esac
"""

SYSUPGRADE = f"""#!/bin/sh
# sysupgrade on the virtual camera, like OpenIPC's own on the official builds since 2026-12 (the «split» NOR layout,
# found on the owner's SSC30KQ on 2026-12-07): the whole package (--archive=<.tgz>) and -n (the overlay wiped); a
# separate kernel and rootfs are refused there with the real camera's words and nothing is written. The virtual camera
# program then rebuilds the camera as flashed (like -Fresh: factory state, nothing of the station's, a new SSH key; the
# MAC stays).
printf '\\033[1;33mOpenIPC System Updater v1.0.91\\033[0m\\n\\033[1;36m\\nVendor\\tsigmastar\\nSoC\\tssc30kq\\n'
printf 'Model\\tssc30kq\\nKernel\\tvirtual\\nRootFS\\tvirtual camera\\033[0m\\n\\n'
grep -q '^layout=ab' {COPIES} 2>/dev/null && exec /usr/bin/uhupgrade sysupgrade "$@"
archive=; kernel=; rootfs=; wipe=0
for a in "$@"; do
  case "$a" in
    -h|--help)
      echo "Usage: /usr/sbin/sysupgrade [options]"
      echo "Where:"
      echo "  -k                    Update kernel from online repository."
      echo "  -r                    Update rootfs from online repository."
      echo "      --url=[URL]       Custom URL to update from (.tgz format)."
      echo "      --archive=[FILE]  Custom archive to update from (.tgz format)."
      echo "      --kernel=[FILE]   Update kernel from file (uImage or FIT)."
      echo "      --rootfs=[FILE]   Update rootfs from file (squashfs; rootfs.ubifs on a"
      echo "                        UBIFS NAND camera)."
      echo "  -f, --force_all       Do not validate anything."
      echo "      --force_ver       Write them even when the version is the one installed."
      echo "  -n, --wipe_overlay    Wipe overlay partition."
      echo "  -x, --no_reboot       Do not reboot after updating."
      echo "  -z, --no_update       Do not update self."
      echo "  -h, --help            Display this help and exit."
      exit 0 ;;
    --archive=*) archive=${{a#--archive=}} ;;
    --kernel=*) kernel=${{a#--kernel=}} ;;
    --rootfs=*) rootfs=${{a#--rootfs=}} ;;
    -n) wipe=1 ;;
  esac
done
if [ -n "$kernel" ] || [ -n "$rootfs" ]; then
  echo "This camera runs the split NOR layout and upgrades from firmware.bin (openipc.ssc30kq-nor-lite-split.tgz), not a separate kernel and rootfs. Nothing was written. Aborting."
  echo "Restarting the services stopped for the upgrade"
  exit 0
fi
if [ ! -s "$archive" ] || ! tar tzf "$archive" >/dev/null 2>&1; then echo "sysupgrade: error: firmware archive not found"; exit 1; fi
# Like the real v1.0.91: it reads the SAVED bootargs and cannot size a «${{rootmtd}}» inside the layout (the owner's
# SSC30KQ, 2026-12-07); the station spells the sizes out first (camera_reflash.spell_out_layout).
mp=$(fw_printenv -n bootargs 2>/dev/null | tr ' ' '\\n' | grep '^mtdparts=' | cut -d= -f2-)
case "$mp" in
  '${{'*'}}'|'') ;;
  *'$'*)
    echo "The bootloader passes the kernel a flash layout this upgrade cannot turn into the split one (mtdparts=$mp). The new kernel would look for its root in the old place and not boot. Nothing was written."
    exit 1 ;;
esac
echo "Archive: $archive"
# Its steps as the real v1.0.9x prints them (the window shows them: upgrade_progress), slow enough to be seen.
echo "Stop services, sync files, free up memory"
sleep 3
printf '[1;33m
Firmware (split NOR image)[0m
'
echo "Update firmware from $archive"
echo "Writing firmware.bin at 0x50000"
echo "Written: 50% (3.4 of 6.8 MB)"
sleep 3
echo "Written: 100% (6.8 of 6.8 MB)"
printf '[1;32mFirmware updated[0m
'
echo "Update complete, rebooting"
# The virtual camera program looks at the package (its own test image of the official firmware or of ours): -n = flashed
# from scratch; without it the new firmware with the overlay kept (an update: settings, keys, id and network stay).
if [ $wipe = 1 ]; then echo "flash $archive" > {POWER_FLAG}; else echo "update $archive" > {POWER_FLAG}; fi
"""

DATE = """#!/bin/sh
# date on the virtual camera: setting the clock (-s, from «Підготовка камери») would set this computer's clock: only
# noted. Reading is passed to busybox.
case " $* " in
  *" -s "*) echo "$(/bin/busybox date) date $*" >> /tmp/.vcam-net.log ;;
  *) exec /bin/busybox date "$@" ;;
esac
"""

NETNOTE = """#!/bin/sh
# Would change this computer's network: only noted on the virtual camera. Reading is passed to busybox.
case " $* " in
  *" up "*|*" down "*|*" -a "*|*" add "*|*" del "*) echo "$(date) ${0##*/} $*" >> /tmp/.vcam-net.log ;;
  *) [ "${0##*/}" = ifconfig ] && exec /bin/busybox ifconfig "$@"; echo "$(date) ${0##*/} $*" >> /tmp/.vcam-net.log ;;
esac
"""

START_STOP = f"""#!/bin/sh
# start-stop-daemon on the virtual camera. Our agent's ARM build (what the station put at /usr/bin/uhagent) cannot
# run on this computer: its x86-64 build with the same name runs in its place, with the same config; it listens on
# {AGENT_UDP_INSIDE} and the virtual camera passes the station's port 5770 to it through the control-path link.
case " $* " in
  *" -S "*"-x /usr/bin/uhagent"*)
    # As busybox's: without a pid file it matches by the program, and the image's FC scanner (S00uhfc: the same
    # /usr/bin/uhagent, --scan-fc --hold) counts as «already running»: nothing started.
    case " $* " in *" -p "*) ;; *) pidof uhagent >/dev/null && exit 1 ;; esac
    conf=/etc/uhagent.conf; next=0; pid=""; want=0
    for a in "$@"; do
      [ $next = 1 ] && conf=$a; [ "$a" = "--" ] && next=1
      [ $want = 1 ] && pid=$a; want=0; [ "$a" = "-p" ] && want=1
    done
    [ -f "$conf" ] || exit 1
    umask 077
    sed 's/^udp=.*/udp={AGENT_UDP_INSIDE}/' "$conf" > /tmp/.vcam-agent.conf
    grep -q '^udp=' /tmp/.vcam-agent.conf || echo udp={AGENT_UDP_INSIDE} >> /tmp/.vcam-agent.conf
    echo mi_proc=/tmp/.vcam-mi >> /tmp/.vcam-agent.conf  # waybeam.MI_DIR: /proc here is this computer's
    # The pid file as on the camera (-m -p): a station opened again finds its agent's session by it.
    if [ -n "$pid" ]; then
      /bin/busybox start-stop-daemon -S -b -q -m -p "$pid" -x {AGENT_PATH} -- /tmp/.vcam-agent.conf
    else
      /bin/busybox start-stop-daemon -S -b -q -x {AGENT_PATH} -- /tmp/.vcam-agent.conf
    fi
    rc=$?
    (sleep 2; rm -f /tmp/.vcam-agent.conf) >/dev/null 2>&1 &
    exit $rc ;;
esac
exec /bin/busybox start-stop-daemon "$@"
"""


JSON_CLI = r"""#!/bin/sh
# json_cli on the virtual camera (our image): -g .a.b -i FILE prints the JSON value; -s .a.b VALUE -i FILE sets it
# (VALUE: a JSON value — true, false, null, a number, "a string" — else taken as a plain string). One or two levels,
# in the layout of json.dumps(indent=2), as Waybeam's config is kept.
op=; key=; val=; file=
while [ $# -gt 0 ]; do
  case "$1" in
    -g|--get) [ $# -ge 2 ] || break; op=get; key=$2; shift 2 ;;
    -s|--set) [ $# -ge 3 ] || break; op=set; key=$2; val=$3; shift 3 ;;
    -i|--input) [ $# -ge 2 ] || break; file=$2; shift 2 ;;
    *) break ;;
  esac
done
if [ $# -gt 0 ] || [ -z "$op" ] || [ -z "$file" ] || [ -z "${key#.}" ]; then
  echo "Usage: json_cli -g .key[.key] -i FILE | json_cli -s .key[.key] VALUE -i FILE" >&2; exit 1
fi
case "$val" in
  true|false|null|\"*\") ;;
  *) if ! printf '%s' "$val" | grep -Eq '^-?[0-9]+(\.[0-9]+)?([eE][-+]?[0-9]+)?$'; then
       val="\"$(printf '%s' "$val" | sed 's/\\/\\\\/g; s/"/\\"/g')\""
     fi ;;
esac
if [ $op = get ]; then [ -f "$file" ] || exit 1; else [ -s "$file" ] || echo '{}' > "$file"; fi
JC_OP=$op JC_KEY=${key#.} JC_VAL=$val awk '
  function name_of(s) { sub(/^ *"/, "", s); return substr(s, 1, index(s, "\"") - 1) }
  function value_of(s, n) { sub(/^ *"/, "", s); s = substr(s, length(n) + 4); sub(/,$/, "", s); return s }
  function add_top(n, sec) { if (!(n in kind)) { top[++ntop] = n; kind[n] = sec } }
  function add_key(sec, n) { if (!((sec SUBSEP n) in has)) { has[sec SUBSEP n] = 1; keys[sec SUBSEP (++cnt[sec])] = n } }
  {
    ind = match($0, /[^ ]/) - 1
    if (ind < 1) next
    if (ind == 2) {
      if ($0 ~ /^  }/) { cur = ""; next }
      n = name_of($0); v = value_of($0, n); cur = ""
      if (v == "{") { cur = n; add_top(n, 1) }
      else if (v == "{}") add_top(n, 1)
      else { add_top(n, 0); val["" SUBSEP n] = v }
      next
    }
    if (ind == 4 && cur != "") { n = name_of($0); add_key(cur, n); val[cur SUBSEP n] = value_of($0, n) }
  }
  END {
    k = ENVIRON["JC_KEY"]; dot = index(k, ".")
    sec = dot ? substr(k, 1, dot - 1) : ""; n = dot ? substr(k, dot + 1) : k
    if (ENVIRON["JC_OP"] == "get") {
      if ((sec SUBSEP n) in val) { print val[sec SUBSEP n]; exit 0 }
      exit 1
    }
    if (sec != "") { add_top(sec, 1); if (!kind[sec]) exit 1; add_key(sec, n) }
    else { add_top(n, 0); if (kind[n]) exit 1 }
    val[sec SUBSEP n] = ENVIRON["JC_VAL"]
    print "{"
    for (i = 1; i <= ntop; i++) {
      t = top[i]; c = (i < ntop) ? "," : ""
      if (!kind[t]) { print "  \"" t "\": " val["" SUBSEP t] c; continue }
      if (!cnt[t]) { print "  \"" t "\": {}" c; continue }
      print "  \"" t "\": {"
      for (j = 1; j <= cnt[t]; j++) {
        m = keys[t SUBSEP j]
        print "    \"" m "\": " val[t SUBSEP m] ((j < cnt[t]) ? "," : "")
      }
      print "  }" c
    }
    print "}"
  }' "$file" > "$file.jc" || { rc=$?; rm -f "$file.jc"; exit $rc; }
if [ $op = get ]; then cat "$file.jc"; rm -f "$file.jc"; else mv "$file.jc" "$file"; fi
"""

WAYBEAM = f"""#!/bin/sh
# Stands for Waybeam (our image's encoder): the video itself comes from the virtual camera program, which takes
# {waybeam.CONFIG} again at every start of this program.
trap 'exit 0' TERM INT
date +%s > {waybeam.START_FLAG}.new && mv {waybeam.START_FLAG}.new {waybeam.START_FLAG}
while :; do sleep 1; done
"""

S95WAYBEAM = """#!/bin/sh
case "$1" in
  start) start-stop-daemon -S -b -q -x /usr/bin/waybeam ;;
  stop) killall waybeam 2>/dev/null ;;
  restart) killall waybeam 2>/dev/null; sleep 1; start-stop-daemon -S -b -q -x /usr/bin/waybeam ;;
esac
"""

# Our image 0.2.14+: the camera finds its flight controller itself at every power-on (the image's own S00uhfc /
# S94uhfc, fpv-uhyliant-firmware): `uhagent --scan-fc --hold` over every UART but the console, the result in
# /tmp/uhfc.state, the saved one in /etc/uhfc.conf, the ports then held open. Waybeam waits for it.
S00UHFC = """#!/bin/sh
STATE=/tmp/uhfc.state
case "$1" in
  start)
    rm -f "$STATE"
    ( /usr/bin/uhagent --scan-fc --hold >/dev/null 2>&1; [ -f "$STATE" ] || echo "status=failed" > "$STATE" )       </dev/null >/dev/null 2>&1 &
    ;;
  stop)
    [ -f /tmp/uh-uart-hold.pid ] && kill "$(cat /tmp/uh-uart-hold.pid)" 2>/dev/null
    rm -f /tmp/uh-uart-hold.pid /tmp/uh-uart-boot
    ;;
esac
"""
S94UHFC = """#!/bin/sh
case "$1" in
  start)
    n=0
    while [ ! -f /tmp/uhfc.state ] && [ "$n" -lt 40 ]; do sleep 0.5; n=$((n + 1)); done
    ;;
esac
"""

S01UHFORGET_OURS = f"""#!/bin/sh
# Our image: the station's address is forgotten at every power-on (Waybeam then sends nowhere).
case "$1" in
  start|"")
    json_cli -s .outgoing.enabled false -i {waybeam.CONFIG}
    json_cli -s .outgoing.server '""' -i {waybeam.CONFIG} ;;
esac
"""

S02UHFIRSTBOOT = """#!/bin/sh
# Our image's first start: the station's SSH key(s) and the camera's id from U-Boot's settings (written by the station
# before it flashed this image), then deleted there.
case "$1" in start|"") ;; *) exit 0 ;; esac
keys=$(fw_printenv -n uh_keys 2>/dev/null)
if [ -n "$keys" ]; then
  mkdir -p /root/.ssh && chmod 700 /root/.ssh
  echo "$keys" | tr ';' '\\n' > /root/.ssh/authorized_keys
  chmod 600 /root/.ssh/authorized_keys
  fw_setenv uh_keys
fi
id=$(fw_printenv -n uh_id 2>/dev/null)
if [ -n "$id" ]; then
  echo "$id" > /etc/uhyliant-id
  fw_setenv uh_id
fi
true
"""

UHGUARD_OURS = """#!/bin/sh
# Our image's guard (a stand-in on the virtual camera: only runs).
trap 'exit 0' TERM INT
while :; do sleep 5; done
"""

S99UHGUARD_OURS = """#!/bin/sh
case "$1" in
  start) start-stop-daemon -S -b -q -x /usr/bin/uhguard ;;
  stop) killall uhguard 2>/dev/null ;;
esac
"""

UHAGENT_STUB = """#!/bin/sh
# Our agent's place in the image; the virtual camera runs its x86-64 build (start-stop-daemon stand-in).
echo "uhagent: started through start-stop-daemon on the virtual camera" >&2
exit 1
"""


CRONTAB_EXAMPLE = """#
# Example of job definition:
# .---------------- minute (0 - 59)
# |    .------------- hour (0 - 23)
# |    |      .---------- day of month (1 - 31)
# |    |      |     .------- month (1 - 12) OR jan,feb,mar,apr ...
# |    |      |     |     .---- day of week (0 - 6) (Sunday=0 or 7) OR sun,mon,tue,wed,thu,fri,sat
# |    |      |     |     |
# *    *      *     *     *     command to be executed
#
"""


def uboot_env(mac: str) -> str:
    """U-Boot's environment of an SSC30KQ (16 MiB NOR) with the official firmware 2026-12: the names and the split
    layout's values as on the owner's camera (2026-12-07; kernel 2 MiB at 0x50000, rootfs 8 MiB, the rest the
    overlay)."""
    return f"""baseaddr=0x21000000
baudrate=115200
bootargs=console=ttyS0,115200 panic=20 root=/dev/mtdblock3 init=/init mtdparts=NOR_FLASH:256k(boot),64k(env),2048k(kernel),${{rootmtd}}(rootfs),-(rootfs_data) LX_MEM=${{memlx}} mma_heap=mma_heap_name0,miu=0,sz=${{memsz}} cma=2M
bootcmd=sf probe 0; setenv setargs setenv bootargs ${{bootargs}}; run setargs; sf read ${{baseaddr}} ${{kernaddr}} ${{kernsize}}; bootm ${{baseaddr}}
bootdelay=0
ethact=sstar_emac
gatewayip=192.168.1.1
ipaddr=192.168.1.10
kernaddr=0x50000
kernsize=0x200000
memlx=0xFFE0000
memsz=0x9E9C000
netmask=255.255.255.0
rootaddr=0x250000
rootmtd=8192k
rootsize=0x500000
serverip=192.168.1.1
soc=ssc30kq
stderr=serial
stdin=serial
stdout=serial
totalmem=256M
updatetool=tftpboot
ver=U-Boot 2015.01 (virtual camera)
sensor=imx335
ethaddr={mac}
"""


FW_PRINTENV = f"""#!/bin/sh
# fw_printenv on the virtual camera: U-Boot's settings in {UBOOT_ENV} (a flash or a reset keeps them).
env={UBOOT_ENV}
if [ "$1" = -n ]; then
  line=$(grep "^$2=" $env) || {{ echo "## Error: \\"$2\\" not defined" >&2; exit 1; }}
  echo "${{line#*=}}"
elif [ -n "$1" ]; then
  grep "^$1=" $env || {{ echo "## Error: \\"$1\\" not defined" >&2; exit 1; }}
else
  cat $env
fi
"""

FW_SETENV = f"""#!/bin/sh
# fw_setenv NAME [VALUE] on the virtual camera (no value = removed).
env={UBOOT_ENV}
[ -n "$1" ] || {{ echo "Usage: fw_setenv name [value]" >&2; exit 1; }}
name=$1; shift
grep -v "^$name=" $env > $env.new
[ $# -gt 0 ] && echo "$name=$*" >> $env.new
mv $env.new $env
"""


def scripts(mac: str, kind: str = OFFICIAL) -> dict[str, str]:
    """Path in the tree → script."""
    out = {
        "/usr/bin/ipcinfo": IPCINFO,
        "/usr/sbin/chpasswd": SET_LOGIN_SH,
        "/usr/bin/passwd": LOGIN_PROMPT_SH,
        "/usr/sbin/fw_printenv": FW_PRINTENV,
        "/usr/sbin/fw_setenv": FW_SETENV,
        "/bin/date": DATE,
        "/usr/sbin/sysupgrade": SYSUPGRADE,
        "/sbin/start-stop-daemon": START_STOP,
        "/etc/init.d/S40network": S40NETWORK,
    }
    if kind == OURS:
        out.update(
            {
                "/usr/bin/json_cli": JSON_CLI,
                "/usr/bin/waybeam": WAYBEAM,
                "/usr/bin/uhguard": UHGUARD_OURS,
                "/etc/init.d/S00uhfc": S00UHFC,
                "/etc/init.d/S01uhforget": S01UHFORGET_OURS,
                "/etc/init.d/S94uhfc": S94UHFC,
                "/etc/init.d/S02uhfirstboot": S02UHFIRSTBOOT,
                "/etc/init.d/S95waybeam": S95WAYBEAM,
                "/etc/init.d/S99uhguard": S99UHGUARD_OURS,
            }
        )
    else:
        out.update({"/usr/bin/cli": CLI, "/usr/bin/majestic": MAJESTIC, "/etc/init.d/S95majestic": S95MAJESTIC})
    for name in ("reboot", "poweroff", "halt"):
        out[f"/sbin/{name}"] = POWER
    for name in ("ifconfig", "ifup", "ifdown"):
        out[f"/sbin/{name}"] = NETNOTE
    return out


def busybox_path(cache: Path) -> Path:
    """Ubuntu's ordinary busybox (from the «busybox» package, kept in ``cache``). Not busybox-static: that one is
    built «standalone» — its shell runs its own reboot, chpasswd, ifconfig… even where this camera has harmless
    stand-ins, so «reboot» on the camera would restart this computer's Linux. OpenIPC's busybox is not standalone."""
    target = cache / "busybox"
    if target.is_file():
        return target
    for candidate in ("/usr/bin/busybox", "/bin/busybox"):
        path = Path(candidate)
        if path.is_file() and _dynamic(path):
            cache.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            return target
    work = cache / "download"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        subprocess.run(["apt-get", "download", "busybox"], cwd=work, check=True, capture_output=True, timeout=300)
        deb = next(work.glob("busybox_*.deb"))
        subprocess.run(["dpkg-deb", "-x", str(deb), str(work / "x")], check=True, timeout=60)
        found = next(p for p in (work / "x" / "usr/bin/busybox", work / "x" / "bin/busybox") if p.is_file())
    except (OSError, subprocess.SubprocessError, StopIteration) as error:
        raise SystemExit(f"Не вдалося взяти busybox (apt-get download busybox): {error}") from None
    shutil.copy2(found, target)
    shutil.rmtree(work, ignore_errors=True)
    return target


def _dynamic(path: Path) -> bool:
    return b"ld-linux" in path.read_bytes()[:65536]


def copy_libraries(root: Path, program: Path):
    """The shared libraries a dynamic program needs, into the camera's /lib (and its loader where it asks)."""
    out = subprocess.run(["ldd", str(program)], capture_output=True, text=True, check=True).stdout
    for line in out.splitlines():
        parts = line.split()
        path = next((x for x in parts if x.startswith("/")), "")
        if not path:
            continue
        source = Path(path)
        if "=>" in parts:  # a library: /lib is searched by the loader without any cache
            target = inside(root, "/lib") / source.name
        else:  # the loader itself, at the path written in the program
            target = inside(root, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source.resolve(), target)


def check_not_standalone(root: Path):
    """Never run the camera with a busybox whose shell ignores the stand-ins (see busybox_path)."""
    done = subprocess.run(
        ["chroot", str(root), "/bin/sh", "-c", "type reboot"],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"},
    )
    if "/sbin/reboot" not in done.stdout:
        raise SystemExit(f"busybox камери виконує власні програми замість підмінених: {done.stdout.strip()}")


def inside(root: Path, path: str) -> Path:
    return root / path.lstrip("/")


def build(root: Path, mac: str, busybox: Path, kind: str = OFFICIAL):
    """A fresh tree (the camera as after flashing): no password (waits for its first setup), no station files.
    kind OURS: our own image (no password at all; S02uhfirstboot takes the station's key at the first start)."""
    for d in (
        "bin",
        "sbin",
        "usr/bin",
        "usr/sbin",
        "etc/init.d",
        "etc/crontabs",
        "etc/vcam",
        "tmp",
        "proc",
        "dev",
        "root",
        "overlay",
        "var/run",
        "opt/vcam",
        "sys/class/net/eth0",
    ):
        inside(root, d).mkdir(parents=True, exist_ok=True)
    shutil.copy2(busybox, inside(root, "/bin/busybox"))
    os.chmod(inside(root, "/bin/busybox"), 0o755)
    copy_libraries(root, busybox)
    applets = subprocess.run([str(busybox), "--list-full"], capture_output=True, text=True, check=True).stdout
    for line in applets.split():
        link = inside(root, line)
        if link.name == "busybox" or link.exists() or link.is_symlink():
            continue
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to("/bin/busybox")
    install_scripts(root, mac, kind)
    files = {
        "/etc/os-release": os_release(kind),
        "/etc/hostname": NODENAME + "\n",
        "/etc/passwd": "root:x:0:0:root:/root:/bin/sh\n",
        "/etc/group": "root:x:0:\n",
        "/etc/shadow": UNCLAIMED_SHADOW,
        # As the official firmware 2026-12 (the owner's SSC30KQ): root's crontab only Buildroot's example comments, NTP
        # to pool.ntp.org («Підготовка» switches it off).
        "/etc/crontabs/root": CRONTAB_EXAMPLE,
        "/etc/ntp.conf": "".join(f"server {i}.pool.ntp.org iburst\n" for i in range(4)),
        TEMP_FILE: "48.5\n",
        "/sys/class/net/eth0/address": mac + "\n",
    }
    if kind == OURS:
        files.pop("/etc/crontabs/root")
        files[waybeam.CONFIG] = waybeam.dump(waybeam.default_config())
        files["/usr/bin/uhagent"] = UHAGENT_STUB
    else:
        # EMPTY: majestic runs on its built-in defaults and keeps here only what differs (the owner's camera: 0 bytes).
        files["/etc/majestic.yaml"] = ""
    if not inside(root, UBOOT_ENV).is_file():  # U-Boot's own settings, as the camera has them (camera.build keeps
        files[UBOOT_ENV] = uboot_env(mac)  # an existing one across a flash or a reset)
    for path, text in files.items():
        inside(root, path).write_text(text, encoding="utf-8", newline="\n")
    os.chmod(inside(root, "/etc/shadow"), 0o600)
    if kind != OURS:
        os.chmod(inside(root, "/etc/majestic.yaml"), 0o600)
    if kind == OURS:
        os.chmod(inside(root, "/usr/bin/uhagent"), 0o755)


def install_scripts(root: Path, mac: str, kind: str = OFFICIAL):
    """This tool's stand-ins for the camera's own programs (the «firmware» part, rewritten at every start)."""
    for path, text in scripts(mac, kind).items():
        target = inside(root, path)
        for d in ("bin", "sbin", "usr/bin", "usr/sbin"):  # one program of that name only
            other = inside(root, f"/{d}/{target.name}")
            if other.is_symlink():
                other.unlink()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
        os.chmod(target, 0o755)
    # Read-only on the camera (/rom): the firmware's own description comes with the firmware part too.
    target = inside(root, "/etc/os-release")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(os_release(kind), encoding="utf-8", newline="\n")
    if kind == OURS:  # our image v0.2.11+: Waybeam's lowered bitrate floor, named for the agent
        target = inside(root, waybeam.FLOOR_FILE)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"{waybeam.FLOOR_KBPS}\n", encoding="utf-8", newline="\n")


def _pbkdf2(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS).hex()


def shadow_line(password: str) -> str:
    salt = os.urandom(16)
    return f"root:{SHADOW_PREFIX}{salt.hex()}${_pbkdf2(password, salt)}:19000:0:99999:7:::\n"


def set_password(root: Path, password: str):
    shadow = inside(root, "/etc/shadow")
    try:
        others = [x for x in shadow.read_text(encoding="utf-8").splitlines() if not x.startswith("root:")]
    except OSError:
        others = []
    tmp = shadow.with_name("shadow.vcam")
    tmp.write_text("".join(x + "\n" for x in others) + shadow_line(password), encoding="utf-8", newline="\n")
    os.chmod(tmp, 0o600)
    tmp.replace(shadow)


def claimed(root: Path) -> bool:
    """A password was set on the camera's first-setup page (or by the station later)."""
    return bool(stored_hash(root))


def login_matches(root: Path, password: str) -> bool:
    salt, _, stored = stored_hash(root).partition("$")
    try:
        return bool(stored) and hmac.compare_digest(stored, _pbkdf2(password, bytes.fromhex(salt)))
    except ValueError:
        return False


def stored_hash(root: Path) -> str:
    """<salt>$<hash> of root's password on the camera now ('' when unreadable)."""
    try:
        text = inside(root, "/etc/shadow").read_text(encoding="utf-8")
    except OSError:
        return ""
    for line in text.splitlines():
        parts = line.split(":")
        if parts[0] == "root" and len(parts) > 1 and parts[1].startswith(SHADOW_PREFIX):
            return parts[1][len(SHADOW_PREFIX) :]
    return ""


# --- WireGuard (our image): the real uhwg, with stand-ins for the kernel's link ------------------------------------
# uhwg comes from our firmware's repository at a pinned commit (checked by SHA-256), so the e2e runs the camera's own
# script. `wg` and `ip link` are stand-ins: the «hub» answers a handshake only while the camera points at the hub's
# current address (/etc/vcam/hub_at, written by the e2e acting as the hub PC), which is what matters when the PC
# changes network. curl is this computer's, as on the camera (the rendezvous over HTTP to the e2e's stand-in).
UHWG_COMMIT = "5871f7bd27acc55400a865286ce2def5eaaa4928"
UHWG_SHA256 = "f9e3fb918d890670f5e094d7d98aee723a5043cb7027d477973c3fffbc813f33"
# uhircut (firmware v0.2.8): the IR-cut filter's pins, from the same commit; fw_printenv/fw_setenv are this tool's.
UHIRCUT_SHA256 = "311689b5294d2ea366e0307699830b854d7672d59f034854fdbd673923b06c60"
UHWG_URL = (
    "https://raw.githubusercontent.com/Uhilyant-gg/fpv-uhyliant-firmware/"
    f"{UHWG_COMMIT}/uhyliant/package/uhyliant-base/overlay/usr/bin/uhwg"
)
HUB_AT = "/etc/vcam/hub_at"

WG_STAND_IN = r"""#!/bin/sh
# The virtual camera's `wg`: remembers each peer and its endpoint (/var/run/vcam-wg/peers: «<key> <endpoint|->»). The
# hub (wg.conf's hub_key) shakes hands only while its endpoint is the hub's current address (/etc/vcam/hub_at); the
# bytes received grow every second while it is (the station's heartbeat) and stand still otherwise; the last
# handshake's time stays, as in the kernel. Another peer (a station of the group, plan step 4) never answers here.
S=/var/run/vcam-wg
mkdir -p "$S"
touch "$S/peers"
hub=$(sed -n 's/^hub_key=//p' /etc/uhyliant/wg.conf 2>/dev/null | head -n 1)
keep() { awk -v k="$1" '$1 != k' "$S/peers" >"$S/peers.new"; echo "$1 ${2:--}" >>"$S/peers.new"; mv "$S/peers.new" "$S/peers"; }
case "$1" in
genkey) head -c 32 /dev/urandom | base64 ;;
pubkey) k=$(cat); printf '%s' "$k" | sha256sum | head -c 43 | tr 'abcdef' 'ABCDEF'; echo "=" ;;
set)
	shift 2
	p=
	while [ $# -gt 0 ]; do
		case "$1" in
		listen-port) echo "$2" >"$S/listen"; shift 2 ;;
		private-key | allowed-ips | persistent-keepalive) shift 2 ;;
		peer)
			p=$2
			grep -q "^$p " "$S/peers" || keep "$p" -
			[ "$p" = "$hub" ] && echo "$p" >"$S/peer"
			shift 2 ;;
		endpoint) keep "$p" "$2"; [ "$p" = "$hub" ] && echo "$2" >"$S/endpoint"; shift 2 ;;
		remove) awk -v k="$p" '$1 != k' "$S/peers" >"$S/peers.new"; mv "$S/peers.new" "$S/peers"; shift ;;
		*) shift ;;
		esac
	done ;;
show)
	ep=$(cat "$S/endpoint" 2>/dev/null)
	others=$(awk -v h="$hub" '$1 != h' "$S/peers")
	case "$3" in
	latest-handshakes)
		if [ -n "$ep" ] && [ "$ep" = "$(cat /etc/vcam/hub_at 2>/dev/null)" ]; then date +%s >"$S/hs"; fi
		[ -n "$hub" ] && echo "$hub $(cat "$S/hs" 2>/dev/null || echo 0)"
		echo "$others" | awk 'NF { print $1, 0 }' ;;
	endpoints) [ -n "$hub" ] && echo "$hub $ep"; echo "$others" | awk 'NF { print $1, ($2 == "-" ? "(none)" : $2) }' ;;
	transfer)
		if [ -n "$ep" ] && [ "$ep" = "$(cat /etc/vcam/hub_at 2>/dev/null)" ]; then date +%s >"$S/rx"; fi
		[ -n "$hub" ] && echo "$hub $(cat "$S/rx" 2>/dev/null || echo 0) 0"
		echo "$others" | awk 'NF { print $1, 0, 0 }' ;;
	esac ;;
esac
"""

IP_STAND_IN = r"""#!/bin/sh
# The virtual camera's `ip`: the WireGuard link is a folder in /sys/class/net; the rest is busybox's own.
case "$*" in
"link add dev wg0 type wireguard") mkdir -p /sys/class/net/wg0; rm -rf /var/run/vcam-wg ;;
"link del dev wg0") [ -d /sys/class/net/wg0 ] || exit 1; rm -rf /sys/class/net/wg0 /var/run/vcam-wg ;;
"address add "*" dev wg0" | "link set up dev wg0" | "route replace "*" dev wg0" | "route del "*" dev wg0") ;;
"-6 -o address show scope global") ;;
*) exec /bin/busybox ip "$@" ;;
esac
"""

# The virtual camera's `udhcpc` (firmware v0.2.7: uhwg watch asks DHCP again when the cable comes back): this computer's
# network is never touched. It notes how it was started and «gets» the address the e2e put in /etc/vcam/lease, then
# runs uhwg's hook as OpenIPC's udhcpc script does (default.script.d/uhwg).
UDHCPC_STAND_IN = r"""#!/bin/sh
echo "$*" >>/var/run/vcam-udhcpc.log
lease=$(cat /etc/vcam/lease 2>/dev/null)
[ -n "$lease" ] && interface=eth0 ip="$lease" /usr/bin/uhwg dhcp bound
exit 0
"""


FETCH_TRIES = 4  # an overloaded file server or a failing network is asked again: 2, 4, 8 s apart


def fetch(url: str) -> bytes:
    """The file at ``url``. A server that is overloaded for a moment (5xx, 429) and a network that fails (no route, a timeout,
    a reset) are asked a few times; every other answer (no such file) is the answer. What came is checked by its caller: a
    wrong checksum is never retried."""
    import urllib.error
    import urllib.request

    for attempt in range(1, FETCH_TRIES + 1):
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                return response.read()
        except (OSError, http.client.HTTPException) as error:  # HTTPError and URLError are OSError too
            code = error.code if isinstance(error, urllib.error.HTTPError) else 0
            if (code and code != 429 and not 500 <= code < 600) or attempt == FETCH_TRIES:
                raise
            print(f"{url}: {error}, try {attempt} of {FETCH_TRIES}", flush=True)
            time.sleep(2**attempt)
    raise AssertionError("unreachable")


def uhwg_text(cache: Path, name: str = "uhwg", sha256: str = "") -> str:
    """Our firmware's script /usr/bin/<name> at the pinned commit (downloaded once into ``cache``)."""

    sha256 = sha256 or UHWG_SHA256
    url = UHWG_URL.rsplit("/", 1)[0] + "/" + name
    target = cache / f"{name}-{UHWG_COMMIT[:12]}"
    if not target.is_file():
        data = fetch(url)
        if hashlib.sha256(data).hexdigest() != sha256:
            raise SystemExit(f"{name}: SHA-256 не збігається")
        cache.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    data = target.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        target.unlink()
        raise SystemExit(f"{name}: SHA-256 не збігається")
    return data.decode("utf-8")


def install_wireguard(root: Path, cache: Path, log=print) -> bool:
    """Our image's WireGuard part (see above); False when uhwg or curl could not be had (said in the log, and by the e2e
    right after the first start)."""
    try:
        text = uhwg_text(cache)
        ircut = uhwg_text(cache, "uhircut", UHIRCUT_SHA256)
    except (OSError, http.client.HTTPException, SystemExit) as error:
        log(f"⚠ uhwg не завантажено ({error}): камера без WireGuard, станція бачить її як стару прошивку.")
        return False
    curl = shutil.which("curl")
    if not curl:
        log("⚠ Немає curl: камера без uhwg і WireGuard.")
        return False
    stand_ins = (
        ("/usr/bin/uhwg", text),
        ("/usr/bin/wg", WG_STAND_IN),
        ("/sbin/ip", IP_STAND_IN),
        ("/sbin/udhcpc", UDHCPC_STAND_IN),
        ("/usr/bin/uhircut", ircut),
    )
    for path, body in stand_ins:
        target = inside(root, path)
        for d in ("bin", "sbin", "usr/bin", "usr/sbin"):
            other = inside(root, f"/{d}/{target.name}")
            if other.is_symlink():
                other.unlink()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8", newline="\n")
        os.chmod(target, 0o755)
    target = inside(root, "/usr/bin/curl")
    if not target.is_file():
        shutil.copy2(curl, target)
        copy_libraries(root, Path(curl))
    for name in ("sys/class/net", "var/run"):
        inside(root, name).mkdir(parents=True, exist_ok=True)
    key = inside(root, "/etc/uhyliant/wg.key")
    if not key.is_file():  # S02uhfirstboot makes it on the camera
        key.parent.mkdir(parents=True, exist_ok=True)
        key.write_text(os.urandom(32).hex() + "\n", encoding="ascii")
        os.chmod(key, 0o600)
    return True
