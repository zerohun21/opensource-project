from pathlib import Path

from core.models import Kind
from samples.make_eval_set import DOCS, make
from scripts.evaluate import evaluate, to_markdown


def test_evaluate_one_doc(tmp_path: Path) -> None:
    make(tmp_path, DOCS[:1])
    r = evaluate(tmp_path)
    assert r.docs == 1
    for k in (Kind.NAME, Kind.STUDENT_ID, Kind.RRN, Kind.PHONE, Kind.EMAIL):
        assert 0 <= r.recall(k) <= 1
    assert "재현율" in to_markdown(r, [])
