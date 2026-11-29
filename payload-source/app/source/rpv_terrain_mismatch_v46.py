#!/usr/bin/env python3
"""v0.46: independent local-terrain context for v0.45's *observed* XYZ samples.

A 3x3 min/max bracket is a DESCRIPTIVE diagnostic, NOT a UO slope calculation,
walkability test, height interpolation, movement-queue reconstruction or proof
that the 2010 client used these asset files. The RPV packet's XYZ is never
changed, guessed, or filled from an old renderer's projected movement.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
from typing import Any

from rpv_endpoint_surfaces_v45 import audit as endpoint_audit
from uo_assets import MapSource

SOURCE_ORDER = ('snapshot_player','0x20_explicit_player_xyz','0x77_existing_mobile_changed')
CATEGORIES = ('terrain_exact','object_elevation_exact','local_terrain_range_only','unexplained_by_tested_heights')


def local_terrain_evidence(map_source: Any, x:int, y:int, observed_z:int, radius:int=1)->dict:
    """Report a square local landscape-Z *envelope*, not an in-game interpolation.

    Valid tile coverage is checked per tile: no off-map sentinel values can
    create false matching ranges at the edges of a map.
    """
    if not isinstance(x,int) or not isinstance(y,int) or not isinstance(observed_z,int):
        raise TypeError('x, y and observed Z must be integers')
    if radius not in (0,1,2):
        raise ValueError('radius must be 0, 1 or 2 tiles')
    center=map_source.terrain(x,y)
    if center is None:
        raise ValueError(f'no terrain cell at recorded map tile ({x},{y})')
    observed=[]
    nearby=[]
    for dx in range(-radius,radius+1):
        for dy in range(-radius,radius+1):
            cell=map_source.terrain(x+dx,y+dy)
            if cell is None:
                continue
            observed.append(cell.z)
            if dx or dy:nearby.append(cell.z)
    assert observed
    nearest=min(abs(observed_z-z) for z in observed)
    return {'center_terrain_z':center.z,
            'neighborhood_radius_tiles':radius,
            'neighborhood_terrain_cells':len(observed),
            'neighborhood_terrain_min_z':min(observed),
            'neighborhood_terrain_max_z':max(observed),
            'neighborhood_terrain_span_z':max(observed)-min(observed),
            'neighbor_cell_z_equals_observed':observed_z in nearby,
            'observed_z_in_local_terrain_range':min(observed)<=observed_z<=max(observed),
            'nearest_local_land_cell_abs_z_difference':nearest,
            'observed_z_minus_center_land_z':observed_z-center.z}


def explain_endpoint(row:dict, map_source: Any, radius:int=1)->dict:
    """Classify terrain comparison conservatively, with separate evidence flags."""
    # This MUST be a directly encoded endpoint selected by the older audit.
    if row['source'] not in SOURCE_ORDER:
        raise ValueError('unrecognized / unrecorded endpoint source (0x97 is not XYZ evidence)')
    x,y,z=(int(row[k]) for k in ('x','y','observed_z'))
    local=local_terrain_evidence(map_source,x,y,z,radius)
    original=row.get('terrain_z')
    if original is not None and original!='' and int(original)!=local['center_terrain_z']:
        raise ValueError('v0.45 terrain Z differs from supplied map at a recorded endpoint')
    sources={x for x in str(row.get('exact_elevation_sources','')).split(';') if x}
    obj_sources=sorted(s for s in sources if s in ('static_base','static_top','dynamic_base','dynamic_top'))
    terrain_exact = (z==local['center_terrain_z'])
    exact_object=bool(obj_sources)
    within_range=local['observed_z_in_local_terrain_range']
    if terrain_exact:category='terrain_exact'
    elif exact_object:category='object_elevation_exact'
    elif within_range:category='local_terrain_range_only'
    else:category='unexplained_by_tested_heights'
    result={'time_ms':int(row['time_ms']),'source':row['source'],
            'mobile_serial':row['mobile_serial'],'x':x,'y':y,'observed_z':z,
            'same_tile_ground_items':int(row['same_tile_ground_items']),
            'same_tile_statics':int(row['same_tile_statics']),
            'exact_same_tile_object_height_sources':';'.join(obj_sources),
            'any_exact_same_tile_object_height':exact_object,
            'terrain_center_exact':terrain_exact,
            'terrain_neighborhood_brackets_observed_z':within_range,
            'category':category}
    result.update(local)
    return result


def explain_rows(endpoint_rows:list[dict],map_source: Any, radius:int=1)->dict:
    """Aggregate per packet AND first occurrence of distinct (source,serial,XYZ).

    Distinct-location counts are representative, not independent trials. First
    observation is used because time-varying ground objects can be different
    for later visits to the same coordinate.
    """
    rows=[]; first_unique={}
    for source_row in endpoint_rows:
        enriched=explain_endpoint(source_row,map_source,radius)
        rows.append(enriched)
        key=(enriched['source'],enriched['mobile_serial'],enriched['x'],enriched['y'],enriched['observed_z'])
        first_unique.setdefault(key,enriched)
    def summary(xs):
        by_source={}
        for src in SOURCE_ORDER:
            sample=[r for r in xs if r['source']==src]
            mismatched=[r for r in sample if not r['terrain_center_exact']]
            categories=Counter(r['category'] for r in sample)
            by_source[src]={
                'observations':len(sample),'terrain_center_matches':len(sample)-len(mismatched),
                'terrain_center_mismatches':len(mismatched),
                'mismatches_bracketed_by_local_terrain_range':sum(r['terrain_neighborhood_brackets_observed_z'] for r in mismatched),
                'mismatches_with_exact_object_elevation':sum(r['any_exact_same_tile_object_height'] for r in mismatched),
                'mismatches_with_either_context':sum(r['terrain_neighborhood_brackets_observed_z'] or r['any_exact_same_tile_object_height'] for r in mismatched),
                'mismatches_unexplained_by_either_context':sum(not r['terrain_neighborhood_brackets_observed_z'] and not r['any_exact_same_tile_object_height'] for r in mismatched),
                'categories':{k:categories[k] for k in CATEGORIES},
                'mismatch_delta_histogram':{str(z):count for z,count in sorted(Counter(r['observed_z_minus_center_land_z'] for r in mismatched).items())},
            }
        return by_source
    unique=list(first_unique.values())
    unresolved=[r for r in rows if r['category']=='unexplained_by_tested_heights']
    repeated=Counter((r['source'],r['x'],r['y']) for r in unresolved)
    biggest=sorted(unresolved,key=lambda r:(-abs(r['observed_z_minus_center_land_z']),r['time_ms']))[:20]
    return {'version':'0.46','radius_tiles':radius,'event_rows':rows,
            'source_summary':summary(rows),
            'first_observation_per_distinct_xyz_summary':summary(unique),
            'event_count':len(rows),'distinct_source_serial_xyz_count':len(unique),
            'unresolved_event_count':len(unresolved),
            'unresolved_hotspots':[{'source':src,'x':x,'y':y,'events':n} for (src,x,y),n in repeated.most_common(15)],
            'largest_absolute_differences':biggest,
            'interpretation':{
                'terrain_exact':'The packet Z equals the reference terrain cell Z (not proof of historic asset identity).',
                'object_elevation_exact':'The packet Z equals a same-tile reference object base or top; object might be decorative, and top metadata is from unverified tiledata.',
                'local_terrain_range_only':'The packet Z lies between min/max heights of adjacent land cells; NOT a confirmed UO slope formula or traversable height.',
                'unexplained_by_tested_heights':'Neither same-tile object Z nor a radius-n land envelope explains the packet Z under these limited tests; does not prove a bad packet or invalid move.'}}


def file_sha256(path: Path)->str:
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        while chunk:=f.read(1024*1024): h.update(chunk)
    return h.hexdigest()


def audit(rpv:Path, assets:Path,radius:int=1)->dict:
    rpv=Path(rpv);assets=Path(assets)
    if not rpv.is_file():raise FileNotFoundError(f'RPV missing: {rpv}')
    if not ((assets/'map0.mul').is_file() or (assets/'map0LegacyMUL.uop').is_file()):
        raise FileNotFoundError('Requires reference map0.mul or map0LegacyMUL.uop; cannot bracket terrain without a map')
    old=endpoint_audit(rpv,assets)
    source=MapSource(assets,facet=0,width=7168,height=4096)
    try:
        result=explain_rows(old['endpoint_rows'],source,radius)
    finally:source.close()
    # Cross-check old run; don't silently reuse a CSV from another asset set.
    if result['event_count']!=len(old['endpoint_rows']):
        raise RuntimeError('Endpoint audit count changed unexpectedly')
    result['rpv']=rpv.name;result['packet_count']=old['packet_count']
    result['rpv_sha256']=file_sha256(rpv)
    result['assets']={
        name:file_sha256(assets/name) for name in ('map0.mul','map0LegacyMUL.uop','staidx0.mul','statics0.mul','tiledata.mul') if (assets/name).is_file()
    }
    result['historical_asset_identity_verified']=False
    result['v45_endpoint_summary']=old['endpoint_summary']
    result['limitations']=[
        'A neighboring terrain-height range is a geometrical envelope, not the original clients actual land-height calculation or walkability test.',
        'Same-tile object elevations may be decorative; top heights depend on tiledata files not proven contemporaneous with the 2010 RPV.',
        'Recorded XYZ packets are evidence of server/world updates, not proof that the client accepted a corresponding walking queue step.',
        '0x97 direction-only steps remain excluded; 0x78 and first-sighting 0x77 packets do not establish traversed movement.',
        'The original client movement queue, per-frame execution phase, custom shard collision rules, and resource identities cannot be recovered from this audit.',
        'This release does NOT change video frames, collisions, walking/running frame selection, queue admission, or animation preemption.'
    ]
    return result


def write_report(result:dict,out:Path)->None:
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    csv_path=out/'nonterrain_endpoints_v46.csv'
    nonterrain=[r for r in result['event_rows'] if not r['terrain_center_exact']]
    with csv_path.open('w',newline='',encoding='utf8') as f:
        fields=list(result['event_rows'][0]) if result['event_rows'] else []
        writer=csv.DictWriter(f,fieldnames=fields)
        if fields:writer.writeheader();writer.writerows(nonterrain)
    concise={k:v for k,v in result.items() if k not in ('event_rows',)}
    (out/'terrain_mismatch_v46.json').write_text(json.dumps(concise,indent=2)+'\n',encoding='utf8')
    md=['# RPV v0.46 — Observed non-terrain Z context', '',
        '**Observational audit only. No original-client collision, slope arithmetic or movement acceptance is inferred.**','',
        f"- RPV: `{result.get('rpv','unspecified')}`; packets: **{result.get('packet_count',0):,}**; direct XYZ samples **{result['event_count']:,}**.",
        f"- Land neighborhood: **{result['radius_tiles']} tile(s)**, including the center tile; this is a range test, **not** a walkability calculation.",
        f"- Distinct source/serial/XYZ combinations: **{result['distinct_source_serial_xyz_count']:,}**; first observation used for repeat-visit analysis.",
        f"- Source archive identity for the 2010 recording: **unverified**.",
        '', '## Event-level results (overlap flags are nonexclusive)','',
        '| Source | Direct XYZ | Terrain Z exact | Terrain mismatches | Within neighborhood Z range | Same-tile object Z exact | Either context | Neither context |',
        '|---|---:|---:|---:|---:|---:|---:|---:|']
    def show_table(source_summary):
        for src in SOURCE_ORDER:
            r=source_summary[src]
            md.append('| '+src+' | '+' | '.join(f'{r[k]:,}' for k in ('observations','terrain_center_matches','terrain_center_mismatches','mismatches_bracketed_by_local_terrain_range','mismatches_with_exact_object_elevation','mismatches_with_either_context','mismatches_unexplained_by_either_context'))+' |')
    show_table(result['source_summary'])
    md.extend(['', 'When a mismatch matches an object Z, it might **also** be within the neighboring terrain range. These columns are not additive. This audit never treats nearby object heights as a collision verdict.',
               '', '## First observation per distinct source/serial/XYZ','',
               '| Source | Distinct XYZ | Terrain Z exact | Terrain mismatches | Within neighborhood Z range | Same-tile object Z exact | Either context | Neither context |',
               '|---|---:|---:|---:|---:|---:|---:|---:|'])
    show_table(result['first_observation_per_distinct_xyz_summary'])
    md+=['', '## Remaining discrepancies', '',
          f"- **{result['unresolved_event_count']:,}** direct XYZ observations do not match their terrain center and do not fit either tested contextual explanation.",
          '- These events are **unexplained by these limited comparisons**, not known rendering errors or invalid moves.',
          '', '| Source | X | Y | Repeat observations |','|---|---:|---:|---:|']
    for e in result['unresolved_hotspots'][:12]:
        md.append(f"| {e['source']} | {e['x']} | {e['y']} | {e['events']} |")
    md+=['','## Largest absolute terrain-center differences (not necessarily anomalies)','',
         '| Time ms | Source | X,Y | Packet Z | Terrain-center Z | Difference | Local min..max |','|---:|---|---|---:|---:|---:|---|']
    for x in result['largest_absolute_differences'][:12]:
        md.append(f"| {x['time_ms']} | {x['source']} | {x['x']},{x['y']} | {x['observed_z']} | {x['center_terrain_z']} | {x['observed_z_minus_center_land_z']:+} | {x['neighborhood_terrain_min_z']}..{x['neighborhood_terrain_max_z']} |")
    md+=['','## Interpretive limits','']
    md.extend('- '+v for v in result.get('limitations',[]))
    md+=['','## Reproducibility','',f"- RPV SHA-256: `{result.get('rpv_sha256','not available')}`"]
    md.extend(f'- `{name}` SHA-256: `{sha}`' for name,sha in result.get('assets',{}).items())
    md+=['','**No changes to MP4 rendering or the established explicit-animation clock.**','']
    (out/'terrain_mismatch_v46.md').write_text('\n'.join(md),encoding='utf8')


def main(argv=None)->None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('rpv',type=Path)
    parser.add_argument('--assets',required=True,type=Path,help='Folder with map0.mul or map0LegacyMUL.uop (and optional static/tiledata resources)')
    parser.add_argument('--out',type=Path,default=Path('analysis/terrain_mismatch_v46'))
    parser.add_argument('--radius',type=int,choices=(0,1,2),default=1,
                        help='Local land-height range radius, not client collision radius')
    args=parser.parse_args(argv)
    result=audit(args.rpv,args.assets,args.radius)
    write_report(result,args.out)
    print(json.dumps({'out':str(args.out),'rpv':result['rpv'],
        'direct_xyz_samples':result['event_count'],
        'source_summary':result['source_summary']},indent=2))

if __name__=='__main__':main()
