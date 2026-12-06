"""Builds ZeroTier One 1.14.2 for the camera (owner, 2026-12-06, option «А»): the station installs it itself.

The official OpenIPC SSC30KQ builds carry no ZeroTier, so «Підготовка камери» copies this program onto the camera
(like the agent). Only 1.14.2 (licence: see CLAUDE.md «ZeroTier licence»; never 1.16+): the source tarball is pinned
by its SHA-256 and refused otherwise. Built with zig (no make, works on Windows and Linux), static, musl:

    python tools/build_zerotier.py          the camera's build (ARMv7)   → src/app/agent/zerotier-one-armv7
    python tools/build_zerotier.py --x86    for the virtual camera (x86-64) → build/zerotier-one-x86_64

One program: started as «zerotier-cli» / «zerotier-idtool» (a symlink) it behaves as those.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tarfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.14.2"
URL = f"https://github.com/zerotier/ZeroTierOne/archive/refs/tags/{VERSION}.tar.gz"
SHA256 = "c2f64339fccf5148a7af089b896678d655fbfccac52ddce7714314a59d7bddbb"
BUILD = ROOT / "build" / "zerotier"
TARGETS = {
    "arm": (
        ROOT / "src" / "app" / "agent" / "zerotier-one-armv7",
        ["-target", "arm-linux-musleabihf", "-mcpu=cortex_a7"],
    ),
    "x86": (ROOT / "build" / "zerotier-one-x86_64", ["-target", "x86_64-linux-musl"]),
}

CORE = """AES AES_aesni AES_armcrypto C25519 Capability CertificateOfMembership CertificateOfOwnership Identity
IncomingPacket InetAddress Membership Metrics Multicaster Network NetworkConfig Node OutboundMulticast Packet Path Peer
Poly1305 Revocation Salsa20 SelfAwareness SHA512 Switch Tag Topology Trace Utils Bond PacketMultiplexer"""
SOURCES = (
    [f"node/{name}.cpp" for name in CORE.split()]
    + [
        "controller/EmbeddedNetworkController.cpp",
        "controller/DBMirrorSet.cpp",
        "controller/DB.cpp",
        "controller/FileDB.cpp",
        "controller/LFDB.cpp",
        "osdep/EthernetTap.cpp",
        "osdep/ManagedRoute.cpp",
        "osdep/Http.cpp",
        "osdep/OSUtils.cpp",
        "osdep/LinuxEthernetTap.cpp",
        "osdep/LinuxNetLink.cpp",
        "osdep/PortMapper.cpp",
        "service/SoftwareUpdater.cpp",
        "service/OneService.cpp",
        "one.cpp",
        "ext/http-parser/http_parser.c",
    ]
    + [
        f"ext/miniupnpc/{name}.c"
        for name in (
            "connecthostport igd_desc_parse minisoap minissdpc miniupnpc miniwget minixml portlistingparse receivedata "
            "upnpcommands upnpdev upnperrors upnpreplyparse"
        ).split()
    ]
    + ["ext/libnatpmp/natpmp.c", "ext/libnatpmp/getgateway.c"]
)

DEFS = [
    "-DNDEBUG",
    "-DZT_USE_MINIUPNPC",
    "-DMINIUPNP_STATICLIB",
    "-DMINIUPNPC_SET_SOCKET_TIMEOUT",
    "-DMINIUPNPC_GET_SRC_ADDR",
    "-D_BSD_SOURCE",
    "-D_DEFAULT_SOURCE",
    "-D_XOPEN_SOURCE=600",
    '-DOS_STRING="Linux"',
    '-DMINIUPNPC_VERSION_STRING="2.0"',
    '-DUPNP_VERSION_STRING="UPnP/1.1"',
    "-DENABLE_STRNATPMPERR",
    "-DZT_BUILD_PLATFORM=1",
    '-DZT_SOFTWARE_UPDATE_DEFAULT="disable"',
    "-D_MT_ALLOCATOR_H",
    "-D_POOL_ALLOCATOR_H",
    "-D_EXTPTR_ALLOCATOR_H",
    "-D_DEBUG_ALLOCATOR_H",
]


def source_dir() -> Path:
    """The pinned 1.14.2 source, downloaded once into build/zerotier and checked by SHA-256."""
    BUILD.mkdir(parents=True, exist_ok=True)
    archive = BUILD / f"ZeroTierOne-{VERSION}.tar.gz"
    if not archive.exists() or hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
        with urllib.request.urlopen(URL, timeout=120) as response:
            data = response.read()
        digest = hashlib.sha256(data).hexdigest()
        if digest != SHA256:
            raise SystemExit(f"ZeroTier {VERSION}: SHA-256 {digest} is not the pinned {SHA256}")
        archive.write_bytes(data)
    tree = BUILD / f"ZeroTierOne-{VERSION}"
    if not (tree / "one.cpp").exists():
        with tarfile.open(archive) as tar:
            tar.extractall(BUILD, filter="data")
    return tree


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    arch = "x86" if "--x86" in argv else "arm"
    out, target = TARGETS[arch]
    tree = source_dir()
    objects = BUILD / f"obj-{arch}"
    zig = [sys.executable, "-m", "ziglang"]
    includes = [
        "-isystem",
        str(tree / "ext"),
        "-I",
        str(tree / "ext/prometheus-cpp-lite-1.0/core/include"),
        "-I",
        str(tree / "ext/prometheus-cpp-lite-1.0/simpleapi/include"),
    ]

    def compile_one(relative: str) -> tuple[str, int, str]:
        source = tree / relative
        obj = objects / (relative.replace("/", "_") + ".o")
        if obj.exists() and obj.stat().st_mtime >= source.stat().st_mtime:
            return relative, 0, ""
        obj.parent.mkdir(parents=True, exist_ok=True)
        cpp = relative.endswith(".cpp")
        command = [*zig, "c++" if cpp else "cc", *target, "-Os", "-pthread", "-w", *includes, *DEFS]
        command += ["-std=c++17"] if cpp else []
        command += ["-c", str(source), "-o", str(obj)]
        result = subprocess.run(command, capture_output=True, text=True)
        return relative, result.returncode, result.stderr

    with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
        failed = [(name, err) for name, code, err in pool.map(compile_one, SOURCES) if code]
    for name, err in failed:
        print(f"--- {name}\n{err}", file=sys.stderr)
    if failed:
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    link = [*zig, "c++", *target, "-static", "-s", "-pthread", "-o", str(out)]
    link += [str(objects / (name.replace("/", "_") + ".o")) for name in SOURCES]
    result = subprocess.run(link)
    if result.returncode == 0:
        # ZeroTier's own licence travels with the program (the package carries src/app/agent).
        licence = out.parent / "zerotier-LICENSE.txt"
        licence.write_bytes((tree / "LICENSE.txt").read_bytes())
        print(f"ZeroTier {VERSION}: {out} ({out.stat().st_size // 1024} KB)")
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
