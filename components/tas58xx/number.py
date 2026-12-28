from collections.abc import Callable
import functools
import logging

import esphome.codegen as cg
from esphome.components import number
import esphome.config_validation as cv
from esphome.const import (
    CONF_DEVICE_CLASS,
    CONF_DISTANCE,
    CONF_FREQUENCY,
    CONF_GAIN,
    CONF_ID,
    CONF_MAX_VALUE,
    CONF_MIN_VALUE,
    CONF_STEP,
    CONF_UNIT_OF_MEASUREMENT,
    ENTITY_CATEGORY_CONFIG,
    UNIT_DECIBEL,
)
from esphome.core import CORE
import esphome.final_validate as fv
from esphome.types import ConfigType

from . import DOMAIN
from .audio_dac import TAS58xx, check_channel_keys, eq_peak_gains_db
from .controls import (
    CONTROL_FILTER_IDS,
    CONTROL_LISTS,
    NUMBER_SETTINGS,
    ControlKind,
    add_filter_control,
    control_filters,
    control_prefix,
    control_range,
    item_filters,
    setting_range,
)
from .filter_schema import (
    BANDWIDTH_LIMIT_HZ,
    CONF_ADJUSTABLE_FILTER_ID,
    CONF_CONTROLS,
    CONF_Q_FACTOR,
    CONF_TAS58XX_ID,
    FILTER_TYPES,
    HIGH_BOOST_MAX_DB,
    dsp_filter_lists,
    is_adjustable,
    types_without_flat,
)

_LOGGER = logging.getLogger(__name__)

# Per channel, left then right
CHANNEL_VOLUMES = ("left_channel_volume", "right_channel_volume")


def _with_unit(value: float, setting: str) -> str:
    unit = NUMBER_SETTINGS[setting].unit
    return f"{value:g}" if unit is cv.UNDEFINED else f"{value:g} {unit}"


def _tas58xx_sets(value: ConfigType) -> ConfigType:
    """The unit and device class are tas58xx's"""
    for key in (CONF_UNIT_OF_MEASUREMENT, CONF_DEVICE_CLASS):
        if isinstance(value, dict) and key in value:
            raise cv.Invalid(f"{key} is set by tas58xx", [key])
    return value


def _control_schema(setting: str) -> Callable:
    """A control list's items: the number options, its filters, and a range and step in the setting's unit; a range
    left out is its filters' types', so it is checked in final validation"""
    kind = NUMBER_SETTINGS[setting]
    # The widest of any type: audio_dac may work out levels over the range before _final_validate checks it
    value = cv.All(kind.parse, cv.float_range(*setting_range(setting, FILTER_TYPES)))
    return cv.All(
        _tas58xx_sets,
        number.number_schema(
            number.ApplyNumber,
            unit_of_measurement=kind.unit,
            device_class=kind.device_class,
        ).extend(
            {
                cv.Required(CONF_ADJUSTABLE_FILTER_ID): CONTROL_FILTER_IDS,
                cv.Optional(CONF_MIN_VALUE): value,
                cv.Optional(CONF_MAX_VALUE): value,
                cv.Optional(CONF_STEP): cv.All(
                    kind.parse, cv.float_range(min=0.0, min_included=False)
                ),
            }
        ),
    )


CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(CONF_TAS58XX_ID): cv.use_id(TAS58xx),
        **cv.indexed_keys(
            CHANNEL_VOLUMES,
            number.number_schema(
                number.ApplyNumber,
                unit_of_measurement=UNIT_DECIBEL,
                entity_category=ENTITY_CATEGORY_CONFIG,
                icon="mdi:volume-source",
            ),
        ),
        **{
            cv.Optional(CONTROL_LISTS[setting]): cv.ensure_list(
                _control_schema(setting)
            )
            for setting in NUMBER_SETTINGS
        },
    }
)


def _check_type_range(
    setting: str, item: ConfigType, entry: ConfigType, prefix: str, path: list
) -> None:
    """A control's stated range is within the widest of its filter's types"""
    types = types_without_flat(entry)
    low, high = setting_range(setting, types)
    for key in (CONF_MIN_VALUE, CONF_MAX_VALUE):
        if key in item and not low <= item[key] <= high:
            raise cv.Invalid(
                f"{prefix}{key} {item[key]:g} is outside {low:g} to {_with_unit(high, setting)}, the {setting} range of "
                f"{', '.join(types)}",
                [*path, key],
            )


def _check_filter(
    setting: str, ranges: dict, entry: ConfigType, prefix: str, path: list
) -> None:
    """A filter starts within its control's range, and its bandwidth stays below 44.1 kHz; ranges holds the ranges of
    the filter's number controls by setting"""
    types = types_without_flat(entry)
    limits = ranges[setting]
    low, high = limits[CONF_MIN_VALUE], limits[CONF_MAX_VALUE]
    start = entry[CONF_CONTROLS][setting]
    if setting == CONF_DISTANCE:
        start *= 1000  # the entry's distance is in metres
    if not low <= start <= high:
        raise cv.Invalid(
            f"{prefix}{entry[CONF_ID]} starts at {setting} {_with_unit(start, setting)}, outside {CONF_MIN_VALUE} "
            f"{low:g} to {CONF_MAX_VALUE} {_with_unit(high, setting)}",
            [*path, CONF_ADJUSTABLE_FILTER_ID],
        )
    if setting in (CONF_FREQUENCY, CONF_Q_FACTOR) and any(
        FILTER_TYPES[name].limit_bandwidth for name in types
    ):
        # A notch or 2nd order all pass is widest at its highest frequency and lowest Q
        frequency = ranges.get(CONF_FREQUENCY, {}).get(
            CONF_MAX_VALUE, entry[CONF_FREQUENCY]
        )
        q = ranges.get(CONF_Q_FACTOR, {}).get(CONF_MIN_VALUE, entry[CONF_Q_FACTOR])
        if (bandwidth := frequency / q) >= BANDWIDTH_LIMIT_HZ:
            raise cv.Invalid(
                f"{prefix}bandwidth at {frequency:g} Hz and {CONF_Q_FACTOR} {q:g} would be {bandwidth:g} Hz; it must be "
                f"below 44.1 kHz: raise {CONF_Q_FACTOR} or lower {CONF_FREQUENCY}",
                path,
            )
    if setting == CONF_GAIN and (
        boost := [n for n in types if FILTER_TYPES[n].ranges[setting][1] < high]
    ):
        _LOGGER.warning(
            "%s%s is a %s: values above +%.0f dB will not be applied",
            prefix,
            entry[CONF_ID],
            ", ".join(boost),
            HIGH_BOOST_MAX_DB,
        )


def _final_validate(config: ConfigType) -> None:
    """Each control's filters have the setting in their controls: and no other control of it, and its range fits each
    filter: min_value below max_value, step at most the range"""
    check_channel_keys(config, CHANNEL_VOLUMES[1:])
    dac_id = config[CONF_TAS58XX_ID]
    checked = []
    # Each filter's ranges by setting, for its bandwidth
    ranges = {}
    for setting in NUMBER_SETTINGS:
        list_key = CONTROL_LISTS[setting]
        for index, item in enumerate(config.get(list_key, [])):
            path = [list_key, index]
            entries = control_filters("number", setting, dac_id, item, path)
            limits = control_range(setting, entries, item)
            checked.append((setting, item, entries, limits, path))
            for entry in entries:
                ranges.setdefault(str(entry[CONF_ID]), {})[setting] = limits
    for setting, item, entries, limits, path in checked:
        prefix = control_prefix("number", setting, item)
        for entry in entries:
            _check_type_range(setting, item, entry, prefix, path)
        low, high = limits[CONF_MIN_VALUE], limits[CONF_MAX_VALUE]
        if low >= high:
            raise cv.Invalid(
                f"{prefix}{CONF_MIN_VALUE} {_with_unit(low, setting)} must be below {CONF_MAX_VALUE} "
                f"{_with_unit(high, setting)}",
                [*path, CONF_MIN_VALUE],
            )
        if limits[CONF_STEP] > high - low:
            raise cv.Invalid(
                f"{prefix}{CONF_STEP} {_with_unit(limits[CONF_STEP], setting)} must be at most the range, "
                f"{_with_unit(high - low, setting)}",
                [*path, CONF_STEP],
            )
        for entry in entries:
            _check_filter(setting, ranges[str(entry[CONF_ID])], entry, prefix, path)


# audio_dac finds a filter's controls in one number entry
FINAL_VALIDATE_SCHEMA = cv.All(
    fv.unique_platform_key(
        domain=number.DOMAIN,
        platform=DOMAIN,
        keys=(CONF_TAS58XX_ID,),
        message="Only one tas58xx number entry is allowed per audio_dac ('{tas58xx_id}')",
    ),
    _final_validate,
)


async def to_code(config: ConfigType) -> None:
    hub = await cg.get_variable(config[CONF_TAS58XX_ID])
    hub_conf = fv.get_declaring_config(config[CONF_TAS58XX_ID], CORE.config)
    numbers = number.sub_numbers(config, parent=hub)
    if any(key in config for key in CHANNEL_VOLUMES):
        cg.add_define("USE_TAS58XX_CHANNEL_VOLUME")
        entries = [
            entry
            for entries in dsp_filter_lists(hub_conf).values()
            for entry in entries
        ]
        # With the volume at most +24 dB; the device searches the peak gain of filters that change
        if entries and not any(map(is_adjustable, entries)):
            cg.add(hub.set_eq_peak_gains(*eq_peak_gains_db(hub_conf)))
    for channel, key in enumerate(CHANNEL_VOLUMES):
        # The hub publishes the volume in use, also when it does not apply one
        await numbers(
            key,
            functools.partial(hub.set_channel_volume_number, channel),
            min_value=-24.0,
            max_value=24.0,
            step=1.0,
            apply=f"set_channel_volume({channel}, value)",
        )
    for setting in NUMBER_SETTINGS:
        for item in config.get(CONTROL_LISTS[setting], []):
            filters = item_filters(hub_conf, setting, item)
            limits = control_range(setting, [entry for _, entry in filters], item)
            # The hub finds the filters and the setting by the control, so every control shares one control function;
            # it publishes the value in use, also when it does not apply one
            control = await numbers.create(
                item,
                None,
                min_value=limits[CONF_MIN_VALUE],
                max_value=limits[CONF_MAX_VALUE],
                step=limits[CONF_STEP],
                apply="set_filter_value(entity, value)",
            )
            await add_filter_control(
                hub, filters, setting, item, control, ControlKind.CONTROL_NUMBER
            )
