"""core.detect.faces: 빈 페이지는 후보 없음, samples/private/faces/ 이미지가 있으면 얼굴 탐지."""

from pathlib import Path

import cv2
import numpy as np
import pytest

from core.detect.faces import detect_faces
from core.models import Kind

FACES = sorted((Path(__file__).resolve().parent.parent / "samples" / "private" / "faces").glob("*.*"))


def test_blank_page_has_no_faces() -> None:
    assert detect_faces(np.full((3508, 2480, 3), 255, np.uint8), 0, 300) == []


@pytest.mark.skipif(not FACES, reason="samples/private/faces/ 얼굴 이미지 없음")
@pytest.mark.parametrize("path", FACES, ids=lambda p: p.name)
def test_face_found_in_page(path: Path) -> None:
    face = cv2.imread(str(path))
    page = np.full((3508, 2480, 3), 255, np.uint8)
    h, w = face.shape[:2]
    page[300:300 + h, 1700:1700 + w] = face  # A4 300dpi 페이지 오른쪽 위 증명사진 자리
    found = detect_faces(page, 2, 300)
    assert found
    c = found[0]
    assert c.kind == Kind.FACE and c.source == "yunet" and c.page == 2 and 0 < c.score <= 1
    s = 72 / 300  # 상자는 붙인 사진 영역 안(pt)
    assert 1700 * s <= c.bbox.x0 < c.bbox.x1 <= (1700 + w) * s
    assert 300 * s <= c.bbox.y0 < c.bbox.y1 <= (300 + h) * s
