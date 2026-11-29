#!/usr/bin/env python3
"""Research-only four-way CTF arena symmetry and two-slope route survey.

Owner describes an approximately four-fold symmetric arena with four flag rooms,
walkable wall tops, staggered maze walls and TWO hallway slopes per route.
Directly observed flag objects and reference land heights are distinct evidence;
projected flag positions and center are conditional hypotheses, not packet facts.
Does not alter renderer output or movement/collision rules.
"""
from __future__ import annotations
import argparse
import csv
import json
from pathlib import Path
from typing import Any
from hashlib import sha256
from rpv_inspector import inspect,parse_events
from rpv_dynamic_world_v44 import DynamicWorldIndex
from uo_assets import MapSource

FLAG_ART=0x1627


def observed_flags(rpv:Path,at_ms:int=690000)->dict:
    """Return flags present in the recorded world at timestamp, not inferred flags."""
    info=inspect(Path(rpv))
    if info['format_version']!=4 or not info['md5_valid']:
        raise ValueError('checksum-verified Razor RPV v4 required')
    parsed=parse_events(info)
    if not parsed['complete'] or parsed['error']:
        raise ValueError('incomplete RPV packet stream')
    if at_ms<0:raise ValueError('negative snapshot time')
    idx=DynamicWorldIndex(info['world']);raw=info['raw']
    for e in parsed['events']:
        if e['time_ms']>at_ms: break
        idx.apply(raw[e['raw_offset']:e['raw_offset']+e['packet_size']],e['time_ms'])
    flags=sorted([{'serial':f'0x{x.serial:08X}','x':x.x,'y':x.y,'z':x.z,
                   'art_id':f'0x{x.art:04X}','last_update_ms':x.last_time_ms}
                  for x in idx.items.values() if x.kind=='world' and x.art==FLAG_ART],
                 key=lambda p:(p['x'],p['y'],p['serial']))
    return {'observed_flags':flags,'at_ms':at_ms,'packets_total':len(parsed['events']),
            'rpv_sha256':sha256(Path(rpv).read_bytes()).hexdigest()}


def hypothesize_four_flags(observed:list[dict])->dict:
    """Hypothesize two other positions only when two observed anchors form a square diagonal.

    This assumes the observed flags are diagonally opposite and the arrangement
    is an axis-aligned square in UO tile coordinates (not established by RPV alone).
    """
    if len(observed)!=2:
        return {'status':'insufficient_flags','reason':'exactly two unique observed flag anchors required',
                'center':None,'positions':[]}
    a,b=observed
    dx=abs(a['x']-b['x']);dy=abs(a['y']-b['y'])
    if dx!=dy or dx<=0 or (a['x']+b['x'])%2 or (a['y']+b['y'])%2:
        return {'status':'not_a_square_diagonal',
                'reason':'two observed banners do not form a tile-centered square diagonal',
                'center':None,'positions':[]}
    if a['x']==b['x'] or a['y']==b['y']:
        return {'status':'not_a_square_diagonal','reason':'same x or y',
                'center':None,'positions':[]}
    cx=(a['x']+b['x'])//2;cy=(a['y']+b['y'])//2
    xs=sorted({a['x'],b['x']});ys=sorted({a['y'],b['y']})
    positions=[]
    corners=[(xs[1],ys[0]),(xs[1],ys[1]),(xs[0],ys[1]),(xs[0],ys[0])]
    originals={(p['x'],p['y']):p for p in observed}
    for k,(x,y) in enumerate(corners):
        source=originals.get((x,y))
        positions.append({'corner':k,'x':x,'y':y,
                          'status':'recorded_flag_object' if source else 'projected_from_symmetry',
                          'serial':source['serial'] if source else None,
                          'flag_z':source['z'] if source else None})
    return {'status':'conditional_hypothesis',
            'reason':'assumes two observed flags occupy diagonally opposite bases of the four-way arena',
            'center':{'x':cx,'y':cy},'positions':positions}


def rotate_tile(x:int,y:int,cx:int,cy:int,quarter_turns:int)->tuple[int,int]:
    dx,dy=x-cx,y-cy
    for _ in range(quarter_turns%4):dx,dy=-dy,dx
    return cx+dx,cy+dy


def rotated_terrain_agreement(m:MapSource,model:dict,radius:int=20)->list[dict]:
    """Compare rotated land-height/tile IDs; reference assets not historically verified."""
    if model['status']!='conditional_hypothesis':return []
    if not 0<=radius<=100:raise ValueError('radius outside 0..100')
    p=model['positions'][0];center=model['center'];cx,cy=center['x'],center['y']
    scores=[]
    for rot in (1,2,3):
        same_z=same_art=count=0
        for x in range(p['x']-radius,p['x']+radius+1):
            for y in range(p['y']-radius,p['y']+radius+1):
                u,v=rotate_tile(x,y,cx,cy,rot)
                a=m.terrain(x,y);b=m.terrain(u,v)
                if a is None or b is None:continue
                count+=1
                same_z+=int(a.z==b.z)
                same_art+=int(a.art_id==b.art_id)
        scores.append({'quarter_turns':rot,'compared_tiles':count,
                       'equal_z_tiles':same_z,'equal_art_tiles':same_art,
                       'equal_z_fraction':round(same_z/count,4) if count else None,
                       'equal_art_fraction':round(same_art/count,4) if count else None})
    return scores


def diagonal_route_profile(m:MapSource,start:dict,center:dict,major_change:int=10)->dict:
    """Sample a hypothesized centerline, not the exact playable hallway path."""
    dx=center['x']-start['x'];dy=center['y']-start['y']
    if abs(dx)!=abs(dy) or not dx:raise ValueError('diagonal flag-to-center model required')
    sx=1 if dx>0 else -1;sy=1 if dy>0 else -1
    rows=[];significant=[]
    for i in range(abs(dx)+1):
        x=start['x']+sx*i;y=start['y']+sy*i
        c=m.terrain(x,y)
        if c is None:raise ValueError('reference map lacks route tile')
        row={'base_corner':start['corner'],'distance_from_flag_tiles':i,'x':x,'y':y,
             'terrain_z':c.z,'terrain_art':f'0x{c.art_id:04X}',
             'flag_anchor_status':start['status']}
        if rows:
            delta=c.z-rows[-1]['terrain_z']
            row['delta_z_from_previous']=delta
            if abs(delta)>=major_change:
                significant.append({'distance_from_flag_tiles':i,'x':x,'y':y,
                                    'change_z':delta,'from_z':rows[-1]['terrain_z'],'to_z':c.z})
        else:row['delta_z_from_previous']=None
        rows.append(row)
    return {'corner':start['corner'],'status':start['status'],'start':[start['x'],start['y']],
            'end':[center['x'],center['y']],'route_length_tiles':abs(dx),
            'major_land_z_changes':significant,
            'land_z_sequence':[r['terrain_z'] for r in rows],
            'route_samples':rows}



def route_transition_landmarks(profiles:list[dict])->dict:
    """Summarize the two broad land elevation levels along each diagonal probe.

    The comparison assumes two traversed Z plateaus only for this research map;
    it does not compute original-client walkability or slope pixel geometry.
    """
    first=[];second=[];per_route=[]
    for p in profiles:
        zlist=p['land_z_sequence']
        idx0=next((i for i,z in enumerate(zlist) if z>=0),None)
        idx20=next((i for i,z in enumerate(zlist) if z>=20),None)
        per_route.append({'corner':p['corner'],'first_nonnegative_land_z':idx0,
                          'first_land_z_20_or_more':idx20})
        if idx0 is not None:first.append(idx0)
        if idx20 is not None:second.append(idx20)
    return {'first_transition_tile_range':[min(first),max(first)] if first else None,
            'second_transition_tile_range':[min(second),max(second)] if second else None,
            'by_route':per_route}


def cluster_corridor_proximity(csv_path:Path,model:dict,landmarks:dict,tolerance:float=6)->list[dict]:
    """Nearest diagonal-probe projections for cluster bounding-box centroids.

    Not a map's verified corridor footprint. In particular, a centroid can lie
    several tiles away from the actual path; cannot assert player walked here.
    """
    if model['status']!='conditional_hypothesis':return []
    center=model['center']; routes=model['positions']
    lines=[]
    with Path(csv_path).open(newline='',encoding='utf8') as f:
        raw=list(csv.DictReader(f))
    for r in raw:
        x=(int(r['xmin'])+int(r['xmax']))/2
        y=(int(r['ymin'])+int(r['ymax']))/2
        candidates=[]
        for flag in routes:
            vx=center['x']-flag['x'];vy=center['y']-flag['y']
            t=((x-flag['x'])*vx+(y-flag['y'])*vy)/(vx*vx+vy*vy)
            tc=max(0,min(1,t))
            fx=flag['x']+tc*vx;fy=flag['y']+tc*vy
            perpendicular=((x-fx)**2+(y-fy)**2)**.5
            candidates.append((perpendicular,flag['corner'],tc*abs(vx),flag['status']))
        perpendicular,corner,along,status=min(candidates,key=lambda v:(v[0],v[1]))
        if r['id']=='C014':
            region='recorded_flag_room_stairs_v49'
        else:
            distances=[]
            for label,range_key in [('near_flag_to_maze_transition','first_transition_tile_range'),
                                     ('near_maze_to_center_transition','second_transition_tile_range')]:
                bounds=landmarks[range_key]
                if bounds is not None:
                    distance=0 if bounds[0]<=along<=bounds[1] else min(abs(along-bounds[0]),abs(along-bounds[1]))
                    distances.append((distance,label))
            best=min(distances,default=(float('inf'),'unclassified'))
            region=best[1] if best[0]<=tolerance else 'outside_both_transition_bands'
        lines.append({'cluster':r['id'],'observations':int(r['events']),
                      'centroid_x':round(x,2),'centroid_y':round(y,2),
                      'closest_corridor_corner':corner,'corridor_anchor_status':status,
                      'distance_from_flag_tiles':round(along,2),
                      'perpendicular_offset_tiles':round(perpendicular,2),
                      'zone_hypothesis':region,
                      'basis':'cluster centroid versus hypothetical straight flag-to-center centerline; not verified player route'})
    return lines

def analyze(rpv:Path,assets:Path,*,at_ms:int=690000,radius:int=20,clusters_csv:Path|None=None)->dict:
    flags=observed_flags(rpv,at_ms=at_ms)
    model=hypothesize_four_flags(flags['observed_flags'])
    result={'version':'0.51','owner_context':{
        'four_way_approximate_symmetry':True,
        'four_flag_rooms':4,
        'hallway_slopes_per_route':2,
        'slope_location_1':'between flag room and staggered maze walls; gentler',
        'slope_location_2':'between maze and central square room; somewhat steeper',
        'central_square_room':True,
        'walkable_interior_wall_tops':True,
        'banner_is_ctf_flag':True,
        'caveat':'firsthand intended layout; not every tile/graphic is guaranteed identical'},
        'packet_evidence':flags,'model':model,
        'reference_map_sha256':sha256((Path(assets)/'map0LegacyMUL.uop').read_bytes()).hexdigest()
              if (Path(assets)/'map0LegacyMUL.uop').is_file() else None,
        'terrain_comparisons':[],'reference_routes':[],
        'route_transition_landmarks':{},'cluster_corridor_proximity':[],
        'warnings':['Symmetry-predicted flag positions are not observed RPV flags.',
                    'Straight diagonal flag-to-center lines are probes, not confirmed routes.',
                    'Land Z transitions do not establish ramp shape or walkable sprite geometry.',
                    'Reference map asset identity for 2010 has not been verified.',
                    'Original client queue phase and native movement timing remain unresolved.'],
        'rendering_changed':False}
    if model['status']=='conditional_hypothesis':
        m=MapSource(Path(assets))
        try:
            result['terrain_comparisons']=rotated_terrain_agreement(m,model,radius=radius)
            result['reference_routes']=[diagonal_route_profile(m,p,model['center']) for p in model['positions']]
            result['route_transition_landmarks']=route_transition_landmarks(result['reference_routes'])
            if clusters_csv is not None:
                result['cluster_corridor_proximity']=cluster_corridor_proximity(clusters_csv,model,result['route_transition_landmarks'])
        finally:m.close()
    return result


def write_report(r:dict,out:Path)->None:
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    (out/'ctf_fourway_symmetry_v51.json').write_text(json.dumps(r,indent=2)+'\n',encoding='utf-8')
    for name,rows in [('candidate_flag_anchors_v51.csv',r['model']['positions']),
                      ('candidate_hallway_centerlines_v51.csv',
                       [row for p in r['reference_routes'] for row in p['route_samples']]),
                      ('cluster_corridor_proximity_v51.csv',r.get('cluster_corridor_proximity',[]))]:
        if rows:
            with (out/name).open('w',newline='',encoding='utf8') as f:
                w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    s=[];s.append('# v0.51 — Four-way CTF arena layout and two slope zones')
    s.append('')
    s.append('**The arena geometry and slope descriptions are owner-provided.** Packet banners and reference map samples are separate evidence. No exact screenshot registration or rendering change is claimed.')
    s.append('')
    s.append('## Observed flag items in the RPV')
    for flag in r['packet_evidence']['observed_flags']:
        s.append(f"- `0x1627` (CTF flag): ({flag['x']}, {flag['y']}, {flag['z']}); serial {flag['serial']}")
    if r['model']['center']:
        c=r['model']['center']
        s.append(f"\n## Conditional four-way symmetry model\n\n- Candidate center: **({c['x']}, {c['y']})** (midpoint of the two observed flag items).")
        s.append('- This assumes those two recorded flags are diagonally opposed; no direct RPV observation confirms the two other flag objects.')
        s.append('')
        s.append('| Corner (90° increments) | X | Y | Evidence |')
        s.append('|---|---:|---:|---|')
        for p in r['model']['positions']:
            s.append(f"| {p['corner']} | {p['x']} | {p['y']} | {p['status']} |")
        s.append('\n## Reference terrain rotational comparison\n')
        s.append('| Rotation | Sampled tile pairs | Same land Z | Same terrain art |')
        s.append('|---|---:|---:|---:|')
        for q in r['terrain_comparisons']:
            s.append(f"| {q['quarter_turns']*90}° | {q['compared_tiles']} | {q['equal_z_fraction']:.1%} | {q['equal_art_fraction']:.1%} |")
        s.append('\n## Land-Z transitions along hypothetical hallway centerlines\n')
        for route in r['reference_routes']:
            steps=', '.join(f"{v['distance_from_flag_tiles']} (ΔZ {v['change_z']:+d})" for v in route['major_land_z_changes'])
            s.append(f"- Corner {route['corner']} ({route['status']}): major land-Z changes at distance(s) **{steps or 'none'}** tiles from predicted/observed flag")
    if r.get('cluster_corridor_proximity'):
        s.append('\n## Earlier elevation clusters against hypothesized corridors\n')
        s.append('| Cluster | Events | Nearest flag | Inward tiles | Offset from probe | Candidate zone |')
        s.append('|---|---:|---|---:|---:|---|')
        for q in r['cluster_corridor_proximity']:
            s.append(f"| {q['cluster']} | {q['observations']} | corner {q['closest_corridor_corner']} ({q['corridor_anchor_status']}) | {q['distance_from_flag_tiles']:.1f} | {q['perpendicular_offset_tiles']:.1f} | {q['zone_hypothesis']} |")
        s.append('\nNearest-diagonal-probe assignment is a geometric screening tool, **not** proof of where a character walked or of the exact slope footprint.')
    s.append('\n## Interpretation and limitations\n')
    s.append('- The owner identifies **two hallway slope zones** on each route, not just one: the gentler portion before maze walls and a somewhat steeper portion before the central room.')
    s.append('- Two major reference-map elevation changes along most simple radial probes are compatible with that description, but **cannot establish the visible slope angle** or actual route centerline.')
    if r.get('cluster_corridor_proximity'):
        near=[q for q in r['cluster_corridor_proximity'] if q['zone_hypothesis'] in ('near_flag_to_maze_transition','near_maze_to_center_transition')]
        s.append(f'- **{len(near)} / {len(r["cluster_corridor_proximity"])}** cluster centroids fall near a hypothesized slope band under a ±6-tile along-route tolerance; these are location associations, not validated slope surfaces.')
    s.append('- The four-way symmetry is **approximate**, not permission to replicate inaccessible tiles or missing flag objects in the renderer.')
    s.append('- Treat the recorded banner sprite as the gameplay **flag** in user-facing reports; this mapping is grounded in the owner’s first-hand server knowledge.')
    s.append('- No collision, queue, camera, movement, animation, or MP4-rendering code changed in this checkpoint.')
    (out/'ctf_fourway_symmetry_v51.md').write_text('\n'.join(s)+'\n',encoding='utf8')


def main()->None:
    p=argparse.ArgumentParser(description='Read-only four-way CTF symmetry and two-slope geometry audit')
    p.add_argument('rpv',type=Path);p.add_argument('--assets',type=Path,required=True)
    p.add_argument('--out',type=Path,default=Path('analysis/ctf_fourway_symmetry_v51'))
    p.add_argument('--time-ms',type=int,default=690000)
    p.add_argument('--clusters',type=Path,default=None,help='Optional v0.47 cluster summary CSV')
    a=p.parse_args();r=analyze(a.rpv,a.assets,at_ms=a.time_ms,clusters_csv=a.clusters);write_report(r,a.out)
    print(json.dumps({'flag_count':len(r['packet_evidence']['observed_flags']),
                      'model_status':r['model']['status'],'center':r['model']['center'],
                      'reference_routes':len(r['reference_routes']),
                      'clusters_compared':len(r['cluster_corridor_proximity']),
                      'out':str(a.out)},indent=2))

if __name__=='__main__': main()
