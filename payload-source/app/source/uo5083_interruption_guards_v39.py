#!/usr/bin/env python3
"""Read-only original-client audit of guards preceding animation cleanup.

This verifies short branches and their destinations in the *exact* historical
client PE. It does not infer runtime global/queue state from an RPV recording.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import struct
from pathlib import Path
from uo5083_animation_clock_audit_v29 import ORIGINAL_MD5, _va, _rel_target

LANDMARKS = {
    'consumer_player_present_guard': (0x5066d3, '3b ce 0f 84 f1 04 00 00'),
    'consumer_global_block_guard': (0x5066db, '39 35 40 2a 79 00 0f 85 e5 04 00 00'),
    'consumer_queue_head_lt_count': (0x5067c3, 'a1 ec 84 7d 00 66 89 7c 24 1e 3b d0 0f 8d f7 03 00 00'),
    'consumer_optional_slot_validity_guard': (0x5067d5, '39 35 d4 84 7d 00 74 10 8d 14 92 39 34 95 84 84 7d 00'),
    'consumer_invalid_slot_branch': (0x5067e7, '0f 84 df 03 00 00'),
    'consumer_cleanup_call': (0x5067ee, 'e8 ad ed 00 00'),
    'mobile_update_guard_a': (0x41efa1, 'ff 50 24 85 c0 74 20'),
    'mobile_update_guard_b': (0x41f546, 'ff 52 24 85 c0 74 20'),
    'cleanup_requires_active_state': (0x5155a0, '8b 81 d0 01 00 00 85 c0 74 16'),
    'cleanup_clears_active_state': (0x5155ad, 'c7 81 d0 01 00 00 00 00 00 00'),
    'cleanup_calls_teardown': (0x5155b7, 'e8 34 aa ef ff'),
}

# All jump destinations have been checked against the linearized disassembly.
# Opcode 0F 84 / 0F 85 -> near rel32; 74/75 -> short rel8.
EXPECTED_JUMPS = {
    'missing_player_returns': (0x5066d5, 0x506bcc),
    'global_block_returns': (0x5066e1, 0x506bcc),
    'empty_queue_returns': (0x5067cf, 0x506bcc),
    'global_slot_guard_disabled_proceeds': (0x5067db, 0x5067ed),
    'invalid_slot_returns': (0x5067e7, 0x506bcc),
    'mobile_guard_a_skips_cleanup': (0x41efa6, 0x41efc8),
    'mobile_guard_b_skips_cleanup': (0x41f54b, 0x41f56d),
    'inactive_animation_skips_cleanup': (0x5155a8, 0x5155c0),
}
EXPECTED_CALLS={
    'queued_consumer_to_cleanup':(0x5067ee,0x5155a0),
    'mobile_update_a_to_cleanup':(0x41efaa,0x5155a0),
    'mobile_update_b_to_cleanup':(0x41f54f,0x5155a0),
    'cleanup_to_teardown':(0x5155b7,0x40fff0),
}

def jump_target(blob:bytes,va:int)->int|None:
    try:
        two=_va(blob,va,2)
        if two in (bytes.fromhex('0f84'),bytes.fromhex('0f85'),bytes.fromhex('0f8d')):
            disp=struct.unpack('<i',_va(blob,va+2,4))[0]
            return va+6+disp
        one=two[0]
        if one in (0x74,0x75,0x7d,0x7c):
            disp=struct.unpack('<b',two[1:])[0]
            return va+2+disp
    except (ValueError,IndexError,struct.error):
        pass
    return None

def audit(binary:bytes)->dict:
    md5=hashlib.md5(binary).hexdigest()
    landmark_matches={name: _va(binary,va,len(bytes.fromhex(sig)))==bytes.fromhex(sig)
                     for name,(va,sig) in LANDMARKS.items()}
    jumps={name:{'source':hex(src),'expected':hex(expected),'observed':hex(x) if (x:=jump_target(binary,src)) is not None else None,
                 'verified':x==expected}
           for name,(src,expected) in EXPECTED_JUMPS.items()}
    calls={name:{'source':hex(src),'expected':hex(expected),'observed':hex(x) if (x:=_rel_target(binary,src,0xe8)) is not None else None,
                 'verified':x==expected}
           for name,(src,expected) in EXPECTED_CALLS.items()}
    ok=(md5==ORIGINAL_MD5 and all(landmark_matches.values())
        and all(x['verified'] for x in jumps.values()) and all(x['verified'] for x in calls.values()))
    return {
        'md5':md5,'matching_unmodified_uo_5083':md5==ORIGINAL_MD5,
        'guard_graph_verified':ok,
        'signature_matches':landmark_matches,'jump_destinations':jumps,'call_destinations':calls,
        'verified_meaning_if_passed':[
            'The queued-step consumer skips its cleanup call if player is unavailable, a global block is set, or queue head is at/past count.',
            'A further optional queue-slot check can also skip the cleanup call.',
            'The animation cleanup routine only clears an active animation and invokes teardown when mobile+0x1D0 is nonzero.',
            'The two examined mobile-update paths each test a virtual method result before invoking animation cleanup.',
        ] if ok else [],
        'not_in_rpv':['Client global blocking flag','Queue head and slot-validity state at time of consumption',
                      'Result of mobile virtual method at each movement update','Animation active-state flag and OS scheduling phase'],
        'scope':'Static call/branch verification, not a runtime queue reconstruction.',
    }

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('client_exe',type=Path)
    p.add_argument('--out',type=Path)
    args=p.parse_args(argv)
    result=audit(args.client_exe.read_bytes())
    s=json.dumps(result,indent=2)+'\n'
    if args.out:
        args.out.parent.mkdir(parents=True,exist_ok=True)
        args.out.write_text(s,encoding='utf-8')
    print(s)
    return 0 if result['guard_graph_verified'] else 2

if __name__=='__main__': raise SystemExit(main())
