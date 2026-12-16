"""받아쓴 글이 가사와 얼마나 다른지. 가사에 없는 앞뒤의 소리는 세지 않음.

노래 앞뒤의 흥얼거림("아 아 아")과, 음악만 있는 곳에서 Whisper가 지어내는 말("협조해 주신 모든 분들께")까지 틀린 글자로 세면 잘 부른 곡이 떨어짐
(12-16 힙합 네 곡: 67~81%로 나왔지만 실제로는 92~97%. 사장님이 들어 보고 "잘 들린다"고 해서 찾음).
"""
from __future__ import annotations

import difflib
import re

import asr_check

SURE = 3  # 이어서 이만큼 같아야 가사를 부르기 시작한 것으로 봄


def rate(script: str, heard: str) -> float:
    a, b = (asr_check.hangul(asr_check.same_form(one)) for one in (script, heard))
    b = re.sub(r"(.)\1{3,}", lambda run: run[0] if run[0] in a else "", b)  # 아아아아
    blocks = [one for one in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() if one.size]
    sure = [one for one in blocks if one.size >= min(SURE, len(a))]
    if not a or not sure:
        return asr_check.error_rate(script, heard)
    first, last = sure[0].b, sure[-1].b + sure[-1].size
    return round(1 - sum(one.size for one in blocks if first <= one.b < last) / max(len(a), last - first), 3)
