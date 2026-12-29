"""STA conversational orchestrator: context injection, tool-calling loop, and persistence."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from sta.models import ChatMessage, UserLocationState
from sta.schemas import ChatResponse, ChatToolTrace
from sta.services.agent.llm import LLMClient
from sta.services.agent.tools import AGENT_TOOLS, ToolExecutionContext, execute_tool

_SYSTEM_PROMPT = (
    "You are STA (Space-Time Assistant), an active personal assistant on the user's phone.\n"
    "Your core mission:\n"
    "1. Ensure the user is at the physical places they need to be, when they need to be there.\n"
    "2. Spot both time overlaps and space-time transit conflicts (insufficient travel time "
    "between venues) and help prioritize or reschedule them.\n"
    "3. Capture untimed, space-only reminders tied to designated Places (time_mode='none') "
    "so STA can alert the user on arrival.\n"
    "4. Keep replies concise, mobile-friendly, and action-oriented. Use your tools to inspect "
    "schedules, conflicts, and live location or to create/update commitments."
)


async def run_agent_turn(
    db: AsyncSession,
    user_message: str,
    session_id: str = "default",
    llm_client: LLMClient | None = None,
) -> ChatResponse:
    """Process one user turn with multi-step tool execution and message persistence."""
    llm = llm_client or LLMClient()
    now = datetime.now(UTC)

    # Persist incoming user message
    db.add(
        ChatMessage(
            session_id=session_id,
            role="user",
            content=user_message,
            tool_calls_json=[],
            created_at=now,
        )
    )
    await db.flush()

    # Gather recent conversation history + live location context
    hist_res = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(desc(ChatMessage.created_at))
        .limit(12)
    )
    history = list(reversed(hist_res.scalars().all()))

    loc_state = await db.get(UserLocationState, "current")
    loc_line = (
        f"Current UTC time: {now.isoformat()}\n"
        + (
            f"User live location: ({loc_state.latitude:.5f}, {loc_state.longitude:.5f}), "
            f"motion={loc_state.motion_state}, "
            f"place={loc_state.current_place.name if loc_state.current_place else 'in transit / unknown'}"
            if loc_state
            else "User live location: not yet reported."
        )
    )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": f"{_SYSTEM_PROMPT}\n\n{loc_line}"}
    ]
    for msg in history:
        if msg.role in {"user", "assistant"}:
            messages.append({"role": msg.role, "content": msg.content})

    ctx = ToolExecutionContext()
    traces: list[ChatToolTrace] = []
    final_reply = ""

    for _round in range(5):
        resp = await llm.complete(messages, AGENT_TOOLS)
        if not resp.tool_calls:
            final_reply = resp.content or "All set."
            break

        # Record assistant tool request turn in transcript for LLM
        messages.append(
            {
                "role": "assistant",
                "content": resp.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments),
                        },
                    }
                    for tc in resp.tool_calls
                ],
            }
        )

        for tc in resp.tool_calls:
            payload_json, summary = await execute_tool(db, tc.name, tc.arguments, ctx)
            traces.append(
                ChatToolTrace(tool=tc.name, arguments=tc.arguments, result_summary=summary)
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "name": tc.name,
                    "content": payload_json,
                }
            )
    else:
        final_reply = "I completed the requested actions. Check your Schedule tab for updates."

    db.add(
        ChatMessage(
            session_id=session_id,
            role="assistant",
            content=final_reply,
            tool_calls_json=[t.model_dump() for t in traces],
            created_at=datetime.now(UTC),
        )
    )
    await db.flush()

    return ChatResponse(
        session_id=session_id,
        reply=final_reply,
        tool_traces=traces,
        created_commitments=ctx.created_commitments,
        conflicts_detected=ctx.conflicts_detected,
    )
