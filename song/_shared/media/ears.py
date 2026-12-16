"""노래를 듣는 프로그램. torch·transformers·librosa가 있는 따로 된 파이썬으로 돎(NoDA 파이썬에는 없음).

    python -s ears.py takes|lines_clear|lines ASK.json ANSWER.json

botsong-growth lib/check_takes.py·timing.py에서: 통째로 듣고 모자라면 5초 창으로도 들어 나은 쪽을 쓰고, 음악만 있는 곳에 Whisper가 지어내는 말은 버리고,
줄의 시작은 여러 창에서 다시 들어 맞춤. 바꾼 것: 말(언어)을 고를 수 있음, 안 들린 줄에서 멈추지 않고 앞뒤로 어림함.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys

import numpy as np

import asr_check
import score
import timing

WINDOW = 5.0
SR = 16000
CREDITS = ("자막", "다음 영상", "구독", "시청해", "감사드립니다", "감사합니다", "고맙습니다", "광고", "Thanks for watching", "Subtitles by", "ご視聴")


def main() -> None:
    what, asked, answer = sys.argv[1], json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")), Path(sys.argv[3])
    use_language(asked["language"])
    found = {"takes": takes, "lines_clear": lines_clear, "lines": lines}[what](Ear(asked["whisper"], asked["language"]), asked)
    answer.write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")


def use_language(language: str) -> None:
    """한국어가 아니면 한글만 세던 것을 모든 글자로."""
    if language != "ko":
        letters = lambda text: "".join(re.findall(r"[^\W_]", text or "")).lower()
        asr_check.hangul = timing.hangul = letters


class Ear:
    """Whisper. 부를 때 처음 올림. timing이 부르는 모양 그대로 부를 수 있음(말만 여기서 정함)."""

    def __init__(self, model: str, language: str):
        self.model, self.language, self.pipe = model, language, None

    def __call__(self, sound, return_timestamps=False, generate_kwargs=None):
        if self.pipe is None:
            import torch
            from transformers import pipeline

            card = torch.cuda.is_available()
            self.pipe = pipeline("automatic-speech-recognition", model=self.model, device=0 if card else -1, torch_dtype=torch.float16 if card else torch.float32)
            print("Whisper 준비됨" + ("" if card else "(GPU 없이: 느림)"), flush=True)
        return self.pipe(sound, return_timestamps=return_timestamps, generate_kwargs={**(generate_kwargs or {}), "language": self.language, "task": "transcribe"})


def load(path, rate: int = SR):
    import librosa

    return librosa.load(str(path), sr=rate, mono=True)[0]


def sung(lyrics: str) -> str:
    """부르는 글만: [Verse 1] 같은 표시를 뺌."""
    return " ".join(line.strip() for line in lyrics.splitlines() if line.strip() and not line.strip().startswith("["))


# ---- 후보마다 얼마나 맞게 불렀는지

def takes(ear, asked: dict) -> dict:
    script, found = sung(asked["lyrics"]), {}
    for path in map(Path, asked["files"]):
        text, words = listen(ear, load(path), script, asked["good"])
        wrong = score.rate(script, text)
        credits = sum(text.count(one) for one in CREDITS)
        looped = max((text.count(word) for word in set(text.split()) if len(word) >= 2), default=0) >= 12
        found[path.name] = {"wrong": wrong, "missing": asr_check.missing_words(script, text) if asked["language"] == "ko" else lost(script, text), "text": text.strip(),
                            "no_voice": not text.strip() or (credits >= 2 or looped) and wrong > 0.3, "detail": {"words": words, **beats(path)}}
        print(f"{path.name}: 다른 글자 {wrong:.3f}", flush=True)
    return found


def lost(script: str, text: str) -> list[str]:
    heard = asr_check.hangul(text)
    return [word for word in script.split() if len(asr_check.hangul(word)) >= 3 and asr_check.hangul(word) not in heard]


def listen(ear, sound, script: str, good: float) -> tuple[str, list[dict]]:
    """(받아쓴 글, 낱말마다의 시각). 통째로 듣고, good보다 많이 틀렸으면 5초씩도 들어 둘 중 가사와 더 맞는 쪽(허밍에서 길을 잃었을 때).

    12-16에 12곡으로 견줌: 통째로가 11곡에서 더 맞았고 10곡은 그것만으로 합격. 5초씩은 곡마다 28초 더 걸림.
    """
    text, words = "", []
    try:
        whole = ear({"raw": sound, "sampling_rate": SR}, return_timestamps="word")
        text, words = whole["text"], timed(whole.get("chunks", []), 0.0)
        if score.rate(script, text) <= good:
            return text, words
    except (IndexError, ValueError) as exc:  # transformers가 낱말 시각을 풀다 가끔 냄
        print(f"통째로 듣기는 실패({type(exc).__name__}), 나눠 들음", flush=True)
    texts, own = [], []
    for start in np.arange(0.0, max(0.0, len(sound) / SR - 0.5), WINDOW):
        out = ear({"raw": sound[int(start * SR): int((start + WINDOW) * SR)], "sampling_rate": SR}, return_timestamps="word", generate_kwargs={"no_repeat_ngram_size": 3})
        piece = out["text"].strip()
        if piece and not any(one in piece for one in CREDITS):
            texts.append(piece)
            own += timed(out.get("chunks", []), float(start))
    pieces = " ".join(texts)
    return (text, words) if text and score.rate(script, text) < score.rate(script, pieces) else (pieces, own)


def timed(chunks: list, start: float) -> list[dict]:
    found = []
    for one in chunks:
        begin, end = one.get("timestamp") or (None, None)
        if begin is not None:
            found.append({"text": one["text"].strip(), "start": round(start + begin, 2), "end": round(start + (end if end is not None else begin), 2)})
    return found


def beats(path: Path) -> dict:
    """박자와 크기: 영상 노드가 장면을 박자에 맞출 때 씀."""
    import librosa

    sound, rate = librosa.load(str(path), sr=22050, mono=True)
    tempo, at = librosa.beat.beat_track(y=sound, sr=rate, units="time")
    loud = librosa.feature.rms(y=sound)[0]
    rise = librosa.onset.onset_strength(y=sound, sr=rate)
    when = librosa.times_like(rise, sr=rate)
    peaks = librosa.util.peak_pick(rise, pre_max=3, post_max=3, pre_avg=10, post_avg=10, delta=0.5, wait=8)
    return {"tempo": float(np.atleast_1d(tempo)[0]), "beats": [round(float(one), 3) for one in at],
            "loud": [[round(float(t), 2), round(float(v), 4)] for t, v in zip(librosa.times_like(loud, sr=rate)[::10], loud[::10])],
            "onset_peaks": [round(float(when[one]), 3) for one in peaks]}


# ---- 줄마다

def wanted(lyrics: str, sections: list[str]) -> list[tuple[int, str]]:
    """[(가사 전체에서 몇 번째 줄, 줄)]. sections를 차례로 찾아 처음 나오는 것부터."""
    parts, count, numbered = timing.sections(lyrics), 0, []
    for tag, texts in parts:
        numbered.append((tag, [(count + at, text) for at, text in enumerate(texts)]))
        count += len(texts)
    if not sections:
        return [one for _, texts in numbered for one in texts]
    found, at = [], 0
    for name in sections:
        hit = next((number for number in range(at, len(numbered)) if numbered[number][0].lower().startswith(str(name).strip().lower())), None)
        if hit is not None:
            found, at = found + numbered[hit][1], hit + 1
    return found


def rough(lyrics: str, words: list[dict], picked: list[tuple[int, str]]) -> tuple[list[list[float]], list[bool]]:
    """(줄마다 어림한 [시작, 끝], 정말 들렸는지). 안 들린 줄은 앞뒤 줄 사이를 나눠 가짐."""
    every = [text for _, texts in timing.sections(lyrics) for text in texts]
    spans = timing.line_spans(lyrics, words, every, strict=False)
    mine = [spans[number] for number, _ in picked]
    heard = [one is not None for one in mine]
    end = max((word["end"] for word in words), default=0.0)
    at = 0
    while at < len(mine):
        if mine[at] is not None:
            at += 1
            continue
        stop = next((number for number in range(at, len(mine)) if mine[number] is not None), len(mine))
        low = mine[at - 1][1] if at else max(0.0, (mine[stop][0] if stop < len(mine) else end) - 3.0 * (stop - at))
        high = max(low + 0.5 * (stop - at), mine[stop][0] if stop < len(mine) else max(end, low + 3.0 * (stop - at)))
        for number in range(at, stop):
            mine[number] = [low + (high - low) * (number - at) / (stop - at), low + (high - low) * (number - at + 1) / (stop - at) - 0.05]
        at = stop
    return mine, heard


def lines_clear(ear, asked: dict) -> dict:
    """파일마다, 줄마다 다른 글자의 비율: 다듬기 전후를 견줌."""
    words = json.loads(Path(asked["words"]).read_text(encoding="utf-8"))["words"]
    picked = wanted(asked["lyrics"], asked["sections"])
    spans, heard = rough(asked["lyrics"], words, picked)
    keep = [number for number, one in enumerate(heard) if one]  # 처음부터 안 들린 줄은 견줄 것이 없음
    texts = [picked[number][1] for number in keep]
    return {Path(path).name: timing.line_clarity(ear, load(path), [spans[number] for number in keep], texts) for path in asked["files"]}


def lines(ear, asked: dict) -> dict:
    words = json.loads(Path(asked["words"]).read_text(encoding="utf-8"))["words"]
    picked = wanted(asked["lyrics"], asked["sections"])
    if not picked:
        return {"lines": []}
    spans, heard = rough(asked["lyrics"], words, picked)
    if asked["exact"]:
        spans = timing.pin_onsets(ear, load(asked["file"]), spans, [text for _, text in picked])
    for number in range(len(spans) - 1):  # 다음 줄과 겹치지 않게
        spans[number][1] = max(spans[number][0] + 0.2, min(spans[number][1], spans[number + 1][0] - 0.05))
    return {"lines": [{"text": text, "start": round(max(0.0, start), 2), "end": round(end, 2), "heard": sure} for (_, text), (start, end), sure in zip(picked, spans, heard)]}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
