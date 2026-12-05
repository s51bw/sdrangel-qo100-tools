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

## Usage

Run a single sync pass with verbose logging to verify discovery and mapping:

```bash
python3 rxtxsync.py --once --verbose

