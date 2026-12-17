"""영상 만들기. cv2·PIL·numpy·librosa가 있는 따로 된 파이썬으로 돎(NoDA 파이썬에는 없음).

    python -s render.py ASK.json

여러 프로세스가 토막을 나눠 그려 이어 붙임. ASK는 nodes/make가 적음: 크기, 장면(언제 어느 그림), 자막, 글, 소리.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, as_completed
import json
import math
from pathlib import Path
import random
import re
import subprocess
import sys

import cv2
import numpy as np
from PIL import Image

import draw
import motion
import size
from size import px

CAMERAS = {"push_in": dict(z=(1.0, 1.08)), "pull_out": dict(z=(1.1, 1.0)), "pan_right": dict(z=(1.12, 1.12), cx=(.42, .58)), "pan_left": dict(z=(1.12, 1.12), cx=(.58, .42)),
           "tilt_up": dict(z=(1.12, 1.12), cy=(.58, .42)), "tilt_down": dict(z=(1.12, 1.12), cy=(.42, .58)), "drift": dict(z=(1.04, 1.1), cx=(.46, .54), cy=(.53, .47)), "roll": dict(z=(1.08, 1.1), rot=(-1.6, 1.6))}
CLOSER = dict(z=(1.34, 1.42), cy=(.4, .4))  # 같은 그림을 한 번 더 쓸 때: 가까이
# 이름: (무게, 길이(초), 고를 방향). 큰 소리에서는 센 것, 작은 소리에서는 부드러운 것
SOFT = {"dissolve": (3, .5, None), "wipe_line": (2, .9, ("right", "left", "down")), "light_leak": (2, .6, None), "iris": (2, .5, None), "card_flip": (1, .5, None),
        "slide_push": (2, .4, ("left", "right", "up")), "blur_through": (2, .55, None), "blinds": (1, .5, None)}
HARD = {"whip": (3, .32, ("left", "right", "up", "down")), "zoom_blur": (2, .36, None), "flash": (2, .3, None), "slices": (2, .5, None), "spin_zoom": (1, .4, None)}
ACCENTS = ((255, 214, 74), (120, 220, 255), (255, 150, 180), (170, 245, 170), (255, 172, 96), (200, 170, 255))


def choose(asked: dict, loud: list[float]) -> dict:
    """움직임, 넘기기, 덧입힐 것을 편마다 다르게 고름. 같은 seed면 같은 것."""
    rng, shots, kind = random.Random(asked["seed"]), asked["shots"], asked["motion"]
    middle, was, had = float(np.median(loud)) if loud else 0, None, None
    for number, shot in enumerate(shots):
        was = rng.choice([one for one in CAMERAS if one != was])
        camera = dict(CLOSER if shot.get("again") else CAMERAS[was])
        if kind == "still":
            camera = dict(z=(1.34, 1.34), cy=(.4, .4)) if shot.get("again") else dict(z=(1.0, 1.0))
        elif kind == "calm" and not shot.get("again"):
            camera = dict(z=(1.0, 1.05))
        shot["camera"], shot["trans"] = camera, None
        if number and not shot.get("again") and kind != "still":
            here = loud[min(len(loud) - 1, int((shot["at"] - asked["start"]) * 10))] if loud else 0
            table = {"dissolve": (1, .5, None)} if kind == "calm" else {one: (w * (2 if (one in HARD) == (here > middle) else .4), d, dirs) for one, (w, d, dirs) in {**SOFT, **HARD}.items() if one != had}
            had = rng.choices(list(table), [one[0] for one in table.values()])[0]
            _, seconds, dirs = table[had]
            before = shot["at"] - shots[number - 1]["at"]
            shot["trans"] = {"kind": had, "seconds": min(seconds, .7 * before, .7 * (shot["until"] - shot["at"])), "n": rng.choice((4, 6, 8)), **({"dir": rng.choice(dirs)} if dirs else {})}
    lively = kind == "lively"
    return {"accent": rng.choice(ACCENTS), "over": rng.sample(("bokeh", "dust", "vignette", "light_sweep"), rng.choice((1, 2))) if lively else [], "bump": rng.choice((0, .008, .014)) if lively else 0}


class Film:
    """한 장씩 그림. 프로세스마다 하나."""

    def __init__(self, asked: dict):
        size.use(asked["width"], asked["height"], asked["fps"])
        cv2.setNumThreads(2)
        self.a, self.look, self.shots = asked, asked["look"], asked["shots"]
        self.start, self.card, self.end = asked["start"], asked["card"], asked["end"]
        self.accent, self.seed = self.look["accent"], asked["seed"]  # 넘기기가 읽음
        self.beats, self.loud = np.array(asked["beats"], np.float32), asked["loud"]
        self.pictures: dict[str, np.ndarray] = {}
        self.cover = np.asarray(Image.open(asked["cover"]).convert("RGB"))
        self.bar = draw.Bar(asked["title"], asked["sub"], Image.open(asked["cover_art"])) if asked["bar"] else None
        self.opening = draw.ready(draw.opening(asked["opening_tag"], asked["opening"])) if asked["opening"] else None
        self.ending = draw.ready(draw.ending(asked["ending"])) if asked["ending"] else None
        self.lines = [dict(one, words=draw.words(one["text"])) for one in asked["lines"]] if asked["caption"] else []
        for line in self.lines:
            line["times"] = word_times(line)
        rng = np.random.default_rng(self.seed)
        n = 90
        self.dust = dict(x=rng.uniform(0, size.W, n), y=rng.uniform(0, size.H, n), vx=rng.uniform(-12, 12, n), vy=rng.uniform(-20, 8, n), f=rng.uniform(1, 4, n), p=rng.uniform(0, 6.3, n))
        n = 12
        self.bokeh = dict(x=rng.uniform(0, size.W, n), y=rng.uniform(0, size.H, n), v=rng.uniform(12, 40, n), r=rng.integers(40, 120, n), a=rng.uniform(.05, .12, n))
        gx, gy = motion.grid(size.W, size.H)
        self.vignette = (1 - .22 * np.clip(((gx - size.W / 2) / (size.W * .62)) ** 2 + ((gy - size.H * .47) / (size.H * .62)) ** 2, 0, 1.4) ** 1.2)[..., None]

    def picture(self, path: str) -> np.ndarray:
        if path not in self.pictures:
            if len(self.pictures) > 5:
                self.pictures.pop(next(iter(self.pictures)))
            self.pictures[path] = np.asarray(draw.fill(Image.open(path)))
        return self.pictures[path]

    def shot(self, number: int, s: float) -> np.ndarray:
        one = self.shots[number]
        camera = one["camera"]
        u = motion.clamp((s - one["at"]) / max(.6, one["until"] - one["at"] + .3))
        u = .5 * u + .5 * motion.ease(u)

        def at(key, usual):
            a, b = camera.get(key, (usual, usual))
            return a + (b - a) * u
        z = at("z", 1.0)
        if self.look["bump"]:
            for beat in self.beats[(self.beats <= s) & (self.beats > s - .16)]:
                z += self.look["bump"] * (1 - (s - beat) / .16)
        frame = motion.zoom(self.picture(one["file"]), z, at("cx", .5), at("cy", .5), at("rot", 0.0)).astype(np.float32)
        k = (s - one["at"] - .15) / .85
        if "light_sweep" in self.look["over"] and 0 < k < 1:
            gx, gy = motion.grid(size.W // 8, size.H // 8)
            place = (-.4 + 1.8 * k) * (size.W + .5 * size.H) / 8
            band = np.exp(-((gx + .5 * gy) - place) ** 2 / (2 * (size.W / 8 * .07) ** 2)) * .26 * math.sin(math.pi * k)
            frame += cv2.resize(band.astype(np.float32), (size.W, size.H))[..., None] * 255
        return frame

    def scene(self, s: float) -> np.ndarray:
        """자막과 칸을 얹기 전의 그림."""
        here = max((k for k, one in enumerate(self.shots) if one["at"] <= s), default=0)
        for number in (here, here + 1):
            if 0 < number < len(self.shots) and (tr := self.shots[number]["trans"]):
                a = self.shots[number]["at"] - tr["seconds"] / 2
                if a <= s < a + tr["seconds"]:
                    return getattr(motion, "t_" + tr["kind"])(self.shot(number - 1, s), self.shot(number, s), (s - a) / tr["seconds"], tr, self)
        return self.shot(here, s)

    def over(self, frame: np.ndarray, t: float) -> None:
        if "bokeh" in self.look["over"]:
            b = self.bokeh
            for k in range(len(b["x"])):
                glow(frame, b["x"][k] + 30 * math.sin(t * .3 + k), (b["y"][k] - b["v"][k] * t) % (size.H + 300) - 150, max(4, int(b["r"][k] * size.U)), np.array(self.accent, np.float32) * b["a"][k])
        if "dust" in self.look["over"]:
            d = self.dust
            for k in range(len(d["x"])):
                x, y = int((d["x"][k] + d["vx"][k] * t) % size.W), int((d["y"][k] + d["vy"][k] * t) % size.H)
                frame[y:y + 3, x:x + 3] += 255 * (.2 + .3 * (.5 + .5 * math.sin(t * d["f"][k] + d["p"][k])))
        if "vignette" in self.look["over"]:
            frame *= self.vignette

    def frame(self, number: int) -> np.ndarray:
        t = number / size.FPS
        s, closing, went = self.start + t, self.card + self.a["cover_seconds"], self.a["opening_seconds"]
        if s < self.card:
            frame = np.array(self.scene(s), np.float32, copy=True)
            self.over(frame, t)
        elif s < closing or self.ending is None:
            frame = motion.zoom(self.cover, 1.08 - .08 * min(1, (s - self.card) / .5)).astype(np.float32)
        else:
            small = cv2.GaussianBlur(cv2.resize(self.picture(self.shots[-1]["file"]), (size.W // 4, size.H // 4), interpolation=cv2.INTER_AREA), (0, 0), 3)
            frame = cv2.resize(small, (size.W, size.H)).astype(np.float32) * (1 - .72 * min(1, (s - closing) / .25))
        if self.opening is not None and t < went + .4:
            self.draw_opening(frame, t, went)
        if self.bar and s < self.card:
            level = self.loud[min(len(self.loud) - 1, int(t * 10))] if self.loud else .5
            draw.put(frame, self.bar.at(t / (self.card - self.start), level, t), self.side(self.bar.w), self.bar_y(), alpha=1.0 if self.opening is None else motion.clamp((t - went - .1) / .3))
        self.caption(frame, s)
        if self.ending is not None and s >= closing:
            k = motion.clamp((s - closing) / .3)
            draw.put(frame, self.ending, size.W / 2, size.H * .46, alpha=k, scale=.85 + .15 * motion.ease_out(k))
        return np.clip(frame * min(1.0, (self.end - s) / .6), 0, 255).astype(np.uint8)

    @staticmethod
    def side(wide: int) -> float:
        """가로 화면에서는 왼쪽에: 가운데의 얼굴을 덮지 않게."""
        return size.W / 2 if size.H >= size.W else px(40) + wide / 2

    @staticmethod
    def bar_y() -> float:
        return size.H * .112 if size.H > size.W else px(130)

    def draw_opening(self, frame: np.ndarray, t: float, went: float) -> None:
        """튀어나와 머물다가, 작아지며 재생 막대 자리로 들어감."""
        frame *= 1 - .3 * (1 - motion.clamp((t - went) / .4))
        pop = .7 + .36 * motion.ease_out(t / .22) if t < .22 else 1.06 - .06 * motion.clamp((t - .22) / .13)
        away = motion.ease((t - went) / .4)
        top = size.H * .05 + self.opening[1].shape[0] / 2
        draw.put(frame, self.opening, self.side(self.opening[1].shape[1]), top + (self.bar_y() - top) * away, alpha=min(1, t / .08 + .35) * (1 - away), scale=pop * (1 - .55 * away))

    def caption(self, frame: np.ndarray, s: float) -> None:
        now = max((k for k, one in enumerate(self.lines) if s >= one["start"] - .15), default=None)
        if now is None or s >= self.card or s > self.lines[now]["end"] + .8:
            return
        line = self.lines[now]
        rise = motion.clamp((s - line["start"] + .15) / .12)
        for word, at in zip(line["words"], line["times"]):
            sung = s >= at
            draw.put(frame, word["lit" if sung else "plain"], size.W / 2 + word["x"], size.H * self.a["caption_at"] / 100 + word["y"] + px(18) * (1 - rise), alpha=rise,
                     scale=1 + .08 * max(0.0, 1 - (s - at) / .15) if sung else 1.0)


_glows: dict[int, np.ndarray] = {}


def glow(frame: np.ndarray, x: float, y: float, r: int, colour: np.ndarray) -> None:
    if r not in _glows:
        d = np.sqrt((np.mgrid[-r:r + 1, -r:r + 1].astype(np.float32) ** 2).sum(0)) / r
        _glows[r] = ((np.clip(1 - d, 0, 1) ** .6 * .7 + np.exp(-((d - .92) ** 2) / .004) * .5) * (d <= 1)).astype(np.float32)[..., None]
    x, y = int(x), int(y)
    x0, y0, x1, y1 = max(0, x - r), max(0, y - r), min(size.W, x + r + 1), min(size.H, y + r + 1)
    if x1 > x0 and y1 > y0:
        frame[y0:y1, x0:x1] += _glows[r][y0 - y + r:y1 - y + r, x0 - x + r:x1 - x + r] * colour


def word_times(line: dict) -> list[float]:
    """낱말마다 노랗게 바뀔 때: 노래에서 잰 것이 있으면 그것, 없으면 줄의 시간을 글자 수대로 나눔."""
    if len(line.get("sung") or []) == len(line["words"]):
        return line["sung"]
    weights = [max(1, len(re.findall(r"\w", one["text"]))) for one in line["words"]]
    each, at, found = (line["end"] - line["start"]) / sum(weights), line["start"], []
    for weight in weights:
        found.append(at)
        at += each * weight
    return found


def hear(asked: dict) -> tuple[list[float], list[float]]:
    """쓸 부분의 크기(0.1초마다 0~1)와 박자."""
    import librosa
    y, rate = librosa.load(asked["sound"], sr=22050, mono=True, offset=asked["start"], duration=asked["end"] - asked["start"])
    step = rate // 10
    level = np.array([np.sqrt(np.mean(y[k:k + step] ** 2)) for k in range(0, max(1, len(y) - step), step)])
    beats = librosa.beat.beat_track(y=y, sr=rate, units="time")[1]
    return [round(float(one), 3) for one in level / (level.max() or 1)], [round(float(one) + asked["start"], 3) for one in beats]


def part(asked: dict, first: int, last: int, target: str) -> int:
    film = Film(asked)
    process = subprocess.Popen([asked["ffmpeg"], "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size.W}x{size.H}", "-r", str(size.FPS), "-i", "-", "-c:v", "libx264", "-preset", "fast",
                                "-crf", "20", "-maxrate", "6M", "-bufsize", "12M", "-pix_fmt", "yuv420p", "-threads", "2", target], stdin=subprocess.PIPE)
    for number in range(first, last):
        process.stdin.write(film.frame(number).tobytes())
    process.stdin.close()
    if process.wait():
        raise RuntimeError("ffmpeg가 영상을 쓰지 못함")
    return last - first


def gain(asked: dict, seconds: float) -> float:
    """쓸 부분이 -14 LUFS가 되게 통째로 올리거나 내릴 만큼(dB). loudnorm은 후렴과 1절의 크기 차이를 없앰(사장님 12-17: 후렴이 큰 쪽이 좋음)."""
    said = subprocess.run([asked["ffmpeg"], "-hide_banner", "-nostats", "-ss", f"{asked['start']:.3f}", "-t", f"{seconds:.3f}", "-i", asked["sound"], "-af", "ebur128=framelog=quiet", "-f", "null", "-"],
                          capture_output=True).stderr.decode("utf-8", "replace")
    found = re.findall(r"I:\s+(-?[\d.]+) LUFS", said)
    return max(-20.0, min(20.0, -14 - float(found[-1]))) if found else 0.0


def main() -> None:
    asked = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    size.use(asked["width"], asked["height"], asked["fps"])
    work, out = Path(asked["work"]), Path(asked["out"])
    draw.cover(Image.open(asked["cover_art"]), asked["cover_title"], asked["kicker"]).save(asked["cover"], quality=93)
    asked["loud"], asked["beats"] = hear(asked)
    asked["look"] = choose(asked, asked["loud"])
    (work / "film.json").write_text(json.dumps(asked, ensure_ascii=False, indent=1), encoding="utf-8")
    if asked.get("only"):  # 시험해 볼 때: 이 초의 장면만 그림으로
        film = Film(asked)
        for t in asked["only"]:
            Image.fromarray(film.frame(round(t * size.FPS))).save(work / f"t{t:06.2f}.jpg", quality=88)
        return
    total, count = round((asked["end"] - asked["start"]) * size.FPS), max(1, asked["workers"])
    chunk = max(size.FPS * 2, math.ceil(total / (count * 3)))
    cuts = [(a, min(total, a + chunk), str(work / f"part{k:03d}.mp4")) for k, a in enumerate(range(0, total, chunk))]
    done = 0
    with ProcessPoolExecutor(count) as pool:
        for one in as_completed([pool.submit(part, asked, *cut) for cut in cuts]):
            done += one.result()
            print(f"영상 {done * 100 // total}% ({done}/{total}장)", flush=True)
    (work / "parts.txt").write_text("".join(f"file '{Path(cut[2]).name}'\n" for cut in cuts), encoding="utf-8")
    seconds = total / size.FPS
    subprocess.run([asked["ffmpeg"], "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(work / "parts.txt"), "-ss", f"{asked['start']:.3f}", "-t", f"{seconds:.3f}", "-i", asked["sound"], "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-af", f"volume={gain(asked, seconds):.2f}dB,aresample=192000,alimiter=limit=0.84:level=disabled:attack=5:release=80,aresample=48000,afade=t=in:d=0.08,afade=t=out:st={max(0, seconds - 1):.2f}:d=1", "-ar", "48000", "-ac", "2", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", str(out)], check=True)
    for cut in cuts:
        Path(cut[2]).unlink()


if __name__ == "__main__":
    main()
