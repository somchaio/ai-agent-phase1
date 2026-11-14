import argparse

from agents.graph import build_agent
from providers import add_provider_args
from rag_utils import clean_input, setup_console

parser = argparse.ArgumentParser(description="Multi-Agent (เฟส 3.1)")
add_provider_args(parser, with_embedding=True)
parser.add_argument("--file", default="knowledge.txt", help="ไฟล์เอกสารความรู้")
parser.add_argument("--session", default="cli_user", help="session id")
parser.add_argument("--show-graph", action="store_true", help="พิมพ์โค้ด Mermaid ของกราฟแล้วออก")
args = parser.parse_args()
setup_console()

print("กำลังเตรียม Agent...")
agent = build_agent(args.llm, args.embedding, args.file)

if args.show_graph:
    print(agent.mermaid())
    raise SystemExit

print("\n--- Multi-Agent พร้อมแล้ว (พิมพ์ exit เพื่อออก) ---")
while True:
    q = clean_input(input("คุณ: "))
    if q.lower() in ("exit", "quit", ""):
        break
    try:
        res = agent.chat(q, args.session)
        tools = f" | Tool: {', '.join(res.tools_used)}" if res.tools_used else ""
        print(f"[Agent: {res.agent}{tools}]")
        print(f"AI: {res.answer}\n")
    except Exception as e:
        print(f"[เกิดข้อผิดพลาด] {type(e).__name__}: {e}\n")