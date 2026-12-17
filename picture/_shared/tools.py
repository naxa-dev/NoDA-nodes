"""그림 노드들이 같이 쓰는 것: FLUX.2 Klein 작업표, 장면 글 읽기, 그림을 살펴보는 프로그램 부르기."""
from __future__ import annotations

import json
from pathlib import Path
import re

from common import packs

MEDIA = Path(__file__).parent / "media"
SAVED = "10"    # 그림을 남기는 노드 번호
HERO = "HERO"   # 장면 글에서 주인공이 들어갈 자리
SAME = "the same person as in the reference image"


class PictureError(RuntimeError):
    """글은 사람에게 그대로 보임."""


def own(key: str):
    return packs.settings_of("picture")[key]


def scenes(found) -> list[dict]:
    """[{no, label, scene}]. 글이면 한 줄에 장면 하나: "3 | 장면" 또는 장면만. 목록이면 글이나 {"label", "scene"}."""
    made = []
    if not isinstance(found, list):
        found = [one for one in str(found).splitlines() if any(letter.isalpha() for letter in one)]  # 빈 줄, 가로줄(---)
        if sum("|" in one for one in found) * 2 > len(found):  # 장면마다 |가 있으면, 없는 줄은 "장면:" 같은 머리말
            found = [one for one in found if "|" in one]
    for one in found:
        if isinstance(one, dict):
            label, text = str(one.get("label", "")), str(one.get("scene", ""))
        else:
            label, bar, text = str(one).partition("|")
            if not bar:
                text = label
            text, label = (re.sub(r"^\s*(?:\d+\s*[.)]|[-*•])\s+", "", one) for one in (text, label if bar else ""))
        if text.strip():
            made.append({"no": len(made) + 1, "label": label.strip(), "scene": text.strip().rstrip(".")})
    if not made:
        raise PictureError("그릴 장면이 없음")
    return made


def graph(text: str, seed: int, width: int, height: int, like: str | None = None) -> dict:
    """작업표. like가 있으면 ComfyUI input의 그 그림 속 사람과 그림체를 이어 그림."""
    def node(kind, **inputs):
        return {"class_type": kind, "inputs": inputs}
    made = {
        "1": node("UNETLoader", unet_name=own("unet"), weight_dtype="default"), "2": node("CLIPLoader", clip_name=own("clip"), type="flux2", device="default"),
        "3": node("VAELoader", vae_name=own("vae")), "5": node("CLIPTextEncode", clip=["2", 0], text=text), "6": node("ConditioningZeroOut", conditioning=["5", 0]),
        "7": node("EmptyFlux2LatentImage", width=width, height=height, batch_size=1), "11": node("RandomNoise", noise_seed=seed), "12": node("KSamplerSelect", sampler_name="euler"),
        "13": node("Flux2Scheduler", steps=own("steps"), width=width, height=height), "14": node("CFGGuider", model=["1", 0], positive=["5", 0], negative=["6", 0], cfg=1.0),
        "8": node("SamplerCustomAdvanced", noise=["11", 0], guider=["14", 0], sampler=["12", 0], sigmas=["13", 0], latent_image=["7", 0]),
        "9": node("VAEDecode", samples=["8", 0], vae=["3", 0]), SAVED: node("SaveImage", images=["9", 0], filename_prefix="noda/picture")}
    if like:
        made |= {"20": node("LoadImage", image=like), "21": node("ImageScaleToTotalPixels", image=["20", 0], upscale_method="lanczos", megapixels=1.0, resolution_steps=16),
                 "22": node("VAEEncode", pixels=["21", 0], vae=["3", 0]), "23": node("ReferenceLatent", conditioning=["5", 0], latent=["22", 0]), "24": node("ReferenceLatent", conditioning=["6", 0], latent=["22", 0])}
        made["14"]["inputs"] |= {"positive": ["23", 0], "negative": ["24", 0]}
    return made


def look(ctx, asked: dict, work: Path) -> dict:
    """media/look.py를 따로 된 파이썬(글자 읽기·얼굴 찾기가 있는 것)으로 돌림. GPU는 쓰지 않음."""
    work.mkdir(parents=True, exist_ok=True)
    order, answer = work / "look.ask.json", work / "look.json"
    order.write_text(json.dumps(asked, ensure_ascii=False), encoding="utf-8")
    answer.unlink(missing_ok=True)
    ran = ctx.run_code(["media_python", "-s", str(MEDIA / "look.py"), str(order), str(answer)], timeout_s=900)
    if not ran.ok or not answer.is_file():
        raise PictureError("그림을 살펴보지 못함: " + " / ".join(ran.tail[-3:]))
    return json.loads(answer.read_text(encoding="utf-8"))
