FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTEST_ADDOPTS="-p no:cacheprovider"

# Tesseract + 한국어 데이터. 런타임 다운로드가 없도록 빌드 때 모두 설치한다
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-kor \
    && rm -rf /var/lib/apt/lists/*

# 한글 대체 폰트: 글꼴을 내장하지 않은 PDF(CID 등)를 pdfium이 렌더할 때 쓴다. 없으면 한글이 이미지에서 사라진다
COPY fonts/NotoSansKR-Variable.ttf /usr/share/fonts/truetype/noto/

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 코드·모델(models/)·폰트·pdf.js(app/static/)를 이미지에 포함. 파일은 root 소유(앱 사용자는 읽기만)
COPY . .
RUN useradd --create-home --uid 10001 app && mkdir -p /app/outputs && chown app /app/outputs
USER app

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
