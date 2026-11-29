"""Read UO legacy map/stats/art data from a legitimately obtained client folder.

This independent asset layer uses no game assets itself. It is intentionally
limited to legacy MUL and UOP game-art/map records: animations, gumps and sound
are NOT supported. Format notes and sources are documented in README.md.
"""
from __future__ import annotations
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import struct
import zlib

from PIL import Image

MASK32 = 0xffffffff

def _u(v: int) -> int: return v & MASK32

def uop_hash(name: str) -> int:
    """ClassicUO UOFileUop.CreateHash (Jenkins hashlittle2 variant).

    Input is lowercase virtual-path ASCII, e.g. 'build/artlegacymul/00016385.tga'.
    """
    b=name.encode('ascii').lower()
    eax=ecx=edx=0
    ebx=edi=esi=_u(len(b)+0xdeadbeef)
    i=0
    while i+12 < len(b):
        edi=_u(edi+int.from_bytes(b[i+4:i+8],'little'))
        esi=_u(esi+int.from_bytes(b[i+8:i+12],'little'))
        edx=_u(int.from_bytes(b[i:i+4],'little')-esi)
        edx=_u((edx+ebx) ^ (esi>>28) ^ _u(esi<<4))
        esi=_u(esi+edi)
        edi=_u((edi-edx) ^ (edx>>26) ^ _u(edx<<6))
        edx=_u(edx+esi)
        esi=_u((esi-edi) ^ (edi>>24) ^ _u(edi<<8))
        edi=_u(edi+edx)
        ebx=_u((edx-esi) ^ (esi>>16) ^ _u(esi<<16))
        esi=_u(esi+edi)
        edi=_u((edi-ebx) ^ (ebx>>13) ^ _u(ebx<<19))
        ebx=_u(ebx+esi)
        esi=_u((esi-edi) ^ (edi>>28) ^ _u(edi<<4))
        edi=_u(edi+ebx)
        i+=12
    if i<len(b):
        remaining=b[i:]
        ebx=_u(ebx+int.from_bytes(remaining[:4],'little'))
        edi=_u(edi+int.from_bytes(remaining[4:8],'little'))
        esi=_u(esi+int.from_bytes(remaining[8:12],'little'))
        esi=_u((esi^edi)-((edi>>18)^_u(edi<<14)))
        ecx=_u((esi^ebx)-((esi>>21)^_u(esi<<11)))
        edi=_u((edi^ecx)-((ecx>>7)^_u(ecx<<25)))
        esi=_u((esi^edi)-((edi>>16)^_u(edi<<16)))
        edx=_u((esi^ecx)-((esi>>28)^_u(esi<<4)))
        edi=_u((edi^edx)-((edx>>18)^_u(edx<<14)))
        eax=_u((esi^edi)-((edi>>8)^_u(edi<<24)))
        return (edi<<32)|eax
    return (esi<<32)|eax

@dataclass(frozen=True)
class UopEntry:
    offset:int
    comp_size:int
    size:int
    flag:int

class UopArchive:
    """Random-access UOP reader; does not extract archives to disk."""
    def __init__(self,path:Path):
        self.path=Path(path)
        self.entries={}
        with self.path.open('rb') as f:
            hdr=f.read(28)
            if len(hdr)!=28 or hdr[:4]!=b'MYP\0':raise ValueError(f'Invalid UOP header: {path}')
            version,_timestamp,block,_capacity,_count=struct.unpack_from('<IIqII',hdr,4)
            if version not in (4,5):raise ValueError(f'Unsupported UOP version {version}')
            while block:
                if not 0<block<self.path.stat().st_size:raise ValueError('UOP block pointer outside file')
                f.seek(block)
                cnt,nxt=struct.unpack('<iq',f.read(12))
                if cnt<0 or cnt>100_000:raise ValueError('Unreasonable UOP entry count')
                for _ in range(cnt):
                    data=f.read(34)
                    if len(data)!=34:raise ValueError('Short UOP index')
                    off,extra,comp,sz,h,checksum,flag=struct.unpack('<qIIIQIH',data)
                    if off>0 and sz>0:
                        self.entries[h]=UopEntry(off+extra,comp,sz,flag)
                block=nxt

    @lru_cache(maxsize=128)
    def get(self,virtual_path:str)->bytes|None:
        ent=self.entries.get(uop_hash(virtual_path))
        if ent is None:return None
        with self.path.open('rb') as f:
            f.seek(ent.offset)
            data=f.read(ent.comp_size if ent.flag==1 else ent.size)
        if ent.flag==1:data=zlib.decompress(data)
        elif ent.flag!=0:raise NotImplementedError(f'UOP compression {ent.flag}')
        if len(data)!=ent.size:raise ValueError(f'Invalid UOP record size for {virtual_path}')
        return data

def _rgba16(color:int)->tuple[int,int,int,int]:
    if color==0:return 0,0,0,0
    return (((color>>10)&31)*255//31,((color>>5)&31)*255//31,(color&31)*255//31,255)

def decode_land(data:bytes)->Image.Image:
    """Legacy diamond land graphic; 44x44, 1012 colored pixels."""
    if len(data)<4+1012*2:raise ValueError('Short land tile art')
    im=Image.new('RGBA',(44,44))
    p=4
    for y in range(44):
        width=(y+1)*2 if y<22 else (44-y)*2
        left=(44-width)//2
        for x in range(width):
            c=struct.unpack_from('<H',data,p)[0];p+=2
            im.putpixel((x+left,y),_rgba16(c))
    return im

def decode_static(data:bytes)->Image.Image:
    """Legacy static item art. Scanline lookup offsets are in uint16 words."""
    if len(data)<8:raise ValueError('Short static art header')
    w,h=struct.unpack_from('<HH',data,4)
    if not (1<=w<=4096 and 1<=h<=4096 and w*h<=4_000_000):
        raise ValueError(f'Implausible static art dimensions: {w}x{h}')
    start=8+2*h
    if start>len(data):raise ValueError('Truncated static-art line offsets')
    im=Image.new('RGBA',(w,h))
    for y in range(h):
        off=struct.unpack_from('<H',data,8+2*y)[0]
        # Scanline offsets are relative to the end of the lookup table
        p=start+2*off
        x=0
        for _ in range(w+2):
            if p+4>len(data):raise ValueError('Truncated static-art run')
            skip,run=struct.unpack_from('<HH',data,p);p+=4
            if skip==run==0:break
            x+=skip
            if x+run>w or p+2*run>len(data):raise ValueError('Out-of-bounds static-art scanline')
            for j in range(run):
                im.putpixel((x+j,y),_rgba16(struct.unpack_from('<H',data,p+2*j)[0]))
            p+=2*run;x+=run
        else:raise ValueError('Static-art row lacks terminator')
    return im

class ArtSource:
    """Load land art (ID 0..0x3FFF) or static artwork (ID 0..0xFFFF)."""
    def __init__(self,root:Path):
        self.root=Path(root)
        self.mode=None
        self.uop=None
        if (self.root/'art.mul').is_file() and (self.root/'artidx.mul').is_file():
            self.mode='MUL'
            self.index=(self.root/'artidx.mul').open('rb')
            self.art=(self.root/'art.mul').open('rb')
        elif (self.root/'artLegacyMUL.uop').is_file():
            self.mode='UOP'
            self.uop=UopArchive(self.root/'artLegacyMUL.uop')
        else:raise FileNotFoundError('Need art.mul+artidx.mul OR artLegacyMUL.uop in asset folder')

    @lru_cache(maxsize=1024)
    def get(self,art_id:int,land:bool=False)->Image.Image|None:
        n=art_id if land else 0x4000+art_id
        if n<0:return None
        if self.mode=='MUL':
            self.index.seek(n*12)
            rec=self.index.read(12)
            if len(rec)!=12:return None
            offset,size,_extra=struct.unpack('<iii',rec)
            if offset<0 or size<1:return None
            self.art.seek(offset)
            data=self.art.read(size)
        else:
            data=self.uop.get(f'build/artlegacymul/{n:08d}.tga')
        if not data:return None
        return decode_land(data) if land else decode_static(data)

    def close(self):
        if self.mode=='MUL':self.index.close();self.art.close()

@dataclass(frozen=True)
class LandCell:
    art_id:int
    z:int
@dataclass(frozen=True)
class StaticCell:
    art_id:int
    x:int
    y:int
    z:int
    hue:int

class MapSource:
    """Read Felucca/Trammel etc map blocks and fixed landscape objects."""
    def __init__(self,root:Path,facet:int=0,width:int|None=None,height:int=4096):
        self.root=Path(root);self.facet=facet
        mf=self.root/f'map{facet}.mul'
        uf=self.root/f'map{facet}LegacyMUL.uop'
        self.uop=None;self.mapfile=None
        if mf.is_file():
            self.mapfile=mf.open('rb')
            if width is None:
                if mf.stat().st_size==6144*4096//64*196:width=6144
                elif mf.stat().st_size==7168*4096//64*196:width=7168
                else:width=7168
        elif uf.is_file():
            self.uop=UopArchive(uf)
            if width is None:width=7168
        else:raise FileNotFoundError(f'Need map{facet}.mul or map{facet}LegacyMUL.uop')
        self.width=width;self.height=height
        self.sidx=(self.root/f'staidx{facet}.mul').open('rb') if (self.root/f'staidx{facet}.mul').is_file() else None
        self.statics=(self.root/f'statics{facet}.mul').open('rb') if (self.root/f'statics{facet}.mul').is_file() else None

    @lru_cache(maxsize=4096)
    def block(self,bx:int,by:int)->tuple[tuple[LandCell,...],tuple[StaticCell,...]]:
        if bx<0 or by<0 or bx>=self.width//8 or by>=self.height//8: return (),()
        num=bx*(self.height//8)+by
        if self.mapfile:
            self.mapfile.seek(num*196)
            data=self.mapfile.read(196)
        else:
            part=num//4096
            raw=self.uop.get(f'build/map{self.facet}legacymul/{part:08d}.dat')
            offset=(num%4096)*196
            data=raw[offset:offset+196] if raw else b''
        lands=[]
        if len(data)==196:
            for i in range(64):
                art,z=struct.unpack_from('<Hb',data,4+i*3)
                lands.append(LandCell(art,z))
        fixed=[]
        if self.sidx and self.statics:
            self.sidx.seek(num*12)
            idx=self.sidx.read(12)
            if len(idx)==12:
                addr,length,_=struct.unpack('<iii',idx)
                if addr>=0 and 0<length<200000 and length%7==0:
                    self.statics.seek(addr)
                    records=self.statics.read(length)
                    for off in range(0,len(records)-6,7):
                        art,lx,ly,z,hue=struct.unpack_from('<HBBbH',records,off)
                        if lx<8 and ly<8:
                            fixed.append(StaticCell(art,bx*8+lx,by*8+ly,z,hue))
        return tuple(lands),tuple(fixed)

    def terrain(self,x:int,y:int)->LandCell|None:
        if not(0<=x<self.width and 0<=y<self.height):return None
        lands,_=self.block(x//8,y//8)
        return lands[(x%8)*8+(y%8)] if lands else None

    def static_area(self,x0:int,y0:int,x1:int,y1:int)->list[StaticCell]:
        objects=[]
        for bx in range(max(0,x0//8),min(self.width//8,(x1//8)+1)):
            for by in range(max(0,y0//8),min(self.height//8,(y1//8)+1)):
                _,statics=self.block(bx,by)
                objects.extend(s for s in statics if x0<=s.x<=x1 and y0<=s.y<=y1)
        return objects

    def close(self):
        for f in (self.mapfile,self.sidx,self.statics):
            if f:f.close()
