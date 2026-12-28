# Examples

An example is two files: a board file, which is the one to flash, and an EQ file, which the board file includes. Every
board file works with every EQ file.

| Board file | The board |
|---|---|
| [`louder-esp32-s3.yaml`](louder-esp32-s3.yaml) | Louder-ESP32-S3, with a TAS5805M |
| [`louder-esp32.yaml`](louder-esp32.yaml) | Louder-ESP32, with a TAS5805M |
| [`audio-brick-s3.yaml`](audio-brick-s3.yaml) | Esparagus Audio Brick S3, with a TAS5825M |
| [`louder-esparagus-plus-s3.yaml`](louder-esparagus-plus-s3.yaml) | Louder Esparagus Plus S3, with a TAS5825M |

| EQ file | What the device does |
|---|---|
| [`eq-graphic-eq.yaml`](eq-graphic-eq.yaml) | A stereo player with a 15-band graphic EQ |
| [`eq-bi-amp.yaml`](eq-bi-amp.yaml) | A player with a 15-band graphic EQ for each output, for example for two different speakers |
| [`eq-presets.yaml`](eq-presets.yaml) | A player with a choice of a low pass or a high pass for each output, for example for a subwoofer on one output and a full range speaker on the other |
| [`eq-crossover.yaml`](eq-crossover.yaml) | The electronics of a two-way active speaker cabinet: one output drives the tweeter and the other the mid (or woofer). [crossover.md](crossover.md) describes it |

The board file holds the chip, the pins, the network, the speaker and the media player. The EQ file holds the amplifier
and its filters, and all their controls. Where the same settings are used many times, the file names them once with
`&name` and uses them again as `*name`, or as `<<: *name` to add other keys to them.

## Choosing the EQ

A board file lists the four EQ files under `packages`, and one of them is turned on. For another one, move the `#`:

```yaml
packages:
  # eq: !include eq-graphic-eq.yaml # a 15-band graphic EQ
  # eq: !include eq-bi-amp.yaml     # a 15-band graphic EQ for each output
  eq: !include eq-presets.yaml      # a low pass or a high pass for each output
  # eq: !include eq-crossover.yaml  # a two-way active speaker cabinet
```

The settings of an EQ file are the `substitutions` at its top. Change them there, or write them under `substitutions` in
the board file, whose values are used first.

## Compiling an example

Copy the board file and the EQ file to your ESPHome configuration folder. ESPHome fetches the tas58xx EQ component of
this repository from GitHub, and the ESPHome change that passes the sample rate to the audio DAC (esphome PR 24720). The
examples need the `dev` version of ESPHome, and the secrets `esphome_wifi_ssid`, `esphome_wifi_password` and
`esphome_ota_password` in your `secrets.yaml`. Then run ESPHome in that folder, for example:

```
esphome run louder-esp32-s3.yaml
```

Flash the first time over USB, so that the board also gets the bootloader and the partitions of the example.

For another board, start from the board file with the same chip, and change:

- `amplifier` and `enable_pin` in the `substitutions`;
- the pins of the I²C bus of the amplifier and of the I²S speaker, the flash and the PSRAM;
- the `model` of `sendspin`, the name that a Sendspin server shows.

The EQ files use three IDs of the board file: the speaker plays through `audio_dac: external_dac`, the media player is
`external_media_player`, and it turns the switch `enable_dac` on and off.

## Graphic EQ

`eq-graphic-eq.yaml` and `eq-bi-amp.yaml` have 15 bands from 20 Hz to 16 kHz. Each band is an `equalizer`
filter with a gain number from -15 dB to 15 dB. In the first file a band is on both channels. In the second each channel
has its own 15 bands, and so 30 numbers in all.

The numbers can change while sound plays. The EQ switch turns all bands off and on again. A gain that would take a
channel above the +24 dB of the DSP is not applied, and its number shows the gain in use again. The two peak gain
sensors show how much of the +24 dB each channel uses.

## Presets

`eq-presets.yaml` has a preset filter for each channel and a select that chooses its preset. The 21 presets are
listed under the left channel, and the right channel uses the same list:

- `Flat` passes the signal unchanged.
- `LF 60 Hz` to `LF 150 Hz`, in steps of 10 Hz, are low passes of 24 dB per octave, for a subwoofer.
- `HF 60 Hz` to `HF 150 Hz` are high passes of the same slope, for the speaker that plays the rest.

A low pass or a high pass is made of two `chebyshev_2` filters. Away from its `frequency`, the pass band of each one is
at -0.5 dB, so a high pass preset also has a shelf of 1 dB that brings the level back to 0 dB.

The two preset filters are in `while_eq_on`, so the EQ switch turns them off, and the speaker then plays the full range.
The build shows a warning about this for each channel. For a speaker that needs its filter at all times, move its entry
to `always_on` and take out `ignore_eq_protection_checks`. With both entries there, the EQ switch has nothing to turn
off, so take out `eq_mode` too.

## Coming from another component

The table lists what each example does from the external components mrtoy-me/esphome-tas58xx and
craigmillard86/esphome-tas58xx, branch `crossover`:

| EQ mode of the other component | Example |
|---|---|
| EQ Crossover (the `crossover` branch) | [`eq-crossover.yaml`](eq-crossover.yaml) |
| EQ 15 Band | [`eq-graphic-eq.yaml`](eq-graphic-eq.yaml) |
| EQ BIAMP 15 Band | [`eq-bi-amp.yaml`](eq-bi-amp.yaml) |
| EQ Presets | [`eq-presets.yaml`](eq-presets.yaml) |

The bands and the presets have the same filters as there. They are calculated for the rate the DSP runs at, 96 kHz or
88.2 kHz, where the other components hold values for 96 kHz. The EQ Mode select is the EQ switch here.
