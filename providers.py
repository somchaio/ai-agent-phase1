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


def list_matcha_models(timeout: int = 10) -> dict[str, list[str]]:
    """ดึงรายชื่อโมเดลจาก Matcha API (/models) แล้วแยกเป็น llm, embedding, ocr"""
    api_key = get_env("MATCHA_API_KEY", "")
    base_url = (get_env("MATCHA_BASE_URL", "https://aigateway.ntictsolution.com/v1") or "").rstrip("/")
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
def get_llm(provider: str | None = None, temperature: float | None = None):
    provider = (provider or get_env("LLM_PROVIDER", "groq")).lower()
    temperature = temperature if temperature is not None else float(get_env("TEMPERATURE", "0.1"))

    if provider == "groq":
        from langchain_groq import ChatGroq
        return ChatGroq(
            model=get_env("GROQ_MODEL", "openai/gpt-oss-20b"),
            api_key=get_env("GROQ_API_KEY", required=True),
            temperature=temperature,
        )

    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI
        return ChatGoogleGenerativeAI(
            model=get_env("GEMINI_MODEL", "gemini-2.5-flash"),
            google_api_key=get_env("GOOGLE_API_KEY", required=True),
            temperature=temperature,
        )

    if provider == "matcha":
        return ChatMatcha(
            api_key=get_env("MATCHA_API_KEY", required=True),
            model=get_env("MATCHA_MODEL", "gpt-4o-mini"),
            base_url=get_env("MATCHA_BASE_URL", "https://aigateway.ntictsolution.com/v1"),
            temperature=temperature,
            timeout=int(get_env("MATCHA_TIMEOUT", "30")),
            verify_ssl=env_bool("MATCHA_VERIFY_SSL", True),
        )

    if provider == "openrouter":
        return ChatMatcha(
            api_key=get_env("OPENROUTER_API_KEY", required=True),
            model=get_env("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
            base_url=get_env("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
            temperature=temperature,
            timeout=int(get_env("OPENROUTER_TIMEOUT", "45")),
            verify_ssl=True,
        )

    if provider == "custom":
        return ChatMatcha(
            api_key=get_env("CUSTOM_API_KEY", "not-needed") or "not-needed",
            model=get_env("CUSTOM_MODEL", "gpt-4o-mini"),
            base_url=get_env("CUSTOM_BASE_URL", "http://localhost:11434/v1"),
            temperature=temperature,
            timeout=int(get_env("CUSTOM_TIMEOUT", "60")),
            verify_ssl=env_bool("CUSTOM_VERIFY_SSL", True),
        )

    raise ValueError(f"ไม่รู้จัก LLM provider: {provider} (เลือกได้: {', '.join(LLM_PROVIDERS)})")


def get_embeddings(provider: str | None = None):
    provider = (provider or get_env("EMBEDDING_PROVIDER", "huggingface")).lower()

    if provider == "huggingface":
        from langchain_huggingface import HuggingFaceEmbeddings
        return HuggingFaceEmbeddings(
            model_name=get_env("HF_EMBEDDING_MODEL",
                               "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
        )

    if provider == "gemini":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings
        return GoogleGenerativeAIEmbeddings(
            model=get_env("GEMINI_EMBEDDING_MODEL", "models/gemini-embedding-001"),
            google_api_key=get_env("GOOGLE_API_KEY", required=True),
        )

    if provider == "matcha":
        return MatchaEmbeddings(
            api_key=get_env("MATCHA_API_KEY", required=True),
            model=get_env("MATCHA_EMBEDDING_MODEL", "Qwen3-Embedding-4B"),
            base_url=get_env("MATCHA_BASE_URL", "https://aigateway.ntictsolution.com/v1"),
            timeout=int(get_env("MATCHA_TIMEOUT", "30")),
            verify_ssl=env_bool("MATCHA_VERIFY_SSL", True),
        )

    if provider == "openrouter":
        return MatchaEmbeddings(
            api_key=get_env("OPENROUTER_API_KEY", required=True),
            model=get_env("OPENROUTER_EMBEDDING_MODEL", "openai/text-embedding-3-small"),
            base_url=get_env("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
            timeout=int(get_env("OPENROUTER_TIMEOUT", "45")),
            verify_ssl=True,
        )

    if provider == "custom":
        return MatchaEmbeddings(
            api_key=get_env("CUSTOM_API_KEY", "not-needed") or "not-needed",
            model=get_env("CUSTOM_EMBEDDING_MODEL", "bge-m3"),
            base_url=get_env("CUSTOM_BASE_URL", "http://localhost:11434/v1"),
            timeout=int(get_env("CUSTOM_TIMEOUT", "60")),
            verify_ssl=env_bool("CUSTOM_VERIFY_SSL", True),
        )

    raise ValueError(f"ไม่รู้จัก Embedding provider: {provider} (เลือกได้: {', '.join(EMBEDDING_PROVIDERS)})")


def embedding_id(provider: str | None = None) -> str:
    """ตัวระบุ embedding (provider + โมเดล) ใช้ตั้งชื่อ index ใน Chroma"""
    provider = (provider or get_env("EMBEDDING_PROVIDER", "huggingface")).lower()
    model = {
        "huggingface": get_env("HF_EMBEDDING_MODEL", ""),
        "gemini": get_env("GEMINI_EMBEDDING_MODEL", ""),
        "matcha": get_env("MATCHA_EMBEDDING_MODEL", ""),
        "openrouter": get_env("OPENROUTER_EMBEDDING_MODEL", ""),
        "custom": get_env("CUSTOM_EMBEDDING_MODEL", ""),
    }.get(provider, "")
    return f"{provider}:{model}"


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
        })
        model_name = {
            "matcha": get_env("MATCHA_MODEL", "gpt-4o-mini"),
            "openrouter": get_env("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
            "groq": get_env("GROQ_MODEL", "openai/gpt-oss-20b"),
            "gemini": get_env("GEMINI_MODEL", "gemini-2.5-flash"),
            "custom": get_env("CUSTOM_MODEL", "gpt-4o-mini"),
        }.get(prov, "")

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
        })
        model_name = {
            "huggingface": get_env("HF_EMBEDDING_MODEL", ""),
            "matcha": get_env("MATCHA_EMBEDDING_MODEL", ""),
            "openrouter": get_env("OPENROUTER_EMBEDDING_MODEL", ""),
            "gemini": get_env("GEMINI_EMBEDDING_MODEL", ""),
            "custom": get_env("CUSTOM_EMBEDDING_MODEL", ""),
        }.get(prov, "")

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
            from extract import _ocr_openthai_png
            reply = _ocr_openthai_png(png_bytes)
            ms = int((time.perf_counter() - started) * 1000)
            return {
                "ok": True,
                "provider": "openthai",
                "model": "OpenThai 2.0 OCR Text (ONNX CPU)",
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
