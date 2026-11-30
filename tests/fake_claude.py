#!/usr/bin/env python3
"""Imita o CLI `claude -p --output-format stream-json` para testes (sem rede, sem custo)."""
import json
import os
import sys
import time
import uuid

args = sys.argv[1:]
prompt = sys.stdin.read()
log = os.environ.get("FAKE_LOG")
resume = args[args.index("--resume") + 1] if "--resume" in args else None
if log:
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"args": args, "prompt": prompt, "resume": resume}) + "\n")
mode = os.environ.get("FAKE_MODE", "ok")


def out(o):
    print(json.dumps(o, ensure_ascii=False), flush=True)


if mode == "auth":
    print("Please login: not authenticated", flush=True)
    sys.exit(1)
if mode == "timeout":
    time.sleep(30)
if mode == "resume_fail" and resume:
    out({"type": "result", "subtype": "error", "is_error": True, "result": "No conversation found with session ID", "session_id": resume})
    sys.exit(1)
sid = resume or str(uuid.uuid4())
out({"type": "system", "subtype": "init", "session_id": sid})
out({"type": "assistant", "session_id": sid, "message": {"content": [{"type": "text", "text": "Vou ler o arquivo e ajustar.\nDepois testo."}]}})
out({"type": "assistant", "session_id": sid, "message": {"content": [{"type": "tool_use", "name": "Read", "input": {"file_path": "app/main.py"}}]}})
out({"type": "assistant", "session_id": sid, "message": {"content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": "app/main.py"}}]}})
out({"type": "assistant", "session_id": sid, "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "python -m unittest token=abc123456789"}}]}})
out({"type": "result", "subtype": "success", "is_error": False, "result": f"Feito. Resposta {'retomada' if resume else 'nova'}.", "session_id": sid, "total_cost_usd": 0.0123})
