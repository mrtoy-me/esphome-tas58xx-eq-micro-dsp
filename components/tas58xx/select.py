import esphome.codegen as cg
from esphome.components import select
import esphome.config_validation as cv
from esphome.const import CONF_ID, CONF_PRESET, ENTITY_CATEGORY_CONFIG
from esphome.core import CORE
import esphome.final_validate as fv
from esphome.types import ConfigType

from . import DOMAIN
from .audio_dac import CONF_DAC_MODE, CONF_MIXER_MODE, MIXER_MODES, TAS58xx
from .controls import (
    CONTROL_FILTER_IDS,
    CONTROL_LISTS,
    PRESET_FILTER_IDS,
    ControlKind,
    add_filter_control,
    control_filters,
    control_ids_key,
    control_prefix,
    item_filters,
)
from .filter_schema import (
    CONF_ALIGNMENT,
    CONF_FILTER_TYPE,
    CONF_TAS58XX_ID,
    FILTER_FLAT,
    filter_alignments,
    filter_types,
    preset_names,
)

ICON_SPEAKER_MULTIPLE = "mdi:speaker-multiple"

# Option text of each mixer mode, in MixerMode order
MIXER_MODE_OPTIONS = {
    "stereo": "Stereo",
    "stereo_inverse": "Stereo inverse",
    "mono": "Mono",
    "left": "Left",
    "right": "Right",
}
# PBTL drives single speaker, so stereo modes are not offered
PBTL_MIXER_MODES = ("mono", "left", "right")
# Option text of each filter type and alignment; flat is the Off option
FILTER_TYPE_OPTIONS = {
    "equalizer": "Equalizer",
    "peaking": "Peaking",
    "low_shelf": "Low shelf",
    "high_shelf": "High shelf",
    "bass_shelf": "Bass shelf",
    "treble_shelf": "Treble shelf",
    "low_pass": "Low pass",
    "high_pass": "High pass",
    "notch": "Notch",
    "band_pass": "Band pass",
    "all_pass_first_order": "All pass 1st order",
    "all_pass_second_order": "All pass 2nd order",
    "gain": "Gain",
    "linkwitz_transform": "Linkwitz transform",
    FILTER_FLAT: "Off",
}
ALIGNMENT_OPTIONS = {
    "butterworth_1": "Butterworth 1st order",
    "butterworth_2": "Butterworth 2nd order",
    "linkwitz_riley_2": "Linkwitz-Riley 2nd order",
    "bessel_2": "Bessel 2nd order",
    "chebyshev_2": "Chebyshev 2nd order",
    "butterworth_4": "Butterworth 4th order",
    "linkwitz_riley_4": "Linkwitz-Riley 4th order",
}
# The settings a select chooses from a list of, each with its option texts for a filter
SELECT_SETTINGS = {
    CONF_FILTER_TYPE: lambda entry: [
        FILTER_TYPE_OPTIONS[name] for name in filter_types(entry)
    ],
    CONF_ALIGNMENT: lambda entry: [
        ALIGNMENT_OPTIONS[name] for name in filter_alignments(entry)
    ],
    CONF_PRESET: preset_names,
}

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(CONF_TAS58XX_ID): cv.use_id(TAS58xx),
        cv.Optional(CONF_MIXER_MODE): select.select_schema(
            select.ApplySelect,
            entity_category=ENTITY_CATEGORY_CONFIG,
            icon=ICON_SPEAKER_MULTIPLE,
        ),
        **{
            cv.Optional(CONTROL_LISTS[setting]): cv.ensure_list(
                select.select_schema(select.ApplySelect).extend(
                    {
                        cv.Required(control_ids_key(setting)): PRESET_FILTER_IDS
                        if setting == CONF_PRESET
                        else CONTROL_FILTER_IDS
                    }
                )
            )
            for setting in SELECT_SETTINGS
        },
    }
)


def _final_validate(config: ConfigType) -> ConfigType:
    """Each control's filters have the list in their controls:, or presets:, of two items or more"""
    dac_id = config[CONF_TAS58XX_ID]
    for setting, options in SELECT_SETTINGS.items():
        for index, item in enumerate(config.get(CONTROL_LISTS[setting], [])):
            path = [CONTROL_LISTS[setting], index]
            entries = control_filters("select", setting, dac_id, item, path)
            if len(options(entries[0])) < 2:
                raise cv.Invalid(
                    f"{control_prefix('select', setting, item)}{entries[0][CONF_ID]} lists one {setting}: nothing to "
                    "choose",
                    [*path, control_ids_key(setting)],
                )
    return config


# audio_dac keeps one pointer to its select, so a second select would replace the first
FINAL_VALIDATE_SCHEMA = cv.All(
    fv.unique_platform_key(
        domain=select.DOMAIN,
        platform=DOMAIN,
        keys=(CONF_TAS58XX_ID,),
        message="Only one tas58xx select entry is allowed per audio_dac ('{tas58xx_id}')",
    ),
    _final_validate,
)


async def to_code(config: ConfigType) -> None:
    hub = await cg.get_variable(config[CONF_TAS58XX_ID])
    hub_conf = fv.get_declaring_config(config[CONF_TAS58XX_ID], CORE.config)
    modes = (
        PBTL_MIXER_MODES
        if hub_conf[CONF_DAC_MODE] == "pbtl"
        else tuple(MIXER_MODE_OPTIONS)
    )
    selects = select.sub_selects(config, parent=hub)
    # Options run from first mode of dac_mode to MIXER_MODE_RIGHT, so index is an offset from it
    await selects(
        CONF_MIXER_MODE,
        options=[MIXER_MODE_OPTIONS[mode] for mode in modes],
        apply=f"apply_mixer_mode(static_cast<tas58xx::MixerMode>({MIXER_MODES[modes[0]]} + index))",
    )
    for setting, options in SELECT_SETTINGS.items():
        for item in config.get(CONTROL_LISTS[setting], []):
            filters = item_filters(hub_conf, setting, item)
            # The hub publishes the option in use, also when it does not apply one
            control = await selects.create(
                item,
                None,
                options=options(filters[0][1]),
                apply="set_filter_option(entity, index)",
            )
            await add_filter_control(
                hub, filters, setting, item, control, ControlKind.CONTROL_SELECT
            )
