"""1단계 읽기(스캔본): OpenCV로 이진화·기울기 보정한 뒤 Tesseract로 단어와 상자를 읽어 Page(source="ocr")로 만든다.

기본값 근거는 docs/measure.md (300dpi, Otsu + minAreaRect 기울기 보정, --psm 4).
"""

from __future__ import annotations

import cv2
import numpy as np
import pytesseract

from core.models import BBox, Page, Word

LANG = "kor+eng"  # kor 단독보다 정확(docs/evaluation.md "OCR 설정 측정")
CONFIG = "--psm 4"  # 기본 psm 3은 여백 많은 문서에서 구획을 잘못 잡는다. 획 굵히기와 함께면 psm 6과 같거나 낫다
MIN_SKEW = 0.5  # 도. 이보다 작은 추정값은 잡음 — 돌리면 보간 흐림만 생긴다
# 같은 줄 앞 조각과의 가로 간격 < 줄 높이 × 이 값이면 한 단어로 붙인다. 조각 간격 중앙 0.32, 진짜 띄어쓰기 중앙 0.57로
# 분포가 겹쳐 간격만으로는 못 가른다 → 탐지 결과(재현율·정확 일치·정밀도)로 골랐다. 0.6부터 평탄, 정밀도 하락 없음.
# 근거: docs/evaluation.md "OCR 설정 측정"(개발 세트로 측정, 보류 세트는 보지 않음)
JOIN_GAP = 0.6
THICKEN = 1  # 획 굵히기(px, 0=안 함). 가는 글꼴(Noto Light 대체 렌더)에서 한글이 깨지는 것을 막는다. 근거는 위와 같음


def binarize(bgr: np.ndarray) -> np.ndarray:
    """그레이스케일 + Otsu 이진화. 글자 0, 배경 255."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    return cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[1]


def rotation_matrix(shape: tuple[int, ...], deg: float) -> np.ndarray:
    """중심 기준 반시계 deg도 회전 행렬(2×3)."""
    h, w = shape[:2]
    return cv2.getRotationMatrix2D((w / 2, h / 2), deg, 1.0)


def rotate(img: np.ndarray, deg: float) -> np.ndarray:
    """중심 기준 반시계 deg도 회전, 빈 곳은 흰색."""
    h, w = img.shape[:2]
    return cv2.warpAffine(img, rotation_matrix(img.shape, deg), (w, h), flags=cv2.INTER_LINEAR,
                          borderValue=(255, 255, 255))


def skew_angle(binary: np.ndarray) -> float:
    """잉크 픽셀을 감싸는 최소 회전 사각형으로 기울기(도) 추정. rotate(img, -angle)로 세운다.

    ponytail: 글자 덩어리 전체의 외곽만 봐서 사진·도장이 섞인 페이지는 틀릴 수 있다. 그때는 줄 단위 Hough로 바꾼다.
    """
    ys, xs = np.where(binary < 128)
    if len(xs) == 0:
        return 0.0
    a = cv2.minAreaRect(np.column_stack([xs, ys]).astype(np.float32))[2]
    return -((a + 45) % 90 - 45)  # 사각형 변 각도를 ±45°로 접고, 이미지 y가 아래로 커서 부호 반전


def _to_pt(m_inv: np.ndarray, x0: float, y0: float, x1: float, y1: float, scale: float) -> BBox:
    """보정 이미지의 px 상자 → 원본 이미지 좌표로 역변환(네 꼭짓점 외접) → pt."""
    pts = np.array([[x0, y0, 1], [x1, y0, 1], [x0, y1, 1], [x1, y1, 1]], dtype=np.float64) @ m_inv.T
    (ax, ay), (bx, by) = pts.min(axis=0), pts.max(axis=0)
    return BBox(ax * scale, ay * scale, bx * scale, by * scale)


def _prepare(binary: np.ndarray) -> np.ndarray:
    """OCR 입력. THICKEN px만큼 검은 획을 굵힌다(흰 배경 침식)."""
    if not THICKEN:
        return binary
    return cv2.erode(binary, np.ones((THICKEN + 1, THICKEN + 1), np.uint8))


def ocr_page(image: np.ndarray, index: int, width_pt: float, height_pt: float, dpi: int) -> Page:
    """BGR 페이지 이미지를 OCR해 Page로. 좌표는 원본 이미지 기준 pt(왼쪽 위 원점).

    Tesseract가 한 단어를 조각(음절·`900101 - 1234567`)으로 띄어 읽는 일이 잦아서,
    같은 줄에서 간격이 좁은 조각은 한 Word로 붙인다. 탐지기는 붙은 결과만 본다.
    """
    binary = _prepare(binarize(image))
    angle = skew_angle(binary)
    if abs(angle) < MIN_SKEW:
        angle = 0.0
    m = rotation_matrix(binary.shape, -angle)
    fixed = cv2.warpAffine(binary, m, binary.shape[1::-1], flags=cv2.INTER_LINEAR, borderValue=255)
    m_inv = cv2.invertAffineTransform(m)
    scale = 72 / dpi

    d = pytesseract.image_to_data(fixed, lang=LANG, config=CONFIG, output_type=pytesseract.Output.DICT)
    rows = list(zip(d["level"], d["block_num"], d["par_num"], d["line_num"], d["text"],
                    d["left"], d["top"], d["width"], d["height"]))
    line_h = {(b, p, ln): h for lv, b, p, ln, _, _, _, _, h in rows if lv == 4}  # 줄 상자 높이(px)
    words: list[Word] = []
    prev: tuple[tuple[int, int, int], int] | None = None  # (줄 번호, 앞 조각 오른쪽 끝 px)
    for lv, b, p, ln, text, x, y, w, h in rows:
        text = text.strip()
        if lv != 5 or not text:
            continue
        step = w / len(text)  # 글자 상자는 단어 폭 균등 분할
        chars = tuple(_to_pt(m_inv, x + i * step, y, x + (i + 1) * step, y + h, scale) for i in range(len(text)))
        box = _to_pt(m_inv, x, y, x + w, y + h, scale)
        key = (b, p, ln)
        if prev and prev[0] == key and x - prev[1] < JOIN_GAP * line_h.get(key, h):
            last = words.pop()
            words.append(Word(last.text + text, last.bbox.union(box), last.chars + chars))
        else:
            words.append(Word(text, box, chars))
        prev = (key, x + w)
    return Page(index=index, width=width_pt, height=height_pt, words=words, source="ocr")
