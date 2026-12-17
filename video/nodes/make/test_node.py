"""영상 만들기와 검사: 그림을 어느 시각에 놓는지, 글을 어떻게 넘기는지, 무엇을 불합격으로 보는지."""
import pytest

from common import workflow

MAKE = {"id": "10_make", "node": "video/make", "params": {"title": "{words.제목}", "opening": "왜 벌써?\n한 살 더", "opening_tag": "오늘의 주제", "ending": "다음은\n*댓글로!*"}}


def shots(noda):
    return next(asked for name, asked in noda.asked if name == "render")["shots"]


def test_pictures_go_on_their_own_lines(cinema):
    job = cinema.start(cinema.film("f", MAKE))
    assert cinema.status(job) == "done"
    asked = cinema.asked[0][1]
    assert (asked["start"], asked["card"], asked["title"], asked["opening"], asked["ending"]) == (9.9, 20.4, "떡국 먹고 한 살", ["왜 벌써?", "한 살 더"], ["다음은", "*댓글로!*"])
    found = [(one["at"], one["file"].replace("\\", "/").rpartition("/")[2], one["again"]) for one in shots(cinema)]
    assert found == [(9.9, "1.png", False), (11.45, "2.png", False), (13.0, "3.png", False), (16.0, "4.png", False), (18.2, "4.png", True)]  # 4초 넘는 줄은 같은 그림을 가까이 한 번 더
    assert asked["cover_art"].endswith("5.png") and asked["end"] == 25.0
    made = cinema.data_of(job)["video.made"]
    assert made["longest"] <= 3.1 and made["again"] == 1


def test_a_picture_names_its_line_by_the_words(cinema):
    """번호를 세다 한 줄을 건너뛰어도 밀리지 않음. 되풀이되는 줄은 나온 차례대로, 노래에 없는 줄의 그림은 뺌."""
    words = ("늦잠 좋구나", "봄볕이 춤을 추고", "참새가 북을 치고", "늦잠 좋구나")
    lines = [{"text": text, "start": 2.0 * k, "end": 2.0 * k + 1.8} for k, text in enumerate(words)]
    cinema.start(cinema.film("f", MAKE, lines=lines, labels=("늦잠, 좋구나!", "참새가 북 치고", "구름도 건들건들", "늦잠 좋구나", "표지")))
    at = {one["file"].replace("\\", "/").rpartition("/")[2]: one["at"] for one in reversed(shots(cinema))}
    assert at == {"1.png": 0.0, "2.png": 4.0, "4.png": 6.0}


def test_pictures_without_numbers_are_spread_evenly(cinema):
    cinema.start(cinema.film("f", MAKE, labels=("", "", "", "", "")))
    assert len({round(one["until"] - one["at"], 2) for one in shots(cinema)}) == 1 and shots(cinema)[-1]["until"] == 20.4


def test_without_words_there_is_no_card_and_no_bar(cinema):
    job = cinema.start(cinema.film("f", {"id": "10_make", "node": "video/make", "params": {"shape": "가로"}}))
    asked = cinema.asked[0][1]
    assert (asked["width"], asked["opening"], asked["bar"], asked["ending"]) == (1920, [], False, []) and cinema.status(job) == "done"


def test_the_same_job_again_moves_differently_but_a_number_keeps_it(cinema):
    for _ in range(2):
        cinema.start(cinema.film("f", MAKE))
        cinema.start(cinema.film("g", MAKE | {"params": MAKE["params"] | {"seed": 7}}))
    seeds = [asked["seed"] for _, asked in cinema.asked]
    assert seeds[0] != seeds[2] and seeds[1] == seeds[3] == 7


@pytest.mark.parametrize("change, what", [
    ({}, None), ({"late": .4}, "0.40초 늦음"), ({"late": None}, "다른 소리"), ({"seconds": 75}, "75초"), ({"width": 720}, "720x1920"), ({"has_sound": False}, "소리가 없음"),
    ({"loud": -30}, "-30.0 LUFS"), ({"black": [[3.0, 4.5]]}, "3.0초부터 1.5초"), ({"bytes": 70_000_000}, "70MB")])
def test_what_the_check_stops(cinema, change, what):
    cinema.found |= change
    flow = cinema.film("f", MAKE, {"id": "15_check", "node": "video/check"})
    assert workflow.look(flow).errors == []
    data = cinema.data_of(cinema.start(flow))
    assert data["video.verdict"] == ("FAIL" if what else "PASS")
    assert what is None or any(what in one["problem"] for one in data["video.items"])


def test_a_long_silence_between_lines_is_told(cinema):
    lines = [{"text": "하나", "start": 1.0, "end": 3.0}, {"text": "둘", "start": 17.0, "end": 20.0}]
    job = cinema.start(cinema.film("f", MAKE, {"id": "15_check", "node": "video/check"}, lines=lines, labels=("1", "2", "표지")))
    assert any("14초" in one["problem"] for one in cinema.data_of(job)["video.items"])


def test_no_pictures_or_lines_say_so(cinema):
    job = cinema.start(cinema.film("f", MAKE, lines=[]))
    assert cinema.status(job) == "failed" and "쓸 줄이 없음" in cinema.log()


def test_words_light_up_when_they_are_sung(cinema, monkeypatch):
    """가사 시각 노드가 낱말마다 잰 때를 그대로 넘김. 없으면 프로그램이 글자 수로 나눔."""
    lines = [{"text": "떡국 한 그릇", "start": 1.0, "end": 3.0, "words": [1.0, 2.2, 2.5]}, {"text": "둘", "start": 4.0, "end": 6.0}]
    cinema.start(cinema.film("f", MAKE, lines=lines, labels=("1", "2", "표지")))
    assert [one["sung"] for one in cinema.asked[0][1]["lines"]] == [[1.0, 2.2, 2.5], None]
