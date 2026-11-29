"""Packet-driven UO animation poses, using statically verified 5.0.8.3 rules.

The original unpatched client (MD5 fea4323aec8c71f993aad4af812ab1ed)
contains 0x6E decoder @ 0x428800 -> mobile update @ 0x515470, and character
animation scheduler @ 0x508e82 -> 0x4e4490 -> 0x410290 -> 0x410110.

The update threshold is 62 milliseconds, and each sprite-frame advance is
triggered after delay + 2 *update passes*. Absolute wall-clock phase and
actual time spent in each client pass are not saved by an RPV recording.
We therefore align the 62-ms global update clock with replay time zero,
without interpolation, and retain a separate 100-ms *unverified* movement
pose clock pending walking/running analysis. Frame count is bounded by assets.
"""
from dataclasses import dataclass
from typing import Callable

UO5083_ANIMATION_UPDATE_THRESHOLD_MS = 62
# This clock pertains only to the fallback WALK/RUN pose, not explicit 0x6E.
PROVISIONAL_TICK_MS = 100
RUN_VISIBLE_MS = 200
WALK_VISIBLE_MS = 400

@dataclass(frozen=True)
class AnimationCommand:
    serial: int
    raw_action: int
    frame_count: int
    repeats: int
    backwards: bool
    loop: bool
    delay: int
    start_ms: int

@dataclass(frozen=True)
class Pose:
    action: int
    frame_index: int
    source: str
    raw_action: int | None = None
    mode_provenance: str = "not_applicable"


def decode_animation_command(packet: bytes, time_ms: int) -> AnimationCommand:
    if len(packet) != 14 or packet[0] != 0x6E:
        raise ValueError('Expected 14-byte 0x6E character-animation packet')
    return AnimationCommand(
        serial=int.from_bytes(packet[1:5], 'big'),
        raw_action=int.from_bytes(packet[5:7], 'big'),
        frame_count=int.from_bytes(packet[7:9], 'big'),
        repeats=int.from_bytes(packet[9:11], 'big'),
        backwards=bool(packet[11]),
        loop=bool(packet[12]),
        delay=packet[13],
        start_ms=time_ms,
    )


def update_passes_since(start_ms:int, now_ms:int, threshold_ms:int=UO5083_ANIMATION_UPDATE_THRESHOLD_MS,
                        epoch_ms:int=0)->int:
    """Number of modeled global scheduler passes STRICTLY after a command.

    Client clock phase isn't recorded; epoch=0 is a declared approximation.
    At t=now=start exactly on a scheduled tick, packet initialization wins.
    """
    if threshold_ms<1:raise ValueError('threshold_ms must be positive')
    if now_ms<start_ms:return 0
    return max(0,(now_ms-epoch_ms)//threshold_ms-(start_ms-epoch_ms)//threshold_ms)


def _command_frame(cmd:AnimationCommand, t_ms:int, available_frames:int,
                   tick_ms:int=UO5083_ANIMATION_UPDATE_THRESHOLD_MS,
                   epoch_ms:int=0)->int|None:
    if available_frames<=0 or t_ms < cmd.start_ms:
        return None
    requested=cmd.frame_count if cmd.frame_count else available_frames
    count=max(1,min(requested,available_frames))
    # 0x410290 increments a per-character update-pass counter until it is
    # greater than the delay field, then calls 0x410110 and resets the counter.
    # Because the initial counter is zero, a frame transition occurs every
    # (delay + 2) scheduler calls; these are NOT necessarily fixed-duration
    # millisecond intervals in the actual Windows client.
    passes=update_passes_since(cmd.start_ms,t_ms,tick_ms,epoch_ms)
    transitions=passes//(cmd.delay+2)

    # Source: 0x515530..0x515584 initializes frame/repeat indices and flags;
    # 0x410110 selects forward/backward, handles repeats, and (when loop=1)
    # performs ONE return trip instead of unbounded looping.
    # A repeat count of zero acts like an unbounded repeat in the forward path.
    backwards=cmd.backwards
    repeats=cmd.repeats
    if repeats==0:
        index=transitions%count
        return count-1-index if backwards else index
    primary_frames=count*repeats
    if transitions<primary_frames:
        index=transitions%count
        return count-1-index if backwards else index
    # 0x410110 returns from the last endpoint, skipping its duplicate.
    if cmd.loop and count>1:
        back_steps=transitions-primary_frames
        if back_steps<count-1:
            return 1+back_steps if backwards else count-2-back_steps
    return None


def select_pose(mob, t_ms:int, available_frames:int|None=None,
                tick_ms:int=PROVISIONAL_TICK_MS,
                action_mapper:Callable[[int],int]|None=None,
                command_tick_ms:int=UO5083_ANIMATION_UPDATE_THRESHOLD_MS)->Pose:
    """Select authentic packet animation frame; keep walking fallback separate.

    0x6E phase advances on the reconstructed global 62ms update schedule.
    The lower-confidence walk/run fallback is still packet-position driven,
    with no sub-tile position smoothing or made-up movement mode.
    """
    cmd=getattr(mob,'anim_command',None)
    if cmd:
        action=(action_mapper(cmd.raw_action) if action_mapper else
                cmd.raw_action if 0 <= cmd.raw_action <= 34 else None)
        if action is not None:
            f=_command_frame(cmd,t_ms,available_frames or max(1,cmd.frame_count),
                             command_tick_ms)
            if f is not None:
                return Pose(action,f,'packet_0x6e_client_group' if action_mapper else 'packet_0x6e',cmd.raw_action, 'explicit_0x6e_command')
    last=getattr(mob,'last_move_ms',-100000)
    direction=getattr(mob,'direction',0)
    run=bool(direction&0x80)
    run_provenance='recorded_direction_bit7'
    if not getattr(mob,'movement_run_flag_known',True):
        # The 0x97 command byte does not authenticate a running state.
        # Preserve v0.32 visuals for now, but EXPOSE the unsupported
        # step-gap heuristic instead of mislabeling it as recorded input.
        gap=getattr(mob,'last_step_interval_ms',None)
        if gap is not None:
            run = gap < 300
            run_provenance='inferred_from_0x97_step_gap'
        else:
            run_provenance='unverified_0x97_defaults_walk'
    interval=RUN_VISIBLE_MS if run else WALK_VISIBLE_MS
    if 0<=t_ms-last<interval:
        action=2 if run else 0
        frame=max(0,t_ms-last)//tick_ms
        if available_frames:frame%=max(1,available_frames)
        return Pose(action,int(frame),'movement_packet',mode_provenance=run_provenance)
    return Pose(4,0,'stand',mode_provenance='no_active_movement_pose')


def frame_for_action(pose:Pose, group_length:int)->int:
    if group_length<=0:raise ValueError('Empty animation frames')
    return pose.frame_index % group_length
