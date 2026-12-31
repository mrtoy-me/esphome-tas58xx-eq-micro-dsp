"""The math: the DSP's coefficient words, and how loud a chain of biquads gets over frequency"""

from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from itertools import accumulate
import math
import operator

# 5.27 fixed point as the TI tuning software packs it
COEFFICIENT_LIMIT = 16.0
COEFFICIENT_UNIT = (2**31 - 1) / COEFFICIENT_LIMIT
# The DSP reads a word as word / 2^27
WORD_ONE = 1 << 27
WORD_MAX = 0xFFFFFFFF
# Biquads are designed for 96 kHz, the DSP rate with 48 or 96 kHz input. With 44.1 or 88.2 kHz input the DSP runs
# at 88.2 kHz, so every frequency is about 8% lower (TI process flows SLOA263A, SLAA786A)
DESIGN_SAMPLE_RATE = 96000.0
# Highest level the DSP holds between biquads without clipping
HEADROOM_DB = 24.0
# chain_peak() tries this many frequencies per decade, from the lowest one up to Nyquist, then zooms in on peaks
LOWEST_FREQUENCY = 5.0
POINTS_PER_DECADE = 50
ZOOMS = 4
# The DSP runs at 96 kHz with 48 kHz family input and at 88.2 kHz with 44.1 kHz family input
DSP_RATES = (DESIGN_SAMPLE_RATE, 88200.0)

CHEBYSHEV_RIPPLE = 10 ** (0.5 / 20)  # 0.5 dB, the tuning software's
_CHEBYSHEV_C = 0.5 / math.sqrt(CHEBYSHEV_RIPPLE**2 - 1)
# n(s) and d(s) of each low pass of a fixed Q, as (s^2, s, 1) terms; its high pass has s replaced by 1 / s
LOW_PASS_SHAPES = {
    "BUTTERWORTH_LOW_PASS_1": ((0.0, 0.0, 1.0), (0.0, 1.0, 1.0)),
    "BUTTERWORTH_LOW_PASS_2": ((0.0, 0.0, 1.0), (1.0, math.sqrt(2), 1.0)),
    "LINKWITZ_RILEY_LOW_PASS_2": ((0.0, 0.0, 1.0), (1.0, 2.0, 1.0)),
    "BESSEL_LOW_PASS_2": ((0.0, 0.0, 1.0), (1.0, math.sqrt(3), 1.0)),
    # The ripple peaks at 0 dB
    "CHEBYSHEV_LOW_PASS_2": (
        (0.0, 0.0, _CHEBYSHEV_C),
        (
            1.0,
            math.sqrt(2 * CHEBYSHEV_RIPPLE * _CHEBYSHEV_C - 1),
            CHEBYSHEV_RIPPLE * _CHEBYSHEV_C,
        ),
    ),
}


def pack_coefficient(value: float) -> int:
    """One coefficient as the DSP's 32-bit word"""
    scaled = value * COEFFICIENT_UNIT
    word = math.floor(abs(scaled) + 0.5)
    return (word if scaled >= 0 else -word) & WORD_MAX


def decode_word(word: int) -> float:
    return (word - (1 << 32) if word & 0x80000000 else word) / WORD_ONE


def _terms(c: tuple[float, float, float]) -> tuple[Fraction, Fraction, Fraction]:
    """The t^0, t^1 and t^2 terms of a numerator's or denominator's squared magnitude"""
    c0, c1, c2 = (Fraction(value) for value in c)
    return c0 * c0, c1 * c1 - 2 * c0 * c2, c2 * c2


@dataclass(frozen=True)
class Section:
    """A biquad in its analog form: n and d hold the s^0, s^1 and s^2 terms of its numerator and denominator"""

    n: tuple[float, float, float]
    d: tuple[float, float, float]

    def gain_squared(self, t: float) -> float:
        """Gain^2 at t = _tan_squared(frequency). Sums of squares stay precise at narrow peaks, near 0 Hz and Nyquist"""
        n0, n1, n2 = self.n
        d0, d1, d2 = self.d
        return ((n0 - n2 * t) ** 2 + n1 * n1 * t) / ((d0 - d2 * t) ** 2 + d1 * d1 * t)

    def stationary_points(self) -> list[float]:
        """Values of t where (N / D)' = 0: N'D - ND' is a quadratic, as the t^3 terms cancel"""
        # Exact terms: in floats they cancel near a narrow peak and move the stationary point off it
        n = _terms(self.n)
        d = _terms(self.d)
        p2 = n[2] * d[1] - n[1] * d[2]
        p1 = 2 * (n[2] * d[0] - n[0] * d[2])
        p0 = n[1] * d[0] - n[0] * d[1]
        points = []
        if p2 != 0 and p1 * p1 >= 4 * p2 * p0:
            # Roots as q / p2 and p0 / q: no cancellation
            q = -(p1 + math.copysign(math.sqrt(p1 * p1 - 4 * p2 * p0), p1)) / 2
            points = [q / p2] + ([p0 / q] if q != 0 else [])
        elif p2 == 0 and p1 != 0:
            points = [float(-p0 / p1)]
        return [t for t in points if t >= 0]


FLAT_SECTION = Section(n=(1.0, 0.0, 0.0), d=(1.0, 0.0, 0.0))


def end_gains_db(section: Section) -> list[tuple[float, str]]:
    """Gain in dB at 0 Hz and at 48 kHz of a section at 96 kHz: t = 0, and t without bound"""
    n, d = section.n, section.d
    ratios = [(x, y) for x, y in zip(n, d, strict=True) if (x, y) != (0, 0)]
    gains = []
    for frequency, (x, y) in (("0 Hz", (n[0], d[0])), ("48 kHz", ratios[-1])):
        level = abs(x / y) if y else math.inf
        gains.append((20 * math.log10(level) if level > 0 else -math.inf, frequency))
    return gains


def scaled_section(
    k: float, n: tuple[float, float, float], d: tuple[float, float, float]
) -> Section:
    """n(s) and d(s), s = j tan(pi f / rate) / k, given as (s^2, s, 1) terms"""
    return Section(*((c, b / k, a / k**2) for a, b, c in (n, d)))


def raw_section(values: list[float]) -> Section:
    """A biquad from b0 b1 b2 a1 a2 in TI signs: the denominator is 1 - a1 z^-1 - a2 z^-2"""
    b0, b1, b2, a1, a2 = values
    return Section(
        n=(b0 + b1 + b2, 2 * (b0 - b2), b0 - b1 + b2),
        d=(1 - a1 - a2, 2 * (1 + a2), 1 + a1 - a2),
    )


def _tan_squared(frequency: float, sample_rate: float) -> float:
    return math.tan(math.pi * frequency / sample_rate) ** 2


def _to_frequency(t: float, sample_rate: float) -> float:
    return math.atan(math.sqrt(t)) * sample_rate / math.pi


def peak_gain(values: list[float]) -> tuple[float, float]:
    """Peak gain in dB of a stable biquad (TI signs) from 0 Hz to Nyquist at 96 kHz, and its frequency"""
    section = raw_section(values)
    # A band end or a stationary point; t at Nyquist is large, not infinite
    nyquist = _tan_squared(DESIGN_SAMPLE_RATE / 2, DESIGN_SAMPLE_RATE)
    t = max([0.0, nyquist, *section.stationary_points()], key=section.gain_squared)
    peak_db = 10 * math.log10(section.gain_squared(t))
    return peak_db, _to_frequency(t, DESIGN_SAMPLE_RATE)


def _zoom(level: Callable[[float], float], frequency: float, nyquist: float) -> float:
    """The peak within a grid step of frequency: the highest of 9 points around it, then of 9 points 4 times closer"""
    width = 1 / POINTS_PER_DECADE  # in decades, to each side
    for _ in range(ZOOMS):
        points = [frequency * 10 ** (width * i / 4) for i in range(-4, 5)]
        frequency = max(
            (f for f in points if LOWEST_FREQUENCY <= f <= nyquist), key=level
        )
        width /= 4
    return frequency


def chain_peak(
    sections: list[Section], sample_rate: float, from_input: bool = True
) -> tuple[float, float, int]:
    """Highest level along biquads in series, from 5 Hz to Nyquist: the level in dB, its frequency and the number of
    the biquad it is after, 0 for the input (0 dB)"""

    def along(frequency: float) -> list[float]:
        t = _tan_squared(frequency, sample_rate)
        gains = (section.gain_squared(t) for section in sections)
        return list(accumulate(gains, operator.mul, initial=1.0))

    def level(frequency: float) -> float:
        return max(along(frequency)[0 if from_input else 1 :])

    nyquist = sample_rate / 2
    steps = math.ceil(POINTS_PER_DECADE * math.log10(nyquist / LOWEST_FREQUENCY))
    grid = [LOWEST_FREQUENCY * 10 ** (i / POINTS_PER_DECADE) for i in range(steps)]
    grid.append(nyquist)
    # A biquad's own peak can be narrower than a step of the grid
    own_peaks = [
        _to_frequency(t, sample_rate)
        for section in sections
        for t in section.stationary_points()
    ]
    starts = [max(grid, key=level), *(f for f in own_peaks if f > LOWEST_FREQUENCY)]
    frequency = max((_zoom(level, start, nyquist) for start in starts), key=level)
    levels = along(frequency)
    highest = level(frequency)
    return 10 * math.log10(highest), frequency, levels.index(highest)
