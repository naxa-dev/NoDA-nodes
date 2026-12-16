"""대시보드에서 ComfyUI를 보고 켜고 끄기."""
from urllib.parse import urlsplit

from common import processes, run_code
from noda_packs.comfy import api, app

TITLE = "ComfyUI"


def state():
    try:
        count = api.busy()
        return ("busy", f"하는 일 {count}개") if count else ("on", "")
    except (api.ComfyError, ValueError):
        pass
    if run_code.launched(app.NAME):
        return "starting", ""
    main, wrong = app.find()
    return ("off", "") if main else ("none", wrong)


def start():
    app.launch()


def stop():
    if run_code.close(app.NAME):
        return
    at = urlsplit(api.address())  # 사람이 켠 것: 이 주소에서 듣고 있는 프로그램
    if at.hostname not in ("127.0.0.1", "localhost") or not processes.end_listener(at.port or 8188):
        raise ValueError("ComfyUI를 끄지 못했습니다. ComfyUI의 검은 창을 닫아 주세요.")
