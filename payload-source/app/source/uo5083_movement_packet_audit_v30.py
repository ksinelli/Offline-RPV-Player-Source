#!/usr/bin/env python3
"""Static fail-closed dispatch/decoder-chain audit of an ORIGINAL UO client.

Verifies packet handling for 0x20, 0x77, 0x78 and 0x97 in the exact archived
5.0.8.3 executable. This proves routing and byte handling, NOT walk/run timing.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
from uo5083_animation_clock_audit_v29 import _va,_u32,_rel_target,ORIGINAL_MD5

PACKETS={
    0x20:(19,0x434927,0x41e490),
    0x77:(17,0x4348be,0x41e610),
    0x78:(0x8000,0x4348d3,0x41ed00),
    0x97:(2,0x434ff6,0x42e430),
}
# exact internal instruction landmarks; require MD5 as well to prevent false
# verification when a different version happens to share a dispatch table.
LANDMARKS={
 '0x77_byte_to_mobile_virtual_method':(0x41e6d4,'0f be 4c 24 34 8b 06 51 8b ce ff 90 c4 00 00 00'),
 '0x97_decoder_reads_one_byte':(0x42e430,'51 8b 54 24 08 8d 44 24 08 8d 4c 24 00'),
 '0x97_calls_client_step_queue':(0x42e451,'50 e8 d9 92 0d 00'),
}

def audit(raw:bytes)->dict:
    md5=hashlib.md5(raw).hexdigest()
    matches=md5==ORIGINAL_MD5
    detail={}
    for pid,(expected_size,expected_wrapper,expected_decoder) in PACKETS.items():
        idx=_va(raw,0x435664+(pid-0x0b),1)
        try:
            actual_wrapper=_u32(raw,0x435448+idx[0]*4) if idx else None
            actual_size=_u32(raw,0x5b6e58+pid*12)
        except ValueError:
            actual_wrapper=actual_size=None
        target=_rel_target(raw,actual_wrapper+1,0xe8) if actual_wrapper is not None else None
        verified=(matches and actual_wrapper==expected_wrapper and
                  actual_size==expected_size and target==expected_decoder)
        detail[f'0x{pid:02X}']={'packet_size_or_variable_marker':actual_size,
                                'expected_size_or_variable_marker':expected_size,
                                'wrapper_va':hex(actual_wrapper) if actual_wrapper is not None else None,
                                'decoder_va':hex(target) if target is not None else None,
                                'original_dispatch_verified':verified}
    landmarks={k:_va(raw,at,len(bytes.fromhex(sig)))==bytes.fromhex(sig)
               for k,(at,sig) in LANDMARKS.items()}
    call_target=_rel_target(raw,0x42e452,0xe8)
    verified=matches and all(v['original_dispatch_verified'] for v in detail.values()) and all(landmarks.values()) and call_target==0x507730
    return {'client_md5':md5,'matches_original_5083':matches,
            'packet_paths':detail,'instruction_landmarks':landmarks,
            '0x97_followup_call_target':hex(call_target) if call_target is not None else None,
            'movement_packet_paths_verified':verified,
            'strictly_not_verified':[
                'historical walk/run sprite-frame duration',
                'historical movement interpolation, viewport presentation or client rendering latency',
                'inferred run state for 0x97 packets',
                'actual phase and jitter of the original client animation scheduler'],
            'notes':'Only exact, unmodified MD5-matched 5.0.8.3 can pass. Never executes the binary.'}

def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('exe',type=Path);ap.add_argument('--out',type=Path)
    args=ap.parse_args(argv)
    result=audit(args.exe.read_bytes())
    output=json.dumps(result,indent=2)+'\n'
    if args.out:
        args.out.parent.mkdir(parents=True,exist_ok=True)
        args.out.write_text(output,encoding='utf-8')
    print(output)
    return 0 if result['movement_packet_paths_verified'] else 2
if __name__=='__main__':raise SystemExit(main())
