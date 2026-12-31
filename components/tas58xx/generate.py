"""Code generation for typed, adjustable and preset filters, and for micro-dsp, which designs them"""

import esphome.codegen as cg
from esphome.components.const import CONF_BANDWIDTH
from esphome.components.esp32 import add_idf_component, require_idf_version
import esphome.config_validation as cv
from esphome.const import CONF_FREQUENCY, CONF_GAIN, CONF_ID, CONF_INVERT, CONF_NAME
from esphome.cpp_generator import MockObj
from esphome.types import ConfigType

from . import tas58xx_ns
from .controls import CONTROL_LISTS, NUMBER_SETTINGS, get_data
from .filter_schema import (
    ALIGNMENT_ENUM,
    CONF_ADJUSTABLE_FILTER_ID,
    CONF_ALIGNMENT,
    CONF_ALWAYS_ON,
    CONF_CONTROLS,
    CONF_FILTER_TYPE,
    CONF_INVERT_WHEN,
    CONF_PRESETS,
    CONF_Q_FACTOR,
    CONF_TARGET_FREQUENCY,
    CONF_TARGET_Q_FACTOR,
    FILTER_FLAT,
    FILTER_TYPE_ENUM,
    FILTER_TYPES,
    SPEED_OF_SOUND,
    AdjustableFilter,
    alignment_sections,
    all_pass_delay_us,
    filter_alignments,
    filter_types,
    is_adjustable,
    is_preset,
    option_entry,
    preset_sections,
    protective_type,
    typed_filter_formula,
    typed_filters_by_id,
    types_without_flat,
)

BiquadWords = tas58xx_ns.struct("BiquadWords")
TypedFilter = tas58xx_ns.struct("TypedFilter")
FilterOption = tas58xx_ns.struct("FilterOption")
AlignmentOption = tas58xx_ns.struct("AlignmentOption")
SettingRange = tas58xx_ns.struct("SettingRange")
FilterControl = tas58xx_ns.struct("FilterControl")
EqFormula = tas58xx_ns.namespace("eq_design").enum("EqFormula", is_class=True)

MICRO_DSP_VERSION = "0.4.1"
# The lowest version in the library's idf_component.yml
validate_typed_filter_framework = require_idf_version(
    cv.Version(5, 5, 4), "A filter with filter_type or presets"
)

# The formulas micro-dsp designs with functions of their own, always built: USE_TAS58XX_EQ_<formula> compiles the code
# that calls them. Every other formula is one of its filter types
FUNCTION_FORMULAS = ("GAIN", "GAIN_INVERTED", "LINKWITZ_TRANSFORM")


def _eq_formula(formula: str) -> MockObj:
    return getattr(EqFormula, f"EQ_FORMULA_{formula}")


def _table(name: str, type_: MockObj, rows: list) -> MockObj:
    """A const table; a row that is a list of fields is a struct"""
    return cg.static_const_array(
        cg.unique_global_id(name, type_),
        [cg.StructInitializer(type_, *r) if isinstance(r, list) else r for r in rows],
    )


def _typed_filter(
    key: str, entry: ConfigType, left_bq: int, right_bq: int
) -> list[tuple]:
    """One biquad's design inputs as its TypedFilter fields"""
    filter_type = FILTER_TYPES[entry[CONF_FILTER_TYPE]]
    # The delay in us of an all pass set by delay or distance
    delay_us = all_pass_delay_us(entry)
    fields = [
        ("name", entry[CONF_FILTER_TYPE]),
        (
            "frequency",
            entry.get(CONF_FREQUENCY, 0.0) if delay_us is None else delay_us,
        ),
        ("gain_db", entry.get(CONF_GAIN, 0.0)),
        # The bandwidth in Hz of an equalizer by bandwidth
        ("q", entry.get(CONF_BANDWIDTH, entry.get(CONF_Q_FACTOR, 0.0))),
        ("bq", cg.ArrayInitializer(left_bq, right_bq)),
        ("formula", _eq_formula(typed_filter_formula(entry))),
        ("always_on", key == CONF_ALWAYS_ON),
        ("protective", protective_type(entry) is not None),
    ]
    if CONF_TARGET_FREQUENCY in filter_type.ranges:
        fields.append(("target_frequency", entry[CONF_TARGET_FREQUENCY]))
        fields.append(("target_q", entry[CONF_TARGET_Q_FACTOR]))
    return fields


def _flat_fields(name: str, muted: bool) -> list[tuple]:
    """FilterOption fields of an option without a design of its own: flat, or a preset, whose biquads have theirs"""
    return [
        ("name", name),
        ("type", FILTER_TYPE_ENUM[FILTER_FLAT]),
        ("formula", _eq_formula("GAIN")),
        ("muted", muted),
        *((k, 0.0) for k in ("q", "q_min", "q_max", "gain_max_db")),
    ]


def _preset_fields(
    entry: ConfigType, preset: ConfigType, table_id: str, rows: list[tuple]
) -> tuple[list, set[str]]:
    """One preset as its FilterOption fields, with its biquads' design inputs as a const table, and the formulas they are
    designed with; rows are its filter's rows of the typed filter table"""
    sections = preset_sections(entry, preset)
    biquads = [
        _typed_filter(key, section, left_bq, right_bq)
        for section, (key, _, left_bq, right_bq) in zip(sections, rows, strict=True)
    ]
    table = _table(table_id, TypedFilter, biquads)
    # Several biquads do not all change at once, and the levels in between are not checked: under the mute, as are
    # types that are not tone types
    tone = len(sections) == 1 and FILTER_TYPES[sections[0][CONF_FILTER_TYPE]].tone
    formulas = {
        typed_filter_formula(section)
        for section in sections
        if section[CONF_FILTER_TYPE] != FILTER_FLAT
    }
    return [*_flat_fields(preset[CONF_NAME], not tone), ("sections", table)], formulas


def _option_fields(entry: ConfigType, name: str) -> tuple[list, set[str]]:
    """One type of an adjustable filter's list as its FilterOption fields, and the formulas it is designed with"""
    if name == FILTER_FLAT:
        return _flat_fields(name, muted=False), set()
    filter_type = FILTER_TYPES[name]
    option = option_entry(
        {k: v for k, v in entry.items() if k != CONF_ALIGNMENT}, name, None
    )
    formula = typed_filter_formula({**option, CONF_INVERT: False})
    low, high = filter_type.ranges.get(CONF_Q_FACTOR, (0.0, 0.0))
    used = {formula}
    if formula == "GAIN":
        controls = entry[CONF_CONTROLS]
        if CONF_INVERT in controls or CONF_INVERT_WHEN in controls:
            used.add("GAIN_INVERTED")
        elif entry.get(CONF_INVERT):
            used = {"GAIN_INVERTED"}
    return [
        ("name", name),
        ("type", FILTER_TYPE_ENUM[name]),
        ("formula", _eq_formula(formula)),
        ("muted", not filter_type.tone),
        # Where the filter states no q_factor; the bandwidth of an equalizer by bandwidth
        ("q", option.get(CONF_BANDWIDTH, filter_type.q_default or 0.0)),
        ("q_min", low),
        ("q_max", high),
        ("gain_max_db", filter_type.ranges.get(CONF_GAIN, (0.0, 0.0))[1]),
    ], used


def _alignment_fields(entry: ConfigType, alignment: str) -> tuple[list, set[str]]:
    """One alignment of a low or high pass as its AlignmentOption fields, and the formulas of its biquads"""
    name = types_without_flat(entry)[0]
    sections = alignment_sections(option_entry(entry, name, alignment))
    formulas = [typed_filter_formula(section) for section in sections]
    unused = 2 - len(sections)
    return [
        ("name", alignment),
        ("alignment", ALIGNMENT_ENUM[alignment]),
        ("sections", len(sections)),
        (
            "formula",
            cg.ArrayInitializer(*map(_eq_formula, formulas + ["GAIN"] * unused)),
        ),
        (
            "q",
            cg.ArrayInitializer(
                *(section.get(CONF_Q_FACTOR, 0.0) for section in sections),
                *[0.0] * unused,
            ),
        ),
    ], set(formulas)


def _start_values(entry: ConfigType) -> list[float]:
    """An adjustable filter's settings as it starts, in AdjustableSetting order: a distance in mm, q_factor 0 where
    the filter states none (each type takes its own), its lists' first type and alignment"""
    delay_us = all_pass_delay_us(entry)
    return [
        entry.get(CONF_GAIN, 0.0),
        entry.get(CONF_FREQUENCY, 0.0),
        entry.get(CONF_Q_FACTOR, 0.0),
        0.0 if delay_us is None else delay_us * SPEED_OF_SOUND / 1e3,
        entry.get(CONF_TARGET_FREQUENCY, 0.0),
        entry.get(CONF_TARGET_Q_FACTOR, 0.0),
        0.0,
        0.0,
        1.0 if entry.get(CONF_INVERT) else 0.0,
    ]


def _adjustable_filters_to_code(
    config: ConfigType,
    var: MockObj,
    typed: list[tuple[str, ConfigType, int, int]],
    adjustable: dict[str, tuple[int, int, ConfigType]],
    formulas: set[str],
) -> None:
    """Each adjustable or preset filter at its rows, with its lists as const tables, its starting settings and its
    ranges; the storage of the controls the platforms add; invert_when"""
    cg.add_define("USE_TAS58XX_ADJUSTABLE_FILTERS")
    dac_id = str(config[CONF_ID])
    data = get_data()
    # Before the filters, whose controls the platforms add once each filter exists
    if count := data.control_counts.get(dac_id, 0):
        storage = cg.static_storage(config[CONF_ID], FilterControl, count)
        cg.add(var.set_filter_control_storage(storage))
    storage = cg.static_storage(config[CONF_ID], AdjustableFilter, len(adjustable))
    cg.add(var.set_adjustable_filter_storage(storage))
    variables = {}
    for filter_id, (row, sections, entry) in adjustable.items():
        if is_preset(entry):
            cg.add_define("USE_TAS58XX_PRESET_FILTERS")
            options = [
                _preset_fields(
                    entry,
                    preset,
                    f"{dac_id}_{filter_id}_preset_{number}",
                    typed[row : row + sections],
                )
                for number, preset in enumerate(entry[CONF_PRESETS], 1)
            ]
        else:
            options = [_option_fields(entry, name) for name in filter_types(entry)]
        alignments = [
            _alignment_fields(entry, a)
            for a in filter_alignments(entry)
            if a is not None
        ]
        # A low or high pass with an alignment is designed by its alignment
        for _, used in alignments or options:
            formulas.update(used)
        name = f"{dac_id}_{filter_id}"
        options_table = _table(
            f"{name}_options", FilterOption, [fields for fields, _ in options]
        )
        alignments_table = cg.RawExpression("{}")
        if alignments:
            rows = [fields for fields, _ in alignments]
            alignments_table = _table(f"{name}_alignments", AlignmentOption, rows)
        start = _table(f"{name}_start", cg.float_, _start_values(entry))
        # A preset filter's presets are its filter_type list
        controls = entry.get(CONF_CONTROLS, (CONF_FILTER_TYPE,))
        ranges = data.control_ranges[dac_id].get(filter_id, {})
        ranges_table = _table(
            f"{name}_ranges",
            SettingRange,
            [
                cg.ArrayInitializer(*ranges.get(setting, (0.0, 0.0)))
                for setting in NUMBER_SETTINGS
            ],
        )
        # Bit per AdjustableSetting
        mask = sum(1 << i for i, k in enumerate(CONTROL_LISTS) if k in controls)
        variables[filter_id] = cg.Pvariable(
            entry[CONF_ID],
            var.add_adjustable_filter(
                filter_id,
                row,
                sections,
                mask,
                options_table,
                alignments_table,
                start,
                ranges_table,
            ),
        )
    for filter_id, (_, _, entry) in adjustable.items():
        if when := entry.get(CONF_CONTROLS, {}).get(CONF_INVERT_WHEN):
            source_id = str(when[CONF_ADJUSTABLE_FILTER_ID])
            alignments = filter_alignments(adjustable[source_id][2])
            mask = sum(1 << alignments.index(a) for a in when[CONF_ALIGNMENT])
            cg.add(variables[filter_id].set_invert_when(variables[source_id], mask))


def add_micro_dsp_library(formulas: set[str]) -> None:
    """Adds the library, built with only the TAS58xx profile and format and the filter types among these formulas"""
    add_idf_component(name="micro-dsp/micro-dsp", ref=MICRO_DSP_VERSION)
    cg.add_build_flag("-DMICRO_DSP_SELECTED_PROFILES")
    cg.add_build_flag("-DMICRO_DSP_WITH_PROFILE_TI_TAS58XX")
    cg.add_build_flag("-DMICRO_DSP_WITH_FORMAT_TI_TAS58XX_EQ")
    cg.add_build_flag("-DMICRO_DSP_SELECTED_FILTER_TYPES")
    for formula in sorted(formulas):
        if formula in FUNCTION_FORMULAS:
            cg.add_define(f"USE_TAS58XX_EQ_{formula}")
        else:
            # The all pass by delay is the 1st order all pass
            filter_type = formula.removesuffix("_BY_DELAY")
            if filter_type != formula:
                cg.add_define(f"USE_TAS58XX_EQ_{formula}")
            cg.add_build_flag(f"-DMICRO_DSP_WITH_{filter_type}")


def add_typed_filters(
    config: ConfigType, var: MockObj, typed: list[tuple[str, ConfigType, int, int]]
) -> None:
    """The typed filters' design inputs as a const table, in DSP order after the raw biquads; the build flags of the
    formulas they use"""
    cg.add_define("USE_TAS58XX_TYPED_FILTERS")
    cg.add_define("USE_TAS58XX_EQ_HOLD")
    # An adjustable filter's formulas are those of its lists
    formulas = {
        typed_filter_formula(entry)
        for _, entry, _, _ in typed
        if not is_adjustable(entry)
    }
    filters = [_typed_filter(*row) for row in typed]
    table = _table(f"{config[CONF_ID]}_typed_filters", TypedFilter, filters)
    storage = cg.static_storage(config[CONF_ID], BiquadWords, len(filters))
    cg.add(var.set_typed_filters(table, storage))
    # An adjustable or preset filter: its first row of the table and its sections, which follow each other
    adjustable: dict[str, tuple[int, int, ConfigType]] = {}
    filters_by_id = typed_filters_by_id(config)
    for row, (_, section, _, _) in enumerate(typed):
        if is_adjustable(section):
            # The entry, as a 4th order section has another alignment and only the first has the gain
            _, _, entry = filters_by_id[str(section[CONF_ID])]
            first, sections, _ = adjustable.get(str(entry[CONF_ID]), (row, 0, entry))
            adjustable[str(entry[CONF_ID])] = (first, sections + 1, entry)
    if adjustable:
        _adjustable_filters_to_code(config, var, typed, adjustable, formulas)
    add_micro_dsp_library(formulas)
