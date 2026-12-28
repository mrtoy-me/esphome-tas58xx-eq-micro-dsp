"""What a filter is: its types and their ranges, its YAML keys and its biquads"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
import math

import esphome.codegen as cg
from esphome.components.const import CONF_BANDWIDTH
import esphome.config_validation as cv
from esphome.const import (
    CONF_CHANNEL,
    CONF_DELAY,
    CONF_DISTANCE,
    CONF_FILTERS,
    CONF_FREQUENCY,
    CONF_GAIN,
    CONF_ID,
    CONF_INVERT,
    CONF_NAME,
)
from esphome.schema_extractors import SCHEMA_EXTRACT, schema_extractor
from esphome.types import ConfigType

from .filter_math import (
    COEFFICIENT_LIMIT,
    FLAT_TERMS,
    LOW_PASS_SHAPES,
    PEAK_LIMIT_DB,
    WORD_MAX,
    Terms,
    decode_word,
    pack_coefficient,
    tan2_terms,
)

CONF_ADJUSTABLE_FILTER_ID = "adjustable_filter_id"
CONF_ALIGNMENT = "alignment"
CONF_ALWAYS_ON = "always_on"
CONF_COEFFICIENTS = "coefficients"
CONF_CONTROLS = "controls"
CONF_DSP_FILTERS = "dsp_filters"
CONF_FILTER_TYPE = "filter_type"
CONF_IGNORE_EQ_PROTECTION_CHECKS = "ignore_eq_protection_checks"
CONF_INVERT_WHEN = "invert_when"
CONF_PRESETS = "presets"
CONF_Q_FACTOR = "q_factor"
CONF_TARGET_FREQUENCY = "target_frequency"
CONF_TARGET_Q_FACTOR = "target_q_factor"
CONF_TAS58XX_ID = "tas58xx_id"
CONF_WHILE_EQ_ON = "while_eq_on"
CONF_WORDS = "words"

tas58xx_ns = cg.esphome_ns.namespace("tas58xx")
AdjustableFilter = tas58xx_ns.class_("AdjustableFilter")
PresetFilter = tas58xx_ns.class_("PresetFilter", AdjustableFilter)
CppFilterType = tas58xx_ns.enum("FilterType", is_class=True)
CppAlignment = tas58xx_ns.enum("Alignment", is_class=True)

CHANNEL_LEFT = "left"
CHANNEL_RIGHT = "right"
CHANNEL_BOTH = "both"

TYPED_FREQUENCY_RANGE = (5.0, 20000.0)
TYPED_GAIN_MIN_DB = -24.0
TYPED_GAIN_MAX_DB = 24.0
HIGH_BOOST_MAX_DB = 18.0  # above this b1 of a high pass or high shelf overflows 5.27
PEAK_Q = (0.1, 20.0)
PEAK_Q_DEFAULT = 2.144908
SHELF_Q = (0.1, 10.0)
# Down to 0.5 for a 2nd order Linkwitz-Riley crossover
PASS_Q = (0.5, 2.0)
PASS_Q_DEFAULT = 0.707
NOTCH_Q = (0.3, 20.0)
BAND_PASS_Q = (0.6, 20.0)  # from 0.6 the band ends below half the DSP rate
# The bandwidth frequency / Q of a notch or 2nd order all pass: below half the DSP's lowest rate
BANDWIDTH_LIMIT_HZ = 44100.0
EQUALIZER_BANDWIDTH_Q = (0.3, 20.0)  # bandwidth from frequency / 20 to frequency / 0.3
# A low or high pass by alignment: the formula per alignment, {} its type
ALIGNMENTS = {
    "butterworth_1": "BUTTERWORTH_{}_1",
    "butterworth_2": "BUTTERWORTH_{}_2",
    "linkwitz_riley_2": "LINKWITZ_RILEY_{}_2",
    "bessel_2": "BESSEL_{}_2",
    "chebyshev_2": "CHEBYSHEV_{}_2",
}
# A 4th order low or high pass: two 2nd order sections at its frequency, each set as a low_pass or high_pass entry is
FOURTH_ORDER_SECTIONS = {
    # Butterworth Qs 1 / (2 cos(pi / 8)) and 1 / (2 cos(3 pi / 8)), the lower first
    "butterworth_4": tuple(
        {CONF_Q_FACTOR: 0.5 / math.cos(n * math.pi / 8)} for n in (1, 3)
    ),
    "linkwitz_riley_4": ({CONF_ALIGNMENT: "butterworth_2"},) * 2,
}
# An all pass set by a delay: 16 us to 1 ms, or a distance at the speed of sound
DELAY_RANGE_US = (16.0, 1000.0)
DISTANCE_RANGE_M = (0.0055, 0.343)
SPEED_OF_SOUND = 343.0  # m/s
LINKWITZ_FREQUENCY_RANGE = (15.0, 200.0)
LINKWITZ_Q = (0.3, 2.0)


@dataclass(frozen=True)
class FilterType:
    """A typed filter type: the formula it is designed with (EqFormula EQ_FORMULA_<formula>) and its inputs"""

    formula: str
    ranges: dict[str, tuple[float, float]]  # of its number settings
    q_default: float | None = None  # None: its q_factor, if any, is required
    # May protect a driver: in while_eq_on only with the override; the amplifier stays off if its design fails
    protective: bool = False
    # The key that may set the filter instead of q_factor
    instead_of_q: str | None = None
    # frequency / Q sets a bandwidth, which must be below half the DSP's lowest rate
    limit_bandwidth: bool = False
    tone: bool = False  # a control's change is written without the mute
    invertible: bool = False  # an invert key (gain)

    @property
    def control_keys(self) -> tuple[str, ...]:
        """The keys its controls: block takes; a filter_type list is checked for the entry"""
        alignment = (CONF_ALIGNMENT,) if self.instead_of_q == CONF_ALIGNMENT else ()
        invert = (CONF_INVERT, CONF_INVERT_WHEN) if self.invertible else ()
        return (*self.ranges, *alignment, *invert)

    @property
    def keys(self) -> frozenset[str]:
        """The keys it uses, outside or in controls:, besides channel, id and the override"""
        keys = set(self.control_keys) - {CONF_INVERT_WHEN}
        if CONF_DISTANCE in self.ranges:
            keys.add(CONF_DELAY)
        if self.instead_of_q == CONF_BANDWIDTH:
            keys.add(CONF_BANDWIDTH)
        return frozenset(keys)


FILTER_GAIN = "gain"
FILTER_FLAT = (
    "flat"  # passes the signal unchanged: only as the Off option of a filter_type list
)
_FREQUENCY = {CONF_FREQUENCY: TYPED_FREQUENCY_RANGE}
_GAIN = {CONF_GAIN: (TYPED_GAIN_MIN_DB, TYPED_GAIN_MAX_DB)}
_HIGH_GAIN = {CONF_GAIN: (TYPED_GAIN_MIN_DB, HIGH_BOOST_MAX_DB)}
FILTER_TYPES: dict[str, FilterType] = {
    "equalizer": FilterType(
        "EQUALIZER_BY_Q",
        {**_GAIN, **_FREQUENCY, CONF_Q_FACTOR: PEAK_Q},
        PEAK_Q_DEFAULT,
        instead_of_q=CONF_BANDWIDTH,
        tone=True,
    ),
    "peaking": FilterType(
        "PEAKING_EQ",
        {**_GAIN, **_FREQUENCY, CONF_Q_FACTOR: PEAK_Q},
        PEAK_Q_DEFAULT,
        tone=True,
    ),
    "low_shelf": FilterType(
        "LOW_SHELF",
        {**_GAIN, **_FREQUENCY, CONF_Q_FACTOR: SHELF_Q},
        PASS_Q_DEFAULT,
        tone=True,
    ),
    "high_shelf": FilterType(
        "HIGH_SHELF",
        {**_HIGH_GAIN, **_FREQUENCY, CONF_Q_FACTOR: SHELF_Q},
        PASS_Q_DEFAULT,
        tone=True,
    ),
    "bass_shelf": FilterType("BASS_SHELF", {**_GAIN, **_FREQUENCY}, tone=True),
    "treble_shelf": FilterType("TREBLE_SHELF", {**_HIGH_GAIN, **_FREQUENCY}, tone=True),
    "low_pass": FilterType(
        "VARIABLE_Q_LOW_PASS_2",
        {**_GAIN, **_FREQUENCY, CONF_Q_FACTOR: PASS_Q},
        PASS_Q_DEFAULT,
        protective=True,
        instead_of_q=CONF_ALIGNMENT,
    ),
    "high_pass": FilterType(
        "VARIABLE_Q_HIGH_PASS_2",
        {**_HIGH_GAIN, **_FREQUENCY, CONF_Q_FACTOR: PASS_Q},
        PASS_Q_DEFAULT,
        protective=True,
        instead_of_q=CONF_ALIGNMENT,
    ),
    "notch": FilterType(
        "NOTCH", {**_FREQUENCY, CONF_Q_FACTOR: NOTCH_Q}, limit_bandwidth=True
    ),
    "band_pass": FilterType(
        "BAND_PASS", {**_FREQUENCY, CONF_Q_FACTOR: BAND_PASS_Q}, protective=True
    ),
    # Set by exactly one of frequency, delay or distance
    "all_pass_first_order": FilterType(
        "ALL_PASS_1", {**_FREQUENCY, CONF_DISTANCE: DISTANCE_RANGE_M}
    ),
    "all_pass_second_order": FilterType(
        "ALL_PASS_2", {**_FREQUENCY, CONF_Q_FACTOR: NOTCH_Q}, limit_bandwidth=True
    ),
    FILTER_GAIN: FilterType("GAIN", _GAIN, tone=True, invertible=True),
    "linkwitz_transform": FilterType(
        "LINKWITZ_TRANSFORM",
        {
            CONF_FREQUENCY: LINKWITZ_FREQUENCY_RANGE,
            CONF_Q_FACTOR: LINKWITZ_Q,
            CONF_TARGET_FREQUENCY: LINKWITZ_FREQUENCY_RANGE,
            CONF_TARGET_Q_FACTOR: LINKWITZ_Q,
        },
    ),
    # A gain of 0 dB: one biquad, b0 = 1
    FILTER_FLAT: FilterType("GAIN", {}, tone=True),
}
# The types a fixed filter takes
TYPED_FILTER_TYPES = {
    name: filter_type
    for name, filter_type in FILTER_TYPES.items()
    if name != FILTER_FLAT
}
# The types a filter_type list may hold several of
TONE_LIST_TYPES = (
    "equalizer",
    "peaking",
    "low_shelf",
    "high_shelf",
    "bass_shelf",
    "treble_shelf",
)
# A filter_type list starting with one of these and listing flat needs the override
PASS_TYPES = ("low_pass", "high_pass", "band_pass")
# except a high pass that never goes above this, a subsonic
SUBSONIC_MAX_HZ = 100.0
# The C++ interface's name of each filter_type and alignment
FILTER_TYPE_ENUM = CppFilterType.options(*FILTER_TYPES, prefix="FILTER_TYPE_")
ALIGNMENT_ENUM = CppAlignment.options(
    *ALIGNMENTS, *FOURTH_ORDER_SECTIONS, prefix="ALIGNMENT_"
)
# Keys every typed filter may have
COMMON_KEYS = (CONF_CHANNEL, CONF_ID, CONF_CONTROLS, CONF_IGNORE_EQ_PROTECTION_CHECKS)


def dsp_filter_lists(config: ConfigType) -> dict[str, list[ConfigType]]:
    """The entries of each list under dsp_filters, always_on first"""
    filters = config.get(CONF_DSP_FILTERS, {})
    return {key: filters.get(key, []) for key in (CONF_ALWAYS_ON, CONF_WHILE_EQ_ON)}


def is_preset(entry: ConfigType) -> bool:
    """A preset filter, or one of its biquads as an entry"""
    return CONF_PRESETS in entry


def is_typed(entry: ConfigType) -> bool:
    """A typed or preset filter"""
    return CONF_FILTER_TYPE in entry or is_preset(entry)


def is_adjustable(entry: ConfigType) -> bool:
    """A filter that changes at run time: one with controls:, or a preset filter"""
    return bool(entry.get(CONF_CONTROLS)) or is_preset(entry)


def preset_names(entry: ConfigType) -> list[str]:
    return [preset[CONF_NAME] for preset in entry[CONF_PRESETS]]


def typed_filters_by_id(config: ConfigType) -> dict[str, tuple[str, int, ConfigType]]:
    """The DAC's typed and preset filters that have an id, by id, as (list, entry number, entry); those with controls:
    or presets: are adjustable"""
    return {
        str(entry[CONF_ID]): (key, index + 1, entry)
        for key, entries in dsp_filter_lists(config).items()
        for index, entry in enumerate(entries)
        if is_typed(entry) and CONF_ID in entry
    }


def all_pass_delay_us(entry: ConfigType) -> float | None:
    """The delay in us of an all pass set by delay or distance; None for a filter set by frequency"""
    if CONF_DELAY in entry:
        return entry[CONF_DELAY].total_microseconds
    if CONF_DISTANCE in entry:
        return entry[CONF_DISTANCE] / SPEED_OF_SOUND * 1e6
    return None


def filter_types(entry: ConfigType) -> list[str]:
    """The types a typed filter can take: its controls: list (it starts at the first), or its one type; every type of a
    preset filter's presets"""
    if is_preset(entry):
        return list(
            dict.fromkeys(
                item[CONF_FILTER_TYPE]
                for preset in entry[CONF_PRESETS]
                for item in preset[CONF_FILTERS]
            )
        )
    return list(
        entry.get(CONF_CONTROLS, {}).get(CONF_FILTER_TYPE, [entry[CONF_FILTER_TYPE]])
    )


def types_without_flat(entry: ConfigType) -> list[str]:
    """The types a typed filter can take besides flat, which has no settings and no design"""
    return [name for name in filter_types(entry) if name != FILTER_FLAT]


def protective_type(entry: ConfigType) -> str | None:
    """The first of a typed filter's types that may protect a driver; None if none does"""
    return next((n for n in filter_types(entry) if FILTER_TYPES[n].protective), None)


def filter_alignments(entry: ConfigType) -> list[str | None]:
    """The alignments a low or high pass can take: its controls: list, or its one alignment (None: set by its Q)"""
    return list(
        entry.get(CONF_CONTROLS, {}).get(CONF_ALIGNMENT, [entry.get(CONF_ALIGNMENT)])
    )


def clamp_to_type(values: ConfigType, filter_type: FilterType) -> None:
    """q_factor and gain, where they are set, brought into the type's ranges"""
    for k in (CONF_Q_FACTOR, CONF_GAIN):
        if k in values and k in filter_type.ranges:
            low, high = filter_type.ranges[k]
            values[k] = min(max(values[k], low), high)


def option_entry(entry: ConfigType, name: str, alignment: str | None) -> ConfigType:
    """The filter as one type and alignment of its lists: the keys that type uses, with its default Q where q_factor
    is not stated, and q_factor and gain within its ranges; a fixed filter as it is"""
    filter_type = FILTER_TYPES[name]
    option = {
        k: v for k, v in entry.items() if k in filter_type.keys or k in COMMON_KEYS
    }
    option[CONF_FILTER_TYPE] = name
    if alignment is not None and filter_type.instead_of_q == CONF_ALIGNMENT:
        option[CONF_ALIGNMENT] = alignment
    if filter_type.q_default is not None and filter_type.instead_of_q not in option:
        option.setdefault(CONF_Q_FACTOR, filter_type.q_default)
    clamp_to_type(option, filter_type)
    return option


def typed_filter_name(entry: ConfigType) -> str:
    """A typed filter as messages name it: its id, else its type and frequency, an all pass's delay, or its gain; the
    type alone where it has none of them yet"""
    if CONF_ID in entry:
        return str(entry[CONF_ID])
    name = entry[CONF_FILTER_TYPE]
    if CONF_FREQUENCY in entry:
        return f"{name} {entry[CONF_FREQUENCY]:g} Hz"
    if (delay_us := all_pass_delay_us(entry)) is not None:
        return f"{name} {delay_us:g} us"
    return f"{name} {entry[CONF_GAIN]:g} dB" if CONF_GAIN in entry else name


def message_prefix(where: str, entry: ConfigType, name: str | None = None) -> str:
    """The start of a message about a filter: its list or action, its name and its channel"""
    return f"{where}: {name or typed_filter_name(entry)} ({entry.get(CONF_CHANNEL)}): "


def entry_label(key: str, number: int, entry: ConfigType) -> str:
    """An entry as messages name it, with its list"""
    if is_typed(entry):
        return f"{key} {typed_filter_name(entry)}"
    return f"{key} raw biquad {number}"


def typed_filter_formula(entry: ConfigType) -> str:
    """The formula a typed filter is designed with (EqFormula EQ_FORMULA_<formula>); flat is a gain of 0 dB"""
    formula = FILTER_TYPES[entry[CONF_FILTER_TYPE]].formula
    if entry[CONF_FILTER_TYPE] == FILTER_FLAT:
        return formula
    if CONF_ALIGNMENT in entry:
        return ALIGNMENTS[entry[CONF_ALIGNMENT]].format(entry[CONF_FILTER_TYPE].upper())
    if CONF_BANDWIDTH in entry:
        return "EQUALIZER_BY_BANDWIDTH"
    if all_pass_delay_us(entry) is not None:
        return "ALL_PASS_1_BY_DELAY"
    return formula + "_INVERTED" if entry.get(CONF_INVERT) else formula


def preset_sections(entry: ConfigType, preset: ConfigType) -> list[ConfigType]:
    """One preset's biquads, each as an entry of its preset filter: with that filter's id, list keys and presets"""
    own = {k: v for k, v in entry.items() if k in (*COMMON_KEYS, CONF_PRESETS)}
    return [
        {**{k: v for k, v in section.items() if k not in COMMON_KEYS}, **own}
        for item in preset[CONF_FILTERS]
        for section in typed_filter_sections(item)
    ]


def typed_filter_sections(entry: ConfigType) -> list[ConfigType]:
    """A typed filter's biquads as it starts, each as an entry: two if it can be 4th order, all flat while its type is
    flat (keeping the type list). A preset filter's are its first preset's"""
    if is_preset(entry):
        return preset_sections(entry, entry[CONF_PRESETS][0])
    count = (
        2 if any(a in FOURTH_ORDER_SECTIONS for a in filter_alignments(entry)) else 1
    )
    flat = {
        **entry,
        CONF_FILTER_TYPE: FILTER_FLAT,
        CONF_GAIN: 0.0,
        CONF_CONTROLS: {
            **entry.get(CONF_CONTROLS, {}),
            CONF_FILTER_TYPE: filter_types(entry),
        },
    }
    if entry[CONF_FILTER_TYPE] == FILTER_FLAT:
        return [flat] * count
    sections = alignment_sections(
        option_entry(entry, entry[CONF_FILTER_TYPE], filter_alignments(entry)[0])
    )
    return sections + [flat] * (count - len(sections))


def alignment_sections(entry: ConfigType) -> list[ConfigType]:
    """One type and alignment's biquads, each as an entry: two for a 4th order alignment, the gain on the first"""
    sections = FOURTH_ORDER_SECTIONS.get(entry.get(CONF_ALIGNMENT))
    if sections is None:
        return [entry]
    second_order = {k: v for k, v in entry.items() if k != CONF_ALIGNMENT}
    return [
        {**second_order, **section, CONF_GAIN: entry[CONF_GAIN] if first else 0.0}
        for first, section in zip((True, False), sections, strict=True)
    ]


def typed_filter_terms(entry: ConfigType, rate: float) -> Terms:
    """A typed filter's analog section at a DSP rate: each type is designed as its bilinear transform"""
    if entry[CONF_FILTER_TYPE] == FILTER_FLAT:
        return FLAT_TERMS
    formula = typed_filter_formula(entry).removesuffix("_INVERTED")
    gain_db = entry.get(CONF_GAIN, 0.0)
    a = 10 ** (gain_db / 40)
    if formula == "GAIN":
        return tan2_terms(1.0, (0.0, 0.0, a * a), (0.0, 0.0, 1.0))
    if formula.startswith("ALL_PASS"):
        return FLAT_TERMS  # the same level at every frequency
    if formula == "LINKWITZ_TRANSFORM":
        # Prewarped at the mean of the two frequencies, as the device designs it
        f0, fp = entry[CONF_FREQUENCY], entry[CONF_TARGET_FREQUENCY]
        t = math.tan(math.pi * (f0 + fp) / 2 / rate)
        x0, xp = (2 * f / (f0 + fp) * t for f in (f0, fp))
        n = (1.0, x0 / entry[CONF_Q_FACTOR], x0 * x0)
        return tan2_terms(1.0, n, (1.0, xp / entry[CONF_TARGET_Q_FACTOR], xp * xp))
    w0 = 2 * math.pi * entry[CONF_FREQUENCY] / rate
    k = math.tan(w0 / 2)
    low = formula.replace("HIGH", "LOW").replace("TREBLE", "BASS")
    q = entry.get(CONF_Q_FACTOR)
    if formula == "EQUALIZER_BY_BANDWIDTH":
        q, formula = entry[CONF_FREQUENCY] / entry[CONF_BANDWIDTH], "EQUALIZER_BY_Q"
    if formula == "EQUALIZER_BY_Q":
        # Zolzer's peak is the RBJ peaking at this Q
        q *= math.sin(w0) / w0 * min(a, 1 / a)
    if formula in ("EQUALIZER_BY_Q", "PEAKING_EQ"):
        n, d = (1.0, a / q, 1.0), (1.0, 1 / (a * q), 1.0)
    elif low in ("LOW_SHELF", "BASS_SHELF"):
        if low == "BASS_SHELF":
            # Q 1 / sqrt(2); beyond 6 dB the corner moves by the shelf rule's factor
            g, q = max(a, 1 / a) ** 2, math.sqrt(0.5)
            r = (g - 2 / g) ** 0.25 if abs(gain_db) > 6 else 1.0
            k *= r if formula == low else 1 / r
        n = (a, a * math.sqrt(a) / q, a * a)
        d = (a, math.sqrt(a) / q, 1.0)
    elif formula in ("NOTCH", "BAND_PASS"):
        # Mitra; the band pass is centred between its band edges
        t = math.tan(w0 / (2 * q))
        c = math.cos(w0) * (math.sqrt(1 + t * t) if formula == "BAND_PASS" else 1.0)
        b, k = 2 * t / math.sqrt(1 - c * c), math.sqrt((1 - c) / (1 + c))
        n = (1.0, 0.0, 1.0) if formula == "NOTCH" else (0.0, b, 0.0)
        d = (1.0, b, 1.0)
    elif low in LOW_PASS_SHAPES:
        n, d = LOW_PASS_SHAPES[low]
        n = (0.0, 0.0, n[2] * a * a)
    else:
        n, d = (0.0, 0.0, a * a), (1.0, 1 / q, 1.0)
    # A high pass or shelf is its low one with s replaced by 1 / s
    if formula != low:
        n, d = n[::-1], d[::-1]
    return tan2_terms(k, n, d)


def raw_biquad_words(entry: ConfigType) -> list[int]:
    """Raw biquads as packed coefficients, or the words as given"""
    if CONF_WORDS in entry:
        return list(entry[CONF_WORDS])
    return [pack_coefficient(value) for value in entry[CONF_COEFFICIENTS]]


def raw_biquad_values(entry: ConfigType) -> list[float]:
    """Raw biquads as the DSP runs them: the coefficients its words hold"""
    return [decode_word(word) for word in raw_biquad_words(entry)]


BIQUAD_VALUE_NAMES = ("b0", "b1", "b2", "a1", "a2")


def five_values(key: str, validator: Callable) -> Callable:
    def length(value: list) -> list:
        if len(value) != len(BIQUAD_VALUE_NAMES):
            raise cv.Invalid(f"{key} must have exactly 5 values: b0 b1 b2 a1 a2")
        return value

    return cv.All(cv.ensure_list(validator), length)


_CHANNEL = cv.one_of(CHANNEL_LEFT, CHANNEL_RIGHT, CHANNEL_BOTH, lower=True)
COEFFICIENT_VALUE = cv.float_range(min=-COEFFICIENT_LIMIT, max=COEFFICIENT_LIMIT)
WORD_VALUE = cv.int_range(min=0, max=WORD_MAX)
_RAW_BIQUAD_ENTRY = cv.Schema(
    {
        cv.Optional(CONF_COEFFICIENTS): five_values(
            CONF_COEFFICIENTS, COEFFICIENT_VALUE
        ),
        cv.Optional(CONF_WORDS): five_values(CONF_WORDS, WORD_VALUE),
        cv.Optional(CONF_CHANNEL): _CHANNEL,
    }
)
RAW_BIQUAD_SCHEMA = cv.All(
    _RAW_BIQUAD_ENTRY, cv.has_exactly_one_key(CONF_COEFFICIENTS, CONF_WORDS)
)
# The EQ mode switch turns the while_eq_on entries off, so a pass filter there needs the override
_LIST_KEYS = {
    CONF_ALWAYS_ON: {},
    CONF_WHILE_EQ_ON: {
        cv.Optional(CONF_IGNORE_EQ_PROTECTION_CHECKS, default=False): cv.boolean
    },
}
WHILE_EQ_ON_SCHEMA = cv.All(
    _RAW_BIQUAD_ENTRY.extend(_LIST_KEYS[CONF_WHILE_EQ_ON]),
    cv.has_exactly_one_key(CONF_COEFFICIENTS, CONF_WORDS),
)
ALIGNMENT_VALUE = cv.one_of(*ALIGNMENTS, *FOURTH_ORDER_SECTIONS, lower=True)


def each_once(value: list) -> list:
    if len(set(value)) < len(value):
        raise cv.Invalid("each item can be listed once")
    return value


ALIGNMENT_LIST = cv.All(cv.ensure_list(ALIGNMENT_VALUE), cv.Length(min=1), each_once)
FILTER_TYPE_LIST = cv.ensure_list(cv.one_of(*FILTER_TYPES, lower=True))


_PARSERS = {
    CONF_GAIN: cv.decibel,
    CONF_FREQUENCY: cv.frequency,
    CONF_Q_FACTOR: cv.float_,
    CONF_DISTANCE: cv.distance,
    CONF_TARGET_FREQUENCY: cv.frequency,
    CONF_TARGET_Q_FACTOR: cv.float_,
}


def _type_keys(filter_type: FilterType) -> tuple[ConfigType, ConfigType]:
    """One typed filter type's own keys, ranges and defaults, and the keys its controls: takes"""
    # Required ones are checked, and the default Q is set, once controls: has given its values
    values = {
        k: cv.All(_PARSERS[k], cv.float_range(*limits))
        for k, limits in filter_type.ranges.items()
    }
    if filter_type.invertible:
        values[CONF_INVERT] = cv.boolean
    defaults = {CONF_GAIN: 0.0, CONF_INVERT: False}
    keys = {
        cv.Optional(k, default=defaults.get(k, cv.UNDEFINED)): v
        for k, v in values.items()
    }
    # Outside controls: only
    if CONF_DISTANCE in filter_type.ranges:
        low, high = (cv.TimePeriod(microseconds=us) for us in DELAY_RANGE_US)
        keys[cv.Optional(CONF_DELAY)] = cv.All(
            cv.positive_time_period_microseconds, cv.Range(min=low, max=high)
        )
    if filter_type.instead_of_q == CONF_BANDWIDTH:
        keys[cv.Optional(CONF_BANDWIDTH)] = cv.frequency
    if filter_type.instead_of_q == CONF_ALIGNMENT:
        keys[cv.Optional(CONF_ALIGNMENT)] = ALIGNMENT_VALUE
    # Inside controls: a list of alignments a select chooses from, and invert_when
    values[CONF_ALIGNMENT] = ALIGNMENT_LIST
    values[CONF_INVERT_WHEN] = cv.Schema(
        {
            cv.Required(CONF_ADJUSTABLE_FILTER_ID): cv.use_id(AdjustableFilter),
            cv.Required(CONF_ALIGNMENT): ALIGNMENT_LIST,
        }
    )
    return keys, {cv.Optional(k): values[k] for k in filter_type.control_keys}


def _typed_filter_schema(name: str, filter_type: FilterType, key: str) -> Callable:
    """An entry of one typed filter type; every typed filter states its channel"""
    type_keys, controls = _type_keys(filter_type)
    schema = cv.Schema(
        {
            cv.Required(CONF_CHANNEL): _CHANNEL,
            cv.Optional(CONF_ID): cv.declare_id(AdjustableFilter),
            **type_keys,
            **_LIST_KEYS[key],
            # The keys this type can adjust, each at the value it starts at
            cv.Optional(CONF_CONTROLS): cv.Schema(controls),
        }
    )

    def validator(value: ConfigType) -> ConfigType:
        _check_controls_keys(value, name, key)
        entry = schema(value)
        # Each key in controls: starts there, a list at its first item, so it is set outside too for the design and the
        # build checks; invert_when has no value of its own
        entry.update(
            (k, v[0] if isinstance(v, list) else v)
            for k, v in entry.get(CONF_CONTROLS, {}).items()
            if k != CONF_INVERT_WHEN
        )
        _check_typed_filter(entry, name, filter_type, key)
        if filter_type.q_default is not None and filter_type.instead_of_q not in entry:
            entry.setdefault(CONF_Q_FACTOR, filter_type.q_default)
        return entry

    return validator


def _check_fixed_only(prefix: str, controls: ConfigType) -> None:
    """Delay and bandwidth have no control: the setting a control changes instead"""
    for fixed, instead in (
        (CONF_DELAY, CONF_DISTANCE),
        (CONF_BANDWIDTH, CONF_Q_FACTOR),
    ):
        if fixed in controls:
            raise cv.Invalid(
                f"{prefix}{fixed} cannot be adjusted; put {instead} in {CONF_CONTROLS}: instead",
                [CONF_CONTROLS, fixed],
            )


def _check_set_twice(prefix: str, value: ConfigType, settings: Iterable[str]) -> None:
    """Settings of controls: that are set outside it too"""
    for setting in settings:
        if setting in value:
            raise cv.Invalid(
                f"{prefix}{setting} is set twice; put it in {CONF_CONTROLS}: to adjust it",
                [setting],
            )


def _check_has_id(prefix: str, value: ConfigType) -> None:
    if CONF_ID not in value:
        raise cv.Invalid(
            f"{prefix}{CONF_CONTROLS} needs an id, for a control or an action",
            [CONF_CONTROLS],
        )


def _check_controls_keys(value: ConfigType, name: str, key: str) -> None:
    """A key outside and inside controls:, checked before the schema fills in defaults"""
    if CONF_INVERT_WHEN in value:
        prefix = message_prefix(key, value, value.get(CONF_ID, name))
        raise cv.Invalid(
            f"{prefix}{CONF_INVERT_WHEN} goes in {CONF_CONTROLS}:", [CONF_INVERT_WHEN]
        )
    if not isinstance(controls := value.get(CONF_CONTROLS), dict):
        return
    label = value.get(CONF_ID) or f"{name} {value.get(CONF_FREQUENCY, '')}".strip()
    prefix = message_prefix(key, value, label)
    _check_fixed_only(prefix, controls)
    _check_set_twice(prefix, value, controls)


def _check_typed_filter(
    entry: ConfigType, name: str, filter_type: FilterType, key: str
) -> None:
    """The checks over several keys of a typed filter, each of them valid by itself"""
    controls = entry.get(CONF_CONTROLS, {})
    # typed_schema adds filter_type back after this
    prefix = message_prefix(key, {**entry, CONF_FILTER_TYPE: name})
    if controls:
        _check_has_id(prefix, entry)
    if CONF_BANDWIDTH in entry and CONF_FREQUENCY in controls:
        raise cv.Invalid(
            f"{prefix}{CONF_BANDWIDTH} needs a fixed {CONF_FREQUENCY}: move {CONF_FREQUENCY} out of "
            f"{CONF_CONTROLS}:, or set {CONF_Q_FACTOR} instead of {CONF_BANDWIDTH}",
            [CONF_BANDWIDTH],
        )
    for k, required in (
        (CONF_FREQUENCY, CONF_DISTANCE not in filter_type.ranges),
        (CONF_TARGET_FREQUENCY, True),
        (CONF_TARGET_Q_FACTOR, True),
        (CONF_Q_FACTOR, filter_type.q_default is None),
    ):
        if required and k in filter_type.ranges and k not in entry:
            raise cv.Invalid("required key not provided", [k])
    instead = filter_type.instead_of_q
    if instead in entry and CONF_Q_FACTOR in entry:
        reason = "; the alignment sets the Q" if instead == CONF_ALIGNMENT else ""
        raise cv.Invalid(
            f"{prefix}{instead} and {CONF_Q_FACTOR} cannot both be set{reason}",
            [CONF_Q_FACTOR],
        )
    if CONF_BANDWIDTH in entry:
        lowest, highest = (
            entry[CONF_FREQUENCY] / q for q in reversed(EQUALIZER_BANDWIDTH_Q)
        )
        if not lowest <= entry[CONF_BANDWIDTH] <= highest:
            raise cv.Invalid(
                f"{prefix}{CONF_BANDWIDTH} {entry[CONF_BANDWIDTH]:g} Hz must be from {lowest:g} to {highest:g} Hz "
                "(frequency / 20 to frequency / 0.3)",
                [CONF_BANDWIDTH],
            )
    if (
        filter_type.limit_bandwidth
        and (bandwidth := entry[CONF_FREQUENCY] / entry[CONF_Q_FACTOR])
        >= BANDWIDTH_LIMIT_HZ
    ):
        raise cv.Invalid(
            f"{prefix}bandwidth {bandwidth:g} Hz (frequency / {CONF_Q_FACTOR}) is too wide; it must be below "
            "44.1 kHz, half the DSP's lowest rate (88.2 kHz)",
            [CONF_Q_FACTOR],
        )
    inputs = (CONF_FREQUENCY, CONF_DELAY, CONF_DISTANCE)
    if CONF_DISTANCE in filter_type.ranges and sum(k in entry for k in inputs) != 1:
        raise cv.Invalid(
            f"{message_prefix(key, entry, name)}set one of {CONF_FREQUENCY}, {CONF_DELAY} or {CONF_DISTANCE}"
        )
    if CONF_TARGET_FREQUENCY in entry:
        ratio = entry[CONF_FREQUENCY] / entry[CONF_TARGET_FREQUENCY]
        if (boost_db := 40 * math.log10(ratio)) > PEAK_LIMIT_DB:
            raise cv.Invalid(
                f"{prefix}low frequency boost ({CONF_FREQUENCY} / {CONF_TARGET_FREQUENCY})^2 = {boost_db:.1f} dB is "
                f"above +{PEAK_LIMIT_DB:.0f} dB; raise {CONF_TARGET_FREQUENCY}",
                [CONF_TARGET_FREQUENCY],
            )


def _type_list_entry(value: ConfigType, typed_schema: Callable, key: str) -> ConfigType:
    """A typed filter with a filter_type list: the first type checks its keys as a fixed filter, the others with q_factor
    and gain brought into their ranges. Keeps the first type as filter_type, and q_factor only where stated"""
    controls = value[CONF_CONTROLS]
    prefix = message_prefix(key, value, value.get(CONF_ID, CONF_FILTER_TYPE))
    list_path = [CONF_CONTROLS, CONF_FILTER_TYPE]
    _check_set_twice(prefix, value, [CONF_FILTER_TYPE])
    _check_has_id(prefix, value)
    _check_fixed_only(prefix, controls)
    try:
        names = FILTER_TYPE_LIST(controls[CONF_FILTER_TYPE])
    except cv.Invalid as err:
        raise cv.Invalid(err.msg, [*list_path, *err.path]) from err
    types = [name for name in names if name != FILTER_FLAT]
    if len(set(names)) < len(names) or not types:
        raise cv.Invalid(
            f"{prefix}{CONF_FILTER_TYPE} lists each type once, and a type besides {FILTER_FLAT}",
            list_path,
        )
    if len(types) > 1 and not set(types) <= set(TONE_LIST_TYPES):
        raise cv.Invalid(
            f"{prefix}{CONF_FILTER_TYPE} holds one type, or several peaking and shelf types (and {FILTER_FLAT} "
            "for Off)",
            list_path,
        )
    kinds = [FILTER_TYPES[name] for name in types]
    outside = set(COMMON_KEYS).union(*(kind.keys for kind in kinds))
    inside = {CONF_FILTER_TYPE}.union(*(kind.control_keys for kind in kinds))
    for where, used, path in (
        (value, outside, []),
        (controls, inside, [CONF_CONTROLS]),
    ):
        for k in where:
            if k not in used:
                raise cv.Invalid(
                    f"{prefix}{k} is not used by {', '.join(types)}", [*path, k]
                )
    results = []
    for number, (name, kind) in enumerate(zip(types, kinds, strict=True)):
        sub = {k: v for k, v in value.items() if k in kind.keys or k in COMMON_KEYS}
        sub[CONF_CONTROLS] = {
            k: v for k, v in controls.items() if k in kind.control_keys
        }
        if number:
            for keys in (sub, sub[CONF_CONTROLS]):
                for k in (CONF_Q_FACTOR, CONF_GAIN):
                    if k in keys:
                        keys[k] = _PARSERS[k](keys[k])
                clamp_to_type(keys, kind)
        sub[CONF_FILTER_TYPE] = name
        results.append(typed_schema(sub))
    # The first type's values win
    entry = {}
    entry_controls = {}
    for result in reversed(results):
        entry.update(result)
        entry_controls.update(result.get(CONF_CONTROLS, {}))
    entry_controls[CONF_FILTER_TYPE] = names
    entry[CONF_CONTROLS] = entry_controls
    entry[CONF_FILTER_TYPE] = names[0]
    if CONF_Q_FACTOR not in value and CONF_Q_FACTOR not in controls:
        entry.pop(CONF_Q_FACTOR, None)
    return entry


def _check_presets(entry: ConfigType, key: str) -> None:
    """A preset filter's presets: two or more, each with its own name and the same number of biquads; one
    whose first preset has a pass filter has one of that kind in every preset"""
    prefix = message_prefix(key, entry)
    presets = entry[CONF_PRESETS]
    names = preset_names(entry)
    if len(presets) < 2:
        raise cv.Invalid(
            f"{prefix}{CONF_PRESETS} needs two presets or more, to choose from",
            [CONF_PRESETS],
        )
    if twice := [name for name in names if names.count(name) > 1]:
        raise cv.Invalid(
            f"{prefix}two presets have the {CONF_NAME} {twice[0]}", [CONF_PRESETS]
        )
    counts = [len(preset_sections(entry, preset)) for preset in presets]
    for index, count in enumerate(counts):
        path = [CONF_PRESETS, index, CONF_FILTERS]
        if count == 0:
            raise cv.Invalid(f"{prefix}preset {names[index]} has no filters", path)
        if count != counts[0]:
            raise cv.Invalid(
                f"{prefix}preset {names[index]} uses {count} biquads and {names[0]} {counts[0]}; every preset uses the "
                f"same number (a 4th order {CONF_ALIGNMENT} two): fill up the shorter with '- {CONF_FILTER_TYPE}: "
                f"{FILTER_FLAT}'",
                path,
            )
    if key == CONF_WHILE_EQ_ON and entry[CONF_IGNORE_EQ_PROTECTION_CHECKS]:
        return
    types = [
        {item[CONF_FILTER_TYPE] for item in preset[CONF_FILTERS]} for preset in presets
    ]
    subsonic = all(
        item[CONF_FREQUENCY] <= SUBSONIC_MAX_HZ
        for preset in presets
        for item in preset[CONF_FILTERS]
        if item[CONF_FILTER_TYPE] == "high_pass"
    )
    for name in PASS_TYPES:
        if name not in types[0] or (name == "high_pass" and subsonic):
            continue
        for index, used in enumerate(types):
            if name not in used:
                raise cv.Invalid(
                    f"{prefix}preset {names[index]} has no {name}; the first preset has one, so it protects a driver: "
                    f"give every preset a {name}, or put a preset without one first so it starts off",
                    [CONF_PRESETS, index, CONF_FILTERS],
                )


def _preset_list(item_schema: Callable) -> Callable:
    """Presets, each a name and its filters"""
    preset = {
        cv.Required(CONF_NAME): cv.string_strict,
        cv.Required(CONF_FILTERS): cv.ensure_list(item_schema),
    }
    return cv.ensure_list(cv.Schema(preset))


def _preset_validator(item_schema: Callable, key: str) -> Callable:
    """A preset filter: its presets' filters are fixed typed filters on its channel"""
    schema = cv.Schema(
        {
            cv.Required(CONF_ID): cv.declare_id(PresetFilter),
            cv.Required(CONF_CHANNEL): _CHANNEL,
            cv.Required(CONF_PRESETS): _preset_list(dict),
            **_LIST_KEYS[key],
        }
    )

    def validator(value: ConfigType) -> ConfigType:
        entry = schema(value)
        for index, preset in enumerate(entry[CONF_PRESETS]):
            items = preset[CONF_FILTERS]
            for number, item in enumerate(items):
                with cv.prepend_path([CONF_PRESETS, index, CONF_FILTERS, number]):
                    if entry_keys := [k for k in COMMON_KEYS if k in item]:
                        raise cv.Invalid(
                            f"{message_prefix(key, entry)}preset {preset[CONF_NAME]}: a preset's filter has no "
                            f"{entry_keys[0]}; only the preset changes, on the {CONF_CHANNEL} of its filter",
                            [entry_keys[0]],
                        )
                    items[number] = item_schema(
                        {**item, CONF_CHANNEL: entry[CONF_CHANNEL]}
                    )
        _check_presets(entry, key)
        return entry

    return validator


def _every_key(key: str) -> cv.Schema:
    """Every key an entry can have, for editors: they cannot see which schema _entry_schema() picks"""
    types = {
        name: _type_keys(filter_type) for name, filter_type in FILTER_TYPES.items()
    }
    keys = {}
    controls = {cv.Optional(CONF_FILTER_TYPE): FILTER_TYPE_LIST}
    for type_keys, type_controls in types.values():
        keys.update(type_keys)
        controls.update(type_controls)
    preset_filter = cv.typed_schema(
        {name: cv.Schema(type_keys) for name, (type_keys, _) in types.items()},
        key=CONF_FILTER_TYPE,
        lower=True,
    )
    return _RAW_BIQUAD_ENTRY.extend(
        {
            cv.Optional(CONF_ID): cv.declare_id(AdjustableFilter),
            cv.Optional(CONF_FILTER_TYPE): cv.one_of(*TYPED_FILTER_TYPES, lower=True),
            **keys,
            cv.Optional(CONF_CONTROLS): cv.Schema(controls),
            cv.Optional(CONF_PRESETS): _preset_list(preset_filter),
            **_LIST_KEYS[key],
        }
    )


def _entry_schema(raw_schema: Callable, key: str) -> Callable:
    """A raw biquad (coefficients or words), a typed filter (filter_type) or a preset filter (presets); exactly one of
    the four keys"""
    # One schema per type: a key the type does not use is an error
    schemas = {
        name: _typed_filter_schema(name, filter_type, key)
        for name, filter_type in TYPED_FILTER_TYPES.items()
    }
    typed_schema = cv.typed_schema(schemas, key=CONF_FILTER_TYPE, lower=True)
    exactly_one = cv.has_exactly_one_key(
        CONF_COEFFICIENTS, CONF_WORDS, CONF_FILTER_TYPE, CONF_PRESETS
    )
    # A preset's filter can be flat too
    flat = cv.Schema({cv.Required(CONF_CHANNEL): _CHANNEL})
    preset_filter = _preset_validator(
        cv.typed_schema(
            {**schemas, FILTER_FLAT: flat}, key=CONF_FILTER_TYPE, lower=True
        ),
        key,
    )

    @schema_extractor("schema")
    def validator(value: ConfigType) -> ConfigType:
        if value is SCHEMA_EXTRACT:
            return _every_key(key)
        if not isinstance(value, dict):
            return raw_schema(value)
        if CONF_PRESETS in value:
            return preset_filter(exactly_one(value))
        raw = CONF_COEFFICIENTS in value or CONF_WORDS in value
        controls = value.get(CONF_CONTROLS)
        if isinstance(controls, dict) and CONF_FILTER_TYPE in controls and not raw:
            return _type_list_entry(value, typed_schema, key)
        if CONF_CONTROLS in value and CONF_FILTER_TYPE not in value:
            raise cv.Invalid(
                f"{key}: {CONF_CONTROLS} needs {CONF_FILTER_TYPE}", [CONF_CONTROLS]
            )
        if raw and CONF_FILTER_TYPE not in value:
            return raw_schema(value)
        if str(value.get(CONF_FILTER_TYPE)).lower() == FILTER_FLAT:
            raise cv.Invalid(
                f"{key}: {FILTER_FLAT} does nothing as a fixed {CONF_FILTER_TYPE}; list it in {CONF_CONTROLS}: "
                f"{CONF_FILTER_TYPE} as the Off option",
                [CONF_FILTER_TYPE],
            )
        return typed_schema(exactly_one(value))

    return validator


DSP_FILTERS_SCHEMA: cv.Schema = cv.Schema(
    {
        cv.Optional(CONF_ALWAYS_ON): cv.ensure_list(
            _entry_schema(RAW_BIQUAD_SCHEMA, CONF_ALWAYS_ON)
        ),
        cv.Optional(CONF_WHILE_EQ_ON): cv.ensure_list(
            _entry_schema(WHILE_EQ_ON_SCHEMA, CONF_WHILE_EQ_ON)
        ),
    }
)
