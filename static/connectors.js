/* =========================================================================
 * static/connectors.js — โมดูลเสริมส่วนเชื่อมต่อข้อมูลภายนอก (แยกจาก static/app.js)
 * รอบที่ 1: ระบบซิงก์ตารางจาก Google Sheets (Public Link & Service Account JSON)
 * รักษามาตรฐาน RBAC 3 ระดับ (Admin / Knowledge Editor / User)
 * ========================================================================= */
(function () {
  let sheetsSourcesCache = [];
  let sheetsServiceAccount = { configured: false, client_email: "", project_id: "" };
  let sheetsPollTimer = null;

  function ensureSheetsTabInKbView() {
    const tabsWrap = $("#kb-view .kb-tabs");
    const blockedBtn = $("#tab-btn-blocked");
    if (!tabsWrap || $("#tab-btn-sheets")) return;

    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = "tab-btn-sheets";
    btn.className = "kb-tab";
    btn.dataset.tab = "sheets";
    btn.innerHTML = '📊 Google Sheets <span id="badge-sheets" class="kb-badge">0</span>';

    if (blockedBtn) {
      tabsWrap.insertBefore(btn, blockedBtn);
    } else {
      tabsWrap.appendChild(btn);
    }

    const kbBody = $("#kb-view .kb-body");
    if (kbBody && !$("#kb-panel-sheets")) {
      const sec = document.createElement("section");
      sec.id = "kb-panel-sheets";
      sec.className = "kb-panel";
      sec.hidden = true;
      sec.innerHTML = `
        <div id="kb-sheets-card" class="kb-card">
          <div class="st-head-between" style="flex-wrap:wrap;gap:8px">
            <div>
              <div class="kb-card-title">📊 เชื่อมต่อและซิงก์ตารางข้อมูลจาก Google Sheets เข้าฐานข้อมูล SQL</div>
              <div class="meta">นำเข้าเป็นตารางอ่านอย่างเดียว (tables.sqlite) รองรับการตั้งคำอธิบายคอลัมน์ (Data Dictionary) และระบบพรางข้อมูลส่วนบุคคล (PDPA) อัตโนมัติ</div>
            </div>
            <div id="kb-sheets-sa-pill"></div>
          </div>

          <form id="kb-sheets-form" style="margin-top:12px;display:flex;flex-direction:column;gap:10px">
            <div class="reg-name-row">
              <div class="st-row" style="margin:0">
                <label for="gs-url">1. ลิงก์ Google Sheets (วางลิงก์แล้วกดดึงรายชื่อแท็บ) *</label>
                <div style="display:flex;gap:6px">
                  <input id="gs-url" type="url" maxlength="600" required placeholder="https://docs.google.com/spreadsheets/d/..." style="flex:1">
                  <button type="button" id="gs-fetch-tabs-btn" class="btn-secondary" style="white-space:nowrap">🔍 ดึงรายชื่อแท็บ</button>
                </div>
              </div>
              <div class="st-row" style="margin:0">
                <label for="gs-title">2. ชื่อชุดข้อมูล / ชื่อตารางแสดงผล *</label>
                <input id="gs-title" type="text" maxlength="120" required placeholder="เช่น รายงานค่าใช้ไฟฟ้า">
              </div>
            </div>

            <div class="st-row" style="margin:0">
              <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;margin-bottom:4px">
                <label style="margin:0">3. เลือกแท็บชีตที่ต้องการซิงก์ (ติ๊กเลือกได้หลายแท็บ)</label>
                <div style="display:flex;align-items:center;gap:10px">
                  <label style="display:inline-flex;align-items:center;gap:5px;font-size:12.5px;font-weight:600;cursor:pointer;margin:0">
                    <input type="checkbox" id="gs-check-all" checked style="width:auto;margin:0">
                    <span>เลือกทั้งหมด</span>
                  </label>
                  <span id="gs-tabs-summary" class="kb-badge">ทุกแท็บในไฟล์</span>
                </div>
              </div>
              <div id="gs-tabs-box" style="border:1px solid var(--border,#e5e7eb);border-radius:8px;padding:8px 10px;max-height:150px;overflow-y:auto;background:var(--bg-soft,#f9fafb)">
                <div class="meta">กดปุ่ม <b>🔍 ดึงรายชื่อแท็บ</b> ด้านบนเพื่อแสดงรายชื่อแท็บทั้งหมดให้ติ๊กเลือก (หากไม่กด ระบบจะซิงก์ทุกแท็บให้อัตโนมัติ)</div>
              </div>
            </div>

            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px;align-items:end">
              <div class="st-row" style="margin:0">
                <label for="gs-auth-mode">วิธีเข้าถึงข้อมูล</label>
                <select id="gs-auth-mode">
                  <option value="auto">อัตโนมัติ (Public ก่อน -> Service Account)</option>
                  <option value="public">ลิงก์สาธารณะ (Anyone with link)</option>
                  <option value="service_account">Service Account ภายในองค์กร</option>
                </select>
              </div>
              <div class="st-row" style="margin:0">
                <label for="gs-interval">ตั้งเวลาซิงก์อัตโนมัติ</label>
                <select id="gs-interval">
                  <option value="0">ซิงก์เมื่อกดปุ่มเท่านั้น (Manual)</option>
                  <option value="1">อัตโนมัติทุก 1 ชั่วโมง</option>
                  <option value="6">อัตโนมัติทุก 6 ชั่วโมง</option>
                  <option value="12">อัตโนมัติทุก 12 ชั่วโมง</option>
                  <option value="24" selected>อัตโนมัติทุกวัน (24 ชั่วโมง)</option>
                </select>
              </div>
              <div>
                <button type="submit" id="gs-submit-btn" class="primary" style="width:100%">+ เชื่อมต่อและซิงก์ข้อมูล</button>
              </div>
            </div>
          </form>
          <div id="gs-status-msg" class="st-test-res" hidden style="margin-top:10px"></div>
        </div>

        <div class="kb-table-wrap">
          <table class="kb-table">
            <thead>
              <tr>
                <th>ชื่อชุดข้อมูล / ลิงก์ชีต</th>
                <th>แท็บที่ซิงก์</th>
                <th>สถานะล่าสุด</th>
                <th>จำนวนแถว</th>
                <th>ซิงก์อัตโนมัติ</th>
                <th>ซิงก์ล่าสุด</th>
                <th class="col-act">จัดการ</th>
              </tr>
            </thead>
            <tbody id="kb-rows-sheets"></tbody>
          </table>
        </div>
      `;
      kbBody.appendChild(sec);

      let lastFetchedSheetUrl = "";
      let loadedTabsList = [];

      const updateTabsSelectionState = () => {
        const checkAll = $("#gs-check-all");
        const summary = $("#gs-tabs-summary");
        const cbs = Array.from(document.querySelectorAll("#gs-tabs-box .gs-tab-cb"));
        if (!cbs.length) {
          if (checkAll) {
            checkAll.checked = true;
            checkAll.indeterminate = false;
          }
          if (summary) summary.textContent = "ทุกแท็บในไฟล์";
          return;
        }
        const checkedCount = cbs.filter((cb) => cb.checked).length;
        if (checkAll) {
          checkAll.checked = checkedCount === cbs.length;
          checkAll.indeterminate = checkedCount > 0 && checkedCount < cbs.length;
        }
        if (summary) {
          summary.textContent = checkedCount === cbs.length
            ? `เลือกทั้งหมด (${cbs.length} แท็บ)`
            : `เลือก ${checkedCount} / ${cbs.length} แท็บ`;
        }
      };

      const resetTabsBox = () => {
        loadedTabsList = [];
        lastFetchedSheetUrl = "";
        const box = $("#gs-tabs-box");
        if (box) {
          box.innerHTML = `<div class="meta">กดปุ่ม <b>🔍 ดึงรายชื่อแท็บ</b> ด้านบนเพื่อแสดงรายชื่อแท็บทั้งหมดให้ติ๊กเลือก (หากไม่กด ระบบจะซิงก์ทุกแท็บให้อัตโนมัติ)</div>`;
        }
        updateTabsSelectionState();
      };

      $("#gs-check-all").addEventListener("change", (e) => {
        const cbs = document.querySelectorAll("#gs-tabs-box .gs-tab-cb");
        cbs.forEach((cb) => {
          cb.checked = e.target.checked;
        });
        updateTabsSelectionState();
      });

      const fetchTabsIntoCheckboxes = async (silentIfEmpty = false) => {
        const rawUrl = ($("#gs-url")?.value || "").trim();
        const msgBox = $("#gs-status-msg");
        if (!rawUrl || !rawUrl.includes("/spreadsheets/d/")) {
          if (!silentIfEmpty && msgBox) {
            msgBox.hidden = false;
            msgBox.classList.add("is-err");
            msgBox.textContent = "✕ กรุณาวางลิงก์ Google Sheets ให้ถูกต้องก่อนกดดึงรายชื่อแท็บ";
          }
          return;
        }
        const fBtn = $("#gs-fetch-tabs-btn");
        const box = $("#gs-tabs-box");
        if (fBtn) {
          fBtn.disabled = true;
          fBtn.textContent = "⏳ กำลังอ่านแท็บ...";
        }
        if (msgBox) {
          msgBox.hidden = false;
          msgBox.classList.remove("is-err");
          msgBox.textContent = "⏳ กำลังตรวจสอบรายชื่อแท็บชีตทั้งหมดในไฟล์...";
        }
        try {
          const info = await api("POST", "/sheets/tabs", {
            sheet_url: rawUrl,
            auth_mode: $("#gs-auth-mode").value,
          });
          lastFetchedSheetUrl = rawUrl;
          loadedTabsList = info.tabs || [];
          box.replaceChildren();

          if (!loadedTabsList.length) {
            box.innerHTML = `<div class="meta">ไม่พบรายชื่อแท็บย่อย ระบบจะซิงก์ทั้งไฟล์ให้อัตโนมัติ</div>`;
            updateTabsSelectionState();
            return;
          }

          const grid = document.createElement("div");
          grid.style.cssText = "display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:6px";

          const hasUrlGidMatch = Boolean(
            info.url_gid && loadedTabsList.some((t) => t.gid && String(t.gid) === String(info.url_gid))
          );

          for (const t of loadedTabsList) {
            const lbl = document.createElement("label");
            lbl.style.cssText = "display:flex;align-items:center;gap:6px;padding:5px 8px;border:1px solid var(--border,#e5e7eb);border-radius:6px;background:var(--bg,#fff);cursor:pointer;font-size:13px;margin:0;overflow:hidden";
            const cb = document.createElement("input");
            cb.type = "checkbox";
            cb.className = "gs-tab-cb";
            cb.value = t.title;
            cb.style.cssText = "width:auto;margin:0;flex-shrink:0";
            cb.checked = hasUrlGidMatch ? String(t.gid) === String(info.url_gid) : true;
            cb.addEventListener("change", updateTabsSelectionState);

            const span = document.createElement("span");
            span.textContent = t.title;
            span.title = t.title;
            span.style.cssText = "overflow:hidden;text-overflow:ellipsis;white-space:nowrap";

            lbl.append(cb, span);
            grid.appendChild(lbl);
          }
          box.appendChild(grid);
          updateTabsSelectionState();

          const titleInp = $("#gs-title");
          if (titleInp && !titleInp.value.trim()) {
            titleInp.value = info.document_title || (loadedTabsList.length === 1 ? loadedTabsList[0].title : "");
          }

          if (msgBox) {
            msgBox.hidden = false;
            msgBox.classList.remove("is-err");
            msgBox.textContent = `✓ พบทั้งหมด ${loadedTabsList.length} แท็บชีต — ติ๊กเลือกแท็บที่ต้องการ (หรือกดยกเลิก 'เลือกทั้งหมด' เพื่อเลือกเฉพาะบางแท็บ) แล้วกดซิงก์ได้เลยครับ`;
          }
        } catch (err) {
          if (msgBox) {
            msgBox.hidden = false;
            msgBox.classList.add("is-err");
            msgBox.textContent = `✕ ${err.message}`;
          }
        } finally {
          if (fBtn) {
            fBtn.disabled = false;
            fBtn.textContent = "🔍 ดึงรายชื่อแท็บ";
          }
        }
      };

      $("#gs-fetch-tabs-btn").addEventListener("click", () => fetchTabsIntoCheckboxes(false));
      $("#gs-url").addEventListener("change", () => {
        const u = ($("#gs-url").value || "").trim();
        if (u && u.includes("/spreadsheets/d/") && u !== lastFetchedSheetUrl) {
          fetchTabsIntoCheckboxes(true);
        }
      });

      $("#kb-sheets-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const btn = $("#gs-submit-btn");
        const msgBox = $("#gs-status-msg");
        const intervalVal = Number($("#gs-interval").value || 0);
        const cbs = Array.from(document.querySelectorAll("#gs-tabs-box .gs-tab-cb"));
        const checkedNames = cbs.filter((cb) => cb.checked).map((cb) => cb.value);

        if (cbs.length > 0 && checkedNames.length === 0) {
          if (msgBox) {
            msgBox.hidden = false;
            msgBox.classList.add("is-err");
            msgBox.textContent = "✕ กรุณาติ๊กเลือกอย่างน้อย 1 แท็บชีตที่ต้องการซิงก์";
          }
          return;
        }

        const isSyncAll = cbs.length === 0
          ? Boolean($("#gs-check-all")?.checked)
          : (checkedNames.length === cbs.length && cbs.length > 1);

        btn.disabled = true;
        if (msgBox) {
          msgBox.hidden = false;
          msgBox.classList.remove("is-err");
          msgBox.textContent = "⏳ กำลังดึงตารางจาก Google Sheets ตามแท็บที่เลือกและนำเข้าฐานข้อมูล SQL...";
        }
        try {
          const res = await api("POST", "/sheets", {
            title: $("#gs-title").value.trim(),
            sheet_url: $("#gs-url").value.trim(),
            sync_all_tabs: isSyncAll,
            sheet_names: isSyncAll ? [] : checkedNames,
            auth_mode: $("#gs-auth-mode").value,
            sync_enabled: intervalVal > 0,
            sync_interval_hours: intervalVal > 0 ? intervalVal : 24,
          });
          $("#gs-title").value = "";
          $("#gs-url").value = "";
          resetTabsBox();
          if (msgBox) {
            msgBox.hidden = false;
            msgBox.classList.remove("is-err");
            msgBox.textContent = `✓ ดึงข้อมูลสำเร็จ (${(res.rows || 0).toLocaleString()} แถว) — กำลังสร้างดัชนีตารางและเวกเตอร์อัตโนมัติ...`;
          }
          await loadSheetsSources();
          if (typeof loadKb === "function") loadKb();
        } catch (err) {
          if (msgBox) {
            msgBox.hidden = false;
            msgBox.classList.add("is-err");
            msgBox.textContent = `✕ ${err.message}`;
          }
        } finally {
          btn.disabled = false;
        }
      });
    }

    btn.addEventListener("click", () => {
      if (typeof setKbTab === "function") setKbTab("sheets");
      loadSheetsSources();
    });
  }

  function patchKbTabSwitcher() {
    if (typeof window.setKbTab !== "function" || window.setKbTab._sheetsPatched) return;
    const origSetKbTab = window.setKbTab;
    const wrapped = function (tab) {
      ensureSheetsTabInKbView();
      origSetKbTab(tab);
      const panel = $("#kb-panel-sheets");
      if (panel) panel.hidden = tab !== "sheets";
      const tabBtn = $("#tab-btn-sheets");
      if (tabBtn) {
        tabBtn.hidden = !canManageKbUser();
        tabBtn.classList.toggle("active", tab === "sheets");
      }
      if (tab === "sheets" && canManageKbUser()) {
        loadSheetsSources();
      }
    };
    wrapped._sheetsPatched = true;
    window.setKbTab = wrapped;
  }

  async function loadSheetsSources() {
    clearTimeout(sheetsPollTimer);
    sheetsPollTimer = null;
    ensureSheetsTabInKbView();
    const tabBtn = $("#tab-btn-sheets");
    if (tabBtn) tabBtn.hidden = !canManageKbUser();
    if (!canManageKbUser()) return;

    try {
      const data = await api("GET", "/sheets");
      sheetsSourcesCache = data.sources || [];
      sheetsServiceAccount = data.service_account || { configured: false, client_email: "" };
      if ($("#badge-sheets")) $("#badge-sheets").textContent = String(sheetsSourcesCache.length);
      renderServiceAccountPill();
      renderSheetsTable();

      const hasProcessing = sheetsSourcesCache.some((s) => s.doc_status === "processing");
      const panelVisible = $("#kb-panel-sheets") && !$("#kb-panel-sheets").hidden && !$("#kb-view").hidden;
      if (hasProcessing && panelVisible) {
        sheetsPollTimer = setTimeout(loadSheetsSources, 2000);
      }
    } catch (_) {}
  }

  function renderServiceAccountPill() {
    const box = $("#kb-sheets-sa-pill");
    if (!box) return;
    if (sheetsServiceAccount.configured) {
      box.innerHTML = `<span class="kb-badge" style="background:#dcfce7;color:#166534;padding:4px 10px" title="แชร์ชีตส่วนตัวให้ ${escapeHtml(sheetsServiceAccount.client_email)} เพื่อซิงก์ได้ทันที">🔑 Service Account: ${escapeHtml(sheetsServiceAccount.client_email)}</span>`;
    } else {
      box.innerHTML = `<span class="meta">ⓘ รองรับลิงก์สาธารณะทันที (ตั้งค่า Service Account สำหรับชีตภายในได้ที่ Settings → Connections)</span>`;
    }
  }

  function renderSheetsTable() {
    const tbody = $("#kb-rows-sheets");
    if (!tbody) return;
    tbody.replaceChildren();
    if ($("#badge-sheets")) $("#badge-sheets").textContent = String(sheetsSourcesCache.length);

    if (!sheetsSourcesCache.length) {
      const tr = document.createElement("tr");
      tr.innerHTML = `<td colspan="7" class="meta" style="text-align:center;padding:20px">ยังไม่มีรายการเชื่อมต่อ Google Sheets</td>`;
      tbody.appendChild(tr);
      return;
    }

    for (const s of sheetsSourcesCache) {
      const tr = document.createElement("tr");

      // 1. ชื่อและลิงก์
      const tdName = document.createElement("td");
      tdName.innerHTML = `
        <a href="${escapeHtml(s.sheet_url)}" target="_blank" rel="noopener noreferrer" class="doc-title">${escapeHtml(s.title)}</a>
        <div class="meta">${escapeHtml(s.doc_note || `รหัสตาราง: ${s.table_prefix}1`)}</div>
      `;

      // 2. แท็บที่ซิงก์
      const tdTab = document.createElement("td");
      tdTab.className = "meta";
      const sNames = Array.isArray(s.sheet_names) && s.sheet_names.length
        ? s.sheet_names
        : (s.sheet_name ? [s.sheet_name] : []);
      if (sNames.length === 1) {
        tdTab.textContent = `แท็บ: ${sNames[0]}`;
      } else if (sNames.length > 1) {
        const preview = sNames.slice(0, 2).join(", ");
        tdTab.textContent = sNames.length > 2
          ? `${sNames.length} แท็บ (${preview} +${sNames.length - 2})`
          : `${sNames.length} แท็บ (${preview})`;
        tdTab.title = sNames.join(", ");
      } else {
        tdTab.textContent = s.gid ? `gid=${s.gid}` : "ทุกแท็บ (.xlsx)";
      }

      // 3. สถานะล่าสุด
      const tdStatus = document.createElement("td");
      if (s.last_status === "failed" || s.doc_status === "failed") {
        const errTxt = s.doc_error || s.last_error || "ประมวลผลไม่สำเร็จ";
        tdStatus.innerHTML = `<span class="kb-badge warn" style="background:#fee2e2;color:#991b1b;white-space:nowrap">✕ ไม่สำเร็จ</span><div class="meta" style="color:#dc2626">${escapeHtml(errTxt)}</div>`;
      } else if (s.doc_status === "processing") {
        const pct = Number(s.progress?.percent || 20);
        const lbl = escapeHtml(s.progress?.label || "กำลังนำเข้าตาราง SQL...");
        tdStatus.innerHTML = `
          <div style="font-size:12px;color:#1d4ed8;font-weight:600;white-space:nowrap">⏳ ${lbl}</div>
          <div style="height:6px;background:#e5e7eb;border-radius:999px;margin-top:4px;overflow:hidden;min-width:140px">
            <div style="width:${pct}%;height:100%;background:#2563eb;transition:width 0.3s"></div>
          </div>
        `;
      } else {
        const subLbl = s.last_status === "unchanged" ? "ข้อมูลไม่เปลี่ยน" : "พร้อมใช้งาน";
        tdStatus.innerHTML = `<span class="kb-badge" style="background:#dcfce7;color:#166534;white-space:nowrap">✓ ${subLbl}</span>`;
      }

      // 4. จำนวนแถว
      const tdRows = document.createElement("td");
      tdRows.textContent = `${Number(s.row_count || 0).toLocaleString()} แถว`;

      // 5. สลับเปิด/ปิด Auto-Sync
      const tdAuto = document.createElement("td");
      const selAuto = document.createElement("select");
      selAuto.style.fontSize = "12px";
      selAuto.style.padding = "4px 8px";
      selAuto.style.width = "auto";
      [
        [0, "ปิด (Manual)"],
        [1, "ทุก 1 ชม."],
        [6, "ทุก 6 ชม."],
        [12, "ทุก 12 ชม."],
        [24, "ทุก 24 ชม."],
      ].forEach(([val, lbl]) => {
        const opt = document.createElement("option");
        opt.value = String(val);
        opt.textContent = lbl;
        selAuto.appendChild(opt);
      });
      selAuto.value = s.sync_enabled ? String(s.sync_interval_hours || 24) : "0";
      selAuto.addEventListener("change", async () => {
        const hrs = Number(selAuto.value || 0);
        try {
          const res = await api("PATCH", `/sheets/${s.id}`, {
            sync_enabled: hrs > 0,
            sync_interval_hours: hrs > 0 ? hrs : 24,
          });
          sheetsSourcesCache = res.sources || [];
          renderSheetsTable();
        } catch (err) {
          uiAlert(err.message, "อัปเดตเวลาซิงก์ไม่สำเร็จ");
        }
      });
      tdAuto.appendChild(selAuto);

      // 6. เวลาซิงก์ล่าสุด
      const tdTime = document.createElement("td");
      tdTime.className = "meta";
      tdTime.textContent = fmtDate(s.last_synced_at);

      // 7. ปุ่มจัดการ (ซิงก์ทันที / ไปตั้ง Data Dictionary / ลบ)
      const tdAct = document.createElement("td");
      tdAct.className = "col-act";
      const actWrap = document.createElement("div");
      actWrap.style.display = "inline-flex";
      actWrap.style.gap = "4px";

      const syncBtn = document.createElement("button");
      syncBtn.type = "button";
      syncBtn.className = "conn-gear-btn";
      syncBtn.title = "ดึงข้อมูลล่าสุดจาก Google Sheets เดี๋ยวนี้";
      syncBtn.textContent = "↻";
      syncBtn.addEventListener("click", async () => {
        syncBtn.disabled = true;
        try {
          const res = await api("POST", `/sheets/${s.id}/sync`);
          await loadSheetsSources();

          if (typeof loadKb === "function") loadKb();
          await uiAlert(
            res.action === "unchanged"
              ? "ข้อมูลในชีตยังตรงกับรอบล่าสุด ไม่มีการเปลี่ยนแปลงครับ"
              : `อัปเดตข้อมูลล่าสุดเรียบร้อยแล้ว (${(res.rows || 0).toLocaleString()} แถว)`,
            "ซิงก์ Google Sheets สำเร็จ ✓"
          );
        } catch (err) {
          uiAlert(err.message, "ซิงก์ไม่สำเร็จ");
        } finally {
          syncBtn.disabled = false;
        }
      });

      const dictBtn = document.createElement("button");
      dictBtn.type = "button";
      dictBtn.className = "conn-gear-btn";
      dictBtn.title = "กำหนดคำอธิบายความหมายคอลัมน์ (Data Dictionary)";
      dictBtn.textContent = "📖";
      dictBtn.addEventListener("click", () => {
        if (typeof openSettings === "function") openSettings("models");
      });

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "conn-gear-btn danger-hover";
      delBtn.title = "ยกเลิกการเชื่อมต่อและลบตารางนี้ออกจากระบบ";
      delBtn.textContent = "🗑";
      delBtn.addEventListener("click", async () => {
        const ok = await uiConfirm(`ยืนยันการลบตาราง "${s.title}" ออกจากคลังข้อมูล?`, "ลบ Google Sheets");
        if (!ok) return;
        try {
          const res = await api("DELETE", `/sheets/${s.id}`);
          sheetsSourcesCache = res.sources || [];
          renderSheetsTable();
          if (typeof loadKb === "function") loadKb();
        } catch (err) {
          uiAlert(err.message, "ลบรายการไม่สำเร็จ");
        }
      });

      actWrap.append(syncBtn, dictBtn, delBtn);
      tdAct.appendChild(actWrap);

      tr.append(tdName, tdTab, tdStatus, tdRows, tdAuto, tdTime, tdAct);
      tbody.appendChild(tr);
    }
  }

  // การ์ดตั้งค่า Google Service Account JSON ในหน้า Settings -> Connections (เฉพาะ Admin)
  async function ensureServiceAccountCardInConnections() {
    if (typeof isAdminUser !== "function" || !isAdminUser()) return;
    const connPanel = $("#st-panel-connections");
    if (!connPanel || $("#gs-sa-config-card")) return;

    const card = document.createElement("div");
    card.id = "gs-sa-config-card";
    card.className = "conn-card";
    card.style.marginTop = "14px";
    card.innerHTML = `
      <div class="st-head-between" style="flex-wrap:wrap;gap:8px">
        <div>
          <div class="conn-title">📊 Google Sheets Service Account (สำหรับซิงก์ชีตส่วนตัวภายในองค์กร)</div>
          <div class="conn-sub">วางเนื้อหาไฟล์ JSON ของ Google Cloud Service Account แล้วนำอีเมล <code>client_email</code> ไปกด Share (สิทธิ์ Viewer) บนชีตที่ต้องการ</div>
        </div>
        <div id="gs-sa-admin-status"></div>
      </div>
      <details style="margin-top:10px">
        <summary style="cursor:pointer;font-size:13px;font-weight:600;color:#1d4ed8">🔑 ตั้งค่าหรือเปลี่ยนคีย์ Service Account JSON</summary>
        <div style="margin-top:10px;display:flex;flex-direction:column;gap:8px">
          <textarea id="gs-sa-json-input" rows="5" placeholder='{"type": "service_account", "project_id": "...", "private_key": "-----BEGIN PRIVATE KEY-----...", "client_email": "...@....iam.gserviceaccount.com"}' style="width:100%;font-family:monospace;font-size:12px;padding:8px;border-radius:8px"></textarea>
          <div style="display:flex;justify-content:flex-end;gap:8px">
            <button type="button" id="btn-remove-gs-sa" class="btn-secondary">ลบคีย์ออก</button>
            <button type="button" id="btn-save-gs-sa" class="primary">💾 บันทึก Service Account</button>
          </div>
        </div>
      </details>
    `;
    connPanel.appendChild(card);

    const refreshAdminSaBadge = async () => {
      try {
        const data = await api("GET", "/sheets");
        const sa = data.service_account || {};
        sheetsServiceAccount = sa;
        const stBox = $("#gs-sa-admin-status");
        if (!stBox) return;
        if (sa.configured) {
          stBox.innerHTML = `
            <span class="kb-badge" style="background:#dcfce7;color:#166534;padding:4px 10px">✓ ตั้งค่าแล้ว: ${escapeHtml(sa.client_email)}</span>
            <button type="button" id="btn-copy-sa-email" class="btn-secondary" style="font-size:12px;padding:3px 8px;margin-left:6px">📋 คัดลอกอีเมล</button>
          `;
          $("#btn-copy-sa-email")?.addEventListener("click", async () => {
            await copyTextToClipboard(sa.client_email);
            $("#btn-copy-sa-email").textContent = "✓ คัดลอกแล้ว";
          });
        } else {
          stBox.innerHTML = `<span class="kb-badge warn">ยังไม่ได้ตั้งค่า (ใช้ได้เฉพาะลิงก์สาธารณะ)</span>`;
        }
      } catch (_) {}
    };

    $("#btn-save-gs-sa").addEventListener("click", async () => {
      const raw = ($("#gs-sa-json-input")?.value || "").trim();
      if (!raw) {
        uiAlert("กรุณาวางเนื้อหา JSON ของ Service Account ก่อนกดบันทึก", "ข้อมูลไม่ครบ");
        return;
      }
      try {
        await api("PUT", "/sheets/service-account", { service_account_json: raw });
        $("#gs-sa-json-input").value = "";
        await refreshAdminSaBadge();
        await uiAlert("บันทึก Google Service Account เรียบร้อยแล้ว สามารถคัดลอกอีเมลไปแชร์ชีตได้ทันทีครับ", "สำเร็จ ✓");
      } catch (err) {
        uiAlert(err.message, "บันทึก Service Account ไม่สำเร็จ");
      }
    });

    $("#btn-remove-gs-sa").addEventListener("click", async () => {
      const ok = await uiConfirm("ต้องการลบคีย์ Google Service Account ออกจากระบบใช่หรือไม่?", "ลบคีย์");
      if (!ok) return;
      try {
        await api("DELETE", "/sheets/service-account");
        await refreshAdminSaBadge();
      } catch (err) {
        uiAlert(err.message);
      }
    });

    refreshAdminSaBadge();
  }

  // ---------------------------------------------------------------
  // รอบที่ 2: Dropdown เลือกเว็บไซต์ตามโดเมนที่ Admin อนุญาต + Deep Crawler Options
  // ---------------------------------------------------------------
  let allowedCrawlDomainsCache = [];

  function upgradeCrawlUrlToSelect() {
    const curEl = $("#kb-crawl-url");
    if (!curEl) return null;
    if (curEl.tagName === "SELECT") return curEl;

    const sel = document.createElement("select");
    sel.id = "kb-crawl-url";
    sel.style.flex = "1";
    sel.setAttribute("aria-label", "เลือกเว็บไซต์หน่วยงานที่อนุญาตให้ดึงประกาศ");
    curEl.replaceWith(sel);
    return sel;
  }

  function populateCrawlDomainSelect(domains) {
    const sel = upgradeCrawlUrlToSelect();
    if (!sel) return;

    const cleanDomains = (Array.isArray(domains) ? domains : [])
      .map((d) => String(d || "").trim())
      .filter(Boolean)
      .map((d) => (d.startsWith("http://") || d.startsWith("https://") ? d : `https://${d}`));

    allowedCrawlDomainsCache = cleanDomains;
    const prevVal = sel.value;
    sel.replaceChildren();

    if (!cleanDomains.length) {
      const emp = document.createElement("option");
      emp.value = "";
      emp.textContent = "— ยังไม่ได้กำหนดโดเมนที่อนุญาตในหน้า Settings —";
      sel.appendChild(emp);
      sel.disabled = true;
      return;
    }

    sel.disabled = false;
    if (cleanDomains.length > 1) {
      const allOpt = document.createElement("option");
      allOpt.value = "__ALL_DOMAINS__";
      allOpt.textContent = `🌐 ดึงข้อมูลจากทุกเว็บไซต์ที่อนุญาต (${cleanDomains.length} เว็บไซต์)`;
      sel.appendChild(allOpt);
    }

    for (const fullUrl of cleanDomains) {
      const opt = document.createElement("option");
      opt.value = fullUrl;
      opt.textContent = `🏛️ ${fullUrl}`;
      sel.appendChild(opt);
    }

    if (prevVal && (prevVal === "__ALL_DOMAINS__" || cleanDomains.includes(prevVal))) {
      sel.value = prevVal;
    } else {
      sel.value = cleanDomains[0];
    }
  }

  async function refreshAllowedCrawlDomains() {
    if (typeof canManageKbUser === "function" && !canManageKbUser()) return;
    try {
      const data = await api("GET", "/knowledge");
      const doms = data?.crawl?.domains || [];
      populateCrawlDomainSelect(doms);
    } catch (_) {}
  }

  function patchLoadKbForDomainDropdown() {
    if (typeof window.loadKb !== "function" || window.loadKb._crawlSelectPatched) return;
    const origLoadKb = window.loadKb;
    const wrappedLoadKb = async function (...args) {
      upgradeCrawlUrlToSelect();
      const res = await origLoadKb.apply(this, args);
      await refreshAllowedCrawlDomains();
      return res;
    };
    wrappedLoadKb._crawlSelectPatched = true;
    window.loadKb = wrappedLoadKb;
  }

  function ensureDeepCrawlControlsInKbView() {
    const crawlBox = $("#kb-crawl-box");
    const origBtn = $("#kb-crawl-btn");
    if (!crawlBox || !origBtn) return;

    upgradeCrawlUrlToSelect();
    if ($("#deep-crawl-opts")) return;

    const titleEl = crawlBox.querySelector(".kb-card-title");
    if (titleEl) {
      titleEl.textContent = "🕷️ ดึงประกาศและไฟล์แนบจากเว็บไซต์อัตโนมัติเชิงลึก (เลือกจากโดเมนที่ผู้ดูแลระบบอนุญาต)";
    }

    const details = document.createElement("details");
    details.id = "deep-crawl-opts";
    details.style.cssText = "margin-top:8px;border:1px solid #e2e8f0;border-radius:8px;padding:8px 12px;background:#f8fafc";
    details.innerHTML = `
      <summary style="cursor:pointer;font-size:12.5px;font-weight:600;color:#1d4ed8">
        ⚙️ ตัวเลือกการดึงเชิงลึก (Sitemap/RSS, กำหนด Path หมวดประกาศ และดึงไฟล์แนบ PDF/DOCX อัตโนมัติ)
      </summary>
      <div style="margin-top:10px;display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;align-items:end">
        <div class="st-row" style="margin:0">
          <label for="dc-seed-paths">Path หมวดประกาศที่อนุญาต (คั่นด้วย , เว้นว่าง = ค่าเริ่มต้น)</label>
          <input id="dc-seed-paths" type="text" placeholder="/news, /news_council, /news_law, /announce">
        </div>
        <div class="st-row" style="margin:0">
          <label for="dc-max-pages">เพดานจำนวนหน้าสูงสุดต่อรอบ (ป้องกันลูป)</label>
          <select id="dc-max-pages">
            <option value="20">20 หน้าต่อรอบ (เร็ว)</option>
            <option value="40" selected>40 หน้าต่อรอบ (แนะนำ)</option>
            <option value="60">60 หน้าต่อรอบ</option>
            <option value="100">100 หน้าต่อรอบ (ดึงครั้งแรก)</option>
          </select>
        </div>
      </div>
      <div style="display:flex;gap:18px;flex-wrap:wrap;margin-top:10px;font-size:12.5px">
        <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;margin:0">
          <input type="checkbox" id="dc-use-sitemap" checked style="width:auto;margin:0">
          <span>สำรวจลิงก์ประกาศจาก <code>/sitemap.xml</code> และ RSS Feed อัตโนมัติ</span>
        </label>
        <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;margin:0">
          <input type="checkbox" id="dc-dl-attachments" checked style="width:auto;margin:0">
          <span>ดาวน์โหลดไฟล์แนบ (<code>.pdf</code>, <code>.docx</code>, <code>.xlsx</code>, <code>.pptx</code>) เข้า OCR &amp; Vector DB อัตโนมัติ</span>
        </label>
      </div>
    `;

    const statusLine = $("#kb-crawl-status");
    if (statusLine) {
      statusLine.insertAdjacentElement("beforebegin", details);
    } else {
      crawlBox.appendChild(details);
    }

    const newBtn = origBtn.cloneNode(true);
    origBtn.replaceWith(newBtn);
    newBtn.addEventListener("click", async () => {
      const selectedVal = ($("#kb-crawl-url")?.value || "").trim();
      if (!selectedVal) return;

      const rawSeeds = ($("#dc-seed-paths")?.value || "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const maxPages = Number($("#dc-max-pages")?.value || 40) || 40;
      const useSitemap = Boolean($("#dc-use-sitemap")?.checked);
      const dlAttachments = Boolean($("#dc-dl-attachments")?.checked);

      const targetUrls =
        selectedVal === "__ALL_DOMAINS__" ? [...allowedCrawlDomainsCache] : [selectedVal];

      newBtn.disabled = true;
      if ($("#kb-msg")) $("#kb-msg").textContent = "";
      try {
        // กรณีเลือกดึงทุกเว็บไซต์ จะส่งคิวเว็บไซต์แรกทันที (หรือวนส่งตามลำดับหากดึงทีละเว็บ)
        for (const u of targetUrls) {
          try {
            await api("POST", "/knowledge/crawl", {
              base_url: selectedVal,
              seed_paths: rawSeeds,
              max_pages: maxPages,
              use_sitemap: useSitemap,
              download_attachments: dlAttachments,
            });
          } catch (innerErr) {
            if (targetUrls.length === 1) throw innerErr;
          }
        }
        if (typeof loadKb === "function") await loadKb();
      } catch (err) {
        if ($("#kb-msg")) $("#kb-msg").textContent = err.message;
      } finally {
        newBtn.disabled = false;
      }
    });

    refreshAllowedCrawlDomains();
  }

  function initConnectorsModule() {
    ensureSheetsTabInKbView();
    ensureDeepCrawlControlsInKbView();
    patchKbTabSwitcher();
    patchLoadKbForDomainDropdown();

    $("#open-kb")?.addEventListener("click", () => {
      setTimeout(() => {
        ensureSheetsTabInKbView();
        ensureDeepCrawlControlsInKbView();
        patchKbTabSwitcher();
        patchLoadKbForDomainDropdown();
        const tabBtn = $("#tab-btn-sheets");
        if (tabBtn) tabBtn.hidden = !canManageKbUser();
        if (canManageKbUser()) {
          loadSheetsSources();
          refreshAllowedCrawlDomains();
        }
      }, 60);
    });

    $("#open-settings")?.addEventListener("click", () => {
      setTimeout(ensureServiceAccountCardInConnections, 80);
    });
    document.querySelector('.st-main-tab[data-st-tab="connections"]')?.addEventListener("click", () => {
      setTimeout(ensureServiceAccountCardInConnections, 50);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initConnectorsModule);
  } else {
    initConnectorsModule();
  }
})();
