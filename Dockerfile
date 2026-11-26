FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_DB=/app/data/app.sqlite \
    CHECKPOINT_DB=/app/data/memory.sqlite \
    TABLES_DB=/app/data/tables.sqlite \
    UPLOAD_DIR=/app/data/uploads \
    KB_CHROMA_DIR=/app/data/chroma_kb \
    HF_HOME=/app/data/.cache/huggingface \
    OPENTHAI_OCR_THREADS=2 \
    OMP_NUM_THREADS=2 \
    MKL_NUM_THREADS=2 \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PYTHONIOENCODING=utf-8 \
    TZ=Asia/Bangkok

# เพิ่ม gosu สำหรับสลับสิทธิ์อัตโนมัติตอนเปิดคอนเทนเนอร์ (แก้ Permission denied บน Linux/Windows 100%)
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-tha \
    tesseract-ocr-eng \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    tzdata \
    ca-certificates \
    curl \
    gosu \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --upgrade pip && \
    pip install torch --index-url https://download.pytorch.org/whl/cpu && \
    pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt

RUN useradd -m -u 1000 appuser && \
    mkdir -p /app/builtin_models /app/data/.cache/huggingface /app/data/uploads /app/data/avatars /app/data/models && \
    chown -R appuser:appuser /app

COPY --chown=appuser:appuser . .

# เก็บโมเดล OpenThai 2.1 ไว้ใน /app/builtin_models แบบ Offline
RUN if [ -d /app/data/models/OpenThai2.1-OCR-Text ] && [ -n "$(ls -A /app/data/models/OpenThai2.1-OCR-Text 2>/dev/null)" ]; then \
        cp -r /app/data/models/OpenThai2.1-OCR-Text /app/builtin_models/; \
    else \
        python -c "from huggingface_hub import snapshot_download; snapshot_download(repo_id='iapp/OpenThai2.1-OCR-Text-20261118', local_dir='/app/builtin_models/OpenThai2.1-OCR-Text')"; \
    fi && \
    chown -R appuser:appuser /app/builtin_models /app/data

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8080/health || curl -fsS http://127.0.0.1:8080/web/branding || exit 1

# เริ่มต้นเตรียมโฟลเดอร์ + ก๊อปปี้โมเดล Offline + แก้สิทธิ์ /app/data ให้ appuser อัตโนมัติ แล้วรัน uvicorn ในสิทธิ์ appuser
CMD ["sh", "-c", "\
  mkdir -p /app/data/models /app/data/uploads /app/data/avatars /app/data/.cache/huggingface && \
  if [ ! -d /app/data/models/OpenThai2.1-OCR-Text ] || [ -z \"$(ls -A /app/data/models/OpenThai2.1-OCR-Text 2>/dev/null)\" ]; then \
    cp -r /app/builtin_models/OpenThai2.1-OCR-Text /app/data/models/; \
  fi && \
  chown -R appuser:appuser /app/data && \
  exec gosu appuser uvicorn api:app --host 0.0.0.0 --port 8080 --proxy-headers --forwarded-allow-ips '*'\
"]
