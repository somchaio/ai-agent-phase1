# สรุปสถานะโครงการและแผนพัฒนาต่อ — AI Agent Phase 1 (`SUMMARY.md`)

เอกสารฉบับนี้สรุปสถาปัตยกรรม ฟีเจอร์ที่พัฒนาเสร็จสมบูรณ์แล้ว ข้อกำหนดทางเทคนิคที่สำคัญของโค้ดปัจจุบัน และลำดับแผนงานระยะถัดไป สำหรับใช้อ้างอิงในโปรเจกต์และใช้เริ่มต้นบริบท (Context Handoff) ในการพัฒนาต่อ

---

## 1. ภาพรวมสถาปัตยกรรมและเทคโนโลยี (Tech Stack & Architecture)

- **Backend:** Python 3.12, FastAPI (`api.py`, `web.py`), LangGraph (`agents/graph.py`)
- **Databases & Storage:**
  - `./data/app.sqlite` (`db.py`) — เก็บข้อมูลผู้ใช้งาน (`users`), เซสชันล็อกอิน (`login_sessions`), ห้องสนทนา (`chats`, `messages`), รายการเอกสาร (`documents`) และการตั้งค่าระบบ (`app_meta`)
  - `./data/memory.sqlite` — เก็บ Checkpoint ความจำบทสนทนาของ LangGraph (มีระบบ `trim_checkpoints` ตัดลบรายการเก่าให้เหลือ $N$ รายการล่าสุด)
  - `./data/tables.sqlite` (`tables.py`) — เก็บตารางข้อมูล SQL ที่สกัดจากไฟล์ `.csv` และ `.xlsx` เพื่อให้ Agent คำนวณตัวเลขได้แม่นยำ
  - `./data/chroma_kb` — ฐานข้อมูลเวกเตอร์ ChromaDB แยก Collection อัตโนมัติตามค่าแฮชของ `embedding_id | chunk_size | chunk_overlap`
  - `./data/robots/` — เก็บไฟล์อ้างอิง `<domain>_robots.txt` ที่ดึงจากการตรวจสอบเว็บไซต์
- **Frontend:** Vanilla JavaScript (`static/app.js`), HTML5 (`static/index.html`), Modern CSS (`static/app.css`) สไตล์ Open WebUI / Gemini Enterprise
- **Deployment:** พร้อมรันผ่าน Docker (`Dockerfile`, `.dockerignore`, `docker-compose.yml` แบบ CPU-only PyTorch + Tesseract `tha+eng`) และรองรับ `TRUST_PROXY=true` สำหรับวางหลัง Nginx Reverse Proxy
- **Automated Tests:** ชุดทดสอบ `pytest` ครอบคลุมทุกโมดูล (ผ่านครบ `123 passed`)

---

## 2. ฟีเจอร์ที่พัฒนาเสร็จสมบูรณ์แล้ว (Completed Features)

### 2.1 ระบบคลังความรู้และดึงประกาศเว็บอัตโนมัติ (Knowledge Base & Web Crawling A + B)

- **อัปโหลดเอกสารหลากหลายรูปแบบ:** รองรับ `.txt`, `.md`, `.pdf`, `.docx`, `.xlsx`, `.csv` พร้อมตรวจสอบ Magic Bytes (`sniff`) และป้องกัน Zip Bomb
- **Web Crawling แนวทาง A + B (`ingest/web_fetch.py`, `ingest/robots.py`):**
  - **แนวทาง A:** ดึงเนื้อหาประกาศ HTML จาก 5 หมวดข่าวเริ่มต้น (`/news`, `news_council`, `news_law`, `news_plan`, `news_plan_vichit`) เข้าฐานความรู้ พร้อมป้องกัน SSRF (บล็อก Private/Internal/Reserved IP และตรวจ `robots.txt` ทุก Redirect)
  - **แนวทาง B:** ดักจับลิงก์ไฟล์แนบ PDF ที่ติดสิทธิ์ `robots.txt` (เช่น พาธ `/files/...`) มาแสดงในแท็บ **PDF รอดาวน์โหลด** เพื่อให้ Admin กดดาวน์โหลดมาอัปโหลดเข้า OCR ได้สะดวก
- **Live Progress Banner:** แถบสถานะเรียลไทม์พร้อม Spinner หมุนแจ้งเตือนขณะอัปโหลด, Crawl หรือสร้างเวกเตอร์

### 2.2 ระบบอ่านเอกสารสแกนและตารางข้อมูล (Dual OCR & Structured Tables)

- **สลับ OCR Engine ได้ 2 โหมด (`extract.py`):**
  1. `tesseract` — โปรแกรม Tesseract OCR ในเครื่อง (`tha+eng`) พร้อมตัดช่องว่างส่วนเกินระหว่างคำภาษาไทย
  2. `vision` — Vision LLM ผ่าน Matcha AI Gateway (ค่าแนะนำ `ict-vllm/typhoon-ocr-1-5`) พร้อม Prompt บังคับจัดรูปแบบตารางตัวเลขและรายการบัญชีเป็น **Markdown Table** เสมอ
- **บันทึกชื่อเอนจิน OCR จริง:** คลาส `Extracted` เก็บค่า `ocr_engine` และบันทึกลงคอลัมน์ `note` ของตาราง `documents` (แสดงในหน้า UI เช่น `OCR: tesseract` หรือ `OCR: ict-vllm/typhoon-ocr-1-5`)
- **ปุ่มทดสอบเชื่อมต่อ OCR (`⚡ ทดสอบเชื่อมต่อ OCR`):** สร้างภาพจำลองข้อความ `"OCR 12345"` ในหน่วยความจำผ่าน `test_ocr_connection` (`providers.py`) เพื่อทดสอบทั้ง Tesseract และ Vision LLM พร้อมรายงานผลและเวลาตอบสนอง (`ms`)

### 2.3 เครื่องมือตรวจสอบโดเมนและเก็บไฟล์ `robots.txt` (`Probe Domain`)

- ฟังก์ชัน `probe_domain` ใน `ingest/web_fetch.py` และ Endpoint `POST /web/settings/probe`
- ตรวจสอบความปลอดภัย SSRF, ดึง `/robots.txt` และบันทึกไฟล์ลง `./data/robots/<domain>_robots.txt` อัตโนมัติ (เช่น `www_phuket-vichit_go_th_robots.txt`)
- สรุปกฎ `Allow` / `Disallow`, สถานะสิทธิ์การเข้าถึง, จำนวนข้อความที่สกัดได้ด้วย HTTP ปกติ, สัญญาณเตือน SPA และตัวอย่างลิงก์ไฟล์แนบ PDF บนหน้า Settings ทันที

### 2.4 การยกเครื่อง UI ใหม่ทั้งหมด (Settings, Connections, Users & Collapsible Sidebar)

- **Dark Collapsible Sidebar (`static/index.html`, `static/app.css`):**
  - แถบเมนูซ้ายโทนสีเข้ม ชื่อหัวข้อ **AI Agent** พร้อมปุ่มย่อ/ขยาย (`◧`) ที่ย่อเหลือแถบไอคอนแนวตั้ง (**Mini Rail กว้าง `64px`**) ไม่หายไปทั้งแถบ
  - ประกอบด้วยเมนู `✎ New chat`, `📚 Knowledge`, `⚙️ Settings` (เฉพาะ Admin), รายการประวัติแชท `Recent ▾`, และ Avatar ผู้ใช้พร้อมปุ่มออกจากระบบด้านล่างสุด
  - ซ่อนแถบหัวข้อด้านบนของหน้าแชทเพื่อให้พื้นที่สนทนากว้างสะอาดตา
- **หน้า Settings รวมศูนย์แบ่งเป็น 3 แท็บย่อย:**
  1. **🔌 Connections:** แสดงรายการ AI Provider ทั้ง 5 รายการ (`matcha`, `openrouter`, `groq`, `gemini`, `custom`) พร้อมสวิตช์ Toggle เลือกผู้ให้บริการหลัก และปุ่ม `⚙️` เปิด Modal **Edit Connection** แก้ไข `URL` และ `Bearer API Key` (ซ่อนรหัสด้วย `••••` และบันทึกลง `app_meta`)
  2. **🧠 Models / Embedding / OCR:** ตั้งค่าโมเดล, Temperature, Embedding Preset, Chunk Size/Overlap, `KB_MAX_DISTANCE`, OCR Engine, ขอบเขตโดเมน, เครื่องมือ Probe เว็บไซต์ และการเลือกคอลัมน์ข้อความของตาราง SQL
  3. **👥 Users:** ตารางจัดการผู้ใช้งานครบวงจร ค้นหาชื่อ/อีเมล, คลิกสลับป้าย `Admin` / `User` ได้ทันที (มีระบบป้องกันการถอดสิทธิ์หรือลบ Admin คนสุดท้าย), ปุ่ม `+ Add User` และ Modal **Edit User** สำหรับเปลี่ยนชื่อ อีเมล รหัสผ่านใหม่ และปุ่ม `Sign out all devices`

---

## 3. ข้อกำหนดทางเทคนิคและ API ที่สำคัญ (Technical Contracts — สำคัญมากสำหรับแชทถัดไป)

เพื่อป้องกันข้อผิดพลาดในการแก้ไขโค้ดรอบถัดไป ต้องยึดตามโครงสร้างข้อมูลจริงของโปรเจกต์ดังนี้:

1. **รูปแบบ API ห้องแชทใน `web.py` และ `static/app.js`:**
   - ดึงรายการห้องแชททั้งหมด: `GET /web/chats` $\rightarrow$ คืนค่าเป็น **Array ตรงๆ** `[ {id, title, updated_at}, ... ]` (ไม่ใช่ `{ chats: [...] }`)
   - ส่งข้อความถาม Agent: `POST /web/chat` (ไม่ใช่ `/web/send`)
   - ดึงประวัติข้อความในห้องแชท: `GET /web/chats/{chat_id}/messages` (ส่วน `/web/chats/{chat_id}` รองรับเฉพาะ `PATCH` เปลี่ยนชื่อ และ `DELETE` ลบห้องแชท)
2. **รูปแบบข้อมูลรายชื่อโมเดล Matcha (`providers.py`):**
   - `list_matcha_models()` คืนค่าเป็น **Object** `{ "ok": bool, "models": [...] }` ดังนั้นฝั่ง Frontend ต้องเช็กด้วย `Array.isArray` ก่อนเรียก `.filter()` เสมอ
3. **การเข้าถึงข้อมูลฐานข้อมูล SQLite (`db.py`):**
   - `sqlite3.Row` **ไม่มีเมธอด `.get()`** ให้เข้าถึงคอลัมน์ด้วย `row["col_name"]` เสมอ และตรวจสอบว่าเลือกคอลัมน์นั้นมาในคำสั่ง `SELECT` แล้ว
   - การทำ Schema Migration ใน `_ensure_migrations(c)` ต้องเช็กก่อนเสมอว่า `PRAGMA table_info(table_name)` ไม่เป็นเซตว่าง (เช็กว่าตารางมีอยู่จริง) ก่อนสั่ง `ALTER TABLE` เพื่อให้เทสต์จำลองฐานข้อมูลทำงานผ่านแบบ Idempotent
4. **การจัดวางเลย์เอาต์ CSS (`static/app.css`):**
   - `#sidebar` ต้องใช้ `display: flex; flex-direction: column;` เพื่อให้ `#chat-list` ขยายความสูงและเลื่อนสกรอลล์ได้โดยไม่ถูก Grid เดิมบีบความสูงเป็นศูนย์
   - หน้าหลักทั้ง 3 หน้า (`#chat-view`, `#kb-view`, `#settings-view`) ต้องมีกฎบังคับ `[hidden] { display: none !important; }` เพื่อไม่ให้ `display: grid` ทับแอตทริบิวต์ `hidden`

---

## 4. คู่มือการใช้งานการตั้งค่า & แนวทาง Nginx Reverse Proxy

### 4.1 ความแตกต่างระหว่างปุ่ม "บันทึกการตั้งค่า" และ "สั่ง Rebuild เวกเตอร์ทั้งหมด"

- **กดเฉพาะ "บันทึกการตั้งค่า" (มีผลทันที ไม่ต้อง Rebuild):**
  - เปลี่ยน LLM Provider / ชื่อโมเดลภาษา / Temperature
  - เปลี่ยน `Top-K`, `KB_MAX_DISTANCE`, โดเมนค้นเว็บ หรือโดเมนสำหรับ Crawler
  - เปลี่ยน OCR Engine สำหรับใช้กับไฟล์ใหม่ในอนาคต
- **กด "บันทึกการตั้งค่า" ก่อน แล้วกด "สั่ง Rebuild เวกเตอร์ทั้งหมด" ตาม:**
  - เปลี่ยน **Embedding Provider หรือโมเดล Embedding** (เพราะมิติเวกเตอร์เปลี่ยน)
  - เปลี่ยน **Chunk Size** หรือ **Chunk Overlap**
  - ต้องการนำไฟล์ PDF สแกนที่เคยอัปโหลดไว้แล้ว กลับมาสกัดข้อความใหม่ด้วย Vision OCR

### 4.2 การตั้งค่า Nginx Reverse Proxy หน้า Docker (ดำเนินการเมื่อพร้อมขึ้นระบบจริง)

- ใน `docker-compose.yml`: ผูกพอร์ตเฉพาะภายในเครื่อง `127.0.0.1:8000:8000` และตั้ง `TRUST_PROXY=true`
- ใน `/etc/nginx/sites-available/ai-agent`:
  - ตั้งค่า `client_max_body_size 25M;` (รองรับอัปโหลดไฟล์ PDF)
  - ตั้งค่า `proxy_read_timeout 180s;` และ `proxy_send_timeout 180s;` (รองรับงาน OCR และ Crawl)
  - ส่งต่อ Header `Host`, `X-Real-IP`, `X-Forwarded-For`, `X-Forwarded-Proto` ไปที่ `http://127.0.0.1:8000` และตั้ง `proxy_buffering off;`
  - เมื่อติดตั้ง SSL ผ่าน `certbot --nginx` แล้ว ให้เปลี่ยน `COOKIE_SECURE=true`

---

## 5. แผนพัฒนาฟีเจอร์ระยะถัดไป (Prioritized Roadmap)

ตกลงเรียงลำดับการพัฒนาในรอบถัดไปไว้ **5 ลำดับ** ดังนี้:

1. **[ลำดับที่ 1] แสดงผล Markdown, ตาราง HTML และปุ่มคัดลอกคำตอบในแชท (Markdown Rendering & Copy Button):**
   - เปลี่ยนการแสดงผลคำตอบของ Assistant ใน `static/app.js` จาก `textContent` เป็นการเรนเดอร์ Markdown ที่แสดงตารางตัวเลข หัวข้อย่อย ตัวหนา บล็อกโค้ด และลิงก์อย่างสวยงาม (พร้อม Sanitize ป้องกัน XSS) และเพิ่มปุ่ม **คัดลอกคำตอบ (Copy)** ท้ายข้อความ
2. **[ลำดับที่ 2] สวิตช์ปิดรับสมัครสมาชิกสาธารณะและแยกสิทธิ์ผู้ใช้ (Signup Toggle & RBAC):**
   - เพิ่มตัวเลือกเปิด/ปิดการสมัครสมาชิกเองบนหน้าเว็บ (ซ่อนแท็บ `สมัครสมาชิก` ในหน้า Login เพื่อให้เฉพาะ Admin เพิ่มผู้ใช้ผ่านเมนู `Users`) และแยกสิทธิ์การอัปโหลด/ลบคลังเอกสารกลางระหว่าง `Admin` กับ `User`
3. **[ลำดับที่ 3] แสดงแหล่งอ้างอิงแบบระบุชื่อไฟล์/เลขหน้า/ลิงก์ต้นฉบับท้ายคำตอบ (Clickable Citations):**
   - อัปเกรดจากป้าย `แหล่งคำตอบ: kb` เป็นป้ายอ้างอิงที่บอกชื่อไฟล์เอกสาร เลขหน้า PDF หรือลิงก์หน้าเว็บประกาศต้นทางที่คลิกเปิดตรวจทานได้ทันที
4. **[ลำดับที่ 4] ระบบตอบกลับแบบไหลต่อเนื่อง (Streaming Response SSE) และปุ่มหยุดสร้างคำตอบ:**
   - ส่งคำตอบและสถานะการทำงานของ Agent แบบเรียลไทม์ทีละส่วนผ่าน Server-Sent Events (SSE) ลดความรู้สึกว่าหน้าจอค้างเมื่อประมวลผลคำถามที่ต้องค้นหลายแหล่ง
5. **[ลำดับที่ 5] ระบบค้นหาแบบผสมผสาน (Hybrid Search: Keyword + Vector) & Auto-Crawl ตามเวลา:**
   - เพิ่มความแม่นยำในการค้นหารหัสเอกสารราชการหรือเลขที่ประกาศเฉพาะเจาะจง (เช่น `ภก.2.1`, เลขที่คำสั่ง) คู่กับการตั้งเวลาดึงข่าวเว็บไซต์อัตโนมัติ และตั้งค่า Nginx Reverse Proxy ขึ้นใช้งานจริง
