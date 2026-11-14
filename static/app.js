const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

let mode = "login";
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

// ---------- เข้าสู่ระบบ / สมัครสมาชิก ----------
function setAuthMode(m) {
  mode = m;
  $("#tab-login").classList.toggle("active", m === "login");
  $("#tab-register").classList.toggle("active", m === "register");
  $("#auth-submit").textContent = m === "login" ? "เข้าสู่ระบบ" : "สมัครสมาชิก";
  $("#password").autocomplete = m === "login" ? "current-password" : "new-password";
  $("#auth-error").textContent = "";
}

$("#tab-login").addEventListener("click", () => setAuthMode("login"));
$("#tab-register").addEventListener("click", () => setAuthMode("register"));

$("#auth-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#auth-error").textContent = "";
  const username = $("#username").value.trim();
  const password = $("#password").value;
  try {
    const user = await api("POST", mode === "login" ? "/login" : "/register", { username, password });
    await enterApp(user);
  } catch (err) {
    $("#auth-error").textContent = err.message;
  }
});

$("#logout").addEventListener("click", async () => {
  stopKbPolling();
  await api("POST", "/logout").catch(() => {});
  showAuth();
});

function showAuth() {
  stopKbPolling();
  $("#app").hidden = true;
  $("#auth").hidden = false;
  $("#password").value = "";
  setAuthMode("login");
}

async function enterApp(user) {
  $("#auth").hidden = true;
  $("#app").hidden = false;
  $("#who").textContent = user.username + (user.is_admin ? " (admin)" : "");
  if ($("#user-avatar")) $("#user-avatar").textContent = (user.username || "U").slice(0, 2).toUpperCase();
  if ($("#open-settings")) $("#open-settings").hidden = !user.is_admin;
  $("#password").value = "";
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
    title.style.color = "#e4e4e7";
    title.textContent = c.title;
    row.addEventListener("click", () => openChat(c.id));

    const renameBtn = iconButton("✎", "เปลี่ยนชื่อ", async () => {
      const next = prompt("ชื่อบทสนทนาใหม่:", c.title);
      if (!next || !next.trim() || next.trim() === c.title) return;
      await api("PATCH", `/chats/${c.id}`, { title: next.trim() });
      await loadChats();
      if (c.id === currentChatId && $("#chat-title")) $("#chat-title").textContent = next.trim();
    });

    const delBtn = iconButton("🗑", "ลบแชทนี้", async () => {
      if (!confirm(`ลบ "${c.title}" ?`)) return;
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
    onClick().catch((err) => alert(err.message));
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
    empty.textContent = "เริ่มพิมพ์ข้อความด้านล่างเพื่อคุยกับ Agent";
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
    appendBubble(m.role, m.content, m.route, Boolean(m.ask_web), prevUser);
  }
  box.scrollTop = box.scrollHeight;
}

function appendBubble(role, content, route, askWeb = false, prevUserQuestion = null) {
  const box = $("#messages");
  const empty = box.querySelector(".empty");
  if (empty) empty.remove();

  const wrap = document.createElement("div");
  wrap.className = `msg ${role}`;

  const body = document.createElement("div");
  body.className = "bubble";
  body.textContent = content;
  wrap.appendChild(body);

  if (role === "assistant" && route) {
    const meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent = `แหล่งคำตอบ: ${route}`;
    wrap.appendChild(meta);
  }
  if (role === "assistant" && askWeb && prevUserQuestion) {
    wrap.appendChild(buildWebConfirmBar(prevUserQuestion));
  }
  box.appendChild(wrap);
  box.scrollTop = box.scrollHeight;
  return wrap;
}

function buildWebConfirmBar(questionText) {
  const bar = document.createElement("div");
  bar.className = "web-confirm";
  const btnYes = document.createElement("button");
  btnYes.type = "button";
  btnYes.className = "primary";
  btnYes.textContent = "ค้นหาจากอินเทอร์เน็ต";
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

// ---------- ส่งข้อความแชท ----------
const input = $("#input");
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

async function sendQuestion(text, allowWeb) {
  if (!text || busy) return;
  busy = true;
  $("#send").disabled = true;

  appendBubble("user", text);
  const thinking = appendBubble("assistant", allowWeb ? "กำลังค้นหาจากอินเทอร์เน็ต..." : "กำลังคิด...");
  thinking.classList.add("thinking");

  try {
    const res = await api("POST", "/chat", { chat_id: currentChatId, message: text, allow_web: Boolean(allowWeb) });
    currentChatId = res.chat_id;
    thinking.remove();
    appendBubble("assistant", res.answer, res.route, Boolean(res.ask_web), text);
    await loadChats();
  } catch (err) {
    thinking.classList.remove("thinking");
    thinking.classList.add("err");
    thinking.querySelector(".bubble").textContent = err.message;
  } finally {
    busy = false;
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

// ---------- ฐานความรู้ (Knowledge Base) ----------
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

$("#kb-search").addEventListener("input", renderKbPanels);

async function openKb() {
  showMainView("kb");
  $("#kb-msg").textContent = "";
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
  const exts = (data.allowed_exts || []).join(" ");
  $("#kb-file").accept = (data.allowed_exts || []).join(",");
  $("#kb-hint").textContent = `รองรับ ${exts} · ขนาดไม่เกิน ${data.max_mb} MB ต่อไฟล์ (PDF สแกนจะ OCR อัตโนมัติ)`;

  kbDocsCache = data.documents || [];
  if (data.crawl) {
    $("#kb-crawl-box").hidden = false;
    $("#tab-btn-blocked").hidden = false;
    kbBlockedCache = data.crawl.blocked_pdfs || [];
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
    (d.note || "").toLowerCase().includes(q);

  renderDocTable($("#kb-rows-files"), fileDocs.filter(filterFn), "files");
  renderDocTable($("#kb-rows-web"), webDocs.filter(filterFn), "web");
  renderBlockedTable(
    $("#kb-rows-blocked"),
    kbBlockedCache.filter((b) => !q || (b.url || "").toLowerCase().includes(q) || (b.from_page || "").toLowerCase().includes(q))
  );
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
  if (docs.length === 0) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 6;
    td.className = "meta";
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
    titleDiv.textContent = d.filename;
    nameTd.appendChild(titleDiv);

    if (d.source_url) {
      const link = document.createElement("a");
      link.href = d.source_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.className = "doc-sublink";
      link.textContent = d.source_url;
      nameTd.appendChild(link);
    } else if (d.size) {
      const sizeSub = document.createElement("div");
      sizeSub.className = "doc-sublink";
      sizeSub.textContent = `ขนาด ${Math.max(1, Math.round(d.size / 1024))} KB`;
      nameTd.appendChild(sizeSub);
    }

    const st = document.createElement("td");
    st.className = "col-status";
    const badge = document.createElement("span");
    badge.className = `status ${d.status}`;
    badge.textContent = STATUS_LABEL[d.status] || d.status;
    st.appendChild(badge);
    if (d.error) {
      const err = document.createElement("div");
      err.className = "error";
      err.textContent = d.error;
      st.appendChild(err);
    }

    const ch = document.createElement("td");
    ch.className = "col-chunks";
    if (d.status === "ready") {
      let detail = `${d.chunks} ชิ้น`;
      if (d.ocr_pages > 0) detail += ` · OCR ${d.ocr_pages} หน้า`;
      if (d.note) detail += ` · ${d.note}`;
      ch.textContent = detail;
    } else {
      ch.textContent = "-";
    }

    const who = document.createElement("td");
    who.className = "col-owner";
    who.textContent = d.owner;

    const when = document.createElement("td");
    when.className = "col-date";
    when.textContent = fmtDate(d.created_at);

    const act = document.createElement("td");
    act.className = "col-act";
    if (d.can_delete) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "danger";
      btn.textContent = "ลบ";
      btn.addEventListener("click", async () => {
        if (!confirm(`ลบเอกสาร "${d.filename}" ออกจากฐานความรู้?`)) return;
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
  tbody.replaceChildren();
  if (items.length === 0) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 3;
    td.className = "meta";
    td.textContent = "ไม่มีรายการไฟล์แนบ PDF ที่ติดสิทธิ์ robots.txt";
    tr.appendChild(td);
    tbody.appendChild(tr);
    return;
  }

  for (const item of items) {
    const tr = document.createElement("tr");
    const srcTd = document.createElement("td");
    srcTd.className = "col-src-page";
    if (item.from_page) {
      const a = document.createElement("a");
      a.href = item.from_page;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.className = "doc-sublink";
      a.textContent = item.from_page;
      srcTd.appendChild(a);
    } else {
      srcTd.textContent = "-";
    }

    const pdfTd = document.createElement("td");
    pdfTd.className = "col-pdf-file";
    const fileName = decodeURIComponent((item.url || "").split("/").pop() || "ไฟล์แนบ.pdf");
    const fnDiv = document.createElement("div");
    fnDiv.className = "doc-title";
    fnDiv.textContent = fileName;
    const subDiv = document.createElement("div");
    subDiv.className = "doc-sublink";
    subDiv.textContent = item.url;
    pdfTd.append(fnDiv, subDiv);

    const actTd = document.createElement("td");
    actTd.className = "col-act";
    const dlLink = document.createElement("a");
    dlLink.href = item.download_url || item.url;
    dlLink.target = "_blank";
    dlLink.rel = "noopener noreferrer";
    dlLink.className = "btn-link";
    dlLink.textContent = "ดาวน์โหลด PDF";
    actTd.appendChild(dlLink);

    tr.append(srcTd, pdfTd, actTd);
    tbody.appendChild(tr);
  }
}

$("#open-kb").addEventListener("click", () => openKb().catch((err) => alert(err.message)));

$("#kb-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const files = Array.from($("#kb-file").files);
  if (files.length === 0) return;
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
    st.textContent = `ดึงสำเร็จ: เพิ่มใหม่ ${res.added} หน้า, ข้ามหน้าเดิม ${res.skipped_unchanged} หน้า, ลิงก์ PDF ติด robots.txt ${res.blocked_count} รายการ`;
  } catch (err) {
    $("#kb-msg").textContent = err.message;
  } finally {
    kbIsCrawling = false;
    btn.disabled = false;
    btn.textContent = "ดึงข้อมูลใหม่";
    await loadKb();
  }
});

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
  if (tab === "users") loadUsers().catch((e) => ($("#st-msg").textContent = e.message));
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

  updatePresetButtonLabel();
}

if ($("#st-llm-provider")) $("#st-llm-provider").addEventListener("change", syncProviderBoxes);
if ($("#st-emb-provider")) $("#st-emb-provider").addEventListener("change", syncProviderBoxes);
if ($("#st-ocr-provider")) $("#st-ocr-provider").addEventListener("change", syncProviderBoxes);

function fillSelectWithModels(selectEl, models, currentValue, filterFn) {
  if (!selectEl) return;
  selectEl.replaceChildren();
  // รองรับทั้งกรณีที่ส่งมาเป็น Array ตรงๆ หรือเป็น Object { models: [...] }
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
  setSettingsTab("models");
  $("#st-msg").textContent = "";
  $("#st-ok").hidden = true;
  if ($("#st-test-llm-res")) $("#st-test-llm-res").hidden = true;
  if ($("#st-test-emb-res")) $("#st-test-emb-res").hidden = true;
  if ($("#st-test-ocr-res")) $("#st-test-ocr-res").hidden = true;
  if (chats.length === 0) await loadChats().catch(() => {});
  renderChatList();
  const s = await api("GET", "/settings");
  populateSettingsForm(s);
  renderConnectionsList(s);
}

function populateSettingsForm(s) {
  matchaModelsCache = Array.isArray(s.matcha_models)
    ? s.matcha_models
    : (s.matcha_models && s.matcha_models.models) || [];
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
  if ($("#st-custom-url")) $("#st-custom-url").value = s.custom_base_url || "http://localhost:11434/v1";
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

  $("#st-ocr-provider").value = s.ocr_provider || "tesseract";
  fillSelectWithModels(
    $("#st-ocr-model"),
    matchaModelsCache,
    s.ocr_vision_model || "ict-vllm/typhoon-ocr-1-5",
    (m) => m.toLowerCase().includes("ocr") || m.toLowerCase().includes("vl") || m.toLowerCase().includes("4o") || m.toLowerCase().includes("vision")
  );

  $("#st-search-domains").value = s.search_allowed_domains || "";
  $("#st-crawl-domains").value = (s.crawl_domains || []).join(", ");
  $("#st-rebuild-warn").hidden = !s.needs_rebuild;
  syncProviderBoxes();
  renderTablesSettings(s.tables || []);
  renderConnectionsList(s);
}

function renderTablesSettings(tables) {
  const box = $("#st-tables-list");
  if (!box) return;
  box.replaceChildren();
  if (tables.length === 0) {
    const empty = document.createElement("div");
    empty.className = "meta";
    empty.textContent = "ยังไม่มีไฟล์ตาราง (Excel / CSV) ในฐานความรู้";
    box.appendChild(empty);
    return;
  }

  for (const t of tables) {
    const row = document.createElement("div");
    row.className = "st-table-item";
    const head = document.createElement("div");
    head.className = "doc-title";
    head.textContent = `${t.source} ${t.sheet ? "(" + t.sheet + ")" : ""} — ${t.row_count} แถว [ตาราง ${t.table_name}]`;

    const sub = document.createElement("div");
    sub.className = "meta";
    sub.textContent = "เลือกคอลัมน์ที่เป็นข้อความยาว เพื่อนำมาหั่นทำเวกเตอร์ค้นหาความหมาย:";

    const colsWrap = document.createElement("div");
    colsWrap.className = "st-cols-wrap";
    const selectedSet = new Set(t.text_columns || []);
    const checks = [];

    for (const c of t.columns || []) {
      const lbl = document.createElement("label");
      lbl.className = "st-col-chk";
      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.value = c.orig;
      chk.checked = selectedSet.has(c.orig) || selectedSet.has(c.sql);
      checks.push(chk);
      lbl.append(chk, document.createTextNode(` ${c.orig} (${c.type})`));
      colsWrap.appendChild(lbl);
    }

    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.className = "btn-secondary";
    saveBtn.textContent = "บันทึกคอลัมน์และสร้างเวกเตอร์ตารางนี้ใหม่";
    saveBtn.addEventListener("click", async () => {
      saveBtn.disabled = true;
      const chosen = checks.filter((c) => c.checked).map((c) => c.value);
      try {
        await api("PUT", `/settings/tables/${t.table_name}`, { text_columns: chosen });
        $("#st-ok").textContent = `อัปเดตคอลัมน์ของตาราง ${t.source} และส่งเข้าคิวสร้างเวกเตอร์ใหม่แล้ว`;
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
  $("#open-settings").addEventListener("click", () => openSettings().catch((err) => alert(err.message)));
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
    const payload = {
      ...collectFormModelParams(),
      temperature: Number($("#st-temperature").value),
      chunk_size: size,
      chunk_overlap: overlap,
      top_k: Number($("#st-top-k").value),
      kb_max_distance: Number($("#st-max-dist").value),
      search_allowed_domains: $("#st-search-domains").value.trim(),
      crawl_domains: $("#st-crawl-domains").value.split(",").map((d) => d.trim()).filter(Boolean),
    };
    try {
      const updated = await api("PUT", "/settings", payload);
      populateSettingsForm(updated);
      $("#st-ok").textContent = "บันทึกการตั้งค่าเรียบร้อยแล้ว";
      $("#st-ok").hidden = false;
    } catch (err) {
      $("#st-msg").textContent = err.message;
    }
  });
}

async function triggerRebuildAll() {
  if (!confirm("ต้องการสร้างเวกเตอร์ค้นหาใหม่ทั้งหมดตามค่า Embedding/Chunk ปัจจุบันใช่หรือไม่?")) return;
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

// ---------- Connections & Users Modals ----------
function renderConnectionsList(s) {
  const box = $("#conn-list");
  if (!box) return;
  box.replaceChildren();
  const activeProv = s.llm_provider || "matcha";

  for (const c of s.connections || []) {
    const row = document.createElement("div");
    row.className = "conn-row";

    const info = document.createElement("div");
    info.className = "conn-info";
    const urlDiv = document.createElement("div");
    urlDiv.className = "conn-url";
    urlDiv.textContent = c.url || c.name;
    const subDiv = document.createElement("div");
    subDiv.className = "conn-meta";
    subDiv.textContent = `${c.name} · ${c.api_type} · ${c.has_key ? "API Key: ตั้งค่าแล้ว (" + c.masked_key + ")" : "ยังไม่ได้ตั้ง API Key"}`;
    info.append(urlDiv, subDiv);

    const actions = document.createElement("div");
    actions.className = "conn-actions";

    const gearBtn = document.createElement("button");
    gearBtn.type = "button";
    gearBtn.className = "sb-icon-btn";
    gearBtn.textContent = "⚙️";
    gearBtn.title = "Edit Connection";
    gearBtn.addEventListener("click", () => openConnModal(c));

    const toggleLbl = document.createElement("label");
    toggleLbl.className = "switch";
    toggleLbl.title = "คลิกเพื่อเลือกเป็น Active LLM Provider";
    const chk = document.createElement("input");
    chk.type = "checkbox";
    chk.checked = c.id === activeProv;
    chk.addEventListener("change", () => {
      $("#st-llm-provider").value = c.id;
      syncProviderBoxes();
      $("#settings-form").requestSubmit();
    });
    const slider = document.createElement("span");
    slider.className = "slider";
    toggleLbl.append(chk, slider);

    actions.append(gearBtn, toggleLbl);
    row.append(info, actions);
    box.appendChild(row);
  }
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
      alert(err.message);
    }
  });
}

function timeAgo(ts) {
  if (!ts) return "-";
  const sec = Math.max(1, Math.floor(Date.now() / 1000 - ts));
  if (sec < 60) return "a few seconds ago";
  if (sec < 3600) return `${Math.floor(sec / 60)} minutes ago`;
  if (sec < 86400) return `${Math.floor(sec / 3600)} hours ago`;
  return `${Math.floor(sec / 86400)} days ago`;
}

function fmtDateEn(ts) {
  if (!ts) return "-";
  return new Date(ts * 1000).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

function renderUsersTable() {
  const tbody = $("#users-rows");
  if (!tbody) return;
  tbody.replaceChildren();
  const q = ($("#users-search") ? $("#users-search").value : "").trim().toLowerCase();
  const list = q
    ? usersListCache.filter((u) => u.username.toLowerCase().includes(q) || (u.email || "").toLowerCase().includes(q))
    : usersListCache;

  if ($("#badge-users")) $("#badge-users").textContent = String(usersListCache.length);
  if ($("#users-count-num")) $("#users-count-num").textContent = String(usersListCache.length);

  for (const u of list) {
    const tr = document.createElement("tr");
    const tdName = document.createElement("td");
    const nameWrap = document.createElement("div");
    nameWrap.className = "user-cell-name";
    const av = document.createElement("span");
    av.className = "avatar-circle sm";
    av.textContent = u.username.slice(0, 2).toUpperCase();
    const nm = document.createElement("strong");
    nm.textContent = u.username;
    nameWrap.append(av, nm);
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
        alert(err.message);
      }
    });
    tdRole.appendChild(roleBtn);

    const tdEmail = document.createElement("td");
    tdEmail.className = "meta";
    tdEmail.textContent = u.email || `${u.username.toLowerCase()}@local`;

    const tdActive = document.createElement("td");
    tdActive.className = "meta";
    tdActive.textContent = timeAgo(u.last_active);

    const tdCreated = document.createElement("td");
    tdCreated.className = "meta";
    tdCreated.textContent = fmtDateEn(u.created_at);

    const tdAct = document.createElement("td");
    tdAct.className = "col-act";
    const editBtn = iconButton("✎", "Edit User", () => openUserModal(u));
    const delBtn = iconButton("🗑", "Delete User", async () => {
      if (!confirm(`ลบผู้ใช้ "${u.username}" ออกจากระบบถาวร?`)) return;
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
  renderUsersTable();
}

if ($("#users-search")) $("#users-search").addEventListener("input", renderUsersTable);

function openUserModal(u) {
  const isEdit = Boolean(u);
  $("#edit-user-id").value = isEdit ? String(u.id) : "";
  $("#modal-user-title").textContent = isEdit ? "Edit User" : "Add User";
  $("#edit-user-header").hidden = !isEdit;
  $("#btn-signout-devices").hidden = !isEdit;

  if (isEdit) {
    $("#edit-user-avatar").textContent = u.username.slice(0, 1).toUpperCase();
    $("#edit-user-name-display").textContent = u.username;
    $("#edit-user-created-display").textContent = `Created at ${fmtDateEn(u.created_at)}`;
    $("#edit-user-role").value = u.is_admin ? "admin" : "user";
    $("#edit-user-username").value = u.username;
    $("#edit-user-email").value = u.email || "";
    $("#edit-user-password").value = "";
    $("#edit-user-password").required = false;
  } else {
    $("#edit-user-role").value = "user";
    $("#edit-user-username").value = "";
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
      alert("ออกจากระบบในทุกอุปกรณ์ของผู้ใช้นี้เรียบร้อยแล้ว");
    } catch (err) {
      alert(err.message);
    }
  });
}

if ($("#form-user")) {
  $("#form-user").addEventListener("submit", async (e) => {
    e.preventDefault();
    const uid = $("#edit-user-id").value;
    const is_admin = $("#edit-user-role").value === "admin";
    const username = $("#edit-user-username").value.trim();
    const email = $("#edit-user-email").value.trim();
    const pw = $("#edit-user-password").value;
    try {
      if (uid) {
        await api("PATCH", `/users/${uid}`, { username, email, is_admin, new_password: pw || null });
      } else {
        await api("POST", "/users", { username, email, password: pw, is_admin });
      }
      $("#modal-user").hidden = true;
      await loadUsers();
    } catch (err) {
      alert(err.message);
    }
  });
}

// ---------- เริ่มทำงาน ----------
(async function boot() {
  try {
    setSidebarCollapsed(false);
    const user = await api("GET", "/me");
    await enterApp(user);
  } catch (err) {
    console.error("Boot error:", err);
    showAuth();
  }
})();
