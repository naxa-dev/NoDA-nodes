"""When each lyric line is sung, for the Short's captions and cut (12-06 lessons):
- Whisper's word times stretch the first word of a phrase back over the intro, so lines are found by aligning the
  song's letters with the letters Whisper heard, then
- each line's start is then checked on the mastered song (pin_onsets): Whisper's mid-window word times and the
  letter-aligned start are candidates, and the one where the line's first syllables are heard from just before
  it and cut 0.5 s after it is used.
The re-rendered take keeps the SFT take's timing, so the SFT take's words are used for the alignment."""
import difflib
import re

import numpy as np

SR16 = 16000


def hangul(s):
    return re.sub(r"[^가-힣]", "", s)


def sections(lyrics):
    """[(tag, [lines])] in order; tags without the brackets."""
    out, tag = [], ""
    for line in lyrics.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("["):
            tag = line.strip("[]")
            out.append((tag, []))
        elif out:
            out[-1][1].append(line)
        else:
            out.append(("", [line]))
    return out


def window_lines(lyrics, first_section="Verse 1", last_section="Chorus"):
    """The Short's lines: from the first section whose tag starts with first_section to the end of the first section
    after it whose tag starts with last_section (12-05 rule: a story verse + the hook; 12-07 owner: a hook start
    is the chorus alone, "Chorus" to "Chorus")."""
    secs = sections(lyrics)
    i = next(k for k, (t, _) in enumerate(secs) if t.startswith(first_section))
    j = next(k for k in range(i, len(secs)) if secs[k][0].startswith(last_section))
    return [ln for _, lines in secs[i:j + 1] for ln in lines]


def char_times(words):
    chars, times = [], []
    for w in words:
        h = hangul(w["text"])
        if not h:
            continue
        start = max(w["start"], w["end"] - 0.3 * len(h))  # no sung letter longer than 0.3 s from the word's end
        for i, c in enumerate(h):
            chars.append(c)
            times.append(start + (w["end"] - start) * (i + 0.5) / len(h))
    return "".join(chars), times


def line_spans(lyrics, words, wanted, strict=True):
    """Rough (start, end) of each wanted line in order, from letters aligned with what Whisper heard.
    NoDA: strict=False gives None for a line that was not heard instead of stopping."""
    lines = [ln for _, ls in sections(lyrics) for ln in ls]
    song = "".join(hangul(ln) for ln in lines)
    offsets, pos = [], 0
    for ln in lines:
        offsets.append((pos, pos + len(hangul(ln))))
        pos += len(hangul(ln))
    heard, times = char_times(words)
    at = {}
    for a, b, size in difflib.SequenceMatcher(None, song, heard, autojunk=False).get_matching_blocks():
        for k in range(size):
            at[a + k] = times[b + k]
    spans, cursor = [], 0
    for text in wanted:
        idx = next(i for i in range(cursor, len(lines)) if hangul(lines[i]) == hangul(text))
        cursor = idx + 1
        lo, hi = offsets[idx]
        hits = [(k, at[k]) for k in range(lo, hi) if k in at]
        if hits:
            mid = float(np.median([t for _, t in hits]))
            hits = [(k, t) for k, t in hits if abs(t - mid) <= 4.0]
        if len(hits) < max(2, (hi - lo) // 3):
            if not strict:
                spans.append(None)
                continue
            raise ValueError(f"line not heard in the take: {text} ({len(hits)}/{hi - lo} letters)")
        ks, ts = np.array([k for k, _ in hits]), np.array([t for _, t in hits])
        pace = float(np.clip(np.polyfit(ks, ts, 1)[0], 0.15, 0.6)) if len(set(ks)) > 1 else 0.3
        first, last = int(np.argmin(ks)), int(np.argmax(ks))
        spans.append([float(ts[first]) - (ks[first] - lo) * pace - 0.15, float(ts[last]) + (hi - 1 - ks[last]) * pace + 0.3])
    return spans


def first_word_hits(asr, audio16, a, length, key):
    """Times of the first word starting with key in a window from a, skipping a stretched first chunk."""
    out = asr({"raw": audio16[int(a * SR16): int((a + length) * SR16)], "sampling_rate": SR16}, return_timestamps="word",
              generate_kwargs={"language": "korean", "task": "transcribe"})
    for i, c in enumerate(out.get("chunks", [])):
        t0 = c["timestamp"][0]
        if t0 is None or (i == 0 and t0 < 0.3):  # Whisper stretches a window's first word back to its start
            continue
        h = hangul(c["text"])
        if h.startswith(key) or (len(key) == 2 and h[:1] == key[:1] and h[1:2] in key):
            return a + t0
    return None


def starts_with_key(text, key):
    h = hangul(text)
    return h.startswith(key) or (len(key) == 2 and h[:1] == key[:1] and h[1:2] in key)


def heard(asr, audio16, a, b):
    out = asr({"raw": audio16[int(max(0.0, a) * SR16): int(b * SR16)], "sampling_rate": SR16},
              generate_kwargs={"language": "korean", "task": "transcribe"})
    return out.get("text", "")


def onset_fits(asr, audio16, c, e, key, cut=0.5):
    """True when c looks like the line's start: a window from just before c begins with the line's first syllables,
    and one from c + cut does not (the first syllable is cut there)."""
    end = max(e, c + 3.0) + 0.5
    return (starts_with_key(heard(asr, audio16, c - 0.1, end), key)
            and not starts_with_key(heard(asr, audio16, c + cut, end), key))


FILLERS = ("자막", "제공", "구독", "시청", "감사합니다", "고맙습니다", "다음 영상", "광고", "한효정", "by", "계속 됩니다",
           "계속됩니다", "세계였습니다", "및", "포함하고")  # what Whisper makes up over music


def cleaned(text):
    """Whisper's made-up words dropped and a phrase it looped kept once ("A A A A" -> "A")."""
    words = [w for w in text.split() if not any(f in w for f in FILLERS)]
    return re.sub(r"(\S.{2,}?)(?:\s+\1)+", r"\1", " ".join(words))


def line_heard(asr, audio16, spans, texts, befores=(1.0, 0.6, 0.3), afters=(0.6, 0.2), good=0.15):
    """[(CER, heard)] per line, Whisper on a window around each line; the best of a few window edges (stopping at a
    good one), since over music one window sometimes comes back as a made-up phrase and its neighbour 0.4 s over is
    heard right. 12-07 v2 intro: 25-s windows over the whole Short heard "이 시각 이 시각…" (CER 0.96); per-line windows
    heard every line, but lines 3 and 7 only from some window edges."""
    from asr_check import error_rate
    out = []
    for (s, e), text in zip(spans, texts):
        best = None
        for b in befores:
            for a in afters:
                h = cleaned(heard(asr, audio16, s - b, e + a))
                best = min(best, (round(error_rate(text, h), 3), h)) if best else (round(error_rate(text, h), 3), h)
                if best[0] <= good:
                    break
            if best[0] <= good:
                break
        out.append(best)
    return out


def line_clarity(asr, audio16, spans, texts):
    """Each line's CER (line_heard): the same windows on the take and on the re-render tell whether the re-render
    lost the voice on a line."""
    return [c for c, _ in line_heard(asr, audio16, spans, texts)]


def pin_onsets(asr, audio16, spans, texts, backs=(2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0), length=9.5):
    """Each line's start. Two candidates: the median of Whisper's word times where the line's first word sits in the
    middle of a window (12-06 Sunday song: within 0.1-0.4 s of the hand-found starts where the letter-aligned ones were
    up to 2 s late), and the letter-aligned start itself (12-07 v2 intro: right where the median put line 1 at 27.6
    for 24.9 and line 7 at 53.9 for 49.8). The first candidate that fits (onset_fits) is used; if none fits, the
    median, then the letter-aligned start."""
    out, prev = [], None
    for (s, e), text in zip(spans, texts):
        key = hangul(text)[:2]
        starts = [max(0.0, s - b) for b in backs] + ([max(0.0, prev - 0.5)] if prev is not None else [])
        hits = [h for h in (first_word_hits(asr, audio16, a, length, key) for a in starts) if h is not None]
        if prev is not None:
            hits = [h for h in hits if h > prev + 0.8]
        candidates = ([round(float(np.median(hits)), 2)] if hits else []) + [round(float(s), 2)]
        candidates = [c for c in candidates if prev is None or c > prev + 0.8]
        onset = next((c for c in candidates if onset_fits(asr, audio16, c, e, key)), None)
        if onset is None:
            onset = candidates[0] if candidates else float(s)
        if prev is not None:
            onset = max(onset, prev + 0.8)
        out.append([round(onset, 2), round(e, 2)])
        prev = onset
    for k in range(len(out) - 1):  # a line ends before the next begins
        out[k][1] = round(min(out[k][1], out[k + 1][0] - 0.1), 2)
        if out[k][1] <= out[k][0] + 0.8:
            out[k][1] = round(out[k + 1][0] - 0.1, 2)
    return out
