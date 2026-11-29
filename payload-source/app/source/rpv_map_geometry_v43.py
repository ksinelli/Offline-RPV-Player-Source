#!/usr/bin/env python3
"""Offline UO map/static provenance and replay-coordinate audit (v0.43).

The UOP map blocks and MUL statics are read-only reference resources; their
historical Defiance UOR provenance is NOT proven. This tool DOES NOT decide
whether a move is legal, replay the client's 4096-bucket live-object table, or
change the MP4 renderer. Only direct 0x20 packet Z values are compared with
terrain as authoritative packet Z values; 0x97 Z is carried-forward/inferred.
"""
from __future__ import annotations
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import struct

from offline_rpv import read_snapshot
from rpv_inspector import inspect, parse_events
from rpv_movement_cadence_v30 import movement_row, MOVEMENT_IDS
from uo_assets import UopArchive, MapSource
from uo_equipment import TileDataBank

MAP_BLOCK_BYTES = 196
STATIC_INDEX_BYTES = 12
STATIC_RECORD_BYTES = 7
UOP_CHUNK_BLOCKS = 4096


class ResourceAuditError(ValueError):
    pass


def dimensions_from_static_index(root:Path, height:int=4096)->tuple[int,int]:
    """Infer map width from statics-index RECORD COUNT, never from filenames."""
    p=Path(root)/'staidx0.mul'
    if height <= 0 or height % 8:raise ResourceAuditError('height must be a positive multiple of 8')
    if not p.is_file():raise ResourceAuditError('staidx0.mul is required to infer map width')
    n=p.stat().st_size
    if n%STATIC_INDEX_BYTES:raise ResourceAuditError('staidx0.mul has a truncated index record')
    nblocks=n//STATIC_INDEX_BYTES
    if nblocks%(height//8):raise ResourceAuditError('static index block count is inconsistent with map height')
    width=(nblocks//(height//8))*8
    if width <= 0 or width%8:raise ResourceAuditError('invalid derived map width')
    return width,height


def static_index_profile(root:Path,width:int,height:int)->dict:
    """Validate EVERY 12-byte static index against statics0.mul byte bounds."""
    root=Path(root)
    index=root/'staidx0.mul'; statics=root/'statics0.mul'
    if not index.is_file() or not statics.is_file():
        raise ResourceAuditError('both staidx0.mul and statics0.mul are required')
    if width<=0 or height<=0 or width%8 or height%8:
        raise ResourceAuditError('map dimensions must be positive multiples of eight')
    expected=width*height//64
    data=index.read_bytes()
    if len(data)!=expected*STATIC_INDEX_BYTES:
        raise ResourceAuditError(f'expected {expected} static index records; found {len(data)//12} or a partial record')
    size=statics.stat().st_size
    counts=Counter();max_record_len=0; malformed_examples=[]
    for block_id,(offset,length,extra) in enumerate(struct.iter_unpack('<iii',data)):
        if offset==-1 and length==-1:
            counts['empty_blocks']+=1;continue
        if offset<0 or length<=0 or length%STATIC_RECORD_BYTES or offset+length>size:
            counts['malformed_blocks']+=1
            if len(malformed_examples)<5:
                malformed_examples.append({'block':block_id,'offset':offset,'length':length})
            continue
        counts['populated_blocks']+=1
        counts['static_objects']+=length//STATIC_RECORD_BYTES
        max_record_len=max(max_record_len,length)
    return {'indexed_blocks':expected,'index_size_bytes':len(data),
            'statics_size_bytes':size,'empty_blocks':counts['empty_blocks'],
            'populated_blocks':counts['populated_blocks'],
            'static_objects':counts['static_objects'],
            'malformed_blocks':counts['malformed_blocks'],
            'malformed_examples':malformed_examples,
            'max_block_bytes':max_record_len,'structurally_valid':counts['malformed_blocks']==0}


def map_archive_profile(root:Path,width:int,height:int)->dict:
    """Check all required UOP virtual chunks and their decoded block lengths."""
    root=Path(root)
    uopfile=root/'map0LegacyMUL.uop'
    mulfile=root/'map0.mul'
    blocks=(width//8)*(height//8)
    if mulfile.is_file():
        actual=mulfile.stat().st_size
        return {'kind':'MUL','required_blocks':blocks,'total_expected_raw_bytes':blocks*MAP_BLOCK_BYTES,
                'raw_bytes':actual,'valid':actual==blocks*MAP_BLOCK_BYTES,
                'note':'Legacy MUL is present; file provenance is not independently proven.'}
    if not uopfile.is_file():raise ResourceAuditError('need map0.mul or map0LegacyMUL.uop')
    archive=UopArchive(uopfile)
    expected=(blocks+UOP_CHUNK_BLOCKS-1)//UOP_CHUNK_BLOCKS
    missing=[];wrong=[];compressed=Counter()
    for chunk_id in range(expected):
        name=f'build/map0legacymul/{chunk_id:08d}.dat'
        raw=archive.get(name)
        remaining=blocks-chunk_id*UOP_CHUNK_BLOCKS
        required_bytes=min(UOP_CHUNK_BLOCKS,remaining)*MAP_BLOCK_BYTES
        if raw is None:missing.append(chunk_id)
        elif len(raw)!=required_bytes:
            wrong.append({'chunk':chunk_id,'expected':required_bytes,'actual':len(raw)})
        else:compressed['valid_chunks']+=1
    # Some archives include a trailing 196-byte sentinel chunk. Its presence
    # does not make it an additional map block in the declared dimensions.
    trailing=archive.get(f'build/map0legacymul/{expected:08d}.dat')
    return {'kind':'UOP','archive_entries':len(archive.entries),'required_blocks':blocks,
            'required_chunks':expected,'valid_chunks':compressed['valid_chunks'],
            'missing_chunks':missing,'invalid_chunk_lengths':wrong,
            'trailing_chunk_bytes':len(trailing) if trailing is not None else None,
            'total_expected_raw_bytes':blocks*MAP_BLOCK_BYTES,
            'valid':not missing and not wrong,
            'note':'Decoded chunks use legacy map-block bytes, but UOP is NOT a drop-in resource for the original 5.0.8.3 client and historical identity is unverified.'}


def profile_assets(root:Path, width:int|None=None, height:int=4096)->dict:
    root=Path(root)
    if width is None:width,height=dimensions_from_static_index(root,height)
    statics=static_index_profile(root,width,height)
    map_profile=map_archive_profile(root,width,height)
    try:
        tile=TileDataBank(root)
        tiledata={'present':tile.ready,'format':tile.format,'entries':tile.item_groups*32 if tile.ready else None}
    except ValueError as e:
        tiledata={'present':(root/'tiledata.mul').is_file(),'format':'unknown','error':str(e)}
    return {'width':width,'height':height,'map':map_profile,'statics':statics,
            'tiledata':tiledata,
            'usable_for_offline_coordinate_sampling':map_profile['valid'] and statics['structurally_valid'],
            'historical_shard_asset_identity_verified':False,
            'client_5083_supports_uop_as_legacy_mul_without_conversion':False}


def select_anchors(rows:list[dict],num:int)->list[dict]:
    """Deterministic, time-spread index selection, always includes endpoints."""
    if num<=0:raise ValueError('num must be positive')
    if len(rows)<=num:return list(rows)
    if num==1:return [rows[0]]
    return [rows[(i*(len(rows)-1))//(num-1)] for i in range(num)]


def audit_anchors(map_source:MapSource,anchors:list[dict],radius:int=2)->dict:
    if radius<0 or radius>12:raise ValueError('radius must be 0..12 tiles')
    samples=[];delta=Counter()
    for anchor in anchors:
        x,y,z=anchor['xyz']
        land=map_source.terrain(x,y)
        neighbors=map_source.static_area(x-radius,y-radius,x+radius,y+radius)
        z_confirmed=anchor['z_source'] in ('0x20_recorded','rpv_snapshot_recorded')
        d=z-land.z if z_confirmed and land else None
        if d is not None:delta[d]+=1
        samples.append({'time_ms':anchor['time_ms'],'packet':anchor['packet'],
                        'x':x,'y':y,'packet_or_carried_z':z,'z_source':anchor['z_source'],
                        'terrain_art_id':land.art_id if land else None,
                        'terrain_z':land.z if land else None,'recorded_z_minus_terrain_z':d,
                        'nearby_static_count':len(neighbors),
                        'distinct_static_graphics':len({s.art_id for s in neighbors}),
                        'static_z_min':min((s.z for s in neighbors),default=None),
                        'static_z_max':max((s.z for s in neighbors),default=None)})
    return {'samples':samples,'compared_z_count':sum(delta.values()),
            'exact_terrain_height_matches':delta[0],
            'nonmatching_recorded_z':sum(c for d,c in delta.items() if d!=0),
            'recorded_height_differences':{str(d):c for d,c in sorted(delta.items())},
            'interpretation':'Exact Z agreement is structural corroboration only; higher or lower Z may represent terrain slopes or buildings, not a file mismatch or invalid movement.'}


def replay_player_anchors(rpv:Path,selected:int=32)->tuple[list[dict],dict]:
    info=inspect(rpv)
    if not info.get('md5_valid'):raise ResourceAuditError('RPV MD5 checksum mismatch')
    parsed=parse_events(info)
    if not parsed['complete']:raise ResourceAuditError(f'incomplete RPV packets: {parsed["error"]}')
    player,mobiles,_items=read_snapshot(info['world'])
    positions={serial:(mobile.x,mobile.y,mobile.z) for serial,mobile in mobiles.items()}
    p=mobiles[player]
    anchors=[{'time_ms':0,'packet':'snapshot','xyz':(p.x,p.y,p.z),'z_source':'rpv_snapshot_recorded'}]
    all_direct=[];all_derived=[]
    for event in parsed['events']:
        packet_id=int(event['packet_id'],16)
        if packet_id not in MOVEMENT_IDS:continue
        pkt=info['raw'][event['raw_offset']:event['raw_offset']+event['packet_size']]
        row=movement_row(event['time_ms'],pkt,player,positions)
        if packet_id==0x20:
            all_direct.append({'time_ms':row['time_ms'],'packet':'0x20','xyz':tuple(row['xyz']),
                               'z_source':'0x20_recorded'})
        elif packet_id==0x97:
            all_derived.append({'time_ms':row['time_ms'],'packet':'0x97',
                                'xyz':tuple(row['xyz']),'z_source':'carried_forward_not_observed'})
    anchors.extend(select_anchors(all_direct,min(selected,len(all_direct))))
    anchors.extend(select_anchors(all_derived,min(max(1,selected//2),len(all_derived))))
    anchors.sort(key=lambda x:(x['time_ms'],x['packet']))
    return anchors, {'md5_verified':True,'packet_count':len(parsed['events']),
                     'player_serial':f'0x{player:08X}',
                     'direct_0x20_anchor_count':len(all_direct),
                     'projected_0x97_anchor_count':len(all_derived),
                     'rpv_sha256':hashlib.sha256(Path(rpv).read_bytes()).hexdigest()}


def run_audit(rpv:Path,root:Path,selected:int=32,radius:int=2,width:int|None=None,height:int=4096)->dict:
    profile=profile_assets(root,width,height)
    if not profile['usable_for_offline_coordinate_sampling']:
        raise ResourceAuditError('asset indexes/chunks did not pass structural checks')
    chosen,replay=replay_player_anchors(rpv,selected)
    m=MapSource(root,facet=0,width=profile['width'],height=profile['height'])
    try:
        checked=audit_anchors(m,chosen,radius)
    finally:m.close()
    # Analyze ALL directly reported player Z heights, not just selected anchors.
    all_direct,_=replay_player_anchors(rpv,100000)
    direct_only=[a for a in all_direct if a['z_source'] in ('0x20_recorded','rpv_snapshot_recorded')]
    m=MapSource(root,facet=0,width=profile['width'],height=profile['height'])
    distinct_direct=list({tuple(a['xyz']):a for a in direct_only}.values())
    try:
        full_direct=audit_anchors(m,direct_only,0)
        unique_direct=audit_anchors(m,distinct_direct,0)
    finally:m.close()
    return {'version':'0.43','asset_profile':profile,'replay':replay,
            'sampled':checked,'direct_position_height_comparison':{
                k:full_direct[k] for k in ('compared_z_count','exact_terrain_height_matches',
                    'nonmatching_recorded_z','recorded_height_differences','interpretation')},
            'distinct_direct_position_comparison':{
                k:unique_direct[k] for k in ('compared_z_count','exact_terrain_height_matches',
                    'nonmatching_recorded_z','recorded_height_differences')},
            'limits':['UOP map and MUL static data may come from different client builds or shard versions.',
                      'MUL static geometry does not reconstruct the client spatial-object bucket state.',
                      'A 0x97 step is not proof of queue admission or visual position and its Z is projected.',
                      'Only snapshot and 0x20 carry independently recorded player Z in this audit.',
                      'This is NOT a passability or collision outcome test, and MP4 rendering is unchanged.']}


def write_report(report:dict,out_dir:Path)->None:
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/'geometry_audit_v43.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    rows=report['sampled']['samples']
    with (out_dir/'rpv_map_anchors_v43.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]) if rows else [])
        if rows:w.writeheader();w.writerows(rows)
    p=report['asset_profile'];a=report['direct_position_height_comparison'];u=report['distinct_direct_position_comparison']; r=report['replay']
    lines=['# v0.43 — RPV world-coordinate terrain/static resource comparison','',
        '**Scope:** structural verification and spatial cross-reference. No original-client collision decision is claimed.','',
        f"- Map source: **{p['map']['kind']}**; map dimensions: **{p['width']} × {p['height']}**",
        f"- Required map chunks: **{p['map'].get('required_chunks','n/a')}**; valid: **{p['map'].get('valid_chunks','n/a')}**",
        f"- Indexed static blocks: **{p['statics']['indexed_blocks']:,}**; populated: **{p['statics']['populated_blocks']:,}**",
        f"- Indexed static-object records: **{p['statics']['static_objects']:,}**; malformed blocks: **{p['statics']['malformed_blocks']}**",
        f"- Tiledata layout: **{p['tiledata']['format']}** (not proven compatible with the historical client's collision flags)",
        f"- RPV checksum verified; parsed **{r['packet_count']:,}** packets and **{r['direct_0x20_anchor_count']}** direct 0x20 player-position updates.",
        f"- All direct player Z anchors (including initial snapshot): **{a['compared_z_count']}**; same as modern UOP terrain Z: **{a['exact_terrain_height_matches']}**; different: **{a['nonmatching_recorded_z']}**.",
        f"- Distinct recorded (x, y, z) positions: **{u['compared_z_count']}**; same terrain Z: **{u['exact_terrain_height_matches']}**; different: **{u['nonmatching_recorded_z']}** (deduplicates repeat packet positions).",
        '', '## Sampled anchor coordinates', '',
        '| RPV ms | Source | x | y | recorded / carried z | terrain z | exact Z difference | statics ± radius |',
        '|---:|---|---:|---:|---:|---:|---:|---:|']
    for s in rows:
        zdelta=s['recorded_z_minus_terrain_z']
        lines.append(f"| {s['time_ms']} | {s['packet']} | {s['x']} | {s['y']} | {s['packet_or_carried_z']} | {s['terrain_z']} | {zdelta if zdelta is not None else 'not compared'} | {s['nearby_static_count']} |")
    lines.extend(['','## Interpretation and caveats','']+[f'- {x}' for x in report['limits']]+['',
        '**Warning:** A higher or lower packet Z may be valid due to buildings, stairs, terrain transitions, or client physics. It does not prove asset corruption.','',
        'The UOP stores legacy-sized map blocks readable offline; the 5.0.8.3 executable still expects map0.mul by filename. No copyrighted map/static payload is distributed in this release.',''])
    (out_dir/'geometry_audit_v43.md').write_text('\n'.join(lines),encoding='utf-8')


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('rpv',type=Path)
    p.add_argument('assets',type=Path)
    p.add_argument('--out',type=Path,default=Path('analysis/map_geometry_v43'))
    p.add_argument('--selected',type=int,default=32)
    p.add_argument('--radius',type=int,default=2)
    p.add_argument('--height',type=int,default=4096)
    args=p.parse_args(argv)
    if args.selected<1 or args.selected>400: p.error('--selected must be 1..400')
    report=run_audit(args.rpv,args.assets,args.selected,args.radius,height=args.height)
    write_report(report,args.out)
    print(json.dumps({'output':str(args.out),'asset_profile':report['asset_profile'],
                      'direct_position_height_comparison':report['direct_position_height_comparison'],
                      'distinct_direct_position_comparison':report['distinct_direct_position_comparison']},indent=2))


if __name__=='__main__':main()
