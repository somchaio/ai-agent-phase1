"""providers.py - โหลดค่า config จาก .env (พร้อม runtime overrides จากหน้า Admin) และสร้าง LLM / Embedding"""
import os
import time
import argparse
import json
import requests

from dotenv import load_dotenv
from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool

load_dotenv()  # อ่านไฟล์ .env เข้า environment variable

LLM_PROVIDERS = ["matcha", "openrouter", "groq", "gemini", "custom"]
EMBEDDING_PROVIDERS = ["huggingface", "matcha", "openrouter", "gemini", "custom"]

# ค่าตั้งค่าที่ Admin ปรับผ่านหน้าเว็บ (เก็บในหน่วยความจำและซิงค์กับตาราง app_meta)
_OVERRIDES: dict[str, str] = {}


def set_runtime_overrides(mapping: dict[str, str | int | float | None]) -> None:
    """ตั้งค่า runtime overrides จากหน้า Admin (ค่าว่างหรือ None = ลบ override เพื่อกลับไปใช้ .env)"""
    for k, v in mapping.items():
        if v is None or str(v).strip() == "":
            _OVERRIDES.pop(k, None)
        else:
            _OVERRIDES[k] = str(v).strip()


def clear_runtime_overrides() -> None:
    _OVERRIDES.clear()


def get_runtime_overrides() -> dict[str, str]:
    return dict(_OVERRIDES)


# ---------------------------------------------------------------
# ส่วนที่ 1: ตัวช่วยอ่านค่า config
# ---------------------------------------------------------------
def get_env(name: str, default: str | None = None, required: bool = False) -> str | None:
    if name in _OVERRIDES and _OVERRIDES[name] != "":
        value = _OVERRIDES[name]
    else:
        value = os.getenv(name, default)
    if required and not value:
        raise RuntimeError(f"ไม่พบ {name} ในไฟล์ .env (หรือ environment variable) กรุณาตั้งค่าก่อนใช้งาน")
    return value


def env_bool(name: str, default: bool = True) -> bool:
    raw = get_env(name, str(default))
    return (raw or str(default)).strip().lower() in ("1", "true", "yes", "on")


# ---------------------------------------------------------------
# ส่วนที่ 2: ตัวเรียก OpenAI-Compatible API (Matcha / OpenRouter / Custom Gateway)
# ---------------------------------------------------------------
RETRY_STATUS = (429, 500, 502, 503, 504)


def _post_json(url: str, api_key: str, payload: dict, timeout: int, verify: bool, max_retries: int = 3) -> dict:
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    if not verify:
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=timeout, verify=verify)
            if resp.status_code in RETRY_STATUS and attempt < max_retries:
                time.sleep(2 ** attempt)
                continue
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.RequestException as e:
            last_error = e
            retryable = isinstance(e, (requests.exceptions.Timeout, requests.exceptions.ConnectionError))
            if retryable and attempt < max_retries:
                time.sleep(2 ** attempt)
                continue
            break

    detail = ""
    response = getattr(last_error, "response", None)
    if response is not None:
        detail = f" | {response.text[:300]}"
    raise RuntimeError(f"เรียก API Gateway ไม่สำเร็จ: {last_error}{detail}") from last_error


def _lookup_db_connection(conn_id: str) -> dict | None:
    """ดึงข้อมูลการเชื่อมต่อ (URL, API Key, Default Model) จากตาราง api_connections ในฐานข้อมูล (ปลอดภัยแม้รันโหมด CLI)"""
    if not conn_id:
        return None
    try:
        from db import get_api_connection
        return get_api_connection(conn_id, include_secret=True)
    except Exception:
        return None


def list_dynamic_provider_ids(category: str) -> list[str]:
    """คืนรายการรหัสผู้ให้บริการตามหมวด ('llm' หรือ 'embedding') จากตาราง api_connections"""
    try:
        from db import list_api_connections
        rows = list_api_connections(category=category, include_secret=False)
        if rows:
            out: list[str] = []
            for r in rows:
                cid = str(r.get("id") or "").strip().lower()
                if category == "embedding" and cid.startswith("emb_"):
                    base = cid[4:]
                    if base in ("huggingface", "matcha", "openrouter", "gemini", "custom"):
                        cid = base
                if cid and cid not in out:
                    out.append(cid)
            if out:
                return out
    except Exception:
        pass
    return list(LLM_PROVIDERS if category == "llm" else EMBEDDING_PROVIDERS)


def list_matcha_models(timeout: int = 10) -> dict[str, list[str]]:
    """ดึงรายชื่อโมเดลจาก Matcha API (/models) แล้วแยกเป็น llm, embedding, ocr"""
    db_c = _lookup_db_connection("matcha") or {}
    api_key = get_env("MATCHA_API_KEY", "") or str(db_c.get("api_key") or "").strip()
    base_url = (
        get_env("MATCHA_BASE_URL", "")
        or str(db_c.get("url") or "").strip()
        or "https://aigateway.ntictsolution.com/v1"
    ).rstrip("/")
    verify = env_bool("MATCHA_VERIFY_SSL", True)
    fallback = {
        "all": [
            "gpt-4o-mini",
            "gpt-4.1-mini",
            "gpt-5-mini",
            "gpt-5-nano",
            "gpt-5.4-nano",
            "Qwen3-Embedding-4B",
            "text-embedding-3-small",
            "ict-vllm/typhoon-ocr-1-5",
        ],
        "llm": ["gpt-4o-mini", "gpt-4.1-mini", "gpt-5-mini", "gpt-5-nano", "gpt-5.4-nano"],
        "embedding": ["Qwen3-Embedding-4B", "text-embedding-3-small"],
        "ocr": ["ict-vllm/typhoon-ocr-1-5", "gpt-4o-mini", "gpt-4.1-mini"],
    }
    if not api_key or not base_url:
        return fallback
    try:
        resp = requests.get(
            f"{base_url}/models",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
            verify=verify,
        )
        resp.raise_for_status()
        items = resp.json().get("data", [])
        ids = [str(m.get("id")).strip() for m in items if m.get("id")]
        if not ids:
            return fallback
        emb = [m for m in ids if "embed" in m.lower()]
        ocr = [m for m in ids if "ocr" in m.lower() or "vl" in m.lower() or "4o" in m.lower() or "4.1" in m.lower()]
        llm = [m for m in ids if m not in emb and "rerank" not in m.lower() and "ocr" not in m.lower()]
        return {
            "all": ids,
            "llm": llm or fallback["llm"],
            "embedding": emb or fallback["embedding"],
            "ocr": ocr or fallback["ocr"],
        }
    except Exception:
        return fallback


def _to_openai_messages(messages) -> list[dict]:
    """แปลงข้อความของ LangChain เป็นรูปแบบ OpenAI (รวม tool call / tool result)"""
    out = []
    for m in messages:
        content = m.content if isinstance(m.content, str) else str(m.content)
        if isinstance(m, AIMessage):
            item = {"role": "assistant", "content": content or None}
            if m.tool_calls:
                item["tool_calls"] = [
                    {"id": tc["id"], "type": "function",
                     "function": {"name": tc["name"],
                                  "arguments": json.dumps(tc["args"], ensure_ascii=False)}}
                    for tc in m.tool_calls
                ]
            out.append(item)
        elif isinstance(m, ToolMessage):
            out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": content})
        elif m.type == "system":
            out.append({"role": "system", "content": content})
        else:
            out.append({"role": "user", "content": content})
    return out


class ChatMatcha(BaseChatModel):
    """Chat model ที่เรียก {base_url}/chat/completions (ใช้ได้กับ Matcha, OpenRouter, vLLM, Ollama, LiteLLM)"""
    api_key: str
    model: str = "gpt-4o-mini"
    base_url: str = "https://aigateway.ntictsolution.com/v1"
    temperature: float = 0.1
    max_tokens: int = 1024
    timeout: int = 30
    verify_ssl: bool = True

    @property
    def _llm_type(self) -> str:
        return "matcha"

    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        """ให้ create_agent ผูก Tool เข้ากับโมเดลนี้ได้"""
        formatted = [convert_to_openai_tool(t) for t in tools]
        if tool_choice:
            kwargs["tool_choice"] = tool_choice
        return self.bind(tools=formatted, **kwargs)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        payload = {
            "model": self.model,
            "messages": _to_openai_messages(messages),
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        if stop:
            payload["stop"] = stop
        if kwargs.get("tools"):
            payload["tools"] = kwargs["tools"]
        if kwargs.get("tool_choice"):
            payload["tool_choice"] = kwargs["tool_choice"]

        data = _post_json(f"{self.base_url.rstrip('/')}/chat/completions", self.api_key, payload,
                          self.timeout, self.verify_ssl)
        msg = data["choices"][0]["message"]

        tool_calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc["function"]
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            tool_calls.append({"name": fn["name"], "args": args, "id": tc["id"], "type": "tool_call"})

        ai_msg = AIMessage(content=msg.get("content") or "", tool_calls=tool_calls)
        return ChatResult(generations=[ChatGeneration(message=ai_msg)])


class MatchaEmbeddings(Embeddings):
    """Embedding ที่เรียก {base_url}/embeddings (ใช้ได้กับ Matcha, OpenRouter, Custom Gateway)"""

    def __init__(self, api_key: str, model: str, base_url: str,
                 timeout: int = 30, verify_ssl: bool = True, batch_size: int = 32):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.verify_ssl = verify_ssl
        self.batch_size = batch_size

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        results: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            batch = texts[i:i + self.batch_size]
            payload = {"model": self.model, "input": batch, "encoding_format": "float"}
            data = _post_json(f"{self.base_url}/embeddings", self.api_key, payload,
                              self.timeout, self.verify_ssl)
            items = sorted(data["data"], key=lambda d: d.get("index", 0))
            results.extend(item["embedding"] for item in items)
        return results

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


# ---------------------------------------------------------------
# ส่วนที่ 3: Factory สร้าง LLM / Embedding ตาม provider
# ---------------------------------------------------------------
def _resolve_key_or_raise(env_name: str, db_conn: dict | None) -> str:
    val = (db_conn or {}).get("api_key") or ""
    if str(val).strip():
        if env_name in _OVERRIDES and _OVERRIDES[env_name]:
            return _OVERRIDES[env_name]
        return str(val).strip()
    return str(get_env(env_name, required=True))


def get_llm(provider: str | None = None, temperature: float | None = None):
    provider = (provider or get_env("LLM_PROVIDER", "groq") or "groq").strip().lower()
    temperature = temperature if temperature is not None else float(get_env("TEMPERATURE", "0.1") or 0.1)
    db_c = _lookup_db_connection(provider)

    if provider == "groq":
        from langchain_groq import ChatGroq
        model_val = (
            _OVERRIDES.get("GROQ_MODEL")
            or (db_c.get("default_model") if db_c else "")
            or get_env("GROQ_MODEL", "openai/gpt-oss-20b")
        )
        return ChatGroq(
            model=model_val,
            api_key=_resolve_key_or_raise("GROQ_API_KEY", db_c),
            temperature=temperature,
        )

    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI
        model_val = (
            _OVERRIDES.get("GEMINI_MODEL")
            or (db_c.get("default_model") if db_c else "")
            or get_env("GEMINI_MODEL", "gemini-2.5-flash")
        )
        return ChatGoogleGenerativeAI(
            model=model_val,
            google_api_key=_resolve_key_or_raise("GOOGLE_API_KEY", db_c),
            temperature=temperature,
        )

    if provider == "matcha":
        base_u = (
            _OVERRIDES.get("MATCHA_BASE_URL")
            or (db_c.get("url") if db_c else "")
            or get_env("MATCHA_BASE_URL", "https://aigateway.ntictsolution.com/v1")
        )
        model_val = (
            _OVERRIDES.get("MATCHA_MODEL")
            or (db_c.get("default_model") if db_c else "")
            or get_env("MATCHA_MODEL", "gpt-4o-mini")
        )
        return ChatMatcha(
            api_key=_resolve_key_or_raise("MATCHA_API_KEY", db_c),
            model=model_val,
            base_url=base_u,
            temperature=temperature,
            timeout=int(get_env("MATCHA_TIMEOUT", "30") or 30),
            verify_ssl=env_bool("MATCHA_VERIFY_SSL", True),
        )

    if provider == "openrouter":
        base_u = (
            _OVERRIDES.get("OPENROUTER_BASE_URL")
            or (db_c.get("url") if db_c else "")
            or get_env("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
        )
        model_val = (
            _OVERRIDES.get("OPENROUTER_MODEL")
            or (db_c.get("default_model") if db_c else "")
            or get_env("OPENROUTER_MODEL", "openai/gpt-4o-mini")
        )
        return ChatMatcha(
            api_key=_resolve_key_or_raise("OPENROUTER_API_KEY", db_c),
            model=model_val,
            base_url=base_u,
            temperature=temperature,
            timeout=int(get_env("OPENROUTER_TIMEOUT", "45") or 45),
            verify_ssl=True,
        )

    if provider == "custom":
        base_u = (
            _OVERRIDES.get("CUSTOM_BASE_URL")
            or (db_c.get("url") if db_c else "")
            or get_env("CUSTOM_BASE_URL", "http://localhost:11434/v1")
        )
        model_val = (
            _OVERRIDES.get("CUSTOM_MODEL")
            or (db_c.get("default_model") if db_c else "")
            or get_env("CUSTOM_MODEL", "gpt-4o-mini")
        )
        key_val = (
            _OVERRIDES.get("CUSTOM_API_KEY")
            or (db_c.get("api_key") if db_c else "")
            or get_env("CUSTOM_API_KEY", "not-needed")
            or "not-needed"
        )
        return ChatMatcha(
            api_key=key_val,
            model=model_val,
            base_url=base_u,
            temperature=temperature,
            timeout=int(get_env("CUSTOM_TIMEOUT", "60") or 60),
            verify_ssl=env_bool("CUSTOM_VERIFY_SSL", True),
        )

    # รองรับ Dynamic LLM Connection ทุกตัวที่เพิ่มไว้ในตาราง api_connections (เช่น gw_xxxx)
    if db_c and db_c.get("url"):
        dyn_model = (
            _OVERRIDES.get("DYNAMIC_LLM_MODEL")
            or str(db_c.get("default_model") or "").strip()
            or _OVERRIDES.get("CUSTOM_MODEL")
            or "gpt-4o-mini"
        )
        dyn_key = str(db_c.get("api_key") or "").strip() or "not-needed"
        return ChatMatcha(
            api_key=dyn_key,
            model=dyn_model,
            base_url=str(db_c["url"]).strip(),
            temperature=temperature,
            timeout=int(get_env("CUSTOM_TIMEOUT", "60") or 60),
            verify_ssl=env_bool("CUSTOM_VERIFY_SSL", True),
        )

    avail = ", ".join(list_dynamic_provider_ids("llm"))
    raise ValueError(f"ไม่รู้จัก LLM provider: {provider} (เลือกได้: {avail})")


def get_embeddings(provider: str | None = None):
    raw_prov = (provider or get_env("EMBEDDING_PROVIDER", "huggingface") or "huggingface").strip().lower()
    base_prov = raw_prov[4:] if raw_prov.startswith("emb_") else raw_prov
    db_c = _lookup_db_connection(f"emb_{base_prov}") or _lookup_db_connection(raw_prov) or _lookup_db_connection(base_prov)

    if base_prov == "huggingface":
        from langchain_huggingface import HuggingFaceEmbeddings
        model_val = (
            _OVERRIDES.get("HF_EMBEDDING_MODEL")
            or (db_c.get("default_model") if db_c and db_c.get("category") == "embedding" else "")
            or get_env("HF_EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
        )
        return HuggingFaceEmbeddings(model_name=model_val)

    if base_prov == "gemini":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings
        gem_main = _lookup_db_connection("gemini")
        key_val = (
            (db_c.get("api_key") if db_c else "")
            or (gem_main.get("api_key") if gem_main else "")
            or _resolve_key_or_raise("GOOGLE_API_KEY", db_c)
        )
        model_val = (
            _OVERRIDES.get("GEMINI_EMBEDDING_MODEL")
            or (db_c.get("default_model") if db_c and db_c.get("category") == "embedding" else "")
            or get_env("GEMINI_EMBEDDING_MODEL", "models/gemini-embedding-001")
        )
        return GoogleGenerativeAIEmbeddings(model=model_val, google_api_key=key_val)

    if base_prov == "matcha":
        m_main = _lookup_db_connection("matcha")
        key_val = (
            (db_c.get("api_key") if db_c else "")
            or (m_main.get("api_key") if m_main else "")
            or _resolve_key_or_raise("MATCHA_API_KEY", db_c)
        )
        base_u = (
            (db_c.get("url") if db_c else "")
            or (m_main.get("url") if m_main else "")
            or get_env("MATCHA_BASE_URL", "https://aigateway.ntictsolution.com/v1")
        )
        model_val = (
            _OVERRIDES.get("MATCHA_EMBEDDING_MODEL")
            or (db_c.get("default_model") if db_c and db_c.get("category") == "embedding" else "")
            or get_env("MATCHA_EMBEDDING_MODEL", "Qwen3-Embedding-4B")
        )
        return MatchaEmbeddings(
            api_key=key_val,
            model=model_val,
            base_url=base_u,
            timeout=int(get_env("MATCHA_TIMEOUT", "30") or 30),
            verify_ssl=env_bool("MATCHA_VERIFY_SSL", True),
        )

    if base_prov == "openrouter":
        or_main = _lookup_db_connection("openrouter")
        key_val = (
            (db_c.get("api_key") if db_c else "")
            or (or_main.get("api_key") if or_main else "")
            or _resolve_key_or_raise("OPENROUTER_API_KEY", db_c)
        )
        base_u = (
            (db_c.get("url") if db_c else "")
            or (or_main.get("url") if or_main else "")
            or get_env("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
        )
        model_val = (
            _OVERRIDES.get("OPENROUTER_EMBEDDING_MODEL")
            or (db_c.get("default_model") if db_c and db_c.get("category") == "embedding" else "")
            or get_env("OPENROUTER_EMBEDDING_MODEL", "openai/text-embedding-3-small")
        )
        return MatchaEmbeddings(
            api_key=key_val,
            model=model_val,
            base_url=base_u,
            timeout=int(get_env("OPENROUTER_TIMEOUT", "45") or 45),
            verify_ssl=True,
        )

    if base_prov == "custom":
        c_main = _lookup_db_connection("custom")
        key_val = (
            (db_c.get("api_key") if db_c else "")
            or (c_main.get("api_key") if c_main else "")
            or get_env("CUSTOM_API_KEY", "not-needed")
            or "not-needed"
        )
        base_u = (
            _OVERRIDES.get("CUSTOM_BASE_URL")
            or (db_c.get("url") if db_c else "")
            or (c_main.get("url") if c_main else "")
            or get_env("CUSTOM_BASE_URL", "http://localhost:11434/v1")
        )
        model_val = (
            _OVERRIDES.get("CUSTOM_EMBEDDING_MODEL")
            or (db_c.get("default_model") if db_c and db_c.get("category") == "embedding" else "")
            or get_env("CUSTOM_EMBEDDING_MODEL", "bge-m3")
        )
        return MatchaEmbeddings(
            api_key=key_val,
            model=model_val,
            base_url=base_u,
            timeout=int(get_env("CUSTOM_TIMEOUT", "60") or 60),
            verify_ssl=env_bool("CUSTOM_VERIFY_SSL", True),
        )

    # รองรับ Dynamic Embedding Connection ที่เพิ่มใหม่ในตาราง api_connections (เช่น gw_xxxx)
    if db_c and db_c.get("url"):
        if str(db_c["url"]).startswith("local://"):
            from langchain_huggingface import HuggingFaceEmbeddings
            m_local = (
                _OVERRIDES.get("DYNAMIC_EMBEDDING_MODEL")
                or str(db_c.get("default_model") or "").strip()
                or "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
            )
            return HuggingFaceEmbeddings(model_name=m_local)
        dyn_model = (
            _OVERRIDES.get("DYNAMIC_EMBEDDING_MODEL")
            or str(db_c.get("default_model") or "").strip()
            or _OVERRIDES.get("CUSTOM_EMBEDDING_MODEL")
            or "bge-m3"
        )
        dyn_key = str(db_c.get("api_key") or "").strip() or "not-needed"
        return MatchaEmbeddings(
            api_key=dyn_key,
            model=dyn_model,
            base_url=str(db_c["url"]).strip(),
            timeout=int(get_env("CUSTOM_TIMEOUT", "60") or 60),
            verify_ssl=env_bool("CUSTOM_VERIFY_SSL", True),
        )

    avail = ", ".join(list_dynamic_provider_ids("embedding"))
    raise ValueError(f"ไม่รู้จัก Embedding provider: {raw_prov} (เลือกได้: {avail})")


def embedding_id(provider: str | None = None) -> str:
    """ตัวระบุ embedding (provider + โมเดล) ใช้ตั้งชื่อ index ใน Chroma"""
    raw_prov = (provider or get_env("EMBEDDING_PROVIDER", "huggingface") or "huggingface").strip().lower()
    base_prov = raw_prov[4:] if raw_prov.startswith("emb_") else raw_prov
    builtin_map = {
        "huggingface": get_env("HF_EMBEDDING_MODEL", ""),
        "gemini": get_env("GEMINI_EMBEDDING_MODEL", ""),
        "matcha": get_env("MATCHA_EMBEDDING_MODEL", ""),
        "openrouter": get_env("OPENROUTER_EMBEDDING_MODEL", ""),
        "custom": get_env("CUSTOM_EMBEDDING_MODEL", ""),
    }
    if base_prov in builtin_map:
        return f"{base_prov}:{builtin_map[base_prov]}"
    db_c = _lookup_db_connection(raw_prov) or _lookup_db_connection(f"emb_{base_prov}")
    dyn_model = (
        _OVERRIDES.get("DYNAMIC_EMBEDDING_MODEL")
        or (str(db_c.get("default_model") or "").strip() if db_c else "")
        or get_env("CUSTOM_EMBEDDING_MODEL", "bge-m3")
    )
    return f"{raw_prov}:{dyn_model}"


def add_provider_args(parser: argparse.ArgumentParser, with_embedding: bool = False) -> None:
    parser.add_argument("--llm", choices=LLM_PROVIDERS, default=None,
                        help="LLM provider (ค่าเริ่มต้นอ่านจาก LLM_PROVIDER ใน .env)")
    if with_embedding:
        parser.add_argument("--embedding", choices=EMBEDDING_PROVIDERS, default=None,
                            help="Embedding provider (ค่าเริ่มต้นอ่านจาก EMBEDDING_PROVIDER ใน .env)")

# ---------------------------------------------------------------
# ส่วนที่ 5: ทดสอบการเชื่อมต่อ LLM และ Embedding จากหน้าตั้งค่า (โดยไม่ทับค่าจริง)
# ---------------------------------------------------------------
def test_llm_connection(params: dict) -> dict:
    """ทดสอบเรียก LLM ตาม provider และ model ที่ส่งมาจากหน้าฟอร์ม คืน {ok, provider, model, reply, ms}"""
    backup = dict(_OVERRIDES)
    started = time.perf_counter()
    try:
        prov = str(params.get("llm_provider") or get_env("LLM_PROVIDER", "groq")).lower()
        set_runtime_overrides({
            "LLM_PROVIDER": prov,
            "MATCHA_MODEL": params.get("matcha_model"),
            "OPENROUTER_MODEL": params.get("openrouter_model"),
            "GROQ_MODEL": params.get("groq_model"),
            "GEMINI_MODEL": params.get("gemini_model"),
            "CUSTOM_BASE_URL": params.get("custom_base_url"),
            "CUSTOM_MODEL": params.get("custom_model"),
            "DYNAMIC_LLM_MODEL": params.get("dynamic_llm_model") or params.get("custom_model"),
        })
        db_c = _lookup_db_connection(prov)
        model_name = {
            "matcha": get_env("MATCHA_MODEL", "gpt-4o-mini"),
            "openrouter": get_env("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
            "groq": get_env("GROQ_MODEL", "openai/gpt-oss-20b"),
            "gemini": get_env("GEMINI_MODEL", "gemini-2.5-flash"),
            "custom": get_env("CUSTOM_MODEL", "gpt-4o-mini"),
        }.get(prov) or (str(db_c.get("default_model") or "") if db_c else "") or get_env("CUSTOM_MODEL", "gpt-4o-mini")

        llm = get_llm(prov, temperature=0.0)
        res = llm.invoke("ตอบคำว่า OK คำเดียว")
        content = res.content if isinstance(res.content, str) else str(res.content)
        ms = int((time.perf_counter() - started) * 1000)
        return {
            "ok": True,
            "provider": prov,
            "model": model_name,
            "reply": content.strip()[:80],
            "ms": ms,
        }
    finally:
        _OVERRIDES.clear()
        _OVERRIDES.update(backup)


def test_embedding_connection(params: dict) -> dict:
    """ทดสอบสร้างเวกเตอร์ 1 ข้อความตาม provider และ model ที่ส่งมาจากหน้าฟอร์ม คืน {ok, provider, model, dimensions, ms}"""
    backup = dict(_OVERRIDES)
    started = time.perf_counter()
    try:
        prov = str(params.get("embedding_provider") or get_env("EMBEDDING_PROVIDER", "huggingface")).lower()
        set_runtime_overrides({
            "EMBEDDING_PROVIDER": prov,
            "HF_EMBEDDING_MODEL": params.get("hf_embedding_model"),
            "MATCHA_EMBEDDING_MODEL": params.get("matcha_embedding_model"),
            "OPENROUTER_EMBEDDING_MODEL": params.get("openrouter_embedding_model"),
            "GEMINI_EMBEDDING_MODEL": params.get("gemini_embedding_model"),
            "CUSTOM_BASE_URL": params.get("custom_base_url"),
            "CUSTOM_EMBEDDING_MODEL": params.get("custom_embedding_model"),
            "DYNAMIC_EMBEDDING_MODEL": params.get("dynamic_embedding_model") or params.get("custom_embedding_model"),
        })
        base_p = prov[4:] if prov.startswith("emb_") else prov
        db_c = _lookup_db_connection(prov) or _lookup_db_connection(f"emb_{base_p}")
        model_name = {
            "huggingface": get_env("HF_EMBEDDING_MODEL", ""),
            "matcha": get_env("MATCHA_EMBEDDING_MODEL", ""),
            "openrouter": get_env("OPENROUTER_EMBEDDING_MODEL", ""),
            "gemini": get_env("GEMINI_EMBEDDING_MODEL", ""),
            "custom": get_env("CUSTOM_EMBEDDING_MODEL", ""),
        }.get(base_p) or (str(db_c.get("default_model") or "") if db_c else "") or get_env("CUSTOM_EMBEDDING_MODEL", "bge-m3")

        emb = get_embeddings(prov)
        vec = emb.embed_query("ทดสอบระบบฐานความรู้")
        ms = int((time.perf_counter() - started) * 1000)
        return {
            "ok": True,
            "provider": prov,
            "model": model_name,
            "dimensions": len(vec),
            "ms": ms,
        }
    finally:
        _OVERRIDES.clear()
        _OVERRIDES.update(backup)

def test_ocr_connection(params: dict) -> dict:
    """ทดสอบการทำงานของ OCR (Tesseract หรือ Vision LLM) ด้วยภาพทดสอบในหน่วยความจำ"""
    import io
    from PIL import Image, ImageDraw

    backup = dict(_OVERRIDES)
    started = time.perf_counter()
    try:
        ocr_prov = str(params.get("ocr_provider") or get_env("OCR_PROVIDER", "tesseract")).lower()
        vision_model = str(
            params.get("ocr_vision_model") or get_env("OCR_VISION_MODEL", "ict-vllm/typhoon-ocr-1-5")
        ).strip()

        # สร้างภาพขาวขนาด 220x60 ที่มีตัวอักษร "OCR 12345"
        img = Image.new("RGB", (220, 60), color=(255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.text((20, 20), "OCR 12345", fill=(0, 0, 0))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        png_bytes = buf.getvalue()

        if ocr_prov == "vision":
            set_runtime_overrides({
                "OCR_PROVIDER": "vision",
                "OCR_VISION_MODEL": vision_model,
                "OCR_PAGE_TIMEOUT": "15",
            })
            from extract import _ocr_vision_png
            reply = _ocr_vision_png(png_bytes)
            ms = int((time.perf_counter() - started) * 1000)
            return {
                "ok": True,
                "provider": "vision",
                "model": vision_model,
                "reply": reply.strip()[:80],
                "ms": ms,
            }

        if ocr_prov == "openthai":
            set_runtime_overrides({"OCR_PROVIDER": "openthai"})
            from extract import _current_ocr_engine_label, _ocr_openthai_png
            reply = _ocr_openthai_png(png_bytes)
            ms = int((time.perf_counter() - started) * 1000)
            return {
                "ok": True,
                "provider": "openthai",
                "model": f"{_current_ocr_engine_label()} (ONNX CPU)",
                "reply": reply.strip()[:80] or "(พร้อมใช้งาน)",
                "ms": ms,
            }


        import pytesseract
        lang = get_env("OCR_LANG", "tha+eng") or "tha+eng"
        text = pytesseract.image_to_string(img, lang=lang, timeout=15)
        ms = int((time.perf_counter() - started) * 1000)
        return {
            "ok": True,
            "provider": "tesseract",
            "model": f"tesseract ({lang})",
            "reply": text.strip()[:80] or "(พร้อมใช้งาน)",
            "ms": ms,
        }
    finally:
        _OVERRIDES.clear()
        _OVERRIDES.update(backup)

def test_single_connection(params: dict) -> dict:
    """ทดสอบการเชื่อมต่อรายตัวจากหน้า Connections หรือป๊อปอัป Add/Edit (รองรับ llm, embedding, web_search, data_api)"""
    from db import get_extended_settings

    started = time.perf_counter()
    category = str(params.get("category") or "llm").strip().lower()
    conn_id = str(params.get("conn_id") or "").strip().lower()
    raw_url = str(params.get("url") or "").strip()
    raw_key = str(params.get("api_key") or "").strip()
    if "•" in raw_key:
        raw_key = ""  # ถ้าส่งค่าที่ถูก mask มา ให้ดึงคีย์จริงที่บันทึกไว้ในระบบแทน
    model = str(params.get("model") or "").strip()
    auth_header = str(params.get("auth_header") or "").strip()
    resource_id = str(params.get("resource_id") or "").strip()

    # ดึงข้อมูลและคีย์จริงที่เก็บไว้ในตาราง api_connections (หรือ fallback จาก custom_connections เดิม)
    db_saved = _lookup_db_connection(conn_id)
    ext = get_extended_settings()
    saved_custom = db_saved or next(
        (c for c in (ext.get("custom_connections") or []) if str(c.get("id", "")).lower() == conn_id),
        None,
    )
    is_builtin_id = False
    if saved_custom:
        base_chk = conn_id.replace("emb_", "", 1) if conn_id.startswith("emb_") else conn_id
        if base_chk in ("matcha", "openrouter", "groq", "gemini", "custom", "huggingface", "tavily", "datagoth"):
            is_builtin_id = True
    if saved_custom:
        raw_url = raw_url or str(saved_custom.get("url") or "").strip()
        raw_key = raw_key or str(saved_custom.get("api_key") or "").strip()
        model = model or str(saved_custom.get("default_model") or "").strip()
        auth_header = auth_header or str(saved_custom.get("auth_header") or "").strip()
        resource_id = resource_id or str(saved_custom.get("resource_id") or "").strip()
        category = str(params.get("category") or saved_custom.get("category") or category).lower()

    base_id = conn_id.replace("emb_", "", 1) if conn_id.startswith("emb_") else conn_id

    # --- หมวดที่ 1: AI / LLM Gateway ---
    if category == "llm":
        if base_id in ("matcha", "openrouter", "groq", "gemini", "custom") and (not saved_custom or is_builtin_id):
            backup = dict(_OVERRIDES)
            try:
                key_env_map = {
                    "matcha": ("MATCHA_BASE_URL", "MATCHA_API_KEY", "MATCHA_MODEL", "gpt-4o-mini"),
                    "openrouter": ("OPENROUTER_BASE_URL", "OPENROUTER_API_KEY", "OPENROUTER_MODEL", "openai/gpt-4o-mini"),
                    "groq": (None, "GROQ_API_KEY", "GROQ_MODEL", "openai/gpt-oss-20b"),
                    "gemini": (None, "GOOGLE_API_KEY", "GEMINI_MODEL", "gemini-2.5-flash"),
                    "custom": ("CUSTOM_BASE_URL", "CUSTOM_API_KEY", "CUSTOM_MODEL", "gpt-4o-mini"),
                }
                u_env, k_env, m_env, def_m = key_env_map[base_id]
                ov = {"LLM_PROVIDER": base_id}
                if u_env and raw_url:
                    ov[u_env] = raw_url
                if k_env and raw_key:
                    ov[k_env] = raw_key
                if model:
                    ov[m_env] = model
                set_runtime_overrides(ov)
                llm = get_llm(base_id, temperature=0.0)
                res = llm.invoke("ตอบคำว่า OK คำเดียว")
                reply = (res.content if isinstance(res.content, str) else str(res.content)).strip()[:80]
                return {
                    "ok": True,
                    "category": "llm",
                    "provider": base_id,
                    "model": get_env(m_env, def_m),
                    "detail": f'ตอบกลับ: "{reply}"',
                    "ms": int((time.perf_counter() - started) * 1000),
                }
            finally:
                _OVERRIDES.clear()
                _OVERRIDES.update(backup)

        # Custom / New OpenAI-Compatible LLM Gateway
        if not raw_url:
            raise RuntimeError("กรุณาระบุ API Base URL")
        target_model = model or "gpt-4o-mini"
        llm = ChatMatcha(
            api_key=raw_key or "not-needed",
            model=target_model,
            base_url=raw_url,
            temperature=0.0,
            max_tokens=32,
            timeout=20,
        )
        res = llm.invoke("ตอบคำว่า OK คำเดียว")
        reply = (res.content if isinstance(res.content, str) else str(res.content)).strip()[:80]
        return {
            "ok": True,
            "category": "llm",
            "provider": conn_id or "custom-llm",
            "model": target_model,
            "detail": f'ตอบกลับ: "{reply}"',
            "ms": int((time.perf_counter() - started) * 1000),
        }

    # --- หมวดที่ 2: Embedding Gateway ---
    if category == "embedding":
        if base_id in ("huggingface", "matcha", "openrouter", "gemini", "custom") and (not saved_custom or is_builtin_id):
            backup = dict(_OVERRIDES)
            try:
                emb_env_map = {
                    "huggingface": (None, None, "HF_EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"),
                    "matcha": ("MATCHA_BASE_URL", "MATCHA_API_KEY", "MATCHA_EMBEDDING_MODEL", "Qwen3-Embedding-4B"),
                    "openrouter": ("OPENROUTER_BASE_URL", "OPENROUTER_API_KEY", "OPENROUTER_EMBEDDING_MODEL", "openai/text-embedding-3-small"),
                    "gemini": (None, "GOOGLE_API_KEY", "GEMINI_EMBEDDING_MODEL", "models/gemini-embedding-001"),
                    "custom": ("CUSTOM_BASE_URL", "CUSTOM_API_KEY", "CUSTOM_EMBEDDING_MODEL", "bge-m3"),
                }
                u_env, k_env, m_env, def_m = emb_env_map[base_id]
                ov = {"EMBEDDING_PROVIDER": base_id}
                if u_env and raw_url:
                    ov[u_env] = raw_url
                if k_env and raw_key:
                    ov[k_env] = raw_key
                if model:
                    ov[m_env] = model
                set_runtime_overrides(ov)
                emb = get_embeddings(base_id)
                vec = emb.embed_query("ทดสอบระบบคลังความรู้")
                return {
                    "ok": True,
                    "category": "embedding",
                    "provider": base_id,
                    "model": get_env(m_env, def_m),
                    "detail": f"สร้างเวกเตอร์สำเร็จ ({len(vec)} มิติ)",
                    "ms": int((time.perf_counter() - started) * 1000),
                }
            finally:
                _OVERRIDES.clear()
                _OVERRIDES.update(backup)

        if not raw_url:
            raise RuntimeError("กรุณาระบุ Embedding API Base URL")
        target_model = model or "bge-m3"
        emb = MatchaEmbeddings(api_key=raw_key or "not-needed", model=target_model, base_url=raw_url, timeout=20)
        vec = emb.embed_query("ทดสอบระบบคลังความรู้")
        return {
            "ok": True,
            "category": "embedding",
            "provider": conn_id or "custom-embedding",
            "model": target_model,
            "detail": f"สร้างเวกเตอร์สำเร็จ ({len(vec)} มิติ)",
            "ms": int((time.perf_counter() - started) * 1000),
        }

    # --- หมวดที่ 3: Web Search & Crawling Provider ---
    if category == "web_search":
        url = (raw_url or get_env("TAVILY_BASE_URL", "https://api.tavily.com") or "https://api.tavily.com").rstrip("/")
        key = raw_key or (get_env("TAVILY_API_KEY", "") if base_id == "tavily" else "")
        if "tavily.com" in url.lower() or base_id == "tavily":
            if not key:
                raise RuntimeError("ยังไม่ได้ตั้งค่า Tavily API Key")
            resp = requests.post(
                f"{url}/search",
                json={"api_key": key, "query": "ประเทศไทย", "max_results": 1},
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            cnt = len(data.get("results") or [])
            return {
                "ok": True,
                "category": "web_search",
                "provider": "tavily",
                "model": "Tavily Search",
                "detail": f"ค้นหาเว็บสำเร็จ (พบ {cnt} รายการตัวอย่าง)",
                "ms": int((time.perf_counter() - started) * 1000),
            }

        headers = {"Authorization": f"Bearer {key}"} if key else {}
        resp = requests.get(url, headers=headers, timeout=15)
        resp.raise_for_status()
        return {
            "ok": True,
            "category": "web_search",
            "provider": conn_id or "search-api",
            "model": "HTTP GET",
            "detail": f"เชื่อมต่อสำเร็จ (HTTP {resp.status_code})",
            "ms": int((time.perf_counter() - started) * 1000),
        }

    # --- หมวดที่ 4: API Data Provider (เช่น Data.go.th CKAN API หน้า 39-40) ---
    if category == "data_api":
        url = (raw_url or get_env("DATAGOTH_BASE_URL", "https://opend.data.go.th/get-ckan/datastore_search") or "").strip()
        key = raw_key or (get_env("DATAGOTH_API_KEY", "") if base_id == "datagoth" else "")
        res_id = resource_id or (get_env("DATAGOTH_RESOURCE_ID", "") if base_id == "datagoth" else "")
        hdr_name = auth_header or ("api-key" if ("data.go.th" in url.lower() or base_id == "datagoth") else "Authorization")

        if not url:
            raise RuntimeError("กรุณาระบุ Endpoint URL ของ Data API")
        if ("data.go.th" in url.lower() or base_id == "datagoth") and not key:
            raise RuntimeError("กรุณาตั้งค่า API Key จาก opend.data.go.th ก่อนทดสอบ (Header: api-key)")

        headers = {"Accept": "application/json"}
        if key:
            if hdr_name.lower() == "authorization" and not key.lower().startswith("bearer "):
                headers["Authorization"] = f"Bearer {key}"
            else:
                headers[hdr_name] = key

        query_params = {}
        if res_id and "resource_id=" not in url:
            query_params["resource_id"] = res_id
            query_params["limit"] = 5
        elif "datastore_search" in url and "resource_id=" not in url and not res_id:
            # ตัวอย่าง resource_id มาตรฐานจากคู่มือ Data.go.th หน้า 37 เผื่อผู้ใช้ยังไม่ใส่ resource_id
            query_params["resource_id"] = "2ed9b52e-5cb9-4a81-bc72-865653b3c42d"
            query_params["limit"] = 1

        resp = requests.get(url, headers=headers, params=query_params or None, timeout=20)
        if resp.status_code in (401, 403):
            raise RuntimeError(f"API ปฏิเสธสิทธิ์ (HTTP {resp.status_code}) กรุณาตรวจสอบ API Key ({hdr_name})")
        resp.raise_for_status()

        detail_msg = f"HTTP {resp.status_code}"
        try:
            j = resp.json()
            if isinstance(j, dict):
                if "result" in j and isinstance(j["result"], dict) and "records" in j["result"]:
                    recs = j["result"]["records"]
                    detail_msg = f"ดึงข้อมูล CKAN สำเร็จ ({len(recs)} แถวตัวอย่าง)"
                elif "data" in j and isinstance(j["data"], list):
                    detail_msg = f"ดึงข้อมูลสำเร็จ ({len(j['data'])} รายการ)"
                elif j.get("success") is False:
                    raise RuntimeError(f"API ตอบกลับ success=false: {str(j.get('error'))[:120]}")
        except ValueError:
            detail_msg = f"เชื่อมต่อสำเร็จ ({len(resp.text)} bytes)"

        return {
            "ok": True,
            "category": "data_api",
            "provider": base_id or "data-api",
            "model": hdr_name,
            "detail": detail_msg,
            "ms": int((time.perf_counter() - started) * 1000),
        }

    raise ValueError(f"ไม่รู้จักหมวดหมู่การเชื่อมต่อ: {category}")
