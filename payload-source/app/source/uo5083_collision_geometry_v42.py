#!/usr/bin/env python3
"""Read-only UO 5.0.8.3 movement geometry dependency and collision-candidate audit.

Only two verified, deterministic primitives are emulated: the client's 64x64
spatial-bucket index and comparison of 12-byte height candidates.  This is
NOT a passable-tile test: the client uses live object tables, virtual methods,
player properties, flags and world resources that RPVs don't capture fully.
No native movement or video-rendering code is changed by this module.
"""
from __future__ import annotations
import argparse
from functools import cmp_to_key
import hashlib
import json
import struct
from pathlib import Path
from uo5083_animation_clock_audit_v29 import ORIGINAL_MD5, _va, _rel_target
from uo5083_step_validation_v41 import relative_jump_target

RECORD_STRIDE = 12
BUCKET_GRID = 64
BUCKET_COUNT = BUCKET_GRID * BUCKET_GRID
LIVE_BUCKET_TABLE_VA = 0x5FCE20

# Independent instruction bytes verified against the original unmodified PE.
LANDMARKS = {
    'neighbor_probe_has_special_early_return':(0x505cd0,'81 ec 14 0c 00 00 b9 88 2c 79 00'),
    'neighbor_probe_special_result_check':(0x505ce0,'84 c0 74 1c'),
    'neighbor_probe_special_branch_writes_output':(0x505cf2,'89 08 b8 01 00 00 00'),
    'neighbor_probe_reads_live_player_pointer':(0x505d00,'8b 0d 4c c8 81 00 53 55 56 8b 11'),
    'neighbor_probe_uses_virtual_player_method':(0x505d0e,'ff 92 bc 00 00 00'),
    'neighbor_probe_checks_player_body':(0x505d50,'66 81 79 38 db 03'),
    'neighbor_probe_builds_candidate_array':(0x505d79,'56 52 53 57 8d 44 24 2c'),
    'sort_passes_original_comparator_address':(0x505d9c,'68 20 57 50 00 6a 0c'),
    'sort_uses_count_and_base':(0x505da3,'8d 44 24 58 56 50'),
    'appends_extra_candidate_record':(0x505dbe,'66 c7 00 01 00 66 89 48 02'),
    'candidate_scan_uses_12byte_stride':(0x505e1f,'8d 6c 24 24 83 ed 0c'),
    'candidate_scan_tests_flag_bit0':(0x505e26,'f6 45 0c 01'),
    'candidate_scan_uses_height_threshold_16':(0x505e38,'83 f8 10'),
    'candidate_scan_tests_flag_bits_1_2':(0x505e4a,'f6 c2 06'),
    'candidate_scan_second_height_difference_16':(0x505e60,'83 fb 10'),
    'candidate_scan_reads_height_output':(0x505e94,'8b 94 24 38 0c 00 00'),
    'candidate_scan_tests_sentinel_minus_128':(0x505ee8,'83 fa 80 5b 0f 95 c0'),
    'adjacent_tile_looks_up_directional_deltas':(0x505ba5,'83 f0 04 c1 e0 02'),
    'adjacent_tile_reads_x_direction_table':(0x505bad,'8b 98 b8 06 5f 00'),
    'adjacent_tile_reads_y_direction_table':(0x505bb3,'8b a8 90 06 5f 00'),
    'tile_candidates_read_world_flags':(0x5058ae,'8b 15 bc c8 81 00'),
    'tile_candidates_bound_to_256_objects':(0x505851,'81 fb 00 01 00 00'),
    'tile_candidates_store_twelve_byte_records':(0x50590c,'89 54 24 10 66 89 48 04'),
    'tile_candidates_advance_live_link':(0x505a67,'8b 76 1c'),
    'tile_candidates_check_auxiliary_client_state':(0x505a76,'a0 2c c2 81 00'),
    'spatial_lookup_masks_both_coordinates':(0x40fd90,'8b 44 24 08 8b 4c 24 04 83 e0 3f 83 e1 3f'),
    'spatial_lookup_strides_64_by_y':(0x40fd9e,'c1 e0 06 03 c1'),
    'spatial_lookup_reads_live_bucket_table':(0x40fda5,'8b 34 85 20 ce 5f 00'),
    'spatial_lookup_follows_live_links':(0x40fdb5,'8b 46 18'),
    'candidate_comparator_primary_16bit_key':(0x505729,'66 8b 42 02 66 8b 4e 02 66 3b c1'),
    'candidate_comparator_secondary_signed_key':(0x505736,'0f bf 42 06 0f bf 4e 06 2b c1'),
    'candidate_comparator_signed_primary_difference':(0x505742,'0f bf d1 0f bf c0 2b c2'),
}
EXPECTED_CALLS = {
    'probe_early_state_test':(0x505cdb,0x4ea500),
    'probe_player_state_method':(0x505d25,0x5155d0),
    'probe_adjacent_tile':(0x505d88,0x505b80),
    'probe_current_tile':(0x505d95,0x505820),
    'candidate_ordering_sort_function':(0x505da9,0x553733),
    'tile_lookup_live_object_bucket':(0x505837,0x40fd90),
    'adjacent_tile_uses_same_candidate_gatherer':(0x505bea,0x505820),
}
EXPECTED_JUMPS = {
    'probe_fallback_to_general_collision':(0x505ce2,0x505d00),
    'player_world_method_fallback':(0x505d16,0x505d1f),
    'empty_or_no_special_player_state':(0x505d2c,0x505d4a),
    'candidate_list_empty_skips_scan':(0x505e19,0x505eda),
    'candidate_flag_missing_skips_height_check':(0x505e2a,0x505ecc),
    'first_height_test_short_circuits':(0x505e3b,0x505eb4),
    'second_height_test_short_circuits':(0x505e63,0x505ea1),
    'candidate_height_loss_check':(0x505e92,0x505ea1),
    'spatial_lookup_missing_bucket':(0x40fdae,0x40fdb5),
}

ASSET_FILES = ('map0.mul','statics0.mul','staidx0.mul','tiledata.mul')


def bucket_index(x: int, y: int) -> int:
    """Exact 0x40FD90 hash bucket index: ((y & 63) << 6) | (x & 63).

    Not a UO map block index or a world-tile lookup. This indexes the original
    client's *live 4096-pointer object table* at address 0x5FCE20.
    """
    if type(x) is not int or type(y) is not int:
        raise TypeError('signed integer tile coordinates required')
    return ((y & 63) << 6) | (x & 63)


def candidate_compare(left: bytes, right: bytes) -> int:
    """Comparator at 0x505720: signed WORD(+2), then signed WORD(+6).

    The operands are 12-byte client candidate structs. Exactly equal sort
    keys have no historically established stable order (client calls CRT sort).
    """
    if not isinstance(left, bytes) or not isinstance(right, bytes):
        raise TypeError('expected immutable candidate record bytes')
    if len(left) != RECORD_STRIDE or len(right) != RECORD_STRIDE:
        raise ValueError('candidate record must be exactly 12 bytes')
    la,ra=struct.unpack_from('<h',left,2)[0],struct.unpack_from('<h',right,2)[0]
    if la != ra:
        return la-ra
    lb,rb=struct.unpack_from('<h',left,6)[0],struct.unpack_from('<h',right,6)[0]
    return lb-rb


def sort_candidates(records: list[bytes] | tuple[bytes,...]) -> list[bytes]:
    """Order by the original comparator; does NOT claim CRT equal-key ordering."""
    if not isinstance(records,(tuple,list)):
        raise TypeError('expected list or tuple of candidate records')
    for record in records:
        if not isinstance(record,bytes) or len(record)!=RECORD_STRIDE:
            raise ValueError('each candidate must be 12 bytes')
    return sorted(records,key=cmp_to_key(candidate_compare))


def asset_inventory(root:Path | None)->dict:
    if root is None:
        return {'status':'not supplied','files':{},'has_all_named_legacy_files':None,
                'note':'Neither resource presence nor historical provenance can be inferred.'}
    root=Path(root)
    files={name:{'present':(root/name).is_file(),
                 'bytes':(root/name).stat().st_size if (root/name).is_file() else None}
           for name in ASSET_FILES}
    later_uop=root/'map0LegacyMUL.uop'
    return {'status':'checked','root':str(root),'files':files,
            'has_all_named_legacy_files':all(f['present'] for f in files.values()),
            'later_format_map_uop_present':later_uop.is_file(),
            'later_format_map_uop_bytes':later_uop.stat().st_size if later_uop.is_file() else None,
            'note':'Presence alone does not prove authentic resource versions or reconstruct original live-client object state. A map0LegacyMUL.uop is not a drop-in substitute for map0.mul in the 5.0.8.3 client.'}


def audit(blob:bytes,assets_root:Path | None=None)->dict:
    digest=hashlib.md5(blob).hexdigest()
    landmark_results={name:_va(blob,addr,len(bytes.fromhex(hexbytes)))==bytes.fromhex(hexbytes)
                      for name,(addr,hexbytes) in LANDMARKS.items()}
    calls={name:{'address':hex(addr),'expected':hex(dest),
                 'observed':hex(got) if (got:=_rel_target(blob,addr,0xe8)) is not None else None,
                 'verified':got==dest}
           for name,(addr,dest) in EXPECTED_CALLS.items()}
    branches={name:{'address':hex(addr),'expected':hex(dest),
                    'observed':hex(got) if (got:=relative_jump_target(blob,addr)) is not None else None,
                    'verified':got==dest}
              for name,(addr,dest) in EXPECTED_JUMPS.items()}
    verified=(digest==ORIGINAL_MD5 and all(landmark_results.values()) and
              all(x['verified'] for x in calls.values()) and
              all(x['verified'] for x in branches.values()))
    return {
        'exe_md5':digest,
        'original_exe_md5_verified':digest==ORIGINAL_MD5,
        'collision_and_world_dependency_chain_verified':verified,
        'verified_landmarks':landmark_results,
        'call_targets':calls,
        'branch_targets':branches,
        'verified_primitives' if verified else 'not_verified_primitives':{
            'spatial_bucket_index':'((y & 63) << 6) | (x & 63)' if verified else None,
            'spatial_bucket_table_address':hex(LIVE_BUCKET_TABLE_VA) if verified else None,
            'candidate_record_bytes':RECORD_STRIDE if verified else None,
            'candidate_sort_keys':'signed int16 at +2, then signed int16 at +6' if verified else None,
            'candidate_sort_function':hex(0x553733) if verified else None,
            'tile_candidate_scan_cap':256 if verified else None,
            'sentinel_for_no_acceptable_height':-128 if verified else None,
        },
        'necessary_runtime_dependencies':[
            'Player object pointer, player state, world flags, and relevant virtual-method return values.',
            'Live 4096-bucket spatial object index and linked object records, not just terrain bytes.',
            'Nearby static/dynamic candidate objects and their heights, collision flags, and special-case filters.',
            'Current and projected queued player position and elevation and the original selected movement heading.',
            'Client-side state switches that bypass or alter collision probing.',
        ],
        'original_client_resource_names_present_in_executable':{name:(name.encode('ascii')+b'\0') in blob for name in ASSET_FILES},
        'asset_inventory':asset_inventory(assets_root),
        'cannot_conclude_from_static_exe_or_rpv':[
            'Whether a particular 0x97 packet was accepted in the original 2010 session.',
            'The original 2010 client object-table contents and virtual method results at the moment of a given packet.',
            'Exact original walking sprite phase and movement tick time.',
            'A world/map file by itself is sufficient to reproduce collision helper outcomes.',
        ],
        'scope':'Read-only original-client evidence and isolated deterministic primitives; no video renderer change.',
    }


def main(argv=None)->int:
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('original_client_exe',type=Path)
    p.add_argument('--assets',type=Path,help='Optional original game resource folder (presence audit only)')
    p.add_argument('--out',type=Path)
    args=p.parse_args(argv)
    result=audit(args.original_client_exe.read_bytes(),args.assets)
    message=json.dumps(result,indent=2)+'\n'
    if args.out:
        args.out.parent.mkdir(parents=True,exist_ok=True)
        args.out.write_text(message,encoding='utf-8')
    print(message)
    return 0 if result['collision_and_world_dependency_chain_verified'] else 2

if __name__=='__main__':raise SystemExit(main())
