import argparse

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from providers import add_provider_args, get_llm

parser = argparse.ArgumentParser(description="แชทพื้นฐานกับ LLM")
add_provider_args(parser)
parser.add_argument("--topic", default="AI Agent คืออะไร", help="หัวข้อที่ต้องการถาม")
args = parser.parse_args()

print("กำลังเชื่อมต่อกับ LLM...")
llm = get_llm(args.llm)

prompt = ChatPromptTemplate.from_messages([
    ("system", "คุณคือผู้ช่วยที่อธิบายเรื่องยากให้เข้าใจง่าย ตอบเป็นภาษาไทย"),
    ("human", "ช่วยอธิบายเรื่อง: {topic}"),
])
chain = prompt | llm | StrOutputParser()

print(f"กำลังถาม AI เกี่ยวกับ: {args.topic}\n")
print("--- ผลลัพธ์จาก AI ---")
print(chain.invoke({"topic": args.topic}))