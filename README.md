# sdrangel-rxtx-sync

Automatic Rx/Tx frequency and offset synchronizer for **SDRangel** (updated and tested for **SDRangel 8.2.0+**), built for full-duplex and transverter/satellite setups (such as QO-100).

## Features

- **Rx-to-Tx Frequency Offset Mirroring:** Continuously reads `inputFrequencyOffset` from the Rx demodulator channel (`R0`) and mirrors it to the Tx modulator channel (`T1`), with an optional fixed `--offset` in Hz.
- **Device Center Frequency Alignment:** Keeps the secondary/Tx device set (`R1`) `centerFrequency` aligned with the primary Rx device set (`R0`) `centerFrequency` (checking `/device/settings` first and falling back to `/device/report`).
- **Hardware-Agnostic Discovery:** Dynamically inspects `deviceHwType` and `*InputSettings` / `*OutputSettings` payloads across SDR hardware (LimeSDR, USRP, HackRF, PlutoSDR, RTL-SDR, SDRplay, etc.) without hardcoding a specific SDR plugin schema.
- **Automatic Device Set & Channel Discovery:** Queries `/sdrangel/devicesets` to automatically detect Rx (`direction == 0`) and Tx (`direction == 1`) device sets and locate matching demodulator/modulator channels (`SSBDemod` / `SSBMod` preferred, or any channel exposing `inputFrequencyOffset`).
- **Minimal `PATCH` Payloads:** Sends only changed target fields (`centerFrequency` or `inputFrequencyOffset`) along with type/direction metadata to avoid read-only field rejections in SDRangel 8.2.0+.
- **Jitter Deadband & Auto-Reconnect:** Optional `--deadband` (Hz) ignores tiny frequency jitter, and automatic retry logic reconnects cleanly if SDRangel restarts or is temporarily unreachable.

## How It Works

On each sync cycle (`--delay`, default `0.3s`):

1. **Discovery (on startup and after reconnect):** Queries `GET /sdrangel/devicesets` to identify the Rx device set (`R0`), Tx device set (`T1`), frequency-aligned device set (`R1`, defaults to `T1`), and active demodulator/modulator channel indices—unless explicitly overridden via CLI flags.
2. **Read Rx State:** Fetches `inputFrequencyOffset` from `R0`'s demodulator channel and `centerFrequency` from `R0`'s device settings/report.
3. **Sync Tx Offset:** Computes `applied_shift = round(rx_shift + offset)` and sends a minimal `PATCH` to `T1`'s modulator channel only if the difference exceeds `--deadband`.
4. **Align Device Center Frequency:** Sends a minimal `PATCH` to `R1`'s device settings only if its `centerFrequency` differs from `R0`'s by more than `--deadband`.

## Requirements

- Python 3.8+
- `requests` library (`pip install requests` or `sudo apt install python3-requests`)
- SDRangel running with its Web REST API enabled (default `http://localhost:8091`)

## Examples

Run a single sync pass with verbose output:

```bash
python3 rxtxsync.py --once --verbose
```

Run continuously in the foreground:

```bash
python3 rxtxsync.py --verbose
```

Mirror Rx shift to Tx with a fixed `+800 Hz` offset and ignore `<= 5 Hz` jitter:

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

## CLI Options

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

---

## Keyboard PTT Audio Toggle (`ptt.py`)

`ptt.py` provides a lightweight terminal-based Push-To-Talk (PTT) toggle for SSB operation in SDRangel using the **SPACE** key.

### How It Toggles

Each press of the **SPACE** bar alternates between **TX** and **RX** states:

- **TX Mode:** Enables the Tx SSB modulator's **Audio input** (`modAFInput = 3`). By default, the Rx SSB demodulator audio stays active so you can monitor your own satellite downlink; pass `--mute-rx` to also mute Rx audio output (`audioMute = 1`) during TX.
- **RX Mode:** Disables the Tx SSB modulator's **Audio input** (`modAFInput = 0`). If `--mute-rx` is enabled, unmutes the Rx SSB demodulator audio output (`audioMute = 0`).

*(Note: Keep the terminal window running `ptt.py` focused when pressing **SPACE**. Press `q` or `Ctrl+C` to exit.)*

### `ptt.py` Usage Examples

Start with default full-duplex satellite downlink monitoring (RX audio remains active during TX):

    python3 ptt.py --verbose

Mute RX demodulator audio output while transmitting (`--mute-rx`):

    python3 ptt.py --mute-rx --verbose

Explicitly specify Rx and Tx device set and channel indices:

    python3 ptt.py --mute-rx --rx-device-set 0 --rx-channel 0 --tx-device-set 1 --tx-channel 0 --verbose

Connect to SDRangel on a remote host or custom port:

    python3 ptt.py --host 192.168.1.50 --port 8091

### `ptt.py` CLI Options

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--host` | `localhost` | SDRangel REST API host |
| `--port` | `8091` | SDRangel REST API port |
| `--mute-rx` | `false` | Mute RX SSB demodulator audio output during TX and unmute on RX |
| `--rx-device-set` | auto | Override Rx device set index (used with `--mute-rx`) |
| `--rx-channel` | auto | Override Rx demodulator channel index (used with `--mute-rx`) |
| `--tx-device-set` | auto | Override Tx device set index |
| `--tx-channel` | auto | Override Tx modulator channel index |
| `--channel-hint` | `ssb` | Preferred channel type substring during auto-discovery |
| `--verbose` | `false` | Print detailed REST `PATCH` logs on each toggle |
Commit and Push

## Acknowledgments

Developed for SDRangel QO-100 operation, with assistance from Gemini for scripting and documentation.
