"""Listen to a narration and compare it with its script (plan v5, voice): Whisper large-v3-turbo through transformers, in
the local TTS venv (D:/groot/2026/AI/tts-test/venv, which has torch and transformers).

    <tts venv python> -s youtube-growth/asr_check.py NARRATION.wav SCRIPT_FILE OUT.json

Writes OUT.json: the transcript, the Hangul character error rate against the script, the script's words not heard,
and each heard word's start and end (the producer places sentence boundaries by them).
A narration whose words were cut (found 2026-11-13: soft endings clipped by the tempo step) shows here as missing
words and a high error rate; a few misheard proper nouns are normal (Whisper), so the producer stops only above
ASR_FAIL and only warns between ASR_WARN and it."""
from __future__ import annotations

import difflib
import itertools
import json
from pathlib import Path
import re
import sys

MODEL = "openai/whisper-large-v3-turbo"


def hangul(text: str) -> str:
    return "".join(re.findall(r"[가-힣0-9]", text))


SINO_DIGITS = dict(zip("일이삼사오육칠팔구", range(1, 10)))
SINO_PLACES = {"십": 10, "백": 100, "천": 1000}
SINO_GROUPS = {"만": 10 ** 4, "억": 10 ** 8}
UNIT_WORDS = {"km": "킬로미터", "cm": "센티미터", "mm": "밀리미터", "m": "미터", "kg": "킬로그램", "g": "그램",
              "%": "퍼센트", "℃": "도", "°C": "도"}
UNIT_SYMBOL = re.compile(r"(?<=[0-9])\s*(km|cm|mm|kg|°C|℃|%|m|g)(?![A-Za-z])")


def sino_number(text: str) -> int | None:
    """A Sino-Korean number ("삼천" 3000, "이천오" 2005, "삼천만" 30000000) or None. It needs a place word (십, 백, 천,
    만, 억), places only going down, and no two digits in a row, so "이", "사이" or "천천" are not numbers."""
    total = group = 0
    digit, place, big, seen = None, 10 ** 4, 10 ** 12, False
    for char in text:
        if char in SINO_DIGITS:
            if digit is not None:
                return None
            digit = SINO_DIGITS[char]
        elif char in SINO_PLACES:
            if SINO_PLACES[char] >= place:
                return None
            group, digit, place, seen = group + (digit or 1) * SINO_PLACES[char], None, SINO_PLACES[char], True
        elif char in SINO_GROUPS:
            if SINO_GROUPS[char] >= big:
                return None
            total += ((group + (digit or 0)) or 1) * SINO_GROUPS[char]
            group, digit, place, big, seen = 0, None, 10 ** 4, SINO_GROUPS[char], True
        else:
            return None
    return total + group + (digit or 0) if seen else None


def as_digits(word: str) -> str:
    """A Hangul word that begins with a Sino-Korean number, with the number in digits ("이천오년" -> "2005년")."""
    for end in range(len(word), 0, -1):
        value = sino_number(word[:end])
        if value is not None:
            return f"{value}{word[end:]}"
    return word


def same_form(text: str) -> str:
    """Script and transcript written one way before they are compared: Whisper writes a number in digits and a unit
    by its symbol ("3000km", "2005년") where the script spells them ("삼천 킬로미터", "이천오년"). Found 2026-11-19:
    attempt 14's first voice said every word, and three takes were thrown away for those three words."""
    text = re.sub(r"(?<=[0-9]),(?=[0-9]{3})", "", text)
    text = UNIT_SYMBOL.sub(lambda unit: UNIT_WORDS[unit.group(1)], text)
    return re.sub(r"[가-힣]+", lambda word: as_digits(word.group()), text)


def error_rate(expected: str, heard: str) -> float:
    a, b = hangul(same_form(expected)), hangul(same_form(heard))
    if not a:
        return 0.0
    matched = sum(block.size for block in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())
    return round(1 - matched / max(len(a), len(b)), 3)


NUMBER_WORD = re.compile(r"(열|스물|서른|마흔|쉰|예순|일흔|여든|아흔|하나|둘|셋|넷|다섯|여섯|일곱|여덟|아홉|한|두|세|네)"
                         r"(하나|둘|셋|넷|다섯|여섯|일곱|여덟|아홉|한|두|세|네)?(살|해|명|개|번|달|시간|시|년|째)?")


NATIVE_TENS = dict(zip(range(1, 10), ("열", "스물", "서른", "마흔", "쉰", "예순", "일흔", "여든", "아흔")))
NATIVE_ONES = dict(zip(range(1, 10), ("한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉")))  # before a counter
COUNTED = re.compile(r"([0-9]{1,2})(개|명|번|살|시간|달|가지|마리|곳|권|잔)(.*)")


def counted_native(word: str, heard: str) -> bool:
    """A number in digits before a counter ("2개") said as the native word ("두 개"), as Korean reads it. Found
    2026-11-27, mission #5 attempt 16: the voice said "두 개" for the script's "2개" in both takes, Whisper wrote what
    it heard, and the job stopped for a word that was said."""
    counted = COUNTED.fullmatch(word)
    if not counted or not 1 <= int(counted.group(1)) <= 99:
        return False
    tens, ones = divmod(int(counted.group(1)), 10)
    said = (NATIVE_TENS.get(tens, "") + NATIVE_ONES[ones]) if ones else ("스무" if tens == 2 else NATIVE_TENS[tens])
    return said + counted.group(2) + counted.group(3) in hangul(heard)


def said_as(form: str) -> str:
    """A spoken form put as the transcript is put before comparing: "만타" (많다) is read as a number there too."""
    return sound(hangul(same_form(form)))


def missing_words(expected: str, heard: str) -> list[str]:
    """The script's words (two syllables or more) that are not in what was heard. A Korean number word ("열아홉",
    "열두") is not counted when the transcript has digits: Whisper writes it as "19" (found 2026-11-13, where it
    would have made the voice again for a word that was said). Both sides are compared in the same form (same_form:
    "삼천 킬로미터" and "3000km" alike); a missing word is named as the script writes it. Only a content word is
    missing: a word said with another particle, or a letter's name written as the letter, was said (how_said)."""
    saids = heard_sounds(heard)
    has_digits = bool(re.search(r"[0-9]", heard))
    words = [hangul(word) for word in expected.split()]
    return [word for i, word in enumerate(words) if len(word) >= 2
            and how_said(word, saids, words[i - 1] if i else "", words[i + 1] if i + 1 < len(words) else "") is None
            and not (has_digits and NUMBER_WORD.fullmatch(word)) and not unit_written_short(word, heard)
            and not counted_native(word, heard)]


LETTER_NAMES = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", ("에이", "비", "씨", "디", "이", "에프", "지", "에이치", "아이",
                                                     "제이", "케이", "엘", "엠", "엔", "오", "피", "큐", "알", "에스",
                                                     "티", "유", "브이", "더블유", "엑스", "와이", "제트")))
LETTERS = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{1,4}(?![A-Za-z])")  # not a unit after digits (3000km)


def spelled(text: str) -> str:
    """Short runs of Latin letters said by their names: the script writes "엘과 오만" (L and O only) and Whisper
    "L과 5만" (attempt 6 of mission #5, 2026-11-23: the voice was made three times for words that were said)."""
    return LETTERS.sub(lambda run: "".join(LETTER_NAMES[char.upper()] for char in run.group()), text)


def heard_sounds(heard: str) -> tuple[str, str]:
    """What was heard as it sounds: as written, and with its short Latin letter runs said by their names."""
    form = same_form(heard)
    return sound(hangul(form)), sound(hangul(spelled(form)))


# Particles (조사), longest first: a word said with another one, or none, was said (the owner, 2026-11-23: "조사·연음·
# 글자 이름(엘오) 차이는 통과로, 내용 낱말이 빠질 때만 FAIL로"; attempt 6 of mission #5 wrote "앞의" as "앞에").
PARTICLES = sorted({"에서부터", "으로부터", "에게서", "한테서", "이라도", "이라는", "이라고", "에서는", "에서도", "에게는",
                    "으로는", "으로도", "까지는", "부터는", "처럼", "보다", "까지", "부터", "마저", "조차", "에게", "한테",
                    "에서", "으로", "이나", "이랑", "라는", "라고", "께서", "은", "는", "이", "가", "을", "를", "의", "에",
                    "와", "과", "도", "만", "로", "랑", "나"}, key=len, reverse=True)


def stem_of(word: str) -> tuple[str, str]:
    """The word without its last particle, and the particle ("앞의" -> "앞", "의"); a word with none is itself."""
    for particle in PARTICLES:
        if word.endswith(particle) and len(word) > len(particle):
            return word[:-len(particle)], particle
    return word, ""


def how_said(word: str, saids: tuple[str, str], before: str = "", after: str = "") -> tuple[str, str] | None:
    """How the transcript has the script word, as (the form it matched, why), or None when the word was not said.
    The word's own letters come first, then its number form (said_forms of both, so that 오만 is found as "5만", not
    only as 50000), then the transcript with letters said by name, then the word's stem with another particle or
    none. A one-syllable stem ("앞" of "앞의") is looked for with the next script word's first syllable after it (or
    the last one before it), so that it is found where it was said and not as any 앞 anywhere."""
    said, named = saids
    plain = hangul(same_form(word))
    forms = [(word, form) for form in said_forms(word)] + [(plain, form) for form in said_forms(plain)]
    for base, form in forms:
        if said_as(form) in said:
            return form, why_said(base, form)
    for base, form in forms:
        if said_as(form) in named:
            return form, "글자 이름을 영문 글자로 적음(엘→L, 오→O)"
    stem, particle = stem_of(word)
    if not particle or (len(stem) < 2 and not (before or after)):
        return None
    for other in [""] + [p for p in PARTICLES if p != particle]:
        heard_word = stem + other
        context = (heard_word + after[:1] if after else before[-1:] + heard_word) if len(stem) < 2 else heard_word
        for form in dict.fromkeys([context, linked(context), linked(spoken(context))]):
            if said_as(form) in said or said_as(form) in named:
                return heard_word, f"조사만 다름('{particle}' 대신 '{other or '없음'}'): 내용 낱말 '{stem}'은 말함"
    return None


def why_said(base: str, form: str) -> str:
    """Why the spoken form ``form`` of the script word ``base`` counts as said."""
    return ("연음: 받침이 뒤 모음으로 넘어가 소리 나는 대로 적음"
            if form == linked(base) != base or form in partly_linked(base)
            else "표준 발음대로 적음(비음화·유음화·격음화·구개음화)"
            if form == linked(spoken(base)) != base or form in partly_linked(spoken(base))
            else "ㄴ·ㄹ·ㅁ·ㅇ 뒤의 ㅎ을 약하게 말함(전화→저놔)" if form in (weak_h(base), linked(weak_h(base)))
            or form in partly_linked(weak_h(base))
            else "끝의 '의'를 '에'로 말함(표준 발음 허용)" if form == base[:-1] + "에" and base.endswith("의")
            else "모음을 줄이거나 풀어 적음(바꿔/바꾸어, 봐/보아): 같은 말" if form in vowels_joined(base)
            else "받침·모음이 같은 소리(ㅐ/ㅔ 등)" if form == base
            else "숫자나 된소리로 적음")


TENSE = {0: 1, 3: 4, 7: 8, 9: 10, 12: 13}  # ㄱㄷㅂㅅㅈ -> ㄲㄸㅃㅆㅉ
# A final consonant before a vowel moves to it (연음): final -> (final left, the next syllable's lead). ㅇ stays, ㅎ goes.
LINK = {1: (0, 0), 2: (0, 1), 3: (1, 10), 4: (0, 2), 5: (4, 12), 6: (0, 2), 7: (0, 3), 8: (0, 5), 9: (8, 0),
        10: (8, 6), 11: (8, 7), 12: (8, 10), 13: (8, 16), 14: (8, 17), 15: (0, 5), 16: (0, 6), 17: (0, 7), 18: (17, 10),
        19: (0, 9), 20: (0, 10), 22: (0, 12), 23: (0, 14), 24: (0, 15), 25: (0, 16), 26: (0, 17), 27: (0, 11)}


def linked(word: str, only: set[int] | None = None) -> str:
    """The word as it is said, its final consonants moved onto the vowels after them: "돌에는" as "도레는", "읽어"
    as "일거". Whisper writes the sound when nothing around tells it the spelling (found 2026-11-21, attempt 3 of
    mission #4: "돌에는" at a sentence's start, written "도레는" in both takes and with it as the prompt). With
    ``only``, just the joins at those places (the syllable before each) are linked: see link_places."""
    chars = list(word)
    for i in link_places(word):
        if only is None or i in only:
            here, after = ord(chars[i]) - 0xAC00, ord(chars[i + 1]) - 0xAC00
            left, lead = LINK[here % 28]
            chars[i] = chr(0xAC00 + here - here % 28 + left)
            chars[i + 1] = chr(0xAC00 + lead * 588 + after % 588)
    return "".join(chars)


def link_places(word: str) -> list[int]:
    """Where a final consonant meets a vowel in the word (the syllable before the join)."""
    return [i for i in range(len(word) - 1)
            if 0 <= ord(word[i]) - 0xAC00 < 11172 and 0 <= ord(word[i + 1]) - 0xAC00 < 11172
            and (ord(word[i + 1]) - 0xAC00) // 588 == 11 and (ord(word[i]) - 0xAC00) % 28 in LINK]


def partly_linked(word: str) -> list[str]:
    """The word with some of its joins linked and not others: Whisper writes "돌아가거든요" as "도라가거든요",
    linking the first join only (the trial script of 2026-11-21). At most four joins are tried each way."""
    places = link_places(word)[:4]
    return [linked(word, {place for place, on in zip(places, chosen) if on})
            for chosen in itertools.product((False, True), repeat=len(places)) if any(chosen) and not all(chosen)]


def spoken(word: str) -> str:
    """The word as standard Korean says it across its syllables, besides linking (linked): 비음화 (국물 궁물, 입니다
    임니다, 믿는 민는, 종로 종노, 국립 궁닙), 유음화 (신라 실라, 칼날 칼랄), 격음화 (축하 추카, 좋다 조타, 많다
    만타) and 구개음화 (굳이 구지, 같이 가치, 닫혀 다쳐). Whisper may write any of these sounds as it hears them (the owner,
    2026-11-21: a word the transcript writes as it is said was said, whatever its spelling)."""
    chars = list(word)
    for i in range(len(chars) - 1):
        here, after = ord(chars[i]) - 0xAC00, ord(chars[i + 1]) - 0xAC00
        if not (0 <= here < 11172 and 0 <= after < 11172):
            continue
        coda, lead, vowel = here % 28, after // 588, (after % 588) // 28
        if coda in (7, 25) and lead == 11 and vowel == 20:  # ㄷ, ㅌ before 이
            coda, lead = 0, 12 if coda == 7 else 14
        elif coda in (27, 6, 15) and lead in (0, 3, 12):  # ㅎ, ㄶ, ㅀ before ㄱ, ㄷ, ㅈ
            coda, lead = {27: 0, 6: 4, 15: 8}[coda], {0: 15, 3: 16, 12: 14}[lead]
        elif lead == 18 and CODA_SAME.get(coda, coda) in (1, 7, 17):  # ㄱ, ㄷ, ㅂ (or ㅈ) before ㅎ
            said = CODA_SAME.get(coda, coda)
            palatal = coda == 22 or (said == 7 and vowel in (20, 6))  # ㅈ+ㅎ, and ㄷ+히/혀 (닫혀 다쳐)
            coda, lead = 8 if coda in (9, 11) else 0, 14 if palatal else {1: 15, 7: 16, 17: 17}[said]
        said = CODA_SAME.get(coda, coda)
        if lead == 5 and said in (1, 7, 16, 17, 21):  # ㄹ after ㅁ, ㅇ (and ㄱ, ㄷ, ㅂ) is said ㄴ
            lead = 2
        if lead in (2, 6) and said in (1, 7, 17):  # ㄱ, ㄷ, ㅂ before ㄴ, ㅁ
            coda = {1: 21, 7: 4, 17: 16}[said]
        elif said == 4 and lead == 5:
            coda = 8
        elif said == 8 and lead == 2:
            lead = 5
        chars[i] = chr(0xAC00 + here - here % 28 + coda)
        chars[i + 1] = chr(0xAC00 + lead * 588 + after % 588)
    return "".join(chars)


def weak_h(word: str) -> str:
    """The word with an ㅎ after ㄴ, ㄹ, ㅁ or ㅇ said weakly, as Korean mostly does (전화 저놔, 실험 시럼, 은행 으냉):
    found 2026-11-22, attempt 1 of mission #5, "시험해" written "시험에" in two takes, and the voice was made again."""
    chars = list(word)
    for i in range(len(chars) - 1):
        here, after = ord(chars[i]) - 0xAC00, ord(chars[i + 1]) - 0xAC00
        if 0 <= here < 11172 and 0 <= after < 11172 and here % 28 in (4, 8, 16, 21) and after // 588 == 18:
            chars[i + 1] = chr(0xAC00 + 11 * 588 + after % 588)
    return "".join(chars)


# A verb's two vowels joined or written apart: 바꿔 and 바꾸어, 봐 and 보아, 돼 and 되어, 가져 and 가지어, 해 and 하여
# are the same word, and Whisper writes either. Found 2026-11-26: attempt 13 of mission #5 lost its voice on "차례를 바꿔",
# which Whisper wrote "바꾸어" in both takes, and the production stopped before any picture.
JOINED = {14: (13, 4), 9: (8, 0), 10: (11, 4), 6: (20, 4)}  # ㅝ = ㅜ+ㅓ, ㅘ = ㅗ+ㅏ, ㅙ = ㅚ+ㅓ, ㅕ = ㅣ+ㅓ (vowel numbers)
APART = {(first, second): joined for joined, (first, second) in JOINED.items()}
O_LEAD, HA, YEO = 11, "하", 6  # ㅇ as a lead, the syllable 하, the vowel ㅕ


def syllable(lead: int, vowel: int, coda: int = 0) -> str:
    return chr(0xAC00 + lead * 588 + vowel * 28 + coda)


def vowels_joined(word: str) -> list[str]:
    """The word with one verb vowel pair written the other way: joined (바꾸어 -> 바꿔, 하였다 -> 했다) or apart (바꿔 ->
    바꾸어, 했다 -> 하였다, 봐요 -> 보아요). The final consonant goes with the second vowel (바꿨 = 바꾸었)."""
    out = []
    for i, char in enumerate(word):
        code = ord(char) - 0xAC00
        if not 0 <= code < 11172:
            continue
        lead, vowel, coda = code // 588, (code % 588) // 28, code % 28
        if lead != O_LEAD and vowel in JOINED:
            first, second = JOINED[vowel]
            out.append(word[:i] + syllable(lead, first) + syllable(O_LEAD, second, coda) + word[i + 1:])
        if lead == 18 and vowel == 1:  # 해 -> 하여, 했 -> 하였
            out.append(word[:i] + HA + syllable(O_LEAD, YEO, coda) + word[i + 1:])
        if coda == 0 and i + 1 < len(word) and 0 <= ord(word[i + 1]) - 0xAC00 < 11172:
            after = ord(word[i + 1]) - 0xAC00
            a_lead, a_vowel, a_coda = after // 588, (after % 588) // 28, after % 28
            if a_lead == O_LEAD and (vowel, a_vowel) in APART:
                out.append(word[:i] + syllable(lead, APART[(vowel, a_vowel)], a_coda) + word[i + 2:])
            if char == HA and a_lead == O_LEAD and a_vowel == YEO:  # 하여 -> 해
                out.append(word[:i] + syllable(18, 1, a_coda) + word[i + 2:])
    return [form for form in dict.fromkeys(out) if form != word]


def said_forms(word: str) -> list[str]:
    """The ways a script word may be written down when it was said as written: as it is; with a first Sino-Korean
    digit as a digit ("일주" heard as "1주": sino_number needs a place word, found 2026-11-21, attempt 1 of mission
    #4 lost both its voices on "세계 일주"); and with a plain consonant tensed at the start of a later syllable, as
    Korean says it in compounds ("하울랜드섬" heard as "하울랜드 썸", the same day). Only plain to tense: a tense
    consonant heard plain ("잎끝을" as "입긋을") is another sound. A final 의 (the particle) may be said 에, as the
    standard allows, and is written so ("화면의" as "화면에", attempt 3 of mission #4). And as it is said (linked)."""
    soft = weak_h(word)
    forms = list(dict.fromkeys([word, linked(word), linked(spoken(word)), *partly_linked(word),
                                *partly_linked(spoken(word)), soft, linked(soft), *partly_linked(soft),
                                *vowels_joined(word)]))
    if len(word) >= 3 and word.endswith("의"):
        forms.append(word[:-1] + "에")
    if len(word) >= 2 and word[0] in SINO_DIGITS:
        forms.append(f"{SINO_DIGITS[word[0]]}{word[1:]}")
    for form in list(forms):
        places = [i for i, char in enumerate(form) if i > 0 and 0 <= ord(char) - 0xAC00 < 11172
                  and (ord(char) - 0xAC00) // 588 in TENSE][:5]
        for chosen in itertools.product((False, True), repeat=len(places)):
            if any(chosen):
                chars = list(form)
                for place, tense in zip(places, chosen):
                    if tense:
                        code = ord(chars[place]) - 0xAC00
                        chars[place] = chr(0xAC00 + TENSE[code // 588] * 588 + code % 588)
                forms.append("".join(chars))
    return forms


VOWEL_SAME = {1: 5, 3: 7, 10: 15, 11: 15}
CODA_SAME = {2: 1, 3: 1, 9: 1, 24: 1, 5: 4, 6: 4, 19: 7, 20: 7, 22: 7, 23: 7, 25: 7, 27: 7,
             11: 8, 12: 8, 13: 8, 15: 8, 10: 16, 14: 17, 18: 17, 26: 17}


def sound(text: str) -> str:
    """The text as it sounds: ㅐ and ㅔ (and ㅙ, ㅚ, ㅞ) are said alike, and a final consonant is said as one of seven.
    Whisper writes a sound as its commoner spelling (found 2026-11-13: 새잎 as "새 입", 새순 as "세순"), which is
    not a word the voice dropped; a different sound (잎끝을 heard as "입긋을") still is."""
    out = []
    for char in text:
        code = ord(char) - 0xAC00
        if 0 <= code < 11172:
            lead, vowel, coda = code // 588, (code % 588) // 28, code % 28
            char = chr(0xAC00 + lead * 588 + VOWEL_SAME.get(vowel, vowel) * 28 + CODA_SAME.get(coda, coda))
        out.append(char)
    return "".join(out)


def unit_written_short(word: str, heard: str) -> bool:
    """A number with a unit ("56킬로미터로") that Whisper wrote with the unit's symbol ("56km로"): the digits and the
    ending after the unit were heard."""
    number = re.match(r"[0-9]+", word)
    if not number:
        return False
    ending = re.search(r"(로|으로|를|을|에|의|은|는|이|가)$", word)
    pattern = re.escape(number.group()) + r"\s*[A-Za-z%°/²³.]+\s*" + (re.escape(ending.group()) if ending else "")
    return bool(re.search(pattern, heard))


HINT_SLACK = 0.02  # how much worse the hinted transcript may be overall (found 2026-11-21, attempt 3 of mission #4)
NEAR = 0.75  # how alike, sound by sound, the script word and what the first listen wrote there must be


def jamo(text: str) -> str:
    """The Hangul text as its sounds one by one (lead, vowel, final), the way two words are compared for nearness."""
    out = []
    for char in text:
        code = ord(char) - 0xAC00
        if 0 <= code < 11172:
            out += [chr(0x1100 + code // 588), chr(0x1161 + (code % 588) // 28)]
            out += [chr(0x11A7 + code % 28)] if code % 28 else []
        else:
            out.append(char)
    return "".join(out)


def written_near(word: str, heard: str) -> bool:
    """Whether the first listen wrote something near the word: a stretch of its Hangul, as long as the word, alike
    sound by sound (성형 or 상영 for 상형). A word the voice dropped has nothing near, and stays missing."""
    said, size, sounds = hangul(heard), len(word), jamo(word)
    return any(difflib.SequenceMatcher(None, sounds, jamo(said[i:i + size]), autojunk=False).ratio() >= NEAR
               for i in range(max(0, len(said) - size) + 1))


def heard_with_hint(script: str, heard: str, missing: list[str], hinted: str | None) -> tuple[list[str], list[str]]:
    """The words still missing, and those heard once Whisper was told to expect them. Whisper writes a rare word as a
    commoner one near it in sound, and not the same one each time: found 2026-11-21, attempt 3 of mission #4 stopped
    on 상형 (상형 문자), written 성형, 상영 and 상형 in its three takes, and as 상형 in all three when the missed word
    was given as the prompt. A word counts as said when the hinted listen has it, the first listen wrote something
    near it, and the hinted transcript is not worse overall than the first by more than HINT_SLACK."""
    if not missing or hinted is None or error_rate(script, hinted) > error_rate(script, heard) + HINT_SLACK:
        return missing, []
    still = set(missing_words(script, hinted))
    cleared = [word for word in missing if word not in still and written_near(word, heard)]
    return [word for word in missing if word not in cleared], cleared


def heard_as(script: str, heard: str) -> dict[str, str]:
    """The script's words that the transcript writes otherwise and still counts as said, each with the spoken form it
    matched and why, so that a reviewer reads "돌에는: 도레는 (연음)" and does not take the spelling for a miss. Found
    2026-11-21, attempt 3 of mission #4: the review passed the Short, scheduled it, then failed it and made it private
    on "도레는", which is how 돌에는 is said (Korean moves a final consonant onto the vowel after it)."""
    written, saids, found = hangul(same_form(heard)), heard_sounds(heard), {}
    words = [hangul(token) for token in script.split()]
    for i, word in enumerate(words):
        plain = hangul(same_form(word))
        if len(word) < 2 or word in found or plain in written:
            continue
        # the word's own letters first, so that 만들어요 is told as 마드러요, not 10000…
        how = how_said(word, saids, words[i - 1] if i else "", words[i + 1] if i + 1 < len(words) else "")
        if how:
            found[word] = f"{how[0]} ({how[1]})"
    return found


def main() -> int:
    audio, script_file, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    script = script_file.read_text(encoding="utf-8")
    import torch
    from transformers import pipeline

    device = 0 if torch.cuda.is_available() else -1
    asr = pipeline("automatic-speech-recognition", model=MODEL, device=device,
                   torch_dtype=torch.float16 if device == 0 else torch.float32)
    result = asr(str(audio), generate_kwargs={"language": "korean", "task": "transcribe"}, return_timestamps="word")
    heard = result["text"]
    words = [[round(chunk["timestamp"][0], 2), round(chunk["timestamp"][1] if chunk["timestamp"][1] is not None
                                                     else chunk["timestamp"][0], 2), chunk["text"].strip()]
             for chunk in result.get("chunks", []) if chunk.get("timestamp") and chunk["timestamp"][0] is not None]
    missing, hinted = missing_words(script, heard), None
    if missing:  # listen again expecting the missed words (heard_with_hint)
        prompt = asr.tokenizer.get_prompt_ids(", ".join(missing), return_tensors="pt").to(asr.device)
        hinted = asr(str(audio), generate_kwargs={"language": "korean", "task": "transcribe", "prompt_ids": prompt},
                     return_timestamps=True)["text"]
    missing, cleared = heard_with_hint(script, heard, missing, hinted)
    report = {"transcript": heard.strip(), "cer": error_rate(script, heard), "missing": missing,
              "heard_as": heard_as(script, heard), "words": words}
    if hinted is not None:
        report.update(hint_transcript=hinted.strip(), heard_with_hint=cleared)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"cer": report["cer"], "missing": report["missing"][:10]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
