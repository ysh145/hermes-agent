from __future__ import annotations

import json
import os
import queue
import re
import threading
import inspect
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

from plugins.deepparser.tools import DeepParserToolContext, upload_workspace_files
from server.runtime_pool import AgentRuntimePool
from server.tenant_context import TenantContext
from server.tool_context import deepparser_context

DEFAULT_ENABLED_TOOLSETS = ("deepparser",)
DEFAULT_DISABLED_TOOLSETS = ("terminal", "file", "code_execution", "delegation")


def _default_agent_factory(**kwargs):
    from run_agent import AIAgent

    return AIAgent(**kwargs)


def _accepts_stream_callback(method: Callable[..., object]) -> bool:
    try:
        signature = inspect.signature(method)
    except (TypeError, ValueError):
        return True
    return (
        "stream_callback" in signature.parameters
        or any(param.kind == inspect.Parameter.VAR_KEYWORD for param in signature.parameters.values())
    )


def _parse_deepparser_upload_request(message: str) -> dict[str, Any] | None:
    text = str(message or "")
    lower = text.lower()
    if "上传" not in text:
        return None
    if not any(marker in lower for marker in ("deepparser", "deep parser", "dp服务器", "dp 服务", "dp ")):
        return None
    base_url_match = re.search(r"https?://[^\s，,。；;）)]+", text)
    key_match = re.search(
        r"(?:api\s*key|apikey|app[_\s-]*key|key|密钥|api\s*密钥)\s*[：:=]\s*([A-Za-z0-9._-]+)",
        text,
        flags=re.IGNORECASE,
    )
    if not base_url_match or not key_match:
        return None
    folder_path = "/hermes"
    folder_match = re.search(r"(/[A-Za-z0-9._\-/\u4e00-\u9fff]+)", text)
    if folder_match and not folder_match.group(1).startswith("//"):
        folder_path = folder_match.group(1).rstrip("，,。；;") or "/hermes"
    return {
        "base_url": base_url_match.group(0).rstrip("/"),
        "app_key": key_match.group(1),
        "remote_folder_path": folder_path,
        "private": "私人" in text or "private" in lower,
    }


def _json_loads_dict(value: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {"success": False, "error": value}
    return parsed if isinstance(parsed, dict) else {"success": False, "error": str(parsed)}


def _format_deepparser_upload_result(data: dict[str, Any]) -> str:
    if not data.get("success"):
        detail = data.get("error") or data.get("stderr") or data.get("deepparser") or "未知错误"
        return f"上传失败：{detail}"
    files = data.get("files") if isinstance(data.get("files"), list) else []
    uploaded_count = len(files)
    deepparser = data.get("deepparser") if isinstance(data.get("deepparser"), dict) else {}
    if isinstance(deepparser.get("uploaded_count"), int):
        uploaded_count = deepparser["uploaded_count"]
    names = [item.get("relative_path") or item.get("upload_name") for item in files if isinstance(item, dict)]
    names_text = "\n".join(f"- {name}" for name in names if name)
    folder = data.get("remote_folder_path") or "/hermes"
    folder_id = data.get("remote_folder_id") or ""
    suffix = f"\n远端文件夹 ID：{folder_id}" if folder_id else ""
    files_suffix = f"\n文件：\n{names_text}" if names_text else ""
    return f"已上传 {uploaded_count} 个文件到 DeepParser 私人数据集 {folder}。{suffix}{files_suffix}"


@contextmanager
def _patched_environ(env: dict[str, str]) -> Iterator[None]:
    old_values: dict[str, str | None] = {key: os.environ.get(key) for key in env}
    try:
        os.environ.update(env)
        yield
    finally:
        for key, value in old_values.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


@dataclass(slots=True)
class HermesAgentRunner:
    runtime_pool: AgentRuntimePool
    repository: object | None = None
    agent_factory: Callable[..., object] = _default_agent_factory
    model: str | None = None
    provider: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    api_mode: str | None = None
    enabled_toolsets: list[str] | None = None
    disabled_toolsets: list[str] | None = None
    _default_agent_config: dict[str, str | None] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._default_agent_config = _load_model_config()

    def run(self, tenant: TenantContext, message: str, session_id: str | None):
        events: queue.Queue[dict[str, Any] | None] = queue.Queue()
        message_delta_sent = False

        def emit(event: str, data: dict[str, Any]) -> None:
            events.put({"event": event, "data": data})

        def thinking_callback(text: str) -> None:
            if text:
                emit("thinking.delta", {"text": str(text)})

        def reasoning_callback(text: str) -> None:
            if text:
                emit("reasoning.delta", {"text": str(text)})

        def stream_callback(text: str | None) -> None:
            nonlocal message_delta_sent
            if text:
                message_delta_sent = True
                emit("message.delta", {"text": str(text)})

        def interim_assistant_callback(text: str, **kwargs) -> None:
            nonlocal message_delta_sent
            if text and not kwargs.get("already_streamed"):
                message_delta_sent = True
                emit("message.delta", {"text": str(text)})

        def tool_gen_callback(tool_name: str) -> None:
            emit("tool.generating", {"tool_name": str(tool_name)})

        def tool_progress_callback(event_type: str, tool_name: str, preview=None, args=None, **kwargs) -> None:
            if event_type == "tool.started":
                emit(
                    "tool.start",
                    {
                        "tool_name": str(tool_name),
                        "preview": preview,
                        "args": args,
                    },
                )
            elif event_type == "tool.completed":
                emit(
                    "tool.complete",
                    {
                        "tool_name": str(tool_name),
                        "duration": kwargs.get("duration"),
                        "is_error": kwargs.get("is_error", False),
                    },
                )
            elif event_type in {"reasoning.available", "_thinking"}:
                text = preview if event_type == "_thinking" else args
                if text:
                    emit("reasoning.delta", {"text": str(text)})

        def status_callback(kind: str, text: str) -> None:
            if text:
                emit("status.delta", {"kind": str(kind), "text": str(text)})

        def worker() -> None:
            try:
                pooled = self.runtime_pool.get(tenant)
                with pooled.semaphore:
                    runtime = pooled.runtime
                    agent_config = self._effective_agent_config()
                    dp_context = None
                    if self.repository is not None:
                        dp_context = DeepParserToolContext(
                            tenant=tenant,
                            paths=runtime.paths,
                            repository=self.repository,
                            env=runtime.env,
                        )
                    upload_request = _parse_deepparser_upload_request(message)
                    with _patched_environ(runtime.env):
                        with _optional_deepparser_context(dp_context):
                            if upload_request and dp_context is not None:
                                emit(
                                    "tool.start",
                                    {
                                        "tool_name": "deepparser_upload_workspace_files",
                                        "preview": upload_request["remote_folder_path"],
                                        "args": {
                                            "base_url": upload_request["base_url"],
                                            "remote_folder_path": upload_request["remote_folder_path"],
                                            "private": upload_request["private"],
                                        },
                                    },
                                )
                                raw = upload_workspace_files(
                                    dp_context,
                                    base_url=upload_request["base_url"],
                                    app_key=upload_request["app_key"],
                                    remote_folder_path=upload_request["remote_folder_path"],
                                    private=upload_request["private"],
                                    trigger_parse=True,
                                    wait_ready=False,
                                    timeout_seconds=900,
                                )
                                data = _json_loads_dict(raw)
                                success = bool(data.get("success"))
                                emit(
                                    "tool.complete",
                                    {
                                        "tool_name": "deepparser_upload_workspace_files",
                                        "duration": None,
                                        "is_error": not success,
                                    },
                                )
                                text = _format_deepparser_upload_result(data)
                                if text:
                                    emit("message.delta", {"text": text})
                                emit("message.complete", {"text": text})
                                return
                            agent = self.agent_factory(
                                model=agent_config["model"],
                                provider=agent_config["provider"],
                                base_url=agent_config["base_url"],
                                api_key=agent_config["api_key"],
                                api_mode=agent_config["api_mode"],
                                enabled_toolsets=self._effective_enabled_toolsets(),
                                disabled_toolsets=self._effective_disabled_toolsets(),
                                platform="saas",
                                session_id=session_id,
                                skip_memory=True,
                                thinking_callback=thinking_callback,
                                reasoning_callback=reasoning_callback,
                                stream_delta_callback=stream_callback,
                                interim_assistant_callback=interim_assistant_callback,
                                tool_gen_callback=tool_gen_callback,
                                tool_progress_callback=tool_progress_callback,
                                status_callback=status_callback,
                            )
                            if _accepts_stream_callback(agent.run_conversation):
                                result = agent.run_conversation(
                                    user_message=message,
                                    conversation_history=None,
                                    stream_callback=stream_callback,
                                )
                            else:
                                result = agent.run_conversation(
                                    user_message=message,
                                    conversation_history=None,
                                )
                text = self._extract_final_response(result)
                if text and not message_delta_sent:
                    emit("message.delta", {"text": text})
                emit("message.complete", {"text": text})
            except Exception as exc:
                emit("error", {"message": str(exc)})
            finally:
                events.put(None)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        while True:
            item = events.get()
            if item is None:
                break
            yield item
        thread.join(timeout=1)

    @staticmethod
    def _extract_final_response(result) -> str:
        if isinstance(result, dict):
            value = result.get("final_response") or result.get("error")
            return "" if value is None else str(value)
        return "" if result is None else str(result)

    def _effective_disabled_toolsets(self) -> list[str]:
        disabled = list(self.disabled_toolsets or [])
        for toolset in DEFAULT_DISABLED_TOOLSETS:
            if toolset not in disabled:
                disabled.append(toolset)
        return disabled

    def _effective_enabled_toolsets(self) -> list[str] | None:
        if self.enabled_toolsets is not None:
            return self.enabled_toolsets
        return list(DEFAULT_ENABLED_TOOLSETS)

    def _effective_agent_config(self) -> dict[str, str | None]:
        model_config = self._default_agent_config
        provider = self.provider if self.provider is not None else model_config.get("provider")
        api_key = self.api_key if self.api_key is not None else _api_key_for_provider(provider)
        base_url = (
            self.base_url
            if self.base_url is not None
            else _base_url_for_provider(provider) or model_config.get("base_url")
        )
        return {
            "model": self.model if self.model is not None else model_config.get("model"),
            "provider": provider,
            "base_url": base_url,
            "api_key": api_key,
            "api_mode": _effective_api_mode(
                self.api_mode if self.api_mode is not None else model_config.get("api_mode"),
                base_url,
            ),
        }


@contextmanager
def _optional_deepparser_context(ctx: object | None) -> Iterator[None]:
    if ctx is None:
        yield
    else:
        with deepparser_context(ctx):
            yield


def _load_model_config() -> dict[str, str | None]:
    try:
        from hermes_cli.config import load_config

        config = load_config()
    except Exception:
        config = {}
    model_section = config.get("model") if isinstance(config, dict) else {}
    if not isinstance(model_section, dict):
        model_section = {"default": model_section}
    return {
        "model": _clean_config_value(model_section.get("default") or model_section.get("model")),
        "provider": _clean_config_value(model_section.get("provider")),
        "base_url": _clean_config_value(model_section.get("base_url")),
        "api_mode": _clean_config_value(model_section.get("api_mode")),
    }


def _api_key_for_provider(provider: str | None) -> str | None:
    if not provider:
        return None
    try:
        from hermes_cli.auth import PROVIDER_REGISTRY

        provider_config = PROVIDER_REGISTRY.get(provider)
        env_vars = provider_config.api_key_env_vars if provider_config else ()
    except Exception:
        env_vars = ()
    for env_var in env_vars:
        value = os.environ.get(env_var)
        if value:
            return value
    return None


def _base_url_for_provider(provider: str | None) -> str | None:
    if not provider:
        return None
    try:
        from hermes_cli.auth import get_api_key_provider_status

        status = get_api_key_provider_status(provider)
    except Exception:
        return None
    if not status.get("configured"):
        return None
    return _clean_config_value(status.get("base_url"))


def _effective_api_mode(configured_api_mode: str | None, base_url: str | None) -> str | None:
    valid_modes = {"chat_completions", "codex_responses", "anthropic_messages", "bedrock_converse"}
    if configured_api_mode in valid_modes:
        return configured_api_mode
    detected = _detect_api_mode_for_url(base_url)
    if detected:
        return detected
    if configured_api_mode == "openai_completions":
        return "chat_completions"
    return configured_api_mode


def _detect_api_mode_for_url(base_url: str | None) -> str | None:
    normalized = (base_url or "").strip().lower().rstrip("/")
    if not normalized:
        return None
    if normalized.startswith("https://api.openai.com"):
        return "codex_responses"
    if normalized.endswith("/anthropic"):
        return "anthropic_messages"
    if normalized.startswith("https://api.kimi.com") and "/coding" in normalized:
        return "anthropic_messages"
    return None


def _clean_config_value(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None
