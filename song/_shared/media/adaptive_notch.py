"""Find the narrow tones a song carries all the way through and return notches for them (12-06, the owner: "허밍
부분에서 쇳소리가 나는데 확인해봐"). The fixed list in master_settings.json came from 64 songs (lines in at least half
of them); each song has more of its own (11748, 10998, 9251, 4699 Hz … in the housewarming and Sunday songs), and a
held hum or "아멘" vocalise leaves them uncovered (87 narrow peaks in a hum window vs 7-26 in sung ones). So the
song's own long-term spectrum is read and every bin standing far above its neighbourhood gets a narrow cut.
Settings: "adaptive_notch" in master_settings.json.

    python adaptive_notch.py SONG      -> prints the notches it would use"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

SR, N = 48000, 65536
# max_width_hz: the generator's tones are 3-8 Hz wide at -6 dB, a song's own held notes 14-30 Hz (vibrato), so only
# the narrow ones are cut (12-06: 2200-3522 Hz lines in the housewarming song were its own C-major notes)
DEFAULTS = {"min_hz": 2000, "max_hz": 16000, "threshold_db": 7.0, "depth_below_excess_db": 2.0, "max_depth_db": 14.0,
            "max_count": 40, "neighbourhood_hz": 350, "min_gap_hz": 30, "max_width_hz": 10.0}


def width_hz(db, i, drop=6.0):
    lo = hi = i
    while lo > 0 and db[lo] > db[i] - drop:
        lo -= 1
    while hi < len(db) - 1 and db[hi] > db[i] - drop:
        hi += 1
    return (hi - lo) * SR / N


def notches(path, settings=None):
    s = {**DEFAULTS, **(settings or {})}
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    y = np.frombuffer(raw, dtype=np.float32)
    win = np.hanning(N)
    p = np.mean([np.abs(np.fft.rfft(y[i:i + N] * win)) ** 2 for i in range(0, len(y) - N, N // 2)], axis=0)
    f = np.fft.rfftfreq(N, 1 / SR)
    db = 10 * np.log10(p + 1e-12)
    w = int(s["neighbourhood_hz"] / (SR / N)) | 1
    local = np.median(sliding_window_view(np.pad(db, w // 2, mode="edge"), w), axis=1)
    excess = db - local
    band = (f >= s["min_hz"]) & (f < s["max_hz"])
    found = []
    for i in np.argsort(excess)[::-1]:
        if not band[i] or excess[i] < s["threshold_db"] or len(found) >= s["max_count"]:
            if excess[i] < s["threshold_db"]:
                break
            continue
        if width_hz(db, i) > s["max_width_hz"]:
            continue
        if all(abs(f[i] - g) > s["min_gap_hz"] for g, _ in found):
            depth = min(s["max_depth_db"], excess[i] - s["depth_below_excess_db"])
            found.append((round(float(f[i])), -round(float(depth), 1)))
    return sorted(found)


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    cfg = json.loads((here / "master_settings.json").read_text(encoding="utf-8")).get("adaptive_notch", {})
    for n in notches(sys.argv[1], cfg):
        print(n)
