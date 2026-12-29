"""Provider-agnostic LLM client (OpenAI, Anthropic, Gemini, Ollama, and deterministic Mock)."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

import httpx

from sta.config import Settings, get_settings

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ToolCallRequest:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(slots=True)
class LLMResponse:
    content: str
    tool_calls: list[ToolCallRequest] = field(default_factory=list)


class LLMClient:
    """Unified chat + tool-calling interface across major LLM providers."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        provider = self._settings.sta_llm_provider
        if provider == "mock" or (
            provider in {"openai", "anthropic", "gemini"} and not self._settings.sta_llm_api_key
        ):
            return self._mock_complete(messages)

        if provider in {"openai", "ollama"}:
            return await self._openai_compatible_complete(messages, tools)
        if provider == "anthropic":
            return await self._anthropic_complete(messages, tools)
        if provider == "gemini":
            return await self._gemini_complete(messages, tools)
        return self._mock_complete(messages)

    async def _openai_compatible_complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        base_url = self._settings.sta_llm_base_url.rstrip("/")
        if not base_url:
            base_url = (
                "http://host.docker.internal:11434/v1"
                if self._settings.sta_llm_provider == "ollama"
                else "https://api.openai.com/v1"
            )
        headers = {"Content-Type": "application/json"}
        if self._settings.sta_llm_api_key:
            headers["Authorization"] = f"Bearer {self._settings.sta_llm_api_key}"

        payload: dict[str, Any] = {
            "model": self._settings.sta_llm_model,
            "messages": messages,
            "temperature": 0.2,
        }
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t["name"],
                        "description": t["description"],
                        "parameters": t["parameters"],
                    },
                }
                for t in tools
            ]

        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(f"{base_url}/chat/completions", json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()

        msg = data["choices"][0]["message"]
        calls: list[ToolCallRequest] = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments", "{}")
            args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            calls.append(
                ToolCallRequest(
                    id=str(tc.get("id", f"call_{len(calls)}")),
                    name=str(fn.get("name", "")),
                    arguments=args,
                )
            )
        return LLMResponse(content=str(msg.get("content") or ""), tool_calls=calls)

    async def _anthropic_complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        system_parts: list[str] = []
        anthropic_msgs: list[dict[str, Any]] = []
        for m in messages:
            role = m["role"]
            if role == "system":
                system_parts.append(str(m["content"]))
            elif role == "tool":
                anthropic_msgs.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": m.get("tool_call_id", "call_0"),
                                "content": str(m["content"]),
                            }
                        ],
                    }
                )
            elif role == "assistant" and m.get("tool_calls"):
                blocks: list[dict[str, Any]] = []
                if m.get("content"):
                    blocks.append({"type": "text", "text": str(m["content"])})
                for tc in m["tool_calls"]:
                    fn = tc["function"]
                    raw = fn.get("arguments", "{}")
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": tc["id"],
                            "name": fn["name"],
                            "input": json.loads(raw) if isinstance(raw, str) else raw,
                        }
                    )
                anthropic_msgs.append({"role": "assistant", "content": blocks})
            else:
                anthropic_msgs.append({"role": role, "content": str(m["content"])})

        payload: dict[str, Any] = {
            "model": self._settings.sta_llm_model,
            "max_tokens": 1024,
            "system": "\n\n".join(system_parts),
            "messages": anthropic_msgs,
        }
        if tools:
            payload["tools"] = [
                {
                    "name": t["name"],
                    "description": t["description"],
                    "input_schema": t["parameters"],
                }
                for t in tools
            ]

        headers = {
            "x-api-key": self._settings.sta_llm_api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(
                "https://api.anthropic.com/v1/messages", json=payload, headers=headers
            )
            resp.raise_for_status()
            data = resp.json()

        text_parts: list[str] = []
        calls: list[ToolCallRequest] = []
        for block in data.get("content") or []:
            if block.get("type") == "text":
                text_parts.append(str(block.get("text", "")))
            elif block.get("type") == "tool_use":
                calls.append(
                    ToolCallRequest(
                        id=str(block["id"]),
                        name=str(block["name"]),
                        arguments=dict(block.get("input") or {}),
                    )
                )
        return LLMResponse(content="\n".join(text_parts).strip(), tool_calls=calls)

    async def _gemini_complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        system_text = "\n\n".join(str(m["content"]) for m in messages if m["role"] == "system")
        contents: list[dict[str, Any]] = []
        for m in messages:
            if m["role"] == "system":
                continue
            role = "model" if m["role"] == "assistant" else "user"
            if m["role"] == "tool":
                contents.append(
                    {
                        "role": "user",
                        "parts": [
                            {
                                "functionResponse": {
                                    "name": m.get("name", "tool"),
                                    "response": {"result": str(m["content"])},
                                }
                            }
                        ],
                    }
                )
            else:
                contents.append({"role": role, "parts": [{"text": str(m["content"])}]})

        payload: dict[str, Any] = {"contents": contents}
        if system_text:
            payload["systemInstruction"] = {"parts": [{"text": system_text}]}
        if tools:
            payload["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": t["name"],
                            "description": t["description"],
                            "parameters": t["parameters"],
                        }
                        for t in tools
                    ]
                }
            ]

        model = self._settings.sta_llm_model
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent?key={self._settings.sta_llm_api_key}"
        )
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()

        parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        text_parts: list[str] = []
        calls: list[ToolCallRequest] = []
        for idx, part in enumerate(parts):
            if "text" in part:
                text_parts.append(str(part["text"]))
            elif "functionCall" in part:
                fc = part["functionCall"]
                calls.append(
                    ToolCallRequest(
                        id=f"gemini_call_{idx}",
                        name=str(fc["name"]),
                        arguments=dict(fc.get("args") or {}),
                    )
                )
        return LLMResponse(content="\n".join(text_parts).strip(), tool_calls=calls)

    def _mock_complete(self, messages: list[dict[str, Any]]) -> LLMResponse:
        """Deterministic local assistant for offline testing / zero-key startup."""
        # If the previous message was a tool result, synthesize a crisp answer from it
        if messages and messages[-1]["role"] == "tool":
            tool_name = messages[-1].get("name", "tool")
            raw = str(messages[-1].get("content", ""))
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = {"summary": raw}

            if tool_name == "run_planning_session":
                conflicts = parsed.get("conflicts") or []
                next_dep = parsed.get("next_departure")
                lines = ["Here is your Space-Time status:"]
                if next_dep:
                    lines.append(
                        f"- **Next departure**: {next_dep['title']} at {next_dep['destination']} "
                        f"(leave in {next_dep['minutes_until_leave']} min, status: {next_dep['urgency']})."
                    )
                else:
                    lines.append("- **Next departure**: No imminent travel required right now.")
                if conflicts:
                    lines.append(f"- **Conflicts detected ({len(conflicts)})**:")
                    for c in conflicts:
                        lines.append(f"  - {c['summary']}")
                else:
                    lines.append("- **Conflicts**: None detected in the next 48 hours.")
                space_here = parsed.get("current_place_tasks") or []
                if space_here:
                    lines.append(
                        "- **Available at your current location**: "
                        + ", ".join(space_here)
                    )
                return LLMResponse(content="\n".join(lines))

            if tool_name == "create_commitment":
                return LLMResponse(
                    content=(
                        f"Added **{parsed.get('title')}** "
                        f"({parsed.get('time_mode')} commitment"
                        + (f" at {parsed['place_name']}" if parsed.get("place_name") else "")
                        + ")."
                    )
                )

            if tool_name == "sync_sources":
                return LLMResponse(content=f"Sync complete: {parsed.get('summary', raw)}")

            return LLMResponse(content=f"Done ({tool_name}): {json.dumps(parsed)}")

        last_user = next(
            (str(m["content"]) for m in reversed(messages) if m["role"] == "user"),
            "",
        )
        lower = last_user.lower()

        if any(k in lower for k in ("sync", "refresh calendar", "ticktick")):
            return LLMResponse(
                content="",
                tool_calls=[
                    ToolCallRequest(id="mock_sync", name="sync_sources", arguments={})
                ],
            )

        if any(k in lower for k in ("remind me at ", "when i'm at ", "when i am at ")):
            # Simple parser for space-only errands in mock mode
            for trigger in ("remind me at ", "when i'm at ", "when i am at "):
                if trigger in lower:
                    idx = lower.index(trigger) + len(trigger)
                    rest = last_user[idx:].strip()
                    parts = rest.split(" to ", 1)
                    place_name = parts[0].strip(" ,.:")
                    title = parts[1].strip() if len(parts) > 1 else f"Errand at {place_name}"
                    return LLMResponse(
                        content="",
                        tool_calls=[
                            ToolCallRequest(
                                id="mock_create_space",
                                name="create_commitment",
                                arguments={
                                    "title": title,
                                    "time_mode": "none",
                                    "place_name": place_name,
                                },
                            )
                        ],
                    )

        # Default to running a planning & space-time status check
        return LLMResponse(
            content="",
            tool_calls=[
                ToolCallRequest(
                    id="mock_plan",
                    name="run_planning_session",
                    arguments={"window_hours": 48},
                )
            ],
        )
