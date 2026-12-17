"""영상 검사: 길이·크기·소리 크기·소리가 어긋나지 않았는지·검은 화면을 재고, 초를 적은 모음 그림을 남김."""
import shutil

from noda_packs.video import tools

from common.node import Node, Result

QUIET, LOUD, LATE_S = -19, -11, .12


class Check(Node):
    title = "영상 검사"
    about = ("다 만든 영상을 재서 길이, 화면 크기, 소리 크기, 소리와 그림이 어긋나지 않았는지, 검은 화면, 노래가 오래 비는 곳을 봅니다. 초를 적은 모음 그림도 만들어 사람이나 AI가 한눈에 보게 합니다. "
             "그림의 내용이나 자막이 예쁜지는 보지 못합니다. 이 PC에서 재며 돈은 들지 않습니다.")
    params = {
        "shortest": {"type": "float", "title": "가장 짧게(초)", "min": 0, "default": 10},
        "most": {"type": "float", "title": "가장 길게(초)", "min": 1, "default": 60, "help": "쇼츠와 릴스는 180초까지 올라가지만 60초 안이 좋음"},
        "gap": {"type": "float", "title": "노래가 비어도 되는 시간(초)", "min": 0, "default": 6, "help": "줄과 줄 사이가 이보다 길면 걸림. 0이면 보지 않음"},
        "biggest": {"type": "int", "title": "파일을 가장 크게(MB)", "min": 0, "default": 50, "help": "텔레그램으로 보낼 수 있는 크기가 50MB. 0이면 보지 않음"},
    }
    needs = ["file:video/final.mp4", "video.made", "file:song/final.wav", "lines"]
    gives = ["video.verdict", "video.items", "file:video/sheets"]

    def run(self, job, ctx, params):
        made, sheets = job.data["video.made"], job.path("video/sheets")
        shutil.rmtree(sheets, ignore_errors=True)
        try:
            found = tools.run(ctx, "check", {"video": str(job.path("video/final.mp4")), "sound": str(job.path("song/final.wav")), "start": made["start"], "ffmpeg": tools.program("ffmpeg"), "ffprobe": tools.program("ffprobe"),
                                             "sheets": str(sheets), "most": 48, "columns": 6 if made["shape"] != "가로" else 3, "rows": 2 if made["shape"] != "가로" else 4}, job.path("video/look"), job.path("video/look/check.json"))
        except tools.VideoError as exc:
            return Result("fail", str(exc))
        items, want = [], tools.SIZES[made["shape"]]

        def wrong(what, problem, fix):
            items.append({"what": what, "problem": problem, "fix": fix})
        if (found["width"], found["height"]) != want:
            wrong("화면 크기", f"{found['width']}x{found['height']}", f"{want[0]}x{want[1]}이어야 함")
        if not params["shortest"] <= found["seconds"] <= params["most"]:
            wrong("길이", f"{found['seconds']:.0f}초", f"{params['shortest']:g}초에서 {params['most']:g}초 사이. 가사에서 쓸 부분을 줄이거나 늘리기")
        if abs(found["seconds"] - (made["end"] - made["start"])) > .5:
            wrong("길이", f"{found['seconds']:.1f}초로 끊김", f"{made['end'] - made['start']:.1f}초여야 함. 다시 만들기")
        if not found["has_sound"]:
            wrong("소리", "소리가 없음", "다시 만들기")
        else:
            if found["loud"] is None or not QUIET <= found["loud"] <= LOUD:
                wrong("소리 크기", "재지 못함" if found["loud"] is None else f"{found['loud']:.1f} LUFS", "-14쯤이어야 함")
            if found["late"] is None:
                wrong("소리", "노래의 그 자리와 다른 소리로 들림", "다시 만들기")
            elif abs(found["late"]) > LATE_S:
                wrong("소리", f"{abs(found['late']):.2f}초 {'늦음' if found['late'] > 0 else '빠름'}", "자막과 맞지 않음. 다시 만들기")
        for a, b in found["black"]:
            wrong("검은 화면", f"{a:.1f}초부터 {b - a:.1f}초 동안", "그 자리의 그림을 다시 그리기")
        if params["gap"]:
            for one, other in zip(job.data["lines"], job.data["lines"][1:]):
                if other["start"] - one["end"] > params["gap"]:
                    wrong("노래가 빔", f"'{one['text']}' 뒤로 {other['start'] - one['end']:.0f}초", "노래를 다시 고르거나 쓸 부분을 바꾸기")
        if params["biggest"] and found["bytes"] > params["biggest"] * 1_000_000:
            wrong("파일 크기", f"{found['bytes'] / 1e6:.0f}MB", f"{params['biggest']}MB 아래")
        told = f"{found['seconds']:.0f}초, {found['bytes'] / 1e6:.0f}MB"
        return Result("ok", f"합격. {told}" if not items else "불합격. " + " / ".join(f"{one['what']}: {one['problem']}" for one in items), data={"video.verdict": "FAIL" if items else "PASS", "video.items": items})
