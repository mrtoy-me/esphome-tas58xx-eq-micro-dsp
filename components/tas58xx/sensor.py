import esphome.codegen as cg
from esphome.components import sensor
import esphome.config_validation as cv
from esphome.const import (
    ENTITY_CATEGORY_DIAGNOSTIC,
    STATE_CLASS_MEASUREMENT,
    UNIT_DECIBEL,
)
import esphome.final_validate as fv
from esphome.types import ConfigType

from . import DOMAIN
from .audio_dac import TAS58xx, check_channel_keys
from .filter_schema import (
    CONF_CONTROLS,
    CONF_PRESETS,
    CONF_TAS58XX_ID,
    is_adjustable,
    typed_filters_by_id,
)

CONF_LEFT_PEAK_GAIN = "left_peak_gain"
CONF_RIGHT_PEAK_GAIN = "right_peak_gain"
PEAK_GAIN_SENSORS = (CONF_LEFT_PEAK_GAIN, CONF_RIGHT_PEAK_GAIN)

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(CONF_TAS58XX_ID): cv.use_id(TAS58xx),
        **cv.indexed_keys(
            PEAK_GAIN_SENSORS,
            sensor.sensor_schema(
                unit_of_measurement=UNIT_DECIBEL,
                accuracy_decimals=1,
                state_class=STATE_CLASS_MEASUREMENT,
                entity_category=ENTITY_CATEGORY_DIAGNOSTIC,
            ),
        ),
    }
)


def _final_validate(config: ConfigType) -> None:
    """The peak gain is searched for the adjustable filters' +24 dB check, so the sensors need one"""
    hub_conf = fv.get_declaring_config(config[CONF_TAS58XX_ID])
    configured = [key for key in PEAK_GAIN_SENSORS if key in config]
    if configured and not any(
        is_adjustable(entry) for _, _, entry in typed_filters_by_id(hub_conf).values()
    ):
        raise cv.Invalid(
            f"{configured[0]} needs an adjustable filter on the tas58xx (a filter with {CONF_CONTROLS}: or "
            f"{CONF_PRESETS}:)",
            [configured[0]],
        )
    check_channel_keys(config, (CONF_RIGHT_PEAK_GAIN,))


# audio_dac keeps one pointer to each sensor, so a second entry could replace the first's
FINAL_VALIDATE_SCHEMA = cv.All(
    fv.unique_platform_key(
        domain=sensor.DOMAIN,
        platform=DOMAIN,
        keys=(CONF_TAS58XX_ID,),
        message="Only one tas58xx sensor entry is allowed per audio_dac ('{tas58xx_id}')",
    ),
    _final_validate,
)


async def to_code(config: ConfigType) -> None:
    hub = await cg.get_variable(config[CONF_TAS58XX_ID])
    await sensor.sub_sensors(config, hub=hub).each(*PEAK_GAIN_SENSORS)
