"""그림 검사: 글자가 읽히는 그림과 얼굴이 가려질 그림을 찾고, 번호를 붙인 모음 그림을 남김(모두, 그리고 새로 그린 것만)."""
import shutil
from noda_packs.picture import tools

from common import packs
from common.node import Node, Result


class Check(Node):
    title = "그림 검사"
    about = ("그린 그림에서 글자가 읽히는 것과, 자막이나 화면 장식에 얼굴이 가려질 것을 찾습니다. 걸린 그림이 있으면 불합격으로 남겨 뒤의 '다시 하기'가 그 그림만 다시 그리게 합니다. 번호를 붙인 모음 그림도 만들어 "
             "AI나 사람이 한눈에 보게 합니다. 되돌아와 다시 그린 뒤에는 새로 그린 것만 모은 그림도 따로 남겨, 이미 본 그림을 또 걸지 않게 합니다. 이 PC에서 재며 돈은 들지 않습니다. 손가락이나 내용이 맞는지는 보지 못하니, 뒤에 AI를 두어 보게 하세요.")
    params = {
        "letters": {"type": "int", "title": "몇 글자부터 걸기", "min": 0, "default": 3, "help": "이어진 글자가 이만큼 읽히면 걸림. 0이면 글자는 보지 않음"},
        "top": {"type": "int", "title": "얼굴이 없어야 할 위쪽(%)", "min": 0, "default": 0, "help": "제목이나 재생 막대가 덮는 자리. 0이면 보지 않음"},
        "bottom": {"type": "int", "title": "얼굴이 없어야 할 아래쪽(%)", "min": 0, "default": 0, "help": "자막이 덮는 자리. 0이면 보지 않음"},
    }
    needs = ["file:pictures", "pictures.made"]
    gives = ["picture.verdict", "picture.items", "file:picture/sheets", "file:picture/new", "picture.seen"]

    def run(self, job, ctx, params):
        made = job.data["pictures.made"]
        model = packs.files_home() / tools.own("face_model") if params["top"] or params["bottom"] else None
        if model and not model.is_file():
            return Result("fail", f"얼굴 찾는 파일이 없음: {model} (run.py packs install picture)")
        sheets = job.path("picture/sheets")
        fresh, hero = job.path("picture/new"), job.path("picture/hero.png")
        for old in (sheets, fresh):
            shutil.rmtree(old, ignore_errors=True)
        seen_before, now = job.data.get("picture.seen") or {}, {str(one["no"]): f"{one['seed']} {one['scene']}" for one in made}
        named = [[str(one["no"]), str(job.path(one["file"]))] for one in made]
        new = [one for one in named if seen_before.get(one[0]) != now[one[0]]] or named  # 지난번 합격 뒤에 새로 그린 것
        if hero.is_file():
            new = [["0", str(hero)], *new]
        try:
            found = tools.look(ctx, {"files": dict(named), "letters": params["letters"], "face_model": str(model or ""),
                                     "sheets": {str(sheets): named, str(fresh): new}, "columns": 4, "rows": 2}, job.path("picture"))
        except tools.PictureError as exc:
            return Result("fail", str(exc))
        items = []
        for one in made:
            seen, why = found[str(one["no"])], []
            if seen["letters"]:
                why.append(f"글자가 읽힘({', '.join(seen['letters'][:3])})")
            hidden = lambda top, bottom: max(0, params["top"] / 100 - top) + max(0, bottom - 1 + params["bottom"] / 100 if params["bottom"] else 0) > 0.3 * (bottom - top)
            if any(hidden(*face) for face in seen["faces"]):
                why.append("얼굴이 가려질 자리에 있음")
            if why:
                items.append({"no": one["no"], "what": f"{one['no']}번", "problem": ", ".join(why), "fix": "다른 번호로 다시 그리기"})
        return Result("ok", "합격" if not items else "불합격. " + " / ".join(f"{one['what']}: {one['problem']}" for one in items), data={"picture.verdict": "FAIL" if items else "PASS", "picture.items": items, "picture.seen": seen_before if items else now})
