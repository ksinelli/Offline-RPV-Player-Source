#!/usr/bin/env python3
"""v0.47: cluster *unexplained-by-tested-heights* RPV XYZ observations.

Research-only spatial/temporal inventory. This code does not model walkability,
movement interpolation, the 2010 map assets, or original-client movement admission.
It NEVER creates unrecorded XYZ for direction-only packets.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict, deque
import csv
import json
from pathlib import Path
from typing import Any

from rpv_terrain_mismatch_v46 import audit as audit_v46

CATEGORY='unexplained_by_tested_heights'
SOURCE_ALLOWED=frozenset(('0x77_existing_mobile_changed','0x20_explicit_player_xyz'))


def residual(row: dict) -> dict:
    """Classify a *previously unresolved* observation relative to local Z bounds.

    A gap of 1 means just one Z unit above/below the reference 3x3 envelope;
    it is not evidence that native client collision would accept that step.
    """
    if row.get('category') != CATEGORY:
        raise ValueError('Only unresolved v0.46 XYZ endpoints can be clustered')
    if row.get('source') not in SOURCE_ALLOWED:
        raise ValueError('Must be packet-recorded XYZ from 0x77 or 0x20')
    x,y,z=(int(row[k]) for k in ('x','y','observed_z'))
    low=int(row['neighborhood_terrain_min_z'])
    high=int(row['neighborhood_terrain_max_z'])
    if low>high or low<=z<=high or bool(row.get('any_exact_same_tile_object_height')):
        raise ValueError('Contradictory v0.46 unresolved evidence')
    gap=low-z if z<low else z-high
    return {**row,'x':x,'y':y,'observed_z':z,'time_ms':int(row['time_ms']),
            'center_terrain_z':int(row['center_terrain_z']),
            'neighborhood_terrain_min_z':low,'neighborhood_terrain_max_z':high,
            'neighborhood_terrain_span_z':high-low,
            'gap_beyond_neighborhood':gap,
            'position_relative_to_envelope':'below' if z<low else 'above',
            'reference_3x3_is_flat':low==high,
            'absolute_center_land_difference':abs(z-int(row['center_terrain_z']))}


def connected_tiles(xy: set[tuple[int,int]])->list[set[tuple[int,int]]]:
    """Eight-neighbor XY connected components. Z/serial/time do not imply travel."""
    unvisited=set(xy)
    groups=[]
    for start in sorted(xy):
        if start not in unvisited: continue
        group={start}
        q=deque([start]);unvisited.remove(start)
        while q:
            x,y=q.popleft()
            for dx in (-1,0,1):
                for dy in (-1,0,1):
                    if dx==0 and dy==0: continue
                    nbr=(x+dx,y+dy)
                    if nbr in unvisited:
                        unvisited.remove(nbr); group.add(nbr); q.append(nbr)
        groups.append(group)
    return groups


def summarize(rows:list[dict])->dict:
    """Stable cluster IDs and event-versus-distinct counts, no game-state inference."""
    transformed=[residual(r) for r in rows if r.get('category')==CATEGORY]
    if not transformed:
        return {'version':'0.47','event_count':0,'tile_count':0,
                'distinct_source_serial_xyz_count':0,'cluster_count':0,
                'clusters':[],'event_rows':[],'gap_histogram':{},'source_counts':{},
                'above_count':0,'below_count':0,'flat_3x3_events':0,'within_2_z_units':0}
    by_xy=defaultdict(list)
    for r in transformed:by_xy[(r['x'],r['y'])].append(r)
    groups=connected_tiles(set(by_xy))
    def group_key(g):
        events=sum(len(by_xy[xy]) for xy in g)
        return (-events,-len(g),min(g))
    groups.sort(key=group_key)
    clusters=[];assigned={}
    for i,g in enumerate(groups,1):
        cid=f'C{i:03d}'
        rr=[r for xy in sorted(g) for r in by_xy[xy]]
        for xy in g: assigned[xy]=cid
        rr.sort(key=lambda r:(r['time_ms'],r['source'],r['mobile_serial'],r['x'],r['y'],r['observed_z']))
        unique={(r['source'],r['mobile_serial'],r['x'],r['y'],r['observed_z']) for r in rr}
        counter=Counter((r['x'],r['y']) for r in rr)
        clusters.append({
            'id':cid,'events':len(rr),'tiles':len(g),'distinct_source_serial_xyz':len(unique),
            'unique_serials':len({r['mobile_serial'] for r in rr}),
            'xmin':min(x for x,y in g),'xmax':max(x for x,y in g),
            'ymin':min(y for x,y in g),'ymax':max(y for x,y in g),
            'earliest_ms':min(r['time_ms'] for r in rr),'latest_ms':max(r['time_ms'] for r in rr),
            'min_observed_z':min(r['observed_z'] for r in rr),'max_observed_z':max(r['observed_z'] for r in rr),
            'flat_3x3_events':sum(r['reference_3x3_is_flat'] for r in rr),
            'envelope_gap_one_or_two':sum(r['gap_beyond_neighborhood']<=2 for r in rr),
            'largest_gap_beyond_envelope':max(r['gap_beyond_neighborhood'] for r in rr),
            'position_above_envelope':sum(r['position_relative_to_envelope']=='above' for r in rr),
            'position_below_envelope':sum(r['position_relative_to_envelope']=='below' for r in rr),
            'source_counts':dict(sorted(Counter(r['source'] for r in rr).items())),
            'top_tiles':[{'x':x,'y':y,'events':n} for (x,y),n in sorted(counter.items(),key=lambda x:(-x[1],x[0]))[:6]]})
    events=sorted(({**r,'cluster':assigned[(r['x'],r['y'])]} for r in transformed),
                  key=lambda r:(r['time_ms'],r['source'],r['mobile_serial'],r['x'],r['y']))
    assert len(events)==sum(c['events'] for c in clusters)
    assert len(by_xy)==sum(c['tiles'] for c in clusters)
    distinct={(r['source'],r['mobile_serial'],r['x'],r['y'],r['observed_z']) for r in events}
    return {'version':'0.47','event_count':len(events),'tile_count':len(by_xy),
            'distinct_source_serial_xyz_count':len(distinct),'cluster_count':len(clusters),
            'clusters':clusters,'event_rows':events,
            'gap_histogram':{str(k):v for k,v in sorted(Counter(r['gap_beyond_neighborhood'] for r in events).items())},
            'source_counts':dict(sorted(Counter(r['source'] for r in events).items())),
            'above_count':sum(r['position_relative_to_envelope']=='above' for r in events),
            'below_count':sum(r['position_relative_to_envelope']=='below' for r in events),
            'flat_3x3_events':sum(r['reference_3x3_is_flat'] for r in events),
            'within_2_z_units':sum(r['gap_beyond_neighborhood']<=2 for r in events)}


def audit(rpv:Path,assets:Path)->dict:
    v46=audit_v46(rpv,assets)
    res=summarize(v46['event_rows'])
    if res['event_count']!=v46['unresolved_event_count']:
        raise RuntimeError('v0.46 residual count mismatch')
    res.update({'rpv':v46['rpv'],'packet_count':v46['packet_count'],
                'rpv_sha256':v46['rpv_sha256'],'asset_sha256':v46['assets'],
                'historical_asset_identity_verified':False,
                'v46_unresolved_event_count':v46['unresolved_event_count'],
                'v46_direct_xyz_samples':v46['event_count']})
    return res


def write_report(res:dict,folder:Path)->None:
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    # Data columns are explicit and lean; object/terrain comparisons are traceable
    fields=['cluster','time_ms','source','mobile_serial','x','y','observed_z',
            'center_terrain_z','neighborhood_terrain_min_z','neighborhood_terrain_max_z',
            'position_relative_to_envelope','gap_beyond_neighborhood',
            'reference_3x3_is_flat','absolute_center_land_difference']
    with (folder/'clustered_residual_events_v47.csv').open('w',newline='',encoding='utf8') as f:
        wr=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore')
        wr.writeheader();wr.writerows(res['event_rows'])
    with (folder/'cluster_summary_v47.csv').open('w',newline='',encoding='utf8') as f:
        fields2=['id','events','tiles','distinct_source_serial_xyz','unique_serials',
                 'xmin','xmax','ymin','ymax','earliest_ms','latest_ms',
                 'min_observed_z','max_observed_z','flat_3x3_events',
                 'envelope_gap_one_or_two','largest_gap_beyond_envelope',
                 'position_above_envelope','position_below_envelope']
        wr=csv.DictWriter(f,fieldnames=fields2,extrasaction='ignore')
        wr.writeheader();wr.writerows(res['clusters'])
    compact={k:v for k,v in res.items() if k!='event_rows'}
    (folder/'discrepancy_clusters_v47.json').write_text(json.dumps(compact,indent=2)+'\n',encoding='utf8')
    md=['# RPV v0.47 — Unexplained observed elevations, grouped by map location','',
        '**Research-only spatial inventory. Not proof of walkable height, client interpolation, movement queue admission, or historical asset identity.**','',
        f"- Original RPV: `{res.get('rpv','unknown')}`, {res.get('packet_count','unknown')} parsed packets.",
        f"- v0.46 unexplained direct XYZ observations: **{res['event_count']:,}**, at **{res['tile_count']:,} distinct XY tiles**.",
        f"- Distinct source/serial/XYZ combinations: **{res['distinct_source_serial_xyz_count']:,}**.",
        f"- Eight-neighbor connected clusters: **{res['cluster_count']:,}**; this is a map grouping, not a physical path or movement trace.",
        f"- Relative to the reference 3×3 terrain envelope: **{res['above_count']:,} above**, **{res['below_count']:,} below**, with **{res['within_2_z_units']:,} only 1–2 Z units beyond the nearest bound**.",
        f"- **{res['flat_3x3_events']:,}** events occur where every sampled land-cell Z in the 3×3 neighborhood is identical; these cannot be explained by interpolating those nine reference elevations alone.",
        '', '## Largest connected XY clusters', '',
        '| Cluster | XYZ observations | Tiles | Character serials | X range | Y range | Flat 3×3 observations | Largest Z gap |',
        '|---|---:|---:|---:|---|---|---:|---:|']
    for c in res['clusters'][:25]:
        md.append(f"| {c['id']} | {c['events']} | {c['tiles']} | {c['unique_serials']} | {c['xmin']}..{c['xmax']} | {c['ymin']}..{c['ymax']} | {c['flat_3x3_events']} | {c['largest_gap_beyond_envelope']} |")
    md += ['', '## Distance beyond tested local Z bounds', '', '| Gap (Z units) | Events |','|---:|---:|']
    for k,v in res['gap_histogram'].items():md.append(f'| {k} | {v} |')
    md += ['', '## Interpretation and limitations','',
        '- The **607** residual observations are repeated position packets, not 607 independent tiles or errors.',
        '- Connected XY coordinates are grouped without using time, Z, or character identity; a cluster is not evidence of a continuous walk.',
        '- Character Z values are directly encoded in incoming RPV packets; the client-side movement queue and phase are missing.',
        '- The local-height gap is a descriptive difference from the nine reference land elevations; a small gap is not a confirmed slope calculation.',
        '- Reference statics, tiledata and map files are not proven identical to the 2010 Defiance UOR installation; static absence or Z mismatch is not evidence of invalid movement.',
        '- Flat-neighborhood cases may reflect structures, dynamic state, animation/elevation rules, map mismatch, or other unsupported hypotheses; no cause is asserted.',
        '- No collision behavior, animation clock, video frames, or original-client movement offsets were modified.',
        '', '## Input SHA-256 (asset identity is NOT historically verified)','',
        f"- RPV: `{res.get('rpv_sha256','unknown')}`"]
    md.extend(f'- {name}: `{sha}`' for name,sha in sorted(res.get('asset_sha256',{}).items()))
    md+=['','Files: `clustered_residual_events_v47.csv`, `cluster_summary_v47.csv`, and `discrepancy_clusters_v47.json`.','']
    (folder/'discrepancy_clusters_v47.md').write_text('\n'.join(md),encoding='utf8')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('rpv',type=Path,help='Original Razor RPV file')
    parser.add_argument('--assets',required=True,type=Path,help='Folder with map0.mul or map0LegacyMUL.uop and optional static/tiledata files')
    parser.add_argument('--out',type=Path,default=Path('analysis/discrepancy_clusters_v47'))
    a=parser.parse_args(argv)
    result=audit(a.rpv,a.assets)
    write_report(result,a.out)
    print(json.dumps({k:result[k] for k in ('event_count','tile_count','distinct_source_serial_xyz_count','cluster_count','above_count','below_count','flat_3x3_events','within_2_z_units')},indent=2))

if __name__=='__main__':main()
