"""LLM agent that answers data-analysis questions using tools."""

from __future__ import annotations

import json
import re
from typing import Any

from openai import OpenAI

from agent.tools import TOOL_DEFINITIONS, dispatch_tool
from config import MAX_AGENT_STEPS, OPENAI_API_KEY, OPENAI_MODEL
from logger.run_logger import RunLogger

SYSTEM_PROMPT = """You are an expert data analyst agent. You receive data-analysis questions that may:
- Embed data inline in the message
- Point to public datasets (MOSPI, data.gov.in, Wikipedia tables, etc.)
- Span multiple turns (answer ONLY the latest question)

Your job:
1. Understand what answer shape the question requires (it will describe a JSON object).
2. Use tools to fetch public data, download files, and run Python/pandas analysis.
3. When done, call `submit_answer` with:
   - `answer`: the value ONLY (not wrapped in {"answer": ...}) — exactly the shape the question asks for inside the top-level "answer" key
   - `reasoning`: brief note on method/data sources

Rules:
- Prefer official public sources (MOSPI, data.gov.in, RBI, census portals).
- Use execute_python with pandas for tabular analysis after downloading CSV/Excel.
- Be precise with numbers, units, and state/region names.
- If data is inline in the message, parse it directly.
- Do not guess — compute from data.
"""


def _extract_answer_schema(question: str) -> str | None:
    """Pull the example JSON shape from the question text if present."""
    match = re.search(
        r'\{"answer"\s*:\s*(\{[^}]+\}|\[[^\]]+\]|"[^"]*"|\d+(?:\.\d+)?|true|false|null)',
        question,
        re.IGNORECASE,
    )
    if match:
        return match.group(1)
    match = re.search(r"Reply with ONLY.*?(\{[^{}]+\})", question, re.IGNORECASE | re.DOTALL)
    if match:
        return match.group(1)
    return None


def run_agent(question: str, run_log: RunLogger) -> Any:
    """Run the agent loop and return the parsed answer object."""
    client = OpenAI(api_key=OPENAI_API_KEY)
    schema_hint = _extract_answer_schema(question)

    user_content = question
    if schema_hint:
        user_content += (
            f"\n\n[The grader expects your final Telegram reply as "
            f'{{"answer": <value matching this shape>, "log_url": "..."}} '
            f"where <value matching this shape> conforms to: {schema_hint}]"
        )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]
    run_log.log("question", question=question, schema_hint=schema_hint)

    tools = TOOL_DEFINITIONS + [
        {
            "type": "function",
            "function": {
                "name": "submit_answer",
                "description": "Submit the final computed answer when analysis is complete.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "answer": {
                            "description": "The answer value in the exact shape requested by the question",
                        },
                        "reasoning": {
                            "type": "string",
                            "description": "Brief explanation of method and sources",
                        },
                    },
                    "required": ["answer", "reasoning"],
                },
            },
        }
    ]

    for step in range(MAX_AGENT_STEPS):
        run_log.log("llm_request", step=step, message_count=len(messages))

        response = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=messages,
            tools=tools,
            tool_choice="auto",
        )
        msg = response.choices[0].message
        run_log.log(
            "llm_response",
            step=step,
            content=msg.content,
            tool_calls=[tc.model_dump() for tc in (msg.tool_calls or [])],
        )

        assistant_record: dict[str, Any] = {
            "role": "assistant",
            "content": msg.content,
        }
        if msg.tool_calls:
            assistant_record["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    },
                }
                for tc in msg.tool_calls
            ]
        messages.append(assistant_record)

        if not msg.tool_calls:
            # Try to parse a JSON answer from free-text fallback
            parsed = _parse_answer_from_text(msg.content or "")
            if parsed is not None:
                run_log.log("answer_submitted", answer=parsed, via="text_fallback")
                return parsed
            messages.append(
                {
                    "role": "user",
                    "content": "Call submit_answer with your final computed answer.",
                }
            )
            continue

        for tc in msg.tool_calls:
            name = tc.function.name
            args_raw = tc.function.arguments

            if name == "submit_answer":
                args = json.loads(args_raw)
                answer = args["answer"]
                run_log.log(
                    "answer_submitted",
                    answer=answer,
                    reasoning=args.get("reasoning", ""),
                )
                return answer

            result = dispatch_tool(name, args_raw)
            run_log.log("tool_call", tool=name, arguments=args_raw, result=result[:5000])

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                }
            )

    run_log.log("error", message="Max agent steps exceeded")
    raise RuntimeError("Agent exceeded maximum steps without submitting an answer")


def _parse_answer_from_text(text: str) -> Any | None:
    text = text.strip()
    if not text:
        return None
    # Try full response JSON
    try:
        obj = json.loads(text)
        if isinstance(obj, dict) and "answer" in obj:
            return obj["answer"]
        return obj
    except json.JSONDecodeError:
        pass
    # Try to find a JSON object in the text
    for pattern in (r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", r"\[[^\[\]]*\]"):
        for match in re.finditer(pattern, text):
            try:
                return json.loads(match.group())
            except json.JSONDecodeError:
                continue
    return None
