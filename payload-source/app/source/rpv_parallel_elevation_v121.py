"""Offline, recording-independent parallel-lane elevation candidates.
Consumes a normalized *original* packet feed and bootstrap (not patched presentation).
No changes to playback, packet times, XY or absolute positions.
"""
import argparse, bisect, collections, hashlib, json
from pathlib import Path
from dataclasses import dataclass

LIVING={400,401}
POSITION_OPS={0x20,0x77,0x78}

def xyz(m): return tuple(m[k] for k in 'xyz')

@dataclass(frozen=True)
class Edge:
    index:int
    time:int
    serial:int
    src:tuple
    dst:tuple

def extract(boot,feed):
    player=boot['world']['player_serial']
    last={m['serial']:(xyz(m),m['body'],boot['time_ms']) for m in boot['world']['mobiles'] if m['serial']!=player}
    edges=[]
    for e in feed['events']:
        for s in e['mobiles_remove']: last.pop(s,None)
        if e.get('recorded_packet_id',e['packet_id'])!=e['packet_id']:
            raise ValueError('Use original normalized feed, not presentation overlay')
        if e['packet_id'] not in POSITION_OPS: continue
        for m in e['mobiles_upsert']:
            s=m['serial'];t=e['time_ms'];q=xyz(m)
            if s==player:continue
            p=last.get(s);last[s]=(q,m['body'],t)
            if e['packet_id']!=0x77 or not p or p[1] not in LIVING or m['body'] not in LIVING:continue
            a=p[0]
            if 0<=t-p[2]<=750 and max(abs(a[0]-q[0]),abs(a[1]-q[1]))==1 and abs(a[2]-q[2])<=5:
                edges.append(Edge(e['index'],t,s,a,q))
    return edges

class Witnesses:
    def __init__(self,edges):
        self.edges=collections.defaultdict(list);self.tiles=collections.defaultdict(list)
        for e in edges:
            self.edges[e.src[:2],e.dst[:2]].append((e.src[2],e.dst[2],e))
            self.edges[e.dst[:2],e.src[:2]].append((e.dst[2],e.src[2],e))
            for p in (e.src,e.dst):self.tiles[p[:2]].append((p[2],e))
    def baseline(self,src,dst,fallback,exclude=None):
        # v84-style exact directed transition / reachable single destination.
        exact={b for a,b,e in self.edges.get((src[:2],dst),()) if e.serial!=exclude and a==src[2] and e.src[:2]==src[:2]}
        if len(exact)==1:return next(iter(exact))
        if not exact:
            zs={z for z,e in self.tiles.get(dst,()) if e.serial!=exclude and abs(z-src[2])<=5}
            if len(zs)==1:return next(iter(zs))
        return fallback
    def propose(self,src,dst,*,exclude=None,hide_destination=False):
        """Candidate only. Requires same-start-Z, nonflat, independently witnessed parallel edges.
        No diagonal extrapolation, no ambiguous stacked destinations, and at least one immediately adjacent lane.
        hide_destination removes target-tile evidence for the spatial holdout test.
        """
        src=tuple(src);dst=tuple(dst);dx,dy=dst[0]-src[0],dst[1]-src[1]
        if abs(dx)+abs(dy)!=1:return None
        def usable(e):
            return e.serial!=exclude and not(hide_destination and dst in (e.src[:2],e.dst[:2]))
        def tile(p):return {z for z,e in self.tiles.get(p,()) if usable(e)}
        # Any competing level at the source is a reason to abstain, even if out of reach.
        if tile(src[:2])-{src[2]}:return None
        lanes={};all_z=set();support=[]
        for offset in (-3,-2,-1,1,2,3):
            ox,oy=-dy*offset,dx*offset
            a=(src[0]+ox,src[1]+oy);b=(dst[0]+ox,dst[1]+oy)
            rows=[(z,w,e) for z,w,e in self.edges.get((a,b),()) if usable(e)]
            if not rows:continue
            pairs={(z,w) for z,w,e in rows}
            # A neighboring lane at another elevation is not evidence about this surface.
            same=[(z,w,e) for z,w,e in rows if z==src[2]]
            if not same:continue
            if len(pairs)!=1 or len(tile(a))!=1 or len(tile(b))!=1:return None
            z,w=next(iter(pairs));all_z.add(w);lanes[offset]=w;support.extend(e for _,_,e in same)
        if len(all_z)!=1 or len(lanes)<2 or not any(abs(k)==1 for k in lanes):return None
        z=next(iter(all_z))
        if z==src[2] or abs(z-src[2])>5:return None
        if len({e.serial for e in support})<2:return None
        target=tile(dst)
        if target-{z}:return None
        # Blind lateral extrapolation is weaker than direct tile support.
        # Demand three contiguous lanes on one side, or a bounded interpolation
        # with immediately adjacent lanes on both sides.
        if not target and not ({-1,1}<=lanes.keys() or {1,2,3}<=lanes.keys() or {-1,-2,-3}<=lanes.keys()):return None
        return dict(z=z,lanes=sorted(lanes),serials=sorted({e.serial for e in support}),witness_indices=sorted({e.index for e in support}))

def evaluate(edges,w):
    result=collections.Counter();spatial=collections.Counter();errors=[]
    for e in edges:
        src=e.src;dst=e.dst[:2];truth=e.dst[2]
        base=w.baseline(src,dst,src[2],exclude=e.serial)
        p=w.propose(src,dst,exclude=e.serial)
        result['total']+=1;result['baseline_correct']+=base==truth;result['combined_correct']+=(p['z'] if p else base)==truth
        if p:
            result['proposed']+=1;result['proposal_correct']+=p['z']==truth;result['changed']+=p['z']!=base
            result['rescued']+=base!=truth and p['z']==truth;result['regressed']+=base==truth and p['z']!=truth
            if p['z']!=truth:errors.append(dict(index=e.index,src=src,dst=e.dst,proposal=p))
        q=w.propose(src,dst,exclude=e.serial,hide_destination=True)
        spatial['total']+=1
        if q:
            spatial['proposed']+=1;spatial['correct']+=q['z']==truth
            if q['z']!=truth:errors.append(dict(index=e.index,src=src,dst=e.dst,proposal=q,mode='hidden_target_tile'))
    return dict(result),dict(spatial),errors

def audit_local(timeline,commands,w):
    """Walk packet order; candidate Z propagates only through turns and supported steps.
    Reset on every absolute anchor. Never change endpoint XY or infer missing moves.
    """
    by={q['index']:q for q in commands};changes=[];predicted={};prev=None;body=None
    for r in timeline:
        orig=tuple(r['xyz']);i=r['index'];p=None
        if r['source']!='ack_prediction':body=r['body'];q=orig
        elif prev is None or body not in LIVING:q=orig
        elif r['interval'] not in ('position_endpoint','paired_teleport_departure'):q=orig
        elif by[i]['acknowledged_action']=='turn' and prev[:2]==orig[:2]:q=prev
        else:
            p=w.propose(prev,orig[:2]);q=(*orig[:2],p['z']) if p else orig
        if q!=orig:changes.append(dict(index=i,time_ms=r['time_ms'],before=orig,xyz=q,evidence=p,interval=r.get('interval')))
        predicted[i]=q;prev=q
    # Preserve previously matched endpoints, and do not let a candidate create
    # a new implausible step on rejoining the baseline. Reject by full bracket.
    bracket=collections.defaultdict(list)
    for r in timeline:
        if r['source']=='ack_prediction':bracket[r['end_anchor_index']].append(r)
    bad=set()
    for end,rs in bracket.items():
        if predicted[rs[-1]['index']]!=tuple(rs[-1]['xyz']):bad.add(end)
        for a,b in zip(rs,rs[1:]):
            old=abs(a['xyz'][2]-b['xyz'][2]);new=abs(predicted[a['index']][2]-predicted[b['index']][2])
            if new>max(old,5):bad.add(end)
    for end in bad:
        for r in bracket[end]:predicted[r['index']]=tuple(r['xyz'])
    changes=[r for r in changes if predicted[r['index']]!=tuple(r['before'])]
    return changes,predicted


def validate(timeline,pred,checks):
    ids=[r['index'] for r in timeline];base={r['index']:tuple(r['xyz']) for r in timeline}
    absolute=[r['index'] for r in timeline if r['source']!='ack_prediction']
    assert set(ids)==set(pred) and all(pred[i]==base[i] for i in absolute)
    assert all(pred[i][:2]==base[i][:2] for i in ids)
    last={r['end_anchor_index']:r['index'] for r in timeline if r['source']=='ack_prediction' and r['interval'] in ('position_endpoint','paired_teleport_departure')}
    assert all(pred[i]==base[i] for i in last.values())
    scores=collections.Counter()
    for check in checks:
        e=check['evidence'];i=ids[bisect.bisect_left(ids,e['index'])-1];truth=tuple(e['xyz']);scores['total']+=1
        scores['baseline_exact']+=base[i]==truth;scores['candidate_exact']+=pred[i]==truth;scores['changed_effect_predictions']+=base[i]!=pred[i]
    return dict(positions=len(ids),absolute_and_bootstrap_preserved=len(absolute),matched_interval_endpoints_preserved=len(last),effect_proxy=dict(scores))

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for arg in ('bootstrap','original_feed','timeline','commands','output'):a.add_argument(arg,type=Path)
    a.add_argument('--effects',type=Path)
    x=a.parse_args();load=lambda p:json.loads(p.read_bytes());boot=load(x.bootstrap);feed=load(x.original_feed)
    if hashlib.sha256(x.bootstrap.read_bytes()).hexdigest()!=feed['bootstrap_sha256']:raise ValueError('Mismatched bootstrap')
    edges=extract(boot,feed);w=Witnesses(edges);metrics,spatial,errors=evaluate(edges,w);timeline=load(x.timeline);changes,pred=audit_local(timeline,load(x.commands),w)
    validation=validate(timeline,pred,load(x.effects) if x.effects else [])
    report=dict(recording_sha256=boot['recording_sha256'],original_feed_sha256=hashlib.sha256(x.original_feed.read_bytes()).hexdigest(),remote_edges=len(edges),leave_one_serial_out=metrics,hidden_target_tile=spatial,remote_errors=errors,local_candidates=changes,local_validation=validation,playback_modified=False,limitations=['Normalized original feed, not raw RPV bytes; proxy transition extraction.','Baseline uses persistence without map assets; not directly comparable to v84 map-assisted benchmark.','Offline witness pool can include later observations and changing geometry; not a guarantee of walkability. Only single-facet normalized feeds supported; no facet-change segmentation.','Candidate-only; no changes to native playback.'])
    x.output.mkdir(parents=True,exist_ok=True);(x.output/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k not in ('remote_errors','local_candidates')},indent=2));print('local candidates:',len(changes));print([(r['index'],r['before'],r['xyz']) for r in changes])
if __name__=='__main__':main()
