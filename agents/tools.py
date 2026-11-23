"""agents/tools.py - Tool ที่ Agent เรียกใช้ได้ (รวม Universal REST / CKAN Data.go.th API Tools)"""
import ast
import ipaddress
import json
import operator
import socket
from urllib.parse import urlparse
from zoneinfo import ZoneInfoNotFoundError

import requests
from langchain_core.tools import tool

from agents.search import search_web
from providers import get_env
from rag_utils import format_docs, today_text

# ---- เครื่องคิดเลขแบบปลอดภัย (ไม่ใช้ eval) ----
_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod, ast.Pow: operator.pow,
    ast.USub: operator.neg, ast.UAdd: operator.pos,
}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("เลขชี้กำลังใหญ่เกินไป")
        return _OPS[type(node.op)](left, right)
    raise ValueError("รองรับเฉพาะตัวเลขและเครื่องหมาย + - * / // % **")


def _check_public_url(url: str) -> None:
    """ป้องกัน SSRF เมื่อ LLM ส่ง URL ภายนอกมาค้น Catalog"""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("รองรับเฉพาะ URL แบบ http/https ที่ถูกต้อง")
    for info in socket.getaddrinfo(parsed.hostname, None):
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError(f"ไม่อนุญาตให้เรียกเครือข่ายภายใน ({parsed.hostname})")


def _load_configured_data_providers() -> dict[str, dict]:
    """ดึงรายการ API Data Providers ที่ Admin ตั้งค่าไว้ในระบบ (รวม datagoth มาตรฐาน + รายการที่เพิ่มเอง)"""
    providers: dict[str, dict] = {
        "datagoth": {
            "id": "datagoth",
            "name": "ศูนย์กลางข้อมูลเปิดภาครัฐ (Data.go.th CKAN Data API)",
            "url": (
                get_env("DATAGOTH_BASE_URL", "https://opend.data.go.th/get-ckan/datastore_search")
                or "https://opend.data.go.th/get-ckan/datastore_search"
            ).strip(),
            "api_key": (get_env("DATAGOTH_API_KEY", "") or "").strip(),
            "auth_header": "api-key",
            "resource_id": (get_env("DATAGOTH_RESOURCE_ID", "") or "").strip(),
        }
    }
    try:
        from db import get_extended_settings
        ext = get_extended_settings()
        for c in ext.get("custom_connections") or []:
            if c.get("category") == "data_api" and c.get("id"):
                cid = str(c["id"]).strip().lower()
                providers[cid] = {
                    "id": cid,
                    "name": str(c.get("name") or cid),
                    "url": str(c.get("url") or "").strip(),
                    "api_key": str(c.get("api_key") or "").strip(),
                    "auth_header": str(c.get("auth_header") or "api-key").strip(),
                    "resource_id": str(c.get("resource_id") or "").strip(),
                }
    except Exception:
        pass
    return providers


def _build_auth_headers(api_key: str, auth_header: str) -> dict[str, str]:
    headers = {"Accept": "application/json", "User-Agent": "AI-Agent-DataConnector/1.0"}
    if not api_key:
        return headers
    hdr = (auth_header or "api-key").strip()
    if hdr.lower() == "authorization" and not api_key.lower().startswith(("bearer ", "basic ")):
        headers["Authorization"] = f"Bearer {api_key}"
    else:
        headers[hdr] = api_key
    return headers


def _compact_json_records(data, max_rows: int = 25, max_chars: int = 7000) -> str:
    """ย่อผลลัพธ์ JSON ขนาดใหญ่ให้อ่านง่ายและไม่ล้น Context ของ LLM"""
    if isinstance(data, dict):
        # รูปแบบมาตรฐานของ CKAN datastore_search
        if isinstance(data.get("result"), dict) and isinstance(data["result"].get("records"), list):
            res = data["result"]
            records = res["records"][:max_rows]
            total = res.get("total", len(records))
            fields = [f.get("id") for f in (res.get("fields") or []) if f.get("id") and f.get("id") != "_id"]
            summary = {
                "total_records": total,
                "returned_rows": len(records),
                "fields": fields,
                "records": records,
            }
            text = json.dumps(summary, ensure_ascii=False, indent=2)
            return text[:max_chars] + ("\n... (ตัดข้อความบางส่วนเนื่องจากข้อมูลยาว)" if len(text) > max_chars else "")

        # รูปแบบ REST API ทั่วไปที่มีคีย์ data / items / results เป็น list
        for list_key in ("data", "items", "results", "rows", "records"):
            if isinstance(data.get(list_key), list):
                sliced = {**data, list_key: data[list_key][:max_rows], "_returned_count": len(data[list_key][:max_rows])}
                text = json.dumps(sliced, ensure_ascii=False, indent=2)
                return text[:max_chars] + ("\n... (ตัดข้อความบางส่วน)" if len(text) > max_chars else "")

    if isinstance(data, list):
        sliced = data[:max_rows]
        text = json.dumps({"returned_rows": len(sliced), "records": sliced}, ensure_ascii=False, indent=2)
        return text[:max_chars] + ("\n... (ตัดข้อความบางส่วน)" if len(text) > max_chars else "")

    text = json.dumps(data, ensure_ascii=False, indent=2) if not isinstance(data, str) else data
    return text[:max_chars]


def make_tools(retriever) -> list:
    """สร้างรายการ Tool พื้นฐาน"""

    @tool
    def get_current_time(timezone: str = "Asia/Bangkok") -> str:
        """ดูวันที่และเวลาปัจจุบัน ใช้ทุกครั้งที่ผู้ใช้ถามเรื่องวัน เวลา หรือวันที่
        timezone คือชื่อ IANA เช่น Asia/Bangkok, Asia/Tokyo, America/New_York"""
        try:
            return today_text(timezone)
        except ZoneInfoNotFoundError:
            return f"ไม่รู้จัก timezone: {timezone}"

    @tool
    def search_knowledge(query: str) -> str:
        """ค้นข้อมูลภายในบริษัทจากเอกสาร เช่น นโยบายการลา สวัสดิการ กฎระเบียบ
        query คือประโยคหรือคำค้นที่สื่อถึงสิ่งที่ต้องการรู้"""
        docs = retriever.invoke(query)
        return format_docs(docs) if docs else "ไม่พบข้อมูลที่เกี่ยวข้องในเอกสาร"

    @tool
    def calculate(expression: str) -> str:
        """คำนวณนิพจน์ทางคณิตศาสตร์ เช่น '15 * 8 + 3' หรือ '(1200 - 300) / 4'
        ใช้ทุกครั้งที่ต้องคำนวณตัวเลข ห้ามคำนวณในใจ"""
        try:
            return str(_eval(ast.parse(expression.strip(), mode="eval")))
        except ZeroDivisionError:
            return "คำนวณไม่ได้: หารด้วยศูนย์"
        except (ValueError, SyntaxError) as e:
            return f"คำนวณไม่ได้: {e}"

    @tool
    def web_search(query: str) -> str:
        """ค้นข้อมูลล่าสุดจากอินเทอร์เน็ต ใช้เมื่อคำถามเกี่ยวกับข่าว เหตุการณ์ปัจจุบัน
        วันสำคัญหรือวันหยุด (เช่น วันออกพรรษา) ราคา หรือข้อเท็จจริงที่เปลี่ยนตามเวลา
        query ควรเป็นคำค้นที่เจาะจง และใส่ปีที่ถูกต้องเสมอ เช่น 'วันออกพรรษา 2569'
        (ถ้าต้องใช้ปีปัจจุบันให้เรียก get_current_time ก่อน)"""
        return search_web(query)

    return [get_current_time, search_knowledge, calculate, web_search]


def make_table_tools(store) -> list:
    """Tool สำหรับข้อมูลตารางจาก Excel/CSV (SQL แบบอ่านอย่างเดียว)"""

    @tool
    def list_tables() -> str:
        """ดูรายการตารางข้อมูลที่มาจากไฟล์ Excel/CSV ที่อัปโหลด พร้อมชื่อคอลัมน์ ชนิดข้อมูล และตัวอย่างแถว
        ต้องเรียกก่อน query_table ทุกครั้ง เพื่อใช้ชื่อตารางและคอลัมน์ที่ถูกต้อง"""
        return store.describe()

    @tool
    def query_table(sql: str) -> str:
        """รันคำสั่ง SQLite แบบ SELECT เพื่อนับ รวมยอด หาค่าเฉลี่ย กรอง หรือจัดกลุ่มข้อมูลในตาราง
        ชื่อตารางและชื่อคอลัมน์ต้องครอบด้วย "..." เสมอ เช่น
        SELECT "แผนก", SUM("ยอดขาย") FROM "t_ab12cd34ef_1" GROUP BY "แผนก"
        ใช้ได้เฉพาะ SELECT ผลลัพธ์แสดงไม่เกิน 50 แถว"""
        return store.query(sql)

    return [list_tables, query_table]


def make_data_api_tools() -> list:
    """Tool สำหรับเชื่อมต่อศูนย์กลางข้อมูลเปิดภาครัฐ (Data.go.th CKAN API) และ Custom REST Data API อื่นๆ"""

    @tool
    def list_data_apis() -> str:
        """ดูรายชื่อ API Data Providers ทั้งหมดที่ตั้งค่าไว้ในระบบ (เช่น Data.go.th หรือ REST API หน่วยงานอื่น)
        พร้อมรหัส provider_id, สถานะ API Key และค่าเริ่มต้น resource_id ควรเรียกก่อนใช้ query_data_api"""
        provs = _load_configured_data_providers()
        lines = ["รายการ API Data Providers ที่พร้อมให้เรียกใช้:"]
        for pid, p in provs.items():
            key_status = "ตั้งค่า API Key แล้ว" if p["api_key"] else "ยังไม่ได้ตั้ง API Key"
            res_note = f" | default resource_id: {p['resource_id']}" if p["resource_id"] else ""
            lines.append(
                f"- provider_id='{pid}' : {p['name']} | URL: {p['url']} | Header: {p['auth_header']} ({key_status}){res_note}"
            )
        return "\n".join(lines)

    @tool
    def search_ckan_datasets(
        keyword: str,
        limit: int = 6,
        catalog_url: str = "https://data.go.th",
    ) -> str:
        """ค้นหารายชื่อชุดข้อมูลเปิดภาครัฐ (CKAN Catalog เช่น data.go.th) ด้วยคำสำคัญ (package_search)
        เพื่อหาชื่อชุดข้อมูล หน่วยงาน และรหัส resource_id สำหรับนำไปดึงข้อมูลจริงด้วย query_data_api ต่อไป
        keyword เช่น 'ประชากร', 'การท่องเที่ยว', 'พื้นที่ป่าไม้', 'งบประมาณ'"""
        base = (catalog_url or "https://data.go.th").strip().rstrip("/")
        try:
            _check_public_url(base)
        except ValueError as e:
            return f"URL ไม่ถูกต้องหรือไม่อนุญาต: {e}"

        provs = _load_configured_data_providers()
        dg_key = provs.get("datagoth", {}).get("api_key", "")
        headers = {"Accept": "application/json", "User-Agent": "AI-Agent-DataConnector/1.0"}
        if dg_key:
            headers["api-key"] = dg_key
            headers["Authorization"] = dg_key

        rows = max(1, min(int(limit or 6), 15))
        search_ep = f"{base}/api/3/action/package_search"
        try:
            resp = requests.get(search_ep, params={"q": keyword.strip(), "rows": rows}, headers=headers, timeout=20)
            resp.raise_for_status()
            payload = resp.json()
        except Exception as e:
            return f"ค้นหาชุดข้อมูลจาก {search_ep} ไม่สำเร็จ: {e}"

        result = payload.get("result") or {}
        datasets = result.get("results") or []
        total_count = result.get("count", len(datasets))
        if not datasets:
            return f"ไม่พบชุดข้อมูลใน {base} สำหรับคำค้น '{keyword}'"

        out = [f"[แหล่งที่มา: {base}] พบชุดข้อมูลสำหรับ '{keyword}' ทั้งหมด {total_count:,} ชุด (แสดง {len(datasets)} ชุดแรก):"]
        for idx, ds in enumerate(datasets, 1):
            title = ds.get("title") or ds.get("name") or "-"
            org = (ds.get("organization") or {}).get("title") or "-"
            ds_name = ds.get("name") or ds.get("id") or ""
            ds_url = f"{base}/dataset/{ds_name}" if ds_name else base
            notes = str(ds.get("notes") or "").strip().replace("\n", " ")[:160]
            out.append(f"\n{idx}. ชุดข้อมูล: {title}\n   หน่วยงาน: {org}\n   หน้าชุดข้อมูล: {ds_url}")
            if notes:
                out.append(f"   คำอธิบาย: {notes}")

            resources = ds.get("resources") or []
            if resources:
                out.append("   รายการทรัพยากร (Resources):")
                for r in resources[:5]:
                    rid = r.get("id") or ""
                    rfmt = (r.get("format") or "DATA").upper()
                    rname = r.get("name") or rfmt
                    rurl = r.get("url") or ""
                    ds_active = " [รองรับ Data API สด]" if r.get("datastore_active") else ""
                    out.append(f"   - resource_id='{rid}' ({rfmt}){ds_active} : {rname} | url={rurl}")
        return "\n".join(out)

    @tool
    def query_data_api(
        provider_id: str = "datagoth",
        resource_id: str = "",
        query: str = "",
        filters_json: str = "",
        endpoint_path: str = "",
        params_json: str = "",
        limit: int = 20,
    ) -> str:
        """ดึงข้อมูล JSON สดจาก API Data Provider ที่ตั้งค่าไว้ (รองรับทั้ง Data.go.th CKAN datastore_search และ Custom REST API)
        - provider_id: รหัสจาก list_data_apis เช่น 'datagoth' หรือ 'gw_xxxxxxxx'
        - resource_id: รหัสทรัพยากรชุดข้อมูล CKAN (เช่น '2ed9b52e-5cb9-4a81-bc72-865653b3c42d') หากไม่ระบุจะใช้ค่าเริ่มต้นของ provider
        - query: คำค้นหาในตารางข้อมูล CKAN (พารามิเตอร์ q=) เช่น 'ภูเก็ต' หรือ '2568'
        - filters_json: JSON object กรองค่าคอลัมน์แบบตรงตัวของ CKAN เช่น '{"จังหวัด": "กระบี่"}'
        - endpoint_path: (สำหรับ Custom REST API ทั่วไป) path ต่อท้าย Base URL เช่น '/v1/weather/today'
        - params_json: พารามิเตอร์ Query String เพิ่มเติมในรูป JSON object เช่น '{"year": "2025", "province": "Phuket"}'
        - limit: จำนวนแถวสูงสุดที่ดึง (1 - 100 ค่าเริ่มต้น 20)"""
        provs = _load_configured_data_providers()
        pid = (provider_id or "datagoth").strip().lower()
        if pid not in provs:
            return f"ไม่รู้จัก provider_id '{pid}' กรุณาเรียก list_data_apis() เพื่อตรวจสอบรหัสที่มีในระบบ"

        cfg = provs[pid]
        base_url = cfg["url"]
        if not base_url:
            return f"ผู้ให้บริการ '{cfg['name']}' ยังไม่ได้ตั้งค่า URL ในหน้า Connections"

        if ("data.go.th" in base_url.lower() or pid == "datagoth") and not cfg["api_key"]:
            return (
                "ยังไม่ได้ตั้งค่า API Key (User Token) ของ Data.go.th ในหน้า Settings -> Connections -> API Data Providers "
                "กรุณาใส่คีย์จาก https://opend.data.go.th ก่อนเรียกดึงตารางข้อมูล (แต่ยังสามารถค้นหารายชื่อชุดข้อมูลผ่าน search_ckan_datasets ได้)"
            )

        headers = _build_auth_headers(cfg["api_key"], cfg["auth_header"])
        safe_limit = max(1, min(int(limit or 20), 100))

        # ประกอบ URL และ Query Params ให้ยืดหยุ่นทั้ง CKAN และ REST API ทั่วไป
        target_url = base_url.rstrip("/")
        if endpoint_path and endpoint_path.strip():
            ep = endpoint_path.strip()
            if ep.startswith(("http://", "https://")):
                return "ไม่อนุญาตให้ระบุ URL เต็มใน endpoint_path กรุณาระบุเฉพาะ path ต่อท้าย Base URL เช่น '/items'"
            target_url = f"{target_url}/{ep.lstrip('/')}"

        params: dict = {}
        if params_json and params_json.strip():
            try:
                extra_p = json.loads(params_json)
                if isinstance(extra_p, dict):
                    params.update(extra_p)
            except json.JSONDecodeError as e:
                return f"รูปแบบ params_json ไม่ใช่ JSON ที่ถูกต้อง: {e}"

        is_ckan = "datastore_search" in target_url.lower() or pid == "datagoth"
        eff_res_id = (resource_id or cfg["resource_id"] or "").strip()

        if is_ckan:
            if not eff_res_id and "resource_id=" not in target_url:
                return (
                    "กรุณาระบุ resource_id ของชุดข้อมูลที่ต้องการดึง "
                    "(สามารถค้นหา resource_id ได้โดยเรียก search_ckan_datasets ก่อน)"
                )
            if eff_res_id and "resource_id=" not in target_url:
                params["resource_id"] = eff_res_id
            params.setdefault("limit", safe_limit)
            if query and query.strip():
                params["q"] = query.strip()
            if filters_json and filters_json.strip():
                try:
                    parsed_f = json.loads(filters_json)
                    params["filters"] = json.dumps(parsed_f, ensure_ascii=False)
                except json.JSONDecodeError as e:
                    return f"รูปแบบ filters_json ไม่ถูกต้อง: {e}"
        else:
            if eff_res_id and "resource_id" not in params:
                params["resource_id"] = eff_res_id
            if query and query.strip() and "q" not in params:
                params["q"] = query.strip()

        try:
            resp = requests.get(target_url, headers=headers, params=params or None, timeout=25)
            if resp.status_code in (401, 403):
                return (
                    f"API ปฏิเสธการเข้าถึง (HTTP {resp.status_code}) จาก {cfg['name']} — "
                    f"กรุณาตรวจสอบ API Key และชื่อ Header ({cfg['auth_header']}) ในหน้า Connections"
                )
            resp.raise_for_status()
        except requests.exceptions.RequestException as e:
            return f"เรียกใช้งาน {cfg['name']} ({target_url}) ไม่สำเร็จ: {e}"

        try:
            data = resp.json()
        except ValueError:
            raw_txt = resp.text.strip()[:4000]
            return f"[แหล่งที่มา: {cfg['name']} ({resp.url})]\n{raw_txt}"

        if isinstance(data, dict) and data.get("success") is False:
            return f"API ตอบกลับว่าไม่สำเร็จ: {json.dumps(data.get('error'), ensure_ascii=False)}"

        formatted = _compact_json_records(data, max_rows=safe_limit)
        return f"[แหล่งที่มา: {cfg['name']} ({target_url})]\n{formatted}"

    return [list_data_apis, search_ckan_datasets, query_data_api]
