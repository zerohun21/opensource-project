"""NOTICE.md 맨 아래 'Python 패키지 전체 목록' 구간을 pip-licenses 결과로 새로 쓴다. GPL·AGPL(LGPL 제외)이 있으면 exit 1.

실행(Docker 안): docker compose run --rm -v ./NOTICE.md:/app/NOTICE.md app python scripts/gen_notice.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

NOTICE = Path(__file__).resolve().parent.parent / "NOTICE.md"
HEADING = "## Python 패키지 전체 목록 (pip-licenses 자동 생성)"
# LGPL(Lesser)은 허용, GPL·AGPL은 금지
FORBIDDEN = re.compile(r"(?<![L\w])A?GPL|GNU (Affero )?General Public License", re.I)


def forbidden_rows(table: str) -> list[str]:
    return [line for line in table.splitlines()[2:] if FORBIDDEN.search(line)]


def main() -> int:
    table = subprocess.run(
        ["pip-licenses", "--format=markdown", "--order=license"], check=True, capture_output=True, text=True
    ).stdout.strip()
    bad = forbidden_rows(table)
    for line in bad:
        print("금지 라이선스:", line, file=sys.stderr)
    print(f"패키지 {len(table.splitlines()) - 2}개, GPL/AGPL {len(bad)}건")
    if bad:
        return 1

    text = NOTICE.read_text(encoding="utf-8")
    head = text.split(HEADING)[0].rstrip()
    NOTICE.write_text(f"{head}\n\n{HEADING}\n\n{table}\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    assert forbidden_rows("h\n-\n| a | GPLv3 |\n| b | GNU Affero General Public License v3 |\n| c | LGPL-3.0 |\n| d | GNU Lesser General Public License v2 |\n| e | MIT |") == [
        "| a | GPLv3 |",
        "| b | GNU Affero General Public License v3 |",
    ]
    sys.exit(main())
