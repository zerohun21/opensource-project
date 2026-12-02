"""1단계 읽기(스캔본): OpenCV로 이진화·기울기 보정한 뒤 Tesseract로 단어와 상자를 읽어 Page(source="ocr")로 만든다.

기본값 근거는 docs/measure.md (300dpi, Otsu + minAreaRect 기울기 보정, --psm 4).
"""

from __future__ import annotations

import cv2
import numpy as np
import pytesseract

from core.models import BBox, Page, Word

LANG = "kor+eng"
CONFIG = "--psm 4"
MIN_SKEW = 0.5  # 도. 이보다 작은 추정값은 잡음 — 돌리면 보간 흐림만 생긴다  # 기본 psm 3은 여백 많은 문서에서 구획을 잘못 잡는다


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


def ocr_page(image: np.ndarray, index: int, width_pt: float, height_pt: float, dpi: int) -> Page:
    """BGR 페이지 이미지를 OCR해 Page로. 좌표는 원본 이미지 기준 pt(왼쪽 위 원점)."""
    binary = binarize(image)
    angle = skew_angle(binary)
    if abs(angle) < MIN_SKEW:
        angle = 0.0
    m = rotation_matrix(binary.shape, -angle)
    fixed = cv2.warpAffine(binary, m, binary.shape[1::-1], flags=cv2.INTER_LINEAR, borderValue=255)
    m_inv = cv2.invertAffineTransform(m)
    scale = 72 / dpi

    d = pytesseract.image_to_data(fixed, lang=LANG, config=CONFIG, output_type=pytesseract.Output.DICT)
    words: list[Word] = []
    for text, x, y, w, h in zip(d["text"], d["left"], d["top"], d["width"], d["height"]):
        text = text.strip()
        if not text:
            continue
        step = w / len(text)  # 글자 상자는 단어 폭 균등 분할
        chars = tuple(_to_pt(m_inv, x + i * step, y, x + (i + 1) * step, y + h, scale) for i in range(len(text)))
        words.append(Word(text, _to_pt(m_inv, x, y, x + w, y + h, scale), chars))
    return Page(index=index, width=width_pt, height=height_pt, words=words, source="ocr")
