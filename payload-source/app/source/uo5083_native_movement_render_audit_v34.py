#!/usr/bin/env python3
"""Fail-closed audit of the original 5.0.8.3 movement queue -> screen-offset chain.

Only reads supplied executable bytes. Does not execute or distribute the client.
Verified program structure is NOT a calibrated timeline for an RPV export.
"""
from __future__ import annotations
import argparse, hashlib, json, struct
from pathlib import Path
from uo5083_animation_clock_audit_v29 import ORIGINAL_MD5, _va, _rel_target, _u32

# Virtual addresses / exact machine code from the MD5-verified, unmodified PE.
# Small signatures are joined by full executable checksum, instruction-to-call
# verification, and two independent consumers of the same screen-offset fields.
LANDMARKS = {
    'queue_max_four_entries': (0x507779, '83 f8 04'),
    'entry_slot_stride_20_bytes': (0x5077e8, '8d 04 89 8d 34 89 c1 e0 02 c1 e6 02'),
    'slot_sequence_id_write': (0x5077f4, '88 90 82 84 7d 00'),
    'queue_slot_timestamp_timer_call': (0x50783f, 'ff 15 a4 b2 89 00'),
    'queue_slot_timestamp_write': (0x507849, '89 86 8c 84 7d 00'),
    'queue_slot_count_increment': (0x507891, '42 89 15 ec 84 7d 00'),
    'conditional_run_flag_from_client_queue_state': (0x507898, '8d 0c 92 38 1c 8d 74 84 7d 00 74 06 0c 80'),
    'consumer_queue_count_read': (0x5067c3, 'a1 ec 84 7d 00'),
    'consumer_moves_queue_progress_forward': (0x50684b, '41 89 54 24 14'),
    'consumer_progress_write': (0x506856, '89 0d e0 84 7d 00'),
    'consumer_player_direction_write': (0x5069e3, '88 59 72'),
    'consumer_tile_x_increment': (0x506a08, '66 01 50 24'),
    'consumer_tile_y_increment': (0x506a19, '66 01 48 26'),
    'consumer_uses_step_offset_calculator': (0x506b08, 'e8 43 fa ff ff'),
    'offset_calculator_direction_branch': (0x506550, '8b 44 24 04 56 83 f8 07'),
    'offset_calculator_divides_by_progress_count': (0x506578, 'f7 fe'),
    'offset_calculator_writes_component_a': (0x50657a, 'a3 24 2a 78 00'),
    'offset_calculator_writes_component_b': (0x50658f, 'a3 20 2a 78 00'),
    'player_renderer_reads_component_a': (0x5212be, '8b 1d 24 2a 78 00'),
    'player_renderer_reads_component_b': (0x5212eb, '8b 0d 20 2a 78 00'),
    'other_renderer_reads_component_a': (0x40cbab, '8b 3d 24 2a 78 00'),
    'other_renderer_reads_component_b': (0x40cbda, '8b 0d 20 2a 78 00'),
    'queue_uses_timestamp_delta': (0x506c48, 'ff 15 a4 b2 89 00 2b 87 8c 84 7d 00'),
}

EXPECTED_DIRECT_CALLS = {
    'queue_consumer_to_offset_calculator': (0x506b08, 0x506550),
    'forced_step_decoder_to_wrapper': (0x42e452, 0x507730),
    'forced_step_wrapper_to_queue': (0x50773a, 0x507750),
}

EXPECTED_QUEUE_MAX = 4
EXPECTED_ENTRY_STRIDE = 20
OFFSET_COMPONENTS = (0x782a24, 0x782a20)

def audit(blob: bytes) -> dict:
    digest = hashlib.md5(blob).hexdigest()
    original = digest == ORIGINAL_MD5
    signatures = {
        name: _va(blob, address, len(bytes.fromhex(hexbytes))) == bytes.fromhex(hexbytes)
        for name, (address, hexbytes) in LANDMARKS.items()
    }
    call_targets = {}
    for name, (site, dest) in EXPECTED_DIRECT_CALLS.items():
        actual = _rel_target(blob, site, 0xe8)
        call_targets[name] = {'source_va':hex(site), 'actual_va':hex(actual) if actual is not None else None,
                              'expected_va':hex(dest), 'verified':actual==dest}
    try:
        # Jump table for 8 face directions. Included to prevent assuming this
        # calculator has just one x/y direction formula.
        directions = [_u32(blob, 0x506690 + 4*i) for i in range(8)]
    except ValueError:
        directions = []
    expected_directions = {0x506565, 0x506595, 0x5065a4, 0x5065c3,
                           0x5065e8, 0x506618, 0x506641, 0x506664}
    jump_ok = len(directions)==8 and set(directions)==expected_directions
    good = original and all(signatures.values()) and all(v['verified'] for v in call_targets.values()) and jump_ok
    return {
        'original_client_md5':digest,'matches_original_5083':original,
        'landmark_matches':signatures,'call_targets':call_targets,
        'direction_offset_dispatch':{'entries':[hex(v) for v in directions], 'verified_eight_direction_table':jump_ok},
        'verified_original_native_movement_chain':good,
        'verified_structure' if good else 'structure_unverified':{
            'queue_step_slots':EXPECTED_QUEUE_MAX if good else None,
            'slot_stride_bytes':EXPECTED_ENTRY_STRIDE if good else None,
            'queue_stores_per_step_timestamp':good,
            'queue_run_flag_can_depend_on_client_state':good,
            'consumer_advances_player_world_tile_coordinates':good,
            'consumer_computes_direction_dependent_screen_offsets':good,
            'screen_offset_component_addresses':[hex(n) for n in OFFSET_COMPONENTS] if good else None,
            'screen_offsets_used_by_rendering_code':good,
        },
        'unresolved':[
            'How source-client queue state maps to each recorded 0x97 forced step',
            'Exact elapsed-time mapping into queue progress and animation frame selection',
            'Original time epoch, update scheduling jitter, camera and sprite render phase',
            'Complete behavior of every other mobile during walking and running',
            'Whether source packet recordings preserve every client-side step-queue update',
        ],
        'policy':'Read-only static analysis; byte validation is strict. No client binary or game assets are redistributed.',
    }


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('client_exe',type=Path)
    ap.add_argument('--out',type=Path)
    args=ap.parse_args(argv)
    result=audit(args.client_exe.read_bytes())
    output=json.dumps(result,indent=2)+'\n'
    if args.out:
        args.out.parent.mkdir(parents=True,exist_ok=True)
        args.out.write_text(output,encoding='utf-8')
    print(output)
    return 0 if result['verified_original_native_movement_chain'] else 2

if __name__=='__main__':
    raise SystemExit(main())
