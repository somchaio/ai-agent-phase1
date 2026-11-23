FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/app/data/.cache/huggingface \
    OPENTHAI_OCR_THREADS=2 \
    OMP_NUM_THREADS=2 \
    MKL_NUM_THREADS=2 \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PYTHONIOENCODING=utf-8 \
    TZ=Asia/Bangkok

# ติดตั้ง Tesseract OCR (ไทย/อังกฤษ) และไลบรารีระบบสำหรับ ONNX / OpenCV / PyMuPDF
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
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# ติดตั้ง torch รุ่น CPU-only และแพ็กเกจทั้งหมด (บังคับ CPU wheel index กันดึงรุ่น GPU มาทับ)
COPY requirements.txt .
RUN pip install --upgrade pip && \
    pip install torch --index-url https://download.pytorch.org/whl/cpu && \
    pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt

# สร้างผู้ใช้ non-root (UID 1000) และโครงสร้างโฟลเดอร์
RUN useradd -m -u 1000 appuser && \
    mkdir -p /app/builtin_models /app/data/.cache/huggingface /app/data/uploads /app/data/avatars /app/data/models && \
    chown -R appuser:appuser /app

# คัดลอกโค้ดและโมเดลที่เปิดผ่าน .dockerignore เข้ามา
COPY --chown=appuser:appuser . .

# เก็บโมเดล OpenThai ไว้ที่ /app/builtin_models (นอก Volume /app/data)
# หากเครื่องที่สั่ง Build มีไฟล์อยู่แล้วจะก๊อปปี้ทันทีแบบ Offline หากไม่มีจะดึงจาก HuggingFace ให้
RUN if [ -d /app/data/models/OpenThai2.1-OCR-Text ] && [ -n "$(ls -A /app/data/models/OpenThai2.1-OCR-Text 2>/dev/null)" ]; then \
        cp -r /app/data/models/OpenThai2.1-OCR-Text /app/builtin_models/; \
    else \
        python -c "from huggingface_hub import snapshot_download; snapshot_download(repo_id='iapp/OpenThai2.1-OCR-Text-20261118', local_dir='/app/builtin_models/OpenThai2.1-OCR-Text')"; \
    fi && \
    chown -R appuser:appuser /app/builtin_models /app/data

USER appuser

EXPOSE 8000

# เช็ก /health ก่อน หากไม่มีจะ Fallback ไปเช็ก /web/branding อัตโนมัติ
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8000/health || curl -fsS http://127.0.0.1:8000/web/branding || exit 1

# ตอนเปิดคอนเทนเนอร์: หาก Volume /app/data ของผู้ใช้ยังไม่มีโมเดล OpenThai จะก๊อปปี้จาก builtin_models ไปวางให้ทันทีแบบ Offline
CMD ["sh", "-c", "mkdir -p /app/data/models /app/data/uploads /app/data/avatars /app/data/.cache/huggingface && if [ ! -d /app/data/models/OpenThai2.1-OCR-Text ] || [ -z \"$(ls -A /app/data/models/OpenThai2.1-OCR-Text 2>/dev/null)\" ]; then cp -r /app/builtin_models/OpenThai2.1-OCR-Text /app/data/models/; fi && exec uvicorn api:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips '*'"]
