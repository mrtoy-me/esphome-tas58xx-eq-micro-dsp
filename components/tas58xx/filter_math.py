"""The math: the DSP's coefficient words, and how loud a chain of biquads gets over frequency"""

import math

# 5.27 fixed point as the TI tuning software packs it
COEFFICIENT_LIMIT = 16.0
COEFFICIENT_UNIT = (2**31 - 1) / COEFFICIENT_LIMIT
# The DSP reads a word as word / 2^27
WORD_ONE = 1 << 27
WORD_MAX = 0xFFFFFFFF
# Biquads are designed for 96 kHz, the DSP rate with 48 or 96 kHz input. With 44.1 or 88.2 kHz input the DSP runs
# at 88.2 kHz, so every frequency is about 8% lower (TI process flows SLOA263A, SLAA786A)
DESIGN_SAMPLE_RATE = 96000.0
# The DSP's headroom: the level along a channel's biquads, at its input or after any of them
PEAK_LIMIT_DB = 24.0
# Peak search from 5 Hz to the Nyquist frequency: a grid of 50 points a decade, each peak zoomed in on 3 times
PEAK_SEARCH_START_HZ = 5.0
PEAK_SEARCH_PER_DECADE = 50
PEAK_SEARCH_ZOOMS = 3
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

# |n(jx)|^2 and |d(jx)|^2 of a biquad's analog section, as (u^2, u, 1) terms
Terms = tuple[tuple[float, float, float], tuple[float, float, float]]
FLAT_TERMS: Terms = ((0.0, 0.0, 1.0), (0.0, 0.0, 1.0))


def pack_coefficient(value: float) -> int:
    """One coefficient as the DSP's 32-bit word"""
    scaled = value * COEFFICIENT_UNIT
    word = math.floor(abs(scaled) + 0.5)
    return (word if scaled >= 0 else -word) & WORD_MAX


def decode_word(word: int) -> float:
    return (word - (1 << 32) if word & 0x80000000 else word) / WORD_ONE


def terms_end_gains_db(terms: Terms) -> list[tuple[float, str]]:
    """Gain in dB at 0 Hz and at 48 kHz of a section at 96 kHz: u = 0, and u without bound"""
    n, d = terms
    top = next((pair for pair in zip(n, d, strict=True) if pair != (0, 0)), (1, 1))
    gains = []
    for frequency, (x, y) in (("0 Hz", (n[2], d[2])), ("48 kHz", top)):
        level = x / y if y else math.inf
        gains.append((10 * math.log10(level) if level > 0 else -math.inf, frequency))
    return gains


def tan2_terms(
    k: float, n: tuple[float, float, float], d: tuple[float, float, float]
) -> Terms:
    """|n(jx)|^2 and |d(jx)|^2, x = t / k, as (u^2, u, 1) terms of u = t^2, t = tan(pi f / rate)"""
    return tuple(
        (a * a / k**4, (b * b - 2 * a * c) / k**2, c * c) for a, b, c in (n, d)
    )


def raw_biquad_terms(values: list[float]) -> Terms:
    """A raw biquad (TI signs) as its analog section: s = (1 - z^-1) / (1 + z^-1), so k = 1"""
    b0, b1, b2, a1, a2 = values
    n = (b0 - b1 + b2, 2 * (b0 - b2), b0 + b1 + b2)
    return tan2_terms(1.0, n, (1 + a1 - a2, 2 * (1 + a2), 1 - a1 - a2))


def _levels_squared(
    terms: list[Terms], us: list[float], from_input: bool = True
) -> list[float]:
    """The highest |H|^2 along the biquads at each u: at the input (1, from_input) or after any of them"""
    gains, top = [1.0] * len(us), [1.0 if from_input else 0.0] * len(us)
    for (a, b, c), (d, e, h) in terms:
        gains = [
            g * ((a * u + b) * u + c) / ((d * u + e) * u + h)
            for g, u in zip(gains, us, strict=True)
        ]
        top = [max(g, t) for g, t in zip(gains, top, strict=True)]
    return top


def search_peak_db(
    terms: list[Terms], rate: float, from_input: bool = True
) -> tuple[float, float, int]:
    """Highest level in dB along the biquads from 5 Hz to the Nyquist frequency, where, and after which biquad (0 for
    the input): each peak of the grid, and each narrow pole within 1 dB of the grid's highest, zoomed in on"""
    span = rate / 2 / PEAK_SEARCH_START_HZ
    steps = round(PEAK_SEARCH_PER_DECADE * math.log10(span))

    def tan2_at(position: float) -> float:
        return (
            math.tan(math.pi * PEAK_SEARCH_START_HZ / rate * span ** (position / steps))
            ** 2
        )

    grid = _levels_squared(terms, [tan2_at(i) for i in range(steps + 1)], from_input)
    best, where = max(zip(grid, range(steps + 1), strict=True))
    edged = [0.0, *grid, 0.0]
    peaks = [i for i in range(steps + 1) if edged[i] < edged[i + 1] >= edged[i + 2]]
    # Each pole with a Q above 1 / sqrt(2), where |d|^2 is lowest: u^2 = h / d
    ratios = [
        math.atan((h / d) ** 0.25) * rate / math.pi / PEAK_SEARCH_START_HZ
        for _, (d, e, h) in terms
        if e < 0
    ]
    poles = [steps * math.log(r, span) for r in ratios if 1 <= r <= span]
    levels = _levels_squared(terms, [tan2_at(p) for p in poles], from_input)
    # Within 1 dB of the grid's highest: 0.8 in power
    narrow = [p for p, level in zip(poles, levels, strict=True) if level >= 0.8 * best]
    for position in peaks + narrow:
        low, width = position - 1, 2.0
        for _ in range(PEAK_SEARCH_ZOOMS):
            xs = [min(max(low + width * j / 8, 0), steps) for j in range(9)]
            levels = _levels_squared(terms, [tan2_at(x) for x in xs], from_input)
            level, x = max(zip(levels, xs, strict=True))
            best, where = max((best, where), (level, x))
            low, width = x - width / 8, width / 4
    u = tan2_at(where)
    gains = [1.0]
    for (a, b, c), (d, e, h) in terms:
        gains.append(gains[-1] * ((a * u + b) * u + c) / ((d * u + e) * u + h))
    frequency = PEAK_SEARCH_START_HZ * span ** (where / steps)
    return 10 * math.log10(best), frequency, gains.index(max(gains))
