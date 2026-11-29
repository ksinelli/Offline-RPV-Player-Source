#!/usr/bin/env python3
"""Fail-closed, read-only UO 5.0.8.3 forced-step queue admission audit.

This verifies a specific historical executable's 0x97->0x507750 code path.
It does NOT infer which 0x97 packets passed runtime guards in an RPV replay.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
from uo5083_animation_clock_audit_v29 import ORIGINAL_MD5, _va, _rel_target
from uo5083_interruption_guards_v39 import jump_target

# Literal bytes from the provided, checksum-verified client executable.
# Check every input and destination; never infer semantics from a modified EXE.
LANDMARKS = {
    'queue_entry': (0x507750,'83 ec 08 53 56 57 e8 c5 f7 f0 ff'),
    'early_exit_state_value_one': (0x507760,'a1 d8 84 7d 00 be 01 00 00 00 3b c6'),
    'reads_queue_count_checks_four': (0x507772,'a1 ec 84 7d 00 33 db 83 f8 04'),
    'full_queue_optional_side_effect': (0x50777e,'39 1d 04 85 7d 00'),
    'full_queue_resets_head_and_count': (0x5077a3,'89 35 d8 84 7d 00 89 1d e8 84 7d 00 89 1d ec 84 7d 00'),
    'input_object_guard': (0x5077b5,'39 1d 0c c2 81 00'),
    'preinsert_validation_call': (0x5077cc,'e8 2f e7 ff ff'),
    'preinsert_validation_return_check': (0x5077d4,'85 c0'),
    'writes_queue_entry_at_stride_20': (0x5077dc,'8b 0d ec 84 7d 00 8a 15 e4 84 7d 00 8d 04 89 8d 34 89 c1 e0 02 c1 e6 02'),
    'writes_step_byte': (0x5077f4,'88 90 82 84 7d 00'),
    'records_clock_in_slot': (0x50783f,'ff 15 a4 b2 89 00 8b 4c 24 10 89 86 8c 84 7d 00'),
    'increments_queue_count_after_insertion': (0x507885,'8b 15 ec 84 7d 00 88 86 80 84 7d 00 42 89 15 ec 84 7d 00'),
    'postinsertion_duplicate_scan': (0x5078ce,'b8 82 84 7d 00 33 c9 8a 08 3b cf 74 08 46 83 c0 14'),
    'postinsertion_flush': (0x507910,'5f 89 1d e8 84 7d 00 89 1d ec 84 7d 00'),
    'postinsertion_remove_slot': (0x5079b8,'a1 e8 84 7d 00 4a 48 5f 5e 89 15 ec 84 7d 00'),
    'postinsertion_slot_flag': (0x5079d1,'c7 87 84 84 7d 00 01 00 00 00'),
    'consumer_reads_queue_head_count': (0x5066f6,'8b 3d ec 84 7d 00 8b 15 e8 84 7d 00'),
    'consumer_skips_when_head_at_count': (0x5067cd,'3b d0'),
}
EXPECTED_BRANCHES = {
    'state_one_exits': (0x50776c,0x5079db),
    'not_four_skips_full_reset': (0x50777c,0x5077b5),
    'input_object_missing_exits': (0x5077bb,0x5079db),
    'preinsert_validation_failed_exits': (0x5077d6,0x5079db),
    'duplicate_scan_result_branch': (0x5078e5,0x50792d),
    'consumer_empty_queue_exits': (0x5067cf,0x506bcc),
}
EXPECTED_CALLS = {
    'packet_decoder_to_wrapper':(0x42e452,0x507730),
    'wrapper_to_queue_entry':(0x50773a,0x507750),
    'queue_preinsert_validation':(0x5077cc,0x505f00),
}


def audit(blob: bytes) -> dict:
    md5=hashlib.md5(blob).hexdigest()
    signatures={name:_va(blob,addr,len(bytes.fromhex(hexbytes)))==bytes.fromhex(hexbytes)
                for name,(addr,hexbytes) in LANDMARKS.items()}
    branches={name:{'address':f'0x{a:X}','expected':f'0x{b:X}',
                    'observed':f'0x{x:X}' if (x:=jump_target(blob,a)) is not None else None,
                    'verified':x==b} for name,(a,b) in EXPECTED_BRANCHES.items()}
    calls={name:{'address':f'0x{a:X}','expected':f'0x{b:X}',
                 'observed':f'0x{x:X}' if (x:=_rel_target(blob,a,0xe8)) is not None else None,
                 'verified':x==b} for name,(a,b) in EXPECTED_CALLS.items()}
    ok=md5==ORIGINAL_MD5 and all(signatures.values()) and all(x['verified'] for x in branches.values()) and all(x['verified'] for x in calls.values())
    return {'executable_md5':md5,'matches_unmodified_client':md5==ORIGINAL_MD5,
            'queue_admission_path_verified':ok,'landmark_bytes_match':signatures,
            'branch_targets':branches,'call_targets':calls,
            'verified_findings' if ok else 'findings_not_verified':[
                'The 0x97 packet path calls the movement queue entry through its wrapper.',
                'When the tested client-side state equals 1, queue entry returns immediately.',
                'When queue count equals 4, this path resets the queue head and count before proceeding to later guards.',
                'A missing client-side input object or failed validation call returns before insertion.',
                'The queue uses 20-byte per-step slots and increments its entry count on the insertion path.',
                'Post-insertion logic can flush or remove entries, so reaching insertion is not proof of eventual consumption.',
                'The consumer checks queue head against queue count before attempting animation cleanup.',
            ] if ok else ['No conclusion should be drawn from a mismatched executable.'],
            'still_unknown_for_rpv':['Original client-side early-exit state, queue count/head at each packet',
                                     'Pre-insertion validation results', 'Post-insertion branch outcomes',
                                     'Which steps are consumed and when', 'Original scheduler timing and sprite-frame phase']}


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('client_exe',type=Path);ap.add_argument('--out',type=Path)
    args=ap.parse_args(argv)
    result=audit(args.client_exe.read_bytes())
    payload=json.dumps(result,indent=2)+'\n'
    if args.out:
        args.out.parent.mkdir(parents=True,exist_ok=True);args.out.write_text(payload,encoding='utf-8')
    print(payload)
    return 0 if result['queue_admission_path_verified'] else 2

if __name__=='__main__':raise SystemExit(main())
