# sdrangel-qo100-tools

Tools for operating **SDRangel** on QO-100 / SSB stations (tested with SDRangel 8.2.0+):

- **`rxtxsync.py`** — Synchronizes Rx and Tx tuning:
  - Mirrors Rx `inputFrequencyOffset` to Tx `inputFrequencyOffset` (with optional fixed `--offset` in Hz).
  - Aligns the secondary/Tx device set (`R1`) `centerFrequency` to the primary Rx device set (`R0`) `centerFrequency`.
  - Auto-discovers Rx/Tx device sets and channels from `/sdrangel/devicesets`, with optional CLI overrides.
- **`ptt.py`** — Keyboard PTT toggle for stations without a MIDI controller:
  - Press `SPACE` to toggle Tx SSB modulator audio input (`modAFInput` between `3` and `0`), with optional `--mute-rx` to mute Rx SSB demodulator audio (`audioMute`) while transmitting.
  - Press `q` or `Ctrl+C` to quit.
- **`ctr2-midi.py`** — Integrates a CTR2-MIDI controller (`XIAO_ESP32S3` USB MIDI) via SDRangel's REST API:
  - Fine-tunes Rx SSB demodulator `inputFrequencyOffset` (`R0:0`) using the rotary encoder (`CC 102`, absolute delta tracking with automatic offset re-sync after mouse jumps), keeping the `R0` center frequency fixed.
  - Toggles Tx SSB modulator audio input (`modAFInput` between `3` and `0`) and optional Rx demodulator audio mute (`audioMute`) on button press (`Note 3`), with automatic RX restoration on exit.

## Requirements

- Python 3.8+
- `requests` (`pip install requests` or `sudo apt install python3-requests`)
- For `ctr2-midi.py`: `mido` and `python-rtmidi` (`sudo apt install python3-mido python3-rtmidi`), plus ALSA MIDI tools (`sudo apt install alsa-utils`) for inspecting MIDI ports/events
- SDRangel running with its Web REST API enabled (default `http://localhost:8091`)

## Examples

### `rxtxsync.py`

Run a single sync pass with verbose output:

```bash
python3 rxtxsync.py --once --verbose
```

Run continuously in the foreground:

```bash
python3 rxtxsync.py --verbose
```

Mirror Rx shift to Tx with a fixed `+800 Hz` offset and ignore changes of 5 Hz or less:

```bash
python3 rxtxsync.py --offset 800 --deadband 5 --verbose
```

Override device set and channel indices explicitly:

```bash
python3 rxtxsync.py --r0-device-set 0 --r0-channel 0 --r1-device-set 1 --t1-device-set 1 --t1-channel 0 --verbose
```

Target non-SSB channels that expose `inputFrequencyOffset`:

```bash
python3 rxtxsync.py --channel-hint nfm --verbose
```

Connect to SDRangel on a remote host or custom REST API port:

```bash
python3 rxtxsync.py --host 192.168.1.50 --port 8091 --verbose
```

### `ptt.py`

Run keyboard `SPACE` PTT toggle with RX demodulator audio muting during TX:

```bash
python3 ptt.py --mute-rx --verbose
```

Run keyboard `SPACE` PTT toggle while leaving RX monitor audio active:

```bash
python3 ptt.py
```

### `ctr2-midi.py`

Run fine-tuning (`50 Hz` per detent) and PTT toggle with RX audio muting during TX:

```bash
python3 ctr2-midi.py --mute-rx --step-hz 50 --verbose
```

Use custom MIDI CC/note mappings or explicit device/channel indices:

```bash
python3 ctr2-midi.py --cc 102 --note 3 --tune-device-set 0 --tune-channel 0 --tx-device-set 1 --tx-channel 0
```

Inspect CTR2-MIDI events first if your controller uses different CC or note numbers:

```bash
aseqdump -l
aseqdump -p "XIAO_ESP32S3"
```

## CLI Options

### `rxtxsync.py`

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--offset` | `0` | Fixed Hz offset added to Rx shift before applying to Tx |
| `--deadband` | `0` | Ignore changes smaller than or equal to this many Hz |
| `--host` | `localhost` | SDRangel REST API host |
| `--port` | `8091` | SDRangel REST API port |
| `--delay` | `0.3` | Polling interval in seconds between sync cycles |
| `--r0-device-set` | auto | Override reference Rx device set index |
| `--r0-channel` | auto | Override Rx demodulator channel index |
| `--r1-device-set` | auto | Override device set index whose center frequency aligns to `R0` |
| `--t1-device-set` | auto | Override Tx device set index |
| `--t1-channel` | auto | Override Tx modulator channel index |
| `--channel-hint` | `ssb` | Preferred channel type substring during auto-discovery |
| `--once` | `false` | Run one sync iteration and exit |
| `--verbose` | `false` | Print detailed discovery, status, and update logs |

### `ptt.py`

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--host` | `localhost` | SDRangel REST API host |
| `--port` | `8091` | SDRangel REST API port |
| `--mute-rx` | `false` | Also mute Rx SSB demodulator audio during TX |
| `--rx-device-set` | auto | Override Rx device set index (used with `--mute-rx`) |
| `--rx-channel` | auto | Override Rx demodulator channel index (used with `--mute-rx`) |
| `--tx-device-set` | auto | Override Tx device set index |
| `--tx-channel` | auto | Override Tx modulator channel index |
| `--channel-hint` | `ssb` | Preferred channel type substring during auto-discovery |
| `--verbose` | `false` | Print detailed REST PATCH logs |

### `ctr2-midi.py`

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--host` | `localhost` | SDRangel REST API host |
| `--port` | `8091` | SDRangel REST API port |
| `--midi-port` | `XIAO` | Substring of ALSA MIDI input port name |
| `--cc` | `102` | MIDI CC number for rotary encoder fine tuning |
| `--step-hz` | `100` | Frequency delta step in Hz per rotary encoder detent |
| `--note` | `3` | MIDI note number for PTT TX/RX toggle button |
| `--mute-rx` | `false` | Mute Rx demodulator audio (`audioMute = 1`) while TX audio input is active |
| `--tune-device-set` | auto | Override Rx device set index for fine tuning |
| `--tune-channel` | auto | Override Rx demodulator channel index for fine tuning |
| `--rx-device-set` | auto | Override Rx device set index (used with `--mute-rx`) |
| `--rx-channel` | auto | Override Rx demodulator channel index (used with `--mute-rx`) |
| `--tx-device-set` | auto | Override Tx device set index |
| `--tx-channel` | auto | Override Tx modulator channel index |
| `--channel-hint` | `ssb` | Preferred channel type substring during auto-discovery |
| `--verbose` | `false` | Print detailed REST PATCH logs |

## Acknowledgment
Developed with assistance from Gemini AI.

