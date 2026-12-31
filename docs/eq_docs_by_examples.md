# tas58xx EQ component: docs by examples

This guide is for trying the features of the tas58xx EQ component on a TAS5805M or TAS5825M. Each feature has a short
explanation and an example to run. The full list of options is in the [tas58xx EQ component reference](tas58xx.md), and
each section links to its part of it.

| Topic | Sections |
|---|---|
| Filters given by `coefficients` or `words` | [Raw biquads](#raw-biquads) |
| EQ on and off | [EQ switch](#eq-switch) |
| Level and sample rate | [Headroom check](#headroom-check) and [DSP rate](#dsp-rate) |
| Basic filters | [Tone filters](#tone-filters), [low and high pass](#low-pass-and-high-pass), [gain and polarity](#gain-and-polarity) |
| More filter types | [Alignments](#alignments), [notch and band pass](#notch-and-band-pass), [bass and treble shelf](#bass-and-treble-shelf), [equalizer by bandwidth](#equalizer-by-bandwidth), [all pass](#all-pass) |
| Crossover building blocks | [Fourth order crossover](#fourth-order-crossover), [delay](#delay), [Linkwitz transform](#linkwitz-transform) |
| Adjustable gain | [Adjustable gain](#adjustable-gain) |
| Adjustable frequency | [Adjustable frequency](#adjustable-frequency) |
| Choosing the type and alignment | [Choosing the type](#choosing-the-type), [on/off switch](#onoff-switch-for-a-filter), [choosing the alignment](#choosing-the-alignment) |
| Other adjustable settings | [Adjustable Q, delay and polarity](#adjustable-q-delay-and-polarity), [adjustable Linkwitz transform](#adjustable-linkwitz-transform) |
| Shared controls, automations and sensors | [One control for several filters](#one-control-for-several-filters), [actions](#actions), [lambdas](#lambdas), [peak gain sensors](#peak-gain-sensors) |
| Presets and output channels | [Presets](#presets), [channel volume and silence](#channel-volume-and-silence) |

## Setting up

Reference: [Configuration Variables](tas58xx.md#configuration-variables), [Stereo Speakers](tas58xx.md#stereo-speakers)

The tas58xx EQ component runs on an ESP32 with ESP-IDF 5.5.4 or newer, and needs the ESPHome `dev` version. It also
needs a change to ESPHome that passes the sample rate to the audio DAC. Until that change is merged, the second entry of
`external_components` adds it.

This is the base for every example. Change the variant, psram, tas58xx model and all GPIO pins to those of your board,
then save it. The examples that follow can be added to this base YAML.

```yaml
esphome:
  name: eq-test

esp32:
  variant: ESP32S3
  flash_size: 8MB
  framework:
    type: esp-idf

psram:
  mode: octal

external_components:
  - source: github://mrtoy-me/esphome-tas58xx-eq-micro-dsp
    components: [tas58xx]
  - source: github://pr#24720
    components: [audio_dac, speaker, i2s_audio]

logger:
  level: DEBUG
api:
ota:
  platform: esphome
wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password

i2c:
  sda: GPIO8
  scl: GPIO9
  frequency: 400kHz

i2s_audio:
  - id: i2s_output
    i2s_lrclk_pin: GPIO15
    i2s_bclk_pin: GPIO14

speaker:
  - platform: i2s_audio
    id: amp_speaker
    i2s_audio_id: i2s_output
    i2s_dout_pin: GPIO16
    dac_type: external
    channel: stereo
    sample_rate: 48000
    audio_dac: amp

media_player:
  - platform: speaker
    name: Player
    id: player
    announcement_pipeline:
      speaker: amp_speaker
      format: FLAC
      sample_rate: 48000

audio_dac:
  - platform: tas58xx
    model: tas5805m           # or tas5825m
    id: amp
    enable_pin: GPIO17
    volume_max_db: 0dB
```

The examples show only the keys they are about. Replace the `audio_dac` entry of the base with that of the example, and
make sure you keep your `enable_pin` and `volume_max_db: 0dB`.

> [!WARNING]
> A tweeter can be damaged by low frequencies. For a first test of a crossover, set a low volume and use speakers that
> can play the full range, or check the outputs by measurement.

The log shows the filters when audio first starts, for example
`[0x2D] EQ written: 2 left, 2 right biquads, DSP at 96000 Hz`.

## Raw biquads

Reference: [Raw Biquads](tas58xx.md#raw-biquads)

A raw biquad is a filter designed elsewhere, for 96 kHz, given by its `coefficients` or `words`. Each channel has 15
biquads. A filter that boosts names its `channel`.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        # b0, b1, b2, a1, a2 with a1 and a2 in the TI sign convention: -4 dB at 63 Hz on both channels
        - coefficients: [0.99980853, -1.99894535, 0.99915382, 1.99894535, -0.99896235]
        # The same filter as the manufacturer's tuning software exports it
        - words: [0x07FB2FA0, 0xF00E1A3C, 0x07F6BBBD, 0x0FF1E5C4, 0xF80E14A4]
          channel: left
        # A boost of about 3 dB at 630 Hz
        - coefficients: [1.00563275, -1.97418004, 0.97022009, 1.97418004, -0.97585284]
          channel: right
```

## EQ switch

Reference: [DSP Filters](tas58xx.md#dsp-filters), [Switch](tas58xx.md#switch)

Filters in `always_on` always run. The EQ switch turns those in `while_eq_on` off and on, with the output muted for a
moment.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - coefficients: [1.00563275, -1.97418004, 0.97022009, 1.97418004, -0.97585284]
          channel: left
      while_eq_on:
        - coefficients: [0.99980853, -1.99894535, 0.99915382, 1.99894535, -0.99896235]

switch:
  - platform: tas58xx
    eq_mode:
      name: EQ
```

A low pass, high pass or band pass may protect a speaker, so it belongs in `always_on`. In `while_eq_on` it needs
`ignore_eq_protection_checks`, and the build shows a warning:

<!-- warns: ignore_eq_protection_checks -->
```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      while_eq_on:
        - filter_type: high_pass
          channel: both
          frequency: 80Hz
          ignore_eq_protection_checks: true

switch:
  - platform: tas58xx
    eq_mode:
      name: EQ
```

## Headroom check

Reference: [Raw Biquads](tas58xx.md#raw-biquads), [Typed Filters](tas58xx.md#typed-filters)

The DSP has 24 dB of headroom. The build checks the level at the input and after every filter of a channel. This example
is an error, because the two boosts add up to 30 dB. It is written in the short form, with one filter on each line:

<!-- fails: 24 dB -->
```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - {filter_type: peaking, channel: left, frequency: 60Hz, gain: 15dB, q_factor: 1}
        - {filter_type: peaking, channel: left, frequency: 60Hz, gain: 15dB, q_factor: 1}
```

This is the same example in the long form, with one key on each line:

<!-- fails: 24 dB -->
```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - filter_type: peaking
          channel: left
          frequency: 60Hz
          gain: 15dB
          q_factor: 1
        - filter_type: peaking
          channel: left
          frequency: 60Hz
          gain: 15dB
          q_factor: 1
```

Both forms mean the same, and one list can hold both. The form varies in the examples that follow, to give examples of
each: most lists of one or two filters use the long form, and longer lists use the short form. In the short form, a
value with a substitution is in quotes, for example `frequency: "${crossover_frequency}"`.

Raw biquads are checked in the same way. This example is an error too: its three biquads pass the signal unchanged in
the end, and reach +30 dB after the second:

<!-- fails: 24 dB -->
```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - {coefficients: [8, 0, 0, 0, 0], channel: left}              # +18 dB
        - {coefficients: [4, 0, 0, 0, 0], channel: left}              # +12 dB
        - {coefficients: [0.03125, 0, 0, 0, 0], channel: left}        # -30 dB
```

## DSP rate

Reference: [Raw Biquads](tas58xx.md#raw-biquads), [Typed Filters](tas58xx.md#typed-filters)

The DSP runs at 96 kHz for 48 kHz and 96 kHz audio, and at 88.2 kHz for 44.1 kHz and 88.2 kHz audio. Filters set by type
keep their frequency at both rates. Raw biquads act about 8% lower at 88.2 kHz, and the log shows a warning.

To test 88.2 kHz, set the speaker and the media player of the base to 44.1 kHz:

<!-- replaces: speaker media_player -->
```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - filter_type: peaking
          channel: both
          frequency: 1kHz
          gain: -12dB
          q_factor: 2

speaker:
  - platform: i2s_audio
    id: amp_speaker
    i2s_audio_id: i2s_output
    i2s_dout_pin: GPIO16
    dac_type: external
    channel: stereo
    sample_rate: 44100
    audio_dac: amp

media_player:
  - platform: speaker
    name: Player
    id: player
    announcement_pipeline:
      speaker: amp_speaker
      format: FLAC
      sample_rate: 44100
```

The log shows `Audio started: 44100 Hz input, DSP at 88200 Hz`.

## Tone filters

Reference: [Typed Filters](tas58xx.md#typed-filters)

A filter set by its type is calculated on the device.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      while_eq_on:
        # A boost or cut around a frequency; a higher Q is narrower
        - {filter_type: peaking, channel: both, frequency: 120Hz, gain: -4dB, q_factor: 1}
        # The same, with the Q of the manufacturer's tuning software's Equalizer filter
        - {filter_type: equalizer, channel: both, frequency: 3kHz, gain: -2dB, q_factor: 1.4}
        # A boost or cut below, or above, a frequency
        - {filter_type: low_shelf, channel: both, frequency: 100Hz, gain: 3dB}
        - {filter_type: high_shelf, channel: both, frequency: 8kHz, gain: 2dB}

switch:
  - platform: tas58xx
    eq_mode:
      name: EQ
```

## Low pass and high pass

Reference: [Typed Filters](tas58xx.md#typed-filters)

`q_factor` sets the shape of a second order (12 dB per octave) filter. `gain` sets the level of its pass band.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - filter_type: low_pass
          channel: left
          frequency: 100Hz
          q_factor: 0.707
        - filter_type: high_pass
          channel: right
          frequency: 100Hz
          q_factor: 0.707
          gain: -3dB
```

## Gain and polarity

Reference: [Typed Filters](tas58xx.md#typed-filters)

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - filter_type: gain
          channel: left
          gain: -3dB
        - filter_type: gain
          channel: right
          gain: 0dB
          invert: true
```

## Alignments

Reference: [Typed Filters](tas58xx.md#typed-filters)

`alignment` sets the family and order of a `low_pass` or `high_pass`, in place of `q_factor`. This example puts five of
them on one channel to show the names; a speaker uses one.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - {filter_type: high_pass, channel: left, frequency: 40Hz, alignment: butterworth_1}      # 6 dB per octave
        - {filter_type: high_pass, channel: left, frequency: 40Hz, alignment: butterworth_2}      # -3 dB at 40 Hz
        - {filter_type: high_pass, channel: left, frequency: 40Hz, alignment: linkwitz_riley_2}   # -6 dB at 40 Hz
        - {filter_type: high_pass, channel: left, frequency: 40Hz, alignment: bessel_2}           # even delay
        - {filter_type: high_pass, channel: left, frequency: 40Hz, alignment: chebyshev_2}        # 0.5 dB ripple
```

The two fourth order alignments are in [Fourth order crossover](#fourth-order-crossover).

## Notch and band pass

Reference: [Typed Filters](tas58xx.md#typed-filters)

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        # Removes mains hum
        - filter_type: notch
          channel: left
          frequency: 50Hz
          q_factor: 10
        # Passes only the band around 1 kHz
        - filter_type: band_pass
          channel: right
          frequency: 1kHz
          q_factor: 1
```

## Bass and treble shelf

Reference: [Typed Filters](tas58xx.md#typed-filters)

These are the shelves of the manufacturer's tuning software. They have no Q.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      while_eq_on:
        - filter_type: bass_shelf
          channel: both
          frequency: 150Hz
          gain: 4dB
        - filter_type: treble_shelf
          channel: both
          frequency: 6kHz
          gain: -3dB

switch:
  - platform: tas58xx
    eq_mode:
      name: EQ
```

## Equalizer by bandwidth

Reference: [Typed Filters](tas58xx.md#typed-filters)

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        # 200 Hz wide around 1 kHz, the same as q_factor: 5
        - filter_type: equalizer
          channel: both
          frequency: 1kHz
          gain: -6dB
          bandwidth: 200Hz
```

## All pass

Reference: [Typed Filters](tas58xx.md#typed-filters)

An all pass changes the phase and keeps the level. Use it to line up two drivers around their crossover.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        # -90 degrees at 2 kHz
        - filter_type: all_pass_first_order
          channel: left
          frequency: 2kHz
        # -180 degrees at 2 kHz; a higher Q turns the phase over a narrower band
        - filter_type: all_pass_second_order
          channel: right
          frequency: 2kHz
          q_factor: 0.7
```

## Fourth order crossover

Reference: [Typed Filters](tas58xx.md#typed-filters)

A fourth order alignment (24 dB per octave) uses two biquads. `linkwitz_riley_4` on both sides sums flat.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    mixer_mode: mono
    dsp_filters:
      always_on:
        - {filter_type: low_pass, channel: left, frequency: 2kHz, alignment: linkwitz_riley_4}
        - {filter_type: high_pass, channel: right, frequency: 2kHz, alignment: linkwitz_riley_4}
        # A subsonic filter for the woofer
        - {filter_type: high_pass, channel: left, frequency: 30Hz, alignment: butterworth_4}
```

## Delay

Reference: [All Pass Set by a Delay](tas58xx.md#all-pass-set-by-a-delay)

An `all_pass_first_order` can be set by the time or the distance it delays. The delay holds at low frequencies and gets
shorter towards high ones.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - filter_type: all_pass_first_order
          channel: left
          distance: 20mm
        - filter_type: all_pass_first_order
          channel: right
          delay: 58us    # also about 20 mm
```

## Linkwitz transform

Reference: [Linkwitz Transform](tas58xx.md#linkwitz-transform)

Extends the bass of a sealed box. The boost at the lowest frequencies is (80 / 50)², which is 8.2 dB, so a high pass
protects the woofer.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - filter_type: linkwitz_transform
          channel: left
          frequency: 80Hz             # the resonance of the box, as measured
          q_factor: 0.707             # and its Q
          target_frequency: 50Hz      # the resonance and the Q to make it act as
          target_q_factor: 0.5
        - {filter_type: high_pass, channel: left, frequency: 30Hz, alignment: butterworth_2}
```

## Adjustable gain

Reference: [Adjustable Filters](tas58xx.md#adjustable-filters), [Number](tas58xx.md#number)

A filter with an `id` and `controls:` is set while the device runs. The value in `controls:` is where it starts. The
control saves its value and restores it at boot. After a change to the YAML of the filter, or to the `min_value`,
`max_value` or `step` of its control, the filter starts at its `controls:` value again.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      while_eq_on:
        - id: bass
          filter_type: low_shelf
          channel: both
          frequency: 100Hz
          controls:
            gain: 0dB
        - id: treble
          filter_type: high_shelf
          channel: both
          frequency: 8kHz
          controls:
            gain: 0dB

number:
  - platform: tas58xx
    gain_controls:
      - name: Bass
        adjustable_filter_id: bass
        min_value: -12dB
        max_value: 12dB
      - name: Treble
        adjustable_filter_id: treble
        min_value: -12dB
        max_value: 12dB
        step: 1dB

switch:
  - platform: tas58xx
    eq_mode:
      name: EQ
```

Tone filters (`peaking`, `equalizer`, the shelves and `gain`) change while sound plays. Other types change under a short
mute.

A change that takes a channel above +24 dB is not applied: the control goes back to the value in use, and the log says
why. To see it, set both numbers of this example to 15 dB:

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - {id: boost_1, filter_type: peaking, channel: left, frequency: 60Hz, q_factor: 1, controls: {gain: 0dB}}
        - {id: boost_2, filter_type: peaking, channel: left, frequency: 60Hz, q_factor: 1, controls: {gain: 0dB}}

number:
  - platform: tas58xx
    gain_controls:
      - name: Boost 1
        adjustable_filter_id: boost_1
        max_value: 15dB
      - name: Boost 2
        adjustable_filter_id: boost_2
        max_value: 15dB
```

## Adjustable frequency

Reference: [Adjustable Filters](tas58xx.md#adjustable-filters), [Number](tas58xx.md#number)

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - id: hum_notch
          filter_type: notch
          channel: both
          q_factor: 10
          controls:
            frequency: 50Hz

number:
  - platform: tas58xx
    frequency_controls:
      - name: Hum Notch
        adjustable_filter_id: hum_notch
        min_value: 40Hz
        max_value: 70Hz
        step: 1Hz
```

## Choosing the type

Reference: [Choosing the Type or Alignment](tas58xx.md#choosing-the-type-or-alignment), [Select](tas58xx.md#select)

`filter_type` in `controls:` is a list, and a select chooses from it. The filter starts with the first item. `flat`
turns the filter off, and the select shows it as `Off`.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      while_eq_on:
        - id: peq_1
          channel: both
          controls:
            filter_type: [peaking, low_shelf, high_shelf, flat]
            frequency: 1kHz
            gain: 0dB
            q_factor: 1

select:
  - platform: tas58xx
    filter_type_controls:
      - name: PEQ 1 Type
        adjustable_filter_id: peq_1

number:
  - platform: tas58xx
    frequency_controls:
      - name: PEQ 1 Frequency
        adjustable_filter_id: peq_1
        min_value: 20Hz
        step: 1Hz
    gain_controls:
      - name: PEQ 1 Gain
        adjustable_filter_id: peq_1
        min_value: -15dB
        max_value: 15dB
    q_factor_controls:
      - name: PEQ 1 Q
        adjustable_filter_id: peq_1
        max_value: 10
        step: 0.05

switch:
  - platform: tas58xx
    eq_mode:
      name: EQ
```

## On/off switch for a filter

Reference: [Choosing the Type or Alignment](tas58xx.md#choosing-the-type-or-alignment), [Switch](tas58xx.md#switch)

A list of one type and `flat` can have a switch.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - id: subsonic
          channel: both
          alignment: butterworth_2
          controls:
            filter_type: [high_pass, flat]      # starts on; [flat, high_pass] starts off
            frequency: 30Hz

switch:
  - platform: tas58xx
    filter_type_controls:
      - name: Subsonic Filter
        adjustable_filter_id: subsonic

number:
  - platform: tas58xx
    frequency_controls:
      - name: Subsonic Frequency
        adjustable_filter_id: subsonic
        min_value: 10Hz
        max_value: 100Hz
        step: 1Hz
```

A high pass that stays at or below 100 Hz can start on and be turned off, as here. Any other low pass, high pass or band
pass that starts on stays on.

## Choosing the alignment

Reference: [Choosing the Type or Alignment](tas58xx.md#choosing-the-type-or-alignment), [Select](tas58xx.md#select)

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - id: low_cut
          filter_type: high_pass
          channel: both
          frequency: 80Hz
          controls:
            alignment: [butterworth_2, butterworth_4, linkwitz_riley_4, bessel_2]

select:
  - platform: tas58xx
    alignment_controls:
      - name: Low Cut Alignment
        adjustable_filter_id: low_cut
```

## Adjustable Q, delay and polarity

Reference: [Adjustable Filters](tas58xx.md#adjustable-filters), [Number](tas58xx.md#number), [Switch](tas58xx.md#switch)

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - id: room_mode
          filter_type: peaking
          channel: both
          frequency: 45Hz
          gain: -8dB
          controls:
            q_factor: 4
        - id: left_delay
          filter_type: all_pass_first_order
          channel: left
          controls:
            distance: 20mm
        - id: left_level
          filter_type: gain
          channel: left
          gain: 0dB
          controls:
            invert: false

number:
  - platform: tas58xx
    q_factor_controls:
      - name: Room Mode Q
        adjustable_filter_id: room_mode
        min_value: 1
        max_value: 10
        step: 0.1
    distance_controls:
      - name: Left Delay
        adjustable_filter_id: left_delay
        max_value: 100mm

switch:
  - platform: tas58xx
    invert_controls:
      - name: Left Polarity
        adjustable_filter_id: left_level
```

## Adjustable Linkwitz transform

Reference: [Adjustable Filters](tas58xx.md#adjustable-filters), [Number](tas58xx.md#number)

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - {filter_type: high_pass, channel: left, frequency: 30Hz, alignment: butterworth_2}
        - id: bass_extension
          channel: left
          controls:
            filter_type: [flat, linkwitz_transform]
            frequency: 80Hz
            q_factor: 0.707
            target_frequency: 50Hz
            target_q_factor: 0.5

switch:
  - platform: tas58xx
    filter_type_controls:
      - name: Bass Extension
        adjustable_filter_id: bass_extension

number:
  - platform: tas58xx
    frequency_controls:
      - name: Box Frequency
        adjustable_filter_id: bass_extension
        step: 1Hz
    q_factor_controls:
      - name: Box Q
        adjustable_filter_id: bass_extension
    target_frequency_controls:
      - name: Target Frequency
        adjustable_filter_id: bass_extension
    target_q_factor_controls:
      - name: Target Q
        adjustable_filter_id: bass_extension
```

## One control for several filters

Reference: [One Control Over Several Filters](tas58xx.md#one-control-over-several-filters)

`adjustable_filter_id` takes a list. The control sets all of the filters or, when one of them cannot take the value,
none.

```yaml
substitutions:
  crossover_frequency: 2kHz

audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    mixer_mode: mono
    dsp_filters:
      always_on:
        - id: woofer_low_pass
          filter_type: low_pass
          channel: left
          alignment: linkwitz_riley_4
          controls:
            frequency: ${crossover_frequency}
        - id: tweeter_high_pass
          filter_type: high_pass
          channel: right
          alignment: linkwitz_riley_4
          controls:
            frequency: ${crossover_frequency}

number:
  - platform: tas58xx
    frequency_controls:
      - name: Crossover Frequency
        adjustable_filter_id: [woofer_low_pass, tweeter_high_pass]
        min_value: 1500Hz
        max_value: 4kHz
```

The list works in the same way for every control.

## Actions

Reference: [tas58xx.set_filter Action](tas58xx.md#tas58xxset_filter-action), [tas58xx.set_coefficients Action](tas58xx.md#tas58xxset_coefficients-action)

`tas58xx.set_filter` changes one or more settings of a filter as one change. `tas58xx.set_coefficients` gives the filter
the coefficients of a filter designed elsewhere, until one of its settings changes. A setting without a control starts
at its `controls:` value at every boot.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - id: voice
          channel: both
          controls:
            filter_type: [flat, peaking, high_shelf]
            frequency: 2kHz
            gain: 0dB
            q_factor: 1

button:
  - platform: template
    name: Speech
    on_press:
      - tas58xx.set_filter:
          id: voice
          filter_type: peaking
          frequency: 3kHz
          gain: 4dB
  - platform: template
    name: Voice Off
    on_press:
      - tas58xx.set_filter:
          id: voice
          filter_type: flat
  - platform: template
    name: Coefficients
    on_press:
      - tas58xx.set_coefficients:
          id: voice
          coefficients: [0.99980853, -1.99894535, 0.99915382, 1.99894535, -0.99896235]
  - platform: template
    name: Words
    on_press:
      - tas58xx.set_coefficients:
          id: voice
          words: [0x07FB2FA0, 0xF00E1A3C, 0x07F6BBBD, 0x0FF1E5C4, 0xF80E14A4]
```

The other settings of the action, with a value from a template number:

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - id: low_cut
          filter_type: high_pass
          channel: left
          controls:
            frequency: 80Hz
            alignment: [butterworth_2, linkwitz_riley_4]
        - {id: left_delay, filter_type: all_pass_first_order, channel: left, controls: {distance: 20mm}}
        - {id: left_level, filter_type: gain, channel: left, controls: {gain: 0dB, invert: false}}
        - id: bass_extension
          filter_type: linkwitz_transform
          channel: right
          frequency: 80Hz
          q_factor: 0.707
          controls:
            target_frequency: 50Hz
            target_q_factor: 0.5

number:
  - platform: template
    name: Low Cut
    min_value: 40
    max_value: 200
    step: 1
    initial_value: 80
    optimistic: true
    on_value:
      - tas58xx.set_filter:
          id: low_cut
          frequency: !lambda "return x;"

button:
  - platform: template
    name: Second Tuning
    on_press:
      - tas58xx.set_filter:
          id: low_cut
          alignment: linkwitz_riley_4
      - tas58xx.set_filter:
          id: left_delay
          distance: 35mm
      - tas58xx.set_filter:
          id: left_level
          gain: -2dB
          invert: true
      - tas58xx.set_filter:
          id: bass_extension
          target_frequency: 40Hz
          target_q_factor: 0.6
```

## Lambdas

Reference: [Adjustable Filters in Lambdas](tas58xx.md#adjustable-filters-in-lambdas)

In a lambda, `apply()` changes several settings at once, in Hz, dB and millimetres. It returns `false` when the change is
not applied, and the filter keeps its settings.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - id: voice
          channel: both
          controls:
            filter_type: [flat, peaking]
            frequency: 2kHz
            gain: 0dB
            q_factor: 1
        - id: voicing
          channel: both
          presets:
            - name: Neutral
              filters:
                - filter_type: flat
            - name: Warm
              filters:
                - filter_type: low_shelf
                  frequency: 250Hz
                  gain: 2dB

button:
  - platform: template
    name: From Lambda
    on_press:
      - lambda: |-
          using tas58xx::FilterType;
          if (!id(voice)->apply(
                  {.filter_type = FilterType::FILTER_TYPE_PEAKING, .frequency = 3000.0f, .gain_db = 4.0f}))
            ESP_LOGW("test", "Not applied");

          // The same, filled in step by step
          auto call = id(voice)->make_call();
          call.gain_db = 2.0f;
          call.perform();

          // The second preset in the list
          id(voicing)->set_preset(1);

          // 0 is the left channel, 1 the right
          ESP_LOGI("test", "Left peak gain %.1f dB", id(amp)->get_peak_gain_db(0));
  - platform: template
    name: Coefficients From Lambda
    on_press:
      - lambda: |-
          // Both are half the level, -6 dB
          id(voice)->set_coefficients(std::array<float, 5>{0.5f, 0.0f, 0.0f, 0.0f, 0.0f});
          id(voice)->set_words(std::array<uint32_t, 5>{0x04000000, 0, 0, 0, 0});
```

## Peak gain sensors

Reference: [Sensor](tas58xx.md#sensor)

Each sensor shows the highest level of its channel, at the input or after any filter, so how much of the 24 dB of
headroom is in use. The amplifier has an adjustable or a preset filter.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - id: bass
          filter_type: low_shelf
          channel: both
          frequency: 100Hz
          controls:
            gain: 6dB

number:
  - platform: tas58xx
    gain_controls:
      - name: Bass
        adjustable_filter_id: bass

sensor:
  - platform: tas58xx
    left_peak_gain:
      name: Left Peak Gain
    right_peak_gain:
      name: Right Peak Gain
```

## Presets

Reference: [Preset Filters](tas58xx.md#preset-filters), [Select](tas58xx.md#select)

A preset filter changes as a whole. Each preset is a set of filters, and a select chooses one by its name. Every preset
has the same number of biquads; `flat` fills up a shorter one.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      while_eq_on:
        - id: voicing
          channel: both
          presets:
            - name: Neutral
              filters:
                - filter_type: flat
                - filter_type: flat
            - name: Warm
              filters:
                - {filter_type: low_shelf, frequency: 250Hz, gain: 2dB}
                - {filter_type: high_shelf, frequency: 6kHz, gain: -2dB}
            - name: Night
              filters:
                - {filter_type: low_shelf, frequency: 120Hz, gain: -5dB}
                - filter_type: flat

select:
  - platform: tas58xx
    preset_controls:
      - name: Voicing
        preset_filter_id: voicing

switch:
  - platform: tas58xx
    eq_mode:
      name: EQ

button:
  - platform: template
    name: Night Mode
    on_press:
      - tas58xx.set_filter:
          id: voicing
          preset: Night
```

One select can set a preset filter on each channel. Both have the same preset names in the same order:

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - id: left_setup
          channel: left
          presets:
            - name: Full Range
              filters:
                - filter_type: flat
            - name: Subwoofer on the Left
              filters:
                - filter_type: low_pass
                  frequency: 80Hz
                  alignment: butterworth_2
        - id: right_setup
          channel: right
          presets:
            - name: Full Range
              filters:
                - filter_type: flat
            - name: Subwoofer on the Left
              filters:
                - filter_type: high_pass
                  frequency: 80Hz
                  alignment: butterworth_2

select:
  - platform: tas58xx
    preset_controls:
      - name: Speaker Setup
        preset_filter_id: [left_setup, right_setup]
```

## Channel volume and silence

Reference: [Channel Volume](tas58xx.md#channel-volume), [Number](tas58xx.md#number), [Switch](tas58xx.md#switch)

Each output has a volume and a silence switch after its filters. They also work without `dsp_filters`. The volume is
saved, and the silence is off after a restart.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp

number:
  - platform: tas58xx
    left_channel_volume:
      name: Left Volume
    right_channel_volume:
      name: Right Volume

switch:
  - platform: tas58xx
    left_channel_silence:
      name: Silence Left
    right_channel_silence:
      name: Silence Right
```

## One speaker (PBTL)

Reference: [Single Speaker (PBTL)](tas58xx.md#single-speaker-pbtl), [Configuration Variables](tas58xx.md#configuration-variables)

With `dac_mode: pbtl` the filters of the left channel feed the one output.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dac_mode: pbtl
    mixer_mode: mono
    dsp_filters:
      always_on:
        - filter_type: low_pass
          channel: left
          frequency: 100Hz
          alignment: linkwitz_riley_4
```

## Building a crossover

Reference: [Typed Filters](tas58xx.md#typed-filters), [Adjustable Filters](tas58xx.md#adjustable-filters), [Two-Way Speaker](tas58xx.md#two-way-speaker)

In a two-way speaker one output drives the woofer and the other the tweeter. These examples have the woofer on the left
output. `mixer_mode: mono` plays both channels in one speaker; use `left` in one speaker and `right` in the other for a
stereo pair.

### 1. The crossover

Start with the two sides and the level of the tweeter:

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    mixer_mode: mono
    dsp_filters:
      always_on:
        - {filter_type: low_pass, channel: left, frequency: 2kHz, alignment: linkwitz_riley_4}
        - {filter_type: high_pass, channel: right, frequency: 2kHz, alignment: linkwitz_riley_4}
        - {filter_type: gain, channel: right, gain: -3dB}
```

A second order Linkwitz-Riley crossover sums flat with one driver inverted:

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    mixer_mode: mono
    dsp_filters:
      always_on:
        - {filter_type: low_pass, channel: left, frequency: 2kHz, alignment: linkwitz_riley_2}
        - {filter_type: high_pass, channel: right, frequency: 2kHz, alignment: linkwitz_riley_2}
        - {filter_type: gain, channel: right, gain: -3dB, invert: true}
```

### 2. The box

Add what the drivers and the box need: a delay for the driver whose sound arrives first, a subsonic filter, the baffle
step, and a cut at the breakup peak of the tweeter.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    mixer_mode: mono
    dsp_filters:
      always_on:
        - {filter_type: low_pass, channel: left, frequency: 2kHz, alignment: linkwitz_riley_4}
        - {filter_type: high_pass, channel: right, frequency: 2kHz, alignment: linkwitz_riley_4}
        - {filter_type: gain, channel: right, gain: -3dB}
        - {filter_type: all_pass_first_order, channel: right, distance: 20mm}
        - {filter_type: high_pass, channel: left, frequency: 35Hz, alignment: butterworth_2}
        - {filter_type: low_shelf, channel: left, frequency: 550Hz, gain: 3dB}       # a baffle 20 cm wide
        - {filter_type: peaking, channel: right, frequency: 14kHz, gain: -6dB, q_factor: 5}
```

### 3. Tuning while it plays

Make the settings adjustable to tune by ear or by measurement. The silence switches let you measure one driver at a
time.

```yaml
substitutions:
  crossover_frequency: 2kHz
  crossover_alignments: [linkwitz_riley_4, linkwitz_riley_2, butterworth_4]

audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    mixer_mode: mono
    dsp_filters:
      always_on:
        - id: woofer_low_pass
          filter_type: low_pass
          channel: left
          controls:
            frequency: ${crossover_frequency}
            alignment: ${crossover_alignments}
        - id: tweeter_high_pass
          filter_type: high_pass
          channel: right
          controls:
            frequency: ${crossover_frequency}
            alignment: ${crossover_alignments}
        - id: tweeter_level
          filter_type: gain
          channel: right
          controls:
            gain: -3dB
            invert: false
            invert_when:                          # inverted while the crossover is second order
              adjustable_filter_id: tweeter_high_pass
              alignment: [linkwitz_riley_2]
        - id: tweeter_delay
          channel: right
          controls:
            filter_type: [flat, all_pass_first_order]
            distance: 20mm
        - id: subsonic
          channel: left
          alignment: butterworth_2
          controls:
            filter_type: [high_pass, flat]
            frequency: 35Hz
      while_eq_on:
        - id: woofer_peq
          channel: left
          controls:
            filter_type: [peaking, low_shelf, flat]
            frequency: 120Hz
            gain: 0dB
            q_factor: 1

number:
  - platform: tas58xx
    frequency_controls:
      - name: Crossover Frequency
        adjustable_filter_id: [woofer_low_pass, tweeter_high_pass]
        min_value: 1500Hz                         # the lowest the tweeter can take
        max_value: 4kHz
      - name: Subsonic Frequency
        adjustable_filter_id: subsonic
        min_value: 10Hz
        max_value: 100Hz
        step: 1Hz
      - name: Woofer PEQ Frequency
        adjustable_filter_id: woofer_peq
        min_value: 20Hz
        max_value: 2kHz
        step: 1Hz
    gain_controls:
      - name: Tweeter Level
        adjustable_filter_id: tweeter_level
        min_value: -12dB
        max_value: 6dB
      - name: Woofer PEQ Gain
        adjustable_filter_id: woofer_peq
        min_value: -12dB
        max_value: 6dB
    q_factor_controls:
      - name: Woofer PEQ Q
        adjustable_filter_id: woofer_peq
        max_value: 10
        step: 0.1
    distance_controls:
      - name: Tweeter Delay Distance
        adjustable_filter_id: tweeter_delay
        max_value: 50mm

select:
  - platform: tas58xx
    alignment_controls:
      - name: Crossover Alignment
        adjustable_filter_id: [woofer_low_pass, tweeter_high_pass]
    filter_type_controls:
      - name: Woofer PEQ Type
        adjustable_filter_id: woofer_peq

switch:
  - platform: tas58xx
    eq_mode:
      name: EQ
    invert_controls:
      - name: Tweeter Polarity
        adjustable_filter_id: tweeter_level
    filter_type_controls:
      - name: Tweeter Delay
        adjustable_filter_id: tweeter_delay
      - name: Subsonic Filter
        adjustable_filter_id: subsonic
    left_channel_silence:
      name: Silence Woofer
    right_channel_silence:
      name: Silence Tweeter

sensor:
  - platform: tas58xx
    left_peak_gain:
      name: Woofer Peak Gain
    right_peak_gain:
      name: Tweeter Peak Gain
```

### Subwoofer and full range speaker

The subwoofer is on the left output, and the full range speaker on the right:

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    mixer_mode: mono
    dsp_filters:
      always_on:
        - {filter_type: low_pass, channel: left, frequency: 80Hz, alignment: linkwitz_riley_4}
        - {filter_type: high_pass, channel: left, frequency: 25Hz, alignment: butterworth_2}
        - {filter_type: high_pass, channel: right, frequency: 80Hz, alignment: linkwitz_riley_4}

number:
  - platform: tas58xx
    left_channel_volume:
      name: Subwoofer Volume
```

### Complete devices

The folder [`examples`](https://github.com/mrtoy-me/esphome-tas58xx-eq-micro-dsp/tree/main/examples) of the repository
esphome-tas58xx-eq-micro-dsp has complete devices for the Louder-ESP32, the Louder-ESP32-S3, the Esparagus Audio
Brick S3 and the Louder Esparagus Plus S3. A board file includes one of these EQ files:

| EQ file | Device |
|---|---|
| [`eq-crossover.yaml`](https://github.com/mrtoy-me/esphome-tas58xx-eq-micro-dsp/blob/main/examples/eq-crossover.yaml) | A two-way cabinet with delays, Linkwitz transform, baffle step, loudness, headroom compensation and 6 PEQ bands for each driver |
| [`eq-graphic-eq.yaml`](https://github.com/mrtoy-me/esphome-tas58xx-eq-micro-dsp/blob/main/examples/eq-graphic-eq.yaml) | A stereo player with a 15-band graphic EQ |
| [`eq-bi-amp.yaml`](https://github.com/mrtoy-me/esphome-tas58xx-eq-micro-dsp/blob/main/examples/eq-bi-amp.yaml) | A 15-band graphic EQ for each output |
| [`eq-presets.yaml`](https://github.com/mrtoy-me/esphome-tas58xx-eq-micro-dsp/blob/main/examples/eq-presets.yaml) | A choice of low pass or high pass for each output |

## Reporting a test

Please include the YAML without its passwords and keys, the log from boot to the first audio at `level: DEBUG`, the
ESPHome version, the amplifier model, and the sample rate of the audio. These lines of the log are the most useful:

| Log | Shows |
|---|---|
| `Audio started` | the input rate and the DSP rate |
| `EQ written`, or with an EQ switch `EQ on written` and `EQ off written` | the biquads written to each channel |
| `not applied` | a change above +24 dB, with the level and its frequency |
| `EQ write incomplete` | a failed write; it is tried again at each update |
| the config dump at boot | the biquads of each channel, and each adjustable filter with its values |
