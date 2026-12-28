#include "tas58xx.h"

#include <algorithm>
#include <cmath>

#include "esphome/core/application.h"
#include "esphome/core/hal.h"
#include "esphome/core/helpers.h"
#include "esphome/core/log.h"

namespace esphome::tas58xx {

ESPHOME_LOG_TAG(TAG, "tas58xx");

static constexpr uint8_t TAS58XX_PAGE_SELECT = 0x00;  // Page Select, in every book
static constexpr uint8_t TAS58XX_BOOK_SELECT = 0x7F;  // Book Select, on page 0 of every book
static constexpr uint8_t TAS58XX_BOOK_CONTROL = 0x00;
static constexpr uint8_t TAS58XX_PAGE_0 = 0x00;

/* BOOK 0x00, PAGE 0x00 */
static constexpr uint8_t TAS58XX_RESET_CTRL = 0x01;
static constexpr uint8_t TAS58XX_RESET_CTRL_ALL = 0x11;  // Reset DSP/control port and registers
static constexpr uint8_t TAS58XX_DEVICE_CTRL_1 = 0x02;
static constexpr uint8_t TAS58XX_DEVICE_CTRL_1_PBTL = (1 << 2);
static constexpr uint8_t TAS58XX_DEVICE_CTRL_1_1SPW = 0x01;  // DAMP_MOD = 01
static constexpr uint8_t TAS58XX_DEVICE_CTRL_2 = 0x03;
static constexpr uint8_t TAS58XX_DEVICE_CTRL_2_MUTE = (1 << 3);
static constexpr uint8_t TAS58XX_CTRL_STATE_MASK = 0x03;  // DEVICE_CTRL_2 and POWER_STATE
static constexpr uint8_t TAS58XX_CTRL_STATE_DEEP_SLEEP = 0x00;
static constexpr uint8_t TAS58XX_CTRL_STATE_SLEEP = 0x01;
static constexpr uint8_t TAS58XX_CTRL_STATE_HIZ = 0x02;
static constexpr uint8_t TAS58XX_CTRL_STATE_PLAY = 0x03;
static constexpr uint8_t TAS58XX_CTRL_STATE_UNKNOWN = 0xFF;  // Not a device value, forces the next update to act
static constexpr uint8_t TAS58XX_DIG_VOL = 0x4C;  // 0x00 = +24 dB to 0xFE = -103 dB in 0.5 dB steps, 0xFF = mute
static constexpr uint8_t TAS58XX_DIG_VOL_0DB = 0x30;
static constexpr uint8_t TAS58XX_DIG_VOL_MINUS_103DB = 0xFE;
static constexpr uint8_t TAS58XX_AGAIN = 0x54;  // 0x00 = 0 dB to 0x1F = -15.5 dB in 0.5 dB steps
static constexpr uint8_t TAS58XX_AGAIN_MINUS_15_5DB = 0x1F;
static constexpr uint8_t TAS58XX_BQ_WR_CTRL1 = 0x5C;
static constexpr uint8_t TAS58XX_BQ_WR_FIRST_COEF = 0x01;  // The next coefficient is the first of a biquad
static constexpr uint8_t TAS58XX_GPIO_CTRL = 0x60;         // ADR_PIN_CTRL on TAS5805M: output enable, bit n for pin n
static constexpr uint8_t TAS58XX_GPIO0_SEL = 0x61;         // ADR_PIN_CONFIG on TAS5805M: pin n is selected at 0x61 + n
static constexpr uint8_t TAS58XX_GPIO_SEL_FAULTZ = 0x0B;   // pin function: FAULTZ output
static constexpr uint8_t TAS58XX_FS_MON = 0x37;            // bits 3-0: detected input rate code
static constexpr uint8_t TAS58XX_FS_MON_CODE_MASK = 0x0F;
static constexpr uint8_t TAS58XX_POWER_STATE = 0x68;
static constexpr uint8_t TAS58XX_CHAN_FAULT = 0x70;  // GLOBAL_FAULT1, GLOBAL_FAULT2 and OT_WARNING follow
static constexpr uint8_t TAS58XX_FAULT_REGISTER_COUNT = 4;
static constexpr uint8_t TAS58XX_GLOBAL_FAULT1 = 0x71;
static constexpr uint8_t TAS58XX_BQ_WR_ERROR = 0x40;  // GLOBAL_FAULT1: the last biquad write failed
static constexpr uint8_t TAS58XX_FAULT_CLEAR = 0x78;
static constexpr uint8_t TAS58XX_FAULT_CLEAR_ANALOG = 0x80;

/* Input mixer, four 9.23 fixed point big endian coefficients at a location that differs per model */
static constexpr uint8_t TAS58XX_MIXER_COEFFICIENT_SIZE = 4;
// Only the second byte differs between mute, -6 dB and 0 dB
static constexpr uint8_t TAS58XX_MIXER_MUTE = 0x00;
static constexpr uint8_t TAS58XX_MIXER_MINUS_6DB = 0x40;
static constexpr uint8_t TAS58XX_MIXER_0DB = 0x80;

/* DSP memory pages hold data registers 0x08 to 0x7F; a write past 0x7F continues on the next page */
static constexpr uint8_t TAS58XX_DSP_FIRST_REGISTER = 0x08;
static constexpr uint8_t TAS58XX_DSP_PAGE_END = 0x80;
static constexpr uint8_t TAS58XX_UNKNOWN_BOOK_PAGE = 0xFF;

#if defined(USE_TAS58XX_ADJUSTABLE_FILTERS) || defined(USE_TAS58XX_CHANNEL_VOLUME)
static constexpr float PEAK_LIMIT_DB = 24.0f;  // the DSP's headroom, as in filter_math.py
#endif
#ifdef USE_TAS58XX_CHANNEL_VOLUME
static constexpr float CHANNEL_VOLUME_0DB = 1 << 23;  // a channel volume of 1.0 as 9.23 fixed point
#endif

#ifdef USE_TAS58XX_DSP_FILTERS
static constexpr uint8_t TAS58XX_DSP_PAGE_BYTES = TAS58XX_DSP_PAGE_END - TAS58XX_DSP_FIRST_REGISTER;
/* EQ biquads: book 0xAA, b0 b1 b2 a1 a2 as 5.27 fixed point big endian words */
static constexpr uint8_t TAS58XX_EQ_BOOK = 0xAA;
static constexpr uint8_t TAS58XX_BIQUAD_BYTES = 20;
static constexpr uint8_t TAS58XX_BIQUADS_PER_WRITE = 5;  // 100 bytes keep a loop() call short on a slow I2C bus
// The DSP runs at 88.2 kHz with input at a multiple of 11025 Hz, else at 96 kHz (TI process flows SLOA263A, SLAA786A)
static constexpr uint32_t TAS58XX_RATE_FAMILY_44K = 11025;
static constexpr uint32_t TAS58XX_DSP_RATE_88K = 88200;
static constexpr uint32_t TAS58XX_DSP_RATE_96K = 96000;
#ifdef USE_TAS58XX_EQ_HOLD
// What the TI tuning software writes for All Pass
static constexpr std::array<uint32_t, 5> FLAT_BIQUAD{0x08000000, 0, 0, 0, 0};
// Mute ramp from full volume: 254 steps of one input sample (DIG_VOL_CTRL2 at reset) plus 2 ms; no status when done
static constexpr uint8_t MUTE_RAMP_48K_MS = 10;    // FS_MON code 0x9: 48 and 44.1 kHz
static constexpr uint8_t MUTE_RAMP_96K_MS = 5;     // codes 0xB and 0xD: 88.2 to 192 kHz
static constexpr uint8_t MUTE_RAMP_WORST_MS = 34;  // 8 kHz, other codes, FS error or failed read
#endif
#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
static constexpr double SOUND_MM_PER_US = 0.343;  // as SPEED_OF_SOUND in filter_schema.py
// A biquad's coefficients: the DSP's 5.27 words, scaled as the tuning software packs them (as in filter_math.py)
static constexpr double COEFFICIENT_LIMIT = 16.0;
static constexpr double COEFFICIENT_UNIT = 2147483647.0 / COEFFICIENT_LIMIT;
static constexpr int64_t WORD_ONE = 1 << 27;
static constexpr int64_t PASS_FILTER_ROUNDING = 4;  // words, as in audio_dac.py
// "frequency 100 Hz, gain 3.0 dB", a change as the log shows it, and why it was not applied
static constexpr size_t CHANGE_TEXT_SIZE = 120;
static constexpr size_t REASON_TEXT_SIZE = 128;
static constexpr size_t SETTING_TEXT_SIZE = 64;  // one setting; a longer preset name is cut
#endif
#endif

static constexpr uint32_t PDN_LOW_MS = 1;
static constexpr uint32_t PDN_TO_I2C_MS = 5;  // Minimum time from PDN high to I2C access
static constexpr uint32_t RESET_SETTLE_MS = 5;

static const LogString *power_state_name(uint8_t state) {
  if (state == TAS58XX_CTRL_STATE_DEEP_SLEEP)
    return LOG_STR("Deep sleep");
  if (state == TAS58XX_CTRL_STATE_SLEEP)
    return LOG_STR("Sleep");
  if (state == TAS58XX_CTRL_STATE_HIZ)
    return LOG_STR("Hi-Z");
  return LOG_STR("Play");
}

// DSP coefficients can only be written while I2S clock runs, i.e. in Play (datasheet 7.5.3.1)
static bool dsp_writable(uint8_t power_state) { return power_state == TAS58XX_CTRL_STATE_PLAY; }

#ifdef USE_TAS58XX_TYPED_FILTERS
static const LogString *typed_filter_channel(const TypedFilter &filter) {
  if (filter.bq[TAS58XX_CHANNEL_LEFT] == NO_BQ)
    return LOG_STR("right");
  return filter.bq[TAS58XX_CHANNEL_RIGHT] == NO_BQ ? LOG_STR("left") : LOG_STR("both");
}
static const LogString *typed_filter_list(const TypedFilter &filter) {
  return filter.always_on ? LOG_STR("always_on") : LOG_STR("while_eq_on");
}
#endif

#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
// A control in dump_config, by AdjustableSetting
PROGMEM_STRING_TABLE(ControlLabels, "Gain Control", "Frequency Control", "Q Factor Control", "Distance Control",
                     "Target Frequency Control", "Target Q Factor Control", "Filter Type Control", "Alignment Control",
                     "Invert Control");
#endif

static const LogString *mixer_mode_name(MixerMode mixer_mode) {
  if (mixer_mode == MIXER_MODE_STEREO_INVERSE)
    return LOG_STR("Stereo inverse");
  if (mixer_mode == MIXER_MODE_MONO)
    return LOG_STR("Mono");
  if (mixer_mode == MIXER_MODE_LEFT)
    return LOG_STR("Left");
  if (mixer_mode == MIXER_MODE_RIGHT)
    return LOG_STR("Right");
  return LOG_STR("Stereo");
}

void TAS58xx::setup() {
#ifdef USE_TAS58XX_DSP_FILTERS
  // set_eq_mode() before setup() can start the fast loop; write_dsp_() enables the loop when the EQ has work
  this->stop_eq_loop_();
#endif
#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
  for (auto &filter : this->adjustable_filters_)
    filter.restart_();
  // Each control's saved value, while its filter's YAML and its range are unchanged (they make the key)
  for (auto &control : this->filter_controls_) {
    control.pref = global_preferences->make_preference<float>(control.restore_key);
    float saved;
    if (!control.pref.load(&saved) || !control.filter->takes_(control.setting, saved))
      continue;
    for (auto &filter : this->adjustable_filters_) {
      if (control.filters & filter.bit_)
        filter.values_[control.setting] = saved;
    }
  }
#endif
#ifdef USE_TAS58XX_TYPED_FILTERS
  // A protective filter that cannot be designed (logged): no sound rather than a speaker without its protection.
  // The amplifier is held powered down, or without an enable pin left in its reset state
  if (!this->design_typed_filters_(true)) {
    setup_output_pin(this->enable_pin_, false);
    this->mark_failed(LOG_STR("Protective filter calculation failed"));
    return;
  }
#endif
#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
  this->reset_filters_over_limit_();
#endif
#ifdef USE_TAS58XX_CHANNEL_VOLUME
  this->restore_channel_volumes_();
  this->reset_volumes_over_limit_();
#endif
  pulse_reset(this->enable_pin_, {.low_ms = PDN_LOW_MS, .high_after_ms = PDN_TO_I2C_MS});
  if (!this->setup_check(this->init_())) {
    if (this->enable_pin_ != nullptr) {
      this->enable_pin_->digital_write(false);
    }
    return;
  }
  this->publish_active_(true);  // init_() leaves the device in play
#ifdef USE_TAS58XX_EQ_MODE
  PUBLISH_STATE(this->eq_mode_switch_, this->eq_on_);
#endif
#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
  for (const auto &control : this->filter_controls_)
    control.publish();
  this->update_peak_gains_();
#endif
#ifdef USE_TAS58XX_CHANNEL_VOLUME
  for (const uint8_t channel : {TAS58XX_CHANNEL_LEFT, TAS58XX_CHANNEL_RIGHT}) {
    this->publish_channel_volume_(channel);
    this->publish_channel_silence_(channel);
  }
#endif
#ifdef USE_SELECT
  // After init, so an on_value handler acts on a ready amplifier and init does not undo it
  this->publish_mixer_mode_();
#endif
}

bool TAS58xx::select_book_page_(uint8_t book, uint8_t page) {
  // The book can only be changed from page 0
  const bool ok = this->write_byte(TAS58XX_PAGE_SELECT, TAS58XX_PAGE_0) &&
                  this->write_byte(TAS58XX_BOOK_SELECT, book) && this->write_byte(TAS58XX_PAGE_SELECT, page);
  this->selected_book_ = ok ? book : TAS58XX_UNKNOWN_BOOK_PAGE;
  this->selected_page_ = ok ? page : TAS58XX_UNKNOWN_BOOK_PAGE;
  return ok;
}

bool TAS58xx::write_dsp_bytes_(uint8_t book, uint8_t page, uint8_t reg, const uint8_t *data, uint8_t length) {
  while (length > 0) {
    if (book != this->selected_book_) {
      if (!this->select_book_page_(book, page))
        return false;
    } else if (page != this->selected_page_) {
      const bool ok = this->write_byte(TAS58XX_PAGE_SELECT, page);
      this->selected_page_ = ok ? page : TAS58XX_UNKNOWN_BOOK_PAGE;
      if (!ok)
        return false;
    }
    const uint8_t chunk = std::min<uint8_t>(length, TAS58XX_DSP_PAGE_END - reg);
    if (!this->write_bytes(reg, data, chunk))
      return false;
    data += chunk;
    length -= chunk;
    page++;
    reg = TAS58XX_DSP_FIRST_REGISTER;
  }
  return true;
}

bool TAS58xx::return_to_book0_page0_() {
  if (this->selected_book_ == TAS58XX_BOOK_CONTROL && this->selected_page_ == TAS58XX_PAGE_0)
    return true;
  return this->select_book_page_(TAS58XX_BOOK_CONTROL, TAS58XX_PAGE_0);
}

bool TAS58xx::init_() {
  // Header of every TI PurePath Console export: select book 0 in case the MCU restarted without a PDN toggle,
  // silence the output with Hi-Z, reset the DSP and the control registers, then return to Hi-Z
  if (!this->select_book_page_(TAS58XX_BOOK_CONTROL, TAS58XX_PAGE_0) ||
      !this->write_byte(TAS58XX_DEVICE_CTRL_2, TAS58XX_CTRL_STATE_HIZ) ||
      !this->write_byte(TAS58XX_RESET_CTRL, TAS58XX_RESET_CTRL_ALL) ||
      !this->write_byte(TAS58XX_DEVICE_CTRL_2, TAS58XX_CTRL_STATE_HIZ)) {
    ESP_LOGE(TAG, "I2C write failed during reset");
    return false;
  }
  delay(RESET_SETTLE_MS);
#ifdef USE_TAS58XX_DSP_FILTERS
  // The reset cleared the DSP memory; set before the write that leaves Hi-Z, so the chip starts muted
  this->mark_eq_pending_();
#endif

  if (!this->write_registers(this->model_->startup_sequence, this->model_->startup_sequence_length)) {
    ESP_LOGE(TAG, "I2C write failed during init");
    return false;
  }

  // The I2C address is latched at power up, so ADR can now be an output. The pin function is written before the
  // output enable, so the pin never drives another function.
  if (this->fault_output_pin_ != FAULT_OUTPUT_NONE) {
    // The setter is public, so only write this model's pins; YAML only allows the pins of the model
    if (this->fault_output_pin_ >= this->model_->fault_output_pins) {
      ESP_LOGW(TAG, "Invalid fault output index %u", this->fault_output_pin_);
    } else if (!this->write_byte(TAS58XX_GPIO0_SEL + this->fault_output_pin_, TAS58XX_GPIO_SEL_FAULTZ) ||
               !this->write_byte(TAS58XX_GPIO_CTRL, static_cast<uint8_t>(1 << this->fault_output_pin_))) {
      ESP_LOGE(TAG, "I2C write failed during init");
      return false;
    }
  }

  // Setters are public, so keep the values inside the register ranges
  const uint8_t again =
      static_cast<uint8_t>(lroundf(clamp(-this->analog_gain_db_ * 2.0f, 0.0f, float{TAS58XX_AGAIN_MINUS_15_5DB})));
  const uint8_t device_ctrl_1 = (this->dac_mode_ == DAC_MODE_PBTL ? TAS58XX_DEVICE_CTRL_1_PBTL : 0) |
                                (this->modulation_ == MODULATION_1SPW_MODE ? TAS58XX_DEVICE_CTRL_1_1SPW : 0);
  if (!this->write_byte(TAS58XX_DEVICE_CTRL_1, device_ctrl_1) || !this->write_byte(TAS58XX_AGAIN, again) ||
      !this->write_volume_() || !this->write_ctrl_state_(TAS58XX_CTRL_STATE_PLAY, this->is_muted_) ||
      !this->write_byte(TAS58XX_FAULT_CLEAR, TAS58XX_FAULT_CLEAR_ANALOG)) {
    ESP_LOGE(TAG, "I2C write failed during init");
    return false;
  }
  // The mixer and channel volumes are written once the I2S clocks run, see on_audio_started() and update()
  this->power_state_ = TAS58XX_CTRL_STATE_UNKNOWN;
  this->mixer_written_ = false;
#ifdef USE_TAS58XX_CHANNEL_VOLUME
  this->channel_volumes_written_ = !this->channel_volumes_used_;
#endif
  return true;
}

void TAS58xx::activate() {
  if (this->is_failed())
    return;
  ESP_LOGD(TAG, "[0x%02X] Activating", this->address_);
  if (!this->return_to_book0_page0_()) {
    ESP_LOGE(TAG, "Failed to select the control port");
    return;
  }
  // Also the way to restart the output after a DC or over current fault
  if (!this->write_byte(TAS58XX_FAULT_CLEAR, TAS58XX_FAULT_CLEAR_ANALOG)) {
    ESP_LOGW(TAG, "Failed to clear faults");
  }
  const bool muted = this->is_muted_;
  // Leaving deep sleep needs this sequence to reset the internal state machine, see datasheet 7.4.5
  if (this->ctrl_state_ == TAS58XX_CTRL_STATE_DEEP_SLEEP &&
      !(this->write_ctrl_state_(TAS58XX_CTRL_STATE_HIZ, muted) &&
        this->write_ctrl_state_(TAS58XX_CTRL_STATE_DEEP_SLEEP, muted) &&
        this->write_ctrl_state_(TAS58XX_CTRL_STATE_HIZ, muted))) {
    return;
  }
  if (!this->write_ctrl_state_(TAS58XX_CTRL_STATE_PLAY, muted))
    return;
  this->publish_active_(true);
#ifdef USE_TAS58XX_DSP_FILTERS
  this->restart_eq_write_();
#endif
}

void TAS58xx::deactivate() {
  if (this->is_failed())
    return;
  ESP_LOGD(TAG, "[0x%02X] Deactivating", this->address_);
  // The DSP, and with it the mixer, stays active in deep sleep
  if (this->write_ctrl_state_(TAS58XX_CTRL_STATE_DEEP_SLEEP, this->is_muted_))
    this->publish_active_(false);
}

// The activate switch shows whether the device is active (play) or in deep sleep. The state is published here, not
// by the switch, so it also follows the tas58xx.activate and tas58xx.deactivate actions, and only after the write
// to the device succeeded.
void TAS58xx::publish_active_(bool active) {
#ifdef USE_SWITCH
  PUBLISH_STATE(this->activate_switch_, active);
#endif
}

bool TAS58xx::write_ctrl_state_(uint8_t state, bool muted) {
#ifdef USE_TAS58XX_DSP_FILTERS
  muted = muted || this->eq_force_mute_;
#endif
  if (!this->return_to_book0_page0_() ||
      !this->write_byte(TAS58XX_DEVICE_CTRL_2, state | (muted ? TAS58XX_DEVICE_CTRL_2_MUTE : 0))) {
    ESP_LOGE(TAG, "Failed to write DEVICE_CTRL_2");
    return false;
  }
  this->ctrl_state_ = state;
  return true;
}

// Returns false if the fault registers could not be read
bool TAS58xx::read_faults_() {
  uint8_t fault_registers[TAS58XX_FAULT_REGISTER_COUNT];
  if (!this->return_to_book0_page0_() ||
      !this->read_bytes(TAS58XX_CHAN_FAULT, fault_registers, sizeof(fault_registers)))
    return false;
  uint32_t faults = 0;
  for (uint8_t reg = 0; reg < TAS58XX_FAULT_REGISTER_COUNT; reg++)
    faults |= uint32_t{fault_registers[reg]} << (reg * 8);
  const ModelInfo &model = *this->model_;
  const uint32_t active = faults & (model.fault_error_mask | model.fault_warning_mask);

  // Clearing makes a lasting condition latch again on every poll, so only log changes
  const uint32_t changed = active ^ this->logged_faults_;
  for (uint8_t index = 0; index < 32; index++) {
    const uint32_t mask = uint32_t{1} << index;
    if (!(changed & mask))
      continue;
    const LogString *name = model.fault_name(index);
    if (!(active & mask)) {
      ESP_LOGI(TAG, "[0x%02X] %s cleared", this->address_, LOG_STR_ARG(name));
    } else if (model.fault_error_mask & mask) {
      ESP_LOGE(TAG, "[0x%02X] %s", this->address_, LOG_STR_ARG(name));
    } else {
      ESP_LOGW(TAG, "[0x%02X] %s", this->address_, LOG_STR_ARG(name));
    }
  }
  if (changed & active & model.fault_output_off_mask) {
    ESP_LOGW(TAG, "[0x%02X] Output stays off: fix the cause, then call tas58xx.activate or power cycle the amplifier",
             this->address_);
  }
  this->logged_faults_ = active;
#ifdef USE_TAS58XX_DSP_FILTERS
  // Set during the EQ upload: written again after the clear below
  if ((fault_registers[TAS58XX_GLOBAL_FAULT1 - TAS58XX_CHAN_FAULT] & TAS58XX_BQ_WR_ERROR) && this->eq_force_mute_)
    this->mark_eq_pending_();
#endif

#ifdef USE_BINARY_SENSOR
  PUBLISH_STATE(this->have_fault_binary_sensor_, (active & model.fault_error_mask) != 0);
  for (uint8_t fault = 0; fault < FAULT_SENSOR_COUNT; fault++) {
    const uint8_t bit = model.fault_sensor_bits[fault];
    if (this->fault_binary_sensors_[fault] != nullptr && bit != NO_BIT)
      this->fault_binary_sensors_[fault]->publish_state(faults & (uint32_t{1} << bit));
  }
#endif

  // Latched fault bits stay set after the condition is gone and only report it; clear those so the bits, and the
  // sensors, follow the current state. The clear register resets all faults at once, so hold off while the output
  // is off.
  if ((faults & model.fault_latched_mask) && !(active & model.fault_output_off_mask) &&
      !this->write_byte(TAS58XX_FAULT_CLEAR, TAS58XX_FAULT_CLEAR_ANALOG)) {
    ESP_LOGW(TAG, "Failed to clear faults");
  }
  return true;
}

void TAS58xx::on_audio_started() {
  // Speaker calls this once I2S clock runs, so DSP is writable
  if (this->is_failed())
    return;
#ifdef USE_TAS58XX_DSP_FILTERS
  this->restart_eq_write_();
#endif
  this->write_dsp_();
}

#ifdef USE_TAS58XX_DSP_FILTERS
void TAS58xx::on_audio_started(uint32_t sample_rate) {
  if (this->is_failed())
    return;
  const bool dsp_88k = sample_rate % TAS58XX_RATE_FAMILY_44K == 0;
#ifdef USE_TAS58XX_TYPED_FILTERS
  const bool family_changed = dsp_88k != this->dsp_88k_;
#endif
  this->dsp_88k_ = dsp_88k;
  ESP_LOGD(TAG, "[0x%02X] Audio started: %" PRIu32 " Hz input, DSP at %" PRIu32 " Hz", this->address_, sample_rate,
           this->dsp_rate_());
  if (!this->raw_biquads_.empty())
    this->warn_raw_at_88k_();
  this->on_audio_started();
#ifdef USE_TAS58XX_TYPED_FILTERS
  if (family_changed && !this->typed_filters_.empty())
    this->redesign_typed_filters_();
#endif
}
void TAS58xx::warn_raw_at_88k_() {
  if (!this->dsp_88k_ || this->dsp_88k_warned_)
    return;
  this->dsp_88k_warned_ = true;
  ESP_LOGW(TAG,
           "[0x%02X] DSP at 88.2 kHz (44.1 kHz input): raw biquads run about 8%% lower in frequency; design them for "
           "88.2 kHz, or use 48 kHz input",
           this->address_);
}
#endif

bool TAS58xx::read_power_state_(uint8_t &power_state) {
  if (!this->return_to_book0_page0_() || !this->read_byte(TAS58XX_POWER_STATE, &power_state))
    return false;
  power_state &= TAS58XX_CTRL_STATE_MASK;
  return true;
}

// DSP keeps its coefficients when clock stops, so each setting is written once after reset
void TAS58xx::write_dsp_() {
  if (!this->mixer_written_ && !this->write_mixer_()) {
#ifdef USE_TAS58XX_DSP_FILTERS
    // EQ waits for the mixer, so the warning stays until the EQ is written
    if (this->eq_force_mute_) {
      this->eq_write_failed_(LOG_STR("Mixer write failed: output muted until the EQ is written, retried each update"));
      return;
    }
#endif
    ESP_LOGW(TAG, "Failed to write mixer");
  }
#ifdef USE_TAS58XX_CHANNEL_VOLUME
  if (!this->channel_volumes_written_ && !this->write_channel_volumes_()) {
#ifdef USE_TAS58XX_DSP_FILTERS
    // As the mixer: no sound until the volumes are the ones set
    if (this->eq_force_mute_) {
      this->eq_write_failed_(
          LOG_STR("Channel volume write failed: output muted until the EQ is written, retried each update"));
      return;
    }
#endif
    ESP_LOGW(TAG, "Failed to write channel volumes");
  }
#endif
#ifdef USE_TAS58XX_DSP_FILTERS
  // The EQ follows, written by loop() one item per call at the fast loop rate
  if (this->levels_written_() && (this->eq_force_mute_ || this->eq_pending_())) {
    this->high_freq_.start();  // until loop() releases the forced mute
    this->enable_loop();
  }
#endif
}

void TAS58xx::write_dsp_in_play_() {
  uint8_t power_state;
  if (this->read_power_state_(power_state) && dsp_writable(power_state))
    this->write_dsp_();
}

#ifdef USE_TAS58XX_DSP_FILTERS
#ifdef USE_TAS58XX_TYPED_FILTERS
static bool design_typed_filter(double rate, const TypedFilter &filter, eq_design::BiquadWords &words) {
#ifdef USE_TAS58XX_EQ_LINKWITZ_TRANSFORM
  if (filter.formula == eq_design::EqFormula::EQ_FORMULA_LINKWITZ_TRANSFORM) {
    return eq_design::linkwitz_transform_words(rate, filter.frequency, filter.q, filter.target_frequency,
                                               filter.target_q, words);
  }
#endif
  return eq_design::design_words(rate, filter.formula, filter.frequency, filter.gain_db, filter.q, words);
}
bool TAS58xx::design_typed_filters_(bool boot) {
  const double rate = this->dsp_rate_();
  bool protective_ok = true;
  // A skipped filter keeps its DSP biquads, written flat, so the counts are the same at every rate
  this->typed_left_ = this->typed_right_ = this->typed_always_on_ = 0;
  this->typed_skipped_ = 0;
  for (size_t i = 0; i < this->typed_filters_.size(); i++) {
    const TypedFilter &filter = this->typed_filters_[i];
    const uint8_t left = filter.bq[TAS58XX_CHANNEL_LEFT] != NO_BQ;
    const uint8_t right = filter.bq[TAS58XX_CHANNEL_RIGHT] != NO_BQ;
    this->typed_left_ += left;
    this->typed_right_ += right;
    this->typed_always_on_ += filter.always_on ? left + right : 0;
    std::array<uint32_t, 5> words = FLAT_BIQUAD;
    char name[48];
    bool ok, protective = filter.protective;
#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
    if (const AdjustableFilter *adjustable = this->adjustable_at_(i); adjustable != nullptr) {
      if (adjustable->words_set_) {
        // Not at boot: the same words at either rate, as a raw biquad
        ok = true;
        words = this->typed_words_[i];
        this->warn_raw_at_88k_();
      } else {
        ok = this->design_section_(*adjustable, adjustable->values_, i - adjustable->row_, words);
      }
      protective = protective && !adjustable->option_().is_flat();
      buf_append_printf(name, sizeof(name), 0, "%s", adjustable->id_);
    } else
#endif
    {
      ok = design_typed_filter(rate, filter, words);
      // A gain filter (frequency 0 in the table) is logged with its gain, an all pass set by delay with its delay
      const bool gain = filter.frequency == 0.0f;
      const bool delay = filter.formula == eq_design::EqFormula::EQ_FORMULA_ALL_PASS_1_BY_DELAY;
      buf_append_printf(name, sizeof(name), 0, "%s %g %s", filter.name, gain ? filter.gain_db : filter.frequency,
                        gain    ? LOG_STR_LITERAL("dB")
                        : delay ? LOG_STR_LITERAL("us")
                                : LOG_STR_LITERAL("Hz"));
    }
    if (!ok) {
      // Validation leaves only a fault in the design code
      ESP_LOGE(TAG, "[0x%02X] %s: %s (%s): calculation failed; %s", this->address_,
               LOG_STR_ARG(typed_filter_list(filter)), name, LOG_STR_ARG(typed_filter_channel(filter)),
               !protective ? LOG_STR_LITERAL("skipped and replaced with flat filter")
               : boot      ? LOG_STR_LITERAL("this filter may protect a speaker, so the amplifier stays off")
                           : LOG_STR_LITERAL("this filter may protect a speaker, so the output stays muted"));
      protective_ok = protective_ok && !protective;
      if (!protective)
        this->typed_skipped_ |= 1UL << i;
    }
    if (boot) {
      this->typed_words_.push_back(words);
    } else {
      this->typed_words_[i] = words;
      this->mark_biquad_pending_(this->raw_biquads_.size() + i);
    }
  }
  return protective_ok;
}
void TAS58xx::redesign_typed_filters_() {
  // A protective filter that cannot be designed at this rate keeps the output muted, see loop()
  this->typed_protective_failed_ = !this->design_typed_filters_(false);
#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
  const uint32_t restarted = this->reset_filters_over_limit_();
#ifdef USE_TAS58XX_CHANNEL_VOLUME
  const std::array<float, 2> volumes_db = this->channel_volume_db_;
  this->reset_volumes_over_limit_();
  // Audio start has written the volumes already, and the EQ waits for them
  if (!this->channel_volumes_written_)
    this->write_dsp_();
#endif
#endif
  ESP_LOGD(TAG, "[0x%02X] Typed filters designed at %" PRIu32 " Hz", this->address_, this->dsp_rate_());
  // Already muted for an EQ write: the new words are written with it
  if (!this->eq_force_mute_ && !this->hold_output_for_eq_change_()) {
    this->eq_write_failed_(LOG_STR("Mute write failed: typed filters written at the next update"));
  }
#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
  // Last, as an on_value can make another change
  this->update_peak_gains_();
  for (const auto &control : this->filter_controls_) {
    if (control.filters & restarted)
      control.publish();
  }
#ifdef USE_TAS58XX_CHANNEL_VOLUME
  for (const uint8_t channel : {TAS58XX_CHANNEL_LEFT, TAS58XX_CHANNEL_RIGHT}) {
    if (this->channel_volume_db_[channel] != volumes_db[channel])
      this->publish_channel_volume_(channel);
  }
#endif
#endif
}
#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
const AdjustableFilter *TAS58xx::adjustable_at_(size_t row) const {
  for (const auto &filter : this->adjustable_filters_) {
    if (row >= filter.row_ && row < filter.row_ + filter.sections_)
      return &filter;
  }
  return nullptr;
}
void TAS58xx::add_filter_control(EntityBase *entity, std::initializer_list<AdjustableFilter *> filters,
                                 AdjustableSetting setting, ControlKind kind, uint32_t restore_key) {
  uint32_t bits = 0;
  for (const AdjustableFilter *filter : filters)
    bits |= filter->bit_;
  this->filter_controls_.push_back(FilterControl{entity, *filters.begin(), {}, restore_key, bits, setting, kind});
}
void FilterControl::publish() const {
  const float value = this->filter->values_[this->setting];
  switch (this->kind) {
#ifdef USE_NUMBER
    case CONTROL_NUMBER:
      static_cast<number::Number *>(this->entity)->publish_state(value);
      break;
#endif
#ifdef USE_SELECT
    case CONTROL_SELECT:
      static_cast<select::Select *>(this->entity)->publish_state(static_cast<size_t>(value));
      break;
#endif
#ifdef USE_SWITCH
    case CONTROL_SWITCH:
      static_cast<switch_::Switch *>(this->entity)
          ->publish_state(this->setting == ADJUSTABLE_FILTER_TYPE ? !this->filter->option_().is_flat() : value != 0.0f);
      break;
#endif
    default:
      break;
  }
}
void TAS58xx::apply_control_(const EntityBase *entity, float value) {
  const auto *control = std::ranges::find(this->filter_controls_, entity, &FilterControl::entity);
  if (control == this->filter_controls_.end())
    return;
  // A filter_type switch is on with its list's type, off with flat
  if (control->kind == CONTROL_SWITCH && control->setting == ADJUSTABLE_FILTER_TYPE)
    value = control->filter->options_[0].is_flat() == (value != 0.0f) ? 1.0f : 0.0f;
  AdjustableChange change{.filters = control->filters, .settings = static_cast<uint16_t>(1 << control->setting)};
  change.values[control->setting] = value;
  if (!this->apply_change_(change) && this->is_ready())
    control->publish();  // Not applied (logged)
}
bool FilterCall::perform() const { return this->target->apply(*this); }
bool AdjustableFilter::apply(const FilterChange &change) {
  AdjustableChange own{.filters = this->bit_};
  const auto set = [&own](AdjustableSetting setting, const auto &value) {
    if (!value.has_value())
      return;
    own.settings |= 1 << setting;
    own.values[setting] = static_cast<float>(*value);
  };
  // One that is not listed gives the index past the end of the list, which is not applied: a type on a preset filter,
  // a preset on any other
  optional<size_t> type, alignment;
  if (change.filter_type.has_value()) {
    type = this->options_.size();
    if (!this->is_preset_())
      type = std::ranges::find(this->options_, *change.filter_type, &FilterOption::type) - this->options_.begin();
  }
#ifdef USE_TAS58XX_PRESET_FILTERS
  if (change.preset.has_value())
    type = this->is_preset_() && !type.has_value() ? size_t{*change.preset} : this->options_.size();
#endif
  if (change.alignment.has_value()) {
    alignment = std::ranges::find(this->alignments_, *change.alignment, &AlignmentOption::alignment) -
                this->alignments_.begin();
  }
  set(ADJUSTABLE_FILTER_TYPE, type);
  set(ADJUSTABLE_ALIGNMENT, alignment);
  set(ADJUSTABLE_FREQUENCY, change.frequency);
  set(ADJUSTABLE_GAIN, change.gain_db);
  set(ADJUSTABLE_Q_FACTOR, change.q_factor);
  set(ADJUSTABLE_DISTANCE, change.distance_mm);
  set(ADJUSTABLE_TARGET_FREQUENCY, change.target_frequency);
  set(ADJUSTABLE_TARGET_Q_FACTOR, change.target_q_factor);
  set(ADJUSTABLE_INVERT, change.invert);
  return own.settings == 0 || this->hub_->apply_change_(own);
}
bool AdjustableFilter::set_coefficients(std::span<const std::array<float, 5>> coefficients) {
  if (!this->has_biquads_(coefficients.size()))
    return false;
  std::array<eq_design::BiquadWords, 2> words;  // a 4th order filter's two
  for (size_t i = 0; i < coefficients.size(); i++) {
    for (size_t j = 0; j < coefficients[i].size(); j++) {
      const double value = coefficients[i][j];
      if (!(std::abs(value) <= COEFFICIENT_LIMIT)) {  // or NaN
        this->hub_->log_not_applied_(*this, LOG_STR_LITERAL("coefficients"),
                                     LOG_STR_LITERAL("each must be from -16 to 16"));
        return false;
      }
      words[i][j] = static_cast<uint32_t>(std::lround(value * COEFFICIENT_UNIT));
    }
  }
  return this->set_words({words.data(), coefficients.size()});
}
bool AdjustableFilter::set_words(std::span<const std::array<uint32_t, 5>> words) {
  return this->has_biquads_(words.size()) && this->hub_->apply_change_({.filters = this->bit_, .words = words});
}
bool AdjustableFilter::has_biquads_(size_t count) const {
  if (count == this->sections_ && !this->is_preset_())
    return true;
  char reason[REASON_TEXT_SIZE];
  if (this->is_preset_()) {
    buf_append_printf(reason, sizeof(reason), 0, "a preset filter only changes its preset");
  } else {
    buf_append_printf(reason, sizeof(reason), 0, "it needs one set for each of its biquads: %u, not %u",
                      this->sections_, static_cast<unsigned>(count));
  }
  this->hub_->log_not_applied_(*this, LOG_STR_LITERAL("coefficients"), reason);
  return false;
}
AdjustableValues AdjustableFilter::changed_values_(const AdjustableChange &change) const {
  AdjustableValues values = this->values_;
  for (size_t i = 0; i < values.size(); i++) {
    if (change.settings & (1 << i))
      values[i] = change.values[i];
  }
  return values;
}
void AdjustableFilter::format_change_(const AdjustableChange &change, char *text, size_t size) const {
  size_t at = change.words.empty() ? 0 : buf_append_printf(text, size, 0, "coefficients");
  for (uint8_t i = 0; i < ADJUSTABLE_SETTINGS; i++) {
    if (!(change.settings & (1 << i)))
      continue;
    char setting[SETTING_TEXT_SIZE];
    this->format_setting_(static_cast<AdjustableSetting>(i), change.values[i], setting, sizeof(setting));
    at = buf_append_printf(text, size, at, "%s%s", at != 0 ? LOG_STR_LITERAL(", ") : LOG_STR_LITERAL(""), setting);
  }
}
void AdjustableFilter::format_setting_(AdjustableSetting setting, float value, char *text, size_t size) const {
  switch (setting) {
    case ADJUSTABLE_GAIN:
      buf_append_printf(text, size, 0, "gain %.1f dB", value);
      break;
    case ADJUSTABLE_FREQUENCY:
      buf_append_printf(text, size, 0, "frequency %g Hz", value);
      break;
    case ADJUSTABLE_Q_FACTOR:
      buf_append_printf(text, size, 0, "q_factor %g", value);
      break;
    case ADJUSTABLE_DISTANCE:
      buf_append_printf(text, size, 0, "distance %g mm", value);
      break;
    case ADJUSTABLE_TARGET_FREQUENCY:
      buf_append_printf(text, size, 0, "target_frequency %g Hz", value);
      break;
    case ADJUSTABLE_TARGET_Q_FACTOR:
      buf_append_printf(text, size, 0, "target_q_factor %g", value);
      break;
    case ADJUSTABLE_FILTER_TYPE:
      buf_append_printf(text, size, 0, "%s %s",
                        this->is_preset_() ? LOG_STR_LITERAL("preset") : LOG_STR_LITERAL("filter_type"),
                        this->takes_(setting, value) ? this->options_[static_cast<size_t>(value)].name
                                                     : LOG_STR_LITERAL("(unlisted)"));
      break;
    case ADJUSTABLE_ALIGNMENT:
      buf_append_printf(text, size, 0, "alignment %s",
                        this->takes_(setting, value) ? this->alignments_[static_cast<size_t>(value)].name
                                                     : LOG_STR_LITERAL("(unlisted)"));
      break;
    default:
      buf_append_printf(text, size, 0, "invert %s", value != 0.0f ? LOG_STR_LITERAL("true") : LOG_STR_LITERAL("false"));
      break;
  }
}
void TAS58xx::log_not_applied_(const AdjustableFilter &filter, const char *change, const char *reason) const {
  const TypedFilter &row = this->typed_filters_[filter.row_];
  ESP_LOGW(TAG, "[0x%02X] %s: %s (%s): %s not applied; %s", this->address_, LOG_STR_ARG(typed_filter_list(row)),
           filter.id_, LOG_STR_ARG(typed_filter_channel(row)), change, reason);
}
// What a raw biquad may not be, as audio_dac.py checks one at build; nullptr for one that may be used
static const char *raw_biquad_fault(const eq_design::BiquadWords &words, bool may_pass) {
  std::array<int64_t, 5> values;
  std::ranges::transform(words, values.begin(), [](uint32_t word) { return static_cast<int32_t>(word); });
  const auto [b0, b1, b2, a1, a2] = values;
  if (b0 == 0 && b1 == 0 && b2 == 0)
    return LOG_STR_LITERAL("b0, b1 and b2 all 0 would silence its channel");
  // TI signs: stable when |a2| < 1 and |a1| < 1 - a2
  if (std::abs(a2) >= WORD_ONE || std::abs(a1) >= WORD_ONE - a2)
    return LOG_STR_LITERAL("unstable: check that a1 and a2 use the TI sign convention");
  // Blocks 0 Hz or half the DSP rate: below -60 dB there, or b terms that add up to 0 but for the words' rounding
  const auto blocks = [](int64_t b_sum, int64_t a_sum) {
    b_sum = std::abs(b_sum);
    return 1000 * b_sum < a_sum || (b_sum <= PASS_FILTER_ROUNDING && 2 * b_sum < a_sum);
  };
  if (!may_pass && (blocks(b0 + b1 + b2, WORD_ONE - a1 - a2) || blocks(b0 - b1 + b2, WORD_ONE + a1 - a2))) {
    return LOG_STR_LITERAL("a pass filter, which turning EQ off would remove, needs a low, high or band pass "
                           "filter_type or always_on");
  }
  return nullptr;
}
bool TAS58xx::takes_change_(const AdjustableFilter &filter, const AdjustableChange &change) const {
  const TypedFilter &row = this->typed_filters_[filter.row_];
  char text[CHANGE_TEXT_SIZE];
  char reason[REASON_TEXT_SIZE];
  for (uint8_t i = 0; i < ADJUSTABLE_SETTINGS; i++) {
    const auto setting = static_cast<AdjustableSetting>(i);
    const bool fixed = !(filter.controls_ & (1 << i));
    if (!(change.settings & (1 << i)) || (!fixed && filter.takes_(setting, change.values[i])))
      continue;
    if (fixed) {
      buf_append_printf(reason, sizeof(reason), 0, "it is not in the filter's controls:");
    } else if (setting < ADJUSTABLE_FILTER_TYPE) {
      buf_append_printf(reason, sizeof(reason), 0, "its range is %g to %g", filter.ranges_[i].min,
                        filter.ranges_[i].max);
    } else {
      buf_append_printf(reason, sizeof(reason), 0, "its list has no such item");
    }
    filter.format_setting_(setting, change.values[i], text, sizeof(text));
    this->log_not_applied_(filter, text, reason);
    return false;
  }
  filter.format_change_(change, text, sizeof(text));
  for (const auto &words : change.words) {
    if (const char *fault = raw_biquad_fault(words, row.always_on || row.protective); fault != nullptr) {
      this->log_not_applied_(filter, text, fault);
      return false;
    }
  }
  const AdjustableValues values = filter.changed_values_(change);
  const FilterOption &option = filter.option_(values);
  if (change.words.empty() && !option.is_flat() && values[ADJUSTABLE_GAIN] > option.gain_max_db) {
    buf_append_printf(reason, sizeof(reason), 0, "%s takes at most %+.0f dB", option.name, option.gain_max_db);
    this->log_not_applied_(filter, text, reason);
    return false;
  }
  for (uint8_t i = 0; i < filter.sections_; i++) {
    eq_design::BiquadWords words;
    if (!this->design_change_(filter, change, i, words)) {
      this->log_not_applied_(filter, text, LOG_STR_LITERAL("calculation failed"));
      return false;
    }
  }
  return true;
}
bool TAS58xx::change_fits_(const AdjustableChange &change, std::array<float, 2> &peak_gain_db) const {
  for (const uint8_t side : {TAS58XX_CHANNEL_LEFT, TAS58XX_CHANNEL_RIGHT}) {
    for (const bool eq_off : {false, true}) {
      // With the EQ off a while_eq_on filter is flat, so it does not change that state
      const auto *filter = std::ranges::find_if(this->adjustable_filters_, [&](const AdjustableFilter &candidate) {
        const TypedFilter &row = this->typed_filters_[candidate.row_];
        return (change.filters & candidate.bit_) && row.bq[side] != NO_BQ && (row.always_on || !eq_off);
      });
      if (filter == this->adjustable_filters_.end() || (eq_off && !this->eq_off_differs_()))
        continue;
      float peak_db, frequency;
      const bool ok = this->channel_peak_db_(side, eq_off, &change, peak_db, frequency);
      const float boost_db = this->channel_boost_db_(side);
      if (ok && peak_db + boost_db <= PEAK_LIMIT_DB) {
        if (eq_off == this->eq_off_in_use_())
          peak_gain_db[side] = peak_db;
        continue;
      }
      char text[CHANGE_TEXT_SIZE];
      char reason[REASON_TEXT_SIZE];
      filter->format_change_(change, text, sizeof(text));
      if (ok) {
        buf_append_printf(reason, sizeof(reason), 0,
                          "the %s channel's peak gain would be %+.1f dB at %.0f Hz%s%s, above the +24 dB limit",
                          side == TAS58XX_CHANNEL_LEFT ? LOG_STR_LITERAL("left") : LOG_STR_LITERAL("right"),
                          peak_db + boost_db, frequency,
                          eq_off ? LOG_STR_LITERAL(" with eq_mode off") : LOG_STR_LITERAL(""),
                          boost_db > 0.0f ? LOG_STR_LITERAL(" with its channel volume") : LOG_STR_LITERAL(""));
      } else {
        buf_append_printf(reason, sizeof(reason), 0, "peak gain calculation failed");
      }
      this->log_not_applied_(*filter, text, reason);
      return false;
    }
  }
  return true;
}
bool TAS58xx::apply_change_(const AdjustableChange &change) {
  // Failed, or before setup(), whose design gives each filter its biquads
  if (!this->is_ready())
    return false;
  // Every filter is designed and checked before one is changed
  const AdjustableFilter *muted = nullptr;
  for (const auto &filter : this->adjustable_filters_) {
    if (!(change.filters & filter.bit_))
      continue;
    if (!this->takes_change_(filter, change))
      return false;
    // Only a change from one tone type's design to another's is written without the mute
    if (this->adjustable_written_(filter) &&
        (filter.words_set_ || !change.words.empty() || filter.option_().muted ||
         filter.option_(filter.changed_values_(change)).muted) &&
        this->changes_words_(filter, change))
      muted = &filter;
  }
  std::array<float, 2> peak_gain_db = this->peak_gain_db_;
  if (!this->change_fits_(change, peak_gain_db))
    return false;
  char text[CHANGE_TEXT_SIZE];
  // With the forced mute already held, the change is written under it
  if (muted != nullptr && !this->eq_force_mute_ && !this->hold_output_for_eq_change_()) {
    muted->format_change_(change, text, sizeof(text));
    this->log_not_applied_(*muted, text, LOG_STR_LITERAL("mute write failed"));
    return false;
  }
  for (auto &filter : this->adjustable_filters_) {
    if (!(change.filters & filter.bit_))
      continue;
    for (uint8_t i = 0; i < filter.sections_; i++) {
      eq_design::BiquadWords words;
      this->design_change_(filter, change, i, words);  // Succeeded in takes_change_()
      this->store_adjustable_(filter, i, words);
    }
    const bool was_off = filter.is_off_();
    filter.values_ = filter.changed_values_(change);
    filter.words_set_ = !change.words.empty();
    filter.format_change_(change, text, sizeof(text));
    const char *channel = LOG_STR_ARG(typed_filter_channel(this->typed_filters_[filter.row_]));
    if (filter.is_off_() != was_off) {
      ESP_LOGI(TAG, "[0x%02X] %s (%s): %s applied (%s)", this->address_, filter.id_, channel, text,
               was_off ? LOG_STR_LITERAL("on") : LOG_STR_LITERAL("off"));
    } else if (filter.is_preset_()) {
      ESP_LOGI(TAG, "[0x%02X] %s (%s): %s applied", this->address_, filter.id_, channel, text);
    } else {
      ESP_LOGD(TAG, "[0x%02X] %s (%s): %s applied", this->address_, filter.id_, channel, text);
    }
  }
  if (!change.words.empty())
    this->warn_raw_at_88k_();
  // The polarity that follows a changed filter's alignment, written in the same pass
  if (change.settings & (1 << ADJUSTABLE_ALIGNMENT)) {
    for (const auto &follower : this->adjustable_filters_) {
      if (follower.invert_source_ != nullptr && (change.filters & follower.invert_source_->bit_))
        this->redesign_adjustable_(follower);
    }
  }
  // loop() waits for Play, and write_dsp_() starts it after the mixer
  if (this->levels_written_() && this->eq_pending_()) {
    this->high_freq_.start();
    this->enable_loop();
  }
  this->set_peak_gains_(peak_gain_db);
  // Last, as an on_value can make another change
  for (auto &control : this->filter_controls_) {
    if (!(change.settings & (1 << control.setting)) || !(change.filters & control.filter->bit_))
      continue;
    control.pref.save(&control.filter->values_[control.setting]);
    control.publish();
  }
  return true;
}
bool TAS58xx::design_change_(const AdjustableFilter &filter, const AdjustableChange &change, uint8_t section,
                             eq_design::BiquadWords &words) const {
  if (change.words.empty())
    return this->design_section_(filter, filter.changed_values_(change), section, words);
  words = change.words[section];
  return true;
}
bool TAS58xx::changes_words_(const AdjustableFilter &filter, const AdjustableChange &change) const {
  for (uint8_t i = 0; i < filter.sections_; i++) {
    eq_design::BiquadWords words;
    this->design_change_(filter, change, i, words);  // Succeeded in takes_change_()
    if (words != this->typed_words_[filter.row_ + i])
      return true;
  }
  return false;
}
bool TAS58xx::design_section_(const AdjustableFilter &filter, const AdjustableValues &values, uint8_t section,
                              eq_design::BiquadWords &words) const {
  // A design that fails leaves the words as they are
  words = FLAT_BIQUAD;
  const FilterOption &option = filter.option_(values);
  if (option.is_flat())
    return true;
  const double rate = this->dsp_rate_();
#ifdef USE_TAS58XX_PRESET_FILTERS
  if (option.is_preset()) {
    const TypedFilter &row = option.sections[section];
    // A flat biquad is a gain of 0 dB, whose formula is compiled in only for a gain filter
    return (row.formula == eq_design::EqFormula::EQ_FORMULA_GAIN && row.gain_db == 0.0f) ||
           design_typed_filter(rate, row, words);
  }
#endif
  const float gain_db = values[ADJUSTABLE_GAIN];
  float frequency = values[ADJUSTABLE_FREQUENCY];
  if (!filter.alignments_.empty()) {
    const AlignmentOption &alignment = filter.alignments_[static_cast<size_t>(values[ADJUSTABLE_ALIGNMENT])];
    return section >= alignment.sections ||
           eq_design::design_words(rate, alignment.formula[section], frequency, section == 0 ? gain_db : 0.0f,
                                   alignment.q[section], words);
  }
  float q = option.q;
  if (values[ADJUSTABLE_Q_FACTOR] != 0.0f)
    q = clamp(values[ADJUSTABLE_Q_FACTOR], option.q_min, option.q_max);
  eq_design::EqFormula formula = option.formula;
  if (formula == eq_design::EqFormula::EQ_FORMULA_ALL_PASS_1_BY_DELAY) {
    frequency = static_cast<float>(values[ADJUSTABLE_DISTANCE] / SOUND_MM_PER_US);  // us
  } else if (formula == eq_design::EqFormula::EQ_FORMULA_GAIN && filter.inverted_(values)) {
    formula = eq_design::EqFormula::EQ_FORMULA_GAIN_INVERTED;
  }
#ifdef USE_TAS58XX_EQ_LINKWITZ_TRANSFORM
  if (formula == eq_design::EqFormula::EQ_FORMULA_LINKWITZ_TRANSFORM) {
    return eq_design::linkwitz_transform_words(rate, frequency, q, values[ADJUSTABLE_TARGET_FREQUENCY],
                                               values[ADJUSTABLE_TARGET_Q_FACTOR], words);
  }
#endif
  return eq_design::design_words(rate, formula, frequency, gain_db, q, words);
}
bool TAS58xx::adjustable_written_(const AdjustableFilter &filter) const {
  const EqBiquad biquad = this->eq_biquad_(this->raw_biquads_.size() + filter.row_);
  return &this->eq_biquad_words_(biquad) == &biquad.words;
}
void TAS58xx::store_adjustable_(const AdjustableFilter &filter, uint8_t section, const eq_design::BiquadWords &words) {
  const size_t row = filter.row_ + section;
  if (this->typed_words_[row] == words)
    return;  // In the DSP or pending already
  this->typed_words_[row] = words;
  if (this->adjustable_written_(filter))
    this->mark_biquad_pending_(this->raw_biquads_.size() + row);
}
void TAS58xx::redesign_adjustable_(const AdjustableFilter &filter) {
  if (filter.words_set_)
    return;
  for (uint8_t i = 0; i < filter.sections_; i++) {
    eq_design::BiquadWords words;
    this->design_section_(filter, filter.values_, i, words);  // Flat if it fails
    this->store_adjustable_(filter, i, words);
  }
}
bool TAS58xx::channel_peak_db_(uint8_t channel, bool eq_off, const AdjustableChange *change, float &peak_db,
                               float &frequency) const {
  // DSP order; a BQ not used, or turned off by the EQ mode switch, is flat
  std::array<eq_design::BiquadWords, TAS58XX_BIQUADS_PER_CHANNEL> chain;
  chain.fill(FLAT_BIQUAD);
  for (size_t index = 0; index < this->eq_biquad_count_(); index++) {
    const EqBiquad biquad = this->eq_biquad_(index);
    if (biquad.bq[channel] != NO_BQ && (biquad.always_on || !eq_off))
      chain[biquad.bq[channel]] = biquad.words;
  }
  for (const auto &filter : this->adjustable_filters_) {
    const TypedFilter &row = this->typed_filters_[filter.row_];
    const uint8_t bq = row.bq[channel];
    if (change == nullptr || !(change->filters & filter.bit_) || bq == NO_BQ || (eq_off && !row.always_on))
      continue;
    // Its biquads follow each other
    for (uint8_t i = 0; i < filter.sections_; i++) {
      if (!this->design_change_(filter, *change, i, chain[bq + i]))
        return false;
    }
  }
  return eq_design::search_peak_db(this->dsp_rate_(), chain, peak_db, frequency);
}
bool TAS58xx::eq_off_differs_() const {
#ifdef USE_TAS58XX_EQ_MODE
  return this->eq_biquads_always_on_() != this->eq_biquads_left_() + this->eq_biquads_right_();
#else
  return false;
#endif
}
bool TAS58xx::eq_off_in_use_() const {
#ifdef USE_TAS58XX_EQ_MODE
  return !this->eq_on_ && this->eq_off_differs_();
#else
  return false;
#endif
}
void TAS58xx::update_peak_gains_() {
  std::array<float, 2> peak_gain_db = this->peak_gain_db_;
  for (const uint8_t side : {TAS58XX_CHANNEL_LEFT, TAS58XX_CHANNEL_RIGHT}) {
    float peak_db, frequency;
    if (this->channel_peak_db_(side, this->eq_off_in_use_(), nullptr, peak_db, frequency))
      peak_gain_db[side] = peak_db;
  }
  this->set_peak_gains_(peak_gain_db);
}
void TAS58xx::set_peak_gains_(const std::array<float, 2> &peak_gain_db) {
  [[maybe_unused]] const std::array<float, 2> previous = this->peak_gain_db_;
  this->peak_gain_db_ = peak_gain_db;
#ifdef USE_SENSOR
  // NAN, before the first, differs from every value
  if (this->peak_gain_db_[TAS58XX_CHANNEL_LEFT] != previous[TAS58XX_CHANNEL_LEFT])
    PUBLISH_STATE(this->left_peak_gain_sensor_, this->peak_gain_db_[TAS58XX_CHANNEL_LEFT]);
  if (this->peak_gain_db_[TAS58XX_CHANNEL_RIGHT] != previous[TAS58XX_CHANNEL_RIGHT])
    PUBLISH_STATE(this->right_peak_gain_sensor_, this->peak_gain_db_[TAS58XX_CHANNEL_RIGHT]);
#endif
}
uint32_t TAS58xx::reset_filters_over_limit_() {
  uint32_t restarted = 0;
  // A filter on both channels links them, so both are checked again after a reset
  bool reset = true;
  while (reset) {
    reset = false;
    for (const uint8_t side : {TAS58XX_CHANNEL_LEFT, TAS58XX_CHANNEL_RIGHT}) {
      for (const bool eq_off : {false, true}) {
        float peak_db, frequency;
        if ((eq_off && !this->eq_off_differs_()) ||
            !this->channel_peak_db_(side, eq_off, nullptr, peak_db, frequency) || peak_db <= PEAK_LIMIT_DB)
          continue;
        bool changed = false;
        for (auto &filter : this->adjustable_filters_) {
          if (this->typed_filters_[filter.row_].bq[side] == NO_BQ || filter.at_start_())
            continue;
          filter.restart_();
          restarted |= filter.bit_;
          // A control's other filters go back with it: they start at the same value
          for (auto &control : this->filter_controls_) {
            if (!(control.filters & filter.bit_))
              continue;
            for (auto &other : this->adjustable_filters_) {
              if (control.filters & other.bit_)
                other.values_[control.setting] = filter.start_[control.setting];
            }
            control.pref.save(&filter.values_[control.setting]);
          }
          changed = true;
        }
        if (changed) {
          // After every reset, as invert_when follows another filter's alignment
          for (const auto &filter : this->adjustable_filters_)
            this->redesign_adjustable_(filter);
          ESP_LOGW(TAG,
                   "[0x%02X] The %s channel's peak gain would be %+.1f dB at %.0f Hz%s at the DSP rate %" PRIu32
                   " Hz, above the +24 dB limit: its adjustable filters are back at their starting values",
                   this->address_, side == TAS58XX_CHANNEL_LEFT ? LOG_STR_LITERAL("left") : LOG_STR_LITERAL("right"),
                   peak_db, frequency, eq_off ? LOG_STR_LITERAL(" with eq_mode off") : LOG_STR_LITERAL(""),
                   this->dsp_rate_());
          reset = true;
        }
        break;
      }
    }
  }
  return restarted;
}
#endif
#endif
uint32_t TAS58xx::dsp_rate_() const { return this->dsp_88k_ ? TAS58XX_DSP_RATE_88K : TAS58XX_DSP_RATE_96K; }
uint8_t TAS58xx::eq_biquads_left_() const {
#ifdef USE_TAS58XX_TYPED_FILTERS
  return this->raw_biquads_left_ + this->typed_left_;
#else
  return this->raw_biquads_left_;
#endif
}
uint8_t TAS58xx::eq_biquads_right_() const {
#ifdef USE_TAS58XX_TYPED_FILTERS
  return this->raw_biquads_right_ + this->typed_right_;
#else
  return this->raw_biquads_right_;
#endif
}
#ifdef USE_TAS58XX_EQ_MODE
uint8_t TAS58xx::eq_biquads_always_on_() const {
#ifdef USE_TAS58XX_TYPED_FILTERS
  return this->raw_biquads_always_on_ + this->typed_always_on_;
#else
  return this->raw_biquads_always_on_;
#endif
}
#endif

void TAS58xx::mark_eq_pending_() {
  this->eq_force_mute_ = this->eq_biquad_count_() != 0;
  this->eq_control_written_ = !this->eq_force_mute_;
  this->mark_biquads_pending_(true);
}

void TAS58xx::mute_for_eq_rewrite_() {
  const bool forced = this->eq_force_mute_;
  this->mark_eq_pending_();
  // A tone filter's change is written without the mute, the whole EQ is not
  if (!forced && !this->write_ctrl_state_(this->ctrl_state_, this->is_muted_)) {
    this->eq_force_mute_ = false;
    this->eq_failed_ = true;  // loop() mutes before the rewrite
  }
}

void TAS58xx::mark_biquads_pending_(bool include_always_on) {
  for (size_t index = 0; index < this->eq_biquad_count_(); index++) {
    if (include_always_on || !this->eq_biquad_(index).always_on)
      this->mark_biquad_pending_(index);
  }
}

void TAS58xx::mark_biquad_pending_(size_t index) {
  const EqBiquad biquad = this->eq_biquad_(index);
  for (const uint8_t channel : {TAS58XX_CHANNEL_LEFT, TAS58XX_CHANNEL_RIGHT}) {
    if (biquad.bq[channel] != NO_BQ)
      this->biquads_to_write_[channel] |= uint32_t{1} << index;
  }
}

size_t TAS58xx::eq_biquad_count_() const {
#ifdef USE_TAS58XX_TYPED_FILTERS
  return this->raw_biquads_.size() + this->typed_words_.size();
#else
  return this->raw_biquads_.size();
#endif
}

EqBiquad TAS58xx::eq_biquad_(size_t index) const {
#ifdef USE_TAS58XX_TYPED_FILTERS
  if (index >= this->raw_biquads_.size()) {
    index -= this->raw_biquads_.size();
    const TypedFilter &filter = this->typed_filters_[index];
    return {this->typed_words_[index], filter.bq, filter.always_on};
  }
#endif
  const RawBiquad &biquad = this->raw_biquads_[index];
  return {biquad.words, biquad.bq, biquad.always_on};
}

void TAS58xx::restart_eq_write_() {
  // Until the forced mute is released, an audio restart or activate means rewriting the whole EQ
  if (!this->eq_force_mute_)
    return;
  this->mark_eq_pending_();
  this->eq_write_running_ = false;
}

bool TAS58xx::eq_pending_() const {
  return !this->eq_control_written_ || this->biquads_to_write_[TAS58XX_CHANNEL_LEFT] != 0 ||
         this->biquads_to_write_[TAS58XX_CHANNEL_RIGHT] != 0;
}

const uint8_t *TAS58xx::eq_control_bytes_() const {
#ifdef USE_TAS58XX_EQ_MODE
  if (!this->eq_on_ && this->eq_biquads_always_on_() == 0)
    return this->model_->eq_control_bypass;
#endif
  return this->model_->eq_control_on;
}

const std::array<uint32_t, 5> &TAS58xx::eq_biquad_words_(const EqBiquad &biquad) const {
#ifdef USE_TAS58XX_EQ_MODE
  // When no entry has always on, use EQ Bypass instead
  if (!this->eq_on_ && !biquad.always_on && this->eq_biquads_always_on_() != 0)
    return FLAT_BIQUAD;
#endif
  return biquad.words;
}

void TAS58xx::biquad_location_(uint8_t channel, uint8_t bq, uint8_t &page, uint8_t &reg) const {
  // Byte offset from the first data register of BQ1 left's page; 15 left biquads, then 15 right
  const uint16_t offset = (this->model_->biquad_register - TAS58XX_DSP_FIRST_REGISTER) +
                          (channel * TAS58XX_BIQUADS_PER_CHANNEL + bq) * TAS58XX_BIQUAD_BYTES;
  page = this->model_->biquad_page + offset / TAS58XX_DSP_PAGE_BYTES;
  reg = TAS58XX_DSP_FIRST_REGISTER + offset % TAS58XX_DSP_PAGE_BYTES;
}

bool TAS58xx::write_biquads_(uint8_t channel, uint8_t first_bq, const uint8_t *bytes, uint8_t count) {
  uint8_t page, reg;
  this->biquad_location_(channel, first_bq, page, reg);
  if (!this->write_dsp_bytes_(TAS58XX_EQ_BOOK, page, reg, bytes, count * TAS58XX_BIQUAD_BYTES))
    return false;
  // The DSP can report a failed biquad write that I2C acknowledged
  uint8_t global_fault1;
  return this->return_to_book0_page0_() && this->read_byte(TAS58XX_GLOBAL_FAULT1, &global_fault1) &&
         !(global_fault1 & TAS58XX_BQ_WR_ERROR);
}

bool TAS58xx::write_next_eq_item_() {
  const ModelInfo &model = *this->model_;
  if (!this->eq_control_written_) {
    // No biquad is written before the EQ control
    if (!this->write_dsp_bytes_(model.eq_control_book, model.eq_control_page, model.eq_control_register,
                                this->eq_control_bytes_(), model.eq_control_length))
      return false;
    // Start at a first coefficient, also after a write that stopped inside a biquad
    if (!this->return_to_book0_page0_() || !this->write_byte(TAS58XX_BQ_WR_CTRL1, TAS58XX_BQ_WR_FIRST_COEF) ||
        !this->write_byte(TAS58XX_BQ_WR_CTRL1, 0))
      return false;
    this->eq_control_written_ = true;
    return true;
  }
  for (const uint8_t channel : {TAS58XX_CHANNEL_LEFT, TAS58XX_CHANNEL_RIGHT}) {
    uint32_t &pending = this->biquads_to_write_[channel];
    uint8_t bytes[TAS58XX_BIQUADS_PER_WRITE * TAS58XX_BIQUAD_BYTES];
    uint8_t *out = bytes;
    uint8_t first_bq = 0;
    uint8_t count = 0;
    for (size_t index = 0; index < this->eq_biquad_count_(); index++) {
      const uint32_t mask = uint32_t{1} << index;
      if (!(pending & mask))
        continue;
      const EqBiquad biquad = this->eq_biquad_(index);
      if (count == 0)
        first_bq = biquad.bq[channel];
      // One write holds biquads that follow each other in DSP memory
      if (count == TAS58XX_BIQUADS_PER_WRITE || biquad.bq[channel] != first_bq + count)
        break;
      for (const uint32_t word : this->eq_biquad_words_(biquad))
        out = put_be32(out, word);
      pending &= ~mask;  // A failed write marks every item pending again
      count++;
    }
    if (count != 0)
      return this->write_biquads_(channel, first_bq, bytes, count);
  }
  return true;
}

bool TAS58xx::release_eq_force_mute_() {
  this->eq_force_mute_ = false;
  if (!this->write_ctrl_state_(this->ctrl_state_, this->is_muted_)) {
    this->eq_force_mute_ = true;
    return false;
  }
  ESP_LOGD(TAG, "[0x%02X] EQ written, forced mute released: %s", this->address_,
           this->is_muted_ ? LOG_STR_LITERAL("user mute kept") : LOG_STR_LITERAL("unmuted"));
  return true;
}

void TAS58xx::stop_eq_loop_() {
  this->eq_write_running_ = false;
#ifdef USE_TAS58XX_EQ_HOLD
  // The loop restarts at audio start (output starts muted), at an update() retry, or
  // from set_eq_mode() or a rate change, which start a new ramp wait
  this->eq_ramp_wait_ = false;
#endif
  this->high_freq_.stop();
  this->disable_loop();
}

#ifdef USE_TAS58XX_EQ_MODE
bool TAS58xx::set_eq_mode(bool on) {
  if (this->is_failed())
    return false;
  if (on == this->eq_on_)
    return true;
  // Every DSP biquad is always on: nothing to write, so no mute
  if (this->eq_biquads_always_on_() == this->eq_biquads_left_() + this->eq_biquads_right_()) {
    this->eq_on_ = on;
    return true;
  }
  if (!this->hold_output_for_eq_change_()) {
    ESP_LOGW(TAG, "[0x%02X] EQ mode not changed: mute write failed", this->address_);
    return false;
  }
  this->eq_on_ = on;
  if (this->eq_biquads_always_on_() != 0)
    this->mark_biquads_pending_(false);
  ESP_LOGD(TAG, "[0x%02X] EQ %s requested", this->address_, on ? LOG_STR_LITERAL("on") : LOG_STR_LITERAL("off"));
#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
  this->update_peak_gains_();
#endif
  return on == this->eq_on_;  // An on_value of the peak gain sensors can switch it again
}
#endif
#ifdef USE_TAS58XX_EQ_HOLD
bool TAS58xx::hold_output_for_eq_change_() {
  // The forced mute holds the DSP until loop() writes the change; the mute bit is written even when already set
  const bool forced = this->eq_force_mute_;
  this->eq_force_mute_ = true;
  if (!this->write_ctrl_state_(this->ctrl_state_, this->is_muted_)) {
    this->eq_force_mute_ = forced;
    return false;
  }
  this->eq_ramp_end_ms_ = millis() + this->mute_ramp_ms_();
  this->eq_ramp_wait_ = true;
  this->eq_control_written_ = false;  // Every muted EQ write starts with the EQ control and the first coefficient step
  this->high_freq_.start();
  this->enable_loop();
  return true;
}
uint8_t TAS58xx::mute_ramp_ms_() {
  uint8_t fs_mon;
  if (this->read_byte(TAS58XX_FS_MON, &fs_mon)) {
    switch (fs_mon & TAS58XX_FS_MON_CODE_MASK) {
      case 0x9:
        return MUTE_RAMP_48K_MS;
      case 0xB:
      case 0xD:
        return MUTE_RAMP_96K_MS;
      default:
        break;
    }
  }
  return MUTE_RAMP_WORST_MS;
}
#endif

void TAS58xx::eq_write_failed_(const LogString *message) {
  this->eq_failed_ = true;
  if (message == nullptr) {
    message = this->eq_force_mute_
                  ? LOG_STR("EQ write incomplete: output muted until the EQ is written, retried each update")
                  : LOG_STR("EQ write incomplete: output not muted, retried each update");
  }
  this->status_set_warning(message);
  this->stop_eq_loop_();
}

// Each call writes the EQ control or one block of biquads
void TAS58xx::loop() {
  // Nothing to write and no forced mute to release, or mixer not written yet: stop loop(); write_dsp_() re-enables it
  if ((!this->eq_force_mute_ && !this->eq_pending_()) || !this->levels_written_()) {
    this->stop_eq_loop_();
    return;
  }
#ifdef USE_TAS58XX_EQ_HOLD
  // EQ writes start once the DSP mute ramp has ended, so nothing changes while the sound fades
  // Signed: the cached loop time can be earlier than the millis() taken in set_eq_mode()
  if (this->eq_ramp_wait_) {
    if (static_cast<int32_t>(App.get_loop_component_start_time() - this->eq_ramp_end_ms_) < 0)
      return;
    this->eq_ramp_wait_ = false;
  }
#endif
  // The DSP must be in Play; read state once per set of EQ write loop calls
  uint8_t power_state;
  if (!this->eq_write_running_) {
    if (!this->read_power_state_(power_state)) {
      this->eq_write_failed_();
      return;
    }
    if (!dsp_writable(power_state)) {
      this->stop_eq_loop_();
      return;
    }
#ifdef USE_TAS58XX_EQ_HOLD
    // The mute write failed before: nothing is written until the output is muted
    if (this->eq_failed_ && !this->eq_force_mute_) {
      if (!this->hold_output_for_eq_change_())
        this->eq_write_failed_();
      return;
    }
#endif
    this->eq_write_running_ = true;
  }
  // A failed write keeps the output muted
  if (this->eq_pending_()) {
    if (!this->write_next_eq_item_()) {
      this->return_to_book0_page0_();  // Result unused: a failed select leaves the book and page unknown
      this->mute_for_eq_rewrite_();    // DSP may not have retained earlier EQ writes
      this->eq_write_failed_();
      return;
    }
    if (this->eq_pending_())
      return;  // Next loop call writes the next item

    // Last item written: check the DSP is still in Play
    if (!this->read_power_state_(power_state)) {
      this->mute_for_eq_rewrite_();  // DSP may not have retained the EQ writes
      this->eq_write_failed_();
      return;
    }
    // DSP left Play mode during EQ writes, so prepare to write everything again
    if (!dsp_writable(power_state)) {
      ESP_LOGD(TAG, "[0x%02X] DSP left Play: EQ written again when it returns", this->address_);
      this->mute_for_eq_rewrite_();
      if (this->eq_failed_) {
        this->eq_write_failed_();
      } else {
        this->stop_eq_loop_();
      }
      return;
    }
#ifdef USE_TAS58XX_EQ_MODE
    const char *eq_state = this->eq_on_ ? LOG_STR_LITERAL("on ") : LOG_STR_LITERAL("off ");
#else
    const char *eq_state = LOG_STR_LITERAL("");
#endif
    ESP_LOGD(TAG, "[0x%02X] EQ %swritten: %u left, %u right biquads, DSP at %" PRIu32 " Hz", this->address_, eq_state,
             this->eq_biquads_left_(), this->eq_biquads_right_(), this->dsp_rate_());
  }
#ifdef USE_TAS58XX_TYPED_FILTERS
  if (this->typed_protective_failed_) {
    this->eq_write_failed_(LOG_STR("Protective filter calculation failed at this rate: output muted"));
    return;
  }
#endif
  // A tone filter's change is written without the mute
  if (this->eq_force_mute_ && !this->release_eq_force_mute_()) {
    this->eq_write_failed_(LOG_STR("EQ written, forced mute release failed: output muted, retried each update"));
    return;
  }
  if (this->eq_failed_) {
    this->eq_failed_ = false;
    this->status_clear_warning();
  }
  this->stop_eq_loop_();
}

#endif

void TAS58xx::update() {
  uint8_t power_state{0};
  const bool read_ok = this->read_faults_() && this->read_power_state_(power_state);
  bool eq_failed = false;
#ifdef USE_TAS58XX_DSP_FILTERS
  eq_failed = this->eq_failed_;  // After a failed EQ write, only the forced mute release clears the warning
#endif
  if (!(eq_failed ? this->status_comm_check(read_ok)
                  : this->status_comm_result(read_ok, LOG_STR("Failed to read status"))))
    return;

  if (power_state != this->power_state_) {
    ESP_LOGD(TAG, "[0x%02X] Power state: %s", this->address_, LOG_STR_ARG(power_state_name(power_state)));
    this->power_state_ = power_state;
  }
  // Fallback for speakers that do not call on_audio_started()
  if (dsp_writable(power_state))
    this->write_dsp_();
}

void TAS58xx::dump_config() {
  const LogString *fault_output;
  if (this->fault_output_pin_ == FAULT_OUTPUT_NONE) {
    fault_output = LOG_STR("None");
  } else if (this->fault_output_pin_ >= this->model_->fault_output_pins) {
    fault_output = LOG_STR("Invalid");
  } else {
    fault_output = this->model_->fault_output_name(this->fault_output_pin_);
  }
  ESP_LOGCONFIG(TAG,
                "Audio Amplifier:\n"
                "  Model: %s",
                LOG_STR_ARG(this->model_->name()));
  LOG_I2C_DEVICE(this);
  LOG_PIN("  Enable Pin: ", this->enable_pin_);
  LOG_UPDATE_INTERVAL(this);
  ESP_LOGCONFIG(TAG,
                "  Analog Gain: %.1f dB\n"
                "  DAC Mode: %s\n"
                "  Modulation: %s\n"
                "  Mixer Mode: %s\n"
                "  Volume Range: %.1f dB to %.1f dB\n"
                "  Fault Output: %s",
                this->analog_gain_db_,
                this->dac_mode_ == DAC_MODE_PBTL ? LOG_STR_LITERAL("PBTL") : LOG_STR_LITERAL("BTL"),
                this->modulation_ == MODULATION_1SPW_MODE ? LOG_STR_LITERAL("1SPW") : LOG_STR_LITERAL("BD"),
                LOG_STR_ARG(mixer_mode_name(this->mixer_mode_)), this->volume_min_db_, this->volume_max_db_,
                LOG_STR_ARG(fault_output));
#ifdef USE_TAS58XX_DSP_FILTERS
  if (this->eq_biquad_count_() != 0) {
    if (this->raw_biquads_left_ + this->raw_biquads_right_ > 0) {
      ESP_LOGCONFIG(TAG, "  Raw Biquads: %u left, %u right", this->raw_biquads_left_, this->raw_biquads_right_);
    }
#ifdef USE_TAS58XX_TYPED_FILTERS
    // Shown less the skipped filters' biquads
    uint8_t skipped = 0;
    if (!this->typed_filters_.empty()) {
      uint8_t left = this->typed_left_;
      uint8_t right = this->typed_right_;
      for (size_t i = 0; i < this->typed_filters_.size(); i++) {
        if (this->typed_skipped_ & (1UL << i)) {
          left -= this->typed_filters_[i].bq[TAS58XX_CHANNEL_LEFT] != NO_BQ;
          right -= this->typed_filters_[i].bq[TAS58XX_CHANNEL_RIGHT] != NO_BQ;
          skipped++;
        }
      }
      ESP_LOGCONFIG(TAG, "  Typed Filters: %u left, %u right", left, right);
    }
#endif
#ifdef USE_TAS58XX_EQ_MODE
    if (this->eq_mode_switch_ != nullptr) {
      ESP_LOGCONFIG(TAG, "    Always On: %u", this->eq_biquads_always_on_());
    }
    if (this->ignored_protection_left_ + this->ignored_protection_right_ > 0) {
      ESP_LOGCONFIG(TAG, "    Ignored Protection Checks: %u left, %u right", this->ignored_protection_left_,
                    this->ignored_protection_right_);
    }
#endif
    ESP_LOGCONFIG(TAG, "  DSP Rate: %" PRIu32 " Hz", this->dsp_rate_());
#ifdef USE_TAS58XX_TYPED_FILTERS
    if (skipped != 0) {
      ESP_LOGW(TAG, "  Warning: Typed Filters Skipped: %u (calculation failed, see boot log)", skipped);
    }
#endif
#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
    for (const auto &filter : this->adjustable_filters_) {
      const TypedFilter &row = this->typed_filters_[filter.row_];
      char bqs[32];  // "left BQ14-15, right BQ14-15"
      size_t at = 0;
      for (const uint8_t side : {TAS58XX_CHANNEL_LEFT, TAS58XX_CHANNEL_RIGHT}) {
        if (row.bq[side] == NO_BQ)
          continue;
        at = buf_append_printf(bqs, sizeof(bqs), at, "%s%s BQ%u", at != 0 ? LOG_STR_LITERAL(", ") : LOG_STR_LITERAL(""),
                               side == TAS58XX_CHANNEL_LEFT ? LOG_STR_LITERAL("left") : LOG_STR_LITERAL("right"),
                               row.bq[side] + 1);
        if (filter.sections_ > 1)
          at = buf_append_printf(bqs, sizeof(bqs), at, "-%u", row.bq[side] + filter.sections_);
      }
      // The settings in use: [0] its fixed keys (defaults left out), [1] its controls'
      char settings[2][120]{};
      size_t ends[2]{};
      for (uint8_t i = 0; i < ADJUSTABLE_SETTINGS; i++) {
        const auto setting = static_cast<AdjustableSetting>(i);
        const bool in_controls = filter.controls_ & (1 << i);
        const bool chosen =
            setting == ADJUSTABLE_FILTER_TYPE || (setting == ADJUSTABLE_ALIGNMENT && !filter.alignments_.empty());
        if (!in_controls && !chosen && filter.values_[i] == 0.0f)
          continue;
        char text[SETTING_TEXT_SIZE];
        filter.format_setting_(setting, filter.values_[i], text, sizeof(text));
        ends[in_controls] =
            buf_append_printf(settings[in_controls], sizeof(settings[0]), ends[in_controls], "%s%s",
                              ends[in_controls] != 0 ? LOG_STR_LITERAL(", ") : LOG_STR_LITERAL(""), text);
      }
      if (filter.option_().formula == eq_design::EqFormula::EQ_FORMULA_EQUALIZER_BY_BANDWIDTH) {
        ends[0] = buf_append_printf(settings[0], sizeof(settings[0]), ends[0], "%sbandwidth %g Hz",
                                    ends[0] != 0 ? LOG_STR_LITERAL(", ") : LOG_STR_LITERAL(""), filter.option_().q);
      }
      const bool preset = filter.is_preset_();
      ESP_LOGCONFIG(TAG, "  %s Filter %s: %s (%s), %s; %s%s%s%s%s",
                    preset ? LOG_STR_LITERAL("Preset") : LOG_STR_LITERAL("Adjustable"), filter.id_,
                    LOG_STR_ARG(typed_filter_list(row)), LOG_STR_ARG(typed_filter_channel(row)), bqs, settings[0],
                    ends[0] != 0 ? LOG_STR_LITERAL("; ") : LOG_STR_LITERAL(""),
                    preset ? LOG_STR_LITERAL("") : LOG_STR_LITERAL("controls: "), settings[1],
                    filter.words_set_ ? LOG_STR_LITERAL("; in use: set coefficients") : LOG_STR_LITERAL(""));
      for (const auto &control : this->filter_controls_) {
        if (control.filters & filter.bit_) {
          log_entity_header(
              TAG, "    ",
              LOG_STR_ARG(preset ? LOG_STR("Preset Control") : ControlLabels::get_log_str(control.setting)),
              control.entity);
        }
      }
    }
#endif
  }
#endif
#ifdef USE_BINARY_SENSOR
  LOG_BINARY_SENSOR("  ", "Any Fault", this->have_fault_binary_sensor_);
  for (auto *sensor : this->fault_binary_sensors_) {
    LOG_BINARY_SENSOR("  ", "Fault", sensor);
  }
#endif
#ifdef USE_SWITCH
  LOG_SWITCH("  ", "Activate", this->activate_switch_);
#endif
#ifdef USE_TAS58XX_EQ_MODE
  LOG_SWITCH("  ", "EQ Mode", this->eq_mode_switch_);
#endif
#if defined(USE_TAS58XX_ADJUSTABLE_FILTERS) && defined(USE_SENSOR)
  LOG_SENSOR("  ", "Left Peak Gain", this->left_peak_gain_sensor_);
  LOG_SENSOR("  ", "Right Peak Gain", this->right_peak_gain_sensor_);
#endif
#ifdef USE_SELECT
  LOG_SELECT("  ", "Mixer Mode", this->mixer_mode_select_);
#endif
#if defined(USE_TAS58XX_CHANNEL_VOLUME) && defined(USE_NUMBER)
  LOG_NUMBER("  ", "Left Channel Volume", this->channel_volume_numbers_[TAS58XX_CHANNEL_LEFT]);
  LOG_NUMBER("  ", "Right Channel Volume", this->channel_volume_numbers_[TAS58XX_CHANNEL_RIGHT]);
#endif
#if defined(USE_TAS58XX_CHANNEL_VOLUME) && defined(USE_SWITCH)
  LOG_SWITCH("  ", "Left Channel Silence", this->channel_silence_switches_[TAS58XX_CHANNEL_LEFT]);
  LOG_SWITCH("  ", "Right Channel Silence", this->channel_silence_switches_[TAS58XX_CHANNEL_RIGHT]);
#endif
}

bool TAS58xx::set_mute_(bool muted) {
  if (this->is_failed())
    return false;
#ifdef USE_TAS58XX_DSP_FILTERS
  // The DSP stays muted until the EQ is written; once written the user's mute state is applied
  if (this->eq_force_mute_) {
    // Only log on a change: a media player calls this once per pipeline speaker
    if (!muted && this->is_muted_) {
      ESP_LOGD(TAG, "[0x%02X] Mute forced until all EQ is written", this->address_);
    }
    this->is_muted_ = muted;
    return true;
  }
#endif
  if (!this->write_ctrl_state_(this->ctrl_state_, muted))
    return false;
  this->is_muted_ = muted;
  return true;
}

bool TAS58xx::set_volume(float volume) {
  if (this->is_failed())
    return false;
  float previous = this->volume_;
  this->volume_ = clamp(volume, 0.0f, 1.0f);
  if (!this->write_volume_()) {
    this->volume_ = previous;
    return false;
  }
  return true;
}

bool TAS58xx::write_volume_() {
  // volume 0.0 maps to volume_min_db_, which is only close to silence at -103 dB
  const float volume_db = std::lerp(this->volume_min_db_, this->volume_max_db_, this->volume_);
  const uint8_t dig_vol = static_cast<uint8_t>(
      lroundf(clamp(TAS58XX_DIG_VOL_0DB - volume_db * 2.0f, 0.0f, float{TAS58XX_DIG_VOL_MINUS_103DB})));
  ESP_LOGV(TAG, "Setting volume to 0x%02X", dig_vol);
  return this->return_to_book0_page0_() && this->write_byte(TAS58XX_DIG_VOL, dig_vol);
}

#ifdef USE_SELECT
void TAS58xx::publish_mixer_mode_() {
  if (this->mixer_mode_select_ != nullptr) {
    // Select options start at mono for PBTL
    const uint8_t first_mode = this->dac_mode_ == DAC_MODE_PBTL ? MIXER_MODE_MONO : MIXER_MODE_STEREO;
    this->mixer_mode_select_->publish_state(this->mixer_mode_ - first_mode);
  }
}

void TAS58xx::apply_mixer_mode(MixerMode mixer_mode) {
  if (this->is_failed())
    return;
  // Stereo modes are invalid for PBTL
  if (this->dac_mode_ == DAC_MODE_PBTL && mixer_mode < MIXER_MODE_MONO) {
    ESP_LOGW(TAG, "[0x%02X] Mixer mode %s is not valid for PBTL", this->address_,
             LOG_STR_ARG(mixer_mode_name(mixer_mode)));
    return;
  }
  this->mixer_mode_ = mixer_mode;
  this->mixer_written_ = false;
  this->publish_mixer_mode_();
  this->write_dsp_in_play_();
}
#endif

bool TAS58xx::write_mixer_() {
  uint8_t left_to_left = TAS58XX_MIXER_0DB;
  uint8_t right_to_left = TAS58XX_MIXER_MUTE;
  uint8_t left_to_right = TAS58XX_MIXER_MUTE;
  uint8_t right_to_right = TAS58XX_MIXER_0DB;
  if (this->mixer_mode_ == MIXER_MODE_STEREO_INVERSE) {
    left_to_left = TAS58XX_MIXER_MUTE;
    right_to_left = TAS58XX_MIXER_0DB;
    left_to_right = TAS58XX_MIXER_0DB;
    right_to_right = TAS58XX_MIXER_MUTE;
  } else if (this->mixer_mode_ == MIXER_MODE_MONO) {
    left_to_left = TAS58XX_MIXER_MINUS_6DB;
    right_to_left = TAS58XX_MIXER_MINUS_6DB;
    left_to_right = TAS58XX_MIXER_MINUS_6DB;
    right_to_right = TAS58XX_MIXER_MINUS_6DB;
  } else if (this->mixer_mode_ == MIXER_MODE_LEFT) {
    left_to_right = TAS58XX_MIXER_0DB;
    right_to_right = TAS58XX_MIXER_MUTE;
  } else if (this->mixer_mode_ == MIXER_MODE_RIGHT) {
    left_to_left = TAS58XX_MIXER_MUTE;
    right_to_left = TAS58XX_MIXER_0DB;
  }
  const uint8_t coefficients[4 * TAS58XX_MIXER_COEFFICIENT_SIZE] = {0, left_to_left,  0, 0, 0, right_to_left,  0, 0,
                                                                    0, left_to_right, 0, 0, 0, right_to_right, 0, 0};
  bool ok = this->write_dsp_bytes_(this->model_->mixer_book, this->model_->mixer_page, this->model_->mixer_register,
                                   coefficients, sizeof(coefficients));
  // Always return to book 0 page 0, even after a failed write
  ok = this->return_to_book0_page0_() && ok;
  this->mixer_written_ = ok;
  if (ok) {
    ESP_LOGD(TAG, "[0x%02X] Mixer mode written: %s", this->address_, LOG_STR_ARG(mixer_mode_name(this->mixer_mode_)));
  }
  return ok;
}

#ifdef USE_TAS58XX_CHANNEL_VOLUME
static const LogString *channel_name(uint8_t channel) {
  return channel == TAS58XX_CHANNEL_LEFT ? LOG_STR("Left") : LOG_STR("Right");
}
void TAS58xx::restore_channel_volumes_() {
  for (const uint8_t channel : {TAS58XX_CHANNEL_LEFT, TAS58XX_CHANNEL_RIGHT}) {
#ifdef USE_NUMBER
    if (number::Number *control = this->channel_volume_numbers_[channel]; control != nullptr) {
      this->channel_volume_prefs_[channel] = control->make_entity_preference<float>();
      float saved;
      if (this->channel_volume_prefs_[channel].load(&saved) && saved >= control->traits.get_min_value() &&
          saved <= control->traits.get_max_value())
        this->channel_volume_db_[channel] = saved;
    }
#endif
#ifdef USE_SWITCH
    if (switch_::Switch *control = this->channel_silence_switches_[channel]; control != nullptr)
      this->channel_silent_[channel] = control->get_initial_write_state().value_or(false);
#endif
  }
}
void TAS58xx::publish_channel_volume_(uint8_t channel) {
#ifdef USE_NUMBER
  PUBLISH_STATE(this->channel_volume_numbers_[channel], this->channel_volume_db_[channel]);
#endif
}
void TAS58xx::publish_channel_silence_(uint8_t channel) {
#ifdef USE_SWITCH
  PUBLISH_STATE(this->channel_silence_switches_[channel], this->channel_silent_[channel]);
#endif
}
float TAS58xx::eq_peak_db_(uint8_t channel) const {
#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
  if (!this->adjustable_filters_.empty()) {
    float highest_db = 0.0f;
    for (const bool eq_off : {false, true}) {
      float peak_db, frequency;
      if (eq_off && !this->eq_off_differs_())
        continue;
      if (!this->channel_peak_db_(channel, eq_off, nullptr, peak_db, frequency))
        return INFINITY;
      highest_db = std::max(highest_db, peak_db);
    }
    return highest_db;
  }
#endif
  return this->eq_peak_gain_db_[channel];
}
void TAS58xx::reset_volumes_over_limit_() {
  for (const uint8_t channel : {TAS58XX_CHANNEL_LEFT, TAS58XX_CHANNEL_RIGHT}) {
    const float volume_db = this->channel_volume_db_[channel];
    if (volume_db <= 0.0f)
      continue;
    const float peak_db = this->eq_peak_db_(channel);
    if (peak_db + volume_db <= PEAK_LIMIT_DB)
      continue;
    ESP_LOGW(TAG,
             "[0x%02X] %s channel volume %+.1f dB with its EQ's peak gain of %+.1f dB is above the +24 dB limit: the "
             "volume is back at 0 dB",
             this->address_, LOG_STR_ARG(channel_name(channel)), volume_db, peak_db);
    this->store_channel_volume_(channel, 0.0f);
  }
}
void TAS58xx::store_channel_volume_(uint8_t channel, float volume_db) {
  this->channel_volume_db_[channel] = volume_db;
#ifdef USE_NUMBER
  this->channel_volume_prefs_[channel].save(&volume_db);
#endif
  this->channel_volumes_written_ = false;
}
void TAS58xx::set_channel_volume(uint8_t channel, float volume_db) {
  // Failed, or before setup(), which restores the saved volume
  if (!this->is_ready() || channel >= this->channel_volume_db_.size())
    return;
  // A lower volume, or a cut, is always applied; otherwise the EQ is searched
  float peak_db = 0.0f;
  if (!(volume_db <= std::max(this->channel_volume_db_[channel], 0.0f)))
    peak_db = this->eq_peak_db_(channel);
  if (peak_db + volume_db <= PEAK_LIMIT_DB) {
    this->store_channel_volume_(channel, volume_db);
    this->write_dsp_in_play_();
  } else {
    ESP_LOGW(TAG,
             "[0x%02X] %s channel volume %+.1f dB not applied; with its EQ's peak gain of %+.1f dB it is above the "
             "+24 dB limit",
             this->address_, LOG_STR_ARG(channel_name(channel)), volume_db, peak_db);
  }
  this->publish_channel_volume_(channel);
}
void TAS58xx::set_channel_silence(uint8_t channel, bool silent) {
  if (!this->is_ready() || channel >= this->channel_silent_.size())
    return;
  this->channel_silent_[channel] = silent;
  this->channel_volumes_written_ = false;
  this->write_dsp_in_play_();
  this->publish_channel_silence_(channel);
}
bool TAS58xx::write_channel_volumes_() {
  uint8_t bytes[2 * sizeof(uint32_t)];
  uint8_t *out = bytes;
  for (const uint8_t channel : {TAS58XX_CHANNEL_LEFT, TAS58XX_CHANNEL_RIGHT}) {
    const float gain = this->channel_silent_[channel] ? 0.0f : powf(10.0f, this->channel_volume_db_[channel] / 20.0f);
    out = put_be32(out, static_cast<uint32_t>(lroundf(gain * CHANNEL_VOLUME_0DB)));
  }
  bool ok = this->write_dsp_bytes_(this->model_->channel_volume_book, this->model_->channel_volume_page,
                                   this->model_->channel_volume_register, bytes, sizeof(bytes));
  // Always return to book 0 page 0, even after a failed write
  ok = this->return_to_book0_page0_() && ok;
  this->channel_volumes_written_ = ok;
  if (ok) {
    ESP_LOGD(TAG, "[0x%02X] Channel volumes written: left %+.1f dB%s, right %+.1f dB%s", this->address_,
             this->channel_volume_db_[TAS58XX_CHANNEL_LEFT],
             this->channel_silent_[TAS58XX_CHANNEL_LEFT] ? LOG_STR_LITERAL(" (silent)") : LOG_STR_LITERAL(""),
             this->channel_volume_db_[TAS58XX_CHANNEL_RIGHT],
             this->channel_silent_[TAS58XX_CHANNEL_RIGHT] ? LOG_STR_LITERAL(" (silent)") : LOG_STR_LITERAL(""));
  }
  return ok;
}
#endif

}  // namespace esphome::tas58xx
