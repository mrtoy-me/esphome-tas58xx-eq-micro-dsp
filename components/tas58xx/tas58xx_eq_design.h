#pragma once

#include "esphome/core/defines.h"

#ifdef USE_TAS58XX_TYPED_FILTERS

#include <array>
#include <cstdint>
#include <span>

#include <micro_dsp.h>

// Typed filter design at the DSP rate and packing into its 5.27 words, with the micro-dsp library
namespace esphome::tas58xx::eq_design {

/// The value of a formula that is one of micro-dsp's filter types
constexpr uint8_t library_type(micro_dsp::FilterType type) { return static_cast<uint8_t>(type); }

/// How a filter is designed, and its inputs besides the frequency: micro-dsp's filter types, which its micro_dsp.h
/// describes, then the formulas that are not one of them
enum class EqFormula : uint8_t {
  // gain, q
  EQ_FORMULA_EQUALIZER_BY_Q = library_type(micro_dsp::FilterType::FILTER_TYPE_EQUALIZER_BY_Q),
  EQ_FORMULA_PEAKING_EQ = library_type(micro_dsp::FilterType::FILTER_TYPE_PEAKING_EQ),
  EQ_FORMULA_LOW_SHELF = library_type(micro_dsp::FilterType::FILTER_TYPE_LOW_SHELF),
  EQ_FORMULA_HIGH_SHELF = library_type(micro_dsp::FilterType::FILTER_TYPE_HIGH_SHELF),
  EQ_FORMULA_VARIABLE_Q_LOW_PASS_2 = library_type(micro_dsp::FilterType::FILTER_TYPE_VARIABLE_Q_LOW_PASS_2),
  EQ_FORMULA_VARIABLE_Q_HIGH_PASS_2 = library_type(micro_dsp::FilterType::FILTER_TYPE_VARIABLE_Q_HIGH_PASS_2),
  // gain, q as the bandwidth in Hz
  EQ_FORMULA_EQUALIZER_BY_BANDWIDTH = library_type(micro_dsp::FilterType::FILTER_TYPE_EQUALIZER_BY_BANDWIDTH),
  // gain
  EQ_FORMULA_BASS_SHELF = library_type(micro_dsp::FilterType::FILTER_TYPE_BASS_SHELF),
  EQ_FORMULA_TREBLE_SHELF = library_type(micro_dsp::FilterType::FILTER_TYPE_TREBLE_SHELF),
  EQ_FORMULA_BUTTERWORTH_LOW_PASS_1 = library_type(micro_dsp::FilterType::FILTER_TYPE_BUTTERWORTH_LOW_PASS_1),
  EQ_FORMULA_BUTTERWORTH_HIGH_PASS_1 = library_type(micro_dsp::FilterType::FILTER_TYPE_BUTTERWORTH_HIGH_PASS_1),
  EQ_FORMULA_BUTTERWORTH_LOW_PASS_2 = library_type(micro_dsp::FilterType::FILTER_TYPE_BUTTERWORTH_LOW_PASS_2),
  EQ_FORMULA_BUTTERWORTH_HIGH_PASS_2 = library_type(micro_dsp::FilterType::FILTER_TYPE_BUTTERWORTH_HIGH_PASS_2),
  EQ_FORMULA_LINKWITZ_RILEY_LOW_PASS_2 = library_type(micro_dsp::FilterType::FILTER_TYPE_LINKWITZ_RILEY_LOW_PASS_2),
  EQ_FORMULA_LINKWITZ_RILEY_HIGH_PASS_2 = library_type(micro_dsp::FilterType::FILTER_TYPE_LINKWITZ_RILEY_HIGH_PASS_2),
  EQ_FORMULA_BESSEL_LOW_PASS_2 = library_type(micro_dsp::FilterType::FILTER_TYPE_BESSEL_LOW_PASS_2),
  EQ_FORMULA_BESSEL_HIGH_PASS_2 = library_type(micro_dsp::FilterType::FILTER_TYPE_BESSEL_HIGH_PASS_2),
  EQ_FORMULA_CHEBYSHEV_LOW_PASS_2 = library_type(micro_dsp::FilterType::FILTER_TYPE_CHEBYSHEV_LOW_PASS_2),
  EQ_FORMULA_CHEBYSHEV_HIGH_PASS_2 = library_type(micro_dsp::FilterType::FILTER_TYPE_CHEBYSHEV_HIGH_PASS_2),
  // q, designed as the bandwidth frequency / q
  EQ_FORMULA_NOTCH = library_type(micro_dsp::FilterType::FILTER_TYPE_NOTCH),
  EQ_FORMULA_BAND_PASS = library_type(micro_dsp::FilterType::FILTER_TYPE_BAND_PASS),
  EQ_FORMULA_ALL_PASS_2 = library_type(micro_dsp::FilterType::FILTER_TYPE_ALL_PASS_2),
  // the frequency alone
  EQ_FORMULA_ALL_PASS_1 = library_type(micro_dsp::FilterType::FILTER_TYPE_ALL_PASS_1),
  // Not filter types of the library
  EQ_FORMULA_ALL_PASS_1_BY_DELAY = 0x80,  // frequency as a delay in us: the 1st order all pass of that delay at 0 Hz
  EQ_FORMULA_LINKWITZ_TRANSFORM,          // q and the target: linkwitz_transform_words()
  EQ_FORMULA_GAIN,                        // gain: b0 = 10^(gain / 20), no frequency
  EQ_FORMULA_GAIN_INVERTED,               // gain: b0 = -10^(gain / 20), no frequency
};

/// The five 5.27 words in the DSP's order b0, b1, b2, -a1, -a2
using BiquadWords = std::array<uint32_t, 5>;

/// Designs a filter at sample_rate into the DSP's words, with the inputs EqFormula gives per formula. False (words
/// unchanged) if it cannot be designed, or packed without lowering its level
bool design_words(double sample_rate, EqFormula formula, double frequency, double gain_db, double q,
                  BiquadWords &words);

#ifdef USE_TAS58XX_EQ_LINKWITZ_TRANSFORM
/// Designs at sample_rate the Linkwitz transform that makes a sealed box with resonance f0 and Q q0 act as one with
/// fp and qp, and packs it; false (words unchanged) as design_words()
bool linkwitz_transform_words(double sample_rate, double f0, double q0, double fp, double qp, BiquadWords &words);
#endif

#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
/// Highest level along biquads in DSP order (at the input or after any of them; flat ones left out) from 5 Hz to half
/// the sample rate, and where; false for more than 15 biquads or one that is not stable
bool search_peak_db(double sample_rate, std::span<const BiquadWords> chain, float &peak_db, float &frequency);
#endif

}  // namespace esphome::tas58xx::eq_design

#endif
