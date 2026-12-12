from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main
from core.reader import ocr_available

SAMPLE = Path(__file__).parent.parent / "samples" / "sample_fake.pdf"
# tesseract가 있으면 쪽 이미지까지 검사해 pass, 없으면 일부 미검사(partial)
EXPECTED_OK = "pass" if ocr_available() else "partial"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(main, "OUTPUTS", tmp_path)
    return TestClient(main.app)


def _upload(client: TestClient) -> dict:
    res = client.post("/api/docs", content=SAMPLE.read_bytes())
    assert res.status_code == 200
    return res.json()


def test_upload_returns_candidates_without_raw_text(client: TestClient) -> None:
    res = client.post("/api/docs", content=SAMPLE.read_bytes())
    assert res.status_code == 200
    assert "010-1234-5678" not in res.text and "홍길동" not in res.text
    body = res.json()
    assert {"rrn", "phone", "email", "name", "student_id"} <= {c["kind"] for c in body["candidates"]}
    assert body["pages"][0]["index"] == 0


def test_rejects_non_pdf(client: TestClient) -> None:
    assert client.post("/api/docs", content=b"hello").status_code == 400
    assert client.post("/api/docs", content=b"%PDF-broken").status_code == 400
    assert list(main.OUTPUTS.iterdir()) == []  # 실패한 업로드는 폴더째 지운다


def test_get_pdf(client: TestClient) -> None:
    doc = _upload(client)
    res = client.get(f"/api/docs/{doc['id']}/pdf")
    assert res.status_code == 200
    assert res.content == SAMPLE.read_bytes()
    assert client.get("/api/docs/../etc/pdf").status_code == 404
    assert client.get("/api/docs/not-a-uuid/pdf").status_code == 404


def test_static_index(client: TestClient) -> None:
    assert "app.js" in client.get("/").text
    assert client.get("/pdfjs/pdf.min.mjs").headers["content-type"].startswith("text/javascript")
    # 폰트 미내장 한글 PDF 미리보기에 필요한 pdf.js 자원(없으면 글자가 안 보인다)
    assert client.get("/pdfjs/cmaps/UniKS-UCS2-H.bcmap").status_code == 200
    assert client.get("/style.css").status_code == 200


def test_mask(client: TestClient) -> None:
    masker = pytest.importorskip("core.masker")
    if not hasattr(masker, "mask_pdf"):
        pytest.skip("core.masker.mask_pdf 아직 없음")
    doc = _upload(client)
    targets = [{"page": c["page"], "kind": c["kind"], "bbox": c["bbox"]} for c in doc["candidates"]]
    res = client.post(f"/api/docs/{doc['id']}/mask", json={"targets": targets})
    assert res.status_code == 200
    assert res.content.startswith(b"%PDF-")
    assert res.headers["X-Verify"] == EXPECTED_OK
    # 검토로 돌아가 다시 가리기 위해 원본은 남는다
    assert client.get(f"/api/docs/{doc['id']}/pdf").status_code == 200

    rep = client.get(f"/api/docs/{doc['id']}/report")
    assert rep.status_code == 200
    assert rep.content.startswith(b"%PDF")

    masked = client.get(f"/api/docs/{doc['id']}/masked")
    assert masked.status_code == 200 and masked.content == res.content

    # 같은 문서를 고쳐서 다시 가리면 결과를 덮어쓴다
    again = client.post(f"/api/docs/{doc['id']}/mask", json={"targets": targets[:1]})
    assert again.status_code == 200
    assert client.get(f"/api/docs/{doc['id']}/masked").content == again.content != res.content

    # 처음으로/새 파일: 폴더째 삭제
    assert client.delete(f"/api/docs/{doc['id']}").status_code == 204
    assert client.get(f"/api/docs/{doc['id']}/pdf").status_code == 404
    assert not (main.OUTPUTS / doc["id"]).exists()
    assert client.delete(f"/api/docs/{doc['id']}").status_code == 204  # 두 번 불러도 같음
    assert client.delete("/api/docs/not-a-uuid").status_code == 404


def test_preview_is_partially_masked(client: TestClient) -> None:
    res = client.post("/api/docs", content=SAMPLE.read_bytes())
    previews = {c["kind"]: c["preview"] for c in res.json()["candidates"]}
    assert previews["phone"] == "010-****-5678"
    assert previews["rrn"] == "900101-1******"
    assert previews["email"] == "gi***@example.com"
    assert previews["student_id"] == "2026****"
    assert "홍*동" in {c["preview"] for c in res.json()["candidates"] if c["kind"] == "name"}
    for raw in ("010-1234-5678", "홍길동", "900101-1234567", "gildong.hong@example.com", "20261234"):
        assert raw not in res.text


def test_mask_value_rules() -> None:
    from core.models import Kind

    assert main._mask_value(Kind.PHONE, "01012345678") == "010****5678"
    assert main._mask_value(Kind.PHONE, "02-123-4567") == "02-***-4567"
    assert main._mask_value(Kind.NAME, "남궁민수") == "남**수"
    assert main._mask_value(Kind.NAME, "이훈") == "이*"
    assert main._mask_value(Kind.FACE, "") == "얼굴 사진"
    assert main._mask_value(Kind.EMAIL, "") == ""


def test_expired_docs_are_purged(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    doc = _upload(client)
    monkeypatch.setattr(main, "TTL_SECONDS", 0)
    assert client.get(f"/api/docs/{doc['id']}/pdf").status_code == 404
    assert list(main.OUTPUTS.iterdir()) == []


def test_startup_clears_outputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "OUTPUTS", tmp_path)
    (tmp_path / "leftover").mkdir()
    (tmp_path / "leftover" / "source.pdf").write_bytes(b"%PDF-")
    with TestClient(main.app):
        assert list(tmp_path.iterdir()) == []


def test_mask_with_declined_candidate(client: TestClient) -> None:
    pytest.importorskip("core.masker")
    import pypdfium2 as pdfium

    doc = _upload(client)
    cands = [{"page": c["page"], "kind": c["kind"], "bbox": c["bbox"]} for c in doc["candidates"]]
    off = next(c for c in cands if c["kind"] == "name")  # 사용자가 '개인정보 아님'으로 끈 후보
    targets = [c for c in cands if c is not off]
    res = client.post(f"/api/docs/{doc['id']}/mask", json={"targets": targets, "declined": [off]})
    assert res.headers["X-Verify"] == EXPECTED_OK

    rep = client.get(f"/api/docs/{doc['id']}/report").content
    pdf = pdfium.PdfDocument(rep)
    text = "".join(p.get_textpage().get_text_range() for p in pdf)
    pdf.close()
    assert "제외한 후보: 1건" in text and "통과" in text

    # 끄지 않았는데 남은 것은 여전히 실패
    doc = _upload(client)
    res = client.post(f"/api/docs/{doc['id']}/mask", json={"targets": targets})
    assert res.headers["X-Verify"] == "fail"
