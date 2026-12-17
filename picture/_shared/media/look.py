"""그림마다 읽힌 글자와 얼굴 자리를 재고, 번호를 붙인 모음 그림을 만듦. 봇송의 lib/letter_check.py와 make_short.py faces_clear에서.

python look.py <물음.json> <답.json>. 물음: {files: {번호: 경로}, letters: 수(0이면 안 봄), face_model: 경로(비면 안 봄), sheets: {폴더: [[이름표, 경로], …]}, columns, rows}
"""
import json
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

WIDE = 390  # 모음 그림에서 한 장의 너비: 넷이면 모델이 줄이지 않고 보는 크기


def main(order, answer):
    asked = json.loads(Path(order).read_text(encoding="utf-8"))
    reader = None
    if asked["letters"]:
        from rapidocr_onnxruntime import RapidOCR
        reader = RapidOCR()
    found = {}
    for number, path in asked["files"].items():
        image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)  # 한글이 든 경로도 읽음
        read, _ = reader(image) if reader else (None, None)
        found[number] = {"letters": [text for _, text, sure in read or [] if sure >= 0.6 and sum(one.isalnum() for one in text) >= asked["letters"]],
                         "faces": faces(image, asked["face_model"]) if asked["face_model"] else []}
        print(f"{number}번: 글자 {len(found[number]['letters'])}, 얼굴 {len(found[number]['faces'])}", flush=True)
    for folder, files in asked["sheets"].items():
        sheets(Path(folder), files, asked["columns"], asked["rows"])
    Path(answer).write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")


def faces(image, model):
    """얼굴마다 [위, 아래]를 그림 높이의 비율로. 크게 나온 얼굴은 줄여서 봐야 찾음(12-17: 46장에서 원래 크기로 놓친 셋을 찾음)."""
    for scale in (1.0, .4):
        small = image if scale == 1 else cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        high, wide = small.shape[:2]
        _, seen = cv2.FaceDetectorYN.create(model, "", (wide, high), 0.7, 0.3, 50).detect(small)
        if seen is not None and len(seen):
            return [[round(float(one[1]) / high, 3), round(float(one[1] + one[3]) / high, 3)] for one in seen]
    return []


def sheets(folder, files, across, rows):
    each = across * rows
    folder.mkdir(parents=True, exist_ok=True)
    font = ImageFont.load_default(size=44)
    for page in range(0, len(files), each):
        part = files[page:page + each]
        with Image.open(part[0][1]) as first:
            tall = round(WIDE * first.height / first.width)
        sheet = Image.new("RGB", (WIDE * min(across, len(part)), tall * -(-len(part) // across)), "white")
        draw = ImageDraw.Draw(sheet)
        for spot, (number, path) in enumerate(part):
            left, top = spot % across * WIDE, spot // across * tall
            with Image.open(path) as one:
                sheet.paste(one.convert("RGB").resize((WIDE, tall)), (left, top))
            draw.rectangle((left, top, left + 30 + 26 * len(number), top + 56), fill="black")
            draw.text((left + 14, top + 2), number, fill="white", font=font)
        sheet.save(folder / f"{page // each + 1}.jpg", quality=88)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main(*sys.argv[1:])
