"""Docker(slim 이미지) 한글 대체 폰트 점검: 글꼴 미내장 PDF의 한글이 렌더·OCR·가리기 결과에 남아야 한다. tesseract가 없으면 건너뛴다."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from core.masker import mask_pdf
from core.reader import read_pdf, render_page

pytestmark = pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract 없음(Docker에서 실행)")

SAMPLE = Path(__file__).parent.parent / "samples" / "sample_fake.pdf"  # HYSMyeongJo CID, 글꼴 미내장


def _ocr(psm: int) -> str:
    import pytesseract

    return pytesseract.image_to_string(render_page(SAMPLE, 0), lang="kor", config=f"--psm {psm}").replace(" ", "")


def test_render_ocr_reads_korean() -> None:
    """대체 폰트로 한글이 읽을 수 있게 렌더되는지(psm 6: 한 덩어리 문단)."""
    assert "홍길동" in _ocr(6)


@pytest.mark.xfail(strict=True, reason="전처리 없는 tesseract --psm 4는 Noto Light 렌더의 '성명: 홍길동' 줄을 깨뜨림. core/ocr.py는 획 굵히기로 보정(test_ocr 참고)")
def test_render_ocr_reads_korean_psm4() -> None:
    assert "홍길동" in _ocr(4)


def test_masked_pdf_keeps_korean_pixels(tmp_path: Path) -> None:
    pages = read_pdf(SAMPLE)
    word = next(w for w in pages[0].words if w.text.startswith("재학"))
    out = mask_pdf(SAMPLE, pages, [], tmp_path / "out.pdf")
    dpi = 150
    img = render_page(out, 0, dpi)
    s = dpi / 72
    b = word.bbox
    region = img[int(b.y0 * s) : int(b.y1 * s) + 1, int(b.x0 * s) : int(b.x1 * s) + 1]
    assert region.size and region.min() < 128  # 흰색(255)만 있으면 한글이 사라진 것
