#!/usr/bin/env python3
"""v0.54: crash-isolated playback and rendering service.

Only the child process imports the RPV decoder or creates the native-art renderer.
The parent owns UI state and supervises a single worker through a bounded pipe.
No sockets or connection to any UO server are involved.

Does not claim automatic compatibility with every UO/Razor version. An unsupported
RPV is rejected inside the child while the desktop app stays alive.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from io import BytesIO
from multiprocessing import get_context
from multiprocessing.connection import Connection
from pathlib import Path
import os
import threading
import traceback
import time

from PIL import Image
from rpv_client_canvas import ClientLayout

MAX_FRAME_BYTES = 128 * 1024 * 1024


class WorkerUnavailable(RuntimeError):
    """Worker died, stopped responding, or broke its IPC connection."""


class RemotePlaybackError(RuntimeError):
    """Handled RPV/asset/renderer exception inside the child worker."""


@dataclass(frozen=True)
class ReplayMetadata:
    duration_ms: int
    sha256: str
    packets: int
    format_version: int


def _encoded_frame(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, format='PNG', optimize=False)
    result = buffer.getvalue()
    if len(result) > MAX_FRAME_BYTES:
        raise ValueError('Frame exceeded IPC size limit')
    return result


def _worker_main(pipe: Connection) -> None:
    """One recording and renderer live entirely inside this disposable process."""
    session = None
    engine = None
    last_ms = 0
    try:
        while True:
            try:
                command = pipe.recv()
            except EOFError:
                break
            if not isinstance(command, dict):
                pipe.send({'ok': False, 'error': 'Malformed IPC request'})
                continue
            op = command.get('op')
            if op == 'quit':
                break
            try:
                if op == 'open':
                    from rpv_player_core_v53 import ReplaySession, PlayerRenderer, interactive_layout_valid
                    layout = interactive_layout_valid(ClientLayout(**command['layout']))
                    new_session = ReplaySession(Path(command['rpv']))
                    new_engine = PlayerRenderer(Path(command['assets']), layout)
                    session = new_session
                    engine = new_engine
                    last_ms = 0
                    pipe.send({'ok': True, 'meta': {
                        'duration_ms': session.duration_ms,
                        'sha256': session.sha256,
                        'packets': len(session.events),
                        'format_version': session.info['format_version'],
                    }})
                elif op in ('render', 'recompose'):
                    if session is None or engine is None:
                        raise ValueError('Open a recording before rendering')
                    from rpv_player_core_v53 import interactive_layout_valid
                    layout = interactive_layout_valid(ClientLayout(**command['layout']))
                    ms = min(session.duration_ms, max(0, int(command['time_ms'])))
                    if op == 'recompose' and ms == last_ms:
                        frame = engine.recompose(layout)
                    else:
                        frame = None
                    if frame is None:
                        frame = engine.render(session.seek(ms), ms, layout)
                    last_ms = ms
                    pipe.send({'ok': True, 'png': _encoded_frame(frame), 'time_ms': ms})
                elif op == 'ping':
                    pipe.send({'ok': True, 'pong': True})
                elif op == '_test_crash':
                    # Private regression-test command: validates hard process failure.
                    os._exit(73)
                elif op == '_test_hang':
                    # Private regression-test command: validates bounded RPC timeout.
                    time.sleep(10)
                    pipe.send({'ok': True})
                else:
                    raise ValueError(f'Unsupported worker command: {op!r}')
            except Exception as exc:
                pipe.send({'ok': False, 'error': f'{type(exc).__name__}: {exc}',
                           'trace': traceback.format_exc(limit=8)[-3500:]})
    finally:
        try:
            pipe.close()
        except Exception:
            pass


class IsolatedReplayWorker:
    """One supervised child renderer, automatically restarted once per failed RPC.

    All blocking calls must be made off the Tk main thread. The parent receives
    PNG frames and small metadata objects, never RPV packet/world objects.
    """
    def __init__(self, *, start_timeout: float = 45., frame_timeout: float = 45.):
        self._ctx = get_context('spawn')  # portable to Windows
        self._pipe: Connection | None = None
        self._process = None
        self._lock = threading.RLock()
        self._selected: tuple[str, str, dict] | None = None
        self._closed = False
        self.metadata: ReplayMetadata | None = None
        self.restart_count = 0
        self.last_worker_failure: str | None = None
        self.start_timeout = float(start_timeout)
        self.frame_timeout = float(frame_timeout)

    @property
    def worker_pid(self) -> int | None:
        proc = self._process
        return proc.pid if proc is not None and proc.is_alive() else None

    def _stop_worker(self) -> None:
        proc, pipe = self._process, self._pipe
        self._process = None
        self._pipe = None
        if pipe is not None:
            try:
                pipe.close()
            except (OSError, EOFError):
                pass
        if proc is not None:
            if proc.is_alive():
                proc.terminate()
            proc.join(timeout=1.0)
            if proc.is_alive():
                proc.kill()
                proc.join(timeout=1.0)
            try:
                proc.close()
            except ValueError:
                pass

    def _spawn(self) -> None:
        if self._closed:
            raise WorkerUnavailable('Playback service is closed')
        self._stop_worker()
        parent, child = self._ctx.Pipe(duplex=True)
        proc = self._ctx.Process(target=_worker_main, args=(child,), daemon=True,
                                 name='RPV-IsolatedRenderer')
        try:
            proc.start()
        except BaseException:
            parent.close()
            child.close()
            raise
        child.close()
        self._process, self._pipe = proc, parent

    def _exchange(self, message: dict, timeout: float) -> dict:
        proc, pipe = self._process, self._pipe
        if proc is None or pipe is None:
            raise WorkerUnavailable('No renderer process running')
        try:
            if not proc.is_alive():
                raise WorkerUnavailable('Renderer process exited unexpectedly')
            pipe.send(message)
            if not pipe.poll(timeout):
                raise WorkerUnavailable(f'Renderer did not respond within {timeout:g} seconds')
            response = pipe.recv()
        except (EOFError, BrokenPipeError, ConnectionResetError, OSError) as exc:
            raise WorkerUnavailable(f'Renderer IPC disconnected: {exc}') from exc
        if not isinstance(response, dict):
            raise WorkerUnavailable('Malformed response from renderer')
        if not response.get('ok'):
            raise RemotePlaybackError(response.get('error', 'Unknown renderer error'))
        return response

    def _start_selected(self) -> ReplayMetadata:
        if self._selected is None:
            raise WorkerUnavailable('No recording has been selected')
        rpv, assets, layout = self._selected
        self._spawn()
        response = self._exchange({'op': 'open', 'rpv': rpv,
                                   'assets': assets, 'layout': layout}, self.start_timeout)
        meta = ReplayMetadata(**response['meta'])
        self.metadata = meta
        return meta

    def open(self, rpv: Path, assets: Path, layout: ClientLayout) -> ReplayMetadata:
        from rpv_player_core_v53 import interactive_layout_valid
        self._selected = (str(Path(rpv)), str(Path(assets)), asdict(interactive_layout_valid(layout)))
        with self._lock:
            if self._closed:
                raise WorkerUnavailable('Service has been closed')
            self.metadata = None
            try:
                return self._start_selected()
            except Exception:
                self._stop_worker()
                raise

    def _request_with_recovery(self, message: dict, timeout: float) -> dict:
        with self._lock:
            if self._closed:
                raise WorkerUnavailable('Service has been closed')
            if self._selected is None:
                raise WorkerUnavailable('No RPV has been opened')
            for attempt in range(2):
                try:
                    if self._process is None or not self._process.is_alive():
                        is_restart = self.metadata is not None and attempt == 0
                        self._start_selected()
                        if is_restart:
                            self.restart_count += 1
                    return self._exchange(message, timeout)
                except WorkerUnavailable as exc:
                    self.last_worker_failure = str(exc)
                    self._stop_worker()
                    if attempt == 1:
                        raise WorkerUnavailable(
                            f'Renderer failed after one automatic restart: {exc}') from exc
                    self.restart_count += 1
                except RemotePlaybackError:
                    # A handled error is not necessarily a crash: don't loop forever.
                    raise
            raise WorkerUnavailable('Unreachable worker state')

    def render(self, time_ms: int, layout: ClientLayout, *, recompose: bool = False) -> tuple[int, Image.Image]:
        from rpv_player_core_v53 import interactive_layout_valid
        layout = interactive_layout_valid(layout)
        response = self._request_with_recovery(
            {'op': 'recompose' if recompose else 'render',
             'time_ms': int(time_ms), 'layout': asdict(layout)},
            self.frame_timeout)
        png = response.get('png')
        if not isinstance(png, bytes) or len(png) > MAX_FRAME_BYTES:
            raise WorkerUnavailable('Renderer returned invalid image bytes')
        with Image.open(BytesIO(png)) as decoded:
            decoded.load()
            img = decoded.convert('RGB')
        return response['time_ms'], img

    def ping(self) -> bool:
        return bool(self._request_with_recovery({'op': 'ping'}, 5).get('pong'))

    def _simulate_crash_for_test(self) -> None:
        # For regression testing only, deliberately kills current worker.
        with self._lock:
            try:
                self._exchange({'op': '_test_crash'}, 5.)
            except WorkerUnavailable:
                pass
            if self._process is not None:
                self._process.join(timeout=2.0)

    def close(self) -> None:
        self._closed = True
        self._stop_worker()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()
