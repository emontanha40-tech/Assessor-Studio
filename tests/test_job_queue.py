import asyncio
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
for _base in (_ROOT, Path("/home/ubuntu/workspaces/Projetos/Assessor-Studio")):
    for _sp in sorted((_base / ".venv" / "lib").glob("python*/site-packages")):
        if _sp.is_dir() and str(_sp) not in sys.path:
            sys.path.insert(1, str(_sp))

from app import main as m


class TestJobQueue(unittest.TestCase):
    def tearDown(self):
        m.PROJECT_LOCKS.clear()

    def test_project_lock_same_and_different(self):
        async def go():
            self.assertIs(m._project_lock("A"), m._project_lock("A"))
            self.assertIsNot(m._project_lock("A"), m._project_lock("B"))
        asyncio.run(go())

    def test_jobs_serialized_per_project(self):
        order = []

        async def fake_pipeline(req, user_id, job_id=None):
            order.append("start"); await asyncio.sleep(0.1); order.append("end")
            return {"ok": True}

        async def noop(*a, **k):
            return None

        async def go():
            m.PROJECT_LOCKS.clear()
            for jid in ("j1", "j2"):
                m.CHAT_JOBS[jid] = {"status": "running", "project": "X", "created_at": time.time()}
            req = m.ChatReq(message="Crie o arquivo teste.py")
            await asyncio.gather(m._run_chat_job("j1", req, "u"), m._run_chat_job("j2", req, "u"))

        with patch.object(m, "_process_chat_pipeline", fake_pipeline), \
             patch.object(m.hub, "emit_chat_result", noop), \
             patch.object(m, "_job_db_upsert", lambda *a, **k: None), \
             patch.object(m, "JOB_HEARTBEAT_SECS", 0.02):
            asyncio.run(go())
        self.assertEqual(order, ["start", "end", "start", "end"])

    def test_cancel_during_to_thread_keeps_lock_until_thread_finishes(self):
        events = []
        thread_started = threading.Event()
        release_thread = threading.Event()

        def blocking_work():
            events.append("t1_start")
            thread_started.set()
            release_thread.wait(timeout=2.0)
            events.append("t1_end")
            return {"ok": True}

        async def fake_pipeline(req, user_id, job_id=None):
            if job_id == "j1":
                return await asyncio.to_thread(blocking_work)
            events.append("j2_start")
            return {"ok": True}

        async def noop(*a, **k):
            return None

        async def go():
            m.PROJECT_LOCKS.clear()
            for jid in ("j1", "j2"):
                m.CHAT_JOBS[jid] = {"status": "running", "project": "RepoLock", "created_at": time.time()}
            req = m.ChatReq(message="Crie o arquivo teste.py")
            t1 = asyncio.create_task(m._run_chat_job("j1", req, "u"))
            await asyncio.to_thread(thread_started.wait, 2.0)
            t2 = asyncio.create_task(m._run_chat_job("j2", req, "u"))
            await asyncio.sleep(0.03)
            t1.cancel()
            await t1
            self.assertEqual(m.CHAT_JOBS["j1"]["status"], "cancelled")
            await asyncio.sleep(0.05)
            # j2 MUST NOT have started while j1's thread is still running
            self.assertEqual(events, ["t1_start"])
            release_thread.set()
            await t2
            self.assertEqual(events, ["t1_start", "t1_end", "j2_start"])

        with patch.object(m, "_process_chat_pipeline", fake_pipeline), \
             patch.object(m.hub, "emit_chat_result", noop), \
             patch.object(m.hub, "emit_chat_error", noop), \
             patch.object(m, "_job_db_upsert", lambda *a, **k: None), \
             patch.object(m, "JOB_HEARTBEAT_SECS", 0.05):
            asyncio.run(go())

    def test_sync_chat_respects_project_mutex(self):
        order = []

        async def fake_pipeline(req, user_id, job_id=None):
            tag = "async" if job_id else "sync"
            order.append(f"{tag}_start")
            await asyncio.sleep(0.08)
            order.append(f"{tag}_end")
            return {"ok": True}

        async def noop(*a, **k):
            return None

        async def go():
            m.PROJECT_LOCKS.clear()
            uid = next(iter(m.USERS))
            m.CHAT_JOBS["j_async"] = {"status": "running", "project": "Assessor-Studio", "created_at": time.time()}
            req_async = m.ChatReq(message="Crie o arquivo teste.py", project="Assessor-Studio", async_mode=True)
            req_sync = m.ChatReq(message="Crie o arquivo teste.py", project="Assessor-Studio", async_mode=False)
            t_async = asyncio.create_task(m._run_chat_job("j_async", req_async, uid))
            await asyncio.sleep(0.02)
            await m.chat(req_sync, user_id=uid)
            await t_async

        with patch.object(m, "_process_chat_pipeline", fake_pipeline), \
             patch.object(m.hub, "emit_chat_result", noop), \
             patch.object(m, "_job_db_upsert", lambda *a, **k: None), \
             patch.object(m, "_auto_detect_project", lambda *a, **k: "Assessor-Studio"), \
             patch.object(m, "JOB_HEARTBEAT_SECS", 0.05):
            asyncio.run(go())
        self.assertEqual(order, ["async_start", "async_end", "sync_start", "sync_end"])


if __name__ == "__main__":
    unittest.main()
