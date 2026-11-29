#!/usr/bin/env python3
"""Read-only dynamic-world/container provenance audit for Razor UO RPV v4.

This intentionally does NOT implement historic client collision/passability, map
identity, queued movement, or character animation.  Objects are candidates at
recorded grid locations, not a claim of solidity or visibility at render time.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
import csv
import json
from pathlib import Path
from typing import Iterator

from offline_rpv import WorldState, read_snapshot, be16, be32
from rpv_inspector import inspect, parse_events
from uo_assets import MapSource


class DynamicPacketError(ValueError):
    pass


@dataclass(frozen=True)
class TrackedItem:
    serial: int
    art: int
    x: int
    y: int
    z: int | None
    parent: int
    layer: int
    source: str
    kind: str            # world, contained, worn; not a passability classification
    last_time_ms: int


def container_record(data: bytes) -> TrackedItem:
    """19 or 20 bytes: serial, art, graphic offset, amount, x, y, optional grid index, parent, hue.

    Parent distinguishes a container-local position from a world coordinate.
    The graphic offset and optional grid index are *not* z-coordinates.
    """
    if len(data) not in (19,20):
        raise DynamicPacketError(f'expected 19- or 20-byte container record, got {len(data)}')
    serial=be32(data,0)
    parent=be32(data,13+len(data)-19)
    if serial==0 or parent==0:
        raise DynamicPacketError('container record requires nonzero item serial and parent')
    return TrackedItem(serial=serial,art=be16(data,4),x=be16(data,9),y=be16(data,11),
                       z=None,parent=parent,layer=0,source='',kind='contained',last_time_ms=0)


def decode_container_packet(packet: bytes) -> list[TrackedItem]:
    if not packet:raise DynamicPacketError('empty packet')
    if packet[0] == 0x25:
        if len(packet) not in (20,21):raise DynamicPacketError('0x25 must be 20 or 21 bytes')
        return [replace(container_record(packet[1:]),source='0x25')]
    if packet[0] == 0x3C:
        if len(packet)<5 or be16(packet,1)!=len(packet):
            raise DynamicPacketError('bad 0x3C header or size')
        count=be16(packet,3)
        width=next((w for w in (19,20) if len(packet)==5+w*count),None)
        if width is None:
            raise DynamicPacketError(f'0x3C count {count} inconsistent with {len(packet)}-byte packet')
        records=[replace(container_record(packet[5+i*width:5+(i+1)*width]),source='0x3C') for i in range(count)]
        if len({r.serial for r in records}) != len(records):
            raise DynamicPacketError('duplicate item serial in 0x3C list')
        return records
    raise DynamicPacketError('not a container packet')


class DynamicWorldIndex:
    """Read-only shadow index; the actual MP4 renderer is not modified."""
    def __init__(self, world_snapshot: bytes):
        _,mobiles,items=read_snapshot(world_snapshot)
        self.items: dict[int,TrackedItem]={}
        self.tiles: dict[tuple[int,int],set[int]]=defaultdict(set)
        self.counts=Counter()
        self.known_mobiles=set(mobiles)
        self.mobile_gear={serial:dict(m.equipment) for serial,m in mobiles.items()}
        self.transitions=Counter()
        self.examples: list[dict]=[]
        self.malformed_examples=[]
        self.seen_serials=set()
        self.max_ground=0
        self.initial_items=len(items)
        self.initial_ground=sum(i.parent==0 for i in items.values())
        for it in items.values():
            kind='world' if it.parent==0 else 'worn' if it.parent in mobiles and it.layer else 'contained'
            rec=TrackedItem(it.serial,it.art,it.x,it.y,it.z if kind=='world' else None,
                            it.parent,it.layer,'snapshot',kind,0)
            self._set(rec)
        self.removed_item_serials=set()

    @property
    def ground_count(self)->int:
        return sum(len(serials) for serials in self.tiles.values())

    def nearby(self,x:int,y:int,radius:int=0)->list[TrackedItem]:
        if radius<0 or radius>32:raise ValueError('radius must be between 0 and 32')
        return sorted((self.items[s] for ix in range(x-radius,x+radius+1)
                       for iy in range(y-radius,y+radius+1)
                       for s in self.tiles.get((ix,iy),())),key=lambda obj:obj.serial)

    def _forget_equipment(self,rec:TrackedItem):
        if rec.kind!='worn':return
        gear=self.mobile_gear.get(rec.parent)
        if gear is not None and gear.get(rec.layer)==rec.serial:
            del gear[rec.layer]

    def _remove(self,serial:int):
        old=self.items.pop(serial,None)
        if old is None:return None
        if old.kind=='world':
            bucket=self.tiles[(old.x,old.y)]
            bucket.discard(serial)
            if not bucket:del self.tiles[(old.x,old.y)]
        self._forget_equipment(old)
        return old

    def _set(self,rec:TrackedItem):
        old=self.items.get(rec.serial)
        if old:self._forget_equipment(old)
        if rec.kind=='worn':
            gear=self.mobile_gear.setdefault(rec.parent,{})
            replaced=gear.get(rec.layer)
            if replaced is not None and replaced!=rec.serial:
                self._remove(replaced)
                self.counts['worn_layer_replacements']+=1
            gear[rec.layer]=rec.serial
            self.known_mobiles.add(rec.parent)
        if old is not None and old.kind=='world':
            tile=(old.x,old.y); bucket=self.tiles[tile]
            bucket.discard(rec.serial)
            if not bucket: del self.tiles[tile]
        if rec.kind=='world': self.tiles[(rec.x,rec.y)].add(rec.serial)
        self.items[rec.serial]=rec
        if old is not None and old.kind != rec.kind:
            self.transitions[f'{old.kind}_to_{rec.kind}']+=1
            if len(self.examples)<20:self.examples.append({
                'serial':f'0x{rec.serial:08X}', 'from':old.kind,'to':rec.kind,
                'packet':rec.source,'time_ms':rec.last_time_ms})
        self.seen_serials.add(rec.serial)
        self.max_ground=max(self.max_ground,self.ground_count)

    def apply(self,packet: bytes,time_ms: int):
        if not packet: return
        kind=packet[0]
        if kind in (0x77,0x20) and len(packet)>=5:
            self.known_mobiles.add(be32(packet,1))
            return
        if kind not in (0x1A,0x1D,0x25,0x3C,0x2E,0x78):return
        self.counts[f'0x{kind:02X}_packets']+=1
        try:
            # Validate and decode complete incoming packets before mutation.
            if kind==0x1A:
                it=WorldState.decode_world_item(packet)
                if it.serial==0:raise DynamicPacketError('world item with zero serial')
                decoded=[TrackedItem(it.serial,it.art,it.x,it.y,it.z,0,0,'0x1A','world',time_ms)]
            elif kind in (0x25,0x3C):
                decoded=[replace(rec,last_time_ms=time_ms) for rec in decode_container_packet(packet)]
                self.counts['container_item_records']+=len(decoded)
            elif kind==0x2E:
                if len(packet)!=15:raise DynamicPacketError('0x2E must be 15 bytes')
                serial=be32(packet,1);owner=be32(packet,9)
                if not serial or not owner:raise DynamicPacketError('invalid worn item serial or owner')
                decoded=[TrackedItem(serial,be16(packet,5),0,0,None,owner,packet[8],
                                     '0x2E','worn',time_ms)]
            elif kind==0x78:
                owner=be32(packet,3)
                decoded=[TrackedItem(serial,art,0,0,None,owner,layer,'0x78','worn',time_ms)
                         for serial,art,layer,hue in WorldState.decode_incoming_equipment(packet)]
                self.counts['incoming_worn_records']+=len(decoded)
            else: # 0x1D
                if len(packet)!=5:raise DynamicPacketError('0x1D must be 5 bytes')
                serial=be32(packet,1)
                old=self._remove(serial)
                if old:
                    self.counts[f'removed_{old.kind}_items']+=1
                    self.removed_item_serials.add(serial)
                else:self.counts['removals_not_in_item_index']+=1
                if serial in self.known_mobiles:
                    for it_serial in list(self.mobile_gear.get(serial,{}).values()):
                        self._remove(it_serial)
                    self.mobile_gear.pop(serial,None)
                    self.known_mobiles.remove(serial)
                    self.counts['mobile_removals']+=1
                return
            if kind==0x78:
                # Incoming mobile is an authoritative equipment snapshot,
                # not a cumulative list. Clear the previous worn-layer map.
                for old_serial in list(self.mobile_gear.get(owner,{}).values()):
                    old=self.items.get(old_serial)
                    if old and old.kind=='worn' and old.parent==owner:
                        self._remove(old_serial)
                self.mobile_gear[owner]={}
                self.known_mobiles.add(owner)
            for it in decoded:self._set(it)
            self.counts[f'0x{kind:02X}_item_records']+=len(decoded)
        except (ValueError,IndexError) as ex:
            # This is deliberately not a successful decode. Preserve a bounded
            # diagnostic list, never present rejected records as world objects.
            self.counts[f'0x{kind:02X}_decode_errors']+=1
            if len(self.malformed_examples)<10:self.malformed_examples.append({
                'kind':f'0x{kind:02X}','time_ms':time_ms,'error':str(ex)})

    def validate_index(self):
        expected={(r.x,r.y,r.serial) for r in self.items.values() if r.kind=='world'}
        actual={(x,y,s) for (x,y),serials in self.tiles.items() for s in serials}
        if expected!=actual:
            raise AssertionError('ground-tile index inconsistent with current items')
        return True

    def summary(self)->dict:
        by_kind=Counter(i.kind for i in self.items.values())
        return {'initial_items':self.initial_items,'initial_ground':self.initial_ground,
                'current_items':len(self.items),'by_kind':dict(by_kind),
                'maximum_ground_count':self.max_ground,'unique_item_serials':len(self.seen_serials),
                'event_counts':dict(sorted(self.counts.items())),
                'transitions':dict(sorted(self.transitions.items())),
                'examples':self.examples,'decode_error_examples':self.malformed_examples,
                'ground_index_consistent':self.validate_index()}


def sample_dynamic_context(tracker: DynamicWorldIndex, state: WorldState, t_ms:int,
                           source:str, radius:int, map_source: MapSource|None)->dict:
    p=state.player
    ground=tracker.nearby(p.x,p.y,radius)
    fixed=map_source.static_area(p.x-radius,p.y-radius,p.x+radius,p.y+radius) if map_source else []
    terrain=map_source.terrain(p.x,p.y) if map_source else None
    mobiles=sum(m.serial!=p.serial and abs(m.x-p.x)<=radius and abs(m.y-p.y)<=radius
                for m in state.mobiles.values())
    return {'time_ms':t_ms,'source':source,'x':p.x,'y':p.y,'z':p.z,
            'ground_items_in_radius':len(ground),
            'ground_items_at_exact_tile':sum(obj.x==p.x and obj.y==p.y for obj in ground),
            'other_mobiles_in_radius':mobiles,
            'static_records_in_radius':len(fixed) if map_source else None,
            'terrain_z':terrain.z if terrain else None,
            'ground_item_examples':';'.join(f'{it.serial:08X}:{it.art:04X}' for it in ground[:5])}


def audit(rpv:Path,assets:Path|None=None, *, radius:int=2,
          max_anchor_rows:int=1000)->dict:
    if radius<0 or radius>12:raise ValueError('radius must be in 0..12')
    info=inspect(rpv)
    if info['format_version']!=4 or not info['md5_valid']:
        raise ValueError('requires checksum-verified Razor RPV format v4')
    parsed=parse_events(info)
    if not parsed['complete'] or parsed['error']:
        raise ValueError('RPV packet stream was not fully decoded')
    state=WorldState(info['world'])
    shadow=DynamicWorldIndex(info['world'])
    map_source=MapSource(Path(assets),facet=0,width=7168,height=4096) if assets else None
    anchors=[]
    try:
        anchors.append(sample_dynamic_context(shadow,state,0,'initial_snapshot',radius,map_source))
        for event in parsed['events']:
            packet=info['raw'][event['raw_offset']:event['raw_offset']+event['packet_size']]
            shadow.apply(packet,event['time_ms'])
            state.apply(packet,event['time_ms'])
            if packet[0]==0x20 and len(anchors)<max_anchor_rows:
                anchors.append(sample_dynamic_context(shadow,state,event['time_ms'],'0x20',radius,map_source))
        shadow.validate_index()
        return {'version':'0.44','rpv':Path(rpv).name,'packet_count':len(parsed['events']),
                'recording_duration_ms':info['duration_ms'],'radius':radius,
                'shadow':shadow.summary(),
                'anchor_rows':anchors,
                'anchor_summary':{'count':len(anchors),'with_ground_at_exact_tile':sum(x['ground_items_at_exact_tile']>0 for x in anchors),
                                  'with_ground_in_radius':sum(x['ground_items_in_radius']>0 for x in anchors),
                                  'with_fixed_static_in_radius':sum((x['static_records_in_radius'] or 0)>0 for x in anchors) if map_source else None},
                'renderer_baseline':{'current_items':len(state.items),
                                     'world_items':sum(i.parent==0 for i in state.items.values()),
                                     'decode_errors':dict(state.decode_errors)},
                'limits':['RPV 0x1A item coordinates are packet-authoritative; container 0x25/0x3C local x/y are NOT world positions.',
                          '0x3C is processed as explicitly listed objects only; absence from a list is NOT an inferred deletion.',
                          'A 0x1D removal for an unknown serial may refer to a mobile, not a missing item.',
                          'Original client collision flags, in-world object semantics, queue phase, visibility and historical map identity are unverified.',
                          'The audit does not infer whether objects block movement or modify the renderer.']}
    finally:
        if map_source:map_source.close()


def write_report(report:dict,destination:Path):
    destination=Path(destination);destination.mkdir(parents=True,exist_ok=True)
    (destination/'dynamic_world_v44.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    anchors=report['anchor_rows']
    with (destination/'player_dynamic_context_v44.csv').open('w',newline='',encoding='utf-8') as f:
        fields=list(anchors[0]) if anchors else []
        w=csv.DictWriter(f,fieldnames=fields)
        if fields:w.writeheader();w.writerows(anchors)
    sh=report['shadow'];c=sh['event_counts'];tr=sh['transitions']
    lines=['# RPV v0.44 — Dynamic item and spatial-context audit','',
           '**Scope:** reconstruct item identity and world/container/worn provenance from the supplied RPV. Not collision or movement emulation.','',
           f"- Fully parsed packets: **{report['packet_count']:,}**; checksum verified.",
           f"- Initial items: **{sh['initial_items']:,}**, ground: **{sh['initial_ground']:,}**.",
           f"- Unique item serials encountered: **{sh['unique_item_serials']:,}**.",
           f"- Current shadow items: **{sh['current_items']:,}**; by type: **{sh['by_kind']}**.",
           f"- Peak simultaneously tracked ground items: **{sh['maximum_ground_count']:,}**.",
           f"- Decoded container records: **{c.get('container_item_records',0):,}**, worn snapshot records: **{c.get('incoming_worn_records',0):,}**.",
           f"- Transitions: **{tr}**.",
           f"- Player baseline and explicit-position anchors: **{report['anchor_summary']['count']}**; with a tracked ground item at the same tile: **{report['anchor_summary']['with_ground_at_exact_tile']}**.",
           f"- Current baseline renderer item count (without container updates): **{report['renderer_baseline']['current_items']:,}**; ground items **{report['renderer_baseline']['world_items']:,}**. The difference is an audit finding, not proof each unmatched item is visually present.",
           '', '## Recorded object packet counts','',
           '| Observation | Count |','|---|---:|']
    lines.extend(f'| {k} | {v:,} |' for k,v in sorted(c.items()))
    lines+=['', '## Sampled direct player anchors','',
            '| RPV ms | Player XYZ | Ground items within radius | Ground items at same tile | Nearby statics |',
            '|---:|---|---:|---:|---:|']
    for r in anchors[::max(1,len(anchors)//18)][:19]:
        lines.append(f"| {r['time_ms']} | ({r['x']},{r['y']},{r['z']}) | {r['ground_items_in_radius']} | {r['ground_items_at_exact_tile']} | {r['static_records_in_radius'] if r['static_records_in_radius'] is not None else 'not supplied'} |")
    lines+=['','## Interpretation and limitations','']+[f'- {s}' for s in report['limits']]
    lines+=['','**No MP4 renderer or historical animation timing code is modified by v0.44.**','']
    (destination/'dynamic_world_v44.md').write_text('\n'.join(lines),encoding='utf-8')


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('rpv',type=Path)
    p.add_argument('--assets',type=Path,help='Optional original or recovered UO map/statics directory')
    p.add_argument('--out',type=Path,default=Path('analysis/dynamic_world_v44'))
    p.add_argument('--radius',type=int,default=2)
    args=p.parse_args(argv)
    result=audit(args.rpv,args.assets,radius=args.radius)
    write_report(result,args.out)
    print(json.dumps({'output':str(args.out),'packet_count':result['packet_count'],
                      'shadow':result['shadow'], 'anchor_summary':result['anchor_summary']},indent=2))


if __name__=='__main__':main()
