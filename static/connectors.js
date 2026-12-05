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

  // ---------------------------------------------------------------
  // รอบที่ 3: Direct External Database Connector (Read-Only + Allowlist + Data Dictionary)
  // ---------------------------------------------------------------
  let extDbSourcesCache = [];

  async function loadExtDbSources() {
    if (typeof canManageKbUser === "function" && !canManageKbUser()) return;
    try {
      const data = await api("GET", "/ext-db");
      extDbSourcesCache = data.sources || [];
      renderExtDbConnectionsList();
      renderExtDbDictSectionInModelsTab();
    } catch (_) {}
  }

  function ensureExtDbCardInConnections() {
    if (typeof isAdminUser === "function" && !isAdminUser()) return;
    const connPanel = $("#st-panel-connections");
    if (!connPanel) return;

    if (!$("#ext-db-conn-card")) {
      const card = document.createElement("div");
      card.id = "ext-db-conn-card";
      card.className = "conn-card";
      card.style.marginTop = "14px";
      card.innerHTML = `
        <div class="st-head-between" style="flex-wrap:wrap;gap:8px">
          <div>
            <div class="conn-title">🗄️ การเชื่อมต่อฐานข้อมูลภายนอกโดยตรง (Direct External Database — Read-Only)</div>
            <div class="conn-sub">เชื่อมต่อ PostgreSQL, MySQL/MariaDB, SQL Server, Oracle หรือ SQLite แบบอ่านอย่างเดียว พร้อมบังคับ Table Allowlist, Query Timeout 8s และเกราะ PDPA อัตโนมัติ</div>
          </div>
          <button type="button" id="btn-add-ext-db" class="primary" style="font-size:12.5px;white-space:nowrap">+ เพิ่มฐานข้อมูลภายนอก</button>
        </div>
        <div id="ext-db-list" class="conn-list" style="margin-top:10px"></div>
      `;
      connPanel.appendChild(card);
      $("#btn-add-ext-db").addEventListener("click", () => openExtDbModal(null));
    }
    loadExtDbSources();
  }

  function renderExtDbConnectionsList() {
    const box = $("#ext-db-list");
    if (!box) return;
    box.replaceChildren();

    if (!extDbSourcesCache.length) {
      box.innerHTML = `<div class="meta" style="padding:8px 0">ยังไม่มีฐานข้อมูลภายนอกที่เชื่อมต่อ กด <b>+ เพิ่มฐานข้อมูลภายนอก</b> เพื่อเริ่มต้น</div>`;
      return;
    }

    for (const s of extDbSourcesCache) {
      const row = document.createElement("div");
      row.className = "conn-row";
      const allowCnt = (s.allowed_tables || []).length;
      const stBadge = s.enabled
        ? `<span class="kb-badge" style="background:#dcfce7;color:#166534">✓ เปิดใช้งาน (${allowCnt} ตารางใน Allowlist)</span>`
        : `<span class="kb-badge warn">ปิดชั่วคราว</span>`;

      const left = document.createElement("div");
      left.innerHTML = `
        <div class="conn-url"><strong>${escapeHtml(s.name)}</strong> <span class="kb-badge">${escapeHtml(s.db_type.toUpperCase())}</span> ${stBadge}</div>
        <div class="conn-meta"><code>${escapeHtml(s.masked_uri)}</code>${s.description ? ` · ${escapeHtml(s.description)}` : ""}</div>
        <div class="meta" style="margin-top:2px">Allowlist: ${allowCnt ? escapeHtml(s.allowed_tables.join(", ")) : "⚠️ ยังไม่ได้ติ๊กเลือกตารางที่อนุญาต"}</div>
      `;

      const right = document.createElement("div");
      right.className = "conn-actions-box";

      const dictBtn = document.createElement("button");
      dictBtn.type = "button";
      dictBtn.className = "conn-gear-btn";
      dictBtn.title = "กำหนดคำอธิบายความหมายคอลัมน์ (Data Dictionary)";
      dictBtn.textContent = "📖";
      dictBtn.addEventListener("click", () => openExtDbDictionaryModal(s));

      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "conn-gear-btn";
      editBtn.title = "แก้ไข Connection URI และเลือก Table Allowlist";
      editBtn.textContent = "⚙️";
      editBtn.addEventListener("click", () => openExtDbModal(s));

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "conn-gear-btn danger-hover";
      delBtn.title = "ลบการเชื่อมต่อฐานข้อมูลนี้";
      delBtn.textContent = "🗑";
      delBtn.addEventListener("click", async () => {
        const ok = await uiConfirm(`ยืนยันการลบฐานข้อมูล "${s.name}" ออกจากระบบ?`, "ลบฐานข้อมูลภายนอก");
        if (!ok) return;
        try {
          const res = await api("DELETE", `/ext-db/${encodeURIComponent(s.id)}`);
          extDbSourcesCache = res.sources || [];
          renderExtDbConnectionsList();
          renderExtDbDictSectionInModelsTab();
        } catch (err) {
          uiAlert(err.message, "ลบไม่สำเร็จ");
        }
      });

      right.append(dictBtn, editBtn, delBtn);
      row.append(left, right);
      box.appendChild(row);
    }
  }

  function openExtDbModal(src = null) {
    let modal = $("#modal-ext-db");
    if (!modal) {
      modal = document.createElement("div");
      modal.id = "modal-ext-db";
      modal.className = "modal-backdrop";
      modal.hidden = true;
      modal.innerHTML = `
        <form id="form-ext-db" class="modal-dialog xl" style="width:min(720px,95vw);max-width:720px">
          <div class="modal-head">
            <span id="ext-db-modal-title">เชื่อมต่อฐานข้อมูลภายนอก (Read-Only)</span>
            <button type="button" id="close-ext-db-modal" class="modal-close">✕</button>
          </div>
          <input type="hidden" id="ext-db-id">
          <div class="reg-name-row">
            <div class="st-row">
              <label for="ext-db-name">ชื่อฐานข้อมูลแสดงผล *</label>
              <input id="ext-db-name" type="text" maxlength="100" required placeholder="เช่น ระบบทะเบียนทรัพย์สิน ERP">
            </div>
            <div class="st-row">
              <label for="ext-db-type">ชนิดฐานข้อมูล (Database Engine)</label>
              <select id="ext-db-type">
                <option value="postgresql">PostgreSQL (postgresql://user:pass@host:5432/dbname)</option>
                <option value="mysql">MySQL / MariaDB (mysql://user:pass@host:3306/dbname)</option>
                <option value="mssql">SQL Server (mssql+pymssql://user:pass@host:1433/dbname)</option>
                <option value="oracle">Oracle (oracle+oracledb://user:pass@host:1521/?service_name=...)</option>
                <option value="sqlite">SQLite ภายนอก (sqlite:////abs/path/to/external.db)</option>
              </select>
            </div>
          </div>

          <div class="st-row">
            <label for="ext-db-uri">Connection URI (รหัสผ่านจะถูกซ่อนหลังบันทึก) *</label>
            <div style="display:flex;gap:8px">
              <input id="ext-db-uri" type="text" maxlength="1000" placeholder="postgresql://readonly_user:password@db.internal:5432/warehouse" style="flex:1;font-family:monospace;font-size:12.5px">
              <button type="button" id="btn-test-ext-db" class="btn-secondary" style="white-space:nowrap">⚡ ทดสอบ &amp; ดึงรายชื่อตาราง</button>
            </div>
          </div>

          <div class="st-row">
            <label for="ext-db-desc">คำอธิบายขอบเขตข้อมูล (ช่วยให้ AI เลือกใช้ฐานข้อมูลได้ถูกเรื่อง)</label>
            <input id="ext-db-desc" type="text" maxlength="300" placeholder="เช่น ข้อมูลคำสั่งซื้อ ยอดขายรายสาขา และสต๊อกสินค้าแบบเรียลไทม์">
          </div>

          <div id="ext-db-test-msg" class="st-test-res" hidden></div>

          <div class="st-row">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:6px">
              <label style="margin:0">🛡️ เลือกเฉพาะตารางหรือ View ที่อนุญาตให้ AI มองเห็น (Table Allowlist)</label>
              <label style="display:inline-flex;align-items:center;gap:6px;font-size:12.5px;font-weight:600;color:#93c5fd;cursor:pointer;margin:0;white-space:nowrap;flex-shrink:0">
                <input type="checkbox" id="ext-db-check-all" style="width:auto;margin:0">
                <span>เลือกทั้งหมด</span>
              </label>
            </div>
            <div id="ext-db-allowlist-box" style="border:1px solid #334155;border-radius:10px;padding:12px;max-height:220px;overflow-y:auto;background:#161b26;color:#e2e8f0">
              <div style="font-size:12.5px;color:#cbd5e1">กดปุ่ม <strong style="color:#93c5fd">⚡ ทดสอบ &amp; ดึงรายชื่อตาราง</strong> เพื่อโหลดรายชื่อตารางจริงจากฐานข้อมูลมาติ๊กเลือก</div>
            </div>
          </div>

          <label style="display:inline-flex;align-items:center;gap:8px;font-size:13px;cursor:pointer;margin-top:4px">
            <input type="checkbox" id="ext-db-enabled" checked style="width:auto;margin:0">
            <span>เปิดให้ AI Agent คิวรีฐานข้อมูลนี้ได้ (Enabled)</span>
          </label>

          <div class="modal-foot" style="margin-top:12px">
            <button type="button" id="cancel-ext-db-btn" class="btn-secondary">ยกเลิก</button>
            <button type="submit" id="save-ext-db-btn" class="primary">💾 บันทึกฐานข้อมูล &amp; Allowlist</button>
          </div>
        </form>
      `;
      document.body.appendChild(modal);
      const hide = () => (modal.hidden = true);
      $("#close-ext-db-modal").addEventListener("click", hide);
      $("#cancel-ext-db-btn").addEventListener("click", hide);

      $("#ext-db-check-all").addEventListener("change", (e) => {
        modal.querySelectorAll(".ext-allow-cb").forEach((cb) => {
          cb.checked = e.target.checked;
        });
      });

      $("#btn-test-ext-db").addEventListener("click", () => introspectTablesIntoAllowlistBox());

      $("#form-ext-db").addEventListener("submit", async (e) => {
        e.preventDefault();
        const sid = ($("#ext-db-id").value || "").trim();
        const checked = Array.from(modal.querySelectorAll(".ext-allow-cb"))
          .filter((cb) => cb.checked)
          .map((cb) => cb.value);
        const payload = {
          name: $("#ext-db-name").value.trim(),
          db_type: $("#ext-db-type").value,
          conn_uri: $("#ext-db-uri").value.trim(),
          description: $("#ext-db-desc").value.trim(),
          allowed_tables: checked,
          enabled: Boolean($("#ext-db-enabled").checked),
        };
        try {
          const res = sid
            ? await api("PUT", `/ext-db/${encodeURIComponent(sid)}`, payload)
            : await api("POST", "/ext-db", payload);
          extDbSourcesCache = res.sources || [];
          renderExtDbConnectionsList();
          renderExtDbDictSectionInModelsTab();
          modal.hidden = true;
          // สั่งรีโหลด Agent ผ่าน GET/PUT หรือจะทำงานอัตโนมัติในรอบถัดไปเพราะ Tools อ่านจาก DB สดทุกครั้ง!
        } catch (err) {
          uiAlert(err.message, "บันทึกฐานข้อมูลภายนอกไม่สำเร็จ");
        }
      });
    }

    const renderAllowlistCheckboxes = (tablesList, preselectedSet) => {
      const box = $("#ext-db-allowlist-box");
      box.replaceChildren();
      if (!tablesList.length) {
        box.innerHTML = `<div class="meta">ไม่พบตารางในฐานข้อมูลนี้</div>`;
        return;
      }
      const grid = document.createElement("div");
      grid.style.cssText = "display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:8px";
      for (const t of tablesList) {
        const tName = typeof t === "string" ? t : t.name;
        const colCnt = Array.isArray(t.columns) ? ` (${t.columns.length} cols)` : "";
        const lbl = document.createElement("label");
        lbl.style.cssText = "display:flex;align-items:center;gap:7px;padding:6px 10px;border:1px solid #475569;border-radius:7px;background:#0f172a;color:#f8fafc;cursor:pointer;font-size:12.5px;margin:0;overflow:hidden";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.className = "ext-allow-cb";
        cb.value = tName;
        cb.checked = preselectedSet.has(tName);
        cb.style.cssText = "width:auto;margin:0;flex-shrink:0";
        const sp = document.createElement("span");
        sp.textContent = `${tName}${colCnt}`;
        sp.title = tName;
        sp.style.cssText = "overflow:hidden;text-overflow:ellipsis;white-space:nowrap";
        lbl.append(cb, sp);
        grid.appendChild(lbl);
      }
      box.appendChild(grid);
    };

    async function introspectTablesIntoAllowlistBox() {
      const msgEl = $("#ext-db-test-msg");
      const btn = $("#btn-test-ext-db");
      const curSelected = new Set(
        Array.from(modal.querySelectorAll(".ext-allow-cb"))
          .filter((cb) => cb.checked)
          .map((cb) => cb.value)
      );
      btn.disabled = true;
      msgEl.hidden = false;
      msgEl.classList.remove("is-err");
      msgEl.textContent = "⏳ กำลังทดสอบเชื่อมต่อแบบ Read-Only และสำรวจโครงสร้างตาราง...";
      try {
        const res = await api("POST", "/ext-db/test", {
          source_id: $("#ext-db-id").value || "",
          db_type: $("#ext-db-type").value,
          conn_uri: $("#ext-db-uri").value.trim(),
        });
        msgEl.classList.remove("is-err");
        msgEl.textContent = `✓ เชื่อมต่อสำเร็จ (${res.ms} ms) — พบตาราง/View ทั้งหมด ${(res.tables || []).length} รายการ กรุณาติ๊กเลือกเฉพาะตารางที่ต้องการอนุญาต`;
        renderAllowlistCheckboxes(res.tables || [], curSelected);
      } catch (err) {
        msgEl.classList.add("is-err");
        msgEl.textContent = `✕ ${err.message}`;
      } finally {
        btn.disabled = false;
      }
    }

    const isCreate = !src;
    $("#ext-db-modal-title").textContent = isCreate
      ? "+ เพิ่มฐานข้อมูลภายนอกใหม่ (Read-Only)"
      : `⚙️ ตั้งค่าฐานข้อมูลภายนอก: ${src.name}`;
    $("#ext-db-id").value = isCreate ? "" : src.id;
    $("#ext-db-name").value = isCreate ? "" : src.name || "";
    $("#ext-db-type").value = isCreate ? "postgresql" : src.db_type || "postgresql";
    $("#ext-db-uri").value = isCreate ? "" : "";
    $("#ext-db-uri").placeholder = isCreate
      ? "postgresql://readonly_user:password@db.internal:5432/warehouse"
      : `${src.masked_uri} (เว้นว่างไว้หากใช้ URI และรหัสผ่านเดิม)`;
    $("#ext-db-uri").required = isCreate;
    $("#ext-db-desc").value = isCreate ? "" : src.description || "";
    $("#ext-db-enabled").checked = isCreate ? true : Boolean(src.enabled);
    $("#ext-db-test-msg").hidden = true;

    if (!isCreate && Array.isArray(src.allowed_tables) && src.allowed_tables.length) {
      renderAllowlistCheckboxes(src.allowed_tables, new Set(src.allowed_tables));
    } else {
      $("#ext-db-allowlist-box").innerHTML = `<div style="font-size:12.5px;color:#cbd5e1">กดปุ่ม <strong style="color:#93c5fd">⚡ ทดสอบ &amp; ดึงรายชื่อตาราง</strong> เพื่อโหลดรายชื่อตารางจริงจากฐานข้อมูลมาติ๊กเลือก</div>`;
    }
    modal.hidden = false;
  }

function ensureDarkModalThemeFix() {
    if (document.getElementById("connectors-dark-modal-fix")) return;
    const st = document.createElement("style");
    st.id = "connectors-dark-modal-fix";
    st.textContent = `
      /* บังคับให้การ์ดและตัวอักษรทุกชนิดภายใน .modal-dialog เข้ากับพื้นหลังโทนมืด 100% */
      .modal-dialog .conn-card,
      .modal-dialog .ext-dark-card {
        background: #161b26 !important;
        border: 1px solid #334155 !important;
        border-radius: 12px !important;
        color: #f1f5f9 !important;
      }
      .modal-dialog label {
        color: #e2e8f0 !important;
      }
      .modal-dialog code {
        background: #0f172a !important;
        color: #93c5fd !important;
        padding: 2px 7px !important;
        border-radius: 6px !important;
        border: 1px solid #334155 !important;
      }
      .modal-dialog input[type="text"],
      .modal-dialog input[type="url"],
      .modal-dialog input[type="number"],
      .modal-dialog input[type="password"],
      .modal-dialog select,
      .modal-dialog textarea {
        background: #0f172a !important;
        color: #f8fafc !important;
        border: 1px solid #475569 !important;
      }
      .modal-dialog input::placeholder,
      .modal-dialog textarea::placeholder {
        color: #94a3b8 !important;
      }

      /* ขยายขนาดหน้าต่างตรวจสอบข้อมูลเอกสาร/เว็บ (🔍 ตรวจ) ขึ้นอีก +50% */
      #modal-inspect .modal-dialog,
      #inspect-modal .modal-dialog,
      #kb-inspect-modal .modal-dialog,
      .modal-dialog.inspect-modal-wide {
        width: min(780px, 94vw) !important;
        max-width: 780px !important;
        max-height: 90vh !important;
      }
    `;
    document.head.appendChild(st);

    const widenInspectDialog = (dlg) => {
      if (!dlg) return;
      const headTxt = (dlg.querySelector(".modal-head")?.textContent || "").trim();
      const fullTxt = dlg.textContent || "";
      const isInspect =
        dlg.id === "modal-inspect" ||
        Boolean(dlg.closest("#modal-inspect, #inspect-modal, #kb-inspect-modal")) ||
        headTxt.startsWith("🔍") ||
        fullTxt.includes("จำนวนชิ้นข้อความ:") ||
        fullTxt.includes("เปิดดูไฟล์ต้นฉบับ");
      if (!isInspect) return;

      if (!dlg.classList.contains("inspect-modal-wide")) {
        dlg.classList.add("inspect-modal-wide");
      }
      dlg.querySelectorAll("div, section").forEach((el) => {
        if (el.dataset.scrollExpanded === "1") return;
        const cs = window.getComputedStyle(el);
        if (cs.overflowY === "auto" || cs.overflowY === "scroll") {
          el.dataset.scrollExpanded = "1";
          el.style.setProperty("max-height", "68vh", "important");
        }
      });
    };

    const scanAllDialogs = () => {
      document.querySelectorAll(".modal-dialog").forEach(widenInspectDialog);
    };

    scanAllDialogs();
    if (document.body) {
      const obs = new MutationObserver(scanAllDialogs);
      obs.observe(document.body, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ["hidden", "class"],
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", ensureDarkModalThemeFix);
  } else {
    ensureDarkModalThemeFix();
  }

  async function openExtDbDictionaryModal(src) {
    ensureDarkModalThemeFix();
    let modal = $("#modal-ext-db-dict");
    if (!modal) {
      modal = document.createElement("div");
      modal.id = "modal-ext-db-dict";
      modal.className = "modal-backdrop";
      modal.hidden = true;
      modal.innerHTML = `
        <div class="modal-dialog xl" style="width:min(880px,95vw);max-width:880px">
          <div class="modal-head">
            <span id="ext-dict-title" style="color:#f8fafc;font-weight:700">📖 Data Dictionary สำหรับฐานข้อมูลภายนอก</span>
            <button type="button" id="close-ext-dict-modal" class="modal-close">✕</button>
          </div>
          <div style="font-size:13px;color:#cbd5e1">
            เขียนคำอธิบายความหมายคอลัมน์ภาษาอังกฤษหรือรหัสย่อ เพื่อให้ AI เขียนคำสั่ง SQL ได้แม่นยำ (มีผลทันที)
          </div>
          <div id="ext-dict-body" style="margin-top:12px;display:flex;flex-direction:column;gap:14px;max-height:66vh;overflow-y:auto;padding-right:4px"></div>
          <div class="modal-foot" style="margin-top:14px">
            <button type="button" id="ok-ext-dict-modal" class="primary">เสร็จสิ้น</button>
          </div>
        </div>
      `;
      document.body.appendChild(modal);
      const hide = () => (modal.hidden = true);
      $("#close-ext-dict-modal").addEventListener("click", hide);
      $("#ok-ext-dict-modal").addEventListener("click", hide);
    }

    $("#ext-dict-title").textContent = `📖 Data Dictionary: ${src.name}`;
    const bodyEl = $("#ext-dict-body");
    bodyEl.innerHTML = `<div style="color:#93c5fd;font-size:13px;padding:12px 0">⏳ กำลังโหลดรายชื่อคอลัมน์จากตารางใน Allowlist...</div>`;
    modal.hidden = false;

    try {
      const res = await api("GET", `/ext-db/${encodeURIComponent(src.id)}/columns`);
      const tables = res.tables || [];
      bodyEl.replaceChildren();
      if (!tables.length) {
        bodyEl.innerHTML = `<div style="color:#cbd5e1;font-size:13px">ยังไม่มีตารางที่เปิดอนุญาตใน Allowlist ของฐานข้อมูลนี้</div>`;
        return;
      }

      for (const tbl of tables) {
        const card = document.createElement("div");
        card.className = "ext-dark-card";
        card.style.padding = "16px 18px";

        const head = document.createElement("div");
        head.style.cssText =
          "display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;" +
          "margin-bottom:14px;padding-bottom:10px;border-bottom:1px solid #293548";
        head.innerHTML = `
          <div style="font-weight:700;font-size:14.5px;color:#f8fafc">
            📊 ตาราง <code style="font-size:13.5px">${escapeHtml(tbl.name)}</code>
            <span style="font-size:12px;font-weight:500;color:#94a3b8;margin-left:6px">(${(tbl.columns || []).length} คอลัมน์)</span>
          </div>
        `;

        const grid3 = document.createElement("div");
        grid3.style.cssText = "display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:12px 16px";

        const refs = [];
        const curDescs = tbl.descriptions || {};
        for (const col of tbl.columns || []) {
          const cell = document.createElement("div");
          cell.style.cssText = "display:flex;flex-direction:column;gap:5px";

          const lbl = document.createElement("label");
          lbl.style.cssText =
            "font-size:12.5px;font-weight:700;color:#f8fafc;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin:0";
          lbl.innerHTML = `${escapeHtml(col.name)} <span style="font-weight:500;color:#6ee7b7;font-size:11.5px">(${escapeHtml(col.type)})</span>`;
          lbl.title = `${col.name} (${col.type})`;

          const inp = document.createElement("input");
          inp.type = "text";
          inp.value = curDescs[col.name] || "";
          inp.placeholder = "คำอธิบายความหมาย (เว้นว่างได้)";
          inp.style.cssText =
            "font-size:12.5px;padding:7px 10px;border-radius:8px;background:#0f172a;color:#f8fafc;border:1px solid #475569";
          refs.push({ colName: col.name, inp });

          cell.append(lbl, inp);
          grid3.appendChild(cell);
        }

        const saveBtn = document.createElement("button");
        saveBtn.type = "button";
        saveBtn.className = "primary";
        saveBtn.style.cssText = "padding:6px 14px;font-size:12.5px;white-space:nowrap";
        saveBtn.textContent = "💾 บันทึกคำอธิบายตารางนี้";
        saveBtn.addEventListener("click", async () => {
          saveBtn.disabled = true;
          try {
            const descMap = {};
            for (const r of refs) {
              if (r.inp.value.trim()) descMap[r.colName] = r.inp.value.trim();
            }
            const saved = await api("PUT", `/ext-db/${encodeURIComponent(src.id)}/dictionary`, {
              table_name: tbl.name,
              descriptions: descMap,
            });
            extDbSourcesCache = saved.sources || [];
            await uiAlert(`บันทึก Data Dictionary ของตาราง "${tbl.name}" เรียบร้อยแล้ว`, "สำเร็จ ✓");
          } catch (err) {
            uiAlert(err.message, "บันทึกไม่สำเร็จ");
          } finally {
            saveBtn.disabled = false;
          }
        });

        head.appendChild(saveBtn);
        card.append(head, grid3);
        bodyEl.appendChild(card);
      }
    } catch (err) {
      bodyEl.innerHTML = `<div class="error">${escapeHtml(err.message)}</div>`;
    }
  }


  // แสดงปุ่มเปิดแก้ไข Data Dictionary ของ External DB ในแท็บ Models/Data Dictionary ด้วย (เพื่อให้ Knowledge Editor เข้าใช้งานได้)
  function renderExtDbDictSectionInModelsTab() {
    const tablesCard = $("#st-tables-card");
    if (!tablesCard) return;
    let sec = $("#st-ext-db-dict-box");
    if (!extDbSourcesCache.length) {
      if (sec) sec.remove();
      return;
    }
    if (!sec) {
      sec = document.createElement("div");
      sec.id = "st-ext-db-dict-box";
      sec.style.cssText = "margin-top:16px;padding-top:14px;border-top:1px solid #e2e8f0";
      tablesCard.appendChild(sec);
    }
    sec.innerHTML = `<div class="kb-card-title" style="margin-bottom:8px">🗄️ Data Dictionary ของฐานข้อมูลภายนอก (External Databases)</div>`;
    for (const s of extDbSourcesCache) {
      const row = document.createElement("div");
      row.className = "conn-row";
      row.innerHTML = `
        <div>
          <div class="conn-url"><strong>${escapeHtml(s.name)}</strong> (${escapeHtml(s.db_type.toUpperCase())})</div>
          <div class="conn-meta">ตารางที่เปิดอนุญาต: ${escapeHtml((s.allowed_tables || []).join(", ") || "-")}</div>
        </div>
      `;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn-secondary";
      btn.style.fontSize = "12.5px";
      btn.textContent = "📖 ตั้งคำอธิบายคอลัมน์";
      btn.addEventListener("click", () => openExtDbDictionaryModal(s));
      row.appendChild(btn);
      sec.appendChild(row);
    }
  }

  // ---------------------------------------------------------------
  // รอบที่ 4: Low-Code Smart API Connector (cURL Import + JSON Mapper + Hints + TTL Cache)
  // ---------------------------------------------------------------
  let smartApiConfigsCache = {};
  let pendingSmartExtraHeaders = {};
  let pendingSmartDefaultParams = {};

  async function refreshSmartApiConfigsCache() {
    if (typeof isAdminUser === "function" && !isAdminUser()) return;
    try {
      const data = await api("GET", "/smart-api/configs");
      smartApiConfigsCache = data.configs || {};
    } catch (_) {}
  }

  function ensureSmartApiBoxInConnModal() {
    const form = $("#form-conn");
    const testResEl = $("#modal-conn-test-res");
    if (!form || !testResEl || $("#smart-api-box")) return;

    // ขยายหน้าต่าง Modal ให้กว้างขึ้น +50% (จาก ~460px -> 720px) โล่งสบายตา
    form.style.width = "min(720px, 95vw)";
    form.style.maxWidth = "720px";

    const box = document.createElement("div");
    box.id = "smart-api-box";
    box.hidden = true;
    box.style.cssText =
      "margin-top:12px;padding:16px;border:1px solid #334155;border-radius:12px;" +
      "background:#161b26;color:#f1f5f9;display:flex;flex-direction:column;gap:12px";

    const lblStyle = "color:#e2e8f0;font-size:12.5px;font-weight:600;margin-bottom:4px;display:block";
    const inpStyle =
      "background:#0f172a;color:#f8fafc;border:1px solid #475569;border-radius:8px;padding:8px 10px;font-size:13px;width:100%";

    box.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;padding-bottom:8px;border-bottom:1px solid #293548">
        <div style="font-weight:700;font-size:14px;color:#93c5fd">
          ⚡ Low-Code Smart API (นำเข้า cURL &amp; กรองเฉพาะฟิลด์สำคัญ)
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button type="button" id="btn-import-curl" style="font-size:12.5px;font-weight:600;padding:6px 12px;border-radius:8px;background:#1e293b;color:#f8fafc;border:1px solid #64748b;cursor:pointer;white-space:nowrap">
            📋 วางคำสั่ง cURL กรอกอัตโนมัติ
          </button>
          <button type="button" id="btn-smart-preview" style="font-size:12.5px;font-weight:600;padding:6px 12px;border-radius:8px;background:#1d4ed8;color:#ffffff;border:1px solid #3b82f6;cursor:pointer;white-space:nowrap">
            🔍 ทดสอบสด &amp; เลือก JSON Path
          </button>
        </div>
      </div>

      <div id="curl-paste-panel" hidden style="display:flex;flex-direction:column;gap:8px;background:#0f172a;padding:10px;border-radius:8px;border:1px solid #475569">
        <textarea id="curl-raw-input" rows="3" placeholder="วางคำสั่ง curl -X GET 'https://...' -H 'Authorization: Bearer ...' ที่นี่" style="width:100%;font-family:monospace;font-size:12.5px;padding:8px;border-radius:6px;background:#1e293b;color:#f8fafc;border:1px solid #475569"></textarea>
        <div style="display:flex;justify-content:flex-end;gap:8px">
          <button type="button" id="btn-cancel-curl" class="btn-secondary" style="font-size:12px;padding:4px 10px;color:#e2e8f0;border-color:#64748b;background:#1e293b">ปิด</button>
          <button type="button" id="btn-apply-curl" class="primary" style="font-size:12px;padding:4px 12px">แปลงค่าลงฟอร์ม</button>
        </div>
      </div>

      <div style="display:grid;grid-template-columns:130px 1fr 140px;gap:12px;align-items:end">
        <div>
          <label for="sa-method" style="${lblStyle}">HTTP Method</label>
          <select id="sa-method" style="${inpStyle}">
            <option value="GET">GET</option>
            <option value="POST">POST (JSON)</option>
          </select>
        </div>
        <div>
          <label for="sa-root-path" style="${lblStyle}">JSON Root Path (เช่น <code style="color:#93c5fd">result.records</code> หรือ <code style="color:#93c5fd">data.items</code>)</label>
          <input id="sa-root-path" type="text" placeholder="เว้นว่าง = ตรวจหาอัตโนมัติ" style="${inpStyle}">
        </div>
        <div>
          <label for="sa-ttl" style="${lblStyle}">Cache TTL (วินาที)</label>
          <input id="sa-ttl" type="number" min="0" max="3600" value="180" style="${inpStyle}">
        </div>
      </div>

      <div>
        <label for="sa-selected-fields" style="${lblStyle}">ฟิลด์สำคัญที่ส่งให้ AI อ่าน (คั่นด้วย , — ช่วยตัดขยะ JSON ประหยัด Token 70–80%)</label>
        <input id="sa-selected-fields" type="text" placeholder="เว้นว่าง = ส่งทุกฟิลด์ หรือกดปุ่มทดสอบสดด้านบนเพื่อคลิกเลือกฟิลด์" style="${inpStyle}">
        <div id="sa-field-pills" style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px"></div>
      </div>

      <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px">
        <div>
          <label for="sa-tool-desc" style="${lblStyle}">คำอธิบายเมื่อไหร่ที่ AI ควรเรียกใช้ API นี้</label>
          <input id="sa-tool-desc" type="text" maxlength="500" placeholder="เช่น ใช้ตรวจสถิตินักท่องเที่ยวรายจังหวัด" style="${inpStyle}">
        </div>
        <div>
          <label for="sa-param-hints" style="${lblStyle}">พารามิเตอร์ค้นหาที่รองรับ (Parameter Hints)</label>
          <input id="sa-param-hints" type="text" maxlength="400" placeholder="เช่น province, year, limit" style="${inpStyle}">
        </div>
      </div>

      <pre id="sa-json-preview" hidden style="margin:0;padding:10px;border-radius:8px;background:#090d16;color:#a7f3d0;border:1px solid #334155;font-size:12px;max-height:170px;overflow:auto"></pre>
    `;
    testResEl.insertAdjacentElement("beforebegin", box);

    $("#btn-import-curl").addEventListener("click", () => {
      const p = $("#curl-paste-panel");
      p.hidden = !p.hidden;
      if (!p.hidden) $("#curl-raw-input").focus();
    });
    $("#btn-cancel-curl").addEventListener("click", () => {
      $("#curl-paste-panel").hidden = true;
    });

    $("#btn-apply-curl").addEventListener("click", async () => {
      const raw = ($("#curl-raw-input").value || "").trim();
      if (!raw) return;
      try {
        const parsed = await api("POST", "/smart-api/parse-curl", { curl_command: raw });
        if ($("#conn-url")) $("#conn-url").value = parsed.url || "";
        if ($("#conn-auth-header")) $("#conn-auth-header").value = parsed.auth_header || "Authorization";
        if (parsed.api_key && $("#conn-key")) $("#conn-key").value = parsed.api_key;
        if (parsed.resource_id && $("#conn-resource-id")) $("#conn-resource-id").value = parsed.resource_id;
        $("#sa-method").value = parsed.method || "GET";
        if (parsed.suggested_param_hints && !$("#sa-param-hints").value.trim()) {
          $("#sa-param-hints").value = parsed.suggested_param_hints;
        }
        pendingSmartExtraHeaders = parsed.extra_headers || {};
        pendingSmartDefaultParams = parsed.default_params || {};
        $("#curl-paste-panel").hidden = true;
        $("#curl-raw-input").value = "";
        await uiAlert("แยกค่า URL, Method, Headers และพารามิเตอร์จาก cURL ลงแบบฟอร์มเรียบร้อยแล้วครับ", "นำเข้า cURL สำเร็จ ✓");
      } catch (err) {
        uiAlert(err.message, "แปลงคำสั่ง cURL ไม่สำเร็จ");
      }
    });

    $("#btn-smart-preview").addEventListener("click", async () => {
      const btn = $("#btn-smart-preview");
      const pre = $("#sa-json-preview");
      const pillsBox = $("#sa-field-pills");
      btn.disabled = true;
      try {
        const res = await api("POST", "/smart-api/preview", {
          conn_id: $("#conn-id")?.value || "",
          url: ($("#conn-url")?.value || "").trim(),
          http_method: $("#sa-method").value,
          api_key: ($("#conn-key")?.value || "").trim(),
          auth_header: ($("#conn-auth-header")?.value || "api-key").trim(),
          resource_id: ($("#conn-resource-id")?.value || "").trim(),
          extra_headers: pendingSmartExtraHeaders,
          default_params: pendingSmartDefaultParams,
        });

        const paths = res.suggested_paths || [];
        if (paths.length && !$("#sa-root-path").value.trim() && paths[0].path) {
          $("#sa-root-path").value = paths[0].path;
        }

        pillsBox.replaceChildren();
        const fields = res.top_fields || [];
        if (fields.length) {
          const syncPillsToInput = () => {
            const picked = Array.from(pillsBox.querySelectorAll("input:checked")).map((c) => c.value);
            $("#sa-selected-fields").value = picked.join(", ");
          };
          const curPicked = new Set(
            ($("#sa-selected-fields").value || "")
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean)
          );
          for (const f of fields) {
            const lbl = document.createElement("label");
            lbl.style.cssText =
              "display:inline-flex;align-items:center;gap:5px;padding:3px 10px;border-radius:999px;" +
              "border:1px solid #3b82f6;background:#1e293b;color:#f8fafc;font-size:12px;cursor:pointer;margin:0";
            const cb = document.createElement("input");
            cb.type = "checkbox";
            cb.value = f;
            cb.checked = curPicked.size === 0 ? true : curPicked.has(f);
            cb.style.cssText = "width:auto;margin:0";
            cb.addEventListener("change", syncPillsToInput);
            lbl.append(cb, document.createTextNode(f));
            pillsBox.appendChild(lbl);
          }
          if (curPicked.size === 0) syncPillsToInput();
        }

        pre.hidden = false;
        pre.textContent =
          `// ตอบกลับใน ${res.ms} ms` +
          (paths.length ? ` | แนะนำ Root Path: "${paths[0].path || "(root array)"}" (${paths[0].count} รายการ)` : "") +
          `\n${res.sample_json}`;
      } catch (err) {
        uiAlert(err.message, "ทดสอบดึง JSON ไม่สำเร็จ");
      } finally {
        btn.disabled = false;
      }
    });
  }

  function patchOpenConnectionModalForSmartApi() {
    if (typeof window.openConnectionModal !== "function" || window.openConnectionModal._smartPatched) return;
    const origOpen = window.openConnectionModal;
    const wrapped = async function (connObj = null, defaultCategory = "llm") {
      ensureSmartApiBoxInConnModal();
      origOpen(connObj, defaultCategory);
      const cat = (connObj?.category || defaultCategory || "llm").toLowerCase();
      const formEl = $("#form-conn");
      if (formEl) {
        // ขยายกว้าง 720px สำหรับทุก Modal Connection (หรือเฉพาะ data_api ก็กว้างสบายตา)
        formEl.style.width = "min(720px, 95vw)";
        formEl.style.maxWidth = "720px";
      }
      const box = $("#smart-api-box");
      if (!box) return;
      const isDataApi = cat === "data_api";

      box.hidden = !isDataApi;
      if (!isDataApi) return;

      await refreshSmartApiConfigsCache();
      const cid = String(connObj?.id || "").toLowerCase();
      const cfg = (cid && smartApiConfigsCache[cid]) || {};
      pendingSmartExtraHeaders = cfg.extra_headers || {};
      pendingSmartDefaultParams = cfg.default_params || {};
      $("#sa-method").value = cfg.http_method || "GET";
      $("#sa-root-path").value = cfg.json_root_path || "";
      $("#sa-ttl").value = cfg.cache_ttl_sec ?? 180;
      $("#sa-selected-fields").value = (cfg.selected_fields || []).join(", ");
      $("#sa-tool-desc").value = cfg.tool_description || "";
      $("#sa-param-hints").value = cfg.param_hints || "";
      $("#sa-field-pills").replaceChildren();
      $("#sa-json-preview").hidden = true;
      $("#curl-paste-panel").hidden = true;
    };
    wrapped._smartPatched = true;
    window.openConnectionModal = wrapped;

    // ดักจังหวะหลังกด Save ฟอร์ม #form-conn เพื่อบันทึกค่า Smart API Config คู่กันอัตโนมัติ
    $("#form-conn")?.addEventListener("submit", () => {
      const cat = ($("#conn-category")?.value || "").toLowerCase();
      if (cat !== "data_api") return;
      const targetName = ($("#conn-name")?.value || "").trim();
      const targetUrl = ($("#conn-url")?.value || "").trim();
      const smartPayload = {
        http_method: $("#sa-method")?.value || "GET",
        json_root_path: ($("#sa-root-path")?.value || "").trim(),
        selected_fields: ($("#sa-selected-fields")?.value || "")
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        tool_description: ($("#sa-tool-desc")?.value || "").trim(),
        param_hints: ($("#sa-param-hints")?.value || "").trim(),
        extra_headers: pendingSmartExtraHeaders,
        default_params: pendingSmartDefaultParams,
        cache_ttl_sec: Number($("#sa-ttl")?.value ?? 180),
      };

      setTimeout(async () => {
        try {
          let cid = ($("#conn-id")?.value || "").trim().toLowerCase();
          if (!cid && window.settingsCache?.connections) {
            const found = window.settingsCache.connections.find(
              (c) => c.category === "data_api" && (c.name === targetName || c.url === targetUrl)
            );
            if (found) cid = found.id;
          }
          if (cid) {
            await api("PUT", `/smart-api/configs/${encodeURIComponent(cid)}`, smartPayload);
            await refreshSmartApiConfigsCache();
          }
        } catch (_) {}
      }, 350);
    });
  }

// ---------------------------------------------------------------
  // ซ่อน URL และปิดลิงก์ตรงของ Google Sheet สำหรับบัญชี User ทั่วไป
  // (ส่วน Admin / Knowledge Editor และลิงก์เว็บไซต์ทั่วไปยังเปิดได้ตามเดิม)
  // ---------------------------------------------------------------
  const GSHEET_URL_TEST_RE = /https?:\/\/docs\.google\.com\/spreadsheets\//i;
  const GSHEET_URL_REPLACE_RE = /https?:\/\/docs\.google\.com\/spreadsheets\/[^\s"'<>|·)]*/gi;

  function isRestrictedKbViewer() {
    if (typeof canManageKbUser === "function") {
      return !canManageKbUser();
    }
    const u = window.currentUser || {};
    const role = String(u.role || "").toLowerCase();
    if (u.is_admin || role === "admin" || role === "editor" || role === "knowledge_editor") {
      return false;
    }
    return true;
  }

  function disableLinkElement(linkEl, fallbackText = null) {
    const span = document.createElement("span");
    if (linkEl.className) span.className = linkEl.className;
    span.textContent = fallbackText !== null ? fallbackText : linkEl.textContent;
    span.style.textDecoration = "none";
    span.style.cursor = "default";
    span.style.color = "inherit";
    linkEl.replaceWith(span);
  }

  function maskGoogleSheetLinksForGeneralUser() {
    if (!isRestrictedKbViewer()) return;

    // 1. ตรวจสอบทุกแถวในตารางคลังความรู้ (หากแถวใดมีลิงก์หรือข้อความจาก Google Sheets)
    document.querySelectorAll("td").forEach((cell) => {
      const hasSheetHref = Array.from(cell.querySelectorAll("a[href]")).some((a) =>
        GSHEET_URL_TEST_RE.test(a.getAttribute("href") || "")
      );
      const hasSheetText = GSHEET_URL_TEST_RE.test(cell.textContent || "");
      if (!hasSheetHref && !hasSheetText) return;

      // 1.1 ปิดการคลิกลิงก์บนชื่อไฟล์ของรายการ Google Sheet นั้นทันที
      cell.querySelectorAll("a").forEach((a) => {
        const rawTxt = (a.textContent || "").trim();
        if (GSHEET_URL_TEST_RE.test(rawTxt)) {
          disableLinkElement(a, "Link ข้อมูลจาก Google Sheet");
        } else {
          disableLinkElement(a);
        }
      });

      // 1.2 เปลี่ยนข้อความ URL ของ Google Sheet ด้านล่างให้เป็น "Link ข้อมูลจาก Google Sheet"
      const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT, null);
      const textNodes = [];
      let curNode;
      while ((curNode = walker.nextNode())) {
        if (GSHEET_URL_TEST_RE.test(curNode.nodeValue || "")) {
          textNodes.push(curNode);
        }
      }
      for (const tn of textNodes) {
        const trimmed = (tn.nodeValue || "").trim();
        if (GSHEET_URL_TEST_RE.test(trimmed) && trimmed.startsWith("http")) {
          tn.nodeValue = "Link ข้อมูลจาก Google Sheet";
        } else {
          tn.nodeValue = (tn.nodeValue || "").replace(
            GSHEET_URL_REPLACE_RE,
            "Link ข้อมูลจาก Google Sheet"
          );
        }
      }

      // ล้าง tooltip (title attribute) หากมี URL ของ Google Sheet ค้างอยู่
      cell.querySelectorAll("[title]").forEach((el) => {
        if (GSHEET_URL_TEST_RE.test(el.getAttribute("title") || "")) {
          el.removeAttribute("title");
        }
      });
      if (GSHEET_URL_TEST_RE.test(cell.getAttribute("title") || "")) {
        cell.removeAttribute("title");
      }
    });

    // 2. ป้องกันลิงก์ Google Sheet ที่อาจปรากฏนอกตาราง (เช่น ป้ายอ้างอิงในหน้าแชทของ User ทั่วไป)
    document.querySelectorAll('a[href*="docs.google.com/spreadsheets"]').forEach((a) => {
      const rawTxt = (a.textContent || "").trim();
      if (GSHEET_URL_TEST_RE.test(rawTxt)) {
        disableLinkElement(a, "Link ข้อมูลจาก Google Sheet");
      } else {
        disableLinkElement(a);
      }
    });
  }

  function setupGoogleSheetLinkPrivacyForUser() {
    maskGoogleSheetLinksForGeneralUser();
    if (document.body && !document.body.dataset.gsheetPrivacyObserved) {
      document.body.dataset.gsheetPrivacyObserved = "1";
      const obs = new MutationObserver(() => {
        maskGoogleSheetLinksForGeneralUser();
      });
      obs.observe(document.body, { childList: true, subtree: true });
    }
  }

  function initConnectorsModule() {
    setupGoogleSheetLinkPrivacyForUser();
    ensureSheetsTabInKbView();
    ensureDeepCrawlControlsInKbView();
    patchKbTabSwitcher();
    patchLoadKbForDomainDropdown();
    patchOpenConnectionModalForSmartApi();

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
      setTimeout(() => {
        ensureServiceAccountCardInConnections();
        ensureExtDbCardInConnections();
        patchOpenConnectionModalForSmartApi();
        refreshSmartApiConfigsCache();
        loadExtDbSources();
      }, 80);
    });
    document.querySelector('.st-main-tab[data-st-tab="connections"]')?.addEventListener("click", () => {
      setTimeout(() => {
        ensureServiceAccountCardInConnections();
        ensureExtDbCardInConnections();
        patchOpenConnectionModalForSmartApi();
      }, 50);
    });
    document.querySelector('.st-main-tab[data-st-tab="models"]')?.addEventListener("click", () => {
      setTimeout(loadExtDbSources, 50);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initConnectorsModule);
  } else {
    initConnectorsModule();
  }
})();
