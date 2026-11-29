"""Pure, source-derived UO 5.0.8.3 native movement screen-offset arithmetic.

Reconstructed from verified original client instructions at 0x506550..0x50668C.
The client calls this with direction, queue-progress count (0x7d84e0) and a
state-dependent divisor (0x7d8500). This does NOT reconstruct when progress
advances, the original client's frame clock, or original-client queue state.

Do not apply these offsets in the offline renderer without first verifying the
missing temporal state. Doing so would invent motion, violating the user's
historical-fidelity requirement.
"""
from __future__ import annotations

# The eight formula pairs are the actual signed numerators used for the
# original screen offsets; no interpolation curve or guessed duration.
_DIRECTION_NUMERATORS = (
    (22, -22),  # N
    (44, 0),    # NE
    (22, 22),   # E
    (0, 44),    # SE
    (-22, 22),  # S
    (-44, 0),   # SW
    (-22, -22), # W
    (0, -44),   # NW
)

def _x86_signed_div(numerator: int, divisor: int) -> int:
    """Model x86 signed integer division's truncate-toward-zero semantics."""
    if divisor == 0:
        raise ZeroDivisionError('The native divisor must not be zero')
    sign = -1 if (numerator < 0) != (divisor < 0) else 1
    return sign * (abs(numerator) // abs(divisor))


def native_step_offsets(direction: int, progress: int, divisor: int) -> tuple[int,int]:
    """Return exact (screen component A, B) for specified queue state.

    `direction` is the 0..7 client direction index, `progress` is the
    client's per-step progress counter, `divisor` is its state-dependent
    per-step progress total. Neither is known absolutely for an RPV alone.
    """
    if not isinstance(direction,int) or not 0 <= direction <= 7:
        raise ValueError('direction must be an integer 0..7')
    if not isinstance(progress,int) or progress < 0:
        raise ValueError('progress must be a nonnegative integer')
    if not isinstance(divisor,int) or divisor <= 0:
        raise ValueError('divisor must be a positive integer')
    x,y = _DIRECTION_NUMERATORS[direction]
    return _x86_signed_div(x*progress,divisor), _x86_signed_div(y*progress,divisor)
