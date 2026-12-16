"""ComfyUI에 작업표(graph)를 맡기고 나온 파일을 받아 옴. 표준 라이브러리만. 남의 작업은 지우지 않음."""
from __future__ import annotations

from datetime import timedelta
import json
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

from common import packs, settings
from common.node import Result

LOOK_S = 2  # 끝났는지 보는 간격


class ComfyError(RuntimeError):
    """맡기지 못했거나 작업이 실패함. 글은 사람에게 그대로 보임."""


def address() -> str:
    return packs.settings_of("comfy")["url"].rstrip("/")


def _ask(path: str, data: bytes | None = None, kind: str = "application/json", wait: float = 60) -> bytes:
    try:
        with urlopen(Request(address() + path, data=data, headers={"Content-Type": kind} if data is not None else {}), timeout=wait) as answer:
            return answer.read()
    except HTTPError as exc:
        raise ComfyError(_refused(exc.read())) from exc
    except (URLError, OSError) as exc:
        raise ComfyError(f"ComfyUI에 연결할 수 없습니다({address()}). 켜져 있는지 봐 주세요: {exc}") from exc


def _refused(body: bytes) -> str:
    """받지 않은 작업표의 이유를 한 줄로. 모델 파일이 없는 것이 가장 흔함."""
    try:
        found = json.loads(body)
    except ValueError:
        return f"ComfyUI가 작업을 받지 않음: {body[:300].decode('utf-8', 'replace')}"
    told = [f"{one.get('message', '')}: {one.get('details', '')}" for node in (found.get("node_errors") or {}).values() for one in node.get("errors", [])]
    if lost := re.findall(r"(\w+_name\d?): '([^']+)' not in", " ".join(told)):
        return "ComfyUI에 모델 파일이 없음: " + ", ".join(dict.fromkeys(name for _, name in lost)) + ". ComfyUI의 models 폴더에 넣은 뒤 다시 해 주세요."
    error = found.get("error")
    return "ComfyUI가 작업을 받지 않음: " + ("; ".join(told[:3]) or (error.get("message") if isinstance(error, dict) else str(error)) or "이유 없음")[:500]


def _post(path: str, data: dict) -> dict:
    body = _ask(path, json.dumps(data).encode())
    return json.loads(body) if body.strip() else {}


def busy() -> int:
    """돌고 있거나 기다리는 작업 수(누가 맡겼든)."""
    found = json.loads(_ask("/queue"))
    return len(found.get("queue_running") or []) + len(found.get("queue_pending") or [])


def remembers() -> bool:
    """계산해 둔 것을 다음 작업까지 남기게 켜졌는지(pack.json의 start_args). 그냥 켜면 빈 메모리가 PC 전체보다 적다는 이유로 늘 버림."""
    try:
        argv = json.loads(_ask("/system_stats"))["system"].get("argv") or []
    except (ComfyError, ValueError, KeyError):
        return False
    return any(one.split("=")[0] in ("--cache-ram", "--cache-lru") for one in argv)


def models() -> set[str]:
    """ComfyUI가 아는 모델 파일 이름 모두(폴더 안의 것은 그 이름만)."""
    return {name.replace("\\", "/").rpartition("/")[2] for folder in json.loads(_ask("/models")) for name in json.loads(_ask(f"/models/{folder}"))}


def rest(ctx, must: bool = True) -> Result | None:
    """ComfyUI가 다른 일을 하고 있으면 기다렸다 다시 오라는 결과, 비었으면 None. 노드는 이것이 오면 그대로 돌려줌.

    GPU는 한 번에 하나: 받아쓰기처럼 ComfyUI 밖의 GPU 일 앞에서도 부름(must=False: ComfyUI가 꺼져 있어도 됨).
    """
    try:
        count = busy()
    except ComfyError:
        if must:
            raise
        return None
    if not count:
        ctx.memory.pop("comfy_since", None)
        return None
    since = ctx.memory.setdefault("comfy_since", settings.stamp())
    most = float(packs.settings_of("comfy")["busy_minutes"])
    if settings.now() - settings.moment(since) > timedelta(minutes=most):
        return Result("fail", f"ComfyUI가 {most:g}분 넘게 다른 일을 하고 있음. 끝난 뒤 이어 해 주세요(남의 작업은 지우지 않습니다)")
    return Result("wait", f"ComfyUI가 다른 일 {count}개를 하는 중", resume_at=settings.now() + timedelta(minutes=1))


def free(keep: bool = False) -> None:
    """모델을 GPU에서 내림: 다른 종류의 모델이 쓸 자리를 비움. 꺼져 있으면 비울 것도 없음. keep이면 계산해 둔 것은 남겨, 조금만 바꿔 또 맡길 때 앞부분을 다시 하지 않음."""
    try:
        _post("/free", {"unload_models": True, "free_memory": not keep})
    except ComfyError:
        pass


def upload(path: Path, name: str) -> None:
    """파일을 ComfyUI의 input에(어떤 종류든). 같은 이름이면 덮음."""
    edge = uuid4().hex
    body = (f'--{edge}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode() + Path(path).read_bytes() + (
        f'\r\n--{edge}\r\nContent-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n--{edge}--\r\n').encode()
    _ask("/upload/image", body, f"multipart/form-data; boundary={edge}", wait=300)


def run(graph: dict, outputs: dict[str, Path], *, timeout_s: float = 3600, say=lambda line: None) -> float:
    """작업표를 돌리고 outputs({노드 번호: 놓을 자리})의 파일을 받음. 걸린 초. 자리가 여럿이면 {번호: [자리, …]}."""
    began = time.monotonic()
    reply = _post("/prompt", {"prompt": graph, "client_id": uuid4().hex})
    ident = reply.get("prompt_id")
    if not ident:
        raise ComfyError(_refused(json.dumps(reply).encode()))
    told = began
    try:
        while True:
            entry = json.loads(_ask(f"/history/{ident}")).get(ident)
            if entry and entry.get("status", {}).get("status_str") == "error":
                raise ComfyError(_failed(entry["status"]))
            if entry and (entry.get("outputs") or entry.get("status", {}).get("completed")):
                break
            spent = time.monotonic() - began
            if spent > timeout_s:
                raise ComfyError(f"ComfyUI가 {timeout_s / 60:.0f}분 안에 끝내지 않음")
            if time.monotonic() - told > 60:
                told = time.monotonic()
                say(f"{spent / 60:.0f}분째")
            time.sleep(LOOK_S)
    except BaseException:
        _drop(ident)
        raise
    for number, places in outputs.items():
        made = [one for kind in entry["outputs"].get(number, {}).values() if isinstance(kind, list) for one in kind if isinstance(one, dict) and "filename" in one]
        places = places if isinstance(places, list) else [places]
        if len(made) < len(places):
            raise ComfyError(f"ComfyUI가 파일을 남기지 않음(노드 {number})")
        for one, place in zip(made, places):
            place.parent.mkdir(parents=True, exist_ok=True)
            fresh = place.with_name(place.name + ".part")  # 받다가 끊긴 파일을 다 된 것으로 보지 않게
            fresh.write_bytes(_ask("/view?" + urlencode({key: one.get(key, "") for key in ("filename", "subfolder", "type")}), wait=300))
            fresh.replace(place)
    return time.monotonic() - began


def _failed(status: dict) -> str:
    for kind, detail in status.get("messages") or []:
        if kind == "execution_error":
            text = str(detail.get("exception_message", "")).strip()
            if "out of memory" in text.lower() or "allocat" in text.lower():
                return "GPU 메모리가 모자람. GPU를 쓰는 다른 프로그램을 끄고 다시 해 주세요."
            return f"ComfyUI 작업 실패({detail.get('node_type', '')}): {text[:400]}"
    return "ComfyUI 작업 실패"


def _drop(ident: str) -> None:
    """내가 맡긴 것만 거둠: 기다리면 빼고, 돌고 있으면 멈춤."""
    try:
        running = [one[1] for one in json.loads(_ask("/queue", wait=10)).get("queue_running") or []]
        _post("/interrupt", {"prompt_id": ident}) if ident in running else _post("/queue", {"delete": [ident]})
    except (ComfyError, ValueError, IndexError):
        pass
