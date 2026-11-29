#!/usr/bin/env python3
"""Create bounded, checksum-validated, *offline* ClassicUO bootstrap snapshots.

These snapshots are deterministic derivatives of the v0.56 normalized replay
model, NOT a claim that this Python model knows historical client-local UI,
original movement scheduler phase, or a unique original client version.

They are meant for a future main-thread World adapter in a ClassicUO fork.
No sockets or graphics are opened by this script.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from rpv_classicuo_scene_v56 import SCHEMA, SceneProjection, validate_scene_feed
from rpv_classicuo_feed_v55 import encode_line, MAX_JSON_LINE

BOOTSTRAP_SCHEMA = 'offline-rpv-classicuo-bootstrap/1'
VALID_MAPS = set(range(6))


def snapshot_from_feed(feed_path: Path, time_ms: int, *, map_index: int | None = None,
                       validate: bool = True) -> dict[str, Any]:
    """Replay exact normalized deltas through t, including equal-timestamp deltas.

    Full-feed integrity validation is required by default. The optional
    validate=False is reserved for tests with known-good fixtures.
    """
    if type(time_ms) is not int or time_ms < 0:
        raise ValueError('Timestamp must be a nonnegative integer millisecond')
    if map_index is not None and (type(map_index) is not int or map_index not in VALID_MAPS):
        raise ValueError('Map index must be 0..5 or unknown (None)')
    feed_path = Path(feed_path)
    if validate:
        validate_scene_feed(feed_path)

    manifest: dict[str, Any] | None = None
    scene: SceneProjection | None = None
    with feed_path.open('rb') as f:
        for num, line in enumerate(f, 1):
            if len(line) > MAX_JSON_LINE:
                raise ValueError(f'Oversize scene line {num}')
            record = json.loads(line)
            kind = record.get('kind')
            if kind == 'manifest':
                if manifest is not None or record.get('schema') != SCHEMA:
                    raise ValueError('Unsupported or duplicate scene schema')
                if record.get('server_connection_required') is not False:
                    raise ValueError('Only strictly offline feed is accepted')
                manifest = record
                if time_ms > manifest['duration_ms']:
                    raise ValueError('Requested timestamp exceeds recording duration')
            elif kind == 'snapshot':
                if scene is not None or manifest is None:
                    raise ValueError('Bad snapshot order')
                scene = SceneProjection(record['world'])
            elif kind == 'delta':
                if scene is None:
                    raise ValueError('Delta before snapshot')
                if record['time_ms'] > time_ms:
                    break
                scene.apply(record)
            elif kind == 'checkpoint':
                continue  # optional future seek hint; NOT replayed as extra packets
            elif kind == 'end':
                break
            else:
                raise ValueError(f'Unknown record kind {kind}')

    if manifest is None or scene is None:
        raise ValueError('No playable manifest/snapshot')
    world = scene.snapshot(time_ms=time_ms)
    # Python JSON canonicalization shared with v0.56, independent of JSONL whitespace.
    world_digest = hashlib.sha256(encode_line(world)).hexdigest()
    return {
        'kind': 'offline-world-bootstrap',
        'schema': BOOTSTRAP_SCHEMA,
        'recording_sha256': manifest['recording_sha256'],
        'source_scene_schema': manifest['schema'],
        'source_protocol_profile': manifest['uo_client_protocol_profile'],
        'server_connection_required': False,
        'map_index': map_index,
        'time_ms': time_ms,
        'packet_index': world['packet_index'],
        'world_sha256': world_digest,
        'world': world,
        'limitations': [
            'Historical client protocol version is not established from the recording',
            'Original client-side animation phase and UI gump positions are not recorded',
            'Map index is an explicit display choice, not proven from the replay feed',
            'The scene derives from an experimental Python packet interpretation',
        ],
    }


def validate_bootstrap(bootstrap: dict[str, Any]) -> None:
    if bootstrap.get('schema') != BOOTSTRAP_SCHEMA or bootstrap.get('kind') != 'offline-world-bootstrap':
        raise ValueError('Bad bootstrap schema')
    if bootstrap.get('server_connection_required') is not False:
        raise ValueError('Unexpected network requirement')
    mi = bootstrap.get('map_index')
    if mi is not None and (type(mi) is not int or mi not in VALID_MAPS):
        raise ValueError('Invalid display map')
    world = bootstrap['world']
    if bootstrap['time_ms'] != world['time_ms'] or bootstrap['packet_index'] != world['packet_index']:
        raise ValueError('Bootstrap timeline differs from world')
    digest = hashlib.sha256(encode_line(world)).hexdigest()
    if bootstrap['world_sha256'] != digest:
        raise ValueError('World data digest mismatch')
    if len(bootstrap['recording_sha256']) != 64 or not all(c in '0123456789abcdef' for c in bootstrap['recording_sha256']):
        raise ValueError('Invalid recording digest')
    serial = world['player_serial']
    if type(serial) is not int or not 0 < serial <= 0xFFFFFFFF:
        raise ValueError('Invalid player serial')
    mobs, items = world['mobiles'], world['items']
    if len(mobs) > 300000 or len(items) > 500000:
        raise ValueError('Scene size too large')
    ms, its = set(), set()
    for m in mobs:
        s = m['serial']
        if type(s) is not int or not 0 < s <= 0xFFFFFFFF or s in ms:
            raise ValueError('Invalid/duplicate mobile serial')
        ms.add(s)
        for dim, lo, hi in [('x', 0, 65535), ('y', 0, 65535), ('z', -128, 127), ('body', 0, 65535), ('hue', 0, 65535), ('direction', 0, 255), ('flags', 0, 255), ('notoriety', 0, 255), ('hits', 0, 65535), ('hits_max', 0, 65535)]:
            if dim not in m:
                raise ValueError(f'Mobile {s} is missing {dim}')
            v = m[dim]
            if type(v) is not int or not lo <= v <= hi:
                raise ValueError(f'Mobile {s} has invalid {dim}')
    for it in items:
        s = it['serial']
        if type(s) is not int or not 0 < s <= 0xFFFFFFFF or s in its or s in ms:
            raise ValueError('Invalid/duplicate item serial')
        its.add(s)
        for dim, lo, hi in [('x', 0, 65535), ('y', 0, 65535), ('z', -128, 127), ('art', 0, 65535), ('hue', 0, 65535), ('amount', 0, 65535), ('direction', 0, 255), ('flags', 0, 255), ('layer', 0, 255), ('parent', 0, 4294967295)]:
            if dim not in it:
                raise ValueError(f'Item {s} is missing {dim}')
            v = it[dim]
            if type(v) is not int or not lo <= v <= hi:
                raise ValueError(f'Item {s} has invalid {dim}')
    if serial not in ms:
        raise ValueError('Player mobile missing from snapshot')


def export_bootstrap(feed_path: Path, out_path: Path, time_ms: int, *, map_index: int | None) -> dict:
    doc = snapshot_from_feed(feed_path, time_ms, map_index=map_index)
    validate_bootstrap(doc)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(encode_line(doc))
    return {
        'time_ms': time_ms,
        'packet_index': doc['packet_index'],
        'player_serial': doc['world']['player_serial'],
        'mobiles': len(doc['world']['mobiles']),
        'items': len(doc['world']['items']),
        'ground_items': sum(it.get('parent', 0) == 0 for it in doc['world']['items']),
        'worn_or_contained_items': sum(it.get('parent', 0) != 0 for it in doc['world']['items']),
        'world_sha256': doc['world_sha256'],
        'bytes': out_path.stat().st_size,
        'map_index': map_index,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('feed', type=Path)
    parser.add_argument('--time-ms', type=int, default=6000)
    parser.add_argument('--map-index', type=int, default=None,
                        help='Explicit visualization assumption, e.g. 0 for Felucca; not inferred')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    result = export_bootstrap(args.feed, args.out, args.time_ms, map_index=args.map_index)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
