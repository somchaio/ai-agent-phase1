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
    #app.role-user-view #kb-view .kb-table th.col-models,
    #app.role-user-view #kb-view .kb-table td.col-models,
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
    #st-test-llm-btn, #st-test-emb-btn {
      display: none !important;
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
    .ocr-model-tag {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 2px 8px;
      border-radius: 6px;
      font-size: 11.5px;
      font-weight: 600;
      background: #f0fdf4;
      color: #15803d;
      border: 1px solid #bbf7d0;
    }
    .kb-time-sub {
      font-size: 11.5px;
      color: var(--muted);
      margin-top: 4px;
      font-variant-numeric: tabular-nums;
    }
    .kb-prog-wrap {
      margin-top: 6px;
      min-width: 150px;
    }
    .kb-prog-bar {
      width: 100%;
      height: 7px;
      background: #e5e7eb;
      border-radius: 999px;
      overflow: hidden;
    }
    .kb-prog-fill {
      height: 100%;
      background: linear-gradient(90deg, #2563eb, #3b82f6);
      border-radius: 999px;
      transition: width 0.35s ease;
    }
    .kb-prog-txt {
      font-size: 11.5px;
      color: #1d4ed8;
      font-weight: 600;
      margin-top: 4px;
    }
    .doc-file-link {
      color: #1d4ed8;
      text-decoration: none;
      font-weight: 600;
      display: inline-flex;
      align-items: center;
      gap: 5px;
    }
    .doc-file-link:hover {
      text-decoration: underline;
      color: #1e40af;
    }
    .live-status-pill {
      display: inline-flex;
      align-items: center;
      gap: 10px;
      padding: 8px 14px;
      border-radius: 10px;
      background: #eff6ff;
      border: 1px solid #bfdbfe;
      color: #1e40af;
      font-size: 13.5px;
      font-weight: 500;
      margin: 2px 0;
    }
    .live-spinner {
      width: 16px;
      height: 16px;
      border: 2.5px solid #93c5fd;
      border-top-color: #2563eb;
      border-radius: 50%;
      animation: agentSpin 0.75s linear infinite;
      flex-shrink: 0;
    }
    .live-elapsed {
      font-size: 12px;
      font-weight: 600;
      color: #2563eb;
      background: #dbeafe;
      padding: 2px 7px;
      border-radius: 999px;
      font-variant-numeric: tabular-nums;
    }
    .live-dots::after {
      content: "";
      display: inline-block;
      width: 1.2em;
      text-align: left;
      animation: agentDots 1.4s steps(4, end) infinite;
    }
    @keyframes agentSpin {
      to { transform: rotate(360deg); }
    }
    @keyframes agentDots {
      0%   { content: ""; }
      25%  { content: "."; }
      50%  { content: ".."; }
      75%  { content: "..."; }
      100% { content: ""; }
    }
    .modal-dialog.xl {
      max-width: 880px;
      width: 94vw;
      max-height: 88vh;
      display: flex;
      flex-direction: column;
    }
    .inspect-summary-bar {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      padding: 10px 14px;
      border-radius: 8px;
      background: #27272a;
      border: 1px solid #3f3f46;
      color: #f4f4f5;
      font-size: 13px;
      margin-bottom: 10px;
    }
    .inspect-summary-bar strong {
      color: #93c5fd;
    }
    .inspect-warn-box {
      padding: 9px 12px;
      border-radius: 8px;
      background: #451a03;
      border: 1px solid #b45309;
      color: #fde68a;
      font-size: 13px;
      margin-bottom: 10px;
    }
    .inspect-ok-box {
      padding: 9px 12px;
      border-radius: 8px;
      background: #052e16;
      border: 1px solid #15803d;
      color: #bbf7d0;
      font-size: 13px;
      margin-bottom: 10px;
    }
    .inspect-chunks-scroll {
      overflow-y: auto;
      max-height: 54vh;
      display: flex;
      flex-direction: column;
      gap: 10px;
      padding-right: 6px;
    }
    .inspect-chunk-card {
      border: 1px solid #3f3f46;
      border-radius: 8px;
      padding: 12px 14px;
      background: #1f1f23;
      color: #f4f4f5;
    }
    .inspect-chunk-head {
      display: flex;
      justify-content: space-between;
      font-size: 12.5px;
      font-weight: 600;
      color: #93c5fd;
      margin-bottom: 8px;
      border-bottom: 1px dashed #3f3f46;
      padding-bottom: 6px;
    }
    .inspect-chunk-body {
      font-size: 14px;
      line-height: 1.65;
      color: #f4f4f5;
      white-space: pre-wrap;
      word-break: break-word;
    }
    .inspect-hl {
      background: #facc15;
      color: #18181b;
      padding: 0 3px;
      border-radius: 3px;
      font-weight: 700;
    }
    .qa-tools-right {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }
    .btn-rate {
      padding: 3px 8px;
      font-size: 12.5px;
      border-radius: 6px;
      background: transparent;
      border: 1px solid var(--line);
      cursor: pointer;
      color: var(--muted);
    }
    .btn-rate.active-up {
      background: #dcfce7;
      border-color: #16a34a;
      color: #15803d;
      font-weight: 700;
    }
    .btn-rate.active-down {
      background: #fee2e2;
      border-color: #dc2626;
      color: #b91c1c;
      font-weight: 700;
    }
    .btn-evidence {
      padding: 3px 9px;
      font-size: 12px;
      border-radius: 6px;
      background: #eff6ff;
      border: 1px solid #bfdbfe;
      color: #1d4ed8;
      font-weight: 600;
      cursor: pointer;
    }
    .btn-evidence:hover { background: #dbeafe; }
    .ai-chart-card {
      margin: 10px 0;
      padding: 14px 16px;
      border-radius: 12px;
      background: #ffffff;
      border: 1px solid #e4e4e7;
      box-shadow: 0 1px 3px rgba(0,0,0,0.04);
    }
    .ai-chart-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 12px;
    }
    .ai-chart-title {
      font-size: 14px;
      font-weight: 700;
      color: #18181b;
    }
    .ai-chart-tabs {
      display: inline-flex;
      gap: 4px;
      flex-wrap: wrap;
    }
    .ai-chart-type-btn {
      padding: 3px 8px;
      font-size: 11.5px;
      border-radius: 6px;
      border: 1px solid #d4d4d8;
      background: #f4f4f5;
      color: #3f3f46;
      cursor: pointer;
    }
    .ai-chart-type-btn.active {
      background: #2563eb;
      border-color: #2563eb;
      color: #ffffff;
      font-weight: 600;
    }
    .tbl-chart-toolbar {
      display: flex;
      justify-content: flex-end;
      margin: 4px 0 6px;
    }
    .btn-tbl-chart {
      padding: 3px 10px;
      font-size: 12px;
      border-radius: 6px;
      background: #eff6ff;
      border: 1px solid #bfdbfe;
      color: #1d4ed8;
      font-weight: 600;
      cursor: pointer;
    }
    .btn-tbl-chart:hover { background: #dbeafe; }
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
    /* --- Sprint 1 & 2: User Message Actions, Editor Role & Web-to-KB --- */
    .user-msg-actions {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      margin-top: 4px;
      opacity: 0.25;
      transition: opacity 0.15s ease;
    }
    .msg.user:hover .user-msg-actions,
    .user-msg-actions:focus-within {
      opacity: 1;
    }
    .btn-user-act {
      padding: 2px 8px;
      font-size: 11.5px;
      border-radius: 6px;
      background: var(--surface);
      border: 1px solid var(--line);
      color: var(--muted);
      cursor: pointer;
    }
    .btn-user-act:hover {
      background: #eff6ff;
      border-color: #93c5fd;
      color: #1d4ed8;
    }
    .role-editor {
      background: #ede9fe;
      color: #6d28d9;
      border: 1px solid #ddd6fe;
    }
    .btn-curate-kb {
      padding: 3px 10px;
      font-size: 12px;
      border-radius: 6px;
      background: #ecfdf5;
      border: 1px solid #6ee7b7;
      color: #047857;
      font-weight: 600;
      cursor: pointer;
    }
    .btn-curate-kb:hover {
      background: #d1fae5;
    }
    .qa-filter-bar {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      margin-top: 10px;
    }
    .qa-status-btn {
      padding: 3px 9px;
      font-size: 12px;
      font-weight: 600;
      border-radius: 999px;
      cursor: pointer;
      border: 1px solid transparent;
    }
    .qa-status-btn.pending {
      background: #fef3c7;
      color: #92400e;
      border-color: #fde68a;
    }
    .qa-status-btn.resolved {
      background: #dcfce7;
      color: #166534;
      border-color: #86efac;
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

const CHART_PALETTE = ["#2563eb", "#16a34a", "#ea580c", "#9333ea", "#0891b2", "#dc2626", "#ca8a04", "#4f46e5", "#0d9488", "#db2777"];

function fmtChartNum(n) {
  const num = Number(n);
  if (!Number.isFinite(num)) return String(n ?? "");
  return num.toLocaleString("en-US", {
    minimumFractionDigits: Number.isInteger(num) ? 0 : 2,
    maximumFractionDigits: 2,
  });
}

function fmtAxisNum(n) {
  const num = Number(n);
  if (!Number.isFinite(num)) return String(n ?? "");
  if (Math.abs(num) >= 1_000_000) return (num / 1_000_000).toLocaleString("en-US", { maximumFractionDigits: 1 }) + "M";
  if (Math.abs(num) >= 10_000) return (num / 1_000).toLocaleString("en-US", { maximumFractionDigits: 0 }) + "k";
  return fmtChartNum(num);
}

function renderSvgByChartType(type, labels, values, title = "", seriesName = "") {
  const maxVal = Math.max(...values, 1);
  const sumVal = values.reduce((a, b) => a + Math.max(0, b), 0) || 1;

  if (type === "pie") {
    const w = 520, h = 235, cx = 120, cy = 118, r = 86, innerR = 50;
    let angleStart = -Math.PI / 2;
    let paths = "";
    let legend = "";
    values.forEach((v, idx) => {
      const val = Math.max(0, v);
      const sliceAngle = (val / sumVal) * Math.PI * 2;
      const angleEnd = angleStart + sliceAngle;
      const color = CHART_PALETTE[idx % CHART_PALETTE.length];
      const pct = ((val / sumVal) * 100).toFixed(1);
      const lbl = escapeHtml(labels[idx] || `รายการ ${idx + 1}`);
      const vFmt = fmtChartNum(v);

      if (sliceAngle >= Math.PI * 1.999) {
        paths += `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${color}"><title>${lbl}: ${vFmt} (${pct}%)</title></circle>`;
      } else if (sliceAngle > 0.001) {
        const x1 = cx + r * Math.cos(angleStart);
        const y1 = cy + r * Math.sin(angleStart);
        const x2 = cx + r * Math.cos(angleEnd);
        const y2 = cy + r * Math.sin(angleEnd);
        const largeArc = sliceAngle > Math.PI ? 1 : 0;
        paths += `<path d="M ${cx} ${cy} L ${x1} ${y1} A ${r} ${r} 0 ${largeArc} 1 ${x2} ${y2} Z" fill="${color}" stroke="#ffffff" stroke-width="2"><title>${lbl}: ${vFmt} (${pct}%)</title></path>`;
      }
      if (idx < 8) {
        const ly = 28 + idx * 24;
        legend += `<rect x="235" y="${ly - 10}" width="12" height="12" rx="3" fill="${color}"/>`;
        legend += `<text x="254" y="${ly}" font-size="12" fill="#27272a">${lbl.slice(0, 18)} — <tspan font-weight="700">${vFmt}</tspan> (${pct}%)</text>`;
      }
      angleStart = angleEnd;
    });
    const sumShort = sumVal >= 1_000_000 ? fmtAxisNum(sumVal) : fmtChartNum(sumVal);
    paths += `<circle cx="${cx}" cy="${cy}" r="${innerR}" fill="#ffffff"><title>รวมทั้งหมด: ${fmtChartNum(sumVal)}</title></circle>`;
    paths += `<text x="${cx}" y="${cy - 5}" text-anchor="middle" font-size="11" fill="#71717a">รวมทั้งหมด</text>`;
    paths += `<text x="${cx}" y="${cy + 13}" text-anchor="middle" font-size="12" font-weight="700" fill="#18181b">${sumShort}</text>`;
    return `<svg viewBox="0 0 ${w} ${h}" style="width:100%;max-width:${w}px;height:auto;display:block;font-family:inherit">${paths}${legend}</svg>`;
  }

  if (type === "hbar") {
    const rowH = 32;
    const maxValChars = Math.max(...values.map((v) => fmtChartNum(v).length), 6);
    const w = 560;
    const h = Math.max(140, values.length * rowH + 36);
    const padL = 135;
    const padR = Math.max(75, maxValChars * 7.8 + 18);
    const padT = 14;
    const plotW = Math.max(120, w - padL - padR);
    let svg = `<svg viewBox="0 0 ${w} ${h}" style="width:100%;max-width:${w}px;height:auto;display:block;font-family:inherit">`;
    values.forEach((v, idx) => {
      const y = padT + idx * rowH;
      const bw = Math.max(3, (Math.max(0, v) / maxVal) * plotW);
      const color = CHART_PALETTE[idx % CHART_PALETTE.length];
      const lbl = escapeHtml(labels[idx] || "");
      const vFmt = fmtChartNum(v);
      svg += `<text x="${padL - 10}" y="${y + 16}" text-anchor="end" font-size="12" fill="#27272a">${lbl.slice(0, 18)}</text>`;
      svg += `<rect x="${padL}" y="${y + 3}" width="${bw}" height="20" rx="4" fill="${color}"><title>${lbl}: ${vFmt}</title></rect>`;
      svg += `<text x="${padL + bw + 7}" y="${y + 17}" font-size="12" font-weight="700" fill="#1d4ed8">${vFmt}</text>`;
    });
    svg += `</svg>`;
    return svg;
  }

  if (type === "line") {
    const stepSpacing = Math.max(76, Math.max(...values.map((v) => fmtChartNum(v).length), 4) * 7.2);
    const w = Math.max(480, values.length * stepSpacing + 86);
    const h = 240;
    const padL = 58, padR = 34, padT = 28, padB = 46;
    const plotW = w - padL - padR;
    const plotH = h - padT - padB;
    const stepX = values.length > 1 ? plotW / (values.length - 1) : plotW;

    let svg = `<svg viewBox="0 0 ${w} ${h}" style="width:100%;max-width:${w}px;height:auto;display:block;font-family:inherit">`;
    for (let g = 0; g <= 4; g++) {
      const gy = padT + plotH - (g / 4) * plotH;
      const gVal = fmtAxisNum((maxVal * g) / 4);
      svg += `<line x1="${padL}" y1="${gy}" x2="${w - padR}" y2="${gy}" stroke="#e4e4e7" stroke-dasharray="3,3"/>`;
      svg += `<text x="${padL - 8}" y="${gy + 4}" text-anchor="end" font-size="11" fill="#71717a">${gVal}</text>`;
    }

    const pts = values.map((v, idx) => {
      const px = values.length > 1 ? padL + idx * stepX : padL + plotW / 2;
      const py = padT + plotH - (Math.max(0, v) / maxVal) * plotH;
      return { x: px, y: py, v, vFmt: fmtChartNum(v), lbl: escapeHtml(labels[idx] || "") };
    });

    if (pts.length > 1) {
      const areaD = `M ${pts[0].x} ${padT + plotH} ` + pts.map((p) => `L ${p.x} ${p.y}`).join(" ") + ` L ${pts[pts.length - 1].x} ${padT + plotH} Z`;
      const lineD = pts.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x} ${p.y}`).join(" ");
      svg += `<path d="${areaD}" fill="rgba(37, 99, 235, 0.10)"/>`;
      svg += `<path d="${lineD}" fill="none" stroke="#2563eb" stroke-width="2.5"/>`;
    }
    for (const p of pts) {
      svg += `<circle cx="${p.x}" cy="${p.y}" r="4.5" fill="#ffffff" stroke="#2563eb" stroke-width="2.5"><title>${p.lbl}: ${p.vFmt}</title></circle>`;
      svg += `<text x="${p.x}" y="${p.y - 9}" text-anchor="middle" font-size="11" font-weight="700" fill="#1d4ed8">${p.vFmt}</text>`;
      svg += `<text x="${p.x}" y="${padT + plotH + 18}" text-anchor="middle" font-size="11.5" fill="#3f3f46">${p.lbl.slice(0, 12)}</text>`;
    }
    svg += `</svg>`;
    return svg;
  }

  // Default: Vertical Bar Chart ("bar")
  const stepSpacing = Math.max(74, Math.max(...values.map((v) => fmtChartNum(v).length), 4) * 7.2);
  const w = Math.max(480, values.length * stepSpacing + 80);
  const h = 240;
  const padL = 58, padR = 24, padT = 28, padB = 46;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;
  const stepX = plotW / values.length;
  const barW = Math.min(44, Math.max(18, stepX * 0.52));

  let svg = `<svg viewBox="0 0 ${w} ${h}" style="width:100%;max-width:${w}px;height:auto;display:block;font-family:inherit">`;
  for (let g = 0; g <= 4; g++) {
    const gy = padT + plotH - (g / 4) * plotH;
    const gVal = fmtAxisNum((maxVal * g) / 4);
    svg += `<line x1="${padL}" y1="${gy}" x2="${w - padR}" y2="${gy}" stroke="#e4e4e7" stroke-dasharray="3,3"/>`;
    svg += `<text x="${padL - 8}" y="${gy + 4}" text-anchor="end" font-size="11" fill="#71717a">${gVal}</text>`;
  }

  values.forEach((v, idx) => {
    const bh = Math.max(2, (Math.max(0, v) / maxVal) * plotH);
    const bx = padL + idx * stepX + (stepX - barW) / 2;
    const by = padT + plotH - bh;
    const lbl = escapeHtml(labels[idx] || "");
    const vFmt = fmtChartNum(v);
    const color = CHART_PALETTE[idx % CHART_PALETTE.length];
    svg += `<rect x="${bx}" y="${by}" width="${barW}" height="${bh}" rx="5" fill="${color}"><title>${lbl}: ${vFmt}</title></rect>`;
    svg += `<text x="${bx + barW / 2}" y="${by - 6}" text-anchor="middle" font-size="11" font-weight="700" fill="#1d4ed8">${vFmt}</text>`;
    svg += `<text x="${bx + barW / 2}" y="${padT + plotH + 18}" text-anchor="middle" font-size="11.5" fill="#3f3f46">${lbl.slice(0, 12)}</text>`;
  });
  svg += `</svg>`;
  return svg;
}


function buildInteractiveChartCardHtml(initType, labels, values, title = "", seriesName = "") {
  const fullTitle = [title || "กราฟสรุปข้อมูล", seriesName ? `(${seriesName})` : ""].filter(Boolean).join(" ");
  const payloadAttr = escapeHtml(JSON.stringify({ type: initType, labels, values, title, seriesName }));
  const svgHtml = renderSvgByChartType(initType, labels, values, title, seriesName);
  const types = [
    ["bar", "📊 แท่ง"],
    ["hbar", "📋 แนวนอน"],
    ["line", "📈 เส้น"],
    ["pie", "🍩 วงกลม"],
  ];
  const btnsHtml = types
    .map(
      ([t, label]) =>
        `<button type="button" class="ai-chart-type-btn${t === initType ? " active" : ""}" data-chart-type="${t}">${label}</button>`
    )
    .join("");

  return (
    `<div class="ai-chart-card" data-chart-payload="${payloadAttr}">` +
      `<div class="ai-chart-head">` +
        `<div class="ai-chart-title">📊 ${escapeHtml(fullTitle)}</div>` +
        `<div class="ai-chart-tabs">${btnsHtml}</div>` +
      `</div>` +
      `<div class="ai-chart-body">${svgHtml}</div>` +
    `</div>`
  );
}

function tryRenderMermaidOrJsonChart(lang, rawCode) {
  const l = (lang || "").toLowerCase();
  if (l !== "mermaid" && l !== "chart" && l !== "json-chart") return null;
  let chartType = "bar";
  let title = "";
  let labels = [];
  let values = [];
  let seriesName = "";

  if (l === "chart" || l === "json-chart") {
    try {
      const obj = JSON.parse(rawCode);
      chartType = ["bar", "hbar", "line", "pie"].includes(String(obj.type || "").toLowerCase())
        ? String(obj.type).toLowerCase()
        : "bar";
      title = obj.title || "";
      labels = Array.isArray(obj.labels) ? obj.labels.map(String) : [];
      values = Array.isArray(obj.values || obj.data) ? (obj.values || obj.data).map(Number) : [];
      seriesName = obj.series || "";
    } catch (_) {
      return null;
    }
  } else {
    if (!/(barChart|xychart|pie|line)/i.test(rawCode)) return null;
    if (/^\s*pie/im.test(rawCode)) chartType = "pie";
    else if (/\bline\s*\[/i.test(rawCode) && !/\bbar\s*\[/i.test(rawCode)) chartType = "line";

    const tMatch = rawCode.match(/title\s+([^\n]+)/i);
    if (tMatch) title = tMatch[1].replace(/^["']|["']$/g, "").trim();

    const xMatch = rawCode.match(/x-?axis\s+(?:\[([^\]]+)\]|([^\n]+))/i);
    if (xMatch) {
      const rawX = (xMatch[1] || xMatch[2] || "").trim();
      labels = rawX.includes(",")
        ? rawX.split(",").map((s) => s.replace(/^["']|["']$/g, "").trim()).filter(Boolean)
        : rawX.split(/\s+/).map((s) => s.replace(/^["']|["']$/g, "").trim()).filter(Boolean);
    }

    const barMatch = rawCode.match(/(?:bar|line)\s*\[([^\]]+)\]/i);
    const serMatch = rawCode.match(/"([^"]+)"\s*:\s*([0-9.,\s]+)/);
    if (barMatch) {
      values = barMatch[1].split(/[\s,]+/).map(Number).filter((n) => !Number.isNaN(n));
    } else if (serMatch && labels.length > 0) {
      seriesName = serMatch[1];
      values = serMatch[2].trim().split(/[\s,]+/).map(Number).filter((n) => !Number.isNaN(n));
    } else {
      for (const ln of rawCode.split("\n")) {
        const pm = ln.match(/^\s*"([^"]+)"\s*:\s*([0-9.]+)/);
        if (pm) {
          labels.push(pm[1]);
          values.push(Number(pm[2]));
        }
      }
    }
  }

  if (!values.length || values.some((v) => Number.isNaN(v))) return null;
  while (labels.length < values.length) labels.push(`รายการ ${labels.length + 1}`);
  return buildInteractiveChartCardHtml(chartType, labels, values, title, seriesName);
}

function renderSafeMarkdown(markdownText) {
  const src = String(markdownText ?? "").replace(/\r\n/g, "\n");
  const codeBlocks = [];

  const withoutFences = src.replace(/```([A-Za-z0-9_+.\-]*)\n([\s\S]*?)```/g, (_, lang, code) => {
    const idx = codeBlocks.length;
    const cleanLang = (lang || "code").trim();
    const trimmedCode = code.replace(/\n$/, "");
    const chartHtml = tryRenderMermaidOrJsonChart(cleanLang, trimmedCode);
    if (chartHtml) {
      codeBlocks.push(chartHtml);
      return `\n\u0000CODEBLOCK_${idx}\u0000\n`;
    }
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
function formatApiErrorDetail(detail, status) {
  if (!detail) return `ผิดพลาด (${status})`;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const msgs = detail.map((item) => {
      if (typeof item === "string") return item;
      const field = Array.isArray(item?.loc) ? String(item.loc[item.loc.length - 1] || "") : "";
      const type = String(item?.type || "");
      const msg = String(item?.msg || "");

      if (field === "password" || field === "new_password") {
        if (type.includes("too_short") || msg.includes("at least 8")) {
          return "รหัสผ่านต้องมีความยาวอย่างน้อย 8 ตัวอักษร";
        }
        if (type.includes("too_long")) {
          return "รหัสผ่านยาวเกินกำหนด (ไม่เกิน 128 ตัวอักษร)";
        }
      }
      if (field === "username") {
        return "ชื่อผู้ใช้ต้องมีความยาว 3–32 ตัวอักษร และใช้ได้เฉพาะ A-Z, a-z, 0-9, _ . -";
      }
      if (field === "email") {
        return "รูปแบบอีเมลไม่ถูกต้อง";
      }
      if (field === "source_url") {
        return "กรุณาระบุแหล่งที่มาหรือ URL อ้างอิง";
      }
      if (field === "retrieved_date") {
        return "กรุณาระบุวันที่ได้มาของข้อมูล";
      }
      return field ? `${field}: ${msg || "ข้อมูลไม่ถูกต้อง"}` : msg || "ข้อมูลที่กรอกไม่ถูกต้องตามเงื่อนไข";
    });
    return [...new Set(msgs.filter(Boolean))].join(" · ");
  }
  if (typeof detail === "object") {
    return detail.message || detail.msg || JSON.stringify(detail);
  }
  return String(detail);
}

async function api(method, path, body) {
  const opts = { method, credentials: "same-origin", headers: {} };
  if (body instanceof FormData) {
    opts.body = body;
  } else if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(`/web${path}`, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(formatApiErrorDetail(data.detail, res.status));
    err.status = res.status;
    throw err;
  }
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
        if (isRegEmailDuplicate) {
          throw new Error("อีเมลนี้ถูกใช้สมัครสมาชิกไปแล้ว กรุณาใช้อีเมลอื่น");
        }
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

function getUserRole(u = currentUser) {
  if (!u) return "user";
  if (u.is_admin || u.role === "admin") return "admin";
  if (u.is_editor || u.role === "editor") return "editor";
  return "user";
}

function isAdminUser(u = currentUser) {
  return getUserRole(u) === "admin";
}

function canManageKbUser(u = currentUser) {
  const r = getUserRole(u);
  return r === "admin" || r === "editor";
}

function formatRoleLabel(u) {
  const r = getUserRole(u);
  if (r === "admin") return "Admin";
  if (r === "editor") return "Knowledge Editor";
  return "User";
}

function applyKbRbacUI() {
  const canManage = canManageKbUser();
  const canModifyKb = canManage || !kbAdminOnlyUpload;
  if ($("#kb-upload-card")) $("#kb-upload-card").hidden = !canModifyKb;
  if ($("#kb-readonly-banner")) $("#kb-readonly-banner").hidden = canModifyKb;
  $("#app").classList.toggle("role-user-view", !canManage);

  $$("#kb-view .kb-table th.col-name").forEach((th, idx) => {
    if (!canManage) {
      th.textContent = idx === 1 ? "รายการประกาศ" : "ชื่อไฟล์ / รายการ";
    } else {
      th.textContent = idx === 1 ? "หัวข้อประกาศ / ลิงก์ต้นฉบับ" : "ชื่อไฟล์";
    }
  });
  $$("#kb-view .kb-table th.col-date").forEach((th) => {
    th.textContent = canManage ? "วันที่" : "วันที่นำเข้า";
  });
}

function ensureKbSevenColumnsDom() {
  for (const tbl of $$("#kb-view .kb-table:not(.kb-table-blocked)")) {
    const tr = tbl.querySelector("thead tr");
    if (!tr || tr.querySelector("th.col-models")) continue;
    const chunksTh = tr.querySelector("th.col-chunks");
    const statusTh = tr.querySelector("th.col-status");
    if (statusTh) statusTh.textContent = "สถานะ / ความคืบหน้า";
    if (chunksTh) {
      const th = document.createElement("th");
      th.className = "col-models";
      th.textContent = "โมเดล & เวลาที่ใช้";
      chunksTh.insertAdjacentElement("afterend", th);
    }
  }
}

let qaRatingFilter = "all";
let qaStatusFilter = "all";

function ensureQaSettingsTabDom() {
  const tabsWrap = $("#settings-view .kb-tabs");
  if (tabsWrap && !tabsWrap.querySelector('[data-st-tab="qalog"]')) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "kb-tab st-main-tab";
    btn.dataset.stTab = "qalog";
    btn.innerHTML = '📊 QA Log (ตรวจคำตอบ) <span id="badge-qalog" class="kb-badge">0</span>';
    btn.addEventListener("click", () => setSettingsTab("qalog"));
    tabsWrap.appendChild(btn);
  }
  const bodyWrap = $("#settings-view .kb-body");
  if (bodyWrap && !$("#st-panel-qalog")) {
    const sec = document.createElement("section");
    sec.id = "st-panel-qalog";
    sec.className = "kb-panel";
    sec.hidden = true;
    sec.innerHTML = `
      <div class="kb-card">
        <div class="st-head-between">
          <div>
            <div class="kb-card-title">📊 รายงานตรวจสอบคุณภาพการตอบคำถาม (QA Evaluation Log)</div>
            <div class="meta">กรองดูรายการที่ผู้ใช้แจ้งปรับปรุง (👎) และคลิกป้ายสถานะเพื่อบันทึกว่าอัปเดตเข้าคลังความรู้แล้ว</div>
          </div>
          <button type="button" id="btn-refresh-qalog" class="btn-secondary">↻ รีเฟรชข้อมูล</button>
        </div>
        <div class="qa-filter-bar">
          <select id="qa-filter-rating" style="width:auto;min-width:190px;padding:6px 10px;font-size:13px">
            <option value="all">คะแนนทั้งหมด (👍 + 👎)</option>
            <option value="bad">เฉพาะต้องปรับปรุง (👎)</option>
            <option value="good">เฉพาะตอบถูกต้อง (👍)</option>
          </select>
          <select id="qa-filter-status" style="width:auto;min-width:210px;padding:6px 10px;font-size:13px">
            <option value="all">สถานะทั้งหมด</option>
            <option value="pending">⏳ เฉพาะรอตรวจสอบ</option>
            <option value="resolved">✓ อัปเดตเข้าคลังความรู้แล้ว</option>
          </select>
        </div>
        <div id="st-qalog-summary" class="inspect-summary-bar" style="margin-top:10px"></div>
        <div id="st-qalog-list" style="display:flex;flex-direction:column;gap:10px;margin-top:10px"></div>
      </div>
    `;
    bodyWrap.appendChild(sec);
    $("#btn-refresh-qalog").addEventListener("click", loadSettingsQaLogPanel);
    $("#qa-filter-rating").addEventListener("change", (e) => {
      qaRatingFilter = e.target.value;
      loadSettingsQaLogPanel();
    });
    $("#qa-filter-status").addEventListener("change", (e) => {
      qaStatusFilter = e.target.value;
      loadSettingsQaLogPanel();
    });
  }
}

async function loadSettingsQaLogPanel() {
  ensureQaSettingsTabDom();
  const sumEl = $("#st-qalog-summary");
  const listEl = $("#st-qalog-list");
  if (!sumEl || !listEl) return;
  try {
    const qs = `?rating_filter=${encodeURIComponent(qaRatingFilter)}&status_filter=${encodeURIComponent(qaStatusFilter)}`;
    const data = await api("GET", `/qa-feedback${qs}`);
    const total = (data.good_count || 0) + (data.bad_count || 0);
    const rate = total > 0 ? Math.round((data.good_count / total) * 100) : 100;
    const pendBad = Number(data.pending_bad_count ?? data.bad_count ?? 0);
    if ($("#badge-qalog")) {
      $("#badge-qalog").textContent = pendBad > 0 ? `${total} (รอตรวจ ${pendBad})` : String(total);
    }
    sumEl.innerHTML = `
      <span>👍 <strong>ตอบถูกต้อง:</strong> ${data.good_count} ครั้ง</span> ·
      <span>👎 <strong>ต้องปรับปรุง:</strong> ${data.bad_count} ครั้ง (⏳ รอตรวจสอบ ${pendBad} · ✓ แก้ไขแล้ว ${data.resolved_bad_count || 0})</span> ·
      <span>🎯 <strong>ความพึงพอใจ:</strong> ${total > 0 ? rate + "%" : "ยังไม่มีการประเมิน"}</span>
    `;
    listEl.replaceChildren();
    if (!data.items || data.items.length === 0) {
      listEl.innerHTML = '<div class="inspect-ok-box">ไม่พบรายการตามตัวกรองที่เลือกครับ</div>';
      return;
    }
    for (const it of data.items) {
      const isBad = it.rating < 0;
      const curStatus = it.qa_status === "resolved" ? "resolved" : "pending";
      const card = document.createElement("div");
      card.className = "inspect-chunk-card";
      card.style.borderColor = isBad ? (curStatus === "resolved" ? "#15803d" : "#b91c1c") : "#15803d";

      const head = document.createElement("div");
      head.className = "inspect-chunk-head";
      head.style.alignItems = "center";
      head.style.gap = "8px";
      head.style.flexWrap = "wrap";

      const leftSpan = document.createElement("span");
      leftSpan.style.color = isBad ? "#fca5a5" : "#86efac";
      leftSpan.textContent = `${isBad ? "👎 ต้องปรับปรุง" : "👍 ถูกต้อง"} · โดย ${it.username} (${fmtDate(it.created_at)})`;

      const rightBox = document.createElement("div");
      rightBox.style.display = "inline-flex";
      rightBox.style.alignItems = "center";
      rightBox.style.gap = "8px";

      if (isBad) {
        const stBtn = document.createElement("button");
        stBtn.type = "button";
        stBtn.className = `qa-status-btn ${curStatus}`;
        stBtn.textContent = curStatus === "resolved" ? "✓ อัปเดตเข้าคลังความรู้แล้ว" : "⏳ รอตรวจสอบ (คลิกเมื่อแก้แล้ว)";
        stBtn.addEventListener("click", async () => {
          const nextSt = curStatus === "resolved" ? "pending" : "resolved";
          stBtn.disabled = true;
          try {
            await api("PATCH", `/qa-feedback/${it.id}/status`, { qa_status: nextSt });
            await loadSettingsQaLogPanel();
          } catch (err) {
            uiAlert(err.message, "อัปเดตสถานะไม่สำเร็จ");
            stBtn.disabled = false;
          }
        });
        rightBox.appendChild(stBtn);
      }

      const agSpan = document.createElement("span");
      agSpan.textContent = `Agent: ${it.agent || "-"}`;
      rightBox.appendChild(agSpan);

      head.append(leftSpan, rightBox);

      const bodyDiv = document.createElement("div");
      bodyDiv.className = "inspect-chunk-body";
      bodyDiv.innerHTML =
        `<strong>คำถาม:</strong> ${escapeHtml(it.question || "-")}\n` +
        `<strong>คำตอบ:</strong> ${escapeHtml((it.answer || "").slice(0, 450))}${(it.answer || "").length > 450 ? "..." : ""}` +
        (it.feedback_note ? `\n\n<span style="color:#fde047">📝 หมายเหตุที่ต้องแก้: ${escapeHtml(it.feedback_note)}</span>` : "");

      card.append(head, bodyDiv);
      listEl.appendChild(card);
    }
  } catch (err) {
    listEl.innerHTML = `<div class="error">${escapeHtml(err.message)}</div>`;
  }
}

async function enterApp(user) {
  currentUser = user;
  if (typeof user.allow_registration === "boolean") allowPublicSignup = user.allow_registration;
  if (typeof user.kb_admin_only === "boolean") kbAdminOnlyUpload = user.kb_admin_only;
  if (typeof user.require_admin_approval === "boolean") requireAdminApproval = user.require_admin_approval;

  $("#auth").hidden = true;
  $("#app").hidden = false;

  const roleVal = getUserRole(user);
  const canManage = canManageKbUser(user);
  const fullName = `${user.first_name || ""} ${user.last_name || ""}`.trim();
  const displayWho = fullName ? `${fullName} (${user.username})` : user.username;
  const roleSuffix = roleVal === "admin" ? " · Admin" : roleVal === "editor" ? " · Editor" : "";
  $("#who").textContent = displayWho + roleSuffix;
  if ($("#user-avatar")) $("#user-avatar").textContent = (user.username || "U").slice(0, 2).toUpperCase();

  // เปิดเมนู Settings ให้ทั้ง Admin และ Knowledge Editor (แต่ข้างในจะซ่อนแท็บตามสิทธิ์)
  if ($("#open-settings")) $("#open-settings").hidden = !canManage;
  $("#password").value = "";

  ensureKbSevenColumnsDom();
  ensureQaSettingsTabDom();
  guardSearchInputsAgainstAutofill();
  applyKbRbacUI();

  const topBar = $("#chat-top-bar");
  if (topBar) {
    let repBtn = $("#btn-qa-report");
    if (canManage && !repBtn) {
      topBar.style.display = "flex";
      topBar.style.justifyContent = "space-between";
      topBar.style.alignItems = "center";
      repBtn = document.createElement("button");
      repBtn.type = "button";
      repBtn.id = "btn-qa-report";
      repBtn.className = "btn-secondary";
      repBtn.style.fontSize = "12.5px";
      repBtn.style.padding = "4px 10px";
      repBtn.textContent = "📊 ประวัติคุณภาพคำตอบ";
      repBtn.addEventListener("click", openQaFeedbackReportModal);
      topBar.appendChild(repBtn);
    } else if (repBtn) {
      repBtn.hidden = !canManage;
    }
  }

  api("GET", "/knowledge")
    .then((k) => {
      kbDocsCache = k.documents || [];
    })
    .catch(() => {});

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
    desc.textContent = "เริ่มพิมพ์ข้อความด้านล่างเพื่อคุยกับ Agent (รองรับการแสดงผล Markdown, ตารางตัวเลข, กราฟ, ตรวจหลักฐานอ้างอิง และปุ่มคัดลอกคำตอบ)";
    empty.append(ico, heading, desc);
    box.appendChild(empty);
    return;
  }
  for (let i = 0; i < list.length; i++) {
    const m = list[i];
    if (
      i > 0 &&
      m.role === "assistant" &&
      list[i - 1].role === "assistant" &&
      (m.content || "").trim() === (list[i - 1].content || "").trim()
    ) {
      continue;
    }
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
    appendBubble(m.role, m.content, m.route, Boolean(m.ask_web), prevUser, sources, Boolean(m.stopped), {
      messageId: m.id || null,
      rating: m.rating || 0,
      feedbackNote: m.feedback_note || "",
    });
  }
  box.scrollTop = box.scrollHeight;
}

const ROUTE_LABELS = {
  kb: "📚 คลังความรู้ (KB)",
  "kb-hybrid": "🔎 คลังความรู้ (Hybrid: Vector + Keyword)",
  sql: "📊 ตารางข้อมูล (SQL)",
  table: "📊 ตารางข้อมูล (SQL)",
  "data-api": "📊 ข้อมูลจาก Data API",
  web: "🌐 เว็บไซต์",
  direct: "💬 ตอบโดยตรง",
  general: "💬 ตอบโดยตรง",
};

function resolveOriginalDocHref(filename, page) {
  if (!filename || !canManageKbUser()) return "";
  const matchedDoc = kbDocsCache.find((d) => d.filename === filename && d.kind !== "url");
  if (!matchedDoc) return "";
  const pageHash = page !== undefined && page !== null && String(page).match(/^\d+$/) ? `#page=${page}` : "";
  return `/web/knowledge/${matchedDoc.id}/file${pageHash}`;
}


function buildCitationElement(src) {
  const labelParts = [];
  const name = src.title || src.filename || src.source || "เอกสารอ้างอิง";
  labelParts.push(name);
  if (src.page !== undefined && src.page !== null && src.page !== "") {
    const pStr = String(src.page).trim();
    labelParts.push(/^(หน้า|แถว|ชีต|ภาพ)/i.test(pStr) ? pStr : `หน้า ${pStr}`);
  }
  const labelText = labelParts.join(" · ");
  const safeUrl = sanitizeHttpUrl(src.url || src.source_url || "");
  const localFileHref = !safeUrl ? resolveOriginalDocHref(name, src.page) : "";

  if (safeUrl || localFileHref) {
    const a = document.createElement("a");
    a.className = "citation-chip";
    a.href = safeUrl || localFileHref;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    a.title = safeUrl || `คลิกเพื่อเปิดไฟล์ต้นฉบับ (${labelText})`;
    a.textContent = safeUrl ? `🔗 ${labelText}` : `📄 ${labelText}`;
    return a;
  }

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "citation-chip";
  btn.textContent = `📄 ${labelText}`;
  btn.title = "คลิกเพื่อดูรายละเอียดแหล่งอ้างอิง";
  btn.addEventListener("click", () => {
    const detailLines = [`แหล่งอ้างอิง: ${name}`];
    if (src.page) detailLines.push(`ตำแหน่งที่อ้างอิง: ${src.page}`);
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

  // ผูกปุ่มสลับชนิดกราฟสด (แท่ง / แนวนอน / เส้น / วงกลม) บนการ์ดกราฟทุกใบ
  container.querySelectorAll(".ai-chart-card").forEach((card) => {
    if (card.dataset.boundChart) return;
    card.dataset.boundChart = "1";
    card.querySelectorAll(".ai-chart-type-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nextType = btn.dataset.chartType || "bar";
        try {
          const payload = JSON.parse(card.dataset.chartPayload || "{}");
          const bodyEl = card.querySelector(".ai-chart-body");
          if (bodyEl && payload.values) {
            bodyEl.innerHTML = renderSvgByChartType(
              nextType,
              payload.labels || [],
              payload.values || [],
              payload.title || "",
              payload.seriesName || ""
            );
            card.querySelectorAll(".ai-chart-type-btn").forEach((b) =>
              b.classList.toggle("active", b.dataset.chartType === nextType)
            );
          }
        } catch (_) {}
      });
    });
  });

  // เพิ่มปุ่ม "📊 แปลงตารางนี้เป็นกราฟ" เหนือตาราง Markdown ที่มีคอลัมน์ตัวเลขโดยอัตโนมัติ
  container.querySelectorAll(".md-table-wrap").forEach((wrap) => {
    if (wrap.dataset.chartBtnChecked) return;
    wrap.dataset.chartBtnChecked = "1";
    const tbl = wrap.querySelector("table.md-table");
    if (!tbl) return;
    const ths = Array.from(tbl.querySelectorAll("thead th")).map((th) => th.textContent.trim());
    const trs = Array.from(tbl.querySelectorAll("tbody tr"));
    if (ths.length < 2 || trs.length < 2) return;

    let numColIdx = -1;
    for (let c = 1; c < ths.length; c++) {
      const nums = trs.map((tr) => {
        const td = tr.children[c];
        const raw = td ? td.textContent.replace(/[฿$€%,\s]/g, "").trim() : "";
        return raw !== "" && !Number.isNaN(Number(raw)) ? Number(raw) : NaN;
      });
      if (nums.every((n) => !Number.isNaN(n))) {
        numColIdx = c;
        break;
      }
    }
    if (numColIdx === -1) return;

    const bar = document.createElement("div");
    bar.className = "tbl-chart-toolbar";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn-tbl-chart";
    btn.textContent = "📊 แปลงตารางนี้เป็นกราฟ (แท่ง / เส้น / วงกลม)";
    let chartBox = null;
    btn.addEventListener("click", () => {
      if (chartBox) {
        chartBox.hidden = !chartBox.hidden;
        btn.textContent = chartBox.hidden
          ? "📊 แปลงตารางนี้เป็นกราฟ (แท่ง / เส้น / วงกลม)"
          : "✕ ซ่อนกราฟของตารางนี้";
        return;
      }
      const labels = trs.map((tr) => (tr.children[0] ? tr.children[0].textContent.trim() : ""));
      const values = trs.map((tr) => Number(tr.children[numColIdx].textContent.replace(/[฿$€%,\s]/g, "").trim()));
      chartBox = document.createElement("div");
      chartBox.innerHTML = buildInteractiveChartCardHtml("bar", labels, values, ths[numColIdx] || "กราฟจากตาราง", ths[0] || "");
      wrap.insertAdjacentElement("afterend", chartBox);
      bindCodeCopyButtons(chartBox);
      btn.textContent = "✕ ซ่อนกราฟของตารางนี้";
    });
    bar.appendChild(btn);
    wrap.insertAdjacentElement("beforebegin", bar);
  });
}

function openEvidenceModal(questionText, answerText, sources) {
  let modal = $("#modal-evidence");
  if (!modal) {
    modal = document.createElement("div");
    modal.id = "modal-evidence";
    modal.className = "modal-backdrop";
    modal.hidden = true;
    modal.innerHTML = `
      <div class="modal-dialog xl">
        <div class="modal-head">
          <span>🔎 ตรวจสอบหลักฐานอ้างอิงเทียบกับคำตอบของ AI</span>
          <button type="button" id="evid-close" class="modal-close">✕</button>
        </div>
        <div id="evid-qa-box" class="inspect-summary-bar" style="flex-direction:column;gap:6px"></div>
        <div id="evid-list" class="inspect-chunks-scroll"></div>
      </div>
    `;
    document.body.appendChild(modal);
    $("#evid-close").addEventListener("click", () => (modal.hidden = true));
    modal.addEventListener("click", (e) => {
      if (e.target === modal) modal.hidden = true;
    });
  }

  $("#evid-qa-box").innerHTML = `
    <div><strong>คำถาม:</strong> ${escapeHtml(questionText || "-")}</div>
    <div style="color:#d4d4d8;font-size:12.5px">💡 <em>วิธีตรวจ: เทียบตัวเลข/เนื้อหาในคำตอบกับชิ้นข้อมูลดิบด้านล่าง หากด้านล่างมีข้อมูลถูกแต่ AI สรุปผิด = เป็นที่โมเดลภาษา / หากด้านล่างไม่มีหน้าที่ต้องการ = ปรับคำค้นหรือขนาด Chunk</em></div>
  `;

  const listEl = $("#evid-list");
  listEl.replaceChildren();
  const arr = Array.isArray(sources) ? sources : [];
  if (arr.length === 0) {
    listEl.innerHTML = '<div class="inspect-warn-box">คำตอบนี้ไม่ได้อ้างอิงชิ้นข้อมูลจากคลังเอกสาร (อาจตอบจากโหมดสนทนาทั่วไป หรือไม่พบข้อมูลในคลัง)</div>';
  } else {
    arr.forEach((s, idx) => {
      const name = s.title || s.filename || s.source || "แหล่งอ้างอิง";
      const pageTxt = s.page ? ` · หน้า ${s.page}` : "";
      const openHref = sanitizeHttpUrl(s.url || s.source_url || "") || resolveOriginalDocHref(name, s.page);
      const linkHtml = openHref
        ? `<a href="${escapeHtml(openHref)}" target="_blank" rel="noopener noreferrer" style="color:#60a5fa;text-decoration:underline">เปิดไฟล์ต้นฉบับ ↗</a>`
        : "";

      const card = document.createElement("div");
      card.className = "inspect-chunk-card";
      card.innerHTML = `
        <div class="inspect-chunk-head">
          <span>หลักฐานชิ้นที่ #${idx + 1}: ${escapeHtml(name + pageTxt)}</span>
          <span>${linkHtml}</span>
        </div>
        <div class="inspect-chunk-body">${escapeHtml(s.snippet || s.text || "(ไม่มีตัวอย่างข้อความแนบมา)")}</div>
      `;
      listEl.appendChild(card);
    });
  }
  modal.hidden = false;
}

async function openQaFeedbackReportModal() {
  try {
    const data = await api("GET", "/qa-feedback");
    let modal = $("#modal-qa-report");
    if (!modal) {
      modal = document.createElement("div");
      modal.id = "modal-qa-report";
      modal.className = "modal-backdrop";
      modal.hidden = true;
      modal.innerHTML = `
        <div class="modal-dialog xl">
          <div class="modal-head">
            <span>📊 รายงานตรวจสอบคุณภาพการตอบคำถาม (QA Evaluation Log)</span>
            <button type="button" id="qa-rep-close" class="modal-close">✕</button>
          </div>
          <div id="qa-rep-summary" class="inspect-summary-bar"></div>
          <div id="qa-rep-list" class="inspect-chunks-scroll"></div>
        </div>
      `;
      document.body.appendChild(modal);
      $("#qa-rep-close").addEventListener("click", () => (modal.hidden = true));
      modal.addEventListener("click", (e) => {
        if (e.target === modal) modal.hidden = true;
      });
    }

    const total = (data.good_count || 0) + (data.bad_count || 0);
    const rate = total > 0 ? Math.round((data.good_count / total) * 100) : 100;
    $("#qa-rep-summary").innerHTML = `
      <span>👍 <strong>ตอบถูกต้อง:</strong> ${data.good_count} ครั้ง</span> ·
      <span>👎 <strong>ต้องปรับปรุง:</strong> ${data.bad_count} ครั้ง</span> ·
      <span>🎯 <strong>อัตราความพึงพอใจ:</strong> ${total > 0 ? rate + "%" : "ยังไม่มีการให้คะแนน"}</span>
    `;

    const listEl = $("#qa-rep-list");
    listEl.replaceChildren();
    if (!data.items || data.items.length === 0) {
      listEl.innerHTML = '<div class="inspect-ok-box">ยังไม่มีรายการประเมินคำตอบ กดปุ่ม 👍 หรือ 👎 ใต้คำตอบในห้องแชทเพื่อเก็บสถิติคุณภาพได้เลยครับ</div>';
    } else {
      for (const it of data.items) {
        const isBad = it.rating < 0;
        const card = document.createElement("div");
        card.className = "inspect-chunk-card";
        card.style.borderColor = isBad ? "#b91c1c" : "#15803d";
        card.innerHTML = `
          <div class="inspect-chunk-head">
            <span style="color:${isBad ? "#fca5a5" : "#86efac"}">${isBad ? "👎 ต้องปรับปรุง" : "👍 ถูกต้อง"} · โดย ${escapeHtml(it.username)} (${fmtDate(it.created_at)})</span>
            <span>Agent: ${escapeHtml(it.agent || "-")}</span>
          </div>
          <div class="inspect-chunk-body"><strong>คำถาม:</strong> ${escapeHtml(it.question || "-")}\n<strong>คำตอบ:</strong> ${escapeHtml((it.answer || "").slice(0, 400))}${(it.answer || "").length > 400 ? "..." : ""}${it.feedback_note ? `\n\n<span style="color:#fde047">📝 หมายเหตุที่ต้องแก้: ${escapeHtml(it.feedback_note)}</span>` : ""}</div>
        `;
        listEl.appendChild(card);
      }
    }
    modal.hidden = false;
  } catch (err) {
    uiAlert(err.message, "ไม่สามารถดึงรายงานได้");
  }
}

function buildAssistantFooter(rawContent, route, sources, stopped = false, meta = {}) {
  const { messageId = null, rating = 0, feedbackNote = "", prevUserQuestion = "" } = meta;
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

  const rightWrap = document.createElement("div");
  rightWrap.className = "qa-tools-right";

  if (Array.isArray(sources) && sources.length > 0) {
    const evBtn = document.createElement("button");
    evBtn.type = "button";
    evBtn.className = "btn-evidence";
    evBtn.textContent = `🔎 ตรวจหลักฐาน (${sources.length})`;
    evBtn.title = "คลิกเพื่อเทียบข้อความต้นทางที่ดึงมากับคำตอบของ AI";
    evBtn.addEventListener("click", () => openEvidenceModal(prevUserQuestion, rawContent, sources));
    rightWrap.appendChild(evBtn);
  }

  if (messageId) {
    let curRating = Number(rating || 0);
    let curNote = feedbackNote || "";
    const btnUp = document.createElement("button");
    btnUp.type = "button";
    btnUp.className = "btn-rate" + (curRating === 1 ? " active-up" : "");
    btnUp.textContent = "👍";
    btnUp.title = "คำตอบถูกต้องแม่นยำ";

    const btnDown = document.createElement("button");
    btnDown.type = "button";
    btnDown.className = "btn-rate" + (curRating === -1 ? " active-down" : "");
    btnDown.textContent = "👎";
    btnDown.title = curNote ? `ต้องปรับปรุง: ${curNote}` : "คำตอบคลาดเคลื่อน / ต้องปรับปรุง";

    const syncRateUi = () => {
      btnUp.classList.toggle("active-up", curRating === 1);
      btnDown.classList.toggle("active-down", curRating === -1);
      btnDown.title = curNote ? `ต้องปรับปรุง: ${curNote}` : "คำตอบคลาดเคลื่อน / ต้องปรับปรุง";
    };

    btnUp.addEventListener("click", async () => {
      try {
        const next = curRating === 1 ? 0 : 1;
        await api("POST", `/messages/${messageId}/feedback`, { rating: next, note: "" });
        curRating = next;
        curNote = "";
        syncRateUi();
      } catch (err) {
        uiAlert(err.message, "บันทึกผลประเมินไม่สำเร็จ");
      }
    });

    btnDown.addEventListener("click", async () => {
      try {
        if (curRating === -1) {
          await api("POST", `/messages/${messageId}/feedback`, { rating: 0, note: "" });
          curRating = 0;
          curNote = "";
          syncRateUi();
          return;
        }
        const reason = await uiPrompt(
          "ระบุจุดที่คำตอบผิดพลาดสั้นๆ (เช่น ดึงผิดหน้า, ตัวเลขคลาดเคลื่อน, ตอบไม่ครบ):",
          curNote,
          "👎 บันทึกจุดที่ต้องปรับปรุง"
        );
        if (reason === null) return;
        await api("POST", `/messages/${messageId}/feedback`, { rating: -1, note: reason });
        curRating = -1;
        curNote = reason;
        syncRateUi();
      } catch (err) {
        uiAlert(err.message, "บันทึกผลประเมินไม่สำเร็จ");
      }
    });

    rightWrap.append(btnUp, btnDown);
  }
// แสดงปุ่มบันทึกเข้าคลังความรู้เฉพาะ Admin / Knowledge Editor เมื่อเป็นผลค้นจากเว็บ (route === "web")
  if (canManageKbUser() && route === "web" && rawContent && !stopped) {
    const curateBtn = document.createElement("button");
    curateBtn.type = "button";
    curateBtn.className = "btn-curate-kb";
    curateBtn.textContent = "📥 บันทึกข้อมูลนี้เข้าคลังความรู้";
    curateBtn.title = "ตรวจสอบและบันทึกคำตอบจากเว็บนี้เข้าสู่คลังความรู้ของหน่วยงาน";
    curateBtn.addEventListener("click", () =>
      openCurateWebToKbModal(prevUserQuestion || "", rawContent, sources || [])
    );
    rightWrap.appendChild(curateBtn);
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
    rightWrap.appendChild(copyBtn);
  }

  footer.append(sourcesWrap, rightWrap);
  return footer;
}

function appendBubble(role, content, route, askWeb = false, prevUserQuestion = null, sources = null, stopped = false, meta = {}) {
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

  // Sprint 1 (แบบ 1A): ปุ่มคัดลอกคำถาม (📋) และแก้ไขคำถามเพื่อถามใหม่ (✎)
  if (role === "user" && content) {
    const actBar = document.createElement("div");
    actBar.className = "user-msg-actions";

    const copyQBtn = document.createElement("button");
    copyQBtn.type = "button";
    copyQBtn.className = "btn-user-act";
    copyQBtn.textContent = "📋 คัดลอก";
    copyQBtn.title = "คัดลอกข้อความคำถามนี้";
    copyQBtn.addEventListener("click", async () => {
      const ok = await copyTextToClipboard(content);
      if (ok) {
        copyQBtn.textContent = "✓ คัดลอกแล้ว";
        setTimeout(() => (copyQBtn.textContent = "📋 คัดลอก"), 1500);
      }
    });

    const editQBtn = document.createElement("button");
    editQBtn.type = "button";
    editQBtn.className = "btn-user-act";
    editQBtn.textContent = "✎ แก้ไข";
    editQBtn.title = "ดึงคำถามนี้ลงมาแก้ไขในช่องพิมพ์เพื่อถามใหม่";
    editQBtn.addEventListener("click", () => {
      const inp = $("#input");
      if (!inp || busy) return;
      inp.value = content;
      inp.style.height = "auto";
      inp.style.height = Math.min(inp.scrollHeight, 160) + "px";
      inp.focus();
      inp.setSelectionRange(inp.value.length, inp.value.length);
    });

    actBar.append(copyQBtn, editQBtn);
    wrap.appendChild(actBar);
  }

  if (role === "assistant") {
    wrap.appendChild(buildAssistantFooter(content, route, sources, stopped, { ...meta, prevUserQuestion }));
  }
  if (role === "assistant" && askWeb && prevUserQuestion && canManageKbUser()) {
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
  stepBar.className = "live-status-pill";

  const spinner = document.createElement("span");
  spinner.className = "live-spinner";

  const stepText = document.createElement("span");
  stepText.className = "live-dots";
  stepText.textContent = initialStatus;

  const elapsedBadge = document.createElement("span");
  elapsedBadge.className = "live-elapsed";
  elapsedBadge.textContent = "0s";

  stepBar.append(spinner, stepText, elapsedBadge);

  const mdWrap = document.createElement("div");
  mdWrap.className = "md-content stream-cursor";

  body.append(stepBar, mdWrap);
  wrap.appendChild(body);
  box.appendChild(wrap);
  box.scrollTop = box.scrollHeight;

  let currentLabel = initialStatus.replace(/\.{2,}$/, "");
  stepText.textContent = currentLabel;
  const startedMs = Date.now();
  const timerId = setInterval(() => {
    const sec = Math.floor((Date.now() - startedMs) / 1000);
    elapsedBadge.textContent = `${sec}s`;
    if (sec === 12 && !mdWrap.textContent.trim()) {
      stepText.textContent = `${currentLabel} (กำลังอ่านและคำนวณข้อมูลเชิงลึก)`;
    } else if (sec === 25 && !mdWrap.textContent.trim()) {
      stepText.textContent = `${currentLabel} (ข้อมูลมีขนาดใหญ่ ระบบยังทำงานอยู่ครับ)`;
    }
  }, 1000);

  function stopTimer() {
    clearInterval(timerId);
  }

  return {
    wrap,
    body,
    stepBar,
    mdWrap,
    setStatus(text) {
      if (!text) return;
      currentLabel = text.replace(/\.{2,}$/, "");
      stepBar.hidden = false;
      stepText.textContent = currentLabel;
    },
    setMarkdown(raw) {
      if (raw && raw.trim()) {
        stepBar.hidden = true;
      }
      mdWrap.innerHTML = renderSafeMarkdown(raw);
      box.scrollTop = box.scrollHeight;
    },
    finalize({ content, route, askWeb, prevUserQuestion, sources, stopped = false, messageId = null }) {
      stopTimer();
      stepBar.remove();
      mdWrap.classList.remove("stream-cursor");
      const trimmed = (content || "").trim();
      const finalContent =
        trimmed ||
        (stopped
          ? "*[หยุดการสร้างคำตอบตามคำสั่งผู้ใช้]*"
          : "*[โมเดลไม่สามารถสรุปคำตอบจากข้อมูลส่วนนี้ได้ กรุณาลองถามเจาะจงขึ้นอีกครั้งครับ]*");
      mdWrap.innerHTML = renderSafeMarkdown(finalContent);
      bindCodeCopyButtons(mdWrap);
      wrap.appendChild(
        buildAssistantFooter(trimmed, route, sources, stopped, {
          messageId,
          rating: 0,
          feedbackNote: "",
          prevUserQuestion,
        })
      );
      if (askWeb && prevUserQuestion && !stopped && canManageKbUser()) {
        wrap.appendChild(buildWebConfirmBar(prevUserQuestion));
      }
      box.scrollTop = box.scrollHeight;
    },
    fail(errMessage) {
      stopTimer();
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
      messageId: data.message_id || null,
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
      messageId: data.message_id || null,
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
  let finalMessageId = null;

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
        if (parsed.message_id) finalMessageId = parsed.message_id;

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
      messageId: finalMessageId,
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
        messageId: finalMessageId,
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
    const activeDoc = kbDocsCache.find((d) => d.status === "processing" && d.progress);
    if (activeDoc && activeDoc.progress) {
      const pct = Number(activeDoc.progress.percent || 5);
      text.textContent = `กำลังนำเข้า "${activeDoc.filename}": ${activeDoc.progress.label || "กำลังประมวลผล..."} (${pct}%)`;
    } else {
      text.textContent = `กำลังสกัดข้อความและสร้างเวกเตอร์ค้นหา (${processingCount} รายการ)...`;
    }
  } else {
    banner.hidden = true;
  }
}

async function loadKb() {
  stopKbPolling();
  ensureKbSevenColumnsDom();
  const data = await api("GET", "/knowledge");
  if (typeof data.kb_admin_only === "boolean") {
    kbAdminOnlyUpload = data.kb_admin_only;
  }
  applyKbRbacUI();

  const exts = (data.allowed_exts || []).join(" ");
  $("#kb-file").accept = (data.allowed_exts || []).join(",");
  $("#kb-hint").textContent = `รองรับ ${exts} · ขนาดไม่เกิน ${data.max_mb} MB ต่อไฟล์ (PDF สแกนและรูปภาพจะ OCR อัตโนมัติ)`;

  kbDocsCache = data.documents || [];
  const isAdmin = canManageKbUser();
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
    (d.ocr_model || "").toLowerCase().includes(q) ||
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

function fmtDurationMs(ms) {
  const n = Number(ms || 0);
  if (!n || n <= 0) return "-";
  if (n < 1000) return `${n} ms`;
  const sec = n / 1000;
  if (sec < 60) return `${sec.toFixed(1)}s`;
  const m = Math.floor(sec / 60);
  const rem = (sec % 60).toFixed(0);
  return `${m}m ${rem}s`;
}

async function openInspectDocModal(docId) {
  let modal = $("#modal-inspect-doc");
  if (!modal) {
    modal = document.createElement("div");
    modal.id = "modal-inspect-doc";
    modal.className = "modal-backdrop";
    modal.hidden = true;
    modal.innerHTML = `
      <div class="modal-dialog xl">
        <div class="modal-head">
          <span id="insp-title">🔍 ตรวจสอบคุณภาพข้อความ OCR &amp; Chunks</span>
          <button type="button" id="insp-close" class="modal-close">✕</button>
        </div>
        <div id="insp-summary" class="inspect-summary-bar"></div>
        <div id="insp-health"></div>
        <div class="kb-upload" style="margin-bottom:10px">
          <input id="insp-filter" type="search" placeholder="พิมพ์คำค้นเพื่อกรองดูเฉพาะชิ้นข้อความ หรือเลขหน้า...">
          <a id="insp-open-orig" href="#" target="_blank" rel="noopener noreferrer" class="btn-secondary" style="text-decoration:none;white-space:nowrap">📄 เปิดไฟล์ต้นฉบับเทียบ</a>
        </div>
        <div id="insp-list" class="inspect-chunks-scroll"></div>
      </div>
    `;
    document.body.appendChild(modal);
    $("#insp-close").addEventListener("click", () => (modal.hidden = true));
    modal.addEventListener("click", (e) => {
      if (e.target === modal) modal.hidden = true;
    });
  }

  $("#insp-title").textContent = "กำลังโหลดข้อมูลข้อความที่สกัดได้...";
  $("#insp-summary").textContent = "";
  $("#insp-health").innerHTML = "";
  $("#insp-list").innerHTML = '<div class="meta" style="padding:20px;text-align:center;color:#d4d4d8">กำลังดึงชิ้นข้อความ...</div>';
  $("#insp-filter").value = "";
  modal.hidden = false;

  try {
    const data = await api("GET", `/knowledge/${docId}/inspect`);
    const doc = data.document;
    const q = data.quality;
    const allChunks = data.chunks || [];

    $("#insp-title").textContent = `🔍 ตรวจข้อความ: ${doc.filename}`;
    const origBtn = $("#insp-open-orig");
    if (doc.has_file) {
      origBtn.hidden = false;
      origBtn.href = `/web/knowledge/${doc.id}/file`;
    } else if (doc.source_url) {
      origBtn.hidden = false;
      origBtn.href = doc.source_url;
    } else {
      origBtn.hidden = true;
    }

    $("#insp-summary").innerHTML = `
      <span>📄 <strong>จำนวนหน้า:</strong> ${doc.pages || "-"} (OCR ${doc.ocr_pages || 0})</span> ·
      <span>🧩 <strong>จำนวนชิ้น (Chunks):</strong> ${q.total_chars ? allChunks.length : 0} ชิ้น</span> ·
      <span>📝 <strong>ตัวอักษรรวม:</strong> ${Number(q.total_chars || 0).toLocaleString()} ตัว (เฉลี่ย ${q.avg_chunk_chars} ตัว/ชิ้น)</span> ·
      <span>🧪 <strong>สัญลักษณ์แปลกปลอม:</strong> ${q.noise_percent}%</span>
    `;

    const healthEl = $("#insp-health");
    if (q.warnings && q.warnings.length > 0) {
      healthEl.className = "inspect-warn-box";
      healthEl.innerHTML = `⚠️ <strong>ข้อสังเกตคุณภาพข้อมูล:</strong><br>• ${q.warnings.map(escapeHtml).join("<br>• ")}`;
    } else {
      healthEl.className = "inspect-ok-box";
      healthEl.innerHTML = `✓ <strong>สุขภาพข้อมูลปกติ:</strong> สกัดตัวอักษรได้ชัดเจน ความยาวต่อชิ้นเหมาะสม พร้อมสำหรับการค้นหาแบบ Hybrid RAG`;
    }

    const renderChunks = () => {
      const kw = ($("#insp-filter").value || "").trim().toLowerCase();
      const filtered = kw
        ? allChunks.filter(
            (c) =>
              c.text.toLowerCase().includes(kw) ||
              String(c.page || "").toLowerCase().includes(kw) ||
              `หน้า ${c.page}`.toLowerCase().includes(kw)
          )
        : allChunks;

      const listEl = $("#insp-list");
      listEl.replaceChildren();
      if (filtered.length === 0) {
        listEl.innerHTML = '<div class="meta" style="padding:20px;text-align:center;color:#d4d4d8">ไม่พบชิ้นข้อความที่ตรงกับคำค้น</div>';
        return;
      }

      const escKw = kw.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const hlRegex = kw ? new RegExp(`(${escKw})`, "gi") : null;

      for (const c of filtered) {
        const card = document.createElement("div");
        card.className = "inspect-chunk-card";
        const pageLabel = c.page ? (String(c.page).match(/^\d+$/) ? `หน้า ${c.page}` : c.page) : "เนื้อหา";
        const safeBody = escapeHtml(c.text);
        const bodyHtml = hlRegex ? safeBody.replace(hlRegex, '<mark class="inspect-hl">$1</mark>') : safeBody;
        card.innerHTML = `
          <div class="inspect-chunk-head">
            <span>ชิ้นที่ #${c.index} (${escapeHtml(pageLabel)})</span>
            <span>${c.chars.toLocaleString()} ตัวอักษร</span>
          </div>
          <div class="inspect-chunk-body">${bodyHtml}</div>
        `;
        listEl.appendChild(card);
      }
    };

    $("#insp-filter").oninput = renderChunks;
    renderChunks();
  } catch (err) {
    modal.hidden = true;
    uiAlert(err.message, "ไม่สามารถเปิดดูข้อมูลได้");
  }
}

function renderDocTable(tbody, docs, modeType) {
  tbody.replaceChildren();
  ensureKbSevenColumnsDom();
  const isAdmin = canManageKbUser();

  if (docs.length === 0) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = isAdmin ? 7 : 3;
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

    if (isAdmin && modeType !== "web" && d.id) {
      const fileLink = document.createElement("a");
      fileLink.href = `/web/knowledge/${d.id}/file`;
      fileLink.target = "_blank";
      fileLink.rel = "noopener noreferrer";
      fileLink.className = "doc-file-link";
      fileLink.title = "คลิกเพื่อเปิดดูหรือดาวน์โหลดไฟล์ต้นฉบับ";
      fileLink.textContent = `📄 ${d.filename}`;
      nameTd.appendChild(fileLink);
    } else {
      const titleDiv = document.createElement("div");
      titleDiv.className = "doc-title";
      titleDiv.textContent = modeType === "web" ? String(d.filename || "").replace(/\.txt$/i, "") : d.filename;
      nameTd.appendChild(titleDiv);
    }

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

    if (d.status === "processing" && d.progress) {
      const pct = Math.max(2, Math.min(99, Number(d.progress.percent || 5)));
      const pWrap = document.createElement("div");
      pWrap.className = "kb-prog-wrap";
      pWrap.innerHTML = `
        <div class="kb-prog-bar"><div class="kb-prog-fill" style="width:${pct}%"></div></div>
        <div class="kb-prog-txt">${escapeHtml(d.progress.label || "กำลังประมวลผล...")} · ${pct}%</div>
      `;
      st.appendChild(pWrap);
    }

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
      const parts = [];
      if (d.pages > 0) parts.push(`${d.pages} หน้า`);
      if (d.ocr_pages > 0) parts.push(`OCR ${d.ocr_pages} หน้า`);
      parts.push(`${d.chunks} ชิ้น`);
      const mainInfo = document.createElement("div");
      mainInfo.style.fontWeight = "600";
      mainInfo.textContent = parts.join(" · ");
      ch.appendChild(mainInfo);

      const cleanNote = String(d.note || "").replace(/\|?\s*OCR:\s*[^|]+/g, "").trim();
      if (cleanNote) {
        const noteSub = document.createElement("div");
        noteSub.className = "meta";
        noteSub.textContent = cleanNote;
        ch.appendChild(noteSub);
      }
    } else if (d.status === "processing" && d.progress && d.progress.total) {
      ch.textContent = `${d.progress.current || 0} / ${d.progress.total}`;
    } else {
      ch.textContent = "-";
    }

    const mdlTd = document.createElement("td");
    mdlTd.className = "col-models";
    if (d.status === "ready") {
      const ocrLabel =
        d.ocr_pages > 0
          ? `👁 OCR: ${d.ocr_model || "ocr"}`
          : d.ocr_model === "sql-table"
          ? "📊 นำเข้าตาราง SQL"
          : "📄 ดึงข้อความตรง";
      const ocrTag = document.createElement("div");
      ocrTag.className = "ocr-model-tag";
      ocrTag.textContent = d.ocr_ms > 0 ? `${ocrLabel} (${fmtDurationMs(d.ocr_ms)})` : ocrLabel;
      mdlTd.appendChild(ocrTag);

      if (d.embedding_model) {
        const embWrap = document.createElement("div");
        const embTag = document.createElement("span");
        embTag.className = "emb-model-tag";
        embTag.textContent =
          d.embed_ms > 0
            ? `🧬 ${d.embedding_model} (${fmtDurationMs(d.embed_ms)})`
            : `🧬 ${d.embedding_model}`;
        embWrap.appendChild(embTag);
        mdlTd.appendChild(embWrap);
      }

      if (d.total_ms > 0) {
        const totDiv = document.createElement("div");
        totDiv.className = "kb-time-sub";
        totDiv.textContent = `⏱ เวลารวมทั้งหมด: ${fmtDurationMs(d.total_ms)}`;
        mdlTd.appendChild(totDiv);
      }
    } else {
      mdlTd.textContent = "-";
    }

    const who = document.createElement("td");
    who.className = "col-owner";
    who.textContent = d.owner || "-";

    const act = document.createElement("td");
    act.className = "col-act";
    act.style.whiteSpace = "nowrap";
    if (d.status === "ready") {
      const inspBtn = document.createElement("button");
      inspBtn.type = "button";
      inspBtn.className = "btn-secondary";
      inspBtn.style.padding = "5px 9px";
      inspBtn.style.fontSize = "12.5px";
      inspBtn.style.marginRight = "6px";
      inspBtn.textContent = "🔍 ตรวจ";
      inspBtn.title = "ตรวจสอบข้อความที่ได้จาก OCR และชิ้นข้อมูล (Chunks)";
      inspBtn.addEventListener("click", () => openInspectDocModal(d.id));
      act.appendChild(inspBtn);
    }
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

    tr.append(nameTd, st, ch, mdlTd, who, when, act);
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

  if (kbAdminOnlyUpload && !canManageKbUser()) {
    $("#kb-msg").textContent = "เฉพาะ Admin และ Knowledge Editor เท่านั้นที่อัปโหลดเอกสารเข้าคลังความรู้กลางได้";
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
      const nextRun = enabled ? Math.floor(Date.now() / 1000) + interval * 3600 : null;
      const updated = await api("PUT", "/knowledge/autocrawl-schedule", {
        auto_crawl_enabled: enabled,
        auto_crawl_interval_hours: interval,
      });
      autoCrawlEnabled = Boolean(updated.auto_crawl_enabled ?? enabled);
      autoCrawlIntervalHours = Number(updated.auto_crawl_interval_hours || interval);
      autoCrawlNextRunTs = updated.auto_crawl_next_run ?? nextRun;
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

function applySettingsRoleVisibility() {
  ensureQaSettingsTabDom();
  const isAdmin = isAdminUser();

  const connTabBtn = document.querySelector('.st-main-tab[data-st-tab="connections"]');
  const modelsTabBtn = document.querySelector('.st-main-tab[data-st-tab="models"]');
  const usersTabBtn = document.querySelector('.st-main-tab[data-st-tab="users"]');

  if (connTabBtn) connTabBtn.hidden = !isAdmin;
  if (usersTabBtn) usersTabBtn.hidden = !isAdmin;
  if (modelsTabBtn) {
    modelsTabBtn.textContent = isAdmin
      ? "🧠 Models / Embedding / OCR"
      : "📖 จัดการตาราง Excel / CSV (Data Dictionary)";
  }

  // ซ่อนฟอร์มตั้งค่า LLM/Embedding/OCR และคำเตือน Rebuild เมื่อเป็น Knowledge Editor
  if ($("#settings-form")) $("#settings-form").hidden = !isAdmin;
  if (!isAdmin && $("#st-rebuild-warn")) $("#st-rebuild-warn").hidden = true;
  if ($("#st-tables-card-title")) {
    $("#st-tables-card-title").textContent = isAdmin
      ? "4. การจัดการคอลัมน์ไฟล์ตารางและคำอธิบาย Data Dictionary (Excel / CSV)"
      : "📖 การจัดการคอลัมน์ไฟล์ตารางและคำอธิบาย Data Dictionary (Excel / CSV)";
  }
}

function setSettingsTab(tab) {
  applySettingsRoleVisibility();
  const isAdmin = isAdminUser();
  if (!isAdmin && (tab === "connections" || tab === "users")) {
    tab = "qalog";
  }
  $$(".st-main-tab").forEach((b) => b.classList.toggle("active", b.dataset.stTab === tab));
  if ($("#st-panel-connections")) $("#st-panel-connections").hidden = tab !== "connections" || !isAdmin;
  if ($("#st-panel-models")) $("#st-panel-models").hidden = tab !== "models";
  if ($("#st-panel-users")) $("#st-panel-users").hidden = tab !== "users" || !isAdmin;
  if ($("#st-panel-qalog")) $("#st-panel-qalog").hidden = tab !== "qalog";

  if (tab === "users" && isAdmin) {
    ensureUsersExtraControls();
    guardSearchInputsAgainstAutofill();
    if ($("#users-search")) {
      $("#users-search").value = "";
      $("#users-search").readOnly = true;
    }
    loadUsers().catch((e) => ($("#st-msg").textContent = e.message));
  } else if (tab === "qalog") {
    loadSettingsQaLogPanel();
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
  applySettingsRoleVisibility();
  setSettingsTab(isAdminUser() ? "connections" : "qalog");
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
  if (s && s.editor_limited) {
    renderTablesSettings(s.tables || []);
    loadSettingsQaLogPanel().catch(() => {});
  } else {
    populateSettingsForm(s);
  }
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

  const ocrSel = $("#st-ocr-provider");
  if (ocrSel && !ocrSel.querySelector('option[value="openthai"]')) {
    const opt = document.createElement("option");
    opt.value = "openthai";
    opt.textContent = "OpenThai 2.1 OCR Text ในเครื่อง (ONNX 6.6MB — รองรับฟอนต์ไม่มีหัว & 2-3 คอลัมน์)";
    ocrSel.prepend(opt);
  }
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
  loadSettingsQaLogPanel().catch(() => {});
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

  const descInputsByTable = {};

  for (const t of tables) {
    const row = document.createElement("div");
    row.className = "st-table-item";

    const tblName = t.table_name || t.name || t.table || t.id || "";
    const matchedDoc = t.doc_id ? kbDocsCache.find((d) => d.id === t.doc_id) : null;
    const srcName =
      t.filename || t.source || t.file || t.doc_name || (matchedDoc ? matchedDoc.filename : "") || tblName || "ไฟล์ตาราง";
    const sheetName = t.sheet || t.label || t.sheet_name || "";
    const rowCount =
      t.row_count ?? t.rows ?? t.count ?? t.total_rows ?? (Array.isArray(t.data) ? t.data.length : 0);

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
    const colMetaList = [];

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

      colMetaList.push({ label: colLabel, sql: colSql, type: colType });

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

    // กล่องพับเก็บได้สำหรับกำหนด Data Dictionary (คำอธิบายคอลัมน์ที่กำกวม)
    const dictDetails = document.createElement("details");
    dictDetails.style.margin = "8px 0";
    dictDetails.style.padding = "8px 12px";
    dictDetails.style.border = "1px solid var(--line)";
    dictDetails.style.borderRadius = "8px";
    dictDetails.style.background = "var(--surface)";

    const dictSummary = document.createElement("summary");
    dictSummary.style.cursor = "pointer";
    dictSummary.style.fontWeight = "600";
    dictSummary.style.fontSize = "13px";
    dictSummary.style.color = "#1d4ed8";
    dictSummary.textContent = "📖 กำหนดคำอธิบายความหมายคอลัมน์ (Data Dictionary — แก้ปัญหาชื่อคอลัมน์กำกวม)";
    dictDetails.appendChild(dictSummary);

    const dictHint = document.createElement("div");
    dictHint.className = "meta";
    dictHint.style.margin = "6px 0 8px";
    dictHint.textContent = "พิมพ์คำอธิบายเฉพาะคอลัมน์ที่ชวนสับสน (เช่น Channel = ช่องทางรับแจ้ง 1212, Conversation Channel = ช่องทางโซเชียลที่ใช้แชท) มีผลทันทีโดยไม่ต้องสร้างเวกเตอร์ใหม่";
    dictDetails.appendChild(dictHint);

    const dictGrid = document.createElement("div");
    dictGrid.style.display = "grid";
    dictGrid.style.gridTemplateColumns = "repeat(auto-fill, minmax(290px, 1fr))";
    dictGrid.style.gap = "8px";

    const tblInputs = [];
    for (const cm of colMetaList) {
      const itemDiv = document.createElement("div");
      itemDiv.style.display = "flex";
      itemDiv.style.flexDirection = "column";
      itemDiv.style.gap = "2px";

      const cLbl = document.createElement("label");
      cLbl.style.fontSize = "12px";
      cLbl.style.fontWeight = "600";
      cLbl.textContent = cm.label;

      const cInp = document.createElement("input");
      cInp.type = "text";
      cInp.placeholder = "คำอธิบายสั้นๆ (เว้นว่างได้)";
      cInp.style.padding = "5px 8px";
      cInp.style.fontSize = "12.5px";
      cInp.dataset.colName = cm.label;
      cInp.dataset.colSql = cm.sql;

      tblInputs.push(cInp);
      itemDiv.append(cLbl, cInp);
      dictGrid.appendChild(itemDiv);
    }
    if (tblName) descInputsByTable[tblName] = { inputs: tblInputs, summaryEl: dictSummary };

    const saveDictBtn = document.createElement("button");
    saveDictBtn.type = "button";
    saveDictBtn.className = "primary";
    saveDictBtn.style.marginTop = "10px";
    saveDictBtn.textContent = "💾 บันทึกคำอธิบายคอลัมน์ (มีผลทันที)";
    saveDictBtn.addEventListener("click", async () => {
      if (!tblName) return;
      saveDictBtn.disabled = true;
      const descriptions = {};
      let filledCount = 0;
      for (const inp of tblInputs) {
        const val = inp.value.trim();
        if (val) {
          descriptions[inp.dataset.colName] = val;
          filledCount++;
        }
      }
      try {
        await api("PUT", `/settings/tables/${tblName}/descriptions`, { descriptions });
        dictSummary.textContent =
          filledCount > 0
            ? `📖 กำหนดคำอธิบายความหมายคอลัมน์ (ตั้งค่าแล้ว ${filledCount} คอลัมน์)`
            : "📖 กำหนดคำอธิบายความหมายคอลัมน์ (Data Dictionary — แก้ปัญหาชื่อคอลัมน์กำกวม)";
        $("#st-ok").textContent = `บันทึกคำอธิบายคอลัมน์ของตาราง ${srcName} เรียบร้อยแล้ว (มีผลทันที)`;
        $("#st-ok").hidden = false;
      } catch (e) {
        $("#st-msg").textContent = e.message;
      } finally {
        saveDictBtn.disabled = false;
      }
    });

    dictDetails.append(dictGrid, saveDictBtn);

    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.className = "btn-secondary";
    saveBtn.textContent = "บันทึกคอลัมน์ข้อความยาวและสร้างเวกเตอร์ตารางนี้ใหม่";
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

    row.append(head, sub, colsWrap, dictDetails, saveBtn);
    box.appendChild(row);
  }

  // โหลดคำอธิบายคอลัมน์ที่เคยบันทึกไว้มาเติมลงในช่องกรอก
  api("GET", "/settings/table-descriptions")
    .then((allDescs) => {
      if (!allDescs || typeof allDescs !== "object") return;
      for (const [tName, dMap] of Object.entries(allDescs)) {
        const entry = descInputsByTable[tName];
        if (!entry || !dMap) continue;
        const normMap = {};
        for (const [k, v] of Object.entries(dMap)) {
          normMap[k.toLowerCase().replace(/[\s_]+/g, "")] = v;
        }
        let cnt = 0;
        for (const inp of entry.inputs) {
          const c1 = inp.dataset.colName || "";
          const c2 = inp.dataset.colSql || "";
          const nk = c1.toLowerCase().replace(/[\s_]+/g, "");
          const val = dMap[c1] || dMap[c2] || normMap[nk] || "";
          if (val) {
            inp.value = val;
            cnt++;
          }
        }
        if (cnt > 0) {
          entry.summaryEl.textContent = `📖 กำหนดคำอธิบายความหมายคอลัมน์ (ตั้งค่าแล้ว ${cnt} คอลัมน์)`;
        }
      }
    })
    .catch(() => {});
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

// ---------- Connections (4 หมวดหมู่: LLM / Embedding / Web Search / API Data Provider + ปุ่มทดสอบทุกจุด) ----------
async function runSingleConnTest(payload, btn, resEl) {
  if (!btn || !resEl) return;
  const orig = btn.textContent;
  btn.disabled = true;
  btn.textContent = "กำลังทดสอบ...";
  resEl.hidden = false;
  resEl.className = "st-test-res";
  resEl.textContent = "กำลังทดสอบการเชื่อมต่อ...";
  try {
    let r;
    try {
      r = await api("POST", "/settings/connections/test", payload);
    } catch (e1) {
      if ((String(e1.message).includes("404") || String(e1.message).includes("Not Found")) && (payload.category === "llm" || payload.category === "embedding")) {
        const baseProv = (payload.conn_id || "").replace(/^emb_/, "") || "custom";
        const fbParams = {
          ...collectFormModelParams(),
          target: payload.category,
          llm_provider: payload.category === "llm" ? baseProv : $("#st-llm-provider").value,
          embedding_provider: payload.category === "embedding" ? baseProv : $("#st-emb-provider").value,
        };
        if (payload.url) fbParams.custom_base_url = payload.url;
        if (payload.model && payload.category === "llm") fbParams.custom_model = payload.model;
        if (payload.model && payload.category === "embedding") fbParams.custom_embedding_model = payload.model;
        const r2 = await api("POST", "/settings/test", fbParams);
        r = {
          provider: r2.provider,
          model: r2.model,
          detail: r2.reply ? `ตอบกลับ: "${r2.reply}"` : `เวกเตอร์ ${r2.dimensions} มิติ`,
          ms: r2.ms,
        };
      } else {
        throw e1;
      }
    }
    resEl.classList.add("ok");
    resEl.textContent = `✓ สำเร็จ (${r.provider}${r.model ? " · " + r.model : ""}) — ${r.detail} (${r.ms} ms)`;
  } catch (err) {
    resEl.classList.add("err");
    resEl.textContent = `✗ ${err.message}`;
  } finally {
    btn.disabled = false;
    btn.textContent = orig;
  }
}

function syncAddGwFields() {
  const cat = $("#gw-category") ? $("#gw-category").value : "llm";
  if ($("#gw-model-row")) $("#gw-model-row").hidden = !(cat === "llm" || cat === "embedding");
  if ($("#gw-data-fields")) $("#gw-data-fields").hidden = cat !== "data_api";
  if ($("#gw-url")) {
    const ph = {
      llm: "https://api.example.com/v1",
      embedding: "https://api.example.com/v1",
      web_search: "https://api.tavily.com",
      data_api: "https://opend.data.go.th/get-ckan/datastore_search",
    };
    $("#gw-url").placeholder = ph[cat] || "https://api.example.com";
  }
  if ($("#gw-model")) {
    $("#gw-model").placeholder = cat === "embedding" ? "เช่น bge-m3 หรือ text-embedding-3-small" : "เช่น gpt-4o-mini";
    if (cat === "embedding" && $("#gw-model").value === "gpt-4o-mini") $("#gw-model").value = "bge-m3";
    if (cat === "llm" && $("#gw-model").value === "bge-m3") $("#gw-model").value = "gpt-4o-mini";
  }
  if ($("#add-gw-test-res")) $("#add-gw-test-res").hidden = true;
}

function ensureAddGatewayModal() {
  if ($("#modal-add-gw")) return;
  const wrap = document.createElement("div");
  wrap.id = "modal-add-gw";
  wrap.className = "modal-backdrop";
  wrap.hidden = true;
  wrap.innerHTML = `
    <form id="form-add-gw" class="modal-dialog">
      <div class="modal-head">
        <span>+ เพิ่ม AI / Embedding / Search หรือ API Data Provider</span>
        <button type="button" id="close-add-gw" class="modal-close">✕</button>
      </div>
      <div class="st-row">
        <label for="gw-category">หมวดหมู่ผู้ให้บริการ (Category)</label>
        <select id="gw-category">
          <option value="llm">🤖 AI / LLM Gateway (OpenAI-Compatible)</option>
          <option value="embedding">🧬 Embedding Gateway (/v1/embeddings)</option>
          <option value="web_search">🌐 Web Search &amp; Crawling Provider</option>
          <option value="data_api">📊 API Data Provider (เช่น Data.go.th CKAN API)</option>
        </select>
      </div>
      <div class="st-row">
        <label for="gw-name">ชื่อผู้ให้บริการ / ชุดข้อมูล (Name)</label>
        <input id="gw-name" type="text" required placeholder="เช่น vLLM, Ollama, ข้อมูลพื้นที่ป่าไม้ Data.go.th">
      </div>
      <div class="st-row">
        <label for="gw-url">API Base URL / Endpoint</label>
        <input id="gw-url" type="url" required placeholder="https://opend.data.go.th/get-ckan/datastore_search">
      </div>
      <div class="st-row" id="gw-model-row">
        <label for="gw-model">ชื่อโมเดลเริ่มต้น (Default Model)</label>
        <input id="gw-model" type="text" value="gpt-4o-mini" placeholder="เช่น gpt-4o-mini หรือ bge-m3">
      </div>
      <div id="gw-data-fields" hidden>
        <div class="st-row">
          <label for="gw-auth-header">HTTP Header สำหรับส่งคีย์ (Data.go.th ใช้คำว่า api-key)</label>
          <input id="gw-auth-header" type="text" value="api-key" placeholder="api-key หรือ Authorization">
        </div>
        <div class="st-row">
          <label for="gw-resource-id">รหัสทรัพยากรชุดข้อมูล (resource_id — เว้นว่างได้หากแนบใน URL แล้ว)</label>
          <input id="gw-resource-id" type="text" placeholder="เช่น d0c73565-ebe4-4890-a88d-3a2b44b0bf43">
        </div>
      </div>
      <div class="st-row">
        <label for="gw-key">API Key / User Token (เว้นว่างได้หากไม่ใช้)</label>
        <input id="gw-key" type="password" placeholder="ระบุ API Key หรือ User Token">
      </div>
      <div id="add-gw-test-res" class="st-test-res" hidden></div>
      <div class="modal-foot-between">
        <button type="button" id="btn-test-add-gw" class="btn-secondary">⚡ ทดสอบเชื่อมต่อ</button>
        <div class="st-btn-group">
          <button type="button" id="cancel-add-gw" class="btn-secondary">ยกเลิก</button>
          <button type="submit" class="primary">บันทึก Provider</button>
        </div>
      </div>
    </form>
  `;
  document.body.appendChild(wrap);

  $("#close-add-gw").addEventListener("click", () => (wrap.hidden = true));
  $("#cancel-add-gw").addEventListener("click", () => (wrap.hidden = true));
  $("#gw-category").addEventListener("change", syncAddGwFields);

  $("#btn-test-add-gw").addEventListener("click", () => {
    const category = $("#gw-category").value;
    runSingleConnTest(
      {
        category,
        url: $("#gw-url").value.trim(),
        api_key: $("#gw-key").value.trim(),
        model: $("#gw-model").value.trim(),
        auth_header: $("#gw-auth-header") ? $("#gw-auth-header").value.trim() : "",
        resource_id: $("#gw-resource-id") ? $("#gw-resource-id").value.trim() : "",
      },
      $("#btn-test-add-gw"),
      $("#add-gw-test-res")
    );
  });

  $("#form-add-gw").addEventListener("submit", async (e) => {
    e.preventDefault();
    const category = $("#gw-category").value;
    const name = $("#gw-name").value.trim();
    const url = $("#gw-url").value.trim();
    const default_model = $("#gw-model").value.trim();
    const api_key = $("#gw-key").value.trim();
    const auth_header = $("#gw-auth-header") ? $("#gw-auth-header").value.trim() : "";
    const resource_id = $("#gw-resource-id") ? $("#gw-resource-id").value.trim() : "";
    try {
      const updated = await api("POST", "/settings/connections", {
        name,
        url,
        api_key,
        category,
        default_model,
        auth_header,
        resource_id,
      });
      wrap.hidden = true;
      populateSettingsForm(updated);
      $("#st-ok").textContent = `เพิ่ม "${name}" เข้าสู่หมวดหมู่เรียบร้อยแล้ว`;
      $("#st-ok").hidden = false;
    } catch (err) {
      uiAlert(err.message, "เพิ่มการเชื่อมต่อไม่สำเร็จ");
    }
  });
}

function openAddGatewayModal() {
  ensureAddGatewayModal();
  $("#gw-category").value = "llm";
  $("#gw-name").value = "";
  $("#gw-url").value = "";
  $("#gw-model").value = "gpt-4o-mini";
  if ($("#gw-auth-header")) $("#gw-auth-header").value = "api-key";
  if ($("#gw-resource-id")) $("#gw-resource-id").value = "";
  $("#gw-key").value = "";
  syncAddGwFields();
  $("#modal-add-gw").hidden = false;
}

function ensureEditConnModalExtras() {
  const form = $("#form-conn");
  if (!form || $("#conn-category")) return;
  const idInput = $("#conn-id");
  const catInput = document.createElement("input");
  catInput.type = "hidden";
  catInput.id = "conn-category";
  idInput.insertAdjacentElement("afterend", catInput);

  const urlRow = $("#conn-url") ? $("#conn-url").closest(".st-row") : null;
  if (urlRow) {
    urlRow.id = "conn-url-row";
    const extraHtml = document.createElement("div");
    extraHtml.innerHTML = `
      <div class="st-row" id="conn-model-row" hidden>
        <label for="conn-model">โมเดลที่ใช้ทดสอบ / ค่าเริ่มต้น (Model)</label>
        <input id="conn-model" type="text" placeholder="เช่น gpt-4o-mini หรือ bge-m3">
      </div>
      <div class="st-row" id="conn-header-row" hidden>
        <label for="conn-auth-header">ชื่อ HTTP Header สำหรับส่ง API Key (เช่น api-key หรือ Authorization)</label>
        <input id="conn-auth-header" type="text" placeholder="api-key">
      </div>
      <div class="st-row" id="conn-resource-row" hidden>
        <label for="conn-resource-id">Resource ID สำหรับทดสอบ CKAN Data API</label>
        <input id="conn-resource-id" type="text" placeholder="ระบุรหัสทรัพยากร (resource_id) จาก data.go.th">
      </div>
    `;
    urlRow.insertAdjacentElement("afterend", extraHtml);
  }
  const keyRow = $("#conn-key") ? $("#conn-key").closest(".st-row") : null;
  if (keyRow) keyRow.id = "conn-key-row";

  const foot = form.querySelector(".modal-foot, .modal-foot-between");
  if (foot && !$("#test-conn-modal-btn")) {
    const resDiv = document.createElement("div");
    resDiv.id = "modal-conn-test-res";
    resDiv.className = "st-test-res";
    resDiv.hidden = true;
    foot.insertAdjacentElement("beforebegin", resDiv);

    foot.className = "modal-foot-between";
    const testBtn = document.createElement("button");
    testBtn.type = "button";
    testBtn.id = "test-conn-modal-btn";
    testBtn.className = "btn-secondary";
    testBtn.textContent = "⚡ ทดสอบเชื่อมต่อ";
    testBtn.addEventListener("click", () => {
      runSingleConnTest(
        {
          conn_id: $("#conn-id").value,
          category: $("#conn-category") ? $("#conn-category").value : "llm",
          url: $("#conn-url").value.trim(),
          api_key: $("#conn-key").value.trim(),
          model: $("#conn-model") ? $("#conn-model").value.trim() : "",
          auth_header: $("#conn-auth-header") ? $("#conn-auth-header").value.trim() : "",
          resource_id: $("#conn-resource-id") ? $("#conn-resource-id").value.trim() : "",
        },
        testBtn,
        resDiv
      );
    });
    foot.prepend(testBtn);
  }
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
    addBtn.textContent = "+ เพิ่ม AI / API Provider";
    addBtn.addEventListener("click", openAddGatewayModal);
    headerEl.appendChild(addBtn);
  }

  const activeLlm = s.llm_provider || "matcha";
  const activeEmb = s.embedding_provider || "huggingface";
  const rawConns = Array.isArray(s.connections) ? [...s.connections] : [];
  const byId = Object.fromEntries(rawConns.map((c) => [c.id, c]));

  if (!rawConns.some((c) => c.category === "embedding")) {
    const mConn = byId.matcha || {};
    const oConn = byId.openrouter || {};
    const gConn = byId.gemini || {};
    const cConn = byId.custom || {};
    rawConns.push(
      {
        id: "emb_huggingface",
        provider_key: "huggingface",
        name: "HuggingFace Local Embeddings (ในเครื่อง)",
        url: "",
        default_model: s.hf_embedding_model || "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        has_key: true,
        masked_key: "Local CPU (ไม่ต้องใช้คีย์)",
        api_type: "Local Sentence-Transformers",
        category: "embedding",
      },
      {
        id: "emb_matcha",
        provider_key: "matcha",
        name: "Matcha Embedding Gateway",
        url: mConn.url || "https://aigateway.ntictsolution.com/v1",
        default_model: s.matcha_embedding_model || "Qwen3-Embedding-4B",
        has_key: Boolean(mConn.has_key),
        masked_key: mConn.masked_key || "",
        api_type: "Embeddings (/v1/embeddings)",
        category: "embedding",
      },
      {
        id: "emb_openrouter",
        provider_key: "openrouter",
        name: "OpenRouter Embeddings",
        url: oConn.url || "https://openrouter.ai/api/v1",
        default_model: s.openrouter_embedding_model || "openai/text-embedding-3-small",
        has_key: Boolean(oConn.has_key),
        masked_key: oConn.masked_key || "",
        api_type: "Embeddings (/v1/embeddings)",
        category: "embedding",
      },
      {
        id: "emb_gemini",
        provider_key: "gemini",
        name: "Google Gemini Embeddings",
        url: gConn.url || "https://generativelanguage.googleapis.com",
        default_model: s.gemini_embedding_model || "models/gemini-embedding-001",
        has_key: Boolean(gConn.has_key),
        masked_key: gConn.masked_key || "",
        api_type: "Gemini Embeddings",
        category: "embedding",
      },
      {
        id: "emb_custom",
        provider_key: "custom",
        name: "Custom / Ollama Embedding Gateway",
        url: cConn.url || s.custom_base_url || "http://localhost:11434/v1",
        default_model: s.custom_embedding_model || "bge-m3",
        has_key: Boolean(cConn.has_key),
        masked_key: cConn.masked_key || "",
        api_type: "OpenAI-Compatible Embeddings",
        category: "embedding",
      }
    );
  }
  if (!rawConns.some((c) => c.category === "data_api")) {
    rawConns.push({
      id: "datagoth",
      name: "Data.go.th — ศูนย์กลางข้อมูลเปิดภาครัฐ (CKAN Data API)",
      url: "https://opend.data.go.th/get-ckan/datastore_search",
      auth_header: "api-key",
      resource_id: "2ed9b52e-5cb9-4a81-bc72-865653b3c42d",
      has_key: false,
      masked_key: "",
      api_type: "CKAN Data API (GET Header: api-key)",
      category: "data_api",
    });
  }
  const allConns = rawConns;

  const groups = [
    {
      key: "llm",
      title: "🤖 1. AI / LLM Gateways (โมเดลภาษาหลัก)",
      items: allConns.filter((c) => (c.category || "llm") === "llm"),
    },
    {
      key: "embedding",
      title: "🧬 2. Embedding Gateways (แปลงข้อความเป็นเวกเตอร์ค้นหา)",
      items: allConns.filter((c) => c.category === "embedding"),
    },
    {
      key: "web_search",
      title: "🌐 3. Web Search & Crawling Providers (ค้นหาเว็บไซต์)",
      items: allConns.filter((c) => c.category === "web_search" || c.id === "tavily"),
    },
    {
      key: "data_api",
      title: "📊 4. API Data Providers (ศูนย์กลางข้อมูลเปิดภาครัฐ Data.go.th / REST Data API)",
      items: allConns.filter((c) => c.category === "data_api"),
    },
  ];

  for (const grp of groups) {
    if (grp.items.length === 0 && grp.key !== "data_api") continue;
    const secHead = document.createElement("div");
    secHead.className = "conn-section-label";
    secHead.style.marginTop = "16px";
    secHead.textContent = grp.title;
    box.appendChild(secHead);

    for (const c of grp.items) {
      const itemWrap = document.createElement("div");
      itemWrap.style.display = "flex";
      itemWrap.style.flexDirection = "column";
      itemWrap.style.gap = "4px";

      const row = document.createElement("div");
      row.className = "conn-row";

      const info = document.createElement("div");
      info.className = "conn-info";
      const urlDiv = document.createElement("div");
      urlDiv.className = "conn-url";
      urlDiv.textContent = `${c.name}${c.url ? " — " + c.url : ""}`;

      const metaParts = [c.api_type];
      if (c.default_model) metaParts.push(`Model: ${c.default_model}`);
      if (c.resource_id) metaParts.push(`resource_id: ${c.resource_id.slice(0, 12)}...`);
      metaParts.push(
        c.id === "emb_huggingface"
          ? c.masked_key
          : c.has_key
          ? `API Key: ตั้งค่าแล้ว (${c.masked_key})`
          : "ยังไม่ได้ตั้ง API Key"
      );

      const subDiv = document.createElement("div");
      subDiv.className = "conn-meta";
      subDiv.textContent = metaParts.filter(Boolean).join(" · ");
      info.append(urlDiv, subDiv);

      const inlineTestRes = document.createElement("div");
      inlineTestRes.className = "st-test-res";
      inlineTestRes.hidden = true;

      const actions = document.createElement("div");
      actions.className = "conn-actions";
      actions.style.display = "flex";
      actions.style.alignItems = "center";
      actions.style.gap = "8px";

      const testBtn = document.createElement("button");
      testBtn.type = "button";
      testBtn.className = "btn-secondary";
      testBtn.style.padding = "4px 10px";
      testBtn.style.fontSize = "12.5px";
      testBtn.textContent = "⚡ ทดสอบ";
      testBtn.title = `ทดสอบการเชื่อมต่อ ${c.name}`;
      testBtn.addEventListener("click", () =>
        runSingleConnTest(
          {
            conn_id: c.id,
            category: grp.key,
            url: c.url || "",
            model: c.default_model || "",
            auth_header: c.auth_header || "",
            resource_id: c.resource_id || "",
          },
          testBtn,
          inlineTestRes
        )
      );
      actions.appendChild(testBtn);

      const gearBtn = document.createElement("button");
      gearBtn.type = "button";
      gearBtn.className = "sb-icon-btn";
      gearBtn.textContent = "⚙️";
      gearBtn.title = "ตั้งค่า URL / API Key / Model";
      gearBtn.addEventListener("click", () => openConnModal(c, grp.key));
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

      if (grp.key === "llm") {
        const toggleLbl = document.createElement("label");
        toggleLbl.className = "switch";
        toggleLbl.title = "คลิกเพื่อเลือกเป็น Active LLM Provider";
        const chk = document.createElement("input");
        chk.type = "checkbox";
        chk.checked =
          c.id === activeLlm ||
          Boolean(c.is_custom_added && activeLlm === "custom" && s.custom_base_url === c.url);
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
      } else if (grp.key === "embedding") {
        const provKey = c.provider_key || (c.is_custom_added ? "custom" : c.id.replace(/^emb_/, ""));
        const toggleLbl = document.createElement("label");
        toggleLbl.className = "switch";
        toggleLbl.title = "คลิกเพื่อเลือกเป็น Active Embedding Provider";
        const chk = document.createElement("input");
        chk.type = "checkbox";
        chk.checked =
          (!c.is_custom_added && provKey === activeEmb) ||
          Boolean(c.is_custom_added && activeEmb === "custom" && s.custom_base_url === c.url);
        chk.addEventListener("change", () => {
          $("#st-emb-provider").value = provKey;
          if (c.is_custom_added) {
            if ($("#st-custom-url")) $("#st-custom-url").value = c.url || "";
            if ($("#st-custom-emb") && c.default_model) $("#st-custom-emb").value = c.default_model;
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
        badge.textContent = grp.key === "data_api" ? (c.has_key ? "Data API พร้อมใช้" : "รอตั้ง API Key") : "Search API";
        actions.appendChild(badge);
      }

      row.append(info, actions);
      itemWrap.append(row, inlineTestRes);
      box.appendChild(itemWrap);
    }
  }
}

function openConnModal(c, categoryKey = "llm") {
  ensureEditConnModalExtras();
  const cat = c.category || categoryKey || "llm";
  $("#conn-id").value = c.id;
  if ($("#conn-category")) $("#conn-category").value = cat;
  $("#modal-conn-title").textContent = `Edit Connection — ${c.name}`;
  $("#conn-url").value = c.url || "";
  if ($("#conn-url-row")) $("#conn-url-row").hidden = c.id === "emb_huggingface";
  if ($("#conn-key-row")) $("#conn-key-row").hidden = c.id === "emb_huggingface";

  if ($("#conn-model-row")) {
    $("#conn-model-row").hidden = !(cat === "llm" || cat === "embedding");
    $("#conn-model").value = c.default_model || "";
  }
  if ($("#conn-header-row")) {
    $("#conn-header-row").hidden = cat !== "data_api";
    $("#conn-auth-header").value = c.auth_header || "api-key";
  }
  if ($("#conn-resource-row")) {
    $("#conn-resource-row").hidden = cat !== "data_api";
    $("#conn-resource-id").value = c.resource_id || "";
  }

  $("#conn-key").value = c.id === "emb_huggingface" ? "" : c.masked_key || "";
  $("#conn-key").type = "password";
  $("#conn-api-type").textContent = c.api_type || "API Gateway";
  if ($("#modal-conn-test-res")) $("#modal-conn-test-res").hidden = true;
  $("#modal-conn").hidden = false;
}

if ($("#test-conn-modal-btn")) {
  $("#test-conn-modal-btn").addEventListener("click", () => {
    runSingleConnTest(
      {
        conn_id: $("#conn-id").value,
        category: $("#conn-category") ? $("#conn-category").value : "llm",
        url: $("#conn-url").value.trim(),
        api_key: $("#conn-key").value.trim(),
        model: $("#conn-model") ? $("#conn-model").value.trim() : "",
        auth_header: $("#conn-auth-header") ? $("#conn-auth-header").value.trim() : "",
        resource_id: $("#conn-resource-id") ? $("#conn-resource-id").value.trim() : "",
      },
      $("#test-conn-modal-btn"),
      $("#modal-conn-test-res")
    );
  });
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
    const default_model = $("#conn-model") ? $("#conn-model").value.trim() : undefined;
    const auth_header = $("#conn-auth-header") ? $("#conn-auth-header").value.trim() : undefined;
    const resource_id = $("#conn-resource-id") ? $("#conn-resource-id").value.trim() : undefined;
    try {
      const updated = await api("PUT", `/settings/connections/${cid}`, {
        url,
        api_key,
        default_model,
        auth_header,
        resource_id,
      });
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
    const avatarUrl = (u.avatar_url || "").trim();
    if (avatarUrl) {
      av.style.overflow = "hidden";
      av.style.padding = "0";
      av.style.background = "transparent";
      const img = document.createElement("img");
      img.src = avatarUrl;
      img.alt = u.username;
      img.style.width = "100%";
      img.style.height = "100%";
      img.style.objectFit = "cover";
      img.style.borderRadius = "50%";
      img.style.display = "block";
      img.addEventListener("error", () => {
        av.removeAttribute("style");
        av.replaceChildren();
        av.textContent = (u.username || "U").slice(0, 2).toUpperCase();
      });
      av.appendChild(img);
    } else {
      av.textContent = (u.username || "U").slice(0, 2).toUpperCase();
    }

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
    const uRole = getUserRole(u);
    const roleBtn = document.createElement("button");
    roleBtn.type = "button";
    const roleClass = uRole === "admin" ? "role-admin" : uRole === "editor" ? "role-editor" : "role-user";
    roleBtn.className = `role-badge ${roleClass}`;
    roleBtn.textContent = formatRoleLabel(u);
    roleBtn.title = "คลิกเพื่อสลับสิทธิ์ (User → Knowledge Editor → Admin)";
    roleBtn.addEventListener("click", async () => {
      const nextRole = uRole === "user" ? "editor" : uRole === "editor" ? "admin" : "user";
      try {
        await api("PATCH", `/users/${u.id}`, { role: nextRole, is_admin: nextRole === "admin" });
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
    $("#edit-user-role").value = getUserRole(u);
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
    const role = $("#edit-user-role").value || "user";
    const is_admin = role === "admin";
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
          role,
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
          role,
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

// ---------- ระบบตั้งค่าชื่อแบรนด์/โลโก้ (วงกลม) และรูปโปรไฟล์ส่วนตัว (User Avatar) ----------
let appBranding = { app_name: "AI Agent", app_icon: "" };

async function uploadAvatarFileToServer(file, kind = "user") {
  if (!file) throw new Error("ไม่ได้เลือกไฟล์รูปภาพ");
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch(`/web/upload-avatar?kind=${encodeURIComponent(kind)}`, {
    method: "POST",
    credentials: "same-origin",
    body: fd,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `อัปโหลดรูปไม่สำเร็จ (${res.status})`);
  }
  return data.url;
}

function isImageUrl(url) {
  const s = String(url || "").trim();
  return s.startsWith("/web/avatars/") || s.startsWith("http://") || s.startsWith("https://");
}

function renderAvatarElement(el, avatarUrl, fallbackText) {
  if (!el) return;
  const cleanUrl = String(avatarUrl || "").trim();
  el.style.borderRadius = "50%";
  el.style.overflow = "hidden";
  if (isImageUrl(cleanUrl)) {
    el.textContent = "";
    el.style.background = "transparent";
    el.style.padding = "0";
    const img = document.createElement("img");
    img.src = cleanUrl;
    img.alt = "avatar";
    img.style.width = "100%";
    img.style.height = "100%";
    img.style.objectFit = "cover";
    img.style.borderRadius = "50%";
    img.style.display = "block";
    img.onerror = () => {
      el.style.background = "";
      el.replaceChildren();
      el.textContent = fallbackText || "U";
    };
    el.replaceChildren(img);
  } else {
    el.style.background = "";
    el.style.padding = "";
    el.replaceChildren();
    el.textContent = fallbackText || "U";
  }
}

function applyBrandingToDOM() {
  const brandName = appBranding.app_name || "AI Agent";
  const brandIcon = String(appBranding.app_icon || "").trim();
  const hasImg = isImageUrl(brandIcon);

  document.title = brandName;

  // 1. หัวมุมซ้ายบนของ Sidebar (โลโก้ในกรอบวงกลม + ชื่อระบบ)
  const sbToggle = document.querySelector("#app .sidebar-toggle");
  const sbHead = sbToggle ? sbToggle.parentElement : null;
  if (sbHead) {
    let brandEl = sbHead.querySelector(".custom-brand-wrap");
    if (!brandEl) {
      const origTitleEl = Array.from(sbHead.children).find(
        (el) => el !== sbToggle && !el.classList.contains("sidebar-toggle")
      );
      if (origTitleEl) {
        origTitleEl.classList.add("custom-brand-wrap");
        origTitleEl.style.display = "inline-flex";
        origTitleEl.style.alignItems = "center";
        origTitleEl.style.gap = "9px";
        brandEl = origTitleEl;
      }
    }
    if (brandEl) {
      brandEl.replaceChildren();
      const badge = document.createElement("span");
      badge.className = "avatar-circle sm";
      badge.style.width = "28px";
      badge.style.height = "28px";
      badge.style.borderRadius = "50%";
      badge.style.overflow = "hidden";
      badge.style.flexShrink = "0";
      renderAvatarElement(badge, hasImg ? brandIcon : "", brandName.slice(0, 2).toUpperCase());
      brandEl.appendChild(badge);

      const txtSpan = document.createElement("span");
      txtSpan.className = "sb-text";
      txtSpan.style.fontWeight = "700";
      txtSpan.textContent = brandName;
      brandEl.appendChild(txtSpan);
    }
  }

  // 2. หน้า Login (#auth)
  const authH1 = document.querySelector("#auth h1, #auth .auth-title");
  if (authH1) {
    authH1.style.display = "flex";
    authH1.style.alignItems = "center";
    authH1.style.justifyContent = "center";
    authH1.style.gap = "10px";
    authH1.replaceChildren();
    if (hasImg) {
      const aImg = document.createElement("img");
      aImg.src = brandIcon;
      aImg.alt = "logo";
      aImg.style.width = "38px";
      aImg.style.height = "38px";
      aImg.style.borderRadius = "50%";
      aImg.style.objectFit = "cover";
      authH1.appendChild(aImg);
    }
    authH1.appendChild(document.createTextNode(brandName));
  }

  // 3. ไอคอนวงกลมตรงกลางหน้าแชทว่าง (.empty-icon)
  const emptyIco = document.querySelector("#messages .empty-icon");
  if (emptyIco) {
    if (hasImg) {
      emptyIco.innerHTML = `<img src="${escapeHtml(brandIcon)}" alt="logo" style="width:56px;height:56px;border-radius:50%;object-fit:cover;box-shadow:0 2px 8px rgba(0,0,0,0.15)">`;
    } else {
      emptyIco.textContent = "✦";
    }
  }
  if ($("#input")) {
    $("#input").placeholder = `พิมพ์คำถาม หรือสั่งงาน ${brandName}... (Enter = ส่ง, Shift+Enter = ขึ้นบรรทัดใหม่, Esc = หยุดตอบ)`;
  }
}

function ensureAdminBrandingCard() {
  if (!isAdminUser()) return;
  const connPanel = $("#st-panel-connections");
  if (!connPanel || $("#admin-branding-card")) return;

  const card = document.createElement("div");
  card.id = "admin-branding-card";
  card.className = "kb-card";
  card.style.marginBottom = "14px";
  card.innerHTML = `
    <div class="st-head-between">
      <div>
        <div class="kb-card-title">🎨 ตั้งค่าชื่อระบบและรูปโลโก้ (System Branding)</div>
        <div class="meta">เปลี่ยนชื่อระบบมุมซ้ายบนและอัปโหลดรูปโลโก้ประจำระบบ (แสดงในกรอบวงกลม)</div>
      </div>
      <button type="button" id="btn-save-branding" class="primary">💾 บันทึกชื่อและโลโก้</button>
    </div>
    <div style="display:flex;align-items:center;gap:16px;flex-wrap:wrap;margin-top:10px">
      <div id="brand-icon-preview" class="avatar-circle" style="width:56px;height:56px;font-size:18px;border-radius:50%;overflow:hidden;flex-shrink:0">AI</div>
      <div style="flex:1;min-width:220px">
        <label for="st-brand-name" style="font-size:12.5px;font-weight:600">ชื่อระบบ (Display Name)</label>
        <input id="st-brand-name" type="text" maxlength="60" placeholder="เช่น AI Agent หรือ NT Smart Agent">
      </div>
      <div style="display:flex;flex-direction:column;gap:4px">
        <label style="font-size:12.5px;font-weight:600">รูปโลโก้ระบบ (กรอบวงกลม)</label>
        <div style="display:flex;gap:8px;align-items:center">
          <label class="btn-secondary" style="cursor:pointer;white-space:nowrap;padding:7px 12px;font-size:12.5px;margin:0">
            📷 อัปโหลดรูปโลโก้...
            <input id="st-brand-file" type="file" accept=".png,.jpg,.jpeg,.webp,.gif" hidden>
          </label>
          <button type="button" id="btn-reset-brand-ico" class="btn-secondary" style="padding:7px 10px;font-size:12.5px">ลบรูปโลโก้</button>
        </div>
      </div>
    </div>
  `;
  connPanel.prepend(card);

  let pendingIconVal = isImageUrl(appBranding.app_icon) ? appBranding.app_icon : "";
  const syncPreview = () => {
    const nm = ($("#st-brand-name").value || appBranding.app_name || "AI").trim();
    renderAvatarElement($("#brand-icon-preview"), pendingIconVal, nm.slice(0, 2).toUpperCase());
  };

  $("#st-brand-name").value = appBranding.app_name || "AI Agent";
  syncPreview();

  $("#st-brand-name").addEventListener("input", syncPreview);

  $("#st-brand-file").addEventListener("change", async (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    try {
      pendingIconVal = await uploadAvatarFileToServer(file, "brand");
      syncPreview();
    } catch (err) {
      uiAlert(err.message, "อัปโหลดรูปโลโก้ไม่สำเร็จ");
    }
    e.target.value = "";
  });

  $("#btn-reset-brand-ico").addEventListener("click", () => {
    pendingIconVal = "";
    syncPreview();
  });

  $("#btn-save-branding").addEventListener("click", async () => {
    const btn = $("#btn-save-branding");
    btn.disabled = true;
    try {
      const updated = await api("PUT", "/settings/branding", {
        app_name: $("#st-brand-name").value.trim() || "AI Agent",
        app_icon: pendingIconVal || "",
      });
      appBranding = updated;
      applyBrandingToDOM();
      syncPreview();
      if ($("#st-ok")) {
        $("#st-ok").textContent = `อัปเดตชื่อระบบเป็น "${updated.app_name}" และบันทึกโลโก้เรียบร้อยแล้ว`;
        $("#st-ok").hidden = false;
      }
    } catch (err) {
      uiAlert(err.message, "บันทึกไม่สำเร็จ");
    } finally {
      btn.disabled = false;
    }
  });
}

function openMyProfileModal() {
  if (!currentUser) return;
  let modal = $("#modal-my-profile");
  if (!modal) {
    modal = document.createElement("div");
    modal.id = "modal-my-profile";
    modal.className = "modal-backdrop";
    modal.hidden = true;
    modal.innerHTML = `
      <form id="form-my-profile" class="modal-dialog">
        <div class="modal-head">
          <span>👤 โปรไฟล์ของฉัน (My Profile)</span>
          <button type="button" id="close-my-profile" class="modal-close">✕</button>
        </div>
        <div style="display:flex;align-items:center;gap:16px;padding:10px 12px;border-radius:10px;background:rgba(255,255,255,0.04);border:1px solid #3f3f46;margin-bottom:12px">
          <div id="my-prof-avatar-preview" class="avatar-circle" style="width:68px;height:68px;font-size:22px;border-radius:50%;overflow:hidden;flex-shrink:0">U</div>
          <div style="display:flex;flex-direction:column;gap:4px;flex:1">
            <div style="font-weight:700;font-size:15px" id="my-prof-fullname-lbl"></div>
            <div class="meta" id="my-prof-username-lbl"></div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:6px">
              <label class="btn-secondary" style="cursor:pointer;padding:5px 11px;font-size:12.5px;margin:0">
                📷 เปลี่ยนรูปโปรไฟล์
                <input id="my-prof-file" type="file" accept=".png,.jpg,.jpeg,.webp,.gif" hidden>
              </label>
              <button type="button" id="my-prof-clear-av" class="btn-secondary" style="padding:5px 10px;font-size:12.5px">ลบรูป (ใช้ตัวอักษรย่อ)</button>
            </div>
          </div>
        </div>

        <div style="border-top:1px dashed #3f3f46;padding-top:10px;margin-top:4px">
          <div style="font-size:13px;font-weight:600;margin-bottom:8px;color:#93c5fd">🔒 เปลี่ยนรหัสผ่าน (เว้นว่างไว้หากต้องการเปลี่ยนเฉพาะรูปโปรไฟล์)</div>
          <div class="st-row">
            <label for="my-prof-cur-pw">รหัสผ่านปัจจุบัน (ต้องระบุเพื่อยืนยันตัวตน)</label>
            <input id="my-prof-cur-pw" type="password" autocomplete="current-password" placeholder="กรอกรหัสผ่านเดิมของคุณ">
          </div>
          <div class="reg-name-row">
            <div class="st-row">
              <label for="my-prof-new-pw">รหัสผ่านใหม่</label>
              <input id="my-prof-new-pw" type="password" autocomplete="new-password" placeholder="อย่างน้อย 6 ตัวอักษร">
            </div>
            <div class="st-row">
              <label for="my-prof-conf-pw">ยืนยันรหัสผ่านใหม่</label>
              <input id="my-prof-conf-pw" type="password" autocomplete="new-password" placeholder="กรอกรหัสผ่านใหม่อีกครั้ง">
            </div>
          </div>
        </div>

        <div class="modal-foot">
          <button type="button" id="cancel-my-profile" class="btn-secondary">ยกเลิก</button>
          <button type="submit" class="primary">💾 บันทึกการเปลี่ยนแปลง</button>
        </div>
      </form>
    `;
    document.body.appendChild(modal);
    $("#close-my-profile").addEventListener("click", () => (modal.hidden = true));
    $("#cancel-my-profile").addEventListener("click", () => (modal.hidden = true));
    modal.addEventListener("click", (e) => {
      if (e.target === modal) modal.hidden = true;
    });

    $("#my-prof-file").addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      try {
        const uploadedUrl = await uploadAvatarFileToServer(file, "user");
        modal.dataset.pendingAvatar = uploadedUrl;
        renderAvatarElement(
          $("#my-prof-avatar-preview"),
          uploadedUrl,
          (currentUser.username || "U").slice(0, 2).toUpperCase()
        );
      } catch (err) {
        uiAlert(err.message, "อัปโหลดรูปไม่สำเร็จ");
      }
      e.target.value = "";
    });

    $("#my-prof-clear-av").addEventListener("click", () => {
      modal.dataset.pendingAvatar = "";
      renderAvatarElement(
        $("#my-prof-avatar-preview"),
        "",
        (currentUser.username || "U").slice(0, 2).toUpperCase()
      );
    });

    $("#form-my-profile").addEventListener("submit", async (e) => {
      e.preventDefault();
      const curPw = $("#my-prof-cur-pw").value;
      const newPw = $("#my-prof-new-pw").value;
      const confPw = $("#my-prof-conf-pw").value;

      if (newPw || confPw) {
        if (!curPw) {
          uiAlert("กรุณากรอกรหัสผ่านปัจจุบันเพื่อยืนยันตัวตนก่อนเปลี่ยนรหัสผ่านใหม่", "แจ้งเตือน");
          return;
        }
        if (newPw.length < 6) {
          uiAlert("รหัสผ่านใหม่ต้องมีความยาวอย่างน้อย 6 ตัวอักษร", "แจ้งเตือน");
          return;
        }
        if (newPw !== confPw) {
          uiAlert("รหัสผ่านใหม่และการยืนยันรหัสผ่านใหม่ไม่ตรงกัน", "แจ้งเตือน");
          return;
        }
      }

      try {
        const updated = await api("PATCH", "/me/profile", {
          avatar_url: modal.dataset.pendingAvatar ?? "",
          current_password: curPw || null,
          new_password: newPw || null,
        });
        currentUser = { ...currentUser, ...updated };
        renderAvatarElement(
          $("#user-avatar"),
          currentUser.avatar_url,
          (currentUser.username || "U").slice(0, 2).toUpperCase()
        );
        modal.hidden = true;
        if (newPw) {
          uiAlert("บันทึกโปรไฟล์และเปลี่ยนรหัสผ่านใหม่เรียบร้อยแล้ว", "สำเร็จ");
        }
      } catch (err) {
        uiAlert(err.message, "บันทึกโปรไฟล์ไม่สำเร็จ");
      }
    });
  }

  api("GET", "/me/profile")
    .then((prof) => {
      currentUser = { ...currentUser, ...prof };
      const cleanAv = isImageUrl(prof.avatar_url) ? prof.avatar_url : "";
      modal.dataset.pendingAvatar = cleanAv;
      const fullName = `${prof.first_name || ""} ${prof.last_name || ""}`.trim();
      $("#my-prof-fullname-lbl").textContent = fullName || prof.username;
      $("#my-prof-username-lbl").textContent =
        `บัญชีผู้ใช้: @${prof.username}` +
        (prof.email ? ` · ${prof.email}` : "") +
        ` · ${formatRoleLabel(prof)}`
      $("#my-prof-cur-pw").value = "";
      $("#my-prof-new-pw").value = "";
      $("#my-prof-conf-pw").value = "";
      renderAvatarElement(
        $("#my-prof-avatar-preview"),
        cleanAv,
        (prof.username || "U").slice(0, 2).toUpperCase()
      );
      modal.hidden = false;
    })
    .catch((err) => uiAlert(err.message, "ไม่สามารถโหลดข้อมูลโปรไฟล์ได้"));
}

(function initBrandingAndUserAvatar() {
  api("GET", "/branding")
    .then((b) => {
      if (b && typeof b === "object") {
        appBranding = b;
        applyBrandingToDOM();
      }
    })
    .catch(() => {});

  for (const sel of ["#user-avatar", "#who"]) {
    const el = $(sel);
    if (el) {
      el.style.cursor = "pointer";
      el.title = "คลิกเพื่อเปลี่ยนรูปโปรไฟล์หรือเปลี่ยนรหัสผ่าน";
      el.addEventListener("click", openMyProfileModal);
    }
  }

  const syncLoggedUserAvatar = () => {
    if (!currentUser) return;
    api("GET", "/me/profile")
      .then((prof) => {
        if (prof && prof.username) {
          currentUser.avatar_url = isImageUrl(prof.avatar_url) ? prof.avatar_url : "";
          renderAvatarElement(
            $("#user-avatar"),
            currentUser.avatar_url,
            (prof.username || "U").slice(0, 2).toUpperCase()
          );
        }
      })
      .catch(() => {});
  };

  setTimeout(syncLoggedUserAvatar, 400);
  if ($("#auth-form")) {
    $("#auth-form").addEventListener("submit", () => setTimeout(syncLoggedUserAvatar, 700));
  }
  if ($("#open-settings")) {
    $("#open-settings").addEventListener("click", () => setTimeout(ensureAdminBrandingCard, 150));
  }
  if ($("#new-chat")) {
    $("#new-chat").addEventListener("click", () => setTimeout(applyBrandingToDOM, 30));
  }
})();

// ---------- Sprint 2: Modal คัดกรองผลค้นเว็บเพื่อบันทึกเข้าคลังความรู้ (Editor / Admin) ----------
function openCurateWebToKbModal(questionText, answerText, sources) {
  let modal = $("#modal-curate-kb");
  if (!modal) {
    modal = document.createElement("div");
    modal.id = "modal-curate-kb";
    modal.className = "modal-backdrop";
    modal.hidden = true;
    modal.innerHTML = `
      <form id="form-curate-kb" class="modal-dialog xl">
        <div class="modal-head">
          <span>📥 บันทึกผลค้นเว็บเข้าคลังความรู้ (Curate Web to Knowledge Base)</span>
          <button type="button" id="close-curate-kb" class="modal-close">✕</button>
        </div>
        <div class="meta" style="color:#d4d4d8">
          ตรวจสอบและปรับแต่งข้อความสรุปก่อนนำเข้าคลังความรู้ เมื่อบันทึกแล้วผู้ใช้งานทั่วไป (User) จะถามเรื่องนี้ได้ทันทีโดยไม่ต้องค้นเว็บภายนอก
        </div>
        <div class="st-row">
          <label for="curate-title">หัวข้อเอกสาร / คำถามอ้างอิง</label>
          <input id="curate-title" type="text" maxlength="160" required placeholder="ระบุหัวข้อสั้นๆ สำหรับตั้งชื่อเอกสารในคลังความรู้">
        </div>
        <div class="reg-name-row">
          <div class="st-row">
            <label for="curate-source-url">แหล่งที่มา / URL อ้างอิง (บังคับกรอก *)</label>
            <input id="curate-source-url" type="text" maxlength="500" required placeholder="https://... หรือชื่อหน่วยงานต้นทาง">
          </div>
          <div class="st-row">
            <label for="curate-date">วันที่ได้มาของข้อมูล (บังคับกรอก *)</label>
            <input id="curate-date" type="date" required>
          </div>
        </div>
        <div class="st-row">
          <label for="curate-content">เนื้อหาที่ผ่านการตรวจสอบแล้ว (แก้ไขเพิ่มเติมได้)</label>
          <textarea id="curate-content" rows="9" maxlength="30000" required style="background:#27272a;border:1px solid #3f3f46;color:#f4f4f5;border-radius:8px;padding:10px;line-height:1.6"></textarea>
        </div>
        <div class="modal-foot">
          <button type="button" id="cancel-curate-kb" class="btn-secondary">ยกเลิก</button>
          <button type="submit" id="submit-curate-kb" class="primary">📥 ยืนยันบันทึกเข้าคลังความรู้</button>
        </div>
      </form>
    `;
    document.body.appendChild(modal);
    $("#close-curate-kb").addEventListener("click", () => (modal.hidden = true));
    $("#cancel-curate-kb").addEventListener("click", () => (modal.hidden = true));
    modal.addEventListener("click", (e) => {
      if (e.target === modal) modal.hidden = true;
    });

    $("#form-curate-kb").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = $("#submit-curate-kb");
      const title = $("#curate-title").value.trim();
      const source_url = $("#curate-source-url").value.trim();
      const retrieved_date = $("#curate-date").value.trim();
      const content = $("#curate-content").value.trim();
      if (!source_url || !retrieved_date || !content) {
        uiAlert("กรุณากรอกแหล่งที่มา วันที่ได้มา และเนื้อหาให้ครบถ้วน", "ข้อมูลไม่ครบ");
        return;
      }
      btn.disabled = true;
      const origTxt = btn.textContent;
      btn.textContent = "กำลังบันทึกและสร้างเวกเตอร์...";
      try {
        const res = await api("POST", "/knowledge/from-curated-text", {
          title,
          question: modal.dataset.questionText || title,
          content,
          source_url,
          retrieved_date,
        });
        modal.hidden = true;
        api("GET", "/knowledge")
          .then((k) => (kbDocsCache = k.documents || []))
          .catch(() => {});
        await uiAlert(
          `บันทึกเอกสาร "${res.filename}" เข้าคลังความรู้และส่งทำดัชนีค้นหาเรียบร้อยแล้วครับ`,
          "บันทึกสำเร็จ ✓"
        );
      } catch (err) {
        uiAlert(err.message, "บันทึกเข้าคลังความรู้ไม่สำเร็จ");
      } finally {
        btn.disabled = false;
        btn.textContent = origTxt;
      }
    });
  }

  // เติมค่าเริ่มต้นจากคำถาม คำตอบ และ URL ใน Citations อัตโนมัติ
  const arr = Array.isArray(sources) ? sources : [];
  const firstUrl =
    arr.map((s) => s && (s.url || s.source_url)).find((u) => u && /^https?:\/\//i.test(u)) ||
    (answerText.match(/https?:\/\/[^\s\])"'>]+/) || [""])[0];

  const todayIso = new Date().toISOString().slice(0, 10);
  modal.dataset.questionText = questionText || "";
  $("#curate-title").value = (questionText || "ข้อมูลคัดกรองจากเว็บ").slice(0, 120);
  $("#curate-source-url").value = firstUrl || "";
  $("#curate-date").value = todayIso;
  $("#curate-content").value = answerText || "";
  modal.hidden = false;
}
