#!/usr/bin/env python3
"""Export exact packet-level worn equipment and 0xC0 effects from Razor RPV v4.

The CSVs record UO protocol identifiers; none of the graphics in this tool
are from the proprietary Ultima Online data files.
"""
from pathlib import Path
import argparse,csv
from rpv_inspector import inspect,parse_events
from offline_rpv import WorldState,decode_c0_effect,be32,be16


def export(rpv:Path,equipment_csv:Path,effects_csv:Path):
    info=inspect(rpv)
    if info['format_version']!=4 or not info['md5_valid']:
        raise ValueError('Requires intact Razor RPV v4')
    events=parse_events(info)
    if not events['complete']:raise ValueError('Incomplete packet stream')
    world=WorldState(info['world'])
    equipment_csv.parent.mkdir(parents=True,exist_ok=True)
    effects_csv.parent.mkdir(parents=True,exist_ok=True)
    eq_count=fx_count=0
    with equipment_csv.open('w',newline='',encoding='utf-8') as ef, effects_csv.open('w',newline='',encoding='utf-8') as ff:
        eq=csv.writer(ef);fx=csv.writer(ff)
        eq.writerow(['time_ms','source_packet','owner_serial','owner_name_at_event','item_serial','item_graphic','layer','hue'])
        fx.writerow(['time_ms','kind','source_serial','target_serial','graphic','source_x','source_y','source_z','target_x','target_y','target_z','speed','duration','hue','render_mode'])
        def write_eq(t,packet,owner,serial,graphic,layer,hue):
            nonlocal eq_count
            name=world.mobiles[owner].name if owner in world.mobiles else ''
            eq.writerow([t,packet,f'{owner:08X}',name,f'{serial:08X}',f'{graphic:04X}',layer,f'{hue:04X}'])
            eq_count+=1
        for mob in world.mobiles.values():
            for layer,serial in mob.equipment.items():
                it=world.items[serial]
                write_eq(0,'snapshot',mob.serial,serial,it.art,layer,it.hue)
        for event in events['events']:
            start=event['raw_offset'];n=event['packet_size'];p=info['raw'][start:start+n]
            if p[0]==0x78:
                owner=be32(p,3)
                entries=WorldState.decode_incoming_equipment(p)
                world.apply(p,event['time_ms'])
                for serial,art,layer,hue in entries:
                    write_eq(event['time_ms'],'0x78',owner,serial,art,layer,hue)
            elif p[0]==0x2E:
                world.apply(p,event['time_ms'])
                write_eq(event['time_ms'],'0x2E',be32(p,9),be32(p,1),be16(p,5),p[8],be16(p,13))
            elif p[0]==0xC0:
                e=decode_c0_effect(p,event['time_ms'])
                fx.writerow([e.start_ms,e.kind,f'{e.source_serial:08X}',f'{e.target_serial:08X}',f'{e.graphic:04X}',
                             e.source_x,e.source_y,e.source_z,e.target_x,e.target_y,e.target_z,e.speed,e.duration,
                             f'{e.hue:08X}',f'{e.render_mode:08X}'])
                fx_count+=1
                world.apply(p,event['time_ms'])
            else:world.apply(p,event['time_ms'])
    return eq_count,fx_count

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('rpv',type=Path)
    ap.add_argument('--equipment-csv',type=Path,default=Path('equipment.csv'))
    ap.add_argument('--effects-csv',type=Path,default=Path('effects.csv'))
    args=ap.parse_args()
    print('Exported equipment/effects records:',export(args.rpv,args.equipment_csv,args.effects_csv))
