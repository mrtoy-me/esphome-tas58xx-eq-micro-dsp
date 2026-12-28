# tas58xx EQ component reference

The tas58xx EQ component, the `tas58xx` platform in the YAML, allows your ESPHome devices to use the Texas Instruments
TAS58xx family of stereo Class-D audio amplifiers with digital (I²S) input. This allows the playback of audio via the
microcontroller from a range of sources via [Speaker](https://esphome.io/components/speaker/) or
[Media Player](https://esphome.io/components/media_player/).

Supported models:

- `tas5805m`: TAS5805M
- `tas5825m`: TAS5825M

The [I²C bus](https://esphome.io/components/i2c/) is required in your configuration as this is used to configure the amplifier and
read its fault status. Audio data is delivered via I²S, for example with the
[I²S Audio Speaker](https://esphome.io/components/speaker/i2s_audio/).

```yaml
# Example configuration entry
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
```

## Configuration Variables

- **model** (**Required**, enum): The amplifier model. One of the supported models listed above.
- **enable_pin** (*Optional*, [Pin](https://esphome.io/guides/configuration-types/#pin)): The pin connected to the `PDN` (power down)
  pin of the amplifier. During setup the pin is briefly driven low and then high to power up the amplifier cleanly.
  Omit if `PDN` is hardwired high. Without this pin, and with `PDN` not pulled high, the amplifier does not respond on
  I²C and setup fails.
- **ignore_enable_pin_warning** (*Optional*, boolean): Set to `true` to hide the config validation warning shown when
  `enable_pin` is not set. Use this when `PDN` is hardwired high. Cannot be used together with `enable_pin`.
  Defaults to `false`.
- **analog_gain** (*Optional*, dB): The analog gain of the output stage, in `0.5dB` steps. Use it to match the output
  swing to the supply voltage. Range: `-15.5dB` to `0dB`. Defaults to `-15.5dB`, the lowest gain.
- **dac_mode** (*Optional*, enum): How the output stage drives the speakers. Defaults to `btl`.
  - `btl`: Bridge tied load, two speakers (stereo).
  - `pbtl`: Parallel bridge tied load, one speaker driven by both output channels. Requires `mixer_mode` to be
    `mono`, `left` or `right`.
- **fault_output** (*Optional*, enum): The amplifier pin that reports faults. The pin goes low while a fault is present
  (the `FAULTZ` signal of the datasheet). With `none` the pin is not configured and keeps its power on state.
  - `tas5805m`: `adr` or `none`. Defaults to `adr`.
  - `tas5825m`: `gpio0`, `gpio1`, `gpio2` or `none`. Defaults to `gpio1`.
- **mixer_mode** (*Optional*, enum): How the left and right input channels are routed to the outputs.
  Defaults to `stereo`.
  - `stereo`: Left input to the left output, right input to the right output.
  - `stereo_inverse`: Left and right swapped.
  - `mono`: Left and right mixed (each at -6 dB) to both outputs.
  - `left`: Left input to both outputs.
  - `right`: Right input to both outputs.
- **modulation** (*Optional*, enum): The modulation scheme of the output stage. Defaults to `bd_mode`.
  - `bd_mode`: BD modulation, lower distortion, lower efficiency.
  - `1spw_mode`: 1SPW modulation, higher efficiency and less heat at the cost of slightly higher distortion. Use it
    at higher supply voltages, where the amplifier cannot sustain full power without cooling (a heatsink, a fan or
    both).
- **volume_min_db** (*Optional*, dB): The digital volume that maps to the minimum volume (0%). Must be less than
  `volume_max_db`. Range: `-103dB` to `24dB`. Defaults to `-103dB`.
- **volume_max_db** (*Optional*, dB): The digital volume that maps to the maximum volume (100%). Must be greater than
  `volume_min_db`. Range: `-103dB` to `24dB`. Defaults to `24dB`.
- **address** (*Optional*, int): The I²C address of the amplifier. The address is selected with a resistor on the
  `ADR` pin (see the datasheet). Defaults to `0x2D` for `tas5805m` and `0x4C` for `tas5825m`.
- **update_interval** (*Optional*, [Time](https://esphome.io/guides/configuration-types/#time)): How often the fault and power state
  registers are read. With DSP filters configured, `never` is not allowed since a failed filter write is also
  retried each update. Defaults to `1s`.
- **i2c_id** (*Optional*, [ID](https://esphome.io/guides/configuration-types/#id)): The ID of the [I²C bus](https://esphome.io/components/i2c/) the
  amplifier is connected to.
- **dsp_filters** (*Optional*, mapping): The filters run by the amplifier's DSP. Only available on ESP32.
  - **always_on** (*Optional*, list): Filters that are always active, loaded into the equalizer (EQ) of the
    amplifier's DSP. Each filter is a raw biquad, designed elsewhere (see [Raw Biquads](#raw-biquads)), a filter set by
    its type and settings and calculated on the device (see [Typed Filters](#typed-filters)), or a choice of presets
    (see [Preset Filters](#preset-filters)).
  - **while_eq_on** (*Optional*, list): Filters that are active while the [EQ mode switch](#switch) is ON; the switch
    turns them off. The same kinds of filters as in `always_on`. Requires an `eq_mode` switch; without one, validation
    fails.
- All other options from [Audio DAC](https://esphome.io/components/audio_dac/#config-audio_dac).

The volume is mapped linearly in dB between `volume_min_db` and `volume_max_db`, in `0.5dB` steps. A volume of 0%
is not silent unless `volume_min_db` is `-103dB`; use the [Audio DAC](https://esphome.io/components/audio_dac/#automations-audio_dac)
mute actions to silence the output.

> [!TIP]
> Digital volume above `0dB` can clip full-scale audio. Set `volume_max_db` to `0dB` or lower when the source plays
> at full scale, and use `analog_gain` to set the maximum output level.

Several amplifiers, of the same or different models, can be used in one configuration. Log messages for faults and
power state changes start with the I²C address of the amplifier.

### Operation

The amplifier enters play mode after setup. It stays in Hi-Z (outputs off) until an I²S clock is present. The mixer
setting (`mixer_mode`, or the mode chosen with the [mixer mode select](#select)) and the
[channel volumes](#channel-volume) are written when audio first starts, and the amplifier keeps them while the clock
stops and starts again.

The fault registers are read every `update_interval`, and a log message is written each time a fault appears or
clears. Faults that only report a past event are cleared automatically, so the fault state follows the current
condition. The `fault_output` pin is configured after startup. On the TAS5805M, the default fault output pin is the
ADR pin. It also selects the I²C address, but the address is latched at power up, so the pin is free to use for
reporting faults afterwards.

> [!IMPORTANT]
> DC and over current faults are not cleared automatically. After one of these faults the output stays off until
> `tas58xx.activate` is called or the amplifier is power cycled. Fix the cause of the fault first.

### DSP Filters

The DSP of the TAS5805M and TAS5825M has 15 biquad filters per channel. The filters listed under `always_on` and
`while_eq_on` in `dsp_filters` are loaded into these biquads. The table lists the kinds of filters and what sets them:

| Filter | Set by |
|---|---|
| [Raw biquad](#raw-biquads) | Coefficients designed elsewhere |
| [Typed filter](#typed-filters) | Its type, frequency, gain and Q in the configuration |
| [Adjustable filter](#adjustable-filters) | Numbers, selects, switches, actions and lambdas, while the device runs |
| [Preset filter](#preset-filters) | A select that chooses one of several sets of filters |

A volume and a silence switch for each output follow the filters (see [Channel Volume](#channel-volume)).

### Raw Biquads

`coefficients` or `words` are raw biquad filters designed elsewhere.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - coefficients: [0.99980853, -1.99894535, 0.99915382, 1.99894535, -0.99896235]
        - words: [0x07FB2FA0, 0xF00E1A3C, 0x07F6BBBD, 0x0FF1E5C4, 0xF80E14A4]
          channel: left
```

Configuration variables for each entry:

- **coefficients** (*Optional*, list of 5 floats): b0, b1, b2, a1 and a2, normalized so that a0 is 1, with a1 and a2
  in the TI sign convention (negative of the textbook form). Each value must be between `-16` and `16`.
- **words** (*Optional*, list of 5 integers): The five 32-bit words in 5.27 fixed point as the TI tuning software
  exports them, written unchanged.
- **channel** (*Optional*, enum): The channel the filter applies to: `left`, `right` or `both`. Defaults to `both`.
  A filter that boosts any frequency (by more than `0.1dB`) must set `channel`, otherwise validation fails: a boost
  meant for one speaker could damage another. Write `both` when the boost is meant for every speaker.
- **ignore_eq_protection_checks** (*Optional*, boolean): `while_eq_on` entries only. Allow a high-pass, low-pass or
  band-pass filter in `while_eq_on`, so EQ OFF turns it off. Every build then shows a warning. Defaults to `false`.

Each raw biquad has exactly one of `coefficients` or `words`, and must be designed for the DSP's 96 kHz sample rate. A
raw biquad that is not stable, for example one with the textbook signs for a1 and a2, or one with b0, b1 and b2 all
zero, fails validation.

The DSP runs at 96 kHz with 48 kHz or 96 kHz input audio. With 44.1 kHz or 88.2 kHz input it runs at 88.2 kHz, so
the frequency of every raw biquad is about 8% lower: one at 1000 Hz acts at 919 Hz. Use a 48 kHz or 96 kHz input sample
rate, for example by sending the audio through a [Resampler Speaker](https://esphome.io/components/speaker/resampler/) with
`sample_rate: 48000`. When audio starts at 44.1 kHz or 88.2 kHz with raw biquads configured, a warning is logged once.
The config dump shows the rate the DSP runs at (`DSP Rate`); before audio first starts it shows 96 kHz.

A high-pass, low-pass or band-pass filter, such as a crossover filter, may protect a speaker, and EQ OFF would remove
it. Such a filter in `while_eq_on` fails validation; `always_on` is the recommended place for it. If it is definitely
required in `while_eq_on`, set `ignore_eq_protection_checks: true` in its entry. A filter in `while_eq_on` that cuts
0 Hz or 48 kHz by more than 6 dB, such as a shelf, gives a warning, as EQ OFF raises the gain at that end of the range.

Raw biquads take the first biquads of each channel, in the order listed, `always_on` first and then `while_eq_on`;
[typed filters](#typed-filters) follow them. Each channel holds up to 15, raw biquads and typed filters together. With
`dac_mode: pbtl` only the left channel is output: `both` only applies to the left channel and `right` fails validation.

The DSP has +24 dB of headroom. At build, the level of each channel is worked out from 5 Hz to 48 kHz along its
biquads: at the input and after every biquad, in order. A channel of raw biquads only whose level goes above +24 dB
gives a warning that names the level, its frequency and the biquad after which it is reached; with a typed filter on
the channel, validation fails instead. Lower a boost on that channel, or add a cut before the boost.

The filters are written when audio first starts, after the mixer and the [channel volumes](#channel-volume). Until every
filter has been written the amplifier is muted, so the speakers never play without their filters. An unmute before then
takes effect once the filters are written. If one of these writes fails, the output stays muted, the component shows a
warning status and logs a warning, and the write is retried every `update_interval`.

> [!TIP]
> Set the I²C bus to `frequency: 400kHz`. At the default frequency writing the filters takes significantly
> longer.

### Typed Filters

Typed filters are set by their type and settings, listed under `always_on` or `while_eq_on` beside raw biquads. The
component calculates each one on the device, at the rate the DSP runs at, and writes it like a raw biquad.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - {filter_type: high_pass, channel: right, frequency: 2kHz}
        - {filter_type: low_pass, channel: left, frequency: 2kHz}
      while_eq_on:
        - {filter_type: peaking, channel: both, frequency: 120Hz, gain: -4dB, q_factor: 1.0}
```

| `filter_type` | Filter | `q_factor` |
|---|---|---|
| `equalizer` | A boost or cut around `frequency`, as the Equalizer filter of the TI tuning software; its width set by `q_factor` or `bandwidth` | `0.1` to `20`, default `2.144908` |
| `peaking` | A boost or cut around `frequency`, as the peaking EQ of the Audio EQ Cookbook | `0.1` to `20`, default `2.144908` |
| `low_shelf` | A boost or cut below `frequency` | `0.1` to `10`, default `0.707` |
| `high_shelf` | A boost or cut above `frequency` | `0.1` to `10`, default `0.707` |
| `bass_shelf` | A boost or cut below `frequency`, as the bass shelf of the TI tuning software: up to 6 dB `frequency` is the half gain point, beyond it the point 3 dB short of the full gain | not used |
| `treble_shelf` | A boost or cut above `frequency`, as the treble shelf of the TI tuning software, `frequency` as on `bass_shelf` | not used |
| `low_pass` | Second order low pass set by `q_factor`; at `0.5` the filter of a second order Linkwitz-Riley crossover. Or a low pass of an `alignment` | `0.5` to `2`, default `0.707` |
| `high_pass` | Second order high pass set by `q_factor`; at `0.5` the filter of a second order Linkwitz-Riley crossover. Or a high pass of an `alignment` | `0.5` to `2`, default `0.707` |
| `notch` | Removes a narrow band around `frequency`, for example mains hum | `0.3` to `20`, required |
| `band_pass` | Passes a band around `frequency` and cuts the frequencies above and below it | `0.6` to `20`, required |
| `all_pass_first_order` | The same level at every frequency; the phase turns from 0 at low frequencies through -90 degrees at `frequency` to -180 degrees at high frequencies, to align two drivers around a crossover. Set by `frequency`, or by the `delay` or `distance` it gives (see [All Pass Set by a Delay](#all-pass-set-by-a-delay)) | not used |
| `all_pass_second_order` | The same level at every frequency; the phase turns through -180 degrees at `frequency`, over a band that a higher `q_factor` makes narrower | `0.3` to `20`, required |
| `gain` | The same level change at every frequency, with an optional polarity inversion (`invert`), for example on one driver of a second order Linkwitz-Riley crossover | not used |
| `linkwitz_transform` | Makes a sealed box with resonance `frequency` and `q_factor` act as one with `target_frequency` and `target_q_factor`, to extend its bass (see [Linkwitz Transform](#linkwitz-transform)) | `0.3` to `2`, required: the box's Q |

`low_pass` and `high_pass` take an `alignment` instead of a `q_factor`: the filter family and its order, each the filter
of that name in the TI tuning software:

| `alignment` | Filter |
|---|---|
| `butterworth_1` | 6 dB per octave, -3 dB at `frequency` |
| `butterworth_2` | 12 dB per octave, -3 dB at `frequency`, the flattest pass band (Q 0.70711) |
| `linkwitz_riley_2` | 12 dB per octave, -6 dB at `frequency` (Q 0.5): a low and a high pass at the same frequency sum flat with one driver inverted (a `gain` entry with `invert: true`) |
| `bessel_2` | 12 dB per octave, the most even delay across the pass band (Q 0.57735) |
| `chebyshev_2` | 12 dB per octave, steeper at first than `butterworth_2`, for a 0.5 dB ripple in the pass band that peaks at the pass band level; `frequency` is the edge of the ripple band |
| `butterworth_4` | 24 dB per octave, -3 dB at `frequency`, the flattest pass band: two second order sections, Q 0.5412 and 1.3066 |
| `linkwitz_riley_4` | 24 dB per octave, -6 dB at `frequency`: a low and a high pass at the same frequency sum flat with no driver inverted, the usual crossover; two `butterworth_2` sections |

A fourth order alignment uses two of its channel's 15 biquads, placed together, and its `gain` is applied to the first.

Configuration variables for each entry:

- **filter_type** (**Required**, enum): The filter type, from the table above. An adjustable filter can hold a list of
  types in `controls:` instead (see [Choosing the Type or Alignment](#choosing-the-type-or-alignment)).
- **channel** (**Required**, enum): The channel the filter applies to: `left`, `right` or `both`. With
  `dac_mode: pbtl`, `left` or `both`.
- **frequency** (**Required**, frequency): The filter frequency: the center of `equalizer`, `peaking`, `notch` and
  `band_pass`, the midpoint of a shelf, the corner of a low or high pass, the -90 or -180 degree point of an all pass,
  the resonance of the box for `linkwitz_transform`. Range: `5Hz` to `20kHz`, and `15Hz` to `200Hz` on
  `linkwitz_transform`. Not used by `gain`. An `all_pass_first_order` sets exactly one of `frequency`, `delay` or
  `distance`. An adjustable filter can set it in `controls:` instead (see [Adjustable Filters](#adjustable-filters)).
- **gain** (*Optional*, dB): The boost or cut of `equalizer`, `peaking` and the shelves, the pass band level of
  `low_pass` and `high_pass`, the level of `gain`. Range: `-24dB` to `24dB`, and at most `18dB` on `high_shelf`,
  `treble_shelf` and `high_pass`. Defaults to `0dB`. Not used by `notch`, `band_pass`, the all passes and
  `linkwitz_transform`.
- **q_factor** (*Optional*, float): The Q of the filter. Range and default per type, as in the table above; required on
  `notch`, `band_pass`, `all_pass_second_order` and `linkwitz_transform`. Not used by the bass and treble shelf,
  `all_pass_first_order` and `gain`.
- **alignment** (*Optional*, enum): `low_pass` and `high_pass` only, instead of `q_factor`: the filter family and
  order, from the table above.
- **bandwidth** (*Optional*, frequency): `equalizer` only, instead of `q_factor`: the width in Hz, as the Equalizer
  (Bandwidth) filter of the TI tuning software, which is `equalizer` with Q = `frequency` / `bandwidth`. Range:
  `frequency` / 20 to `frequency` / 0.3.
- **delay** (*Optional*, [Time](https://esphome.io/guides/configuration-types/#time)): `all_pass_first_order` only,
  instead of `frequency`: the delay at low frequencies. Range: `16us` to `1ms`.
- **distance** (*Optional*, distance): `all_pass_first_order` only, instead of `frequency`: the distance sound travels
  in the delay, at 343 m/s, for example `50mm` for 146 us. Range: `5.5mm` to `343mm`.
- **target_frequency** (*Optional*, frequency): `linkwitz_transform` only, required there: the resonance the box is
  made to act as. Range: `15Hz` to `200Hz`.
- **target_q_factor** (*Optional*, float): `linkwitz_transform` only, required there: the Q the box is made to act as.
  Range: `0.3` to `2`.
- **invert** (*Optional*, boolean): `gain` only. Set to `true` to also invert the polarity of the channel, for
  example for a driver of a crossover. Defaults to `false`.
- **ignore_eq_protection_checks** (*Optional*, boolean): `while_eq_on` entries only. Allow a `low_pass`, `high_pass`
  or `band_pass` in `while_eq_on`, so EQ OFF turns it off. Every build then shows a warning. Defaults to `false`.
- **id** (*Optional*, [ID](https://esphome.io/guides/configuration-types/#id)): The filter's name in build messages, and
  the ID its controls and actions point at. Required with `controls`.
- **controls** (*Optional*): The keys set while the device runs, each with the value it starts at (see
  [Adjustable Filters](#adjustable-filters)). A key set there, a required one included, is left out of the entry
  itself.

Each entry has exactly one of `coefficients`, `words`, `filter_type` or [`presets`](#preset-filters), and only the keys
its type uses; `q_factor` and `alignment` cannot both be set, nor `q_factor` and `bandwidth`. A `low_pass`, `high_pass`
or `band_pass` can protect a speaker, so in `while_eq_on` it fails validation unless the entry sets
`ignore_eq_protection_checks: true`.
The bandwidth of a `notch` or `all_pass_second_order`, `frequency` / `q_factor`, must be below 44.1 kHz, half the
DSP's lowest rate. The low frequency boost of a `linkwitz_transform`, (`frequency` / `target_frequency`)^2, must be at
most +24 dB, so `frequency` is at most about 4 times `target_frequency`. A typed filter in `while_eq_on` that cuts
0 Hz or 48 kHz by more than 6 dB gives the same warning as a raw biquad.

Typed filters follow the raw biquads of their channel. They are sorted by the highest gain each can give, to 0.1 dB,
lowest first, so cuts come before boosts and a filter that never boosts, such as a `notch` or an all pass, counts as
0 dB; filters with the same highest gain keep the order listed, `always_on` first. The build log shows the order of
each channel, for example
`amp: left channel biquads: 1 always_on raw biquad 1, 2 while_eq_on peaking 120 Hz, 3 always_on low_pass 2000 Hz`.

On a channel with a typed filter, a level above +24 dB along its biquads fails validation. The level is checked with
every filter on and with the EQ off (the `always_on` filters only), with the DSP at 96 kHz and at 88.2 kHz; the error
names the state and rate where the level is reached.

The DSP runs at 96 kHz with 48 kHz or 96 kHz input and at 88.2 kHz with 44.1 kHz or 88.2 kHz input. Typed filters are
calculated for 96 kHz at boot, and again for the new rate when the input changes between these two families, so they
keep their frequency at either rate. The new filters are written with the output muted, as when the EQ mode switch
changes.

Validation keeps every setting within what the DSP holds, so a calculation is expected to succeed. If one fails, the
boot log names the filter: a `low_pass`, `high_pass` or `band_pass` may protect a speaker, so the component is marked
failed and the amplifier stays off; any other type is replaced by a flat filter, and the config dump ends its EQ lines
with a warning (`Typed Filters Skipped`). If a `low_pass`, `high_pass` or `band_pass` cannot be calculated after a
change of DSP rate, the output stays muted with a warning status until the rate changes back.

The config dump shows the DSP biquads each channel uses: `Raw Biquads` and `Typed Filters`, and with an EQ mode switch
`Always On` and `Ignored Protection Checks` (the biquads of entries that `ignore_eq_protection_checks` allows in
`while_eq_on`).

#### All Pass Set by a Delay

An `all_pass_first_order` set by `delay` or `distance` delays the frequencies well below its corner by that time. The
component calculates the corner on the device for the rate the DSP runs at, so the delay is the same at 96 kHz and
88.2 kHz: the corner for 16 us is 17.6 kHz at 96 kHz and 17.3 kHz at 88.2 kHz, and for 1 ms 318 Hz at both. At the
corner the delay is about half the set time, and above it the delay falls towards 0, so the filter is not a pure delay:
the most it can delay a frequency f is 1 / (2 pi f), when its corner is at f, for example 80 us (27 mm) at a 2 kHz
crossover. Set to `50mm`, it delays a 2 kHz crossover by about 27 mm.

#### Linkwitz Transform

A `linkwitz_transform` makes a sealed box whose bass rolls off from its resonance `frequency` with `q_factor` act as a
box with resonance `target_frequency` and `target_q_factor`: a `target_frequency` below `frequency` extends the bass.
It boosts the bass by up to (`frequency` / `target_frequency`)^2 at the lowest frequencies and leaves high frequencies
unchanged, so the driver moves more there: a `high_pass` below `target_frequency` (a subsonic filter) protects it. As
a boost it is sorted near the end of its channel, and the +24 dB check includes it.

```yaml
    dsp_filters:
      always_on:
        - {filter_type: high_pass, channel: left, alignment: butterworth_2, frequency: 30Hz}
      while_eq_on:
        - filter_type: linkwitz_transform
          channel: left
          frequency: 80Hz          # the box's resonance, as measured
          q_factor: 0.707          # and its Q
          target_frequency: 50Hz
          target_q_factor: 0.5
```

#### Adjustable Filters

A typed filter with an `id` and a `controls:` block is adjusted while the device runs. Each key in `controls:` starts at
its value there, and is set by a control of the `tas58xx` [number](#number), [select](#select) or [switch](#switch)
platform, by the [`tas58xx.set_filter` action](#tas58xxset_filter-action) or from a
[lambda](#adjustable-filters-in-lambdas):

| Key in `controls:` | Filters | Control |
|---|---|---|
| `gain` | every type with a gain | number, `gain_controls` |
| `frequency` | every type with a frequency; on a `linkwitz_transform` its box `frequency`, on a fourth order alignment both its biquads | number, `frequency_controls` |
| `q_factor` | every type with a Q; on a `linkwitz_transform` its box Q | number, `q_factor_controls` |
| `distance` | `all_pass_first_order` | number, `distance_controls` |
| `target_frequency`, `target_q_factor` | `linkwitz_transform` | numbers, `target_frequency_controls` and `target_q_factor_controls` |
| `filter_type`, a list | see [Choosing the Type or Alignment](#choosing-the-type-or-alignment) | select or switch, `filter_type_controls` |
| `alignment`, a list | `low_pass` and `high_pass` | select, `alignment_controls` |
| `invert` | `gain` | switch, `invert_controls` |
| `invert_when` | `gain` | follows the alignment of another filter |

The other keys of the entry stay outside `controls:`. Each key is set in one place, outside or in `controls:`. A key in
`controls:` has one control or none; without a control, actions and lambdas set it. `bandwidth` and `delay` are fixed: a
filter to adjust is set by `q_factor` or `distance` instead, and an `equalizer` set by `bandwidth` keeps its
`frequency`.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      while_eq_on:
        - filter_type: low_shelf
          channel: both
          frequency: 80Hz
          id: bass
          controls:
            gain: 0dB
        - filter_type: peaking
          channel: left
          q_factor: 4
          id: room_mode
          controls:
            frequency: 60Hz
            gain: -6dB

number:
  - platform: tas58xx
    gain_controls:
      - name: "Bass"
        adjustable_filter_id: bass
        min_value: -12dB
        max_value: 12dB
      - name: "Room Mode Gain"
        adjustable_filter_id: room_mode
        min_value: -12dB
        max_value: 0dB
    frequency_controls:
      - name: "Room Mode Frequency"
        adjustable_filter_id: room_mode
        min_value: 30Hz
        max_value: 120Hz
        step: 0.5Hz
```

A new value is calculated at once with the filter's other values, at the rate the DSP runs at, and checked as the
build checks the starting values: the level along the biquads of each channel of the filter stays at or below +24 dB,
with every filter on and with the EQ off. A frequency, a type or an alignment is checked the same way, so a boost
moved onto another boost counts with it. A value within these limits, and a gain of at most +18 dB on a `high_shelf`,
`treble_shelf` or `high_pass`, is applied. A tone filter (`equalizer`, `peaking`, the four shelves and `gain`) is
written while sound plays, without the mute; any other type is written under a short mute, as when the EQ is turned on
or off. If a write without the mute fails, the output is muted until the whole EQ is written again. A `while_eq_on`
filter changed with the EQ off is written when the EQ is turned on. Any other value keeps the value in use: the
control shows it again, and the log shows a warning that names the filter, the channel and the level, for example with
other bass boosts on the left channel `[0x2D] while_eq_on: bass (both): gain 12.0 dB not applied; the left channel's
peak gain would be +25.0 dB at 5 Hz, above the +24 dB limit`.

Each control saves its value, and restores it at boot while the settings of its filters and the `min_value`, `max_value`
and `step` of its number stay the same; after a change to any of them, also when one of these three is written out at
its default, the filters start at their `controls:` values. If the restored values would take a channel above +24 dB at
boot, or after a change of DSP rate, the adjustable filters of that channel start again at their `controls:` values,
with a warning. An adjustable filter is sorted by the highest gain it can give over its settings' ranges and its lists,
so it keeps its biquads at every value; a setting's range is that of its number, or without a number that of the
filter's types. The config dump shows one line per adjustable filter, with its list, channel and biquads, its fixed
settings and those in use of its controls, followed by its controls.

#### One Control Over Several Filters

The `adjustable_filter_id` of a control takes a list of filters as well as one, for example the high pass and the low
pass of a crossover, or a filter on the left and its pair on the right:

```yaml
number:
  - platform: tas58xx
    frequency_controls:
      - name: "Crossover Frequency"
        adjustable_filter_id: [tweeter_high_pass, woofer_low_pass]
        min_value: 1kHz
        max_value: 4kHz
```

The control sets every filter in the list to the same value, together. The value is checked for each of them first, and
it is applied when all of them can take it; otherwise every filter keeps its value, and the log names the filter that
could not take it. Each filter has the setting in its `controls:`, all with the same starting value, or for a
`filter_type` or `alignment` the same list in the same order. The defaults of `min_value` and `max_value` are the range
that every filter in the list can take. A `tas58xx.set_filter` action can still change one of the filters by itself; the
control then shows the value of the first filter in its list.

#### Choosing the Type or Alignment

In `controls:`, `filter_type` and `alignment` hold a list. A [select](#select) chooses from it, and the filter starts
with the first item.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        # Tweeter on the left, woofer on the right, crossed over at 2 kHz
        - id: tweeter_high_pass
          filter_type: high_pass
          channel: left
          controls:
            frequency: 2kHz
            alignment: [linkwitz_riley_4, linkwitz_riley_2]
        - id: woofer_low_pass
          filter_type: low_pass
          channel: right
          controls:
            frequency: 2kHz
            alignment: [linkwitz_riley_4, linkwitz_riley_2]
        - id: tweeter_level
          filter_type: gain
          channel: left
          controls:
            gain: 0dB
            invert: false
            invert_when:
              adjustable_filter_id: tweeter_high_pass
              alignment: [linkwitz_riley_2]
        - id: subsonic
          channel: right
          alignment: butterworth_2
          controls:
            filter_type: [high_pass, flat]
            frequency: 40Hz
      while_eq_on:
        - id: woofer_peq
          channel: right
          controls:
            filter_type: [peaking, low_shelf, high_shelf, flat]
            frequency: 120Hz
            gain: 0dB
            q_factor: 1.0

select:
  - platform: tas58xx
    alignment_controls:
      - name: "Crossover Alignment"
        adjustable_filter_id: [tweeter_high_pass, woofer_low_pass]
    filter_type_controls:
      - name: "Woofer PEQ Type"
        adjustable_filter_id: woofer_peq

switch:
  - platform: tas58xx
    eq_mode:
      name: "EQ"
    invert_controls:
      - name: "Tweeter Polarity"
        adjustable_filter_id: tweeter_level
    filter_type_controls:
      - name: "Subsonic Filter"
        adjustable_filter_id: subsonic

number:
  - platform: tas58xx
    gain_controls:
      - name: "Tweeter Level"
        adjustable_filter_id: tweeter_level
        min_value: -12dB
        max_value: 6dB
      - name: "Woofer PEQ Gain"
        adjustable_filter_id: woofer_peq
        min_value: -12dB
        max_value: 6dB
    frequency_controls:
      - name: "Crossover Frequency"
        adjustable_filter_id: [tweeter_high_pass, woofer_low_pass]
        min_value: 1kHz
        max_value: 4kHz
      - name: "Subsonic Frequency"
        adjustable_filter_id: subsonic
        min_value: 10Hz
        max_value: 100Hz
        step: 1Hz
      - name: "Woofer PEQ Frequency"
        adjustable_filter_id: woofer_peq
        max_value: 2kHz
    q_factor_controls:
      - name: "Woofer PEQ Q"
        adjustable_filter_id: woofer_peq
        min_value: 0.3
        max_value: 10
        step: 0.1
```

- A `filter_type` list holds one type, or several of `equalizer`, `peaking` and the four shelves. It can also hold
  `flat`, which passes the signal unchanged: the Off option of the filter. `flat` is a type of these lists only.
- The filter's other keys are those its types use, and its starting values are ones its first type accepts. A setting
  the type in use has no key for is kept for the types that have it. A `q_factor` beyond the range of the type in use
  takes the nearest end of that range, and without a `q_factor` each type has its own default. While the filter is
  `flat` its settings are kept, and used again when it comes back.
- A list of two items, a type and `flat`, takes a [switch](#switch) as its control in place of a select: ON is the
  type, OFF is `flat`.
- A `low_pass`, `high_pass` or `band_pass` can protect a speaker, so one that starts on stays on: a list that starts
  with it and holds `flat` fails validation, and with `flat` first the filter starts off. A subsonic filter may start
  on and be turned off: a `high_pass` whose `frequency`, or the `max_value` of its number, is at most 100 Hz; with
  `frequency` in `controls:` it has that number. In `while_eq_on`, `ignore_eq_protection_checks: true` allows the list
  too.
- An `alignment` list can mix the orders. With a fourth order alignment in its list the filter uses two biquads, the
  second one flat while a first or second order alignment is in use.
- **invert_when** inverts the polarity of a `gain` filter, on top of its `invert`, while another filter has one of the
  listed alignments, here the tweeter of a second order Linkwitz-Riley crossover. The polarity is written together with
  the alignment, under the same mute. Its keys are:
  - **adjustable_filter_id** (**Required**, [ID](https://esphome.io/guides/configuration-types/#id)): A filter with an
    `alignment` list in its `controls:`, on the channel of the `gain` filter or on `both`.
  - **alignment** (**Required**, list): Some of the alignments in that filter's list.

The log shows each change at debug level. A filter that goes to `flat`, or comes back, is logged at info level, for
example `[0x2D] subsonic (right): filter_type flat applied (off)`.

#### Preset Filters

An entry with `presets:` is a filter that changes as a whole. Each preset is a set of typed filters with fixed settings,
and a [select](#select) chooses one of the presets by its name. The filter starts with the first preset.

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - id: speaker_setup
          channel: both
          presets:
            - name: "Full Range"
              filters:
                - filter_type: flat
                - filter_type: flat
            - name: "With Subwoofer"
              filters:
                - filter_type: high_pass
                  alignment: linkwitz_riley_4
                  frequency: 80Hz
      while_eq_on:
        - id: voicing
          channel: both
          presets:
            - name: "Neutral"
              filters:
                - filter_type: flat
            - name: "Warm"
              filters:
                - filter_type: low_shelf
                  frequency: 250Hz
                  gain: 2dB

select:
  - platform: tas58xx
    preset_controls:
      - name: "Speaker Setup"
        preset_filter_id: speaker_setup
      - name: "Voicing"
        preset_filter_id: voicing

switch:
  - platform: tas58xx
    eq_mode:
      name: "EQ"
```

Configuration variables for each entry:

- **id** (**Required**, [ID](https://esphome.io/guides/configuration-types/#id)): The ID its select, actions and lambdas
  point at.
- **channel** (**Required**, enum): The channel of the filters in every preset: `left`, `right` or `both`. With
  `dac_mode: pbtl`, `left` or `both`.
- **presets** (**Required**, list): Two presets or more:
  - **name** (**Required**, string): The name the select shows, a different one for each preset. Write names such as
    `"Off"` in quotes.
  - **filters** (**Required**, list): One filter or more: [typed filters](#typed-filters), each with its type and the
    keys of its type, and `filter_type: flat`, which passes the signal unchanged. The `id`, the `channel` and
    `ignore_eq_protection_checks` belong to the entry, not to these filters.
- **ignore_eq_protection_checks** (*Optional*, boolean): `while_eq_on` entries only. Allow presets with a `low_pass`,
  `high_pass` or `band_pass` in `while_eq_on`, so EQ OFF turns them off. Every build then shows a warning. Defaults to
  `false`.

Every preset of a filter uses the same number of biquads, and the filter keeps that many; a fourth order alignment
counts two. Fill up a shorter preset with `- filter_type: flat`, as above.

A `low_pass`, `high_pass` or `band_pass` can protect a speaker. When the first preset has one, every preset of the
filter has one of the same type, unless they are high passes at 100 Hz or less, as in a subsonic filter. When the first
preset has none, the speaker plays without one from the start, and the other presets can have any filters. In
`while_eq_on`, `ignore_eq_protection_checks: true` allows every combination.

A new preset is checked and applied as a change of an [adjustable filter](#adjustable-filters) is, and the build checks
the level of each channel with every combination of presets. On a filter of one biquad, a change between presets that
hold an equalizer, peaking or shelf filter, a `gain` or `flat` is written while sound plays. Any other change of preset
is written under a short mute. The select saves the preset, and restores it at boot while the filter's entry stays as it
is. The log shows each change at info level, for example `[0x2D] voicing (both): preset Warm applied`.

### Channel Volume

Each output channel has a volume of its own after its EQ, for example to match the level of a tweeter to that of the
woofer, and a switch that silences it, for example to listen to one driver of a speaker. They are set by the
[number](#number) and [switch](#switch) platforms, with or without `dsp_filters`:

```yaml
number:
  - platform: tas58xx
    left_channel_volume:
      name: "Woofer Volume"
    right_channel_volume:
      name: "Tweeter Volume"

switch:
  - platform: tas58xx
    left_channel_silence:
      name: "Woofer Silence"
    right_channel_silence:
      name: "Tweeter Silence"
```

A channel volume is `0dB` the first time the device starts, and is saved and restored at boot. A change is written
immediately if audio is playing, otherwise when audio next starts. A channel that is silent keeps its volume, and
returns to it when its switch is turned OFF.

The highest level along the channel's EQ and its volume, added together, stay at or below the +24 dB of the DSP. A
volume that would take them above it is not applied: the number shows the volume in use again, and the log shows a
warning with both levels. A change of an adjustable or preset filter counts the volume of its channels in the same way.
A volume below 0 dB counts as 0 dB in both, so the EQ stays within its headroom at every volume. If a restored volume
does not fit the EQ at boot, or the volume in use does not after a change of DSP rate, it goes back to `0dB`, with a
warning.

## Automations

### `tas58xx.activate` Action

Clears faults, wakes the amplifier from deep sleep and switches it to play mode. The device waits in Hi-Z until an
I²S clock is present. This action also restarts the output after a DC or over current fault.

```yaml
on_...:
  - tas58xx.activate: amp
```

Configuration variables:

- **id** (**Required**, [ID](https://esphome.io/guides/configuration-types/#id)): The ID of the `tas58xx` platform.

### `tas58xx.deactivate` Action

Puts the amplifier into deep sleep, its lowest power state that keeps the I²C interface and DSP running. Settings
are kept, and `tas58xx.activate` resumes playback.

```yaml
on_...:
  - tas58xx.deactivate: amp
```

Configuration variables:

- **id** (**Required**, [ID](https://esphome.io/guides/configuration-types/#id)): The ID of the `tas58xx` platform.

### `tas58xx.set_filter` Action

Changes settings of an [adjustable filter](#adjustable-filters), or the preset of a [preset filter](#preset-filters).
The settings in the action are checked and applied together, as one change of the filter, and the other settings of the
filter stay as they are.

```yaml
on_...:
  - tas58xx.set_filter:
      id: bass
      gain: -3dB
  - tas58xx.set_filter:
      id: room_mode
      frequency: !lambda "return id(measured_mode).state;"
      gain: -8dB
```

Configuration variables:

- **id** (**Required**, [ID](https://esphome.io/guides/configuration-types/#id)): The `id` of a typed filter with
  `controls:`, or of a [preset filter](#preset-filters).
- **preset** (*Optional*, string): The name of one of the filter's presets: the only setting of a preset filter.
- **filter_type** (*Optional*, enum): A type in the filter's `filter_type` list; `flat` turns the filter off.
- **alignment** (*Optional*, enum): An alignment in the filter's `alignment` list.
- **frequency** (*Optional*, frequency, [templatable](https://esphome.io/automations/templates/)): The new frequency; a
  lambda returns Hz.
- **gain** (*Optional*, dB, templatable): The new gain; a lambda returns dB.
- **q_factor** (*Optional*, float, templatable): The new Q.
- **distance** (*Optional*, distance, templatable): The new distance of an `all_pass_first_order`; a plain number and a
  lambda are in millimetres.
- **target_frequency** (*Optional*, frequency, templatable): The new target frequency of a `linkwitz_transform`; a
  lambda returns Hz.
- **target_q_factor** (*Optional*, float, templatable): The new target Q of a `linkwitz_transform`.
- **invert** (*Optional*, boolean, templatable): The new polarity of a `gain`.

At least one setting is required, and each one but `preset` is in the filter's `controls:`. A value lies within the
`min_value` and `max_value` of the setting's number, or without a number within the range of the filter's types: a
constant outside fails validation, and a lambda's value outside is not applied. A change that is not applied leaves the
filter as it is and logs a warning with the reason, as for a control. The controls of the changed settings show and save
the new values; a setting without a control starts at its `controls:` value at every boot, and a preset filter without
one at its first preset.

### `tas58xx.set_coefficients` Action

Gives an [adjustable filter](#adjustable-filters) the coefficients of a filter designed elsewhere, as a
[raw biquad](#raw-biquads) has.

```yaml
on_...:
  - tas58xx.set_coefficients:
      id: room_mode
      coefficients: [0.99980853, -1.99894535, 0.99915382, 1.99894535, -0.99896235]
```

Configuration variables:

- **id** (**Required**, [ID](https://esphome.io/guides/configuration-types/#id)): The `id` of a typed filter with
  `controls:`.
- **coefficients** (*Optional*, list, [templatable](https://esphome.io/automations/templates/)): b0, b1, b2, a1 and a2 in
  the TI sign convention, as in a raw biquad. A filter that uses two biquads takes two lists of five. A lambda returns a
  `std::array<float, 5>`, for two biquads a `std::array<std::array<float, 5>, 2>`.
- **words** (*Optional*, list, templatable): The same as the five 32 bit words of the DSP, in place of `coefficients`. A
  lambda returns the same arrays of `uint32_t`.

Set exactly one of `coefficients` and `words`. They are checked as a raw biquad is, and the level of each channel stays
at or below +24 dB; for a filter in `while_eq_on` a pass filter needs an entry with `ignore_eq_protection_checks: true`.
Like raw biquads, they are written as given at either DSP rate, so design them for 96 kHz. They are written under a
short mute and stay in use until a setting of the filter changes, a control's included; at boot the filter starts with
its settings.

### Adjustable Filters in Lambdas

In a lambda, `id(...)` of an adjustable filter has the same changes. `apply()` takes the settings to change, in Hz, dB
and millimetres, and applies all of them together. It returns `true` when they are applied, and `false`, with a warning
in the log, when the filter keeps its settings:

```yaml
on_...:
  - lambda: |-
      if (!id(room_mode)->apply({.frequency = 63.0f, .gain_db = -8.0f}))
        id(room_mode)->apply({.gain_db = 0.0f});
```

The settings are, in this order, `filter_type`, `alignment`, `frequency`, `gain_db`, `q_factor`, `distance_mm`,
`target_frequency`, `target_q_factor` and `invert`. A type is a `tas58xx::FilterType`, for example
`tas58xx::FilterType::FILTER_TYPE_LOW_SHELF`, and an alignment a `tas58xx::Alignment`, for example
`tas58xx::Alignment::ALIGNMENT_LINKWITZ_RILEY_4`. `make_call()` gives the same as a call to fill in and `perform()`,
and `set_coefficients()` and `set_words()` take the arrays of the action above. On a [preset filter](#preset-filters),
`set_preset()` takes the number of a preset in its list, counted from 0, for example `id(voicing)->set_preset(1);`, and
returns the same.

`id(amp)->get_peak_gain_db(0)` is the level of the left channel that the [sensors](#sensor) show, `(1)` that of the
right.

All [Audio DAC Automations](https://esphome.io/components/audio_dac/#automations-audio_dac) are supported by this platform as well.

## Binary Sensor

The `tas58xx` binary sensor platform exposes the fault status of the amplifier. Each sensor is `ON` while the fault
is present and is updated every `update_interval` of the `tas58xx` platform.

```yaml
binary_sensor:
  - platform: tas58xx
    have_fault:
      name: "Amplifier Fault"
```

### Binary Sensor Configuration Variables

- **tas58xx_id** (*Optional*, [ID](https://esphome.io/guides/configuration-types/#id)): The ID of the `tas58xx` platform. Required
  when more than one amplifier is configured.
- **have_fault** (*Optional*): `ON` when any of the faults below is present, except `clock_fault` and the warnings
  (`over_temp_warning`, `over_temp_146c_warning`, `left_channel_cbc_over_current_warning` and
  `right_channel_cbc_over_current_warning`).
- **left_channel_dc_fault** (*Optional*): DC offset detected on the left output.
- **right_channel_dc_fault** (*Optional*): DC offset detected on the right output.
- **left_channel_over_current** (*Optional*): Over current on the left output.
- **right_channel_over_current** (*Optional*): Over current on the right output.
- **left_channel_cbc_over_current** (*Optional*): Cycle-by-cycle over current on the left output.
  Only available on TAS5825M.
- **right_channel_cbc_over_current** (*Optional*): Cycle-by-cycle over current on the right output.
  Only available on TAS5825M.
- **pvdd_over_voltage** (*Optional*): PVDD supply voltage too high.
- **pvdd_under_voltage** (*Optional*): PVDD supply voltage too low.
- **over_temp_shutdown** (*Optional*): The device shut down because it is too hot.
- **left_channel_cbc_over_current_warning** (*Optional*): Cycle-by-cycle current on the left output is close to the
  fault threshold. Logged as a warning. Only available on TAS5825M.
- **right_channel_cbc_over_current_warning** (*Optional*): Cycle-by-cycle current on the right output is close to the
  fault threshold. Logged as a warning. Only available on TAS5825M.
- **over_temp_146c_warning** (*Optional*): The device temperature has reached 146°C. Logged as a warning.
  Only available on TAS5825M.
- **over_temp_warning** (*Optional*): The device temperature is close to the shutdown threshold. Logged as a warning.
- **otp_crc_check** (*Optional*): The CRC check of the internal OTP memory failed.
- **bq_write_failed** (*Optional*): Writing the biquad filter coefficients failed.
- **load_eeprom_error** (*Optional*): Loading from EEPROM at boot failed. Only available on TAS5825M.
- **clock_fault** (*Optional*): The I²S clock is missing or invalid. This is normal whenever no audio is playing,
  so it is not logged and not included in `have_fault`.

A sensor marked as only available on TAS5825M fails validation when the amplifier is `model: tas5805m`.

All sensors accept the options from [Binary Sensor](https://esphome.io/components/binary_sensor/). They default to the `problem` device
class and the `diagnostic` entity category.

## Sensor

The `tas58xx` sensor platform shows how much of the DSP's +24 dB headroom the EQ of each channel uses: the highest level
along the channel's biquads, from 5 Hz to half the DSP rate, with the filters in use.

```yaml
sensor:
  - platform: tas58xx
    left_peak_gain:
      name: "Left Peak Gain"
    right_peak_gain:
      name: "Right Peak Gain"
```

### Sensor Configuration Variables

- **tas58xx_id** (*Optional*, [ID](https://esphome.io/guides/configuration-types/#id)): The ID of the `tas58xx` platform. Required
  when more than one amplifier is configured.
- **left_peak_gain** (*Optional*): The peak gain of the left channel in dB. With `dac_mode: pbtl` it is that of the one
  output.
- **right_peak_gain** (*Optional*): The peak gain of the right channel in dB. Available with `dac_mode: btl`.

Each sensor is updated at boot, and when a change of a filter, of the EQ mode or of the DSP rate moves the level. A
[channel volume](#channel-volume) is not part of it. The amplifier has at least one
[adjustable filter](#adjustable-filters) or [preset filter](#preset-filters). All sensors accept the options from
[Sensor](https://esphome.io/components/sensor/). They default to the `diagnostic` entity category.

## Switch

The `activate` switch activates the amplifier or puts it into deep sleep. Turning the switch ON does the
`tas58xx.activate` action, and turning it OFF does `tas58xx.deactivate`. The `eq_mode` switch turns the
[DSP filters](#dsp-filters) in `while_eq_on` on and off. The switches in
`invert_controls` and `filter_type_controls` set [adjustable filters](#adjustable-filters), and the channel silence
switches silence one [output channel](#channel-volume).

```yaml
switch:
  - platform: tas58xx
    activate:
      name: "Amplifier"
    eq_mode:
      name: "EQ"
    filter_type_controls:
      - name: "Subsonic Filter"
        adjustable_filter_id: subsonic
```

### Switch Configuration Variables

- **tas58xx_id** (*Optional*, [ID](https://esphome.io/guides/configuration-types/#id)): The ID of the `tas58xx` platform. Required
  when more than one amplifier is configured.
- **activate** (*Optional*): ON activates the amplifier, OFF puts it into deep sleep. All options from
  [Switch](https://esphome.io/components/switch/), except `restore_mode`, `restore_state` and `initial_state`. Defaults to the `config`
  entity category.
- **eq_mode** (*Optional*): ON runs every DSP filter. OFF turns off the filters in `while_eq_on`. Requires
  `dsp_filters` on the amplifier. If `while_eq_on` is empty, the switch does not change any filter and a warning is
  issued when compiling. All options from [Switch](https://esphome.io/components/switch/), except
  `restore_mode`, `restore_state` and `initial_state`. Defaults to the `config` entity category.
- **left_channel_silence** (*Optional*): ON silences the left output channel after its EQ. With `dac_mode: pbtl` it
  silences the one output. All options from [Switch](https://esphome.io/components/switch/); `restore_mode` defaults to
  `ALWAYS_OFF`, so the channel plays after a restart. Defaults to the `config` entity category.
- **right_channel_silence** (*Optional*): As `left_channel_silence`, for the right output channel. Available with
  `dac_mode: btl`.
- **invert_controls** (*Optional*, list): One switch per adjustable polarity. ON inverts the polarity:
  - **adjustable_filter_id** (**Required**, [ID](https://esphome.io/guides/configuration-types/#id)): The `id` of a
    `gain` filter of this amplifier with `invert` in its `controls:`, or a list of them (see
    [One Control Over Several Filters](#one-control-over-several-filters)).
  - All other options from [Switch](https://esphome.io/components/switch/), except `restore_mode`, `restore_state` and
    `initial_state`.
- **filter_type_controls** (*Optional*, list): One switch per filter that is turned on and off. ON is the type in the
  filter's list, OFF is `flat`:
  - **adjustable_filter_id** (**Required**, [ID](https://esphome.io/guides/configuration-types/#id)): The `id` of a
    typed filter of this amplifier whose `filter_type` list in `controls:` holds two items, a type and `flat`, or a list
    of them.
  - All other options from [Switch](https://esphome.io/components/switch/), except `restore_mode`, `restore_state` and
    `initial_state`.

At every boot the `activate` and `eq_mode` switches start ON. A switch of an adjustable filter restores its state, as
its other controls do, and starts from the filter's entry the first time. The component sets the state of these switches
at boot, so `restore_mode`, `restore_state` and `initial_state` are not supported on them and fail validation. The
activate switch shows whether the amplifier is active, and changes only after the amplifier accepted the command,
whether it came from the switch or from the `tas58xx.activate` and `tas58xx.deactivate` actions.

When the EQ mode switch is turned ON or OFF, the EQ changes are written with the output muted, so the filters never
change while sound is playing. The EQ mode switch also changes only after the amplifier accepted the mute, and a change
made while the I²S clock is stopped is written when audio starts.

## Select

The `tas58xx` select platform changes the mixer mode, the type and alignment of
[adjustable filters](#adjustable-filters) and the preset of [preset filters](#preset-filters), while the device is
running.

```yaml
select:
  - platform: tas58xx
    mixer_mode:
      name: "Amplifier Mixer Mode"
    alignment_controls:
      - name: "Crossover Alignment"
        adjustable_filter_id: [tweeter_high_pass, woofer_low_pass]
```

### Select Configuration Variables

- **tas58xx_id** (*Optional*, [ID](https://esphome.io/guides/configuration-types/#id)): The ID of the `tas58xx` platform. Required
  when more than one amplifier is configured.
- **mixer_mode** (*Optional*): A select for the input mixer, with the options `Stereo`, `Stereo inverse`, `Mono`,
  `Left` and `Right`, as described for `mixer_mode` above. With `dac_mode: pbtl` only `Mono`, `Left` and `Right` are
  available. All options from [Select](https://esphome.io/components/select/). Defaults to the `config` entity category.
- **filter_type_controls** (*Optional*, list): One select per filter that changes its type. Its options are the items of
  the filter's `filter_type` list, for example `Peaking` and `Low shelf`, with `Off` for `flat`:
  - **adjustable_filter_id** (**Required**, [ID](https://esphome.io/guides/configuration-types/#id)): The `id` of a
    typed filter of this amplifier with a `filter_type` list of two items or more in its `controls:`, or a list of them
    (see [One Control Over Several Filters](#one-control-over-several-filters)).
  - All other options from [Select](https://esphome.io/components/select/).
- **alignment_controls** (*Optional*, list): One select per filter that changes its alignment. Its options are the items
  of the filter's `alignment` list, for example `Linkwitz-Riley 4th order`:
  - **adjustable_filter_id** (**Required**, [ID](https://esphome.io/guides/configuration-types/#id)): The `id` of a
    `low_pass` or `high_pass` of this amplifier with an `alignment` list of two items or more in its `controls:`, or a
    list of them.
  - All other options from [Select](https://esphome.io/components/select/).
- **preset_controls** (*Optional*, list): One select per [preset filter](#preset-filters). Its options are the names of
  the filter's presets:
  - **preset_filter_id** (**Required**, [ID](https://esphome.io/guides/configuration-types/#id)): The `id` of a preset
    filter of this amplifier, or a list of them that have presets of the same names in the same order, for example one
    filter on the left and one on the right.
  - All other options from [Select](https://esphome.io/components/select/).

At every restart the mixer mode select starts with the `mixer_mode` of the `audio_dac`, so a selected mode lasts until
the next restart. A new mode is written immediately if audio is playing, otherwise when audio next starts. The selects
of the adjustable and preset filters restore the item last selected.

## Number

The `tas58xx` number platform sets the [adjustable filters](#adjustable-filters) and the volume of each
[output channel](#channel-volume) while the device is running.

```yaml
number:
  - platform: tas58xx
    gain_controls:
      - name: "Bass"
        adjustable_filter_id: bass
    frequency_controls:
      - name: "Hum Notch"
        adjustable_filter_id: hum_notch
        min_value: 40Hz
        max_value: 70Hz
```

### Number Configuration Variables

- **tas58xx_id** (*Optional*, [ID](https://esphome.io/guides/configuration-types/#id)): The ID of the `tas58xx` platform. Required
  when more than one amplifier is configured.
- **left_channel_volume** (*Optional*): The volume of the left output channel after its EQ, from `-24dB` to `24dB` in
  steps of 1 dB (see [Channel Volume](#channel-volume)). With `dac_mode: pbtl` it is that of the one output. All options
  from [Number](https://esphome.io/components/number/). Defaults to the `config` entity category.
- **right_channel_volume** (*Optional*): As `left_channel_volume`, for the right output channel. Available with
  `dac_mode: btl`.
- **gain_controls** (*Optional*, list): One number per adjustable gain, in dB:
  - **adjustable_filter_id** (**Required**, [ID](https://esphome.io/guides/configuration-types/#id)): The `id` of a
    typed filter of this amplifier with `gain` in its `controls:`, or a list of them (see
    [One Control Over Several Filters](#one-control-over-several-filters)).
  - **min_value** (*Optional*, dB): The lowest gain. Range: `-24dB` to `24dB`. Defaults to `-24dB`.
  - **max_value** (*Optional*, dB): The highest gain, above `min_value`. Range: `-24dB` to `24dB`. Defaults to `24dB`.
    On a `high_shelf`, `treble_shelf` or `high_pass` the device applies up to +18 dB, and a higher `max_value` gives a
    build warning.
  - **step** (*Optional*, dB): The step, at most the range. Defaults to `0.5dB`.
  - All other options from [Number](https://esphome.io/components/number/); the unit is dB, set by the component. No
    entity category by default, as these are the main controls of the device.
- **frequency_controls** (*Optional*, list): One number per adjustable frequency, in Hz:
  - **adjustable_filter_id** (**Required**, [ID](https://esphome.io/guides/configuration-types/#id)): The `id` of a
    typed filter of this amplifier with `frequency` in its `controls:`, or a list of them.
  - **min_value** (*Optional*, frequency): The lowest frequency. Range: `5Hz` to `20kHz`, and on a
    `linkwitz_transform` `15Hz` to `200Hz`. Defaults to the lowest frequency of that range.
  - **max_value** (*Optional*, frequency): The highest frequency, above `min_value`, in the same range. Defaults to
    the highest frequency of that range. On a `notch` or `all_pass_second_order`, `max_value` divided by the
    filter's `q_factor` is below 44.1 kHz.
  - **step** (*Optional*, frequency): The step, at most the range. Defaults to `10Hz`.
  - All other options from [Number](https://esphome.io/components/number/); the unit is Hz and the device class
    frequency, set by the component. Home Assistant shows a number of more than 256 steps as a box unless `mode` is
    `slider`.
- **q_factor_controls** (*Optional*, list): One number per adjustable Q:
  - **adjustable_filter_id** (**Required**, [ID](https://esphome.io/guides/configuration-types/#id)): The `id` of a
    typed filter of this amplifier with `q_factor` in its `controls:`, or a list of them.
  - **min_value** (*Optional*, float): The lowest Q. Its range is that of the filter's type, or the widest of the types
    in its `filter_type` list, and its default the lowest Q of that range. On a `notch` or `all_pass_second_order`, the
    filter's highest frequency divided by `min_value` is below 44.1 kHz.
  - **max_value** (*Optional*, float): The highest Q, above `min_value`, in the same range. Defaults to the highest Q of
    that range.
  - **step** (*Optional*, float): The step, at most the range. Defaults to `0.01`.
  - All other options from [Number](https://esphome.io/components/number/); the number has no unit.
- **distance_controls** (*Optional*, list): One number per adjustable delay of an `all_pass_first_order`, as the
  distance sound travels in it, in millimetres:
  - **adjustable_filter_id** (**Required**, [ID](https://esphome.io/guides/configuration-types/#id)): The `id` of a
    typed filter of this amplifier with `distance` in its `controls:`, or a list of them.
  - **min_value** (*Optional*, distance): The shortest distance. Range: `5.5mm` to `343mm`; a plain number is in
    millimetres. Defaults to `5.5mm`.
  - **max_value** (*Optional*, distance): The longest distance, above `min_value`, in the same range. Defaults to
    `343mm`.
  - **step** (*Optional*, distance): The step, at most the range. Defaults to `0.5mm`.
  - All other options from [Number](https://esphome.io/components/number/); the unit is mm and the device class
    distance, set by the component.
- **target_frequency_controls** (*Optional*, list): One number per adjustable `target_frequency` of a
  `linkwitz_transform`, in Hz. As `frequency_controls`, with a range of `15Hz` to `200Hz` and a step that defaults to
  `1Hz`.
- **target_q_factor_controls** (*Optional*, list): One number per adjustable `target_q_factor` of a
  `linkwitz_transform`. As `q_factor_controls`, with a range of `0.3` to `2`.

The filter's `controls:` value lies within its number's `min_value` and `max_value`. One `tas58xx` number entry holds
the controls of one amplifier.

## Configuration Examples

### Stereo Speakers

```yaml
i2c:
  sda: GPIOXX
  scl: GPIOXX

i2s_audio:
  - id: i2s_output
    i2s_lrclk_pin: GPIOXX
    i2s_bclk_pin: GPIOXX

audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    enable_pin: GPIOXX
    volume_max_db: 0dB

speaker:
  - platform: i2s_audio
    id: amp_speaker
    i2s_audio_id: i2s_output
    i2s_dout_pin: GPIOXX
    dac_type: external
    channel: stereo
    audio_dac: amp
```

### Raw Biquads From the TI Tuning Software

A `-4dB` cut at 63 Hz on both speakers and a boost of about `+3dB` at 630 Hz on the left speaker only. The
[EQ mode switch](#switch) turns the cut off and on; the boost stays on:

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
```

### Tone Controls

Bass and treble for both speakers as numbers, a fixed notch against mains hum, and a switch that turns bass and treble
off:

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - filter_type: notch
          channel: both
          frequency: 50Hz
          q_factor: 10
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
      - name: "Bass"
        adjustable_filter_id: bass
        min_value: -12dB
        max_value: 12dB
      - name: "Treble"
        adjustable_filter_id: treble
        min_value: -12dB
        max_value: 12dB

switch:
  - platform: tas58xx
    eq_mode:
      name: "EQ"
```

### Subwoofer and Full Range Speaker

The subwoofer is on the left output and the full range speaker on the right, crossed over at 80 Hz. A number matches
the level of the subwoofer:

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    mixer_mode: mono
    dsp_filters:
      always_on:
        - {filter_type: low_pass, channel: left, alignment: linkwitz_riley_4, frequency: 80Hz}
        - {filter_type: high_pass, channel: left, alignment: butterworth_2, frequency: 25Hz}
        - {filter_type: high_pass, channel: right, alignment: linkwitz_riley_4, frequency: 80Hz}

number:
  - platform: tas58xx
    left_channel_volume:
      name: "Subwoofer Volume"
```

### Two-Way Speaker

A fourth order Linkwitz-Riley crossover at 2 kHz, woofer on the left output and tweeter on the right; an all pass that
delays the tweeter by its 20 mm offset; a subsonic high pass at 30 Hz on the woofer; and two filters the
[EQ mode switch](#switch) turns off: a baffle step boost of 3 dB below 450 Hz and a `-3dB` cut at 120 Hz, both on the
woofer:

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    mixer_mode: mono
    dsp_filters:
      always_on:
        - {filter_type: low_pass, channel: left, alignment: linkwitz_riley_4, frequency: 2kHz}
        - {filter_type: high_pass, channel: right, alignment: linkwitz_riley_4, frequency: 2kHz}
        - {filter_type: all_pass_first_order, channel: right, distance: 20mm}
        - {filter_type: high_pass, channel: left, alignment: butterworth_2, frequency: 30Hz}
      while_eq_on:
        - {filter_type: low_shelf, channel: left, frequency: 450Hz, gain: 3dB}
        - {filter_type: peaking, channel: left, frequency: 120Hz, gain: -3dB, q_factor: 1.0}

switch:
  - platform: tas58xx
    eq_mode:
      name: "EQ"
```

### Single Speaker (PBTL)

```yaml
audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dac_mode: pbtl
    mixer_mode: mono
```

### Deep Sleep When Idle

```yaml
media_player:
  - platform: speaker
    # ...
    on_play:
      - tas58xx.activate: amp
    on_idle:
      - tas58xx.deactivate: amp
```

## See Also

- [Audio DAC Component](https://esphome.io/components/audio_dac/)
- [TAS5805M datasheet (Texas Instruments)](https://www.ti.com/product/TAS5805M)
- [TAS5825M datasheet (Texas Instruments)](https://www.ti.com/product/TAS5825M)
