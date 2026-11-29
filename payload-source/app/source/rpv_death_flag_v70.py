"""Recording-specific death-association cleanup and opt-in flag-route presentation.
All original events retained in v66 and v69. No new packet timestamps.
"""
import argparse,copy,json,hashlib
from pathlib import Path
from rpv_player_core_v53 import ReplaySession
from rpv_reconcile_v68 import DIRS,xyz
from rpv_wall_expiry_v69 import write,sha
GHOSTS={402,403,0x25f,0x260}
LIVING={400,401}

def correct(boot,raw,base,session):
    out=copy.deepcopy(base); events=out['events']; p=boot['world']['player_serial']; active={m['serial']:m for m in boot['world']['mobiles']}; items={i['serial']:i for i in boot['world']['items']}; candidates={}; records=[]
    for i,e in enumerate(events):
        t=e['time_ms']; orig=raw['events'][i]; assert orig['index']==e['index']==i
        for s in e['mobiles_remove']:active.pop(s,None)
        for m in e['mobiles_upsert']:active[m['serial']]=m
        if orig['packet_id']==0xaf:
            ev=session.events[i]; data=session._raw[ev['raw_offset']:ev['raw_offset']+ev['packet_size']]; assert len(data)==13 and data[0]==0xaf
            s=int.from_bytes(data[1:5],'big'); c=int.from_bytes(data[5:9],'big'); corpse=items.get(c)
            if s!=p and corpse and corpse['art']==0x2006:
                candidates[c]=(s,t,i)
        for c in e['items_remove']:
            assoc=candidates.pop(c,None); items.pop(c,None)
            if not assoc:continue
            s,born,idx=assoc; m=active.get(s); rec={'death_index':idx,'death_ms':born,'corpse_serial':c,'mobile_serial':s,'corpse_remove_ms':t,'corpse_remove_index':i,'removed':False}
            # Require immediate server corpse delete, a still-living cached mobile,
            # and no subsequent partial updates before explicit deletion/full refresh.
            if not (0<=t-born<=100 and m and m['body'] in LIVING and s not in {a['serial'] for a in e['mobiles_upsert']}):
                rec['reason']='not a cached living mobile at immediate corpse deletion';records.append(rec);continue
            follow=next((f for f in events[i+1:] if s in f['mobiles_remove'] or any(a['serial']==s for a in f['mobiles_upsert']) or any(a['parent']==s for a in f['items_upsert'])),None)
            if follow:
                rec['next_ms']=follow['time_ms'];rec['next_packet_id']=follow['packet_id']
            complete=False
            if follow and follow['packet_id']==0x78:
                fm=next((a for a in follow['mobiles_upsert'] if a['serial']==s),None)
                complete=bool(fm and set(fm['equipment'].values())<={a['serial'] for a in follow['items_upsert']})
            if follow and (s in follow['mobiles_remove'] or complete):
                e['mobiles_remove'].append(s);active.pop(s,None);rec['removed']=True;rec['reason']='recorded death and immediate corpse delete; no partial update before removal/full snapshot'
            else:rec['reason']='partial or uncertain subsequent update; native death/ghost handling still needed'
            records.append(rec)
        for item in e['items_upsert']:items[item['serial']]=item
    return out,records

def apply_route(base,route,player):
    out=copy.deepcopy(base); prev=(5912,456,0)
    for idx,t,d,a,q,observed in route:
        a,q=tuple(a),tuple(q);assert a==prev and (q==a or ((q[0]-a[0],q[1]-a[1]) in DIRS and abs(q[2]-a[2])<=5))
        e=out['events'][idx];assert e['time_ms']==t and e['packet_id']==0x97 and e['forced_direction']&7==d and len(e['mobiles_upsert'])==1
        m=e['mobiles_upsert'][0];assert m['serial']==player
        e['recorded_packet_id']=e['packet_id'];e['presentation_provenance']='v70_experimental_obs_ranked_flag_route_not_recorded_absolute_xyz';e['packet_id']=0x20
        m['x'],m['y'],m['z']=q;m['direction']=d if a==q else DIRS.index((q[0]-a[0],q[1]-a[1]));prev=q
    return out

def main():
    arg=argparse.ArgumentParser(description=__doc__);arg.add_argument('rpv',type=Path);arg.add_argument('analysis',type=Path);a=arg.parse_args();old=a.analysis/'classicuo_full_v69';rawpath=a.analysis/'classicuo_full_v66/clip.json';out=a.analysis/'classicuo_full_v70';out.mkdir(exist_ok=True)
    boot=json.loads((old/'bootstrap.json').read_bytes());raw=json.loads(rawpath.read_bytes());base=json.loads((old/'clip.json').read_bytes());session=ReplaySession(a.rpv)
    assert session.sha256==boot['recording_sha256'];assert len(session.events)==len(raw['events'])==len(base['events'])==46109
    corrected,records=correct(boot,raw,base,session);route=json.loads((out/'flag_route_candidate.json').read_bytes());guided=apply_route(corrected,route,boot['world']['player_serial']);(out/'bootstrap.json').write_bytes((old/'bootstrap.json').read_bytes());write(out/'clip.json',corrected);write(out/'clip_flag_experiment.json',guided)
    report={'death_associations':records,'added_mobile_removals':sum(r['removed'] for r in records),'route_events':len(route),'route_inferred_edges':sum(not r[-1] for r in route),'route_start':route[0][3],'route_end':route[-1][4],'route_alignment_video_ms':[403133,410800,413000],'route_limitation':'exploratory ranking; allows a hold or adjacent observed-surface tile with heading deviation up to two octants, five inferred edges, approximate video alignment; pickup range not independently confirmed; no animation timing claim','clip_sha256':sha(out/'clip.json'),'experimental_sha256':sha(out/'clip_flag_experiment.json'),'baseline_sha256':sha(old/'clip.json'),'bootstrap_sha256':sha(out/'bootstrap.json'),'recording_sha256':session.sha256};write(out/'report.json',report);print(json.dumps(report,indent=2))
if __name__=='__main__':main()
