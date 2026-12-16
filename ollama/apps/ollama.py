"""대시보드에서 Ollama를 보고 켜고 끄기."""
import json
import shutil
from urllib.parse import urlsplit
from urllib.request import urlopen

from common import packs, processes, run_code

TITLE, NAME = "Ollama", "ollama"


def _url():
    return packs.settings_of("ollama")["url"].rstrip("/")


def state():
    try:
        with urlopen(_url() + "/api/ps", timeout=4) as answer:
            models = [one["name"] for one in json.load(answer).get("models") or []]
        return "on", f"올라와 있는 모델: {', '.join(models)}" if models else ""
    except (OSError, ValueError, KeyError):
        pass
    if run_code.launched(NAME):
        return "starting", ""
    return ("off", "") if shutil.which(packs.settings_of("ollama").get(NAME) or NAME) else ("none", "")


def start():
    run_code.launch(NAME, [NAME, "serve"])


def stop():
    if run_code.close(NAME):
        return
    at = urlsplit(_url())
    if at.hostname not in ("127.0.0.1", "localhost") or not processes.end_listener(at.port or 11434, keeper="ollama app.exe"):
        raise ValueError("Ollama를 끄지 못했습니다. 오른쪽 아래 아이콘에서 Quit Ollama를 눌러 주세요.")
