from collections.abc import Iterator
from dataclasses import dataclass
import itertools
import logging
from typing import Any

from esphome import automation, pins
from esphome.automation import maybe_simple_id
import esphome.codegen as cg
from esphome.components import i2c
from esphome.components.audio_dac import AudioDac
from esphome.components.const import (
    CONF_MODULATION,
    CONF_VOLUME_MAX_DB,
    CONF_VOLUME_MIN_DB,
)
import esphome.config_validation as cv
from esphome.const import (
    CONF_CHANNEL,
    CONF_DISTANCE,
    CONF_ENABLE_PIN,
    CONF_ID,
    CONF_INVERT,
    CONF_MODEL,
    CONF_NAME,
    CONF_PRESET,
    CONF_UPDATE_INTERVAL,
    SCHEDULER_DONT_RUN,
)
from esphome.core import ID, Lambda
from esphome.cpp_generator import MockObj
import esphome.final_validate as fv
from esphome.types import ConfigType

from . import DOMAIN, tas58xx_ns
from .controls import ACTION_SET_COEFFICIENTS, NUMBER_SETTINGS, check_controls, get_data
from .filter_math import (
    DESIGN_SAMPLE_RATE,
    DSP_RATES,
    FLAT_SECTION,
    HEADROOM_DB,
    WORD_ONE,
    Section,
    chain_peak,
    end_gains_db,
    peak_gain,
    raw_section,
)
from .filter_schema import (
    CHANNEL_BOTH,
    CHANNEL_LEFT,
    CHANNEL_RIGHT,
    CONF_ADJUSTABLE_FILTER_ID,
    CONF_ALIGNMENT,
    CONF_ALWAYS_ON,
    CONF_COEFFICIENTS,
    CONF_CONTROLS,
    CONF_DSP_FILTERS,
    CONF_FILTER_TYPE,
    CONF_IGNORE_EQ_PROTECTION_CHECKS,
    CONF_INVERT_WHEN,
    CONF_PRESETS,
    CONF_TAS58XX_ID,
    CONF_WHILE_EQ_ON,
    CONF_WORDS,
    DSP_FILTERS_SCHEMA,
    alignment_sections,
    dsp_filter_lists,
    filter_alignments,
    is_preset,
    is_typed,
    message_prefix,
    option_entry,
    preset_names,
    preset_sections,
    protective_type,
    raw_biquad_values,
    raw_biquad_words,
    typed_filter_name,
    typed_filter_sections,
    typed_filters_by_id,
    typed_section,
    types_without_flat,
)
from .generate import add_typed_filters, validate_typed_filter_framework

_LOGGER = logging.getLogger(__name__)

DEPENDENCIES = ["i2c"]

CONF_ANALOG_GAIN = "analog_gain"
CONF_DAC_MODE = "dac_mode"
CONF_EQ_MODE = "eq_mode"
CONF_FAULT_OUTPUT = "fault_output"
CONF_IGNORE_ENABLE_PIN_WARNING = "ignore_enable_pin_warning"
CONF_MIXER_MODE = "mixer_mode"

DAC_TAS5805M = "tas5805m"
DAC_TAS5825M = "tas5825m"

TAS58xx = tas58xx_ns.class_("TAS58xx", AudioDac, cg.PollingComponent, i2c.I2CDevice)
RawBiquad = tas58xx_ns.struct("RawBiquad")

DacMode = tas58xx_ns.enum("DacMode")
DAC_MODES = DacMode.options("btl", "pbtl", prefix="DAC_MODE_")

MixerMode = tas58xx_ns.enum("MixerMode")
MIXER_MODES = MixerMode.options(
    "stereo", "stereo_inverse", "mono", "left", "right", prefix="MIXER_MODE_"
)

Modulation = tas58xx_ns.enum("Modulation")
MODULATIONS = Modulation.options("bd_mode", "1spw_mode", prefix="MODULATION_")

FAULT_OUTPUT_NONE = "none"

BIQUADS_PER_CHANNEL = 15  # same as TAS58XX_BIQUADS_PER_CHANNEL in tas58xx.h
# The filter does not apply to that channel; same as NO_BQ in tas58xx.h
NO_BQ = 0xFF

BOOST_LIMIT_DB = 0.1
# dB limit for pass filter that blocks 0 Hz or the top of the band
PASS_FILTER_LIMIT_DB = -60.0
# The b terms of a pass filter add up to 0 at the end it blocks; rounding to words can leave up to this
PASS_FILTER_ROUNDING = 4 / WORD_ONE
# dB limit for a cut at 0 Hz or the top of the band that turning EQ off would remove, as a shelf makes
END_CUT_LIMIT_DB = -6.0


@dataclass(frozen=True)
class Model:
    """Limits of one model. The C++ side of a model is its ModelInfo constant."""

    model_info: MockObj
    analog_gain_min_db: float
    volume_min_db: float
    volume_max_db: float
    default_address: int
    # Pins that can report FAULTZ: name -> pin number n, selected at 0x61 + n (ModelInfo::fault_output_pins)
    fault_outputs: dict[str, int]
    default_fault_output: str


MODELS: dict[str, Model] = {
    DAC_TAS5805M: Model(
        model_info=tas58xx_ns.TAS5805M_MODEL,
        analog_gain_min_db=-15.5,
        volume_min_db=-103.0,
        volume_max_db=24.0,
        default_address=0x2D,
        fault_outputs={"adr": 0},
        default_fault_output="adr",
    ),
    DAC_TAS5825M: Model(
        model_info=tas58xx_ns.TAS5825M_MODEL,
        analog_gain_min_db=-15.5,
        volume_min_db=-103.0,
        volume_max_db=24.0,
        default_address=0x4C,
        fault_outputs={"gpio0": 0, "gpio1": 1, "gpio2": 2},
        default_fault_output="gpio1",
    ),
}


def _analog_gain_validator(model: Model):
    range_validator = cv.All(
        cv.decibel, cv.float_range(min=model.analog_gain_min_db, max=0.0)
    )

    def validator(value: float) -> float:
        value = range_validator(value)
        if value * 2 != int(value * 2):
            raise cv.Invalid("analog_gain must be a multiple of 0.5 dB")
        return value

    return validator


def pass_filter_type(values: list[float]) -> str | None:
    """high-pass if the biquad blocks 0 Hz, low-pass if it blocks 48 kHz, band-pass if both; else None"""
    b0, b1, b2, _, _ = values
    sums = (b0 + b1 + b2, b0 - b1 + b2)
    ends = end_gains_db(raw_section(values))
    blocks_0_hz, blocks_48_khz = (
        gain_db < PASS_FILTER_LIMIT_DB
        or (abs(b_sum) <= PASS_FILTER_ROUNDING and gain_db < END_CUT_LIMIT_DB)
        for b_sum, (gain_db, _) in zip(sums, ends, strict=True)
    )
    if blocks_0_hz:
        return "band-pass" if blocks_48_khz else "high-pass"
    return "low-pass" if blocks_48_khz else None


def end_cut_gain(sections: list[Section]) -> tuple[float, str] | None:
    """Check for a filter whose biquads cut 0 Hz or 48 kHz by more than 6 dB, short of a pass filter:
    return (gain in dB, frequency); else None."""
    for ends in zip(*map(end_gains_db, sections), strict=True):
        gain_db = sum(gain for gain, _ in ends)
        if PASS_FILTER_LIMIT_DB <= gain_db < END_CUT_LIMIT_DB:
            return gain_db, ends[0][1]
    return None


def _check_protection(
    entry: ConfigType,
    prefix: str,
    protective: str | None,
    error_start: str,
    designs: list[tuple[str, list[Section]]],
    path: list[str | int],
) -> None:
    """A while_eq_on entry that may protect a speaker is an error without ignore_eq_protection_checks. Warns when that is
    used or not needed, and on a cut of over 6 dB at 0 Hz or 48 kHz; designs has the biquads of each preset"""
    ignore = entry[CONF_IGNORE_EQ_PROTECTION_CHECKS]
    if protective is None:
        if ignore:
            _LOGGER.warning(
                "%s%s has no effect here; it should be removed",
                prefix,
                CONF_IGNORE_EQ_PROTECTION_CHECKS,
            )
        for preset, sections in designs:
            if (cut := end_cut_gain(sections)) is not None:
                gain_db, frequency = cut
                _LOGGER.warning(
                    "%s%sa filter that cuts %s by %.0f dB: turning EQ off raises the level there by %.0f dB",
                    prefix,
                    preset,
                    frequency,
                    -gain_db,
                    -gain_db,
                )
                return
        return
    if not ignore:
        raise cv.Invalid(
            f"{error_start} may protect your speaker. "
            f"Turning EQ off would remove it. Moving it to {CONF_ALWAYS_ON} is recommended. If it is definitely "
            f"required here, set {CONF_IGNORE_EQ_PROTECTION_CHECKS}: true",
            path,
        )
    _LOGGER.warning(
        "%s%s is allowed by ignore_eq_protection_checks: true; turning EQ off removes the filter "
        "and potentially exposes driver to damage",
        prefix,
        protective,
    )


def _check_biquad(values: list[float], label: str, path: list[str | int]) -> None:
    """Error on a biquad that silences its channel or is not stable"""
    b0, b1, b2, a1, a2 = values
    if b0 == 0 and b1 == 0 and b2 == 0:
        raise cv.Invalid(
            f"{label} has b0, b1 and b2 all 0, which silences its channel", path
        )
    # TI signs a1 = -A1, a2 = -A2: stable when |a2| < 1 and |a1| < 1 - a2
    if not (abs(a2) < 1 and abs(a1) < 1 - a2):
        raise cv.Invalid(
            f"{label} is unstable: check that a1 and a2 use the TI sign convention",
            path,
        )


def _validate_raw_biquad(
    entry: ConfigType, number: int, path: list[str | int], pbtl: bool, key: str
) -> None:
    # Checked on the words the DSP runs; sets channel to both when the filter does not boost
    values = raw_biquad_values(entry)
    _check_biquad(values, f"Raw biquad {number}", path)
    if CONF_CHANNEL not in entry:
        peak_db, peak_hz = peak_gain(values)
        if peak_db > BOOST_LIMIT_DB:
            # PBTL outputs the left channel only
            channels = CHANNEL_LEFT if pbtl else f"{CHANNEL_LEFT} or {CHANNEL_RIGHT}"
            raise cv.Invalid(
                f"Raw biquad {number} has no channel: channel required on a filter that "
                f"boosts (up to +{peak_db:.1f} dB at {peak_hz:.0f} Hz); on both channels a boost meant for one "
                f"speaker could damage another; set channel: {channels} (or both, if the boost is meant for "
                "every speaker)",
                path,
            )
        entry[CONF_CHANNEL] = CHANNEL_BOTH
    if key == CONF_WHILE_EQ_ON:
        filter_type = pass_filter_type(values)
        _check_protection(
            entry,
            message_prefix(key, entry, f"entry {number}"),
            filter_type and "a pass filter",
            f"{key}: entry {number} is a {filter_type} filter, which",
            [("", [raw_section(values)])],
            path,
        )


def ignores_protection(key: str, entry: ConfigType) -> bool:
    """A while_eq_on entry that ignore_eq_protection_checks lets in: a protective type, or a raw pass filter"""
    if key != CONF_WHILE_EQ_ON or not entry[CONF_IGNORE_EQ_PROTECTION_CHECKS]:
        return False
    if is_typed(entry):
        return protective_type(entry) is not None
    return pass_filter_type(raw_biquad_values(entry)) is not None


def typed_filter_peak_db(
    entry: ConfigType, ranges: dict[str, tuple[float, float]] | None = None
) -> float:
    """A typed filter's own peak gain after any of its biquads, at the DSP rates; an adjustable filter's over its lists
    and each corner of its control ranges, a preset filter's over its presets"""
    # An all pass has the same level at any distance
    ranges = {k: v for k, v in (ranges or {}).items() if k != CONF_DISTANCE}
    corners = [
        dict(zip(ranges, ends, strict=True))
        for ends in itertools.product(*ranges.values())
    ]
    if is_preset(entry):
        designs = [preset_sections(entry, preset) for preset in entry[CONF_PRESETS]]
    else:
        designs = [
            alignment_sections(option_entry({**entry, **corner}, name, alignment))
            for name in types_without_flat(entry)
            for alignment in filter_alignments(entry)
            for corner in corners
        ]
    return max(
        chain_peak(
            [typed_section(section, rate) for section in sections],
            rate,
            from_input=False,
        )[0]
        for rate in DSP_RATES
        for sections in designs
    )


@dataclass(frozen=True)
class DspFilter:
    """An entry of dsp_filters: its list, its position there from 1, and its configuration. A 4th order filter has one
    for each of its two biquads"""

    list_key: str
    position: int
    entry: ConfigType
    biquad: int = 1

    @property
    def is_typed(self) -> bool:
        return is_typed(self.entry)

    @property
    def always_on(self) -> bool:
        return self.list_key == CONF_ALWAYS_ON

    @property
    def name(self) -> str:
        name = (
            typed_filter_name(self.entry)
            if self.is_typed
            else f"raw biquad {self.position}"
        )
        return f"{self.list_key} {name}"

    def section(self, sample_rate: float) -> Section:
        if self.is_typed:
            return typed_section(self.entry, sample_rate)
        # The words are the same at every DSP rate
        return raw_section(raw_biquad_values(self.entry))


def dsp_filters(config: ConfigType) -> list[DspFilter]:
    """The entries of both lists in DSP order: raw biquads as listed, always_on first; then typed filters by their own
    peak gain to 0.1 dB, lowest first, so cuts come before boosts; a 4th order filter's two biquads stay together"""
    filters = [
        DspFilter(key, position, entry)
        for key, entries in dsp_filter_lists(config).items()
        for position, entry in enumerate(entries, 1)
    ]
    ranges = get_data().control_ranges.get(str(config.get(CONF_ID)), {})
    # The sort keeps the YAML order of equal gains
    typed_filters = sorted(
        (f for f in filters if f.is_typed),
        key=lambda f: round(
            typed_filter_peak_db(f.entry, ranges.get(str(f.entry.get(CONF_ID)))), 1
        ),
    )
    return [f for f in filters if not f.is_typed] + [
        DspFilter(f.list_key, f.position, section, biquad)
        for f in typed_filters
        for biquad, section in enumerate(typed_filter_sections(f.entry), 1)
    ]


def channel_filters(config: ConfigType) -> dict[str, list[DspFilter]]:
    """The filters of the left and the right channel in DSP order, the first one on BQ1"""
    filters = dsp_filters(config)
    channels = {
        channel: [
            f for f in filters if f.entry[CONF_CHANNEL] in (channel, CHANNEL_BOTH)
        ]
        for channel in (CHANNEL_LEFT, CHANNEL_RIGHT)
    }
    if config[CONF_DAC_MODE] == "pbtl":
        # PBTL outputs the left channel only
        channels[CHANNEL_RIGHT] = []
    return channels


def _validate_typed_filter(entry: ConfigType, key: str, path: list[str | int]) -> None:
    """In while_eq_on: the protection check of its types, and of the design of each preset"""
    if key != CONF_WHILE_EQ_ON:
        return
    prefix = message_prefix(key, entry)
    protective = protective_type(entry)
    designs = (
        [
            (f"preset {preset[CONF_NAME]}: ", preset_sections(entry, preset))
            for preset in entry[CONF_PRESETS]
        ]
        if is_preset(entry)
        else [("", typed_filter_sections(entry))]
    )
    _check_protection(
        entry,
        prefix,
        protective,
        f"{prefix}{protective}",
        [
            (text, [typed_section(s, DESIGN_SAMPLE_RATE) for s in sections])
            for text, sections in designs
        ],
        path,
    )


def _check_invert_when(
    key: str, entry: ConfigType, filters: dict, path: list[str | int]
) -> None:
    """invert_when names an adjustable filter with an alignment list, on its channel or on both, and a part of that
    list"""
    when = entry[CONF_CONTROLS][CONF_INVERT_WHEN]
    label = message_prefix(key, entry)
    prefix = f"{label}{CONF_INVERT_WHEN}: "
    path = [*path, CONF_CONTROLS, CONF_INVERT_WHEN]
    source_id = str(when[CONF_ADJUSTABLE_FILTER_ID])
    source = filters.get(source_id, (None, None, {}))[2]
    alignments = source.get(CONF_CONTROLS, {}).get(CONF_ALIGNMENT)
    if not alignments:
        raise cv.Invalid(
            f"{prefix}{source_id} is not an adjustable filter with an {CONF_ALIGNMENT} list in {CONF_CONTROLS}:",
            [*path, CONF_ADJUSTABLE_FILTER_ID],
        )
    channels = (entry[CONF_CHANNEL], source[CONF_CHANNEL])
    if CHANNEL_BOTH not in channels and channels[0] != channels[1]:
        raise cv.Invalid(
            f"{prefix}{source_id} is on the {channels[1]} channel, not on {channels[0]} or both",
            [*path, CONF_ADJUSTABLE_FILTER_ID],
        )
    if missing := [a for a in when[CONF_ALIGNMENT] if a not in alignments]:
        raise cv.Invalid(
            f"{prefix}{', '.join(missing)} is not in the {CONF_ALIGNMENT} list of {source_id}",
            [*path, CONF_ALIGNMENT],
        )
    if set(when[CONF_ALIGNMENT]) == set(alignments):
        raise cv.Invalid(
            f"{label}{CONF_INVERT_WHEN} lists every alignment of {source_id}; use {CONF_INVERT}: true",
            [*path, CONF_ALIGNMENT],
        )


def validate_dsp_filters(config: ConfigType) -> None:
    pbtl = config[CONF_DAC_MODE] == "pbtl"
    filters_by_id = typed_filters_by_id(config)
    for key, entries in dsp_filter_lists(config).items():
        for index, entry in enumerate(entries):
            path = [CONF_DSP_FILTERS, key, index]
            if is_typed(entry):
                _validate_typed_filter(entry, key, path)
                if CONF_INVERT_WHEN in entry.get(CONF_CONTROLS, {}):
                    _check_invert_when(key, entry, filters_by_id, path)
            else:
                _validate_raw_biquad(entry, index + 1, path, pbtl, key)
            if pbtl and entry[CONF_CHANNEL] == CHANNEL_RIGHT:
                raise cv.Invalid(
                    f"Channel '{CHANNEL_RIGHT}' is not available with {CONF_DAC_MODE} 'pbtl'; PBTL outputs the "
                    "left channel",
                    path + [CONF_CHANNEL],
                )
    for channel, filters in channel_filters(config).items():
        if len(filters) > BIQUADS_PER_CHANNEL:
            raise cv.Invalid(
                f"{channel} channel has {len(filters)} biquads; the maximum is {BIQUADS_PER_CHANNEL}",
                [CONF_DSP_FILTERS],
            )


@dataclass(frozen=True)
class PeakState:
    """One state a channel's peak gain is checked in"""

    eq_off: bool  # the while_eq_on entries flat
    rate: float
    presets: list[str]  # the preset of each preset filter, as messages name it
    sections: list[Section]  # the channel's biquads
    most_db: float  # its peak gain is at most this, and this without a preset filter


def _peak_states(filters: list[DspFilter]) -> Iterator[PeakState]:
    """Every filter on and with eq_mode off, at both DSP rates, with each combination of presets"""
    typed = any(f.is_typed for f in filters)
    # Raw biquads only: always_on first and the same words at either rate, so one check covers both states
    states = [False]
    if typed and not all(f.always_on for f in filters):
        states.append(True)
    # A preset filter's biquads together, and the biquads between two of them
    groups = [
        list(group)
        for _, group in itertools.groupby(
            filters, lambda f: str(f.entry[CONF_ID]) if is_preset(f.entry) else None
        )
    ]
    for eq_off, rate in itertools.product(
        states, DSP_RATES if typed else DSP_RATES[:1]
    ):
        # Per group, each choice as (its preset's text, its biquads, its own peak gain)
        parts = []
        for group in groups:
            entry = group[0].entry
            if is_preset(entry) and (group[0].always_on or not eq_off):
                choices = [
                    (
                        f"{entry[CONF_ID]} on preset {preset[CONF_NAME]}",
                        [
                            typed_section(s, rate)
                            for s in preset_sections(entry, preset)
                        ],
                    )
                    for preset in entry[CONF_PRESETS]
                ]
            else:
                biquads = [
                    FLAT_SECTION if eq_off and not f.always_on else f.section(rate)
                    for f in group
                ]
                choices = [("", biquads)]
            parts.append(
                [
                    (text, biquads, chain_peak(biquads, rate)[0])
                    for text, biquads in choices
                ]
            )
        for combination in itertools.product(*parts):
            yield PeakState(
                eq_off,
                rate,
                [text for text, _, _ in combination if text],
                [section for _, biquads, _ in combination for section in biquads],
                sum((peak_db for _, _, peak_db in combination), 0.0),
            )


def _check_headroom(channel: str, filters: list[DspFilter]) -> None:
    """The level after each biquad of the channel must stay within the DSP's headroom, in each of its states"""
    for state in _peak_states(filters):
        # 0.1 dB for the search's grid
        if state.most_db <= HEADROOM_DB - 0.1:
            continue
        peak_db, peak_hz, bq_number = chain_peak(state.sections, state.rate)
        # Rounded as in the message, so one filter can use all of the headroom
        if round(peak_db, 1) <= HEADROOM_DB:
            continue
        peak_filter = filters[bq_number - 1]
        state_texts = list(state.presets)
        if state.rate != DESIGN_SAMPLE_RATE:
            state_texts.append(f"the DSP at {state.rate / 1000:g} kHz")
        if state.eq_off:
            state_texts.append(f"{CONF_EQ_MODE} off ({CONF_ALWAYS_ON} filters only)")
        state_text = f", with {' and '.join(state_texts)}" if state_texts else ""
        raise cv.Invalid(
            f"{channel} channel peak gain is +{peak_db:.1f} dB at {peak_hz:.0f} Hz after biquad {bq_number} "
            f"({peak_filter.name}){state_text}, above the DSP's +{HEADROOM_DB:.0f} dB headroom; lower a gain level on "
            "this channel",
            [CONF_DSP_FILTERS, peak_filter.list_key, peak_filter.position - 1],
        )


def eq_peak_gains_db(config: ConfigType) -> list[float]:
    """Each output channel's highest peak gain, at least 0 dB, over the states of its fixed filters"""
    return [
        max(state.most_db for state in _peak_states(filters))
        for filters in channel_filters(config).values()
    ]


def _model_schema(model: Model) -> cv.Schema:
    volume_validator = cv.All(
        cv.decibel,
        cv.float_range(min=model.volume_min_db, max=model.volume_max_db),
    )
    return (
        cv.Schema(
            {
                cv.GenerateID(): cv.declare_id(TAS58xx),
                cv.Optional(CONF_ENABLE_PIN): pins.gpio_output_pin_schema,
                cv.Optional(CONF_IGNORE_ENABLE_PIN_WARNING, default=False): cv.boolean,
                cv.Optional(
                    CONF_ANALOG_GAIN, default=model.analog_gain_min_db
                ): _analog_gain_validator(model),
                cv.Optional(CONF_DAC_MODE, default="btl"): cv.enum(
                    DAC_MODES, lower=True
                ),
                cv.Optional(
                    CONF_FAULT_OUTPUT, default=model.default_fault_output
                ): cv.one_of(FAULT_OUTPUT_NONE, *model.fault_outputs, lower=True),
                cv.Optional(CONF_MIXER_MODE, default="stereo"): cv.enum(
                    MIXER_MODES, lower=True
                ),
                cv.Optional(CONF_MODULATION, default="bd_mode"): cv.enum(
                    MODULATIONS, lower=True
                ),
                cv.Optional(
                    CONF_VOLUME_MIN_DB, default=model.volume_min_db
                ): volume_validator,
                cv.Optional(
                    CONF_VOLUME_MAX_DB, default=model.volume_max_db
                ): volume_validator,
                cv.Optional(CONF_DSP_FILTERS): cv.All(
                    cv.only_on_esp32, DSP_FILTERS_SCHEMA
                ),
            }
        )
        .extend(cv.polling_component_schema("1s"))
        .extend(i2c.i2c_device_schema(model.default_address))
    )


def _validate_config(config: ConfigType) -> ConfigType:
    if config[CONF_VOLUME_MIN_DB] >= config[CONF_VOLUME_MAX_DB]:
        raise cv.Invalid(f"{CONF_VOLUME_MIN_DB} must be less than {CONF_VOLUME_MAX_DB}")
    if config[CONF_DAC_MODE] == "pbtl" and config[CONF_MIXER_MODE] in (
        "stereo",
        "stereo_inverse",
    ):
        raise cv.Invalid(
            f"{CONF_DAC_MODE} 'pbtl' drives a single speaker; use {CONF_MIXER_MODE} 'mono', 'left' or 'right'"
        )
    if CONF_ENABLE_PIN in config:
        if config[CONF_IGNORE_ENABLE_PIN_WARNING]:
            raise cv.Invalid(
                f"{CONF_IGNORE_ENABLE_PIN_WARNING} only applies when {CONF_ENABLE_PIN} is not set"
            )
    elif not config[CONF_IGNORE_ENABLE_PIN_WARNING]:
        # Without PDN high the device does not answer on I2C, and setup only reports an I2C failure
        _LOGGER.warning(
            "%s: %s not configured - if PDN (power down) is not hardwired high then add %s. "
            "Set %s: true to hide this warning",
            config[CONF_ID],
            CONF_ENABLE_PIN,
            CONF_ENABLE_PIN,
            CONF_IGNORE_ENABLE_PIN_WARNING,
        )
    if any(
        is_typed(entry)
        for entries in dsp_filter_lists(config).values()
        for entry in entries
    ):
        with cv.prepend_path([CONF_DSP_FILTERS]):
            validate_typed_filter_framework(config)
    validate_dsp_filters(config)
    return config


def _check_update_interval(config: ConfigType) -> ConfigType:
    # update() is needed to retry a failed EQ write
    if (
        any(dsp_filter_lists(config).values())
        and config[CONF_UPDATE_INTERVAL].total_milliseconds == SCHEDULER_DONT_RUN
    ):
        raise cv.Invalid(
            f"{CONF_UPDATE_INTERVAL}: never is not allowed with DSP filters; set a valid {CONF_UPDATE_INTERVAL}",
            path=[CONF_UPDATE_INTERVAL],
        )
    return config


def switch_count(dac_id: ID, key: str) -> int:
    """Number of the DAC's switches of a key, such as eq_mode (final validation)"""
    return sum(
        key in entry
        for entry in fv.platform_entries(
            domain="switch", platform=DOMAIN, match={CONF_TAS58XX_ID: dac_id}
        )
    )


def check_channel_keys(config: ConfigType, right_keys: tuple[str, ...]) -> None:
    """A platform entry's keys for the right channel (final validation): PBTL outputs the left channel only"""
    for key in right_keys:
        if key not in config:
            continue
        dac = fv.get_declaring_config(config[CONF_TAS58XX_ID])
        if dac[CONF_DAC_MODE] == "pbtl":
            raise cv.Invalid(
                f"{key} is not available with {CONF_DAC_MODE} 'pbtl'; PBTL outputs the left channel",
                [key],
            )


def _check_action_setting(
    setting: str, value: Any, entry: ConfigType, ranges: dict, prefix: str, path: list
) -> None:
    """A set_filter key: in the filter's controls:, a type or alignment of its lists, a constant within its range"""
    controls = entry[CONF_CONTROLS]
    if setting not in controls:
        raise cv.Invalid(
            f"{prefix}{setting} is fixed; move it into {CONF_CONTROLS}: to change it",
            path,
        )
    if isinstance(value, Lambda):
        return
    if setting in (CONF_FILTER_TYPE, CONF_ALIGNMENT):
        if value not in controls[setting]:
            raise cv.Invalid(
                f"{prefix}{value} is not in its {setting} list ({', '.join(controls[setting])})",
                path,
            )
    elif setting in NUMBER_SETTINGS and not (
        ranges[setting][0] <= value <= ranges[setting][1]
    ):
        low, high = ranges[setting]
        raise cv.Invalid(
            f"{prefix}{setting} {value:g} is outside its range, {low:g} to {high:g}",
            path,
        )


def _check_action_biquads(
    action: ConfigType, key: str, entry: ConfigType, prefix: str, path: list
) -> None:
    """A set_coefficients action's constants: a set for each biquad of the filter, each as a raw biquad may be; a lambda
    is checked at run time"""
    sections = len(typed_filter_sections(entry))
    may_pass = key == CONF_ALWAYS_ON or ignores_protection(key, entry)
    for name in (CONF_COEFFICIENTS, CONF_WORDS):
        biquads = action.get(name)
        if not isinstance(biquads, list):
            continue
        if len(biquads) != sections:
            raise cv.Invalid(
                f"{prefix}{name} needs a list of five for each of its biquads: {sections}, not {len(biquads)}",
                path,
            )
        for number, biquad in enumerate(biquads, 1):
            values = raw_biquad_values({name: biquad})
            _check_biquad(values, f"{prefix}biquad {number}", path)
            if not may_pass and pass_filter_type(values) is not None:
                raise cv.Invalid(
                    f"{prefix}biquad {number} is a pass filter, which turning EQ off would remove; use a filter with "
                    f"a low, high or band pass {CONF_FILTER_TYPE}, or one in {CONF_ALWAYS_ON}",
                    path,
                )


def _check_action_preset(
    name: str, action: ConfigType, entry: ConfigType, prefix: str, path: list
) -> None:
    """An action on a preset filter: set_filter with one of its presets"""
    others = [k for k in action if k not in (CONF_ID, CONF_PRESET)]
    if name == ACTION_SET_COEFFICIENTS or others:
        raise cv.Invalid(
            f"{prefix}it is a preset filter: only its {CONF_PRESET} changes, not its {others[0]}",
            path,
        )
    if (value := action[CONF_PRESET]) not in (names := preset_names(entry)):
        raise cv.Invalid(
            f"{prefix}{value} is not one of its presets ({', '.join(names)})", path
        )


def _check_actions(config: ConfigType) -> None:
    """Each action on one of the DAC's filters fits the filter"""
    filters = typed_filters_by_id(config)
    data = get_data()
    for name, action in data.actions:
        filter_id = str(action[CONF_ID])
        if filter_id not in filters:
            continue  # another DAC's
        key, number, entry = filters[filter_id]
        path = [CONF_DSP_FILTERS, key, number - 1]
        prefix = message_prefix(name, entry)
        if is_preset(entry):
            _check_action_preset(name, action, entry, prefix, path)
            continue
        if CONF_PRESET in action:
            raise cv.Invalid(f"{prefix}it is not a preset filter", path)
        if not entry.get(CONF_CONTROLS):
            raise cv.Invalid(
                f"{prefix}it has no {CONF_CONTROLS}:, so it is a fixed filter", path
            )
        if name == ACTION_SET_COEFFICIENTS:
            _check_action_biquads(action, key, entry, prefix, path)
            continue
        ranges = data.control_ranges[str(config[CONF_ID])].get(filter_id, {})
        for setting, value in action.items():
            if setting != CONF_ID:
                _check_action_setting(setting, value, entry, ranges, prefix, path)


def _final_validate(config: ConfigType) -> None:
    if dsp_filter_lists(config)[CONF_WHILE_EQ_ON] and not switch_count(
        config[CONF_ID], CONF_EQ_MODE
    ):
        raise cv.Invalid(
            f"{CONF_WHILE_EQ_ON} needs a tas58xx {CONF_EQ_MODE} switch; without one these filters are always "
            f"active: move them to {CONF_ALWAYS_ON}, or add {CONF_EQ_MODE} switch",
            [CONF_DSP_FILTERS, CONF_WHILE_EQ_ON],
        )
    check_controls(config)
    _check_actions(config)
    for channel, filters in channel_filters(config).items():
        _check_headroom(channel, filters)


FINAL_VALIDATE_SCHEMA = _final_validate


CONFIG_SCHEMA = cv.All(
    cv.typed_schema(
        {name: _model_schema(model) for name, model in MODELS.items()},
        key=CONF_MODEL,
        lower=True,
    ),
    _validate_config,
    _check_update_interval,
)


TAS58XX_ACTION_SCHEMA = maybe_simple_id({cv.GenerateID(): cv.use_id(TAS58xx)})

for _name, _call in (
    ("tas58xx.activate", "activate()"),
    ("tas58xx.deactivate", "deactivate()"),
):
    automation.register_apply_action(
        _name, TAS58XX_ACTION_SCHEMA, automation.ApplyCall(_call)
    )


async def to_code(config: ConfigType) -> None:
    model = MODELS[config[CONF_MODEL]]
    cg.add_define(f"USE_TAS58XX_{config[CONF_MODEL].upper()}")
    var = await i2c.new_i2c_component(config, cg.RawExpression(f"&{model.model_info}"))

    cg.add(var.set_analog_gain(config[CONF_ANALOG_GAIN]))
    cg.add(var.set_dac_mode(config[CONF_DAC_MODE]))
    if (fault_output := config[CONF_FAULT_OUTPUT]) != FAULT_OUTPUT_NONE:
        cg.add(var.set_fault_output(model.fault_outputs[fault_output]))
    cg.add(var.set_mixer_mode(config[CONF_MIXER_MODE]))
    cg.add(var.set_modulation(config[CONF_MODULATION]))
    cg.add(var.set_volume_min_db(config[CONF_VOLUME_MIN_DB]))
    cg.add(var.set_volume_max_db(config[CONF_VOLUME_MAX_DB]))
    await cg.add_pin(var.set_enable_pin, config.get(CONF_ENABLE_PIN))

    if not (filters := dsp_filters(config)):
        return
    cg.add_define("USE_TAS58XX_DSP_FILTERS")
    channels = channel_filters(config)
    # DSP biquads used per channel, and how many are always on
    always_on_count = sum(
        f.always_on
        for channel_filter_list in channels.values()
        for f in channel_filter_list
    )
    cg.add(var.set_biquad_counts(*map(len, channels.values()), always_on_count))
    raw_rows = []
    typed_filters = []
    for dsp_filter in filters:
        # The left and right DSP biquad of the filter
        bq = [
            channel_filter_list.index(dsp_filter)
            if dsp_filter in channel_filter_list
            else NO_BQ
            for channel_filter_list in channels.values()
        ]
        if dsp_filter.is_typed:
            typed_filters.append((dsp_filter.list_key, dsp_filter.entry, *bq))
            continue
        words = raw_biquad_words(dsp_filter.entry)
        raw_rows.append(
            cg.StructInitializer(
                RawBiquad,
                (
                    "words",
                    cg.ArrayInitializer(
                        *(cg.RawExpression(f"0x{word:08X}") for word in words)
                    ),
                ),
                ("bq", cg.ArrayInitializer(*bq)),
                ("always_on", dsp_filter.always_on),
            )
        )
    if raw_rows:
        table_id = cg.unique_global_id(f"{config[CONF_ID].id}_raw_biquads", RawBiquad)
        table = cg.static_const_array(table_id, cg.ArrayInitializer(*raw_rows))
        cg.add(var.set_raw_biquads(table))
    ignored = [
        sum(ignores_protection(f.list_key, f.entry) for f in channel_filter_list)
        for channel_filter_list in channels.values()
    ]
    if any(ignored):
        cg.add(var.set_ignored_protection_counts(*ignored))
    if typed_filters:
        add_typed_filters(config, var, typed_filters)
        # Typed filters are sorted, so show which biquad runs which filter
        for channel, channel_filter_list in channels.items():
            if channel_filter_list:
                _LOGGER.info(
                    "%s: %s channel: %s",
                    config[CONF_ID],
                    channel,
                    ", ".join(
                        f"BQ{bq_number} {f.name}"
                        for bq_number, f in enumerate(channel_filter_list, 1)
                    ),
                )
