"""What changes a filter at run time: the controls of the number, select and switch platforms, and the actions"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from esphome import automation
import esphome.codegen as cg
from esphome.components.const import CONF_BANDWIDTH
import esphome.config_validation as cv
from esphome.const import (
    CONF_DELAY,
    CONF_DISTANCE,
    CONF_FREQUENCY,
    CONF_GAIN,
    CONF_ID,
    CONF_INVERT,
    CONF_MAX_VALUE,
    CONF_MIN_VALUE,
    CONF_NAME,
    CONF_PRESET,
    CONF_STEP,
    DEVICE_CLASS_DISTANCE,
    DEVICE_CLASS_FREQUENCY,
    UNIT_DECIBEL,
    UNIT_HERTZ,
    UNIT_MILLIMETER,
)
from esphome.core import CORE, ID, core_data_accessor
from esphome.cpp_generator import MockObj, SafeExpType, TemplateArgsType
import esphome.final_validate as fv
from esphome.helpers import fnv1a_32bit_hash
from esphome.schema_extractors import SCHEMA_EXTRACT, schema_extractor
from esphome.types import ConfigType

from . import DOMAIN
from .filter_schema import (
    ALIGNMENT_ENUM,
    BIQUAD_VALUE_NAMES,
    COEFFICIENT_VALUE,
    CONF_ADJUSTABLE_FILTER_ID,
    CONF_ALIGNMENT,
    CONF_COEFFICIENTS,
    CONF_CONTROLS,
    CONF_DSP_FILTERS,
    CONF_FILTER_TYPE,
    CONF_IGNORE_EQ_PROTECTION_CHECKS,
    CONF_Q_FACTOR,
    CONF_TARGET_FREQUENCY,
    CONF_TARGET_Q_FACTOR,
    CONF_TAS58XX_ID,
    CONF_WHILE_EQ_ON,
    CONF_WORDS,
    FILTER_FLAT,
    FILTER_TYPE_ENUM,
    FILTER_TYPES,
    PASS_TYPES,
    SUBSONIC_MAX_HZ,
    TYPED_GAIN_MAX_DB,
    TYPED_GAIN_MIN_DB,
    WORD_VALUE,
    AdjustableFilter,
    CppAlignment,
    CppFilterType,
    PresetFilter,
    each_once,
    filter_types,
    five_values,
    is_preset,
    message_prefix,
    preset_names,
    raw_biquad_words,
    tas58xx_ns,
    typed_filter_sections,
    typed_filters_by_id,
    types_without_flat,
)

CONF_FREQUENCY_CONTROLS = "frequency_controls"
CONF_GAIN_CONTROLS = "gain_controls"
CONF_PRESET_FILTER_ID = "preset_filter_id"

AdjustableSetting = tas58xx_ns.enum("AdjustableSetting")
ControlKind = tas58xx_ns.enum("ControlKind")

# The settings a control can set, each with its control list, in AdjustableSetting order; then a preset
# filter's preset, its filter_type list's index
CONTROL_LISTS = {
    CONF_GAIN: CONF_GAIN_CONTROLS,
    CONF_FREQUENCY: CONF_FREQUENCY_CONTROLS,
    CONF_Q_FACTOR: "q_factor_controls",
    CONF_DISTANCE: "distance_controls",
    CONF_TARGET_FREQUENCY: "target_frequency_controls",
    CONF_TARGET_Q_FACTOR: "target_q_factor_controls",
    CONF_FILTER_TYPE: "filter_type_controls",
    CONF_ALIGNMENT: "alignment_controls",
    CONF_INVERT: "invert_controls",
    CONF_PRESET: "preset_controls",
}
# The platforms of the settings that are not numbers
CONTROL_DOMAINS = {
    CONF_FILTER_TYPE: ("select", "switch"),
    CONF_ALIGNMENT: ("select",),
    CONF_INVERT: ("switch",),
    CONF_PRESET: ("select",),
}


def millimetres(value: Any) -> float:
    """A distance in mm: a plain number is mm, a distance with its unit is converted"""
    try:
        return cv.float_(value)
    except cv.Invalid:
        return cv.distance(value) * 1000


@dataclass(frozen=True)
class NumberSetting:
    """A setting that a number changes; its range is that of its filter's types"""

    parse: Callable
    step: float  # where the YAML leaves it out
    field: str  # of a FilterChange
    unit: str = cv.UNDEFINED
    device_class: str = cv.UNDEFINED


# In AdjustableSetting order
NUMBER_SETTINGS = {
    CONF_GAIN: NumberSetting(cv.decibel, 0.5, "gain_db", UNIT_DECIBEL),
    CONF_FREQUENCY: NumberSetting(
        cv.frequency, 10.0, "frequency", UNIT_HERTZ, DEVICE_CLASS_FREQUENCY
    ),
    CONF_Q_FACTOR: NumberSetting(cv.float_, 0.01, "q_factor"),
    CONF_DISTANCE: NumberSetting(
        millimetres, 0.5, "distance_mm", UNIT_MILLIMETER, DEVICE_CLASS_DISTANCE
    ),
    CONF_TARGET_FREQUENCY: NumberSetting(
        cv.frequency, 1.0, "target_frequency", UNIT_HERTZ, DEVICE_CLASS_FREQUENCY
    ),
    CONF_TARGET_Q_FACTOR: NumberSetting(cv.float_, 0.01, "target_q_factor"),
}


def _filter_ids(filter_class: MockObj) -> Callable:
    """The filters a control sets: one id, or a list of ids"""
    return cv.All(cv.ensure_list(cv.use_id(filter_class)), cv.Length(min=1), each_once)


CONTROL_FILTER_IDS = _filter_ids(AdjustableFilter)
PRESET_FILTER_IDS = _filter_ids(PresetFilter)


def control_ids_key(setting: str) -> str:
    """The key a control names its filters with"""
    return (
        CONF_PRESET_FILTER_ID if setting == CONF_PRESET else CONF_ADJUSTABLE_FILTER_ID
    )


def control_items(dac_id: ID, setting: str) -> list[ConfigType]:
    """The items of a setting's control lists on the DAC's number, select or switch entries (final validation)"""
    return [
        item
        for domain in CONTROL_DOMAINS.get(setting, ("number",))
        for entry in fv.platform_entries(
            domain=domain, platform=DOMAIN, match={CONF_TAS58XX_ID: dac_id}
        )
        for item in entry.get(CONTROL_LISTS[setting], [])
    ]


def control_prefix(domain: str, setting: str, item: ConfigType) -> str:
    """A control as messages name it: domain, control list and name"""
    return (
        f"{domain}: {CONTROL_LISTS[setting]}: {item.get(CONF_NAME) or item[CONF_ID]}: "
    )


def _adjustable_entry(
    setting: str, filter_id: str, filters: dict, prefix: str, path: list
) -> ConfigType:
    """A filter whose setting a control can adjust: of a type that has it, with the setting in its controls:; a preset
    filter's is its preset"""
    entry = filters[filter_id][2]
    if is_preset(entry):
        if setting == CONF_PRESET:
            return entry
        raise cv.Invalid(
            f"{prefix}{filter_id} is a preset filter; only its preset changes, with {CONTROL_LISTS[CONF_PRESET]}",
            path,
        )
    types = types_without_flat(entry)
    takes = [
        name for name, kind in FILTER_TYPES.items() if setting in kind.control_keys
    ]
    if takes and not set(types) & set(takes):
        raise cv.Invalid(
            f"{prefix}{filter_id} is a {', '.join(types)}; {CONTROL_LISTS[setting]} take {', '.join(takes)}",
            path,
        )
    # An equalizer by bandwidth or an all pass by delay has no frequency to adjust
    set_by = [k for k in (CONF_BANDWIDTH, CONF_DELAY, CONF_DISTANCE) if k in entry]
    if setting == CONF_FREQUENCY and set_by:
        instead = CONF_Q_FACTOR if set_by[0] == CONF_BANDWIDTH else CONF_FREQUENCY
        raise cv.Invalid(
            f"{prefix}{filter_id} ({', '.join(types)}) is set by {set_by[0]}; {CONTROL_LISTS[setting]} take one set "
            f"by {instead}",
            path,
        )
    if setting not in entry.get(CONF_CONTROLS, {}):
        raise cv.Invalid(
            f"{prefix}{setting} is fixed on {filter_id}; move it into {CONF_CONTROLS}: to adjust it",
            path,
        )
    return entry


def setting_start(entry: ConfigType, setting: str) -> float | bool | list[str]:
    """Where a setting of an adjustable filter starts: a value, or for a select its list, which starts at the first"""
    return (
        preset_names(entry) if setting == CONF_PRESET else entry[CONF_CONTROLS][setting]
    )


def control_filters(
    domain: str, setting: str, dac_id: ID, item: ConfigType, path: list
) -> list[ConfigType]:
    """A control's filters (final validation): typed filters of its DAC that can adjust its setting, each with no other
    control of it; several have the same list, or start at the same value"""
    prefix = control_prefix(domain, setting, item)
    filters = typed_filters_by_id(fv.get_declaring_config(dac_id))
    ids_key = control_ids_key(setting)
    ids = [str(filter_id) for filter_id in item[ids_key]]
    entries = []
    for index, filter_id in enumerate(ids):
        id_path = [*path, ids_key, index]
        if filter_id not in filters:
            raise cv.Invalid(
                f"{prefix}{filter_id} is not a typed filter of {dac_id}", id_path
            )
        entry = _adjustable_entry(setting, filter_id, filters, prefix, id_path)
        first = next(
            other
            for other in control_items(dac_id, setting)
            if filter_id in map(str, other[ids_key])
        )
        if str(first[CONF_ID]) != str(item[CONF_ID]):
            raise cv.Invalid(
                f"{prefix}{filter_id} already has a {setting} control, {first.get(CONF_NAME) or first[CONF_ID]}",
                id_path,
            )
        entries.append(entry)
        start = setting_start(entries[0], setting)
        if setting_start(entry, setting) == start:
            continue
        if isinstance(start, list):
            raise cv.Invalid(
                f"{prefix}{ids[0]} and {filter_id} have different {setting} lists; one control sets both, so give "
                "them the same items in the same order",
                id_path,
            )
        raise cv.Invalid(
            f"{prefix}{ids[0]} and {filter_id} start at a different {setting}; one control sets both, so give them "
            "the same",
            id_path,
        )
    return entries


def setting_range(setting: str, types: Iterable[str]) -> tuple[float, float]:
    """A setting's widest range over filter types, in its control's unit (a distance in mm)"""
    if setting == CONF_GAIN:
        # Also where a type's own maximum is +18 dB: number warns that a gain above it is not applied
        return TYPED_GAIN_MIN_DB, TYPED_GAIN_MAX_DB
    ranges = [FILTER_TYPES[name].ranges for name in types]
    lows, highs = zip(*(r[setting] for r in ranges if setting in r), strict=True)
    unit = 1000 if setting == CONF_DISTANCE else 1
    return min(lows) * unit, max(highs) * unit


def control_defaults(setting: str, entries: list[ConfigType]) -> dict[str, float]:
    """A number's range and step when its YAML leaves them out: the widest range of its filter's types; of
    several filters, what every one takes"""
    lows, highs = zip(
        *(setting_range(setting, filter_types(entry)) for entry in entries), strict=True
    )
    return {
        CONF_MIN_VALUE: max(lows),
        CONF_MAX_VALUE: min(highs),
        CONF_STEP: NUMBER_SETTINGS[setting].step,
    }


def control_range(
    setting: str, entries: list[ConfigType], control: ConfigType
) -> dict[str, float]:
    """A number's range and step: as its YAML states them, else the defaults for its filters' types"""
    defaults = control_defaults(setting, entries)
    return {k: control.get(k, default) for k, default in defaults.items()}


# A setting at its default is left out of a restore key, so a later version can add one, with its default here, and keep
# the saved values
_DEFAULTS = {
    CONF_GAIN: 0.0,
    CONF_INVERT: False,
    CONF_IGNORE_EQ_PROTECTION_CHECKS: False,
}


def _stated(value: Any) -> Any:
    """A filter's settings as text, without the ones at their defaults"""
    if isinstance(value, dict):
        stated = ((k, v) for k, v in value.items() if v != _DEFAULTS.get(k))
        return sorted((k, _stated(v)) for k, v in stated)
    return [_stated(v) for v in value] if isinstance(value, list) else str(value)


def restore_key(
    filters: list[tuple[str, ConfigType]], setting: str, control: ConfigType
) -> int:
    """A control's restore key: a hash of its filters with their lists, ids and settings, the setting it changes and the
    range its YAML states; any change to them starts the control again"""
    limits = [control.get(k) for k in (CONF_MIN_VALUE, CONF_MAX_VALUE, CONF_STEP)]
    stated = [(key, _stated(entry)) for key, entry in filters]
    return fnv1a_32bit_hash(repr((stated, setting, limits)))


def item_filters(
    hub_conf: ConfigType, setting: str, item: ConfigType
) -> list[tuple[str, ConfigType]]:
    """The filters of a control, as (list, entry)"""
    filters = typed_filters_by_id(hub_conf)
    placed = [filters[str(i)] for i in item[control_ids_key(setting)]]
    return [(key, entry) for key, _, entry in placed]


async def add_filter_control(
    hub: MockObj,
    filters: list[tuple[str, ConfigType]],
    setting: str,
    item: ConfigType,
    control: MockObj,
    kind: MockObj,
) -> None:
    """The hub's record of a control: its filters, its setting and the key its value is saved under"""
    variables = [await cg.get_variable(i) for i in item[control_ids_key(setting)]]
    # A preset filter's presets are its filter_type list
    changed = CONF_FILTER_TYPE if setting == CONF_PRESET else setting
    cg.add(
        hub.add_filter_control(
            control,
            cg.ArrayInitializer(*variables),
            getattr(AdjustableSetting, f"ADJUSTABLE_{changed.upper()}"),
            kind,
            restore_key(filters, setting, item),
        )
    )


@dataclass
class Tas58xxData:
    """Each DAC's ranges by filter id and number setting, from final validation: for the order of its filters and what
    an action may set"""

    control_ranges: dict[str, dict[str, dict[str, tuple[float, float]]]] = field(
        default_factory=dict
    )
    control_counts: dict[str, int] = field(
        default_factory=dict
    )  # its controls, for their storage
    # The set_filter and set_coefficients actions, as (name, config), for final validation
    actions: list[tuple[str, ConfigType]] = field(default_factory=list)


get_data = core_data_accessor(DOMAIN, Tas58xxData)


def _check_pass_off(
    key: str, entry: ConfigType, frequencies: tuple[float, float], path: list
) -> None:
    """A filter_type list that starts with a pass type and lists flat is an error, unless the override lets it in
    while_eq_on or it is a high pass that never goes above 100 Hz; frequencies is its frequency's range"""
    names = filter_types(entry)
    if names[0] not in PASS_TYPES or FILTER_FLAT not in names:
        return
    if names[0] == "high_pass" and frequencies[1] <= SUBSONIC_MAX_HZ:
        return
    if key == CONF_WHILE_EQ_ON and entry[CONF_IGNORE_EQ_PROTECTION_CHECKS]:
        return
    raise cv.Invalid(
        f"{message_prefix(key, entry)}a high or low pass that starts on stays on; to make it optional, list "
        f"{FILTER_FLAT} first so it starts off",
        [*path, CONF_FILTER_TYPE],
    )


def check_controls(config: ConfigType) -> None:
    """Keeps the range of each number setting in a controls: block (its control's, or its types' as an action can set
    it), which orders the filters; checks the pass filter rule; counts the controls for their storage"""
    dac_id = config[CONF_ID]
    filters = typed_filters_by_id(config)
    items = {setting: control_items(dac_id, setting) for setting in CONTROL_LISTS}
    ranges = {}
    for setting in NUMBER_SETTINGS:
        entries = {
            filter_id: entry
            for filter_id, (_, _, entry) in filters.items()
            if setting in entry.get(CONF_CONTROLS, {})
        }
        limits = {
            i: setting_range(setting, filter_types(entry))
            for i, entry in entries.items()
        }
        for item in items[setting]:
            # The control's platform checks the other ids
            ids = [str(i) for i in item[CONF_ADJUSTABLE_FILTER_ID] if str(i) in entries]
            if ids:
                values = control_range(setting, [entries[i] for i in ids], item)
                limits |= dict.fromkeys(
                    ids, (values[CONF_MIN_VALUE], values[CONF_MAX_VALUE])
                )
        for filter_id, values in limits.items():
            ranges.setdefault(filter_id, {})[setting] = values
    for filter_id, (key, number, entry) in filters.items():
        if CONF_CONTROLS in entry:
            frequency = entry.get(CONF_FREQUENCY, 0.0)
            _check_pass_off(
                key,
                entry,
                ranges.get(filter_id, {}).get(CONF_FREQUENCY, (frequency, frequency)),
                [CONF_DSP_FILTERS, key, number - 1, CONF_CONTROLS],
            )
    data = get_data()
    data.control_ranges[str(dac_id)] = ranges
    data.control_counts[str(dac_id)] = sum(map(len, items.values()))


ACTION_SET_FILTER = "tas58xx.set_filter"
ACTION_SET_COEFFICIENTS = "tas58xx.set_coefficients"
# The keys of set_filter that take a lambda too: each one's FilterChange field and type, and its constant's validator
_ACTION_SETTINGS = {
    **{k: (kind.field, cg.float_, kind.parse) for k, kind in NUMBER_SETTINGS.items()},
    CONF_INVERT: ("invert", cg.bool_, cv.boolean),
}


def _keep_action(name: str) -> Callable[[ConfigType], ConfigType]:
    """Keeps an action for final validation, which checks it against its filter"""

    def validator(config: ConfigType) -> ConfigType:
        get_data().actions.append((name, config))
        return config

    return validator


SET_FILTER_SCHEMA = cv.All(
    cv.Schema(
        {
            cv.Required(CONF_ID): cv.use_id(AdjustableFilter),
            cv.Optional(CONF_FILTER_TYPE): cv.enum(FILTER_TYPE_ENUM, lower=True),
            cv.Optional(CONF_ALIGNMENT): cv.enum(ALIGNMENT_ENUM, lower=True),
            cv.Optional(CONF_PRESET): cv.string_strict,
            **{
                cv.Optional(key): cv.templatable(validator)
                for key, (_, _, validator) in _ACTION_SETTINGS.items()
            },
        }
    ),
    cv.has_at_least_one_key(
        CONF_FILTER_TYPE, CONF_ALIGNMENT, CONF_PRESET, *_ACTION_SETTINGS
    ),
    _keep_action(ACTION_SET_FILTER),
)


def _preset_index(config: ConfigType, name: str) -> str:
    entry = fv.get_declaring_config(config[CONF_ID], CORE.config)
    return str(preset_names(entry).index(name))


automation.register_apply_action(
    ACTION_SET_FILTER,
    SET_FILTER_SCHEMA,
    automation.ApplyField(CONF_FILTER_TYPE, "filter_type = {}", CppFilterType),
    automation.ApplyField(CONF_ALIGNMENT, "alignment = {}", CppAlignment),
    automation.ApplyField(CONF_PRESET, "preset = {}", cg.uint8, _preset_index),
    *(
        automation.ApplyField(key, f"{field_name} = {{}}", type_)
        for key, (field_name, type_, _) in _ACTION_SETTINGS.items()
    ),
    call="make_call",
)


def _biquads(key: str, validator: Callable) -> Callable:
    """Five values, or a list of five for each biquad of a filter that holds two"""
    five = five_values(key, validator)

    @schema_extractor("schema")
    def validate(value: Any) -> list[list]:
        if value is SCHEMA_EXTRACT:
            return five
        if isinstance(value, list) and value and isinstance(value[0], list):
            return cv.ensure_list(five)(value)
        return [five(value)]

    return validate


SET_COEFFICIENTS_SCHEMA = cv.All(
    cv.Schema(
        {
            cv.Required(CONF_ID): cv.use_id(AdjustableFilter),
            cv.Optional(CONF_COEFFICIENTS): cv.templatable(
                _biquads(CONF_COEFFICIENTS, COEFFICIENT_VALUE)
            ),
            cv.Optional(CONF_WORDS): cv.templatable(_biquads(CONF_WORDS, WORD_VALUE)),
        }
    ),
    cv.has_exactly_one_key(CONF_COEFFICIENTS, CONF_WORDS),
    _keep_action(ACTION_SET_COEFFICIENTS),
)


def _biquads_type(count: int, type_: SafeExpType) -> MockObj:
    """The C++ type of a filter's coefficients or words: an array of five, or of two of them"""
    array = cg.std_ns.class_("array")
    five = array.template(type_, len(BIQUAD_VALUE_NAMES))
    return five if count == 1 else array.template(five, count)


def _words_text(_: ConfigType, biquads: list[list[int]]) -> str:
    lists = [f"{{{', '.join(f'0x{word:08X}' for word in words)}}}" for words in biquads]
    values = lists[0] if len(lists) == 1 else f"{{{{{', '.join(lists)}}}}}"
    return f"{_biquads_type(len(lists), cg.uint32)}{values}"


# By the number of biquads the filter holds
_SET_COEFFICIENTS_BUILDERS = {
    count: automation.apply_action_builder(
        ACTION_SET_COEFFICIENTS,
        SET_COEFFICIENTS_SCHEMA,
        automation.ApplyField(
            CONF_COEFFICIENTS, "set_coefficients", _biquads_type(count, cg.float_)
        ),
        automation.ApplyField(
            CONF_WORDS, "set_words", _biquads_type(count, cg.uint32), _words_text
        ),
    )
    for count in (1, 2)
}


@automation.register_action(
    ACTION_SET_COEFFICIENTS,
    automation.ApplyAction,
    SET_COEFFICIENTS_SCHEMA,
    synchronous=True,
)
async def set_coefficients_to_code(
    config: ConfigType,
    action_id: ID,
    template_arg: cg.TemplateArguments,
    args: TemplateArgsType,
) -> MockObj:
    """Constant coefficients are packed here, as a raw biquad's, so they keep every digit"""
    entry = fv.get_declaring_config(config[CONF_ID], CORE.config)
    if isinstance(biquads := config.get(CONF_COEFFICIENTS), list):
        words = [raw_biquad_words({CONF_COEFFICIENTS: values}) for values in biquads]
        config = {CONF_ID: config[CONF_ID], CONF_WORDS: words}
    builder = _SET_COEFFICIENTS_BUILDERS[len(typed_filter_sections(entry))]
    return await builder(config, action_id, template_arg, args)
