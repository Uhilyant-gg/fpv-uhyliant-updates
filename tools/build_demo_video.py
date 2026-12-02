"""The teaching flight of «Симуляція польотних показників»: a real FPV flight as a seamless loop, and the
flight data read from that very video.

    python tools/build_demo_video.py

Source: "DJI FPV DRONE flight 3-19-21 Idaho" by Chauncy Earl, CC BY 3.0, Wikimedia Commons. The script
1. cuts 7.67–47.97 s of the flight and fades its last 1.5 s into its start: the loop has no seam;
2. reads the flight from the picture, ten times a second: the horizon's tilt gives the roll, its height the
   pitch, the sideways drift of the far hills the turns; speed, height and the map track follow from those;
3. writes src/app/demo/demo-main.mp4, demo-thermal.mp4, demo-night.mp4 (the same frames as a thermal and
   a night camera), demo-track.json (the data) and src/app/setup-view.jpg (the still shown while loading).
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / 'src' / 'app' / 'demo'
SOURCE = 'https://upload.wikimedia.org/wikipedia/commons/4/44/DJI_FPV_DRONE_flight_3-19-21_Idaho.webm'
START_S, END_S, FADE_S = 7.667, 47.967, 1.5
RATE = 10  # samples a second
W, H = 320, 180
HFOV_DEG = 130.0  # the DJI FPV lens across the picture
UPTILT_DEG = 12.0  # camera tilted up on the frame
# Where the flight is placed on the map: fields west of Kyiv; the pilot stands at HOME.
HOME_LAT, HOME_LON = 50.4105, 30.1210
LAP_TURN_DEG = -45.0  # each lap ends with a left turn...
LAPS = 8  # ...so eight laps go round the pilot


def run(cmd):
    subprocess.run(cmd, check=True)


def make_videos(source):
    a0 = START_S + FADE_S
    graph = (
        f'[0:v]trim=start={a0}:end={END_S},setpts=PTS-STARTPTS[a];'
        f'[0:v]trim=start={START_S}:end={a0},setpts=PTS-STARTPTS[b];'
        f'[a][b]xfade=transition=fade:duration={FADE_S}:offset={END_S - a0 - FADE_S},'
        'scale=960:540,fps=30,format=yuv420p[v]'
    )
    main = DEMO / 'demo-main.mp4'
    enc = ['-c:v', 'libx264', '-preset', 'slow', '-g', '30', '-movflags', '+faststart', '-an']
    run(
        [
            'ffmpeg',
            '-y',
            '-loglevel',
            'error',
            '-i',
            str(source),
            '-filter_complex',
            graph,
            '-map',
            '[v]',
            '-crf',
            '25',
            *enc,
            str(main),
        ]
    )
    thermal = 'format=gray,negate,gblur=sigma=1.2,eq=contrast=1.35:brightness=0.03,format=yuv420p'
    night = (
        'crop=iw*0.9:ih*0.9,scale=960:540,format=gray,eq=brightness=-0.05:contrast=1.4,format=rgb24,'
        'colorchannelmixer=rr=0.15:gg=1.0:bb=0.25,noise=alls=10,format=yuv420p'
    )
    for name, vf in (('demo-thermal.mp4', thermal), ('demo-night.mp4', night)):
        run(['ffmpeg', '-y', '-loglevel', 'error', '-i', str(main), '-vf', vf, '-crf', '27', *enc, str(DEMO / name)])
    run(
        [
            'ffmpeg',
            '-y',
            '-loglevel',
            'error',
            '-ss',
            '2',
            '-i',
            str(main),
            '-frames:v',
            '1',
            '-q:v',
            '3',
            str(ROOT / 'src' / 'app' / 'setup-view.jpg'),
        ]
    )
    return main


def frames(video):
    out = subprocess.run(
        [
            'ffmpeg',
            '-loglevel',
            'error',
            '-i',
            str(video),
            '-vf',
            f'fps={RATE},scale={W}:{H}',
            '-f',
            'rawvideo',
            '-pix_fmt',
            'rgb24',
            '-',
        ],
        check=True,
        capture_output=True,
    ).stdout
    return np.frombuffer(out, np.uint8).reshape(-1, H, W, 3).astype(np.float32)


def horizon(f, rng):
    """The horizon as y = k·x + c (pixels), or None: the first run of ground under the sky, per column."""
    r, b = f[..., 0], f[..., 2]
    sky = (b - r) * 1.5 + (f.mean(axis=2) - 90) * 0.5
    xs, ys = [], []
    for x in range(8, W - 8, 8):
        col = np.convolve(sky[:, x - 2 : x + 3].mean(1), np.ones(5) / 5, 'same') < 5
        for y in range(5, H - 15):
            if col[y : y + 12].all():
                xs.append(x)
                ys.append(y)
                break
    if len(xs) < 8:
        return None
    X, Y = np.array(xs, float), np.array(ys, float)
    best = None
    for _ in range(200):
        i, j = rng.choice(len(X), 2, replace=False)
        k = (Y[j] - Y[i]) / (X[j] - X[i])
        inliers = np.abs(Y - (k * X + Y[i] - k * X[i])) < 4
        if best is None or inliers.sum() > best.sum():
            best = inliers
    if best.sum() < 6:
        return None
    return np.polyfit(X[best], Y[best], 1)


def drift(a, b, top):
    """How far the far hills moved sideways between two frames (pixels): phase correlation."""
    ga, gb = a[:top].mean(2), b[:top].mean(2)
    fa, fb = np.fft.fft2(ga - ga.mean()), np.fft.fft2(gb - gb.mean())
    r = fa * np.conj(fb)
    corr = np.real(np.fft.ifft2(r / (np.abs(r) + 1e-6)))
    dy, dx = np.unravel_index(np.argmax(corr), corr.shape)
    return dx - W if dx > W / 2 else dx


def smooth_loop(values, width):
    """A moving average that wraps around: the loop stays seamless."""
    v = np.asarray(values, float)
    k = np.ones(width) / width
    return np.convolve(np.concatenate([v[-width:], v, v[:width]]), k, 'same')[width:-width]


def read_flight(video):
    f = frames(video)
    n = len(f)
    rng = np.random.default_rng(1)
    roll, pitch = np.zeros(n), np.zeros(n)
    deg_px = HFOV_DEG / W
    last = (0.0, H * 0.3)
    for i in range(n):
        h = horizon(f[i], rng)
        k, c = h if h is not None else last
        last = (k, c)
        roll[i] = -math.degrees(math.atan(k))  # the right side lower: banked left
        y_mid = k * W / 2 + c
        pitch[i] = -(H / 2 - y_mid) * deg_px - UPTILT_DEG  # horizon high in the picture: nose down
    yaw_rate = np.zeros(n)
    for i in range(n):
        top = int(max(30, min(H * 0.6, last[1] + 25)))
        yaw_rate[i] = -drift(f[i], f[(i + 1) % n], top) * deg_px * RATE  # hills move left: turning right
    yaw_rate = np.clip(yaw_rate, -120, 120)
    roll, pitch, yaw_rate = smooth_loop(roll, 5), smooth_loop(pitch, 5), smooth_loop(yaw_rate, 7)
    # The whole lap turns by a whole number of circles, so the heading meets itself at the seam.
    turned = yaw_rate.sum() / RATE
    yaw_rate -= (turned - 360 * round(turned / 360)) / (n / RATE)
    # One video lap is one side of an octagon: during the seam's fade the drone turns 45° left, so after
    # eight laps (about five minutes) it has flown round the pilot and the map track closes.
    t = np.arange(n) / RATE
    ramp = np.clip((t - (n / RATE - FADE_S)) / FADE_S, 0, 1)
    ramp = ramp * ramp * (3 - 2 * ramp)
    heading = (np.cumsum(yaw_rate) / RATE + 35 + LAP_TURN_DEG * ramp) % 360  # 35°: setting off north-east
    roll = roll + 28 * np.sin(np.pi * ramp) * np.sign(LAP_TURN_DEG)
    w = 2 * math.pi / (n / RATE)
    speed = np.clip(9 + 0.35 * (-pitch - 5), 8, 24)  # leaning forward more: faster
    alt = 32 + 6 * np.sin(w * t + 0.4) + 3 * np.sin(2 * w * t + 1.3) + 1.5 * np.sin(5 * w * t)
    climb = np.gradient(alt, 1 / RATE)
    east = np.cumsum(speed * np.sin(np.radians(heading))) / RATE
    north = np.cumsum(speed * np.cos(np.radians(heading))) / RATE
    east, north = east - east[0], north - north[0]  # from the lap's start
    samples = [
        [
            round(t[i], 2),
            round(east[i], 1),
            round(north[i], 1),
            round(alt[i], 1),
            round(heading[i], 1),
            round(roll[i], 1),
            round(pitch[i], 1),
            round(speed[i], 1),
            round(climb[i], 2),
        ]
        for i in range(n)
    ]
    return {
        'source': 'DJI FPV DRONE flight 3-19-21 Idaho — Chauncy Earl, CC BY 3.0',
        'rate': RATE,
        'duration': round(n / RATE, 2),
        'home': {'lat': HOME_LAT, 'lon': HOME_LON},
        'lapTurnDeg': LAP_TURN_DEG,
        'laps': LAPS,
        'fields': ['t', 'east', 'north', 'alt', 'heading', 'roll', 'pitch', 'speed', 'climb'],
        'samples': samples,
    }


def main():
    source = sys.argv[1] if len(sys.argv) > 1 else SOURCE
    video = make_videos(source)
    track = read_flight(video)
    (DEMO / 'demo-track.json').write_text(json.dumps(track, separators=(',', ':')), encoding='utf-8')
    print('done:', track['duration'], 's,', len(track['samples']), 'samples')


if __name__ == '__main__':
    main()
