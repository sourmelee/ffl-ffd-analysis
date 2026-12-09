"""Run a command-line tool in the background and stream its output line by line.

``ToolProcess`` starts the child with stdout and stderr merged, reads it on a thread and
queues complete lines; the view drains the queue from a Tk ``after`` loop, so the window
never blocks.  ``describe`` asks ``introspect`` (in a child process) for a tool's options.
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import time
from typing import Dict, List, Optional, Sequence

from .settings import PY_DIR, python_exe

_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0


def _utf8_env(env: Optional[Dict[str, str]]) -> Dict[str, str]:
    """The child's environment with Python's stdio forced to UTF-8.

    Output is decoded as UTF-8; without this a Python child on Windows writes its
    pipes in the ANSI code page (for example cp1253), so non-ASCII text arrives as
    U+FFFD.  An explicit PYTHONIOENCODING from the caller wins."""
    out = dict(os.environ if env is None else env)
    out.setdefault('PYTHONIOENCODING', 'utf-8')
    return out


class ToolProcess:
    """One running command.  ``lines()`` returns what arrived since the last call;
    ``returncode`` is None while it runs."""

    def __init__(self, cmd: Sequence[str], cwd: Optional[str] = None, env: Optional[Dict[str, str]] = None):
        self.cmd = list(cmd)
        self.cwd = cwd or str(PY_DIR)
        self.env = env
        self.proc: Optional[subprocess.Popen] = None
        self._q: 'queue.Queue[Optional[str]]' = queue.Queue()
        self._reader: Optional[threading.Thread] = None
        self._eof = False
        self.started = 0.0
        self.finished: Optional[float] = None
        self.stopped = False

    def start(self) -> 'ToolProcess':
        self.started = time.monotonic()
        self.proc = subprocess.Popen(
            self.cmd, cwd=self.cwd, env=_utf8_env(self.env), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=1,
            text=True, encoding='utf-8', errors='replace', creationflags=_NO_WINDOW)
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()
        return self

    def _read(self):
        assert self.proc is not None and self.proc.stdout is not None
        try:
            for line in self.proc.stdout:
                self._q.put(line.rstrip('\r\n'))
        except (OSError, ValueError):
            pass
        finally:
            try:
                self.proc.stdout.close()
            except OSError:
                pass
            self._q.put(None)

    def lines(self, limit: int = 2000) -> List[str]:
        out: List[str] = []
        while len(out) < limit:
            try:
                item = self._q.get_nowait()
            except queue.Empty:
                break
            if item is None:
                self._eof = True
                break
            out.append(item)
        return out

    @property
    def running(self) -> bool:
        return self.proc is not None and (self.proc.poll() is None or not self._eof)

    @property
    def returncode(self) -> Optional[int]:
        if self.proc is None or not self._eof:
            return None
        rc = self.proc.poll()
        if rc is not None and self.finished is None:
            self.finished = time.monotonic()
        return rc

    @property
    def elapsed(self) -> float:
        end = self.finished if self.finished is not None else time.monotonic()
        return max(0.0, end - self.started) if self.started else 0.0

    def stop(self, grace: float = 3.0) -> None:
        """Terminate (then kill after ``grace`` seconds)."""
        p = self.proc
        if p is None or p.poll() is not None:
            return
        self.stopped = True
        try:
            p.terminate()
        except OSError:
            return

        def _reap():
            try:
                p.wait(grace)
            except subprocess.TimeoutExpired:
                try:
                    p.kill()
                except OSError:
                    pass
        threading.Thread(target=_reap, daemon=True).start()

    def wait(self, timeout: Optional[float] = None) -> Optional[int]:
        """Block until the process ends and its output is read (tests / scripts)."""
        if self.proc is None:
            return None
        self.proc.wait(timeout)
        if self._reader is not None:
            self._reader.join(timeout)
        return self.proc.returncode


def describe(target: str, env: Optional[Dict[str, str]] = None, timeout: float = 60.0) -> dict:
    """A tool's argparse spec (``introspect``), or ``{'error': …}``."""
    cmd = [python_exe(), '-m', 'ffd.tools_view.introspect', target]
    try:
        r = subprocess.run(cmd, cwd=str(PY_DIR), env=_utf8_env(env), capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=timeout,
                           stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    except subprocess.TimeoutExpired:
        return {'error': f'describing {target} took longer than {timeout:.0f} s'}
    except OSError as exc:
        return {'error': f'could not start {cmd[0]}: {exc}'}
    try:
        spec = json.loads(r.stdout or '{}')
    except ValueError:
        tail = (r.stderr or r.stdout or '').strip().splitlines()[-5:]
        return {'error': 'no description from the tool' + (':\n' + '\n'.join(tail) if tail else '')}
    if not isinstance(spec, dict):
        return {'error': 'unexpected description'}
    return spec


def run_sync(cmd: Sequence[str], env=None, timeout: float = 600.0) -> subprocess.CompletedProcess:
    """Run to completion (no streaming) — for the dedicated views' quick reads."""
    return subprocess.run(list(cmd), cwd=str(PY_DIR), env=env, capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=timeout,
                          stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)

