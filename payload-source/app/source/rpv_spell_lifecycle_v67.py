"""Arch Enemy v67 presentation-only inferred retirement of stale spell items.
Original v66 feed stays intact. No invented movement, no new packet events.
Transient classification is recording-specific, not a universal UO item rule.
"""
import argparse, copy, hashlib, json
from pathlib import Path

WALL=0x80
FIELDS={0x3915,0x3922}
RANGE=24  # conservative experimental client-cache boundary, not proven original range

def xyz(m): return (m['x'],m['y'],m['z'])
def transient(i):
    return i['parent']==0 and i['hue']==0 and i['art'] in ({WALL}|FIELDS)
def chebyshev(a,b): return max(abs(a[0]-b[0]),abs(a[1]-b[1]))
def adjacent(a,b): return chebyshev(a,b)==1 and abs(a[2]-b[2])<=2

def correct(boot,clip):
    if clip['schema']!='offline-rpv-native-clip/1': raise ValueError('Unexpected clip')
    result=copy.deepcopy(clip)
    w=boot['world']; player=w['player_serial']
    mobs={m['serial']:m for m in w['mobiles']}
    spells={i['serial']:(i,boot['time_ms']) for i in w['items'] if transient(i)}
    retired=[]
    for e in result['events']:
        t=e['time_ms'];pid=e['packet_id']; removed=set(e['items_remove'])
        # Existing packet removal takes priority. Upserts at this event are never suppressed.
        refreshed={i['serial'] for i in e['items_upsert']}
        for s in removed|refreshed: spells.pop(s,None)
        for s in e['mobiles_remove']: mobs.pop(s,None)
        def retire(s,reason,witness):
            i,seen=spells.pop(s)
            e['items_remove'].append(s)
            retired.append({'time_ms':t,'index':e['index'],'serial':s,'art':i['art'],'xyz':xyz(i),'last_seen_ms':seen,'reason':reason,'witness':witness})
        # Exact authoritative player positions only; no guessed forced-step positions.
        if pid==0x20:
            for m in e['mobiles_upsert']:
                if m['serial']!=player: continue
                for s,(i,seen) in list(spells.items()):
                    if chebyshev(xyz(m),xyz(i))>RANGE:
                        retire(s,'outside_conservative_cache_radius',{'player_xyz':xyz(m),'radius':RANGE})
        # Actual adjacent non-player 0x77 traversal of an occupied same-Z tile.
        # No inference from stationary upserts, incoming snapshots, teleport jumps, or fields.
        if pid==0x77:
            for m in e['mobiles_upsert']:
                s=m['serial'];prev=mobs.get(s)
                if s==player or prev is None or not adjacent(xyz(prev),xyz(m)):continue
                for k,(i,seen) in list(spells.items()):
                    if i['art']==WALL and xyz(i)==xyz(m) and seen<t:
                        retire(k,'recorded_adjacent_mobile_traversal',{'serial':s,'from':xyz(prev),'to':xyz(m)})
        for m in e['mobiles_upsert']:
            # Non-position packets may reintroduce cached mobile data, not direct coordinates.
            if pid in (0x20,0x77,0x78):mobs[m['serial']]=m
        for i in e['items_upsert']:
            if transient(i): spells[i['serial']]=(i,t)
    return result,retired

def active_at(boot,clip,t):
    items={i['serial']:i for i in boot['world']['items']}
    for e in clip['events']:
        if e['time_ms']>t:break
        for s in e['items_remove']: items.pop(s,None)
        for i in e['items_upsert']:items[i['serial']]=i
    return items

def write_json(path,data):
    path.write_text(json.dumps(data,sort_keys=True,separators=(',',':'))+'\n',encoding='utf-8')

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('input',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    boot_bytes=(a.input/'bootstrap.json').read_bytes(); boot=json.loads(boot_bytes);clip=json.loads((a.input/'clip.json').read_bytes())
    if hashlib.sha256(boot_bytes).hexdigest()!=clip['bootstrap_sha256']:raise ValueError('Bootstrap mismatch')
    result,retired=correct(boot,clip)
    # Every single original field except the additive item removal list remains byte-equivalent as JSON values.
    assert len(result['events'])==len(clip['events'])
    for old,new in zip(clip['events'],result['events']):
        assert all(old[k]==new[k] for k in old if k!='items_remove')
        assert new['items_remove'][:len(old['items_remove'])]==old['items_remove']
    a.output.mkdir(parents=True,exist_ok=True);(a.output/'bootstrap.json').write_bytes(boot_bytes)
    write_json(a.output/'clip.json',result)
    before=active_at(boot,clip,471672);after=active_at(boot,result,471672)
    watched=[0x40dc0840,0x40dbfcc0,0x40dc0940]
    report={'packet_count':len(result['events']),'duration_ms':result['end_ms'],'clip_sha256':hashlib.sha256((a.output/'clip.json').read_bytes()).hexdigest(),'original_clip_sha256':hashlib.sha256((a.input/'clip.json').read_bytes()).hexdigest(),'bootstrap_sha256':clip['bootstrap_sha256'],'synthetic_retirements':len(retired),'reason_counts':{r:sum(x['reason']==r for x in retired) for r in {x['reason'] for x in retired}},'test_timestamp_ms':471672,'before_watched_present':[hex(s) for s in watched if s in before],'after_watched_present':[hex(s) for s in watched if s in after],'wall_count_before':sum(i['art']==WALL and transient(i) for i in before.values()),'wall_count_after':sum(i['art']==WALL and transient(i) for i in after.values()),'retirements':retired,'limitations':['inferred cache/expiry, not original delete packets','collision and early teleport movement reconstruction not corrected','no native Windows runtime test']}
    write_json(a.output/'report.json',report)
    print(json.dumps({k:v for k,v in report.items() if k!='retirements'},indent=2))
if __name__=='__main__':main()
