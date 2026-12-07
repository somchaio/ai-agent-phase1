<a id="top"></a>
# 💻 คู่มือการติดตั้ง ทดสอบใช้งาน และพัฒนาต่อยอดบนเครื่อง PC / Laptop ส่วนตัว

เอกสารฉบับนี้ออกแบบมาสำหรับนักพัฒนา ผู้ที่สนใจศึกษาซอร์สโค้ด หรือผู้ดูแลระบบที่ต้องการนำโปรเจกต์ **AI Agent (Multi-Agent RAG, OCR ภาษาไทย, Hybrid Search, Read-Only SQL & Smart Connectors)** ไปติดตั้งรันบนเครื่องคอมพิวเตอร์ส่วนตัว (PC / Laptop) ทั้งเพื่อการทดลองใช้งานจริงและการเขียนโค้ดต่อยอด โดยไม่จำเป็นต้องมีการ์ดจอแยก (NVIDIA GPU)

---
## 📑 สารบัญเอกสาร (Table of Contents)

* [1. ความต้องการของเครื่อง PC / Laptop และคำแนะนำระบบปฏิบัติการ](#sec-1)
* [2. การเตรียมโปรแกรมพื้นฐานก่อนเริ่มติดตั้ง (Prerequisites)](#sec-2)
* [3. ขั้นตอนการติดตั้งโปรเจกต์ทีละขั้น (Git Clone & Virtual Environment)](#sec-3)
* [4. การตั้งค่าไฟล์ `.env` และขอรับ API Key ฟรีสำหรับทดสอบ](#sec-4)
* [5. วิธีเปิดรันระบบและเริ่มต้นทดสอบใช้งานครั้งแร](#sec-5)
* [6. ทางเลือกติดตั้งด่วนด้วย Docker Compose (ไม่ต้องลง Python เอง)](#sec-6)
* [7. แนวทางการพัฒนาต่อยอดสำหรับนักพัฒนา (Developer Workflow)](#sec-7)
* [8. การแก้ไขปัญหาเบื้องต้นที่พบบ่อยบนเครื่อง PC / Laptop](#sec-8)

---

<a id="sec-1"></a>
## 1. ความต้องการของเครื่อง PC / Laptop และคำแนะนำระบบปฏิบัติการ

โปรเจกต์นี้ออกแบบด้วยสถาปัตยกรรม **CPU-Only** จึงสามารถรันบนโน้ตบุ๊กทำงานทั่วไปได้อย่างลื่นไหล:

| รายการ | สเปกขั้นต่ำ (สำหรับทดลองรัน) | สเปกแนะนำ (สำหรับพัฒนาต่อยอด) |
| :--- | :--- | :--- |
| **CPU** | Dual-Core / 2 Cores (64-bit) | **Intel Core i5 / AMD Ryzen 5 (4 Cores ขึ้นไป)** หรือ Apple Silicon (M1–M4) |
| **RAM** | 8 GB | **16 GB** (เผื่อเปิด IDE, Browser และรันโมเดล Local Embedding + OCR พร้อมกัน) |
| **พื้นที่ว่าง (SSD)** | 10 GB | **20 GB ขึ้นไป** (สำหรับเก็บ Virtualenv, แคชโมเดล AI และฐานข้อมูลทดสอบ) |
| **ระบบปฏิบัติการ** | Windows 10/11, Ubuntu Linux, macOS | แนะนำ **Ubuntu บน WSL 2 (สำหรับผู้ใช้ Windows)**, **Ubuntu Desktop** หรือ **macOS** |

> **💡 คำแนะนำสำคัญสำหรับผู้ใช้ Windows 10 / 11:**
> คุณสามารถรันโปรเจกต์นี้ได้ทั้งบน **Windows PowerShell โดยตรง** หรือรันผ่าน **WSL 2 (Ubuntu)** แต่หากต้องการความเร็วในการอ่านเขียนฐานข้อมูล SQLite / ChromaDB สูงสุดและใช้คำสั่งตรงกับเซิร์ฟเวอร์จริง 100% **แนะนำให้ใช้ WSL 2** โดยต้องวางโฟลเดอร์โปรเจกต์ไว้ในพาร์ทิชันของ Linux (เช่น `~/ai-agent-phase1`) **ห้ามวางไว้ใน `/mnt/c/...`** เพื่อป้องกันปัญหาไฟล์ล็อกและความหน่วงข้ามระบบไฟล์

---
<a id="sec-2"></a>
## 2. การเตรียมโปรแกรมพื้นฐานก่อนเริ่มติดตั้ง (Prerequisites)

ก่อนดึงโค้ดมาติดตั้ง ตรวจสอบให้แน่ใจว่าเครื่องของคุณมีโปรแกรมพื้นฐาน 3 รายการนี้พร้อมแล้ว:

### 2.1 ติดตั้ง Git และ Python 3.12
* **บน Ubuntu / Debian / WSL 2:**
  ```bash
  sudo apt update
  sudo apt install -y git curl build-essential sqlite3 python3.12 python3.12-venv python3-pip libgl1 libglib2.0-0
  ```
* **บน macOS (ผ่าน Homebrew):**
  ```bash
  brew install git python@3.12 sqlite
  ```
* **บน Windows (กรณีไม่ใช้ WSL 2):**
  1. ดาวน์โหลดและติดตั้ง **Git for Windows** จาก `https://git-scm.com`
  2. ดาวน์โหลดและติดตั้ง **Python 3.12 (64-bit)** จาก `https://www.python.org/downloads/` *(สำคัญมาก: ต้องติ๊กถูกช่อง **"Add python.exe to PATH"** ตอนติดตั้ง)*

### 2.2 ติดตั้งโปรแกรมเสริม Tesseract OCR ภาษาไทย (ทางเลือกเสริม)
แม้ระบบจะมีเอนจินหลักเป็น **OpenThai 2.1 OCR (ONNX)** ที่ทำงานได้ในตัวอยู่แล้ว แต่การลง Tesseract ไว้ด้วยจะช่วยให้สลับเอนจินเปรียบเทียบและรันชุดทดสอบ OCR ได้ครบทุกโหมด:
* **Ubuntu / WSL 2:**
  ```bash
  sudo apt install -y tesseract-ocr tesseract-ocr-tha tesseract-ocr-eng
  tesseract --list-langs
  ```
* **macOS:** `brew install tesseract tesseract-lang`
* **Windows:** ดาวน์โหลดตัวติดตั้งจากชุด `UB-Mannheim/tesseract` เลือกแพ็กเกจภาษาเพิ่มเติม **Thai** ตอนติดตั้ง แล้วเพิ่มโฟลเดอร์ `C:\Program Files\Tesseract-OCR` เข้าสู่ System PATH   
[⬆️ Back to Top (สารบัญ)](#top)
---
<a id="sec-3"></a>
## 3. ขั้นตอนการติดตั้งโปรเจกต์ทีละขั้น (Git Clone & Virtual Environment)

### 3.1 ดึงซอร์สโค้ดจาก Git Repository (`git clone`)

เปิดโปรแกรม Terminal (หรือ PowerShell) ไปยังโฟลเดอร์ที่ต้องการเก็บโปรเจกต์ แล้วรันคำสั่ง:

```bash
# กรณีรันบน Linux / WSL 2 / macOS แนะนำให้สร้างไว้ใน Home Directory
cd ~

# ดึงโค้ดจาก Git Server (แทนที่ URL ด้วยที่อยู่ Repository จริงของโปรเจกต์)
git clone https://github.com/somchaio/ai-agent-phase1.git

# เข้าสู่โฟลเดอร์โปรเจกต์
cd ai-agent-phase1
```

### 3.2 สร้างและเปิดใช้งาน Python Virtual Environment (`venv`)

การใช้ `venv` ช่วยแยกไลบรารีของโปรเจกต์นี้ออกจาก Python หลักของเครื่อง ป้องกันปัญหาเวอร์ชันแพ็กเกจตีกัน:

* **สำหรับ Linux / WSL 2 / macOS:**
  ```bash
  # 1. สร้างโฟลเดอร์สภาพแวดล้อมจำลองชื่อ venv
  python3.12 -m venv venv

  # 2. เปิดใช้งาน (สังเกตหน้าบรรทัดคำสั่งจะมีคำว่า (venv) ปรากฏขึ้น)
  source venv/bin/activate

  # 3. อัปเดตตัวจัดการแพ็กเกจพื้นฐานให้เป็นรุ่นล่าสุด
  pip install --upgrade pip wheel setuptools
  ```

* **สำหรับ Windows (PowerShell):**
  ```powershell
  # 1. สร้างโฟลเดอร์ venv
  py -3.12 -m venv venv

  # 2. หากเปิดใช้งานครั้งแรกแล้วติดสิทธิ์สคริปต์ ให้รันบรรทัดนี้ก่อน 1 ครั้ง:
  Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser

  # 3. เปิดใช้งาน venv
  .\venv\Scripts\Activate.ps1

  # 4. อัปเดต pip
  python -m pip install --upgrade pip wheel setuptools
  ```
  *(หมายเหตุ: ทุกครั้งที่เปิดหน้าต่าง Terminal ใหม่เพื่อรันหรือพัฒนาโปรเจกต์ อย่าลืมสั่ง Activate `venv` ก่อนเสมอ และหากต้องการออกจาก `venv` ให้พิมพ์คำสั่ง `deactivate`)*

### 3.3 ติดตั้ง PyTorch รุ่น CPU-Only และไลบรารีทั้งหมด

**เทคนิคสำคัญ:** บน Linux / WSL 2 หากสั่ง `pip install -r requirements.txt` ทันที ตัว `pip` อาจไปดึง PyTorch รุ่นติดไดรเวอร์การ์ดจอ CUDA ขนาดกว่า 2.5 GB มาโดยไม่จำเป็น แนะนำให้ติดตั้ง PyTorch รุ่น **CPU-Only** (ขนาดเล็กเพียง ~180 MB) นำร่องก่อน 1 คำสั่งตามนี้ครับ:

```bash
# 1. ติดตั้ง PyTorch รุ่น CPU-Only ประหยัดพื้นที่ดิสก์และแรม
pip install torch --index-url https://download.pytorch.org/whl/cpu

# 2. ติดตั้งไลบรารีทั้งหมดของโปรเจกต์ (FastAPI, LangGraph, ChromaDB, SQLAlchemy, OCR ฯลฯ)
pip install -r requirements.txt
```

### 3.4 ดาวน์โหลดโมเดล OpenThai 2.1 OCR สำหรับอ่านเอกสารสแกนภาษาไทย

หากในโฟลเดอร์ `./data/models/OpenThai2.1-OCR-Text` ยังไม่มีไฟล์โมเดล `.onnx` ให้รันคำสั่งด้านล่างเพื่อดึงโมเดลน้ำหนักเบา (ขนาดรวมเพียง ~6.6 MB) มาเก็บไว้ในเครื่องครั้งเดียวจบ:

```bash
mkdir -p data/models/OpenThai2.1-OCR-Text

python -c "
from huggingface_hub import snapshot_download
snapshot_download(
    repo_id='iapp/OpenThai2.1-OCR-Text-20261118',
    local_dir='./data/models/OpenThai2.1-OCR-Text'
)
"
``` 
[⬆️ Back to Top (สารบัญ)](#top)

---
<a id="sec-4"></a>

## 4. การตั้งค่าไฟล์ `.env` และขอรับ API Key ฟรีสำหรับทดสอบ

โปรเจกต์เก็บค่าตั้งค่าเริ่มต้นและรหัสลับไว้ในไฟล์ `.env` (ซึ่งถูกตั้งค่าใน `.gitignore` ไม่ให้ส่งขึ้น Git เพื่อความปลอดภัย)

### 4.1 สร้างไฟล์ `.env` จากไฟล์ตัวอย่าง
* **Linux / WSL 2 / macOS:**
  ```bash
  cp .env.example .env
  ```
* **Windows PowerShell:**
  ```powershell
  Copy-Item .env.example .env
  ```
  *(หากไม่มีไฟล์ `.env.example` สามารถสร้างไฟล์ข้อความใหม่ชื่อ `.env` ที่รากของโปรเจกต์แล้วคัดลอกโครงสร้างด้านล่างไปวางได้เลย)*

### 4.2 ตัวอย่างค่าตั้งต้นในไฟล์ `.env` สำหรับเครื่องนักพัฒนา
```env
# --- 1. ผู้ให้บริการโมเดลภาษาหลัก (LLM) ---
LLM_PROVIDER=groq
GROQ_API_KEY=gsk_นำคีย์ที่ได้จาก_groq_มาวางที่นี่
GROQ_MODEL=openai/gpt-oss-20b

# ทางเลือกอื่น (เว้นว่างไว้ได้ หรือไปกรอกผ่านหน้าเว็บเมนู Settings -> Connections ภายหลัง)
GEMINI_API_KEY=
OPENROUTER_API_KEY=
MATCHA_API_KEY=
MATCHA_BASE_URL=

# --- 2. ระบบค้นหาเว็บไซต์ภายนอก (Web Search) ---
TAVILY_API_KEY=tvly-นำคีย์ที่ได้จาก_tavily_มาวางที่นี่

# --- 3. โมเดล Embedding & OCR (รันฟรีบน CPU ในเครื่องตัวเอง ไม่เสียค่า API) ---
EMBEDDING_PROVIDER=huggingface
HF_EMBEDDING_MODEL=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
OCR_PROVIDER=openthai
OPENTHAI_OCR_THREADS=2
KB_MAX_DISTANCE=0.67

# --- 4. เพดานขนาดเอกสารและสิทธิ์เริ่มต้นสำหรับทดสอบในเครื่อง ---
MAX_UPLOAD_MB=50
MAX_PDF_PAGES=500
MAX_OCR_PAGES=300
MAX_DOCS=200
MAX_SHEET_ROWS=100000

ALLOW_REGISTRATION=true
KB_UPLOAD_ADMIN_ONLY=true
TRUST_PROXY=false
COOKIE_SECURE=false
API_KEYS=dev:my_local_test_secret_key_123
```

### 4.3 แหล่งขอ API Key ฟรีสำหรับผู้เริ่มต้นทดลองระบบ
1. **Groq API Key (สำหรับโมเดลภาษา ตอบเร็วมากและมีโควตาฟรี):** สมัครได้ที่เว็บไซต์ `https://console.groq.com` ไปที่เมนู *API Keys -> Create API Key*
2. **Tavily API Key (สำหรับโหนดค้นหาข้อมูลจากอินเทอร์เน็ต ฟรี 1,000 ครั้ง/เดือน):** สมัครได้ที่ `https://app.tavily.com`
3. **กรณีต้องการรันออฟไลน์ 100% บนเครื่องตัวเองด้วย Ollama:** หากเครื่องคุณติดตั้งโปรแกรม **Ollama** ไว้และดึงโมเดลเช่น `ollama pull qwen2.5:7b` เรียบร้อยแล้ว เมื่อเปิดเว็บขึ้นมาสามารถไปที่เมนู `⚙️ Settings -> 🔌 Connections` เพื่อเพิ่ม Custom Gateway ชี้ไปที่ `http://127.0.0.1:11434/v1` ได้เลยโดยไม่ต้องใช้คีย์ออนไลน์

[⬆️ Back to Top (สารบัญ)](#top)

---
<a id="sec-5"></a>

## 5. วิธีเปิดรันระบบและเริ่มต้นทดสอบใช้งานครั้งแรก

### 5.1 คำสั่งรันเซิร์ฟเวอร์ FastAPI
ตรวจสอบว่าเปิด `(venv)` อยู่แล้ว จากนั้นรันคำสั่งในโฟลเดอร์โปรเจกต์:

```bash
uvicorn api:app --host 127.0.0.1 --port 8000 --workers 1
```
> **📌 หมายเหตุการเปิดรันครั้งแรกสุด:** ระบบจะดาวน์โหลดโมเดล Multilingual Embedding (`paraphrase-multilingual-MiniLM-L12-v2` ขนาดประมาณ ~470 MB) มาเก็บไว้ในแคชของเครื่องอัตโนมัติเพียงครั้งเดียว ครั้งถัดไปจะเปิดพร้อมใช้งานภายในไม่กี่วินาที
>
> **📌 ข้อควรระวังเรื่อง `--workers 1`:** ต้องกำหนด `--workers 1` เสมอ เนื่องจากคิวประมวลผลเอกสารเบื้องหลังและ SQLite ทำงานในโปรเซสเดียวกัน (หากกำลังแก้โค้ด `.py` และอยากให้เซิร์ฟเวอร์รีโหลดอัตโนมัติตอนเซฟไฟล์ สามารถเติม `--reload` ต่อท้ายเป็น `uvicorn api:app --host 127.0.0.1 --port 8000 --reload` ได้เลย)

### 5.2 ขั้นตอนเข้าใช้งานและสมัครบัญชี Admin คนแรก
1. เปิดเว็บเบราว์เซอร์ (Chrome / Edge / Firefox) ไปที่ **`http://localhost:8000`**
2. คลิกแท็บ **"สมัครสมาชิก"** แล้วกรอกข้อมูลสร้างบัญชีแรกของคุณ
   * **พิเศษ:** บัญชีผู้สมัคร **คนแรกสุดของฐานข้อมูล** จะได้รับสิทธิ์สูงสุดเป็น **`Admin`** และอนุมัติเข้าใช้งานทันทีโดยอัตโนมัติ!
3. เมื่อเข้าสู่หน้าหลักแล้ว แนะนำให้ทดลองฟีเจอร์เด่นตามลำดับดังนี้:
   * **ตั้งค่าและทดสอบการเชื่อมต่อ:** เข้าเมนูซ้ายล่าง **`⚙️ Settings -> 🔌 Connections`** กดปุ่ม **`⚡ ทดสอบ`** เพื่อเช็กว่า LLM และ OCR ตอบสนองปกติ
   * **ทดสอบคลังความรู้และ Text-to-SQL:** เข้าเมนู **`📚 Knowledge`** ลองอัปโหลดไฟล์ `.pdf`, `.docx`, `.pptx` หรือไฟล์ตาราง `.xlsx` / `.csv` รอหลอดความคืบหน้าครบ `100% (พร้อมใช้งาน)` แล้วไปหน้าแชทลองถามคำถามและสั่งวาดกราฟเปรียบเทียบข้อมูล
   * **ทดสอบปักหมุดและโฟลเดอร์แชท:** บนแถบรายการห้องแชทซ้ายมือ ลองกดปุ่ม `📌` เพื่อปักหมุดแชทสำคัญไว้บนสุด และกด `📁` เพื่อจัดกลุ่มห้องแชทเข้าโฟลเดอร์
   * **ทดสอบ RBAC 3 ระดับ & เกราะ PDPA:** ลองเปิดหน้าต่าง Incognito สมัครบัญชีที่ 2 เป็นผู้ใช้ทั่วไป (`User`) เพื่อสังเกตว่าข้อมูลชื่อบุคคล/เบอร์โทร/อีเมลจากตาราง SQL และ API จะถูกพรางอัตโนมัติตามมาตรฐาน PDPA

[⬆️ Back to Top (สารบัญ)](#top)

<a id="sec-6"></a>
---

## 6. ทางเลือกติดตั้งด่วนด้วย Docker Compose (ไม่ต้องลง Python เอง)

สำหรับผู้ที่มี **Docker Desktop** (บน Windows / Mac) หรือ **Docker Engine** (บน Linux) และต้องการเปิดทดสอบระบบทันทีโดยไม่ต้องสร้าง `venv` เอง:

```bash
# 1. คัดลอกวางไว้ใน Directory และตั้งค่าไฟล์ docker-compose.yml
  * ตั้งค่าก่อนติดตั้ง: ตั้งค่าในส่วนของ environment
  * ตั้งค่าหลังติดตั้ง: ตั้งค่าในเมนู Settings: Connections 

mkdir ai-agent
cd ai-agent

# 2. โหลดอิมเมจและเปิดรันคอนเทนเนอร์เบื้องหลัง
Run:
## Windows
c:\ai-agent>docker-compose.yml
c:\ai-agent\>docker compose up -d
nahm@Nahm-NT:~/ai-agent-phase1$

## WSL / Linux
aaa@xxxx:~/ai-agent$ docker-compose.yml
aaa@xxxx:~/ai-agent$ docker compose up -d

# 3. ดูบันทึกการทำงานสด (กด Ctrl + C เพื่อออกจากหน้าดู Log โดยระบบยังรันต่อ)
docker compose logs -f
```
จากนั้นเปิดเบราว์เซอร์เข้าที่ **`http://localhost:8000`** ได้ทันที และเมื่อต้องการหยุดพักระบบให้ใช้คำสั่ง `docker compose stop`

[⬆️ Back to Top (สารบัญ)](#top)

<a id="sec-7"></a>
---

## 7. แนวทางการพัฒนาต่อยอดสำหรับนักพัฒนา (Developer Workflow)

หากคุณต้องการแก้ไขโค้ด เพิ่มฟีเจอร์ หรือปรับแต่ง UI ต่อยอดบนเครื่องของตัวเอง แนะนำให้ยึดแนวปฏิบัติของโปรเจกต์ดังนี้ครับ:

### 7.1 การรันชุดทดสอบอัตโนมัติ (`pytest`) ก่อนและหลังแก้โค้ด
โปรเจกต์มีชุดทดสอบอัตโนมัติครอบคลุม **137 ข้อทดสอบ** (ทั้งระบบ Auth, RBAC, OCR/Font Fixer, `robots.txt` RFC 9309, Anti-SSRF, Google Sheets, External DB Read-Only/Allowlist, Smart API และเกราะ PDPA) โดยจำลองการทำงานทั้งหมด **ไม่เสียโควตาเรียก LLM จริง**:

```bash
# รันทดสอบทั้งระบบแบบกระชับ (ควรขึ้นสีเขียว passed ครบทุกข้อ)
pytest -q

# รันทดสอบเฉพาะไฟล์ฟีเจอร์ที่กำลังพัฒนาเพื่อความรวดเร็ว
pytest tests/test_round3_external_db.py -q
pytest tests/test_round4_smart_api_and_chats.py -q
```

### 7.2 แผนผังไฟล์สำคัญที่ควรรู้ก่อนเริ่มแก้โค้ด
โปรเจกต์ใช้แนวคิด **Modular Architecture (แยกไฟล์โมดูลตามหน้าที่)** เพื่อไม่ให้ไฟล์หลักยาวเกินไปและลดโอกาสเกิดบั๊กกระทบของเดิม:

* **แกนหลักฝั่ง Backend:**
  * `api.py` — จุดรวม FastAPI App, Lifespan ตอนเปิดระบบ และการผูก Router ย่อยทั้งหมด
  * `web.py` — ระบบสมาชิก, เซสชัน, สตรีมแชท SSE (`/web/chat/stream`), จัดการคลังความรู้และตั้งค่าหลัก
  * `agents/graph.py` & `agents/tools.py` — สมองกล LangGraph Multi-Agent, Semantic SQL Layer และตัวกรองข้อมูลส่วนบุคคล (PDPA)
  * `extract.py` & `knowledge.py` — สายพานสกัดข้อความ PDF/Office/OCR และการจัดการเวกเตอร์ ChromaDB + FTS5
* **โมดูลส่วนขยายแยกอิสระ:**
  * `sheets_sync.py` — ระบบเชื่อมต่อและซิงก์ Google Sheets
  * `external_db.py` — ระบบเชื่อมต่อฐานข้อมูลภายนอกแบบ Read-Only + Table Allowlist
  * `smart_api_chat.py` — ตัวแปลงคำสั่ง `cURL`, JSON Path Mapper, TTL Cache และ API ปักหมุด/โฟลเดอร์แชท
* **ฝั่ง Frontend (`static/` — แก้แล้วกด `Ctrl + F5` บนเบราว์เซอร์เห็นผลทันที ไม่ต้อง Build):**
  * `static/index.html`, `static/app.js`, `static/app.css` — หน้าตาและโลจิกหลักของ SPA
  * `static/connectors.js` — โมดูล UI เสริมสำหรับ Google Sheets, Deep Crawl, External DB และ Smart API
  * `static/chat_organize.js` — โมดูล UI เสริมสำหรับปักหมุดและจัดโฟลเดอร์ห้องแชทในแถบด้านซ้าย

### 7.3 กฎเหล็ก 3 ข้อเมื่อเขียนฟีเจอร์ต่อยอด
1. **สร้างไฟล์โมดูลใหม่แทนการอัดโค้ดลงไฟล์หลัก:** หากเพิ่มระบบใหม่ฝั่ง Backend ให้สร้างไฟล์ `<feature_name>.py` ที่มี `APIRouter(prefix="/web")` ของตัวเอง แล้วผูก `app.include_router(...)` ใน `api.py` เพียงบรรทัดเดียว ส่วนฝั่ง Frontend ให้แยกไฟล์ `.js` ใหม่ใน `static/`
2. **รักษาเกราะ RBAC 3 ระดับ และ PDPA เสมอ:** ทุกครั้งที่เพิ่มเครื่องมือดึงข้อมูลใหม่ให้ AI ต้องตรวจสอบสิทธิ์ผ่าน `is_privileged_table_access()` หากผู้ถามเป็น `User` ทั่วไปต้องพรางข้อมูลส่วนบุคคล (ชื่อ-นามสกุล เลขบัตร เบอร์โทร อีเมล) ก่อนส่งผลลัพธ์ออกเสมอ
3. **ใช้สคริปต์ล้างข้อมูลทดสอบเมื่อต้องการเริ่มคลังความรู้ใหม่:** หากระหว่างพัฒนามีการอัปโหลดไฟล์หรือดึงเว็บทดสอบจนเต็มเครื่อง สามารถรันสคริปต์ `python reset_data.py` เพื่อล้างเฉพาะเอกสาร ตาราง SQL ประวัติแชท และโฟลเดอร์ขยะเวกเตอร์ให้สะอาดเหมือนใหม่ **โดยที่บัญชีผู้ใช้และ API Keys ที่ตั้งค่าไว้ยังคงอยู่ครบ**

[⬆️ Back to Top (สารบัญ)](#top)

<a id="sec-8"></a>
---

## 8. การแก้ไขปัญหาเบื้องต้นที่พบบ่อยบนเครื่อง PC / Laptop

| อาการที่พบ | สาเหตุ | วิธีแก้ไข |
| :--- | :--- | :--- |
| **`Address already in use` (พอร์ต 8000 ไม่ว่าง)** | มีโปรเซส `uvicorn` หรือคอนเทนเนอร์เก่าเปิดค้างอยู่เบื้องหลัง | ปิดหน้าต่าง Terminal เก่า หรือเปลี่ยนพอร์ตรันทดสอบเป็น `--port 8001` แล้วเข้าผ่าน `http://localhost:8001` |
| **แก้ไฟล์ `.js` หรือ `.css` แล้วหน้าเว็บยังไม่เปลี่ยน** | เว็บเบราว์เซอร์จำไฟล์แคชเดิมไว้ | กดปุ่ม **`Ctrl + F5`** (หรือ `Cmd + Shift + R` บน Mac) เพื่อสั่ง Hard Refresh |
| **รันบน WSL 2 แล้วอัปโหลดไฟล์ช้าหรือติด `database is locked`** | เผลอ `git clone` ไว้ในไดรฟ์ฝั่ง Windows (`/mnt/c/...`) | ย้ายโฟลเดอร์โปรเจกต์เข้าไปไว้ใน Linux Home (`mv /mnt/c/.../ai-agent-phase1 ~/`) แล้วรันใหม่จะเร็วขึ้นทันที 5–10 เท่า |
| **`ModuleNotFoundError: No module named '...'` ตอนรัน `pytest` หรือ `uvicorn`** | ยังไม่ได้ Activate `venv` หรือเพิ่มไฟล์ใหม่แล้วลืมรันจากรากโปรเจกต์ | ตรวจสอบว่ามี `(venv)` หน้าบรรทัดคำสั่ง อยู่ถูกโฟลเดอร์รากที่มี `api.py` และรัน `python -m pytest -q` |

[⬆️ Back to Top (สารบัญ)](#top)