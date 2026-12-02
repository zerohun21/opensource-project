"""평가: 가상 문서 세트로 종류별 재현율·정밀도, 가리기→재검증 통과율, 가리기 방식 비교표를 재고 docs/evaluation.md에 쓴다.

실행(저장소 루트에서): python -m scripts.evaluate
"""

from __future__ import annotations

import json
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import pypdfium2 as pdfium
from PIL import Image
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from core.detect import detect_text
from core.masker import mask_pdf
from core.models import BBox, Candidate, Kind, Page
from core.reader import read_pdf, render_page
from core.verifier import verify

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = ROOT / "samples" / "eval"
SAMPLE = ROOT / "samples" / "sample_fake.pdf"
DOC = ROOT / "docs" / "evaluation.md"
TEXT_KINDS = [Kind.NAME, Kind.STUDENT_ID, Kind.RRN, Kind.PHONE, Kind.EMAIL]
KIND_KO = {Kind.NAME: "이름", Kind.STUDENT_ID: "학번", Kind.RRN: "주민등록번호", Kind.PHONE: "전화번호", Kind.EMAIL: "이메일"}


@dataclass
class Truth:
    file: str
    page: int
    kind: Kind
    box: BBox


@dataclass
class EvalResult:
    tp_truth: Counter = field(default_factory=Counter)  # 찾은 정답 수
    n_truth: Counter = field(default_factory=Counter)
    tp_cand: Counter = field(default_factory=Counter)  # 맞은 후보 수
    n_cand: Counter = field(default_factory=Counter)
    docs: int = 0
    verify_ok: int = 0
    truth_left: int = 0  # 가린 뒤 결과 글자에 그대로 남은 정답 값 수
    sizes_kb: list[float] = field(default_factory=list)  # (원본, 결과) 평균용 결과 크기

    def recall(self, k: Kind) -> float | None:
        return self.tp_truth[k] / self.n_truth[k] if self.n_truth[k] else None

    def precision(self, k: Kind) -> float | None:
        return self.tp_cand[k] / self.n_cand[k] if self.n_cand[k] else None


def _truth_boxes(file: str, pages: list[Page], entries: list[dict]) -> list[Truth]:
    """정답 값이 쪽 글자에 나오는 모든 자리를 상자로 바꾼다. 못 찾으면 세트가 잘못된 것이므로 멈춘다."""
    out: list[Truth] = []
    for e in entries:
        text = pages[e["page"]].text
        start = text.find(e["value"])
        if start < 0:
            raise ValueError(f"{file} {e['page'] + 1}쪽에서 {e['kind']} 정답 위치를 찾지 못함")
        while start >= 0:
            box = pages[e["page"]].bbox_of(start, start + len(e["value"]))
            out.append(Truth(file, e["page"], Kind(e["kind"]), box))
            start = text.find(e["value"], start + 1)
    return out


def evaluate(eval_dir: Path = EVAL_DIR) -> EvalResult:
    entries = json.loads((eval_dir / "truth.json").read_text(encoding="utf-8"))
    res = EvalResult()
    with tempfile.TemporaryDirectory() as tmp:
        for pdf in sorted(eval_dir.glob("*.pdf")):
            pages = read_pdf(pdf)
            mine = [e for e in entries if e["file"] == pdf.name]
            truths = _truth_boxes(pdf.name, pages, mine)
            cands = detect_text(pages)
            for t in truths:
                res.n_truth[t.kind] += 1
                res.tp_truth[t.kind] += any(c.kind == t.kind and c.page == t.page and c.bbox.intersects(t.box) for c in cands)
            for c in cands:
                res.n_cand[c.kind] += 1
                res.tp_cand[c.kind] += any(t.kind == c.kind and t.page == c.page and c.bbox.intersects(t.box) for t in truths)

            # 자동 모드 가정: 탐지 후보를 그대로 가린다(사용자 확인 단계 없음)
            out = mask_pdf(pdf, pages, cands, Path(tmp) / pdf.name)
            res.docs += 1
            res.verify_ok += verify(out, cands).ok
            masked = read_pdf(out)
            res.truth_left += sum(e["value"] in masked[e["page"]].text for e in mine)
            res.sizes_kb.append(out.stat().st_size / 1024)
    return res


# ---- 가리기 방식 비교 (sample_fake.pdf 1쪽) ----

def _black_box(src: Path, cands: list[Candidate], dst: Path) -> None:
    """원본 위에 검은 사각형만 덧그린다(글자 레이어는 그대로)."""
    writer = PdfWriter(clone_from=src)
    page = writer.pages[0]
    h = float(page.mediabox.height)
    overlay = Path(str(dst) + ".overlay.pdf")
    c = canvas.Canvas(str(overlay), pagesize=(float(page.mediabox.width), h))
    for cd in cands:
        b = cd.bbox
        c.rect(b.x0, h - b.y1, b.x1 - b.x0, b.y1 - b.y0, stroke=0, fill=1)
    c.save()
    page.merge_page(PdfReader(overlay).pages[0])
    with open(dst, "wb") as f:
        writer.write(f)
    overlay.unlink()


def _image_only(src: Path, cands: list[Candidate], dst: Path, dpi: int = 200) -> None:
    """칠한 페이지 이미지만 담는다(글자 레이어 없음)."""
    img = render_page(src, 0, dpi)
    s = dpi / 72
    for cd in cands:
        b = cd.bbox
        cv2.rectangle(img, (int(b.x0 * s), int(b.y0 * s)), (int(b.x1 * s) + 1, int(b.y1 * s) + 1), (0, 0, 0), -1)
    Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)).save(dst, "PDF", resolution=dpi, quality=85)


def compare(src: Path = SAMPLE) -> list[tuple[str, int, float, bool]]:
    """(방식, 남은 개인정보 종류 수, 크기 KB, 검색 가능) 목록."""
    pages = read_pdf(src)[:1]
    cands = detect_text(pages)
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for name, fn in (("검은 상자 덧씌우기", _black_box), ("이미지화만", _image_only),
                         ("우리 방식(이미지화 + 투명 글자 복원)", lambda s, c, d: mask_pdf(s, pages, c, d))):
            dst = Path(tmp) / "out.pdf"
            fn(src, cands, dst)
            after = read_pdf(dst)[:1]
            kinds = {c.kind for c in detect_text(after)}
            rows.append((name, len(kinds), dst.stat().st_size / 1024, any(p.words for p in after)))
    return rows


def _pct(v: float | None) -> str:
    return "-" if v is None else f"{v * 100:.0f}%"


def to_markdown(r: EvalResult, cmp: list[tuple[str, int, float, bool]]) -> str:
    lines = [
        "# 평가 (⑩a 글자 PDF)",
        "",
        "`python samples/make_eval_set.py` 로 세트를 만들고 `python -m scripts.evaluate` 로 이 문서를 다시 쓴다.",
        f"세트: `samples/eval/` 가상 문서 {r.docs}개(신청서형·표형·문장형·2쪽·함정 전용), 정답 `samples/eval/truth.json`.",
        "판정: 후보 상자가 같은 종류 정답 값의 글자 상자와 겹치면 맞음.",
        "",
        "## 종류별 탐지율",
        "",
        "| 종류 | 정답 | 찾은 정답 | 재현율 | 후보 | 맞은 후보 | 정밀도 |",
        "|---|---|---|---|---|---|---|",
    ]
    for k in TEXT_KINDS:
        lines.append(f"| {KIND_KO[k]} | {r.n_truth[k]} | {r.tp_truth[k]} | {_pct(r.recall(k))} "
                     f"| {r.n_cand[k]} | {r.tp_cand[k]} | {_pct(r.precision(k))} |")
    nt, tt = sum(r.n_truth.values()), sum(r.tp_truth.values())
    nc, tc = sum(r.n_cand.values()), sum(r.tp_cand.values())
    lines.append(f"| **전체** | {nt} | {tt} | {_pct(tt / nt if nt else None)} | {nc} | {tc} | {_pct(tc / nc if nc else None)} |")
    avg = sum(r.sizes_kb) / len(r.sizes_kb) if r.sizes_kb else 0.0
    lines += [
        "",
        "## 가리기 → 재검증 (자동 모드: 탐지 후보를 사용자 확인 없이 그대로 가림)",
        "",
        "| 항목 | 값 |",
        "|---|---|",
        f"| 재검증 통과 | {r.verify_ok}/{r.docs} 문서 |",
        f"| 가린 뒤 결과 글자에 남은 정답 값 | {r.truth_left}건 |",
        f"| 평균 결과 크기 | {avg:.1f} KB |",
        "",
        "재검증은 같은 탐지기로 다시 찾으므로, 탐지기가 놓친 값(재현율 손실)은 재검증도 놓친다.",
        "'남은 정답 값'은 정답 기준으로 따로 센 실제 유출이다.",
        "",
        "## 가리기 방식 비교 (`samples/sample_fake.pdf` 1쪽)",
        "",
        "| 방식 | 남은 개인정보 종류 | 크기 | 검색 가능 |",
        "|---|---|---|---|",
    ]
    for name, kinds, kb, searchable in cmp:
        lines.append(f"| {name} | {kinds}종 | {kb:.1f} KB | {'예' if searchable else '아니오'} |")
    lines += [
        "| PyMuPDF redaction | AGPL로 제외(발표 수치 인용) | - | - |",
        "",
        "남은 종류 수는 결과 PDF를 다시 읽어 탐지기로 찾은 종류 수다.",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    DOC.write_text(to_markdown(evaluate(), compare()), encoding="utf-8")
    print(DOC)
