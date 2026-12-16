"""이 PC의 ComfyUI 프로그램을 찾고, 켜고, 끔. 사람이 켠 것은 끄지 않음."""
from __future__ import annotations

from pathlib import Path
import time
from urllib.parse import urlsplit

from common import packs, run_code
from noda_packs.comfy import api

NAME, PYTHON = "comfyui", "comfy_python"


def ready() -> bool:
    try:
        api.busy()
    except (api.ComfyError, ValueError):
        return False
    return True


def find() -> tuple[Path | None, str | None]:
    """(main.py, 안 되는 까닭)."""
    written = packs.settings_of("comfy").get(PYTHON)
    if not written:
        return None, "ComfyUI가 어디에 설치되어 있는지 모름. data/config_override.json에 packs.comfy.comfy_python으로 ComfyUI의 python.exe 경로를 적어 주세요(예: …/python_embeded/python.exe)"
    if not Path(written).is_file():
        return None, f"ComfyUI가 그 자리에 없음(설치되지 않았거나 옮겨짐): {written}"
    for folder in list(Path(written).parents)[:4]:
        for main in (folder / "ComfyUI" / "main.py", folder / "main.py"):
            if main.is_file():
                return main, None
    return None, f"{written} 가까이에 ComfyUI의 main.py가 없음"


def launch() -> None:
    """켜기만 하고 바로 돌아옴. 이미 켜는 중이면 그대로 둠."""
    main, wrong = find()
    if wrong:
        raise api.ComfyError(wrong)
    at = urlsplit(api.address())
    if at.hostname not in ("127.0.0.1", "localhost"):
        raise api.ComfyError(f"다른 PC의 ComfyUI는 켤 수 없음: {api.address()}")
    if not run_code.launched(NAME):
        run_code.launch(NAME, [PYTHON, "-s", str(main), "--listen", "127.0.0.1", "--port", str(at.port or 8188), "--disable-auto-launch", *packs.settings_of("comfy")["start_args"]])


def start(wait_s: float, say=lambda line: None) -> None:
    """켜고 일을 받을 때까지 기다림."""
    launch()
    began = told = time.monotonic()
    while not ready():
        if not run_code.launched(NAME):
            raise api.ComfyError(f"ComfyUI가 켜지다 꺼짐. 마지막 출력: {run_code.last_words(NAME)}")
        if time.monotonic() - began > wait_s:
            run_code.close(NAME)
            raise api.ComfyError(f"ComfyUI가 {wait_s:g}초 안에 켜지지 않음. 마지막 출력: {run_code.last_words(NAME)}")
        if time.monotonic() - told > 30:
            told = time.monotonic()
            say(f"켜지기를 기다리는 중({told - began:.0f}초)")
        time.sleep(api.LOOK_S)
