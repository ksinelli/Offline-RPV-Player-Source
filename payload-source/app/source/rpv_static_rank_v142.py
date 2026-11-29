"""Soft static wall ranking for alternative acknowledged paths; diagnostics only.
No collision veto, no changes to recorded events, no promotion to playback.
A ground-plane proxy is NOT a reconstructed altitude or a legality test.
"""
import argparse, collections, hashlib, json
from functools import lru_cache
from pathlib import Path
from offline_rpv import DIRECTIONS
from rpv_portable_movement_v129 import extract
from rpv_portable_evidence_v132 import audit as portable_audit
from rpv_inspector import inspect
from rpv_map_geometry_v43 import dimensions_from_static_index
from rpv_parallel_elevation_v121 import LIVING
from uo_assets import MapSource
from uo_equipment import TileDataBank

class Geometry:
    def __init__(self, root, edges):
        self.map=MapSource(root,width=dimensions_from_static_index(root)[0]); self.tiles=TileDataBank(root)
        if not self.tiles.ready or not self.map.sidx or not self.map.statics:raise ValueError('Missing static resources')
        self.levels=collections.defaultdict(set)
        for e in edges:
            for q in (e.src,e.dst): self.levels[tuple(q[:2])].add(q[2])
    @lru_cache(maxsize=100000)
    def walls(self,x,y):
        # Narrow rule: only tall, wall-flagged AND impassable fixed objects.
        result=[]
        for s in self.map.static_area(x,y,x,y):
            m=self.tiles.item(s.art_id)
            if m and m.flags&0x10 and m.flags&0x40 and m.height>=8:
                result.append((s.z,s.z+m.height,s.art_id))
        return tuple(result)
    def contact(self,q):
        x,y,z=q
        return any(lo<=z+2 and hi>z+4 for lo,hi,_ in self.walls(x,y))
    @lru_cache(maxsize=100000)
    def proxy(self,x,y):
        if not (0<=x<self.map.width and 0<=y<self.map.height):return None
        lands,_=self.map.block(x//8,y//8)
        if len(lands)!=64:return None
        # Only use terrain Z if both cell-order interpretations agree. Existing
        # project reader's cell-order convention is not independently verified.
        a,b=lands[(x%8)*8+y%8].z,lands[(y%8)*8+x%8].z
        if a!=b:return None
        observed=self.levels.get((x,y),set())
        if observed and observed!={a}:return None
        if observed and self.contact((x,y,a)):return None # actual recorded traversal conflicts
        return int(self.contact((x,y,a)))


def rank(start,facing,cmds,end,penalty,*,max_extras=16,max_states=2000000,unknown_penalty=0):
    """Minimum changed-heading steps first, then soft wall contacts.
    Same-heading holds impossible. Unknown score is neutral but reported; no
    candidate is certified by its score. Count all min-exception paths and
    min-exception/min-score paths; retain a diagnostic representative, never
    an automatically selected trajectory.
    """
    if max_extras<0 or max_states<1 or unknown_penalty not in (0,1):raise ValueError("Invalid search/score policy")
    start=tuple(start[:2]); end=tuple(end[:2]); n=len(cmds); f=facing&7
    baseline=[start]; optional=[]; dirs=[]
    for c in cmds:
        d=c['direction']&7; dx,dy=DIRECTIONS[d]; change=d!=f;f=d
        optional.append(change);dirs.append((dx,dy));x,y=baseline[-1];baseline.append((x+dx*(not change),y+dy*(not change)))
    delta=(end[0]-baseline[-1][0],end[1]-baseline[-1][1]); lower=max(abs(delta[0]),abs(delta[1]));visited=0
    # Bounds for independent optional offsets remaining in the suffix.
    bounds=[(0,0,0,0)]*(n+1)
    for k in range(n-1,-1,-1):
        dx,dy=dirs[k] if optional[k] else (0,0); a,b,c,d=bounds[k+1];bounds[k]=(a+min(dx,0),b+max(dx,0),c+min(dy,0),d+max(dy,0))
    def feasible(x,y,c,k,cap):
        a,b,p,q=bounds[k];rx,ry=delta[0]-x,delta[1]-y
        return a<=rx<=b and p<=ry<=q and max(abs(rx),abs(ry))<=cap-c
    a,b,p,q=bounds[0]
    if not (a<=delta[0]<=b and p<=delta[1]<=q):return dict(status="directional_offset_impossible",residual=delta,optional_offset_bounds=bounds[0])
    if not feasible(0,0,0,0,max_extras):return dict(status='outside_search_bounds',lower_bound=lower)
    for cap in range(lower,max_extras+1):
        # state -> (all histories, best contact score, best histories, unknown count for representative)
        layers=[{(0,0,0):(1,0,1,0)}]; back=[]
        for k,(dx,dy) in enumerate(dirs,1):
            states={}; parents={}
            for (x,y,c),(count,score,best,unknown) in layers[-1].items():
                for add in (0,1) if optional[k-1] else (0,):
                    xx,yy,cc=x+dx*add,y+dy*add,c+add
                    if cc>cap or not feasible(xx,yy,cc,k,cap):continue
                    q=(baseline[k][0]+xx,baseline[k][1]+yy);move=bool(add or not optional[k-1]); p=penalty(*q) if move else 0
                    ns=score+(unknown_penalty if p is None else p); nu=unknown+(p is None); key=(xx,yy,cc); old=states.get(key)
                    if old is None:states[key]=(count,ns,best,nu);parents[key]=((x,y,c),move)
                    elif ns<old[1]:states[key]=(count+old[0],ns,best,nu);parents[key]=((x,y,c),move)
                    elif ns==old[1]:states[key]=(count+old[0],ns,old[2]+best,old[3])
                    else:states[key]=(count+old[0],old[1],old[2],old[3])
            visited+=len(states)
            if visited>max_states:return dict(status='budget_exceeded',at=k,states=visited)
            if not states:break
            layers.append(states);back.append(parents)
        if len(layers)!=n+1:continue
        key=(delta[0],delta[1],cap)
        if key not in layers[-1]:continue
        count,score,best,unknown=layers[-1][key]; path=[]
        for k in range(n,0,-1):
            x,y,_=key;old,move=back[k-1][key];q=(baseline[k][0]+x,baseline[k][1]+y);path.append(dict(xy=q,step=move,ground_contact=penalty(*q) if move else 0));key=old
        path.reverse()
        return dict(status='conditional',min_changed_heading_steps=cap,path_count=count,min_score=score,unknown_penalty=unknown_penalty,map_ranked_path_count=best,representative_unknown_steps=unknown,representative_path=path,states=visited,endpoint_facing=f)
    return dict(status='outside_search_bounds',lower_bound=lower,states=visited)


def audit(path,assets):
    info=inspect(path);local,edges,_,_,packets,_=extract(info);g=Geometry(assets,edges); result,_=portable_audit(path)
    rows=result['rows'];by={r['index']:i for i,r in enumerate(rows)}
    conflicts=collections.Counter();local_contacts=[]
    for e in edges:
        conflicts['remote_steps']+=1;conflicts['remote_wall_contacts_at_recorded_z']+=g.contact(e.dst)
        p=g.proxy(*e.dst[:2]);conflicts['remote_proxy_unknown']+=p is None
    for r in rows:
        if r.get('recorded_xyz') is not None and r.get('body') in LIVING:
            conflicts['living_anchors']+=1;conflicts['living_anchor_wall_contacts']+=g.contact(r['recorded_xyz'])
        q=r.get('two_anchor_elevation');xyz=q['xyz'] if q else r.get('candidate_xyz')
        if r.get('source')=='ack_prediction' and r.get('action')=='step' and xyz:
            conflicts['candidate_steps_with_z']+=1
            if g.contact(xyz):conflicts['candidate_wall_contacts']+=1;local_contacts.append(dict(index=r['index'],time_ms=r['time_ms'],xyz=xyz))
    skip={c['end_index'] for c in result['relocation_cases'] if c['classification']!='unresolved'}|{c['end_index'] for c in result['recall_cases'] if c['classification']=='recall_supported_relocation_candidate'}
    cases=[]; strict_intervals=[]
    for iv in result['intervals']:
        if iv['end_index'] is None or not iv['commands']:continue
        a,b=by[iv['start_index']],by[iv['end_index']];s,e=rows[a],rows[b];cmd=rows[a+1:b]
        if s['body'] not in LIVING or e['body'] not in LIVING or not iv['endpoint_facing_matches']:continue
        # Classify baseline contacts only on actual steps with a ground proxy.
        raw=[g.proxy(*r['strict_diagnostic_xy']) for r in cmd if r['action']=='step']
        if iv['status']=='strict_endpoint_match':
            strict_intervals.append(dict(start_ms=s['time_ms'],end_ms=e['time_ms'],commands=len(cmd),steps=len(raw),ground_contacts=raw.count(1),unknown_steps=raw.count(None)))
            continue
        if iv['status']!='unresolved' or iv['end_index'] in skip:continue
        ranked=rank(s['recorded_xyz'],s['direction'],cmd,e['recorded_xyz'],g.proxy)
        sensitive=rank(s['recorded_xyz'],s['direction'],cmd,e['recorded_xyz'],g.proxy,unknown_penalty=1) if ranked['status']=='conditional' else None
        cases.append(dict(start_ms=s['time_ms'],end_ms=e['time_ms'],start_index=s['index'],end_index=e['index'],commands=len(cmd),strict_endpoint=iv['strict_endpoint_xy'],recorded_endpoint=e['recorded_xyz'],strict_ground_contacts=raw.count(1),strict_unknown_steps=raw.count(None),ranking=ranked,unknown_penalty_sensitivity=sensitive))
    g.map.close()
    return dict(recording=Path(path).name,packets=packets,recording_sha256=result['recording_sha256'],calibration=dict(conflicts),candidate_contacts=local_contacts,strict_intervals=strict_intervals,cases=cases,limits=['Wall contact is a proxy, not a collision simulation; walls must be tall, fixed, wall-flagged and impassable.','Ground proxy abstains on ambiguous map cell Z or contradictory recorded witness levels; report both neutral and penalized unknown scoring to expose sensitivity.','Alternative changed-heading steps are a sensitivity hypothesis, not validated Razor semantics.','No path promoted; no map-based rejection, coordinate/time edits, or playback changes.'])

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('assets',type=Path);p.add_argument('output',type=Path);p.add_argument('recordings',nargs='+',type=Path);a=p.parse_args()
    def sha(path):
        h=hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda:f.read(1024*1024),b""):h.update(chunk)
        return h.hexdigest()
    assets={p.name:sha(p) for p in a.assets.iterdir() if p.is_file() and p.name in ("map0.mul","map0LegacyMUL.uop","staidx0.mul","statics0.mul","tiledata.mul")}
    reports=[audit(r,a.assets) for r in a.recordings];a.output.mkdir(parents=True,exist_ok=True)
    (a.output/"asset_hashes.json").write_text(json.dumps(assets,indent=2)+"\n")
    (a.output/'report.json').write_text(json.dumps(reports,indent=2)+'\n');print(json.dumps([{**r,'cases':[{**c,'ranking':{k:v for k,v in c['ranking'].items() if k!='representative_path'}} for c in r['cases']]} for r in reports],indent=2))
if __name__=='__main__':main()
