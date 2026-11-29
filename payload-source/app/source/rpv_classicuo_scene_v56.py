#!/usr/bin/env python3
"""Version 0.56 normalized scene-mutation stream for future offline ClassicUO integration.

The parser and state machine are the existing experimental Razor replay decoder.
This module never creates a socket or invents motion, historical gumps, flags,
or animation phases. Frame rendering is NOT implemented here.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

from offline_rpv import be32
from rpv_player_core_v53 import ReplaySession
from rpv_classicuo_feed_v55 import packet_hash_update, encode_line, project_world, MAX_PACKET_BYTES, MAX_JSON_LINE

SCHEMA = 'offline-rpv-scene-mutations/1'
SCENE_OPCODES = {0x77, 0x78, 0x20, 0x97, 0x2E, 0x1D, 0x1A, 0x98, 0x6E}


def _world_digest(world: dict) -> str:
    return hashlib.sha256(encode_line(world)).hexdigest()


def _view_mobile(m) -> dict:
    return dataclasses.asdict(m)


def _view_item(it) -> dict:
    return dataclasses.asdict(it)


def affected_entities(world, packet: bytes) -> tuple[set[int], set[int]]:
    """Serials potentially mutated by CURRENT decoder, including equipment side effects.

    This is not a universal UO packet interpretation. Only opcodes handled by the
    validated current world model are considered. New protocol profiles must add
    tests and version-aware dispatch before changing this function.
    """
    op = packet[0]
    mobs: set[int] = set()
    items: set[int] = set()
    if op in (0x77, 0x20, 0x6E) and len(packet) >= 5:
        mobs.add(be32(packet, 1))
    elif op == 0x78 and len(packet) >= 7:
        mobs.add(be32(packet, 3))
        try:
            entries = world.decode_incoming_equipment(packet)
        except ValueError:
            entries = []
        for serial, _graphic, _layer, _hue in entries:
            items.add(serial)
    elif op == 0x97 and len(packet) == 2:
        mobs.add(world.player_serial)
    elif op == 0x2E and len(packet) == 15:
        serial = be32(packet, 1)
        items.add(serial)
        mobs.add(be32(packet, 9))
    elif op == 0x1D and len(packet) == 5:
        serial = be32(packet, 1)
        mobs.add(serial)
        items.add(serial)
    elif op == 0x1A:
        try:
            items.add(world.decode_world_item(packet).serial)
        except ValueError:
            pass
    elif op == 0x98 and len(packet) > 8:
        mobs.add(be32(packet, 3))

    # Equipment changes can delete/replace older items and alter owners.
    # Gather old and new equipment serials from the mobiles reached here.
    for serial in tuple(items):
        prior = world.items.get(serial)
        if prior and prior.parent in world.mobiles:
            mobs.add(prior.parent)
    for serial in tuple(mobs):
        mob = world.mobiles.get(serial)
        if mob is not None:
            items.update(mob.equipment.values())
    if op == 0x2E and len(packet) == 15:
        owner = world.mobiles.get(be32(packet, 9))
        if owner:
            old = owner.equipment.get(packet[8])
            if old is not None:
                items.add(old)
    return mobs, items


def _capture(world, mobiles: set[int], items: set[int]) -> tuple[dict[int, dict], dict[int, dict]]:
    return ({k: _view_mobile(world.mobiles[k]) for k in mobiles if k in world.mobiles},
            {k: _view_item(world.items[k]) for k in items if k in world.items})


def create_delta(world, packet: bytes, time_ms: int, index: int) -> dict:
    mobs, items = affected_entities(world, packet)
    old_mobs, old_items = _capture(world, mobs, items)
    effect_count = len(world.effects)
    old_chat = list(world.chat)
    old_vitals = dict(world.vitals)
    world.apply(packet, time_ms)

    # 0x78 and equipment packets can create/remove an item or affect a new
    # equipment owner. Include those immediate post-packet references.
    new_mobs, new_items = affected_entities(world, packet)
    mobs.update(new_mobs)
    items.update(new_items)
    for serial in tuple(mobs):
        mob = world.mobiles.get(serial)
        if mob:
            items.update(mob.equipment.values())
    after_mobs, after_items = _capture(world, mobs, items)
    op = packet[0]
    delta = {
        'kind': 'delta', 'index': index, 'time_ms': time_ms,
        'opcode': op, 'length': len(packet),
        'packet_b64': base64.b64encode(packet).decode('ascii'),
        'mobiles_upsert': [after_mobs[k] for k in sorted(after_mobs) if old_mobs.get(k) != after_mobs[k]],
        'mobiles_remove': sorted(k for k in old_mobs if k not in after_mobs),
        'items_upsert': [after_items[k] for k in sorted(after_items) if old_items.get(k) != after_items[k]],
        'items_remove': sorted(k for k in old_items if k not in after_items),
        'effects_append': [dataclasses.asdict(e) for e in world.effects[effect_count:]],
        'vitals_upsert': [
            {'serial': serial, 'packet_id': typ, 'current': rec[0], 'maximum': rec[1], 'time_ms': rec[2]}
            for (serial, typ), rec in sorted(world.vitals.items()) if old_vitals.get((serial, typ)) != rec
        ],
    }
    if world.chat != old_chat:
        delta['chat_replace'] = list(world.chat)
    return delta


def _canonical_json_world(world: dict) -> dict:
    # round-trip through JSON to turn dataclass tuple fields into JSON arrays,
    # exactly as a C# System.Text.Json consumer will see them.
    return json.loads(encode_line(world))


class SceneProjection:
    """Simple independent consumer of v0.56 normalized mutations (not UO rendering)."""
    def __init__(self, initial: dict):
        self.player_serial = initial['player_serial']
        self.mobiles = {m['serial']: m for m in initial['mobiles']}
        self.items = {it['serial']: it for it in initial['items']}
        self.effects = list(initial['effects'])
        self.chat = list(initial['chat'])
        self.vitals = {(v['serial'], v['packet_id']): v for v in initial['vitals']}
        self.time_ms = initial['time_ms']
        self.packet_index = initial['packet_index']

    def apply(self, delta: dict):
        if delta['index'] != self.packet_index:
            raise ValueError('Scene delta index gap')
        if delta['time_ms'] < self.time_ms:
            raise ValueError('Scene delta timestamp regression')
        # Enforce remove/upsert invariants to catch accidentally impossible worlds.
        for key in delta['mobiles_remove']:
            if key not in self.mobiles:
                raise ValueError('Removing unknown mobile')
            del self.mobiles[key]
        for key in delta['items_remove']:
            if key not in self.items:
                raise ValueError('Removing unknown item')
            del self.items[key]
        for m in delta['mobiles_upsert']:
            self.mobiles[m['serial']] = m
        for it in delta['items_upsert']:
            self.items[it['serial']] = it
        self.effects.extend(delta['effects_append'])
        for v in delta['vitals_upsert']:
            self.vitals[(v['serial'], v['packet_id'])] = v
        if 'chat_replace' in delta:
            self.chat = list(delta['chat_replace'])
        self.time_ms = delta['time_ms']
        self.packet_index += 1

    def snapshot(self, *, time_ms: int | None = None) -> dict:
        return {
            'time_ms': self.time_ms if time_ms is None else time_ms,
            'packet_index': self.packet_index,
            'player_serial': self.player_serial,
            'mobiles': [self.mobiles[k] for k in sorted(self.mobiles)],
            'items': [self.items[k] for k in sorted(self.items)],
            'effects': list(self.effects),
            'chat': list(self.chat),
            'vitals': [self.vitals[k] for k in sorted(self.vitals)],
        }


def export_scene_feed(rpv: Path, out: Path, *, checkpoint_times_ms: Iterable[int] = ()) -> dict:
    session = ReplaySession(Path(rpv))
    requested = sorted(set(int(t) for t in checkpoint_times_ms))
    if len(requested) > 128 or any(t < 0 or t > session.duration_ms for t in requested):
        raise ValueError('Invalid checkpoint times')
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    world = session.world
    stream_digest = hashlib.sha256()
    initial = _canonical_json_world(project_world(world, time_ms=0, packet_index=0))
    manifest = {
        'kind': 'manifest', 'schema': SCHEMA, 'server_connection_required': False,
        'recording_sha256': session.sha256,
        'rpv_storage_format_version': session.info['format_version'],
        'uo_client_protocol_profile': 'undetermined',
        'initial_snapshot_encoding': 'normalized-world-v1',
        'duration_ms': session.duration_ms, 'packet_count': len(session.events),
        'compatibility_note': 'Scene semantics follow the experimental Python replay model; not exact original-client behavior',
        'known_gaps': ['Client-side gump positions', 'Historical walking/running scheduler phase',
                       'Unverified original-client packet profile'],
    }
    checkpoint_cursor = 0
    mutations = 0
    added_mobiles = added_items = 0
    with out.open('wb') as f:
        f.write(encode_line(manifest))
        f.write(encode_line({'kind': 'snapshot', 'world': initial}))
        for index, ev in enumerate(session.events):
            time_ms = ev['time_ms']
            start, size = ev['raw_offset'], ev['packet_size']
            raw = session.info['raw'][start:start+size]
            if not 0 < len(raw) <= MAX_PACKET_BYTES or len(raw) != size:
                raise ValueError(f'Malformed validated packet #{index}')
            packet_hash_update(stream_digest, time_ms, raw)
            delta = create_delta(world, raw, time_ms, index)
            if delta['mobiles_upsert'] or delta['mobiles_remove'] or delta['items_upsert'] or delta['items_remove'] or delta['effects_append'] or delta['vitals_upsert'] or 'chat_replace' in delta:
                mutations += 1
            added_mobiles += len(delta['mobiles_upsert'])
            added_items += len(delta['items_upsert'])
            f.write(encode_line(delta))
            while checkpoint_cursor < len(requested) and (index == len(session.events)-1 or requested[checkpoint_cursor] < session.events[index+1]['time_ms']):
                wanted = requested[checkpoint_cursor]
                if wanted >= time_ms:
                    snapshot = _canonical_json_world(project_world(world, time_ms=wanted, packet_index=index+1))
                    f.write(encode_line({'kind': 'checkpoint', 'world': snapshot}))
                checkpoint_cursor += 1
        final = _canonical_json_world(project_world(world, time_ms=session.duration_ms, packet_index=len(session.events)))
        f.write(encode_line({
            'kind': 'end', 'packet_count': len(session.events),
            'last_packet_time_ms': session.events[-1]['time_ms'] if session.events else -1,
            'packet_stream_sha256': stream_digest.hexdigest(),
            'final_world_sha256': _world_digest(final),
            'final_mobiles': len(final['mobiles']), 'final_items': len(final['items']),
        }))
    return {
        'recording_sha256': session.sha256,
        'packet_count': len(session.events),
        'packets_with_scene_changes': mutations,
        'mobile_upserts': added_mobiles,
        'item_upserts': added_items,
        'final_mobiles': len(final['mobiles']),
        'final_items': len(final['items']),
        'packet_stream_sha256': stream_digest.hexdigest(),
        'final_world_sha256': _world_digest(final),
        'feed_bytes': out.stat().st_size,
    }


def validate_scene_feed(path: Path) -> dict:
    """Independently reconstruct a scene from normalized mutations and verify hashes."""
    state = None
    manifest = None
    digest = hashlib.sha256()
    final_world_hash = None
    count = 0
    last_packet_ms = -1
    checkpoints = 0
    ended = False
    changed_events = 0
    with Path(path).open('rb') as f:
        for line_no, line in enumerate(f, 1):
            if len(line) > MAX_JSON_LINE:
                raise ValueError(f'Oversized line {line_no}')
            try:
                msg = json.loads(line)
            except (ValueError, UnicodeDecodeError) as err:
                raise ValueError(f'Malformed JSON at line {line_no}') from err
            if not isinstance(msg, dict) or ended:
                raise ValueError('Malformed or trailing message')
            kind = msg.get('kind')
            if manifest is None:
                if kind != 'manifest' or msg.get('schema') != SCHEMA or msg.get('server_connection_required') is not False:
                    raise ValueError('Unsupported or unsafe scene-feed manifest')
                if msg.get('uo_client_protocol_profile') != 'undetermined':
                    raise ValueError('Unexpected unverified protocol profile')
                manifest = msg
                continue
            if kind == 'snapshot':
                if state is not None or count:
                    raise ValueError('Snapshot out of order')
                initial = msg['world']
                if initial.get('packet_index') != 0 or not isinstance(initial.get('mobiles'), list) or not isinstance(initial.get('items'), list):
                    raise ValueError('Invalid normalized initial snapshot')
                state = SceneProjection(initial)
            elif kind == 'delta':
                if state is None or type(msg.get('index')) is not int or msg['index'] != count:
                    raise ValueError('Missing or out-of-order scene delta')
                t = msg['time_ms']
                size = msg['length']
                if type(t) is not int or t < last_packet_ms or type(size) is not int or not 0 < size <= MAX_PACKET_BYTES:
                    raise ValueError('Invalid delta timestamp or length')
                try:
                    packet = base64.b64decode(msg['packet_b64'], validate=True)
                except (binascii.Error, ValueError, KeyError) as exc:
                    raise ValueError('Invalid delta packet payload') from exc
                if len(packet) != size or packet[0] != msg['opcode']:
                    raise ValueError('Delta opcode/length mismatch')
                packet_hash_update(digest, t, packet)
                if any(msg[field] for field in ('mobiles_upsert', 'mobiles_remove', 'items_upsert', 'items_remove', 'effects_append', 'vitals_upsert')) or 'chat_replace' in msg:
                    changed_events += 1
                state.apply(msg)
                count += 1
                last_packet_ms = t
            elif kind == 'checkpoint':
                if state is None:
                    raise ValueError('Checkpoint before initial world')
                checkpoint = msg['world']
                if checkpoint['packet_index'] != count or _world_digest(checkpoint) != _world_digest(state.snapshot(time_ms=checkpoint['time_ms'])):
                    raise ValueError('Checkpoint scene-state mismatch')
                checkpoints += 1
            elif kind == 'end':
                if state is None or count != manifest['packet_count'] or count != msg.get('packet_count'):
                    raise ValueError('Incorrect scene feed length')
                if msg.get('last_packet_time_ms') != last_packet_ms or msg.get('packet_stream_sha256') != digest.hexdigest():
                    raise ValueError('Packet stream integrity mismatch')
                final_world_hash = _world_digest(state.snapshot(time_ms=manifest['duration_ms']))
                if final_world_hash != msg.get('final_world_sha256'):
                    raise ValueError('Final scene-state mismatch')
                if len(state.mobiles) != msg['final_mobiles'] or len(state.items) != msg['final_items']:
                    raise ValueError('Final entity count mismatch')
                ended = True
            else:
                raise ValueError(f'Unexpected scene-feed message kind: {kind}')
    if not ended:
        raise ValueError('Scene feed truncated before end marker')
    return {
        'packet_count': count,
        'last_packet_time_ms': last_packet_ms,
        'packets_with_scene_changes': changed_events,
        'checkpoint_count': checkpoints,
        'final_mobiles': len(state.mobiles), 'final_items': len(state.items),
        'packet_stream_sha256': digest.hexdigest(),
        'final_world_sha256': final_world_hash,
    }


def main():
    ap = argparse.ArgumentParser(description='Build/validate an offline scene-mutation feed. Not a ClassicUO renderer.')
    sub = ap.add_subparsers(dest='command', required=True)
    exp = sub.add_parser('export')
    exp.add_argument('rpv', type=Path)
    exp.add_argument('--out', type=Path, required=True)
    exp.add_argument('--checkpoints', default='')
    val = sub.add_parser('validate')
    val.add_argument('feed', type=Path)
    args = ap.parse_args()
    if args.command == 'export':
        checkpoints = [int(x) for x in args.checkpoints.split(',') if x.strip()]
        result = export_scene_feed(args.rpv, args.out, checkpoint_times_ms=checkpoints)
    else:
        result = validate_scene_feed(args.feed)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
