"""1단계 읽기: pypdfium2로 글자·좌표와 페이지 이미지를 얻고, 스캔본은 OpenCV 전처리 후 Tesseract OCR로 읽는다."""

from __future__ import annotations

import logging
from functools import cache
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from core.models import BBox, Page, Word

log = logging.getLogger(__name__)
OCR_DPI = 300


@cache
def ocr_available() -> bool:
    """pytesseract와 tesseract(한국어 데이터 포함)가 있는지. 맥 개발 환경에는 없을 수 있다."""
    try:
        import pytesseract

        return "kor" in pytesseract.get_languages(config="")
    except Exception:
        return False


def ocr_image_page(image: np.ndarray, index: int, width: float, height: float, dpi: int = OCR_DPI) -> Page | None:
    """페이지 이미지를 OCR한 Page. OCR을 쓸 수 없으면 None(경고만 남긴다 — 원문은 남기지 않는다)."""
    if not ocr_available():
        log.warning("tesseract(kor) 없음 — %d쪽 OCR 건너뜀", index + 1)
        return None
    from core.ocr import ocr_page

    return ocr_page(image, index, width, height, dpi)


def _page_words(page: pdfium.PdfPage, height: float) -> list[Word]:
    """글자 상자를 공백·줄바꿈 기준으로 Word로 묶는다. y는 왼쪽 위 원점으로 뒤집는다."""
    tp = page.get_textpage()
    words: list[Word] = []
    text: list[str] = []
    boxes: list[BBox] = []

    def flush() -> None:
        if text:
            bbox = boxes[0]
            for b in boxes[1:]:
                bbox = bbox.union(b)
            words.append(Word("".join(text), bbox, tuple(boxes)))
            text.clear()
            boxes.clear()

    try:
        for i in range(tp.count_chars()):
            ch = chr(pdfium_c.FPDFText_GetUnicode(tp, i))
            if not ch.strip() or ch == "\x00":
                flush()
                continue
            left, bottom, right, top = tp.get_charbox(i)
            text.append(ch)
            boxes.append(BBox(left, height - top, right, height - bottom))
        flush()
    finally:
        tp.close()
    return words


def read_pdf(path: Path) -> list[Page]:
    """PDF 각 쪽의 단어·좌표를 읽는다. 글자 레이어가 없는 쪽은 source="ocr"로 두고 OCR로 words를 채운다(OCR 불가면 빈 채로)."""
    doc = pdfium.PdfDocument(str(path))
    try:
        pages: list[Page] = []
        for index in range(len(doc)):
            page = doc[index]
            width, height = page.get_size()
            words = _page_words(page, height)
            page.close()
            source = "text" if words else "ocr"
            if not words:  # 글자 레이어 없음 = 스캔본. ponytail: 섞인 쪽(글자 조금 + 큰 이미지)은 아직 OCR 안 함
                ocr = ocr_image_page(render_page(path, index, OCR_DPI), index, width, height)
                words = ocr.words if ocr else []
            pages.append(Page(index, width, height, words, source))
        return pages
    finally:
        doc.close()


def render_page(path: Path, index: int, dpi: int = 300) -> np.ndarray:
    """index 쪽을 OpenCV용 BGR 3채널 uint8 배열로 렌더링한다."""
    doc = pdfium.PdfDocument(str(path))
    try:
        page = doc[index]
        width, height = page.get_size()
        bitmap = page.render(scale=dpi / 72, rev_byteorder=False)  # 기본 BGR(x)
        # pdfium은 크기를 올림하므로 반올림 크기로 잘라 좌표 규칙(x * dpi / 72)과 맞춘다(최대 1px).
        h, w = round(height * dpi / 72), round(width * dpi / 72)
        arr = np.ascontiguousarray(bitmap.to_numpy()[:h, :w, :3])
        bitmap.close()
        page.close()
        return arr
    finally:
        doc.close()
