"""core.ocr: 샘플을 렌더링해 OCR한 결과의 글자·상자를 pypdfium2 글자 레이어와 비교한다."""

import re
import shutil
from pathlib import Path

import cv2
import numpy as np
import pypdfium2 as pdfium
import pytest

from core.models import BBox
from core.ocr import ocr_page, rotate

# ponytail: 파일 이름으로 한글 폰트 유무 추정. Dockerfile에 한글 폰트가 들어가면 이 조건은 지운다.
HAS_KR_FONT = any(re.search(r"cjk|kr|korean|nanum|gothic|myeongjo", f.name, re.I)
                  for f in Path("/usr/share/fonts").rglob("*.*"))
pytestmark = [
    pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract 없음"),
    # 샘플 PDF는 한글 폰트 미내장 → 폰트 없으면 렌더 자체가 깨진다(docs/measure.md)
    pytest.mark.skipif(not HAS_KR_FONT, reason="한글 폰트 없음: 샘플 렌더 불가"),
]

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "sample_fake.pdf"
DPI = 300
PHONE = "010-1234-5678"


def _render() -> tuple[np.ndarray, pdfium.PdfPage]:
    page = pdfium.PdfDocument(str(SAMPLE))[0]
    pil = page.render(scale=DPI / 72).to_pil().convert("RGB")
    return cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR), page


def _pdfium_box(page: pdfium.PdfPage, needle: str) -> BBox:
    """글자 레이어에서 needle의 상자(pt, 왼쪽 위 원점)."""
    tp = page.get_textpage()
    start = tp.get_text_range().index(needle)
    boxes = [tp.get_charbox(i) for i in range(start, start + len(needle))]
    h = page.get_height()
    return BBox(min(b[0] for b in boxes), h - max(b[3] for b in boxes),
                max(b[2] for b in boxes), h - min(b[1] for b in boxes))


def _assert_close(a: BBox, b: BBox, tol: float = 3.0) -> None:
    for u, v in zip((a.x0, a.y0, a.x1, a.y1), (b.x0, b.y0, b.x1, b.y1)):
        assert abs(u - v) <= tol, (a, b)


@pytest.mark.parametrize("tilt", [0, 3])  # 3도 기울인 스캔도 원본 좌표로 돌아와야 한다
def test_phone_text_and_box(tilt: float) -> None:
    img, pdf_page = _render()
    expected = _pdfium_box(pdf_page, PHONE)
    if tilt:
        img = rotate(img, tilt)
        # 기울인 이미지 속 실제 위치 = 원본 상자를 같이 회전시킨 것. 중심 근처라 3pt 안에 들도록 비교 대상은 외접 상자.
        h, w = img.shape[:2]
        m = cv2.getRotationMatrix2D((w / 2, h / 2), tilt, 1.0)
        s = DPI / 72
        pts = np.array([[x * s, y * s, 1] for x in (expected.x0, expected.x1) for y in (expected.y0, expected.y1)]) @ m.T
        expected = BBox(*(pts.min(axis=0) / s), *(pts.max(axis=0) / s))
    page = ocr_page(img, 0, pdf_page.get_width(), pdf_page.get_height(), DPI)
    assert page.source == "ocr"
    start = page.text.index(PHONE)
    _assert_close(page.bbox_of(start, start + len(PHONE)), expected)


def test_chars_match_text_length() -> None:
    img, pdf_page = _render()
    page = ocr_page(img, 0, pdf_page.get_width(), pdf_page.get_height(), DPI)
    assert page.words and all(len(w.chars) == len(w.text) for w in page.words)


def test_split_pieces_are_joined() -> None:
    """Tesseract가 띄어 읽는 조각(`900101 - 1234567`, 음절)을 한 단어로 붙이고, 가는 글꼴의 한글 이름도 읽는다."""
    img, pdf_page = _render()
    words = [w.text for w in ocr_page(img, 0, pdf_page.get_width(), pdf_page.get_height(), DPI).words]
    assert any("900101-1234567" in w for w in words)
    assert any("홍길동" in w for w in words)
    assert all(len(w.chars) == len(w.text) for w in ocr_page(img, 0, 1, 1, DPI).words)
