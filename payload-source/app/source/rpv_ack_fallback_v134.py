"""Audit the provisional no-collision-veto turn-first model against raw RPV anchors.
This is an XY diagnostic; not a rendered clip or proof of historical coordinates.
Each anchor resets the pose; no movement is inserted to close residuals.
"""
import argparse, collections, json
from pathlib import Path
from rpv_inspector import inspect
from rpv_portable_movement_v129 import extract
from offline_rpv import DIRECTIONS


def transition(xy, facing, direction):
    d = direction & 7
    if d != facing:
        return tuple(xy), d, 'turn'
    dx, dy = DIRECTIONS[d]
    q = (xy[0]+dx, xy[1]+dy)
    if not all(0 <= v <= 65535 for v in q):
        raise ValueError('coordinate outside unsigned range')
    return q, d, 'step'


def audit_local(local):
    if not local or local[0]['source'] != 'bootstrap':
        raise ValueError('missing bootstrap')
    start = local[0]; xy = tuple(start['xyz'][:2]); facing = start['direction'] & 7
    intervals = []; rows = []; pending = []; counts = collections.Counter()
    last = start
    for r in local[1:]:
        if r['index'] <= last['index'] or r['time_ms'] < last['time_ms']:
            raise ValueError('event order')
        last = r
        if r['source'] == 'ack_prediction':
            before = xy
            xy, facing, action = transition(xy, facing, r['direction'])
            row = dict(index=r['index'], time_ms=r['time_ms'], direction=r['direction'], before_xy=before, after_xy=xy, action=action, provenance='provisional_turn_first')
            pending.append(row); rows.append(row); counts[action] += 1
        elif r['source'] == 'absolute_packet':
            q = tuple(r['xyz'][:2]); residual = (q[0]-xy[0],q[1]-xy[1]); match = q == xy and (r['direction'] & 7) == facing
            intervals.append(dict(start_ms=start['time_ms'],end_ms=r['time_ms'],start_index=start['index'],end_index=r['index'],commands=len(pending), predicted_xy=xy, recorded_xyz=r['xyz'], residual_xy=residual,xy_and_facing_match=match))
            counts['anchors'] += 1; counts['matching_anchors'] += match
            counts['commands_in_matching_intervals'] += len(pending) if match else 0
            for item in pending: item['endpoint_compatible'] = match
            start=r; xy=q; facing=r['direction']&7; pending=[]
        else: raise ValueError('unknown event')
    counts['unbracketed_commands'] = len(pending)
    counts['commands'] = len(rows)
    return dict(counts=counts,intervals=intervals,rows=rows)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('rpv',type=Path);p.add_argument('out',type=Path);a=p.parse_args()
    local,*_=extract(inspect(a.rpv));result=audit_local(local)
    a.out.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result['counts']))
if __name__=='__main__':main()
