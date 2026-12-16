"""노래 노드들이 같이 쓰는 것: ACE-Step 작업표, {이름}으로 적은 값 읽기, 듣는 프로그램 부르기."""
from __future__ import annotations

import json
from pathlib import Path
import re

from common import packs
from common.node import fill, keys_in

MEDIA = Path(__file__).parent / "media"


class SongError(RuntimeError):
    """글은 사람에게 그대로 보임."""


def own(key: str):
    return packs.settings_of("song")[key]


def asked(value) -> list[str]:
    """값이 {plan.빠르기} 꼴이면 읽을 이름들."""
    return keys_in(str(value or ""))


def number(value, data: dict, what: str, low: float, high: float) -> float:
    """param에 바로 적은 수나, 앞 노드가 쓴 글 속의 수("약 112 BPM")."""
    text = fill(str(value), data)
    if span := re.search(r"(\d+)\s*[~∼–-]\s*(\d+)", text):  # "126~140"이면 가운데
        return min(high, max(low, round((float(span[1]) + float(span[2])) / 2)))
    found = re.search(r"\d+(?:\.\d+)?", text)
    if not found or not low <= float(found[0]) <= high:
        raise SongError(f"{what}에는 {low:g}에서 {high:g} 사이의 수가 있어야 함: {text[:60] or '비어 있음'}")
    return float(found[0])


def graph(song: dict, *, audio_of: dict, start: str | None = None, denoise: float = 1.0) -> dict:
    """ACE-Step 1.5 작업표. audio_of는 모델 하나의 설정(pack.json settings.models). start가 있으면 그 소리에서 시작해 denoise만큼만 새로 만듦."""
    clips, seconds = own("clips"), float(song["seconds"])
    made = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": audio_of["unet"], "weight_dtype": "default"}},
        "2": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": audio_of.get("shift", 3)}},
        "3": {"class_type": "DualCLIPLoader", "inputs": {"clip_name1": clips[0], "clip_name2": clips[1], "type": "ace"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": own("vae")}},
        "5": {"class_type": "TextEncodeAceStepAudio1.5", "inputs": {
            "clip": ["3", 0], "tags": song["caption"], "lyrics": song["lyrics"], "seed": song["seed"], "bpm": int(song["bpm"]), "duration": seconds, "timesignature": str(song.get("beat", "4")),
            "language": song["language"], "keyscale": song["key"], "generate_audio_codes": True, "cfg_scale": 2.0, "temperature": song["temperature"], "top_p": song["top_p"], "top_k": 0, "min_p": 0.0}},
        "6": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["5", 0]}},
        "7": {"class_type": "EmptyAceStep1.5LatentAudio", "inputs": {"seconds": seconds, "batch_size": 1}},
        "8": {"class_type": "KSampler", "inputs": {"model": ["2", 0], "positive": ["5", 0], "negative": ["6", 0], "latent_image": ["7", 0], "seed": song["seed"], "steps": audio_of["steps"],
                                                   "cfg": audio_of["cfg"], "sampler_name": "euler", "scheduler": "simple", "denoise": denoise}},
        "9": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["8", 0], "vae": ["4", 0]}},
        "10": {"class_type": "SaveAudio", "inputs": {"audio": ["9", 0], "filename_prefix": "audio/noda"}},
    }
    if start:
        made["11"] = {"class_type": "LoadAudio", "inputs": {"audio": start}}
        made["7"] = {"class_type": "VAEEncodeAudio", "inputs": {"audio": ["11", 0], "vae": ["4", 0]}}
    return made


def start_only(made: dict) -> dict:
    """graph(start=…)에서 시작할 소리를 읽어 들이는 부분만. 이것을 먼저 따로 맡기면 다음 작업이 그 결과를 이어 씀.

    한 작업에 같이 두면 ComfyUI가 읽기를 먼저 하고, 그 뒤의 작곡 계산(LM)이 스무 배 느려짐(12-16 같은 곡으로 잼: 13분 21초 → 12초 + 2분 31초).
    """
    return {number: made[number] for number in ("4", "7", "11")} | {"12": {"class_type": "PreviewAny", "inputs": {"source": ["7", 0]}}}


SAVED = "10"  # 소리를 남기는 노드 번호


def model(name: str) -> dict:
    known = own("models")
    if name not in known:
        raise SongError(f"모르는 노래 모델: {name} (있는 것: {', '.join(known)}. 더하려면 묶음 설정 packs.song.models)")
    return known[name]


def ears(ctx, what: str, asked_: dict, work: Path, timeout_s: float = 3600) -> dict:
    """media/ears.py를 따로 된 파이썬(torch·Whisper가 있는 것)으로 돌림. 끝나면 프로세스째 사라져 GPU 메모리가 남지 않음."""
    work.mkdir(parents=True, exist_ok=True)
    order, answer = work / f"{what}.ask.json", work / f"{what}.json"
    order.write_text(json.dumps({"whisper": own("whisper"), **asked_}, ensure_ascii=False), encoding="utf-8")
    answer.unlink(missing_ok=True)
    ran = ctx.run_code(["media_python", "-s", str(MEDIA / "ears.py"), what, str(order), str(answer)], timeout_s=timeout_s)
    if not ran.ok or not answer.is_file():
        raise SongError("노래를 듣지 못함: " + " / ".join(ran.tail[-3:]))
    return json.loads(answer.read_text(encoding="utf-8"))


def to_audio(ctx, source: Path, target: Path, *more: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    ran = ctx.run_code(["ffmpeg", "-y", "-v", "error", "-i", str(source), *more, str(target)], timeout_s=600)
    if not ran.ok:
        raise SongError("소리 파일을 바꾸지 못함: " + " / ".join(ran.tail[-3:]))
