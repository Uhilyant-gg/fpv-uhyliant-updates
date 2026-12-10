"""The camera's raw video as it reaches the PC, for a broken-picture diagnosis («мозаїка», owner 2026-12-10).

Reads only: nothing is sent to the camera, nothing on the PC is changed. The station must be CLOSED first (it holds
the video port); the camera keeps pushing its video to this PC, and this tool takes it instead.

    python tools/test_day/video_capture.py capture --seconds 30 --out fan-zone-on.rtpdump      # port 5600
    python tools/test_day/video_capture.py analyze fan-zone-on.rtpdump                         # -> fan-zone-on/

``analyze`` writes next to the dump: ``video.h265`` (the stream as Annex B, to step through frame by frame),
``frames.csv`` (every frame: RTP time, packets, bytes, NAL types, gap before it), ``summary.md`` (lost / reordered
packets, frames missing in the camera's own clock, frames the software decoder called broken, and every frame where
the graphics card's decoder (D3D11VA) differs from the software one, with pictures of both). So it tells apart:
the network (sequence gaps), the camera dropping frames (RTP time jumps with no sequence gap), the encoder (the
software decoder shows the same blocks from a whole stream) and the PC's hardware decoder (only D3D11VA shows them).
"""

from __future__ import annotations

import argparse
import select
import socket
import struct
import sys
import time
from pathlib import Path

RECORD = struct.Struct("!dI")  # arrival time, packet length; then the packet
AUDIO_PT = 98  # Uhiles sends the microphone in the video's own stream
H265_CLOCK = 90000
START = bytes([0, 0, 0, 1])  # Annex B start code


# --- capture ---------------------------------------------------------------------------------------------------------


def own_addresses() -> list[str]:
    """This PC's own IPv4/IPv6 addresses (LAN, WireGuard, …): the camera pushes to one of them. Never a wildcard
    (CodeQL: binding all interfaces); link-local IPv6 is skipped (it needs a scope)."""
    import psutil

    found = []
    for items in psutil.net_if_addrs().values():
        for a in items:
            if a.family in (socket.AF_INET, socket.AF_INET6) and not a.address.lower().startswith("fe80"):
                found.append(a.address.split("%")[0])
    return list(dict.fromkeys(found))


def capture(port: int, seconds: float, out: Path, bind: str | None = None) -> dict:
    """Every UDP packet that reaches ``port`` on this PC's own addresses (or only ``bind``) for ``seconds``."""
    sockets = []
    hosts = [bind] if bind else own_addresses()
    hosts = [h for h in hosts if h]  # never "" (= every interface)
    for host in hosts:
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        try:
            s = socket.socket(family, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16 * 1024 * 1024)
            s.bind((host, port))
            s.setblocking(False)
            sockets.append(s)
        except OSError as error:
            if bind or family == socket.AF_INET:
                for opened in sockets:
                    opened.close()
                raise SystemExit(
                    f"Порт {port} на {host} зайнятий ({error}): закрийте станцію і спробуйте знову."
                ) from error
    if not sockets:
        raise SystemExit("На цьому ПК немає адреси, на яку слухати.")
    count = size = 0
    started = time.monotonic()
    with open(out, "wb") as f:
        while time.monotonic() - started < seconds:
            # select, never a timeout per socket: a quiet IPv6 socket must not hold up the IPv4 one (it did: ~20 a second)
            ready, _w, _x = select.select(sockets, [], [], 0.2)
            for s in ready:
                while True:
                    try:
                        data = s.recv(65536)
                    except (BlockingIOError, InterruptedError):
                        break
                    except OSError:
                        break
                    f.write(RECORD.pack(time.monotonic() - started, len(data)) + data)
                    count += 1
                    size += len(data)
    for s in sockets:
        s.close()
    return {"packets": count, "bytes": size}


def read_dump(path: Path):
    data = Path(path).read_bytes()
    at = 0
    while at + RECORD.size <= len(data):
        t, n = RECORD.unpack_from(data, at)
        at += RECORD.size
        yield t, data[at : at + n]
        at += n


# --- RTP and H.265 ---------------------------------------------------------------------------------------------------


def parse_rtp(data: bytes):
    if len(data) < 12 or data[0] >> 6 != 2:
        return None
    cc = data[0] & 0x0F
    at = 12 + 4 * cc
    if data[0] & 0x10 and len(data) >= at + 4:  # header extension
        at += 4 + 4 * struct.unpack_from("!H", data, at + 2)[0]
    end = len(data)
    if data[0] & 0x20 and end > at:  # padding
        end -= data[-1]
    if at > end:
        return None
    return {
        "pt": data[1] & 0x7F,
        "marker": bool(data[1] & 0x80),
        "seq": struct.unpack_from("!H", data, 2)[0],
        "ts": struct.unpack_from("!I", data, 4)[0],
        "ssrc": struct.unpack_from("!I", data, 8)[0],
        "payload": data[at:end],
    }


def nal_type(nal: bytes) -> int:
    return (nal[0] >> 1) & 0x3F if nal else -1


class Depacketizer:
    """RFC 7798 (single NAL, aggregation 48, fragmentation 49) to Annex B; a fragment with a hole is dropped whole."""

    def __init__(self):
        self._fu: bytearray | None = None
        self._fu_seq = None

    def push(self, payload: bytes, seq: int) -> list[bytes]:
        if len(payload) < 2:
            return []
        t = nal_type(payload)
        if t == 48:
            out, at = [], 2
            while at + 2 <= len(payload):
                n = struct.unpack_from("!H", payload, at)[0]
                at += 2
                out.append(bytes(payload[at : at + n]))
                at += n
            return out
        if t == 49:
            if len(payload) < 3:
                return []
            fu = payload[2]
            if fu & 0x80:
                head = bytes([(payload[0] & 0x81) | ((fu & 0x3F) << 1), payload[1]])
                self._fu = bytearray(head + payload[3:])
            elif self._fu is not None and self._fu_seq is not None and seq == (self._fu_seq + 1) & 0xFFFF:
                self._fu += payload[3:]
            else:
                self._fu = None
            self._fu_seq = seq
            if fu & 0x40 and self._fu is not None:
                nal, self._fu = bytes(self._fu), None
                return [nal]
            return []
        return [bytes(payload)]


def frames_of(path: Path) -> dict:
    """The dump as video frames: every frame's packets, bytes, NAL types; lost/reordered packets; Annex B stream."""
    packets = [(t, p) for t, raw in read_dump(path) if (p := parse_rtp(raw)) is not None]
    video = [(t, p) for t, p in packets if p["pt"] != AUDIO_PT and len(p["payload"]) > 2]
    by_ssrc: dict[int, int] = {}
    for _t, p in video:
        by_ssrc[p["ssrc"]] = by_ssrc.get(p["ssrc"], 0) + 1
    ssrc = max(by_ssrc, key=by_ssrc.get) if by_ssrc else None
    video = [(t, p) for t, p in video if p["ssrc"] == ssrc]
    lost = reordered = dup = 0
    seen = set()
    top = None
    for _t, p in video:
        s = p["seq"]
        if s in seen:
            dup += 1
            continue
        seen.add(s)
        if top is None:
            top = s
            continue
        d = (s - top) & 0xFFFF
        if d == 0 or d > 0x8000:
            reordered += 1
            continue
        lost += d - 1
        top = s
    lost -= reordered  # a late packet was counted as lost when the gap opened
    ext, last, keyed = None, None, {}
    for t, p in video:  # sequence numbers unwrapped in arrival order (a capture can pass 65535)
        ext = 0 if ext is None else ext + (((p["seq"] - last + 0x8000) & 0xFFFF) - 0x8000)
        last = p["seq"]
        keyed.setdefault(ext, (t, p))
    keys = sorted(keyed)
    ordered = [
        (keyed[k][0], keyed[k][1], k - prev - 1 if prev is not None else 0) for prev, k in zip([None, *keys], keys)
    ]
    dep = Depacketizer()
    frames: list[dict] = []
    annexb = bytearray()
    cur = None
    for t, p, hole in ordered:
        if cur is None or p["ts"] != cur["ts"]:
            cur = {
                "ts": p["ts"],
                "arrive": t,
                "packets": 0,
                "bytes": 0,
                "nals": [],
                "marker": False,
                "first_seq": p["seq"],
                "lost": 0,
            }
            frames.append(cur)
        cur["lost"] += hole  # packets missing just before this one (a hole across two frames counts on the later)
        cur["packets"] += 1
        cur["bytes"] += len(p["payload"])
        cur["marker"] |= p["marker"]
        for nal in dep.push(p["payload"], p["seq"]):
            cur["nals"].append(nal_type(nal))
            annexb += b"\x00\x00\x00\x01" + nal
    deltas = [((b["ts"] - a["ts"]) & 0xFFFFFFFF) for a, b in zip(frames, frames[1:])]
    step = sorted(deltas)[len(deltas) // 2] if deltas else 0
    for f, d in zip(frames[1:], deltas):
        f["gap"] = d
    missing = sum(max(0, round(d / step) - 1) for d in deltas if step) if step else 0
    return {
        "packets": len(video),
        "audio": sum(1 for _t, p in packets if p["pt"] == AUDIO_PT),
        "other": len(packets) - len(video) - sum(1 for _t, p in packets if p["pt"] == AUDIO_PT),
        "lost": max(0, lost),
        "reordered": reordered,
        "duplicates": dup,
        "frames": frames,
        "step": step,
        "missing": missing,
        "annexb": bytes(annexb),
    }


# --- decoding --------------------------------------------------------------------------------------------------------


def decode(stream: Path, hw: bool):
    """Every decoded frame as a gray numpy array + FFmpeg's complaints; None when this decoder cannot open."""
    import av
    import numpy as np

    kwargs = {}
    if hw:
        try:
            from av.codec.hwaccel import HWAccel

            kwargs["hwaccel"] = HWAccel(device_type="d3d11va", allow_software_fallback=False)
        except Exception:  # noqa: BLE001 - no hardware decoding here
            return None
    frames, errors = [], []
    try:
        with av.logging.Capture() as logs:
            with av.open(str(stream), format="hevc", **kwargs) as container:
                s = container.streams.video[0]
                s.codec_context.flags |= getattr(av.codec.context.Flags, "output_corrupt", 0)
                for frame in container.decode(s):
                    if hw and frame.format.name == "d3d11":
                        frame = frame.reformat(format="nv12")
                    frames.append(np.asarray(frame.to_ndarray(format="gray"), dtype=np.uint8))
        errors = [f"{m[2]}".strip() for m in logs if m[0] <= av.logging.ERROR]
    except Exception as error:  # noqa: BLE001 - say why, the rest of the analysis stands
        if not frames:
            return {"error": str(error), "frames": [], "errors": errors}
        errors.append(str(error))
    return {"frames": frames, "errors": errors, "error": ""}


def psnr(a, b) -> float:
    import numpy as np

    mse = float(np.mean((a.astype(np.int16) - b.astype(np.int16)) ** 2))
    return 99.0 if mse == 0 else 10 * np.log10(255 * 255 / mse)


def sdp_parameter_sets(sdp: Path) -> bytes:
    """VPS/SPS/PPS from an SDP (the station's push-video/*-ps.sdp) as Annex B: our camera sends them only with a full
    frame, which comes only when someone asks, so a capture without one starts with these and heals by intra refresh."""
    import base64
    import re

    text = Path(sdp).read_text(encoding="utf-8", errors="replace")
    out = b""
    for key in ("vps", "sps", "pps"):
        m = re.search(rf"sprop-{key}=([A-Za-z0-9+/=]+)", text)
        if m:
            out += START + base64.b64decode(m.group(1))
    return out


def analyze(dump: Path, out: Path | None = None, hw: bool = True, params: Path | None = None) -> dict:
    out = Path(out) if out else Path(dump).with_suffix("")
    out.mkdir(parents=True, exist_ok=True)
    info = frames_of(dump)
    stream = out / "video.h265"
    stream.write_bytes((sdp_parameter_sets(params) if params else b"") + info["annexb"])
    with open(out / "frames.csv", "w", encoding="utf-8") as f:
        f.write("n;rtp_ts;arrive_s;packets;lost;bytes;gap;nal_types\n")
        for n, fr in enumerate(info["frames"]):
            types = ",".join(str(t) for t in fr["nals"])
            f.write(
                f"{n};{fr['ts']};{fr['arrive']:.4f};{fr['packets']};{fr['lost']};{fr['bytes']};{fr.get('gap', '')};{types}\n"
            )
    sw = decode(stream, hw=False)
    hwd = decode(stream, hw=True) if hw else None
    differ = []
    if hwd and hwd.get("frames") and sw.get("frames"):
        from PIL import Image

        for n, (a, b) in enumerate(zip(sw["frames"], hwd["frames"])):
            if a.shape == b.shape and (p := psnr(a, b)) < 40:
                differ.append((n, round(p, 1)))
                if len(differ) <= 20:
                    Image.fromarray(a).save(out / f"frame{n:05d}-software.png")
                    Image.fromarray(b).save(out / f"frame{n:05d}-d3d11va.png")
    sizes = [fr["bytes"] for fr in info["frames"]]
    lines = [
        f"# {Path(dump).name}",
        "",
        f"- Пакетів відео: {info['packets']} (звук: {info['audio']}, інше: {info['other']})",
        f"- Загублено в мережі: {info['lost']} · не по черзі: {info['reordered']} · двічі: {info['duplicates']}",
        f"- Кадрів: {len(info['frames'])}, крок часу {info['step']} ({H265_CLOCK / info['step']:.1f} к/с)"
        if info["step"]
        else f"- Кадрів: {len(info['frames'])}",
        f"- Кадрів, яких камера не надіслала (стрибок часу без дірки в номерах): {info['missing']}",
        f"- Бітрейт ≈ {_kbps(info['frames'], info['step'])} кбіт/с",
        f"- Найбільший кадр {max(sizes, default=0)} Б, середній {round(sum(sizes) / len(sizes)) if sizes else 0} Б",
        f"- Програмний декодер: {len(sw['frames'])} кадрів, скарг FFmpeg: {len(sw['errors'])}"
        + (f" ({sw['error']})" if sw.get("error") else ""),
    ]
    lines += [f"  - {e}" for e in sw["errors"][:20]]
    if hwd is None:
        lines.append("- D3D11VA: недоступний на цьому ПК")
    else:
        lines.append(
            f"- D3D11VA: {len(hwd['frames'])} кадрів, скарг: {len(hwd['errors'])}; відрізняється від програмного: "
            f"{len(differ)} кадрів" + (f" ({hwd['error']})" if hwd.get("error") else "")
        )
        lines += [f"  - кадр {n}: PSNR {p} дБ" for n, p in differ[:20]]
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        **{k: v for k, v in info.items() if k not in ("annexb",)},
        "software": sw,
        "hardware": hwd,
        "differ": differ,
    }


def _kbps(frames, step) -> int:
    if not frames or not step:
        return 0
    return round(sum(f["bytes"] for f in frames) * 8 / (len(frames) * step / H265_CLOCK) / 1000)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("capture", help="записати відео камери (станцію спершу закрити)")
    c.add_argument("--port", type=int, default=5600)
    c.add_argument("--seconds", type=float, default=30)
    c.add_argument("--bind", default=None, help="лише ця адреса ПК (типово — усі власні адреси ПК)")
    c.add_argument("--out", type=Path, required=True)
    a = sub.add_parser("analyze", help="розібрати записане")
    a.add_argument("dump", type=Path)
    a.add_argument("--out", type=Path)
    a.add_argument("--no-hw", action="store_true")
    a.add_argument("--params", type=Path, help="SDP з sprop-vps/sps/pps, коли в записі немає повного кадру")
    args = ap.parse_args(argv)
    if args.cmd == "capture":
        print(f"Записую {args.seconds:.0f} с з порту {args.port}…", flush=True)
        r = capture(args.port, args.seconds, args.out, args.bind)
        print(f"Готово: {r['packets']} пакетів, {r['bytes'] // 1024} КБ → {args.out}")
        return 0 if r["packets"] else 1
    r = analyze(args.dump, args.out, hw=not args.no_hw, params=args.params)
    print((Path(args.out) if args.out else args.dump.with_suffix("")) / "summary.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
