"""Experimental classic UO equipment metadata, hue tables and layered-frame helpers.

No copyrighted game data is bundled. Reads files provided by a game asset owner.
The actual client chooses different occlusion orders by facing and body pose;
this provisional implementation exposes that limitation rather than claiming
pixel-equivalent rendering.

References:
  https://uo98.org/forums/viewtopic.php?t=719  (historical tiledata layout)
  https://www.pmx.it/uo.asp (legacy equipment animation index)
"""
from __future__ import annotations
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import struct

from PIL import Image

# Five groups of data per 32 item entries? The first 512 *LAND* blocks are
# present in both layouts, followed by 32-entry item blocks (4-byte header each).
LAND_GROUPS = 512
TILES_PER_GROUP = 32

@dataclass(frozen=True)
class EquipTile:
    graphic: int
    flags: int
    weight: int
    layer: int
    animation_id: int
    height: int
    name: str

class TileDataBank:
    """Read tiledata.mul old/new format; reject ambiguous/truncated files.

    This does not rewrite data; only item tiles are needed for RPV equipment.
    Standard layout: legacy 26-byte land/37-byte item records; modern layout:
    30-byte land/41-byte item records due to 64-bit tile flags.
    """
    def __init__(self, root: Path, fmt: str='auto'):
        self.path = Path(root)/'tiledata.mul'
        self.data = self.path.read_bytes() if self.path.exists() else b''
        self.ready = bool(self.data)
        self.format = None
        if not self.ready: return
        options=[]
        for key,flag_width in [('old',4),('new',8)]:
            land_size=flag_width+2+20
            item_size=flag_width+33
            start=LAND_GROUPS*(4+32*land_size)
            group_size=4+32*item_size
            remaining=len(self.data)-start
            if remaining>=group_size and remaining%group_size==0:
                groups=remaining//group_size
                if groups<=8192:options.append((key,flag_width,start,item_size,group_size,groups))
        if fmt not in ('auto','old','new'):raise ValueError('Invalid tiledata format')
        options=[o for o in options if fmt=='auto' or o[0]==fmt]
        if len(options)!=1:
            raise ValueError(f'Unknown/ambiguous tiledata.mul layout ({len(self.data)} bytes); specify --tiledata-format old/new')
        self.format,self.flag_width,self.start,self.entry_size,self.group_size,self.item_groups=options[0]

    @lru_cache(maxsize=1024)
    def item(self,graphic:int)->EquipTile | None:
        if not self.ready or not 0<=graphic<self.item_groups*32:return None
        offset=self.start+(graphic//32)*self.group_size+4+(graphic%32)*self.entry_size
        rec=self.data[offset:offset+self.entry_size]
        if len(rec)!=self.entry_size:return None
        flags=int.from_bytes(rec[:self.flag_width],'little')
        start=self.flag_width
        weight=rec[start]
        layer=rec[start+1]
        anim_id=struct.unpack_from('<H',rec,start+6)[0]
        height=rec[start+12]
        name=rec[start+13:start+33].split(b'\x00',1)[0].decode('latin1','replace')
        return EquipTile(graphic,flags,weight,layer,anim_id,height,name)


class HueBank:
    """Read hues.mul and provide a provisional color translation.

    Hue indices are 1-based, and the high bits can request partial hue;
    the grayscale-only semantics are approximated here pending actual client
    comparisons. Avoid applying to transparent pixels.
    """
    def __init__(self,root:Path):
        path=Path(root)/'hues.mul'
        self.data=path.read_bytes() if path.exists() else b''
        self.ready=bool(self.data)

    @lru_cache(maxsize=1024)
    def palette(self,hue:int) -> tuple[tuple[int,int,int],...] | None:
        idx=(hue&0x3fff)-1
        if idx<0 or not self.ready:return None
        group=idx//8;item=idx%8
        off=group*(4+8*88)+4+item*88
        if off+88>len(self.data):return None
        colors=struct.unpack_from('<32H',self.data,off)
        return tuple((((v>>10)&31)*255//31,((v>>5)&31)*255//31,(v&31)*255//31) for v in colors)

    def apply_hue(self,im:Image.Image,hue:int)->Image.Image:
        colors=self.palette(hue)
        if colors is None:return im
        pixels=bytearray(im.convert('RGBA').tobytes())
        partial=bool(hue&0x8000)
        for i in range(0,len(pixels),4):
            r,g,b,a=pixels[i:i+4]
            if not a:continue
            if partial and not (abs(r-g)<=12 and abs(g-b)<=12):continue
            # UO uses 5-bit value/intensity as its palette lookup. This is an
            # approximation based on max RGB brightness, not a verified shader.
            shade=min(31,max(r,g,b)*31//255)
            nr,ng,nb=colors[shade]
            pixels[i:i+3]=bytes((nr,ng,nb))
        return Image.frombytes('RGBA',im.size,bytes(pixels))

# Provisional compositing order only. Real ClassicUO order depends on direction
# and flags. The body is inserted after the behind-the-back equipment layers.
BEHIND_BODY = frozenset((20,21,25)) # cloak/backpack/mount (rough placeholders)

def equipment_render_plan(mob,items,tiledata:TileDataBank):
    """Return (layer, serial, equip_animation_body, hue) for drawable gear.

    Ignore unknown animation mappings rather than incorrectly drawing the
    backpack icon as wearable gear. Layer comes from RPV, not tiledata.
    """
    result=[]
    for layer,serial in sorted(getattr(mob,"equipment",{}).items()):
        obj=items.get(serial)
        if obj is None:continue
        meta=tiledata.item(obj.art)
        if meta is None or meta.animation_id==0:continue
        result.append((layer,serial,meta.animation_id,obj.hue))
    return result
