from pathlib import Path

from reportlab.pdfgen import canvas

from core.detect import detect_text
from core.masker import mask_pdf
from core.models import Kind
from core.reader import read_pdf
from core.verifier import verify

SAMPLE = Path(__file__).parent.parent / "samples" / "sample_fake.pdf"


def clean_pdf(path: Path) -> Path:
    c = canvas.Canvas(str(path))
    for setter in (c.setAuthor, c.setTitle, c.setSubject, c.setKeywords, c.setCreator, c.setProducer):
        setter("")
    c.drawString(72, 700, "nothing personal here")
    c.save()
    return path


def test_original_sample_fails() -> None:
    phone = [c for c in detect_text(read_pdf(SAMPLE)) if c.kind == Kind.PHONE]
    res = verify(SAMPLE, phone)
    assert res.leaked_in_target == phone
    assert "/Author" in res.metadata
    assert res.residual and not res.ok


def test_clean_pdf_ok(tmp_path: Path) -> None:
    res = verify(clean_pdf(tmp_path / "clean.pdf"), [])
    assert res.ok, res


def test_declined_residual_not_failure() -> None:
    cands = detect_text(read_pdf(SAMPLE))
    phone = [c for c in cands if c.kind == Kind.PHONE]
    res = verify(SAMPLE, [], declined=phone)
    assert len(res.declined_residual) == 1
    assert all(c.kind != Kind.PHONE for c in res.residual)


def test_status_three_levels() -> None:
    from core.verifier import VerifyResult

    assert VerifyResult(targets=[]).status == "pass"
    assert VerifyResult(targets=[], unchecked_pages=[0]).status == "partial"  # 문제는 없지만 OCR 못 함
    assert VerifyResult(targets=[], unchecked_pages=[0], metadata=["/Author"]).status == "fail"


def test_masked_result_passes_pixel_check(tmp_path: Path) -> None:
    """칠한 상자는 픽셀상 다 어두워야 한다(OCR이 검은 상자를 잡문자로 읽어도 유출로 보지 않는다)."""
    pages = read_pdf(SAMPLE)
    cands = detect_text(pages)
    res = verify(mask_pdf(SAMPLE, pages, cands, tmp_path / "masked.pdf"), cands)
    assert res.leaked_in_target == []
    assert res.residual == []
