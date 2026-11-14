import argparse

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnablePassthrough

from providers import add_provider_args, get_embeddings, get_llm
from rag_utils import build_retriever, format_docs

parser = argparse.ArgumentParser(description="ถาม-ตอบจากเอกสารด้วย RAG")
add_provider_args(parser, with_embedding=True)
parser.add_argument("--file", default="knowledge.txt", help="ไฟล์เอกสารความรู้")
parser.add_argument("--question", default="นโยบายการลาพักร้อนของบริษัทเป็นอย่างไร?")
args = parser.parse_args()

print("1. กำลังเตรียม Embedding และสร้าง Vector Database...")
retriever = build_retriever(args.file, get_embeddings(args.embedding))

print("2. กำลังตั้งค่า LLM และ Prompt...")
llm = get_llm(args.llm)

prompt = ChatPromptTemplate.from_template(
    """คุณคือผู้ช่วยอัจฉริยะ ตอบคำถามโดยอ้างอิงจากข้อมูลที่กำหนดให้เท่านั้น
หากไม่ทราบคำตอบจากข้อมูลที่มี ให้ตอบว่า "ฉันไม่พบข้อมูลดังกล่าวในเอกสารครับ"

ข้อมูลอ้างอิง:
{context}

คำถาม: {question}
คำตอบ:"""
)

rag_chain = (
    {"context": retriever | format_docs, "question": RunnablePassthrough()}
    | prompt | llm | StrOutputParser()
)

print(f"\nคำถาม: {args.question}")
print("\n--- ผลลัพธ์จาก AI ---")
print(rag_chain.invoke(args.question))