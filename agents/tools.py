"""agents/tools.py - Tool ที่ Agent เรียกใช้ได้"""
import ast
import operator
from zoneinfo import ZoneInfoNotFoundError
from langchain_core.tools import tool
from rag_utils import format_docs, today_text
from agents.search import search_web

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


def make_tools(retriever) -> list:
    """สร้างรายการ Tool (search_knowledge ต้องใช้ retriever จึงสร้างผ่านฟังก์ชันนี้)"""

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