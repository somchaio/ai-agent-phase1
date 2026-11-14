FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/app/data/.cache/huggingface \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PYTHONIOENCODING=utf-8 \
    TZ=Asia/Bangkok

# ติดตั้ง Tesseract OCR พร้อมชุดภาษาไทยและอังกฤษ
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-tha \
    tesseract-ocr-eng \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# ติดตั้ง dependency ก่อน copy โค้ด เพื่อให้ Docker cache layer นี้ไว้
# torch เวอร์ชัน CPU เล็กกว่าเวอร์ชันปกติหลาย GB
COPY requirements.txt .
RUN pip install --upgrade pip && \
    pip install torch --index-url https://download.pytorch.org/whl/cpu && \
    pip install -r requirements.txt

# สร้างผู้ใช้ non-root (UID 1000 ตรงกับผู้ใช้หลักบน Ubuntu) และโฟลเดอร์เก็บข้อมูล
RUN useradd -m -u 1000 appuser && \
    mkdir -p /app/data/.cache/huggingface && \
    chown -R appuser:appuser /app

# คัดลอกโค้ดพร้อมกำหนดสิทธิ์ให้ appuser ทันทีโดยไม่สร้าง layer ซ้ำ
COPY --chown=appuser:appuser . .

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8000/health || exit 1

CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
