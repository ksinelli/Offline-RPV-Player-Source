#!/usr/bin/env python3
"""Fail-closed, read-only UO 5.0.8.3 movement validation and queue-token trace.

Verifies static machine instructions in one exact original executable. Never
executes or patches client.exe. RPV packet streams do not preserve the runtime
path, player/terrain state, queue occupancy, or return values for this routine.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import struct
from pathlib import Path
from uo5083_animation_clock_audit_v29 import ORIGINAL_MD5, _va, _rel_target

# These landmarks were transcribed from the checksum-verified original executable.
# They deliberately span the caller, validation routine and reconciliation path.
LANDMARKS: dict[str, tuple[int,str]] = {
  'caller_sets_validation_mode_one': (0x507765,'be 01 00 00 00'),
  'caller_passes_mode_as_third_argument': (0x5077c5,'56 8d 44 24 1c 52 50 e8 2f e7 ff ff'),
  'caller_rejects_zero_return': (0x5077d4,'85 c0 0f 84 ff 01 00 00'),
  'validation_starts_reading_queue_count': (0x505f00,'83 ec 10 a1 ec 84 7d 00'),
  'validation_uses_last_queued_heading_if_available': (0x505f22,'8d 0c 80 33 d2 8a 14 8d 6c 84 7d 00'),
  'validation_tests_third_argument': (0x505f2e,'8b 4c 24 1c 53 55 56 85 c9'),
  'simple_direction_comparison_if_mode_zero': (0x505f3e,'8b 4c 24 24 33 c0 5f 8b 31 3b f2'),
  'nonzero_mode_reads_position_state': (0x505f53,'8b 3d 60 7c 7d 00 8b 0d 58 7c 7d 00 8b 1d 5c 7c 7d 00'),
  'nonzero_mode_iterates_20byte_step_records': (0x505f7a,'b9 80 84 7d 00 8b d0 8b 41 04'),
  'nonzero_mode_reads_proposed_heading': (0x505fb5,'8b 4c 24 24 8b 11 f6 c2 01'),
  'validation_selects_even_or_odd_heading_paths': (0x505fc5,'0f 84 7d 01 00 00'),
  'validation_helper_has_world_dependent_fallback': (0x505cd0,'81 ec 14 0c 00 00 b9 88 2c 79 00'),
  'validation_helper_can_return_success': (0x505cf4,'b8 01 00 00 00'),
  'validation_helper_checks_world_state': (0x505d00,'8b 0d 4c c8 81 00 53 55 56 8b 11'),
  'caller_writes_sequence_token_to_new_slot': (0x5077f4,'88 90 82 84 7d 00'),
  'caller_increments_queue_count': (0x507885,'8b 15 ec 84 7d 00 88 86 80 84 7d 00 42 89 15 ec 84 7d 00'),
  'caller_saves_preincrement_sequence_in_edi': (0x5078aa,'a1 e4 84 7d 00 8b f8 40 25 ff 00 00 00'),
  'token_scan_starts_at_slot_plus_two': (0x5078ce,'b8 82 84 7d 00 33 c9 8a 08 3b cf'),
  'token_scan_advances_stride_20': (0x5078db,'46 83 c0 14 3b f2 7c f0'),
  'token_scan_compares_final_search_position': (0x5078e3,'3b f2 75 46'),
  'matching_token_reads_step_directions': (0x507937,'8a 87 80 84 7d 00 8a 8f 81 84 7d 00'),
  'queue_head_comparison_after_match': (0x507971,'3b 35 e8 84 7d 00'),
  'remove_shifts_20byte_entries': (0x5079ab,'b9 05 00 00 00 83 c0 14 4b f3 a5'),
  'remove_decrements_head_and_count': (0x5079b8,'a1 e8 84 7d 00 4a 48'),
  'matched_slot_can_be_flagged': (0x5079d1,'c7 87 84 84 7d 00 01 00 00 00'),
}

EXPECTED_JUMPS = {
  'mode_one_enters_nontrivial_validation': (0x505f3c, 0x505f53),
  'queue_absent_selects_player_heading': (0x505f12, 0x505f22),
  'even_heading_selects_single_direction_path': (0x505fc5, 0x506148),
  'validation_helper_one_nonzero': (0x50601d, 0x506027),
  'validation_helper_two_nonzero': (0x506084, 0x506090),
  'validation_helper_three_zero': (0x5060fe, 0x506114),
  'validation_helper_four_zero': (0x506192, 0x5061a1),
  'failed_validation_exits_caller': (0x5077d6, 0x5079db),
  'token_match_advances_to_reconciliation': (0x5078e5, 0x50792d),
  'token_loop_done_no_entries': (0x5078cc, 0x5078e3),
  'token_match_still_pending_marks_slot': (0x507977, 0x5079d1),
  'token_match_at_head_considers_remove': (0x50797b, 0x507999),
  'count_at_most_one_skips_shift': (0x50799c, 0x5079b8),
}
EXPECTED_CALLS = {
  '97_handler_calls_validation':(0x5077cc, 0x505f00),
  'odd_heading_neighbor_check_first':(0x506013,0x505cd0),
  'odd_heading_neighbor_check_second':(0x50607a,0x505cd0),
  'odd_heading_neighbor_check_third':(0x5060f0,0x505cd0),
  'even_heading_neighbor_check':(0x506188,0x505cd0),
  'neighbor_check_world_helper':(0x505d88,0x505b80),
  'neighbor_check_path_helper':(0x505d95,0x505820),
  'queue_matching_direction_handler':(0x507963,0x500f80),
}


def relative_jump_target(blob: bytes, address: int) -> int | None:
    """Decode short/near Jcc or JMP without third-party disassembly packages."""
    op=_va(blob,address,2)
    if len(op)<2:
        return None
    if op[0]==0x0f and 0x80<=op[1]<=0x8f:
        imm=_va(blob,address+2,4)
        if len(imm)!=4:return None
        return address+6+struct.unpack('<i',imm)[0]
    if 0x70<=op[0]<=0x7f or op[0]==0xeb:
        return address+2+struct.unpack('<b',op[1:2])[0]
    if op[0]==0xe9:
        imm=_va(blob,address+1,4)
        if len(imm)!=4:return None
        return address+5+struct.unpack('<i',imm)[0]
    return None


def audit(blob:bytes)->dict:
    digest=hashlib.md5(blob).hexdigest()
    signatures={name:_va(blob,va,len(bytes.fromhex(sig)))==bytes.fromhex(sig)
       for name,(va,sig) in LANDMARKS.items()}
    jumps={name:{'address':hex(addr),'expected':hex(target),
                  'observed':hex(x) if (x:=relative_jump_target(blob,addr)) is not None else None,
                  'verified':x==target}
         for name,(addr,target) in EXPECTED_JUMPS.items()}
    calls={name:{'address':hex(addr),'expected':hex(target),
                  'observed':hex(x) if (x:=_rel_target(blob,addr,0xe8)) is not None else None,
                  'verified':x==target}
         for name,(addr,target) in EXPECTED_CALLS.items()}
    ok=(digest==ORIGINAL_MD5 and all(signatures.values()) and
        all(x['verified'] for x in jumps.values()) and
        all(x['verified'] for x in calls.values()))
    return {
        'executable_md5':digest,
        'matches_unmodified_5083':digest==ORIGINAL_MD5,
        'validation_and_reconciliation_verified':ok,
        'byte_landmarks':signatures,
        'branch_targets':jumps,
        'call_targets':calls,
        'verified_static_findings' if ok else 'unverified_findings': [
          'The 0x97 forced-step caller supplies argument three as 1, entering the nonzero validation branch.',
          'The validation routine reads the queue count and previous queued facing when present, and reads global position and elevation state.',
          'The validation path handles even and odd direction cases differently; it calls 0x505CD0 at up to four different call sites.',
          'The helper 0x505CD0 uses a world-dependent branch and calls 0x505B80 and 0x505820.',
          'The caller rejects validation result zero, and only the subsequent path writes a 20-byte queue entry.',
          'The post-insertion scan compares the previous sequence token with queue slot token bytes at stride 20.',
          'A token match selects additional conditional logic for slot flagging or removal, dependent on queue head/count and directions.',
        ] if ok else ['The client executable does not match the known original evidence; no conclusions are authorized.'],
        'not_recoverable_from_rpv': [
          'The validation result or modified movement direction for each attempted 0x97 step',
          'Original client world/map geometry state, elevation tests and candidate path results',
          'Queue slot contents and sequence-token scan outcomes at packet playback time',
          'Original client queue head, slot flags, scheduler phases, and eventual animation interruptions',
        ],
        'scope':'Original-client static control-flow verification only; no runtime claims or video changes.',
    }


def main(argv=None)->int:
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('client_exe',type=Path)
    ap.add_argument('--out',type=Path)
    args=ap.parse_args(argv)
    result=audit(args.client_exe.read_bytes())
    message=json.dumps(result,indent=2)+'\n'
    if args.out:
        args.out.parent.mkdir(parents=True,exist_ok=True)
        args.out.write_text(message,encoding='utf-8')
    print(message)
    return 0 if result['validation_and_reconciliation_verified'] else 2

if __name__=='__main__':raise SystemExit(main())
