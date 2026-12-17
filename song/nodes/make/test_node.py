"""노래 노드 넷을 이어서: 만들기 → 듣고 고르기 → 다시 하기 → 사람 확인 → 다듬기 → 시각."""
from datetime import timedelta
import json
from pathlib import Path

import pytest

from common import jobs, settings, workflow

LYRICS = "[Verse 1]\n카운트다운 세다 졸아서\n\n[Chorus]\n이 맛이 새해의 기쁨\n떡국 한 그릇 비우고"


@pytest.fixture
def song(studio, s):
    def make(**more):
        params = {name: more.get(name, {}) for name in ("make", "hear", "loop", "ask", "polish", "times")}
        return studio.flow("yt/me/song", s("05_plan", "give", params={"data": {"lyrics": LYRICS, "caption": "indie pop,", "plan.빠르기": "약 116 BPM으로 밝게"}}),
                           s("10_make", "song/make", retries=0, params={"bpm": "{plan.빠르기}", "seed": 1, "style_more": "clear Korean"} | params["make"]), s("15_hear", "song/hear", retries=0, params=params["hear"]),
                           s("20_again", "loop", params={"to": "make", "until": {"song.verdict": "PASS"}, "say": "song.items", "max": 1} | params["loop"]),
                           s("25_ask", "approve", params={"text": "들어 보세요. {song.heard}", "send": ["file:song/picked.flac"], "redo_to": "make"}),
                           s("30_polish", "song/polish", retries=0, params=params["polish"]), s("35_times", "song/line_times", retries=0, params=params["times"]))
    return make


def file(studio, job, name):
    return settings.data_dir() / studio.job(job)["folder"] / name


def test_two_are_enough_when_one_is_clear(studio, song):
    studio.ears.wrong = {"s1.flac": 0.3, "s2.flac": 0.05}
    flow = song()
    assert workflow.look(flow).errors == []
    job = studio.start(flow)
    assert studio.status(job) == "needs_person" and len(studio.comfy.graphs) == 2  # 또렷한 곡이 나와 더 만들지 않음
    words = studio.comfy.graphs[0]["5"]["inputs"]
    assert (words["bpm"], words["tags"], words["seed"], words["duration"], words["language"]) == (116, "indie pop, clear Korean", 1, 180.0, "ko")
    data = studio.data_of(job)
    assert data["song.picked"] == "s2.flac" and "95% 맞음" in data["song.heard"] and json.loads(file(studio, job, "song/words.json").read_text("utf-8"))["words"][0]["text"] == "s2.flac"
    jobs.answer(studio.con, job, "ok")
    studio.go()
    assert studio.status(job) == "done", jobs.why_failed(studio.job(job))
    refined = studio.comfy.graphs[2]
    assert (refined["8"]["inputs"]["denoise"], refined["8"]["inputs"]["steps"], refined["7"]["class_type"], refined["5"]["inputs"]["seed"]) == (0.6, 8, "VAEEncodeAudio", 2)
    assert studio.data_of(job)["polish.used"] == "0.6" and studio.made == [("picked.flac", "listen.mp3"), ("s2_60.flac", "master"), ("final.wav", "final.mp3")]
    assert file(studio, job, "song/lines.srt").read_text("utf-8").startswith("1\n00:00:23,891 --> 00:00:27,500\n이 맛이 새해의 기쁨\n") and len(studio.data_of(job)["lines"]) == 2


def test_composed_once_when_comfyui_remembers(studio, song):
    """계산해 둔 것을 남기는 ComfyUI면: 두 곡의 작곡을 먼저 모아 하고, 다듬을 때 같은 작곡을 이어 씀."""
    studio.comfy.argv, studio.ears.wrong = ["main.py", "--cache-ram", "3", "4"], {"s1.flac": 0.3, "s2.flac": 0.05}
    job = studio.start(song())
    jobs.answer(studio.con, job, "ok")
    studio.go()
    asked = studio.comfy.graphs
    assert studio.status(job) == "done" and ["8" in one for one in asked] == [False, False, True, True, True]
    assert asked[0]["5"] == asked[2]["5"] and asked[1]["5"] == asked[3]["5"] == asked[4]["5"]  # 하나라도 다르면 다시 계산함
    assert asked[4]["12"]["inputs"]["source"] == ["5", 0] and asked[4]["7"]["class_type"] == "VAEEncodeAudio"  # 작곡이 소리 읽기보다 먼저: 아니면 13분


def test_more_are_made_only_when_none_is_clear(studio, song):
    studio.ears.wrong = {"s1.flac": 0.3, "s2.flac": 0.4, "s3.flac": 0.2, "s4.flac": 0.25}
    job = studio.start(song())
    assert len(studio.comfy.graphs) == 4 and studio.data_of(job)["song.picked"] == "s3.flac" and studio.status(job) == "needs_person"  # 넷이면 그중 나은 것으로
    assert [len(asked["files"]) for what, asked in studio.ears.asked] == [2, 2]  # 들은 것은 또 듣지 않음


@pytest.mark.parametrize("clear", [True, False])
def test_new_words_when_the_songs_stay_unclear(studio, s, claude, clear):
    """90%가 안 되면: 같은 가사로 한 번 더 → 안 들린 말을 알려 가사를 바꿈 → 그래도 안 되면 사람에게."""
    claude.say({"answer": {"part_1": "[Verse 1]\n떡국", "part_2": "pop"}}, {"answer": {"part_1": "[Verse 1]\n우유", "part_2": "pop"}})
    back = {"until": {"song.verdict": "PASS"}, "max": 1}
    flow = studio.flow("yt/me/words", s("05_write", "ai_check", params={"answer": "fields", "fields": ["가사", "분위기"], "prompt": "써 줘"}),
                       s("10_make", "song/make", params={"seed": 1}, **{"in": {"lyrics": "write.가사", "caption": "write.분위기"}}),
                       s("15_hear", "song/hear", params={"good": 0.1, "most": 0.1}, **{"in": {"lyrics": "write.가사"}}),
                       s("20_again", "loop", params=back | {"to": "make", "on_max": "go"}), s("25_words", "loop", params=back | {"to": "write", "say": "song.hard"}))
    studio.ears.wrong = {f"s{number}.flac": 0.12 for number in range(1, 9)} | ({"s6.flac": 0.1} if clear else {})
    assert workflow.look(flow).errors == []
    job = studio.start(flow)
    data = studio.data_of(job)
    if clear:
        assert studio.status(job) == "done" and data["song.picked"] == "s6.flac" and [one["seed"] for one in data["songs.made"]] == [5, 6]  # 앞 가사의 곡과 섞이지 않음
    else:
        assert studio.status(job) == "needs_person" and [one["seed"] for one in data["songs.made"]] == [5, 6, 7, 8] and len(claude.calls()) == 2  # 끝없이 돌지 않음
    asked = json.dumps(claude.calls()[1]["stdin"], ensure_ascii=False)
    assert "안 들린 말(자주 안 들린 것부터): 떡국" in asked and "앞서 낸 답" in asked and "88%만" in asked  # 지난 가사는 AI 노드가 스스로 봄(베이스 12-17)


def test_nobody_sings(studio, song):
    job = studio.start(song())
    assert studio.status(job) == "needs_person" and "목소리가 들리지 않음" in json.loads(studio.job(job)["question_json"])["message"] and "목소리가 들리지 않음" in studio.data_of(job)["song.heard"]


def test_a_person_who_does_not_like_it_gets_new_ones(studio, song):
    studio.ears.wrong = {"s1.flac": 0.01, "s2.flac": 0.05, "s3.flac": 0.08, "s4.flac": 0.09}
    job = studio.start(song())
    jobs.answer(studio.con, job, "redo", "다른 느낌으로")
    studio.go()
    assert studio.data_of(job)["song.picked"] == "s3.flac" and [one["seed"] for one in studio.data_of(job)["songs.made"]] == [3, 4]  # 또렷해도 싫다고 한 것은 빠짐
    assert file(studio, job, "songs_before/s1.flac").is_file()


def test_lost_words_make_it_lighter_and_then_the_song_itself(studio, song):
    studio.ears.wrong = {"s1.flac": 0.05}
    studio.ears.clear = {"picked.flac": [0.1, 0.1], "s1_60.flac": [0.9, 0.1], "s1_45.flac": [0.2, 0.1]}
    flow = song(make={"takes": 1})
    job = studio.start(flow)
    jobs.answer(studio.con, job, "ok")
    studio.go()
    assert studio.data_of(job)["polish.used"] == "0.45" and studio.comfy.uploads == 2
    studio.ears.clear |= {"s1_45.flac": [0.9, 0.9], "s1_30.flac": [0.9, 0.9]}
    job = studio.start(flow)
    jobs.answer(studio.con, job, "ok")
    studio.go()
    assert "원래 노래" in studio.data_of(job)["polish.used"] and ("picked.flac", "master") in studio.made


def test_waits_for_others_and_goes_on_from_what_is_made(studio, song, monkeypatch):
    studio.comfy.others = 1
    job = studio.start(song())
    assert studio.status(job) == "waiting" and studio.comfy.graphs == []  # 남의 작업은 그대로 둠
    studio.comfy.others, studio.ears.wrong = 0, {"s1.flac": 0.05}

    later = settings.now() + timedelta(minutes=2)
    monkeypatch.setattr(settings, "now", lambda: later)
    studio.go()
    assert studio.status(job) == "needs_person" and len(studio.comfy.graphs) == 2


def test_why_it_did_not_work_is_told(studio, song):
    studio.comfy.refuse = {"error": {"message": "bad"}, "node_errors": {"1": {"errors": [{"message": "Value not in list", "details": "unet_name: 'x.safetensors' not in ['y']"}]}}}
    job = studio.start(song())
    assert studio.status(job) == "failed" and "모델 파일이 없음: x.safetensors" in jobs.why_failed(studio.job(job))
    studio.comfy.fail = "Allocation on device"
    job = studio.start(song())
    assert "GPU 메모리가 모자람" in jobs.why_failed(studio.job(job))
    job = studio.start(song(make={"bpm": "아주 빠르게"}))
    assert "빠르기에는 30에서 300" in jobs.why_failed(studio.job(job))


def test_music_without_words_needs_no_lyrics(studio, s):
    flow = studio.flow("bgm", s("05_p", "give", params={"data": {"caption": "calm piano"}}), s("10_m", "song/make", params={"instrumental": True, "takes": 1, "seconds": "30", "model": "turbo", "bpm": "126~140"}))
    assert workflow.look(flow).errors == []
    assert studio.status(studio.start(flow)) == "done" and studio.comfy.graphs[0]["5"]["inputs"]["lyrics"] == "[Instrumental]" and studio.comfy.graphs[0]["8"]["inputs"]["steps"] == 8 and studio.comfy.graphs[0]["5"]["inputs"]["bpm"] == 133


def test_any_sound_can_be_finished_without_the_gpu(studio, s):
    flow = studio.flow("voice", s("05_p", "give", params={"files": {"voice.wav": "x"}}), s("10_fin", "song/polish", params={"again": False}, **{"in": {"file:song/picked.flac": "file:voice.wav"}}))
    assert workflow.look(flow).errors == []
    job = studio.start(flow)
    assert studio.status(job) == "done" and studio.comfy.graphs == [] and studio.data_of(job)["fin.used"] == "그대로"


def test_wrong_settings_are_caught_before_it_runs(studio, song):
    assert any("모르는 노래 모델" in one for one in workflow.look(song(make={"model": "none"})).errors)
    assert any("0과 1 사이" in one for one in workflow.look(song(polish={"strength": 2})).errors)


def test_the_mood_is_put_together_from_what_was_picked(studio, s):
    flow = studio.flow("f", s("05_p", "give", params={"data": {"words": "[Verse 1]\n떡국", "genre.분위기": "hip-hop,", "feel.글": "sung bright"}}),
                       s("10_m", "song/make", params={"takes": 1, "caption": "{genre.분위기} solo vocal, {feel.글}", "style_more": "clear Korean"}, **{"in": {"lyrics": "words"}}))
    assert workflow.look(flow).errors == []
    studio.start(flow)
    assert studio.comfy.graphs[0]["5"]["inputs"]["tags"] == "hip-hop, solo vocal, sung bright, clear Korean"


def test_humming_and_made_up_words_around_the_song_do_not_count(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "_shared" / "media"))
    import score
    words = "이불 밖은 위험해 문틈에 선 찬바람"
    assert score.rate(words, words) == score.rate(words, f"아르바이트 아라라라 {words} 아 아 아 아 협조해 주신 모든 분들께 감사드립니다") == 0
    assert score.rate(words, "이불 밖은 위험해 아 아 아 아 아 문틈에 선 찬바람") == 0
    assert score.rate(words, "이불 밖은 위험해") > 0.4 and score.rate(words, "아 아 아 아") == 1 and score.rate(words, "") == 1  # 빠진 줄은 그대로 셈


def test_a_line_written_over_the_humming_is_found_where_it_is_sung(monkeypatch):
    """적힌 자리에서 들리지 않는 줄만 앞뒤 줄 사이에서 다시 찾음. 들리는 줄과, 어디에도 없는 줄은 그대로."""
    np = pytest.importorskip("numpy")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "_shared" / "media"))
    import ears
    sung = [("버스", 27.0, 27.8), ("창에", 27.8, 28.4), ("노을", 28.6, 29.5), ("뜨는", 31.0, 32.0), ("알림", 32.0, 33.0)]

    def ear(asked, return_timestamps=False, generate_kwargs=None):  # 소리의 값이 곧 그 시각
        raw = asked["raw"]
        begin, end = float(raw[0]), float(raw[-1])
        inside = [(text, max(a, begin), min(b, end)) for text, a, b in sung if a < end - 0.2 and b > begin + 0.2]
        return {"text": " ".join(text for text, _, _ in inside) or "아멘", "chunks": [{"text": text, "timestamp": (a - begin, b - begin)} for text, a, b in inside]}

    sound = np.arange(0, 40 * ears.SR) / ears.SR
    spans, moved = ears.refound(ear, sound, [[14.2, 17.4], [31.0, 33.0]], ["버스 창에 노을", "뜨는 알림"])
    assert moved == {0} and abs(spans[0][0] - 27.0) < 0.3 and spans[0][1] <= 30 and spans[1] == [31.0, 33.0]
    assert ears.refound(ear, sound, [[14.2, 17.4], [31.0, 33.0]], ["어디에도 없는 말", "뜨는 알림"]) == ([[14.2, 17.4], [31.0, 33.0]], set())


def test_each_word_gets_its_own_time(monkeypatch):
    """낱말마다 부르기 시작한 때. 안 들린 낱말은 앞뒤 사이, 늘 차례대로, 줄 밖으로 나가지 않음."""
    pytest.importorskip("numpy")
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "_shared" / "media"))
    import ears
    lyrics = "[Verse 1]\n버스 창에 번진 노을\n손안에서 뜨는 알림"
    words = [{"text": one, "start": a, "end": b} for one, a, b in (("버스", 10.0, 10.5), ("창에", 10.5, 11.6), ("노을", 13.0, 14.0), ("손안에서", 15.0, 16.0), ("뜨는", 16.0, 16.5))]
    picked = ears.wanted(lyrics, [])
    first, second = ears.word_starts(lyrics, words, picked, [[10.0, 14.2], [15.0, 18.0]])
    assert first[0] == 10.0 and first[1] == 10.5 and 10.5 < first[2] < 13.0 == first[3]
    assert second[:2] == [15.0, 16.0] and 16.0 < second[2] < 18.0
    assert ears.word_starts(lyrics, [], picked, [[10.0, 14.2], [15.0, 18.0]])[0] == [10.0, 10.99, 11.97, 12.96]  # 아무것도 안 들렸으면 글자 수대로
