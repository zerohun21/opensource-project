"""⑤c 연결: 스캔본 OCR(읽기)·얼굴(찾기)·이미지 OCR 재검증. tesseract(kor)가 없으면 OCR 의존 테스트는 skip."""

import logging
from pathlib import Path

import cv2
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import app.main as main
import core.reader as reader
from core.detect import detect_all, detect_text
from core.models import Kind
from core.reader import read_pdf, render_page
from core.verifier import verify

SAMPLE = Path(__file__).parent.parent / "samples" / "sample_fake.pdf"
needs_ocr = pytest.mark.skipif(not reader.ocr_available(), reason="tesseract(kor) 없음")


def scan_pdf(dst: Path, src: Path = SAMPLE) -> Path:
    """src 첫 쪽을 300dpi 이미지로만 담은 PDF(글자 레이어 없음 = 스캔본 흉내)."""
    rgb = cv2.cvtColor(render_page(src, 0, 300), cv2.COLOR_BGR2RGB)
    Image.fromarray(rgb).save(dst, "PDF", resolution=300)
    return dst


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(main, "OUTPUTS", tmp_path / "outputs")
    return TestClient(main.app)


def test_scan_without_tesseract_stays_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                            caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(reader, "ocr_available", lambda: False)
    caplog.set_level(logging.WARNING)
    page = read_pdf(scan_pdf(tmp_path / "scan.pdf"))[0]
    assert page.source == "ocr" and page.words == []
    assert "OCR" in caplog.text


def test_verify_without_tesseract_marks_unchecked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reader, "ocr_available", lambda: False)
    assert verify(SAMPLE, []).unchecked_pages == [0]


def test_detect_all_adds_faces_to_text() -> None:
    pages = read_pdf(SAMPLE)
    found = detect_all(SAMPLE, pages)
    text = detect_text(pages)
    assert found[: len(text)] == text
    assert all(c.kind == Kind.FACE for c in found[len(text):])  # 가상 샘플엔 얼굴이 없다


@needs_ocr
def test_scan_upload_mask_verify(tmp_path: Path, client: TestClient) -> None:
    res = client.post("/api/docs", content=scan_pdf(tmp_path / "scan.pdf").read_bytes())
    assert res.status_code == 200
    doc = res.json()
    assert {"phone", "rrn"} <= {c["kind"] for c in doc["candidates"]}
    assert "010-1234-5678" not in res.text

    targets = [{"page": c["page"], "kind": c["kind"], "bbox": c["bbox"]} for c in doc["candidates"]]
    res = client.post(f"/api/docs/{doc['id']}/mask", json={"targets": targets})
    assert res.status_code == 200
    assert res.headers["X-Verify"] == "pass"


def test_pixel_check_catches_unmasked_scan(tmp_path: Path) -> None:
    """글자 레이어가 없는 스캔본이라 글자 레이어 검사로는 못 잡는다 — 픽셀 검사만으로 잡혀야 한다(OCR 불필요)."""
    scan = scan_pdf(tmp_path / "scan.pdf")
    phone = [c for c in detect_text(read_pdf(SAMPLE)) if c.kind == Kind.PHONE]
    assert phone
    res = verify(scan, phone)
    assert res.leaked_in_target == phone and not res.ok
