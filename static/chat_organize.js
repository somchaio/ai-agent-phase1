/* =========================================================================
 * static/chat_organize.js — ระบบปักหมุดห้องแชท (📌 Pinned) และจัดโฟลเดอร์หมวดหมู่แชท (📁 Folders)
 * แยกเป็นโมดูลอิสระตามสถาปัตยกรรม Phase 3 Round 4 โดยไม่แก้ static/app.js เดิม
 * ========================================================================= */
(function () {
  let collapsedFolders = {};
  try {
    collapsedFolders = JSON.parse(localStorage.getItem("chat_folders_collapsed") || "{}") || {};
  } catch (_) {
    collapsedFolders = {};
  }

  function saveCollapsedState() {
    try {
      localStorage.setItem("chat_folders_collapsed", JSON.stringify(collapsedFolders));
    } catch (_) {}
  }

  function ensureChatOrganizeStyles() {
    if (document.getElementById("chat-organize-styles")) return;
    const st = document.createElement("style");
    st.id = "chat-organize-styles";
    st.textContent = `
      .sb-group-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding: 6px 10px 3px;
        margin-top: 6px;
        font-size: 11.5px;
        font-weight: 700;
        color: #9ca3af;
        letter-spacing: 0.02em;
        user-select: none;
      }
      .sb-group-header.clickable { cursor: pointer; border-radius: 6px; }
      .sb-group-header.clickable:hover { background: rgba(255,255,255,0.06); color: #e5e7eb; }
      .chat-item .chat-item-actions { opacity: 0.25; transition: opacity 0.15s ease; }
      .chat-item:hover .chat-item-actions { opacity: 1; }
      .chat-pin-active { color: #fbbf24 !important; opacity: 1 !important; }
    `;
    document.head.appendChild(st);
  }

  function buildChatRowElement(ch) {
    const row = document.createElement("div");
    row.className = `chat-item${ch.id === currentChatId ? " active" : ""}`;
    row.dataset.id = ch.id;
    row.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:4px";

    const titleSpan = document.createElement("span");
    titleSpan.className = "title chat-item-title sb-text";
    titleSpan.style.cssText = "flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap";
    titleSpan.textContent = (ch.is_pinned ? "📌 " : "") + (ch.title || "แชทใหม่");
    titleSpan.title = ch.folder_name ? `[โฟลเดอร์: ${ch.folder_name}] ${ch.title}` : ch.title || "แชทใหม่";
    titleSpan.addEventListener("click", () => openChat(ch.id, ch.title));

    const acts = document.createElement("div");
    acts.className = "actions chat-item-actions sb-text";
    acts.style.cssText = "display:inline-flex;gap:1px;flex-shrink:0";

    const makeBtn = (txt, title, extraCls = "") => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = `icon-btn sb-icon-btn ${extraCls}`.trim();
      b.title = title;
      b.textContent = txt;
      b.style.cssText = "background:transparent;border:none;color:#9ca3af;padding:2px 4px;font-size:11.5px;cursor:pointer";
      return b;
    };

    // 1. ปุ่มปักหมุด / เลิกปักหมุด
    const pinBtn = makeBtn("📌", ch.is_pinned ? "ถอนปักหมุดแชทนี้" : "ปักหมุดไว้บนสุด", ch.is_pinned ? "chat-pin-active" : "");
    pinBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      try {
        const res = await api("PATCH", `/chats/${ch.id}/organize`, { is_pinned: !ch.is_pinned });
        ch.is_pinned = res.is_pinned;
        renderOrganizedChatList();
      } catch (err) {
        uiAlert(err.message);
      }
    });

    // 2. ปุ่มจัดเข้าโฟลเดอร์หมวดหมู่
    const folderBtn = makeBtn("📁", ch.folder_name ? `ย้ายโฟลเดอร์ (ปัจจุบัน: ${ch.folder_name})` : "จัดเข้าโฟลเดอร์หมวดหมู่");
    folderBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const existingFolders = [...new Set((chatsCache || []).map((c) => c.folder_name).filter(Boolean))];
      const hint = existingFolders.length ? ` (โฟลเดอร์ที่มีอยู่: ${existingFolders.join(", ")})` : "";
      const nextFolder = await uiPrompt(
        `ระบุชื่อโฟลเดอร์หมวดหมู่${hint}\n(เว้นว่างเพื่อนำออกจากโฟลเดอร์):`,
        ch.folder_name || "",
        "📁 จัดหมวดหมู่โฟลเดอร์แชท",
        "เช่น งานการเงิน, โครงการ AI, รายงานประจำเดือน"
      );
      if (nextFolder === null) return;
      try {
        const res = await api("PATCH", `/chats/${ch.id}/organize`, { folder_name: nextFolder.trim() });
        ch.folder_name = res.folder_name;
        renderOrganizedChatList();
      } catch (err) {
        uiAlert(err.message);
      }
    });

    // 3. ปุ่มเปลี่ยนชื่อเดิม
    const renBtn = makeBtn("✎", "เปลี่ยนชื่อแชท");
    renBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const next = await uiPrompt("ตั้งชื่อหัวข้อสนทนาใหม่:", ch.title, "เปลี่ยนชื่อแชท");
      if (!next || !next.trim()) return;
      try {
        const res = await api("PATCH", `/chats/${ch.id}`, { title: next.trim() });
        ch.title = res.title;
        if (currentChatId === ch.id && $("#chat-title")) $("#chat-title").textContent = res.title;
        renderOrganizedChatList();
      } catch (err) {
        uiAlert(err.message);
      }
    });

    // 4. ปุ่มลบเดิม
    const delBtn = makeBtn("🗑", "ลบแชทนี้", "danger");
    delBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const ok = await uiConfirm(`ต้องการลบแชท "${ch.title}" ใช่หรือไม่?`, "ยืนยันการลบแชท");
      if (!ok) return;
      try {
        await api("DELETE", `/chats/${ch.id}`);
        chatsCache = chatsCache.filter((x) => x.id !== ch.id);
        if (currentChatId === ch.id) newChat();
        else renderOrganizedChatList();
      } catch (err) {
        uiAlert(err.message);
      }
    });

    acts.append(pinBtn, folderBtn, renBtn, delBtn);
    row.append(titleSpan, acts);
    return row;
  }

  function renderOrganizedChatList() {
    ensureChatOrganizeStyles();
    const nav = $("#chat-list");
    if (!nav) return;
    nav.replaceChildren();

    const list = Array.isArray(chatsCache) ? [...chatsCache] : [];
    if (!list.length) return;

    // ซ่อนหัวข้อ "Recent ▾" เดิมถ้าเรามีหัวข้อกลุ่มในรายการแล้ว
    const staticHead = document.querySelector(".sb-section-head");
    if (staticHead) staticHead.hidden = true;

    const pinned = list.filter((c) => c.is_pinned);
    const unpinned = list.filter((c) => !c.is_pinned);

    // 1) กลุ่มปักหมุด (แสดงบนสุดเสมอ)
    if (pinned.length) {
      const pHead = document.createElement("div");
      pHead.className = "sb-group-header sb-text";
      pHead.innerHTML = `<span>📌 ปักหมุด (${pinned.length})</span>`;
      nav.appendChild(pHead);
      for (const ch of pinned) {
        nav.appendChild(buildChatRowElement(ch));
      }
    }

    // 2) กลุ่มโฟลเดอร์หมวดหมู่ (พับ/กางได้)
    const byFolder = new Map();
    const generalChats = [];
    for (const ch of unpinned) {
      const fn = (ch.folder_name || "").trim();
      if (fn) {
        if (!byFolder.has(fn)) byFolder.set(fn, []);
        byFolder.get(fn).push(ch);
      } else {
        generalChats.push(ch);
      }
    }

    const sortedFolders = Array.from(byFolder.keys()).sort((a, b) => a.localeCompare(b, "th"));
    for (const fName of sortedFolders) {
      const items = byFolder.get(fName) || [];
      const isCol = Boolean(collapsedFolders[fName]);
      const fHead = document.createElement("div");
      fHead.className = "sb-group-header clickable sb-text";
      fHead.innerHTML = `<span>${isCol ? "▸" : "▾"} 📁 ${escapeHtml(fName)}</span><span>${items.length}</span>`;
      fHead.addEventListener("click", () => {
        collapsedFolders[fName] = !collapsedFolders[fName];
        saveCollapsedState();
        renderOrganizedChatList();
      });
      nav.appendChild(fHead);

      if (!isCol) {
        for (const ch of items) {
          nav.appendChild(buildChatRowElement(ch));
        }
      }
    }

    // 3) แชทล่าสุดทั่วไปที่ไม่ได้อยู่ในโฟลเดอร์
    if (generalChats.length) {
      const rHead = document.createElement("div");
      rHead.className = "sb-group-header sb-text";
      rHead.innerHTML = `<span>💬 ล่าสุด (${generalChats.length})</span>`;
      nav.appendChild(rHead);
      for (const ch of generalChats) {
        nav.appendChild(buildChatRowElement(ch));
      }
    }
  }

  function initChatOrganizer() {
    ensureChatOrganizeStyles();
    if (typeof window.renderChatList === "function") {
      window.renderChatList = renderOrganizedChatList;
      renderOrganizedChatList();
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initChatOrganizer);
  } else {
    initChatOrganizer();
  }
})();
