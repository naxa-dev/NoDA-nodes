"""다 된 영상을 잼: 크기, 길이, 소리 크기, 소리가 원래 노래의 그 자리와 맞는지, 검은 화면. 그리고 초를 적은 모음 그림.

    python -s check.py ASK.json ANSWER.json
"""
import json
from pathlib import Path
import re
import subprocess
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT = Path(__file__).parent.parent / "fonts" / "Pretendard-ExtraBold.otf"
RATE = 8000


def sound(ffmpeg: str, path: str, start: float, seconds: float) -> np.ndarray:
    raw = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}", "-i", path, "-vn", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.float32)


def late(a: np.ndarray, b: np.ndarray) -> float | None:
    """b가 a보다 몇 초 늦는지. 같은 소리로 보이지 않으면 None."""
    n = min(len(a), len(b))
    if n < RATE:
        return None
    a, b = a[:n] - a[:n].mean(), b[:n] - b[:n].mean()
    both = np.fft.irfft(np.fft.rfft(b, 2 * n) * np.conj(np.fft.rfft(a, 2 * n)))
    at = int(np.argmax(both))
    like = both[at] / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9)
    return None if like < .5 else (at if at < n else at - 2 * n) / RATE


def sheets(video: str, times: list[float], folder: Path, columns: int, rows: int) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    film, pictures = cv2.VideoCapture(video), []
    for t in times:
        film.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = film.read()
        if ok:
            k = 360 / min(frame.shape[:2])
            small = Image.fromarray(cv2.cvtColor(cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB))
            d = ImageDraw.Draw(small)
            d.rectangle((0, 0, 88, 32), fill=(0, 0, 0))
            d.text((8, 2), f"{t:.1f}초", font=ImageFont.truetype(str(FONT), 24), fill=(255, 255, 255))
            pictures.append(small)
    each = columns * rows
    for number in range(0, len(pictures), each):
        some = pictures[number:number + each]
        w, h = some[0].size
        page = Image.new("RGB", (w * columns, h * -(-len(some) // columns)), (20, 20, 24))
        for k, one in enumerate(some):
            page.paste(one, (k % columns * w, k // columns * h))
        page.save(folder / f"{number // each + 1}.jpg", quality=86)


def main() -> None:
    asked = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    video, ffmpeg = asked["video"], asked["ffmpeg"]
    info = json.loads(subprocess.run([asked["ffprobe"], "-v", "error", "-show_entries", "format=duration,size:stream=codec_type,width,height", "-of", "json", video], capture_output=True, text=True).stdout or "{}")
    streams = info.get("streams", [])
    film = next((one for one in streams if one["codec_type"] == "video"), {})
    seconds = float(info.get("format", {}).get("duration", 0))
    found = {"width": film.get("width", 0), "height": film.get("height", 0), "seconds": seconds, "bytes": int(info.get("format", {}).get("size", 0)),
             "has_sound": any(one["codec_type"] == "audio" for one in streams), "loud": None, "late": None, "black": []}
    if film and seconds:
        said = subprocess.run([ffmpeg, "-hide_banner", "-i", video, "-vf", "blackdetect=d=0.25:pix_th=0.06", "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
        found["black"] = [[float(a), float(b)] for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", said) if float(a) < seconds - 1.2]  # 끝에서 어두워지는 것은 빼고
        if levels := re.findall(r"I:\s+(-?[\d.]+) LUFS", said):
            found["loud"] = float(levels[-1])
        if asked.get("sound") and found["has_sound"]:
            length = min(20.0, seconds - 1.5)
            found["late"] = late(sound(ffmpeg, asked["sound"], asked["start"] + .5, length), sound(ffmpeg, video, .5, length))
        count = min(asked["most"], max(6, round(seconds / 2)))
        times = sorted({round(float(one), 1) for one in [.8, *np.linspace(0, seconds, count + 2)[1:-1], seconds - 1]})
        sheets(video, times, Path(asked["sheets"]), asked["columns"], asked["rows"])
    Path(sys.argv[2]).write_text(json.dumps(found), encoding="utf-8")


if __name__ == "__main__":
    main()
