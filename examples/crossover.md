# Two-way active crossover

This example makes a board with one TAS5805M or TAS5825M the electronics of a two-way active speaker cabinet. One output
drives the tweeter and the other the mid (or woofer), each through its side of the crossover. The example does what the
crossover mode of the `crossover` branch of craigmillard86/esphome-tas58xx does, with that branch's entity names and
starting values, built from the filters and controls of the tas58xx EQ component. The [README](README.md) of this folder
shows how to turn it on in a board file and compile it.

## The file

`eq-crossover.yaml` holds the whole crossover. Its parts, in order:

| Part | What it holds |
|---|---|
| `substitutions` | The settings the speaker starts with: the part to change for another cabinet |
| `.peq_bands` | What the 12 bands of the parametric EQ share: their starting values, and the ranges of their numbers |
| `audio_dac` | The amplifier and its filters |
| `number`, `select`, `switch`, `sensor`, `binary_sensor` | The controls of the filters, and the sensors |
| `script`, `button` | The scripts that work out a filter from other settings, and the export and reset buttons |
| `esphome`, `media_player` | The scripts to run at boot and when the volume changes |

## What each driver plays through

The table lists the filters of each driver, the entities that set them, and how they start:

| Filter | Driver | Set by | Starts |
|---|---|---|---|
| Crossover: a high pass on the tweeter, a low pass on the mid | both | Crossover Frequency, Crossover Filter | Linkwitz-Riley 4th order at 2500 Hz |
| Level and polarity | each | Tweeter Gain, Mid Gain, Headroom Compensation, Tweeter Invert Polarity, Mid Invert Polarity | tweeter -3 dB, mid 0 dB |
| Delay: a first order all pass, for the driver whose sound arrives first | each | the Tweeter Delay and Mid Delay switches, their Delay Distance numbers | off |
| Subsonic filter: a high pass that protects the mid at low frequencies | mid | Subsonic Filter, Subsonic Frequency | off |
| Linkwitz transform: more bass from a sealed box | mid | Linkwitz Transform, Linkwitz Box f0 and Q0, Linkwitz Target fp and Qp | off |
| Baffle step: the bass that a narrow front baffle loses | mid | Baffle Width, Baffle Placement | off, at a width of 0 |
| Notch: takes down the breakup peak of the tweeter | tweeter | Tweeter Notch Frequency, Gain and Q | off, at 0 dB |
| Air shelf at 10 kHz | tweeter | Air Shelf Gain | 0 dB |
| Loudness: a shelf at 200 Hz on the mid and one at 4 kHz on the tweeter | both | Loudness, Loudness Reference, the volume | off |
| Parametric EQ: 6 bands, each a peak, a low shelf or a high shelf | each | Type, Frequency, Gain and Q of each band | 0 dB |

The tweeter uses 13 of the 15 biquads of its channel, and the mid 14. The EQ switch turns off the air shelf, the
loudness and the parametric EQ. The other filters are always on, so the tweeter always plays through its high pass.

Each driver also has a volume and a mute switch after its filters, a peak gain sensor and an over current sensor. They
belong to an output channel, and `tweeter_channel` in `eq-crossover.yaml` gives them the name of the driver on that channel.

## The scripts

Some settings set a filter through a calculation. A template entity holds the setting, and a script sets the filter with
the `tas58xx.set_filter` action or the same change in a lambda:

- `apply_driver_gains` sets the level of each driver to its gain. With Headroom Compensation on, it lowers the level by
  the highest level that the other filters of the driver reach above 0 dB, so a boost takes the driver down instead of
  clipping. It runs again each time a peak gain sensor shows that another filter moved the level.
- `apply_baffle_step` sets a low shelf at 343 / (pi x width) Hz, with the width in metres, to 6 dB for a freestanding
  speaker, 3 dB near a wall and 0 dB in a corner.
- `apply_loudness` raises the two loudness shelves in proportion to how far the volume is below Loudness Reference, up
  to +6 dB and +4 dB at 30 dB below it, in steps of 0.5 dB. It runs each time the volume of the media player changes.
- `export_crossover` writes the settings in use to the log, and `reset_crossover` sets every setting back to the
  substitutions. The two buttons run them. The reset leaves the channel volumes (Tweeter Volume and Mid Volume) as they
  are set.

The settings are saved. After a restart the controls of the filters restore theirs, and `on_boot` runs the first three
scripts with the restored template entities.

## Coming from the crossover branch

Each option of the branch's `crossover:` block is a substitution of `eq-crossover.yaml`. The entities have the names of the
branch, and the table lists the ones that work in another way:

| Crossover branch | This example |
|---|---|
| EQ Mode, a select | EQ, a switch. OFF turns off the air shelf, the loudness and the parametric EQ, and the crossover stays, where the branch mutes the tweeter |
| Tweeter Channel, a select | the `tweeter_channel` substitution, set when compiling |
| Tweeter Delay and Mid Delay, numbers where 0 mm is off | switches with these names, with the numbers Tweeter Delay Distance and Mid Delay Distance, from 5.5 mm to 50 mm |
| Subsonic Filter, a number where 0 Hz is off | a switch with this name, with the number Subsonic Frequency, from 10 Hz to 100 Hz |
| Linkwitz Box f0 and Linkwitz Target fp, where 0 Hz is off | the Linkwitz Transform switch, and the two numbers from 15 Hz to 200 Hz |
| Tweeter Notch Frequency, where 0 Hz is off | from 1 kHz to 20 kHz; the notch is off while Tweeter Notch Gain is 0 dB |
| Crossover Filter with the options LR2, LR4, BW2 and BW4 | the same four filters with their full names, such as Linkwitz-Riley 4th order |
| Channel Volume Left and Channel Volume Right | Tweeter Volume and Mid Volume |

The example differs from the branch in these points too:

- A change that would take a channel above the +24 dB of the DSP is not applied, and its control shows the value in use
  again.
- The peak gain sensors show the highest level along the filters of a driver, the input included, from 5 Hz to half the
  rate of the DSP. The branch shows the level after all of its filters, from 20 Hz to 20 kHz.
- Headroom Compensation uses that level, so it also counts a boost that a later filter takes back.
- A change of the crossover, a delay, the subsonic filter or the Linkwitz transform is written with the output muted for
  a moment. The other filters change while sound plays.
- The filters are calculated for the rate the DSP runs at, 96 kHz or 88.2 kHz, so there is no `dsp_sample_rate`.
- The filters are written when audio first starts, with the output muted until all of them are written, so the board
  needs no sound at boot. The branch also reads the filters back, and has the Times Faults Cleared sensor.
- Any Faults leaves out the clock fault, which is normal while no audio plays. The component has a binary sensor of its
  own for it, `clock_fault`.
