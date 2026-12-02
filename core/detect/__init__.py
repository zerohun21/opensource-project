"""2단계 찾기: 개인정보 6종 후보 탐지 모듈 묶음."""

from pathlib import Path

from core.detect import names, patterns, student_id
from core.models import Candidate, Page


def detect_text(pages: list[Page]) -> list[Candidate]:
    """글자 기반 5종(이름·학번·주민번호·전화·이메일) 후보를 모은다."""
    return [c for p in pages for mod in (patterns, names, student_id) for c in mod.find(p)]


def detect_all(path: Path, pages: list[Page], dpi: int = 300) -> list[Candidate]:
    """글자 5종 + 쪽마다 렌더한 이미지의 얼굴 후보."""
    from core.detect.faces import detect_faces
    from core.reader import render_page

    # ponytail: 스캔본 쪽은 reader OCR 때 한 번, 여기서 한 번 더 렌더한다. 느리면 이미지를 넘겨받게 바꾼다
    faces = [c for p in pages for c in detect_faces(render_page(path, p.index, dpi), p.index, dpi)]
    return detect_text(pages) + faces
