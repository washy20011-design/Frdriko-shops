"""Fad AI — Unified Multi-Model LLM & Knowledge Base Gateway for Fedriko Shops.

Pure Python standard library only (no anthropic/openai/requests packages required):
- Supports ANY number of simultaneously configured AI models (preconfigured with
  Claude Haiku 4.5, Claude Sonnet 4.6, Claude Opus 5.5 — add/edit/delete/reorder freely).
- Works with BOTH Anthropic Messages API (`/v1/messages`) and OpenAI-compatible APIs
  (`/chat/completions`), auto-detected per model or set explicitly.
- Supports direct model selection by the user/admin AND automatic fallback cascade
  (if model #1 fails or times out, seamlessly tries the next enabled model).
- Controls all knowledge-base layers from admin settings (`useLearnedCache`, `useMiniNn`,
  `useKb100k`, `useExternalLlm`, `autoCacheAnswers`, `allowUserModelSelect`).
- Automatic sliding context window so context renews automatically and never overflows.
- Strict 0-emoji output sanitizer, per-user hourly & global daily rate limits.
- Stores all API keys strictly in `fad_ai_secrets.json` (0600), never inside `store_data.json`
  and never exposed in GET responses.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SECRETS_PATH = os.path.join(BASE_DIR, "fad_ai_secrets.json")
BOT_DISPLAY_NAME = "Fad AI"

EMOJI_RE = re.compile(
    r"[\U0001F000-\U0001FAFF\U00002600-\U000027BF\uFE0F\u200D]"
)

DEFAULT_MODELS = [
    {
        "id": "haiku",
        "label": "Haiku 4.5",
        "model": "claude-haiku-4-5",
        "apiFormat": "auto",
        "baseUrl": "",
        "maxTokens": 380,
        "temperature": 0.4,
        "enabled": True,
    },
    {
        "id": "sonnet",
        "label": "Sonnet 4.6",
        "model": "claude-sonnet-4-6",
        "apiFormat": "auto",
        "baseUrl": "",
        "maxTokens": 500,
        "temperature": 0.4,
        "enabled": True,
    },
    {
        "id": "opus",
        "label": "Opus 5.5",
        "model": "claude-opus-5-5",
        "apiFormat": "auto",
        "baseUrl": "",
        "maxTokens": 600,
        "temperature": 0.4,
        "enabled": True,
    },
]

DEFAULT_FAD_AI_SETTINGS = {
    "enabled": False,
    "botName": BOT_DISPLAY_NAME,
    "apiFormat": "auto",  # "auto" | "anthropic" | "openai"
    "baseUrl": "https://api.gym-rat.online",
    "defaultModelId": "haiku",
    "allowUserModelSelect": True,
    "fallbackCascade": True,
    "useLearnedCache": True,
    "useMiniNn": True,
    "useKb100k": True,
    "autoCacheAnswers": True,
    "contextMessages": 8,
    "userHourlyLimit": 15,
    "globalDailyLimit": 500,
    "timeoutSeconds": 20,
    "systemPromptExtra": "",
    "models": [dict(m) for m in DEFAULT_MODELS],
}

_USAGE_LOCK = threading.RLock()
_USER_TIMESTAMPS: dict[str, list[float]] = {}
_GLOBAL_TIMESTAMPS: list[float] = []


def strip_emojis(text: object) -> str:
    cleaned = EMOJI_RE.sub("", str(text or ""))
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def normalize_base_url(value: object, allow_empty: bool = False) -> str:
    url = str(value or "").strip().rstrip("/")
    if not url:
        return "" if allow_empty else DEFAULT_FAD_AI_SETTINGS["baseUrl"]
    try:
        parsed = urlsplit(url)
    except ValueError:
        return ""
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return ""
    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"} or host.endswith(".local"):
        return ""
    return url


def _clean_model_id(raw_id: object, fallback_idx: int) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "", str(raw_id or "").strip().lower())[:32]
    return cleaned or f"model_{fallback_idx + 1}"


def normalize_model_entry(raw: object, idx: int = 0) -> dict | None:
    if not isinstance(raw, dict):
        return None
    model_name = str(raw.get("model") or "").strip()[:120]
    if not model_name:
        return None
    mid = _clean_model_id(raw.get("id") or model_name, idx)
    label = strip_emojis(raw.get("label") or model_name)[:48] or model_name[:48]
    fmt = str(raw.get("apiFormat") or "auto").strip().lower()
    if fmt not in {"auto", "anthropic", "openai"}:
        fmt = "auto"
    base_url = normalize_base_url(raw.get("baseUrl", ""), allow_empty=True)
    try:
        max_tokens = max(64, min(2000, int(raw.get("maxTokens", 400))))
    except (TypeError, ValueError):
        max_tokens = 400
    try:
        temp = round(max(0.0, min(1.0, float(raw.get("temperature", 0.4)))), 2)
    except (TypeError, ValueError):
        temp = 0.4
    return {
        "id": mid,
        "label": label,
        "model": model_name,
        "apiFormat": fmt,
        "baseUrl": base_url,
        "maxTokens": max_tokens,
        "temperature": temp,
        "enabled": bool(raw.get("enabled", True)),
    }


def normalize_fad_ai_settings(raw: object) -> dict:
    src = raw if isinstance(raw, dict) else {}
    out = dict(DEFAULT_FAD_AI_SETTINGS)
    out["enabled"] = bool(src.get("enabled", False))
    out["botName"] = strip_emojis(src.get("botName") or BOT_DISPLAY_NAME)[:40] or BOT_DISPLAY_NAME
    fmt = str(src.get("apiFormat") or "auto").strip().lower()
    out["apiFormat"] = fmt if fmt in {"auto", "anthropic", "openai"} else "auto"
    out["baseUrl"] = normalize_base_url(src.get("baseUrl", out["baseUrl"])) or DEFAULT_FAD_AI_SETTINGS["baseUrl"]
    for bkey in (
        "allowUserModelSelect",
        "fallbackCascade",
        "useLearnedCache",
        "useMiniNn",
        "useKb100k",
        "autoCacheAnswers",
    ):
        out[bkey] = bool(src.get(bkey, DEFAULT_FAD_AI_SETTINGS[bkey]))
    for ikey, lo, hi, default in (
        ("contextMessages", 2, 20, 8),
        ("userHourlyLimit", 1, 200, 15),
        ("globalDailyLimit", 10, 50000, 500),
        ("timeoutSeconds", 5, 35, 20),
    ):
        try:
            val = int(src.get(ikey, default))
        except (TypeError, ValueError):
            val = default
        out[ikey] = max(lo, min(hi, val))
    out["systemPromptExtra"] = strip_emojis(src.get("systemPromptExtra", ""))[:1000]

    raw_models = src.get("models")
    models: list[dict] = []
    seen_ids: set[str] = set()
    if isinstance(raw_models, list) and raw_models:
        for idx, item in enumerate(raw_models[:100]):
            norm = normalize_model_entry(item, idx)
            if not norm:
                continue
            mid = norm["id"]
            if mid in seen_ids:
                mid = f"{mid}_{idx + 1}"
                norm["id"] = mid
            seen_ids.add(mid)
            models.append(norm)
    if not models:
        models = [dict(m) for m in DEFAULT_MODELS]
    out["models"] = models

    req_default = str(src.get("defaultModelId") or "").strip().lower()
    if any(m["id"] == req_default for m in models):
        out["defaultModelId"] = req_default
    else:
        first_enabled = next((m["id"] for m in models if m["enabled"]), models[0]["id"])
        out["defaultModelId"] = first_enabled
    return out


# ---------------- Secret key storage (outside store_data.json) ----------------

def _read_secrets_file(secrets_path: str | None = None) -> dict:
    path = secrets_path or SECRETS_PATH
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {
                "default": str(data.get("default") or "").strip(),
                "models": {
                    str(k): str(v).strip()
                    for k, v in (data.get("models") or {}).items()
                    if isinstance(v, str) and v.strip()
                },
            }
    except (OSError, ValueError):
        pass
    return {"default": "", "models": {}}


def _write_secrets_file(data: dict, secrets_path: str | None = None) -> bool:
    path = secrets_path or SECRETS_PATH
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except Exception:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise
    return True


def _validate_api_key(key: str) -> str:
    clean = str(key or "").strip()
    if len(clean) > 512 or any(ch in clean for ch in "\r\n\x00"):
        raise ValueError("Некорректный формат API-ключа.")
    return clean


def save_api_key(api_key: str, model_id: str | None = None, secrets_path: str | None = None) -> bool:
    clean = _validate_api_key(api_key)
    data = _read_secrets_file(secrets_path)
    if model_id:
        mid = str(model_id).strip().lower()
        if clean:
            data["models"][mid] = clean
        else:
            data["models"].pop(mid, None)
    else:
        data["default"] = clean
    return _write_secrets_file(data, secrets_path)


def get_api_key(model_id: str | None = None, secrets_path: str | None = None) -> str:
    data = _read_secrets_file(secrets_path)
    if model_id:
        per_model = data["models"].get(str(model_id).strip().lower(), "")
        if per_model:
            return per_model
    return data.get("default", "")


def get_key_status(settings: dict, secrets_path: str | None = None) -> dict:
    data = _read_secrets_file(secrets_path)
    has_default = bool(data.get("default"))
    per_model = {
        m["id"]: bool(data["models"].get(m["id"]))
        for m in settings.get("models", [])
    }
    return {"hasDefaultKey": has_default, "modelKeys": per_model}


def get_public_models(raw_settings: object, secrets_path: str | None = None) -> dict:
    """Safe payload for chat UI: lets user see/select enabled Fad AI models."""
    settings = normalize_fad_ai_settings(raw_settings)
    models = [
        {"id": m["id"], "label": m["label"], "model": m["model"]}
        for m in settings["models"]
        if m.get("enabled")
    ]
    return {
        "botName": settings["botName"],
        "llmEnabled": bool(settings["enabled"] and (get_api_key(None, secrets_path) or any(get_api_key(m["id"], secrets_path) for m in models))),
        "allowUserModelSelect": bool(settings["allowUserModelSelect"]),
        "defaultModelId": settings["defaultModelId"],
        "models": models,
    }


# ---------------- Prompt, sliding context & quota ----------------

def build_store_system_prompt(db: dict | None, extra_prompt: str = "", bot_name: str = BOT_DISPLAY_NAME) -> str:
    db = db if isinstance(db, dict) else {}
    products = [
        f"- {p.get('title')}: {p.get('price')}"
        for p in (db.get("products") or [])
        if isinstance(p, dict) and not p.get("hidden")
    ][:15]
    ranks = []
    for r in (db.get("ranks") or [])[:10]:
        if not isinstance(r, dict) or r.get("status") == "hidden":
            continue
        prices = r.get("prices") if isinstance(r.get("prices"), dict) else {}
        ranks.append(
            f"- {r.get('title')}: {prices.get('month', 0)} р/мес, {prices.get('year', 0)} р/год, "
            f"{prices.get('forever', 0)} р навсегда, скидка {r.get('discount', 0)}%"
        )
    wheels = [
        f"- {w.get('title')}: {'бесплатно' if w.get('accessMode') == 'free' else str(w.get('price', 0)) + ' р'}"
        for w in (db.get("wheels") or [])[:12]
        if isinstance(w, dict) and w.get("active", True)
    ]
    socials = db.get("socials") if isinstance(db.get("socials"), dict) else {}
    lines = [
        f"Ты {bot_name} — вежливый, быстрый и точный ИИ-помощник интернет-магазина Fedriko Shops (дизайн, скины, ресурс-паки, сборки и моды для Minecraft).",
        "Правила ответа:",
        "1. Отвечай строго на русском языке, кратко и по делу.",
        "2. ЗАПРЕЩЕНО использовать любые эмодзи и смайлики.",
        "3. Не выдумывай несуществующие скидки, промокоды, возвраты или функции.",
        "4. Если вопрос касается ручной проверки чека, возврата ошибочного перевода или спора по заказу — направляй в раздел «Чаты» -> «Обратиться в поддержку».",
        "5. По общим вопросам Minecraft (скины, ресурс-паки, Lunar/Badlion, Forge/Fabric) давай понятную практическую инструкцию.",
    ]
    if products:
        lines.append("Актуальные товары:\n" + "\n".join(products))
    if ranks:
        lines.append("Актуальные звания:\n" + "\n".join(ranks))
    if wheels:
        lines.append("Актуальные колёса фортуны:\n" + "\n".join(wheels))
    if socials:
        soc_parts = [f"{k}: {v}" for k, v in socials.items() if isinstance(v, str) and v.startswith("https://")]
        if soc_parts:
            lines.append("Официальные ссылки: " + ", ".join(soc_parts))
    if extra_prompt:
        lines.append("Дополнительные указания администратора:\n" + strip_emojis(extra_prompt))
    return "\n\n".join(lines)


def _extract_recent_dialogue(history: list[dict] | None, current_question: str, context_messages: int) -> list[dict]:
    raw_turns = []
    for item in (history or []):
        if not isinstance(item, dict):
            continue
        txt = str(item.get("text") or "").strip()
        if not txt:
            continue
        sender = item.get("sender")
        role = "assistant" if sender == "bot" or item.get("fromAdmin") else "user"
        raw_turns.append({"role": role, "content": txt[:600]})

    q_clean = str(current_question or "").strip()[:800]
    if raw_turns and raw_turns[-1]["role"] == "user" and raw_turns[-1]["content"] == q_clean:
        raw_turns = raw_turns[:-1]

    window = max(0, int(context_messages))
    turns = raw_turns[-window:] if window > 0 else []
    turns.append({"role": "user", "content": q_clean})

    merged: list[dict] = []
    for turn in turns:
        if not merged and turn["role"] != "user":
            continue
        if merged and merged[-1]["role"] == turn["role"]:
            merged[-1]["content"] = (merged[-1]["content"] + "\n" + turn["content"])[:1000]
        else:
            merged.append({"role": turn["role"], "content": turn["content"]})
    if not merged or merged[-1]["role"] != "user":
        merged.append({"role": "user", "content": q_clean})
    return merged


def detect_api_format(api_format: str, base_url: str, model_name: str, api_key: str) -> str:
    fmt = str(api_format or "auto").lower()
    if fmt in {"anthropic", "openai"}:
        return fmt
    b = str(base_url or "").lower()
    m = str(model_name or "").lower()
    if b.endswith("/v1/messages") or b.endswith("/messages"):
        return "anthropic"
    if b.endswith("/chat/completions") or "openrouter.ai" in b or "deepseek.com" in b:
        return "openai"
    if api_key.startswith("sk-ant-") or m.startswith("claude") or "anthropic" in b:
        return "anthropic"
    return "openai"


def _check_and_record_quota(user_id: str, user_hourly_limit: int, global_daily_limit: int) -> tuple[bool, str]:
    now = time.time()
    uid = str(user_id or "anonymous")
    with _USAGE_LOCK:
        global _GLOBAL_TIMESTAMPS
        _GLOBAL_TIMESTAMPS = [t for t in _GLOBAL_TIMESTAMPS if now - t < 86400.0]
        if len(_GLOBAL_TIMESTAMPS) >= global_daily_limit:
            return False, "global_daily_limit"
        user_stamps = [t for t in _USER_TIMESTAMPS.get(uid, []) if now - t < 3600.0]
        if len(user_stamps) >= user_hourly_limit:
            _USER_TIMESTAMPS[uid] = user_stamps
            return False, "user_hourly_limit"
        user_stamps.append(now)
        _USER_TIMESTAMPS[uid] = user_stamps
        _GLOBAL_TIMESTAMPS.append(now)
        return True, "ok"


def get_usage_stats() -> dict:
    now = time.time()
    with _USAGE_LOCK:
        daily = sum(1 for t in _GLOBAL_TIMESTAMPS if now - t < 86400.0)
        hourly = sum(1 for t in _GLOBAL_TIMESTAMPS if now - t < 3600.0)
    return {"requestsLastHour": hourly, "requestsLast24h": daily}


def reset_usage_stats():
    with _USAGE_LOCK:
        _USER_TIMESTAMPS.clear()
        _GLOBAL_TIMESTAMPS.clear()


def _call_single_model(
    model_cfg: dict,
    *,
    global_base_url: str,
    global_format: str,
    timeout_seconds: int,
    system_prompt: str,
    dialogue: list[dict],
    secrets_path: str | None = None,
) -> dict:
    api_key = get_api_key(model_cfg["id"], secrets_path)
    if not api_key:
        return {"ok": False, "reason": "missing_api_key", "answer": "", "modelId": model_cfg["id"]}
    base_url = model_cfg.get("baseUrl") or global_base_url
    if not base_url:
        return {"ok": False, "reason": "invalid_base_url", "answer": "", "modelId": model_cfg["id"]}

    eff_format = model_cfg.get("apiFormat") if model_cfg.get("apiFormat") != "auto" else global_format
    fmt = detect_api_format(eff_format, base_url, model_cfg["model"], api_key)

    if fmt == "anthropic":
        if base_url.endswith("/v1/messages") or base_url.endswith("/messages"):
            endpoint = base_url
        elif base_url.endswith("/v1"):
            endpoint = f"{base_url}/messages"
        else:
            endpoint = f"{base_url}/v1/messages"
        body = json.dumps(
            {
                "model": model_cfg["model"],
                "max_tokens": model_cfg["maxTokens"],
                "temperature": model_cfg["temperature"],
                "system": system_prompt,
                "messages": dialogue,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "Authorization": f"Bearer {api_key}",
            "anthropic-version": "2023-06-01",
            "User-Agent": "FadAI-Gateway/2.0",
        }
    else:
        if base_url.endswith("/chat/completions"):
            endpoint = base_url
        elif base_url.endswith("/v1"):
            endpoint = f"{base_url}/chat/completions"
        else:
            endpoint = f"{base_url}/v1/chat/completions"
        body = json.dumps(
            {
                "model": model_cfg["model"],
                "messages": [{"role": "system", "content": system_prompt}, *dialogue],
                "max_tokens": model_cfg["maxTokens"],
                "temperature": model_cfg["temperature"],
            },
            ensure_ascii=False,
        ).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "FadAI-Gateway/2.0",
        }
        if "openrouter.ai" in endpoint.lower():
            headers["HTTP-Referer"] = "https://washyqq.pythonanywhere.com"
            headers["X-Title"] = "Fedriko Shops"

    req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        return {"ok": False, "reason": f"http_{exc.code}", "answer": "", "modelId": model_cfg["id"]}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return {"ok": False, "reason": "network_error", "answer": "", "modelId": model_cfg["id"]}

    if fmt == "anthropic":
        blocks = data.get("content") if isinstance(data, dict) else None
        parts = []
        if isinstance(blocks, list):
            for blk in blocks:
                if isinstance(blk, dict) and blk.get("type") == "text":
                    parts.append(str(blk.get("text") or ""))
        elif isinstance(blocks, str):
            parts.append(blocks)
        answer = strip_emojis("\n".join(parts))[:2000]
        usage = data.get("usage") if isinstance(data, dict) and isinstance(data.get("usage"), dict) else {}
        total_tokens = int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)
    else:
        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices:
            return {"ok": False, "reason": "empty_choices", "answer": "", "modelId": model_cfg["id"]}
        msg = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = msg.get("content") if isinstance(msg, dict) else ""
        if isinstance(content, list):
            content = "\n".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
        answer = strip_emojis(content)[:2000]
        usage = data.get("usage") if isinstance(data, dict) and isinstance(data.get("usage"), dict) else {}
        total_tokens = int(usage.get("total_tokens") or 0)

    if not answer:
        return {"ok": False, "reason": "empty_answer", "answer": "", "modelId": model_cfg["id"]}

    return {
        "ok": True,
        "reason": "ok",
        "answer": answer,
        "modelId": model_cfg["id"],
        "modelLabel": model_cfg["label"],
        "model": str(data.get("model") or model_cfg["model"]),
        "totalTokens": total_tokens,
        "apiFormat": fmt,
    }


def ask_fad_ai(
    question: str,
    *,
    user_id: str,
    history: list[dict] | None,
    db: dict | None,
    raw_settings: dict | None,
    requested_model_id: str | None = None,
    bypass_enabled_check: bool = False,
    secrets_path: str | None = None,
) -> dict:
    """Call Fad AI multi-model cascade safely outside DB_LOCK."""
    settings = normalize_fad_ai_settings(raw_settings)
    if not settings["enabled"] and not bypass_enabled_check:
        return {"ok": False, "reason": "disabled", "answer": ""}

    enabled_models = [m for m in settings["models"] if m.get("enabled")]
    if not enabled_models:
        return {"ok": False, "reason": "no_enabled_models", "answer": ""}

    # Determine primary model: user-selected (if allowed) -> defaultModelId -> first enabled
    req_id = str(requested_model_id or "").strip().lower()
    primary = None
    if req_id and (settings["allowUserModelSelect"] or bypass_enabled_check):
        primary = next((m for m in enabled_models if m["id"] == req_id), None)
    if primary is None:
        primary = next((m for m in enabled_models if m["id"] == settings["defaultModelId"]), enabled_models[0])

    if settings["fallbackCascade"]:
        queue = [primary] + [m for m in enabled_models if m["id"] != primary["id"]]
    else:
        queue = [primary]

    allowed, quota_reason = _check_and_record_quota(
        user_id, settings["userHourlyLimit"], settings["globalDailyLimit"]
    )
    if not allowed:
        return {"ok": False, "reason": quota_reason, "answer": ""}

    system_prompt = build_store_system_prompt(db, settings["systemPromptExtra"], settings["botName"])
    dialogue = _extract_recent_dialogue(history, question, settings["contextMessages"])

    last_reason = "network_error"
    tried = []
    for model_cfg in queue:
        res = _call_single_model(
            model_cfg,
            global_base_url=settings["baseUrl"],
            global_format=settings["apiFormat"],
            timeout_seconds=settings["timeoutSeconds"],
            system_prompt=system_prompt,
            dialogue=dialogue,
            secrets_path=secrets_path,
        )
        tried.append({"modelId": model_cfg["id"], "reason": res["reason"]})
        if res["ok"]:
            res["autoCache"] = settings["autoCacheAnswers"]
            res["tried"] = tried
            return res
        last_reason = res["reason"]

    return {"ok": False, "reason": last_reason, "answer": "", "tried": tried}
