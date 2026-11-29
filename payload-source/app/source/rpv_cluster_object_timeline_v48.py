#!/usr/bin/env python3
"""v0.48 observed-height residuals cross-checked against *packet-time* world items.

No invented XYZ, interpolation, walkability, queue-admission, collision, or 2010
asset claims. A supplied later-era map/tiledata is a reference, not a proven
historical resource. Coordinates from contained/worn items are never world XY.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict, deque
import csv
import json
from pathlib import Path

from offline_rpv import WorldState, be32
from rpv_inspector import inspect, parse_events
from rpv_discrepancy_clusters_v47 import audit as audit_v47
from rpv_endpoint_surfaces_v45 import _packet_endpoint
from rpv_dynamic_world_v44 import DynamicWorldIndex
from uo_assets import MapSource
from uo_equipment import TileDataBank

WINDOW_MS=5000


def event_key(time_ms:int,source:str,serial:str,x:int,y:int,z:int)->tuple:
    """Full event identity: neither XY nor timestamp alone identifies a packet."""
    return (int(time_ms),str(source),str(serial).upper(),int(x),int(y),int(z))


def _art_height(bank:TileDataBank|None,art:int)->int|None:
    if bank is None or not bank.ready:return None
    record=bank.item(art)
    return record.height if record is not None else None


def object_heights(objects:list[dict],observed_z:int)->dict:
    """Describe geometrical height proximity, not whether a surface is usable."""
    pairs=[]
    for obj in objects:
        z=obj['base_z'];height=obj['height']
        pairs.append((abs(observed_z-z),obj,'base'))
        if height is not None:
            pairs.append((abs(observed_z-(z+height)),obj,'top'))
    pairs.sort(key=lambda q:(q[0],q[1]['kind'],q[1]['art'],q[1].get('serial') or '',q[2]))
    closest=pairs[0] if pairs else None
    return {'object_count':len(objects),
            'nearest_object_height_gap':closest[0] if closest else None,
            'nearest_object_kind':closest[1]['kind'] if closest else '',
            'nearest_object_art':f"0x{closest[1]['art']:04X}" if closest else '',
            'nearest_object_serial':closest[1].get('serial') or '' if closest else '',
            'nearest_object_elevation_type':closest[2] if closest else '',
            'object_height_within_1':bool(closest and closest[0]<=1),
            'object_height_within_2':bool(closest and closest[0]<=2),
            'object_height_exact':bool(closest and closest[0]==0)}


def snapshot_candidates(x:int,y:int,shadow:DynamicWorldIndex,
                        map_source:MapSource,bank:TileDataBank|None)->tuple[list[dict],list[dict]]:
    """Return tile-static and currently grounded candidates, excluding containers."""
    static=[]
    for s in map_source.static_area(x,y,x,y):
        if s.x==x and s.y==y:
            static.append({'kind':'static','art':s.art_id,'base_z':s.z,
                           'height':_art_height(bank,s.art_id),'serial':None})
    ground=[]
    for s in shadow.nearby(x,y,0):
        if s.kind=='world' and s.z is not None:
            ground.append({'kind':'ground','art':s.art,'base_z':s.z,
                           'height':_art_height(bank,s.art),'serial':f'0x{s.serial:08X}'})
    return static,ground


def recent_changes(changes:deque,ms:int,x:int,y:int,radius:int=1)->dict:
    """Only actual 0x1A / 0x1D changes at a recorded ground-object location."""
    relevant=[v for v in changes if 0<=ms-v['time_ms']<=WINDOW_MS and
              max(abs(v['x']-x),abs(v['y']-y))<=radius]
    return {'recent_ground_changes_5s_radius1':len(relevant),
            'recent_ground_changes_5s_exact_tile':sum(v['x']==x and v['y']==y for v in relevant),
            'nearest_change_age_ms':min((ms-v['time_ms'] for v in relevant),default=None),
            'recent_change_kinds':';'.join(sorted({v['type'] for v in relevant}))}


def make_cluster_summary(rows:list[dict],spatial_clusters:list[dict])->list[dict]:
    by_cluster=defaultdict(list)
    for r in rows:by_cluster[r['cluster']].append(r)
    result=[]
    for c in spatial_clusters:
        rr=by_cluster[c['id']]
        result.append({'cluster':c['id'],'events':len(rr),'tiles':c['tiles'],
            'flat_3x3':sum(r['reference_3x3_is_flat'] for r in rr),
            'events_with_same_tile_static':sum(r['same_tile_statics']>0 for r in rr),
            'events_with_same_tile_ground':sum(r['same_tile_ground']>0 for r in rr),
            'events_with_object_within_1z':sum(r['object_height_within_1'] for r in rr),
            'events_with_object_within_2z':sum(r['object_height_within_2'] for r in rr),
            'events_with_recent_ground_changes':sum(r['recent_ground_changes_5s_radius1']>0 for r in rr),
            'events_with_exact_tile_changes':sum(r['recent_ground_changes_5s_exact_tile']>0 for r in rr),
            'distinct_object_art_ids':len({v for r in rr for v in r['same_tile_art_ids'].split(';') if v}),
            'earliest_ms':c['earliest_ms'],'latest_ms':c['latest_ms'],
            'max_gap_beyond_land':c['largest_gap_beyond_envelope']})
    return result


def audit(rpv:Path,assets:Path,*,expected:dict|None=None)->dict:
    rpv=Path(rpv);assets=Path(assets)
    prior=expected if expected is not None else audit_v47(rpv,assets)
    if not prior.get('event_rows'): raise ValueError('no unresolved observations to inspect')
    if len(prior['event_rows'])!=prior['event_count']:
        raise ValueError('inconsistent v0.47 residual event counts')
    info=inspect(rpv)
    if info['format_version']!=4 or not info['md5_valid']:
        raise ValueError('RPV checksum / format verification failed')
    parsed=parse_events(info)
    if not parsed['complete'] or parsed['error']:
        raise ValueError('partial replay packet parse')
    targets=Counter(event_key(r['time_ms'],r['source'],r['mobile_serial'],
                              r['x'],r['y'],r['observed_z']) for r in prior['event_rows'])
    cluster_by_key=defaultdict(deque)
    for r in prior['event_rows']:
        cluster_by_key[event_key(r['time_ms'],r['source'],r['mobile_serial'],
                                 r['x'],r['y'],r['observed_z'])].append(r)
    state=WorldState(info['world']); shadow=DynamicWorldIndex(info['world'])
    land=MapSource(assets,facet=0,width=7168,height=4096)
    bank=TileDataBank(assets) if (assets/'tiledata.mul').is_file() else None
    changes=deque();rows=[]
    try:
        for index,ev in enumerate(parsed['events']):
            t=ev['time_ms']; packet=info['raw'][ev['raw_offset']:ev['raw_offset']+ev['packet_size']]
            while changes and t-changes[0]['time_ms']>WINDOW_MS: changes.popleft()
            # Capture the item location BEFORE removal / replacement; 0x25/0x3C
            # and 0x2E items are container-local or equipment, not ground tiles.
            prior_ground=None
            if packet[0] in (0x1A,0x1D) and len(packet)>=5:
                old=shadow.items.get(be32(packet,1))
                if old and old.kind=='world':prior_ground=(old.x,old.y)
            endpoint=_packet_endpoint(packet,state)
            shadow.apply(packet,t)
            state.apply(packet,t)
            if packet[0]==0x1A and len(packet)>=5:
                new=shadow.items.get(be32(packet,1))
                now=(new.x,new.y) if new and new.kind=='world' else None
                if prior_ground and prior_ground!=now:
                    changes.append({'time_ms':t,'x':prior_ground[0],'y':prior_ground[1], 'type':'0x1A_departure'})
                if now:
                    changes.append({'time_ms':t,'x':now[0],'y':now[1],'type':'0x1A_ground_update'})
            elif packet[0]==0x1D and prior_ground:
                changes.append({'time_ms':t,'x':prior_ground[0],'y':prior_ground[1],'type':'0x1D_ground_removal'})
            if not endpoint:continue
            source,serial,xyz=endpoint
            key=event_key(t,source,f'0x{serial:08X}',*xyz)
            if not targets[key]:continue
            targets[key]-=1
            reference=cluster_by_key[key].popleft()
            x,y,z=xyz
            fixed,ground=snapshot_candidates(x,y,shadow,land,bank)
            cand=fixed+ground
            proximity=object_heights(cand,z)
            proximity.update({'nearest_static_z_gap':object_heights(fixed,z)['nearest_object_height_gap'],
                              'nearest_ground_z_gap':object_heights(ground,z)['nearest_object_height_gap']})
            recent=recent_changes(changes,t,x,y)
            rows.append({**reference,'packet_index':index,'same_tile_statics':len(fixed),
                'same_tile_ground':len(ground),
                'same_tile_art_ids':';'.join(sorted({f'0x{r["art"]:04X}' for r in cand})),
                'same_tile_ground_serials':';'.join(sorted({r['serial'] for r in ground})),
                **proximity,**recent})
        missing=sum(targets.values())
        if missing or len(rows)!=prior['event_count']:
            raise RuntimeError(f'could not bind {missing} unresolved observations to exact replay packets')
        shadow.validate_index()
        cluster_rows=make_cluster_summary(rows,prior['clusters'])
        return {'version':'0.48','rpv':rpv.name,'rpv_sha256':prior.get('rpv_sha256'),
            'assets':prior.get('asset_sha256'),'packet_count':len(parsed['events']),
            'event_count':len(rows),'cluster_count':len(cluster_rows),
            'same_tile_static_events':sum(r['same_tile_statics']>0 for r in rows),
            'same_tile_ground_events':sum(r['same_tile_ground']>0 for r in rows),
            'object_height_within_1_events':sum(r['object_height_within_1'] for r in rows),
            'object_height_within_2_events':sum(r['object_height_within_2'] for r in rows),
            'recent_ground_changes_events':sum(r['recent_ground_changes_5s_radius1']>0 for r in rows),
            'same_tile_ground_change_events':sum(r['recent_ground_changes_5s_exact_tile']>0 for r in rows),
            'flat_3x3_event_count':sum(r['reference_3x3_is_flat'] for r in rows),
            'final_ground_count':shadow.ground_count,
            'cluster_rows':cluster_rows,'event_rows':rows,
            'limitations':[
                'All 607 reference rows are from directly recorded XYZ packets, matched to actual packet order; no direction-only 0x97 XYZ is synthesized.',
                'Static and tiledata are from reference assets of unverified 2010 identity.',
                'Nearby or same-tile objects and nearly matching Z are not evidence of standability, collision, walkability or movement acceptance.',
                'Only 0x1A ground updates and 0x1D ground removals are counted as recent changes; static objects and containers are not ground-object events.',
                'Five seconds and radius one tile are research windows only, not original-client state/timing thresholds.',
                'Repeated packet observations are not statistically independent; no root cause can be inferred from event counts.',
                'The actual MP4 renderer, client canvas, movement interpolation and animation clocks are unchanged.']}
    finally:
        land.close()


def write_report(report:dict,out:Path)->None:
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    fields=['cluster','time_ms','packet_index','source','mobile_serial','x','y','observed_z',
            'center_terrain_z','neighborhood_terrain_min_z','neighborhood_terrain_max_z',
            'gap_beyond_neighborhood','reference_3x3_is_flat',
            'same_tile_statics','same_tile_ground','same_tile_art_ids','same_tile_ground_serials',
            'nearest_object_height_gap','nearest_object_kind','nearest_object_art',
            'nearest_object_serial','nearest_object_elevation_type',
            'nearest_static_z_gap','nearest_ground_z_gap',
            'object_height_within_1','object_height_within_2',
            'recent_ground_changes_5s_radius1','recent_ground_changes_5s_exact_tile',
            'nearest_change_age_ms','recent_change_kinds']
    with (out/'cluster_object_events_v48.csv').open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(report['event_rows'])
    summaries=report['cluster_rows']
    with (out/'cluster_object_summary_v48.csv').open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(summaries[0]),extrasaction='ignore');w.writeheader();w.writerows(summaries)
    compact={k:v for k,v in report.items() if k!='event_rows'}
    (out/'cluster_object_timeline_v48.json').write_text(json.dumps(compact,indent=2)+'\n',encoding='utf8')
    md=['# RPV v0.48 — Packet-time static and dynamic objects near recorded Z residuals','',
        '**Research-only. No walkability, historical asset identity or queue decisions inferred.**','',
        f"- Checksum-valid recording packets: **{report['packet_count']:,}**; unresolved directly observed XYZ events: **{report['event_count']:,}** across **{report['cluster_count']}** spatial clusters.",
        f"- Same-tile reference statics present: **{report['same_tile_static_events']}** events; tracked ground objects present: **{report['same_tile_ground_events']}** events.",
        f"- Closest candidate object base or tiledata-derived top within 1 Z unit: **{report['object_height_within_1_events']}** events; within 2: **{report['object_height_within_2_events']}** (these are *not* exact matches for the original v0.46 unexplained class).",
        f"- Recorded ground-object updates/removals within 1 tile and 5 seconds preceding the endpoint: **{report['recent_ground_changes_events']}** events; same-tile recorded changes: **{report['same_tile_ground_change_events']}**.",
        f"- Final ground-object count: **{report['final_ground_count']}** (independent audit consistency check).",'','## All v0.47 clusters, grouped by observed packet-time context','',
        '| Cluster | Events | Same-tile statics | Same-tile ground | Object Z within 2 | Recent changes (5 s) |','|---|---:|---:|---:|---:|---:|']
    for c in summaries:
        md.append(f"| {c['cluster']} | {c['events']} | {c['events_with_same_tile_static']} | {c['events_with_same_tile_ground']} | {c['events_with_object_within_2z']} | {c['events_with_recent_ground_changes']} |")
    md +=['','## Largest recorded Z gaps (direct packet observations)','',
           '| Cluster | Time ms | Serial | Tile X,Y | Recorded Z | Gap from 3×3 land range | Same-tile arts |','|---|---:|---|---|---:|---:|---|']
    for r in sorted(report['event_rows'],key=lambda r:(-r['gap_beyond_neighborhood'],r['time_ms']))[:12]:
        md.append(f"| {r['cluster']} | {r['time_ms']} | {r['mobile_serial']} | {r['x']},{r['y']} | {r['observed_z']} | {r['gap_beyond_neighborhood']} | {r['same_tile_art_ids'] or 'none'} |")
    md+=['','## Limitations','']+['- '+q for q in report['limitations']]
    md+=['','## Input hashes','',f"- RPV: `{report['rpv_sha256']}`"]
    md += [f"- {key}: `{sha}`" for key,sha in sorted((report['assets'] or {}).items())]
    md+=['','Outputs: `cluster_object_events_v48.csv`, `cluster_object_summary_v48.csv`, `cluster_object_timeline_v48.json`.','']
    (out/'cluster_object_timeline_v48.md').write_text('\n'.join(md),encoding='utf8')


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('rpv',type=Path)
    p.add_argument('--assets',type=Path,required=True)
    p.add_argument('--out',type=Path,default=Path('analysis/cluster_object_timeline_v48'))
    a=p.parse_args(argv)
    result=audit(a.rpv,a.assets)
    write_report(result,a.out)
    print(json.dumps({k:result[k] for k in ('version','packet_count','event_count','cluster_count','same_tile_static_events','same_tile_ground_events','object_height_within_2_events','recent_ground_changes_events')},indent=2))

if __name__=='__main__':main()
