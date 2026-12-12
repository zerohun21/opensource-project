"""FastAPI 서버 진입점. 업로드·검토 화면(3단계 사용자 확인)과 처리 API를 제공한다.

개인정보 원문은 응답·로그에 넣지 않는다. 후보는 위치·종류와 일부를 가린 preview만 내보낸다.
원본·결과·보고서는 (a) DELETE /api/docs/{id}(처음으로·새 파일) (b) 마지막 가리기 뒤 TTL(30분) (c) 서버 재시작
중 먼저 오는 때에 폴더째 지운다. 원본을 남겨 두는 건 검토로 돌아가 다시 가리기 위해서다.
"""

from __future__ import annotations

import re
import os
import shutil
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from core.detect import detect_all
from core.models import BBox, Candidate, Kind, Page
from core.reader import read_pdf
from core.report import make_report
from core.verifier import verify

ROOT = Path(__file__).resolve().parent.parent
OUTPUTS = ROOT / "outputs"  # gitignore 대상. 테스트에서 바꿔 끼운다.
MAX_BYTES = 20 * 1024 * 1024
TTL_SECONDS = 30 * 60


def _purge(max_age: float) -> None:
    """outputs/ 아래에서 max_age초보다 오래된 문서 폴더를 지운다(0이면 전부)."""
    if not OUTPUTS.is_dir():
        return
    now = time.time()
    for d in OUTPUTS.iterdir():
        if d.is_dir() and now - d.stat().st_mtime >= max_age:
            shutil.rmtree(d, ignore_errors=True)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    _purge(0)  # 이전 실행에서 남은 원본·결과를 비운다
    yield


app = FastAPI(title="MaskMyInfo", lifespan=lifespan)


@app.middleware("http")
async def purge_expired(request: Request, call_next: Any) -> Any:
    # ponytail: 요청마다 outputs/ 를 훑는다. 문서가 수천 개 쌓이면 주기 작업으로 바꾼다.
    if request.url.path.startswith("/api/"):
        _purge(TTL_SECONDS)
    return await call_next(request)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _doc_file(doc_id: str, name: str) -> Path:
    """id를 UUID로 검사해 경로 조작을 막고, 그 문서 폴더의 name 파일이 없으면 404."""
    try:
        uuid.UUID(doc_id)
    except ValueError:
        raise HTTPException(404, "문서를 찾을 수 없습니다") from None
    f = OUTPUTS / doc_id / name
    if not f.is_file():
        raise HTTPException(404, "문서를 찾을 수 없습니다")
    return f


def _mask_value(kind: Kind, raw: str) -> str:
    """검토 패널에 보여 줄, 일부만 보이게 가린 값. 원문 전체는 절대 돌려주지 않는다."""
    if kind == Kind.FACE:
        return "얼굴 사진"
    s = raw.strip()
    if not s:
        return ""
    digits = re.sub(r"\D", "", s)
    if kind == Kind.NAME:
        return "*" if len(s) == 1 else s[0] + "*" * max(len(s) - 2, 1) + (s[-1] if len(s) > 2 else "")
    if kind == Kind.RRN:
        return f"{digits[:6]}-{digits[6]}******" if len(digits) >= 7 else "*" * len(s)
    if kind == Kind.PHONE:
        parts = re.findall(r"\d+", s)
        if len(parts) >= 3:
            return f"{parts[0]}-{'*' * len(parts[1])}-{parts[-1]}"
        return digits[:3] + "*" * (len(digits) - 7) + digits[-4:] if len(digits) >= 8 else "*" * len(digits)
    if kind == Kind.EMAIL:
        local, _, domain = s.partition("@")
        return f"{local[:2]}***@{domain}" if domain else f"{s[:2]}***"
    if kind == Kind.STUDENT_ID:
        return f"{digits[:4]}****"
    return ""


def _preview(page: Page, c: Candidate) -> str:
    """후보 상자 안에 중심이 있는 글자를 모아 _mask_value로 가린다."""
    raw = "".join(
        ch for w in page.words for ch, b in zip(w.text, w.chars)
        if c.bbox.x0 <= (b.x0 + b.x1) / 2 <= c.bbox.x1 and c.bbox.y0 <= (b.y0 + b.y1) / 2 <= c.bbox.y1
    )
    return _mask_value(c.kind, raw)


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
        shutil.rmtree(d, ignore_errors=True)
        raise HTTPException(400, "PDF를 읽을 수 없습니다") from None

    candidates = detect_all(src, pages)
    return {
        "id": doc_id,
        "pages": [{"index": p.index, "width": p.width, "height": p.height} for p in pages],
        "candidates": [
            {"id": i, "page": c.page, "kind": str(c.kind), "bbox": asdict(c.bbox), "score": c.score,
             "source": c.source, "preview": _preview(pages[c.page], c)}
            for i, c in enumerate(candidates)
        ],
    }


@app.get("/api/docs/{doc_id}/pdf")
def original_pdf(doc_id: str) -> FileResponse:
    return FileResponse(_doc_file(doc_id, "source.pdf"), media_type="application/pdf")


class Target(BaseModel):
    page: int
    kind: Kind
    bbox: dict[str, float]


class MaskRequest(BaseModel):
    targets: list[Target]
    declined: list[Target] = []  # 사용자가 끈 후보 — 재검증 판정에서 뺀다


@app.post("/api/docs/{doc_id}/mask")
def mask(doc_id: str, req: MaskRequest) -> FileResponse:
    """4단계 가리기 → 5단계 재검증·보고서. 결과 PDF를 돌려주고 판정은 X-Verify 헤더로 알린다."""
    from core.masker import mask_pdf  # 호출 시점에 가져온다

    src = _doc_file(doc_id, "source.pdf")
    d = src.parent
    pages = read_pdf(src)
    try:
        targets = [Candidate(t.page, t.kind, BBox(**t.bbox), source="user") for t in req.targets]
        declined = [Candidate(t.page, t.kind, BBox(**t.bbox), source="declined") for t in req.declined]
    except TypeError:
        raise HTTPException(422, "bbox는 x0, y0, x1, y1 이 필요합니다") from None
    if any(not 0 <= t.page < len(pages) for t in targets):
        raise HTTPException(422, "없는 쪽 번호입니다")
    dst = d / "masked.pdf"
    mask_pdf(src, pages, targets, dst)
    result = verify(dst, targets, declined)
    make_report(result, f"업로드 문서 {doc_id[:8]}", d / "report.pdf")  # 다시 가리면 덮어쓴다
    os.utime(d)  # TTL은 마지막 가리기부터 센다(파일 덮어쓰기는 폴더 시각을 안 바꾼다)
    return FileResponse(
        dst, media_type="application/pdf", filename="masked.pdf",
        headers={"X-Verify": result.status},
    )


@app.delete("/api/docs/{doc_id}", status_code=204)
def delete_doc(doc_id: str) -> Response:
    """원본·결과·보고서를 폴더째 지운다. 이미 없어도 204(여러 번 불러도 같은 결과)."""
    try:
        uuid.UUID(doc_id)
    except ValueError:
        raise HTTPException(404, "문서를 찾을 수 없습니다") from None
    shutil.rmtree(OUTPUTS / doc_id, ignore_errors=True)
    return Response(status_code=204)


@app.get("/api/docs/{doc_id}/masked")
def masked_pdf(doc_id: str) -> FileResponse:
    """완료 화면 미리보기·내려받기용 결과 PDF."""
    return FileResponse(_doc_file(doc_id, "masked.pdf"), media_type="application/pdf", filename="masked.pdf")


@app.get("/api/docs/{doc_id}/report")
def report(doc_id: str) -> FileResponse:
    return FileResponse(_doc_file(doc_id, "report.pdf"), media_type="application/pdf", filename="report.pdf")


# API 라우트 뒤에 붙여야 /api/* 가 정적 파일에 가려지지 않는다.
app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="static")
