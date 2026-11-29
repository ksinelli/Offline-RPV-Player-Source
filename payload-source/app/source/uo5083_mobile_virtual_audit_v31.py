#!/usr/bin/env python3
"""Fail-closed vtable / movement packet handler trace for the original UO 5.0.8.3 client.

This confirms a specific 0x77 decoder virtual call selects *field-update*
methods, rather than treating those calls as proof of walking sprite timing.
Does not execute the supplied PE or claim the complete movement-render chain.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
from uo5083_animation_clock_audit_v29 import _va,_u32,ORIGINAL_MD5

ORIGINAL_MOBILE_VTABLE=0x58fcd0
ORIGINAL_PLAYER_VTABLE=0x58fda4
VIRTUAL_OFFSET=0xc4
METHODS = {ORIGINAL_MOBILE_VTABLE: 0x5152a0,
           ORIGINAL_PLAYER_VTABLE: 0x5152c0}
# These signatures show the common "arg -> object +0x204" write.
SIG={
 '0x77_virtual_dispatch_site':(0x41e6d4,'0f be 4c 24 34 8b 06 51 8b ce ff 90 c4 00 00 00'),
 'mobile_vtable_initialized':(0x514b7a,'c7 06 d0 fc 58 00'),
 'player_vtable_initialized':(0x515b73,'c7 06 a4 fd 58 00'),
 'generic_mobile_field_write':(0x5152a0,'8b 44 24 04 89 81 04 02 00 00 e8 e1 39 ef ff'),
 'player_field_write':(0x5152c0,'8b 44 24 04 56 89 81 04 02 00 00'),
}

def audit(raw:bytes)->dict:
    digest=hashlib.md5(raw).hexdigest()
    matches=(digest==ORIGINAL_MD5)
    vtable={}
    for label,vt in [('mobile',ORIGINAL_MOBILE_VTABLE),('player',ORIGINAL_PLAYER_VTABLE)]:
        addr=None
        try:addr=_u32(raw,vt+VIRTUAL_OFFSET)
        except ValueError:pass
        vtable[label]={'vtable_va':hex(vt), 'slot_offset':hex(VIRTUAL_OFFSET),
                       'resolved_method_va':hex(addr) if addr is not None else None,
                       'expected_method_va':hex(METHODS[vt]),
                       'matches':addr==METHODS[vt]}
    signatures={name:_va(raw,va,len(bytes.fromhex(sig)))==bytes.fromhex(sig)
                for name,(va,sig) in SIG.items()}
    good=matches and all(v['matches'] for v in vtable.values()) and all(signatures.values())
    return {'original_executable_md5':digest,'matches_original_5083':matches,
            'vtable_targets':vtable,'instruction_signatures':signatures,
            'virtual_method_chain_verified':good,
            'verified_conclusion' if good else 'unverified_conclusion':(
                'The 0x77 decoder virtual call at +0xC4 resolves to methods that write '
                'a value to mobile+0x204 and mark it for redraw. This particular '
                'dispatch is not the mobile walking sprite-frame timer.' if good else
                'Could not validate the original binary; no movement-clock inference permitted.'),
            'not_established':['walking/running sprite timing',
                               'which packet field is semantically stored at mobile+0x204',
                               'other movement-related virtual calls',
                               'exact wall-clock and rendering phase']}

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
    return 0 if result['virtual_method_chain_verified'] else 2
if __name__=='__main__':raise SystemExit(main())
