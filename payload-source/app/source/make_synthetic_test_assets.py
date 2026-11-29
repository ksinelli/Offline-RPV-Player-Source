#!/usr/bin/env python3
"""Create tiny synthetic UO-format testing assets. NOT official UO artwork.

Files generated here are original color patterns only, and are for testing that
RPV packets + UOP lookup + art decoders + frame encoding work as one pipeline.
"""
import argparse
from pathlib import Path
import struct,zlib,math
from uo_assets import uop_hash


def write_uop(path, files):
    paths=list(files)
    head=b'MYP\0'+struct.pack('<IIqII',5,0,28,1000,len(files))
    base=28+12+34*len(files)
    table=bytearray();payload=bytearray()
    for name,content in files.items():
        raw=zlib.compress(content)
        table+=struct.pack('<qIIIQIH',base+len(payload),0,len(raw),len(content),uop_hash(name),0,1)
        payload+=raw
    path.write_bytes(head+struct.pack('<iq',len(files),0)+table+payload)


def land(color):
    # One flat diamond. Additional 10 unused uint16 pad to 2048 bytes.
    return struct.pack('<I',0)+struct.pack('<H',color)*(1012+10)


def static(w,h,color):
    # Entire rectangular sprite; a distinct synthetic test glyph, not UO art.
    rows=[]
    for y in range(h):
        paint=struct.pack('<HH',0,w)+struct.pack('<H',color)*w+b'\x00'*4
        rows.append(paint)
    offsets=[];k=0
    for row in rows:
        offsets.append(k);k+=len(row)//2
    return struct.pack('<IHH',0,w,h)+struct.pack('<'+str(h)+'H',*offsets)+b''.join(rows)


def synthetic_anim_group(moving=False,kind=0):
    """Make original stick-person *fixtures*, encoded in legacy anim.mul RLE."""
    w,h=11,18
    pal=[0]*256
    pal[1]=0x7C00;pal[2]=0x03E0;pal[3]=0x001F
    def encoded_frame(leg_offset):
        b=bytearray(struct.pack('<hhHH',0,-h,w,h))
        for y in range(h):
            coords=[]
            if y<=3:coords=[(x,1) for x in range(4,7)]
            elif y<=10:coords=[(x,2) for x in range(3,8)]
            else:
                coords=[(3+leg_offset,3),(7-leg_offset,3)]
            if kind:
                # Synthetic wearable pieces, not UO graphic pixels.
                if kind==1: coords=[(x,1) for x in range(2,9)] if 5<=y<8 else []
                elif kind==2: coords=[(x,3) for x in range(2,9)] if 10<=y<14 else []
                elif kind==3: coords=[(x,1) for x in range(3,8)] if y<=2 else []
                elif kind==4: coords=[(x,3) for x in range(3,8)] if 7<=y<10 else []
            for x,c in coords:
                # Signed 10-bit relative x/y packed with 12-bit run length.
                header=((x&0x3ff)<<22)|((y&0x3ff)<<12)|1
                b+=struct.pack('<I',header)+bytes([c])
        b+=struct.pack('<I',0x7FFF7FFF)
        return bytes(b)
    frames=[encoded_frame(0),encoded_frame(1)] if moving else [encoded_frame(0)]
    offsets=[];k=4+len(frames)*4
    for frame in frames:offsets.append(k);k+=len(frame)
    return (struct.pack('<256H',*pal)+struct.pack('<I',len(frames))+
            struct.pack('<'+str(len(frames))+'I',*offsets)+b''.join(frames))


def write_synthetic_animation(root):
    # Bodies 400 / 401 are the human graphics in the recording. Build stand
    # and walk groups in five directions, with fake icon frames for tests.
    groups={}
    for body in (400,401,404,405,406,407):
        for action in (0,4):
            for facing in range(5):
                i=35000+(body-400)*175+action*5+facing
                groups[i]=synthetic_anim_group(moving=action==0, kind={404:1,405:2,406:3,407:4}.get(body,0))
    index=bytearray(b'\xff'*((max(groups)+1)*12))
    raw=bytearray()
    for i,blob in sorted(groups.items()):
        struct.pack_into('<iii',index,i*12,len(raw),len(blob),0)
        raw+=blob
    (root/'anim.idx').write_bytes(index)
    (root/'anim.mul').write_bytes(raw)

def write_synthetic_sounds(root):
    """Synthetic 0x54 test effects; deliberately NOT UO sound recordings."""
    ids=(0x1fe, 0x1ea, 0x299, 0x1f7, 502, 1140, 510, 498)
    idx=bytearray(b"\xff"*((max(ids)+1)*12))
    mul=bytearray();uop={}
    for soundid in ids:
        # Short decaying test click, NOT a piece of music.
        rate=22050
        pcm=bytearray()
        for j in range(int(rate*.13)):
            amp=(1-j/(rate*.13))**2
            value=int(7200*amp*math.sin(2*math.pi*(300+soundid%360)*j/rate))
            pcm+=struct.pack('<h',value)
        entry=(f'TEST_{soundid}'.encode('ascii')+b'\0'*40)[:40]+pcm
        struct.pack_into('<iii',idx,soundid*12,len(mul),len(entry),0)
        mul+=entry
        uop[f'build/soundlegacymul/{soundid:08d}.dat']=entry
    (root/'soundidx.mul').write_bytes(idx)
    (root/'sound.mul').write_bytes(mul)
    write_uop(root/'soundLegacyMUL.uop',uop)




def write_synthetic_tiledata(root):
    """Synthetic metadata links for four real RPV item IDs; no game artwork."""
    ids={0x1f03:404,0x2040:405,0x203d:406,0x13cd:407}
    group_count=max(ids)//32+1
    # Old format: 512 land groups, 32 land records at 26 bytes each.
    land=b'\0'*(512*(4+32*26))
    item=bytearray(group_count*(4+32*37))
    for graphic,body in ids.items():
        pos=(graphic//32)*(4+32*37)+4+(graphic%32)*37
        struct.pack_into('<I',item,pos,0x400000)  # test wearable flags
        item[pos+4]=1
        item[pos+5]=11 if graphic==0x203d else 22
        struct.pack_into('<H',item,pos+10,body)
        item[pos+16]=1
        item[pos+17:pos+26]=b'TEST GEAR'
    (root/'tiledata.mul').write_bytes(land+item)
    # Synthetic hue palettes. All original painted colors are created here.
    hue_groups=220
    buf=bytearray(hue_groups*(4+8*88))
    for gr in range(hue_groups):
        for n in range(8):
            pos=gr*(4+8*88)+4+n*88
            for k in range(32):
                # Blue-purple interpolation, opaque RGB555.
                val=(((k//4)&31)<<10)|(((k//5)&31)<<5)|((k)&31)
                struct.pack_into('<H',buf,pos+2*k,val)
    (root/'hues.mul').write_bytes(buf)

def generate(output):
    root=Path(output);root.mkdir(parents=True,exist_ok=True)
    art={}
    colors=[0x3def,0x4210,0x4631,0x4a52]
    for i,color in enumerate(colors):
        art[f'build/artlegacymul/{i:08d}.tga']=land(color)
    shapes={1955:(32,12,0x2dac),8601:(36,50,0x65c8),1313:(22,38,0x1d8a),
            128:(30,48,0x7c00),8612:(28,45,0x7651),1822:(34,10,0x53e0),0x3728:(16,21,0x7c1f),0x373a:(15,18,0x7fe0)}
    for idx,(w,h,color) in shapes.items():
        art[f'build/artlegacymul/{idx+0x4000:08d}.tga']=static(w,h,color)
    write_uop(root/'artLegacyMUL.uop',art)
    # The actual recording is at 5995,412 on map0; this file is intentionally a
    # single synthetic map chunk, solely to exercise the UOP map-index code.
    chunk_id=(5995//8*512+412//8)//4096
    blocks=[]
    for block in range(4096):
        bn=chunk_id*4096+block
        xb=bn//512;yb=bn%512
        cell=bytearray(b'\0'*4)
        for lx in range(8):
            for ly in range(8):
                tile=((xb*8+lx)//3+(yb*8+ly)//3)%4
                cell+=struct.pack('<Hb',tile,-22)
        blocks.append(cell)
    write_uop(root/'map0LegacyMUL.uop',{
        f'build/map0legacymul/{chunk_id:08d}.dat':b''.join(blocks)})
    write_synthetic_animation(root)
    write_synthetic_sounds(root)
    write_synthetic_tiledata(root)
    (root/'SYNTHETIC_ASSETS_NOT_UO_ART.txt').write_text(
        'Only synthetic art, animations, and test audio. These are NOT original UO game assets.\n')
    return chunk_id

if __name__=='__main__':
    p=argparse.ArgumentParser(description='Generate small synthetic UOP graphics/map fixture')
    p.add_argument('folder',type=Path)
    args=p.parse_args();print('Synthetic chunk',generate(args.folder))
