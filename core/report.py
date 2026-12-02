"""5단계 보고서: 재검증 결과를 ReportLab + Noto Sans KR로 A4 한글 PDF 보고서로 만든다(원문 없음)."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from core.models import Kind
from core.verifier import VerifyResult

FONT = "NotoSansKR"
FONT_PATH = Path(__file__).parent.parent / "fonts" / "NotoSansKR-Variable.ttf"
RESULT_KO = {"pass": "통과", "partial": "통과(일부 미검사)", "fail": "실패"}
KIND_KO = {
    Kind.NAME: "이름", Kind.STUDENT_ID: "학번", Kind.RRN: "주민등록번호", Kind.PHONE: "전화번호",
    Kind.EMAIL: "이메일", Kind.FACE: "얼굴", Kind.MANUAL: "직접 지정",
}


def _lines(r: VerifyResult, doc_name: str) -> list[tuple[int, str]]:
    """(글자 크기, 줄) 목록."""
    out = [(18, "개인정보 가리기 결과 보고서"), (11, f"문서: {doc_name}"),
           (11, f"생성 시각: {datetime.now():%Y-%m-%d %H:%M:%S}"), (11, ""),
           (16, f"결과: {RESULT_KO[r.status]}"), (11, ""), (13, "종류별 가린 개수")]
    counts = Counter(t.kind for t in r.targets)
    out += [(11, f"  {KIND_KO[k]}: {counts[k]}개") for k in Kind if counts[k]] or [(11, "  없음")]
    out += [(11, ""), (13, "재검증")]
    out.append((11, f"  가린 영역 안 남은 글자: {len(r.leaked_in_target)}건"))
    out.append((11, f"  다시 탐지된 후보: {len(r.residual)}건"))
    for (k, p), n in sorted(Counter((c.kind, c.page) for c in r.residual).items()):
        out.append((11, f"    - {KIND_KO[k]} · {p + 1}쪽: {n}건"))
    if r.declined:
        out.append((11, f"  사용자가 제외한 후보: {len(r.declined)}건 (그 자리 재탐지 {len(r.declined_residual)}건은 판정에서 제외)"))
    out.append((11, f"  메타데이터: {'남음 (' + ', '.join(r.metadata) + ')' if r.metadata else '없음'}"))
    out.append((11, f"  주석: {'남음 (' + ', '.join(str(i + 1) for i in r.annot_pages) + '쪽)' if r.annot_pages else '없음'}"))
    out.append((11, f"  첨부 파일: {'남음' if r.embedded_files else '없음'}"))
    if r.unchecked_pages:
        out.append((11, f"  이미지 OCR 재검증 못 함({len(r.unchecked_pages)}쪽) — Tesseract 필요"))
    out += [(11, ""), (9, "탐지 결과는 후보이며, 최종 판단은 사용자 확인을 거칩니다.")]
    return out


def make_report(result: VerifyResult, doc_name: str, dst: Path) -> Path:
    if FONT not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(FONT, str(FONT_PATH)))
    c = canvas.Canvas(str(dst), pagesize=A4)
    c.setTitle("결과 보고서")
    y = A4[1] - 60
    for size, line in _lines(result, doc_name):
        if y < 60:
            c.showPage()
            y = A4[1] - 60
        c.setFont(FONT, size)
        c.drawString(50, y, line)
        y -= size * 1.7
    c.save()
    return dst
