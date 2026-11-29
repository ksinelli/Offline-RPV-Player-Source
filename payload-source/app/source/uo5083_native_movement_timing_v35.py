#!/usr/bin/env python3
"""Exact *conditional* queue-timing primitives from original UO 5.0.8.3.

Source: MD5 fea4323aec8c71f993aad4af812ab1ed, in particular
0x508D8C-0x508DEB, 0x506828-0x506915, 0x4E4790-0x4E4803.

This is NOT a complete per-video-frame player movement simulator: the RPV
has no authoritative client-side queue state, scheduler phase, or visual tick
history. Do not use as automatic pixel interpolation in RPV exports.
"""
from __future__ import annotations
from dataclasses import dataclass

RECORD_COUNT = 1000
RECORD_SIZE = 2
ANIMINFO_EXPECTED_BYTES = RECORD_COUNT * RECORD_SIZE
DEFAULT_FIRST = 4
DEFAULT_SECOND = 2
QUEUE_UPDATE_GATE_MS = 76

@dataclass(frozen=True)
class BodyMovementParameters:
    body: int
    first: int
    second: int
    fell_back_to_client_defaults: bool


def load_animinfo(data: bytes | None) -> tuple[BodyMovementParameters, ...]:
    """Read UO's first 1000 two-byte body timing entries.

    The original client reads one signed byte for each component, replacing
    BOTH components with (4,2) when either byte is zero, or using (4,2)
    everywhere when the file does not open. ``None`` means KNOWN absent,
    not an unknown resource. Do not pass None for unprovided assets.

    Real clients may accept extra bytes after these first 2000 bytes; they do
    not affect the 1000 records consumed by the verified loader loop.
    """
    if data is not None and len(data) < ANIMINFO_EXPECTED_BYTES:
        raise ValueError(f'animinfo.mul needs at least {ANIMINFO_EXPECTED_BYTES} bytes; got {len(data)}')
    result = []
    for body in range(RECORD_COUNT):
        if data is None:
            first, second, fallback = DEFAULT_FIRST, DEFAULT_SECOND, True
        else:
            first = int.from_bytes(data[body*2:body*2+1], 'little', signed=True)
            second = int.from_bytes(data[body*2+1:body*2+2], 'little', signed=True)
            fallback = first == 0 or second == 0
            if fallback:
                first, second = DEFAULT_FIRST, DEFAULT_SECOND
        result.append(BodyMovementParameters(body, first, second, fallback))
    return tuple(result)


def trunc_div(numerator: int, denominator: int) -> int:
    """Emulate x86 IDIV rounding toward zero (no float arithmetic)."""
    if not isinstance(numerator, int) or not isinstance(denominator, int):
        raise TypeError('integer operands required')
    if denominator == 0:
        raise ZeroDivisionError('zero divisor')
    return (-1 if (numerator < 0) != (denominator < 0) else 1) * (abs(numerator)//abs(denominator))


def queue_step_divisor(params: BodyMovementParameters, *, second_component: bool = False,
                       half_divisor_state: bool = False, special_delta: int | None = None) -> int:
    """Calculate the native step completion threshold, for KNOWN state flags.

    Normal branch at 0x5068BB/0x5068E4 selects body timing component A/B;
    a nonzero flag at mobile+0x140 or bit 0 of mobile+0x271 selects the
    half-divisor path. 0x50687D-0x5068B4's special state (0x7D850C) instead
    uses first + 2 * trunc((previous height - next height)/11) provided
    ``special_delta`` is known. This branch cannot coexist with the half
    branch in the traced native control flow. All inputs are explicitly
    supplied; missing state must not be guessed.

    Positive-divisor check is intentional fail-closed archival behavior;
    an abnormal negative signed-byte entry is not normalized by guessing.
    """
    if not isinstance(params, BodyMovementParameters):
        raise TypeError('expected BodyMovementParameters')
    if not isinstance(second_component, bool) or not isinstance(half_divisor_state, bool):
        raise TypeError('flags must be booleans')
    if special_delta is not None:
        if half_divisor_state or not isinstance(special_delta, int):
            raise ValueError('special_delta requires normal state and integer delta')
        divisor = params.first + 2 * trunc_div(special_delta, 11)
    else:
        divisor = params.second if second_component else params.first
        if half_divisor_state:
            divisor = trunc_div(divisor, 2)
    if divisor <= 0:
        raise ValueError('nonpositive native divisor; do not invent a replacement')
    return divisor


def queue_progress_tick(progress: int, divisor: int, *, same_direction: bool) -> tuple[int, bool]:
    """One *eligible* native movement update, not one packet or one video frame.

    The 0x50684B counter increment occurs before the divisor comparison at
    0x506915. A step finishes if progress >= divisor or facing differs;
    on the completion path 0x5069D0 zeroes the counter. The calling code must
    supply the client's actual direction match and eligibility state.
    """
    if type(progress) is not int or progress < 0 or type(divisor) is not int or divisor <= 0:
        raise ValueError('progress must be nonnegative and divisor positive integers')
    if not isinstance(same_direction, bool):
        raise TypeError('same_direction must be boolean')
    next_progress = progress + 1
    finished = next_progress >= divisor or not same_direction
    return (0 if finished else next_progress), finished
