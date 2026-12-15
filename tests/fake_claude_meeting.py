#!/usr/bin/env python3
"""Fake `claude -p` for the meeting tests (tests/test_reunions.py): reads the prompt on stdin, records
its arguments in $T/args.json, writes a realistic stream-json flow (init, partial stream, message, result).
Prompt containing LENT: reply spread over ~4 s (TRESLENT: ~15 s); ÉCHEC: error output without result;
"le Director conclut": returns a Markdown plan."""
import json
import os
import sys
import time

args = sys.argv[1:]
prompt = sys.stdin.read()
T = os.environ.get("T", ".")
with open(os.path.join(T, "args.json"), "w", encoding="utf-8") as f:
    json.dump({"args": args, "cwd": os.getcwd(), "bg": os.environ.get("CLAUDE_CODE_DISABLE_BACKGROUND_TASKS")}, f)
sid = args[args.index("--session-id") + 1] if "--session-id" in args else args[args.index("--resume") + 1]


def emit(**ev):
    print(json.dumps(ev, ensure_ascii=False), flush=True)


emit(type="system", subtype="init", session_id=sid, tools=["Read", "Bash"])
if "ÉCHEC" in prompt:
    print("erreur simulée", file=sys.stderr)
    sys.exit(3)
if "Le Director conclut" in prompt:
    reply = "# Plan : sujet factice\n\n## Objectifs\n- tester\n\n## Étapes\n1. écrire les tests\n2. livrer (en parallèle de 1)\n\n## Points encore à décider\n- rien"
else:
    first = prompt.strip().splitlines()[-1][:60] if prompt.strip() else ""
    reply = f"Bien reçu : « {first} ». Une question : on garde la version actuelle ?"
slow = 3 if "TRESLENT" in prompt else 1 if "LENT" in prompt else 0
emit(type="stream_event", event={"type": "message_start", "message": {"role": "assistant"}}, session_id=sid, parent_tool_use_id=None)
emit(type="assistant", message={"content": [{"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "CLAUDE.md"}}]}, session_id=sid, parent_tool_use_id=None)
emit(type="user", message={"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}, session_id=sid, parent_tool_use_id=None)
emit(type="stream_event", event={"type": "message_start", "message": {"role": "assistant"}}, session_id=sid, parent_tool_use_id=None)
step = max(1, len(reply) // 4)
for i in range(0, len(reply), step):
    emit(type="stream_event", event={"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": reply[i:i + step]}},
         session_id=sid, parent_tool_use_id=None)
    if slow:
        time.sleep(slow)
emit(type="assistant", message={"content": [{"type": "text", "text": reply}]}, session_id=sid, parent_tool_use_id=None)
emit(type="result", subtype="success", is_error=False, duration_api_ms=1200, num_turns=2, result=reply, session_id=sid)
