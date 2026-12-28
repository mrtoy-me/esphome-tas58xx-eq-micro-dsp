import functools
import logging

import esphome.codegen as cg
from esphome.components import switch
import esphome.config_validation as cv
from esphome.const import (
    CONF_ID,
    CONF_INITIAL_STATE,
    CONF_INVERT,
    CONF_RESTORE_MODE,
    CONF_RESTORE_STATE,
    ENTITY_CATEGORY_CONFIG,
)
from esphome.core import CORE
import esphome.final_validate as fv
from esphome.types import ConfigType

from .audio_dac import CONF_EQ_MODE, TAS58xx, check_channel_keys, switch_count
from .controls import (
    CONTROL_FILTER_IDS,
    CONTROL_LISTS,
    ControlKind,
    add_filter_control,
    control_filters,
    control_prefix,
    item_filters,
)
from .filter_schema import (
    CONF_ADJUSTABLE_FILTER_ID,
    CONF_CONTROLS,
    CONF_DSP_FILTERS,
    CONF_FILTER_TYPE,
    CONF_TAS58XX_ID,
    CONF_WHILE_EQ_ON,
    FILTER_FLAT,
    dsp_filter_lists,
)

_LOGGER = logging.getLogger(__name__)

CONF_ACTIVATE = "activate"
# Per channel, left then right
CHANNEL_SILENCES = ("left_channel_silence", "right_channel_silence")
# The settings a switch turns on and off: polarity, and a filter_type list of a type and flat
SWITCH_SETTINGS = (CONF_INVERT, CONF_FILTER_TYPE)


def _state_switch_schema(
    message: str, entity_category: str = ENTITY_CATEGORY_CONFIG
) -> cv.Schema:
    """A switch whose state tas58xx sets at boot, so the restore options are rejected."""
    return switch.switch_schema(
        switch.ApplySwitch,
        default_restore_mode="DISABLED",
        entity_category=entity_category,
    ).extend(
        cv.indexed_keys(
            (CONF_RESTORE_MODE, CONF_RESTORE_STATE, CONF_INITIAL_STATE),
            cv.invalid(message),
        )
    )


CONFIG_SCHEMA = {
    cv.GenerateID(CONF_ID): cv.declare_id(cg.EntityBase),
    cv.GenerateID(CONF_TAS58XX_ID): cv.use_id(TAS58xx),
    # On activates the amplifier (play), off puts it into deep sleep
    cv.Optional(CONF_ACTIVATE): _state_switch_schema(
        "Not supported: the activate switch shows the amplifier's state, which is ON after every boot"
    ),
    # On runs the EQ; off turns off the while_eq_on filters
    cv.Optional(CONF_EQ_MODE): _state_switch_schema(
        "Not supported: the EQ switch is ON after every boot"
    ),
    # On silences a channel after the EQ; its volume is kept
    **cv.indexed_keys(
        CHANNEL_SILENCES,
        switch.switch_schema(
            switch.ApplySwitch,
            default_restore_mode="ALWAYS_OFF",
            entity_category=ENTITY_CATEGORY_CONFIG,
            icon="mdi:volume-off",
        ),
    ),
    # A filter's control: it restores its state, or starts from its filter's YAML
    **{
        cv.Optional(CONTROL_LISTS[setting]): cv.ensure_list(
            _state_switch_schema(
                "Not supported: tas58xx restores a control's state, or starts it from its filter's YAML",
                cv.UNDEFINED,
            ).extend({cv.Required(CONF_ADJUSTABLE_FILTER_ID): CONTROL_FILTER_IDS})
        )
        for setting in SWITCH_SETTINGS
    },
}


def _check_filter_controls(config: ConfigType) -> None:
    """Each control's filters have the setting in their controls:, for a filter_type switch a list of a type and
    flat"""
    dac_id = config[CONF_TAS58XX_ID]
    for setting in SWITCH_SETTINGS:
        for index, item in enumerate(config.get(CONTROL_LISTS[setting], [])):
            path = [CONTROL_LISTS[setting], index]
            entries = control_filters("switch", setting, dac_id, item, path)
            if setting != CONF_FILTER_TYPE:
                continue
            names = entries[0][CONF_CONTROLS][setting]
            if len(names) != 2 or names.count(FILTER_FLAT) != 1:
                raise cv.Invalid(
                    f"{control_prefix('switch', setting, item)}a {CONF_FILTER_TYPE} switch needs two items, one of "
                    f"them {FILTER_FLAT}; use a select",
                    [*path, CONF_ADJUSTABLE_FILTER_ID],
                )


def _final_validate(config: ConfigType) -> None:
    _check_filter_controls(config)
    check_channel_keys(config, CHANNEL_SILENCES[1:])
    dac_id = config[CONF_TAS58XX_ID]
    # The amplifier keeps one switch of each, so a second one would not show its state
    for key in (CONF_EQ_MODE, *CHANNEL_SILENCES):
        if key in config and switch_count(dac_id, key) > 1:
            raise cv.Invalid(
                f"Only one tas58xx '{key}' switch is allowed per audio_dac ('{dac_id}')",
                [key],
            )
    if CONF_EQ_MODE not in config:
        return
    dac = fv.get_declaring_config(dac_id)
    lists = dsp_filter_lists(dac)
    if not any(lists.values()):
        raise cv.Invalid(
            f"'{CONF_EQ_MODE}' needs DSP filters on the tas58xx ({CONF_DSP_FILTERS})",
            [CONF_EQ_MODE],
        )
    if not lists[CONF_WHILE_EQ_ON]:
        _LOGGER.warning(
            "%s: %s has no filters defined, so %s has no filters to change",
            dac[CONF_ID],
            CONF_WHILE_EQ_ON,
            CONF_EQ_MODE,
        )


FINAL_VALIDATE_SCHEMA = _final_validate


async def to_code(config: ConfigType) -> None:
    hub = await cg.get_variable(config[CONF_TAS58XX_ID])
    switches = switch.sub_switches(config, parent=hub)
    # The amplifier publishes the state (see TAS58xx::publish_active_()), so the switch does not publish it
    await switches(CONF_ACTIVATE, apply="set_active(state)")
    if CONF_EQ_MODE in config:
        cg.add_define("USE_TAS58XX_EQ_MODE")
        cg.add_define("USE_TAS58XX_EQ_HOLD")
        # Published only once the mute write succeeded; otherwise the switch springs back
        await switches(CONF_EQ_MODE, apply="set_eq_mode(state)", publish="on_success")
    if any(key in config for key in CHANNEL_SILENCES):
        cg.add_define("USE_TAS58XX_CHANNEL_VOLUME")
    for channel, key in enumerate(CHANNEL_SILENCES):
        # Published by the amplifier, as activate; at boot it takes the state of the restore mode
        await switches(
            key,
            functools.partial(hub.set_channel_silence_switch, channel),
            apply=f"set_channel_silence({channel}, state)",
        )
    hub_conf = fv.get_declaring_config(config[CONF_TAS58XX_ID], CORE.config)
    for setting in SWITCH_SETTINGS:
        for item in config.get(CONTROL_LISTS[setting], []):
            # The hub publishes the state in use, also when it does not apply one
            control = await switches.create(
                item,
                None,
                apply="set_filter_state(entity, state)",
            )
            filters = item_filters(hub_conf, setting, item)
            await add_filter_control(
                hub, filters, setting, item, control, ControlKind.CONTROL_SWITCH
            )
