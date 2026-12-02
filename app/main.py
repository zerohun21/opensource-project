"""FastAPI 서버 진입점. 업로드·검토 화면(3단계 사용자 확인)과 처리 API를 제공한다.

개인정보 원문은 응답·로그에 넣지 않는다. 후보는 위치·종류만 내보낸다.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from core.detect import detect_text
from core.models import BBox, Candidate, Kind
from core.reader import read_pdf

ROOT = Path(__file__).resolve().parent.parent
OUTPUTS = ROOT / "outputs"  # gitignore 대상. 테스트에서 바꿔 끼운다.
MAX_BYTES = 20 * 1024 * 1024

app = FastAPI(title="MaskMyInfo")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _doc_dir(doc_id: str) -> Path:
    """id를 UUID로 검사해 경로 조작을 막고, 없는 문서면 404."""
    try:
        uuid.UUID(doc_id)
    except ValueError:
        raise HTTPException(404, "문서를 찾을 수 없습니다") from None
    d = OUTPUTS / doc_id
    if not (d / "source.pdf").is_file():
        raise HTTPException(404, "문서를 찾을 수 없습니다")
    return d


@app.post("/api/docs")
async def upload(request: Request) -> dict[str, Any]:
    """본문의 PDF 바이트를 저장하고 1·2단계(읽기·찾기)를 돌려 후보를 돌려준다."""
    if int(request.headers.get("content-length") or 0) > MAX_BYTES:
        raise HTTPException(413, "20MB 이하 PDF만 올릴 수 있습니다")
    data = await request.body()
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "20MB 이하 PDF만 올릴 수 있습니다")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(400, "PDF 파일이 아닙니다")

    doc_id = str(uuid.uuid4())
    d = OUTPUTS / doc_id
    d.mkdir(parents=True)
    src = d / "source.pdf"
    src.write_bytes(data)
    try:
        pages = read_pdf(src)
    except Exception:
        src.unlink()
        raise HTTPException(400, "PDF를 읽을 수 없습니다") from None

    candidates = detect_text(pages)
    return {
        "id": doc_id,
        "pages": [{"index": p.index, "width": p.width, "height": p.height} for p in pages],
        "candidates": [
            {"id": i, "page": c.page, "kind": str(c.kind), "bbox": asdict(c.bbox), "score": c.score, "source": c.source}
            for i, c in enumerate(candidates)
        ],
    }


@app.get("/api/docs/{doc_id}/pdf")
def original_pdf(doc_id: str) -> FileResponse:
    return FileResponse(_doc_dir(doc_id) / "source.pdf", media_type="application/pdf")


class Target(BaseModel):
    page: int
    kind: Kind
    bbox: dict[str, float]


class MaskRequest(BaseModel):
    targets: list[Target]


@app.post("/api/docs/{doc_id}/mask")
def mask(doc_id: str, req: MaskRequest) -> FileResponse:
    """사용자가 확정한 상자들로 4단계 가리기를 돌려 결과 PDF를 돌려준다."""
    from core.masker import mask_pdf  # 호출 시점에 가져온다

    d = _doc_dir(doc_id)
    src = d / "source.pdf"
    pages = read_pdf(src)
    try:
        targets = [Candidate(t.page, t.kind, BBox(**t.bbox), source="user") for t in req.targets]
    except TypeError:
        raise HTTPException(422, "bbox는 x0, y0, x1, y1 이 필요합니다") from None
    if any(not 0 <= t.page < len(pages) for t in targets):
        raise HTTPException(422, "없는 쪽 번호입니다")
    dst = d / "masked.pdf"
    mask_pdf(src, pages, targets, dst)
    return FileResponse(dst, media_type="application/pdf", filename="masked.pdf")


# API 라우트 뒤에 붙여야 /api/* 가 정적 파일에 가려지지 않는다.
app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="static")
