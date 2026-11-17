const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

let mode = "login";
let currentUser = null;
let currentChatId = null;
let chats = [];
let busy = false;

let kbDocsCache = [];
let kbBlockedCache = [];
let kbActiveTab = "files";
let kbPollTimer = null;
let kbIsCrawling = false;
let kbIsUploading = false;
let matchaModelsCache = [];
let usersListCache = [];
let currentSettingsCache = {};

// สถานะตรวจอีเมลซ้ำหน้าสมัครสมาชิก
let lastCheckedRegEmail = "";
let isRegEmailDuplicate = false;

// นโยบาย Signup, Approval & RBAC
let allowPublicSignup = true;
let kbAdminOnlyUpload = true;
let requireAdminApproval = true;

// สถานะการแบ่งหน้า (Pagination) ของ Knowledge Base
let kbPageSize = Number(localStorage.getItem("kb_page_size") || 10);
if (Number.isNaN(kbPageSize) || kbPageSize < 0) kbPageSize = 10;
const kbCurrentPage = { files: 1, web: 1, blocked: 1 };

// ตัวควบคุมหยุดสร้างคำตอบระหว่าง Streaming SSE
let activeAbortController = null;

// โหมดค้นหา Hybrid & Auto-Crawl
let autoCrawlEnabled = false;
let autoCrawlIntervalHours = 24;
let autoCrawlNextRunTs = null;

// ---------- แทรกสไตล์เสริมอัตโนมัติ ----------
function ensureExtraStyles() {
  if (document.getElementById("phase2-extra-styles")) return;
  const st = document.createElement("style");
  st.id = "phase2-extra-styles";
  st.textContent = `
    #app.role-user-view #kb-view .kb-table th.col-chunks,
    #app.role-user-view #kb-view .kb-table td.col-chunks,
    #app.role-user-view #kb-view .kb-table th.col-owner,
    #app.role-user-view #kb-view .kb-table td.col-owner,
    #app.role-user-view #kb-view .kb-table th.col-act,
    #app.role-user-view #kb-view .kb-table td.col-act {
      display: none !important;
    }
    #app.role-user-view #kb-view .kb-table th.col-name,
    #app.role-user-view #kb-view .kb-table td.col-name {
      width: 65%;
    }
    .emb-model-tag {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      margin-top: 4px;
      padding: 2px 8px;
      border-radius: 6px;
      font-size: 11.5px;
      font-weight: 600;
      background: #eff6ff;
      color: #1d4ed8;
      border: 1px solid #bfdbfe;
    }
    .status-pending-pill {
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 11.5px;
      font-weight: 600;
      background: #fef3c7;
      color: #92400e;
      border: 1px solid #fde68a;
      margin-left: 6px;
    }
    .btn-approve {
      padding: 4px 10px;
      font-size: 12.5px;
      font-weight: 600;
      border-radius: 6px;
      background: #16a34a;
      border: 1px solid #16a34a;
      color: #ffffff;
      margin-right: 6px;
      cursor: pointer;
    }
    .btn-approve:hover { background: #15803d; }
    .conn-section-label {
      font-size: 13px;
      font-weight: 700;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.04em;
      margin: 10px 0 4px;
    }
    .kb-toolbar-right {
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
    }
    .kb-pagesize-wrap {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 13.5px;
      color: var(--text-secondary);
      white-space: nowrap;
    }
    .kb-pagesize-select {
      width: auto;
      min-width: 92px;
      padding: 7px 10px;
      border-radius: 8px;
      font-size: 13.5px;
      background: var(--surface);
    }
    .kb-pager {
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 10px;
      padding: 10px 14px;
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: 10px;
      font-size: 13.5px;
    }
    .kb-pager-info { color: var(--muted); }
    .kb-pager-btns {
      display: flex;
      align-items: center;
      gap: 4px;
      flex-wrap: wrap;
    }
    .kb-page-btn {
      min-width: 34px;
      height: 32px;
      padding: 0 10px;
      border-radius: 7px;
      font-size: 13px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
    }
    .kb-page-btn.active {
      background: var(--accent);
      border-color: var(--accent);
      color: #ffffff;
      font-weight: 600;
    }
    .kb-page-dots { padding: 0 4px; color: var(--muted); }
    .reg-name-row {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 8px;
    }
    .email-dup-hint {
      font-size: 12.5px;
      margin-top: -6px;
      font-weight: 500;
    }
    .user-fullname-sub {
      font-size: 12.5px;
      color: var(--muted);
      margin-top: 2px;
    }
  `;
  document.head.appendChild(st);
}

// ---------- ป้องกัน Browser Password Autofill แอบเติมชื่อลงในช่อง Search ----------
function guardSearchInputsAgainstAutofill() {
  for (const sel of ["#users-search", "#kb-search"]) {
    const el = $(sel);
    if (!el || el.dataset.autofillGuarded) continue;
    el.dataset.autofillGuarded = "1";
    el.setAttribute("autocomplete", "off");
    el.setAttribute("autocorrect", "off");
    el.setAttribute("autocapitalize", "off");
    el.setAttribute("spellcheck", "false");
    el.name = "search_filter_" + Math.random().toString(36).slice(2, 8);
    el.value = "";
    el.readOnly = true;
    const unlock = () => {
      if (el.readOnly) el.readOnly = false;
    };
    el.addEventListener("focus", unlock);
    el.addEventListener("mousedown", unlock);
    el.addEventListener("touchstart", unlock, { passive: true });
  }
}

// ---------- Non-blocking In-page Dialogs ----------
let genericDialogResolver = null;

function closeGenericDialog(result) {
  const modal = $("#modal-generic");
  if (modal) modal.hidden = true;
  if (genericDialogResolver) {
    const resolve = genericDialogResolver;
    genericDialogResolver = null;
    resolve(result);
  }
}

function openGenericDialog({
  title = "แจ้งเตือน",
  message = "",
  showCancel = false,
  showInput = false,
  defaultValue = "",
  okText = "ตกลง",
  danger = false,
}) {
  return new Promise((resolve) => {
    genericDialogResolver = resolve;
    $("#generic-title").textContent = title;
    $("#generic-message").textContent = message;
    $("#generic-cancel").hidden = !showCancel;
    $("#generic-input-wrap").hidden = !showInput;
    const inputEl = $("#generic-input");
    inputEl.value = defaultValue || "";
    const okBtn = $("#generic-ok");
    okBtn.textContent = okText;
    okBtn.className = danger ? "danger-solid" : "primary";
    $("#modal-generic").hidden = false;
    if (showInput) {
      setTimeout(() => {
        inputEl.focus();
        inputEl.select();
      }, 20);
    } else {
      setTimeout(() => okBtn.focus(), 20);
    }
  });
}

if ($("#generic-close")) $("#generic-close").addEventListener("click", () => closeGenericDialog(null));
if ($("#generic-cancel")) $("#generic-cancel").addEventListener("click", () => closeGenericDialog(null));
if ($("#form-generic")) {
  $("#form-generic").addEventListener("submit", (e) => {
    e.preventDefault();
    if (!$("#generic-input-wrap").hidden) {
      closeGenericDialog($("#generic-input").value);
    } else {
      closeGenericDialog(true);
    }
  });
}

function uiAlert(message, title = "แจ้งเตือน") {
  return openGenericDialog({ title, message, showCancel: false, showInput: false, okText: "รับทราบ" });
}

async function uiConfirm(message, title = "ยืนยันการดำเนินการ", danger = false) {
  const r = await openGenericDialog({
    title,
    message,
    showCancel: true,
    showInput: false,
    okText: danger ? "ยืนยันลบ" : "ยืนยัน",
    danger,
  });
  return Boolean(r);
}

function uiPrompt(message, defaultValue = "", title = "แก้ไขข้อมูล") {
  return openGenericDialog({ title, message, showCancel: true, showInput: true, defaultValue, okText: "บันทึก" });
}

// ---------- Markdown Parser & XSS Sanitizer ----------
function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function sanitizeHttpUrl(rawUrl) {
  const trimmed = String(rawUrl || "").trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed, window.location.origin);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.href;
    }
  } catch (_) {}
  return null;
}

function renderInlineMarkdown(text) {
  const codeTokens = [];
  let working = String(text ?? "").replace(/`([^`\n]+)`/g, (_, code) => {
    const idx = codeTokens.length;
    codeTokens.push(`<code>${escapeHtml(code)}</code>`);
    return `\u0000INLINECODE_${idx}\u0000`;
  });

  working = escapeHtml(working);

  working = working.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (full, label, rawHref) => {
    const unescapedHref = rawHref.replace(/&amp;/g, "&");
    const safeHref = sanitizeHttpUrl(unescapedHref);
    if (!safeHref) return `${label} (${rawHref})`;
    return `<a href="${escapeHtml(safeHref)}" target="_blank" rel="noopener noreferrer">${label}</a>`;
  });

  working = working.replace(/\*\*\*([^*]+)\*\*\*/g, "<strong><em>$1</em></strong>");
  working = working.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  working = working.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>");
  working = working.replace(/~~([^~]+)~~/g, "<del>$1</del>");

  working = working.replace(/\u0000INLINECODE_(\d+)\u0000/g, (_, i) => codeTokens[Number(i)] || "");
  return working;
}

function splitTableCells(line) {
  let s = line.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|")) s = s.slice(0, -1);
  const cells = [];
  let cur = "";
  for (let i = 0; i < s.length; i++) {
    if (s[i] === "\\" && s[i + 1] === "|") {
      cur += "|";
      i++;
    } else if (s[i] === "|") {
      cells.push(cur.trim());
      cur = "";
    } else {
      cur += s[i];
    }
  }
  cells.push(cur.trim());
  return cells;
}

function isTableSeparatorLine(line) {
  const trimmed = line.trim();
  if (!trimmed.includes("|")) return false;
  const cells = splitTableCells(trimmed);
  if (cells.length < 2) return false;
  return cells.every((c) => /^:?-{2,}:?$/.test(c));
}

function isNumericValue(cellText) {
  const cleaned = cellText.replace(/[฿$€%,\s]/g, "");
  return cleaned.length > 0 && /^-?\d+(\.\d+)?$/.test(cleaned);
}

function buildMarkdownTableHtml(headerLine, sepLine, bodyLines) {
  const headers = splitTableCells(headerLine);
  const aligns = splitTableCells(sepLine).map((c) => {
    if (c.startsWith(":") && c.endsWith(":")) return "center";
    if (c.endsWith(":")) return "right";
    return "left";
  });

  let html = '<div class="md-table-wrap"><table class="md-table"><thead><tr>';
  for (let i = 0; i < headers.length; i++) {
    const al = aligns[i] || "left";
    const cls = al !== "left" ? ` class="align-${al}"` : "";
    html += `<th${cls}>${renderInlineMarkdown(headers[i])}</th>`;
  }
  html += "</tr></thead><tbody>";

  for (const rowLine of bodyLines) {
    const cols = splitTableCells(rowLine);
    html += "<tr>";
    for (let i = 0; i < headers.length; i++) {
      const rawVal = cols[i] ?? "";
      const al = aligns[i] || "left";
      let cls = "";
      if (al === "right") cls = ' class="align-right"';
      else if (al === "center") cls = ' class="align-center"';
      else if (isNumericValue(rawVal)) cls = ' class="num-cell"';
      html += `<td${cls}>${renderInlineMarkdown(rawVal)}</td>`;
    }
    html += "</tr>";
  }

  html += "</tbody></table></div>";
  return html;
}

function renderSafeMarkdown(markdownText) {
  const src = String(markdownText ?? "").replace(/\r\n/g, "\n");
  const codeBlocks = [];

  const withoutFences = src.replace(/```([A-Za-z0-9_+.\-]*)\n([\s\S]*?)```/g, (_, lang, code) => {
    const idx = codeBlocks.length;
    const cleanLang = (lang || "code").trim();
    const trimmedCode = code.replace(/\n$/, "");
    codeBlocks.push(
      `<div class="md-code-block">` +
        `<div class="md-code-head">` +
          `<span>${escapeHtml(cleanLang)}</span>` +
          `<button type="button" class="btn-copy-code" data-code="${escapeHtml(trimmedCode)}">คัดลอกโค้ด</button>` +
        `</div>` +
        `<pre><code>${escapeHtml(trimmedCode)}</code></pre>` +
      `</div>`
    );
    return `\n\u0000CODEBLOCK_${idx}\u0000\n`;
  });

  const lines = withoutFences.split("\n");
  const out = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i++;
      continue;
    }

    const codeMatch = trimmed.match(/^\u0000CODEBLOCK_(\d+)\u0000$/);
    if (codeMatch) {
      out.push(codeBlocks[Number(codeMatch[1])] || "");
      i++;
      continue;
    }

    if (/^(\*{3,}|-{3,}|_{3,})$/.test(trimmed)) {
      out.push("<hr>");
      i++;
      continue;
    }

    const headingMatch = line.match(/^(#{1,6})\s+(.+)$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      out.push(`<h${level}>${renderInlineMarkdown(headingMatch[2].trim())}</h${level}>`);
      i++;
      continue;
    }

    if (line.includes("|") && i + 1 < lines.length && isTableSeparatorLine(lines[i + 1])) {
      const headerLine = line;
      const sepLine = lines[i + 1];
      i += 2;
      const bodyLines = [];
      while (i < lines.length && lines[i].trim() && lines[i].includes("|") && !lines[i].trim().startsWith("\u0000CODEBLOCK_")) {
        bodyLines.push(lines[i]);
        i++;
      }
      out.push(buildMarkdownTableHtml(headerLine, sepLine, bodyLines));
      continue;
    }

    if (/^>\s?/.test(trimmed)) {
      const quoteLines = [];
      while (i < lines.length && /^>\s?/.test(lines[i].trim())) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i++;
      }
      out.push(`<blockquote>${quoteLines.map(renderInlineMarkdown).join("<br>")}</blockquote>`);
      continue;
    }

    if (/^\s*[-*+]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
        items.push(`<li>${renderInlineMarkdown(lines[i].replace(/^\s*[-*+]\s+/, ""))}</li>`);
        i++;
      }
      out.push(`<ul>${items.join("")}</ul>`);
      continue;
    }

    if (/^\s*\d+\.\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(`<li>${renderInlineMarkdown(lines[i].replace(/^\s*\d+\.\s+/, ""))}</li>`);
        i++;
      }
      out.push(`<ol>${items.join("")}</ol>`);
      continue;
    }

    const paraLines = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^\u0000CODEBLOCK_\d+\u0000$/.test(lines[i].trim()) &&
      !/^(#{1,6})\s+/.test(lines[i]) &&
      !/^(\*{3,}|-{3,}|_{3,})$/.test(lines[i].trim()) &&
      !/^>\s?/.test(lines[i].trim()) &&
      !/^\s*[-*+]\s+/.test(lines[i]) &&
      !/^\s*\d+\.\s+/.test(lines[i]) &&
      !(lines[i].includes("|") && i + 1 < lines.length && isTableSeparatorLine(lines[i + 1]))
    ) {
      paraLines.push(renderInlineMarkdown(lines[i]));
      i++;
    }
    if (paraLines.length) {
      out.push(`<p>${paraLines.join("<br>")}</p>`);
    } else {
      i++;
    }
  }

  return out.join("\n");
}

async function copyTextToClipboard(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (_) {}
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  } catch (_) {
    return false;
  }
}

// ---------- API Client หลัก ----------
async function api(method, path, body) {
  const opts = { method, credentials: "same-origin", headers: {} };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }

  const res = await fetch("/web" + path, opts);
  if (res.status === 401 && path !== "/me" && path !== "/login") {
    showAuth();
    throw new Error("เซสชันหมดอายุ กรุณาเข้าสู่ระบบใหม่");
  }

  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `เกิดข้อผิดพลาด (${res.status})`);
  return data;
}

// ---------- ย่อ/ขยาย Sidebar ----------
function setSidebarCollapsed(collapsed) {
  const app = $("#app");
  if (!app) return;
  app.classList.toggle("sidebar-collapsed", collapsed);
  try {
    localStorage.setItem("kb_sidebar_collapsed", collapsed ? "1" : "0");
  } catch (_) {}
}

$$(".sidebar-toggle").forEach((btn) => {
  btn.addEventListener("click", () => {
    setSidebarCollapsed(!$("#app").classList.contains("sidebar-collapsed"));
  });
});

// ---------- สลับหน้าหลัก (Chat / Knowledge / Settings) ----------
function showMainView(view) {
  if ($("#chat-view")) $("#chat-view").hidden = view !== "chat";
  if ($("#kb-view")) $("#kb-view").hidden = view !== "kb";
  if ($("#settings-view")) $("#settings-view").hidden = view !== "settings";

  if ($("#new-chat")) $("#new-chat").classList.toggle("active", view === "chat" && currentChatId === null);
  if ($("#open-kb")) $("#open-kb").classList.toggle("active", view === "kb");
  if ($("#open-settings")) $("#open-settings").classList.toggle("active", view === "settings");
}

// ---------- เข้าสู่ระบบ / สมัครสมาชิก (ชื่อ-นามสกุล + ตรวจสอบ Email ซ้ำก่อนแจ้ง Admin) ----------
function ensureRegisterExtraFields() {
  if ($("#reg-extra-wrap")) return $("#reg-extra-wrap");
  const uInput = $("#username");
  if (!uInput) return null;

  const wrap = document.createElement("div");
  wrap.id = "reg-extra-wrap";
  wrap.style.display = "flex";
  wrap.style.flexDirection = "column";
  wrap.style.gap = "10px";
  wrap.hidden = true;

  wrap.innerHTML = `
    <div class="reg-name-row">
      <input id="reg-firstname" type="text" maxlength="80" placeholder="ชื่อ (First Name)" autocomplete="given-name">
      <input id="reg-lastname" type="text" maxlength="80" placeholder="นามสกุล (Last Name)" autocomplete="family-name">
    </div>
    <input id="reg-email" type="email" maxlength="120" placeholder="อีเมลสำหรับยืนยันและรับแจ้งผลการอนุมัติ" autocomplete="email">
    <div id="reg-email-hint" class="email-dup-hint" hidden></div>
  `;
  uInput.insertAdjacentElement("afterend", wrap);

  const emailIn = $("#reg-email");
  const hintEl = $("#reg-email-hint");

  emailIn.addEventListener("input", () => {
    isRegEmailDuplicate = false;
    lastCheckedRegEmail = "";
    hintEl.hidden = true;
    hintEl.textContent = "";
  });

  emailIn.addEventListener("blur", async () => {
    if (mode !== "register") return;
    const val = emailIn.value.trim().toLowerCase();
    if (!val || !val.includes("@")) return;
    await verifyRegisterEmailAvailable(val);
  });

  return wrap;
}

async function verifyRegisterEmailAvailable(emailVal) {
  const hintEl = $("#reg-email-hint");
  const clean = String(emailVal || "").trim().toLowerCase();
  if (!clean) return true;
  try {
    const res = await api("POST", "/auth/check-email", { email: clean });
    lastCheckedRegEmail = clean;
    isRegEmailDuplicate = Boolean(res.exists);
    if (hintEl) {
      hintEl.hidden = false;
      hintEl.style.color = isRegEmailDuplicate ? "#dc2626" : "#15803d";
      hintEl.textContent = isRegEmailDuplicate
        ? "✗ " + (res.detail || "อีเมลนี้ถูกใช้สมัครสมาชิกไปแล้ว กรุณาใช้อีเมลอื่น")
        : "✓ อีเมลนี้สามารถใช้สมัครสมาชิกได้";
    }
    return !isRegEmailDuplicate;
  } catch (err) {
    // ถ้า Endpoint check-email ยังไม่ถูกโหลด (404 Not Found) ไม่ต้องขึ้น Error หลอก ให้ข้ามไปตรวจตอนกดส่ง /register จริง
    if (String(err.message).includes("Not Found") || String(err.message).includes("404")) {
      if (hintEl) hintEl.hidden = true;
      return true;
    }
    if (hintEl) {
      hintEl.hidden = false;
      hintEl.style.color = "#dc2626";
      hintEl.textContent = "✗ " + err.message;
    }
    throw err;
  }
}


function syncSignupVisibility() {
  const regTab = $("#tab-register");
  const closedNote = $("#signup-closed-banner");
  const authTabs = $("#auth-tabs");
  if (regTab) regTab.hidden = !allowPublicSignup;
  if (authTabs) authTabs.hidden = !allowPublicSignup;
  if (closedNote) closedNote.hidden = allowPublicSignup;
  if (!allowPublicSignup && mode === "register") {
    setAuthMode("login");
  }
}

function setAuthMode(m) {
  if (m === "register" && !allowPublicSignup) m = "login";
  mode = m;
  $("#tab-login").classList.toggle("active", m === "login");
  $("#tab-register").classList.toggle("active", m === "register");
  $("#auth-submit").textContent =
    m === "login"
      ? "เข้าสู่ระบบ"
      : requireAdminApproval
      ? "ส่งคำขอสมัครสมาชิก (รอ Admin อนุมัติ)"
      : "สมัครสมาชิก";
  $("#password").autocomplete = m === "login" ? "current-password" : "new-password";

  const extraWrap = ensureRegisterExtraFields();
  if (extraWrap) {
    const isReg = m === "register";
    extraWrap.hidden = !isReg;
    if ($("#reg-firstname")) $("#reg-firstname").required = isReg;
    if ($("#reg-lastname")) $("#reg-lastname").required = isReg;
    if ($("#reg-email")) $("#reg-email").required = isReg && requireAdminApproval;
    if (!isReg && $("#reg-email-hint")) $("#reg-email-hint").hidden = true;
  }
  $("#auth-error").textContent = "";
}

$("#tab-login").addEventListener("click", () => setAuthMode("login"));
$("#tab-register").addEventListener("click", () => setAuthMode("register"));

$("#auth-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const errEl = $("#auth-error");
  const submitBtn = $("#auth-submit");
  errEl.style.color = "#b91c1c";
  errEl.textContent = "";

  const username = $("#username").value.trim();
  const password = $("#password").value;
  const first_name = $("#reg-firstname") ? $("#reg-firstname").value.trim() : "";
  const last_name = $("#reg-lastname") ? $("#reg-lastname").value.trim() : "";
  const email = $("#reg-email") ? $("#reg-email").value.trim().toLowerCase() : "";

  submitBtn.disabled = true;
  try {
    if (mode === "register") {
      if (!first_name || !last_name) {
        throw new Error("กรุณากรอกชื่อและนามสกุลให้ครบถ้วน");
      }
            if (email) {
        if (lastCheckedRegEmail !== email) {
          await verifyRegisterEmailAvailable(email);
        }
        // if (isRegEmailDuplicate) {
        //   throw new Error("อีเมลนี้ถูกใช้สมัครสมาชิกไปแล้ว กรุณาใช้อีเมลอื่น");
        // }
      }
    }

    const payload =
      mode === "login"
        ? { username, password }
        : { username, first_name, last_name, email, password };
    const res = await api("POST", mode === "login" ? "/login" : "/register", payload);

    if (res && res.pending_approval) {
      if ($("#reg-firstname")) $("#reg-firstname").value = "";
      if ($("#reg-lastname")) $("#reg-lastname").value = "";
      if ($("#reg-email")) $("#reg-email").value = "";
      setAuthMode("login");
      $("#password").value = "";
      errEl.style.color = "#15803d";
      errEl.textContent = res.message || "ส่งคำขอสมัครสมาชิกแล้ว กรุณารอผู้ดูแลระบบอนุมัติ";
      return;
    }
    await enterApp(res);
  } catch (err) {
    errEl.style.color = "#b91c1c";
    errEl.textContent = err.message;
  } finally {
    submitBtn.disabled = false;
  }
});

$("#logout").addEventListener("click", async () => {
  stopKbPolling();
  await api("POST", "/logout").catch(() => {});
  showAuth();
});

async function showAuth() {
  stopKbPolling();
  currentUser = null;
  $("#app").hidden = true;
  $("#auth").hidden = false;
  $("#password").value = "";
  try {
    const cfg = await api("GET", "/auth-config");
    if (typeof cfg.allow_registration === "boolean") allowPublicSignup = cfg.allow_registration;
    if (typeof cfg.require_admin_approval === "boolean") requireAdminApproval = cfg.require_admin_approval;
  } catch (_) {}
  syncSignupVisibility();
  setAuthMode("login");
}

function applyKbRbacUI() {
  const isAdmin = Boolean(currentUser && currentUser.is_admin);
  const canModifyKb = isAdmin || !kbAdminOnlyUpload;
  if ($("#kb-upload-card")) $("#kb-upload-card").hidden = !canModifyKb;
  if ($("#kb-readonly-banner")) $("#kb-readonly-banner").hidden = canModifyKb;

  $("#app").classList.toggle("role-user-view", !isAdmin);
  $$("#kb-view .kb-table th.col-name").forEach((th, idx) => {
    if (!isAdmin) {
      th.textContent = idx === 1 ? "รายการประกาศ" : "ชื่อไฟล์ / รายการ";
    } else {
      th.textContent = idx === 1 ? "หัวข้อประกาศ / ลิงก์ต้นฉบับ" : "ชื่อไฟล์";
    }
  });
  $$("#kb-view .kb-table th.col-date").forEach((th) => {
    th.textContent = isAdmin ? "วันที่" : "วันที่นำเข้า";
  });
}

async function enterApp(user) {
  currentUser = user;
  if (typeof user.allow_registration === "boolean") allowPublicSignup = user.allow_registration;
  if (typeof user.kb_admin_only === "boolean") kbAdminOnlyUpload = user.kb_admin_only;
  if (typeof user.require_admin_approval === "boolean") requireAdminApproval = user.require_admin_approval;

  $("#auth").hidden = true;
  $("#app").hidden = false;
  const fullName = `${user.first_name || ""} ${user.last_name || ""}`.trim();
  const displayWho = fullName ? `${fullName} (${user.username})` : user.username;
  $("#who").textContent = displayWho + (user.is_admin ? " · Admin" : "");
  if ($("#user-avatar")) $("#user-avatar").textContent = (user.username || "U").slice(0, 2).toUpperCase();
  if ($("#open-settings")) $("#open-settings").hidden = !user.is_admin;
  $("#password").value = "";
  guardSearchInputsAgainstAutofill();
  applyKbRbacUI();
  await loadChats();
  newChat();
}

// ---------- รายการประวัติแชท ----------
async function loadChats() {
  const data = await api("GET", "/chats");
  chats = Array.isArray(data) ? data : data.chats || [];
  renderChatList();
}

function renderChatList() {
  const nav = $("#chat-list");
  if (!nav) return;
  nav.replaceChildren();
  if (!chats || chats.length === 0) {
    const empty = document.createElement("div");
    empty.className = "meta sb-text";
    empty.style.padding = "8px 12px";
    empty.style.color = "#71717a";
    empty.textContent = "ยังไม่มีประวัติการแชท";
    nav.appendChild(empty);
    return;
  }
  for (const c of chats) {
    const row = document.createElement("div");
    row.className = "chat-item" + (c.id === currentChatId ? " active" : "");

    const title = document.createElement("span");
    title.className = "chat-title";
    title.textContent = c.title;
    row.addEventListener("click", () => openChat(c.id));

    const renameBtn = iconButton("✎", "เปลี่ยนชื่อ", async () => {
      const next = await uiPrompt("ชื่อบทสนทนาใหม่:", c.title, "เปลี่ยนชื่อแชท");
      if (!next || !next.trim() || next.trim() === c.title) return;
      await api("PATCH", `/chats/${c.id}`, { title: next.trim() });
      await loadChats();
      if (c.id === currentChatId && $("#chat-title")) $("#chat-title").textContent = next.trim();
    });

    const delBtn = iconButton("🗑", "ลบแชทนี้", async () => {
      const ok = await uiConfirm(`ต้องการลบแชท "${c.title}" หรือไม่?`, "ลบประวัติแชท", true);
      if (!ok) return;
      await api("DELETE", `/chats/${c.id}`);
      await loadChats();
      if (c.id === currentChatId) newChat();
    });

    row.append(title, renameBtn, delBtn);
    nav.appendChild(row);
  }
}

function iconButton(symbol, label, onClick) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "icon";
  b.textContent = symbol;
  b.title = label;
  b.setAttribute("aria-label", label);
  b.addEventListener("click", (e) => {
    e.stopPropagation();
    Promise.resolve(onClick()).catch((err) => uiAlert(err.message, "ข้อผิดพลาด"));
  });
  return b;
}

// ---------- เปิดแชท / แชทใหม่ ----------
function newChat() {
  stopKbPolling();
  currentChatId = null;
  showMainView("chat");
  if ($("#chat-title")) $("#chat-title").textContent = "";
  renderChatList();
  renderMessages([]);
  if ($("#input")) $("#input").focus();
}

async function openChat(id) {
  stopKbPolling();
  const data = await api("GET", `/chats/${id}/messages`);
  currentChatId = id;
  showMainView("chat");
  const found = chats.find((c) => c.id === id);
  if ($("#chat-title")) {
    $("#chat-title").textContent = (found && found.title) || data.title || "";
  }
  renderChatList();
  renderMessages(Array.isArray(data) ? data : data.messages || []);
}

$("#new-chat").addEventListener("click", newChat);

function renderMessages(list) {
  const box = $("#messages");
  if (!box) return;
  box.replaceChildren();
  if (list.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty";
    const ico = document.createElement("div");
    ico.className = "empty-icon";
    ico.textContent = "✦";
    const heading = document.createElement("div");
    heading.className = "empty-title";
    heading.textContent = "พร้อมช่วยค้นหาและวิเคราะห์ข้อมูล";
    const desc = document.createElement("div");
    desc.textContent = "เริ่มพิมพ์ข้อความด้านล่างเพื่อคุยกับ Agent (รองรับการแสดงผล Markdown, ตารางตัวเลข, โค้ด และปุ่มคัดลอกคำตอบ)";
    empty.append(ico, heading, desc);
    box.appendChild(empty);
    return;
  }
  for (let i = 0; i < list.length; i++) {
    const m = list[i];
    let prevUser = null;
    if (m.role === "assistant") {
      for (let j = i - 1; j >= 0; j--) {
        if (list[j].role === "user") {
          prevUser = list[j].content;
          break;
        }
      }
    }
    const sources = m.sources || m.citations || null;
    appendBubble(m.role, m.content, m.route, Boolean(m.ask_web), prevUser, sources, Boolean(m.stopped));
  }
  box.scrollTop = box.scrollHeight;
}

const ROUTE_LABELS = {
  kb: "📚 คลังความรู้ (KB)",
  "kb-hybrid": "🔎 คลังความรู้ (Hybrid: Vector + Keyword)",
  sql: "📊 ตารางข้อมูล (SQL)",
  table: "📊 ตารางข้อมูล (SQL)",
  web: "🌐 เว็บไซต์",
  direct: "💬 ตอบโดยตรง",
  general: "💬 ตอบโดยตรง",
};

function buildCitationElement(src) {
  const labelParts = [];
  const name = src.title || src.filename || src.source || "เอกสารอ้างอิง";
  labelParts.push(name);
  if (src.page !== undefined && src.page !== null && src.page !== "") {
    labelParts.push(`หน้า ${src.page}`);
  }
  const labelText = labelParts.join(" · ");
  const safeUrl = sanitizeHttpUrl(src.url || src.source_url || "");

  if (safeUrl) {
    const a = document.createElement("a");
    a.className = "citation-chip";
    a.href = safeUrl;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    a.title = safeUrl;
    a.textContent = `🔗 ${labelText}`;
    return a;
  }

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "citation-chip";
  btn.textContent = `📄 ${labelText}`;
  btn.title = "คลิกเพื่อดูรายละเอียดแหล่งอ้างอิง";
  btn.addEventListener("click", () => {
    const detailLines = [`แหล่งอ้างอิง: ${name}`];
    if (src.page) detailLines.push(`หน้าที่อ้างอิง: ${src.page}`);
    if (src.snippet || src.text) detailLines.push(`\nเนื้อหาที่ค้นพบ:\n"${src.snippet || src.text}"`);
    uiAlert(detailLines.join("\n"), "รายละเอียดแหล่งอ้างอิง");
  });
  return btn;
}

function bindCodeCopyButtons(container) {
  container.querySelectorAll(".btn-copy-code").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const rawCode = btn.getAttribute("data-code") || "";
      const ok = await copyTextToClipboard(rawCode);
      if (ok) {
        const orig = btn.textContent;
        btn.textContent = "✓ คัดลอกแล้ว";
        setTimeout(() => {
          btn.textContent = orig;
        }, 1600);
      }
    });
  });
}

function buildAssistantFooter(rawContent, route, sources, stopped = false) {
  const footer = document.createElement("div");
  footer.className = "msg-footer";

  const sourcesWrap = document.createElement("div");
  sourcesWrap.className = "msg-sources";

  if (route) {
    const pill = document.createElement("span");
    pill.className = "route-pill";
    pill.textContent = ROUTE_LABELS[route] || `แหล่งคำตอบ: ${route}`;
    sourcesWrap.appendChild(pill);
  }

  if (stopped) {
    const stopBadge = document.createElement("span");
    stopBadge.className = "stopped-tag";
    stopBadge.textContent = "⏹ หยุดสร้างคำตอบแล้ว";
    sourcesWrap.appendChild(stopBadge);
  }

  if (Array.isArray(sources) && sources.length > 0) {
    for (const s of sources) {
      if (s && typeof s === "object") {
        sourcesWrap.appendChild(buildCitationElement(s));
      }
    }
  }

  if (rawContent) {
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "btn-copy-answer";
    copyBtn.title = "คัดลอกคำตอบ";
    copyBtn.textContent = "📋 คัดลอกคำตอบ";
    copyBtn.addEventListener("click", async () => {
      const ok = await copyTextToClipboard(rawContent);
      if (ok) {
        copyBtn.classList.add("copied");
        copyBtn.textContent = "✓ คัดลอกแล้ว";
        setTimeout(() => {
          copyBtn.classList.remove("copied");
          copyBtn.textContent = "📋 คัดลอกคำตอบ";
        }, 1800);
      }
    });
    footer.append(sourcesWrap, copyBtn);
  } else {
    footer.appendChild(sourcesWrap);
  }

  return footer;
}

function appendBubble(role, content, route, askWeb = false, prevUserQuestion = null, sources = null, stopped = false) {
  const box = $("#messages");
  const empty = box.querySelector(".empty");
  if (empty) empty.remove();

  const wrap = document.createElement("div");
  wrap.className = `msg ${role}`;

  const body = document.createElement("div");
  body.className = "bubble";

  if (role === "assistant") {
    const mdWrap = document.createElement("div");
    mdWrap.className = "md-content";
    mdWrap.innerHTML = renderSafeMarkdown(content);
    bindCodeCopyButtons(mdWrap);
    body.appendChild(mdWrap);
  } else {
    body.textContent = content;
  }

  wrap.appendChild(body);

  if (role === "assistant") {
    wrap.appendChild(buildAssistantFooter(content, route, sources, stopped));
  }

  if (role === "assistant" && askWeb && prevUserQuestion) {
    wrap.appendChild(buildWebConfirmBar(prevUserQuestion));
  }

  box.appendChild(wrap);
  box.scrollTop = box.scrollHeight;
  return wrap;
}

function createStreamingBubble(initialStatus) {
  const box = $("#messages");
  const empty = box.querySelector(".empty");
  if (empty) empty.remove();

  const wrap = document.createElement("div");
  wrap.className = "msg assistant";

  const body = document.createElement("div");
  body.className = "bubble";

  const stepBar = document.createElement("div");
  stepBar.className = "stream-step-bar";
  const dot = document.createElement("span");
  dot.className = "thinking-dot";
  const stepText = document.createElement("span");
  stepText.textContent = initialStatus;
  stepBar.append(dot, stepText);

  const mdWrap = document.createElement("div");
  mdWrap.className = "md-content stream-cursor";

  body.append(stepBar, mdWrap);
  wrap.appendChild(body);
  box.appendChild(wrap);
  box.scrollTop = box.scrollHeight;

  return {
    wrap,
    body,
    stepBar,
    mdWrap,
    setStatus(text) {
      stepBar.hidden = false;
      stepText.textContent = text;
    },
    setMarkdown(raw) {
      mdWrap.innerHTML = renderSafeMarkdown(raw);
      box.scrollTop = box.scrollHeight;
    },
    finalize({ content, route, askWeb, prevUserQuestion, sources, stopped = false }) {
      stepBar.remove();
      mdWrap.classList.remove("stream-cursor");
      const finalContent = content || (stopped ? "*[หยุดการสร้างคำตอบก่อนได้รับข้อความ]*" : "");
      mdWrap.innerHTML = renderSafeMarkdown(finalContent);
      bindCodeCopyButtons(mdWrap);
      wrap.appendChild(buildAssistantFooter(content, route, sources, stopped));
      if (askWeb && prevUserQuestion && !stopped) {
        wrap.appendChild(buildWebConfirmBar(prevUserQuestion));
      }
      box.scrollTop = box.scrollHeight;
    },
    fail(errMessage) {
      stepBar.remove();
      mdWrap.remove();
      wrap.classList.add("err");
      body.textContent = errMessage;
      box.scrollTop = box.scrollHeight;
    },
  };
}

function buildWebConfirmBar(questionText) {
  const bar = document.createElement("div");
  bar.className = "web-confirm";
  const btnYes = document.createElement("button");
  btnYes.type = "button";
  btnYes.className = "primary";
  btnYes.textContent = "🌐 ค้นหาจากอินเทอร์เน็ต";
  const btnNo = document.createElement("button");
  btnNo.type = "button";
  btnNo.textContent = "ไม่ค้นหา";

  btnYes.addEventListener("click", () => {
    bar.remove();
    sendQuestion(questionText, true);
  });
  btnNo.addEventListener("click", () => bar.remove());
  bar.append(btnYes, btnNo);
  return bar;
}

// ---------- ส่งข้อความแชทแบบ Streaming SSE & ปุ่มหยุด ----------
const input = $("#input");
const stopGenBtn = $("#stop-gen");

function stopActiveGeneration() {
  if (activeAbortController) {
    activeAbortController.abort();
  }
}

if (stopGenBtn) {
  stopGenBtn.addEventListener("click", stopActiveGeneration);
}

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && busy && activeAbortController) {
    stopActiveGeneration();
  }
});

input.addEventListener("input", () => {
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 160) + "px";
});

input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    $("#composer").requestSubmit();
  }
});

async function streamFromBackend(text, allowWeb, signal, streamUi) {
  const payload = { chat_id: currentChatId, message: text, allow_web: Boolean(allowWeb) };
  const res = await fetch("/web/chat/stream", {
    method: "POST",
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify(payload),
    signal,
  });

  if (res.status === 401) {
    showAuth();
    throw new Error("เซสชันหมดอายุ กรุณาเข้าสู่ระบบใหม่");
  }

  if (res.status === 404 || res.status === 405) {
    const fallbackRes = await fetch("/web/chat", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal,
    });
    if (fallbackRes.status === 401) {
      showAuth();
      throw new Error("เซสชันหมดอายุ กรุณาเข้าสู่ระบบใหม่");
    }
    const data = await fallbackRes.json().catch(() => ({}));
    if (!fallbackRes.ok) throw new Error(data.detail || `เกิดข้อผิดพลาด (${fallbackRes.status})`);
    currentChatId = data.chat_id;
    streamUi.finalize({
      content: data.answer || "",
      route: data.route,
      askWeb: Boolean(data.ask_web),
      prevUserQuestion: text,
      sources: data.sources || data.citations || null,
      stopped: false,
    });
    return;
  }

  const contentType = res.headers.get("content-type") || "";
  if (!res.ok) {
    const errData = await res.json().catch(() => ({}));
    throw new Error(errData.detail || `เกิดข้อผิดพลาด (${res.status})`);
  }

  if (!contentType.includes("text/event-stream") || !res.body) {
    const data = await res.json().catch(() => ({}));
    currentChatId = data.chat_id || currentChatId;
    streamUi.finalize({
      content: data.answer || "",
      route: data.route,
      askWeb: Boolean(data.ask_web),
      prevUserQuestion: text,
      sources: data.sources || data.citations || null,
      stopped: false,
    });
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  let accumulated = "";
  let finalRoute = null;
  let finalAskWeb = false;
  let finalSources = null;

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");

      let sepIdx;
      while ((sepIdx = buffer.indexOf("\n\n")) !== -1) {
        const rawBlock = buffer.slice(0, sepIdx);
        buffer = buffer.slice(sepIdx + 2);

        let eventType = "message";
        const dataLines = [];
        for (const line of rawBlock.split("\n")) {
          if (line.startsWith("event:")) eventType = line.slice(6).trim();
          else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
        }
        if (!dataLines.length) continue;
        const rawData = dataLines.join("\n");
        if (rawData === "[DONE]") continue;

        let parsed = null;
        try {
          parsed = JSON.parse(rawData);
        } catch (_) {
          accumulated += rawData;
          streamUi.setMarkdown(accumulated);
          continue;
        }

        const evtKind = parsed.type || eventType;
        if (parsed.chat_id) currentChatId = parsed.chat_id;
        if (parsed.route) finalRoute = parsed.route;
        if (typeof parsed.ask_web === "boolean") finalAskWeb = parsed.ask_web;
        if (parsed.sources || parsed.citations) finalSources = parsed.sources || parsed.citations;

        if (evtKind === "error") {
          throw new Error(parsed.detail || parsed.error || parsed.message || "เกิดข้อผิดพลาดระหว่างสร้างคำตอบ");
        } else if (evtKind === "status" || evtKind === "step") {
          streamUi.setStatus(parsed.message || parsed.step || "กำลังประมวลผล...");
        } else if (evtKind === "token" || evtKind === "delta" || evtKind === "chunk" || parsed.delta || parsed.token) {
          accumulated += parsed.delta ?? parsed.token ?? parsed.content ?? "";
          streamUi.setMarkdown(accumulated);
        } else if (evtKind === "done" || evtKind === "final" || evtKind === "meta") {
          if (typeof parsed.answer === "string" && !accumulated) {
            accumulated = parsed.answer;
          }
        }
      }
    }

    streamUi.finalize({
      content: accumulated,
      route: finalRoute,
      askWeb: finalAskWeb,
      prevUserQuestion: text,
      sources: finalSources,
      stopped: false,
    });
  } catch (err) {
    if (err && err.name === "AbortError") {
      streamUi.finalize({
        content: accumulated,
        route: finalRoute,
        askWeb: false,
        prevUserQuestion: text,
        sources: finalSources,
        stopped: true,
      });
      return;
    }
    throw err;
  }
}

async function sendQuestion(text, allowWeb) {
  if (!text || busy) return;
  busy = true;
  activeAbortController = new AbortController();
  $("#send").hidden = true;
  $("#send").disabled = true;
  if (stopGenBtn) stopGenBtn.hidden = false;

  appendBubble("user", text);
  const streamUi = createStreamingBubble(
    allowWeb ? "🌐 กำลังค้นหาข้อมูลจากอินเทอร์เน็ต..." : "🔍 กำลังวิเคราะห์คำถามและค้นหาข้อมูล..."
  );

  try {
    await streamFromBackend(text, allowWeb, activeAbortController.signal, streamUi);
    await loadChats();
  } catch (err) {
    if (err && err.name === "AbortError") {
      streamUi.finalize({
        content: "",
        route: null,
        askWeb: false,
        prevUserQuestion: text,
        sources: null,
        stopped: true,
      });
    } else {
      streamUi.fail(err.message || "เกิดข้อผิดพลาดในการเชื่อมต่อ");
    }
  } finally {
    busy = false;
    activeAbortController = null;
    if (stopGenBtn) stopGenBtn.hidden = true;
    $("#send").hidden = false;
    $("#send").disabled = false;
    input.focus();
  }
}

$("#composer").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = input.value.trim();
  if (!text || busy) return;
  input.value = "";
  input.style.height = "auto";
  await sendQuestion(text, false);
});

// ---------- ฐานความรู้ (Knowledge Base + Pagination + แยกมุมมอง Admin / User) ----------
function setKbTab(tab) {
  kbActiveTab = tab;
  $$("#kb-view .kb-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  $("#kb-panel-files").hidden = tab !== "files";
  $("#kb-panel-web").hidden = tab !== "web";
  $("#kb-panel-blocked").hidden = tab !== "blocked";
}

$$("#kb-view .kb-tab").forEach((b) => {
  b.addEventListener("click", () => setKbTab(b.dataset.tab));
});

function initKbPageSizeControl() {
  const searchEl = $("#kb-search");
  if (!searchEl || $("#kb-page-size")) return;

  const rightWrap = document.createElement("div");
  rightWrap.className = "kb-toolbar-right";
  searchEl.parentNode.insertBefore(rightWrap, searchEl);

  const lbl = document.createElement("label");
  lbl.className = "kb-pagesize-wrap";
  lbl.innerHTML = "<span>แสดง</span>";

  const sel = document.createElement("select");
  sel.id = "kb-page-size";
  sel.className = "kb-pagesize-select";
  for (const val of [10, 25, 50, 100, 0]) {
    const opt = document.createElement("option");
    opt.value = String(val);
    opt.textContent = val === 0 ? "ทั้งหมด" : `${val} รายการ/หน้า`;
    if (val === kbPageSize) opt.selected = true;
    sel.appendChild(opt);
  }

  sel.addEventListener("change", () => {
    kbPageSize = Number(sel.value);
    try {
      localStorage.setItem("kb_page_size", String(kbPageSize));
    } catch (_) {}
    kbCurrentPage.files = 1;
    kbCurrentPage.web = 1;
    kbCurrentPage.blocked = 1;
    renderKbPanels();
  });

  lbl.appendChild(sel);
  rightWrap.append(lbl, searchEl);
}

initKbPageSizeControl();

$("#kb-search").addEventListener("input", () => {
  kbCurrentPage.files = 1;
  kbCurrentPage.web = 1;
  kbCurrentPage.blocked = 1;
  renderKbPanels();
});

function paginateItems(items, tabKey) {
  const total = items.length;
  if (!kbPageSize || kbPageSize <= 0 || total === 0) {
    kbCurrentPage[tabKey] = 1;
    return {
      slice: items,
      total,
      page: 1,
      totalPages: 1,
      startIdx: total > 0 ? 1 : 0,
      endIdx: total,
    };
  }
  const totalPages = Math.max(1, Math.ceil(total / kbPageSize));
  if (kbCurrentPage[tabKey] > totalPages) kbCurrentPage[tabKey] = totalPages;
  if (kbCurrentPage[tabKey] < 1) kbCurrentPage[tabKey] = 1;

  const page = kbCurrentPage[tabKey];
  const start = (page - 1) * kbPageSize;
  const end = Math.min(start + kbPageSize, total);
  return {
    slice: items.slice(start, end),
    total,
    page,
    totalPages,
    startIdx: start + 1,
    endIdx: end,
  };
}

function renderKbPager(tbody, pageInfo, tabKey) {
  const tableWrap = tbody ? tbody.closest(".kb-table-wrap") : null;
  if (!tableWrap) return;

  const pagerId = `kb-pager-${tabKey}`;
  let pagerEl = document.getElementById(pagerId);
  if (!pagerEl) {
    pagerEl = document.createElement("div");
    pagerEl.id = pagerId;
    pagerEl.className = "kb-pager";
    tableWrap.insertAdjacentElement("afterend", pagerEl);
  }

  pagerEl.replaceChildren();
  if (pageInfo.total === 0) {
    pagerEl.hidden = true;
    return;
  }
  pagerEl.hidden = false;

  const info = document.createElement("div");
  info.className = "kb-pager-info";
  info.textContent = `แสดง ${pageInfo.startIdx.toLocaleString()}–${pageInfo.endIdx.toLocaleString()} จากทั้งหมด ${pageInfo.total.toLocaleString()} รายการ (หน้า ${pageInfo.page}/${pageInfo.totalPages})`;

  const btns = document.createElement("div");
  btns.className = "kb-pager-btns";

  const addPageBtn = (label, targetPage, disabled = false, active = false) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "kb-page-btn" + (active ? " active" : "");
    b.textContent = label;
    b.disabled = disabled;
    b.addEventListener("click", () => {
      kbCurrentPage[tabKey] = targetPage;
      renderKbPanels();
    });
    btns.appendChild(b);
  };

  addPageBtn("«", 1, pageInfo.page <= 1);
  addPageBtn("‹ ก่อนหน้า", pageInfo.page - 1, pageInfo.page <= 1);

  const { page, totalPages } = pageInfo;
  const pagesToShow = [];
  for (let p = 1; p <= totalPages; p++) {
    if (p === 1 || p === totalPages || (p >= page - 2 && p <= page + 2)) {
      pagesToShow.push(p);
    }
  }

  let prevP = 0;
  for (const p of pagesToShow) {
    if (prevP && p - prevP > 1) {
      const dots = document.createElement("span");
      dots.className = "kb-page-dots";
      dots.textContent = "…";
      btns.appendChild(dots);
    }
    addPageBtn(String(p), p, false, p === page);
    prevP = p;
  }

  addPageBtn("ถัดไป ›", pageInfo.page + 1, pageInfo.page >= totalPages);
  addPageBtn("»", totalPages, pageInfo.page >= totalPages);

  pagerEl.append(info, btns);
}

async function openKb() {
  showMainView("kb");
  $("#kb-msg").textContent = "";
  guardSearchInputsAgainstAutofill();
  if ($("#kb-search")) $("#kb-search").value = "";
  if (chats.length === 0) await loadChats().catch(() => {});
  renderChatList();
  await loadKb();
}

function stopKbPolling() {
  if (kbPollTimer) {
    clearTimeout(kbPollTimer);
    kbPollTimer = null;
  }
}

function updateLiveBanner(processingCount) {
  const banner = $("#kb-live-banner");
  const text = $("#kb-live-text");
  if (!banner || !text) return;

  if (kbIsUploading) {
    banner.hidden = false;
    text.textContent = "กำลังอัปโหลดไฟล์ขึ้นเซิร์ฟเวอร์...";
  } else if (kbIsCrawling) {
    banner.hidden = false;
    text.textContent = "กำลังดึงหน้าประกาศจากเว็บไซต์ (Crawl) กรุณารอสักครู่...";
  } else if (processingCount > 0) {
    banner.hidden = false;
    text.textContent = `กำลังสกัดข้อความและสร้างเวกเตอร์ค้นหา (${processingCount} รายการ)...`;
  } else {
    banner.hidden = true;
  }
}

async function loadKb() {
  stopKbPolling();
  const data = await api("GET", "/knowledge");
  if (typeof data.kb_admin_only === "boolean") {
    kbAdminOnlyUpload = data.kb_admin_only;
  }
  applyKbRbacUI();

  const exts = (data.allowed_exts || []).join(" ");
  $("#kb-file").accept = (data.allowed_exts || []).join(",");
  $("#kb-hint").textContent = `รองรับ ${exts} · ขนาดไม่เกิน ${data.max_mb} MB ต่อไฟล์ (PDF สแกนจะ OCR อัตโนมัติ)`;

  kbDocsCache = data.documents || [];
  const isAdmin = Boolean(currentUser && currentUser.is_admin);
  if (data.crawl && isAdmin) {
    $("#kb-crawl-box").hidden = false;
    $("#tab-btn-blocked").hidden = false;
    kbBlockedCache = data.crawl.blocked_pdfs || [];
    syncAutoCrawlUiFromData(data.crawl);
  } else {
    $("#kb-crawl-box").hidden = true;
    $("#tab-btn-blocked").hidden = true;
    kbBlockedCache = [];
  }

  renderKbPanels();
  const processingCount = kbDocsCache.filter((d) => d.status === "processing").length;
  updateLiveBanner(processingCount);
  if (processingCount > 0 && !$("#kb-view").hidden) {
    kbPollTimer = setTimeout(() => loadKb().catch(() => {}), 1500);
  }
}

function renderKbPanels() {
  initKbPageSizeControl();
  const q = ($("#kb-search").value || "").trim().toLowerCase();
  const fileDocs = kbDocsCache.filter((d) => d.kind !== "url");
  const webDocs = kbDocsCache.filter((d) => d.kind === "url");

  $("#badge-files").textContent = String(fileDocs.length);
  $("#badge-web").textContent = String(webDocs.length);
  $("#badge-blocked").textContent = String(kbBlockedCache.length);

  const filterFn = (d) =>
    !q ||
    (d.filename || "").toLowerCase().includes(q) ||
    (d.source_url || "").toLowerCase().includes(q) ||
    (d.note || "").toLowerCase().includes(q) ||
    (d.embedding_model || "").toLowerCase().includes(q);

  const filteredFiles = fileDocs.filter(filterFn);
  const filteredWeb = webDocs.filter(filterFn);
  const filteredBlocked = kbBlockedCache.filter((b) => {
    if (!q) return true;
    const srcPage = b.source_page || b.from_page || "";
    const matchedDoc = srcPage ? kbDocsCache.find((d) => d.source_url === srcPage) : null;
    const hay = [
      srcPage,
      b.blocked_url,
      b.download_url,
      b.url,
      matchedDoc ? matchedDoc.filename : "",
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return hay.includes(q);
  });

  const filesPage = paginateItems(filteredFiles, "files");
  renderDocTable($("#kb-rows-files"), filesPage.slice, "files");
  renderKbPager($("#kb-rows-files"), filesPage, "files");

  const webPage = paginateItems(filteredWeb, "web");
  renderDocTable($("#kb-rows-web"), webPage.slice, "web");
  renderKbPager($("#kb-rows-web"), webPage, "web");

  const blockedPage = paginateItems(filteredBlocked, "blocked");
  renderBlockedTable($("#kb-rows-blocked"), blockedPage.slice);
  renderKbPager($("#kb-rows-blocked"), blockedPage, "blocked");
}

const STATUS_LABEL = { processing: "กำลังประมวลผล...", ready: "พร้อมใช้", failed: "ล้มเหลว" };

function fmtDate(ts) {
  if (!ts) return "-";
  return new Date(ts * 1000).toLocaleDateString("th-TH", {
    day: "numeric",
    month: "numeric",
    year: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function renderDocTable(tbody, docs, modeType) {
  tbody.replaceChildren();
  const isAdmin = Boolean(currentUser && currentUser.is_admin);

  if (docs.length === 0) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = isAdmin ? 6 : 3;
    td.className = "meta";
    td.style.textAlign = "center";
    td.style.padding = "28px";
    td.textContent = modeType === "web" ? "ยังไม่มีข้อมูลประกาศที่ดึงจากเว็บไซต์" : "ยังไม่มีเอกสารที่อัปโหลด";
    tr.appendChild(td);
    tbody.appendChild(tr);
    return;
  }

  for (const d of docs) {
    const tr = document.createElement("tr");
    const nameTd = document.createElement("td");
    nameTd.className = "col-name";
    const titleDiv = document.createElement("div");
    titleDiv.className = "doc-title";
    titleDiv.textContent = modeType === "web" ? String(d.filename || "").replace(/\.txt$/i, "") : d.filename;
    nameTd.appendChild(titleDiv);

    const safeSourceUrl = sanitizeHttpUrl(d.source_url);
    if (safeSourceUrl) {
      const link = document.createElement("a");
      link.href = safeSourceUrl;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.className = "doc-sublink";
      link.textContent = safeSourceUrl;
      nameTd.appendChild(link);
    } else if (isAdmin && (d.size_bytes || d.size)) {
      const bytes = d.size_bytes || d.size;
      const sizeSub = document.createElement("div");
      sizeSub.className = "doc-sublink";
      sizeSub.textContent = `ขนาด ${Math.max(1, Math.round(bytes / 1024))} KB`;
      nameTd.appendChild(sizeSub);
    }

    const st = document.createElement("td");
    st.className = "col-status";
    const badge = document.createElement("span");
    badge.className = `status ${d.status}`;
    badge.textContent = STATUS_LABEL[d.status] || d.status;
    st.appendChild(badge);
    if (isAdmin && d.error) {
      const err = document.createElement("div");
      err.className = "error";
      err.textContent = d.error;
      st.appendChild(err);
    }

    const when = document.createElement("td");
    when.className = "col-date";
    when.textContent = fmtDate(d.created_at);

    if (!isAdmin) {
      tr.append(nameTd, st, when);
      tbody.appendChild(tr);
      continue;
    }

    const ch = document.createElement("td");
    ch.className = "col-chunks";
    if (d.status === "ready") {
      let detail = `${d.chunks} ชิ้น`;
      if (d.ocr_pages > 0) detail += ` · OCR ${d.ocr_pages} หน้า`;
      if (d.note) detail += ` · ${d.note}`;
      const detailDiv = document.createElement("div");
      detailDiv.textContent = detail;
      ch.appendChild(detailDiv);

      if (d.embedding_model) {
        const embTag = document.createElement("div");
        embTag.className = "emb-model-tag";
        embTag.textContent = `🧬 Embedding: ${d.embedding_model}`;
        ch.appendChild(embTag);
      }
    } else {
      ch.textContent = "-";
    }

    const who = document.createElement("td");
    who.className = "col-owner";
    who.textContent = d.owner || "-";

    const act = document.createElement("td");
    act.className = "col-act";
    if (d.can_delete) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "danger";
      btn.textContent = "ลบ";
      btn.addEventListener("click", async () => {
        const ok = await uiConfirm(`ลบเอกสาร "${d.filename}" ออกจากฐานความรู้หรือไม่?`, "ลบเอกสาร", true);
        if (!ok) return;
        try {
          await api("DELETE", `/knowledge/${d.id}`);
          await loadKb();
        } catch (err) {
          $("#kb-msg").textContent = err.message;
        }
      });
      act.appendChild(btn);
    }

    tr.append(nameTd, st, ch, who, when, act);
    tbody.appendChild(tr);
  }
}

function renderBlockedTable(tbody, items) {
  if (!tbody) return;
  tbody.replaceChildren();
  if (items.length === 0) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 3;
    td.className = "meta";
    td.style.textAlign = "center";
    td.style.padding = "28px";
    td.textContent = "ไม่มีรายการไฟล์แนบ PDF ที่ติดสิทธิ์ robots.txt";
    tr.appendChild(td);
    tbody.appendChild(tr);
    return;
  }

  for (const item of items) {
    const tr = document.createElement("tr");

    const srcTd = document.createElement("td");
    srcTd.className = "col-src-page";
    const srcUrl = item.source_page || item.from_page || item.source_url || "";
    const matchedDoc = srcUrl ? kbDocsCache.find((d) => d.source_url === srcUrl) : null;
    const docTitle = matchedDoc && matchedDoc.filename ? matchedDoc.filename.replace(/\.txt$/i, "") : "";

    if (docTitle) {
      const titleDiv = document.createElement("div");
      titleDiv.className = "doc-title";
      titleDiv.textContent = docTitle;
      srcTd.appendChild(titleDiv);
    }

    const safeFrom = sanitizeHttpUrl(srcUrl);
    if (safeFrom) {
      const a = document.createElement("a");
      a.href = safeFrom;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.className = "doc-sublink";
      a.textContent = safeFrom;
      srcTd.appendChild(a);
    } else if (!docTitle) {
      srcTd.textContent = "-";
    }

    const pdfTd = document.createElement("td");
    pdfTd.className = "col-pdf-file";
    const pdfUrl = item.blocked_url || item.download_url || item.url || "";
    let fileName = "ไฟล์แนบ.pdf";
    if (pdfUrl) {
      try {
        const lastPart = pdfUrl.split("/").pop().split("?")[0];
        if (lastPart) fileName = decodeURIComponent(lastPart);
      } catch (_) {
        fileName = pdfUrl.split("/").pop() || "ไฟล์แนบ.pdf";
      }
    }
    const fnDiv = document.createElement("div");
    fnDiv.className = "doc-title";
    fnDiv.textContent = fileName;
    const subDiv = document.createElement("div");
    subDiv.className = "doc-sublink";
    subDiv.textContent = pdfUrl;
    pdfTd.append(fnDiv, subDiv);

    const actTd = document.createElement("td");
    actTd.className = "col-act";
    const safeDl = sanitizeHttpUrl(item.download_url || item.blocked_url || item.url);
    if (safeDl) {
      const dlLink = document.createElement("a");
      dlLink.href = safeDl;
      dlLink.target = "_blank";
      dlLink.rel = "noopener noreferrer";
      dlLink.className = "btn-link";
      dlLink.textContent = "ดาวน์โหลด PDF";
      actTd.appendChild(dlLink);
    }

    tr.append(srcTd, pdfTd, actTd);
    tbody.appendChild(tr);
  }
}

$("#open-kb").addEventListener("click", () => openKb().catch((err) => uiAlert(err.message)));

$("#kb-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const files = Array.from($("#kb-file").files);
  if (files.length === 0) return;

  if (kbAdminOnlyUpload && !(currentUser && currentUser.is_admin)) {
    $("#kb-msg").textContent = "เฉพาะผู้ดูแลระบบ (Admin) เท่านั้นที่อัปโหลดเอกสารเข้าคลังความรู้กลางได้";
    return;
  }

  $("#kb-msg").textContent = "";
  $("#kb-submit").disabled = true;
  kbIsUploading = true;
  updateLiveBanner(0);

  const errors = [];
  for (let i = 0; i < files.length; i++) {
    const f = files[i];
    $("#kb-submit").textContent = `กำลังอัปโหลด (${i + 1}/${files.length})...`;
    const fd = new FormData();
    fd.append("file", f);
    try {
      const res = await fetch("/web/knowledge/upload", { method: "POST", credentials: "same-origin", body: fd });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) errors.push(`${f.name}: ${data.detail || res.status}`);
    } catch (err) {
      errors.push(`${f.name}: ${err.message}`);
    }
  }
  $("#kb-file").value = "";
  $("#kb-submit").disabled = false;
  $("#kb-submit").textContent = "อัปโหลดไฟล์";
  kbIsUploading = false;
  if (errors.length) $("#kb-msg").textContent = errors.join(" | ");
  await loadKb();
});

$("#kb-crawl-btn").addEventListener("click", async () => {
  const url = $("#kb-crawl-url").value.trim();
  if (!url) return;
  const btn = $("#kb-crawl-btn");
  const st = $("#kb-crawl-status");
  $("#kb-msg").textContent = "";
  btn.disabled = true;
  btn.textContent = "กำลังดึงข้อมูล...";
  st.textContent = "";
  kbIsCrawling = true;
  updateLiveBanner(0);

  try {
    const res = await api("POST", "/knowledge/crawl", { base_url: url });
    st.textContent = `เริ่มดึงข้อมูลจาก ${res.base_url || url} แล้ว (ลิงก์ PDF ที่ติดสิทธิ์ robots.txt ปัจจุบัน ${res.blocked_count} รายการ)`;
  } catch (err) {
    $("#kb-msg").textContent = err.message;
  } finally {
    kbIsCrawling = false;
    btn.disabled = false;
    btn.textContent = "ดึงข้อมูลใหม่";
    await loadKb();
  }
});

function syncAutoCrawlUiFromData(crawlObj) {
  if (!crawlObj) return;
  if (typeof crawlObj.auto_crawl_enabled === "boolean") {
    autoCrawlEnabled = crawlObj.auto_crawl_enabled;
  }
  if (crawlObj.auto_crawl_interval_hours) {
    autoCrawlIntervalHours = Number(crawlObj.auto_crawl_interval_hours) || 24;
  }
  autoCrawlNextRunTs = crawlObj.auto_crawl_next_run || null;

  if ($("#chk-auto-crawl")) $("#chk-auto-crawl").checked = autoCrawlEnabled;
  if ($("#sel-crawl-interval")) {
    const strVal = String(autoCrawlIntervalHours);
    if (Array.from($("#sel-crawl-interval").options).some((o) => o.value === strVal)) {
      $("#sel-crawl-interval").value = strVal;
    }
  }
  renderAutoCrawlMeta(crawlObj.auto_crawl_last_run);
}

function renderAutoCrawlMeta(lastRunTs = null) {
  const metaEl = $("#kb-autocrawl-meta");
  if (!metaEl) return;
  if (!autoCrawlEnabled) {
    metaEl.textContent = "สถานะ: ปิดการดึงอัตโนมัติตามเวลา";
    return;
  }
  const parts = [`สถานะ: เปิดดึงอัตโนมัติทุก ${autoCrawlIntervalHours} ชั่วโมง`];
  if (lastRunTs) parts.push(`ดึงล่าสุด: ${fmtDate(lastRunTs)}`);
  if (autoCrawlNextRunTs) parts.push(`รอบถัดไป: ${fmtDate(autoCrawlNextRunTs)}`);
  metaEl.textContent = parts.join(" · ");
}

if ($("#btn-save-autocrawl")) {
  $("#btn-save-autocrawl").addEventListener("click", async () => {
    const enabled = Boolean($("#chk-auto-crawl") && $("#chk-auto-crawl").checked);
    const interval = Number($("#sel-crawl-interval") ? $("#sel-crawl-interval").value : 24) || 24;
    const btn = $("#btn-save-autocrawl");
    btn.disabled = true;
    $("#kb-msg").textContent = "";
    try {
      const curSettings = await api("GET", "/settings");
      const nextRun = enabled ? Math.floor(Date.now() / 1000) + interval * 3600 : null;
      const updated = await api("PUT", "/settings", {
        ...curSettings,
        auto_crawl_enabled: enabled,
        auto_crawl_interval_hours: interval,
        auto_crawl_next_run: nextRun,
      });
      autoCrawlEnabled = Boolean(updated.auto_crawl_enabled ?? enabled);
      autoCrawlIntervalHours = Number(updated.auto_crawl_interval_hours || interval);
      autoCrawlNextRunTs = updated.auto_crawl_next_run || nextRun;
      renderAutoCrawlMeta(updated.auto_crawl_last_run);
    } catch (err) {
      $("#kb-msg").textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  });
}

// ---------- หน้าตั้งค่าระบบ (Settings: Connections / Models / Users) ----------
const EMBEDDING_PRESETS = {
  huggingface: { size: 500, overlap: 50, k: 5, dist: 0.67, label: "MiniLM (500 / 50 / 5)" },
  matcha: { size: 1000, overlap: 120, k: 4, dist: 0.7, label: "Qwen3 / BGE-M3 (1000 / 120 / 4)" },
  openrouter: { size: 1000, overlap: 120, k: 4, dist: 0.7, label: "OpenAI-Small (1000 / 120 / 4)" },
  gemini: { size: 800, overlap: 100, k: 5, dist: 0.67, label: "Gemini (800 / 100 / 5)" },
  custom: { size: 1000, overlap: 120, k: 4, dist: 0.7, label: "Custom (1000 / 120 / 4)" },
};

function setSettingsTab(tab) {
  $$(".st-main-tab").forEach((b) => b.classList.toggle("active", b.dataset.stTab === tab));
  if ($("#st-panel-connections")) $("#st-panel-connections").hidden = tab !== "connections";
  if ($("#st-panel-models")) $("#st-panel-models").hidden = tab !== "models";
  if ($("#st-panel-users")) $("#st-panel-users").hidden = tab !== "users";
  if (tab === "users") {
    ensureUsersExtraControls();
    guardSearchInputsAgainstAutofill();
    if ($("#users-search")) {
      $("#users-search").value = "";
      $("#users-search").readOnly = true;
    }
    loadUsers().catch((e) => ($("#st-msg").textContent = e.message));
  }
}

$$(".st-main-tab").forEach((btn) => {
  btn.addEventListener("click", () => setSettingsTab(btn.dataset.stTab));
});

function updatePresetButtonLabel() {
  const btn = $("#st-preset-btn");
  if (!btn || !$("#st-emb-provider")) return;
  const prov = $("#st-emb-provider").value || "huggingface";
  const p = EMBEDDING_PRESETS[prov] || EMBEDDING_PRESETS.huggingface;
  btn.textContent = `ใช้ค่าแนะนำ ${p.label}`;
}

function syncProviderBoxes() {
  const llmProv = $("#st-llm-provider") ? $("#st-llm-provider").value : "matcha";
  $$("[data-llm-box]").forEach((el) => {
    el.hidden = el.dataset.llmBox !== llmProv;
  });

  const embProv = $("#st-emb-provider") ? $("#st-emb-provider").value : "huggingface";
  $$("[data-emb-box]").forEach((el) => {
    el.hidden = el.dataset.embBox !== embProv;
  });

  const ocrProv = $("#st-ocr-provider") ? $("#st-ocr-provider").value : "tesseract";
  const ocrBox = document.querySelector('[data-ocr-box="vision"]');
  if (ocrBox) ocrBox.hidden = ocrProv !== "vision";

  const searchMode = $("#st-search-mode") ? $("#st-search-mode").value : "hybrid";
  if ($("#st-hybrid-alpha-box")) {
    $("#st-hybrid-alpha-box").hidden = searchMode !== "hybrid";
  }

  updatePresetButtonLabel();
}

if ($("#st-llm-provider")) $("#st-llm-provider").addEventListener("change", syncProviderBoxes);
if ($("#st-emb-provider")) $("#st-emb-provider").addEventListener("change", syncProviderBoxes);
if ($("#st-ocr-provider")) $("#st-ocr-provider").addEventListener("change", syncProviderBoxes);
if ($("#st-search-mode")) $("#st-search-mode").addEventListener("change", syncProviderBoxes);

function fillSelectWithModels(selectEl, models, currentValue, filterFn) {
  if (!selectEl) return;
  selectEl.replaceChildren();
  const arr = Array.isArray(models)
    ? models
    : models && Array.isArray(models.models)
    ? models.models
    : [];
  const list = filterFn ? arr.filter(filterFn) : arr;
  const finalItems = list.length ? [...list] : [...arr];
  if (currentValue && !finalItems.includes(currentValue)) {
    finalItems.unshift(currentValue);
  }
  for (const m of finalItems) {
    const opt = document.createElement("option");
    opt.value = m;
    opt.textContent = m;
    if (m === currentValue) opt.selected = true;
    selectEl.appendChild(opt);
  }
}

async function openSettings() {
  stopKbPolling();
  showMainView("settings");
  setSettingsTab("connections");
  $("#st-msg").textContent = "";
  $("#st-ok").hidden = true;
  if ($("#st-test-llm-res")) $("#st-test-llm-res").hidden = true;
  if ($("#st-test-emb-res")) $("#st-test-emb-res").hidden = true;
  if ($("#st-test-ocr-res")) $("#st-test-ocr-res").hidden = true;
  if (chats.length === 0) await loadChats().catch(() => {});
  if (kbDocsCache.length === 0) {
    await api("GET", "/knowledge")
      .then((k) => {
        kbDocsCache = k.documents || [];
      })
      .catch(() => {});
  }
  renderChatList();
  const s = await api("GET", "/settings");
  populateSettingsForm(s);
}

function populateSettingsForm(s) {
  currentSettingsCache = s || {};
  matchaModelsCache = Array.isArray(s.matcha_models)
    ? s.matcha_models
    : s.matcha_models && Array.isArray(s.matcha_models.models)
    ? s.matcha_models.models
    : [];

  $("#st-llm-provider").value = s.llm_provider || "matcha";
  fillSelectWithModels(
    $("#st-matcha-model"),
    matchaModelsCache,
    s.matcha_model || "gpt-4o-mini",
    (m) => !m.toLowerCase().includes("embedding") && !m.toLowerCase().includes("rerank")
  );
  if ($("#st-openrouter-model")) $("#st-openrouter-model").value = s.openrouter_model || "openai/gpt-4o-mini";
  $("#st-groq-model").value = s.groq_model || "";
  $("#st-gemini-model").value = s.gemini_model || "";
  if ($("#st-custom-url")) $("#st-custom-url").value = s.custom_base_url || "";
  if ($("#st-custom-model")) $("#st-custom-model").value = s.custom_model || "";
  $("#st-temperature").value = s.temperature ?? 0.1;

  $("#st-emb-provider").value = s.embedding_provider || "huggingface";
  $("#st-hf-emb").value = s.hf_embedding_model || "";
  fillSelectWithModels(
    $("#st-matcha-emb"),
    matchaModelsCache,
    s.matcha_embedding_model || "Qwen3-Embedding-4B",
    (m) => m.toLowerCase().includes("embed") || m.toLowerCase().includes("bge")
  );
  if ($("#st-openrouter-emb")) $("#st-openrouter-emb").value = s.openrouter_embedding_model || "openai/text-embedding-3-small";
  $("#st-gemini-emb").value = s.gemini_embedding_model || "";
  if ($("#st-custom-emb")) $("#st-custom-emb").value = s.custom_embedding_model || "bge-m3";

  $("#st-chunk-size").value = s.chunk_size ?? 500;
  $("#st-chunk-overlap").value = s.chunk_overlap ?? 50;
  $("#st-top-k").value = s.top_k ?? 5;
  $("#st-max-dist").value = s.kb_max_distance ?? 0.67;
  if ($("#st-search-mode")) $("#st-search-mode").value = s.search_mode || "hybrid";
  if ($("#st-hybrid-alpha")) $("#st-hybrid-alpha").value = s.hybrid_alpha ?? 0.65;

  if (typeof s.auto_crawl_enabled === "boolean") autoCrawlEnabled = s.auto_crawl_enabled;
  if (s.auto_crawl_interval_hours) autoCrawlIntervalHours = Number(s.auto_crawl_interval_hours) || 24;
  autoCrawlNextRunTs = s.auto_crawl_next_run || null;

  $("#st-ocr-provider").value = s.ocr_provider || "tesseract";
  fillSelectWithModels(
    $("#st-ocr-model"),
    matchaModelsCache,
    s.ocr_vision_model || "ict-vllm/typhoon-ocr-1-5",
    (m) =>
      m.toLowerCase().includes("ocr") ||
      m.toLowerCase().includes("vl") ||
      m.toLowerCase().includes("4o") ||
      m.toLowerCase().includes("vision")
  );

  $("#st-search-domains").value = s.search_allowed_domains || "";
  const crawlDoms = s.crawl_domains || [];
  $("#st-crawl-domains").value = crawlDoms.join(", ");
  if ($("#kb-crawl-url") && !$("#kb-crawl-url").value && crawlDoms.length > 0) {
    const firstDom = crawlDoms[0];
    $("#kb-crawl-url").value = firstDom.startsWith("http") ? firstDom : `https://${firstDom}`;
  }
  $("#st-rebuild-warn").hidden = !s.needs_rebuild;

  if (typeof s.allow_registration === "boolean") allowPublicSignup = s.allow_registration;
  if (typeof s.kb_admin_only === "boolean") kbAdminOnlyUpload = s.kb_admin_only;
  if (typeof s.require_admin_approval === "boolean") requireAdminApproval = s.require_admin_approval;

  ensureUsersExtraControls();
  if ($("#chk-allow-signup")) $("#chk-allow-signup").checked = allowPublicSignup;
  if ($("#chk-kb-admin-only")) $("#chk-kb-admin-only").checked = kbAdminOnlyUpload;
  if ($("#chk-require-approval")) $("#chk-require-approval").checked = requireAdminApproval;
  if ($("#smtp-host")) $("#smtp-host").value = s.smtp_host || "";
  if ($("#smtp-port")) $("#smtp-port").value = s.smtp_port || 587;
  if ($("#smtp-user")) $("#smtp-user").value = s.smtp_user || "";
  if ($("#smtp-from")) $("#smtp-from").value = s.smtp_from || "";
  if ($("#admin-notify-email")) $("#admin-notify-email").value = s.admin_notify_email || "";
  if ($("#smtp-pass")) {
    $("#smtp-pass").value = "";
    $("#smtp-pass").placeholder = s.smtp_has_pass
      ? "ตั้งรหัสผ่านแล้ว (เว้นว่างหากใช้รหัสเดิม)"
      : "รหัสผ่านแอป 16 หลัก (เช่น xxxx xxxx xxxx xxxx)";
  }

  syncSignupVisibility();
  applyKbRbacUI();
  syncProviderBoxes();
  renderTablesSettings(s.tables || []);
  renderConnectionsList(s);
}

// ---------- แสดงรายการตาราง Excel / CSV พร้อมคำเตือนตัวหนาสีแดง ----------
function renderTablesSettings(tables) {
  const box = $("#st-tables-list");
  if (!box) return;
  box.replaceChildren();
  if (!Array.isArray(tables) || tables.length === 0) {
    const empty = document.createElement("div");
    empty.className = "meta";
    empty.textContent = "ยังไม่มีไฟล์ตาราง (Excel / CSV) ในฐานความรู้";
    box.appendChild(empty);
    return;
  }

  for (const t of tables) {
    const row = document.createElement("div");
    row.className = "st-table-item";

    const tblName = t.table_name || t.name || t.table || t.id || "";
    const matchedDoc = t.doc_id ? kbDocsCache.find((d) => d.id === t.doc_id) : null;
    const srcName =
      t.filename ||
      t.source ||
      t.file ||
      t.doc_name ||
      (matchedDoc ? matchedDoc.filename : "") ||
      tblName ||
      "ไฟล์ตาราง";
    const sheetName = t.sheet || t.label || t.sheet_name || "";
    const rowCount =
      t.row_count ??
      t.rows ??
      t.count ??
      t.total_rows ??
      (Array.isArray(t.data) ? t.data.length : 0);

    const head = document.createElement("div");
    head.className = "doc-title";
    head.textContent = `${srcName}${sheetName ? " (" + sheetName + ")" : ""} — ${Number(rowCount).toLocaleString()} แถว [ตาราง ${tblName}]`;

    const sub = document.createElement("div");
    sub.className = "meta";
    sub.style.color = "#dc2626";
    sub.style.fontWeight = "700";
    sub.style.fontSize = "13.5px";
    sub.textContent = "เลือกคอลัมน์ที่เป็นข้อความยาว เพื่อนำมาหั่นทำเวกเตอร์ค้นหาความหมาย:";

    const colsWrap = document.createElement("div");
    colsWrap.className = "st-cols-wrap";

    const rawSelected = t.text_columns || t.narrative || t.narrative_columns || [];
    const selectedSet = new Set(rawSelected.map((x) => String(x)));
    const checks = [];

    const colList = t.columns || t.cols || t.schema || [];
    for (let idx = 0; idx < colList.length; idx++) {
      const c = colList[idx];
      const isObj = c && typeof c === "object";
      const colLabel = isObj
        ? c.orig || c.name || c.label || c.header || c.column || c.sql || `col_${idx + 1}`
        : String(c);
      const colSql = isObj ? c.sql || c.sql_name || colLabel : colLabel;
      const colType = isObj
        ? c.type || c.dtype || c.sql_type || (Array.isArray(t.types) ? t.types[idx] : "TEXT")
        : Array.isArray(t.types) && t.types[idx]
        ? t.types[idx]
        : "TEXT";

      const lbl = document.createElement("label");
      lbl.className = "st-col-chk";
      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.value = colLabel;
      chk.checked =
        selectedSet.has(String(colLabel)) ||
        selectedSet.has(String(colSql)) ||
        selectedSet.has(String(idx)) ||
        Boolean(isObj && (c.narrative || c.selected || c.is_narrative));
      checks.push(chk);
      lbl.append(chk, document.createTextNode(` ${colLabel} (${colType})`));
      colsWrap.appendChild(lbl);
    }

    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.className = "btn-secondary";
    saveBtn.textContent = "บันทึกคอลัมน์และสร้างเวกเตอร์ตารางนี้ใหม่";
    saveBtn.addEventListener("click", async () => {
      if (!tblName) return;
      saveBtn.disabled = true;
      const chosen = checks.filter((c) => c.checked).map((c) => c.value);
      try {
        await api("PUT", `/settings/tables/${tblName}`, {
          text_columns: chosen,
          narrative: chosen,
        });
        $("#st-ok").textContent = `อัปเดตคอลัมน์ของตาราง ${srcName} และส่งเข้าคิวสร้างเวกเตอร์ใหม่แล้ว`;
        $("#st-ok").hidden = false;
      } catch (e) {
        $("#st-msg").textContent = e.message;
      } finally {
        saveBtn.disabled = false;
      }
    });

    row.append(head, sub, colsWrap, saveBtn);
    box.appendChild(row);
  }
}

function collectFormModelParams() {
  return {
    llm_provider: $("#st-llm-provider").value,
    matcha_model: $("#st-matcha-model").value,
    openrouter_model: $("#st-openrouter-model") ? $("#st-openrouter-model").value.trim() : "",
    groq_model: $("#st-groq-model").value.trim(),
    gemini_model: $("#st-gemini-model").value.trim(),
    custom_base_url: $("#st-custom-url") ? $("#st-custom-url").value.trim() : "",
    custom_model: $("#st-custom-model") ? $("#st-custom-model").value.trim() : "",
    embedding_provider: $("#st-emb-provider").value,
    hf_embedding_model: $("#st-hf-emb").value.trim(),
    matcha_embedding_model: $("#st-matcha-emb").value,
    openrouter_embedding_model: $("#st-openrouter-emb") ? $("#st-openrouter-emb").value.trim() : "",
    gemini_embedding_model: $("#st-gemini-emb").value.trim(),
    custom_embedding_model: $("#st-custom-emb") ? $("#st-custom-emb").value.trim() : "",
    ocr_provider: $("#st-ocr-provider") ? $("#st-ocr-provider").value : "tesseract",
    ocr_vision_model: $("#st-ocr-model") ? $("#st-ocr-model").value : "",
  };
}

async function runConnectionTest(target, btn, resEl) {
  if (!btn || !resEl) return;
  const origLabel = btn.textContent;
  btn.disabled = true;
  btn.textContent = "กำลังทดสอบ...";
  resEl.hidden = false;
  resEl.className = "st-test-res";
  resEl.textContent = "กำลังส่งคำขอทดสอบไปยังผู้ให้บริการ...";
  try {
    const r = await api("POST", "/settings/test", { target, ...collectFormModelParams() });
    resEl.classList.add("ok");
    if (target === "llm") {
      resEl.textContent = `✓ เชื่อมต่อสำเร็จ (${r.provider} / ${r.model}) — ตอบกลับ: "${r.reply}" (${r.ms} ms)`;
    } else if (target === "ocr") {
      resEl.textContent = `✓ ทดสอบ OCR สำเร็จ (${r.provider} / ${r.model}) — อ่านข้อความได้: "${r.reply}" (${r.ms} ms)`;
    } else {
      resEl.textContent = `✓ เชื่อมต่อสำเร็จ (${r.provider} / ${r.model}) — เวกเตอร์ขนาด ${r.dimensions} มิติ (${r.ms} ms)`;
    }
  } catch (e) {
    resEl.classList.add("err");
    resEl.textContent = `✗ ${e.message}`;
  } finally {
    btn.disabled = false;
    btn.textContent = origLabel;
  }
}

if ($("#st-test-llm-btn")) $("#st-test-llm-btn").addEventListener("click", () => runConnectionTest("llm", $("#st-test-llm-btn"), $("#st-test-llm-res")));
if ($("#st-test-emb-btn")) $("#st-test-emb-btn").addEventListener("click", () => runConnectionTest("embedding", $("#st-test-emb-btn"), $("#st-test-emb-res")));
if ($("#st-test-ocr-btn")) $("#st-test-ocr-btn").addEventListener("click", () => runConnectionTest("ocr", $("#st-test-ocr-btn"), $("#st-test-ocr-res")));

if ($("#st-probe-btn")) {
  $("#st-probe-btn").addEventListener("click", async () => {
    const url = $("#st-probe-url").value.trim();
    const btn = $("#st-probe-btn");
    const resEl = $("#st-probe-res");
    if (!url || !resEl) return;
    btn.disabled = true;
    btn.textContent = "กำลังตรวจสอบ...";
    resEl.hidden = false;
    resEl.textContent = "กำลังดึง robots.txt และตรวจสอบหน้าเว็บ...";
    try {
      const r = await api("POST", "/settings/probe", { url });
      const lines = [
        `🌐 โดเมน: ${r.domain} (HTTP ${r.page_status})`,
        `📄 บันทึกไฟล์ robots.txt แล้วที่: ${r.saved_robots_file} (HTTP ${r.robots_status})`,
        `🤖 สิทธิ์ดึงหน้านี้ตามกฎ robots.txt: ${r.can_fetch_target ? "อนุญาต (Allowed) ✓" : "ไม่อนุญาต (Blocked) ✗"}`,
        `   • Allow (${r.allow_rules.length}): ${r.allow_rules.join(", ") || "-"}`,
        `   • Disallow (${r.disallow_rules.length}): ${r.disallow_rules.join(", ") || "-"}`,
        `📝 ข้อความที่ดึงได้ด้วย HTTP ปกติ: ${r.text_chars.toLocaleString()} ตัวอักษร | ลิงก์ในหน้า: ${r.same_domain_links_count} ลิงก์`,
        `📎 ไฟล์แนบ/ลิงก์ดาวน์โหลดที่พบ: ${r.attachment_count} รายการ`,
      ];
      if (r.pdf_links && r.pdf_links.length) {
        lines.push("   ตัวอย่างลิงก์ PDF/ดาวน์โหลด:");
        for (const p of r.pdf_links.slice(0, 5)) lines.push(`   - ${p}`);
      }
      if (r.spa_hints && r.spa_hints.length) {
        lines.push(`⚠️ พบสัญญาณ SPA (${r.spa_hints.join(", ")}) อาจต้องใช้เบราว์เซอร์เรนเดอร์`);
      }
      resEl.textContent = lines.join("\n");
    } catch (e) {
      resEl.textContent = `✗ ${e.message}`;
    } finally {
      btn.disabled = false;
      btn.textContent = "🔍 ตรวจสอบโดเมน";
    }
  });
}

if ($("#open-settings")) {
  $("#open-settings").addEventListener("click", () => openSettings().catch((err) => uiAlert(err.message)));
}

if ($("#st-preset-btn")) {
  $("#st-preset-btn").addEventListener("click", () => {
    const prov = $("#st-emb-provider") ? $("#st-emb-provider").value : "huggingface";
    const p = EMBEDDING_PRESETS[prov] || EMBEDDING_PRESETS.huggingface;
    $("#st-chunk-size").value = p.size;
    $("#st-chunk-overlap").value = p.overlap;
    $("#st-top-k").value = p.k;
    $("#st-max-dist").value = p.dist;
  });
}

function buildFullSettingsPayload() {
  const size = Number($("#st-chunk-size").value);
  const overlap = Number($("#st-chunk-overlap").value);
  const payload = {
    ...collectFormModelParams(),
    temperature: Number($("#st-temperature").value),
    chunk_size: size,
    chunk_overlap: overlap,
    top_k: Number($("#st-top-k").value),
    kb_max_distance: Number($("#st-max-dist").value),
    search_mode: $("#st-search-mode") ? $("#st-search-mode").value : "hybrid",
    hybrid_alpha: $("#st-hybrid-alpha") ? Number($("#st-hybrid-alpha").value) : 0.65,
    search_allowed_domains: $("#st-search-domains").value.trim(),
    crawl_domains: $("#st-crawl-domains")
      .value.split(",")
      .map((d) => d.trim())
      .filter(Boolean),
    auto_crawl_enabled: autoCrawlEnabled,
    auto_crawl_interval_hours: autoCrawlIntervalHours,
    auto_crawl_next_run: autoCrawlNextRunTs,
    allow_registration: $("#chk-allow-signup") ? $("#chk-allow-signup").checked : allowPublicSignup,
    kb_admin_only: $("#chk-kb-admin-only") ? $("#chk-kb-admin-only").checked : kbAdminOnlyUpload,
    require_admin_approval: $("#chk-require-approval") ? $("#chk-require-approval").checked : requireAdminApproval,
  };
  if ($("#smtp-host")) payload.smtp_host = $("#smtp-host").value.trim();
  if ($("#smtp-port")) payload.smtp_port = Number($("#smtp-port").value) || 587;
  if ($("#smtp-user")) payload.smtp_user = $("#smtp-user").value.trim();
  if ($("#smtp-from")) payload.smtp_from = $("#smtp-from").value.trim();
  if ($("#admin-notify-email")) payload.admin_notify_email = $("#admin-notify-email").value.trim();
  if ($("#smtp-pass") && $("#smtp-pass").value.trim()) {
    payload.smtp_pass = $("#smtp-pass").value.trim();
  }
  return payload;
}

if ($("#settings-form")) {
  $("#settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("#st-msg").textContent = "";
    $("#st-ok").hidden = true;
    const size = Number($("#st-chunk-size").value);
    const overlap = Number($("#st-chunk-overlap").value);
    if (overlap >= size) {
      $("#st-msg").textContent = "ค่า Overlap ต้องน้อยกว่า Chunk Size";
      return;
    }
    try {
      const updated = await api("PUT", "/settings", buildFullSettingsPayload());
      populateSettingsForm(updated);
      $("#st-ok").textContent = "บันทึกการตั้งค่าเรียบร้อยแล้ว";
      $("#st-ok").hidden = false;
    } catch (err) {
      $("#st-msg").textContent = err.message;
    }
  });
}

async function savePolicyToggles() {
  if ($("#chk-allow-signup")) allowPublicSignup = $("#chk-allow-signup").checked;
  if ($("#chk-kb-admin-only")) kbAdminOnlyUpload = $("#chk-kb-admin-only").checked;
  if ($("#chk-require-approval")) requireAdminApproval = $("#chk-require-approval").checked;
  syncSignupVisibility();
  applyKbRbacUI();
  try {
    const updated = await api("PUT", "/settings", buildFullSettingsPayload());
    populateSettingsForm(updated);
    $("#st-ok").textContent = "อัปเดตนโยบายการสมัครสมาชิก การอนุมัติ และสิทธิ์คลังเอกสารเรียบร้อยแล้ว";
    $("#st-ok").hidden = false;
  } catch (err) {
    $("#st-msg").textContent = err.message;
  }
}

if ($("#chk-allow-signup")) $("#chk-allow-signup").addEventListener("change", savePolicyToggles);
if ($("#chk-kb-admin-only")) $("#chk-kb-admin-only").addEventListener("change", savePolicyToggles);

async function triggerRebuildAll() {
  const ok = await uiConfirm("ต้องการสร้างเวกเตอร์ค้นหาใหม่ทั้งหมดตามค่า Embedding/Chunk ปัจจุบันใช่หรือไม่?", "ยืนยัน Rebuild เวกเตอร์");
  if (!ok) return;
  try {
    const res = await api("POST", "/settings/rebuild");
    $("#st-ok").textContent = `ส่งเอกสาร ${res.queued} รายการเข้าคิวประมวลผลเวกเตอร์ใหม่แล้ว`;
    $("#st-ok").hidden = false;
    $("#st-rebuild-warn").hidden = true;
    await openKb();
  } catch (err) {
    $("#st-msg").textContent = err.message;
  }
}

if ($("#st-rebuild-btn")) $("#st-rebuild-btn").addEventListener("click", triggerRebuildAll);
if ($("#st-force-rebuild")) $("#st-force-rebuild").addEventListener("click", triggerRebuildAll);

// ---------- Connections (AI Gateways + Tavily Web Search + เพิ่ม Gateway ใหม่ได้) ----------
function ensureAddGatewayModal() {
  if ($("#modal-add-gw")) return;
  const wrap = document.createElement("div");
  wrap.id = "modal-add-gw";
  wrap.className = "modal-backdrop";
  wrap.hidden = true;
  wrap.innerHTML = `
    <form id="form-add-gw" class="modal-dialog">
      <div class="modal-head">
        <span>+ เพิ่ม AI / API Gateway หรือ Search Provider</span>
        <button type="button" id="close-add-gw" class="modal-close">✕</button>
      </div>
      <div class="st-row">
        <label for="gw-category">ประเภทผู้ให้บริการ (Category)</label>
        <select id="gw-category">
          <option value="llm">AI / LLM &amp; Embedding Gateway (OpenAI-Compatible)</option>
          <option value="web_search">Web Search &amp; Crawling API</option>
        </select>
      </div>
      <div class="st-row">
        <label for="gw-name">ชื่อผู้ให้บริการ (Name)</label>
        <input id="gw-name" type="text" required placeholder="เช่น vLLM Internal, Ollama, Jina Reader">
      </div>
      <div class="st-row">
        <label for="gw-url">API Base URL</label>
        <input id="gw-url" type="url" required placeholder="https://api.example.com/v1">
      </div>
      <div class="st-row" id="gw-model-row">
        <label for="gw-model">ชื่อโมเดลเริ่มต้น (Default Model)</label>
        <input id="gw-model" type="text" value="gpt-4o-mini" placeholder="เช่น qwen2.5:14b">
      </div>
      <div class="st-row">
        <label for="gw-key">Bearer API Key (เว้นว่างได้หากไม่ใช้)</label>
        <input id="gw-key" type="password" placeholder="sk-...">
      </div>
      <div class="modal-foot">
        <button type="button" id="cancel-add-gw" class="btn-secondary">ยกเลิก</button>
        <button type="submit" class="primary">บันทึก Gateway</button>
      </div>
    </form>
  `;
  document.body.appendChild(wrap);

  $("#close-add-gw").addEventListener("click", () => (wrap.hidden = true));
  $("#cancel-add-gw").addEventListener("click", () => (wrap.hidden = true));
  $("#gw-category").addEventListener("change", () => {
    $("#gw-model-row").hidden = $("#gw-category").value === "web_search";
  });
  $("#form-add-gw").addEventListener("submit", async (e) => {
    e.preventDefault();
    const category = $("#gw-category").value;
    const name = $("#gw-name").value.trim();
    const url = $("#gw-url").value.trim();
    const default_model = $("#gw-model").value.trim() || "gpt-4o-mini";
    const api_key = $("#gw-key").value.trim();
    try {
      const updated = await api("POST", "/settings/connections", {
        name,
        url,
        api_key,
        category,
        api_type: category === "web_search" ? "Web Search / Crawling API" : "OpenAI-Compatible Gateway",
        default_model,
      });
      wrap.hidden = true;
      populateSettingsForm(updated);
      $("#st-ok").textContent = `เพิ่ม "${name}" เข้าสู่รายการเชื่อมต่อแล้ว`;
      $("#st-ok").hidden = false;
    } catch (err) {
      uiAlert(err.message, "เพิ่มการเชื่อมต่อไม่สำเร็จ");
    }
  });
}

function openAddGatewayModal() {
  ensureAddGatewayModal();
  $("#gw-category").value = "llm";
  $("#gw-model-row").hidden = false;
  $("#gw-name").value = "";
  $("#gw-url").value = "";
  $("#gw-model").value = "gpt-4o-mini";
  $("#gw-key").value = "";
  $("#modal-add-gw").hidden = false;
}

function renderConnectionsList(s) {
  const box = $("#conn-list");
  if (!box) return;
  box.replaceChildren();

  const headerEl = box.closest(".conn-card")?.querySelector(".conn-header");
  if (headerEl && !$("#btn-add-gateway")) {
    headerEl.style.display = "flex";
    headerEl.style.justifyContent = "space-between";
    headerEl.style.alignItems = "center";
    headerEl.style.flexWrap = "wrap";
    headerEl.style.gap = "10px";
    const addBtn = document.createElement("button");
    addBtn.type = "button";
    addBtn.id = "btn-add-gateway";
    addBtn.className = "primary";
    addBtn.textContent = "+ เพิ่ม AI / API Gateway";
    addBtn.addEventListener("click", openAddGatewayModal);
    headerEl.appendChild(addBtn);
  }

  const activeProv = s.llm_provider || "matcha";
  const allConns = s.connections || [];
  const llmConns = allConns.filter((c) => c.category !== "web_search" && c.id !== "tavily");
  const webConns = allConns.filter((c) => c.category === "web_search" || c.id === "tavily");

  const renderGroup = (titleText, items, isWebGroup) => {
    const secHead = document.createElement("div");
    secHead.className = "conn-section-label";
    secHead.textContent = titleText;
    box.appendChild(secHead);

    for (const c of items) {
      const row = document.createElement("div");
      row.className = "conn-row";

      const info = document.createElement("div");
      info.className = "conn-info";
      const urlDiv = document.createElement("div");
      urlDiv.className = "conn-url";
      urlDiv.textContent = `${c.name}${c.url ? " — " + c.url : ""}`;
      const subDiv = document.createElement("div");
      subDiv.className = "conn-meta";
      subDiv.textContent = `${c.api_type} · ${c.has_key ? "API Key: ตั้งค่าแล้ว (" + c.masked_key + ")" : "ยังไม่ได้ตั้ง API Key"}`;
      info.append(urlDiv, subDiv);

      const actions = document.createElement("div");
      actions.className = "conn-actions";

      const gearBtn = document.createElement("button");
      gearBtn.type = "button";
      gearBtn.className = "sb-icon-btn";
      gearBtn.textContent = "⚙️";
      gearBtn.title = "ตั้งค่า URL / API Key";
      gearBtn.addEventListener("click", () => openConnModal(c));
      actions.appendChild(gearBtn);

      if (c.is_custom_added) {
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "sb-icon-btn";
        delBtn.textContent = "🗑";
        delBtn.title = "ลบผู้ให้บริการนี้";
        delBtn.addEventListener("click", async () => {
          const ok = await uiConfirm(`ต้องการลบ "${c.name}" ออกจากรายการเชื่อมต่อหรือไม่?`, "ลบการเชื่อมต่อ", true);
          if (!ok) return;
          const updated = await api("DELETE", `/settings/connections/${c.id}`);
          populateSettingsForm(updated);
        });
        actions.appendChild(delBtn);
      }

      if (!isWebGroup) {
        const toggleLbl = document.createElement("label");
        toggleLbl.className = "switch";
        toggleLbl.title = "คลิกเพื่อเลือกเป็น Active LLM Provider";
        const chk = document.createElement("input");
        chk.type = "checkbox";
        chk.checked =
          c.id === activeProv ||
          Boolean(c.is_custom_added && activeProv === "custom" && s.custom_base_url === c.url);
        chk.addEventListener("change", () => {
          if (c.is_custom_added) {
            $("#st-llm-provider").value = "custom";
            if ($("#st-custom-url")) $("#st-custom-url").value = c.url || "";
            if ($("#st-custom-model") && c.default_model) $("#st-custom-model").value = c.default_model;
          } else {
            $("#st-llm-provider").value = c.id;
          }
          syncProviderBoxes();
          $("#settings-form").requestSubmit();
        });
        const slider = document.createElement("span");
        slider.className = "slider";
        toggleLbl.append(chk, slider);
        actions.appendChild(toggleLbl);
      } else {
        const badge = document.createElement("span");
        badge.className = "st-pill " + (c.has_key ? "st-ready" : "st-processing");
        badge.textContent = c.id === "tavily" ? "Web Search (Tavily)" : "Search API";
        actions.appendChild(badge);
      }

      row.append(info, actions);
      box.appendChild(row);
    }
  };

  renderGroup("🤖 AI / LLM & Embedding Gateways", llmConns, false);
  renderGroup("🌐 Web Search & Crawling Providers (ปัจจุบันใช้ Tavily)", webConns, true);
}

function openConnModal(c) {
  $("#conn-id").value = c.id;
  $("#modal-conn-title").textContent = `Edit Connection — ${c.name}`;
  $("#conn-url").value = c.url || "";
  $("#conn-key").value = c.masked_key || "";
  $("#conn-key").type = "password";
  $("#conn-api-type").textContent = c.api_type || "Chat Completions";
  $("#modal-conn").hidden = false;
}

if ($("#close-conn-modal")) $("#close-conn-modal").addEventListener("click", () => ($("#modal-conn").hidden = true));
if ($("#cancel-conn-btn")) $("#cancel-conn-btn").addEventListener("click", () => ($("#modal-conn").hidden = true));
if ($("#toggle-conn-key")) {
  $("#toggle-conn-key").addEventListener("click", () => {
    const el = $("#conn-key");
    el.type = el.type === "password" ? "text" : "password";
  });
}

if ($("#form-conn")) {
  $("#form-conn").addEventListener("submit", async (e) => {
    e.preventDefault();
    const cid = $("#conn-id").value;
    const url = $("#conn-url").value.trim();
    const api_key = $("#conn-key").value.trim();
    try {
      const updated = await api("PUT", `/settings/connections/${cid}`, { url, api_key });
      $("#modal-conn").hidden = true;
      populateSettingsForm(updated);
      if ($("#st-ok")) {
        $("#st-ok").textContent = "บันทึกการเชื่อมต่อเรียบร้อยแล้ว";
        $("#st-ok").hidden = false;
      }
    } catch (err) {
      uiAlert(err.message, "บันทึกการเชื่อมต่อไม่สำเร็จ");
    }
  });
}

// ---------- Users Management (ชื่อ-นามสกุล + อนุมัติสิทธิ์ + Google App Password 16 หลัก + อีเมลแจ้งเตือน Admin) ----------
function ensureUsersExtraControls() {
  const usersPanel = $("#st-panel-users");
  if (!usersPanel) return;

  const policyList = usersPanel.querySelector(".conn-card .conn-list");
  if (policyList && !$("#chk-require-approval")) {
    const row = document.createElement("div");
    row.className = "conn-row";
    row.innerHTML = `
      <div>
        <div class="conn-url">ผู้สมัครสมาชิกใหม่ต้องรอ Admin อนุมัติก่อนเข้าใช้งาน (ยืนยันผ่าน Email)</div>
        <div class="conn-meta">เมื่อเปิด ระบบจะตรวจสอบอีเมลซ้ำก่อนบันทึก และส่งอีเมลแจ้งเตือนไปยัง Admin ทันทีที่มีผู้สมัครใหม่</div>
      </div>
      <label class="switch" title="บังคับให้ Admin อนุมัติผู้ใช้ใหม่ก่อนล็อกอิน">
        <input type="checkbox" id="chk-require-approval" checked>
        <span class="slider"></span>
      </label>
    `;
    policyList.appendChild(row);
    $("#chk-require-approval").addEventListener("change", savePolicyToggles);
  }

  if (!$("#smtp-config-card")) {
    const smtpCard = document.createElement("div");
    smtpCard.id = "smtp-config-card";
    smtpCard.className = "kb-card";
    smtpCard.innerHTML = `
      <div class="st-head-between">
        <span class="kb-card-title">✉️ ตั้งค่าอีเมลแจ้งเตือนผู้สมัครใหม่และการอนุมัติผู้ใช้ (SMTP Server)</span>
        <div class="st-btn-group">
          <button type="button" id="btn-test-smtp" class="btn-secondary">ส่งอีเมลทดสอบ</button>
          <button type="button" id="btn-save-smtp" class="primary">บันทึกค่า SMTP</button>
        </div>
      </div>
      <div class="st-row-3">
        <div>
          <label for="smtp-host">SMTP Host</label>
          <input id="smtp-host" type="text" placeholder="เช่น smtp.gmail.com" autocomplete="off">
        </div>
        <div>
          <label for="smtp-port">SMTP Port (587=STARTTLS / 465=SSL)</label>
          <input id="smtp-port" type="number" value="587" placeholder="587">
        </div>
        <div>
          <label for="smtp-from">อีเมลผู้ส่ง (From Email)</label>
          <input id="smtp-from" type="email" placeholder="example@gmail.com" autocomplete="off">
        </div>
      </div>
      <div class="st-row-3">
        <div>
          <label for="smtp-user">SMTP Username</label>
          <input id="smtp-user" type="text" placeholder="example@gmail.com" autocomplete="off">
        </div>
        <div>
          <label for="smtp-pass">Google App Password (16 หลัก)</label>
          <input id="smtp-pass" type="password" placeholder="รหัสผ่านแอป 16 หลัก" autocomplete="new-password">
        </div>
        <div>
          <label for="admin-notify-email">อีเมล Admin รับแจ้งเตือนผู้สมัครใหม่</label>
          <input id="admin-notify-email" type="text" placeholder="admin@gmail.com (คั่นด้วย , หากหลายท่าน)" autocomplete="off">
        </div>
      </div>
    `;
    const firstCard = usersPanel.querySelector(".conn-card");
    if (firstCard) firstCard.insertAdjacentElement("afterend", smtpCard);
    else usersPanel.prepend(smtpCard);

    $("#btn-save-smtp").addEventListener("click", async () => {
      try {
        const updated = await api("PUT", "/settings", buildFullSettingsPayload());
        populateSettingsForm(updated);
        $("#st-ok").textContent = "บันทึกการตั้งค่าอีเมล SMTP เรียบร้อยแล้ว";
        $("#st-ok").hidden = false;
      } catch (err) {
        uiAlert(err.message, "บันทึก SMTP ไม่สำเร็จ");
      }
    });

    $("#btn-test-smtp").addEventListener("click", async () => {
      const defaultTo = $("#admin-notify-email").value || $("#smtp-from").value || "";
      const targetMail = await uiPrompt("ระบุอีเมลปลายทางสำหรับทดสอบรับข้อความ:", defaultTo, "ทดสอบส่งอีเมล SMTP");
      if (!targetMail || !targetMail.trim()) return;
      try {
        await api("PUT", "/settings", buildFullSettingsPayload());
        const r = await api("POST", "/settings/test-smtp", { to_email: targetMail.trim() });
        uiAlert(r.message || "ส่งอีเมลทดสอบสำเร็จ", "สำเร็จ");
      } catch (err) {
        uiAlert(err.message, "ส่งอีเมลไม่สำเร็จ");
      }
    });
  }
}

function ensureUserModalNameFields() {
  if ($("#edit-user-firstname")) return;
  const uRow = $("#edit-user-username") ? $("#edit-user-username").closest(".st-row") : null;
  if (!uRow) return;

  const nameRow = document.createElement("div");
  nameRow.className = "reg-name-row";
  nameRow.innerHTML = `
    <div class="st-row">
      <label for="edit-user-firstname">ชื่อ (First Name)</label>
      <input id="edit-user-firstname" type="text" maxlength="80" placeholder="ชื่อจริง">
    </div>
    <div class="st-row">
      <label for="edit-user-lastname">นามสกุล (Last Name)</label>
      <input id="edit-user-lastname" type="text" maxlength="80" placeholder="นามสกุล">
    </div>
  `;
  uRow.insertAdjacentElement("afterend", nameRow);
}

function timeAgo(ts) {
  if (!ts) return "-";
  const sec = Math.max(1, Math.floor(Date.now() / 1000 - ts));
  if (sec < 60) return "เมื่อสักครู่";
  if (sec < 3600) return `${Math.floor(sec / 60)} นาทีที่แล้ว`;
  if (sec < 86400) return `${Math.floor(sec / 3600)} ชั่วโมงที่แล้ว`;
  return `${Math.floor(sec / 86400)} วันที่แล้ว`;
}

function fmtDateEn(ts) {
  if (!ts) return "-";
  return new Date(ts * 1000).toLocaleDateString("th-TH", { day: "numeric", month: "short", year: "2-digit" });
}

function renderUsersTable() {
  const tbody = $("#users-rows");
  if (!tbody) return;
  tbody.replaceChildren();

  const searchInput = $("#users-search");
  const q = (searchInput && !searchInput.readOnly ? searchInput.value : "").trim().toLowerCase();
  const list = q
    ? usersListCache.filter(
        (u) =>
          u.username.toLowerCase().includes(q) ||
          (u.first_name || "").toLowerCase().includes(q) ||
          (u.last_name || "").toLowerCase().includes(q) ||
          (u.email || "").toLowerCase().includes(q)
      )
    : usersListCache;

  const pendingCount = usersListCache.filter((u) => u.is_approved === false).length;
  if ($("#badge-users")) {
    $("#badge-users").textContent =
      pendingCount > 0 ? `${usersListCache.length} (รออนุมัติ ${pendingCount})` : String(usersListCache.length);
  }
  if ($("#users-count-num")) $("#users-count-num").textContent = String(usersListCache.length);

  for (const u of list) {
    const tr = document.createElement("tr");
    const tdName = document.createElement("td");
    const nameWrap = document.createElement("div");
    nameWrap.className = "user-cell-name";

    const av = document.createElement("span");
    av.className = "avatar-circle sm";
    av.textContent = u.username.slice(0, 2).toUpperCase();

    const textCol = document.createElement("div");
    const topLine = document.createElement("div");
    const nm = document.createElement("strong");
    nm.textContent = u.username;
    topLine.appendChild(nm);

    if (u.is_approved === false) {
      const pendPill = document.createElement("span");
      pendPill.className = "status-pending-pill";
      pendPill.textContent = "⏳ รออนุมัติ";
      topLine.appendChild(pendPill);
    }
    textCol.appendChild(topLine);

    const fullName = `${u.first_name || ""} ${u.last_name || ""}`.trim();
    if (fullName) {
      const subName = document.createElement("div");
      subName.className = "user-fullname-sub";
      subName.textContent = fullName;
      textCol.appendChild(subName);
    }

    nameWrap.append(av, textCol);
    tdName.appendChild(nameWrap);

    const tdRole = document.createElement("td");
    const roleBtn = document.createElement("button");
    roleBtn.type = "button";
    roleBtn.className = "role-badge " + (u.is_admin ? "role-admin" : "role-user");
    roleBtn.textContent = u.is_admin ? "Admin" : "User";
    roleBtn.addEventListener("click", async () => {
      try {
        await api("PATCH", `/users/${u.id}`, { is_admin: !u.is_admin });
        await loadUsers();
      } catch (err) {
        uiAlert(err.message, "ไม่สามารถเปลี่ยนสิทธิ์ได้");
      }
    });
    tdRole.appendChild(roleBtn);

    const tdEmail = document.createElement("td");
    tdEmail.className = "meta";
    tdEmail.textContent = u.email || "-";

    const tdActive = document.createElement("td");
    tdActive.className = "meta";
    tdActive.textContent = u.is_approved === false ? "รอ Admin อนุมัติ" : timeAgo(u.last_active);

    const tdCreated = document.createElement("td");
    tdCreated.className = "meta";
    tdCreated.textContent = fmtDateEn(u.created_at);

    const tdAct = document.createElement("td");
    tdAct.className = "col-act";

    if (u.is_approved === false) {
      const appBtn = document.createElement("button");
      appBtn.type = "button";
      appBtn.className = "btn-approve";
      appBtn.textContent = "✓ อนุมัติ";
      appBtn.title = "อนุมัติสิทธิ์เข้าใช้งานและส่งอีเมลแจ้งผู้ใช้";
      appBtn.addEventListener("click", async () => {
        appBtn.disabled = true;
        try {
          const res = await api("PATCH", `/users/${u.id}`, { is_approved: true });
          await loadUsers();
          const mailNote = res.email_sent
            ? `และส่งอีเมลแจ้งไปยัง ${u.email} เรียบร้อยแล้ว`
            : u.email
            ? `(เปิดสิทธิ์แล้ว — หากต้องการส่งเมลอัตโนมัติ กรุณาตั้งค่า SMTP ด้านบน)`
            : "";
          uiAlert(`อนุมัติบัญชี "${u.username}" เรียบร้อยแล้ว ${mailNote}`, "อนุมัติสำเร็จ");
        } catch (err) {
          uiAlert(err.message, "ข้อผิดพลาด");
        } finally {
          appBtn.disabled = false;
        }
      });
      tdAct.appendChild(appBtn);
    }

    const editBtn = iconButton("✎", "Edit User", () => openUserModal(u));
    const delBtn = iconButton("🗑", "Delete User", async () => {
      const ok = await uiConfirm(`ลบผู้ใช้ "${u.username}" ออกจากระบบถาวรหรือไม่?`, "ลบผู้ใช้งาน", true);
      if (!ok) return;
      await api("DELETE", `/users/${u.id}`);
      await loadUsers();
    });
    tdAct.append(editBtn, delBtn);

    tr.append(tdName, tdRole, tdEmail, tdActive, tdCreated, tdAct);
    tbody.appendChild(tr);
  }
}

async function loadUsers() {
  const data = await api("GET", "/users");
  usersListCache = data.users || [];
  if (typeof data.require_admin_approval === "boolean") {
    requireAdminApproval = data.require_admin_approval;
    if ($("#chk-require-approval")) $("#chk-require-approval").checked = requireAdminApproval;
  }
  renderUsersTable();
}

if ($("#users-search")) $("#users-search").addEventListener("input", renderUsersTable);

function openUserModal(u) {
  ensureUserModalNameFields();
  const isEdit = Boolean(u);
  $("#edit-user-id").value = isEdit ? String(u.id) : "";
  $("#modal-user-title").textContent = isEdit ? "Edit User" : "Add User (อนุมัติทันที)";
  $("#edit-user-header").hidden = !isEdit;
  $("#btn-signout-devices").hidden = !isEdit;

  if (isEdit) {
    const fullName = `${u.first_name || ""} ${u.last_name || ""}`.trim();
    $("#edit-user-avatar").textContent = u.username.slice(0, 1).toUpperCase();
    $("#edit-user-name-display").textContent = fullName ? `${fullName} (${u.username})` : u.username;
    $("#edit-user-created-display").textContent = `สร้างเมื่อ ${fmtDateEn(u.created_at)}`;
    $("#edit-user-role").value = u.is_admin ? "admin" : "user";
    $("#edit-user-username").value = u.username;
    if ($("#edit-user-firstname")) $("#edit-user-firstname").value = u.first_name || "";
    if ($("#edit-user-lastname")) $("#edit-user-lastname").value = u.last_name || "";
    $("#edit-user-email").value = u.email || "";
    $("#edit-user-password").value = "";
    $("#edit-user-password").required = false;
  } else {
    $("#edit-user-role").value = "user";
    $("#edit-user-username").value = "";
    if ($("#edit-user-firstname")) $("#edit-user-firstname").value = "";
    if ($("#edit-user-lastname")) $("#edit-user-lastname").value = "";
    $("#edit-user-email").value = "";
    $("#edit-user-password").value = "";
    $("#edit-user-password").required = true;
  }
  $("#edit-user-password").type = "password";
  $("#modal-user").hidden = false;
}

if ($("#btn-add-user")) $("#btn-add-user").addEventListener("click", () => openUserModal(null));
if ($("#close-user-modal")) $("#close-user-modal").addEventListener("click", () => ($("#modal-user").hidden = true));
if ($("#toggle-user-pw")) {
  $("#toggle-user-pw").addEventListener("click", () => {
    const el = $("#edit-user-password");
    el.type = el.type === "password" ? "text" : "password";
  });
}

if ($("#btn-signout-devices")) {
  $("#btn-signout-devices").addEventListener("click", async () => {
    const uid = $("#edit-user-id").value;
    if (!uid) return;
    try {
      await api("PATCH", `/users/${uid}`, { sign_out_all: true });
      await uiAlert("ออกจากระบบในทุกอุปกรณ์ของผู้ใช้นี้เรียบร้อยแล้ว", "สำเร็จ");
    } catch (err) {
      uiAlert(err.message, "ข้อผิดพลาด");
    }
  });
}

if ($("#form-user")) {
  $("#form-user").addEventListener("submit", async (e) => {
    e.preventDefault();
    const uid = $("#edit-user-id").value;
    const is_admin = $("#edit-user-role").value === "admin";
    const username = $("#edit-user-username").value.trim();
    const first_name = $("#edit-user-firstname") ? $("#edit-user-firstname").value.trim() : "";
    const last_name = $("#edit-user-lastname") ? $("#edit-user-lastname").value.trim() : "";
    const email = $("#edit-user-email").value.trim().toLowerCase();
    const pw = $("#edit-user-password").value;
    try {
      if (uid) {
        await api("PATCH", `/users/${uid}`, {
          username,
          first_name,
          last_name,
          email,
          is_admin,
          new_password: pw || null,
        });
      } else {
        await api("POST", "/users", {
          username,
          first_name,
          last_name,
          email,
          password: pw,
          is_admin,
        });
      }
      $("#modal-user").hidden = true;
      await loadUsers();
    } catch (err) {
      uiAlert(err.message, "บันทึกข้อมูลผู้ใช้ไม่สำเร็จ");
    }
  });
}

// ---------- เริ่มทำงาน ----------
(async function boot() {
  ensureExtraStyles();
  guardSearchInputsAgainstAutofill();
  try {
    let savedCollapsed = false;
    try {
      savedCollapsed = localStorage.getItem("kb_sidebar_collapsed") === "1";
    } catch (_) {}
    setSidebarCollapsed(savedCollapsed);
    const user = await api("GET", "/me");
    await enterApp(user);
  } catch (err) {
    console.error("Boot error:", err);
    showAuth();
  }
})();
