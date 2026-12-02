"""5단계 재검증: 결과 PDF를 다시 읽어 남은 개인정보·메타데이터·주석·첨부가 없는지 검사한다."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader

from core.detect import detect_text
from core.models import Candidate
from core.reader import read_pdf

META_KEYS = ("/Author", "/Title", "/Subject", "/Keywords", "/Creator", "/Producer")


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
    unchecked_pages: list[int] = field(default_factory=list)  # OCR 필요 쪽 — 아직 미검사

    @property
    def ok(self) -> bool:
        return not (self.leaked_in_target or self.residual or self.metadata or self.annot_pages or self.embedded_files)


def verify(masked_pdf: Path, targets: list[Candidate], declined: list[Candidate] | None = None) -> VerifyResult:
    pages = read_pdf(masked_pdf)
    res = VerifyResult(targets=targets, declined=declined or [])
    res.unchecked_pages = [p.index for p in pages if p.source == "ocr"]  # ponytail: OCR(⑤) 연결 시 검사
    for t in targets:
        words = pages[t.page].words if t.page < len(pages) else []
        if any(cb.intersects(t.bbox) for w in words for cb in w.chars):
            res.leaked_in_target.append(t)
    # 사용자가 끈 후보와 같은 쪽·같은 종류로 겹치는 재탐지는 이미 결정된 것이라 실패로 보지 않는다
    for c in detect_text(pages):
        mine = any(d.page == c.page and d.kind == c.kind and d.bbox.intersects(c.bbox) for d in res.declined)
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
