# NoDA-nodes

[NoDA](https://github.com/naxa-dev/NoDA)의 노드 묶음을 모아 두는 곳. 묶음 하나가 폴더 하나이고, NoDA에서 필요한 것만 받습니다.

```
run.py packs install <묶음>     받기 (필요한 다른 묶음과 준비물까지)
run.py packs update <묶음>      최신으로
run.py packs list               받은 것
```

## 묶음의 모양

```
<묶음>/
  pack.json
  nodes/<노드>/      node.py  test_node.py  (prompt.md  schema.json)
  _shared/           이 묶음의 노드들이 같이 쓰는 코드와 자료
  checks/<자원>.py   이 묶음이 쓰는 것이 준비됐는지 보는 점검
  apps/<이름>.py     대시보드에서 보고 켜고 끌 프로그램: TITLE, state(), start(), stop()
```

```json
{
  "name": "video",
  "version": "0.1.0",
  "base": ">=1,<2",
  "description": "영상 자르고 붙이기",
  "requires": ["chrome"],
  "python": ["numpy==2.3.5"],
  "files": [{"url": "https://…/model.bin", "path": "video/model.bin", "size": 123456789, "sha256": "…"}],
  "programs": ["ffmpeg"],
  "resources": ["gpu"],
  "settings": {"url": "http://127.0.0.1:8188"}
}
```

`name`·`version`·`base`만 꼭 있어야 합니다.

## 규칙

- 폴더 이름과 `name`은 같고, 영어 소문자·숫자·`_`.
- `version`은 `1.2.3` 꼴. 고치면 올립니다. `base`는 맞는 NoDA 노드 규약의 범위.
- `python`은 `이름==버전`으로 고정합니다. 설치 스크립트는 두지 않고, 받을 때 묶음의 코드는 돌지 않습니다. torch처럼 무거운 것은 여기 넣지 않고
  별도 파이썬을 `programs`에 적어 명령으로 부릅니다.
- `files`는 https 주소만. NoDA의 `data/files/<path>`에 받아 크기와 sha256을 확인합니다. 같은 경로를 다른 묶음과 다른 내용으로 쓸 수 없습니다.
- `programs`는 따로 깔아야 하는 프로그램. 일부 노드만 쓰는 것은 `"이름?"`로 적고 그 노드의 점검이 봅니다. PATH에 없으면 NoDA의 `packs.<묶음>.<프로그램>` 설정에 경로를 적습니다.
- 공용 코드는 `from noda_packs.<묶음> import …`로 부릅니다. 자기 묶음과 `requires`에 적은 묶음만.
- 노드는 어느 flow에 끼워도 돌아야 합니다. 계정·채널·문구처럼 flow마다 다른 것은 params로.
- 토큰·쿠키·비밀번호는 넣지 않습니다.

노드를 쓰는 법은 NoDA의 `docs/NODES.md`.

## 만들고 고치기

```
git clone https://github.com/naxa-dev/NoDA-nodes
run.py packs link <묶음> <받은 폴더>     NoDA가 이 폴더의 묶음을 바로 씀: 고치면 다음 편부터 반영
```

노드의 시험은 NoDA 폴더에서:

```
.venv\Scripts\python.exe -m pytest -c pytest.ini -p common.fakes.fixtures <받은 폴더>/<묶음>
```

다 되면 `version`을 올려 여기에 올리고, NoDA에서 `run.py packs unlink <묶음>` 뒤 `run.py packs update <묶음>`.

묶음의 시험은 NoDA의 `noda`·`s` 도우미를 씁니다.

```python
from pathlib import Path

def test_it(noda, s):
    noda.use_pack(Path(__file__).parents[2])
    job = noda.start(noda.flow("f", s("05_x", "video/cut")))
    assert noda.status(job) == "done"
```
