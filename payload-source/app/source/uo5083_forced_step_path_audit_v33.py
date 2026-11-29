#!/usr/bin/env python3
"""Fail-closed original-client audit of the packet 0x97 movement queue.

This audit does *not* establish the client's walking/running sprite frame
clock. It only establishes that forced steps pass through a stateful queue,
whose run-bit construction consults memory not included in the packet byte.
"""
from __future__ import annotations
import argparse,hashlib,json
from pathlib import Path
from uo5083_animation_clock_audit_v29 import _va,_rel_target,ORIGINAL_MD5

SIGNATURES={
    'packet_0x97_decoder_call': (0x42e451,'50 e8 d9 92 0d 00'),
    'forced_step_wrapper_masks_byte': (0x507730,'8b 44 24 04 25 ff 00 00 00 50 e8 11 00 00 00 59 c3'),
    'forced_step_queue_entry': (0x507750,'83 ec 08 53 56 57 e8 c5 f7 f0 ff a3 08 85 7d 00'),
    'reads_player_facing_state': (0x507819,'8b 0d 4c c8 81 00 8a 51 72 80 e2 07 88 15 81 84 7d 00'),
    'queue_writes_step_byte_and_flags': (0x5077e2,'8a 15 e4 84 7d 00 8d 04 89 8d 34 89 c1 e0 02 c1 e6 02 88 90 82 84 7d 00'),
    'queue_can_set_0x80_from_client_state': (0x507898,'8d 0c 92 38 1c 8d 74 84 7d 00 74 06 0c 80 89 44 24 18'),
}

def audit(binary:bytes)->dict:
    md5=hashlib.md5(binary).hexdigest()
    sigs={label:_va(binary,va,len(bytes.fromhex(sig)))==bytes.fromhex(sig)
          for label,(va,sig) in SIGNATURES.items()}
    targets={
        'decoder_to_wrapper':_rel_target(binary,0x42e452,0xe8),
        'wrapper_to_queue':_rel_target(binary,0x50773a,0xe8),
    }
    ok=(md5==ORIGINAL_MD5 and all(sigs.values()) and targets=={
        'decoder_to_wrapper':0x507730,'wrapper_to_queue':0x507750})
    return {'client_md5':md5,'matches_original_5083':md5==ORIGINAL_MD5,
            'signature_matches':sigs,'call_targets':{k:hex(v) if v is not None else None for k,v in targets.items()},
            'original_forced_step_queue_verified':ok,
            'established' if ok else 'not_established':(
                'The 0x97 decoder calls a byte-masking wrapper, then a stateful client step queue. '
                'The queue reads player/queue state and has a conditional path that sets bit 7 '
                'of an internal movement value; the 0x97 raw byte alone does not define the final '
                'rendered walk/run mode.' if ok else 'Binary mismatch; no historical behavior can be inferred.'),
            'not_verified':['exact walk/run sprite frames or clock','timing of queue execution and client input state',
                            'whether a particular forced step in the archived recording was rendered as a run',
                            'the actual client update clock epoch']}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('exe',type=Path);p.add_argument('--out',type=Path)
    a=p.parse_args(argv); result=audit(a.exe.read_bytes())
    data=json.dumps(result,indent=2)+'\n'
    if a.out:a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(data,encoding='utf-8')
    print(data);return 0 if result['original_forced_step_queue_verified'] else 2
if __name__=='__main__':raise SystemExit(main())
