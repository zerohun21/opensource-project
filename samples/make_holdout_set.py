"""보류(holdout) 평가 세트 생성기: 탐지 규칙을 만들 때 보지 않은 가상 행정 문서. 실제 인물 정보 없음.

실행: python -m samples.make_holdout_set
  → samples/holdout/*.pdf + truth.json (글자 PDF·스캔본)
  → samples/private/holdout/*.pdf + truth.json (얼굴 사진 문서. samples/private/faces/ 이미지가 있을 때만, 커밋 금지)

개발 세트(make_eval_set.py)와 달리 Noto Sans KR을 **내장**한다(폰트 없는 환경에서도 렌더 가능).
정답 truth.json: (file, page, kind, value, boxes). boxes는 정답 자리마다 pt 상자 [x0, y0, x1, y1](왼쪽 위 원점).
스캔본은 글자 PDF를 300dpi로 렌더 → 회전 → 노이즈 → 이미지 PDF로 저장하고, 정답 상자도 같은 회전으로 옮긴다.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from core.models import BBox
from core.reader import read_pdf, render_page

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "samples" / "holdout"
PRIVATE_OUT = ROOT / "samples" / "private" / "holdout"
FACES = ROOT / "samples" / "private" / "faces"
FONT = "NotoSansKR"
FONT_FILE = ROOT / "fonts" / "NotoSansKR-Variable.ttf"
DPI = 300
COL_W = 115
PHOTO = (440, 70, 100)  # 증명사진 자리: x, 위쪽 y, 한 변(pt)

Row = str | tuple[str, ...]  # 문자열 = 한 줄, 튜플 = 표의 한 행

# scan: 기울기(도) — 있으면 스캔본. face: True면 증명사진을 넣고 private 세트로 보낸다.
# truth: (쪽, 종류, 값). 값이 그 쪽 글자에 나오는 모든 자리가 정답.
DOCS: list[dict] = [
    {"file": "01_grade_transcript.pdf", "pages": [[
        "성 적 증 명 서",
        "성명: 오세린      학번: 2023104571",
        "생년월일: 2004년 7월 9일      학과: 생명과학과 3학년",
        ("교과목", "학점", "성적"),
        ("분자생물학", "3", "A+"),
        ("유기화학", "3", "B0"),
        ("통계학개론", "2", "A0"),
        "발급번호 제 2026-118204 호",
    ]], "truth": [(0, "name", "오세린"), (0, "student_id", "2023104571")]},
    {"file": "02_club_roster_scan.pdf", "scan": 2.0, "pages": [[
        "2026 사진동아리 빛그림 회원 명단",
        ("이름", "학번", "학과", "연락처"),
        ("표다온", "20221187", "시각디자인", "010-4417-2093"),
        ("탁유나", "20235540", "전자공학", "010-8820-1764"),
        ("여준서", "20241902", "철학", "010-3075-6618"),
        "회비 계좌: 국민 123401-04-567890 (예금주 동아리)",
    ]], "truth": [(0, "name", n) for n in ("표다온", "탁유나", "여준서")]
        + [(0, "student_id", s) for s in ("20221187", "20235540", "20241902")]
        + [(0, "phone", p) for p in ("010-4417-2093", "010-8820-1764", "010-3075-6618")]},
    {"file": "03_scholarship_face.pdf", "face": True, "pages": [[
        "2026학년도 2학기 교내 장학금 신청서",
        "신청자 성명   하은별",
        "학번   202231408",
        "주민등록번호   031122-4123456",
        "휴대전화   010 2948 7716",
        "E-mail   eunbyul.ha@mail.example.ac.kr",
        "가계 곤란 사유: 가계 소득 감소로 학업 지속이 어려움",
    ]], "truth": [(0, "name", "하은별"), (0, "student_id", "202231408"), (0, "rrn", "031122-4123456"),
                  (0, "phone", "010 2948 7716"), (0, "email", "eunbyul.ha@mail.example.ac.kr")]},
    {"file": "04_trip_report.pdf", "pages": [[
        "국외 출장 결과 보고서",
        "출장자: 연구교수 신태오, 박사과정 구슬아",
        "기간: 2026. 9. 14. ~ 9. 19. (5박 6일)   출장지: 일본 교토대학교",
        "신태오 교수는 학회 첫날 구두 발표를 하였으며,",
        "구슬아 학생은 포스터 세션에 참여하였다.",
        "문의: 연구지원팀 (내선 4127, research-support@example.ac.kr)",
        "항공권 예약번호 KE7XQ2LM, 경비 총 2,846,300원",
    ]], "truth": [(0, "name", "신태오"), (0, "name", "구슬아")]},
    {"file": "05_contact_tree_scan.pdf", "scan": -1.5, "pages": [[
        "학생회 비상 연락망 (2026.11 기준)",
        ("직책", "성명", "휴대폰", "이메일"),
        ("회장", "채이안", "010-6203-4419", "ian.chae@example.com"),
        ("부회장", "도민결", "010-9182-0035", "mg.do@example.net"),
        ("총무", "변재희", "010-2764-5180", "jh.byun@example.org"),
    ]], "truth": [(0, "name", n) for n in ("채이안", "도민결", "변재희")]
        + [(0, "phone", p) for p in ("010-6203-4419", "010-9182-0035", "010-2764-5180")]
        + [(0, "email", e) for e in ("ian.chae@example.com", "mg.do@example.net", "jh.byun@example.org")]},
    {"file": "06_meeting_minutes.pdf", "pages": [[
        "제7차 학과 운영위원회 회의록",
        "일시: 2026년 10월 28일(수) 15:00   장소: 본관 204호",
        "참석: 서도윤, 문하린, 백지호 (총 3명)",
        "안건 1. 2027학년도 교과과정 개편안 - 원안 가결",
        "안건 2. 대학원 연구실 배정 - 백지호 위원이 재검토 요청",
        "기록: 문하린",
    ]], "truth": [(0, "name", n) for n in ("서도윤", "문하린", "백지호")]},
    {"file": "07_intern_application_face.pdf", "face": True, "pages": [[
        "하계 현장실습 지원서",
        "성 명 : 남궁민",
        "소속: 경영학과 4학년 (학번 20201733)",
        "연락처: +82-10-5512-0934",
        "이메일: <NamgungMin@Example.COM>",
        "희망 분야: 데이터 분석, 마케팅",
    ]], "truth": [(0, "name", "남궁민"), (0, "student_id", "20201733"), (0, "phone", "+82-10-5512-0934"),
                  (0, "email", "NamgungMin@Example.COM")]},
    {"file": "08_dorm_application_scan.pdf", "scan": 3.0, "pages": [[
        "생활관 입사 신청서",
        "성명  곽서진        학번  20251098",
        "주민등록번호  050613-3187420",
        "본인 연락처  010.4821.7730",
        "보호자 성명  곽태식    보호자 연락처  010-7703-2251",
        "희망 호실: 2인실 (B동)",
    ]], "truth": [(0, "name", "곽서진"), (0, "name", "곽태식"), (0, "student_id", "20251098"),
                  (0, "rrn", "050613-3187420"), (0, "phone", "010.4821.7730"), (0, "phone", "010-7703-2251")]},
    {"file": "09_recommendation_letter.pdf", "pages": [
        [
            "추 천 서",
            "피추천인: 윤가온 (생명과학과, 학번 2021-10465)",
            "본인은 지난 2년간 윤가온 학생의 학부연구생 지도를 맡았습니다.",
            "윤가온 학생은 실험 설계 능력이 뛰어나고 성실합니다.",
        ],
        [
            "위 학생을 대학원 과정에 적극 추천합니다.",
            "추천인: 생명과학과 교수 엄도현",
            "연락처: dohyun.eom@example.ac.kr, 02-880-4471",
        ],
    ], "truth": [(0, "name", "윤가온"), (0, "student_id", "2021-10465"), (1, "name", "엄도현"),
                 (1, "email", "dohyun.eom@example.ac.kr"), (1, "phone", "02-880-4471")]},
    {"file": "10_official_notice_scan.pdf", "scan": 2.5, "pages": [[
        "공 문",
        "문서번호: 학사지원팀-2026-1187   시행일자: 2026. 11. 10.",
        "수신: 각 학과 사무실",
        "제목: 2027학년도 1학기 수강신청 일정 안내",
        "1. 수강신청 기간: 2027. 2. 3.(화) 10:00 ~ 2. 6.(금) 17:00",
        "2. 문의: 학사지원팀 내선 2214",
        "3. 등록금 납부 계좌: 우리은행 1005-803-112233",
        "사업자등록번호 123-45-67890",
    ]], "truth": []},
    {"file": "11_consent_form.pdf", "pages": [[
        "개인정보 수집·이용 동의서",
        "수집 항목: 성명, 학번, 휴대전화 번호, 이메일 주소",
        "보유 기간: 졸업 후 5년",
        "위 내용에 동의합니다.   2026년 11월 3일",
        "동의자: 진하율 (학번 20240877)  연락처 01039271456",
    ]], "truth": [(0, "name", "진하율"), (0, "student_id", "20240877"), (0, "phone", "01039271456")]},
]


def _draw(path: Path, pages: list[list[Row]], photo: Path | None) -> None:
    if FONT not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(FONT, str(FONT_FILE)))
    c = canvas.Canvas(str(path), pagesize=A4)
    for i, rows in enumerate(pages):
        if photo and i == 0:
            x, top, side = PHOTO
            c.drawImage(str(photo), x, A4[1] - top - side, side, side)
        c.setFont(FONT, 12)
        y = A4[1] - 80
        for row in rows:
            for j, cell in enumerate((row,) if isinstance(row, str) else row):
                c.drawString(60 + j * COL_W, y, cell)
            y -= 28
        c.showPage()
    c.save()


def _text_boxes(path: Path, truth: list[tuple[int, str, str]]) -> list[dict]:
    pages = read_pdf(path)
    out = []
    for page, kind, value in truth:
        text, boxes, start = pages[page].text, [], pages[page].text.find(value)
        while start >= 0:
            b = pages[page].bbox_of(start, start + len(value))
            boxes.append([b.x0, b.y0, b.x1, b.y1])
            start = text.find(value, start + 1)
        assert boxes, f"{path.name}: 정답 값을 글자에서 못 찾음"
        out.append({"file": path.name, "page": page, "kind": kind, "value": value, "boxes": boxes})
    return out


def _rotate_box(m: np.ndarray, b: list[float]) -> list[float]:
    """pt 상자를 px로 바꿔 회전 행렬 m을 적용한 뒤 외접 상자를 다시 pt로."""
    s = DPI / 72
    pts = np.array([[x * s, y * s, 1] for x in (b[0], b[2]) for y in (b[1], b[3])]) @ m.T
    return [*(pts.min(axis=0) / s), *(pts.max(axis=0) / s)]


def _scan(text_pdf: Path, dst: Path, deg: float, entries: list[dict], seed: int) -> None:
    """글자 PDF → 300dpi 그레이 이미지 → deg도 회전 → 가우스 노이즈 → JPEG 이미지 PDF. entries 상자도 회전."""
    rng = np.random.default_rng(seed)
    images = []
    for i in range(len(read_pdf(text_pdf))):
        gray = cv2.cvtColor(render_page(text_pdf, i, DPI), cv2.COLOR_BGR2GRAY)
        h, w = gray.shape
        m = cv2.getRotationMatrix2D((w / 2, h / 2), deg, 1.0)
        gray = cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_LINEAR, borderValue=255)
        gray = np.clip(gray + rng.normal(0, 8, gray.shape), 0, 255).astype(np.uint8)
        images.append(Image.fromarray(gray))
        for e in entries:
            if e["page"] == i:
                e["boxes"] = [_rotate_box(m, b) for b in e["boxes"]]
    images[0].save(dst, "PDF", resolution=DPI, save_all=True, append_images=images[1:], quality=40)


def make(out: Path, docs: list[dict], private_out: Path | None = None) -> None:
    """docs를 out(얼굴 문서는 private_out)에 만들고 각 폴더에 truth.json을 쓴다. 얼굴 이미지가 없으면 얼굴 문서는 건너뛴다."""
    faces = sorted(FACES.glob("*.*"))
    truth: dict[Path, list[dict]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for n, d in enumerate(docs):
            if d.get("face") and not (faces and private_out):
                continue
            folder = private_out if d.get("face") else out
            folder.mkdir(parents=True, exist_ok=True)
            photo = faces[n % len(faces)] if d.get("face") else None
            text_pdf = Path(tmp) / d["file"] if "scan" in d else folder / d["file"]
            _draw(text_pdf, d["pages"], photo)
            entries = _text_boxes(text_pdf, d["truth"])
            if photo:
                x, top, side = PHOTO
                entries.append({"file": d["file"], "page": 0, "kind": "face", "value": "", "boxes": [[x, top, x + side, top + side]]})
            if "scan" in d:
                _scan(text_pdf, folder / d["file"], d["scan"], entries, seed=n)
            truth.setdefault(folder, []).extend(entries)
    for folder, entries in truth.items():
        (folder / "truth.json").write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    make(OUT, DOCS, PRIVATE_OUT)
    print(OUT, PRIVATE_OUT)
