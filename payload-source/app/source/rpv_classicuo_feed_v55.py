#!/usr/bin/env python3
"""Validated, offline, lossless packet feed + normalized snapshots for a future ClassicUO adapter.

This is NOT a ClassicUO renderer or a working ClassicUO plugin. The consumer
must not send these packets to a public server or blindly process them with an
incompatible client protocol handler.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import dataclasses
import hashlib
import json
from pathlib import Path
import struct
from typing import Any, BinaryIO, Iterable

from rpv_player_core_v53 import ReplaySession
from rpv_hud_preview import HudWorldState

FEED_SCHEMA = "offline-rpv-classicuo-feed/1"
MAX_PACKET_BYTES = 50_000
MAX_JSON_LINE = 8_000_000


def project_world(world: HudWorldState, *, time_ms: int, packet_index: int) -> dict[str, Any]:
    """Snapshot our CURRENT replay model, not an assertion of old-client UI state."""
    def as_dict(value):
        return dataclasses.asdict(value)

    return {
        "time_ms": time_ms,
        "packet_index": packet_index,
        "player_serial": world.player_serial,
        "mobiles": [as_dict(world.mobiles[key]) for key in sorted(world.mobiles)],
        "items": [as_dict(world.items[key]) for key in sorted(world.items)],
        "effects": [as_dict(effect) for effect in world.effects],
        "chat": list(world.chat),
        "vitals": [
            {"serial": serial, "packet_id": packet_id, "current": record[0],
             "maximum": record[1], "time_ms": record[2]}
            for (serial, packet_id), record in sorted(world.vitals.items())
        ],
    }


def packet_hash_update(hasher, time_ms: int, packet: bytes) -> None:
    hasher.update(struct.pack('<QI', time_ms, len(packet)))
    hasher.update(packet)


def encode_line(data: dict) -> bytes:
    return (json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=False) + '\n').encode('utf-8')


def export_feed(rpv: Path, output: Path, *, checkpoint_times_ms: Iterable[int] = ()) -> dict:
    """Export a strict replay feed. Refuses any checksum/packet-parse error.

    Checkpoints are optional, explicitly requested, and match replay packet
    boundaries at/before a given timestamp. In particular, NO invented sprite
    phases or gump coordinates are inserted into the packet stream.
    """
    session = ReplaySession(Path(rpv))
    requested = sorted(set(int(t) for t in checkpoint_times_ms))
    if any(t < 0 or t > session.duration_ms for t in requested):
        raise ValueError("Checkpoint time outside recording")
    if len(requested) > 128:
        raise ValueError("Too many checkpoints")

    initial = HudWorldState(session.info['world'])
    manifest = {
        'kind': 'manifest', 'schema': FEED_SCHEMA,
        'recording_sha256': session.sha256,
        'rpv_storage_format_version': session.info['format_version'],
        'uo_client_protocol_profile': 'undetermined',
        'duration_ms': session.duration_ms,
        'packet_count': len(session.events),
        'initial_snapshot_encoding': 'normalized-world-v1',
        'server_connection_required': False,
        'source_player': session.info['player'],
        'source_shard': session.info['shard'],
        'known_gaps': [
            'Exact historical client version not encoded in this Razor RPV',
            'Client-local gump positions not recorded',
            'Original client-side walking/running phase not recorded',
        ],
    }
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    hasher = hashlib.sha256()
    checkpoint_index = 0
    checkpoints_written = 0
    last_time = -1
    with output.open('wb') as f:
        f.write(encode_line(manifest))
        f.write(encode_line({'kind': 'snapshot', 'world': project_world(initial, time_ms=0, packet_index=0)}))
        for idx, ev in enumerate(session.events):
            time_ms = ev['time_ms']
            if time_ms < last_time:
                raise ValueError('Packet timestamps are out of order')
            last_time = time_ms
            o, size = ev['raw_offset'], ev['packet_size']
            packet = session.info['raw'][o:o + size]
            if len(packet) != size or not 0 < size <= MAX_PACKET_BYTES:
                raise ValueError(f'Bad validated packet length at #{idx}')
            packet_hash_update(hasher, time_ms, packet)
            f.write(encode_line({
                'kind': 'packet', 'index': idx, 'time_ms': time_ms,
                'opcode': packet[0], 'length': size,
                'data_b64': base64.b64encode(packet).decode('ascii'),
            }))
            while checkpoint_index < len(requested) and (
                idx == len(session.events)-1 or requested[checkpoint_index] < session.events[idx+1]['time_ms']
            ):
                wanted = requested[checkpoint_index]
                if wanted < time_ms:
                    # A checkpoint requested before the first packet belongs
                    # to the INITIAL snapshot, not the current event.
                    checkpoint_index += 1
                    continue
                world = session.seek(wanted)
                f.write(encode_line({
                    'kind': 'checkpoint',
                    'world': project_world(world, time_ms=wanted, packet_index=idx+1),
                }))
                checkpoints_written += 1
                checkpoint_index += 1
        f.write(encode_line({'kind': 'end', 'packet_count': len(session.events),
                             'last_packet_time_ms': last_time,
                             'packet_stream_sha256': hasher.hexdigest()}))
    return {
        'recording_sha256': session.sha256,
        'packet_count': len(session.events),
        'duration_ms': session.duration_ms,
        'checkpoints_written': checkpoints_written,
        'packet_stream_sha256': hasher.hexdigest(),
        'feed_bytes': output.stat().st_size,
    }


def validate_feed(path: Path) -> dict:
    """Independently check the wire format, packet digest, count and sequencing."""
    count = 0
    last_time = -1
    digest = hashlib.sha256()
    seen_snapshot = False
    ended = False
    recorded_digest = None
    manifest = None
    checkpoints = 0
    with Path(path).open('rb') as f:
        for line_number, raw in enumerate(f, 1):
            if len(raw) > MAX_JSON_LINE:
                raise ValueError(f'Line {line_number} exceeds maximum size')
            try:
                msg = json.loads(raw)
            except (ValueError, UnicodeDecodeError) as e:
                raise ValueError(f'Invalid JSON line {line_number}: {e}') from e
            if not isinstance(msg, dict):
                raise ValueError(f'Line {line_number} is not an object')
            kind = msg.get('kind')
            if ended:
                raise ValueError('Content found after end marker')
            if manifest is None:
                if kind != 'manifest' or msg.get('schema') != FEED_SCHEMA:
                    raise ValueError('Missing or unsupported feed manifest')
                if msg.get('server_connection_required') is not False:
                    raise ValueError('Replay feed must remain offline')
                manifest = msg
                continue
            if kind == 'snapshot':
                if seen_snapshot or count > 0:
                    raise ValueError('Initial snapshot out of order or duplicated')
                world = msg.get('world', {})
                if not isinstance(world, dict) or not isinstance(world.get('mobiles'), list) or not isinstance(world.get('items'), list):
                    raise ValueError('Malformed initial normalized world snapshot')
                seen_snapshot = True
            elif kind == 'packet':
                if not seen_snapshot:
                    raise ValueError('Packet before initial snapshot')
                idx = msg.get('index')
                t = msg.get('time_ms')
                length = msg.get('length')
                if type(idx) is not int or idx != count or type(t) is not int or t < last_time or type(length) is not int or not 0 < length <= MAX_PACKET_BYTES:
                    raise ValueError(f'Invalid packet index/time/length at #{count}')
                try:
                    data = base64.b64decode(msg['data_b64'], validate=True)
                except (KeyError, TypeError, ValueError, binascii.Error) as e:
                    raise ValueError(f'Bad packet payload at #{count}') from e
                if len(data) != length or data[0] != msg.get('opcode'):
                    raise ValueError(f'Packet size/opcode mismatch at #{count}')
                packet_hash_update(digest, t, data)
                count += 1
                last_time = t
            elif kind == 'checkpoint':
                state = msg.get('world', {})
                if not seen_snapshot or not isinstance(state, dict) or type(state.get('packet_index')) is not int or not 0 <= state['packet_index'] <= count:
                    raise ValueError('Malformed or premature checkpoint')
                checkpoints += 1
            elif kind == 'end':
                if not seen_snapshot or count != msg.get('packet_count') or msg.get('packet_count') != manifest.get('packet_count'):
                    raise ValueError('Incorrect final packet count')
                if last_time != msg.get('last_packet_time_ms') or digest.hexdigest() != msg.get('packet_stream_sha256'):
                    raise ValueError('Packet timeline digest mismatch')
                ended = True
                recorded_digest = msg['packet_stream_sha256']
            else:
                raise ValueError(f'Unexpected message kind {kind!r}')
    if not ended:
        raise ValueError('Incomplete feed: missing end marker')
    return {'packet_count': count, 'last_packet_time_ms': last_time,
            'packet_stream_sha256': recorded_digest, 'checkpoints': checkpoints,
            'recording_sha256': manifest['recording_sha256']}


def cli():
    parser = argparse.ArgumentParser(description='Create/validate an offline replay bridge feed (NOT a ClassicUO renderer).')
    sub = parser.add_subparsers(dest='command', required=True)
    exp = sub.add_parser('export', help='Export a validated replay feed')
    exp.add_argument('rpv', type=Path)
    exp.add_argument('--out', type=Path, required=True)
    exp.add_argument('--checkpoints', default='', help='Optional comma-separated times in milliseconds')
    val = sub.add_parser('validate', help='Validate an exported replay feed')
    val.add_argument('feed', type=Path)
    args = parser.parse_args()
    if args.command == 'export':
        timestamps = [int(x) for x in args.checkpoints.split(',') if x.strip()]
        report = export_feed(args.rpv, args.out, checkpoint_times_ms=timestamps)
    else:
        report = validate_feed(args.feed)
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    cli()
