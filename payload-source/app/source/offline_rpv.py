#!/usr/bin/env python3
"""Experimental offline Razor RPV playback and *diagnostic* MP4 renderer.

The visual output is an animated protocol/world-state debug visualization, NOT
Ultima Online game artwork. Requires real UO assets and an asset-aware renderer
for a faithful MP4. It does not start or require a UO client or Razor process.

Verified with a Razor RPV v4 recording from 2010. Packet field definitions
follow the legacy UO packet protocol; unknown packets are ignored and counted.
"""
from __future__ import annotations
import argparse
import collections
import dataclasses
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from typing import Optional

from PIL import Image, ImageDraw, ImageFont
from rpv_inspector import inspect, parse_events, read_dotnet_string, FormatError
from rpv_historical_animation import AnimationCommand, decode_animation_command


def be16(b, n): return int.from_bytes(b[n:n+2], 'big')
def be32(b, n): return int.from_bytes(b[n:n+4], 'big')
def signed8(b): return b-256 if b>=128 else b

@dataclasses.dataclass
class Mobile:
    serial: int
    x: int
    y: int
    z: int
    body: int = 400
    hue: int = 0
    direction: int = 0
    flags: int = 0
    notoriety: int = 0
    name: str = ''
    hits: int = 0
    hits_max: int = 0
    last_move_ms: int = -100000
    move_from: tuple[float, float, float] | None = None
    last_step_interval_ms: int | None = None
    movement_run_flag_known: bool = True
    anim_action: int | None = None
    anim_start_ms: int = -100000
    anim_command: AnimationCommand | None = None
    equipment: dict[int, int] = dataclasses.field(default_factory=dict)  # wearable layer -> item serial
    snapshot_equipment: tuple[int, ...] = ()

@dataclasses.dataclass
class Item:
    serial: int
    x: int
    y: int
    z: int
    art: int
    amount: int = 1
    hue: int = 0
    flags: int = 0
    direction: int = 0
    parent: int = 0
    name: str = ''
    layer: int = 0


@dataclasses.dataclass(frozen=True)
class VisualEffect:
    kind: int
    source_serial: int
    target_serial: int
    graphic: int
    source_x: int
    source_y: int
    source_z: int
    target_x: int
    target_y: int
    target_z: int
    speed: int
    duration: int
    fixed_direction: bool
    explodes: bool
    hue: int
    render_mode: int
    start_ms: int

    @property
    def lifetime_ms(self) -> int:
        # Preliminary approximation until genuine ClassicUO timing is matched.
        return max(250, min(3000, self.duration * 60))

def decode_c0_effect(packet: bytes, start_ms: int) -> VisualEffect:
    """Classic 36-byte 0xC0 graphical-effect packet (big-endian fields)."""
    if len(packet) != 36 or packet[0] != 0xC0:
        raise ValueError('Expected a 36-byte graphical-effect packet')
    return VisualEffect(
        packet[1],be32(packet,2),be32(packet,6),be16(packet,10),
        be16(packet,12),be16(packet,14),signed8(packet[16]),
        be16(packet,17),be16(packet,19),signed8(packet[21]),
        packet[22],packet[23],bool(packet[26]),bool(packet[27]),
        be32(packet,28),be32(packet,32),start_ms)

def read_snapshot(world: bytes):
    """Razor v4 SaveState: parse player, mobiles and items with parent references."""
    p=0
    def take(fmt):
        nonlocal p
        sz=struct.calcsize('<'+fmt)
        if p+sz>len(world): raise FormatError('Truncated snapshot at '+str(p))
        val=struct.unpack_from('<'+fmt,world,p);p+=sz
        return val[0] if len(val)==1 else val
    def entity():
        return take('IiiiH')  # serial,x,y,z,hue
    def mobile():
        nonlocal p
        serial,x,y,z,hue=entity()
        body,direction=take('HB')
        name,p=read_dotnet_string(world,p)
        notoriety,flags,hits_max,hits,facet,ec=take('BBHHBi')
        if ec<0 or ec>5000:raise FormatError('Bad equipment count')
        refs=() if ec==0 else (take('I'),) if ec==1 else tuple(take(f'{ec}I'))
        return Mobile(serial,x,y,z,body,hue,direction,flags,notoriety,name,hits,hits_max,snapshot_equipment=refs)
    def item():
        nonlocal p
        serial,x,y,z,hue=entity()
        art,amount,direction,flags,layer=take('HHBBB')
        name,p=read_dotnet_string(world,p)
        parent,contents=take('Ii')
        if contents<0 or contents>10000:raise FormatError('Bad item count')
        if contents:take(f'{contents}I')
        revision=take('i')
        if revision:
            n=take('H');p+=n
            if p>len(world):raise FormatError('Truncated house packet')
        return Item(serial,x,y,z,art,amount,hue,flags,direction,parent,name,layer)
    player=mobile()
    take('7H');take('3B');take('I');take('H')
    sc=take('B')
    if sc>100:raise FormatError('Bad skill count')
    if sc:take(f'{sc*7}s')
    take('HHBBibBHBB')
    patches=world[p-1]
    if patches>100:raise FormatError('Bad patch count')
    if patches:take(f'{patches}I')
    mobiles={player.serial:player};items={}
    while p<len(world):
        kind=take('B')
        if kind==0:
            it=item();items[it.serial]=it
        elif kind==1:
            m=mobile();mobiles[m.serial]=m
        else:raise FormatError('Unknown snapshot type '+str(kind))
    if p!=len(world):raise FormatError('Snapshot alignment error')
    for it in items.values():
        if it.parent in mobiles and it.layer:
            mobs=mobiles[it.parent]
            mobs.equipment[it.layer]=it.serial
    for mob in mobiles.values():
        # Ensure no snapshot item was incorrectly associated via parent/layer.
        actual=set(mob.equipment.values())
        if actual != set(mob.snapshot_equipment):
            raise FormatError(f'Snapshot equipment association mismatch for mobile {mob.serial:08X}')
    return player.serial,mobiles,items

# UO's eight isometric movement directions: north, NE, east, SE, south, SW, west, NW.
DIRECTIONS=((0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1))

# Packet-authoritative scene positions.  We deliberately DO NOT generate
# artificial between-packet linear interpolation.  This is the baseline for
# measuring authentic old-client cadence; not a final claim of exact timing.
DEFAULT_MOTION_WINDOW_MS = 0


def visual_mobile_position(m: Mobile, t_ms: int):
    """Use the position recorded by Razor; do not fabricate transitional poses."""
    return float(m.x), float(m.y), float(m.z)


def assign_mobile_position(m: Mobile, x: int, y: int, z: int, t_ms: int,
                           *, recorded_step: bool = True):
    """Apply a network-authoritative coordinate, without interpolating.

    Only actual movement updates should advance the FALLBACK walking-pose
    timestamp. An 0x78 incoming mobile packet is a world-state snapshot,
    *not* proof of an animated walking/running step. If the snapshot corrects
    coordinates, invalidate any stale fallback movement phase instead.
    """
    changed = (x,y,z)!=(m.x,m.y,m.z)
    if changed and recorded_step:
        gap=t_ms-m.last_move_ms
        m.last_step_interval_ms=gap if 0<gap<=800 else None
        m.last_move_ms=t_ms
    elif changed:
        m.last_move_ms=-100000
        m.last_step_interval_ms=None
    m.x,m.y,m.z=x,y,z
    m.move_from=None


class WorldState:
    def __init__(self, raw_world:bytes):
        self.player_serial,self.mobiles,self.items=read_snapshot(raw_world)
        self.sound_events=0
        self.effect_events=0
        self.localized_messages=0
        self.animation_events=0
        self.chat_events=0
        self.music_events=0
        self.movement_events=0
        self.packet_counts=collections.Counter()
        self.decode_errors=collections.Counter()
        self.chat=[]
        self.time_ms=0
        self.equipment_updates=0
        self.incoming_equipment_records=0
        self.effects: list[VisualEffect] = []

    @property
    def player(self): return self.mobiles[self.player_serial]

    def _unequip_serial(self, serial: int):
        old = self.items.get(serial)
        if old and old.parent in self.mobiles:
            equipment = self.mobiles[old.parent].equipment
            if equipment.get(old.layer) == serial:
                del equipment[old.layer]

    def _equip_item(self, serial: int, graphic: int, layer: int,
                    owner_serial: int, hue: int):
        mob = self.mobiles.get(owner_serial)
        if mob is None:
            mob = Mobile(owner_serial, 0, 0, 0)
            self.mobiles[owner_serial] = mob
        self._unequip_serial(serial)
        replaced = mob.equipment.get(layer)
        if replaced is not None and replaced != serial:
            self.items.pop(replaced, None)
        mob.equipment[layer] = serial
        self.items[serial] = Item(serial, mob.x, mob.y, mob.z, graphic,
                                  hue=hue, parent=owner_serial, layer=layer)

    @staticmethod
    def decode_incoming_equipment(packet: bytes):
        """0x78 tail: serial, graphic, layer, optional hue when graphic bit 15 set.

        The stream ends with a zero serial. Reject malformed tails rather than
        silently shifting field offsets for subsequent equipment records.
        """
        if len(packet) < 23 or packet[0] != 0x78 or be16(packet, 1) != len(packet):
            raise ValueError('Invalid incoming mobile packet')
        pos, entries = 19, []
        while True:
            if pos + 4 > len(packet):
                raise ValueError('Missing incoming equipment terminator')
            serial = be32(packet, pos);pos += 4
            if serial == 0:
                if pos != len(packet):
                    raise ValueError('Bytes after incoming equipment terminator')
                return entries
            if pos + 3 > len(packet):
                raise ValueError('Truncated incoming equipment record')
            graphic = be16(packet, pos);layer=packet[pos+2];pos += 3
            hue=0
            if graphic & 0x8000:
                if pos + 2 > len(packet):
                    raise ValueError('Truncated incoming equipment hue')
                hue=be16(packet,pos);pos+=2
            entries.append((serial,graphic&0x7fff,layer,hue))
            if len(entries) > 64:
                raise ValueError('Unreasonable incoming equipment count')

    def apply(self, packet:bytes, t:int):
        self.time_ms=t
        typ=packet[0];self.packet_counts[f'0x{typ:02X}']+=1
        try:
            if typ==0x77 and len(packet)==17: # mobile moving
                serial=be32(packet,1);m=self.mobiles.get(serial)
                had_prior_position=m is not None
                if not m:
                    m=Mobile(serial,0,0,0);self.mobiles[serial]=m
                m.body=be16(packet,5)
                # An unseen mobile has no prior on-screen tile; do not animate
                # a fictitious step from the synthetic (0, 0, 0) baseline.
                assign_mobile_position(m,be16(packet,7),be16(packet,9),signed8(packet[11]),t,
                                       recorded_step=had_prior_position)
                m.direction=packet[12]
                m.movement_run_flag_known=True
                m.hue=be16(packet,13);m.flags=packet[15];m.notoriety=packet[16]
                self.movement_events+=1
            elif typ==0x78 and len(packet)>=23: # mobile incoming including equipment
                serial=be32(packet,3);m=self.mobiles.get(serial)
                if not m:
                    m=Mobile(serial,0,0,0);self.mobiles[serial]=m
                m.body=be16(packet,7)
                assign_mobile_position(m,be16(packet,9),be16(packet,11),signed8(packet[13]),t,
                                       recorded_step=False)
                m.direction=packet[14]
                m.movement_run_flag_known=True
                m.hue=be16(packet,15);m.flags=packet[17];m.notoriety=packet[18]
                entries=self.decode_incoming_equipment(packet)
                for old in list(m.equipment.values()):
                    self.items.pop(old,None)
                m.equipment.clear()
                for serial,graphic,layer,hue in entries:
                    self._equip_item(serial,graphic,layer,m.serial,hue)
                self.incoming_equipment_records+=len(entries)
            elif typ==0x20 and len(packet)==19: # player state / authoritative reposition, NOT a step
                serial=be32(packet,1);m=self.mobiles.get(serial)
                if not m:
                    m=Mobile(serial,0,0,0);self.mobiles[serial]=m
                m.body=be16(packet,5);m.hue=be16(packet,8);m.flags=packet[10]
                # Original client 5.0.8.3: 0x20 -> 0x41E490 -> 0x41E230;
                # that path writes the player's authoritative XYZ and refreshes
                # world view (0x501070), rather than dispatching a walking step.
                # Treat like a snapshot: update XYZ, but do not start a stride.
                assign_mobile_position(m,be16(packet,11),be16(packet,13),signed8(packet[18]),t,
                                       recorded_step=False)
                m.direction=packet[17]
                m.movement_run_flag_known=True
            elif typ==0x97 and len(packet)==2: # server tells the player to move
                dx,dy=DIRECTIONS[packet[1]&7]
                assign_mobile_position(self.player,self.player.x+dx,self.player.y+dy,self.player.z,t)
                self.player.direction=packet[1]
                # 0x97 carries direction but lacks explicit walk/run state.
                self.player.movement_run_flag_known=False
                self.movement_events+=1
            elif typ==0x2E and len(packet)==15: # worn equipment update
                serial=be32(packet,1)
                graphic=be16(packet,5)
                layer=packet[8]
                owner=be32(packet,9)
                hue=be16(packet,13)
                self._equip_item(serial,graphic,layer,owner,hue)
                self.equipment_updates+=1
            elif typ==0x1D and len(packet)==5: # remove object
                serial=be32(packet,1)
                self._unequip_serial(serial)
                self.items.pop(serial,None)
                if serial!=self.player_serial:
                    old=self.mobiles.pop(serial,None)
                    if old:
                        for eq in old.equipment.values():self.items.pop(eq,None)
            elif typ==0x1A: # legacy world-item packet with optional fields
                it=self.decode_world_item(packet)
                self._unequip_serial(it.serial)
                self.items[it.serial]=it
            elif typ==0x98 and len(packet)>8: # mobile name response, not all variants
                serial=be32(packet,3)
                if serial in self.mobiles:
                    self.mobiles[serial].name=packet[7:].split(b'\x00',1)[0].decode('ascii','replace')
            elif typ==0x54:self.sound_events+=1
            elif typ==0x6D:self.music_events+=1
            elif typ==0xC0:
                self.effect_events+=1
                self.effects.append(decode_c0_effect(packet,t))
            elif typ in (0xC1,0xCC):self.localized_messages+=1  # localized messages, not graphics
            elif typ==0x6E:
                self.animation_events+=1
                if len(packet)==14:
                    m=self.mobiles.get(be32(packet,1))
                    if m:
                        m.anim_action=be16(packet,5)
                        m.anim_start_ms=t
                        m.anim_command=decode_animation_command(packet,t)
            elif typ in (0x1C,0xAE):
                self.chat_events+=1
                msg=self.decode_chat(packet)
                if msg:
                    self.chat.append((t,msg))
                    self.chat=self.chat[-12:]
        except (IndexError,ValueError,struct.error,UnicodeError) as ex:
            self.decode_errors[f'0x{typ:02X}']+=1

    @staticmethod
    def decode_world_item(p:bytes)->Item:
        """Pre-Stygian-Abyss 0x1A dynamic packet (optional high-bit fields)."""
        if len(p)<14:raise ValueError('short item packet')
        k=3
        serial=be32(p,k);k+=4
        art=be16(p,k);k+=2
        amount=1
        if serial&0x80000000:
            amount=be16(p,k);k+=2
        if art&0x8000:
            art=((art&0x7fff)+p[k])&0xffff;k+=1
        x=be16(p,k);k+=2
        y=be16(p,k);k+=2
        direction=0
        if x&0x8000:
            direction=p[k];k+=1
        z=signed8(p[k]);k+=1
        hue=0;flags=0
        if y&0x8000:
            hue=be16(p,k);k+=2
        if y&0x4000:
            flags=p[k];k+=1
        if k!=len(p):raise ValueError(f'0x1A decode position {k} != length {len(p)}')
        return Item(serial&0x7fffffff,x&0x7fff,y&0x3fff,z,art,amount,hue,flags,direction)

    @staticmethod
    def decode_chat(p:bytes)->str:
        if p[0]==0x1C and len(p)>=45:
            name=p[14:44].split(b'\x00',1)[0].decode('latin1','replace')
            text=p[44:].split(b'\x00',1)[0].decode('latin1','replace').strip()
        elif p[0]==0xAE and len(p)>=48:
            name=p[18:48].split(b'\x00',1)[0].decode('latin1','replace')
            raw=p[48:]
            text=raw.decode('utf-16-be','replace').strip('\x00\r\n ')
        else:return ''
        if len(text)>80:text=text[:77]+'...'
        return f'{name}: {text}' if text else ''

    def stats(self):
        return {'time_ms':self.time_ms,'player':dataclasses.asdict(self.player),
                'mobiles':len(self.mobiles),'items':len(self.items),
                'sound_events':self.sound_events,'music_packets':self.music_events,
                'effect_events':self.effect_events,'localized_messages':self.localized_messages,'animation_events':self.animation_events,
                'chat_events':self.chat_events,'movement_events':self.movement_events,
                'equipment_updates':self.equipment_updates,
                'incoming_equipment_records':self.incoming_equipment_records,
                'equipped_items':sum(len(m.equipment) for m in self.mobiles.values()),
                'graphical_effect_records':len(self.effects),
                'packet_counts':dict(self.packet_counts),'decode_errors':dict(self.decode_errors)}


def fonts():
    root='/usr/share/fonts/truetype/dejavu'
    try:return (ImageFont.truetype(root+'/DejaVuSans.ttf',14),
                ImageFont.truetype(root+'/DejaVuSans-Bold.ttf',16),
                ImageFont.truetype(root+'/DejaVuSans.ttf',12))
    except OSError:return (ImageFont.load_default(),)*3

class DebugRenderer:
    """No copyrighted game sprites included; diamonds and labels are diagnostic."""
    def __init__(self, width=960, height=540):
        self.w=width;self.h=height
        self.font,self.heading,self.small=fonts()

    def draw(self,s:WorldState,frame_time_ms:int,total_ms:int)->Image.Image:
        w,h=self.w,self.h
        im=Image.new('RGB',(w,h),(12,18,25));d=ImageDraw.Draw(im)
        # Fixed camera follows current player, purely for visibility, not authentic UO camera behavior.
        player=s.player;cx=w//2;cy=int(h*.49)
        tile_w=34;tile_h=17
        def point(x,y,z=0):
            dx=x-player.x;dy=y-player.y
            return (cx+(dx-dy)*tile_w//2,cy+(dx+dy)*tile_h//2-(z-player.z)*2)
        # Ground: symbolically rendered diamonds with tile coordinates.
        for yy in range(player.y-19,player.y+20):
            for xx in range(player.x-19,player.x+20):
                sx,sy=point(xx,yy)
                if -tile_w<sx<w+tile_w and -tile_h<sy<h+tile_h:
                    shade=32+(((xx*31+yy*17)&3)*3)
                    d.polygon([(sx,sy-tile_h//2),(sx+tile_w//2,sy),
                               (sx,sy+tile_h//2),(sx-tile_w//2,sy)],
                              fill=(shade,shade+4,shade+1),outline=(46,50,46))
        # Mark ground items as plain small glyphs. Without art and map geometry this
        # cannot show actual walls, roofs, stairs or terrain.
        ground_items=[i for i in s.items.values() if i.parent==0 and
                      abs(i.x-player.x)<22 and abs(i.y-player.y)<22]
        for i in sorted(ground_items,key=lambda o:(o.x+o.y,o.z)):
            x,y=point(i.x,i.y,i.z)
            if 0<=x<w and 0<=y<h:
                col=(102,124,110) if i.art%5 else (130,105,101)
                d.rectangle((x-3,y-5,x+3,y+2),fill=col,outline=(25,33,29))
        # Mobile positions from packet data, not guessed from the OBS footage.
        for m in sorted(s.mobiles.values(),key=lambda o:(o.x+o.y,o.z)):
            x,y=point(m.x,m.y,m.z)
            if not (15<x<w-15 and 15<y<h-15):continue
            me=m.serial==s.player_serial
            col=(252,192,70) if me else ((217,107,107) if m.notoriety in (4,5) else (114,186,135))
            d.ellipse((x-7,y-15,x+7,y),fill=col,outline=(22,28,27),width=2)
            dx,dy=DIRECTIONS[m.direction&7]
            d.line((x,y-7,x+(dx-dy)*5,y-7+(dx+dy)*3),fill=(27,29,34),width=2)
            label=m.name or f'#{m.serial:08X}'
            bbox=d.textbbox((0,0),label,font=self.small)
            lx=x-(bbox[2]-bbox[0])//2
            d.rectangle((lx-3,y-30,lx+bbox[2]+3,y-16),fill=(7,11,16))
            d.text((lx,y-30),label,font=self.small,fill=(247,218,131) if me else (194,238,192))
        # Diagnostic overlay intentionally separates this from actual UO gameplay video.
        d.rectangle((0,0,w,64),fill=(8,14,21))
        d.text((18,9),'RPV OFFLINE PLAYBACK — DIAGNOSTIC RENDER',font=self.heading,fill=(241,237,223))
        d.text((18,36),'No UO graphics assets used; geometric placeholders only',font=self.small,fill=(168,180,194))
        t=frame_time_ms/1000
        d.text((w-195,12),f'{int(t//60):02d}:{int(t%60):02d} / {int(total_ms//60000):02d}:{int((total_ms//1000)%60):02d}',font=self.heading,fill=(224,231,231))
        d.rectangle((0,h-64,w,h),fill=(8,14,21))
        d.text((18,h-55),f'Arch Enemy   tile ({player.x}, {player.y}, {player.z})   mobiles: {len(s.mobiles)}   items: {len(s.items)}',font=self.font,fill=(214,227,227))
        d.text((18,h-32),f'Packets: {sum(s.packet_counts.values()):,}    Moves: {s.movement_events:,}    Effects: {s.effect_events:,}    Sounds: {s.sound_events:,} (not played)',font=self.small,fill=(168,186,200))
        recent=[(t,msg) for t,msg in s.chat if 0<=frame_time_ms-t<6000][-4:]
        if recent:
            panel_x=max(5,w-455)
            d.rectangle((panel_x,69,w-8,82+17*len(recent)),fill=(9,15,20),outline=(58,68,68))
            for j,(_,msg) in enumerate(recent):
                d.text((panel_x+8,75+17*j),msg[:62],font=self.small,fill=(230,222,180))
        return im


def run(args):
    rpv=Path(args.input)
    info=inspect(rpv)
    if info['format_version']!=4:raise RuntimeError('Diagnostic renderer currently supports RPV v4 only')
    if not info['md5_valid']:raise RuntimeError('RPV integrity checksum failed; refusing to render')
    result=parse_events(info)
    if not result['complete']:raise RuntimeError('Packet parse incomplete: '+str(result['error']))
    events=result['events']
    world=WorldState(info['world'])
    start_ms=max(0,round(args.start*1000))
    end_ms=min(info['duration_ms'],start_ms+round(args.seconds*1000))
    if start_ms>=end_ms:raise ValueError('Start time outside RPV')
    raw=info['raw'];idx=0
    # Packet time is authoritative. Fast-forward by state changes, not by sleeping.
    while idx<len(events) and events[idx]['time_ms']<start_ms:
        e=events[idx];world.apply(raw[e['raw_offset']:e['raw_offset']+e['packet_size']],e['time_ms']);idx+=1
    renderer=DebugRenderer(args.width,args.height)
    count=math.ceil((end_ms-start_ms)*args.fps/1000)
    if args.png:
        t=start_ms
        while idx<len(events) and events[idx]['time_ms']<=t:
            e=events[idx];world.apply(raw[e['raw_offset']:e['raw_offset']+e['packet_size']],e['time_ms']);idx+=1
        renderer.draw(world,t,info['duration_ms']).save(args.png)
        print('Wrote snapshot:',args.png)
    if args.mp4:
        if not shutil.which('ffmpeg'):
            raise RuntimeError('FFmpeg missing; install FFmpeg and make ffmpeg available on PATH')
        cmd=['ffmpeg','-hide_banner','-loglevel','error','-y','-f','rawvideo',
             '-vcodec','rawvideo','-pix_fmt','rgb24','-s',f'{args.width}x{args.height}',
             '-r',str(args.fps),'-i','-','-an','-c:v','libx264','-preset','ultrafast',
             '-crf','24','-pix_fmt','yuv420p','-movflags','+faststart',str(args.mp4)]
        proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            for frame in range(count):
                t=min(end_ms,start_ms+round(frame*1000/args.fps))
                while idx<len(events) and events[idx]['time_ms']<=t:
                    e=events[idx]
                    world.apply(raw[e['raw_offset']:e['raw_offset']+e['packet_size']],e['time_ms']);idx+=1
                im=renderer.draw(world,t,info['duration_ms'])
                proc.stdin.write(im.tobytes())
                if (frame+1)%max(1,(args.fps*10))==0:
                    print(f'Rendered {(frame+1)/args.fps:.0f}s of {(count/args.fps):.0f}s',flush=True)
            proc.stdin.close();err=proc.stderr.read();status=proc.wait()
        except (BrokenPipeError,KeyboardInterrupt):
            proc.kill();raise
        if status:raise RuntimeError('ffmpeg failed: '+err.decode('utf8','replace')[-1000:])
        print('Wrote diagnostic MP4:',args.mp4)
    if args.json:
        metadata={'recording':{'player':info['player'],'shard':info['shard'],
                               'rpv_format':info['format_version'],
                               'duration_ms':info['duration_ms'],
                               'total_packet_count':len(events)},
                  'render':{'start_ms':start_ms,'end_ms':end_ms,'fps':args.fps,
                            'frames':count,'type':'DIAGNOSTIC (no UO artwork)'},
                  'world_state':world.stats()}
        Path(args.json).write_text(json.dumps(metadata,indent=2),encoding='utf-8')
        print('Wrote state:',args.json)


def cli():
    ap=argparse.ArgumentParser(description='RPV -> diagnostic MP4 without running UO client. NOT a faithful UO renderer.')
    ap.add_argument('input',help='An original Razor RPV v4 file')
    ap.add_argument('--mp4',type=Path,help='Write debug animation MP4 using FFmpeg')
    ap.add_argument('--png',type=Path,help='Save an isometric debug snapshot at the start offset')
    ap.add_argument('--json',type=Path,help='Save world/packet state diagnostics')
    ap.add_argument('--start',type=float,default=0,help='Start position in RPV seconds')
    ap.add_argument('--seconds',type=float,default=12,help='Length of preview in seconds')
    ap.add_argument('--fps',type=int,default=12)
    ap.add_argument('--width',type=int,default=960)
    ap.add_argument('--height',type=int,default=540)
    args=ap.parse_args()
    if not (1<=args.fps<=120):ap.error('fps must be 1-120')
    if args.width<240 or args.height<180 or args.width%2 or args.height%2:
        ap.error('width and height must be even and at least 240x180')
    if args.seconds<=0:ap.error('seconds must be positive')
    if not (args.mp4 or args.png or args.json):ap.error('choose at least one output')
    run(args)
if __name__=='__main__':cli()
