"""Independent raw-RPV validation and conservative parallel elevation policy.
No native changes. Remote observations are proxies, not local ground truth.
"""
import argparse, collections, json
from pathlib import Path
from rpv_portable_movement_v129 import audit, extract
from rpv_inspector import inspect, parse_world_snapshot
from rpv_parallel_elevation_v121 import Witnesses, evaluate
from rpv_movement_reconstruction_v71 import write

class ConservativeWitnesses(Witnesses):
    """Without independent destination observations, require immediate lanes on both sides.
    One-sided extrapolation remains a v121 hypothesis, not an automatic correction.
    """
    def propose(self,src,dst,*,exclude=None,hide_destination=False):
        p=super().propose(src,dst,exclude=exclude,hide_destination=hide_destination)
        if p is None:return None
        target_observed=not hide_destination and any(e.serial!=exclude for _,e in self.tiles.get(tuple(dst),()))
        if not target_observed and not {-1,1} <= set(p['lanes']):return None
        return p

def exact_holdout(edges,w):
    c=collections.Counter(total=len(edges));errors=[]
    for e in edges:
        src=e.src;dst=e.dst[:2];s=e.serial
        a={z for z,t in w.tiles.get(src[:2],()) if t.serial!=s}
        b={z for z,t in w.tiles.get(dst,()) if t.serial!=s}
        zs={z for x,z,t in w.edges.get((src[:2],dst),()) if x==src[2] and t.serial!=s}
        if a!={src[2]} or len(zs)!=1 or b!=zs:continue
        z=next(iter(zs));c['proposed']+=1;c['correct']+=z==e.dst[2]
        if z!=e.dst[2]:errors.append(dict(index=e.index,src=e.src,dst=e.dst,predicted_z=z))
    return dict(c),errors

def validate(path):
    path=Path(path);info=inspect(path);snap=parse_world_snapshot(info);local,edges,_,_,_,_=extract(info)
    timeline,report=audit(path);w=Witnesses(edges)
    a,b,err=evaluate(edges,w);c,d,err2=evaluate(edges,ConservativeWitnesses(edges));ex,ex_err=exact_holdout(edges,w)
    anchors={r['index']:r for r in timeline['rows'] if r['source']!='ack_prediction'}
    unresolved=[]
    for i in timeline['intervals']:
        if i['status']!='unresolved':continue
        start=anchors[i['start_index']];end=anchors[i['end_index']]
        unresolved.append(dict(start_ms=start['time_ms'],end_ms=end['time_ms'],start_xyz=start['xyz'],end_xyz=end['xyz'],**i))
    result=dict(recording=path.name,metadata={k:info[k] for k in ('player','shard','date_utc','format_version','md5_valid','duration_ms')},initial_player=snap['player_start'],portable_report=report,parallel_v121=dict(serial_holdout=a,hidden_tile=b,errors=err),conservative=dict(serial_holdout=c,hidden_tile=d,errors=err2),exact_edge_serial_holdout=dict(metrics=ex,errors=ex_err),unresolved=unresolved,limits=['No reference video; local trajectories not independently verified.','Policy tightened after observing the new recording; post-change scores are not a fresh independent holdout.','Remote witness observations may include later events or dynamic geometry.','Conservative candidate policy is diagnostic; v129 portable output and native playback unchanged.'])
    return result,timeline

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('output',type=Path);p.add_argument('recordings',nargs='+',type=Path);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    results=[]
    for i,path in enumerate(a.recordings):
        result,timeline=validate(path);results.append(result);write(a.output/f'timeline_{i+1}.json',timeline)
    write(a.output/'report.json',results)
    print(json.dumps([dict(recording=r['recording'],counts=r['portable_report']['counts'],parallel=r['parallel_v121'],conservative=r['conservative'],exact=r['exact_edge_serial_holdout']) for r in results],indent=2))
if __name__=='__main__':main()
