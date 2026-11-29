#!/usr/bin/env python3
"""Build ORIGINAL placeholder sprites encoded as modern UO animation UOP files.

No game assets are distributed. Used to regression-test AMOU decode/fallback.
"""
from __future__ import annotations
import argparse
from pathlib import Path
import struct

from make_synthetic_test_assets import synthetic_anim_group, write_uop


def modern_payload(body:int, action:int, kind:int=0) -> bytes:
    frames=[]
    raw=synthetic_anim_group(moving=(action==0),kind=kind)
    palette=raw[:512]
    count=struct.unpack_from('<I',raw,512)[0]
    offsets=struct.unpack_from('<'+str(count)+'I',raw,516)
    for _direction in range(5):
        for i,off in enumerate(offsets):
            end=offsets[i+1] if i+1<count else len(raw)-512
            # legacy frame offsets are relative to the 512-byte palette.
            frames.append(palette+raw[512+off:512+end])
    h=bytearray(40)
    h[:4]=b'AMOU'
    struct.pack_into('<I',h,4,1)       # synthetic version placeholder
    struct.pack_into('<I',h,12,body)
    struct.pack_into('<II',h,32,len(frames),40)
    rowbase=40
    payload=bytearray(h)
    payload+=b'\0'*(16*len(frames))
    for j,frame in enumerate(frames):
        row=rowbase+j*16
        struct.pack_into('<IIII',payload,row,action,j,0,len(payload)-row)
        payload+=frame
    struct.pack_into('<I',payload,8,len(payload))
    return bytes(payload)


def generate(root:Path):
    root=Path(root)
    root.mkdir(parents=True,exist_ok=True)
    rec={}
    for body in (400,401,404,405,406,407):
        for action in (0,4):
            name=f'build/animationlegacyframe/{body:06d}/{action:02d}.bin'
            rec[name]=modern_payload(body,action,{404:1,405:2,406:3,407:4}.get(body,0))
    write_uop(root/'AnimationFrame3.uop',rec)
    (root/'SYNTHETIC_UOP_ANIMATIONS_NOT_GAME_ART.txt').write_text(
        'These archives contain originally generated placeholder sprites, not Ultima Online assets.\n'
    )
    return len(rec)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path)
    args=p.parse_args()
    print('Generated synthetic AMOU animation actions:',generate(args.folder))
