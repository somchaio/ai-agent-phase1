# Phase 1 Code Diagrams

## 1. ความสัมพันธ์ระหว่างไฟล์

```mermaid
flowchart TD
    ENV[".env<br/>API key / provider / model"] -->|load_dotenv| PROV["providers.py<br/>สร้าง LLM / Embedding"]
    PROV --> APP["app.py<br/>แชทพื้นฐาน"]
    PROV --> MEM["chat_memory_app.py<br/>Memory"]
    PROV --> RAG["rag_app.py<br/>RAG"]
    PROV --> AGENT["complete_agent_app.py<br/>RAG + Memory"]
    RAG --> UTIL["rag_utils.py"]
    AGENT --> UTIL
    UTIL --> KB[("knowledge.txt")]
```

## 2. โครงสร้างภายใน providers.py

```mermaid
flowchart TD
    subgraph CFG["Config"]
        GE["get_env()"]
        EB["env_bool()"]
    end
    subgraph HTTP["HTTP Layer"]
        PJ["_post_json()<br/>retry + raise_for_status"]
    end
    subgraph MATCHA["Matcha classes"]
        CM["ChatMatcha._generate()"]
        ME["MatchaEmbeddings"]
    end
    subgraph FACTORY["Factory"]
        GL["get_llm()"]
        GEM["get_embeddings()"]
    end
    CM --> PJ
    ME --> PJ
    GL -->|groq| GROQ["ChatGroq"]
    GL -->|gemini| GEMINI["ChatGoogleGenerativeAI"]
    GL -->|matcha| CM
    GEM -->|huggingface| HF["HuggingFaceEmbeddings"]
    GEM -->|gemini| GE2["GoogleGenerativeAIEmbeddings"]
    GEM -->|matcha| ME
    GL --> GE
    GEM --> GE
    GL --> EB
```

## 3. ลำดับความสำคัญของการเลือก provider

```mermaid
flowchart TD
    A["--llm (command line)"] -->|ถ้าไม่ระบุ| B["LLM_PROVIDER ใน .env"]
    B -->|ถ้าไม่มี| C["groq (default ในโค้ด)"]
```

## 4. RAG: ช่วงเตรียมข้อมูลและช่วงตอบคำถาม

```mermaid
flowchart LR
    subgraph PREP["เตรียมข้อมูล (ครั้งเดียว)"]
        F[("knowledge.txt")] --> L["TextLoader"]
        L --> S["TextSplitter<br/>500 / 50"]
        S --> E["embed_documents()"]
        E --> V[("Chroma")]
        V --> R["retriever k=2"]
    end
    subgraph ASK["ตอบคำถาม (ทุกครั้งที่ถาม)"]
        Q["question"] --> R2["retriever"]
        R2 --> FD["format_docs()"]
        FD --> P["prompt"]
        P --> LLM["llm"]
        LLM --> OUT["คำตอบ"]
    end
    R -.-> R2
```

## 5. complete_agent_app.py: ลำดับการเรียกใน 1 คำถาม

```mermaid
sequenceDiagram
    actor U as ผู้ใช้
    participant A as ask()
    participant H as RunnableWithMessageHistory
    participant S as store
    participant C as rag_chain
    participant R as retriever / Chroma
    participant L as LLM

    U->>A: คำถาม
    A->>H: invoke(question, session_id)
    H->>S: get_session_history()
    S-->>H: history
    H->>C: {question, history}
    C->>R: retriever.invoke(question)
    R-->>C: top-2 chunks
    C->>C: format_docs() -> context
    C->>L: prompt {context, history, question}
    L-->>C: คำตอบ
    C-->>H: คำตอบ
    H->>S: บันทึกคำถาม + คำตอบ
    H-->>A: คำตอบ
    A-->>U: แสดงคำตอบ
```

## 6. เส้นทางเรียก API ของแต่ละ provider

```mermaid
flowchart LR
    GL["get_llm()"] -->|groq| G1["ChatGroq"] --> GA["Groq API"]
    GL -->|gemini| G2["ChatGoogleGenerativeAI"] --> GB["Gemini API"]
    GL -->|matcha| G3["ChatMatcha"] --> PJ1["_post_json()"] --> M1["/chat/completions"]

    GE["get_embeddings()"] -->|huggingface| H1["โมเดลรันบนเครื่อง"]
    GE -->|gemini| H2["Google Embedding API"]
    GE -->|matcha| H3["MatchaEmbeddings"] --> PJ2["_post_json()"] --> M2["/embeddings"]
```
