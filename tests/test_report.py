from pathlib import Path

import pypdfium2 as pdfium

from core.detect import detect_text
from core.reader import read_pdf
from core.report import make_report
from core.verifier import verify
from tests.test_verifier import SAMPLE, clean_pdf


def text_of(path: Path) -> str:
    doc = pdfium.PdfDocument(str(path))
    try:
        return "".join(p.get_textpage().get_text_range() for p in doc)
    finally:
        doc.close()


def test_report_fail_has_no_raw_pii(tmp_path: Path) -> None:
    res = verify(SAMPLE, detect_text(read_pdf(SAMPLE)))
    text = text_of(make_report(res, "sample_fake.pdf", tmp_path / "r.pdf"))
    assert "실패" in text and "전화번호" in text
    for raw in ("010-1234-5678", "900101", "홍길동", "example.com"):
        assert raw not in text


def test_report_pass(tmp_path: Path) -> None:
    res = verify(clean_pdf(tmp_path / "clean.pdf"), [])
    assert "통과" in text_of(make_report(res, "clean.pdf", tmp_path / "r.pdf"))


def test_report_partial(tmp_path: Path) -> None:
    from core.verifier import VerifyResult

    text = text_of(make_report(VerifyResult(targets=[], unchecked_pages=[0, 2]), "x.pdf", tmp_path / "r.pdf"))
    assert "통과(일부 미검사)" in text and "이미지 OCR 재검증 못 함(2쪽) — Tesseract 필요" in text
