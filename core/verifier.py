"""5단계 재검증: 결과 PDF를 다시 읽어 남은 개인정보·메타데이터·주석·첨부가 없는지 검사한다."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path

import cv2
import numpy as np
from pypdf import PdfReader

from core.detect import detect_text
from core.models import BBox, Candidate, Page, Word
from core.reader import OCR_DPI, ocr_image_page, read_pdf, render_page

META_KEYS = ("/Author", "/Title", "/Subject", "/Keywords", "/Creator", "/Producer")
DARK = 64  # 이보다 어두운 픽셀을 칠한 것으로 본다(0~255)
COVERED = 0.98  # target 상자 안 어두운 픽셀 비율이 이 이상이면 가려진 것


@dataclass
class VerifyResult:
    """재검증 결과. 원문 글자는 담지 않는다 — 종류·쪽·키 이름만."""

    targets: list[Candidate]
    leaked_in_target: list[Candidate] = field(default_factory=list)  # 가린 상자 안에 글자가 남은 대상
    residual: list[Candidate] = field(default_factory=list)  # 다시 탐지된 후보
    declined: list[Candidate] = field(default_factory=list)  # 사용자가 검토 화면에서 끈 후보
    declined_residual: list[Candidate] = field(default_factory=list)  # 다시 탐지됐지만 사용자가 끈 자리(판정 제외)
    metadata: list[str] = field(default_factory=list)  # 값이 남은 메타데이터 키(XMP는 "/Metadata")
    annot_pages: list[int] = field(default_factory=list)  # /Annots가 남은 쪽(0부터)
    embedded_files: bool = False
    unchecked_pages: list[int] = field(default_factory=list)  # 대상 바깥 OCR 검사를 못 한 쪽(tesseract 없음). 픽셀 검사는 했다

    @property
    def ok(self) -> bool:
        return not (self.leaked_in_target or self.residual or self.metadata or self.annot_pages or self.embedded_files)

    @property
    def status(self) -> str:
        """"fail" | "partial"(문제는 없지만 OCR 재검증을 못 한 쪽이 있음) | "pass"."""
        if not self.ok:
            return "fail"
        return "partial" if self.unchecked_pages else "pass"


def _same(a: Candidate, b: Candidate) -> bool:
    return a.page == b.page and a.kind == b.kind and a.bbox.intersects(b.bbox)


def _center_in(box: BBox, target: BBox) -> bool:
    cx, cy = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
    return target.x0 <= cx <= target.x1 and target.y0 <= cy <= target.y1


def _covered(image: np.ndarray, box: BBox, dpi: int) -> bool:
    """렌더 이미지에서 box(pt) 안쪽 픽셀이 거의 다 어두운지. 경계 픽셀은 안쪽으로 반올림해 뺀다."""
    s = dpi / 72
    h, w = image.shape[:2]
    x0, y0 = max(math.ceil(box.x0 * s), 0), max(math.ceil(box.y0 * s), 0)
    x1, y1 = min(math.floor(box.x1 * s), w), min(math.floor(box.y1 * s), h)
    if x1 <= x0 or y1 <= y0:
        return True  # 1px도 안 되는 상자는 판정할 픽셀이 없다
    gray = cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    return float((gray < DARK).mean()) >= COVERED


def _outside(ocr: Page, boxes: list[BBox]) -> Page:
    """검은 상자 안에서 읽힌 OCR 단어(칠한 자리의 잡문자)를 뺀 Page."""
    keep: list[Word] = [w for w in ocr.words if not any(_center_in(w.bbox, b) for b in boxes)]
    return Page(ocr.index, ocr.width, ocr.height, keep, ocr.source)


def verify(masked_pdf: Path, targets: list[Candidate], declined: list[Candidate] | None = None) -> VerifyResult:
    pages = read_pdf(masked_pdf)
    res = VerifyResult(targets=targets, declined=declined or [])
    for t in targets:
        words = pages[t.page].words if t.page < len(pages) else []
        if any(cb.intersects(t.bbox) for w in words for cb in w.chars):
            res.leaked_in_target.append(t)
    text_found = detect_text(pages)

    # 눈에 보이는 쪽 이미지 검사: 가린 자리는 픽셀로(덜 칠했는지), 그 바깥은 OCR로(남은 개인정보) 본다.
    # OCR로 가린 자리를 보면 검은 상자를 잡문자로 읽어 유출로 오판한다.
    ocr_found: list[Candidate] = []
    for p in pages:
        image = render_page(masked_pdf, p.index, OCR_DPI)
        mine = [t for t in targets if t.page == p.index]
        for t in mine:
            if t not in res.leaked_in_target and not _covered(image, t.bbox, OCR_DPI):
                res.leaked_in_target.append(t)
        ocr = ocr_image_page(image, p.index, p.width, p.height)
        if ocr is None:  # 픽셀 검사는 했고, 대상 바깥 OCR 검사만 못 했다
            res.unchecked_pages.append(p.index)
            continue
        ocr = _outside(ocr, [t.bbox for t in mine])
        # 글자 레이어에서 이미 잡힌 자리는 중복으로 세지 않는다
        ocr_found += [c for c in detect_text([ocr]) if not any(_same(c, f) for f in text_found)]

    # 사용자가 끈 후보와 같은 쪽·같은 종류로 겹치는 재탐지는 이미 결정된 것이라 실패로 보지 않는다
    for c in text_found + ocr_found:
        mine = any(_same(c, d) for d in res.declined)
        (res.declined_residual if mine else res.residual).append(c)

    reader = PdfReader(masked_pdf)
    info = reader.trailer.get("/Info")
    info = info.get_object() if info is not None else {}
    res.metadata = [k for k in META_KEYS if str(info.get(k, "")).strip()]
    root = reader.trailer["/Root"].get_object()
    if "/Metadata" in root:
        res.metadata.append("/Metadata")
    res.annot_pages = [i for i, p in enumerate(reader.pages) if p.get("/Annots")]
    names = root.get("/Names")
    res.embedded_files = names is not None and "/EmbeddedFiles" in names.get_object()
    return res
