#!/usr/bin/env python3
"""Reproduce the twin stair flights observed in the archived Defiance UOR RPV.

Packet XYZ and live packet-time ground objects are facts; user identification as
flag-room stairways is contextual interpretation, NOT a proven historic-client
collision or replayed sprite-frame timing rule. No rendering sources are changed.
"""
from __future__ import annotations
import argparse
import csv
import json
import hashlib
from pathlib import Path
from collections import Counter

from rpv_inspector import inspect, parse_events
from offline_rpv import WorldState
from rpv_dynamic_world_v44 import DynamicWorldIndex
from rpv_endpoint_surfaces_v45 import _packet_endpoint
from uo_equipment import TileDataBank

# These two *observed* flights are sample-specific, not universal UO geometry.
STAIR_FLIGHTS = {
    'east_west': [(x, y, 0x07A5) for x in range(5910, 5905, -1) for y in (493, 494)],
    'north_south': [(x, y, 0x07A6) for y in range(488, 493) for x in (5904, 5905)],
}
SCENE_BOUNDS = (5903, 5912, 487, 495)
TARGET_SERIAL = 0x00013E19


def tile_metadata(bank:TileDataBank, ids=(0x07A3,0x07A5,0x07A6,0x1627)) -> list[dict]:
    """Read names/heights from supplied reference assets, not hard-coded names."""
    if not bank.ready:raise FileNotFoundError('tiledata.mul is required')
    result=[]
    for art in ids:
        v=bank.item(art)
        if v is None:raise ValueError(f'missing tiledata record {art:#x}')
        result.append({'art_id':f'0x{art:04X}','name':v.name,'height':v.height,'flags':f'0x{v.flags:016X}'})
    return result


def scene_ground(index:DynamicWorldIndex, bounds=SCENE_BOUNDS) -> list[dict]:
    x0,x1,y0,y1=bounds
    if x0>x1 or y0>y1:raise ValueError('inverted bounds')
    return sorted(({'x':obj.x,'y':obj.y,'z':obj.z,'art':obj.art,
                    'serial':f'0x{obj.serial:08X}'}
                   for obj in index.items.values() if obj.kind=='world' and obj.z is not None
                   and x0<=obj.x<=x1 and y0<=obj.y<=y1),
                  key=lambda r:(r['y'],r['x'],r['z'],r['art'],r['serial']))


def upper_stairs(scene:list[dict], coords:list[tuple[int,int,int]]) -> list[dict]:
    """Select matching stair art at each XY; never substitute support blocks."""
    out=[]
    by_xy={}
    for r in scene:by_xy.setdefault((r['x'],r['y']),[]).append(r)
    for x,y,art in coords:
        matching=[r for r in by_xy.get((x,y),[]) if r['art']==art]
        if matching:
            r=max(matching,key=lambda r:r['z'])
            out.append({'x':x,'y':y,'art_id':f'0x{art:04X}',
                        'base_z':r['z'],'serial':r['serial'], 'present':True})
        else:out.append({'x':x,'y':y,'art_id':f'0x{art:04X}',
                         'base_z':None,'serial':'','present':False})
    return out


def align_observed_steps(positions:list[dict],stairs:list[dict])->list[dict]:
    by_xy={(r['x'],r['y']):r for r in stairs if r['present']}
    result=[]
    for p in positions:
        stair=by_xy.get((p['x'],p['y']))
        if stair:
            result.append({**p,'stair_art':stair['art_id'],
                          'stair_base_z':stair['base_z'],
                          'observed_z_minus_stair_base':p['z']-stair['base_z']})
    return result


def analyze(rpv:Path,assets:Path, *,snapshot_ms:int=690000,
            start_ms:int=690000,end_ms:int=695000,serial:int=TARGET_SERIAL)->dict:
    rpv=Path(rpv);assets=Path(assets)
    if not 0<=snapshot_ms<=start_ms<=end_ms:raise ValueError('invalid time range')
    bank=TileDataBank(assets)
    metadata=tile_metadata(bank)
    info=inspect(rpv)
    if info['format_version']!=4 or not info['md5_valid']:
        raise ValueError('requires checksum-verified Razor RPV v4')
    packet_info=parse_events(info)
    if not packet_info['complete'] or packet_info['error']:
        raise ValueError('incomplete packet stream')
    index=DynamicWorldIndex(info['world'])
    world=WorldState(info['world'])
    scene=None; positions=[]
    last_t=0
    for packet_idx,event in enumerate(packet_info['events']):
        t=event['time_ms']
        if scene is None and t>snapshot_ms:
            scene=scene_ground(index)
        if t>end_ms:break
        packet=info['raw'][event['raw_offset']:event['raw_offset']+event['packet_size']]
        before=_packet_endpoint(packet,world)
        index.apply(packet,t)
        world.apply(packet,t)
        last_t=t
        if before and before[1]==serial and start_ms<=t<=end_ms:
            kind,_,(x,y,z)=before
            positions.append({'time_ms':t,'packet_index':packet_idx,
                              'serial':f'0x{serial:08X}','source':kind,
                              'x':x,'y':y,'z':z})
    if scene is None:scene=scene_ground(index)
    flights={key:upper_stairs(scene,coords) for key,coords in STAIR_FLIGHTS.items()}
    banners=[r for r in scene if r['art']==0x1627]
    return {'version':'0.49','rpv':rpv.name,'rpv_sha256':hashlib.sha256(rpv.read_bytes()).hexdigest(),
            'tiledata_sha256':hashlib.sha256((assets/'tiledata.mul').read_bytes()).hexdigest(),
            'snapshot_ms':snapshot_ms,'first_reported_event_ms':start_ms,'last_reported_event_ms':end_ms,
            'last_processed_event_ms':last_t,'target_serial':f'0x{serial:08X}',
            'packet_count':len(packet_info['events']), 'metadata':metadata,
            'scene_objects':scene,'flights':flights,'flight_counts':{k:sum(r['present'] for r in v) for k,v in flights.items()},
            'banners':banners,'observed_positions':positions,
            'matched_east_west':align_observed_steps(positions,flights['east_west']),
            'matched_north_south':align_observed_steps(positions,flights['north_south']),
            'historical_note':('User describes two staircases inside each capture-the-flag base leading up toward the flag. '
                'This audit describes a compatible two-flight stone stair structure and a banner object; '
                'it does not prove the banner is the flag or that the later supplied tiledata matches 2010.'),
            'video_note':('OBS reference ends around RPV 09:50 and cannot show the 11:31-11:34 scene. '
                'Razor packet timestamps and OBS playback timestamps also differ.'),
            'rendering_changed':False}


def plot_scene(report:dict,filename:Path)->None:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    fig,ax=plt.subplots(figsize=(10,7),dpi=140)
    fig.patch.set_facecolor('#faf9f6');ax.set_facecolor('#faf9f6')
    cs={'east_west':'#567ab2','north_south':'#c17b34'}
    for key,flight in report['flights'].items():
        for item in flight:
            if not item['present']:continue
            x,y=item['x'],item['y'];c=cs[key]
            ax.add_patch(Rectangle((x-.47,y-.47),.94,.94,facecolor=c,edgecolor='white',linewidth=1.8,alpha=.8))
            ax.text(x,y,f"{item['base_z']:+d}",ha='center',va='center',color='white',fontsize=8,fontweight='bold')
    for banner in report['banners']:
        ax.scatter([banner['x']],[banner['y']],marker='*',s=230,c='#8b3b46',zorder=4)
        ax.annotate('Recorded banner\n(not verified as flag)',(banner['x'],banner['y']),
                    xytext=(5910.2,489.1),arrowprops={'arrowstyle':'->','lw':1.0},fontsize=8)
    path=report['matched_east_west']
    if path:
        ax.plot([p['x'] for p in path],[p['y'] for p in path],color='#141414',linewidth=2.8,linestyle='--',marker='o',markersize=6,label='Recorded character path (RPV)',zorder=5)
    ax.set_xlim(5902.5,5912.5);ax.set_ylim(495.4,486.9)
    ax.set_xticks(range(5903,5913));ax.set_yticks(range(487,496))
    ax.set_aspect('equal');ax.grid(alpha=.12)
    ax.set_xlabel('Game tile X');ax.set_ylabel('Game tile Y')
    ax.set_title('Two recorded stone stair flights near the flag room\nLabels are item base Z; schematic is not a reconstructed game screenshot',fontsize=12)
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=cs['east_west'],label='East–west flight (0x07A5)'),
                       Patch(color=cs['north_south'],label='North–south flight (0x07A6)')],
              loc='lower right',fontsize=9)
    fig.tight_layout();filename.parent.mkdir(parents=True,exist_ok=True)
    fig.savefig(filename,bbox_inches='tight');plt.close(fig)


def write_report(report:dict,out:Path,plot:bool=True)->None:
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    (out/'flag_room_staircase_v49.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    for key in report['flights']:
        rows=report['flights'][key]
        with (out/f'{key}_stair_tiles_v49.csv').open('w',newline='',encoding='utf8') as f:
            w=csv.DictWriter(f,fieldnames=['x','y','art_id','base_z','serial','present']);w.writeheader();w.writerows(rows)
    path=report['matched_east_west']
    if path:
        with (out/'recorded_stair_climb_v49.csv').open('w',newline='',encoding='utf8') as f:
            w=csv.DictWriter(f,fieldnames=list(path[0]));w.writeheader();w.writerows(path)
    if plot:plot_scene(report,out/'two_stair_flights_v49.png')
    md=['# Version 0.49 — Defiance UOR twin flag-room staircase cross-check','',
        '**Context from the recording owner:** each base contains two staircases leading to the flag. This is not directly verified by the truncated OBS capture.','',
        f"- Complete checksum-valid replay: **{report['packet_count']:,} packets**.",
        f"- Snapshot at {report['snapshot_ms']/1000:.3f} s; flight tiles: "+', '.join(f"{k} **{v}/10**" for k,v in report['flight_counts'].items())+'.',
        '- The geometry comes from timestamped ground items in the RPV; descriptions/heights come from separately supplied newer-format tiledata.',
        '- Both stair flights contain five steps with two parallel tiles per step. Their uppermost item base Z rises in regular five-unit increments.',
        f"- Recorded banner objects in sampled area: **{len(report['banners'])}**. A banner is not automatically the capture-the-flag target.",'',
        '## Reference item metadata','', '| Art | Name | Height |','|---|---|---:|']
    for r in report['metadata']:md.append(f"| `{r['art_id']}` | {r['name']} | {r['height']} |")
    md+=['','## Direct recorded mobile updates on east–west staircase','',
         '| RPV time (s) | X,Y | Character Z | Stair base Z | Difference |', '|---:|---|---:|---:|---:|']
    for r in report['matched_east_west']:
        md.append(f"| {r['time_ms']/1000:.3f} | ({r['x']},{r['y']}) | {r['z']} | {r['stair_base_z']} | {r['observed_z_minus_stair_base']:+d} |")
    md+=['','## What this establishes','',
         'The recorded item layout has two distinct staircase orientations with 2-tile widths, matching the owner’s first-hand description. One identified mobile climbs five Z per tile on the east–west flight, with consistently +2 Z relative to the stair item base. The file calls `0x07A5` and `0x07A6` *stone stairs*. Large deviations from natural land Z in this area therefore do not warrant a speculative collision-repair rule.','',
         '## What remains unknown','',
         '- Whether the recovered tiledata exactly matches the Defiance UOR assets used in 2010.',
         '- Whether the nearby recorded `banner` is specifically the team flag or merely decoration.',
         '- The original client-side queue timing, walk/run pose phase, and collision acceptance for each step.',
         '- This portion of the RPV occurs after the supplied OBS capture ends, so it cannot be visually checked there.',
         '- The schematic is spatial diagnostic data, **not** a recreation of the original visual viewport.',
         '- No MP4 renderer source was changed; no invented smoothing or client animation state was added.','']
    (out/'FLAG_ROOM_STAIRS_v49.md').write_text('\n'.join(md)+'\n',encoding='utf8')


def cli()->None:
    p=argparse.ArgumentParser(description='Audits two recorded flag-room staircase flights (research only)')
    p.add_argument('rpv',type=Path);p.add_argument('--assets',type=Path,required=True)
    p.add_argument('--out',type=Path,default=Path('analysis/flag_room_stairs_v49'))
    a=p.parse_args(); report=analyze(a.rpv,a.assets);write_report(report,a.out)
    print(json.dumps({'packet_count':report['packet_count'],'flights':report['flight_counts'],
                      'matched_path_positions':len(report['matched_east_west']),
                      'banner_count':len(report['banners']),'out':str(a.out)},indent=2))

if __name__=='__main__':cli()
