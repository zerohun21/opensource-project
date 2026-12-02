"""평가용 가상 문서 세트 생성기. 실제 인물 정보 없음(이름·번호·메일 모두 지어낸 값).

실행: python samples/make_eval_set.py → samples/eval/*.pdf, samples/eval/truth.json
정답(truth.json)은 (file, page, kind, value). value가 그 쪽 글자에 나오는 모든 자리가 정답이다.
"""

from __future__ import annotations

import json
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

FONT = "HYSMyeongJo-Medium"
COL_W = 110  # 표 칸 너비(포인트)

Row = str | tuple[str, ...]  # 문자열 = 한 줄, 튜플 = 표의 한 행(칸마다 따로 그림)

# 각 문서: 쪽 목록(줄 목록)과 정답 (쪽, 종류, 값)
DOCS: list[dict] = [
    {"file": "01_form_basic.pdf", "pages": [[
        "재학 증명 신청서 (문서번호 2026-0412)",
        "성명: 홍길동",
        "학번: 20261234",
        "주민등록번호: 900101-1234567",
        "전화번호: 010-1234-5678",
        "이메일: gildong.hong@example.com",
        "신청일: 2026-03-02",
    ]], "truth": [(0, "name", "홍길동"), (0, "student_id", "20261234"), (0, "rrn", "900101-1234567"),
                  (0, "phone", "010-1234-5678"), (0, "email", "gildong.hong@example.com")]},
    {"file": "02_form_nohyphen.pdf", "pages": [[
        "장학금 신청서",
        "이름 박샘플",
        "학번 2025123456",
        "주민등록번호 9502152345678",
        "휴대폰 01098765432",
        "신청 금액 1,250,000원 (2026.03.15 접수)",
    ]], "truth": [(0, "name", "박샘플"), (0, "student_id", "2025123456"), (0, "rrn", "9502152345678"),
                  (0, "phone", "01098765432")]},
    {"file": "03_form_landline.pdf", "pages": [[
        "시설 대여 신청서 (접수번호 20260412)",
        "담당자: 최예시",
        "사무실: 02-123-4567",
        "연락처: 031-765-4321",
        "메일: yesi.choi@example.org",
        "대여 기간 2026-04-01 ~ 2026-04-03",
        "작성자: 정가명",
    ]], "truth": [(0, "name", "최예시"), (0, "name", "정가명"), (0, "phone", "02-123-4567"),
                  (0, "phone", "031-765-4321"), (0, "email", "yesi.choi@example.org")]},
    {"file": "04_table_roster.pdf", "pages": [[
        "2026학년도 1학기 수강생 명단",
        ("번호", "이름", "학번", "학과"),
        ("1", "김가상", "20240001", "컴퓨터공학"),
        ("2", "이테스", "20240002", "경영학"),
        ("3", "윤모의", "20240003", "국어국문"),
        ("4", "장연습", "20240004", "수학"),
        "총 4명 (문서번호 2026-0101)",
    ]], "truth": [(0, "name", n) for n in ("김가상", "이테스", "윤모의", "장연습")]
        + [(0, "student_id", f"2024000{i}") for i in range(1, 5)]},
    {"file": "05_table_contacts.pdf", "pages": [[
        "동아리 비상 연락망",
        ("학번", "성명", "연락처", "비고"),
        ("202512345", "강허구", "010-3333-4444", "회장"),
        ("202512346", "임시험", "010-5555-6666", "총무"),
        ("202512347", "홍길순", "010-7777-8888", "회비 30,000원"),
    ]], "truth": [(0, "student_id", s) for s in ("202512345", "202512346", "202512347")]
        + [(0, "name", n) for n in ("강허구", "임시험", "홍길순")]
        + [(0, "phone", p) for p in ("010-3333-4444", "010-5555-6666", "010-7777-8888")]},
    {"file": "06_prose_contact.pdf", "pages": [[
        "세미나 안내",
        "일시: 2026-11-20 14:00, 장소: 공학관 301호",
        "참가 신청은 김가상 조교(010-2222-3333, kimga@example.com)에게",
        "11월 13일까지 보내 주시기 바랍니다. 참가비는 10,000원입니다.",
    ]], "truth": [(0, "name", "김가상"), (0, "phone", "010-2222-3333"), (0, "email", "kimga@example.com")]},
    {"file": "07_prose_spaced.pdf", "pages": [[
        "분실물 보관 안내",
        "주인을 찾습니다. 연락은 010 1234 5678 로 해 주세요.",
        "행정실 번호는 031)765-4321 입니다.",
        "습득일 2026. 10. 30. 관리번호 2026-1030-07",
    ]], "truth": [(0, "phone", "010 1234 5678"), (0, "phone", "031)765-4321")]},
    {"file": "08_prose_emails.pdf", "pages": [[
        "회의록 (2026-09-01)",
        "참석: 이테스, 윤모의, 장연습",
        "자료 공유는 tes.lee@example.com 과 moui_yoon@example.net 으로 합니다.",
        "예산 3,500,000원 중 1,200,000원을 집행했습니다.",
    ]], "truth": [(0, "name", n) for n in ("이테스", "윤모의", "장연습")]
        + [(0, "email", "tes.lee@example.com"), (0, "email", "moui_yoon@example.net")]},
    {"file": "09_two_page_form_table.pdf", "pages": [[
        "현장 실습 신청서 1/2",
        "성명: 최예시",
        "학번: 20230777",
        "전화번호: 010-4321-8765",
    ], [
        "현장 실습 신청서 2/2 - 함께 신청한 학생",
        ("이름", "학번"),
        ("정가명", "20230778"),
        ("강허구", "20230779"),
    ]], "truth": [(0, "name", "최예시"), (0, "student_id", "20230777"), (0, "phone", "010-4321-8765"),
                  (1, "name", "정가명"), (1, "name", "강허구"),
                  (1, "student_id", "20230778"), (1, "student_id", "20230779")]},
    {"file": "10_two_page_prose_sign.pdf", "pages": [[
        "개인정보 수집 동의서",
        "본인은 아래 목적에 개인정보를 제공하는 데 동의합니다.",
        "연락 메일: sample.park@example.com",
    ], [
        "동의 일자: 2026년 10월 1일",
        "작성자: 박샘플",
        "주민등록번호: 010203-4123456",
    ]], "truth": [(0, "email", "sample.park@example.com"), (1, "name", "박샘플"), (1, "rrn", "010203-4123456")]},
    {"file": "11_traps_only.pdf", "pages": [[
        "물품 구매 내역 (문서번호 2026-0412)",
        "주문번호 20261112 / 우편번호 03187",
        "고객센터 1588-0000, 계좌 110-123-456789",
        "합계 12,345,678원, 결제일 2026.11.12",
        "ISBN 979-11-1234-567-8",
    ]], "truth": []},
    {"file": "12_form_two_emails.pdf", "pages": [[
        "대학원 입학 원서",
        "성명 : 윤모의",
        "학번 : 2026000123",
        "주민등록번호 : 991231-2345678",
        "이메일 : moui@example.com / 보조 moui.sub@example.co.kr",
        "휴대전화 : 011-234-5678",
    ]], "truth": [(0, "name", "윤모의"), (0, "student_id", "2026000123"), (0, "rrn", "991231-2345678"),
                  (0, "email", "moui@example.com"), (0, "email", "moui.sub@example.co.kr"),
                  (0, "phone", "011-234-5678")]},
]


def _draw(path: Path, pages: list[list[Row]]) -> None:
    c = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    c.setTitle("가상 평가 문서")
    c.setAuthor("가상 작성자")
    for lines in pages:
        c.setFont(FONT, 12)
        y = A4[1] - 80
        for row in lines:
            cells = (row,) if isinstance(row, str) else row
            for i, cell in enumerate(cells):
                c.drawString(60 + i * COL_W, y, cell)
            y -= 26
        c.showPage()
    c.save()


def make(out_dir: Path, docs: list[dict] = DOCS) -> Path:
    """docs를 out_dir에 PDF로 쓰고 truth.json 경로를 돌려준다."""
    if FONT not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(UnicodeCIDFont(FONT))
    out_dir.mkdir(parents=True, exist_ok=True)
    truth = []
    for d in docs:
        _draw(out_dir / d["file"], d["pages"])
        truth += [{"file": d["file"], "page": p, "kind": k, "value": v} for p, k, v in d["truth"]]
    path = out_dir / "truth.json"
    path.write_text(json.dumps(truth, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return path


if __name__ == "__main__":
    print(make(Path(__file__).with_name("eval")))
