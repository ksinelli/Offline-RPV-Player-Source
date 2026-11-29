"""Packet-order remote-coordinate evidence for diagnostic path ranking.
No visibility veto, no stale positions, no playback changes. An observation
outside an empirical radius is a soft penalty, not a protocol violation.
"""
import argparse, collections, bisect, json
from functools import lru_cache
from pathlib import Path
from offline_rpv import DIRECTIONS
from rpv_inspector import inspect, parse_events
from rpv_movement_reconstruction_v71 import position
from rpv_portable_movement_v129 import extract
from rpv_portable_evidence_v132 import audit as portable_audit
from rpv_static_rank_v142 import Geometry


def observations(info, player):
    out=[]
    for i,e in enumerate(parse_events(info)['events']):
        o=e['raw_offset'];b=info['raw'][o:o+e['packet_size']]
        if b[0] not in (0x77,0x78):continue
        s,q,_,_=position(b)
        if s!=player:out.append((i,e['time_ms'],s,tuple(q[:2]),b[0]))
    return out


def buckets(start,cmds,end,obs,jitter=0):
    """Assign observations by actual packet index, not timestamp tie ordering.
    Count neighboring commands in a +/- jitter window as a conservative upper
    bound on potential displacement from packet timing; never reassign commands.
    """
    if jitter<0:raise ValueError('negative jitter')
    indices=[c['index'] for c in cmds]; times=[c['time_ms'] for c in cmds]
    out=[[] for _ in range(len(cmds)+1)]
    for i,t,s,q,op in obs:
        if not start['index']<i<end['index']:continue
        k=bisect.bisect_left(indices,i)
        slack=bisect.bisect_right(times,t+jitter)-bisect.bisect_left(times,t-jitter) if jitter else 0
        out[k].append((q,slack,s,op,i))
    return out


def distance(a,b):return max(abs(a[0]-b[0]),abs(a[1]-b[1]))


def range_cost(q,obs,radius):
    return sum(distance(q,p)>radius+slack for p,slack,*_ in obs)


def rank(start,facing,cmds,end,obs,penalty,*,radius=18,max_extras=16,max_states=2000000):
    """Lexicographic minimum extra steps, remote exceedances, map contacts.
    Report ties for remote-only and combined ranking. Unknown map is neutral.
    """
    if len(obs)!=len(cmds)+1 or radius<1 or max_extras<0 or max_states<1:raise ValueError('invalid policy')
    start=tuple(start[:2]);end=tuple(end[:2]); n=len(cmds);f=facing&7
    base=[start];opt=[];dirs=[]
    for c in cmds:
        d=c['direction']&7;dx,dy=DIRECTIONS[d];change=d!=f;f=d;opt.append(change);dirs.append((dx,dy));x,y=base[-1];base.append((x+dx*(not change),y+dy*(not change)))
    delta=(end[0]-base[-1][0],end[1]-base[-1][1]);bounds=[(0,0,0,0)]*(n+1)
    for k in range(n-1,-1,-1):
        dx,dy=dirs[k] if opt[k] else (0,0);a,b,c,d=bounds[k+1];bounds[k]=(a+min(dx,0),b+max(dx,0),c+min(dy,0),d+max(dy,0))
    def feasible(x,y,c,k,cap):
        a,b,p,q=bounds[k];rx,ry=delta[0]-x,delta[1]-y
        return a<=rx<=b and p<=ry<=q and max(abs(rx),abs(ry))<=cap-c
    a,b,p,q=bounds[0]
    if not(a<=delta[0]<=b and p<=delta[1]<=q):return dict(status='directional_offset_impossible',residual=delta)
    @lru_cache(maxsize=100000)
    def rc(k,x,y):return range_cost((x,y),obs[k],radius)
    baseline_score=sum(rc(k,*q) for k,q in enumerate(base));visited=0
    for cap in range(max(abs(delta[0]),abs(delta[1])),max_extras+1):
        # count, min remote score, remote tie count, min map score within remote ties, joint tie count
        states={(0,0,0):(1,rc(0,*start),1,0,1)}
        for k,(dx,dy) in enumerate(dirs,1):
            new={}
            for (x,y,c),(count,rs,rt,ms,mt) in states.items():
                for add in (0,1) if opt[k-1] else (0,):
                    xx,yy,cc=x+dx*add,y+dy*add,c+add
                    if cc>cap or not feasible(xx,yy,cc,k,cap):continue
                    key=(xx,yy,cc);qx,qy=base[k][0]+xx,base[k][1]+yy
                    rr=rs+rc(k,qx,qy); mm=ms+((penalty(qx,qy) or 0) if add or not opt[k-1] else 0)
                    old=new.get(key)
                    if old is None:new[key]=(count,rr,rt,mm,mt);continue
                    total=count+old[0]
                    if rr<old[1]:new[key]=(total,rr,rt,mm,mt)
                    elif rr>old[1]:new[key]=(total,*old[1:])
                    elif mm<old[3]:new[key]=(total,rr,rt+old[2],mm,mt)
                    elif mm>old[3]:new[key]=(total,rr,rt+old[2],old[3],old[4])
                    else:new[key]=(total,rr,rt+old[2],mm,mt+old[4])
            states=new;visited+=len(states)
            if visited>max_states:return dict(status='budget_exceeded',states=visited)
            if not states:break
        key=(*delta,cap)
        if key in states:
            count,rs,rt,ms,mt=states[key]
            return dict(status='conditional',min_changed_heading_steps=cap,path_count=count,min_remote_exceedances=rs,remote_ranked_path_count=rt,min_map_contacts=ms,joint_ranked_path_count=mt,strict_remote_exceedances=baseline_score,observations=sum(map(len,obs)),states=visited)
    return dict(status='outside_search_bounds',states=visited)


def audit(path,assets):
    info=inspect(path);_,edges,_,_,n,player=extract(info);obs=observations(info,player);result,_=portable_audit(path);g=Geometry(assets,edges)
    rows=result['rows'];by={r['index']:i for i,r in enumerate(rows)};hist=collections.Counter();cases=[]
    skip={c['end_index'] for c in result['relocation_cases'] if c['classification']!='unresolved'}|{c['end_index'] for c in result['recall_cases'] if c['classification']=='recall_supported_relocation_candidate'}
    for iv in result['intervals']:
        if iv['end_index'] is None or not iv['endpoint_facing_matches']:continue
        a,b=by[iv['start_index']],by[iv['end_index']];s,e=rows[a],rows[b];cmd=rows[a+1:b]
        if not cmd:continue
        o=buckets(s,cmd,e,obs)
        if iv['status']=='strict_endpoint_match':
            xy=[s['recorded_xyz'][:2]]+[r['strict_diagnostic_xy'] for r in cmd]
            for q,group in zip(xy,o):
                for p,_,_,op,_ in group:hist[(op,distance(q,p))]+=1
        elif iv['status']=='unresolved' and iv['end_index'] not in skip:
            from rpv_parallel_elevation_v121 import LIVING
            if s['body'] not in LIVING or e['body'] not in LIVING:continue
            policies=[]
            for radius,jitter in ((18,0),(20,0),(18,250)):
                r=rank(s['recorded_xyz'],s['direction'],cmd,e['recorded_xyz'],buckets(s,cmd,e,obs,jitter),g.proxy,radius=radius)
                policies.append(dict(radius=radius,jitter_ms=jitter,**r))
            xy=[s['recorded_xyz'][:2]]+[r['strict_diagnostic_xy'] for r in cmd]
            times={i:t for i,t,*_ in obs}; exceedances=[]
            for q,group in zip(xy,o):
                for remote,_,serial,op,index in group:
                    d=distance(q,remote)
                    if d>18:exceedances.append(dict(index=index,time_ms=times[index],serial=serial,opcode=op,remote_xy=remote,strict_local_xy=q,distance=d))
            cases.append(dict(start_ms=s['time_ms'],end_ms=e['time_ms'],commands=len(cmd),observations=sum(map(len,o)),strict_exceedances_18=exceedances,policies=policies))
    g.map.close()
    return dict(recording=Path(path).name,recording_sha256=result['recording_sha256'],packet_events=n,remote_observations=len(obs),calibration_count=sum(hist.values()),calibration_within_18=sum(v for (op,d),v in hist.items() if d<=18),calibration_within_20=sum(v for (op,d),v in hist.items() if d<=20),calibration_histogram=[dict(opcode=op,distance=d,count=v) for (op,d),v in sorted(hist.items())],cases=cases,limits=['Only fresh remote 0x77/0x78 coordinates; no stale-coordinate assumptions.','Endpoint-compatible calibration is conditional, not ground truth.','Remote radius and timing margin are diagnostic hypotheses; no hard veto or path promotion.','Map proxy is a secondary ranking only.'])

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('assets',type=Path);p.add_argument('output',type=Path);p.add_argument('recordings',nargs='+',type=Path);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True);r=[audit(x,a.assets) for x in a.recordings];(a.output/'report.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps([{k:v for k,v in x.items() if k!='calibration_histogram'} for x in r],indent=2))
