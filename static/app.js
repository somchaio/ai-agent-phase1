/* =========================================================================
 * static/app.js — ส่วนที่ 1/5 (Part 1 of 5)
 * State หลัก, CSS เสริม, API Helper (แปล Error 422), Dialogs, Markdown & SVG Chart Renderer, RBAC Helpers
 * ========================================================================= */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

let authMode = "login";
let allowPublicSignup = true;
let kbAdminOnlyUpload = true;
let requireAdminApproval = true;
let emailCheckAvailable = true;
let emailCheckTimer = null;

let currentUser = null;
let currentChatId = null;
let chatsCache = [];
let kbDocsCache = [];
let kbBlockedCache = [];
let kbActiveTab = "files";
let kbPollTimer = null;
let kbPageFiles = 1;
let kbPageWeb = 1;
const KB_PAGE_SIZE = 10;

let autoCrawlEnabled = false;
let autoCrawlIntervalHours = 24;
let autoCrawlNextRunTs = null;

let settingsCache = null;
let usersCache = [];
let busy = false;
let activeStreamController = null;

let qaRatingFilter = "all";
let qaStatusFilter = "all";

let brandingState = { app_name: "AI Agent", app_icon: "✦" };

// ---------------------------------------------------------------
// 1. สไตล์เสริมอัตโนมัติ (รองรับทั้ง Sprint 1, Sprint 2 และ Sprint 3)
// ---------------------------------------------------------------
function ensureExtraStyles() {
  if ($("#phase2-extra-styles")) return;
  const st = document.createElement("style");
  st.id = "phase2-extra-styles";
  st.textContent = `
    .reg-name-row { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
    .email-status-hint { font-size: 12px; min-height: 16px; margin-top: -4px; }
    .email-status-hint.ok { color: #15803d; }
    .email-status-hint.err { color: #dc2626; }
    .msg-footer { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin-top: 6px; font-size: 12px; color: var(--muted, #6b7280); }
    .msg-footer-left, .msg-footer-right { display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }
    .route-pill { display: inline-flex; align-items: center; gap: 4px; padding: 2px 8px; border-radius: 999px; font-size: 11.5px; font-weight: 600; background: #f3f4f6; color: #374151; border: 1px solid #e5e7eb; }
    .route-pill.kb, .route-pill.kb-hybrid { background: #eff6ff; color: #1d4ed8; border-color: #bfdbfe; }
    .route-pill.sql { background: #fef3c7; color: #92400e; border-color: #fde68a; }
    .route-pill.web { background: #ecfdf5; color: #047857; border-color: #a7f3d0; }
    .route-pill.data-api { background: #f3e8ff; color: #6d28d9; border-color: #ddd6fe; }
    .cite-bar { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
    .cite-chip { display: inline-flex; align-items: center; gap: 4px; padding: 3px 9px; border-radius: 999px; font-size: 12px; background: #f8fafc; border: 1px solid #cbd5e1; color: #1e293b; text-decoration: none; cursor: pointer; max-width: 320px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .cite-chip:hover { background: #eff6ff; border-color: #93c5fd; color: #1d4ed8; }
    .btn-msg-icon { padding: 2px 8px; font-size: 12px; border-radius: 6px; border: 1px solid var(--line, #e5e7eb); background: var(--surface, #fff); color: var(--muted, #6b7280); cursor: pointer; }
    .btn-msg-icon:hover { background: #f3f4f6; color: #111827; }
    .btn-msg-icon.active-up { background: #dcfce7; border-color: #86efac; color: #166534; font-weight: 600; }
    .btn-msg-icon.active-down { background: #fee2e2; border-color: #fca5a5; color: #991b1b; font-weight: 600; }
    .user-msg-actions { display: inline-flex; align-items: center; gap: 4px; margin-top: 4px; opacity: 0.3; transition: opacity 0.15s ease; }
    .msg.user:hover .user-msg-actions, .user-msg-actions:focus-within { opacity: 1; }
    .btn-user-act { padding: 2px 8px; font-size: 11.5px; border-radius: 6px; background: var(--surface, #fff); border: 1px solid var(--line, #e5e7eb); color: var(--muted, #6b7280); cursor: pointer; }
    .btn-user-act:hover { background: #eff6ff; border-color: #93c5fd; color: #1d4ed8; }
    .btn-curate-kb { padding: 3px 10px; font-size: 12px; border-radius: 6px; background: #ecfdf5; border: 1px solid #6ee7b7; color: #047857; font-weight: 600; cursor: pointer; }
    .btn-curate-kb:hover { background: #d1fae5; }
    .web-confirm-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 8px; padding: 8px 12px; border-radius: 10px; background: #f0f9ff; border: 1px solid #bae6fd; font-size: 13px; }
    .role-badge { padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; cursor: pointer; border: 1px solid transparent; }
    .role-admin { background: #dbeafe; color: #1e40af; border-color: #93c5fd; }
    .role-editor { background: #ede9fe; color: #6d28d9; border-color: #ddd6fe; }
    .role-user { background: #f3f4f6; color: #374151; border-color: #d1d5db; }
    .qa-filter-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 10px; }
    .qa-status-btn { padding: 3px 10px; font-size: 12px; font-weight: 600; border-radius: 999px; cursor: pointer; border: 1px solid transparent; }
    .qa-status-btn.pending { background: #fef3c7; color: #92400e; border-color: #fde68a; }
    .qa-status-btn.resolved { background: #dcfce7; color: #166534; border-color: #86efac; }
    .conn-cat-section { margin-top: 16px; border-top: 1px solid var(--line, #e5e7eb); padding-top: 12px; }
    .conn-cat-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 8px; }
    .conn-cat-title { font-weight: 700; font-size: 14px; }
    .conn-actions-box { display: inline-flex; align-items: center; gap: 6px; }
    .conn-gear-btn { padding: 4px 8px; border-radius: 6px; border: 1px solid var(--line, #d1d5db); background: var(--surface, #fff); cursor: pointer; font-size: 13px; }
    .conn-gear-btn:hover { background: #f3f4f6; }
    .conn-gear-btn.danger-hover:hover { background: #fee2e2; border-color: #fca5a5; color: #b91c1c; }
    .modal-dialog.xl { width: min(860px, 95vw); max-height: 90vh; overflow-y: auto; }
    .inspect-summary-bar { padding: 10px 12px; border-radius: 8px; background: #18181b; color: #e4e4e7; font-size: 13px; border: 1px solid #3f3f46; }
    .inspect-chunk-card { padding: 10px 12px; border-radius: 8px; background: #18181b; color: #f4f4f5; border: 1px solid #3f3f46; }
    .inspect-chunk-head { display: flex; justify-content: space-between; font-size: 12px; color: #a1a1aa; margin-bottom: 6px; }
    .inspect-chunk-body { white-space: pre-wrap; word-break: break-word; font-size: 13px; line-height: 1.55; }
    .inspect-ok-box { padding: 14px; border-radius: 8px; background: #ecfdf5; color: #065f46; border: 1px solid #a7f3d0; font-size: 13px; }
    .md-code-block { position: relative; margin: 8px 0; border-radius: 8px; background: #0f172a; color: #f8fafc; overflow: hidden; }
    .md-code-head { display: flex; justify-content: space-between; align-items: center; padding: 4px 10px; background: #1e293b; font-size: 11.5px; color: #cbd5e1; }
    .md-code-copy { padding: 2px 8px; font-size: 11px; border-radius: 4px; border: 1px solid #475569; background: transparent; color: #e2e8f0; cursor: pointer; }
    .md-code-block pre { margin: 0; padding: 10px 12px; overflow-x: auto; font-size: 12.5px; }
    .md-table-wrap { overflow-x: auto; margin: 8px 0; }
    .md-table { border-collapse: collapse; width: 100%; font-size: 13px; }
    .md-table th, .md-table td { border: 1px solid #d1d5db; padding: 6px 10px; text-align: left; }
    .md-table th { background: #f3f4f6; font-weight: 600; }
    .svg-chart-card { margin: 10px 0; padding: 12px; border-radius: 10px; border: 1px solid #e2e8f0; background: #ffffff; color: #0f172a; }
    .svg-chart-title { font-weight: 700; font-size: 14px; margin-bottom: 8px; text-align: center; }
    .kb-pager { display: flex; align-items: center; justify-content: flex-end; gap: 8px; margin-top: 8px; font-size: 12.5px; }
    .avatar-circle img { width: 100%; height: 100%; object-fit: cover; border-radius: 50%; display: block; }
    #app.sidebar-collapsed { grid-template-columns: 60px 1fr !important; }
    #app.sidebar-collapsed #sidebar { width: 60px !important; min-width: 60px !important; padding-left: 8px; padding-right: 8px; }
    #app.sidebar-collapsed .sb-text, #app.sidebar-collapsed #chat-list { display: none !important; }
    /* --- แถบสถานะ / ผลทดสอบ / คำแนะนำ: พื้นเขียวอ่อน ขอบเขียว ตัวอักษรหนาสีเขียวเข้ม --- */
    #st-emb-preset-hint,
    .st-test-res,
    .st-probe-res,
    #kb-live-banner:not(.warn-banner) {
      background: #dcfce7 !important;
      border: 1.5px solid #4ade80 !important;
      color: #15803d !important;
      font-weight: 700 !important;
      border-radius: 8px !important;
      padding: 8px 12px !important;
    }
    #kb-live-banner:not(.warn-banner) .kb-spinner {
      border-color: #bbf7d0 !important;
      border-top-color: #15803d !important;
    }
    #kb-crawl-status {
      color: #15803d !important;
      font-weight: 700 !important;
      font-size: 13px !important;
      margin-top: 6px !important;
    }
    /* กรณีทดสอบไม่ผ่าน (✕) ให้เป็นพื้นแดงอ่อน ตัวหนาสีแดง แยกจากสีเขียวชัดเจน */
    .st-test-res.is-err,
    .st-probe-res.is-err,
    #kb-crawl-status.is-err {
      background: #fee2e2 !important;
      border-color: #f87171 !important;
      color: #b91c1c !important;
    }
    #kb-crawl-status.is-err {
      background: transparent !important;
    }
    /* --- จัดสัดส่วนตาราง Markdown ให้คอลัมน์ข้อความยาวกะทัดรัดและคลิกกางอ่านได้ --- */
    .md-table-wrap { overflow-x: auto; max-width: 100%; border-radius: 8px; }
    .md-table { width: max-content; min-width: 100%; border-collapse: collapse; }
    .md-table th { white-space: nowrap; vertical-align: middle; }
    .md-table td { vertical-align: top; }
    .md-table td.col-compact { white-space: nowrap; }
    .md-table td.col-long { min-width: 240px; max-width: 340px; }
    .md-cell-clamp {
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
      line-height: 1.45;
      cursor: pointer;
      position: relative;
    }
    .md-cell-clamp.expanded {
      display: block;
      -webkit-line-clamp: unset;
      overflow: visible;
    }
    .md-cell-more-hint {
      display: inline-block;
      margin-top: 2px;
      font-size: 11px;
      font-weight: 600;
      color: #2563eb;
      cursor: pointer;
      user-select: none;
    }

  `;
  document.head.appendChild(st);
}

// ---------------------------------------------------------------
// 2. ตัวช่วยแปลง Error (ป้องกัน [object Object] 100%) และเรียก API
// ---------------------------------------------------------------
function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtDate(ts) {
  if (!ts) return "-";
  const d = new Date(Number(ts) * 1000);
  if (Number.isNaN(d.getTime())) return "-";
  return d.toLocaleString("th-TH", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function fmtBytes(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1048576) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1048576).toFixed(2)} MB`;
}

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
        return "ชื่อผู้ใช้ต้องมี 3–32 ตัวอักษร และใช้ได้เฉพาะ A-Z, a-z, 0-9, _ . -";
      }
      if (field === "email") return "รูปแบบอีเมลไม่ถูกต้อง";
      if (field === "url") return "กรุณาระบุ URL ให้ถูกต้อง (เช่น https://...)";
      if (field === "name") return "กรุณาระบุชื่อรายการเชื่อมต่อ (อย่างน้อย 2 ตัวอักษร)";
      if (field === "source_url") return "กรุณาระบุแหล่งที่มาหรือ URL อ้างอิง";
      if (field === "retrieved_date") return "กรุณาระบุวันที่ได้มาของข้อมูล";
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

async function copyTextToClipboard(text) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch (_) {}
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch (_) {}
  ta.remove();
  return ok;
}

// ---------------------------------------------------------------
// 3. In-Page Modal Dialogs (แทน alert / confirm / prompt)
// ---------------------------------------------------------------
let _dialogResolve = null;

function _openGenericDialog({ title = "แจ้งเตือน", message = "", showCancel = false, showInput = false, defaultValue = "", placeholder = "" }) {
  return new Promise((resolve) => {
    const modal = $("#modal-generic");
    if (!modal) {
      resolve(showInput ? defaultValue : true);
      return;
    }
    _dialogResolve = { resolve, showInput };
    $("#generic-title").textContent = title;
    $("#generic-message").textContent = message;
    const inpWrap = $("#generic-input-wrap");
    const inp = $("#generic-input");
    if (inpWrap && inp) {
      inpWrap.hidden = !showInput;
      inp.value = defaultValue || "";
      inp.placeholder = placeholder || "";
    }
    if ($("#generic-cancel")) $("#generic-cancel").hidden = !showCancel;
    modal.hidden = false;
    setTimeout(() => {
      if (showInput && inp) inp.focus();
      else if ($("#generic-ok")) $("#generic-ok").focus();
    }, 20);
  });
}

function _closeGenericDialog(confirmed) {
  const modal = $("#modal-generic");
  if (modal) modal.hidden = true;
  if (!_dialogResolve) return;
  const { resolve, showInput } = _dialogResolve;
  _dialogResolve = null;
  if (!confirmed) {
    resolve(showInput ? null : false);
  } else {
    resolve(showInput ? ($("#generic-input") ? $("#generic-input").value : "") : true);
  }
}

function uiAlert(message, title = "แจ้งเตือน") {
  return _openGenericDialog({ title, message, showCancel: false, showInput: false });
}

function uiConfirm(message, title = "ยืนยันการทำรายการ") {
  return _openGenericDialog({ title, message, showCancel: true, showInput: false });
}

function uiPrompt(message, defaultValue = "", title = "กรอกข้อมูล", placeholder = "") {
  return _openGenericDialog({ title, message, showCancel: true, showInput: true, defaultValue, placeholder });
}

// ---------------------------------------------------------------
// 4. ตัวช่วยตรวจสิทธิ์ RBAC 3 ระดับ (Admin / Knowledge Editor / User)
// ---------------------------------------------------------------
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
  if ($("#app")) $("#app").classList.toggle("role-user-view", !canManage);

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

function guardSearchInputsAgainstAutofill() {
  ["#kb-search", "#users-search"].forEach((sel) => {
    const el = $(sel);
    if (!el || el.dataset.autofillGuarded) return;
    el.dataset.autofillGuarded = "1";
    el.setAttribute("autocomplete", "off");
    el.readOnly = true;
    const unlock = () => {
      el.readOnly = false;
    };
    el.addEventListener("focus", unlock);
    el.addEventListener("mousedown", unlock);
  });
}

// ---------------------------------------------------------------
// 5. ตัวแปลง Markdown ปลอดภัย + ตาราง + กราฟ SVG อัตโนมัติ (```chart)
// ---------------------------------------------------------------
function buildInteractiveChartSvg(spec, activeType) {
  const labels = Array.isArray(spec.labels) ? spec.labels.map(String) : [];
  const values = Array.isArray(spec.values) ? spec.values.map((v) => Number(v) || 0) : [];
  const n = Math.min(labels.length, values.length);
  if (!n) return "";

  const colors = ["#2563eb", "#16a34a", "#ea580c", "#7c3aed", "#dc2626", "#0891b2", "#ca8a04", "#db2777"];
  const maxVal = Math.max(...values.slice(0, n), 1);
  const total = values.slice(0, n).reduce((a, b) => a + Math.max(0, b), 0);
  const denom = total || 1;

  const makeTipAttrs = (idx, col) => {
    const val = values[idx];
    const pct = ((Math.max(0, val) / denom) * 100).toFixed(1);
    return (
      `class="svg-hover-item" data-tip-idx="${idx}" ` +
      `data-tip-label="${escapeHtml(labels[idx])}" ` +
      `data-tip-val="${escapeHtml(val.toLocaleString())}" ` +
      `data-tip-pct="${pct}" ` +
      `data-tip-color="${col}" ` +
      `style="cursor:pointer;transition:opacity 0.15s ease,filter 0.15s ease"`
    );
  };

  // 1) กราฟโดนัท/วงกลม พร้อมยอด "รวมทั้งหมด" ตรงกลาง + Tooltip บนชิ้นโดนัทและรายการด้านขวา
  if (activeType === "pie") {
    let acc = 0;
    const slices = [];
    const legends = [];
    const cx = 105, cy = 105, rOut = 82, rIn = 48;

    for (let i = 0; i < n; i++) {
      const val = Math.max(0, values[i]);
      const frac = val / denom;
      const col = colors[i % colors.length];
      const tipAttrs = makeTipAttrs(i, col);

      if (frac >= 0.9999) {
        slices.push(
          `<g ${tipAttrs}><circle cx="${cx}" cy="${cy}" r="${rOut}" fill="${col}" />` +
          `<circle cx="${cx}" cy="${cy}" r="${rIn}" fill="#ffffff" /></g>`
        );
      } else if (frac > 0) {
        const a0 = acc * 2 * Math.PI - Math.PI / 2;
        acc += frac;
        const a1 = acc * 2 * Math.PI - Math.PI / 2;
        const x1 = cx + rOut * Math.cos(a0), y1 = cy + rOut * Math.sin(a0);
        const x2 = cx + rOut * Math.cos(a1), y2 = cy + rOut * Math.sin(a1);
        const x3 = cx + rIn * Math.cos(a1), y3 = cy + rIn * Math.sin(a1);
        const x4 = cx + rIn * Math.cos(a0), y4 = cy + rIn * Math.sin(a0);
        const large = frac > 0.5 ? 1 : 0;
        slices.push(
          `<path ${tipAttrs} d="M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${rOut} ${rOut} 0 ${large} 1 ${x2.toFixed(2)} ${y2.toFixed(2)} ` +
          `L ${x3.toFixed(2)} ${y3.toFixed(2)} A ${rIn} ${rIn} 0 ${large} 0 ${x4.toFixed(2)} ${y4.toFixed(2)} Z" ` +
          `fill="${col}" stroke="#ffffff" stroke-width="2" />`
        );
      }
      legends.push(
        `<div ${tipAttrs} style="font-size:13px;display:flex;align-items:center;gap:8px;cursor:pointer;padding:2px 6px;border-radius:6px">` +
        `<span style="width:11px;height:11px;border-radius:3px;background:${col};display:inline-block;flex-shrink:0"></span>` +
        `<span>${escapeHtml(labels[i])} — <strong>${val.toLocaleString()}</strong> (${(frac * 100).toFixed(1)}%)</span></div>`
      );
    }

    return `
      <div class="pie-stage-wrap" style="display:flex;align-items:center;justify-content:center;gap:28px;flex-wrap:wrap;padding:8px 4px">
        <svg width="210" height="210" viewBox="0 0 210 210" style="flex-shrink:0">
          ${slices.join("")}
          <text x="${cx}" y="${cy - 6}" text-anchor="middle" font-size="11.5" fill="#64748b" style="pointer-events:none">รวมทั้งหมด</text>
          <text x="${cx}" y="${cy + 14}" text-anchor="middle" font-size="14.5" font-weight="700" fill="#0f172a" style="pointer-events:none">${total.toLocaleString()}</text>
        </svg>
        <div style="display:flex;flex-direction:column;gap:4px">${legends.join("")}</div>
      </div>
    `;
  }

  // 2) กราฟแท่งแนวนอน (hbar)
  if (activeType === "hbar") {
    const rowH = 34;
    const h = n * rowH + 20;
    const bars = [];
    for (let i = 0; i < n; i++) {
      const y = 10 + i * rowH;
      const w = Math.max(3, Math.round((Math.max(0, values[i]) / maxVal) * 260));
      const col = colors[i % colors.length];
      const tipAttrs = makeTipAttrs(i, col);
      bars.push(
        `<g ${tipAttrs}>` +
        `<rect x="4" y="${y}" width="490" height="${rowH - 4}" rx="6" fill="transparent" />` +
        `<text x="140" y="${y + 16}" text-anchor="end" font-size="12.5" fill="#334155">${escapeHtml(labels[i].slice(0, 20))}${labels[i].length > 20 ? "…" : ""}</text>` +
        `<rect x="150" y="${y + 3}" width="${w}" height="20" rx="5" fill="${col}" />` +
        `<text x="${158 + w}" y="${y + 17}" font-size="12.5" font-weight="600" fill="#0f172a">${values[i].toLocaleString()}</text>` +
        `</g>`
      );
    }
    return `<svg width="100%" viewBox="0 0 500 ${h}" style="max-width:640px">${bars.join("")}</svg>`;
  }

  // 3) กราฟแท่งแนวตั้ง (bar) และกราฟเส้น (line)
  const w = Math.max(380, n * 72 + 60);
  const h = 230;
  const baseY = 182;
  const elems = [`<line x1="40" y1="${baseY}" x2="${w - 20}" y2="${baseY}" stroke="#e2e8f0" stroke-width="1.5" />`];
  const pts = [];

  for (let i = 0; i < n; i++) {
    const cx = 70 + i * 68;
    const bh = Math.max(3, Math.round((Math.max(0, values[i]) / maxVal) * 140));
    const by = baseY - bh;
    const col = colors[i % colors.length];
    const tipAttrs = makeTipAttrs(i, col);

    if (activeType === "line") {
      pts.push({ cx, by, i, tipAttrs });
    } else {
      elems.push(
        `<g ${tipAttrs}>` +
        `<rect x="${cx - 28}" y="20" width="56" height="${baseY - 16}" fill="transparent" />` +
        `<rect x="${cx - 20}" y="${by}" width="40" height="${bh}" rx="5" fill="${col}" />` +
        `</g>`
      );
    }
    elems.push(`<text x="${cx}" y="${by - 7}" text-anchor="middle" font-size="12" font-weight="600" fill="#0f172a" style="pointer-events:none">${values[i].toLocaleString()}</text>`);
    elems.push(`<text x="${cx}" y="${baseY + 20}" text-anchor="middle" font-size="11.5" fill="#475569" style="pointer-events:none">${escapeHtml(labels[i].slice(0, 12))}${labels[i].length > 12 ? "…" : ""}</text>`);
  }

  if (activeType === "line" && pts.length) {
    const polyPts = pts.map((p) => `${p.cx},${p.by}`).join(" ");
    elems.unshift(`<polyline fill="none" stroke="#2563eb" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" points="${polyPts}" style="pointer-events:none" />`);
    for (const p of pts) {
      elems.push(
        `<g ${p.tipAttrs}>` +
        `<circle cx="${p.cx}" cy="${p.by}" r="14" fill="transparent" />` +
        `<circle cx="${p.cx}" cy="${p.by}" r="5" fill="#ffffff" stroke="#1d4ed8" stroke-width="2.8" />` +
        `</g>`
      );
    }
  }
  return `<div style="overflow-x:auto"><svg width="100%" viewBox="0 0 ${w} ${h}">${elems.join("")}</svg></div>`;
}


function isChronologicalOrOrderedTable(firstHeader, firstColValues) {
  const h = String(firstHeader || "").replace(/[*_`~]/g, "").trim().toLowerCase();
  if (/^(ลำดับ|ข้อ|ครั้งที่|วันที่|เดือน|ปี|ไตรมาส|สัปดาห์|ช่วงเวลา|date|month|year|quarter|week|time|no\.?|seq|id|case_id|รหัส)/i.test(h)) {
    return true;
  }
  const monthOrDateRe =
    /^(?:\d{4}[-/]\d{1,2}(?:[-/]\d{1,2})?|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|q[1-4]\b|(?:25|19|20)\d{2}$|ม\.?ค\.?|ก\.?พ\.?|มี\.?ค\.?|เม\.?ย\.?|พ\.?ค\.?|มิ\.?ย\.?|ก\.?ค\.?|ส\.?ค\.?|ก\.?ย\.?|ต\.?ค\.?|พ\.?ย\.?|ธ\.?ค\.?|มกรา|กุมภา|มีนา|เมษา|พฤษภา|มิถุนา|กรกฎา|สิงหา|กันยา|ตุลา|พฤศจิกา|ธันวา|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)/i;
  const nonEmpty = (firstColValues || []).map((v) => String(v || "").replace(/[*_`~]/g, "").trim()).filter(Boolean);
  if (!nonEmpty.length) return false;
  const matchCnt = nonEmpty.filter((v) => monthOrDateRe.test(v)).length;
  return matchCnt >= Math.ceil(nonEmpty.length * 0.6);
}

function sortChartSpecDescendingIfNeeded(spec) {
  if (!spec || !Array.isArray(spec.labels) || !Array.isArray(spec.values)) return spec;
  const n = Math.min(spec.labels.length, spec.values.length);
  if (n < 2) return spec;
  const initType = String(spec.type || "").toLowerCase();
  // กราฟเส้นหรือแกนเวลา (เดือน/ปี/วันที่) คงลำดับตามเวลาไว้ ไม่สลับ
  if (initType === "line" || isChronologicalOrOrderedTable(spec.title || "", spec.labels.slice(0, n))) {
    return spec;
  }
  const pairs = [];
  for (let i = 0; i < n; i++) {
    pairs.push({ label: spec.labels[i], value: Number(spec.values[i]) || 0 });
  }
  pairs.sort((a, b) => b.value - a.value);
  return {
    ...spec,
    labels: pairs.map((p) => p.label),
    values: pairs.map((p) => p.value),
  };
}

function buildInteractiveChartCardHtml(rawSpec) {
  const spec = sortChartSpecDescendingIfNeeded(rawSpec);
  const initType = ["bar", "hbar", "line", "pie"].includes(String(spec.type || "").toLowerCase())
    ? String(spec.type).toLowerCase()
    : "bar";
  const title = escapeHtml(spec.title || "กราฟสรุปข้อมูล");
  const encodedSpec = encodeURIComponent(JSON.stringify({ ...spec, type: initType }));

  const modeBtns = [
    ["bar", "📊 แท่ง"],
    ["hbar", "📋 แนวนอน"],
    ["line", "📈 เส้น"],
    ["pie", "🍩 วงกลม"],
  ]
    .map(([m, lbl]) => {
      const active = m === initType;
      const st = active
        ? "background:#2563eb;color:#ffffff;border:1px solid #2563eb;font-weight:600"
        : "background:#f8fafc;color:#334155;border:1px solid #cbd5e1";
      return `<button type="button" class="chart-mode-btn" data-mode="${m}" style="padding:4px 10px;font-size:12px;border-radius:7px;cursor:pointer;${st}">${lbl}</button>`;
    })
    .join("");

  return `
    <div class="svg-chart-card interactive-chart-box" data-chart-spec="${encodedSpec}" style="padding:14px 16px;border-radius:12px;border:1px solid #e2e8f0;background:#ffffff;margin:12px 0">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:10px">
        <div style="font-weight:700;font-size:14px;color:#0f172a">📊 ${title}</div>
        <div class="chart-mode-bar" style="display:inline-flex;gap:5px;flex-wrap:wrap">${modeBtns}</div>
      </div>
      <div class="chart-svg-stage">${buildInteractiveChartSvg(spec, initType)}</div>
    </div>
  `;
}

function renderSvgChartFromJson(rawJson) {
  try {
    const spec = JSON.parse(rawJson.trim());
    if (!Array.isArray(spec.labels) || !spec.labels.length || !Array.isArray(spec.values) || !Array.isArray(spec.values) || !spec.values.length) {
      return "";
    }
    return buildInteractiveChartCardHtml(spec);
  } catch (_) {
    return "";
  }
}

function extractChartSpecFromTable(rawHeaders, rawBodyRows) {
  if (!rawHeaders || rawHeaders.length < 2 || !rawBodyRows || rawBodyRows.length < 2) return null;
  const stripMd = (s) => String(s || "").replace(/[*_`~]/g, "").trim();

  // หาคอลัมน์ตัวเลขตัวแรก (เช็กว่าอย่างน้อยครึ่งหนึ่งของแถวแปลงเป็นตัวเลขได้)
  let valIdx = -1;
  for (let c = 1; c < rawHeaders.length; c++) {
    let validCnt = 0;
    for (const r of rawBodyRows) {
      const cleaned = stripMd(r[c] ?? "").replace(/[,฿%$\s]/g, "");
      if (cleaned !== "" && !Number.isNaN(Number(cleaned))) validCnt++;
    }
    if (validCnt >= Math.ceil(rawBodyRows.length * 0.6)) {
      valIdx = c;
      break;
    }
  }
  if (valIdx === -1) return null;

  const labels = [];
  const values = [];
  for (const r of rawBodyRows) {
    const lbl = stripMd(r[0] ?? "");
    if (!lbl || /^(รวม|รวมทั้งหมด|รวมทั้งสิ้น|total|sum|grand\s*total)$/i.test(lbl)) continue;
    const numStr = stripMd(r[valIdx] ?? "").replace(/[,฿%$\s]/g, "");
    const num = Number(numStr);
    if (!Number.isNaN(num)) {
      labels.push(lbl);
      values.push(num);
    }
  }
  if (labels.length < 2 || labels.length > 30) return null;

  const colTitle = stripMd(rawHeaders[0]) || "รายการ";
  const valTitle = stripMd(rawHeaders[valIdx]) || "จำนวน";
  const isTime = isChronologicalOrOrderedTable(colTitle, labels);
  const defaultType = isTime ? "bar" : labels.length <= 5 ? "pie" : labels.length >= 8 ? "hbar" : "bar";

  return sortChartSpecDescendingIfNeeded({
    type: defaultType,
    title: `สัดส่วน ${colTitle} (${valTitle})`,
    series: valTitle,
    labels,
    values,
  });
}


function formatInlineMarkdown(escapedText) {
  return escapedText
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(https?:\/\/[^\s<)"']+)/g, '<a href="$1" target="_blank" rel="noopener noreferrer">$1</a>');
}

function renderSafeMarkdown(rawText) {
  const src = String(rawText ?? "");
  if (!src.trim()) return "";

  const blocks = [];
  const tokenized = src.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, (_, lang, code) => {
    const idx = blocks.length;
    const l = (lang || "").toLowerCase();
    if (l === "chart") {
      const svgHtml = renderSvgChartFromJson(code);
      if (svgHtml) {
        blocks.push(svgHtml);
        return `@@MD_BLOCK_${idx}@@`;
      }
    }
    blocks.push(
      `<div class="md-code-block"><div class="md-code-head"><span>${escapeHtml(l || "code")}</span>` +
      `<button type="button" class="md-code-copy" data-raw-code="${encodeURIComponent(code)}">📋 คัดลอกโค้ด</button></div>` +
      `<pre><code>${escapeHtml(code)}</code></pre></div>`
    );
    return `@@MD_BLOCK_${idx}@@`;
  });

  const lines = tokenized.split(/\r?\n/);
  const out = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    const mTok = trimmed.match(/^@@MD_BLOCK_(\d+)@@$/);
    if (mTok) {
      out.push(blocks[Number(mTok[1])] || "");
      i++;
      continue;
    }

    // Markdown Table + ปุ่ม "📊 แปลงตารางนี้เป็นกราฟ (แท่ง / เส้น / วงกลม)" อัตโนมัติ
    if (trimmed.startsWith("|") && trimmed.endsWith("|") && i + 1 < lines.length && /^\|\s*:?-{2,}/.test(lines[i + 1].trim())) {
      const splitRaw = (rowStr) =>
        rowStr
          .trim()
          .replace(/^\||\|$/g, "")
          .split("|")
          .map((c) => c.trim());
      const rawHeaders = splitRaw(lines[i]);
      i += 2;
      const rawBodyRows = [];
      while (i < lines.length && lines[i].trim().startsWith("|") && lines[i].trim().endsWith("|")) {
        rawBodyRows.push(splitRaw(lines[i]));
        i++;
      }

      // เรียงแถวตารางสรุปตัวเลขจากมากไปหาน้อยอัตโนมัติ (ยกเว้นตารางเวลา/รหัสลำดับ และคงแถว "รวม" ไว้ท้ายสุด)
      if (rawHeaders.length >= 2 && rawBodyRows.length >= 2) {
        const stripMd = (s) => String(s || "").replace(/[*_`~]/g, "").trim();
        const firstVals = rawBodyRows.map((r) => stripMd(r[0] ?? ""));
        if (!isChronologicalOrOrderedTable(rawHeaders[0], firstVals)) {
          let sortCol = -1;
          for (let c = 1; c < rawHeaders.length; c++) {
            let numCnt = 0;
            for (const r of rawBodyRows) {
              const cl = stripMd(r[c] ?? "").replace(/[,฿%$\s]/g, "");
              if (cl !== "" && !Number.isNaN(Number(cl)) && !/\d{4}-\d{2}-\d{2}/.test(cl)) numCnt++;
            }
            if (numCnt >= Math.ceil(rawBodyRows.length * 0.7)) {
              sortCol = c;
              break;
            }
          }
          if (sortCol !== -1) {
            const totalRows = [];
            const normalRows = [];
            for (const r of rawBodyRows) {
              if (/^(รวม|รวมทั้งหมด|รวมทั้งสิ้น|total|sum|grand\s*total)$/i.test(stripMd(r[0] ?? ""))) {
                totalRows.push(r);
              } else {
                normalRows.push(r);
              }
            }
            normalRows.sort((a, b) => {
              const va = Number(stripMd(a[sortCol] ?? "").replace(/[,฿%$\s]/g, ""));
              const vb = Number(stripMd(b[sortCol] ?? "").replace(/[,฿%$\s]/g, ""));
              if (Number.isNaN(va) && Number.isNaN(vb)) return 0;
              if (Number.isNaN(va)) return 1;
              if (Number.isNaN(vb)) return -1;
              return vb - va;
            });
            rawBodyRows.length = 0;
            rawBodyRows.push(...normalRows, ...totalRows);
          }
        }
      }

      const headersHtml = rawHeaders.map((c) => `<th>${formatInlineMarkdown(escapeHtml(c))}</th>`).join("");
      const rowsHtml = rawBodyRows
        .map(
          (r) =>
            `<tr>${r
              .map((c, ci) => {
                const rawTxt = String(c || "").trim();
                const formatted = formatInlineMarkdown(escapeHtml(rawTxt));
                const isNumeric = ci > 0 && /^[\d,.\-+%฿\s]+$/.test(rawTxt) && !/\d{4}-\d{2}-\d{2}/.test(rawTxt);
                if (isNumeric) {
                  return `<td class="col-compact" style="text-align:right;font-variant-numeric:tabular-nums">${formatted}</td>`;
                }
                if (rawTxt.length > 65) {
                  return `<td class="col-long"><div class="md-cell-clamp" title="คลิกเพื่อกางอ่านข้อความเต็ม / ย่อเก็บ">${formatted}</div><span class="md-cell-more-hint">▾ ดูเพิ่มเติม</span></td>`;
                }
                if (rawTxt.length <= 24) {
                  return `<td class="col-compact">${formatted}</td>`;
                }
                return `<td style="min-width:130px;max-width:220px">${formatted}</td>`;
              })
              .join("")}</tr>`
        )
        .join("");

      const autoSpec = extractChartSpecFromTable(rawHeaders, rawBodyRows);
      const chartBtnBar = autoSpec
        ? `<div style="display:flex;justify-content:flex-end;margin-bottom:6px">` +
          `<button type="button" class="btn-table-to-chart" data-table-spec="${encodeURIComponent(JSON.stringify(autoSpec))}" ` +
          `style="padding:4px 12px;font-size:12px;font-weight:600;border-radius:999px;background:#eff6ff;color:#1d4ed8;border:1px solid #bfdbfe;cursor:pointer">` +
          `📊 แปลงตารางนี้เป็นกราฟ (แท่ง / เส้น / วงกลม)</button></div>`
        : "";

      out.push(
        `<div class="md-table-section" style="margin:10px 0">` +
        chartBtnBar +
        `<div class="md-table-wrap"><table class="md-table"><thead><tr>${headersHtml}</tr></thead><tbody>${rowsHtml}</tbody></table></div>` +
        `<div class="table-chart-holder"></div>` +
        `</div>`
      );
      continue;
    }

    if (/^#{1,4}\s+/.test(trimmed)) {
      const lvl = Math.min(4, trimmed.match(/^#+/)[0].length);
      const txt = formatInlineMarkdown(escapeHtml(trimmed.replace(/^#{1,4}\s+/, "")));
      out.push(`<h${lvl} style="margin:10px 0 4px">${txt}</h${lvl}>`);
      i++;
      continue;
    }

    if (/^[-*•]\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^[-*•]\s+/.test(lines[i].trim())) {
        items.push(`<li>${formatInlineMarkdown(escapeHtml(lines[i].trim().replace(/^[-*•]\s+/, "")))}</li>`);
        i++;
      }
      out.push(`<ul style="margin:6px 0;padding-left:20px">${items.join("")}</ul>`);
      continue;
    }

    if (/^\d+\.\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(`<li>${formatInlineMarkdown(escapeHtml(lines[i].trim().replace(/^\d+\.\s+/, "")))}</li>`);
        i++;
      }
      out.push(`<ol style="margin:6px 0;padding-left:22px">${items.join("")}</ol>`);
      continue;
    }

    if (!trimmed) {
      out.push("<div style='height:6px'></div>");
      i++;
      continue;
    }

    out.push(`<div>${formatInlineMarkdown(escapeHtml(line))}</div>`);
    i++;
  }

  return out.join("");
}

function ensureGlobalChartTooltipBound() {
  if (document.body.dataset.chartTooltipBound) return;
  document.body.dataset.chartTooltipBound = "1";

  const tip = document.createElement("div");
  tip.id = "svg-chart-floating-tooltip";
  tip.hidden = true;
  tip.style.cssText =
    "position:fixed;z-index:9999;pointer-events:none;padding:8px 12px;border-radius:9px;" +
    "background:rgba(15,23,42,0.94);color:#f8fafc;font-size:12.5px;line-height:1.45;" +
    "box-shadow:0 8px 20px rgba(0,0,0,0.22);border:1px solid rgba(255,255,255,0.14);" +
    "max-width:300px;backdrop-filter:blur(4px);transition:opacity 0.1s ease";
  document.body.appendChild(tip);

  let activeItem = null;

  const clearHighlight = () => {
    if (!activeItem) return;
    const card = activeItem.closest(".interactive-chart-box");
    if (card) {
      card.querySelectorAll(".svg-hover-item").forEach((el) => {
        el.style.opacity = "1";
        el.style.filter = "none";
        if (el.tagName === "DIV") el.style.background = "transparent";
      });
    }
    activeItem = null;
    tip.hidden = true;
  };

  const moveTooltip = (e) => {
    const pad = 14;
    const rect = tip.getBoundingClientRect();
    let x = e.clientX + pad;
    let y = e.clientY - rect.height - 10;
    if (x + rect.width > window.innerWidth - 10) x = e.clientX - rect.width - pad;
    if (y < 10) y = e.clientY + pad;
    tip.style.left = `${Math.max(8, x)}px`;
    tip.style.top = `${Math.max(8, y)}px`;
  };

  document.addEventListener("mousemove", (e) => {
    const target = e.target?.closest?.(".svg-hover-item");
    if (!target) {
      if (activeItem) clearHighlight();
      return;
    }
    if (target !== activeItem) {
      clearHighlight();
      activeItem = target;
      const idx = target.dataset.tipIdx;
      const lbl = target.dataset.tipLabel || "";
      const val = target.dataset.tipVal || "0";
      const pct = target.dataset.tipPct || "0.0";
      const col = target.dataset.tipColor || "#3b82f6";

      tip.innerHTML =
        `<div style="display:flex;align-items:center;gap:7px;font-weight:700;margin-bottom:3px">` +
        `<span style="width:10px;height:10px;border-radius:3px;background:${escapeHtml(col)};display:inline-block;flex-shrink:0"></span>` +
        `<span style="word-break:break-word">${escapeHtml(lbl)}</span></div>` +
        `<div style="padding-left:17px;color:#cbd5e1">จำนวน: <strong style="color:#ffffff">${escapeHtml(val)}</strong> <span style="color:#93c5fd">(${escapeHtml(pct)}%)</span></div>`;
      tip.hidden = false;

      // ไฮไลต์ชิ้นกราฟที่กำลังชี้และดรอปความสว่างชิ้นอื่นลงเล็กน้อยให้ดูโดดเด่น
      const card = target.closest(".interactive-chart-box");
      if (card) {
        card.querySelectorAll(".svg-hover-item").forEach((el) => {
          const same = el.dataset.tipIdx === idx;
          el.style.opacity = same ? "1" : "0.42";
          el.style.filter = same ? "brightness(1.08)" : "none";
          if (el.tagName === "DIV" && same) el.style.background = "#f1f5f9";
        });
      }
    }
    moveTooltip(e);
  });

  document.addEventListener("scroll", clearHighlight, true);
}

function bindInteractiveCharts(container) {
  if (!container) return;
  ensureGlobalChartTooltipBound();

  // 1) ผูกปุ่มสลับโหมดกราฟ (แท่ง / แนวนอน / เส้น / วงกลม)
  $$(".interactive-chart-box", container).forEach((box) => {
    if (box.dataset.bound) return;
    box.dataset.bound = "1";
    let spec = null;
    try {
      spec = JSON.parse(decodeURIComponent(box.dataset.chartSpec || ""));
    } catch (_) {}
    if (!spec) return;

    const stage = $(".chart-svg-stage", box);
    const btns = $$(".chart-mode-btn", box);
    btns.forEach((btn) => {
      btn.addEventListener("click", () => {
        const mode = btn.dataset.mode || "bar";
        if (stage) stage.innerHTML = buildInteractiveChartSvg(spec, mode);
        btns.forEach((b) => {
          const isAct = b === btn;
          b.style.background = isAct ? "#2563eb" : "#f8fafc";
          b.style.color = isAct ? "#ffffff" : "#334155";
          b.style.borderColor = isAct ? "#2563eb" : "#cbd5e1";
          b.style.fontWeight = isAct ? "600" : "400";
        });
      });
    });
    // 3) คลิกกาง/ย่อข้อความในช่องตารางที่ยาวเกิน 2 บรรทัด
    $$(".col-long", container).forEach((td) => {
      if (td.dataset.clampBound) return;
      td.dataset.clampBound = "1";
      const clampBox = $(".md-cell-clamp", td);
      const hint = $(".md-cell-more-hint", td);
      if (!clampBox) return;
      const toggle = () => {
        const exp = clampBox.classList.toggle("expanded");
        if (hint) hint.textContent = exp ? "▴ ย่อเก็บ" : "▾ ดูเพิ่มเติม";
      };
      clampBox.addEventListener("click", toggle);
      if (hint) hint.addEventListener("click", toggle);
    });
  });

  // 2) ผูกปุ่ม "📊 แปลงตารางนี้เป็นกราฟ (แท่ง / เส้น / วงกลม)" เหนือตารางทุกอัน
  $$(".btn-table-to-chart", container).forEach((btn) => {
    if (btn.dataset.bound) return;
    btn.dataset.bound = "1";
    btn.addEventListener("click", () => {
      const sec = btn.closest(".md-table-section");
      const holder = sec ? $(".table-chart-holder", sec) : null;
      if (!holder) return;
      if (holder.innerHTML.trim()) {
        holder.replaceChildren();
        btn.textContent = "📊 แปลงตารางนี้เป็นกราฟ (แท่ง / เส้น / วงกลม)";
        return;
      }
      try {
        const spec = JSON.parse(decodeURIComponent(btn.dataset.tableSpec || ""));
        holder.innerHTML = buildInteractiveChartCardHtml(spec);
        bindInteractiveCharts(holder);
        btn.textContent = "✕ ซ่อนกราฟของตารางนี้";
      } catch (_) {}
    });
  });
}

function bindCodeCopyButtons(container) {
  if (!container) return;
  $$(".md-code-copy", container).forEach((btn) => {
    if (btn.dataset.bound) return;
    btn.dataset.bound = "1";
    btn.addEventListener("click", async () => {
      const raw = decodeURIComponent(btn.dataset.rawCode || "");
      const ok = await copyTextToClipboard(raw);
      if (ok) {
        const orig = btn.textContent;
        btn.textContent = "✓ คัดลอกแล้ว";
        setTimeout(() => (btn.textContent = orig), 1500);
      }
    });
  });
  bindInteractiveCharts(container);
}

/* =========================================================================
 * static/app.js — ส่วนที่ 2/5 (Part 2 of 5)
 * Auth / สมัครสมาชิก (เช็กอีเมลซ้ำสด), QA Log (Filter + Status), แชท SSE,
 * ปุ่มคัดลอก/แก้ไขคำถาม (Sprint 1), Citations และปุ่มบันทึกผลเว็บเข้า KB (Sprint 2)
 * ========================================================================= */

// ---------------------------------------------------------------
// 6. ระบบเข้าสู่ระบบ & สมัครสมาชิก (ชื่อ-นามสกุล + เช็กอีเมลซ้ำสด)
// ---------------------------------------------------------------
function ensureRegisterExtraFields() {
  const form = $("#auth-form");
  const uInput = $("#username");
  const pInput = $("#password");
  if (!form || !uInput || !pInput || $("#reg-extra-wrap")) return;

  const wrap = document.createElement("div");
  wrap.id = "reg-extra-wrap";
  wrap.hidden = true;
  wrap.style.display = "flex";
  wrap.style.flexDirection = "column";
  wrap.style.gap = "10px";
  wrap.innerHTML = `
    <div class="reg-name-row">
      <input id="reg-first-name" type="text" maxlength="80" placeholder="ชื่อจริง" autocomplete="given-name">
      <input id="reg-last-name" type="text" maxlength="80" placeholder="นามสกุล" autocomplete="family-name">
    </div>
    <input id="reg-email" type="email" maxlength="120" placeholder="อีเมลสำหรับรับแจ้งผลการอนุมัติ" autocomplete="email">
    <div id="reg-email-hint" class="email-status-hint" hidden></div>
  `;
  uInput.insertAdjacentElement("afterend", wrap);

  const emailEl = $("#reg-email");
  const hintEl = $("#reg-email-hint");
  emailEl.addEventListener("input", () => {
    clearTimeout(emailCheckTimer);
    const val = emailEl.value.trim();
    if (!val) {
      emailCheckAvailable = true;
      hintEl.hidden = true;
      hintEl.textContent = "";
      return;
    }
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(val)) {
      emailCheckAvailable = false;
      hintEl.hidden = false;
      hintEl.className = "email-status-hint err";
      hintEl.textContent = "รูปแบบอีเมลยังไม่ถูกต้อง";
      return;
    }
    emailCheckTimer = setTimeout(async () => {
      try {
        const res = await api("POST", "/auth/check-email", { email: val });
        emailCheckAvailable = Boolean(res.available);
        hintEl.hidden = false;
        if (res.available) {
          hintEl.className = "email-status-hint ok";
          hintEl.textContent = "✓ อีเมลนี้สามารถใช้สมัครสมาชิกได้";
        } else {
          hintEl.className = "email-status-hint err";
          hintEl.textContent = res.detail || "อีเมลนี้ถูกใช้สมัครสมาชิกไปแล้ว";
        }
      } catch (err) {
        hintEl.hidden = false;
        hintEl.className = "email-status-hint err";
        hintEl.textContent = err.message;
      }
    }, 350);
  });
}

function setAuthMode(mode) {
  ensureRegisterExtraFields();
  if (mode === "register" && !allowPublicSignup) mode = "login";
  authMode = mode;
  const isReg = mode === "register";
  if ($("#tab-login")) $("#tab-login").classList.toggle("active", !isReg);
  if ($("#tab-register")) {
    $("#tab-register").classList.toggle("active", isReg);
    $("#tab-register").hidden = !allowPublicSignup;
  }
  if ($("#signup-closed-banner")) $("#signup-closed-banner").hidden = allowPublicSignup;
  if ($("#reg-extra-wrap")) {
    $("#reg-extra-wrap").hidden = !isReg;
    $("#reg-extra-wrap").style.display = isReg ? "flex" : "none";
  }
  if ($("#reg-email")) $("#reg-email").required = isReg && requireAdminApproval;
  if ($("#password")) {
    $("#password").autocomplete = isReg ? "new-password" : "current-password";
  }
  if ($("#auth-submit")) {
    $("#auth-submit").textContent = isReg
      ? requireAdminApproval
        ? "ส่งคำขอสมัครสมาชิก (รอ Admin อนุมัติ)"
        : "สมัครสมาชิก"
      : "เข้าสู่ระบบ";
  }
  if ($("#auth-error")) $("#auth-error").textContent = "";
}

async function refreshAuthConfig() {
  try {
    const cfg = await api("GET", "/auth-config");
    allowPublicSignup = Boolean(cfg.allow_registration);
    kbAdminOnlyUpload = Boolean(cfg.kb_admin_only);
    requireAdminApproval = Boolean(cfg.require_admin_approval);
    setAuthMode(authMode);
  } catch (_) {}
}

// ---------------------------------------------------------------
// 7. QA Evaluation Log (Filter คะแนน/สถานะ + คลิกสลับสถานะแก้แล้ว)
// ---------------------------------------------------------------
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
            <div class="meta">กรองดูรายการที่ผู้ใช้แจ้งปรับปรุง (👎) และคลิกป้ายสถานะเพื่อทำเครื่องหมายเมื่ออัปเดตเข้าคลังความรู้แล้ว</div>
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

async function openQaFeedbackReportModal() {
  openSettings("qalog");
}

// ---------------------------------------------------------------
// 8. การสลับหน้าหลัก & เข้าสู่แอปพลิเคชัน (enterApp)
// ---------------------------------------------------------------
function switchMainView(viewName) {
  if (kbPollTimer && viewName !== "kb") {
    clearTimeout(kbPollTimer);
    kbPollTimer = null;
  }
  $("#chat-view").hidden = viewName !== "chat";
  $("#kb-view").hidden = viewName !== "kb";
  $("#settings-view").hidden = viewName !== "settings";

  if ($("#open-kb")) $("#open-kb").classList.toggle("active", viewName === "kb");
  if ($("#open-settings")) $("#open-settings").classList.toggle("active", viewName === "settings");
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
  renderAvatarElement($("#user-avatar"), user.avatar_url || "", (user.username || "U").slice(0, 2).toUpperCase());

  // เปิดเมนู Settings ให้ทั้ง Admin และ Knowledge Editor
  if ($("#open-settings")) $("#open-settings").hidden = !canManage;
  if ($("#password")) $("#password").value = "";

  ensureQaSettingsTabDom();
  guardSearchInputsAgainstAutofill();
  applyKbRbacUI();
  applyBrandingToDOM();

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

  api("GET", "/me/profile")
    .then((prof) => {
      if (prof && prof.username) {
        currentUser.avatar_url = prof.avatar_url || "";
        renderAvatarElement($("#user-avatar"), currentUser.avatar_url, (prof.username || "U").slice(0, 2).toUpperCase());
      }
    })
    .catch(() => {});

  await loadChats();
  newChat();
}

// ---------------------------------------------------------------
// 9. รายการแชท, Citations, ปุ่ม Copy/Edit คำถาม (Sprint 1), Streaming SSE, และ Curate Web-to-KB
// ---------------------------------------------------------------
async function loadChats() {
  try {
    chatsCache = await api("GET", "/chats");
    renderChatList();
  } catch (_) {}
}

function renderChatList() {
  const nav = $("#chat-list");
  if (!nav) return;
  nav.replaceChildren();
  for (const ch of chatsCache) {
    const row = document.createElement("div");
    row.className = `chat-item${ch.id === currentChatId ? " active" : ""}`;
    row.dataset.id = ch.id;
    row.style.display = "flex";
    row.style.alignItems = "center";
    row.style.justifyContent = "space-between";
    row.style.gap = "4px";

    const titleSpan = document.createElement("span");
    titleSpan.className = "title chat-item-title sb-text";
    titleSpan.style.flex = "1";
    titleSpan.style.overflow = "hidden";
    titleSpan.style.textOverflow = "ellipsis";
    titleSpan.style.whiteSpace = "nowrap";
    titleSpan.textContent = ch.title || "แชทใหม่";
    titleSpan.addEventListener("click", () => openChat(ch.id, ch.title));

    const acts = document.createElement("div");
    acts.className = "actions chat-item-actions sb-text";
    acts.style.display = "inline-flex";
    acts.style.gap = "2px";

    const makeSbBtn = (txt, title, isDanger = false) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = `icon-btn sb-icon-btn${isDanger ? " danger" : ""}`;
      b.title = title;
      b.textContent = txt;
      b.style.background = "transparent";
      b.style.border = "none";
      b.style.color = "#9ca3af";
      b.style.padding = "2px 5px";
      b.style.fontSize = "12px";
      b.style.cursor = "pointer";
      return b;
    };

    const renBtn = makeSbBtn("✎", "เปลี่ยนชื่อแชท", false);
    renBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const next = await uiPrompt("ตั้งชื่อหัวข้อสนทนาใหม่:", ch.title, "เปลี่ยนชื่อแชท");
      if (!next || !next.trim()) return;
      try {
        const res = await api("PATCH", `/chats/${ch.id}`, { title: next.trim() });
        ch.title = res.title;
        if (currentChatId === ch.id && $("#chat-title")) $("#chat-title").textContent = res.title;
        renderChatList();
      } catch (err) {
        uiAlert(err.message);
      }
    });

    const delBtn = makeSbBtn("🗑", "ลบแชทนี้", true);
    delBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const ok = await uiConfirm(`ต้องการลบแชท "${ch.title}" ใช่หรือไม่?`, "ยืนยันการลบแชท");
      if (!ok) return;
      try {
        await api("DELETE", `/chats/${ch.id}`);
        chatsCache = chatsCache.filter((x) => x.id !== ch.id);
        if (currentChatId === ch.id) newChat();
        else renderChatList();
      } catch (err) {
        uiAlert(err.message);
      }
    });

    acts.append(renBtn, delBtn);
    row.append(titleSpan, acts);
    nav.appendChild(row);
  }
}

function renderEmptyWelcome() {
  const box = $("#messages");
  if (!box) return;
  box.innerHTML = `
    <div class="empty">
      <div class="empty-logo" style="margin-bottom:10px">${
        isImageUrl(brandingState.app_icon)
          ? `<img src="${escapeHtml(brandingState.app_icon)}" alt="logo" style="width:96px;height:96px;border-radius:50%;object-fit:cover;box-shadow:0 4px 14px rgba(0,0,0,0.08)">`
          : `<span style="font-size:64px;line-height:1">${escapeHtml(brandingState.app_icon || "✦")}</span>`
      }</div>
      <h2>${escapeHtml(brandingState.app_name || "AI Agent")}</h2>
      <p class="meta">ถามข้อมูลจากเอกสารคลังความรู้ ตารางข้อมูล Excel/CSV หรือสั่งวิเคราะห์สรุปผลได้ทันที</p>
    </div>
  `;
}

function newChat() {
  switchMainView("chat");
  currentChatId = null;
  if ($("#chat-title")) $("#chat-title").textContent = "สนทนาใหม่";
  renderChatList();
  renderEmptyWelcome();
  if ($("#input")) $("#input").focus();
}

async function openChat(chatId, title = "") {
  if (busy) return;
  switchMainView("chat");
  currentChatId = chatId;
  if ($("#chat-title")) $("#chat-title").textContent = title || "แชท";
  renderChatList();

  const box = $("#messages");
  box.replaceChildren();
  try {
    const msgs = await api("GET", `/chats/${chatId}/messages`);
    if (!msgs.length) {
      renderEmptyWelcome();
      return;
    }
    let lastUserQ = "";
    for (const m of msgs) {
      if (m.role === "user") {
        lastUserQ = m.content;
        appendBubble("user", m.content);
      } else {
        appendBubble("assistant", m.content, m.route, m.ask_web, lastUserQ, m.sources, m.stopped, {
          id: m.id,
          rating: m.rating,
          feedback_note: m.feedback_note,
        });
      }
    }
    box.scrollTop = box.scrollHeight;
  } catch (err) {
    uiAlert(err.message, "ไม่สามารถเปิดประวัติแชทได้");
  }
}

function formatRouteLabel(route) {
  const map = {
    "kb-hybrid": ["📚 คลังความรู้ (Hybrid)", "kb-hybrid"],
    kb: ["📚 คลังความรู้", "kb"],
    sql: ["📊 ตารางข้อมูล SQL", "sql"],
    web: ["🌐 ค้นหาจากอินเทอร์เน็ต", "web"],
    "data-api": ["🏛️ Open Data API", "data-api"],
    direct: ["💬 ตอบทั่วไป", "direct"],
  };
  return map[route] || [route ? `🤖 ${route}` : "💬 ผู้ช่วย AI", "direct"];
}

function resolveOriginalDocHref(filename, page) {
  if (!filename || !canManageKbUser()) return "";
  const matchedDoc = kbDocsCache.find((d) => d.filename === filename && d.kind !== "url");
  if (!matchedDoc) return "";
  const pageHash = page !== undefined && page !== null && String(page).match(/^\d+$/) ? `#page=${page}` : "";
  return `/web/knowledge/${matchedDoc.id}/file${pageHash}`;
}

function openCitationPreviewModal(src) {
  let modal = $("#modal-cite-preview");
  if (!modal) {
    modal = document.createElement("div");
    modal.id = "modal-cite-preview";
    modal.className = "modal-backdrop";
    modal.hidden = true;
    modal.innerHTML = `
      <div class="modal-dialog xl">
        <div class="modal-head">
          <span id="cite-prev-title">แหล่งอ้างอิง</span>
          <button type="button" id="close-cite-prev" class="modal-close">✕</button>
        </div>
        <div id="cite-prev-body" class="inspect-chunk-body" style="background:#18181b;color:#f4f4f5;padding:12px;border-radius:8px;max-height:60vh;overflow:auto"></div>
        <div class="modal-foot-between" style="margin-top:10px">
          <div id="cite-prev-links"></div>
          <button type="button" id="ok-cite-prev" class="primary">ปิด</button>
        </div>
      </div>
    `;
    document.body.appendChild(modal);
    const hide = () => (modal.hidden = true);
    $("#close-cite-prev").addEventListener("click", hide);
    $("#ok-cite-prev").addEventListener("click", hide);
    modal.addEventListener("click", (e) => {
      if (e.target === modal) hide();
    });
  }

  const pageTxt = src.page ? ` (หน้า ${src.page})` : "";
  $("#cite-prev-title").textContent = `📄 ${src.filename || src.url || "แหล่งอ้างอิง"}${pageTxt}`;
  $("#cite-prev-body").textContent = src.snippet || "ไม่มีตัวอย่างข้อความตัดตอนสำหรับรายการนี้";

  const linkWrap = $("#cite-prev-links");
  linkWrap.replaceChildren();
  const origHref = resolveOriginalDocHref(src.filename, src.page);
  if (src.url) {
    const a = document.createElement("a");
    a.href = src.url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    a.className = "btn-secondary";
    a.style.textDecoration = "none";
    a.textContent = "🌐 เปิดลิงก์ต้นทาง";
    linkWrap.appendChild(a);
  } else if (origHref) {
    const a = document.createElement("a");
    a.href = origHref;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    a.className = "btn-secondary";
    a.style.textDecoration = "none";
    a.textContent = "📂 เปิดไฟล์ต้นฉบับ";
    linkWrap.appendChild(a);
  }
  modal.hidden = false;
}

function buildCitationChips(sources) {
  if (!Array.isArray(sources) || !sources.length) return null;
  const bar = document.createElement("div");
  bar.className = "cite-bar";
  for (const s of sources) {
    if (!s || (!s.filename && !s.url)) continue;
    const label = `${s.url ? "🔗" : "📄"} ${s.filename || s.url}${s.page ? ` · หน้า ${s.page}` : ""}`;
    if (s.url && !s.snippet) {
      const a = document.createElement("a");
      a.className = "cite-chip";
      a.href = s.url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.title = s.url;
      a.textContent = label;
      bar.appendChild(a);
    } else {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "cite-chip";
      btn.title = "คลิกเพื่อดูข้อความอ้างอิงหรือเปิดไฟล์ต้นฉบับ";
      btn.textContent = label;
      btn.addEventListener("click", () => openCitationPreviewModal(s));
      bar.appendChild(btn);
    }
  }
  return bar.childElementCount ? bar : null;
}

function buildWebConfirmBar(questionText) {
  const bar = document.createElement("div");
  bar.className = "web-confirm-bar";
  const lbl = document.createElement("span");
  lbl.textContent = "ต้องการให้ค้นหาข้อมูลล่าสุดจากอินเทอร์เน็ตเพิ่มเติมไหมครับ?";

  const yesBtn = document.createElement("button");
  yesBtn.type = "button";
  yesBtn.className = "primary";
  yesBtn.style.padding = "4px 12px";
  yesBtn.style.fontSize = "12.5px";
  yesBtn.textContent = "🌐 ค้นหาจากอินเทอร์เน็ต";
  yesBtn.addEventListener("click", () => {
    bar.remove();
    sendMessage(questionText, true);
  });

  const noBtn = document.createElement("button");
  noBtn.type = "button";
  noBtn.className = "btn-secondary";
  noBtn.style.padding = "4px 10px";
  noBtn.style.fontSize = "12.5px";
  noBtn.textContent = "ไม่ต้อง";
  noBtn.addEventListener("click", () => bar.remove());

  bar.append(lbl, yesBtn, noBtn);
  return bar;
}

function buildAssistantFooter(rawContent, route, sources, stopped, meta = {}) {
  const holder = document.createElement("div");
  const citeBar = buildCitationChips(sources);
  if (citeBar) holder.appendChild(citeBar);

  const foot = document.createElement("div");
  foot.className = "msg-footer";

  const leftWrap = document.createElement("div");
  leftWrap.className = "msg-footer-left";
  const [rText, rCls] = formatRouteLabel(route);
  const pill = document.createElement("span");
  pill.className = `route-pill ${rCls}`;
  pill.textContent = rText;
  leftWrap.appendChild(pill);

  if (stopped) {
    const stSpan = document.createElement("span");
    stSpan.style.color = "#dc2626";
    stSpan.textContent = "(หยุดตอบกลางคัน)";
    leftWrap.appendChild(stSpan);
  }

  const rightWrap = document.createElement("div");
  rightWrap.className = "msg-footer-right";

  // Sprint 2: ปุ่มบันทึกผลค้นเว็บเข้าคลังความรู้ (เฉพาะ Admin / Knowledge Editor)
  if (canManageKbUser() && route === "web" && rawContent && !stopped) {
    const curateBtn = document.createElement("button");
    curateBtn.type = "button";
    curateBtn.className = "btn-curate-kb";
    curateBtn.textContent = "📥 บันทึกข้อมูลนี้เข้าคลังความรู้";
    curateBtn.title = "ตรวจสอบและบันทึกคำตอบจากเว็บนี้เข้าสู่คลังความรู้ของหน่วยงาน";
    curateBtn.addEventListener("click", () =>
      openCurateWebToKbModal(meta.prevUserQuestion || "", rawContent, sources || [])
    );
    rightWrap.appendChild(curateBtn);
  }

  if (rawContent) {
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "btn-msg-icon";
    copyBtn.textContent = "📋 คัดลอก";
    copyBtn.addEventListener("click", async () => {
      const ok = await copyTextToClipboard(rawContent);
      if (ok) {
        copyBtn.textContent = "✓ คัดลอกแล้ว";
        setTimeout(() => (copyBtn.textContent = "📋 คัดลอก"), 1500);
      }
    });
    rightWrap.appendChild(copyBtn);
  }

  if (meta && meta.id) {
    let curRating = Number(meta.rating || 0);
    let curNote = String(meta.feedback_note || "");
    const upBtn = document.createElement("button");
    upBtn.type = "button";
    upBtn.className = `btn-msg-icon${curRating === 1 ? " active-up" : ""}`;
    upBtn.textContent = "👍";
    upBtn.title = "คำตอบถูกต้องแม่นยำ";

    const downBtn = document.createElement("button");
    downBtn.type = "button";
    downBtn.className = `btn-msg-icon${curRating === -1 ? " active-down" : ""}`;
    downBtn.textContent = "👎";
    downBtn.title = "แจ้งปรับปรุงคำตอบ / แจ้งเพิ่มข้อมูลเข้าคลังความรู้";

    const refreshRatingBtns = () => {
      upBtn.classList.toggle("active-up", curRating === 1);
      downBtn.classList.toggle("active-down", curRating === -1);
    };

    upBtn.addEventListener("click", async () => {
      const next = curRating === 1 ? 0 : 1;
      try {
        await api("POST", `/messages/${meta.id}/feedback`, { rating: next, note: "" });
        curRating = next;
        refreshRatingBtns();
      } catch (err) {
        uiAlert(err.message);
      }
    });

    downBtn.addEventListener("click", async () => {
      if (curRating === -1) {
        try {
          await api("POST", `/messages/${meta.id}/feedback`, { rating: 0, note: "" });
          curRating = 0;
          curNote = "";
          refreshRatingBtns();
        } catch (err) {
          uiAlert(err.message);
        }
        return;
      }
      const note = await uiPrompt(
        "ระบุจุดที่ต้องปรับปรุง หรือหัวข้อที่ต้องการให้เพิ่มในคลังความรู้ (ไม่บังคับ):",
        curNote,
        "👎 แจ้งปรับปรุงคุณภาพคำตอบ",
        "เช่น ข้อมูลไม่อัปเดต / ยังไม่มีระเบียบเรื่อง..."
      );
      if (note === null) return;
      try {
        await api("POST", `/messages/${meta.id}/feedback`, { rating: -1, note: note.trim() });
        curRating = -1;
        curNote = note.trim();
        refreshRatingBtns();
      } catch (err) {
        uiAlert(err.message);
      }
    });

    rightWrap.append(upBtn, downBtn);
  }

  foot.append(leftWrap, rightWrap);
  holder.appendChild(foot);
  return holder;
}

function appendBubble(role, content, route = "", askWeb = false, prevUserQuestion = null, sources = null, stopped = false, meta = {}) {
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

  // Sprint 1 (1A): ปุ่มคัดลอกคำถาม (📋) และปุ่มแก้ไขคำถาม (✎) ใต้ข้อความของ User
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

function createStreamingBubble(prevUserQuestion) {
  const box = $("#messages");
  const empty = box.querySelector(".empty");
  if (empty) empty.remove();

  const wrap = document.createElement("div");
  wrap.className = "msg assistant";

  const body = document.createElement("div");
  body.className = "bubble";

  const statusDiv = document.createElement("div");
  statusDiv.className = "meta";
  statusDiv.textContent = "🧭 กำลังวิเคราะห์คำถาม...";

  const mdWrap = document.createElement("div");
  mdWrap.className = "md-content";
  mdWrap.hidden = true;

  body.append(statusDiv, mdWrap);
  wrap.appendChild(body);
  box.appendChild(wrap);
  box.scrollTop = box.scrollHeight;

  let rawText = "";
  return {
    setStatus(msg) {
      if (!rawText && msg) {
        statusDiv.hidden = false;
        statusDiv.textContent = msg;
      }
    },
    appendToken(delta) {
      rawText += delta;
      statusDiv.hidden = true;
      mdWrap.hidden = false;
      mdWrap.innerHTML = renderSafeMarkdown(rawText);
      box.scrollTop = box.scrollHeight;
    },
    getText() {
      return rawText;
    },
    finalize({ answer, route, askWeb, sources, stopped, messageId }) {
      const finalTxt = answer !== undefined && answer !== null && answer !== "" ? answer : rawText;
      statusDiv.remove();
      mdWrap.hidden = false;
      mdWrap.innerHTML = renderSafeMarkdown(finalTxt || (stopped ? "(หยุดสร้างคำตอบแล้ว)" : ""));
      bindCodeCopyButtons(mdWrap);
      wrap.appendChild(
        buildAssistantFooter(finalTxt, route, sources, stopped, {
          id: messageId,
          rating: 0,
          feedback_note: "",
          prevUserQuestion,
        })
      );
      if (askWeb && prevUserQuestion && !stopped && canManageKbUser()) {
        wrap.appendChild(buildWebConfirmBar(prevUserQuestion));
      }
      box.scrollTop = box.scrollHeight;
    },
    fail(errMsg) {
      statusDiv.hidden = false;
      statusDiv.className = "error";
      statusDiv.textContent = errMsg || "เกิดข้อผิดพลาดในการเชื่อมต่อ";
    },
  };
}

function setComposerBusy(isBusy) {
  busy = isBusy;
  if ($("#send")) $("#send").hidden = isBusy;
  if ($("#stop-gen")) $("#stop-gen").hidden = !isBusy;
  if ($("#input")) $("#input").disabled = isBusy;
}

async function sendMessage(text, allowWeb = false) {
  const clean = (text || "").trim();
  if (!clean || busy) return;

  setComposerBusy(true);
  if (!allowWeb) {
    appendBubble("user", clean);
    if ($("#input")) {
      $("#input").value = "";
      $("#input").style.height = "auto";
    }
  } else {
    appendBubble("user", `🌐 ค้นหาจากอินเทอร์เน็ต: ${clean}`);
  }

  const streamUI = createStreamingBubble(clean);
  activeStreamController = new AbortController();

  try {
    const res = await fetch("/web/chat/stream", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        chat_id: currentChatId,
        message: clean,
        allow_web: Boolean(allowWeb),
      }),
      signal: activeStreamController.signal,
    });

    if (!res.ok || !res.body) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(formatApiErrorDetail(errData.detail, res.status));
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";
    let finalized = false;

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split("\n\n");
      buffer = parts.pop() || "";

      for (const block of parts) {
        const dataLine = block
          .split("\n")
          .find((ln) => ln.startsWith("data:"));
        if (!dataLine) continue;
        let evt = null;
        try {
          evt = JSON.parse(dataLine.slice(5).trim());
        } catch (_) {
          continue;
        }
        if (!evt) continue;

        if (evt.type === "status") {
          if (evt.chat_id && !currentChatId) currentChatId = evt.chat_id;
          streamUI.setStatus(evt.message);
        } else if (evt.type === "token") {
          streamUI.appendToken(evt.delta || "");
        } else if (evt.type === "error") {
          streamUI.fail(evt.detail || "Agent ประมวลผลไม่สำเร็จ");
          finalized = true;
        } else if (evt.type === "done") {
          currentChatId = evt.chat_id || currentChatId;
          if (evt.title && $("#chat-title")) $("#chat-title").textContent = evt.title;
          streamUI.finalize({
            answer: evt.answer,
            route: evt.route,
            askWeb: evt.ask_web,
            sources: evt.sources,
            stopped: false,
            messageId: evt.message_id,
          });
          finalized = true;
        }
      }
    }

    if (!finalized) {
      streamUI.finalize({
        answer: streamUI.getText(),
        route: "direct",
        askWeb: false,
        sources: [],
        stopped: false,
      });
    }
    await loadChats();
  } catch (err) {
    if (err.name === "AbortError") {
      streamUI.finalize({
        answer: streamUI.getText(),
        route: "direct",
        askWeb: false,
        sources: [],
        stopped: true,
      });
      await loadChats();
    } else {
      streamUI.fail(err.message);
    }
  } finally {
    activeStreamController = null;
    setComposerBusy(false);
    if ($("#input")) $("#input").focus();
  }
}

// ---------------------------------------------------------------
// 10. Modal คัดกรองผลค้นเว็บเพื่อบันทึกเข้าคลังความรู้ (Sprint 2: Web-to-KB)
// ---------------------------------------------------------------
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
        <div class="meta">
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
          <textarea id="curate-content" rows="9" maxlength="30000" required style="width:100%;border-radius:8px;padding:10px;line-height:1.6"></textarea>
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

/* =========================================================================
 * static/app.js — ส่วนที่ 3/5 (Part 3 of 5)
 * หน้าฐานความรู้ (Knowledge Base): แบ่งหน้า, อัปโหลดหลายไฟล์, แถบความคืบหน้าสด,
 * ตรวจสอบ Chunks/ตาราง SQL เชิงลึก (Inspect), สั่งดึงเว็บ (Crawl) และตั้งเวลา Auto-Crawl
 * ========================================================================= */

// ---------------------------------------------------------------
// 11. หน้าจัดการคลังความรู้ (Knowledge Base — รองรับ Admin / Knowledge Editor / User)
// ---------------------------------------------------------------
function setKbTab(tab) {
  kbActiveTab = tab;
  $$("#kb-view .kb-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  if ($("#kb-panel-files")) $("#kb-panel-files").hidden = tab !== "files";
  if ($("#kb-panel-web")) $("#kb-panel-web").hidden = tab !== "web";
  if ($("#kb-panel-blocked")) $("#kb-panel-blocked").hidden = tab !== "blocked";
}

function renderAutoCrawlMeta(lastRunTs) {
  const el = $("#kb-autocrawl-meta");
  if (!el) return;
  if (!autoCrawlEnabled) {
    el.textContent = `สถานะ: ปิดการดึงอัตโนมัติตามเวลา${lastRunTs ? ` · ดึงล่าสุด: ${fmtDate(lastRunTs)}` : ""}`;
    return;
  }
  const parts = [`สถานะ: เปิดดึงอัตโนมัติทุก ${autoCrawlIntervalHours} ชั่วโมง`];
  if (lastRunTs) parts.push(`ดึงล่าสุด: ${fmtDate(lastRunTs)}`);
  if (autoCrawlNextRunTs) parts.push(`รอบถัดไป: ${fmtDate(autoCrawlNextRunTs)}`);
  el.textContent = parts.join(" · ");
}

async function openKbView() {
  switchMainView("kb");
  guardSearchInputsAgainstAutofill();
  if ($("#kb-search")) {
    $("#kb-search").value = "";
    $("#kb-search").readOnly = true;
  }
  setKbTab(kbActiveTab || "files");
  await loadKb();
}

async function loadKb() {
  clearTimeout(kbPollTimer);
  kbPollTimer = null;
  if ($("#kb-msg")) $("#kb-msg").textContent = "";

  try {
    const data = await api("GET", "/knowledge");
    kbDocsCache = data.documents || [];
    if (typeof data.kb_admin_only === "boolean") kbAdminOnlyUpload = data.kb_admin_only;
    applyKbRbacUI();

    const canManage = canManageKbUser();
    if ($("#kb-hint") && data.allowed_exts) {
      $("#kb-hint").textContent = `รองรับไฟล์: ${data.allowed_exts.join(" ")} · ขนาดสูงสุด ${data.max_mb || 20} MB ต่อไฟล์`;
    }
    if ($("#kb-file") && data.allowed_exts) {
      $("#kb-file").accept = data.allowed_exts.join(",");
    }

    const crawl = data.crawl || null;
    if ($("#kb-crawl-box")) $("#kb-crawl-box").hidden = !canManage;

    let isRunningCrawl = false;
    if (canManage && crawl) {
      const doms = crawl.domains || [];
      if ($("#kb-crawl-url") && !$("#kb-crawl-url").value && doms.length) {
        const d0 = doms[0];
        $("#kb-crawl-url").value = d0.startsWith("http") ? d0 : `https://${d0}`;
      }
      const st = crawl.status || {};
      isRunningCrawl = st.state === "running";
      if ($("#kb-crawl-status")) {
        if (st.state === "running") {
          $("#kb-crawl-status").textContent = `⏳ กำลังดึงข้อมูลจาก ${st.base_url || "เว็บไซต์"}...`;
        } else if (st.state === "done") {
          $("#kb-crawl-status").textContent =
            `✓ ล่าสุด (${fmtDate(st.finished_at)}): สำรวจ ${st.visited_pages || 0} หน้า · เพิ่มใหม่ ${st.added || 0} · อัปเดต ${st.updated || 0} · ไม่เปลี่ยน ${st.unchanged || 0}`;
        } else if (st.state === "failed") {
          $("#kb-crawl-status").textContent = `✕ ดึงข้อมูลไม่สำเร็จ: ${st.error || "-"}`;
        } else {
          $("#kb-crawl-status").textContent = "พร้อมดึงประกาศจากเว็บไซต์หน่วยงาน";
        }
      }

      autoCrawlEnabled = Boolean(crawl.auto_crawl_enabled);
      autoCrawlIntervalHours = Number(crawl.auto_crawl_interval_hours || 24);
      autoCrawlNextRunTs = crawl.auto_crawl_next_run || null;
      if ($("#chk-auto-crawl")) $("#chk-auto-crawl").checked = autoCrawlEnabled;
      if ($("#sel-crawl-interval")) $("#sel-crawl-interval").value = String(autoCrawlIntervalHours);
      renderAutoCrawlMeta(crawl.auto_crawl_last_run);

      kbBlockedCache = crawl.blocked_pdfs || [];
      if ($("#tab-btn-blocked")) $("#tab-btn-blocked").hidden = kbBlockedCache.length === 0;
      if ($("#badge-blocked")) $("#badge-blocked").textContent = String(kbBlockedCache.length);
      renderBlockedTable();
    } else {
      kbBlockedCache = [];
      if ($("#tab-btn-blocked")) $("#tab-btn-blocked").hidden = true;
    }

    renderKbTables();

    const processingCount = kbDocsCache.filter((d) => d.status === "processing").length;
    if ($("#kb-live-banner")) {
      if (processingCount > 0 || isRunningCrawl) {
        $("#kb-live-banner").hidden = false;
        $("#kb-live-text").textContent = isRunningCrawl
          ? "กำลังสำรวจและดึงข้อมูลจากเว็บไซต์อัตโนมัติ..."
          : `กำลังสกัดข้อความและสร้างเวกเตอร์ค้นหา (${processingCount} เอกสาร)...`;
      } else {
        $("#kb-live-banner").hidden = true;
      }
    }

    if ((processingCount > 0 || isRunningCrawl) && !$("#kb-view").hidden) {
      kbPollTimer = setTimeout(loadKb, 2000);
    }
  } catch (err) {
    if ($("#kb-msg")) $("#kb-msg").textContent = err.message;
  }
}

function renderKbPager(panelEl, currentPage, totalItems, onPageChange) {
  if (!panelEl) return;
  let pager = panelEl.querySelector(".kb-pager");
  const totalPages = Math.max(1, Math.ceil(totalItems / KB_PAGE_SIZE));
  if (totalItems <= KB_PAGE_SIZE) {
    if (pager) pager.remove();
    return;
  }
  if (!pager) {
    pager = document.createElement("div");
    pager.className = "kb-pager";
    panelEl.appendChild(pager);
  }
  pager.replaceChildren();

  const prevBtn = document.createElement("button");
  prevBtn.type = "button";
  prevBtn.className = "btn-secondary";
  prevBtn.textContent = "‹ ก่อนหน้า";
  prevBtn.disabled = currentPage <= 1;
  prevBtn.addEventListener("click", () => onPageChange(currentPage - 1));

  const info = document.createElement("span");
  info.textContent = `หน้า ${currentPage} / ${totalPages} (ทั้งหมด ${totalItems} รายการ)`;

  const nextBtn = document.createElement("button");
  nextBtn.type = "button";
  nextBtn.className = "btn-secondary";
  nextBtn.textContent = "ถัดไป ›";
  nextBtn.disabled = currentPage >= totalPages;
  nextBtn.addEventListener("click", () => onPageChange(currentPage + 1));

  pager.append(prevBtn, info, nextBtn);
}

function renderKbTables() {
  const q = (($("#kb-search") && $("#kb-search").value) || "").trim().toLowerCase();
  const matched = kbDocsCache.filter((d) => {
    if (!q) return true;
    return (
      String(d.filename || "").toLowerCase().includes(q) ||
      String(d.source_url || "").toLowerCase().includes(q) ||
      String(d.note || "").toLowerCase().includes(q)
    );
  });

  const fileDocs = matched.filter((d) => d.kind !== "url");
  const webDocs = matched.filter((d) => d.kind === "url");

  if ($("#badge-files")) $("#badge-files").textContent = String(fileDocs.length);
  if ($("#badge-web")) $("#badge-web").textContent = String(webDocs.length);

  const maxFilePage = Math.max(1, Math.ceil(fileDocs.length / KB_PAGE_SIZE));
  if (kbPageFiles > maxFilePage) kbPageFiles = maxFilePage;
  const maxWebPage = Math.max(1, Math.ceil(webDocs.length / KB_PAGE_SIZE));
  if (kbPageWeb > maxWebPage) kbPageWeb = maxWebPage;

  const pagedFiles = fileDocs.slice((kbPageFiles - 1) * KB_PAGE_SIZE, kbPageFiles * KB_PAGE_SIZE);
  const pagedWeb = webDocs.slice((kbPageWeb - 1) * KB_PAGE_SIZE, kbPageWeb * KB_PAGE_SIZE);

  renderDocTable($("#kb-rows-files"), pagedFiles, "files");
  renderDocTable($("#kb-rows-web"), pagedWeb, "web");

  renderKbPager($("#kb-panel-files"), kbPageFiles, fileDocs.length, (p) => {
    kbPageFiles = p;
    renderKbTables();
  });
  renderKbPager($("#kb-panel-web"), kbPageWeb, webDocs.length, (p) => {
    kbPageWeb = p;
    renderKbTables();
  });
}

function renderDocTable(tbody, docs, modeType) {
  if (!tbody) return;
  tbody.replaceChildren();
  const canManage = canManageKbUser();

  if (!docs.length) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 7;
    td.className = "meta";
    td.style.textAlign = "center";
    td.style.padding = "20px";
    td.textContent = modeType === "web" ? "ยังไม่มีรายการข้อมูลจากเว็บไซต์" : "ยังไม่มีเอกสารในคลังความรู้";
    tr.appendChild(td);
    tbody.appendChild(tr);
    return;
  }

  for (const d of docs) {
    const tr = document.createElement("tr");

    // 1) ชื่อไฟล์ / ลิงก์ต้นฉบับ
    const tdName = document.createElement("td");
    tdName.className = "col-name";
    if (canManage && d.kind !== "url") {
      const a = document.createElement("a");
      a.href = `/web/knowledge/${d.id}/file`;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.className = "doc-title";
      a.textContent = d.filename;
      a.title = "คลิกเพื่อเปิดไฟล์ต้นฉบับ";
      tdName.appendChild(a);
    } else if (d.source_url) {
      const a = document.createElement("a");
      a.href = d.source_url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.className = "doc-title";
      a.textContent = d.filename;
      tdName.appendChild(a);
    } else {
      const span = document.createElement("div");
      span.className = "doc-title";
      span.textContent = d.filename;
      tdName.appendChild(span);
    }
    if (d.size_bytes) {
      const sub = document.createElement("div");
      sub.className = "meta";
      sub.textContent = fmtBytes(d.size_bytes) + (d.note ? ` · ${d.note}` : "");
      tdName.appendChild(sub);
    } else if (d.source_url) {
      const sub = document.createElement("div");
      sub.className = "meta";
      sub.textContent = d.source_url;
      tdName.appendChild(sub);
    }

    // 2) สถานะ / ความคืบหน้า
    const tdStatus = document.createElement("td");
    tdStatus.className = "col-status";
    if (d.status === "ready") {
      tdStatus.innerHTML = `<span class="kb-badge" style="background:#dcfce7;color:#166534">✓ พร้อมใช้งาน</span>`;
    } else if (d.status === "processing") {
      const pct = Number(d.progress?.percent || 10);
      const lbl = escapeHtml(d.progress?.label || "กำลังประมวลผล...");
      tdStatus.innerHTML = `
        <div style="font-size:12px;color:#1d4ed8;font-weight:600">${lbl}</div>
        <div style="height:6px;background:#e5e7eb;border-radius:999px;margin-top:4px;overflow:hidden">
          <div style="width:${pct}%;height:100%;background:#2563eb;transition:width 0.3s"></div>
        </div>
      `;
    } else {
      tdStatus.innerHTML = `<span class="kb-badge warn" style="background:#fee2e2;color:#991b1b">✕ ไม่สำเร็จ</span>`;
      if (d.error) {
        const errDiv = document.createElement("div");
        errDiv.className = "meta";
        errDiv.style.color = "#dc2626";
        errDiv.textContent = d.error;
        tdStatus.appendChild(errDiv);
      }
    }

    // 3) ข้อมูล / ตาราง (Chunks / Pages)
    const tdChunks = document.createElement("td");
    tdChunks.className = "col-chunks";
    if (canManage) {
      const lines = [];
      if (d.chunks) lines.push(`${d.chunks} ชิ้นข้อความ`);
      if (d.pages) lines.push(`${d.pages} หน้า${d.ocr_pages ? ` (OCR ${d.ocr_pages})` : ""}`);
      tdChunks.textContent = lines.join(" · ") || "-";
    } else {
      tdChunks.textContent = "-";
    }

    // 4) โมเดล & เวลาที่ใช้
    const tdModels = document.createElement("td");
    tdModels.className = "col-models";
    if (canManage) {
      const mParts = [];
      if (d.embedding_model) mParts.push(d.embedding_model);
      if (d.ocr_model) mParts.push(`OCR: ${d.ocr_model}`);
      if (d.total_ms) mParts.push(`${(d.total_ms / 1000).toFixed(1)}s`);
      tdModels.innerHTML = `<span class="meta">${escapeHtml(mParts.join(" · ") || "-")}</span>`;
    } else {
      tdModels.textContent = "-";
    }

    // 5) ผู้อัปโหลด
    const tdOwner = document.createElement("td");
    tdOwner.className = "col-owner meta";
    tdOwner.textContent = canManage ? d.owner || "system" : "-";

    // 6) วันที่
    const tdDate = document.createElement("td");
    tdDate.className = "col-date meta";
    tdDate.textContent = fmtDate(d.created_at);

    // 7) ปุ่มจัดการ (Inspect / ดาวน์โหลด / ลบ)
    const tdAct = document.createElement("td");
    tdAct.className = "col-act";
    const actBox = document.createElement("div");
    actBox.style.display = "inline-flex";
    actBox.style.gap = "4px";

    if (canManage && d.status === "ready") {
      const inspBtn = document.createElement("button");
      inspBtn.type = "button";
      inspBtn.className = "conn-gear-btn";
      inspBtn.title = "ตรวจสอบข้อความรายชิ้น (Chunks / SQL) และสุขภาพเอกสาร";
      inspBtn.textContent = "🔍";
      inspBtn.addEventListener("click", () => openInspectDocumentModal(d.id));
      actBox.appendChild(inspBtn);
    }

    if (d.can_delete) {
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "conn-gear-btn danger-hover";
      delBtn.title = "ลบเอกสารออกจากคลังความรู้";
      delBtn.textContent = "🗑";
      delBtn.disabled = d.status === "processing";
      delBtn.addEventListener("click", async () => {
        const ok = await uiConfirm(`ยืนยันการลบ "${d.filename}" ออกจากคลังความรู้?`, "ลบเอกสาร");
        if (!ok) return;
        try {
          await api("DELETE", `/knowledge/${d.id}`);
          await loadKb();
        } catch (err) {
          uiAlert(err.message, "ลบเอกสารไม่สำเร็จ");
        }
      });
      actBox.appendChild(delBtn);
    }

    tdAct.appendChild(actBox);
    tr.append(tdName, tdStatus, tdChunks, tdModels, tdOwner, tdDate, tdAct);
    tbody.appendChild(tr);
  }
}

function renderBlockedTable() {
  const tbody = $("#kb-rows-blocked");
  if (!tbody) return;
  tbody.replaceChildren();

  // ปรับหัวคอลัมน์ขวาสุดของตารางนี้ให้กว้างพอและจัดกึ่งกลางสวยงาม
  const actTh = document.querySelector(".kb-table-blocked th.col-act");
  if (actTh) {
    actTh.style.width = "150px";
    actTh.style.minWidth = "150px";
    actTh.style.textAlign = "center";
    actTh.style.whiteSpace = "nowrap";
  }

  const dlSvgIcon = `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink:0"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>`;

  for (const b of kbBlockedCache) {
    const tr = document.createElement("tr");
    const tdSrc = document.createElement("td");
    tdSrc.style.wordBreak = "break-all";
    tdSrc.innerHTML = `<a href="${escapeHtml(b.source_page || "#")}" target="_blank" rel="noopener noreferrer">${escapeHtml(b.source_page || "-")}</a>`;

    const tdPdf = document.createElement("td");
    tdPdf.className = "meta";
    tdPdf.style.wordBreak = "break-all";
    tdPdf.textContent = b.blocked_url || b.download_url || "-";

    const tdAct = document.createElement("td");
    tdAct.style.textAlign = "center";
    tdAct.style.verticalAlign = "middle";
    tdAct.style.whiteSpace = "nowrap";
    tdAct.style.width = "150px";

    const a = document.createElement("a");
    a.href = b.download_url || b.blocked_url || "#";
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    a.style.cssText =
      "display:inline-flex;align-items:center;justify-content:center;gap:6px;" +
      "padding:6px 12px;border-radius:8px;font-size:12.5px;font-weight:600;" +
      "white-space:nowrap;text-decoration:none;color:#1d4ed8;background:#eff6ff;" +
      "border:1px solid #bfdbfe;transition:all 0.15s ease;box-shadow:0 1px 2px rgba(0,0,0,0.04)";
    a.innerHTML = `${dlSvgIcon}<span>ดาวน์โหลด PDF</span>`;
    a.addEventListener("mouseenter", () => {
      a.style.background = "#dbeafe";
      a.style.borderColor = "#93c5fd";
    });
    a.addEventListener("mouseleave", () => {
      a.style.background = "#eff6ff";
      a.style.borderColor = "#bfdbfe";
    });
    tdAct.appendChild(a);

    tr.append(tdSrc, tdPdf, tdAct);
    tbody.appendChild(tr);
  }
}


async function openInspectDocumentModal(docId) {
  let modal = $("#modal-kb-inspect");
  if (!modal) {
    modal = document.createElement("div");
    modal.id = "modal-kb-inspect";
    modal.className = "modal-backdrop";
    modal.hidden = true;
    modal.innerHTML = `
      <div class="modal-dialog xl">
        <div class="modal-head">
          <span id="insp-title">🔍 ตรวจสอบชิ้นข้อความ (Chunks &amp; OCR Quality)</span>
          <button type="button" id="close-insp-modal" class="modal-close">✕</button>
        </div>
        <div id="insp-summary" class="inspect-summary-bar">กำลังโหลดข้อมูล...</div>
        <div id="insp-warnings" style="margin-top:8px"></div>
        <div id="insp-chunks" style="display:flex;flex-direction:column;gap:8px;margin-top:10px;max-height:58vh;overflow-y:auto"></div>
        <div class="modal-foot-between" style="margin-top:12px">
          <div id="insp-file-link"></div>
          <button type="button" id="ok-insp-modal" class="primary">ปิดหน้าต่าง</button>
        </div>
      </div>
    `;
    document.body.appendChild(modal);
    const hide = () => (modal.hidden = true);
    $("#close-insp-modal").addEventListener("click", hide);
    $("#ok-insp-modal").addEventListener("click", hide);
    modal.addEventListener("click", (e) => {
      if (e.target === modal) hide();
    });
  }

  $("#insp-summary").textContent = "กำลังโหลดข้อมูลเชิงลึก...";
  $("#insp-warnings").replaceChildren();
  $("#insp-chunks").replaceChildren();
  $("#insp-file-link").replaceChildren();
  modal.hidden = false;

  try {
    const info = await api("GET", `/knowledge/${docId}/inspect`);
    const doc = info.document || {};
    const q = info.quality || {};
    $("#insp-title").textContent = `🔍 ${doc.filename || "เอกสาร"}`;
    $("#insp-summary").innerHTML = `
      <span>📦 <strong>จำนวนชิ้นข้อความ:</strong> ${doc.chunks_count || 0} ชิ้น</span> ·
      <span>📝 <strong>ตัวอักษรรวม:</strong> ${(q.total_chars || 0).toLocaleString()} ตัว (เฉลี่ย ${q.avg_chunk_chars || 0}/ชิ้น)</span> ·
      <span>🔬 <strong>สัญญาณรบกวน:</strong> ${q.noise_percent || 0}%</span>
    `;

    if (Array.isArray(q.warnings) && q.warnings.length) {
      const warnBox = document.createElement("div");
      warnBox.className = "kb-banner warn-banner";
      warnBox.innerHTML = q.warnings.map((w) => `<div>⚠️ ${escapeHtml(w)}</div>`).join("");
      $("#insp-warnings").appendChild(warnBox);
    }

    if (doc.has_file) {
      const a = document.createElement("a");
      a.href = `/web/knowledge/${doc.id}/file`;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.className = "btn-secondary";
      a.style.textDecoration = "none";
      a.textContent = "📂 เปิดดูไฟล์ต้นฉบับ";
      $("#insp-file-link").appendChild(a);
    }

    const listWrap = $("#insp-chunks");
    for (const ch of info.chunks || []) {
      const card = document.createElement("div");
      card.className = "inspect-chunk-card";
      card.innerHTML = `
        <div class="inspect-chunk-head">
          <span>#${ch.index} ${ch.page ? `· หน้า/ส่วน: ${escapeHtml(ch.page)}` : ""}</span>
          <span>${ch.chars} ตัวอักษร</span>
        </div>
        <div class="inspect-chunk-body">${escapeHtml(ch.text)}</div>
      `;
      listWrap.appendChild(card);
    }
  } catch (err) {
    $("#insp-summary").textContent = `เกิดข้อผิดพลาด: ${err.message}`;
  }
}

/* =========================================================================
 * static/app.js — ส่วนที่ 4/5 (Part 4 of 5)
 * หน้า Settings: Dynamic Connections (Sprint 3 เพิ่ม/แก้/ทดสอบ/ลบได้ทุกตัวทั้ง 4 หมวด),
 * แท็บ Models / Embedding / OCR แบบ Dynamic Dropdowns และจัดการตาราง Excel/CSV + Data Dictionary
 * ========================================================================= */

// ---------------------------------------------------------------
// 12. การสลับแท็บ Settings และการจำกัดมุมมองสำหรับ Knowledge Editor
// ---------------------------------------------------------------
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

  if (tab === "connections" && isAdmin) {
    ensureAdminBrandingCard();
  } else if (tab === "users" && isAdmin) {
    ensureUsersExtraControls();
    guardSearchInputsAgainstAutofill();
    if ($("#users-search")) {
      $("#users-search").value = "";
      $("#users-search").readOnly = true;
    }
    loadUsers().catch((e) => {
      if ($("#st-msg")) $("#st-msg").textContent = e.message;
    });
  } else if (tab === "qalog") {
    loadSettingsQaLogPanel();
  }
}

async function openSettings(initialTab = null) {
  if (!canManageKbUser()) return;
  switchMainView("settings");
  if ($("#st-msg")) $("#st-msg").textContent = "";
  if ($("#st-ok")) $("#st-ok").hidden = true;

  applySettingsRoleVisibility();
  const defaultTab = initialTab || (isAdminUser() ? "connections" : "qalog");
  setSettingsTab(defaultTab);

  try {
    const s = await api("GET", "/settings");
    if (s && s.editor_limited) {
      settingsCache = s;
      await renderTablesSettings(s.tables || []);
      loadSettingsQaLogPanel().catch(() => {});
    } else {
      populateSettingsForm(s);
      if (isAdminUser()) {
        loadUsers().catch(() => {});
      }
    }
  } catch (err) {
    if ($("#st-msg")) $("#st-msg").textContent = err.message;
  }
}

// ---------------------------------------------------------------
// 13. แท็บ Connections (Sprint 3: Dynamic Connections เพิ่ม/แก้ไข/ทดสอบ/ลบได้ทุกตัว)
// ---------------------------------------------------------------
function ensureConnNameInputInModal() {
  const form = $("#form-conn");
  const urlRow = $("#conn-url-row");
  if (!form || !urlRow || $("#conn-name-row")) return;

  const div = document.createElement("div");
  div.id = "conn-name-row";
  div.className = "st-row";
  div.innerHTML = `
    <label for="conn-name">ชื่อแสดงผลของผู้ให้บริการ (Provider Name)</label>
    <input id="conn-name" type="text" maxlength="80" placeholder="เช่น Internal vLLM Server หรือ OpenAI API">
  `;
  urlRow.insertAdjacentElement("beforebegin", div);
}

function openConnectionModal(connObj = null, defaultCategory = "llm") {
  ensureConnNameInputInModal();
  const modal = $("#modal-conn");
  if (!modal) return;

  const isCreate = !connObj || !connObj.id;
  const cat = (connObj?.category || defaultCategory || "llm").toLowerCase();

  $("#conn-id").value = isCreate ? "" : connObj.id;
  $("#conn-category").value = cat;

  const catLabels = {
    llm: "LLM Gateway",
    embedding: "Embedding Gateway",
    web_search: "Web Search API",
    data_api: "Open Data API",
  };
  $("#modal-conn-title").textContent = isCreate
    ? `+ เพิ่มการเชื่อมต่อใหม่ (${catLabels[cat] || cat})`
    : `⚙️ ตั้งค่าการเชื่อมต่อ: ${connObj.name}`;

  if ($("#conn-name")) {
    $("#conn-name").value = isCreate ? "" : connObj.name || "";
    $("#conn-name").required = isCreate;
  }

  $("#conn-url").value = isCreate ? "" : connObj.url || "";
  const isLocalNoUrl = Boolean(!isCreate && connObj.no_key_needed);
  $("#conn-url-row").hidden = isLocalNoUrl;
  $("#conn-url").required = !isLocalNoUrl;

  const needModel = cat === "llm" || cat === "embedding";
  if ($("#conn-model-row")) {
    $("#conn-model-row").hidden = !needModel;
    $("#conn-model").value = isCreate ? "" : connObj.default_model || "";
  }

  const isDataApi = cat === "data_api";
  if ($("#conn-header-row")) {
    $("#conn-header-row").hidden = !isDataApi;
    $("#conn-auth-header").value = isCreate ? "api-key" : connObj.auth_header || "api-key";
  }
  if ($("#conn-resource-row")) {
    $("#conn-resource-row").hidden = !isDataApi;
    $("#conn-resource-id").value = isCreate ? "" : connObj.resource_id || "";
  }

  if ($("#conn-key-row")) {
    $("#conn-key-row").hidden = isLocalNoUrl;
  }
  if ($("#conn-key")) {
    $("#conn-key").type = "password";
    $("#conn-key").value = "";
    $("#conn-key").placeholder =
      !isCreate && connObj.has_key
        ? `ตั้งค่าคีย์ไว้แล้ว (${connObj.masked_key || "••••••••"}) — เว้นว่างหากใช้คีย์เดิม`
        : "ระบุ API Key / Bearer Token (ถ้ามี)";
  }

  if ($("#conn-api-type")) {
    $("#conn-api-type").textContent = isCreate ? catLabels[cat] || "API Gateway" : connObj.api_type || cat;
  }
  if ($("#modal-conn-test-res")) {
    $("#modal-conn-test-res").hidden = true;
    $("#modal-conn-test-res").textContent = "";
  }
  modal.hidden = false;
}

function renderConnectionsPanel(s) {
  const wrap = $("#conn-list");
  if (!wrap) return;
  wrap.replaceChildren();

  const rawConns = s.connections || [];
  const activeLlm = String(s.llm_provider || "").toLowerCase();
  const activeEmb = String(s.embedding_provider || "").toLowerCase();

  const sections = [
    {
      cat: "llm",
      title: "🤖 1. โมเดลภาษาหลัก (LLM Providers)",
      sub: "เพิ่ม แก้ไข หรือลบผู้ให้บริการ LLM ได้อิสระ (ตัวที่ตั้งเป็น Active จะมีป้ายกำกับ)",
      items: rawConns.filter((c) => !c.category || c.category === "llm"),
    },
    {
      cat: "embedding",
      title: "🧬 2. โมเดลสร้างเวกเตอร์ค้นหา (Embedding Providers)",
      sub: "ใช้แปลงเอกสารเป็นเวกเตอร์ลงฐานข้อมูล ChromaDB",
      items: rawConns.filter((c) => c.category === "embedding"),
    },
    {
      cat: "web_search",
      title: "🌐 3. ระบบค้นหาเว็บไซต์ภายนอก (Web Search & Crawling API)",
      sub: "ใช้เมื่อ Admin หรือ Knowledge Editor สั่งค้นหาข้อมูลล่าสุดจากอินเทอร์เน็ต",
      items: rawConns.filter((c) => c.category === "web_search"),
    },
    {
      cat: "data_api",
      title: "🏛️ 4. API ข้อมูลเปิดภาครัฐและข้อมูลภายนอก (Open Data / CKAN API)",
      sub: "เชื่อมต่อศูนย์กลางข้อมูลเปิดภาครัฐ (data.go.th) หรือ REST API ภายในหน่วยงาน",
      items: rawConns.filter((c) => c.category === "data_api"),
    },
  ];

  const createConnRow = (c) => {
    const row = document.createElement("div");
    row.className = "conn-row";

    const cid = String(c.id || "").toLowerCase();
    const baseCid = cid.startsWith("emb_") ? cid.slice(4) : cid;
    const isActive =
      (c.category === "llm" && cid === activeLlm) ||
      (c.category === "embedding" && (cid === activeEmb || baseCid === activeEmb));

    const left = document.createElement("div");
    const keyBadge = c.no_key_needed
      ? `<span class="kb-badge" style="background:#dcfce7;color:#166534">Local (ไม่ต้องใช้คีย์)</span>`
      : c.has_key
      ? `<span class="kb-badge" style="background:#dcfce7;color:#166534">✓ ตั้งค่า API Key แล้ว</span>`
      : `<span class="kb-badge warn">ยังไม่ใส่ API Key</span>`;
    const activeBadge = isActive
      ? ` <span class="kb-badge" style="background:#dbeafe;color:#1e40af">★ Active ใช้งานอยู่</span>`
      : "";
    const modelNote = c.default_model ? ` · โมเดลค่าเริ่มต้น: <code>${escapeHtml(c.default_model)}</code>` : "";

    left.innerHTML = `
      <div class="conn-url"><strong>${escapeHtml(c.name)}</strong> ${keyBadge}${activeBadge}</div>
      <div class="conn-meta">${escapeHtml(c.url || "-")} · ${escapeHtml(c.api_type || "")}${modelNote}</div>
    `;

    const rightBox = document.createElement("div");
    rightBox.className = "conn-actions-box";

    const testBtn = document.createElement("button");
    testBtn.type = "button";
    testBtn.className = "conn-gear-btn";
    testBtn.title = "ทดสอบการเชื่อมต่อนี้ทันที";
    testBtn.textContent = "⚡";
    testBtn.addEventListener("click", async () => {
      const orig = testBtn.textContent;
      testBtn.disabled = true;
      testBtn.textContent = "⏳";
      try {
        const res = await api("POST", "/settings/connections/test", {
          conn_id: c.id,
          category: c.category || "llm",
          url: c.url || "",
          model: c.default_model || "",
          auth_header: c.auth_header || "",
          resource_id: c.resource_id || "",
        });
        await uiAlert(`เชื่อมต่อสำเร็จ (${res.ms} ms)\n${res.detail || res.model || ""}`, `✓ ${c.name}`);
      } catch (err) {
        uiAlert(err.message, `✕ ทดสอบ ${c.name} ไม่ผ่าน`);
      } finally {
        testBtn.disabled = false;
        testBtn.textContent = orig;
      }
    });

    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "conn-gear-btn";
    editBtn.title = `แก้ไขตั้งค่า ${c.name}`;
    editBtn.textContent = "⚙️";
    editBtn.addEventListener("click", () => openConnectionModal(c, c.category));

    rightBox.append(testBtn, editBtn);

    if (c.can_delete !== false) {
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "conn-gear-btn danger-hover";
      delBtn.title = isActive ? "สลับ Active Provider ในแท็บ Models ก่อนจึงจะลบได้" : `ลบ ${c.name}`;
      delBtn.textContent = "🗑";
      delBtn.addEventListener("click", async () => {
        if (isActive) {
          uiAlert(
            `ไม่สามารถลบ "${c.name}" ได้ในขณะนี้ เนื่องจากกำลังถูกตั้งเป็นตัวหลัก (Active Provider) อยู่\nกรุณาไปที่แท็บ Models เพื่อสลับไปใช้ผู้ให้บริการตัวอื่นแล้วกดบันทึกก่อนลบครับ`,
            "กำลังใช้งานอยู่"
          );
          return;
        }
        const ok = await uiConfirm(`ต้องการลบการเชื่อมต่อ "${c.name}" ออกจากฐานข้อมูลใช่หรือไม่?`, "ยืนยันการลบการเชื่อมต่อ");
        if (!ok) return;
        try {
          const updated = await api("DELETE", `/settings/connections/${encodeURIComponent(c.id)}`);
          populateSettingsForm(updated);
        } catch (err) {
          uiAlert(err.message, "ไม่สามารถลบการเชื่อมต่อได้");
        }
      });
      rightBox.appendChild(delBtn);
    }

    row.append(left, rightBox);
    return row;
  };

  for (const sec of sections) {
    const secWrap = document.createElement("div");
    secWrap.className = "conn-cat-section";

    const head = document.createElement("div");
    head.className = "conn-cat-head";
    head.innerHTML = `
      <div>
        <div class="conn-cat-title">${sec.title}</div>
        <div class="meta">${sec.sub}</div>
      </div>
    `;
    const addBtn = document.createElement("button");
    addBtn.type = "button";
    addBtn.className = "btn-secondary";
    addBtn.style.fontSize = "12.5px";
    addBtn.textContent = "+ เพิ่มรายการใหม่";
    addBtn.addEventListener("click", () => openConnectionModal(null, sec.cat));
    head.appendChild(addBtn);
    secWrap.appendChild(head);

    if (!sec.items.length) {
      const emp = document.createElement("div");
      emp.className = "meta";
      emp.style.padding = "8px 0";
      emp.textContent = "ยังไม่มีรายการเชื่อมต่อในหมวดนี้ กด '+ เพิ่มรายการใหม่' เพื่อเพิ่มได้ทันที";
      secWrap.appendChild(emp);
    } else {
      for (const item of sec.items) {
        secWrap.appendChild(createConnRow(item));
      }
    }
    wrap.appendChild(secWrap);
  }
}

// ---------------------------------------------------------------
// 14. แท็บ Models / Embedding / OCR (Dynamic Dropdowns + Rebuild + Data Dictionary)
// ---------------------------------------------------------------
function ensureDynamicModelBoxes() {
  const llmRow = $("#st-llm-provider")?.closest(".st-row");
  if (llmRow && !$("#st-dyn-llm-box")) {
    const div = document.createElement("div");
    div.id = "st-dyn-llm-box";
    div.className = "st-row";
    div.hidden = true;
    div.innerHTML = `
      <label for="st-dynamic-llm-model">ชื่อโมเดลบน Gateway ที่เลือก (Model ID)</label>
      <input id="st-dynamic-llm-model" type="text" placeholder="เช่น Qwen/Qwen2.5-32B-Instruct หรือ gpt-4o-mini">
    `;
    llmRow.insertAdjacentElement("afterend", div);
  }

  const embRow = $("#st-emb-provider")?.closest(".st-row");
  if (embRow && !$("#st-dyn-emb-box")) {
    const div = document.createElement("div");
    div.id = "st-dyn-emb-box";
    div.className = "st-row";
    div.hidden = true;
    div.innerHTML = `
      <label for="st-dynamic-emb-model">ชื่อโมเดล Embedding บน Gateway ที่เลือก</label>
      <input id="st-dynamic-emb-model" type="text" placeholder="เช่น bge-m3 หรือ text-embedding-3-small">
    `;
    embRow.insertAdjacentElement("afterend", div);
  }
}

function getRecommendedEmbeddingPreset() {
  const embProv = ($("#st-emb-provider")?.value || "huggingface").toLowerCase();
  const modelMap = {
    huggingface: $("#st-hf-emb")?.value || "",
    matcha: $("#st-matcha-emb")?.value || "",
    openrouter: $("#st-openrouter-emb")?.value || "",
    gemini: $("#st-gemini-emb")?.value || "",
    custom: $("#st-custom-emb")?.value || "",
  };
  const m = (modelMap[embProv] ?? ($("#st-dynamic-emb-model")?.value || "")).trim().toLowerCase();

  if (m.includes("minilm") || (embProv === "huggingface" && !m.includes("bge") && !m.includes("e5-large"))) {
    return {
      size: 500,
      overlap: 60,
      topK: 5,
      dist: 0.67,
      reason: "MiniLM (Context สั้น ~128–256 tokens) เหมาะกับ Chunk กระชับ 500 ตัวอักษร เพื่อความแม่นยำสูงสุด",
    };
  }
  if (m.includes("qwen3") || m.includes("qwen")) {
    return {
      size: 1000,
      overlap: 150,
      topK: 5,
      dist: 0.70,
      reason: "Qwen3-Embedding รองรับ Context ยาวและภาษาไทยดีเยี่ยม แนะนำ Chunk 1,000 / Overlap 150 / Max Dist 0.70",
    };
  }
  if (m.includes("bge-m3") || m.includes("bge")) {
    return {
      size: 1000,
      overlap: 150,
      topK: 5,
      dist: 0.68,
      reason: "BGE-M3 รองรับสูงสุด 8,192 tokens แนะนำ Chunk 1,000 / Overlap 150 เพื่อเก็บตารางและย่อหน้าได้ครบ",
    };
  }
  if (m.includes("text-embedding-3") || embProv === "openrouter") {
    return {
      size: 900,
      overlap: 120,
      topK: 5,
      dist: 0.72,
      reason: "OpenAI text-embedding-3 รองรับ 8,191 tokens แนะนำ Chunk 900 / Overlap 120 / Max Dist 0.72",
    };
  }
  if (embProv === "gemini" || m.includes("gemini")) {
    return {
      size: 900,
      overlap: 120,
      topK: 5,
      dist: 0.70,
      reason: "Gemini Embedding รองรับ 2,048 tokens แนะนำ Chunk 900 / Overlap 120 / Max Dist 0.70",
    };
  }
  return {
    size: 800,
    overlap: 100,
    topK: 5,
    dist: 0.70,
    reason: "โมเดล Embedding ทั่วไป แนะนำ Chunk 800 / Overlap 100 / Top-K 5",
  };
}

function updateEmbeddingPresetHintUI(autoApplyValues = false) {
  const preset = getRecommendedEmbeddingPreset();
  const presetBtn = $("#st-preset-btn");
  if (presetBtn) {
    presetBtn.textContent = `ใช้ค่าแนะนำ (${preset.size} / ${preset.overlap} / ${preset.topK})`;
    presetBtn.title = `${preset.reason} (คลิกเพื่อเติมค่าลงช่องด้านล่างทันที)`;
  }

  // สร้างแถบคำแนะนำใต้ช่อง Chunk Size อัตโนมัติ
  const row3 = $("#st-chunk-size")?.closest(".st-row-3");
  if (row3) {
    let hintEl = $("#st-emb-preset-hint");
    if (!hintEl) {
      hintEl = document.createElement("div");
      hintEl.id = "st-emb-preset-hint";
      hintEl.style.fontSize = "12px";
      hintEl.style.padding = "6px 10px";
      hintEl.style.marginTop = "6px";
      hintEl.style.borderRadius = "7px";
      // hintEl.style.background = "#eff6ff";
      // hintEl.style.border = "1px solid #bfdbfe";
      // hintEl.style.color = "#1e40af";
      hintEl.style.background = "#dcfce7";
      hintEl.style.border = "1.5px solid #4ade80";
      hintEl.style.color = "#15803d";
      hintEl.style.fontWeight = "700";

      row3.insertAdjacentElement("afterend", hintEl);
    }
    hintEl.innerHTML = `💡 <strong>คำแนะนำสำหรับโมเดลนี้:</strong> ${escapeHtml(preset.reason)} (Max Distance แนะนำ: <strong>${preset.dist.toFixed(2)}</strong>)`;
  }

  if (autoApplyValues) {
    if ($("#st-chunk-size")) $("#st-chunk-size").value = preset.size;
    if ($("#st-chunk-overlap")) $("#st-chunk-overlap").value = preset.overlap;
    if ($("#st-top-k")) $("#st-top-k").value = preset.topK;
    if ($("#st-max-dist")) $("#st-max-dist").value = preset.dist;
  }

  // เช็กว่าเปลี่ยนโมเดล Embedding หรือขนาด Chunk ต่างจากดัชนีเดิมหรือไม่ เพื่อเตือนให้กดบันทึก + Rebuild
  if (settingsCache && $("#st-rebuild-warn") && isAdminUser()) {
    const curProv = ($("#st-emb-provider")?.value || "").toLowerCase();
    const curModelMap = {
      huggingface: $("#st-hf-emb")?.value || "",
      matcha: $("#st-matcha-emb")?.value || "",
      openrouter: $("#st-openrouter-emb")?.value || "",
      gemini: $("#st-gemini-emb")?.value || "",
      custom: $("#st-custom-emb")?.value || "",
    };
    const curModel = (curModelMap[curProv] ?? ($("#st-dynamic-emb-model")?.value || "")).trim();
    const curTag = `${curProv}:${curModel}`;
    const savedTag = String(settingsCache.active_embedding_id || "");
    const changed =
      Boolean(settingsCache.needs_rebuild) ||
      (savedTag && curTag.toLowerCase() !== savedTag.toLowerCase()) ||
      Number($("#st-chunk-size")?.value || 0) !== Number(settingsCache.chunk_size || 0) ||
      Number($("#st-chunk-overlap")?.value || 0) !== Number(settingsCache.chunk_overlap || 0);
    $("#st-rebuild-warn").hidden = !changed;
  }
}

function toggleProviderBoxes() {
  ensureDynamicModelBoxes();
  const llmSel = $("#st-llm-provider");
  const embSel = $("#st-emb-provider");
  const ocrSel = $("#st-ocr-provider");
  if (!llmSel || !embSel || !ocrSel) return;

  const llmProv = llmSel.value;
  const builtinLlms = ["matcha", "openrouter", "groq", "gemini", "custom"];
  $$("[data-llm-box]").forEach((el) => {
    el.hidden = el.dataset.llmBox !== llmProv;
  });
  if ($("#st-dyn-llm-box")) {
    const isDynLlm = Boolean(llmProv && !builtinLlms.includes(llmProv));
    $("#st-dyn-llm-box").hidden = !isDynLlm;
    if (isDynLlm && settingsCache?.llm_provider_options) {
      const opt = settingsCache.llm_provider_options.find((o) => o.id === llmProv);
      if (opt && opt.default_model && !$("#st-dynamic-llm-model").value) {
        $("#st-dynamic-llm-model").value = opt.default_model;
      }
    }
  }

  const embProv = embSel.value;
  const builtinEmbs = ["huggingface", "matcha", "openrouter", "gemini", "custom"];
  $$("[data-emb-box]").forEach((el) => {
    el.hidden = el.dataset.embBox !== embProv;
  });
  if ($("#st-dyn-emb-box")) {
    const isDynEmb = Boolean(embProv && !builtinEmbs.includes(embProv));
    $("#st-dyn-emb-box").hidden = !isDynEmb;
    if (isDynEmb && settingsCache?.embedding_provider_options) {
      const opt = settingsCache.embedding_provider_options.find((o) => o.id === embProv);
      if (opt && opt.default_model && !$("#st-dynamic-emb-model").value) {
        $("#st-dynamic-emb-model").value = opt.default_model;
      }
    }
  }

  const ocrProv = ocrSel.value;
  $$("[data-ocr-box]").forEach((el) => {
    el.hidden = el.dataset.ocrBox !== ocrProv;
  });

  if ($("#st-hybrid-alpha-box") && $("#st-search-mode")) {
    $("#st-hybrid-alpha-box").hidden = $("#st-search-mode").value !== "hybrid";
  }

  updateEmbeddingPresetHintUI(false);
}


function fillSelectOptions(selectEl, items, currentValue) {
  if (!selectEl) return;
  selectEl.replaceChildren();
  const list = Array.isArray(items) && items.length ? [...items] : currentValue ? [currentValue] : [];
  if (currentValue && !list.includes(currentValue)) list.unshift(currentValue);
  for (const val of list) {
    const opt = document.createElement("option");
    opt.value = val;
    opt.textContent = val;
    selectEl.appendChild(opt);
  }
  if (currentValue) selectEl.value = currentValue;
}

function populateSettingsForm(s) {
  if (!s) return;
  settingsCache = s;
  ensureDynamicModelBoxes();

  if (Array.isArray(s.llm_provider_options) && s.llm_provider_options.length > 0 && $("#st-llm-provider")) {
    const llmSel = $("#st-llm-provider");
    llmSel.replaceChildren();
    for (const opt of s.llm_provider_options) {
      const o = document.createElement("option");
      o.value = opt.id;
      o.textContent = opt.label;
      llmSel.appendChild(o);
    }
    if (!s.llm_provider_options.some((x) => x.id === s.llm_provider) && s.llm_provider) {
      const fallback = document.createElement("option");
      fallback.value = s.llm_provider;
      fallback.textContent = `${s.llm_provider} (ไม่อยู่ในรายการเชื่อมต่อ)`;
      llmSel.appendChild(fallback);
    }
  }

  if (Array.isArray(s.embedding_provider_options) && s.embedding_provider_options.length > 0 && $("#st-emb-provider")) {
    const embSel = $("#st-emb-provider");
    embSel.replaceChildren();
    for (const opt of s.embedding_provider_options) {
      const o = document.createElement("option");
      o.value = opt.id;
      o.textContent = opt.label;
      embSel.appendChild(o);
    }
    if (!s.embedding_provider_options.some((x) => x.id === s.embedding_provider) && s.embedding_provider) {
      const fallback = document.createElement("option");
      fallback.value = s.embedding_provider;
      fallback.textContent = `${s.embedding_provider} (ไม่อยู่ในรายการเชื่อมต่อ)`;
      embSel.appendChild(fallback);
    }
  }

  const mm = s.matcha_models || {};
  fillSelectOptions($("#st-matcha-model"), mm.llm, s.matcha_model);
  fillSelectOptions($("#st-matcha-emb"), mm.embedding, s.matcha_embedding_model);
  fillSelectOptions($("#st-ocr-model"), mm.ocr, s.ocr_vision_model);

  if ($("#st-llm-provider")) $("#st-llm-provider").value = s.llm_provider || "groq";
  if ($("#st-openrouter-model")) $("#st-openrouter-model").value = s.openrouter_model || "";
  if ($("#st-groq-model")) $("#st-groq-model").value = s.groq_model || "";
  if ($("#st-gemini-model")) $("#st-gemini-model").value = s.gemini_model || "";
  if ($("#st-custom-url")) $("#st-custom-url").value = s.custom_base_url || "";
  if ($("#st-custom-model")) $("#st-custom-model").value = s.custom_model || "";
  if ($("#st-dynamic-llm-model")) $("#st-dynamic-llm-model").value = s.dynamic_llm_model || "";
  if ($("#st-temperature")) $("#st-temperature").value = s.temperature ?? 0.1;

  if ($("#st-emb-provider")) $("#st-emb-provider").value = s.embedding_provider || "huggingface";
  if ($("#st-hf-emb")) $("#st-hf-emb").value = s.hf_embedding_model || "";
  if ($("#st-openrouter-emb")) $("#st-openrouter-emb").value = s.openrouter_embedding_model || "";
  if ($("#st-gemini-emb")) $("#st-gemini-emb").value = s.gemini_embedding_model || "";
  if ($("#st-custom-emb")) $("#st-custom-emb").value = s.custom_embedding_model || "";
  if ($("#st-dynamic-emb-model")) $("#st-dynamic-emb-model").value = s.dynamic_embedding_model || "";

  if ($("#st-chunk-size")) $("#st-chunk-size").value = s.chunk_size ?? 500;
  if ($("#st-chunk-overlap")) $("#st-chunk-overlap").value = s.chunk_overlap ?? 50;
  if ($("#st-top-k")) $("#st-top-k").value = s.top_k ?? 4;
  if ($("#st-max-dist")) $("#st-max-dist").value = s.kb_max_distance ?? 0.67;
  if ($("#st-search-mode")) $("#st-search-mode").value = s.search_mode || "hybrid";
  if ($("#st-hybrid-alpha")) $("#st-hybrid-alpha").value = s.hybrid_alpha ?? 0.65;

  if ($("#st-ocr-provider")) $("#st-ocr-provider").value = s.ocr_provider || "openthai";
  if ($("#st-search-domains")) $("#st-search-domains").value = s.search_allowed_domains || "";
  if ($("#st-crawl-domains")) $("#st-crawl-domains").value = (s.crawl_domains || []).join(", ");

  if ($("#st-rebuild-warn")) $("#st-rebuild-warn").hidden = !s.needs_rebuild;
  if ($("#chk-allow-signup") && typeof s.allow_registration === "boolean") {
    $("#chk-allow-signup").checked = s.allow_registration;
  }
  if ($("#chk-kb-admin-only") && typeof s.kb_admin_only === "boolean") {
    $("#chk-kb-admin-only").checked = s.kb_admin_only;
  }

  populateSmtpSettingsFields(s);
  toggleProviderBoxes();
  renderConnectionsPanel(s);
  ensureAdminBrandingCard();
  renderTablesSettings(s.tables || []);
}

function collectSettingsPayload() {
  const crawlDomains = ($("#st-crawl-domains")?.value || "")
    .split(",")
    .map((d) => d.trim())
    .filter(Boolean);

  return {
    llm_provider: $("#st-llm-provider")?.value || "groq",
    matcha_model: $("#st-matcha-model")?.value || "gpt-4o-mini",
    openrouter_model: ($("#st-openrouter-model")?.value || "openai/gpt-4o-mini").trim(),
    groq_model: ($("#st-groq-model")?.value || "openai/gpt-oss-20b").trim(),
    gemini_model: ($("#st-gemini-model")?.value || "gemini-2.5-flash").trim(),
    custom_base_url: ($("#st-custom-url")?.value || "http://localhost:11434/v1").trim(),
    custom_model: ($("#st-custom-model")?.value || "gpt-4o-mini").trim(),
    dynamic_llm_model: ($("#st-dynamic-llm-model")?.value || "").trim(),
    temperature: Number($("#st-temperature")?.value ?? 0.1),
    embedding_provider: $("#st-emb-provider")?.value || "huggingface",
    hf_embedding_model: ($("#st-hf-emb")?.value || "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2").trim(),
    matcha_embedding_model: $("#st-matcha-emb")?.value || "Qwen3-Embedding-4B",
    openrouter_embedding_model: ($("#st-openrouter-emb")?.value || "openai/text-embedding-3-small").trim(),
    gemini_embedding_model: ($("#st-gemini-emb")?.value || "models/gemini-embedding-001").trim(),
    custom_embedding_model: ($("#st-custom-emb")?.value || "bge-m3").trim(),
    dynamic_embedding_model: ($("#st-dynamic-emb-model")?.value || "").trim(),
    chunk_size: Number($("#st-chunk-size")?.value || 500),
    chunk_overlap: Number($("#st-chunk-overlap")?.value || 50),
    top_k: Number($("#st-top-k")?.value || 4),
    kb_max_distance: Number($("#st-max-dist")?.value || 0.67),
    search_mode: $("#st-search-mode")?.value || "hybrid",
    hybrid_alpha: Number($("#st-hybrid-alpha")?.value ?? 0.65),
    ocr_provider: $("#st-ocr-provider")?.value || "openthai",
    ocr_vision_model: $("#st-ocr-model")?.value || "ict-vllm/typhoon-ocr-1-5",
    search_allowed_domains: ($("#st-search-domains")?.value || "").trim(),
    crawl_domains: crawlDomains,
  };
}

// ---------------------------------------------------------------
// 15. จัดการคอลัมน์ตาราง SQL & Data Dictionary (รองรับทั้ง Admin และ Knowledge Editor)
// ---------------------------------------------------------------
async function renderTablesSettings(tables) {
  const box = $("#st-tables-list");
  if (!box) return;
  box.replaceChildren();

  if (!Array.isArray(tables) || !tables.length) {
    box.innerHTML = `<div class="meta">ยังไม่มีตารางข้อมูล Excel / CSV ในคลังความรู้</div>`;
    return;
  }

  let allDescs = {};
  try {
    allDescs = await api("GET", "/settings/table-descriptions");
  } catch (_) {}

  for (const t of tables) {
    const tName = t.table_name || t.name || "";
    const rawCols = Array.isArray(t.columns) ? t.columns : [];
    const narrRaw = Array.isArray(t.narrative_columns)
      ? t.narrative_columns
      : Array.isArray(t.narrative)
      ? t.narrative
      : [];
    const tDescs = allDescs[tName] || {};

    const normalizedCols = rawCols
      .map((c, idx) => {
        if (c && typeof c === "object") {
          const cName = String(c.name ?? c.col_name ?? c.column ?? "").trim();
          const cType = String(c.type ?? c.dtype ?? "TEXT").trim().toUpperCase();
          const isNarr = Boolean(c.narrative) || narrRaw.includes(cName) || narrRaw.includes(idx);
          return { name: cName, type: cType, isNarr };
        }
        const cName = String(c ?? "").trim();
        const isNarr = narrRaw.includes(cName) || narrRaw.includes(idx);
        return { name: cName, type: "TEXT", isNarr };
      })
      .filter((c) => c.name && !c.name.startsWith("_"));

    const rowCnt = Number(t.rows ?? t.row_count ?? 0);
    const sheetNote = t.sheet || t.label ? ` (${t.sheet || t.label})` : "";

    const card = document.createElement("div");
    card.className = "conn-card";
    card.style.marginBottom = "14px";
    card.style.padding = "16px 18px";

    const titleDiv = document.createElement("div");
    titleDiv.style.fontWeight = "600";
    titleDiv.style.fontSize = "14px";
    titleDiv.style.color = "#111827";
    titleDiv.textContent = `${t.filename || tName}${sheetNote} — ${rowCnt.toLocaleString()} แถว [ตาราง ${tName}]`;

    const subHint = document.createElement("div");
    subHint.style.fontSize = "12.5px";
    subHint.style.fontWeight = "600";
    subHint.style.color = "#dc2626";
    subHint.style.margin = "8px 0 10px";
    subHint.textContent = "เลือกคอลัมน์ที่เป็นข้อความยาว เพื่อนำมาหั่นทำเวกเตอร์ค้นหาความหมาย:";

    // แคปซูล Checkbox แบนเรียวบรรทัดเดียว (white-space: nowrap) เหมือนภาพต้นฉบับ
    const pillWrap = document.createElement("div");
    pillWrap.style.display = "flex";
    pillWrap.style.flexWrap = "wrap";
    pillWrap.style.gap = "7px";

    const chkRefs = [];
    for (const col of normalizedCols) {
      const lbl = document.createElement("label");
      lbl.style.display = "inline-flex";
      lbl.style.alignItems = "center";
      lbl.style.gap = "6px";
      lbl.style.padding = "4px 10px";
      lbl.style.borderRadius = "8px";
      lbl.style.border = "1px solid #d1d5db";
      lbl.style.background = "#ffffff";
      lbl.style.fontSize = "12.5px";
      lbl.style.whiteSpace = "nowrap";
      lbl.style.cursor = "pointer";

      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.checked = col.isNarr;
      chk.style.width = "14px";
      chk.style.height = "14px";
      chk.style.margin = "0";
      chk.style.flexShrink = "0";
      chkRefs.push({ colName: col.name, chk });

      const txt = document.createElement("span");
      txt.textContent = `${col.name} (${col.type})`;
      lbl.append(chk, txt);
      pillWrap.appendChild(lbl);
    }

    // กล่องพับ <details> แบบ Grid 3 คอลัมน์ เหมือนในกรอบสีแดงของภาพแรกเป๊ะ
    const setCountInit = normalizedCols.filter((c) => (tDescs[c.name] || "").trim()).length;
    const detailsEl = document.createElement("details");
    detailsEl.style.marginTop = "12px";
    detailsEl.style.border = "1px solid #e2e8f0";
    detailsEl.style.borderRadius = "8px";
    detailsEl.style.background = "#ffffff";

    const summaryEl = document.createElement("summary");
    summaryEl.style.padding = "9px 14px";
    summaryEl.style.cursor = "pointer";
    summaryEl.style.fontSize = "13px";
    summaryEl.style.fontWeight = "600";
    summaryEl.style.color = "#1d4ed8";
    const updateSummaryText = (cnt) => {
      summaryEl.textContent =
        cnt > 0
          ? `📖 กำหนดคำอธิบายความหมายคอลัมน์ (ตั้งค่าแล้ว ${cnt} คอลัมน์)`
          : `📖 กำหนดคำอธิบายความหมายคอลัมน์ (Data Dictionary — แก้ปัญหาชื่อคอลัมน์กำกวม)`;
    };
    updateSummaryText(setCountInit);
    detailsEl.appendChild(summaryEl);

    const dictBody = document.createElement("div");
    dictBody.style.padding = "10px 14px 14px";
    dictBody.style.borderTop = "1px solid #f1f5f9";

    const dictHint = document.createElement("div");
    dictHint.className = "meta";
    dictHint.style.marginBottom = "10px";
    dictHint.textContent =
      "พิมพ์คำอธิบายเฉพาะคอลัมน์ที่ชวนสับสน (เช่น Channel = ช่องทางรับแจ้ง 1212, Conversation Channel = ช่องทางโซเชียลที่ใช้แชท) มีผลทันทีโดยไม่ต้องสร้างเวกเตอร์ใหม่";
    dictBody.appendChild(dictHint);

    // ตาราง Grid 3 คอลัมน์ (ย่อเป็น 2 หรือ 1 อัตโนมัติเมื่อจอแคบ)
    const grid3 = document.createElement("div");
    grid3.style.display = "grid";
    grid3.style.gridTemplateColumns = "repeat(auto-fill, minmax(230px, 1fr))";
    grid3.style.gap = "10px 14px";

    const descRefs = [];
    for (const col of normalizedCols) {
      const cell = document.createElement("div");
      cell.style.display = "flex";
      cell.style.flexDirection = "column";
      cell.style.gap = "4px";

      const cLabel = document.createElement("label");
      cLabel.style.fontSize = "12.5px";
      cLabel.style.fontWeight = "700";
      cLabel.style.color = "#111827";
      cLabel.style.overflow = "hidden";
      cLabel.style.textOverflow = "ellipsis";
      cLabel.style.whiteSpace = "nowrap";
      cLabel.title = `${col.name} (${col.type})`;
      cLabel.textContent = col.name;

      const descInp = document.createElement("input");
      descInp.type = "text";
      descInp.value = tDescs[col.name] || "";
      descInp.placeholder = "คำอธิบายสั้นๆ (เว้นว่างได้)";
      descInp.style.fontSize = "12.5px";
      descInp.style.padding = "6px 10px";
      descInp.style.borderRadius = "7px";
      descRefs.push({ colName: col.name, descInp });

      cell.append(cLabel, descInp);
      grid3.appendChild(cell);
    }
    dictBody.appendChild(grid3);

    const dictBtnWrap = document.createElement("div");
    dictBtnWrap.style.display = "flex";
    dictBtnWrap.style.justifyContent = "flex-end";
    dictBtnWrap.style.marginTop = "12px";
    const saveDictOnlyBtn = document.createElement("button");
    saveDictOnlyBtn.type = "button";
    saveDictOnlyBtn.className = "primary";
    saveDictOnlyBtn.style.padding = "6px 14px";
    saveDictOnlyBtn.style.fontSize = "12.5px";
    saveDictOnlyBtn.textContent = "💾 บันทึกเฉพาะคำอธิบายคอลัมน์ (มีผลทันที)";
    saveDictOnlyBtn.addEventListener("click", async () => {
      saveDictOnlyBtn.disabled = true;
      try {
        const descMap = {};
        for (const d of descRefs) {
          if (d.descInp.value.trim()) descMap[d.colName] = d.descInp.value.trim();
        }
        await api("PUT", `/settings/tables/${encodeURIComponent(tName)}/descriptions`, { descriptions: descMap });
        updateSummaryText(Object.keys(descMap).length);
        await uiAlert("บันทึกคำอธิบายความหมายคอลัมน์ (Data Dictionary) เรียบร้อยแล้ว", "สำเร็จ ✓");
      } catch (err) {
        uiAlert(err.message, "บันทึกคำอธิบายไม่สำเร็จ");
      } finally {
        saveDictOnlyBtn.disabled = false;
      }
    });
    dictBtnWrap.appendChild(saveDictOnlyBtn);
    dictBody.appendChild(dictBtnWrap);
    detailsEl.appendChild(dictBody);

    const saveNarrBtn = document.createElement("button");
    saveNarrBtn.type = "button";
    saveNarrBtn.className = "btn-secondary";
    saveNarrBtn.style.width = "100%";
    saveNarrBtn.style.marginTop = "10px";
    saveNarrBtn.style.padding = "9px 14px";
    saveNarrBtn.textContent = "บันทึกคอลัมน์ข้อความยาวและสร้างเวกเตอร์ตารางนี้ใหม่";
    saveNarrBtn.addEventListener("click", async () => {
      saveNarrBtn.disabled = true;
      const orig = saveNarrBtn.textContent;
      saveNarrBtn.textContent = "กำลังบันทึกและส่งสร้างเวกเตอร์ใหม่...";
      try {
        const selectedNarr = chkRefs.filter((x) => x.chk.checked).map((x) => x.colName);
        const descMap = {};
        for (const d of descRefs) {
          if (d.descInp.value.trim()) descMap[d.colName] = d.descInp.value.trim();
        }
        await api("PUT", `/settings/tables/${encodeURIComponent(tName)}/descriptions`, { descriptions: descMap });
        await api("PUT", `/settings/tables/${encodeURIComponent(tName)}`, { text_columns: selectedNarr });
        updateSummaryText(Object.keys(descMap).length);
        await uiAlert(`บันทึกคอลัมน์ข้อความยาวและส่งสร้างเวกเตอร์ตาราง "${tName}" ใหม่เรียบร้อยแล้ว`, "สำเร็จ ✓");
      } catch (err) {
        uiAlert(err.message, "บันทึกตารางไม่สำเร็จ");
      } finally {
        saveNarrBtn.disabled = false;
        saveNarrBtn.textContent = orig;
      }
    });

    card.append(titleDiv, subHint, pillWrap, detailsEl, saveNarrBtn);
    box.appendChild(card);
  }
}

/* =========================================================================
 * static/app.js — ส่วนที่ 5/5 (Part 5 of 5 - Final)
 * Users Management (RBAC 3 ระดับ + อนุมัติ + SMTP), Branding & Avatar,
 * Event Listeners ทั้งระบบ และ Boot Sequence
 * ========================================================================= */

// ---------------------------------------------------------------
// 16. แท็บ Users (RBAC 3 ระดับ: User / Knowledge Editor / Admin + อนุมัติ + SMTP)
// ---------------------------------------------------------------
function ensureUsersExtraControls() {
  const policyList = $("#st-panel-users .conn-list");
  if (policyList && !$("#row-req-approval")) {
    const row = document.createElement("div");
    row.id = "row-req-approval";
    row.className = "conn-row";
    row.innerHTML = `
      <div>
        <div class="conn-url">บังคับให้ Admin อนุมัติก่อนเข้าใช้งาน (Require Admin Approval)</div>
        <div class="conn-meta">เมื่อเปิด ผู้สมัครใหม่ต้องรอให้ Admin กด '✓ อนุมัติ' หรือคลิกลิงก์อนุมัติจากอีเมลก่อนจึงจะล็อกอินได้</div>
      </div>
      <label class="switch" title="บังคับให้ Admin อนุมัติบัญชีใหม่">
        <input type="checkbox" id="chk-require-approval" checked>
        <span class="slider"></span>
      </label>
    `;
    policyList.appendChild(row);
    $("#chk-require-approval").addEventListener("change", async (e) => {
      try {
        const cur = settingsCache || (await api("GET", "/settings"));
        const updated = await api("PUT", "/settings", {
          ...collectSettingsPayload(),
          allow_registration: $("#chk-allow-signup")?.checked ?? cur.allow_registration,
          kb_admin_only: $("#chk-kb-admin-only")?.checked ?? cur.kb_admin_only,
          require_admin_approval: e.target.checked,
        });
        requireAdminApproval = Boolean(updated.require_admin_approval);
        settingsCache = updated;
      } catch (err) {
        uiAlert(err.message);
      }
    });
  }

  // การ์ดตั้งค่าอีเมลแจ้งเตือน SMTP (Google App Password)
  const usersPanel = $("#st-panel-users");
  if (usersPanel && !$("#smtp-config-card")) {
    const card = document.createElement("div");
    card.id = "smtp-config-card";
    card.className = "conn-card";
    card.style.marginTop = "12px";
    card.innerHTML = `
      <div class="st-head-between">
        <div>
          <div class="conn-title">✉️ ตั้งค่าอีเมลแจ้งเตือนอนุมัติสมาชิก (SMTP / Google App Password)</div>
          <div class="conn-meta">ใช้ส่งอีเมลแจ้ง Admin เมื่อมีผู้สมัครใหม่ (พร้อมลิงก์คลิกอนุมัติทันที) และแจ้งผลให้ผู้สมัครทราบ</div>
        </div>
      </div>
      <div class="reg-name-row" style="margin-top:10px">
        <div class="st-row">
          <label for="st-smtp-host">SMTP Host (เช่น smtp.gmail.com)</label>
          <input id="st-smtp-host" type="text" placeholder="smtp.gmail.com">
        </div>
        <div class="st-row">
          <label for="st-smtp-port">SMTP Port (587 = STARTTLS, 465 = SSL)</label>
          <input id="st-smtp-port" type="number" value="587">
        </div>
      </div>
      <div class="reg-name-row">
        <div class="st-row">
          <label for="st-smtp-user">SMTP Username (อีเมลผู้ส่ง)</label>
          <input id="st-smtp-user" type="email" placeholder="yourname@gmail.com">
        </div>
        <div class="st-row">
          <label for="st-smtp-pass">SMTP Password / Google App Password 16 หลัก</label>
          <input id="st-smtp-pass" type="password" placeholder="เว้นว่างหากใช้รหัสเดิมที่บันทึกไว้">
        </div>
      </div>
      <div class="reg-name-row">
        <div class="st-row">
          <label for="st-smtp-from">ชื่อ/อีเมลผู้ส่ง (From Address)</label>
          <input id="st-smtp-from" type="text" placeholder="noreply@yourdomain.com">
        </div>
        <div class="st-row">
          <label for="st-admin-notify-email">อีเมลหลักของ Admin สำหรับรับแจ้งเตือน</label>
          <input id="st-admin-notify-email" type="text" placeholder="admin@yourdomain.com (คั่นหลายเมลด้วย ,)">
        </div>
      </div>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:8px">
        <button type="button" id="btn-test-smtp" class="btn-secondary">📨 ทดสอบส่งอีเมล</button>
        <button type="button" id="btn-save-smtp" class="primary">บันทึกตั้งค่า SMTP</button>
      </div>
    `;
    const firstCard = usersPanel.querySelector(".conn-card");
    if (firstCard) firstCard.insertAdjacentElement("afterend", card);
    else usersPanel.prepend(card);

    $("#btn-save-smtp").addEventListener("click", async () => {
      const btn = $("#btn-save-smtp");
      btn.disabled = true;
      try {
        const payload = {
          ...collectSettingsPayload(),
          smtp_host: $("#st-smtp-host").value.trim(),
          smtp_port: Number($("#st-smtp-port").value || 587),
          smtp_user: $("#st-smtp-user").value.trim(),
          smtp_from: $("#st-smtp-from").value.trim(),
          admin_notify_email: $("#st-admin-notify-email").value.trim(),
        };
        const rawPass = $("#st-smtp-pass").value.trim();
        if (rawPass && !rawPass.includes("•")) payload.smtp_pass = rawPass;
        const updated = await api("PUT", "/settings", payload);
        populateSmtpSettingsFields(updated);
        await uiAlert("บันทึกการตั้งค่าอีเมล SMTP เรียบร้อยแล้ว", "สำเร็จ ✓");
      } catch (err) {
        uiAlert(err.message, "บันทึก SMTP ไม่สำเร็จ");
      } finally {
        btn.disabled = false;
      }
    });

    $("#btn-test-smtp").addEventListener("click", async () => {
      const defTo = $("#st-admin-notify-email").value.split(",")[0].trim() || $("#st-smtp-user").value.trim();
      const toEmail = await uiPrompt("ระบุอีเมลปลายทางสำหรับรับข้อความทดสอบ:", defTo, "📨 ทดสอบส่งอีเมล SMTP");
      if (!toEmail || !toEmail.trim()) return;
      const btn = $("#btn-test-smtp");
      btn.disabled = true;
      try {
        const res = await api("POST", "/settings/test-smtp", { to_email: toEmail.trim() });
        await uiAlert(res.message || "ส่งอีเมลทดสอบสำเร็จ", "✓ SMTP พร้อมใช้งาน");
      } catch (err) {
        uiAlert(err.message, "ส่งอีเมลไม่สำเร็จ");
      } finally {
        btn.disabled = false;
      }
    });
  }

  // เพิ่มช่อง ชื่อจริง / นามสกุล ใน Modal เพิ่ม/แก้ไขผู้ใช้
  const userForm = $("#form-user");
  const uNameRow = $("#edit-user-username")?.closest(".st-row");
  if (userForm && uNameRow && !$("#edit-user-fullname-row")) {
    const row = document.createElement("div");
    row.id = "edit-user-fullname-row";
    row.className = "reg-name-row";
    row.innerHTML = `
      <div class="st-row">
        <label for="edit-user-firstname">ชื่อจริง (First Name)</label>
        <input id="edit-user-firstname" type="text" maxlength="80" placeholder="ชื่อจริง">
      </div>
      <div class="st-row">
        <label for="edit-user-lastname">นามสกุล (Last Name)</label>
        <input id="edit-user-lastname" type="text" maxlength="80" placeholder="นามสกุล">
      </div>
    `;
    uNameRow.insertAdjacentElement("afterend", row);
  }
}

function populateSmtpSettingsFields(s) {
  if (!s) return;
  ensureUsersExtraControls();
  if ($("#chk-require-approval") && typeof s.require_admin_approval === "boolean") {
    $("#chk-require-approval").checked = s.require_admin_approval;
  }
  if ($("#st-smtp-host")) $("#st-smtp-host").value = s.smtp_host || "";
  if ($("#st-smtp-port")) $("#st-smtp-port").value = s.smtp_port || 587;
  if ($("#st-smtp-user")) $("#st-smtp-user").value = s.smtp_user || "";
  if ($("#st-smtp-from")) $("#st-smtp-from").value = s.smtp_from || "";
  if ($("#st-admin-notify-email")) $("#st-admin-notify-email").value = s.admin_notify_email || "";
  if ($("#st-smtp-pass")) {
    $("#st-smtp-pass").value = "";
    $("#st-smtp-pass").placeholder = s.smtp_has_pass
      ? "ตั้งค่ารหัสผ่านไว้แล้ว (••••••••) — เว้นว่างหากไม่เปลี่ยน"
      : "ระบุรหัสผ่าน SMTP หรือ Google App Password 16 หลัก";
  }
}

async function loadUsers() {
  if (!isAdminUser()) return;
  ensureUsersExtraControls();
  const data = await api("GET", "/users");
  usersCache = data.users || [];
  if ($("#chk-allow-signup") && typeof data.allow_registration === "boolean") {
    $("#chk-allow-signup").checked = data.allow_registration;
  }
  if ($("#chk-kb-admin-only") && typeof data.kb_admin_only === "boolean") {
    $("#chk-kb-admin-only").checked = data.kb_admin_only;
  }
  if ($("#chk-require-approval") && typeof data.require_admin_approval === "boolean") {
    $("#chk-require-approval").checked = data.require_admin_approval;
  }

  const pendingCnt = usersCache.filter((u) => !u.is_approved).length;
  if ($("#badge-users")) {
    $("#badge-users").textContent = pendingCnt > 0 ? `${usersCache.length} (รออนุมัติ ${pendingCnt})` : String(usersCache.length);
  }
  if ($("#users-count-num")) $("#users-count-num").textContent = String(usersCache.length);
  renderUsersTable();
}

function renderUsersTable() {
  const tbody = $("#users-rows");
  if (!tbody) return;
  tbody.replaceChildren();

  const q = (($("#users-search") && $("#users-search").value) || "").trim().toLowerCase();
  const filtered = usersCache.filter((u) => {
    if (!q) return true;
    return (
      String(u.username || "").toLowerCase().includes(q) ||
      String(u.full_name || "").toLowerCase().includes(q) ||
      String(u.email || "").toLowerCase().includes(q)
    );
  });

  for (const u of filtered) {
    const tr = document.createElement("tr");

    // 1) Name + Avatar + ป้ายรออนุมัติ
    const tdName = document.createElement("td");
    const wrap = document.createElement("div");
    wrap.style.display = "flex";
    wrap.style.alignItems = "center";
    wrap.style.gap = "10px";

    const av = document.createElement("span");
    av.className = "avatar-circle";
    renderAvatarElement(av, u.avatar_url || "", (u.username || "U").slice(0, 2).toUpperCase());

    const info = document.createElement("div");
    const pendingBadge = !u.is_approved
      ? ` <span class="kb-badge warn" style="background:#fef3c7;color:#92400e">⏳ รออนุมัติ</span>`
      : "";
    info.innerHTML = `
      <div class="doc-title">${escapeHtml(u.full_name ? `${u.full_name} (${u.username})` : u.username)}${pendingBadge}</div>
    `;
    wrap.append(av, info);
    tdName.appendChild(wrap);

    // 2) Role (คลิกสลับ User -> Knowledge Editor -> Admin)
    const tdRole = document.createElement("td");
    const uRole = getUserRole(u);
    const roleBtn = document.createElement("button");
    roleBtn.type = "button";
    const roleCls = uRole === "admin" ? "role-admin" : uRole === "editor" ? "role-editor" : "role-user";
    roleBtn.className = `role-badge ${roleCls}`;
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

    // 3) Email
    const tdEmail = document.createElement("td");
    tdEmail.className = "meta";
    tdEmail.textContent = u.email || "-";

    // 4) Last Active
    const tdActive = document.createElement("td");
    tdActive.className = "meta";
    tdActive.textContent = fmtDate(u.last_active);

    // 5) Created at
    const tdCreated = document.createElement("td");
    tdCreated.className = "meta";
    tdCreated.textContent = fmtDate(u.created_at);

    // 6) Actions (อนุมัติ / แก้ไข / ลบ)
    const tdAct = document.createElement("td");
    tdAct.className = "col-act";
    const actBox = document.createElement("div");
    actBox.style.display = "inline-flex";
    actBox.style.gap = "4px";

    if (!u.is_approved) {
      const appBtn = document.createElement("button");
      appBtn.type = "button";
      appBtn.className = "primary";
      appBtn.style.padding = "3px 10px";
      appBtn.style.fontSize = "12px";
      appBtn.textContent = "✓ อนุมัติ";
      appBtn.addEventListener("click", async () => {
        appBtn.disabled = true;
        try {
          await api("PATCH", `/users/${u.id}`, { is_approved: true });
          await loadUsers();
        } catch (err) {
          uiAlert(err.message, "อนุมัติไม่สำเร็จ");
          appBtn.disabled = false;
        }
      });
      actBox.appendChild(appBtn);
    }

    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "conn-gear-btn";
    editBtn.title = "แก้ไขข้อมูลผู้ใช้และรหัสผ่าน";
    editBtn.textContent = "✎";
    editBtn.addEventListener("click", () => openUserModal(u));
    actBox.appendChild(editBtn);

    if (currentUser && u.id !== currentUser.id) {
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "conn-gear-btn danger-hover";
      delBtn.title = "ลบบัญชีผู้ใช้นี้";
      delBtn.textContent = "🗑";
      delBtn.addEventListener("click", async () => {
        const ok = await uiConfirm(`ยืนยันการลบบัญชีผู้ใช้ "${u.username}"?`, "ลบผู้ใช้งาน");
        if (!ok) return;
        try {
          await api("DELETE", `/users/${u.id}`);
          await loadUsers();
        } catch (err) {
          uiAlert(err.message, "ลบผู้ใช้ไม่สำเร็จ");
        }
      });
      actBox.appendChild(delBtn);
    }

    tdAct.appendChild(actBox);
    tr.append(tdName, tdRole, tdEmail, tdActive, tdCreated, tdAct);
    tbody.appendChild(tr);
  }
}

function openUserModal(u = null) {
  ensureUsersExtraControls();
  const modal = $("#modal-user");
  if (!modal) return;
  const isCreate = !u;

  $("#modal-user-title").textContent = isCreate ? "+ Add User (เพิ่มผู้ใช้งานใหม่)" : `Edit User: ${u.username}`;
  $("#edit-user-id").value = isCreate ? "" : String(u.id);
  if ($("#edit-user-header")) $("#edit-user-header").hidden = isCreate;

  if (!isCreate) {
    renderAvatarElement($("#edit-user-avatar"), u.avatar_url || "", (u.username || "U").slice(0, 2).toUpperCase());
    if ($("#edit-user-name-display")) $("#edit-user-name-display").textContent = u.full_name || u.username;
    if ($("#edit-user-created-display")) $("#edit-user-created-display").textContent = `สร้างเมื่อ: ${fmtDate(u.created_at)}`;
  }

  $("#edit-user-role").value = isCreate ? "user" : getUserRole(u);
  $("#edit-user-username").value = isCreate ? "" : u.username || "";
  if ($("#edit-user-firstname")) $("#edit-user-firstname").value = isCreate ? "" : u.first_name || "";
  if ($("#edit-user-lastname")) $("#edit-user-lastname").value = isCreate ? "" : u.last_name || "";
  $("#edit-user-email").value = isCreate ? "" : u.email || "";

  const pwInp = $("#edit-user-password");
  pwInp.type = "password";
  pwInp.value = "";
  pwInp.required = isCreate;
  pwInp.placeholder = isCreate ? "กำหนดรหัสผ่านเริ่มต้น (อย่างน้อย 8 ตัวอักษร)" : "เว้นว่างไว้หากไม่ต้องการเปลี่ยนรหัสผ่าน";

  if ($("#btn-signout-devices")) $("#btn-signout-devices").hidden = isCreate;
  modal.hidden = false;
}

// ---------------------------------------------------------------
// 17. ระบบ Branding (ชื่อแอป/โลโก้) & โปรไฟล์ส่วนตัวของผู้ใช้ (Avatar / เปลี่ยนรหัสผ่าน)
// ---------------------------------------------------------------
function isImageUrl(val) {
  const s = String(val || "").trim();
  return s.startsWith("/web/avatars/") || s.startsWith("http://") || s.startsWith("https://") || s.startsWith("data:image/");
}

function renderAvatarElement(el, url, fallbackText = "U") {
  if (!el) return;
  el.replaceChildren();
  if (isImageUrl(url)) {
    const img = document.createElement("img");
    img.src = url;
    img.alt = fallbackText;
    el.appendChild(img);
  } else {
    el.textContent = fallbackText;
  }
}

function applyBrandingToDOM() {
  const name = brandingState.app_name || "AI Agent";
  const icon = brandingState.app_icon || "✦";
  document.title = `${name} Chat`;

  const authH1 = $("#auth-form h1");
  if (authH1) {
    if (isImageUrl(icon)) {
      authH1.innerHTML = `<img src="${escapeHtml(icon)}" alt="logo" style="width:48px;height:48px;border-radius:50%;vertical-align:middle;margin-right:8px;object-fit:cover"> ${escapeHtml(name)}`;
    } else {
      authH1.textContent = `${icon} ${name}`;
    }
  }

    const sbLogo = $(".sb-logo");
  if (sbLogo) {
    sbLogo.style.removeProperty("display");
    sbLogo.style.alignItems = "center";
    sbLogo.style.gap = "8px";
    if (isImageUrl(icon)) {
      sbLogo.innerHTML = `<img src="${escapeHtml(icon)}" alt="logo" style="width:36px;height:36px;border-radius:50%;object-fit:cover;flex-shrink:0;vertical-align:middle;margin-right:8px"><strong>${escapeHtml(name)}</strong>`;
    } else {
      sbLogo.innerHTML = `<span style="font-size:22px;line-height:1;vertical-align:middle;margin-right:6px">${escapeHtml(icon)}</span><strong>${escapeHtml(name)}</strong>`;
    }
  }

  const emptyBox = $("#messages .empty");
  if (emptyBox) renderEmptyWelcome();
}

async function loadPublicBranding() {
  try {
    const b = await api("GET", "/branding");
    if (b && b.app_name) brandingState = b;
    applyBrandingToDOM();
  } catch (_) {}
}

function ensureAdminBrandingCard() {
  if (!isAdminUser()) return;
  const connPanel = $("#st-panel-connections");
  if (!connPanel) return;

  let card = $("#admin-branding-card");
  if (!card) {
    card = document.createElement("div");
    card.id = "admin-branding-card";
    card.className = "conn-card";
    card.style.marginBottom = "14px";
    card.innerHTML = `
      <div class="st-head-between" style="align-items:flex-start;gap:12px;flex-wrap:wrap">
        <div>
          <div class="conn-title">🎨 ตั้งค่าชื่อระบบและรูปโลโก้ (System Branding)</div>
          <div class="conn-sub">เปลี่ยนชื่อระบบมุมซ้ายบนและอัปโหลดรูปโลโก้ประจำระบบ (แสดงในกรอบวงกลม)</div>
        </div>
        <button type="button" id="btn-save-branding" class="primary" style="white-space:nowrap">💾 บันทึกชื่อและโลโก้</button>
      </div>
      <div style="display:flex;align-items:flex-end;gap:16px;margin-top:14px;flex-wrap:wrap">
        <div id="brand-logo-preview" class="avatar-circle lg" style="width:54px;height:54px;font-size:24px;flex-shrink:0;background:#f8fafc;border:1px solid #e2e8f0;color:#111827">✦</div>
        <div class="st-row" style="flex:1;min-width:220px;margin:0">
          <label for="brand-app-name">ชื่อระบบ (Display Name)</label>
          <input id="brand-app-name" type="text" maxlength="60" placeholder="AI Agent">
        </div>
        <div class="st-row" style="margin:0">
          <label>รูปโลโก้ระบบ (กรอบวงกลม)</label>
          <div style="display:flex;gap:8px;align-items:center">
            <input id="brand-app-icon" type="hidden">
            <input id="brand-icon-file" type="file" accept="image/*" hidden>
            <button type="button" id="btn-upload-brand-icon" class="btn-secondary" style="white-space:nowrap">📷 อัปโหลดรูปโลโก้...</button>
            <button type="button" id="btn-clear-brand-icon" class="btn-secondary" style="white-space:nowrap">ลบรูปโลโก้</button>
          </div>
        </div>
      </div>
    `;
    connPanel.prepend(card);

    const refreshPreview = () => {
      const iconVal = ($("#brand-app-icon").value || "✦").trim();
      renderAvatarElement($("#brand-logo-preview"), iconVal, iconVal || "✦");
    };

    $("#btn-upload-brand-icon").addEventListener("click", () => $("#brand-icon-file").click());
    $("#brand-icon-file").addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const btn = $("#btn-upload-brand-icon");
      btn.disabled = true;
      const fd = new FormData();
      fd.append("file", file);
      try {
        const res = await api("POST", "/upload-avatar?kind=brand", fd);
        $("#brand-app-icon").value = res.url;
        refreshPreview();
      } catch (err) {
        uiAlert(err.message, "อัปโหลดโลโก้ไม่สำเร็จ");
      } finally {
        btn.disabled = false;
        e.target.value = "";
      }
    });

    $("#btn-clear-brand-icon").addEventListener("click", () => {
      $("#brand-app-icon").value = "✦";
      refreshPreview();
    });

    $("#btn-save-branding").addEventListener("click", async () => {
      const btn = $("#btn-save-branding");
      btn.disabled = true;
      try {
        const saved = await api("PUT", "/settings/branding", {
          app_name: $("#brand-app-name").value.trim() || "AI Agent",
          app_icon: $("#brand-app-icon").value.trim() || "✦",
        });
        brandingState = saved;
        refreshPreview();
        applyBrandingToDOM();
        await uiAlert("บันทึกชื่อระบบและรูปโลโก้เรียบร้อยแล้ว", "สำเร็จ ✓");
      } catch (err) {
        uiAlert(err.message, "บันทึก Branding ไม่สำเร็จ");
      } finally {
        btn.disabled = false;
      }
    });
  }

  // ซิงค์ค่าและแสดงตัวอย่างรูปโลโก้ปัจจุบันทุกครั้งที่เปิดหน้า Connections
  if ($("#brand-app-name")) $("#brand-app-name").value = brandingState.app_name || "AI Agent";
  if ($("#brand-app-icon")) $("#brand-app-icon").value = brandingState.app_icon || "✦";
  renderAvatarElement($("#brand-logo-preview"), brandingState.app_icon || "✦", brandingState.app_icon || "✦");
}

async function openMyProfileModal() {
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
          <span>👤 โปรไฟล์และการตั้งค่าบัญชีส่วนตัว</span>
          <button type="button" id="close-my-prof" class="modal-close">✕</button>
        </div>
        <div class="user-modal-profile" style="align-items:center;gap:12px">
          <div id="my-prof-avatar-preview" class="avatar-circle lg">U</div>
          <div>
            <div id="my-prof-username-lbl" class="user-modal-name"></div>
            <input id="my-prof-file" type="file" accept="image/*" hidden>
            <button type="button" id="btn-change-my-avatar" class="btn-secondary" style="font-size:12px;margin-top:4px">📷 เปลี่ยนรูปโปรไฟล์</button>
          </div>
        </div>
        <input type="hidden" id="my-prof-avatar-url">
        <div class="st-row">
          <label for="my-prof-cur-pw">รหัสผ่านปัจจุบัน (กรอกเฉพาะเมื่อต้องการเปลี่ยนรหัสผ่านใหม่)</label>
          <input id="my-prof-cur-pw" type="password" autocomplete="current-password">
        </div>
        <div class="st-row">
          <label for="my-prof-new-pw">รหัสผ่านใหม่</label>
          <input id="my-prof-new-pw" type="password" autocomplete="new-password" placeholder="เว้นว่างหากไม่เปลี่ยนรหัสผ่าน">
        </div>
        <div class="modal-foot">
          <button type="button" id="cancel-my-prof" class="btn-secondary">ยกเลิก</button>
          <button type="submit" class="primary">บันทึกโปรไฟล์</button>
        </div>
      </form>
    `;
    document.body.appendChild(modal);
    const hide = () => (modal.hidden = true);
    $("#close-my-prof").addEventListener("click", hide);
    $("#cancel-my-prof").addEventListener("click", hide);
    modal.addEventListener("click", (e) => {
      if (e.target === modal) hide();
    });

    $("#btn-change-my-avatar").addEventListener("click", () => $("#my-prof-file").click());
    $("#my-prof-file").addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("file", file);
      try {
        const res = await api("POST", "/upload-avatar?kind=user", fd);
        $("#my-prof-avatar-url").value = res.url;
        renderAvatarElement($("#my-prof-avatar-preview"), res.url, (currentUser.username || "U").slice(0, 2).toUpperCase());
      } catch (err) {
        uiAlert(err.message, "อัปโหลดรูปไม่สำเร็จ");
      } finally {
        e.target.value = "";
      }
    });

    $("#form-my-profile").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const updated = await api("PATCH", "/me/profile", {
          avatar_url: $("#my-prof-avatar-url").value,
          current_password: $("#my-prof-cur-pw").value,
          new_password: $("#my-prof-new-pw").value,
        });
        currentUser.avatar_url = updated.avatar_url || "";
        renderAvatarElement($("#user-avatar"), currentUser.avatar_url, (currentUser.username || "U").slice(0, 2).toUpperCase());
        modal.hidden = true;
        await uiAlert("บันทึกโปรไฟล์เรียบร้อยแล้ว", "สำเร็จ ✓");
      } catch (err) {
        uiAlert(err.message, "บันทึกไม่สำเร็จ");
      }
    });
  }

  try {
    const prof = await api("GET", "/me/profile");
    $("#my-prof-username-lbl").textContent = `${prof.username || currentUser.username} · ${formatRoleLabel(prof)}`;
    $("#my-prof-avatar-url").value = prof.avatar_url || "";
    $("#my-prof-cur-pw").value = "";
    $("#my-prof-new-pw").value = "";
    renderAvatarElement($("#my-prof-avatar-preview"), prof.avatar_url || "", (prof.username || "U").slice(0, 2).toUpperCase());
    modal.hidden = false;
  } catch (err) {
    uiAlert(err.message);
  }
}

// ---------------------------------------------------------------
// 18. ผูก Event Listeners ทั้งระบบ & เริ่มต้นทำงาน (Boot Sequence)
// ---------------------------------------------------------------
function bindAllStaticListeners() {
  // Dialog Generic
  $("#form-generic")?.addEventListener("submit", (e) => {
    e.preventDefault();
    _closeGenericDialog(true);
  });
  $("#generic-cancel")?.addEventListener("click", () => _closeGenericDialog(false));
  $("#generic-close")?.addEventListener("click", () => _closeGenericDialog(false));

  // Auth Tabs & Submit
  $("#tab-login")?.addEventListener("click", () => setAuthMode("login"));
  $("#tab-register")?.addEventListener("click", () => setAuthMode("register"));
  $("#auth-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = $("#auth-error");
    if (errEl) errEl.textContent = "";
    const username = ($("#username")?.value || "").trim();
    const password = $("#password")?.value || "";

    try {
      if (authMode === "register") {
        if (!emailCheckAvailable) {
          if (errEl) errEl.textContent = "กรุณาตรวจสอบอีเมลให้ถูกต้องและไม่ซ้ำกับบัญชีที่มีอยู่";
          return;
        }
        const res = await api("POST", "/register", {
          username,
          first_name: ($("#reg-first-name")?.value || "").trim(),
          last_name: ($("#reg-last-name")?.value || "").trim(),
          email: ($("#reg-email")?.value || "").trim(),
          password,
        });
        if (res.pending_approval) {
          await uiAlert(res.message || "ส่งคำขอสมัครสมาชิกแล้ว กรุณารอผู้ดูแลระบบอนุมัติ", "ส่งคำขอสำเร็จ ✓");
          $("#password").value = "";
          setAuthMode("login");
          return;
        }
        await enterApp(res);
      } else {
        const user = await api("POST", "/login", { username, password });
        await enterApp(user);
      }
    } catch (err) {
      if (errEl) errEl.textContent = err.message;
    }
  });

  // Sidebar & Navigation
  const setSidebarCollapsed = (collapsed) => {
    $("#app")?.classList.toggle("sidebar-collapsed", collapsed);
    $("#sidebar")?.classList.toggle("collapsed", collapsed);
    try {
      localStorage.setItem("sb_collapsed", collapsed ? "1" : "0");
    } catch (_) {}
  };
  try {
    if (localStorage.getItem("sb_collapsed") === "1") setSidebarCollapsed(true);
  } catch (_) {}
  $$(".sidebar-toggle").forEach((btn) => {
    btn.addEventListener("click", () => {
      const next = !($("#app")?.classList.contains("sidebar-collapsed") || $("#sidebar")?.classList.contains("collapsed"));
      setSidebarCollapsed(next);
    });
  });

  $("#new-chat")?.addEventListener("click", () => newChat());
  $("#open-kb")?.addEventListener("click", () => openKbView());
  $("#open-settings")?.addEventListener("click", () => openSettings());
  $(".sb-user-info")?.addEventListener("click", () => openMyProfileModal());
  if ($(".sb-user-info")) $(".sb-user-info").style.cursor = "pointer";

  $("#logout")?.addEventListener("click", async () => {
    try {
      await api("POST", "/logout");
    } catch (_) {}
    currentUser = null;
    currentChatId = null;
    $("#app").hidden = true;
    $("#auth").hidden = false;
    await refreshAuthConfig();
  });

  // Composer Chat & Keyboard Shortcuts
  const inp = $("#input");
  inp?.addEventListener("input", () => {
    inp.style.height = "auto";
    inp.style.height = Math.min(inp.scrollHeight, 160) + "px";
  });
  inp?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      $("#composer")?.requestSubmit();
    }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && activeStreamController) {
      activeStreamController.abort();
    }
  });
  $("#composer")?.addEventListener("submit", (e) => {
    e.preventDefault();
    sendMessage(inp?.value || "", false);
  });
  $("#stop-gen")?.addEventListener("click", () => {
    if (activeStreamController) activeStreamController.abort();
  });

  // Knowledge Base Events
  $$("#kb-view .kb-tab").forEach((btn) => {
    btn.addEventListener("click", () => setKbTab(btn.dataset.tab));
  });
  $("#kb-search")?.addEventListener("input", () => {
    kbPageFiles = 1;
    kbPageWeb = 1;
    renderKbTables();
  });
  $("#kb-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (kbAdminOnlyUpload && !canManageKbUser()) {
      $("#kb-msg").textContent = "เฉพาะ Admin และ Knowledge Editor เท่านั้นที่อัปโหลดเอกสารเข้าคลังความรู้กลางได้";
      return;
    }
    const files = Array.from($("#kb-file")?.files || []);
    if (!files.length) return;
    const btn = $("#kb-submit");
    btn.disabled = true;
    $("#kb-msg").textContent = "";
    try {
      for (const f of files) {
        const fd = new FormData();
        fd.append("file", f);
        await api("POST", "/knowledge/upload", fd);
      }
      $("#kb-file").value = "";
      await loadKb();
    } catch (err) {
      $("#kb-msg").textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  });

  $("#kb-crawl-btn")?.addEventListener("click", async () => {
    const baseUrl = ($("#kb-crawl-url")?.value || "").trim();
    if (!baseUrl) return;
    const btn = $("#kb-crawl-btn");
    btn.disabled = true;
    $("#kb-msg").textContent = "";
    try {
      await api("POST", "/knowledge/crawl", { base_url: baseUrl });
      await loadKb();
    } catch (err) {
      $("#kb-msg").textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  });

  $("#btn-save-autocrawl")?.addEventListener("click", async () => {
    const enabled = Boolean($("#chk-auto-crawl")?.checked);
    const interval = Number($("#sel-crawl-interval")?.value || 24) || 24;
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

  // Settings Tabs & Models Form
  $$(".st-main-tab").forEach((btn) => {
    btn.addEventListener("click", () => setSettingsTab(btn.dataset.stTab));
  });
  $("#st-llm-provider")?.addEventListener("change", toggleProviderBoxes);
  $("#st-emb-provider")?.addEventListener("change", toggleProviderBoxes);
  $("#st-ocr-provider")?.addEventListener("change", toggleProviderBoxes);
  $("#st-search-mode")?.addEventListener("change", toggleProviderBoxes);

  $("#st-emb-provider")?.addEventListener("change", () => {
    toggleProviderBoxes();
    updateEmbeddingPresetHintUI(true);
  });
  ["#st-hf-emb", "#st-matcha-emb", "#st-openrouter-emb", "#st-gemini-emb", "#st-custom-emb", "#st-dynamic-emb-model"].forEach((sel) => {
    document.addEventListener("change", (ev) => {
      if (ev.target && ev.target.matches(sel)) updateEmbeddingPresetHintUI(true);
    });
    document.addEventListener("input", (ev) => {
      if (ev.target && ev.target.matches(sel)) updateEmbeddingPresetHintUI(false);
    });
  });
  ["#st-chunk-size", "#st-chunk-overlap"].forEach((sel) => {
    $(sel)?.addEventListener("input", () => updateEmbeddingPresetHintUI(false));
  });
  $("#st-ocr-provider")?.addEventListener("change", toggleProviderBoxes);
  $("#st-search-mode")?.addEventListener("change", toggleProviderBoxes);

  $("#st-preset-btn")?.addEventListener("click", () => {
    updateEmbeddingPresetHintUI(true);
  });

  // คลิกกาง/ย่อข้อความคอลัมน์ยาวแบบ Global Event Delegation (ทำงานได้กับทุกตาราง 100% ทั้งแชทเก่าและใหม่)
  document.addEventListener("click", (ev) => {
    const td = ev.target?.closest?.("td.col-long");
    if (!td) return;
    if (!ev.target.closest(".md-cell-clamp, .md-cell-more-hint")) return;
    const clampBox = td.querySelector(".md-cell-clamp");
    const hint = td.querySelector(".md-cell-more-hint");
    if (!clampBox) return;
    const exp = clampBox.classList.toggle("expanded");
    if (hint) hint.textContent = exp ? "▴ ย่อเก็บ" : "▾ ดูเพิ่มเติม";
  });

  $("#st-test-ocr-btn")?.addEventListener("click", async () => {
    const resBox = $("#st-test-ocr-res");
    const btn = $("#st-test-ocr-btn");
    btn.disabled = true;
    try {
      const r = await api("POST", "/settings/test", {
        target: "ocr",
        ocr_provider: $("#st-ocr-provider")?.value,
        ocr_vision_model: $("#st-ocr-model")?.value,
      });
      if (resBox) {
        resBox.hidden = false;
        resBox.textContent = `✓ ${r.model} พร้อมใช้งาน (${r.ms} ms) — อ่านได้: "${r.reply}"`;
      }
    } catch (err) {
      if (resBox) {
        resBox.hidden = false;
        resBox.textContent = `✕ ${err.message}`;
      }
    } finally {
      btn.disabled = false;
    }
  });

  $("#st-probe-btn")?.addEventListener("click", async () => {
    const u = ($("#st-probe-url")?.value || "").trim();
    if (!u) return;
    const box = $("#st-probe-res");
    const btn = $("#st-probe-btn");
    btn.disabled = true;
    try {
      const r = await api("POST", "/settings/probe", { url: u });
      if (box) {
        box.hidden = false;
        box.textContent = `✓ ตรวจสอบสำเร็จ: ${JSON.stringify(r)}`;
      }
    } catch (err) {
      if (box) {
        box.hidden = false;
        box.textContent = `✕ ${err.message}`;
      }
    } finally {
      btn.disabled = false;
    }
  });

  $("#settings-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if ($("#st-msg")) $("#st-msg").textContent = "";
    if ($("#st-ok")) $("#st-ok").hidden = true;
    const btn = $("#st-save-btn");
    if (btn) btn.disabled = true;
    try {
      const updated = await api("PUT", "/settings", collectSettingsPayload());
      populateSettingsForm(updated);
      if ($("#st-ok")) {
        $("#st-ok").hidden = false;
        $("#st-ok").textContent = "✓ บันทึกการตั้งค่าระบบและรีโหลด Agent เรียบร้อยแล้ว";
      }
    } catch (err) {
      if ($("#st-msg")) $("#st-msg").textContent = err.message;
    } finally {
      if (btn) btn.disabled = false;
    }
  });

  const triggerRebuild = async () => {
    const ok = await uiConfirm("ต้องการสั่งสร้างดัชนีเวกเตอร์ใหม่ทั้งหมด (Rebuild Online) ใช่หรือไม่?", "ยืนยันการ Rebuild");
    if (!ok) return;
    try {
      const res = await api("POST", "/settings/rebuild");
      await uiAlert(`ส่งเอกสารเข้าคิวสร้างเวกเตอร์ใหม่แล้ว ${res.queued || 0} รายการ`, "เริ่ม Rebuild แล้ว");
      openKbView();
    } catch (err) {
      uiAlert(err.message, "สั่ง Rebuild ไม่สำเร็จ");
    }
  };
  $("#st-rebuild-btn")?.addEventListener("click", triggerRebuild);
  $("#st-force-rebuild")?.addEventListener("click", triggerRebuild);

  // Connection Modal Events
  const hideConnModal = () => {
    if ($("#modal-conn")) $("#modal-conn").hidden = true;
  };
  $("#close-conn-modal")?.addEventListener("click", hideConnModal);
  $("#cancel-conn-btn")?.addEventListener("click", hideConnModal);
  $("#toggle-conn-key")?.addEventListener("click", () => {
    const k = $("#conn-key");
    if (k) k.type = k.type === "password" ? "text" : "password";
  });

  $("#test-conn-modal-btn")?.addEventListener("click", async () => {
    const resEl = $("#modal-conn-test-res");
    const btn = $("#test-conn-modal-btn");
    btn.disabled = true;
    if (resEl) {
      resEl.hidden = false;
      resEl.textContent = "⏳ กำลังทดสอบการเชื่อมต่อ...";
    }
    try {
      const r = await api("POST", "/settings/connections/test", {
        conn_id: $("#conn-id")?.value || "",
        category: $("#conn-category")?.value || "llm",
        url: ($("#conn-url")?.value || "").trim(),
        api_key: ($("#conn-key")?.value || "").trim(),
        model: ($("#conn-model")?.value || "").trim(),
        auth_header: ($("#conn-auth-header")?.value || "").trim(),
        resource_id: ($("#conn-resource-id")?.value || "").trim(),
      });
      if (resEl) {
        resEl.hidden = false;
        resEl.textContent = `✓ สำเร็จ (${r.ms} ms): ${r.detail || r.model || "OK"}`;
      }
    } catch (err) {
      if (resEl) {
        resEl.hidden = false;
        resEl.textContent = `✕ ${err.message}`;
      }
    } finally {
      btn.disabled = false;
    }
  });

  $("#form-conn")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const cid = ($("#conn-id")?.value || "").trim();
    const category = ($("#conn-category")?.value || "llm").trim();
    const name = ($("#conn-name")?.value || "").trim();
    const url = ($("#conn-url")?.value || "").trim();
    const api_key = ($("#conn-key")?.value || "").trim();
    const default_model = ($("#conn-model")?.value || "").trim();
    const auth_header = ($("#conn-auth-header")?.value || "").trim();
    const resource_id = ($("#conn-resource-id")?.value || "").trim();

    try {
      let updated;
      if (!cid) {
        updated = await api("POST", "/settings/connections", {
          name: name || `${category.toUpperCase()} Gateway`,
          category,
          url,
          api_key,
          default_model,
          auth_header,
          resource_id,
        });
      } else {
        updated = await api("PUT", `/settings/connections/${encodeURIComponent(cid)}`, {
          name: name || undefined,
          url: url || undefined,
          api_key: api_key || undefined,
          default_model,
          auth_header,
          resource_id,
        });
      }
      hideConnModal();
      populateSettingsForm(updated);
    } catch (err) {
      uiAlert(err.message, "บันทึกการเชื่อมต่อไม่สำเร็จ");
    }
  });

  // Users Policy Switches & Modal Events
  const savePolicyToggles = async () => {
    try {
      const updated = await api("PUT", "/settings", {
        ...collectSettingsPayload(),
        allow_registration: Boolean($("#chk-allow-signup")?.checked),
        kb_admin_only: Boolean($("#chk-kb-admin-only")?.checked),
      });
      allowPublicSignup = Boolean(updated.allow_registration);
      kbAdminOnlyUpload = Boolean(updated.kb_admin_only);
      applyKbRbacUI();
    } catch (err) {
      uiAlert(err.message);
    }
  };
  $("#chk-allow-signup")?.addEventListener("change", savePolicyToggles);
  $("#chk-kb-admin-only")?.addEventListener("change", savePolicyToggles);
  $("#users-search")?.addEventListener("input", renderUsersTable);
  $("#btn-add-user")?.addEventListener("click", () => openUserModal(null));
  $("#close-user-modal")?.addEventListener("click", () => {
    if ($("#modal-user")) $("#modal-user").hidden = true;
  });
  $("#toggle-user-pw")?.addEventListener("click", () => {
    const pw = $("#edit-user-password");
    if (pw) pw.type = pw.type === "password" ? "text" : "password";
  });

  $("#btn-signout-devices")?.addEventListener("click", async () => {
    const uid = $("#edit-user-id")?.value;
    if (!uid) return;
    try {
      await api("PATCH", `/users/${uid}`, { sign_out_all: true });
      await uiAlert("สั่งออกจากระบบทุกอุปกรณ์ของผู้ใช้นี้เรียบร้อยแล้ว", "สำเร็จ ✓");
    } catch (err) {
      uiAlert(err.message);
    }
  });

  $("#form-user")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const uid = ($("#edit-user-id")?.value || "").trim();
    const role = $("#edit-user-role")?.value || "user";
    const is_admin = role === "admin";
    const username = ($("#edit-user-username")?.value || "").trim();
    const first_name = ($("#edit-user-firstname")?.value || "").trim();
    const last_name = ($("#edit-user-lastname")?.value || "").trim();
    const email = ($("#edit-user-email")?.value || "").trim();
    const password = $("#edit-user-password")?.value || "";

    try {
      if (!uid) {
        await api("POST", "/users", {
          username,
          first_name,
          last_name,
          email,
          password,
          role,
          is_admin,
        });
      } else {
        const body = { username, first_name, last_name, email, role, is_admin };
        if (password.trim()) body.new_password = password.trim();
        await api("PATCH", `/users/${uid}`, body);
      }
      if ($("#modal-user")) $("#modal-user").hidden = true;
      await loadUsers();
    } catch (err) {
      uiAlert(err.message, "บันทึกข้อมูลผู้ใช้ไม่สำเร็จ");
    }
  });
}

// ---------------------------------------------------------------
// 19. เริ่มต้นแอปพลิเคชันเมื่อโหลดหน้าเว็บเสร็จ
// ---------------------------------------------------------------
(async function boot() {
  ensureExtraStyles();
  ensureRegisterExtraFields();
  bindAllStaticListeners();
  await loadPublicBranding();

  try {
    const me = await api("GET", "/me");
    await enterApp(me);
  } catch (_) {
    $("#app").hidden = true;
    $("#auth").hidden = false;
    await refreshAuthConfig();
    setAuthMode("login");
  }
})();
