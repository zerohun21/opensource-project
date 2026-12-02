"""2단계 찾기: 정규식으로 주민등록번호·전화번호·이메일 후보를 찾는다."""

import re

from core.models import Candidate, Kind, Page

_RULES: list[tuple[Kind, re.Pattern[str]]] = [
    # 생년월일(YYMMDD) + 뒷자리 첫 글자 1~4, 하이픈 선택
    (Kind.RRN, re.compile(r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])-?[1-4]\d{6}(?!\d)")),
    # 국제번호: +82 10-1234-5678, +82-2-123-4567 (앞 0은 있어도 없어도)
    (Kind.PHONE, re.compile(r"\+82[-. ]?0?(?:1[016789]|2|[3-6][1-5])[-. ]?\d{3,4}[-. ]?\d{4}(?!\d)")),
    (Kind.PHONE, re.compile(r"(?<!\d)01[016789][-. ]?\d{3,4}[-. ]?\d{4}(?!\d)")),
    # 지역번호: 02, 031~064. 구분자는 - . ) 또는 공백 한 칸
    (Kind.PHONE, re.compile(r"(?<!\d)0(?:2|[3-6][1-5])[-.) ]?\d{3,4}[-. ]?\d{4}(?!\d)")),
    (Kind.EMAIL, re.compile(r"([\w.+-]+)@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")),
]
# 기관·역할 대표 계정: 개인정보일 가능성이 낮아 점수만 낮춘다(사용자가 3단계에서 판단)
_ROLE_MAIL = {"info", "admin", "office", "help", "contact", "support", "webmaster", "postmaster",
              "noreply", "no-reply", "master", "service", "sales", "privacy", "root", "team", "hr"}


def find(page: Page) -> list[Candidate]:
    text = page.text
    out: list[Candidate] = []
    taken: list[tuple[int, int]] = []
    for kind, rx in _RULES:
        for m in rx.finditer(text):
            s, e = m.span()
            if any(s < te and ts < e for ts, te in taken):  # +82 번호 안의 국내 번호 중복 방지
                continue
            score = 0.3 if kind == Kind.EMAIL and m.group(1).lower() in _ROLE_MAIL else 1.0
            if box := page.bbox_of(s, e):
                out.append(Candidate(page.index, kind, box, score, "regex"))
                taken.append((s, e))
    return out
