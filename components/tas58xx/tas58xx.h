#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <initializer_list>
#include <span>

#include "esphome/components/audio_dac/audio_dac.h"
#include "esphome/components/i2c/i2c.h"
#include "esphome/core/component.h"
#include "esphome/core/hal.h"
#include "esphome/core/helpers.h"
#include "esphome/core/log.h"

#ifdef USE_BINARY_SENSOR
#include "esphome/components/binary_sensor/binary_sensor.h"
#endif
#ifdef USE_SELECT
#include "esphome/components/select/select.h"
#endif
#ifdef USE_SWITCH
#include "esphome/components/switch/switch.h"
#endif
#ifdef USE_TAS58XX_TYPED_FILTERS
#include "tas58xx_eq_design.h"
#endif
#if defined(USE_TAS58XX_ADJUSTABLE_FILTERS) || defined(USE_TAS58XX_CHANNEL_VOLUME)
#ifdef USE_NUMBER
#include "esphome/components/number/number.h"
#endif
#include "esphome/core/entity_base.h"
#include "esphome/core/preferences.h"
#endif
#if defined(USE_TAS58XX_ADJUSTABLE_FILTERS) && defined(USE_SENSOR)
#include "esphome/components/sensor/sensor.h"
#endif

namespace esphome::tas58xx {

enum DacMode : uint8_t {
  DAC_MODE_BTL = 0,   // Bridge tied load, two speakers
  DAC_MODE_PBTL = 1,  // Parallel bridge tied load, one speaker
};

/// Output channels: in DSP memory the left channel comes first, then the right
static constexpr uint8_t TAS58XX_CHANNEL_LEFT = 0;
static constexpr uint8_t TAS58XX_CHANNEL_RIGHT = 1;

/// DEVICE_CTRL_1 DAMP_MOD values, the same on all models
enum Modulation : uint8_t {
  MODULATION_BD_MODE = 0,
  MODULATION_1SPW_MODE = 1,
};

enum MixerMode : uint8_t {
  MIXER_MODE_STEREO = 0,
  MIXER_MODE_STEREO_INVERSE,
  MIXER_MODE_MONO,
  MIXER_MODE_LEFT,
  MIXER_MODE_RIGHT,
};

/// Fault binary sensors that map to a single fault bit. Note that ordering is important.
/// The Python FAULT_SENSORS list in binary_sensor.py uses the same names and ordering.
enum FaultSensor : uint8_t {
  // Faults common to TAS5805M and TAS5825M
  FAULT_SENSOR_LEFT_CHANNEL_DC_FAULT,
  FAULT_SENSOR_RIGHT_CHANNEL_DC_FAULT,
  FAULT_SENSOR_LEFT_CHANNEL_OVER_CURRENT,
  FAULT_SENSOR_RIGHT_CHANNEL_OVER_CURRENT,
  FAULT_SENSOR_OTP_CRC_CHECK,
  FAULT_SENSOR_BQ_WRITE_FAILED,
  FAULT_SENSOR_CLOCK_FAULT,
  FAULT_SENSOR_PVDD_OVER_VOLTAGE,
  FAULT_SENSOR_PVDD_UNDER_VOLTAGE,
  FAULT_SENSOR_OVER_TEMP_SHUTDOWN,
  FAULT_SENSOR_OVER_TEMP_WARNING,
  // Faults available for TAS5825M Only
  FAULT_SENSOR_LOAD_EEPROM_ERROR,
  FAULT_SENSOR_RIGHT_CHANNEL_CBC_OVER_CURRENT,
  FAULT_SENSOR_LEFT_CHANNEL_CBC_OVER_CURRENT,
  FAULT_SENSOR_LEFT_CHANNEL_CBC_OVER_CURRENT_WARNING,
  FAULT_SENSOR_RIGHT_CHANNEL_CBC_OVER_CURRENT_WARNING,
  FAULT_SENSOR_OVER_TEMP_146C_WARNING,
  // FAULT_SENSOR_OVER_TEMP_122C_WARNING,
  // FAULT_SENSOR_OVER_TEMP_112C_WARNING,
  FAULT_SENSOR_COUNT,  // keep last
};

// compile time check
static_assert(
    FAULT_SENSOR_COUNT == 17,
    "enum FaultSensor altered: Update FAULT_SENSORS in binary_sensor.py and fault_sensor_bits in each model's cpp");

/// ModelInfo::fault_sensor_bits value for a FaultSensor that the model does not have.
static constexpr uint8_t NO_BIT = 0xFF;
/// fault_output_pin_ value for no fault output
static constexpr uint8_t FAULT_OUTPUT_NONE = 0xFF;

/// Everything that differs between models of the family. One constant instance exists per model, see
/// model_*.cpp, and each TAS58xx instance points to the one for its model.
///
/// Fault bits are packed into a 32 bit word: CHAN_FAULT, GLOBAL_FAULT1, GLOBAL_FAULT2 and OT_WARNING, one byte
/// each, from low to high. A bit index is register * 8 + bit.
struct ModelInfo {
  const LogString *(*name)();
  /// Remainder of the startup sequence, run after the reset, as {register, value} pairs in PROGMEM
  const i2c::I2CRegValue *startup_sequence;
  uint8_t startup_sequence_length;
  /// Location of the four 9.23 fixed point input mixer coefficients: LEFT_TO_LEFT, RIGHT_TO_LEFT, LEFT_TO_RIGHT,
  /// RIGHT_TO_RIGHT
  uint8_t mixer_book;
  uint8_t mixer_page;
  uint8_t mixer_register;
#ifdef USE_TAS58XX_CHANNEL_VOLUME
  /// Location of the left channel's volume, a 9.23 fixed point gain after the EQ; the right channel's follows it
  uint8_t channel_volume_book;
  uint8_t channel_volume_page;
  uint8_t channel_volume_register;
#endif
  /// Faults logged as errors and reported by have_fault
  uint32_t fault_error_mask;
  /// Faults logged as warnings
  uint32_t fault_warning_mask;
  /// Faults that keep the output off until cleared by activate()
  uint32_t fault_output_off_mask;
  /// Faults that stay set after the condition is gone and are cleared after each read
  uint32_t fault_latched_mask;
  const LogString *(*fault_name)(uint8_t index);
  /// Bit index for each FaultSensor, NO_BIT used where the model does not have that fault bit
  uint8_t fault_sensor_bits[FAULT_SENSOR_COUNT];
  /// Number of pins that can report FAULTZ: pin n is selected at 0x61 + n and enabled by bit n of 0x60
  uint8_t fault_output_pins;
  /// Name of FAULTZ pin n, for dump_config
  const LogString *(*fault_output_name)(uint8_t pin);
#ifdef USE_TAS58XX_DSP_FILTERS
  /// First EQ biquad (BQ1 left) in book 0xAA; 15 left then 15 right follow, 20 bytes each
  uint8_t biquad_page;
  uint8_t biquad_register;
  /// Location and length of the EQ control
  uint8_t eq_control_book;
  uint8_t eq_control_page;
  uint8_t eq_control_register;
  uint8_t eq_control_length;
  /// EQ on: unique left/right coefficients, EQ not bypassed
  uint8_t eq_control_on[8];
#ifdef USE_TAS58XX_EQ_MODE
  /// The same with the EQ bypassed: the EQ mode switch's off state when no EQ entry is always on
  uint8_t eq_control_bypass[8];
#endif
#endif
};

#ifdef USE_TAS58XX_DSP_FILTERS
/// Biquads per channel in the EQ; same as BIQUADS_PER_CHANNEL in audio_dac.py
static constexpr uint8_t TAS58XX_BIQUADS_PER_CHANNEL = 15;
/// Raw biquad BQ number for a channel the biquad does not apply to; same as NO_BQ in audio_dac.py
static constexpr uint8_t NO_BQ = 0xFF;

struct RawBiquad {
  std::array<uint32_t, 5> words;
  std::array<uint8_t, 2> bq;  // BQ number per channel (0-14 for BQ1-BQ15), NO_BQ where it does not apply
  bool always_on;             // false: the EQ mode switch turns it off
};

/// One DSP biquad: a raw biquad, or a typed filter's row with its designed words
struct EqBiquad {
  const std::array<uint32_t, 5> &words;
  const std::array<uint8_t, 2> &bq;
  bool always_on;
};
#endif

#ifdef USE_TAS58XX_TYPED_FILTERS
/// A typed filter's design inputs, from codegen (a const table); designed again when the DSP rate changes family
struct TypedFilter {
  const char *name;  // YAML filter_type, for the log
  float frequency;   // Hz, or the delay in us of an all pass set by delay; 0 for a gain filter
  float gain_db;
  float q;                    // Q, or the bandwidth in Hz of an equalizer by bandwidth; 0 where not used
  std::array<uint8_t, 2> bq;  // BQ number per channel, NO_BQ where it does not apply
  eq_design::EqFormula formula;
  bool always_on;   // false: the EQ mode switch turns it off
  bool protective;  // may protect a speaker: the amplifier stays off if it cannot be designed at boot
#ifdef USE_TAS58XX_EQ_LINKWITZ_TRANSFORM
  float target_frequency;  // Linkwitz transform: the box it makes the speaker act as
  float target_q;
#endif
};
#endif

#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
class AdjustableFilter;
class TAS58xx;

/// The YAML filter_type values; a type's formulas are compiled in when the YAML uses it
enum class FilterType : uint8_t {
  FILTER_TYPE_FLAT,
  FILTER_TYPE_EQUALIZER,
  FILTER_TYPE_PEAKING,
  FILTER_TYPE_LOW_SHELF,
  FILTER_TYPE_HIGH_SHELF,
  FILTER_TYPE_BASS_SHELF,
  FILTER_TYPE_TREBLE_SHELF,
  FILTER_TYPE_LOW_PASS,
  FILTER_TYPE_HIGH_PASS,
  FILTER_TYPE_NOTCH,
  FILTER_TYPE_BAND_PASS,
  FILTER_TYPE_ALL_PASS_FIRST_ORDER,
  FILTER_TYPE_ALL_PASS_SECOND_ORDER,
  FILTER_TYPE_GAIN,
  FILTER_TYPE_LINKWITZ_TRANSFORM,
};

/// A low or high pass set by its alignment instead of a Q
enum class Alignment : uint8_t {
  ALIGNMENT_NONE,
  ALIGNMENT_BUTTERWORTH_1,
  ALIGNMENT_BUTTERWORTH_2,
  ALIGNMENT_BUTTERWORTH_4,
  ALIGNMENT_LINKWITZ_RILEY_2,
  ALIGNMENT_LINKWITZ_RILEY_4,
  ALIGNMENT_BESSEL_2,
  ALIGNMENT_CHEBYSHEV_2,
};

/// The settings to change; an empty optional keeps the setting in use
struct FilterChange {
  optional<FilterType> filter_type;
  optional<Alignment> alignment;
  optional<float> frequency;  // Linkwitz transform: the box frequency
  optional<float> gain_db;
  optional<float> q_factor;  // Linkwitz transform: the box Q
  optional<float> distance_mm;
  optional<float> target_frequency;
  optional<float> target_q_factor;
  optional<bool> invert;
#ifdef USE_TAS58XX_PRESET_FILTERS
  optional<uint8_t> preset;  // a preset filter's only setting: the index in its list
#endif
};

/// A FilterChange to fill in, then perform(): AdjustableFilter::make_call(), for the set_filter action
struct FilterCall final : FilterChange {
  explicit FilterCall(AdjustableFilter *filter) : target(filter) {}
  /// As AdjustableFilter::apply()
  bool perform() const;

  AdjustableFilter *target;
};

/// The settings of an adjustable filter's controls: block; the numbers come first
enum AdjustableSetting : uint8_t {
  ADJUSTABLE_GAIN,
  ADJUSTABLE_FREQUENCY,
  ADJUSTABLE_Q_FACTOR,  // 0: each type's own Q
  ADJUSTABLE_DISTANCE,  // mm
  ADJUSTABLE_TARGET_FREQUENCY,
  ADJUSTABLE_TARGET_Q_FACTOR,
  ADJUSTABLE_FILTER_TYPE,  // index in its filter_type list
  ADJUSTABLE_ALIGNMENT,    // index in its alignment list
  ADJUSTABLE_INVERT,       // 0 or 1
  ADJUSTABLE_SETTINGS,
};
/// An adjustable filter's settings in use, fixed ones included, by AdjustableSetting
using AdjustableValues = std::array<float, ADJUSTABLE_SETTINGS>;

/// One type of an adjustable filter's filter_type list (a fixed type is a list of one), or one preset of a preset
/// filter, from codegen
struct FilterOption {
  bool is_preset() const {
#ifdef USE_TAS58XX_PRESET_FILTERS
    return this->sections != nullptr;
#else
    return false;
#endif
  }
  /// The Off option: a preset of flat biquads is not one
  bool is_flat() const { return this->type == FilterType::FILTER_TYPE_FLAT && !this->is_preset(); }

  const char *name;  // YAML filter_type or preset name, for the log
  FilterType type;
  eq_design::EqFormula formula;  // with the filter's fixed keys; a low or high pass set by its Q
  bool muted;                    // not a tone type: a change to or from it is written under the mute
  float q;                       // where the filter states no q_factor; the bandwidth of an equalizer by bandwidth
  float q_min;                   // a q_factor is brought into this range
  float q_max;
  float gain_max_db;  // a gain above it is not applied
#ifdef USE_TAS58XX_PRESET_FILTERS
  const TypedFilter *sections{nullptr};  // a preset: its design inputs, one row per biquad of its filter
#endif
};
/// One alignment of a low or high pass (a fixed alignment is a list of one), from codegen
struct AlignmentOption {
  const char *name;  // YAML alignment, for the log
  Alignment alignment;
  uint8_t sections;  // biquads; the gain is on the first
  std::array<eq_design::EqFormula, 2> formula;
  std::array<float, 2> q;  // where its formula takes one
};
/// The values a number setting takes: its control's range, else the widest of its filter's types
struct SettingRange {
  float min;
  float max;
};

/// A change made to every filter in it or to none: settings, or words designed elsewhere
struct AdjustableChange {
  uint32_t filters{0};   // AdjustableFilter::bit_ of each
  uint16_t settings{0};  // bit per AdjustableSetting that changes
  AdjustableValues values{};
  std::span<const eq_design::BiquadWords> words{};  // not empty: one per biquad of its one filter, no settings
};

/// A typed filter with controls: the settings in use and the lists it chooses from, on one or two rows of the typed
/// filter table (two when it can be 4th order). A preset filter's filter_type list holds its presets
class AdjustableFilter final {
 public:
  AdjustableFilter(TAS58xx *hub, uint8_t index, const char *id, uint8_t row, uint8_t sections, uint16_t controls,
                   std::span<const FilterOption> options, std::span<const AlignmentOption> alignments,
                   const float *start, const SettingRange *ranges)
      : hub_(hub),
        id_(id),
        options_(options),
        alignments_(alignments),
        start_(start),
        ranges_(ranges),
        bit_(1UL << index),
        controls_(controls),
        row_(row),
        sections_(sections) {}
  /// Codegen only: invert_when, a bit per index of source's alignments that flips the polarity
  void set_invert_when(const AdjustableFilter *source, uint8_t alignments) {
    this->invert_source_ = source;
    this->invert_alignments_ = alignments;
  }
  /// Applies every setting in the change, or none: false when a setting is outside the filter's controls: block or
  /// lists or outside its control's range, the design fails, or a channel's peak gain would go above +24 dB
  bool apply(const FilterChange &change);
  FilterCall make_call() { return FilterCall(this); }
#ifdef USE_TAS58XX_PRESET_FILTERS
  /// A preset filter's preset, by its index in the YAML list; false when not applied
  bool set_preset(uint8_t index) { return this->apply({.preset = index}); }
#endif
  /// A filter designed elsewhere (b0 b1 b2 a1 a2, TI sign convention), one set per biquad the filter holds, checked as
  /// a raw biquad. In use, not saved, until the next change of a setting. Not on a preset filter
  bool set_coefficients(std::span<const std::array<float, 5>> coefficients);
  bool set_coefficients(const std::array<float, 5> &coefficients) {
    return this->set_coefficients(std::span<const std::array<float, 5>>(&coefficients, 1));
  }
  bool set_words(std::span<const std::array<uint32_t, 5>> words);
  bool set_words(const std::array<uint32_t, 5> &words) {
    return this->set_words(std::span<const std::array<uint32_t, 5>>(&words, 1));
  }

 protected:
  friend class TAS58xx;
  friend struct FilterControl;
  /// The type with these settings, or with those in use
  const FilterOption &option_(const AdjustableValues &values) const {
    return this->options_[static_cast<size_t>(values[ADJUSTABLE_FILTER_TYPE])];
  }
  const FilterOption &option_() const { return this->option_(this->values_); }
  /// A preset filter: every item of its list is a preset
  bool is_preset_() const { return this->options_[0].is_preset(); }
  /// Turned off: its type in use is flat
  bool is_off_() const { return !this->words_set_ && this->option_().is_flat(); }
  /// False for a type or alignment index that is not in its list, or a number outside the setting's range
  bool takes_(AdjustableSetting setting, float value) const {
    if (setting == ADJUSTABLE_FILTER_TYPE)
      return value >= 0.0f && value < this->options_.size();
    if (setting == ADJUSTABLE_ALIGNMENT)
      return value >= 0.0f && value < this->alignments_.size();
    return setting == ADJUSTABLE_INVERT || (value >= this->ranges_[setting].min && value <= this->ranges_[setting].max);
  }
  /// Its settings with a change made
  AdjustableValues changed_values_(const AdjustableChange &change) const;
  /// Its invert, flipped while the invert_when filter has one of the listed alignments
  bool inverted_(const AdjustableValues &values) const {
    const bool inverted = values[ADJUSTABLE_INVERT] != 0.0f;
    if (this->invert_source_ == nullptr)
      return inverted;
    const auto alignment = static_cast<uint8_t>(this->invert_source_->values_[ADJUSTABLE_ALIGNMENT]);
    return inverted != ((this->invert_alignments_ & (1 << alignment)) != 0);
  }
  /// "gain 12.0 dB", "filter_type high_pass": a setting and its value, as the log shows it
  void format_setting_(AdjustableSetting setting, float value, char *text, size_t size) const;
  /// Every setting of a change, or "coefficients" for words
  void format_change_(const AdjustableChange &change, char *text, size_t size) const;
  /// False (logged) unless there is one set of coefficients or words per biquad, and on a preset filter
  bool has_biquads_(size_t count) const;
  bool at_start_() const {
    return !this->words_set_ && std::equal(this->values_.begin(), this->values_.end(), this->start_);
  }
  void restart_() {
    std::copy_n(this->start_, ADJUSTABLE_SETTINGS, this->values_.begin());
    this->words_set_ = false;
  }
  TAS58xx *hub_;
  const char *id_;  // YAML id, for the log
  std::span<const FilterOption> options_;
  std::span<const AlignmentOption> alignments_;  // empty: no alignment
  const float *start_;                           // the settings at boot, by AdjustableSetting
  const SettingRange *ranges_;                   // of the number settings, by AdjustableSetting
  AdjustableValues values_{};
  const AdjustableFilter *invert_source_{nullptr};
  uint32_t bit_;       // it in a control's and a change's filters
  uint16_t controls_;  // bit per AdjustableSetting in its controls: block
  uint8_t invert_alignments_{0};
  uint8_t row_;            // its first row of the typed filter table
  uint8_t sections_;       // its rows and DSP biquads
  bool words_set_{false};  // set_words()'s words are in use, at either DSP rate, not a design of the settings
};
#ifdef USE_TAS58XX_PRESET_FILTERS
using PresetFilter = AdjustableFilter;
#endif

enum ControlKind : uint8_t {
  CONTROL_NUMBER,
  CONTROL_SELECT,
  CONTROL_SWITCH,
};
/// A control of a setting of one or several adjustable filters, and its saved value
struct FilterControl {
  /// Shows its first filter's value in use
  void publish() const;

  EntityBase *entity;
  AdjustableFilter *filter;  // the first listed
  ESPPreferenceObject pref;
  uint32_t restore_key;
  uint32_t filters;  // AdjustableFilter::bit_ of each
  AdjustableSetting setting;
  ControlKind kind;
};
#endif

#ifdef USE_TAS58XX_TAS5805M
extern const ModelInfo TAS5805M_MODEL;
#endif
#ifdef USE_TAS58XX_TAS5825M
extern const ModelInfo TAS5825M_MODEL;
#endif

class TAS58xx : public audio_dac::AudioDac, public PollingComponent, public i2c::I2CDevice {
 public:
  explicit TAS58xx(const ModelInfo *model) : model_(model) {}

  void setup() override;
  void dump_config() override;
  float get_setup_priority() const override { return setup_priority::IO; }
  void update() override;
#ifdef USE_TAS58XX_DSP_FILTERS
  /// Writes pending EQ items in Play, one per call; disabled while nothing is pending
  void loop() override;
  /// Codegen only: the raw biquads, a table in flash
  void set_raw_biquads(std::span<const RawBiquad> biquads) { this->raw_biquads_ = biquads; }
  /// Codegen only: DSP biquads used on each channel, and how many of them are always on
  void set_raw_biquad_counts(uint8_t left, uint8_t right, [[maybe_unused]] uint8_t always_on) {
    this->raw_biquads_left_ = left;
    this->raw_biquads_right_ = right;
#ifdef USE_TAS58XX_EQ_MODE
    this->raw_biquads_always_on_ = always_on;
#endif
  }
#ifdef USE_TAS58XX_TYPED_FILTERS
  /// Codegen only: the typed filters, a table in flash, and storage for the words setup() designs, one per row
  void set_typed_filters(const TypedFilter *filters, std::span<eq_design::BiquadWords> storage) {
    this->typed_filters_ = {filters, storage.size()};
    this->typed_words_.init(storage);
  }
#endif
#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
  /// Codegen only: storage for the adjustable filters, before add_adjustable_filter
  void set_adjustable_filter_storage(std::span<AdjustableFilter> storage) { this->adjustable_filters_.init(storage); }
  /// Codegen only: a typed filter with controls, at its rows of the typed filter table; the tables outlive it
  AdjustableFilter *add_adjustable_filter(const char *id, uint8_t row, uint8_t sections, uint16_t controls,
                                          std::span<const FilterOption> options,
                                          std::span<const AlignmentOption> alignments, const float *start,
                                          const SettingRange *ranges) {
    return this->adjustable_filters_.emplace_back(this, static_cast<uint8_t>(this->adjustable_filters_.size()), id, row,
                                                  sections, controls, options, alignments, start, ranges);
  }
  /// Codegen only: storage for the controls, before add_filter_control
  void set_filter_control_storage(std::span<FilterControl> storage) { this->filter_controls_.init(storage); }
  /// Codegen only: a control of a setting of one or several filters, and the key its value is saved under
  void add_filter_control(EntityBase *entity, std::initializer_list<AdjustableFilter *> filters,
                          AdjustableSetting setting, ControlKind kind, uint32_t restore_key);
  /// Codegen only: a control's change of each of its filters or of none, designed and checked at once; loop() writes
  /// it. The control shows the value in use, whether this one was applied or not
#ifdef USE_NUMBER
  void set_filter_value(number::Number *control, float value) { this->apply_control_(control, value); }
#endif
#ifdef USE_SELECT
  void set_filter_option(select::Select *control, size_t index) {
    this->apply_control_(control, static_cast<float>(index));
  }
#endif
#ifdef USE_SWITCH
  /// A filter_type switch's on is its list's other type, off is flat
  void set_filter_state(switch_::Switch *control, bool state) { this->apply_control_(control, state); }
#endif
  /// A channel's peak gain (TAS58XX_CHANNEL_LEFT or _RIGHT) from 5 Hz to half the DSP rate along its biquads, after the
  /// last change; NAN before the first
  float get_peak_gain_db(uint8_t channel) const {
    return channel < this->peak_gain_db_.size() ? this->peak_gain_db_[channel] : NAN;
  }
#ifdef USE_SENSOR
  SUB_SENSOR(left_peak_gain)
  SUB_SENSOR(right_peak_gain)
#endif
#endif
#ifdef USE_TAS58XX_EQ_MODE
  SUB_SWITCH(eq_mode)
  /// Codegen only: DSP biquads per channel of while_eq_on entries that ignore_eq_protection_checks lets in
  void set_ignored_protection_counts(uint8_t left, uint8_t right) {
    this->ignored_protection_left_ = left;
    this->ignored_protection_right_ = right;
  }
  /// The EQ mode switch: off bypasses the EQ, or writes flat biquads in place of the ones not always on. Written in
  /// Play under the mute; false if the mode in use after it is not this one, as when the mute write failed
  bool set_eq_mode(bool on);
#endif
#endif
#ifdef USE_TAS58XX_CHANNEL_VOLUME
  /// Codegen only: each channel's highest peak gain along its fixed EQ, at either DSP rate and with the EQ mode on or
  /// off; with adjustable filters the device searches it instead
  void set_eq_peak_gains(float left_db, float right_db) { this->eq_peak_gain_db_ = {left_db, right_db}; }
#ifdef USE_NUMBER
  void set_channel_volume_number(uint8_t channel, number::Number *control) {
    this->channel_volume_numbers_[channel] = control;
    this->channel_volumes_used_ = true;
  }
#endif
#ifdef USE_SWITCH
  void set_channel_silence_switch(uint8_t channel, switch_::Switch *control) {
    this->channel_silence_switches_[channel] = control;
    this->channel_volumes_used_ = true;
  }
#endif
  /// A channel's volume after its EQ, saved; written at once in Play, otherwise when audio starts. Not applied (logged,
  /// its number shows the volume in use) if the EQ's peak gain plus the volume would be above +24 dB
  void set_channel_volume(uint8_t channel, float volume_db);
  /// Silences a channel after its EQ; its volume is kept, and written back when the silence ends
  void set_channel_silence(uint8_t channel, bool silent);
#endif

  /// Clear faults, leave deep sleep and switch to play; the device waits in Hi-Z until an I2S clock is present.
  /// This is also how the output is restarted after a DC or over current fault.
  void activate();
  /// Switch to deep sleep, the lowest power state that keeps I2C and the DSP running.
  void deactivate();

  bool set_mute_off() override { return this->set_mute_(false); }
  bool set_mute_on() override { return this->set_mute_(true); }
  bool set_volume(float volume) override;

  /// The user's mute; while the EQ is being written the chip stays muted whatever this says
  bool is_muted() override { return this->is_muted_; }
  float volume() override { return this->volume_; }

  void on_audio_started() override;
#ifdef USE_TAS58XX_DSP_FILTERS
  /// Speaker calls this once its clocks run: stores the DSP rate, then does what on_audio_started() does; a change of
  /// rate family designs the typed filters again, written under the mute
  void on_audio_started(uint32_t sample_rate) override;
#endif

  void set_enable_pin(GPIOPin *enable_pin) { this->enable_pin_ = enable_pin; }
  void set_analog_gain(float analog_gain_db) { this->analog_gain_db_ = analog_gain_db; }
  void set_dac_mode(DacMode dac_mode) { this->dac_mode_ = dac_mode; }
  /// pin: 0 to 2 for GPIOn on TAS5825M, 0 for ADR on TAS5805M; leave unset for no fault output
  void set_fault_output(uint8_t pin) { this->fault_output_pin_ = pin; }
  void set_mixer_mode(MixerMode mixer_mode) { this->mixer_mode_ = mixer_mode; }
  void set_modulation(Modulation modulation) { this->modulation_ = modulation; }
  void set_volume_min_db(float volume_min_db) { this->volume_min_db_ = volume_min_db; }
  void set_volume_max_db(float volume_max_db) { this->volume_max_db_ = volume_max_db; }

#ifdef USE_SELECT
  SUB_SELECT(mixer_mode)
  /// Change input mixer; except if invalid for dac_mode. Written immediately if playing, otherwise when audio starts
  void apply_mixer_mode(MixerMode mixer_mode);
#endif

#ifdef USE_BINARY_SENSOR
  SUB_BINARY_SENSOR(have_fault)
  void set_fault_binary_sensor(FaultSensor fault, binary_sensor::BinarySensor *sensor) {
    this->fault_binary_sensors_[fault] = sensor;
  }
#endif
#ifdef USE_SWITCH
  SUB_SWITCH(activate)
  /// The activate switch: on activates the amplifier (play), off puts it into deep sleep
  void set_active(bool active) {
    if (active) {
      this->activate();
    } else {
      this->deactivate();
    }
  }
#endif

 protected:
  /// Publish the activate switch state, if there is one
  void publish_active_(bool active);
  bool select_book_page_(uint8_t book, uint8_t page);
  /// Write bytes at book / page / register, continuing on the next page at 0x08 past 0x7F. Selects the book and page
  /// only when they change and leaves them selected; the control register accesses below select book 0 page 0 first.
  bool write_dsp_bytes_(uint8_t book, uint8_t page, uint8_t reg, const uint8_t *data, uint8_t length);
  /// Select book 0 page 0; no writes if already selected
  bool return_to_book0_page0_();
  bool init_();
  bool write_ctrl_state_(uint8_t state, bool muted);
  bool set_mute_(bool muted);
  bool write_volume_();
  bool write_mixer_();
  bool read_faults_();
  /// Read POWER_STATE, masked to device state; false if select or read failed
  bool read_power_state_(uint8_t &power_state);
  /// Write DSP settings not written since last reset; call only while DSP is writable
  void write_dsp_();
  /// write_dsp_() if the DSP is in Play; otherwise audio start or update() writes them
  void write_dsp_in_play_();
#ifdef USE_TAS58XX_CHANNEL_VOLUME
  /// At boot, before the first write: each number's saved volume and each switch's state from its restore mode
  void restore_channel_volumes_();
  void publish_channel_volume_(uint8_t channel);
  void publish_channel_silence_(uint8_t channel);
  /// Keeps and saves a channel's volume, pending
  void store_channel_volume_(uint8_t channel, float volume_db);
  bool write_channel_volumes_();
  /// A channel's highest peak gain along its EQ, at least 0 dB: at the DSP rate with the EQ mode on or off
  float eq_peak_db_(uint8_t channel) const;
  /// At boot and on a change of rate family: a channel above +24 dB with its volume goes back to 0 dB (saved), with a
  /// warning. The caller publishes
  void reset_volumes_over_limit_();
#endif
#ifdef USE_SELECT
  /// Show current mixer mode on mixer mode select
  void publish_mixer_mode_();
#endif
#ifdef USE_TAS58XX_DSP_FILTERS
  /// Mark EQ control and every biquad pending, after a reset
  void mark_eq_pending_();
  /// As mark_eq_pending_(), after a write that was not complete: also mutes an output that plays
  void mute_for_eq_rewrite_();
  /// Mark biquads pending: every one, or only those the EQ mode switch turns off
  void mark_biquads_pending_(bool include_always_on);
  void mark_biquad_pending_(size_t index);
  /// Audio restart or deep sleep during EQ write: write all EQ again once loop() sees Play
  void restart_eq_write_();
  bool eq_pending_() const;
  /// The mixer and the channel volumes are written: the EQ, and the release of its forced mute, wait for them
  bool levels_written_() const {
#ifdef USE_TAS58XX_CHANNEL_VOLUME
    return this->mixer_written_ && this->channel_volumes_written_;
#else
    return this->mixer_written_;
#endif
  }
  /// The EQ control bytes for the current EQ mode
  const uint8_t *eq_control_bytes_() const;
  /// DSP biquads: the raw biquads, then the typed filters' rows, each channel's in DSP order
  size_t eq_biquad_count_() const;
  EqBiquad eq_biquad_(size_t index) const;
  /// A biquad's words for current EQ mode: its own, or flat when the EQ mode switch has turned it off
  const std::array<uint32_t, 5> &eq_biquad_words_(const EqBiquad &biquad) const;
  /// Write next pending EQ item (the EQ control, or up to 5 biquads of one channel); false if the write failed
  bool write_next_eq_item_();
  /// Page and register of a biquad: channel TAS58XX_CHANNEL_LEFT or _RIGHT; BQ 0-14
  void biquad_location_(uint8_t channel, uint8_t bq, uint8_t &page, uint8_t &reg) const;
  /// Write count biquads from first_bq on; false if the write failed or the DSP reports a failed biquad write
  bool write_biquads_(uint8_t channel, uint8_t first_bq, const uint8_t *bytes, uint8_t count);
  /// Release the forced EQ mute after the last EQ write: the DSP now follows the user's mute state
  bool release_eq_force_mute_();
  /// Set the warning status (default: EQ write incomplete) and stop the loop; a forced mute stays
  void eq_write_failed_(const LogString *message = nullptr);
  void stop_eq_loop_();
#ifdef USE_TAS58XX_EQ_HOLD
  /// Time the mute ramp needs from full volume at the input rate read from FS_MON; worst case if the read fails
  uint8_t mute_ramp_ms_();
  /// Mute the output until loop() has written the pending EQ change; false if the mute write failed
  bool hold_output_for_eq_change_();
#endif
  /// 88200 or 96000
  uint32_t dsp_rate_() const;
  /// Once: biquads designed for 96 kHz are in use with the DSP at 88.2 kHz
  void warn_raw_at_88k_();
  // DSP biquads written on each channel, raw biquads and typed filters
  uint8_t eq_biquads_left_() const;
  uint8_t eq_biquads_right_() const;
#ifdef USE_TAS58XX_EQ_MODE
  uint8_t eq_biquads_always_on_() const;
#endif
#ifdef USE_TAS58XX_TYPED_FILTERS
  /// Design every typed filter at the DSP rate into its words, flat where it fails (logged); after boot each is marked
  /// pending. False if a protective filter failed
  bool design_typed_filters_(bool boot);
  /// A change of DSP rate family: design the typed filters again and write them under the mute
  void redesign_typed_filters_();
#endif
#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
  friend class AdjustableFilter;
  /// A control's change; the control shows the value in use after it
  void apply_control_(const EntityBase *entity, float value);
  /// A change designed and checked for every filter in it, then made; false (logged) if made to none. The controls of
  /// the changed settings save them, and show them
  bool apply_change_(const AdjustableChange &change);
  /// False (logged) if a filter cannot take a change: outside its controls:, lists or ranges, not a design, or words
  /// that a raw biquad may not have
  bool takes_change_(const AdjustableFilter &filter, const AdjustableChange &change) const;
  /// The +24 dB check of each channel a change is on; the peak gains of the EQ state in use go in peak_gain_db
  bool change_fits_(const AdjustableChange &change, std::array<float, 2> &peak_gain_db) const;
  void log_not_applied_(const AdjustableFilter &filter, const char *change, const char *reason) const;
  /// One biquad of an adjustable filter designed at the DSP rate with these settings, flat after its alignment's last
  /// section; false, and flat, if that fails
  bool design_section_(const AdjustableFilter &filter, const AdjustableValues &values, uint8_t section,
                       eq_design::BiquadWords &words) const;
  /// One biquad of a changed filter: as design_section_(), or the words of the change
  bool design_change_(const AdjustableFilter &filter, const AdjustableChange &change, uint8_t section,
                      eq_design::BiquadWords &words) const;
  /// False when a change gives a filter the biquads it has already
  bool changes_words_(const AdjustableFilter &filter, const AdjustableChange &change) const;
  /// The filter that holds a typed filter table row, nullptr for a fixed filter's
  const AdjustableFilter *adjustable_at_(size_t row) const;
  /// False while the EQ switch has its biquads flat: set_eq_mode() writes their words
  bool adjustable_written_(const AdjustableFilter &filter) const;
  /// One of its biquads takes these words, pending where they are written
  void store_adjustable_(const AdjustableFilter &filter, uint8_t section, const eq_design::BiquadWords &words);
  /// Its biquads designed again with the settings in use, flat if that fails (a fault in the design code only); words
  /// set as they are stay
  void redesign_adjustable_(const AdjustableFilter &filter);
  /// Highest level along a channel's biquads at the DSP rate, with a change made (none: nullptr); eq_off: the
  /// while_eq_on biquads flat. False if it cannot be searched
  bool channel_peak_db_(uint8_t channel, bool eq_off, const AdjustableChange *change, float &peak_db,
                        float &frequency) const;
  /// What a channel's volume adds to its peak gain in the +24 dB check: a cut adds nothing
  float channel_boost_db_([[maybe_unused]] uint8_t channel) const {
#ifdef USE_TAS58XX_CHANNEL_VOLUME
    return std::max(this->channel_volume_db_[channel], 0.0f);
#else
    return 0.0f;
#endif
  }
  /// With the EQ off the while_eq_on biquads are flat: a second state to check when some biquads are not always on
  bool eq_off_differs_() const;
  /// The EQ mode switch has the while_eq_on biquads flat
  bool eq_off_in_use_() const;
  /// Each channel's peak gain searched again (boot, a change of DSP rate family or of the EQ mode)
  void update_peak_gains_();
  /// Keeps each channel's peak gain, and publishes the ones that changed
  void set_peak_gains_(const std::array<float, 2> &peak_gain_db);
  /// At boot and on a change of rate family: a channel above +24 dB with the settings in use starts its adjustable
  /// filters again at their starting values (saved), with a warning. The caller publishes: returns the filters' bits
  uint32_t reset_filters_over_limit_();
#endif

  std::span<const RawBiquad> raw_biquads_;
  std::array<uint32_t, 2> biquads_to_write_{};  // Per channel, one bit for each DSP biquad, by its eq_biquad_() index
#ifdef USE_TAS58XX_TYPED_FILTERS
  std::span<const TypedFilter> typed_filters_;
  StaticFixedVector<eq_design::BiquadWords> typed_words_;  // By row of typed_filters_, designed at the DSP rate
  uint32_t typed_skipped_{0};  // Bit per typed filter: a tone filter that could not be designed, written flat
#endif
#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
  StaticFixedVector<AdjustableFilter> adjustable_filters_;
  StaticFixedVector<FilterControl> filter_controls_;
  std::array<float, 2> peak_gain_db_{NAN, NAN};  // per channel
#endif
#ifdef USE_TAS58XX_EQ_HOLD
  uint32_t eq_ramp_end_ms_{0};  // EQ writes wait until here for the mute ramp to end
#endif
#endif

  const ModelInfo *model_;
  GPIOPin *enable_pin_{nullptr};
#ifdef USE_BINARY_SENSOR
  std::array<binary_sensor::BinarySensor *, FAULT_SENSOR_COUNT> fault_binary_sensors_{};
#endif
#ifdef USE_TAS58XX_CHANNEL_VOLUME
  // Per channel
#ifdef USE_NUMBER
  std::array<number::Number *, 2> channel_volume_numbers_{};
  std::array<ESPPreferenceObject, 2> channel_volume_prefs_{};
#endif
#ifdef USE_SWITCH
  std::array<switch_::Switch *, 2> channel_silence_switches_{};
#endif
  std::array<float, 2> channel_volume_db_{};
  std::array<float, 2> eq_peak_gain_db_{};
  std::array<bool, 2> channel_silent_{};
  bool channel_volumes_used_{false};  // This amplifier has one of the entities; otherwise its volumes are not written
  bool channel_volumes_written_{false};
#endif
  float volume_{0};
  float analog_gain_db_{-15.5f};
  float volume_min_db_{-103.0f};
  float volume_max_db_{24.0f};
  uint32_t logged_faults_{0};  // Fault bits as last logged, packed like the fault masks
  DacMode dac_mode_{DAC_MODE_BTL};
  uint8_t fault_output_pin_{FAULT_OUTPUT_NONE};  // No fault output: the pin keeps its power on state
  MixerMode mixer_mode_{MIXER_MODE_STEREO};
  Modulation modulation_{MODULATION_BD_MODE};
  uint8_t ctrl_state_{0};
  uint8_t power_state_{0xFF};  // Last POWER_STATE seen by update(), 0xFF until the first read
  uint8_t selected_book_{0};   // Book and page last selected; 0xFF when unknown after a failed write
  uint8_t selected_page_{0};
  bool mixer_written_{false};  // False while mixer write is pending
#ifdef USE_TAS58XX_DSP_FILTERS
  HighFrequencyLoopRequester high_freq_;  // Fast loop while EQ items are pending
  uint8_t raw_biquads_left_{0};           // DSP biquads used per channel, from codegen
  uint8_t raw_biquads_right_{0};
  bool eq_control_written_{false};
  bool eq_force_mute_{false};     // Output muted until every EQ write has succeeded
  bool eq_failed_{false};         // An EQ write failed: its warning stays until the EQ is written
  bool eq_write_running_{false};  // An EQ write run is in progress; the power state was read at its start
  bool dsp_88k_{false};           // DSP at 88.2 kHz (44.1 kHz family input), else at 96 kHz
  bool dsp_88k_warned_{false};    // The raw biquad warning at 88.2 kHz was logged
#ifdef USE_TAS58XX_TYPED_FILTERS
  uint8_t typed_left_{0};  // DSP biquads used per channel by typed filters
  uint8_t typed_right_{0};
  uint8_t typed_always_on_{0};           // and how many of them are always on
  bool typed_protective_failed_{false};  // A protective filter could not be designed at this rate: output muted
#endif
#ifdef USE_TAS58XX_EQ_HOLD
  bool eq_ramp_wait_{false};  // Mute ramp wait active
#endif
#ifdef USE_TAS58XX_EQ_MODE
  bool eq_on_{true};                  // EQ mode switch state; on at every boot
  uint8_t raw_biquads_always_on_{0};  // 0: EQ off bypasses the EQ instead of writing flat biquads
  uint8_t ignored_protection_left_{0};
  uint8_t ignored_protection_right_{0};
#endif
#endif
};

}  // namespace esphome::tas58xx
