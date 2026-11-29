#!/usr/bin/env python3
"""Deterministic, checkpointed offline playback of validated ClassicUO scene feeds.

No rendering, sockets, version inference, interpolation or fabricated client state.
The returned command batches are suitable for a *future* game-thread adapter.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from fractions import Fraction
import hashlib
import argparse
import json
from pathlib import Path
from typing import Any, Iterator

from rpv_classicuo_scene_v56 import SCHEMA, SceneProjection, validate_scene_feed
from rpv_classicuo_feed_v55 import MAX_JSON_LINE

MAX_EVENTS = 2_000_000
MAX_DURATION_MS = 48 * 60 * 60 * 1000
RATES = {Fraction('0.25'), Fraction('0.5'), Fraction(1), Fraction(2), Fraction(4)}


@dataclass(frozen=True)
class WorldRestore:
    """Replace a scene from a previously validated initial/checkpoint snapshot."""
    world: dict[str, Any]


@dataclass(frozen=True)
class WorldDelta:
    """One original, time-ordered normalized packet event."""
    record: dict[str, Any]


@dataclass(frozen=True)
class Presentation:
    """Render at target time; the native UI may draw, but not invent movement."""
    time_ms: int
    packet_index: int


@dataclass(frozen=True)
class PlaybackBatch:
    commands: tuple[WorldRestore | WorldDelta | Presentation, ...]
    time_ms: int
    packet_index: int
    restored_from_ms: int | None = None

    @property
    def delta_count(self) -> int:
        return sum(isinstance(c, WorldDelta) for c in self.commands)


class SceneFeedIndex:
    """Read-once validated feed index. Event payloads are loaded on demand."""
    def __init__(self, path: Path, *, validate: bool = True):
        self.path = Path(path)
        if validate:
            validate_scene_feed(self.path)
        self.positions: list[int] = []
        self.line_hashes: list[bytes] = []  # Detect feed edits after initial validation
        self.times: list[int] = []
        self.checkpoints: list[dict[str, Any]] = []
        self.manifest: dict[str, Any] | None = None
        self.initial: dict[str, Any] | None = None
        expected_index = 0
        with self.path.open('rb') as f:
            while True:
                offset = f.tell()
                line = f.readline(MAX_JSON_LINE + 1)
                if not line:
                    break
                if len(line) > MAX_JSON_LINE:
                    raise ValueError('Oversize scene-feed record')
                row = json.loads(line)
                kind = row.get('kind')
                if kind == 'manifest':
                    if self.manifest is not None or self.initial is not None or row.get('schema') != SCHEMA:
                        raise ValueError('Unexpected or unsupported manifest')
                    if row.get('server_connection_required') is not False:
                        raise ValueError('Online scene feed is forbidden')
                    self.manifest = row
                elif kind == 'snapshot':
                    if self.manifest is None or self.initial is not None:
                        raise ValueError('Snapshot order error')
                    self.initial = row['world']
                    if self.initial['packet_index'] != 0:
                        raise ValueError('Invalid initial packet index')
                elif kind == 'delta':
                    if self.initial is None or row['index'] != expected_index:
                        raise ValueError('Delta packet index gap')
                    if self.times and row['time_ms'] < self.times[-1]:
                        raise ValueError('Non-monotonic event time')
                    self.positions.append(offset)
                    self.line_hashes.append(hashlib.sha256(line).digest())
                    self.times.append(row['time_ms'])
                    expected_index += 1
                    if expected_index > MAX_EVENTS:
                        raise ValueError('Too many events')
                elif kind == 'checkpoint':
                    if self.initial is None:
                        raise ValueError('Checkpoint precedes initial state')
                    world = row['world']
                    if world['packet_index'] != expected_index:
                        raise ValueError('Checkpoint packet index does not match stream')
                    self.checkpoints.append(world)
                elif kind == 'end':
                    if row['packet_count'] != expected_index:
                        raise ValueError('End packet count mismatch')
                    if row['last_packet_time_ms'] != (self.times[-1] if self.times else 0):
                        raise ValueError('End timestamp mismatch')
                    if f.read(1):
                        raise ValueError('Trailing data after end record')
                    break
                else:
                    raise ValueError(f'Unknown scene record {kind}')
        if self.manifest is None or self.initial is None or expected_index != self.manifest['packet_count']:
            raise ValueError('Incomplete feed')
        self.duration_ms = self.manifest['duration_ms']
        if not isinstance(self.duration_ms, int) or not 0 <= self.duration_ms <= MAX_DURATION_MS:
            raise ValueError('Invalid recording duration')
        if self.times and self.times[-1] > self.duration_ms:
            raise ValueError('Packet time exceeds recording duration')
        self.checkpoints.sort(key=lambda w: (w['time_ms'], w['packet_index']))
        for world in self.checkpoints:
            cutoff = bisect_right(self.times, world['time_ms'])
            if cutoff != world['packet_index']:
                raise ValueError('Checkpoint does not reflect all packets through its time')
        self.restore_points = [self.initial, *self.checkpoints]

    def delta(self, index: int) -> dict[str, Any]:
        if not 0 <= index < len(self.positions):
            raise IndexError('Packet index out of bounds')
        with self.path.open('rb') as f:
            f.seek(self.positions[index])
            line = f.readline(MAX_JSON_LINE + 1)
            if hashlib.sha256(line).digest() != self.line_hashes[index]:
                raise ValueError('Validated replay feed changed after indexing')
            row = json.loads(line)
        if row['kind'] != 'delta' or row['index'] != index or row['time_ms'] != self.times[index]:
            raise ValueError('Indexed event changed on disk')
        return row

    def events(self, start: int, end: int) -> Iterator[dict[str, Any]]:
        if not (0 <= start <= end <= len(self.positions)):
            raise ValueError('Invalid event interval')
        if start == end:
            return
        with self.path.open('rb') as f:
            f.seek(self.positions[start])
            for index in range(start, end):
                # Interleaved checkpoint rows may occur between consecutive deltas.
                while True:
                    line = f.readline(MAX_JSON_LINE + 1)
                    if not line or len(line) > MAX_JSON_LINE:
                        raise ValueError('Indexed feed truncated')
                    row = json.loads(line)
                    if row.get('kind') != 'checkpoint':
                        break
                if hashlib.sha256(line).digest() != self.line_hashes[index]:
                    raise ValueError('Validated replay feed changed after indexing')
                if row.get('kind') != 'delta' or row.get('index') != index or row.get('time_ms') != self.times[index]:
                    raise ValueError('Indexed delta changed on disk')
                yield row

    def restore_point(self, t: int) -> dict[str, Any]:
        valid = [world for world in self.restore_points if world['time_ms'] <= t]
        return max(valid, key=lambda w: (w['packet_index'], w['time_ms']))


class OfflineSceneTimeline:
    """Scene state oracle and command batch generator for game-thread consumption."""
    def __init__(self, feed: SceneFeedIndex):
        self.feed = feed
        self.state = SceneProjection(feed.initial)
        self.position_ms = 0
        self.packet_index = 0

    def seek(self, target_ms: int, *, force_reset: bool = False) -> PlaybackBatch:
        if isinstance(target_ms, bool) or not isinstance(target_ms, int):
            raise ValueError('Replay position must be integer milliseconds')
        target_ms = min(self.feed.duration_ms, max(0, target_ms))
        last_packet = bisect_right(self.feed.times, target_ms)
        commands: list[WorldRestore | WorldDelta | Presentation] = []
        restore_ms: int | None = None
        restore = self.feed.restore_point(target_ms)
        needs_backwards_restore = target_ms < self.position_ms
        cheaper_checkpoint = restore['packet_index'] > self.packet_index and (
            (last_packet - self.packet_index) > (last_packet - restore['packet_index']) + 128
        )
        if force_reset or needs_backwards_restore or cheaper_checkpoint:
            self.state = SceneProjection(restore)
            self.packet_index = self.state.packet_index
            restore_ms = restore['time_ms']
            commands.append(WorldRestore(restore))
        for delta in self.feed.events(self.packet_index, last_packet):
            self.state.apply(delta)
            commands.append(WorldDelta(delta))
        self.packet_index = last_packet
        self.position_ms = target_ms
        commands.append(Presentation(target_ms, last_packet))
        return PlaybackBatch(tuple(commands), target_ms, last_packet, restore_ms)

    def snapshot(self) -> dict[str, Any]:
        return self.state.snapshot(time_ms=self.position_ms)


class OfflinePlaybackClock:
    """Pure deterministic playback clock; wall time is supplied by the host.

    Uses rational arithmetic to avoid drift. No interpolation or invented poses.
    """
    def __init__(self, duration_ms: int):
        self.duration_ms = duration_ms
        self._position = Fraction(0)
        self.rate = Fraction(1)
        self.playing = False

    @property
    def position_ms(self) -> int:
        return min(self.duration_ms, self._position.numerator // self._position.denominator)

    def seek(self, ms: int) -> int:
        if type(ms) is not int:
            raise ValueError('Timestamp must be an integer')
        self._position = Fraction(max(0, min(self.duration_ms, ms)))
        return self.position_ms

    def play(self):
        if self.position_ms < self.duration_ms:
            self.playing = True

    def pause(self):
        self.playing = False

    def set_rate(self, rate: str | int | float):
        val = Fraction(str(rate))
        if val not in RATES:
            raise ValueError('Unsupported replay speed')
        self.rate = val

    def elapse(self, ms: int) -> int:
        if type(ms) is not int or ms < 0 or ms > 60000:
            raise ValueError('Invalid elapsed frame duration')
        if self.playing:
            self._position = min(Fraction(self.duration_ms), self._position + self.rate * ms)
            if self.position_ms >= self.duration_ms:
                self.playing = False
        return self.position_ms


def main() -> None:
    parser = argparse.ArgumentParser(description='Validate indexed scene replay and print seek trace; no rendering')
    parser.add_argument('feed', type=Path)
    parser.add_argument('--times-ms', type=int, nargs='+', default=[6000, 25000, 691000, 917423, 6000])
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    feed = SceneFeedIndex(args.feed)
    runner = OfflineSceneTimeline(feed)
    summaries = []
    for t in args.times_ms:
        batch = runner.seek(t)
        world = runner.snapshot()
        summaries.append({
            'time_ms': batch.time_ms, 'packet_index': batch.packet_index,
            'delta_count': batch.delta_count, 'restored_from_ms': batch.restored_from_ms,
            'mobiles': len(world['mobiles']), 'items': len(world['items']),
            'effects': len(world['effects']), 'chat_lines': len(world['chat']),
        })
    output = {'schema': 'offline-rpv-scene-timeline-trace/1',
              'server_connection_required': False, 'recording_sha256': feed.manifest['recording_sha256'],
              'timeline': summaries}
    text = json.dumps(output, indent=2) + '\n'
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding='utf-8')
    print(text)


if __name__ == '__main__':
    main()
