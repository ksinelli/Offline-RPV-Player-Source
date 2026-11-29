#!/usr/bin/env python3
"""Read-only, fail-closed original UO 5.0.8.3 animation-clock byte audit.

Audits *this exact archived executable*, never executes/modifies/distributes it.
The 62ms threshold and 0x6E pass counting are verified in the binary; an RPV
still lacks the wall-clock phase or scheduling jitter of the original client.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import struct
from pathlib import Path

ORIGINAL_MD5='fea4323aec8c71f993aad4af812ab1ed'
VA_BASE_OFFSET=0x400000

# Confirmed bytes in original PE. Signatures do not include any asset bytes.
SIG={
    'packet_dispatch_switch': (0x434856,'8d 43 f5 3d d4 00 00 00 0f 87 0d 0b 00 00'),
    'packet_dispatch_table': (0x43486c,'ff 24 8d 48 54 43 00'),
    'packet_handler_0x6e_wrapper':(0x434f0f,'56 e8 eb 38 ff ff 83 c4 04'),
    'packet_handler_0x6e_decoder':(0x428800,'83 ec 18 8d 44 24 08 56 8b 74 24 20'),
    'packet_to_mobile_method':(0x4288c5,'8b ce e8 a4 cb 0e 00'),
    'mobile_delay_write':(0x515569,'66 8b 4c 24 14 56 66 89 86 e0 01 00 00 66 89 be da 01 00 00 66 89 8e dc 01 00 00'),
    'frame_tick_condition':(0x4102ab,'66 8b 81 da 01 00 00 66 3b 81 dc 01 00 00 8d 50 01 66 89 91 da 01 00 00 76 05 e8 46 fe ff ff'),
    'frame_update_function':(0x410110,'56 57 8b f1 33 ff 66 39 be de 01 00 00'),
    'global_animation_time_gate':(0x508e82,'8b 15 20 8d 7d 00 8b c6 2b c2 83 f8 3e 72 0b 89 35 20 8d 7d 00 e8 f4 b5 fd ff'),
    'frame_update_call_trampoline':(0x4e4490,'e9 fb bd f2 ff'),
}


def _va(binary:bytes,address:int,size:int)->bytes:
    offset=address-VA_BASE_OFFSET
    return binary[offset:offset+size] if 0<=offset<=len(binary)-size else b''


def _u32(binary:bytes,address:int)->int:
    b=_va(binary,address,4)
    if len(b)!=4:raise ValueError(f'address 0x{address:X} out of file')
    return struct.unpack('<I',b)[0]


def _rel_target(binary:bytes,at:int,opcode:int)->int|None:
    b=_va(binary,at,5)
    if len(b)!=5 or b[0]!=opcode:return None
    return at+5+struct.unpack('<i',b[1:])[0]


def audit(binary:bytes)->dict:
    sigs={name:_va(binary,va,len(bytes.fromhex(s)))==bytes.fromhex(s)
          for name,(va,s) in SIG.items()}
    signature_ok=all(sigs.values())
    digest=hashlib.md5(binary).hexdigest()
    try:
        # switch index: movzx cl, BYTE PTR [0x435664 + packetID - 0x0B]
        index_byte=_va(binary,0x435664+(0x6e-0x0b),1)
        index=index_byte[0] if index_byte else None
        wrapper=_u32(binary,0x435448+index*4) if index is not None else None
        packet_size=_u32(binary,0x5b6e58+0x6e*12)
        destinations={
            'packet_0x6e_wrapper_calls':_rel_target(binary,0x434f10,0xe8),
            'decoder_calls_mobile_method':_rel_target(binary,0x4288c7,0xe8),
            '62ms_scheduler_calls_trampoline':_rel_target(binary,0x508e97,0xe8),
            'trampoline_jumps_frame_iterator':_rel_target(binary,0x4e4490,0xe9),
            'frame_iterator_calls_transition':_rel_target(binary,0x4102c5,0xe8),
        }
    except ValueError:
        index=wrapper=packet_size=None
        destinations={}
    expected={
        'packet_0x6e_wrapper_calls':0x428800,
        'decoder_calls_mobile_method':0x515470,
        '62ms_scheduler_calls_trampoline':0x4e4490,
        'trampoline_jumps_frame_iterator':0x410290,
        'frame_iterator_calls_transition':0x410110,
    }
    good_dest=destinations==expected
    verified=(digest==ORIGINAL_MD5 and signature_ok and index==0x34
              and wrapper==0x434f0f and packet_size==14 and good_dest)
    return {
        'executable_md5':digest,
        'matches_original_executable':digest==ORIGINAL_MD5,
        'signature_matches':sigs,
        'packet_0x6e':{'size':packet_size,'switch_index':index,'handler_wrapper_va':wrapper},
        'call_targets':{name:hex(va) if va is not None else None for name,va in destinations.items()},
        'call_targets_match':good_dest,
        'original_client_byte_chain_verified':verified,
        'verified_behavior' if verified else 'unverified_behavior':{
          'client_animation_update_threshold_ms':62 if verified else None,
          'per_character_frame_advance_passes': 'delay + 2' if verified else None,
          'packet_fields':'action, frames, repeats, reverse, loop, delay' if verified else None,
          'loop_flag':'one reverse-direction return after repetitions, not endless looping' if verified else None,
        },
        'limits':[ 'The RPV does not contain the client clock epoch or original update scheduling jitter.',
                   '62 ms is a scheduling threshold, not proof of fixed cadence.',
                   'These findings apply to the MD5-matched original 5.0.8.3 client only.',
                   'Character movement-pose clock and sub-tile movement remain separately unverified.' ],
    }


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('client_exe',type=Path)
    p.add_argument('--out',type=Path)
    args=p.parse_args(argv)
    report=audit(args.client_exe.read_bytes())
    result=json.dumps(report,indent=2)+'\n'
    if args.out:
        args.out.parent.mkdir(parents=True,exist_ok=True)
        args.out.write_text(result,encoding='utf-8')
    print(result)
    return 0 if report['original_client_byte_chain_verified'] else 2

if __name__=='__main__': raise SystemExit(main())
