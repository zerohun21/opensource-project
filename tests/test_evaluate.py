import shutil
from pathlib import Path

import pytest

from core.models import BBox, Candidate, Kind
from samples.make_eval_set import DOCS, make
from samples.make_holdout_set import DOCS as HOLDOUT_DOCS
from samples.make_holdout_set import make as make_holdout
from scripts.evaluate import Truth, _covered, evaluate, to_markdown


def test_evaluate_one_doc(tmp_path: Path) -> None:
    make(tmp_path, DOCS[:1])
    r = evaluate(tmp_path)
    assert r.docs == 1
    for k in (Kind.NAME, Kind.STUDENT_ID, Kind.RRN, Kind.PHONE, Kind.EMAIL):
        assert 0 <= r.recall(k) <= 1
    assert "재현율" in to_markdown(r, [])


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract 없음")
def test_holdout_scan_goes_through_ocr(tmp_path: Path) -> None:
    """스캔본은 글자 레이어가 없으므로 OCR로 읽고, 정답은 세트가 준 상자로 센다."""
    scan = next(d for d in HOLDOUT_DOCS if "scan" in d and d["truth"])
    make_holdout(tmp_path, [scan])
    r = evaluate(tmp_path)
    assert r.docs == 1
    assert sum(r.scan_truth.values()) == sum(r.n_truth.values()) == len(scan["truth"])
    assert sum(r.scan_tp.values()) > 0  # OCR 경로가 실제로 글자를 읽었다


def test_exact_match_needs_full_width() -> None:
    """이름 3글자 중 뒤 2글자만 덮으면 겹침으로는 찾음이지만 정확 일치는 아니다(성이 남는다)."""
    t = Truth("a.pdf", 0, Kind.NAME, BBox(0, 0, 30, 10))
    part = Candidate(0, Kind.NAME, BBox(10, 0, 30, 10))
    assert not _covered(t, [part])
    assert _covered(t, [part, Candidate(0, Kind.NAME, BBox(0, 0, 11, 10))])  # 쪼개진 후보 둘이 합쳐 덮음
    assert not _covered(t, [part, Candidate(0, Kind.PHONE, BBox(0, 0, 11, 10))])  # 다른 종류는 안 셈
