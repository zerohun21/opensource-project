"""2단계 찾기: '학번' 항목 문맥·표 열 위치로 학번 후보를 찾는다(숫자만으로는 찾지 않는다)."""

import re

from core.detect.table import column_cells
from core.models import Candidate, Kind, Page

# 8~10자리, 또는 '2026-12345'처럼 하이픈 형식(문맥이 있을 때만 쓰므로 문서번호와 헷갈리지 않는다)
_ID = r"\d{4}-\d{4,6}|\d{8,10}"
_LABEL = re.compile(rf"학번\s*:?\s*({_ID})(?![\d-])")
_ID_WORD = re.compile(_ID)


def find(page: Page) -> list[Candidate]:
    out: list[Candidate] = []
    for m in _LABEL.finditer(page.text):
        if box := page.bbox_of(m.start(1), m.end(1)):
            out.append(Candidate(page.index, Kind.STUDENT_ID, box, 0.9, "label"))
    for w in column_cells(page, {"학번"}):
        if _ID_WORD.fullmatch(w.text):
            out.append(Candidate(page.index, Kind.STUDENT_ID, w.bbox, 0.9, "table"))
    return list(dict.fromkeys(out))
