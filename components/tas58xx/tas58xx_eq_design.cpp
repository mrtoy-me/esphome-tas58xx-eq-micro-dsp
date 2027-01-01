#include "tas58xx_eq_design.h"

#ifdef USE_TAS58XX_TYPED_FILTERS

#include <micro_dsp_formats.h>

namespace esphome::tas58xx::eq_design {

// The tuning software's Chebyshev ripple
static constexpr double CHEBYSHEV_RIPPLE_DB = 0.5;

// Packs a designed biquad into words; false (words unchanged) if it does not fit as designed
static bool pack_words(const micro_dsp::Biquad &biquad, BiquadWords &words) {
  std::array<uint8_t, micro_dsp::MAX_PACKED_BIQUAD_BYTES> bytes;
  const micro_dsp::PackResult packed = micro_dsp::pack_biquad<micro_dsp::TI_TAS58XX_EQ_FORMAT>(biquad, bytes);
  if (!packed.ok || packed.numerator_scale != 1.0)
    return false;
  // 4 bytes big endian per word
  for (size_t i = 0; i < words.size(); i++) {
    words[i] = static_cast<uint32_t>(bytes[4 * i]) << 24 | static_cast<uint32_t>(bytes[4 * i + 1]) << 16 |
               static_cast<uint32_t>(bytes[4 * i + 2]) << 8 | bytes[4 * i + 3];
  }
  return true;
}

bool design_words(double sample_rate, EqFormula formula, double frequency, double gain_db, double q,
                  BiquadWords &words) {
#if defined(USE_TAS58XX_EQ_GAIN) || defined(USE_TAS58XX_EQ_GAIN_INVERTED)
  // A level, at every frequency
  if (formula == EqFormula::EQ_FORMULA_GAIN || formula == EqFormula::EQ_FORMULA_GAIN_INVERTED) {
    const micro_dsp::DesignResult designed =
        micro_dsp::design_gain_biquad(gain_db, formula == EqFormula::EQ_FORMULA_GAIN_INVERTED);
    return designed.ok && pack_words(designed.biquad, words);
  }
#endif
#ifdef USE_TAS58XX_EQ_ALL_PASS_1_BY_DELAY
  if (formula == EqFormula::EQ_FORMULA_ALL_PASS_1_BY_DELAY) {
    // The corner whose phase at this rate is that of the delay at 0 Hz
    frequency = micro_dsp::all_pass_frequency_from_delay(sample_rate, frequency * 1e-6);
    formula = EqFormula::EQ_FORMULA_ALL_PASS_1;
  }
#endif
  micro_dsp::FilterSettings settings;
  settings.gain_db = gain_db;
  settings.ripple_db = CHEBYSHEV_RIPPLE_DB;
  switch (formula) {
    case EqFormula::EQ_FORMULA_NOTCH:
    case EqFormula::EQ_FORMULA_BAND_PASS:
    case EqFormula::EQ_FORMULA_ALL_PASS_2:
      // Q through the bandwidth frequency / Q, as the tuning software sets these filters
      settings.bandwidth_hz = frequency / q;
      break;
    case EqFormula::EQ_FORMULA_EQUALIZER_BY_BANDWIDTH:
      settings.bandwidth_hz = q;
      break;
    default:
      settings.q = q;
      break;
  }
  // The library gives no design for a formula that is not one of its filter types
  const micro_dsp::DesignResult designed = micro_dsp::design_biquad(
      sample_rate, micro_dsp::TI_TAS58XX_PROFILE, static_cast<micro_dsp::FilterType>(formula), frequency, settings);
  return designed.ok && pack_words(designed.biquad, words);
}

#ifdef USE_TAS58XX_EQ_LINKWITZ_TRANSFORM
bool linkwitz_transform_words(double sample_rate, double f0, double q0, double fp, double qp, BiquadWords &words) {
  const micro_dsp::DesignResult designed = micro_dsp::design_linkwitz_transform(sample_rate, f0, q0, fp, qp);
  return designed.ok && pack_words(designed.biquad, words);
}
#endif

#ifdef USE_TAS58XX_ADJUSTABLE_FILTERS
// The lowest frequency a typed filter takes, where the build's check starts too
static constexpr double PEAK_SEARCH_START_HZ = 5.0;

bool search_peak_db(double sample_rate, std::span<const BiquadWords> chain, float &peak_db, float &frequency) {
  std::array<micro_dsp::Biquad, 15> biquads;
  if (chain.size() > biquads.size())
    return false;
  // 5.27 words: b0 b1 b2 -a1 -a2
  const auto value = [](uint32_t word) { return static_cast<int32_t>(word) / static_cast<double>(1 << 27); };
  for (size_t i = 0; i < chain.size(); i++) {
    const BiquadWords &w = chain[i];
    biquads[i] = {value(w[0]), value(w[1]), value(w[2]), -value(w[3]), -value(w[4])};
  }
  const micro_dsp::PeakResult peak =
      micro_dsp::search_peak_gain_db(sample_rate, std::span<const micro_dsp::Biquad>(biquads.data(), chain.size()),
                                     PEAK_SEARCH_START_HZ, sample_rate / 2, true);
  peak_db = static_cast<float>(peak.gain_db);
  frequency = static_cast<float>(peak.frequency);
  return peak.ok;
}
#endif

}  // namespace esphome::tas58xx::eq_design

#endif
