#!/usr/bin/env python3
"""Fail-closed binary audit of original UO 5.0.8.3 animation interruption.

Checks that the verified queued-movement consumer and two other character
update paths call the same routine. That routine clears an active animation
state; it does not by itself identify the time of interruption in an RPV.
No executable is run or included in the package.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
from uo5083_animation_clock_audit_v29 import ORIGINAL_MD5, _va, _rel_target

LANDMARKS = {
    # Movement consumer: direct call immediately before retrieving its mobile
    # and invoking an animation/state-related virtual method.
    'queued_move_interrupt_call': (0x5067ed, '55 e8 ad ed 00 00'),
    # Enter only when active flag is present, clear and invoke cleanup routine.
    'animation_interrupt_checks_active_flag': (0x5155a0, '8b 81 d0 01 00 00 85 c0 74 16'),
    'animation_interrupt_clears_active_flag': (0x5155ad, 'c7 81 d0 01 00 00 00 00 00 00'),
    'animation_interrupt_calls_cleanup': (0x5155b7, 'e8 34 aa ef ff'),
    'animation_cleanup_reads_state': (0x40fff9, '8b 81 08 02 00 00'),
    'animation_cleanup_also_clears_flag': (0x410025, '89 b1 d0 01 00 00'),
    'character_update_path_a': (0x41efa8, '8b cb e8 f1 65 0f 00'),
    'character_update_path_b': (0x41f54d, '8b cb e8 4c 60 0f 00'),
}
CALL_TARGETS = {
    'queued_movement_consumer_to_interrupt': (0x5067ee, 0x5155a0),
    'interrupt_to_animation_cleanup': (0x5155b7, 0x40fff0),
    'character_update_a_to_interrupt': (0x41efaa, 0x5155a0),
    'character_update_b_to_interrupt': (0x41f54f, 0x5155a0),
}

def audit(blob: bytes) -> dict:
    digest=hashlib.md5(blob).hexdigest()
    signatures={k: _va(blob,at,len(bytes.fromhex(s)))==bytes.fromhex(s)
                for k,(at,s) in LANDMARKS.items()}
    targets={k:{'call_at_va':hex(at),'expected_va':hex(target),
                'actual_va':hex(actual) if (actual:=_rel_target(blob,at,0xe8)) is not None else None,
                'verified':actual==target}
             for k,(at,target) in CALL_TARGETS.items()}
    verified=digest==ORIGINAL_MD5 and all(signatures.values()) and all(x['verified'] for x in targets.values())
    return {
        'exe_md5':digest,'original_client_verified':verified,
        'landmark_matches':signatures,'verified_calls':targets,
        'established_if_verified':(
            'Original queued movement processing can reach 0x5155A0, which checks and clears '
            'mobile+0x1D0 active animation flag, then calls 0x40FFF0 for cleanup. '
            'Two further original character-update paths call the same routine.' if verified else None),
        'not_established':[
            'Whether/when an individual 0x97 RPV packet reaches the queue consumer (queue phase unrecorded)',
            'Whether every 0x77 mobile movement enters one of the observed update paths',
            'Exact sprite stop frame or visible interruption time in an original 2010 display',
            'Full client-side movement queue and animation-clock state from packet recording alone',
        ],
    }

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('exe',type=Path);p.add_argument('--out',type=Path)
    a=p.parse_args(argv);result=audit(a.exe.read_bytes());out=json.dumps(result,indent=2)+'\n'
    if a.out:
        a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(out,encoding='utf-8')
    print(out)
    return 0 if result['original_client_verified'] else 2

if __name__=='__main__':raise SystemExit(main())
