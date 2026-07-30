"""Sandboxed tools for the data-analysis agent."""

from __future__ import annotations

import io
import json
import re
import subprocess
import sys
import tempfile
import textwrap
import traceback
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from config import CODE_EXEC_TIMEOUT

WORKSPACE = Path(tempfile.gettempdir()) / "tds_agent_workspace"
WORKSPACE.mkdir(parents=True, exist_ok=True)


def fetch_url(url: str, max_chars: int = 120_000) -> str:
    """Download text from a public URL (CSV, JSON, HTML, etc.)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return json.dumps({"error": "Only http/https URLs are allowed"})

    try:
        with httpx.Client(follow_redirects=True, timeout=60.0) as client:
            resp = client.get(
                url,
                headers={"User-Agent": "TDS-DataAnalystBot/1.0"},
            )
            resp.raise_for_status()
            text = resp.text
            if len(text) > max_chars:
                text = text[:max_chars] + f"\n... [truncated at {max_chars} chars]"
            return json.dumps(
                {
                    "url": url,
                    "status_code": resp.status_code,
                    "content_type": resp.headers.get("content-type", ""),
                    "length": len(resp.text),
                    "content": text,
                },
                ensure_ascii=False,
            )
    except Exception as exc:
        return json.dumps({"error": str(exc), "url": url})


def download_file(url: str, filename: str | None = None) -> str:
    """Download a file into the agent workspace and return its local path."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return json.dumps({"error": "Only http/https URLs are allowed"})

    if not filename:
        filename = Path(parsed.path).name or "download.dat"
    filename = re.sub(r"[^\w.\-]", "_", filename)
    dest = WORKSPACE / filename

    try:
        with httpx.Client(follow_redirects=True, timeout=120.0) as client:
            resp = client.get(
                url,
                headers={"User-Agent": "TDS-DataAnalystBot/1.0"},
            )
            resp.raise_for_status()
            dest.write_bytes(resp.content)
        return json.dumps(
            {
                "path": str(dest),
                "size_bytes": dest.stat().st_size,
                "url": url,
            }
        )
    except Exception as exc:
        return json.dumps({"error": str(exc), "url": url})


def execute_python(code: str) -> str:
    """Run Python code with pandas/numpy/matplotlib available. Returns stdout/stderr."""
    code = textwrap.dedent(code).strip()
    if not code:
        return json.dumps({"error": "Empty code"})

    preamble = textwrap.dedent(
        f"""
        import os, sys, json, re, math, statistics
        from pathlib import Path
        os.chdir({json.dumps(str(WORKSPACE))})
        try:
            import pandas as pd
            import numpy as np
        except ImportError:
            pass
        """
    ).strip()

    script = preamble + "\n\n" + code
    script_path = WORKSPACE / "_agent_script.py"
    script_path.write_text(script, encoding="utf-8")

    try:
        proc = subprocess.run(
            [sys.executable, str(script_path)],
            capture_output=True,
            text=True,
            timeout=CODE_EXEC_TIMEOUT,
            cwd=str(WORKSPACE),
        )
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        if len(stdout) > 80_000:
            stdout = stdout[:80_000] + "\n... [stdout truncated]"
        if len(stderr) > 20_000:
            stderr = stderr[:20_000] + "\n... [stderr truncated]"
        return json.dumps(
            {
                "exit_code": proc.returncode,
                "stdout": stdout,
                "stderr": stderr,
            },
            ensure_ascii=False,
        )
    except subprocess.TimeoutExpired:
        return json.dumps({"error": f"Execution timed out after {CODE_EXEC_TIMEOUT}s"})
    except Exception as exc:
        return json.dumps({"error": str(exc), "traceback": traceback.format_exc()})


def list_workspace() -> str:
    """List files in the agent workspace."""
    files = []
    for p in sorted(WORKSPACE.iterdir()):
        if p.name.startswith("_agent_script"):
            continue
        files.append({"name": p.name, "size_bytes": p.stat().st_size})
    return json.dumps({"workspace": str(WORKSPACE), "files": files})


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "fetch_url",
            "description": "Fetch text content from a public URL (CSV, JSON, HTML pages, etc.).",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Public http(s) URL"},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "download_file",
            "description": "Download a file (CSV, Excel, etc.) to the workspace for analysis with pandas.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Public http(s) URL"},
                    "filename": {
                        "type": "string",
                        "description": "Optional local filename",
                    },
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "execute_python",
            "description": (
                "Execute Python code. pandas, numpy, json, pathlib are available. "
                "Working directory is the workspace. Print results to stdout."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "Python code to run"},
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_workspace",
            "description": "List downloaded files in the workspace.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

TOOL_HANDLERS = {
    "fetch_url": lambda args: fetch_url(args["url"]),
    "download_file": lambda args: download_file(args.get("url", ""), args.get("filename")),
    "execute_python": lambda args: execute_python(args["code"]),
    "list_workspace": lambda args: list_workspace(),
}


def dispatch_tool(name: str, arguments: str | dict) -> str:
    if isinstance(arguments, str):
        args = json.loads(arguments or "{}")
    else:
        args = arguments
    handler = TOOL_HANDLERS.get(name)
    if not handler:
        return json.dumps({"error": f"Unknown tool: {name}"})
    return handler(args)
