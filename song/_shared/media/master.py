"""소리 마무리: 웅웅거림과 쇳소리를 깎고 크기를 맞춤. ffmpeg만 씀, GPU 없음 (botsong-growth lib/master.py·master_settings.json에서).

    python -s master.py IN OUT.wav '{"loudness": -14, "side_cut_db": -6, "ring_cut": true}'
"""
import json
import re
import subprocess
import sys

from adaptive_notch import notches

# 만든 노래 64곡의 절반 넘게에 늘 있던 가는 소리(Hz, dB). 모델이 내는 휘파람 같은 소리라 어느 노래에나 깎음
FIXED = [(3533, -8), (5291, -8), (6290, -8), (7641, -9), (8883, -8), (9416, -9), (10582, -10), (11449, -8), (11499, -9), (11815, -10), (12000, -9), (12583, -13),
         (13066, -10), (13641, -8), (15249, -9), (15357, -9), (15750, -9)]
FIXED_WIDTH, OWN_WIDTH = 40, 20  # Hz
OWN = {"min_hz": 2000, "max_hz": 16000, "threshold_db": 7.0, "max_width_hz": 10.0, "depth_below_excess_db": 2.0, "max_depth_db": 14.0, "max_count": 40}


def cuts(found, width) -> str:
    return ",".join(f"equalizer=f={hz}:t=h:w={width}:g={db}" for hz, db in found)


def chain(source: str, asked: dict) -> str:
    steps = []
    if side := float(asked["side_cut_db"]):  # 후렴에서 양옆으로 벌어지는 소리만 줄임. 가운데(목소리)는 그대로
        steps += ["pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0-0.5*c1", f"equalizer=f=2700:t=o:w=2.2:g={side}:c=FR", "pan=stereo|c0=c0+c1|c1=c0-c1"]
    if asked["ring_cut"]:
        steps.append(cuts(FIXED, FIXED_WIDTH))
        own = [(hz, db) for hz, db in notches(source, OWN) if all(abs(hz - other) > 30 for other, _ in FIXED)]  # 이 노래에만 있는 가는 소리
        if own:
            steps.append(cuts(own, OWN_WIDTH))
    return ",".join([*steps, "highpass=f=30", "deesser=i=0.4:m=0.5:f=0.5:s=o", "treble=g=-2.0:f=8000", "lowpass=f=16500",
                     "acompressor=threshold=0.18:ratio=1.8:attack=30:release=300:knee=4:makeup=1.2"])


def loudness(path: str, steps: str = "") -> float:
    """사람 귀로 느끼는 크기(LUFS)."""
    said = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-af", f"{steps}ebur128=framelog=quiet", "-f", "null", "-"], capture_output=True, check=True).stderr.decode("utf-8", "replace")
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", said)[-1])


def finish(source: str, target: str, asked: dict) -> None:
    """곡 전체를 같은 만큼만 키우거나 줄여 크기를 맞춤. 봉우리를 누르면 조금 작아지므로 재서 다시 맞춤.

    loudnorm은 조용한 곳을 올리고 큰 곳을 내려, 후렴이 1절보다 커지던 것이 사라짐(12-17: #5는 후렴이 1.3 컸는데 오히려 1.0 작아짐. 크기도 0.7 빗나감).
    """
    steps, want = chain(source, asked), float(asked["loudness"])
    gain = max(-30.0, min(30.0, want - loudness(source, steps + ",")))
    for _ in range(3):
        peaks = "aresample=192000,alimiter=limit=0.88:level=disabled:attack=5:release=80"  # 표본 사이의 봉우리까지 -1 아래로
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", source, "-af", f"{steps},volume={gain:.2f}dB,{peaks}", "-ar", "48000", "-ac", "2", target], check=True)
        off = want - loudness(target)
        if abs(off) < 0.2 or not -30 < gain + off < 30:
            break
        gain += off


if __name__ == "__main__":
    finish(sys.argv[1], sys.argv[2], json.loads(sys.argv[3]))
