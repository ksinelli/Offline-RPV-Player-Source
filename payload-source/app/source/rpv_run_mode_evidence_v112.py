"""Audit surviving run bits; never infer an RPV's Always Run preference.
Raw position direction is a snapshot, not a reading of a client option.
Bracketing agreement is evidence only, not a recovered command mode.
"""
from collections import Counter,defaultdict
from pathlib import Path
import argparse,bisect,hashlib,json
from rpv_movement_reconstruction_v71 import ReplaySession,packet_bytes,position
from rpv_local_robe_recognition_v111 import qualify
ROOT=Path(__file__).resolve().parents[1]
A=ROOT/'analysis'

def recorded_mode(op,d):
    if op not in (0x20,0x77,0x78) or type(d)!=int or d&~0x87:return None
    # A clear bit is a direction snapshot, not proof of a walking step.
    return 'run_bit_set' if d&128 else 'run_bit_clear'

def bracket(left,right):
    if left is None or right is None:return 'unbracketed'
    if left['body']!=right['body']:return 'body_change'
    if left['mode']==right['mode']:return 'both_'+left['mode']
    return 'mixed_bits'

def audit(session,manifest,bootstrap,observations):
    if session.sha256!=manifest['recording_sha256'] or session.sha256!=observations['recording_sha256'] or session.sha256!=bootstrap['recording_sha256']:raise ValueError('recording identity mismatch')
    player=bootstrap['world']['player_serial'];p=next(m for m in bootstrap['world']['mobiles'] if m['serial']==player)
    anchors=[dict(index=-1,time_ms=0,opcode='snapshot',raw_direction=p['direction'],mode='run_bit_set' if p['direction']&128 else 'run_bit_clear',body=p['body'],xyz=[p[k] for k in 'xyz'])]; counts=Counter();force=Counter();direct=Counter();actions=manifest['events'];by={r['index']:r for r in actions}
    for i,e in enumerate(session.events):
        b=packet_bytes(session,e);op=b[0]
        if op in (2,0x97):direct[hex(op)]+=1
        if op==0x97:
            if len(b)!=2 or i not in by or by[i]['recorded_direction']!=b[1]:raise ValueError('forcewalk mismatch')
            force[b[1]]+=1
        v=position(b)
        if v and v[0]==player:
            _,xyz,d,body=v;mode=recorded_mode(op,d)
            if mode is None:raise ValueError('unsupported direction')
            counts[(hex(op),mode)]+=1
            anchors.append(dict(index=i,time_ms=e['time_ms'],opcode=hex(op),raw_direction=d,mode=mode,body=body,xyz=list(xyz)))
    ids=[r['index'] for r in anchors];rows=[];classes=Counter();visual=defaultdict(list)
    for w in observations['windows']:
        for r in w['rows']:
            if qualify(r) and r['packet_action']=='step' and r['best']['group'] in (0,2):visual[r['packet_index']].append('run' if r['best']['group']==2 else 'walk')
    for a in actions:
        if a['action']!='step':continue
        i=a['index'];j=bisect.bisect_left(ids,i);left=anchors[j-1] if j else None;right=anchors[j] if j<len(anchors) else None
        evidence=bracket(left,right);classes[evidence]+=1
        rows.append(dict(index=i,time_ms=a['time_ms'],direction=a['direction'],xyz=a['endpoint_xyz'],recorded_mode=None,always_run_preference=None,bracketing_evidence=evidence,previous_snapshot_index=left['index'] if left else None,next_snapshot_index=right['index'] if right else None,previous_snapshot_age_ms=a['time_ms']-left['time_ms'] if left else None,next_snapshot_delay_ms=right['time_ms']-a['time_ms'] if right else None,visual_mode_observations=dict(Counter(visual[i]))))
    return dict(schema='offline-rpv-local-mode-evidence/1',recording_sha256=session.sha256,always_run_preference=None,forcewalk_direction_counts=dict(force),movement_packet_counts=dict(direct),absolute_direction_counts={op:{mode:counts[op,mode] for mode in ('run_bit_set','run_bit_clear')} for op in ('0x20','0x77','0x78')},bracketing_counts=dict(classes),visual_steps=len([r for r in rows if r['visual_mode_observations']]),visual_by_bracket={c:dict(Counter(k for r in rows if r['bracketing_evidence']==c for k,n in r['visual_mode_observations'].items() for _ in range(n))) for c in sorted(classes)},anchors=anchors,rows=rows)

def resolve_mode(*,explicit_direction=None,opcode=None,configuration=None):
    """For future external profile binding. Never use clear snapshot as walk.
    A user-attested option is a policy assumption, not captured input.
    Return no mode for absent/disabled config (disabled permits both modes).
    A raw movement update must be externally verified as an actual step.
    """
    if explicit_direction is not None:
        if opcode!=0x77 or recorded_mode(opcode,explicit_direction) is None:raise ValueError('expected verified 0x77 step')
        return ('run' if explicit_direction&128 else 'walk','recorded_step_flag')
    if configuration not in (None,'confirmed_always_run','confirmed_always_run_off'):raise ValueError('unsupported profile')
    # Even a confirmed option can be overridden by hidden-state logic or scripts;
    # the policy does not determine whether a specific recorded step ran.
    return (None,'user_attested_policy_only' if configuration else 'unknown')

def main():
    p=argparse.ArgumentParser();p.add_argument('rpv',type=Path);p.add_argument('--output',type=Path,default=A/'movement_reconstruction_v112');a=p.parse_args()
    manifest_path=A/'movement_reconstruction_v87/movement_intents.json';boot_path=A/'classicuo_full_v66/bootstrap.json';obs_path=A/'movement_reconstruction_v111/robe_dense.json';m,b,o=(json.loads(x.read_bytes()) for x in (manifest_path,boot_path,obs_path));result=audit(ReplaySession(a.rpv),m,b,o);a.output.mkdir(parents=True,exist_ok=True)
    out=a.output/'local_mode_evidence.json';out.write_text(json.dumps(result,separators=(',',':'))+'\n');report={k:v for k,v in result.items() if k not in ('anchors','rows')};report['evidence_sha256']=hashlib.sha256(out.read_bytes()).hexdigest();report['inputs']={x.name:hashlib.sha256(x.read_bytes()).hexdigest() for x in (manifest_path,boot_path,obs_path)};report['limitations']=['Archived v4 recorder does not serialize Always Run; exact historical executable not verified.','Direction bit on absolute position is a snapshot, not an option or proof of a step.','No local movement modes are assigned from bracketing or gap evidence.','Selected OBS samples are diagnostic and not independent of earlier development.','No playback, timing or coordinate changes.'];(a.output/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
if __name__=='__main__':main()
