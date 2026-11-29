#!/usr/bin/env python3
"""v0.45: packet-observed endpoint versus recovered terrain/object height candidates.

No collision passability, path legality, original-asset identity, or client queue
acceptance is asserted. In particular, packets 0x97 encode a direction only;
their converter-projected coordinates must NOT count as measured endpoint Z.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
from typing import Any

from offline_rpv import WorldState, be16, be32, signed8
from rpv_inspector import inspect, parse_events
from rpv_dynamic_world_v44 import DynamicWorldIndex
from uo_assets import MapSource
from uo_equipment import TileDataBank


def _height(tiles: TileDataBank | None, graphic: int) -> int | None:
    """Metadata height only. Tiledata provenance/passability are NOT verified."""
    if tiles is None or not tiles.ready:
        return None
    tile = tiles.item(graphic)
    return tile.height if tile is not None else None


def candidate(kind: str, art: int | None, base_z: int, *, height: int | None = None,
              serial: int | None = None) -> dict:
    if not isinstance(base_z, int):
        raise TypeError('height candidate base must be an integer')
    if height is not None and (type(height) is not int or height < 0 or height > 255):
        raise ValueError('item tiledata height must be a byte or absent')
    return {'kind': kind, 'art_id': art, 'serial':serial,
            'base_z':base_z,'item_height':height,
            'top_z':base_z+height if height is not None else (base_z if kind=='terrain' else None),
            'top_source': 'terrain' if kind=='terrain' else 'supplied_tiledata' if height is not None else None}


def compare_z(observed_z: int, candidates: list[dict]) -> dict:
    """Geometric comparisons ONLY; a height match does not imply standability."""
    matches=[]
    diffs=[]
    for obj in candidates:
        if obj['base_z']==observed_z:
            matches.append('terrain' if obj['kind']=='terrain' else obj['kind']+'_base')
        diffs.append(abs(observed_z-obj['base_z']))
        if obj['kind']!='terrain' and obj['top_z'] is not None:
            if obj['top_z']==observed_z:
                matches.append(obj['kind']+'_top')
            diffs.append(abs(observed_z-obj['top_z']))
    kinds=sorted(set(matches))
    return {'exact_elevation_sources':';'.join(kinds),
            'has_any_exact_candidate_elevation':bool(kinds),
            'number_of_elevation_source_types':len(kinds),
            'nearest_abs_z_difference':min(diffs) if diffs else None}


def context(x: int,y: int,z: int, shadow: DynamicWorldIndex,
            terrain_map: MapSource | None, tiles: TileDataBank | None, radius: int = 2) -> dict:
    if radius < 0 or radius>12:raise ValueError('radius must be 0..12')
    if not isinstance(z,int):raise TypeError('observed elevation required')
    ground=shadow.nearby(x,y,radius)
    same_ground=[g for g in ground if g.x==x and g.y==y]
    fixed=terrain_map.static_area(x-radius,y-radius,x+radius,y+radius) if terrain_map else []
    same_fixed=[s for s in fixed if s.x==x and s.y==y]
    land=terrain_map.terrain(x,y) if terrain_map else None
    candidates=[]
    if land:
        candidates.append(candidate('terrain',land.art_id,land.z))
    for o in same_fixed:
        candidates.append(candidate('static',o.art_id,o.z,height=_height(tiles,o.art_id)))
    for o in same_ground:
        if o.z is None:continue
        candidates.append(candidate('dynamic',o.art,o.z,height=_height(tiles,o.art),serial=o.serial))
    comparison=compare_z(z,candidates)
    exact=next((c for c in candidates if c['kind']=='terrain'),None)
    return {
        'x':x,'y':y,'observed_z':z,
        'terrain_z':exact['base_z'] if exact else None,
        'terrain_art':f"0x{exact['art_id']:04X}" if exact else None,
        'terrain_z_difference':z-exact['base_z'] if exact else None,
        'fixed_in_radius':len(fixed), 'ground_in_radius':len(ground),
        'same_tile_statics':len(same_fixed),'same_tile_ground_items':len(same_ground),
        'same_tile_candidates':len(candidates),
        'candidate_base_zs':';'.join(map(str,sorted(set(c['base_z'] for c in candidates))))[:240],
        'candidate_top_zs':';'.join(map(str,sorted(set(c['top_z'] for c in candidates if c['top_z'] is not None))))[:240],
        'same_tile_art_examples':';'.join(f"{c['kind']}:{c['art_id']:04X}" for c in candidates[1:5] if c['art_id'] is not None),
        'candidates_with_supplied_tiledata_height':sum(c['top_source']=='supplied_tiledata' for c in candidates),
        'candidates_missing_tiledata_height':sum(c['kind']!='terrain' and c['top_z'] is None for c in candidates),
        **comparison,
    }


def _packet_endpoint(packet:bytes,state:WorldState) -> tuple[str,int,tuple[int,int,int]] | None:
    """Only report directly encoded XYZ values, with 0x77 prior-position guard."""
    k=packet[0]
    if k==0x77 and len(packet)==17:
        serial=be32(packet,1)
        mob=state.mobiles.get(serial)
        xyz=(be16(packet,7),be16(packet,9),signed8(packet[11]))
        if mob is not None and (mob.x,mob.y,mob.z)!=xyz:
            return ('0x77_existing_mobile_changed', serial, xyz)
    elif k==0x20 and len(packet)==19:
        return ('0x20_explicit_player_xyz',be32(packet,1),
                (be16(packet,11),be16(packet,13),signed8(packet[18])))
    return None


def audit(rpv: Path, assets: Path | None = None, *, radius:int=2) -> dict:
    if radius<0 or radius>12:raise ValueError('radius must be 0..12')
    info=inspect(Path(rpv))
    if info['format_version']!=4 or not info['md5_valid']:
        raise ValueError('requires verified Razor RPV format v4')
    parsed=parse_events(info)
    if not parsed['complete'] or parsed['error']:
        raise ValueError('RPV packet sequence incomplete')
    state=WorldState(info['world'])
    shadow=DynamicWorldIndex(info['world'])
    root=Path(assets) if assets is not None else None
    terrain_map=MapSource(root,facet=0,width=7168,height=4096) if root else None
    tiles=TileDataBank(root) if root and (root/'tiledata.mul').is_file() else None
    rows=[];raw_counts=Counter();match_counts=Counter();seen_positions=set()
    try:
        def add(t: int, source: str, serial: int, xyz:tuple[int,int,int]):
            row=context(*xyz,shadow,terrain_map,tiles,radius)
            row.update({'time_ms':t,'source':source,'mobile_serial':f'0x{serial:08X}'})
            rows.append(row)
            match_counts[source+'_samples']+=1
            match_counts[source+'_any_exact_elevation']+=int(row['has_any_exact_candidate_elevation'])
            match_counts[source+'_terrain_equal']+=int(row['terrain_z_difference']==0) if row['terrain_z_difference'] is not None else 0
            match_counts[source+'_static_base_match']+=int('static_base' in row['exact_elevation_sources'].split(';'))
            match_counts[source+'_static_top_match']+=int('static_top' in row['exact_elevation_sources'].split(';'))
            match_counts[source+'_dynamic_base_match']+=int('dynamic_base' in row['exact_elevation_sources'].split(';'))
            match_counts[source+'_dynamic_top_match']+=int('dynamic_top' in row['exact_elevation_sources'].split(';'))
            match_counts[source+'_with_static_same_tile']+=int(row['same_tile_statics']>0)
            match_counts[source+'_with_ground_same_tile']+=int(row['same_tile_ground_items']>0)
            key=(source,serial,*xyz)
            if key not in seen_positions:
                seen_positions.add(key)
                match_counts[source+'_distinct_positions']+=1
                match_counts[source+'_distinct_any_exact_elevation']+=int(row['has_any_exact_candidate_elevation'])
                match_counts[source+'_distinct_terrain_equal']+=int(row['terrain_z_difference']==0) if row['terrain_z_difference'] is not None else 0
        p=state.player
        add(0,'snapshot_player',(p.serial),(p.x,p.y,p.z))
        for ev in parsed['events']:
            packet=info['raw'][ev['raw_offset']:ev['raw_offset']+ev['packet_size']]
            k=packet[0]
            if k in (0x20,0x77,0x78,0x97):raw_counts[f'0x{k:02X}']+=1
            if k==0x77 and len(packet)==17:
                s=be32(packet,1)
                if s not in state.mobiles:raw_counts['first_sighting_0x77_excluded']+=1
            endpoint=_packet_endpoint(packet,state)
            shadow.apply(packet,ev['time_ms'])
            state.apply(packet,ev['time_ms'])
            if endpoint:
                source,serial,xyz=endpoint
                add(ev['time_ms'],source,serial,xyz)
        shadow.validate_index()
        return {
            'version':'0.45','rpv':Path(rpv).name,'packet_count':len(parsed['events']),
            'recorded_ms':info['duration_ms'],'radius':radius,
            'asset_profile':{'map_supplied':terrain_map is not None,
                             'tiledata_supplied':bool(tiles and tiles.ready),
                             'tiledata_format':tiles.format if tiles and tiles.ready else None,
                             'historical_2010_asset_identity_verified':False},
            'raw_packet_counts':dict(raw_counts),
            'endpoint_summary':dict(sorted(match_counts.items())),
            'endpoint_rows':rows,
            'shadow_final':{'ground':shadow.ground_count,
                            'by_kind':shadow.summary()['by_kind'],
                            'index_consistent':True},
            'decoder_errors':dict(state.decode_errors),
            'limitations':[
                'Only 0x20 direct player XYZ, 0x77 changes to previously known mobiles, and initial player snapshot have directly observed packet Z.',
                '0x97 direction-only packets are EXCLUDED from endpoint elevation agreement, even when the old renderer projects an XY/Z.',
                '0x78 incoming snapshots, 0x77 first sightings, 0x20 correction and direction-only packets are not counted as traversed movement steps.',
                'Static and dynamic candidates are geometric elevations, not proof of collision, passability, legal step, or queue admission.',
                'Item top Z uses a supplied tiledata.mul whose exact 2010 shard provenance is UNVERIFIED; base-Z comparisons are independent of item height metadata.',
                'Candidate elevation coincidences may be accidental or involve unrelated decorative/vertical objects; negative results do not prove invalid movement.',
                'The historical client active object table, precise movement phase and private shard collision changes remain unknown.',
                'No renderer, MP4 frame generation, position timing, or animation logic is changed by v0.45.'
            ]
        }
    finally:
        if terrain_map:terrain_map.close()


def write_report(result:dict, out:Path):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    (out/'endpoint_surface_audit_v45.json').write_text(json.dumps({k:v for k,v in result.items() if k!='endpoint_rows'},indent=2)+'\n',encoding='utf8')
    rows=result['endpoint_rows']
    with (out/'observed_endpoint_candidates_v45.csv').open('w',encoding='utf8',newline='') as f:
        fields=list(rows[0]) if rows else []
        writer=csv.DictWriter(f,fieldnames=fields)
        if fields:writer.writeheader();writer.writerows(rows)
    counts=result['endpoint_summary'];raw=result['raw_packet_counts']
    md=['# RPV v0.45 — Observed endpoint / height candidate cross-check','',
        '**Read-only research: recorded position heights versus reference geometry, not historical collision simulation.**','',
        f"- Checksum-verified packets: **{result['packet_count']:,}**.",
        f"- Fully recorded positions sampled: **{len(rows):,}** including the starting player snapshot.",
        f"- `0x97` forced-step direction-only packets **excluded** from observed elevation comparison: **{raw.get('0x97',0):,}**.",
        f"- Asset format: **{result['asset_profile']['tiledata_format'] or 'no tiledata'}**, historical identity **not verified**.",
        '', '## Endpoint comparison by source', '',
        '| Source | Observations | Exact terrain elevation | Exact static base | Exact static top* | Exact dynamic base | Exact dynamic top* |',
        '|---|---:|---:|---:|---:|---:|---:|']
    for s in ('snapshot_player','0x20_explicit_player_xyz','0x77_existing_mobile_changed'):
        get=lambda key: counts.get(s+'_'+key,0)
        md.append(f'| {s} | {get("samples"):,} | {get("terrain_equal"):,} | {get("static_base_match"):,} | {get("static_top_match"):,} | {get("dynamic_base_match"):,} | {get("dynamic_top_match"):,} |')
    md+=['','*Top elevations use supplied tiledata item heights and are **not historical collision proof**. Counts overlap: one position can match several candidate sources.','',
         '## Distinct positions (duplicate-packet adjustment)','',
         '| Source | Unique (serial,XYZ) positions | Terrain equals observed Z | Any candidate elevation equals observed Z |',
         '|---|---:|---:|---:|']
    for s in ('snapshot_player','0x20_explicit_player_xyz','0x77_existing_mobile_changed'):
        get=lambda key: counts.get(s+'_'+key,0)
        md.append(f'| {s} | {get("distinct_positions"):,} | {get("distinct_terrain_equal"):,} | {get("distinct_any_exact_elevation"):,} |')
    md+=['','## Reading the data','',
         'The CSV retains observed Z, recovered terrain Z, candidate source categories, their base/top Z sets, and same-tile object counts for every sampled packet.',
         'A `0x20` is an authoritative correction/update, **not proof of a walking stride**. A `0x77` change is a coordinate change in a known mobile, not necessarily a client animation tick.',
         'A match to a static or dynamic object is only an elevation coincidence; flags, object semantics and live client state are not reconstructed.',
         '', '## Limitations','']
    md.extend('- '+s for s in result['limitations'])
    md+=['','**The existing MP4 renderer and explicit 0x6E animation clock have not been modified.**','']
    (out/'endpoint_surface_audit_v45.md').write_text('\n'.join(md),encoding='utf8')


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('rpv',type=Path)
    p.add_argument('--assets',type=Path,default=None,help='Optional map0LegacyMUL.uop/map0.mul, staidx/statics, tiledata assets')
    p.add_argument('--out',type=Path,default=Path('analysis/endpoint_surfaces_v45'))
    p.add_argument('--radius',type=int,default=2)
    a=p.parse_args(argv)
    result=audit(a.rpv,a.assets,radius=a.radius)
    write_report(result,a.out)
    print(json.dumps({'out':str(a.out),'packets':result['packet_count'],
                      'endpoint_summary':result['endpoint_summary'],
                      'raw_packet_counts':result['raw_packet_counts'],
                      'asset_profile':result['asset_profile']},indent=2))

if __name__=='__main__':main()
