import argparse
from rag_utils import build_retriever, clean_input, format_docs, setup_console, today_text
from langchain_community.chat_message_histories import ChatMessageHistory
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables.history import RunnableWithMessageHistory
from providers import add_provider_args, get_embeddings, get_llm
# from rag_utils import build_retriever, format_docs

parser = argparse.ArgumentParser(description="AI Agent: RAG + Memory")
add_provider_args(parser, with_embedding=True)
parser.add_argument("--file", default="knowledge.txt", help="ไฟล์เอกสารความรู้")
parser.add_argument("--interactive", action="store_true", help="โหมดพิมพ์คุยเอง (พิมพ์ exit เพื่อออก)")
args = parser.parse_args()
setup_console()

print("1. กำลังเตรียมระบบ RAG...")
retriever = build_retriever(args.file, get_embeddings(args.embedding))

print("2. กำลังตั้งค่า LLM และ Prompt...")
llm = get_llm(args.llm)

prompt = ChatPromptTemplate.from_messages([
    ("system", """คุณคือ AI Agent อัจฉริยะของบริษัท
- วันเวลาปัจจุบันคือ {today} ถ้าผู้ใช้ถามวันที่หรือเวลา ให้ตอบตามนี้เท่านั้น ห้ามเดา
- คำถามเกี่ยวกับบริษัท ให้ตอบจากข้อมูลอ้างอิงเท่านั้น หากไม่มีข้อมูลให้ตอบว่า "ฉันไม่พบข้อมูลดังกล่าวในเอกสารครับ"
- ข้อมูลที่ผู้ใช้เคยบอกในบทสนทนา (เช่น ชื่อ) ให้ใช้ประวัติการสนทนาตอบได้
- ถ้าไม่แน่ใจหรือไม่มีข้อมูล ให้บอกตรง ๆ ว่าไม่ทราบ ห้ามแต่งข้อมูลขึ้นเอง

ข้อมูลอ้างอิงจากเอกสาร:
{context}"""),
    MessagesPlaceholder(variable_name="history"),
    ("human", "{question}"),
])

# ดึงเอกสารด้วยข้อความคำถามล้วน ๆ (แก้ปัญหา dict ถูกส่งเข้า retriever)
rag_chain = (
    {
        "context": lambda x: format_docs(retriever.invoke(x["question"])),
        "question": lambda x: x["question"],
        "history": lambda x: x["history"],
        "today": lambda x: today_text(),
    }
    | prompt | llm | StrOutputParser()
)

store: dict[str, ChatMessageHistory] = {}


def get_session_history(session_id: str) -> ChatMessageHistory:
    if session_id not in store:
        store[session_id] = ChatMessageHistory()
    return store[session_id]


agent = RunnableWithMessageHistory(
    rag_chain, get_session_history,
    input_messages_key="question", history_messages_key="history",
)
config = {"configurable": {"session_id": "agent_session_001"}}


def ask(question: str) -> None:
    print(f"User: {question}")
    print(f"AI: {agent.invoke({'question': question}, config=config)}\n")


if args.interactive:
    print("\n--- โหมดสนทนา (พิมพ์ exit เพื่อออก) ---")
    while True:
        q = clean_input(input("คุณ: "))
        if q.lower() in ("exit", "quit", ""):
            break
        try:
            print(f"AI: {agent.invoke({'question': q}, config=config)}\n")
        except Exception as e:
            print(f"[เกิดข้อผิดพลาด] {type(e).__name__}: {e}\n")
else:
    print("\n--- เริ่มทดสอบ AI Agent (RAG + Memory) ---")
    ask("สวัสดีครับ ผมชื่อสมชายนะ")
    ask("นโยบายการลาพักร้อนของบริษัทเป็นอย่างไร?")
    ask("เมื่อกี้ผมบอกว่าชื่ออะไรนะ แล้วผมมีสิทธิ์ลาพักร้อนกี่วัน?")