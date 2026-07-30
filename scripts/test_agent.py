#!/usr/bin/env python3
"""Run the agent locally on a question (no Telegram). Usage:
    python scripts/test_agent.py "What is the mean of [1,2,3]? Reply with ONLY ..."
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

load_dotenv()

from agent.runner import run_agent
from config import PUBLIC_BASE_URL
from logger.run_logger import RunLogger


def main() -> None:
    question = sys.argv[1] if len(sys.argv) > 1 else (
        "What is the mean of these numbers: [12, 15, 18, 21, 24]? "
        'Reply with ONLY this JSON object and nothing else: '
        '{"answer": {"mean": <number>}, "log_url": "<url>"}'
    )
    run_log = RunLogger(Path("logs"))
    answer = run_agent(question, run_log)
    response = {"answer": answer, "log_url": run_log.url(PUBLIC_BASE_URL)}
    print(json.dumps(response, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
