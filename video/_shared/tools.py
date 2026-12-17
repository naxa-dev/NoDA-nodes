"""영상 노드들이 같이 쓰는 것: 그림을 줄마다의 시각에 놓기, 따로 된 파이썬 부르기."""
from __future__ import annotations

from difflib import SequenceMatcher
from itertools import groupby
import json
import math
from pathlib import Path
import re
import shutil

from common import packs

MEDIA = Path(__file__).parent / "media"
SIZES = {"세로": (1080, 1920), "가로": (1920, 1080), "네모": (1080, 1080)}
COVER = ("표지", "cover")


class VideoError(RuntimeError):
    """글은 사람에게 그대로 보임."""


def own(key: str):
    return packs.settings_of("video").get(key)


def program(name: str) -> str:
    """ffmpeg의 자리: 묶음 설정에 적었으면 그것, 아니면 PATH에서."""
    found = own(name) or shutil.which(name)
    if not found:
        raise VideoError(f"{name}을 찾을 수 없음")
    return str(found)


def split(made: list[dict]) -> tuple[list[dict], dict]:
    """(장면 그림들, 표지 그림). 표지라고 적힌 것이 없으면 마지막 그림."""
    if not made:
        raise VideoError("쓸 그림이 없음")
    cover = next((one for one in made if str(one.get("label", "")).strip().lower() in COVER), None)
    return [one for one in made if one is not cover] or [cover], cover or made[-1]


def _letters(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).lower()


def place(scenes: list[dict], lines: list[dict]) -> list[tuple[dict, int]]:
    """[(그림, 몇째 줄(0부터))]. label은 가사 줄 그대로이거나 줄 번호(1부터). 같은 줄이 여러 번 나오면 나온 차례대로.

    노래에서 못 찾은 줄의 그림은 뺌. 절반 넘게 못 찾으면 [](고르게 놓음)."""
    found, after = [], -1
    for label, same in groupby(scenes, lambda one: _letters(str(one.get("label", "")))):
        if label.isdigit():
            line = int(label) - 1 if after < int(label) - 1 < len(lines) else None
        else:
            near = {k: SequenceMatcher(None, label, _letters(lines[k]["text"])).ratio() for k in range(after + 1, len(lines))} if label else {}
            best = max(near.values(), default=0)
            line = next((k for k, close in near.items() if close == best), None) if best >= .6 else None
        if line is not None:
            found += [(one, line) for one in same]
            after = line
    return found if len(found) * 2 > len(scenes) else []


def shots(scenes: list[dict], lines: list[dict], start: float, card: float, longest: float) -> list[dict]:
    """[{at, until, file, again}]: 그림마다 언제부터 언제까지. label로 노래의 줄을 찾으면(place) 그 줄이 나오는 동안, 아니면 고르게.

    한 그림이 longest초보다 길면 같은 그림을 가까이에서 한 번 더 보임(again)."""
    placed = place(scenes, lines)
    found: list[dict] = []
    if placed:
        used = sorted({line for _, line in placed})
        for at, line in enumerate(used):
            a = start if at == 0 else lines[line]["start"]
            b = lines[used[at + 1]]["start"] if at + 1 < len(used) else card
            mine = [one for one, number in placed if number == line]
            step = (b - a) / len(mine)
            found += [{"at": a + k * step, "until": a + (k + 1) * step, "file": one["file"]} for k, one in enumerate(mine)]
    else:
        step = (card - start) / len(scenes)
        found = [{"at": start + k * step, "until": start + (k + 1) * step, "file": one["file"]} for k, one in enumerate(scenes)]
    cut = []
    for one in found:
        parts = max(1, math.ceil((one["until"] - one["at"]) / longest - .05))
        step = (one["until"] - one["at"]) / parts
        cut += [{"at": round(one["at"] + k * step, 3), "until": round(one["at"] + (k + 1) * step, 3), "file": one["file"], "again": k % 2 == 1} for k in range(parts)]
    return cut


def run(ctx, name: str, asked: dict, work: Path, answer: Path | None = None, timeout_s: float = 3600) -> dict | None:
    """media/<name>.py를 따로 된 파이썬(cv2·PIL·numpy·librosa가 있는 것)으로 돌림. GPU는 쓰지 않음."""
    work.mkdir(parents=True, exist_ok=True)
    order = work / f"{name}.ask.json"
    order.write_text(json.dumps(asked, ensure_ascii=False, indent=1), encoding="utf-8")
    if answer:
        answer.unlink(missing_ok=True)
    ran = ctx.run_code(["media_python", "-s", str(MEDIA / f"{name}.py"), str(order), *([str(answer)] if answer else [])], timeout_s=timeout_s)
    if not ran.ok or answer and not answer.is_file():
        raise VideoError("영상 프로그램이 끝나지 못함: " + " / ".join(ran.tail[-3:]))
    return json.loads(answer.read_text(encoding="utf-8")) if answer else None
