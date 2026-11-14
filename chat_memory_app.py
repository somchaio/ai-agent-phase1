import argparse

from langchain_community.chat_message_histories import ChatMessageHistory
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables.history import RunnableWithMessageHistory
from rag_utils import build_retriever, clean_input, format_docs, setup_console, today_text
from providers import add_provider_args, get_llm

parser = argparse.ArgumentParser(description="แชทที่จดจำบทสนทนา")
add_provider_args(parser)
parser.add_argument("--interactive", action="store_true", help="โหมดพิมพ์คุยเอง (พิมพ์ exit เพื่อออก)")
args = parser.parse_args()
setup_console()

llm = get_llm(args.llm)

prompt = ChatPromptTemplate.from_messages([
    ("system", "คุณคือผู้ช่วยอัจฉริยะที่ตอบคำถามอย่างเป็นกันเองและสุภาพ"),
    MessagesPlaceholder(variable_name="history"),
    ("human", "{question}"),
])
chain = prompt | llm | StrOutputParser()

store: dict[str, ChatMessageHistory] = {}


def get_session_history(session_id: str) -> ChatMessageHistory:
    if session_id not in store:
        store[session_id] = ChatMessageHistory()
    return store[session_id]


conversational_chain = RunnableWithMessageHistory(
    chain, get_session_history,
    input_messages_key="question", history_messages_key="history",
)
config = {"configurable": {"session_id": "user_session_001"}}


def ask(question: str) -> None:
    print(f"User: {question}")
    print(f"AI: {conversational_chain.invoke({'question': question}, config=config)}\n")


if args.interactive:
    print("--- โหมดสนทนา (พิมพ์ exit เพื่อออก) ---")
    while True:
        q = clean_input(input("คุณ: "))
        if q.lower() in ("exit", "quit", ""):
            break
        print(f"AI: {conversational_chain.invoke({'question': q}, config=config)}\n")
else:
    print("--- เริ่มจำลองการสนทนาต่อเนื่อง ---")
    ask("สวัสดีครับ ผมชื่อสมชายนะ จำไว้ด้วยล่ะ")
    ask("ผมชื่ออะไรนะ ลองทายซิ")