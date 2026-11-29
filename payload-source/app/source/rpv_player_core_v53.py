#!/usr/bin/env python3
"""Shared offline RPV viewer/export core (v0.53 prototype).

Reuses the experimental v0.52 art renderer; does not claim full ClassicUO fidelity.
Strictly refuses invalid recordings; no network, Razor, or UO executable required.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import asdict, fields, replace
from copy import deepcopy
from pathlib import Path
from threading import RLock
import json
import hashlib

from PIL import Image
from rpv_inspector import inspect, parse_events
from rpv_hud_preview import HudWorldState
from rpv_client_canvas import ClientCanvasRenderer, ClientLayout
from rpv_viewport_profiles import resolve_profile


LAYOUT_ID = 'offline-rpv-player-layout-v1'
GUMP_FIELDS = {'minimap': ('radar_x', 'radar_y', 200, 200),
               'status': ('status_x', 'status_y', 154, 60),
               'journal': ('journal_x', 'journal_y', None, None)}


def interactive_layout_valid(layout: ClientLayout) -> ClientLayout:
    """Unlike v0.52 default profiles, allow INTENTIONAL overlay by user-dragged gumps."""
    d = asdict(layout)
    if any(type(v) is not int for v in d.values()):
        raise ValueError('All layout dimensions and positions must be integers')
    cw, ch = layout.canvas_width, layout.canvas_height
    x, y, w, h = layout.viewport_x, layout.viewport_y, layout.viewport_width, layout.viewport_height
    if cw < 400 or ch < 320 or cw > 4096 or ch > 4096 or cw % 2 or ch % 2:
        raise ValueError('Canvas must be even-sized, between 400×320 and 4096×4096')
    if w < 320 or h < 240 or w % 2 or h % 2 or x < 3 or y < 3 or x + w + 3 > cw or y + h + 3 > ch:
        raise ValueError('Viewport must be even-sized, at least 320×240, and inside the canvas')
    for kind, (fx, fy, width, height) in GUMP_FIELDS.items():
        gx, gy = d[fx], d[fy]
        width = width or layout.journal_width
        height = height or layout.journal_height
        if gx < 0 or gy < 0 or width <= 0 or height <= 0 or gx + width > cw or gy + height > ch:
            raise ValueError(f'{kind} gump extends beyond canvas')
    return layout


def move_gump(layout: ClientLayout, kind: str, x: int, y: int) -> ClientLayout:
    if kind not in GUMP_FIELDS:
        raise ValueError(f'Unknown gump {kind!r}')
    fx, fy, w, h = GUMP_FIELDS[kind]
    w = w or layout.journal_width
    h = h or layout.journal_height
    x = max(0, min(int(x), layout.canvas_width - w))
    y = max(0, min(int(y), layout.canvas_height - h))
    return interactive_layout_valid(replace(layout, **{fx: x, fy: y}))


def resize_viewport(layout: ClientLayout, width: int, height: int) -> ClientLayout:
    maximum_width = layout.canvas_width - layout.viewport_x - 4
    maximum_height = layout.canvas_height - layout.viewport_y - 4
    width = max(320, min(int(width) // 2 * 2, maximum_width // 2 * 2))
    height = max(240, min(int(height) // 2 * 2, maximum_height // 2 * 2))
    return interactive_layout_valid(replace(layout, viewport_width=width, viewport_height=height))


def grow_canvas_for_viewport(layout: ClientLayout, width: int, height: int) -> ClientLayout:
    if width < 320 or height < 240 or width > 3000 or height > 2500:
        raise ValueError('Viewport preset out of supported range')
    width = (width + 1) // 2 * 2
    height = (height + 1) // 2 * 2
    new_cw = max(layout.canvas_width, (layout.viewport_x + width + 4 + 1) // 2 * 2)
    new_ch = max(layout.canvas_height, (layout.viewport_y + height + 4 + 1) // 2 * 2)
    return interactive_layout_valid(replace(layout, canvas_width=new_cw, canvas_height=new_ch,
                                            viewport_width=width, viewport_height=height))


def save_layout(path: Path, layout: ClientLayout, recording_sha256: str | None = None) -> None:
    interactive_layout_valid(layout)
    data = {'format': LAYOUT_ID, 'recording_sha256': recording_sha256, 'layout': asdict(layout)}
    Path(path).write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def load_layout(path: Path) -> tuple[ClientLayout, str | None]:
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('format') != LAYOUT_ID:
        raise ValueError('Not an RPV player layout file')
    raw = data.get('layout')
    if not isinstance(raw, dict) or set(raw) != {f.name for f in fields(ClientLayout)}:
        raise ValueError('Unexpected layout fields')
    layout = interactive_layout_valid(ClientLayout(**raw))
    digest = data.get('recording_sha256')
    if digest is not None and (not isinstance(digest, str) or len(digest) != 64
                               or any(c not in '0123456789abcdef' for c in digest)):
        raise ValueError('Invalid recording digest')
    return layout, digest


class ReplaySession:
    """Strict validated RPV reader with packet-accurate forward/rewind seeking.

    No synthetic movement is introduced. Checkpoints accelerate repeated seeking.
    """
    def __init__(self, path: Path, checkpoint_interval_ms: int = 20000):
        self.path = Path(path)
        self.info = inspect(self.path)
        if self.info['format_version'] != 4:
            raise ValueError(f'Unsupported RPV storage format v{self.info["format_version"]}; this prototype supports v4')
        if not self.info['md5_valid']:
            raise ValueError('RPV checksum failed: playback refused')
        res = parse_events(self.info)
        if not res['complete']:
            raise ValueError('Incomplete/unsupported packet stream: ' + str(res['error']))
        self.events = res['events']
        self._times = [ev['time_ms'] for ev in self.events]
        self.duration_ms = self.info['duration_ms']
        self.sha256 = hashlib.sha256(self.path.read_bytes()).hexdigest()
        self._raw = self.info['raw']
        self._checkpoints: dict[int, HudWorldState] = {}
        self.checkpoint_interval_ms = checkpoint_interval_ms
        self._max_checkpoints = 24
        self.reset()

    def reset(self) -> None:
        self.world = HudWorldState(self.info['world'])
        self.index = 0
        self.time_ms = -1

    def _apply_to(self, target_ms: int) -> None:
        target_idx = bisect_right(self._times, target_ms)
        while self.index < target_idx:
            ev = self.events[self.index]
            o = ev['raw_offset']
            self.world.apply(self._raw[o:o + ev['packet_size']], ev['time_ms'])
            self.index += 1
        self.time_ms = target_ms

    def seek(self, target_ms: int) -> HudWorldState:
        target_ms = min(self.duration_ms, max(0, int(target_ms)))
        if target_ms < self.time_ms:
            earlier = [(t, state) for t, state in self._checkpoints.items() if t <= target_ms]
            if earlier:
                best_time, state = max(earlier, key=lambda entry: entry[0])
                self.world = deepcopy(state)
                self.index = bisect_right(self._times, best_time)
                self.time_ms = best_time
            else:
                self.reset()
        before = self.time_ms
        self._apply_to(target_ms)
        # Reusable checkpoints are snapshots of full world state, never invented packets.
        if target_ms >= 0 and (before < 0 or target_ms - before >= self.checkpoint_interval_ms):
            self._checkpoints[target_ms] = deepcopy(self.world)
            if len(self._checkpoints) > self._max_checkpoints:
                self._checkpoints.pop(min(self._checkpoints))
        return self.world


def recorded_layout(rpv: Path, profiles: Path | None = None) -> ClientLayout:
    layout, _metadata = resolve_profile(Path(rpv), profiles)
    return interactive_layout_valid(layout)


class PlayerRenderer:
    """One world renderer and a separate interactive gump compositor.

    Composition uses genuine supplied gump art when available, but the current
    world rendering and minimap remain the experimental v0.52 implementation.
    """
    def __init__(self, assets: Path, layout: ClientLayout, **kwargs):
        self.lock = RLock()
        self.renderer = ClientCanvasRenderer(Path(assets), layout=ClientLayout(), **kwargs)
        self.layout = interactive_layout_valid(layout)
        self._cached_world_image: Image.Image | None = None
        self._cached_state: HudWorldState | None = None
        self._cached_time_ms = 0

    def _configure(self, layout: ClientLayout):
        layout = interactive_layout_valid(layout)
        r = self.renderer
        if (r.w, r.h) != (layout.viewport_width, layout.viewport_height):
            r.w, r.h = layout.viewport_width, layout.viewport_height
            r._terrain_base.cache_clear()
        r.layout = layout
        self.layout = layout

    def render(self, world: HudWorldState, time_ms: int, layout: ClientLayout, *, cache_snapshot: bool = True) -> Image.Image:
        with self.lock:
            self._configure(layout)
            raw = self.renderer.draw_world(world, time_ms).convert('RGBA')
            if cache_snapshot:
                self._cached_world_image = raw
                self._cached_state = deepcopy(world)
                self._cached_time_ms = time_ms
            return self._compose(raw, world, time_ms)

    def recompose(self, layout: ClientLayout) -> Image.Image | None:
        """Dragging gumps does not re-render the world or advance replay time."""
        with self.lock:
            self._configure(layout)
            if self._cached_world_image is None or self._cached_state is None:
                return None
            if self._cached_world_image.size != (layout.viewport_width, layout.viewport_height):
                return None
            return self._compose(self._cached_world_image, self._cached_state, self._cached_time_ms)

    def _compose(self, raw: Image.Image, world: HudWorldState, time_ms: int) -> Image.Image:
        l = self.layout
        if raw.size != (l.viewport_width, l.viewport_height):
            raise ValueError('World image dimensions do not match viewport')
        canvas = Image.new('RGBA', (l.canvas_width, l.canvas_height), (0, 0, 0, 255))
        canvas.alpha_composite(raw, (l.viewport_x, l.viewport_y))
        self.renderer._rope_border(canvas)
        self.renderer._radar(canvas, world)
        self.renderer._status(canvas, world)
        self.renderer._journal_sidebar(canvas, world, time_ms)
        return canvas.convert('RGB')
