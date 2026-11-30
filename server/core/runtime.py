"""Per-session runtime handles: running tasks, cancel hooks, family approvals.

Whoever starts work for a session registers it here, so Stop (`safety.cancel_all`) can halt everything:
  - Planner/run_steps:  runtime.attach_task(sid, asyncio.create_task(...))
  - SilenceTimer, TTS:  runtime.on_cancel(sid, timer.cancel)   (sync or async callables)
  - RedroidPool:        runtime.on_cancel(sid, lambda: pool.release(sid))
Before every device action, call runtime.check(sid): it raises Cancelled once Stop was pressed.
"""
import asyncio
import inspect
import logging
from collections import defaultdict
from typing import Any, Callable

log = logging.getLogger("runtime")


class Cancelled(RuntimeError):
    pass


class SessionRuntime:
    def __init__(self) -> None:
        self._tasks: dict[str, set[asyncio.Task]] = defaultdict(set)
        self._hooks: dict[str, list[Callable[[], Any]]] = defaultdict(list)
        self._cancelled: set[str] = set()
        self._approvals: dict[str, asyncio.Future] = {}

    # ---- tasks + hooks ----
    def attach_task(self, sid: str, task: asyncio.Task) -> asyncio.Task:
        self._tasks[sid].add(task)
        task.add_done_callback(lambda tk: self._tasks[sid].discard(tk))
        return task

    def on_cancel(self, sid: str, hook: Callable[[], Any]) -> None:
        self._hooks[sid].append(hook)

    def is_cancelled(self, sid: str) -> bool:
        return sid in self._cancelled

    def check(self, sid: str) -> None:
        if sid in self._cancelled:
            raise Cancelled(f"session {sid} was stopped")

    def reset(self, sid: str) -> None:
        """A new task starts after a Stop: clear the flag (hooks/tasks from before are gone)."""
        self._cancelled.discard(sid)

    async def cancel(self, sid: str) -> int:
        """Cancel tasks, run hooks, reject a pending approval. Returns how many tasks were cancelled."""
        self._cancelled.add(sid)
        me = asyncio.current_task()
        tasks = [tk for tk in self._tasks.pop(sid, set()) if tk is not me and not tk.done()]
        for tk in tasks:
            tk.cancel()
        for hook in self._hooks.pop(sid, []):
            try:
                res = hook()
                if inspect.isawaitable(res):
                    await asyncio.wait_for(res, timeout=0.5)
            except Exception:  # noqa: BLE001 - one broken hook must not block Stop
                log.exception("cancel hook failed for %s", sid)
        fut = self._approvals.pop(sid, None)
        if fut and not fut.done():
            fut.set_result(False)
        if tasks:
            await asyncio.wait(tasks, timeout=0.5)
        return len(tasks)

    # ---- family approval ----
    def new_approval(self, sid: str) -> asyncio.Future:
        fut = asyncio.get_running_loop().create_future()
        self._approvals[sid] = fut
        return fut

    def resolve_approval(self, sid: str, approved: bool) -> bool:
        """Dashboard Approve/Reject. False if nothing was waiting."""
        fut = self._approvals.pop(sid, None)
        if fut is None or fut.done():
            return False
        fut.set_result(approved)
        return True

    def pending_approvals(self) -> list[str]:
        return [sid for sid, f in self._approvals.items() if not f.done()]


runtime = SessionRuntime()
