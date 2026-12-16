"""노래 노드 넷을 이어서: 만들기 → 듣고 고르기 → 다시 하기 → 사람 확인 → 다듬기 → 시각."""
from datetime import timedelta
import json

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
    assert studio.data_of(job)["polish.used"] == "0.6" and studio.made == [("s2_60.flac", "master"), ("final.wav", "final.mp3")]
    assert file(studio, job, "song/lines.srt").read_text("utf-8").startswith("1\n00:00:23,891 --> 00:00:27,500\n이 맛이 새해의 기쁨\n") and len(studio.data_of(job)["lines"]) == 2


def test_more_are_made_only_when_none_is_clear(studio, song):
    studio.ears.wrong = {"s1.flac": 0.3, "s2.flac": 0.4, "s3.flac": 0.2, "s4.flac": 0.25}
    job = studio.start(song())
    assert len(studio.comfy.graphs) == 4 and studio.data_of(job)["song.picked"] == "s3.flac" and studio.status(job) == "needs_person"  # 넷이면 그중 나은 것으로
    assert [len(asked["files"]) for what, asked in studio.ears.asked] == [2, 2]  # 들은 것은 또 듣지 않음


def test_nobody_sings(studio, song):
    job = studio.start(song())
    assert studio.status(job) == "needs_person" and "조건이 맞지" in json.loads(studio.job(job)["question_json"])["message"] and "목소리가 들리지 않음" in studio.data_of(job)["song.heard"]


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
