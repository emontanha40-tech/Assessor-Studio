#!/usr/bin/env python3
"""Imita o CLI `claude -p --output-format stream-json` para testes (sem rede, sem custo)."""
import json
import os
import sys
import time
import uuid

args = sys.argv[1:]
if "--help" in args:
    print("Usage: claude [options]\n  --permission-mode <mode>\n" + ("  --permission-prompts <target>  Who answers permission prompts\n" if os.environ.get("FAKE_HELP_PP", "1") == "1" else "") + ("  --include-partial-messages  Include partial message chunks\n" if os.environ.get("FAKE_HELP_PARCIAL", "1") == "1" else ""))
    sys.exit(0)
prompt = sys.stdin.read()
log = os.environ.get("FAKE_LOG")
resume = args[args.index("--resume") + 1] if "--resume" in args else None
if log:
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"args": args, "prompt": prompt, "resume": resume, "env_keys": sorted(os.environ), "path": os.environ.get("PATH", "")}) + "\n")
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
if "--include-partial-messages" in args:        # texto aos poucos, como o Claude de verdade
    out({"type": "stream_event", "session_id": sid, "event": {"type": "message_start"}})
    for pedaco in ("Olá, ", "tudo ", "bem! ---VOZ--- oi"):
        out({"type": "stream_event", "session_id": sid, "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": pedaco}}})
    out({"type": "stream_event", "session_id": sid, "event": {"type": "message_stop"}})
if mode == "slow_active":          # demora, mas sempre mexendo: NÃO pode ser considerado travado
    for i in range(8):
        out({"type": "assistant", "session_id": sid, "message": {"content": [{"type": "tool_use", "name": "Read", "input": {"file_path": f"a{i}.py"}}]}})
        time.sleep(0.4)
if mode == "endless":              # nunca termina: só o limite total para
    while True:
        out({"type": "assistant", "session_id": sid, "message": {"content": [{"type": "tool_use", "name": "Grep", "input": {}}]}})
        time.sleep(0.2)
out({"type": "assistant", "session_id": sid, "message": {"content": [{"type": "text", "text": "Vou ler o arquivo e ajustar.\nDepois testo."}]}})
out({"type": "assistant", "session_id": sid, "message": {"content": [{"type": "tool_use", "name": "Read", "input": {"file_path": "app/main.py"}}]}})
out({"type": "assistant", "session_id": sid, "message": {"content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": "app/main.py"}}]}})
out({"type": "assistant", "session_id": sid, "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "python -m unittest token=abc123456789"}}]}})
res = {"type": "result", "subtype": "success", "is_error": False, "result": f"Feito. Resposta {'retomada' if resume else 'nova'}.", "session_id": sid, "total_cost_usd": 0.0123}
if mode == "denials":
    res["permission_denials"] = [
        {"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": "git push origin main"}},
        {"tool_name": "Bash", "tool_use_id": "t2", "tool_input": {"command": "sudo rm -rf /"}},
    ]
out(res)
