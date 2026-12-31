# esphome-tas58xx-eq-micro-dsp

The tas58xx EQ component is an ESPHome external component that adds EQ to the TI TAS5805M and TAS5825M audio DACs. It is
based on the tas58xx core component, the one that is part of ESPHome, and is used in its place. In the YAML both have
the name `tas58xx`.

The current plan is to submit 12 pull requests (PRs) that introduce these features into the tas58xx core component. This
will take some time and is not guaranteed to succeed. Two of them have been submitted so far:
[PR 23804](https://github.com/esphome/esphome/pull/23804) adds the raw biquads and is merged, and
[PR 24042](https://github.com/esphome/esphome/pull/24042) adds the EQ switch and is in review. This tas58xx EQ component
already incorporates all of the planned EQ features (all 12 PRs).

The tas58xx EQ component is a **beta**. It needs the `dev` version of ESPHome, and its options can still change.

## What it adds

The DSP of the DAC has 15 biquads for each channel. The tas58xx EQ component adds the following to the tas58xx core
component:

- **Raw biquads**: filters designed elsewhere, for example in REW or in the manufacturer's tuning software, given by
  their `coefficients` or `words`.
- **Typed filters**: filters set by type, frequency, gain and Q in the YAML, such as `equalizer`, `low_shelf`,
  `high_pass`, `notch` and `linkwitz_transform`.
- **Adjustable filters**: typed filters whose settings are changed while the device runs, by numbers, selects, switches,
  actions and lambdas. The controls save their settings and restore them at boot.
- **Preset filters**: named sets of typed filters, one of which is chosen by a select, an action or a lambda.
- **An EQ switch**: it turns the filters under `while_eq_on` off and on, and the filters under `always_on` stay on.
- **Channel volume and silence**: a volume and a switch to silence each output channel.
- **A headroom check**: the level of each channel is checked against the +24 dB headroom of the DSP, when the YAML is
  compiled and each time a setting is changed. Two sensors show the peak gain in use.

The filters set by type are calculated on the ESP32 by the [micro-dsp](https://github.com/micro-dsp/micro-dsp) library,
for the rate the DSP runs at: 96 kHz, or 88.2 kHz with 44.1 kHz audio. The build fetches the library from the ESP
Component Registry.

## Using it

The tas58xx EQ component runs on an ESP32 with the ESP-IDF framework, version 5.5.4 or newer. It needs a change to
ESPHome that passes the sample rate of the audio to the audio DAC ([esphome PR
24720](https://github.com/esphome/esphome/pull/24720)). Until that change is part of ESPHome, the second entry of
`external_components` adds it:

```yaml
external_components:
  - source: github://mrtoy-me/esphome-tas58xx-eq-micro-dsp
    components: [tas58xx]
  # The sample rate change, until it is part of ESPHome
  - source: github://pr#24720
    components: [audio_dac, speaker, i2s_audio]

audio_dac:
  - platform: tas58xx
    model: tas5805m
    id: amp
    dsp_filters:
      always_on:
        - filter_type: equalizer
          channel: both
          frequency: 100Hz
          gain: -3dB
          q_factor: 1
```

## Changes

31 December 2026, compared with the version of 28 December 2026:

- A channel whose level goes above +24 dB fails validation. This now includes a channel with only raw biquads
  (`coefficients` or `words`), which gave a warning before. Such a configuration could clip. Lower a gain level on that
  channel.
- The component runs on ESP-IDF 5.5.4 or newer; before, it needed 6.1. It uses micro-dsp 0.4.1.
- The headroom check also finds the peak of very narrow raw biquads (`coefficients` or `words`).
- The config dump has one entry for all DSP filters, and the build log names each biquad `BQ1`, `BQ2` and so on.

## Documentation

| Document | Use it to |
|---|---|
| [tas58xx EQ component reference](docs/tas58xx.md) | Look up every option, range, action and entity |
| [EQ docs by examples](docs/eq_docs_by_examples.md) | Try each EQ feature with a short example |
| [Example YAML by Board](examples/README.md) | Flash a complete device: a graphic EQ, a graphic EQ for each output, a choice of low pass and high pass presets, or a two-way active speaker |

## What has been tested

| DAC | Test |
|---|---|
| TAS5805M | Every filter type was run at 48 kHz with this version, and at 44.1 kHz with an earlier one. The two-way active speaker example was run at 48 kHz, with its controls, its reset and its saved settings |
| TAS5825M | Six sets of filters were measured with a microphone at 48 kHz. The measured response was within 0.3 dB of the calculated response |

The examples are compiled for all four boards but have not been tested on actual hardware, except the two-way active
speaker example, which was run on a board with an ESP32 and a TAS5805M DAC, with the Louder-ESP32 board file.

## Reporting a test

Test reports are welcome as issues on this repository.
[Reporting a test](docs/eq_docs_by_examples.md#reporting-a-test) lists what to include.

## Licence

The tas58xx EQ component has the ESPHome licence ([LICENSE](LICENSE)): the C++ files are GPLv3, and the Python and other
files are MIT.
