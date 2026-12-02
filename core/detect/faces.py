"""2단계 찾기: OpenCV YuNet 모델로 페이지 이미지 속 얼굴 영역 후보를 찾는다."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from core.models import BBox, Candidate, Kind

MODEL = Path(__file__).resolve().parents[2] / "models" / "face_detection_yunet_2023mar.onnx"
SCORE_THRESHOLD = 0.9  # 모델 기본값. docs/measure.md에서 이 값으로 측정


def detect_faces(image: np.ndarray, page_index: int, dpi: int) -> list[Candidate]:
    """BGR 페이지 이미지에서 얼굴 후보. 상자는 pt(왼쪽 위 원점), score는 YuNet 점수."""
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    h, w = image.shape[:2]
    det = cv2.FaceDetectorYN.create(str(MODEL), "", (w, h), SCORE_THRESHOLD)
    _, found = det.detect(image)
    if found is None:
        return []
    s = 72 / dpi
    out = []
    for f in found:  # [x, y, w, h, 랜드마크 10개, score]
        x0, y0 = max(f[0], 0), max(f[1], 0)
        x1, y1 = min(f[0] + f[2], w), min(f[1] + f[3], h)
        out.append(Candidate(page_index, Kind.FACE, BBox(x0 * s, y0 * s, x1 * s, y1 * s), float(f[14]), "yunet"))
    return out
