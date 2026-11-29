#!/usr/bin/env python3
"""Inventory the worn-graphics requirements from an RPV (assets optional).

Produces one CSV per distinct graphic ID with how often it appears and its
observed layers/hue IDs. Supplying UO assets adds TileData animation links.
"""
from __future__ import annotations
import argparse,csv,collections
from pathlib import Path
from rpv_inspector import inspect,parse_events
from offline_rpv import WorldState
from uo_equipment import TileDataBank


def summarize_equipment(rpv:Path,assets:Path | None=None,format:str='auto'):
    info=inspect(rpv)
    if info['format_version']!=4 or not info['md5_valid']:
        raise ValueError('Requires an intact version-4 RPV')
    parsed=parse_events(info)
    if not parsed['complete']:raise ValueError('Incomplete packet timeline')
    world=WorldState(info['world'])
    rows=collections.defaultdict(lambda:{'events':0,'layers':set(),'hues':set()})
    def collect(item,layer):
        if not item:return
        row=rows[item.art];row['events']+=1;row['layers'].add(layer);row['hues'].add(item.hue)
    for mob in world.mobiles.values():
        for layer,serial in mob.equipment.items():collect(world.items.get(serial),layer)
    raw=info['raw']
    for e in parsed['events']:
        if e['packet_id'] not in ('0x78','0x2E'):continue
        off=e['raw_offset'];size=e['packet_size']
        p=raw[off:off+size]
        # Only record newly announced gear, rather than repeatedly scanning
        # all already-equipped gear (which would inflate the frequencies).
        if p[0]==0x78:
            for _,graphic,layer,hue in WorldState.decode_incoming_equipment(p):
                row=rows[graphic];row['events']+=1;row['layers'].add(layer);row['hues'].add(hue)
        else:
            graphic=int.from_bytes(p[5:7],'big')
            layer=p[8];hue=int.from_bytes(p[13:15],'big')
            row=rows[graphic];row['events']+=1;row['layers'].add(layer);row['hues'].add(hue)
    tiles=TileDataBank(assets,format) if assets else None
    result=[]
    for graphic,r in sorted(rows.items(),key=lambda e:(-e[1]['events'],e[0])):
        meta=tiles.item(graphic) if tiles else None
        result.append({'item_graphic':f'{graphic:04X}',
                       'observed_equipment_records':r['events'],
                       'recorded_layers':';'.join(str(x) for x in sorted(r['layers'])),
                       'distinct_hues':len(r['hues']),
                       'tiledata_animation_id':meta.animation_id if meta else '',
                       'tiledata_name':meta.name if meta else '',
                       'animation_link_present':int(bool(meta and meta.animation_id)) if tiles and tiles.ready else ''})
    return result

if __name__=='__main__':
    ap=argparse.ArgumentParser(description='RPV equipment inventory without client playback')
    ap.add_argument('rpv',type=Path)
    ap.add_argument('--csv',type=Path,required=True)
    ap.add_argument('--assets',type=Path)
    ap.add_argument('--tiledata-format',choices=['auto','old','new'],default='auto')
    args=ap.parse_args()
    rows=summarize_equipment(args.rpv,args.assets,args.tiledata_format)
    with args.csv.open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=['item_graphic','observed_equipment_records','recorded_layers','distinct_hues','tiledata_animation_id','tiledata_name','animation_link_present'])
        w.writeheader();w.writerows(rows)
    print(f'Wrote {len(rows)} distinct wearable graphics to {args.csv}')
