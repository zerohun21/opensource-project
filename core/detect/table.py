"""2단계 찾기 공용: 표 머리글 아래 같은 열의 칸(단어)을 고른다. 이름·학번 탐지가 함께 쓴다."""

from core.models import BBox, Page, Word

# 표 머리글·양식 항목으로 쓰이는 단어(이름이 아님)
HEADER_WORDS = {
    "성명", "이름", "작성자", "담당자", "학번", "주민등록번호", "전화번호", "이메일",
    "연락처", "비고", "학과", "소속", "번호", "주소", "날짜", "일자", "직위", "직급", "학년", "구분", "서명",
}


def _same_line(a: BBox, b: BBox) -> bool:
    return a.y0 < b.y1 and b.y0 < a.y1


def _below(header: BBox, b: BBox) -> bool:
    """b가 header와 x 범위가 겹치고 그보다 아래 있는가."""
    return header.x0 < b.x1 and b.x0 < header.x1 and b.y0 >= header.y1


def column_cells(page: Page, headers: set[str]) -> list[Word]:
    """headers 머리글 아래 칸 중, 같은 줄 다른 열(다른 머리글 아래)에도 칸이 있는 행의 것만.

    머리글 줄에 다른 머리글 단어가 없으면 표가 아닌 양식 줄('이름 박샘플')로 본다.
    """
    # ponytail: 쪽 단어 수 n에 대해 O(n²)씩 돈다. 큰 표에서 느리면 줄 단위로 묶어 계산
    out: list[Word] = []
    for h in page.words:
        if h.text.rstrip(":") not in headers:
            continue
        others = [w.bbox for w in page.words
                  if w is not h and _same_line(w.bbox, h.bbox) and w.text.rstrip(":") in HEADER_WORDS]
        if not others:
            continue
        for w in page.words:
            if _below(h.bbox, w.bbox) and any(
                    v is not w and _same_line(v.bbox, w.bbox) and any(_below(o, v.bbox) for o in others)
                    for v in page.words):
                out.append(w)
    return out
