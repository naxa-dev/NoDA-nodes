"""그림 노드 둘을 이어서: 그리기 → 검사 → 다시 하기 → 사람 확인."""
import json

import pytest

from common import jobs, packs, settings, workflow

SCENES = "1 | HERO running after a bus, snowy street.\n1 | an empty bus stop at night\n표지 | HERO smiling with a friend, HERO waves"
SAME = {"hero": "", "style": ""}


@pytest.fixture
def flow(studio, s):
    place = packs.files_home() / "picture/face_detection_yunet_2023mar.onnx"
    place.parent.mkdir(parents=True, exist_ok=True)
    place.write_bytes(bytes(232589))

    def make(**more):
        return studio.flow("yt/me/pictures", s("05_plan", "give", params={"data": {"scenes": SCENES, "plan.사람": "a woman of thirty, cream sweater.", "plan.그림체": "watercolour"}}),
                           s("10_draw", "picture/draw", retries=more.pop("retries", 0), params={"style": "{plan.그림체}", "hero": "{plan.사람}", "seed": 7} | more),
                           s("15_check", "picture/check", retries=0, params={"top": 16, "bottom": 39}),
                           s("20_again", "loop", params={"to": "draw", "until": {"picture.verdict": "PASS"}, "say": "picture.items", "max": 2}),
                           s("25_ask", "approve", params={"text": "그림 확인", "send": ["file:picture/sheets"], "redo_to": "draw"}))
    return make


def test_the_hero_stays_the_same(studio, flow):
    assert workflow.look(flow()).errors == []
    job = studio.start(flow())
    assert studio.status(job) == "needs_person", jobs.why_failed(studio.job(job))
    hero, bus, empty, cover = studio.comfy.graphs
    assert "a woman of thirty, cream sweater" in hero["5"]["inputs"]["text"] and "20" not in hero and studio.comfy.uploads == 1
    assert bus["14"]["inputs"]["positive"] == ["23", 0] and bus["5"]["inputs"]["text"].startswith("the same person as in the reference image running after a bus") and "watercolour" in bus["5"]["inputs"]["text"]
    assert "20" not in empty and "reference" not in empty["5"]["inputs"]["text"]  # 사람 없는 장면은 기준 그림 없이: 주인공이 끼어들지 않음
    assert "HERO" not in cover["5"]["inputs"]["text"] and "the same person waves" in cover["5"]["inputs"]["text"]
    assert [(one["no"], one["label"], one["file"], one["seed"]) for one in studio.data_of(job)["pictures.made"]] == [(1, "1", "pictures/01.png", 7), (2, "1", "pictures/02.png", 7), (3, "표지", "pictures/03.png", 7)]


def test_only_the_wrong_ones_again(studio, flow):
    """글자가 읽힌 것, 얼굴이 자막 자리에 있는 것만 다음 번호로. 같은 번호가 또 걸리면 그다음 번호로."""
    studio.seen[:] = [{"2": {"letters": ["BUS12"]}, "3": {"faces": [[0.3, 0.45], [0.55, 0.75]]}}, {"2": {"letters": ["BUS"]}}]
    job = studio.start(flow())
    assert studio.status(job) == "needs_person" and len(studio.comfy.graphs) == 1 + 3 + 2 + 1
    assert [one["seed"] for one in studio.data_of(job)["pictures.made"]] == [7, 9, 8] and studio.comfy.uploads == 2
    before = settings.data_dir() / studio.job(job)["folder"] / "picture/before"
    assert studio.shown == [["0", "1", "2", "3"], ["0", "1", "2", "3"], ["0", "1", "2", "3"]]  # 합격하기 전에는 아무도 안 본 것
    assert sorted(one.name for one in before.iterdir()) == ["02_7.png", "02_8.png", "03_7.png"]


def test_a_person_says_what_to_change(studio, flow, claude):
    claude.say({"answer": SAME | {"scenes": [{"no": 9, "scene": "x"}]}}, {"answer": SAME | {"scenes": [{"no": 2, "scene": "an empty bus stop at night, heavy snow falling."}]}})
    job = studio.start(flow())
    jobs.answer(studio.con, job, "redo", reason="2번은 눈 오게")
    studio.go()
    assert studio.status(job) == "needs_person", jobs.why_failed(studio.job(job))
    assert len(studio.comfy.graphs) == 5 and "heavy snow falling" in studio.comfy.texts()[-1] and "2번은 눈 오게" in json.dumps(claude.calls()[0]["stdin"], ensure_ascii=False)
    assert studio.shown == [["0", "1", "2", "3"], ["0", "2"]]  # 고친 것만 다시 봄
    studio.seen[:] = [{"1": {"letters": ["ABC"]}}]  # 그 뒤 다른 것을 다시 그려도 고친 장면은 그대로
    jobs.answer(studio.con, job, "redo", reason="1번 다시")
    claude.say({"answer": SAME | {"scenes": [{"no": 1, "scene": "HERO running after a bus, snowy street"}]}})
    studio.go()
    made = studio.data_of(job)["pictures.made"]
    assert "heavy snow" in made[1]["scene"] and [one["seed"] for one in made] == [9, 8, 7]


def test_goes_on_where_it_stopped(studio, flow):
    studio.comfy.stop_at = 3
    job = studio.start(flow(retries=1))
    assert studio.status(job) == "needs_person" and len(studio.comfy.graphs) == 5  # 주인공, 1, 2(실패), 2, 3: 그린 것은 다시 그리지 않음


def test_sizes_are_checked(studio, flow):
    assert any("16의 배수" in one for one in workflow.look(flow(width=1080)).errors)


def test_a_person_changes_the_hero_and_the_style(studio, flow, claude):
    """주인공을 바꾸면 기준 그림과 주인공이 나오는 장면만, 그림체를 바꾸면 모두. 뒤에 다른 것을 고쳐도 이어짐."""
    claude.say({"answer": SAME | {"hero": "a woman of thirty with a short bob", "scenes": []}}, {"answer": SAME | {"style": "ink wash", "scenes": []}}, {"answer": SAME | {"scenes": [{"no": 2, "scene": "a dark stop"}]}})
    job = studio.start(flow())
    texts = []
    for reason in ("머리를 단발로", "수묵화로", "2번은 어둡게"):
        before = len(studio.comfy.graphs)
        jobs.answer(studio.con, job, "redo", reason=reason)
        studio.go()
        assert studio.status(job) == "needs_person", jobs.why_failed(studio.job(job))
        texts.append(studio.comfy.texts()[before:])
    assert [len(one) for one in texts] == [3, 4, 1]
    assert "short bob" in texts[0][0] and "watercolour" in texts[0][0] and "short bob" in texts[1][0] and all("ink wash" in one for one in texts[1]) and "ink wash" in texts[2][0] and "a dark stop" in texts[2][0]


def test_only_scenes_are_drawn(studio):
    from common import packs
    packs.mount()
    from noda_packs.picture import tools
    said = "장면 목록입니다:\n\n---\n1. 버스 창에 | HERO on a bus.\n- 손안에서 | a phone\n3 | a street\n표지 | HERO smiling"
    assert [(one["no"], one["label"], one["scene"]) for one in tools.scenes(said)] == [(1, "버스 창에", "HERO on a bus"), (2, "손안에서", "a phone"), (3, "3", "a street"), (4, "표지", "HERO smiling")]
    assert [one["scene"] for one in tools.scenes("1. a cat\n2. a dog")] == ["a cat", "a dog"]


def test_a_scene_that_keeps_failing_is_told_so(studio, flow, claude):
    """두 번 넘게 다시 그린 장면은 더 쉬운 장면으로 새로 쓰게, 몇 번째인지와 보여 줄 줄을 알려 줌."""
    fix = {"answer": SAME | {"scenes": [{"no": 2, "scene": "a quiet bus stop"}]}}
    claude.say(fix, fix, fix)
    job = studio.start(flow())
    for _ in range(3):
        jobs.answer(studio.con, job, "redo", reason="2번이 이상함")
        studio.go()
    asked = [json.dumps(one["stdin"], ensure_ascii=False) for one in claude.calls()]
    assert "벌써" not in asked[0] + asked[1] and "벌써 2번 다시 그렸지만 안 됨. 보여 줄 것: 1]" in asked[2]
