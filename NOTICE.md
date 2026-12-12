# NOTICE

MaskMyInfo는 아래 오픈소스를 사용한다. (초안 — 의존성 확정 후 `pip-licenses`로 대조)

| # | 이름 | 역할 | 라이선스 |
|---|---|---|---|
| 1 | pypdfium2 | PDF 글자·좌표 추출, 페이지 이미지화 | Apache-2.0 / BSD-3-Clause |
| 2 | pypdf | 결과 PDF 조립 | BSD-3-Clause |
| 3 | ReportLab | 투명 글자 복원, 보고서 PDF 생성 | BSD-3-Clause |
| 4 | Pillow | 이미지 처리·변환 | MIT-CMU (HPND) |
| 5 | Tesseract OCR | 스캔본 글자 인식 엔진 | Apache-2.0 |
| 6 | pytesseract | Tesseract 파이썬 래퍼 | Apache-2.0 |
| 7 | kiwipiepy | 한국어 형태소 분석(이름 탐지) | Apache-2.0 |
| 8 | Noto Sans KR | 보고서 폰트·Docker 한글 렌더링 대체 폰트 (`fonts/NotoSansKR-Variable.ttf`, google/fonts `ofl/notosanskr` 가변 TTF, 라이선스 전문 `fonts/OFL.txt`) | SIL OFL-1.1 |
| 9 | opencv-python-headless | 이미지 전처리, 영역 칠하기, 얼굴 탐지 실행 | Apache-2.0 (패키징 스크립트 MIT) |
| 10 | YuNet 모델 | 얼굴 탐지 모델 | MIT |
| 11 | FastAPI | 웹 서버 | MIT |
| 12 | Uvicorn | ASGI 서버 | BSD-3-Clause |
| 13 | pdf.js (pdfjs-dist 6.4.299, `app/static/pdfjs/`에 동봉) | 브라우저 PDF 미리보기. cmaps(Adobe, BSD-3)·standard_fonts Foxit(BSD-3) 포함, Liberation 글꼴은 GPL이라 제외 | Apache-2.0 |
| 14 | Docker | 실행 환경 | Apache-2.0 |
| 15 | pip-licenses | 의존성 라이선스 점검 | MIT |

## FFmpeg (OpenCV 포함 구성요소)
`opencv-python-headless` 패키지에는 FFmpeg이 포함되어 있으며, FFmpeg은 **LGPL-2.1** 라이선스를 따른다. MaskMyInfo는 FFmpeg을 수정하지 않고 **원본 그대로 동적 링크로 사용**한다.

## Docker 이미지에 포함되는 시스템 패키지 (pip-licenses 점검 대상 밖, 수동 관리)
| 이름 | 역할 | 라이선스 |
|---|---|---|
| tesseract-ocr, tesseract-ocr-kor | OCR 엔진·한국어 학습 데이터 | Apache-2.0 |
| Leptonica (tesseract 의존) | 이미지 처리 라이브러리 | BSD-2-Clause 계열 (Leptonica License) |
| python:3.12-slim (Debian) | 기반 이미지 | 각 패키지 라이선스 (Debian) |

## Python 패키지 전체 목록 (pip-licenses 자동 생성)

| Name                   | Version    | License                                            |
|------------------------|------------|----------------------------------------------------|
| opencv-python-headless | 5.0.0.93   | Apache Software License                            |
| pytesseract            | 0.3.13     | Apache Software License                            |
| uvloop                 | 0.23.0     | Apache Software License; MIT License               |
| kiwipiepy              | 0.24.1     | Apache-2.0                                         |
| kiwipiepy_model        | 0.24.0     | Apache-2.0                                         |
| opentelemetry-api      | 1.45.2     | Apache-2.0                                         |
| packaging              | 26.3       | Apache-2.0 OR BSD-2-Clause                         |
| httpx                  | 0.28.1     | BSD License                                        |
| reportlab              | 5.1.0      | BSD License                                        |
| Pygments               | 2.21.0     | BSD-2-Clause                                       |
| click                  | 8.5.1      | BSD-3-Clause                                       |
| httpcore               | 1.0.9      | BSD-3-Clause                                       |
| idna                   | 3.20       | BSD-3-Clause                                       |
| pypdf                  | 7.0.1      | BSD-3-Clause                                       |
| python-dotenv          | 1.2.4      | BSD-3-Clause                                       |
| starlette              | 1.10.0     | BSD-3-Clause                                       |
| uvicorn                | 0.54.0     | BSD-3-Clause                                       |
| websockets             | 17.4       | BSD-3-Clause                                       |
| numpy                  | 2.5.4      | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| pypdfium2              | 5.15.2     | BSD-3-Clause, Apache-2.0, dependency licenses      |
| annotated-doc          | 0.0.6      | MIT                                                |
| annotated-types        | 0.8.0      | MIT                                                |
| anyio                  | 4.16.0     | MIT                                                |
| charset-normalizer     | 3.5.2      | MIT                                                |
| fastapi                | 0.162.5    | MIT                                                |
| httptools              | 0.9.0      | MIT                                                |
| iniconfig              | 2.3.1      | MIT                                                |
| pydantic               | 2.14.3     | MIT                                                |
| pydantic_core          | 2.50.4     | MIT                                                |
| pytest                 | 9.2.0      | MIT                                                |
| typing-inspection      | 0.4.5      | MIT                                                |
| PyYAML                 | 6.0.3      | MIT License                                        |
| h11                    | 0.16.0     | MIT License                                        |
| pluggy                 | 1.7.0      | MIT License                                        |
| watchfiles             | 1.3.0      | MIT License                                        |
| pillow                 | 13.0.0     | MIT-CMU                                            |
| tqdm                   | 4.70.1     | MPL-2.0 AND MIT                                    |
| certifi                | 2026.10.23 | Mozilla Public License 2.0 (MPL 2.0)               |
| typing_extensions      | 4.16.0     | PSF-2.0                                            |
