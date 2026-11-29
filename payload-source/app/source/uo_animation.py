"""Experimental UO animation resolver with classic MUL banks and explicit .def mappings.

Reads authentic assets from a user-supplied directory; NEVER embeds game artwork.
Does not scan alternate banks heuristically: Bodyconv.def is authoritative for
redirecting particular IDs to anim2..anim6, and Body.def applies body replacements.

Animation timing/facing/occlusion remain provisional and not client-equivalent.
"""
from __future__ import annotations
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re
import struct

from PIL import Image, ImageOps


def _color_rgb555(v:int)->tuple[int,int,int,int]:
    if not v: return (0,0,0,0)
    return (((v>>10)&31)*255//31,((v>>5)&31)*255//31,(v&31)*255//31,255)


def _signed10(val:int)->int:
    val &= 0x3ff
    return val-1024 if (val & 0x200) else val


def index_for(body:int, action:int, direction:int, bank:int=1)->int|None:
    """Index in a MUL .idx file (bank 1 => anim.mul, 2 => anim2.mul...).

    Other file banks have body remappings via bodyconv.def. Anim3 special
    type thresholds follow ClassicUO: 0..299 low, 300..399 high, 400+ people.
    Not a generic request to search banks for any arbitrary matching offset.
    """
    if not 0<=direction<5 or body<0 or action<0:return None
    if bank==3:
        if body<300:
            return 22000+(body-200)*65 + action*5 + direction if body>=200 and action<13 else None
        if body<400:
            return body*110 + action*5 + direction if action<22 else None
    if body<200:
        return body*110 + action*5 + direction if action<22 else None
    if body<400:
        return 22000+(body-200)*65 + action*5 + direction if action<13 else None
    if body<2000:
        return 35000+(body-400)*175 + action*5 + direction if action<35 else None
    return None


@dataclass(frozen=True)
class AnimationFrame:
    image: Image.Image
    center_x: int
    center_y: int


def decode_animation_group(data:bytes)->tuple[AnimationFrame,...]:
    if len(data)<520: raise ValueError('Short legacy animation group')
    palette=struct.unpack_from('<256H',data,0)
    count=struct.unpack_from('<I',data,512)[0]
    if not 1<=count<=256:raise ValueError('Unreasonable animation frame count')
    if 516+count*4>len(data):raise ValueError('Truncated animation offset table')
    offsets=struct.unpack_from(f'<{count}I',data,516)
    out=[]
    for offset in offsets:
        p=512+offset
        if p+8>len(data):raise ValueError('Animation frame beyond group')
        cx,cy,w,h=struct.unpack_from('<hhHH',data,p);p+=8
        if not (0<w<=512 and 0<h<=512 and w*h<=262_144):raise ValueError('Invalid animation dimensions')
        rgba=bytearray(w*h*4)
        terminated=False
        for _ in range(w*h+2048):
            if p+4>len(data):raise ValueError('Truncated animation RLE header')
            head=struct.unpack_from('<I',data,p)[0];p+=4
            if head==0x7FFF7FFF:
                terminated=True;break
            run=head&0xFFF
            x=_signed10(head>>22)+cx
            y=_signed10(head>>12)+cy+h
            if run==0:raise ValueError('Zero length animation run')
            if p+run>len(data):raise ValueError('Truncated animation palette indices')
            if not (0<=x and 0<=y<h and x+run<=w):
                raise ValueError(f'Animation RLE run outside {w}x{h}: x={x} y={y} count={run}')
            base=(y*w+x)*4
            for ci in data[p:p+run]:
                rgba[base:base+4]=bytes(_color_rgb555(palette[ci]));base+=4
            p+=run
        if not terminated:raise ValueError('Animation RLE stream missing terminator')
        out.append(AnimationFrame(Image.frombytes('RGBA',(w,h),bytes(rgba)),cx,cy))
    return tuple(out)


def _clean_lines(path:Path):
    if not path.exists():return
    for raw in path.read_text(encoding='utf-8',errors='replace').splitlines():
        val=raw.split('#',1)[0].strip()
        if val and not val.startswith('"'):
            yield val


def read_body_def(path:Path)->dict[int,tuple[int,int]]:
    results={}
    for line in _clean_lines(path):
        m=re.match(r'^(\d+)\s*\{([^}]+)\}\s+(-?\d+)',line)
        if m:
            orig=int(m.group(1)); targets=[int(v.strip()) for v in m.group(2).split(',') if v.strip().lstrip('-').isdigit()]
            if targets and orig not in results:
                results[orig]=(targets[2] if len(targets)>=3 else targets[0],int(m.group(3)))
    return results


def read_bodyconv_def(path:Path)->dict[int,tuple[int,int]]:
    results={}
    for line in _clean_lines(path):
        try:
            pieces=[int(v) for v in line.split()]
        except ValueError:continue
        if len(pieces)<2:continue
        original=pieces[0]
        # Last available mapping wins, mirroring the historical loader's
        # iteration order over anim2 through anim6 columns.
        for col,target in enumerate(pieces[1:],start=2):
            if target>=0 and col<=6:
                results[original]=(col,target)
    return results


def read_equipconv_def(path:Path)->dict[tuple[int,int],int]:
    results={}
    for line in _clean_lines(path):
        try:
            cols=[int(v) for v in line.split()]
        except ValueError:continue
        if len(cols)>=5 and cols[2]>=0:results[(cols[0],cols[1])]=cols[2]
    return results


class AnimationSource:
    """Resolve Body.def/Bodyconv.def against up to six independently indexed MUL banks.

    UOP fallback is used only for the exact resolved body, never a nearby body.
    Bodyconv.def is not a general list of alternative graphics to search.
    """
    def __init__(self,root:Path):
        self.root=Path(root)
        self.banks={}
        for bank in range(1,7):
            stem='anim' if bank==1 else f'anim{bank}'
            idx_path=self.root/(stem+'.idx'); mul_path=self.root/(stem+'.mul')
            if idx_path.is_file() and mul_path.is_file():
                self.banks[bank]=(idx_path.open('rb'),mul_path.open('rb'),idx_path.stat().st_size,mul_path.stat().st_size)
        self.ready=1 in self.banks
        self.body_def=read_body_def(self._find('body.def'))
        self.bodyconv=read_bodyconv_def(self._find('bodyconv.def'))
        self.equipconv=read_equipconv_def(self._find('equipconv.def'))
        from uo_uop_animation import UopAnimationSource
        from uo_sequence import AnimationSequenceRemaps
        self.uop=UopAnimationSource(self.root)
        self.sequence=AnimationSequenceRemaps(self.root)
        self.mul_hits=0
        self.uop_hits=0
        self.not_found=0
        self.hit_by_bank={bank:0 for bank in self.banks}
        self.body_def_redirects=0
        self.bodyconv_redirects=0

    def _find(self,name):
        if (self.root/name).is_file():return self.root/name
        for cand in self.root.iterdir():
            if cand.name.lower()==name:return cand
        return self.root/name

    def resolve(self, body:int)->tuple[int,int,int]:
        """Return (mul_bank, graphic_id, optional body.def hue)."""
        hue=0
        bd=self.body_def.get(body)
        if bd is not None:
            body,hue=bd
        conv=self.bodyconv.get(body)
        if conv and conv[0] in self.banks:
            return conv[0],conv[1],hue
        return 1,body,hue

    def resolve_equipment_id(self,wearer_body:int,equipment_body:int)->int:
        return self.equipconv.get((wearer_body,equipment_body),equipment_body)

    @lru_cache(maxsize=1024)
    def get(self,body:int,action:int,direction:int)->tuple[AnimationFrame,...]|None:
        bank,graphic,_hue=self.resolve(body)
        if graphic!=body:self.body_def_redirects+=int(body in self.body_def)
        if bank!=1:self.bodyconv_redirects+=1
        # Resolve to the prescribed MUL bank when a conversion exists.
        # Explicit mapped bank may be missing; no speculative sweep.
        bank_data=self.banks.get(bank)
        i=index_for(graphic,action,direction,bank)
        if i is not None and bank_data:
            index_file,mul_file,index_size,mul_size=bank_data
            if (i+1)*12<=index_size:
                index_file.seek(i*12)
                raw=index_file.read(12)
                if len(raw)==12:
                    off,length,_=struct.unpack('<iii',raw)
                    if off>=0 and 520<=length<=32_000_000 and off+length<=mul_size:
                        mul_file.seek(off)
                        frames=decode_animation_group(mul_file.read(length))
                        self.mul_hits+=1
                        self.hit_by_bank[bank]=self.hit_by_bank.get(bank,0)+1
                        return frames
        # UOP fallback should only use exact resolved graphic, not an unrelated body.
        # AnimationSequence remaps apply to UOP action groups, not legacy MUL.
        substituted=self.sequence.get(graphic).get(action,action)
        frames=self.uop.get(graphic,substituted,direction)
        if frames:
            self.uop_hits+=1
            return frames
        self.not_found+=1
        return None

    def close(self):
        self.get.cache_clear()
        for idx,mul,_,_ in self.banks.values():idx.close();mul.close()
        self.uop.close()


def facing_to_stored(direction:int)->tuple[int,bool]:
    # Legacy UO asset orientation (OrionUO GetAnimDirection, v99 audit).
    return ((3,True),(2,True),(1,True),(0,False),(1,False),(2,False),(3,False),(4,False))[direction&7]


def select_frame(frames:tuple[AnimationFrame,...], t_ms:int, started_ms:int,frame_delay_ms:int=125)->AnimationFrame:
    if not frames:raise ValueError('Empty animation')
    frame=(max(0,t_ms-started_ms)//frame_delay_ms)%len(frames)
    return frames[frame]


def mirrored_frame(frame:AnimationFrame,mirror:bool)->AnimationFrame:
    if not mirror:return frame
    return AnimationFrame(ImageOps.mirror(frame.image),frame.image.width-frame.center_x,frame.center_y)
