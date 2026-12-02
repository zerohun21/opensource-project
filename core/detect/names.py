"""2단계 찾기: 항목 이름·표 열·목록·호칭 문맥과 Kiwi 형태소 분석으로 사람 이름 후보를 찾는다."""

import re

from kiwipiepy import Kiwi

from core.detect.table import HEADER_WORDS, column_cells
from core.models import BBox, Candidate, Kind, Page

_KIWI = Kiwi()  # 생성 비용이 커서 모듈에서 한 번만
_LABEL_WORDS = HEADER_WORDS
# 호칭 앞에 자주 오는 이름 아닌 말
_NOT_NAME = _LABEL_WORDS | {"담당", "지도", "전임", "명예", "객원", "겸임", "초빙", "교수", "조교", "선생", "고객", "회원", "학생", "여러분"}
_HANGUL_2_4 = re.compile(r"[가-힣]{2,4}")
_NAME = r"([가-힣]{2,4})(?![가-힣])"
# 항목 이름: 성명·이름·작성자·담당자(콜론 선택), 또는 동의자·신청자·보호자처럼 '…자:'(콜론 필수)
# 값: 한글 2~4자. OCR이 음절을 띄우는 경우('탁 유나')를 위해 1~2자 조각들을 공백 1칸 사이로 잇는다(3자 이상 조각은 낱말로 본다)
_LABEL = re.compile(r"(?:(?:성명|이름|작성자|담당자)\s*:?|(?<![가-힣])([가-힣]{1,3}자)\s*:)\s*"
                    r"([가-힣]{1,2}(?: [가-힣]{1,2}){1,3}|[가-힣]{2,4})(?![가-힣:])")
_NOT_LABEL = {"일자", "문자", "숫자", "글자", "액자", "남자", "여자", "부자", "환자"}  # '…자'지만 사람 항목이 아님
_LIST = re.compile(r"(?:참석자|참석|작성|담당)\s*:\s*([가-힣]{2,4}(?:\s*,\s*[가-힣]{2,4})*)(?![가-힣:])")
_TITLE = re.compile(r"(?<![가-힣])([가-힣]{2,4})(?:\s(?:조교|교수|선생|씨)|\s?님)")
_TABLE_HEADERS = {"이름", "성명"}
_PLACE_SUFFIX = ("관", "실", "번호")  # '동'은 홍길동 같은 이름과 겹쳐 뺐다
# 기관·지명 접미사: Kiwi가 '서울시'처럼 한 덩어리 NNP로 보거나 '한국'+'대학교'처럼 나눈다
_ORG_SUFFIX = ("대학교", "대학", "학과", "센터", "시청", "구청", "군청", "도청", "병원", "재단", "협회", "학회",
               "연구소", "연구원", "공사", "은행")
_REGION_SUFFIX = ("시", "구", "군")  # 3자 이상일 때만('김민구' 같은 이름은 Kiwi가 나눠서 여기 오지 않는다)


def _noun_with_particle(word: str) -> bool:
    """'신청은'처럼 일반 명사 + 은·는·이·가·을·를 인가(호칭 앞 오탐 방지)."""
    toks = _KIWI.tokenize(word)
    return len(toks) == 2 and toks[0].tag == "NNG" and toks[1].tag in ("JX", "JKS", "JKO")


def _spans(page: Page) -> list[tuple[int, int, float, str]]:
    """문맥 규칙으로 찾은 (시작, 끝, score, source). 우선순위 순."""
    text = page.text
    out = []
    for m in _LABEL.finditer(text):
        if m.group(1) in _NOT_LABEL:
            continue
        pieces, total = [], 0
        for piece in m.group(2).split(" "):  # 합친 길이 4자를 넘는 꼬리 조각은 버린다
            if total + len(piece) > 4:
                break
            pieces.append(piece)
            total += len(piece)
        if total >= 2 and not any(p in _NOT_NAME for p in pieces):
            # ponytail: '김 가상 외'처럼 뒤에 1자 낱말이 붙으면 같이 잡힌다. 오탐이 보이면 Kiwi로 꼬리 검사
            out.append((m.start(2), m.start(2) + len(" ".join(pieces)), 0.9, "label"))
    for m in _LIST.finditer(text):
        out += [(m.start(1) + n.start(1), m.start(1) + n.end(1), 0.8, "list") for n in re.finditer(_NAME, m.group(1))]
    out += [(*m.span(1), 0.7, "title") for m in _TITLE.finditer(text) if not _noun_with_particle(m.group(1))]
    return [s for s in out if text[s[0]:s[1]] not in _NOT_NAME]


def find(page: Page) -> list[Candidate]:
    found: list[tuple[BBox, float, str]] = []
    for s, e, score, src in _spans(page):
        if box := page.bbox_of(s, e):
            found.append((box, score, src))
    for w in column_cells(page, _TABLE_HEADERS):
        if _HANGUL_2_4.fullmatch(w.text) and w.text not in _NOT_NAME:
            found.append((w.bbox, 0.8, "table"))
    toks = _KIWI.tokenize(page.text)
    for i, t in enumerate(toks):
        f, end = t.form, t.start + t.len
        nxt = toks[i + 1] if i + 1 < len(toks) and toks[i + 1].start == end else None  # 붙어 있는 다음 형태소
        if (t.tag != "NNP" or not _HANGUL_2_4.fullmatch(f) or f in _NOT_NAME or f.endswith(_PLACE_SUFFIX + _ORG_SUFFIX)
                or (len(f) >= 3 and f.endswith(_REGION_SUFFIX)) or (nxt and nxt.form.startswith(_ORG_SUFFIX))):
            continue
        if box := page.bbox_of(t.start, end):
            found.append((box, 0.4, "kiwi"))
    # 같은 자리는 점수 높은 근거 하나만
    out: list[Candidate] = []
    for box, score, src in sorted(found, key=lambda f: -f[1]):
        if not any(box.intersects(c.bbox) for c in out):
            out.append(Candidate(page.index, Kind.NAME, box, score, src))
    return out
