# sdrangel-rxtx-sync

Synchronizes Rx and Tx tuning in **SDRangel** (tested with SDRangel 8.2.0):

- Mirrors the Rx channel `inputFrequencyOffset` to the Tx channel `inputFrequencyOffset` (with an optional fixed `--offset` in Hz).
- Aligns the frequency-aligned device set (`R1`) `centerFrequency` to the reference Rx device set (`R0`) `centerFrequency`.
- Auto-discovers Rx/Tx device sets and demod/modulator channels from `/sdrangel/devicesets`, while supporting CLI overrides for custom setups.

## Requirements

- Python 3.8+
- `requests` (`pip install requests`)
- SDRangel running with its Web REST API enabled (default `http://localhost:8091`)

## Usage

Run a single check with verbose output:

```bash
python3 rxtxsync.py --once --verbose
