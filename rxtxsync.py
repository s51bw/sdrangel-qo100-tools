#!/usr/bin/env python3
"""
General Rx/Tx frequency and offset synchronizer for SDRangel.

- Auto-discovers active Rx / Tx device sets and demod / mod channels (with CLI overrides).
- Gracefully waits when SDRangel is not started or Rx/Tx devices/channels are not opened yet.
- Mirrors Rx channel inputFrequencyOffset -> Tx channel inputFrequencyOffset (with optional --offset).
- Aligns R1 device centerFrequency to R0 device centerFrequency (checking settings, then report).
"""

import argparse
import time
from datetime import datetime
import requests

SDRANGEL_HOST = "localhost"
SDRANGEL_PORT = 8091

SYNC_DELAY = 0.3
RECONNECT_DELAY = 10
REQUEST_TIMEOUT = 5


class SetupNotReadyError(Exception):
    """Raised when SDRangel is reachable, but expected Rx/Tx devices or channels are not open yet."""


def now_ts() -> str:
    return datetime.now().strftime("%H:%M:%S.%f")[:-3]


def http_url(path: str) -> str:
    return f"http://{SDRANGEL_HOST}:{SDRANGEL_PORT}{path}"


def get_json(path: str):
    r = requests.get(http_url(path), timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    return r.json()


def patch_json(path: str, payload: dict):
    r = requests.patch(http_url(path), json=payload, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    return r.json()


def is_active_sampling_device(sampling_dev) -> bool:
    """Return True only if samplingDevice represents an opened hardware/file device."""
    if not isinstance(sampling_dev, dict) or not sampling_dev:
        return False
    hw_type = sampling_dev.get("hwType") or sampling_dev.get("deviceHwType")
    return isinstance(hw_type, str) and len(hw_type.strip()) > 0


def fetch_devicesets_map(verbose: bool = False):
    """
    Query /sdrangel/devicesets and return:
      - rx_indices: list of active Rx device set indices
      - tx_indices: list of active Tx device set indices
      - sets_by_idx: dict mapping deviceSet index -> entry dict
    """
    data = get_json("/sdrangel/devicesets")
    rx_sets = []
    tx_sets = []
    sets_by_idx = {}

    raw_sets = data.get("deviceSets") if isinstance(data, dict) else None
    if not isinstance(raw_sets, list):
        return [], [], {}

    for idx, entry in enumerate(raw_sets):
        if not isinstance(entry, dict):
            continue
        ds_index = entry.get("index", idx)
        sets_by_idx[ds_index] = entry
        sampling_dev = entry.get("samplingDevice")
        if not is_active_sampling_device(sampling_dev):
            continue
        direction = sampling_dev.get("direction")
        if direction == 1:
            tx_sets.append(ds_index)
        elif direction == 0:
            rx_sets.append(ds_index)

    if verbose:
        print(f"[{now_ts()}] Active device sets -> Rx: {rx_sets}, Tx: {tx_sets}")
    return rx_sets, tx_sets, sets_by_idx


def ensure_device_set_ready(device_set: int, sets_by_idx: dict, label: str) -> None:
    entry = sets_by_idx.get(device_set)
    if not isinstance(entry, dict):
        raise SetupNotReadyError(f"{label} deviceSet {device_set} does not exist yet")
    if not is_active_sampling_device(entry.get("samplingDevice")):
        raise SetupNotReadyError(f"{label} deviceSet {device_set} has no device opened yet")


def find_channel_settings_key(channel_json: dict, role: str = "demod", kind_hint: str = "ssb"):
    if not isinstance(channel_json, dict):
        return None

    role_part = role.lower()
    candidates = [
        k for k, v in channel_json.items()
        if isinstance(v, dict) and k.lower().endswith("settings") and role_part in k.lower()
    ]
    if kind_hint:
        for k in candidates:
            if kind_hint.lower() in k.lower():
                return k
    if candidates:
        return candidates[0]

    for k, v in channel_json.items():
        if isinstance(v, dict) and k.lower().endswith("settings") and "inputFrequencyOffset" in v:
            return k

    return None


def discover_channel(device_set: int, sets_by_idx: dict, role: str = "demod", kind_hint: str = "ssb") -> int:
    """
    Find a matching channel index inside an active device set.
    Raises SetupNotReadyError if no matching channel is open yet.
    """
    entry = sets_by_idx.get(device_set)
    if not isinstance(entry, dict) or "channels" not in entry:
        try:
            entry = get_json(f"/sdrangel/deviceset/{device_set}")
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code == 404:
                raise SetupNotReadyError(f"deviceSet {device_set} not available yet")
            raise

    channels = entry.get("channels") if isinstance(entry, dict) else None
    role_part = role.lower()
    hint_part = kind_hint.lower() if kind_hint else ""

    if isinstance(channels, list) and channels:
        scored = []
        for idx, ch in enumerate(channels):
            if not isinstance(ch, dict):
                continue
            ch_idx = ch.get("index", idx)
            ch_type = str(ch.get("id") or ch.get("channelType") or "").lower()
            score = 0
            if role_part in ch_type:
                score += 10
            if hint_part and hint_part in ch_type:
                score += 20
            if score > 0:
                scored.append((score, ch_idx))

        if scored:
            scored.sort(key=lambda item: item[0], reverse=True)
            return scored[0][1]

        for idx, ch in enumerate(channels):
            ch_idx = ch.get("index", idx) if isinstance(ch, dict) else idx
            ch_json = get_json(f"/sdrangel/deviceset/{device_set}/channel/{ch_idx}/settings")
            if find_channel_settings_key(ch_json, role=role, kind_hint=kind_hint) is not None:
                return ch_idx

    raise SetupNotReadyError(f"No {role} channel ({kind_hint}) opened in deviceSet {device_set} yet")


def find_center_freq_container(dev_data: dict):
    if not isinstance(dev_data, dict):
        return None, None

    hw_type = dev_data.get("deviceHwType")
    preferred_keys = []
    if isinstance(hw_type, str) and hw_type:
        base = hw_type[0].lower() + hw_type[1:]
        preferred_keys.extend([f"{base}InputSettings", f"{base}OutputSettings"])

    preferred_keys.extend([
        "limeSdrInputSettings",
        "limeSdrOutputSettings",
        "usrpInputSettings",
        "usrpOutputSettings",
    ])

    seen = set()
    for key in preferred_keys:
        if key in seen:
            continue
        seen.add(key)
        block = dev_data.get(key)
        if isinstance(block, dict) and "centerFrequency" in block:
            return key, block

    for key, val in dev_data.items():
        if key.endswith("Settings") and isinstance(val, dict) and "centerFrequency" in val:
            return key, val

    if "centerFrequency" in dev_data:
        return None, dev_data

    return None, None


def extract_center_frequency(payload: dict):
    _, container = find_center_freq_container(payload)
    if container is not None and "centerFrequency" in container:
        return container["centerFrequency"]
    return None


def get_device_center_frequency(device_set: int):
    dev_settings = get_json(f"/sdrangel/deviceset/{device_set}/device/settings")
    freq = extract_center_frequency(dev_settings)
    if freq is not None:
        return freq, dev_settings

    dev_report = get_json(f"/sdrangel/deviceset/{device_set}/device/report")
    freq = extract_center_frequency(dev_report)
    if freq is not None:
        return freq, dev_settings

    raise SetupNotReadyError(f"centerFrequency not available yet for deviceSet {device_set}")


def get_rx_shift(device_set: int, channel: int):
    data = get_json(f"/sdrangel/deviceset/{device_set}/channel/{channel}/settings")
    demod_key = find_channel_settings_key(data, role="demod", kind_hint="ssb")
    if demod_key is None:
        raise SetupNotReadyError(f"Demod settings not ready in deviceSet {device_set} channel {channel}")
    settings = data[demod_key]
    if "inputFrequencyOffset" not in settings:
        raise SetupNotReadyError(f"inputFrequencyOffset not in {demod_key}")
    return settings["inputFrequencyOffset"]


def set_tx_shift_if_changed(device_set: int, channel: int, shift_hz: int, deadband_hz: int = 0, verbose: bool = False) -> bool:
    data = get_json(f"/sdrangel/deviceset/{device_set}/channel/{channel}/settings")
    mod_key = find_channel_settings_key(data, role="mod", kind_hint="ssb")
    if mod_key is None:
        raise SetupNotReadyError(f"Mod settings not ready in deviceSet {device_set} channel {channel}")
    settings = data[mod_key]
    current = settings.get("inputFrequencyOffset")

    if current is None or abs(current - shift_hz) > deadband_hz:
        payload = {mod_key: {"inputFrequencyOffset": shift_hz}}
        if "channelType" in data:
            payload["channelType"] = data["channelType"]
        if "tx" in data:
            payload["tx"] = data["tx"]
        patch_json(f"/sdrangel/deviceset/{device_set}/channel/{channel}/settings", payload)
        if verbose:
            print(f"[{now_ts()}] Updated T{device_set}:{channel} {mod_key}.inputFrequencyOffset: {current} -> {shift_hz}")
        return True
    return False


def set_device_center_frequency_if_changed(device_set: int, target_freq, deadband_hz: int = 0, verbose: bool = False) -> bool:
    if target_freq is None:
        raise SetupNotReadyError("Target centerFrequency is None")

    dev_settings = get_json(f"/sdrangel/deviceset/{device_set}/device/settings")
    wrapper_key, container = find_center_freq_container(dev_settings)
    if container is None:
        raise SetupNotReadyError(f"centerFrequency not available yet for deviceSet {device_set}")

    current = container.get("centerFrequency")
    if current is None or abs(current - target_freq) > deadband_hz:
        payload = {"centerFrequency": target_freq} if wrapper_key is None else {wrapper_key: {"centerFrequency": target_freq}}
        if "deviceHwType" in dev_settings:
            payload["deviceHwType"] = dev_settings["deviceHwType"]
        if "tx" in dev_settings:
            payload["tx"] = dev_settings["tx"]
        patch_json(f"/sdrangel/deviceset/{device_set}/device/settings", payload)
        if verbose:
            label = f"{wrapper_key}.centerFrequency" if wrapper_key else "centerFrequency"
            print(f"[{now_ts()}] Updated deviceSet {device_set} {label}: {current} -> {target_freq}")
        return True
    return False


def resolve_targets(args, verbose: bool = False):
    rx_sets, tx_sets, sets_by_idx = fetch_devicesets_map(verbose=verbose)

    if args.r0_device_set is not None:
        r0_ds = args.r0_device_set
        ensure_device_set_ready(r0_ds, sets_by_idx, "R0")
    else:
        if not rx_sets:
            raise SetupNotReadyError("No active Rx device set opened yet")
        r0_ds = rx_sets[0]

    if args.t1_device_set is not None:
        t1_ds = args.t1_device_set
        ensure_device_set_ready(t1_ds, sets_by_idx, "T1")
    else:
        if not tx_sets:
            raise SetupNotReadyError("No active Tx device set opened yet")
        t1_ds = tx_sets[0]

    if args.r1_device_set is not None:
        r1_ds = args.r1_device_set
        ensure_device_set_ready(r1_ds, sets_by_idx, "R1")
    else:
        r1_ds = t1_ds

    r0_ch = args.r0_channel if args.r0_channel is not None else discover_channel(r0_ds, sets_by_idx, role="demod", kind_hint=args.channel_hint)
    t1_ch = args.t1_channel if args.t1_channel is not None else discover_channel(t1_ds, sets_by_idx, role="mod", kind_hint=args.channel_hint)

    return r0_ds, r0_ch, r1_ds, t1_ds, t1_ch


def run_once(targets, offset_hz: int = 0, deadband_hz: int = 0, verbose: bool = False):
    r0_ds, r0_ch, r1_ds, t1_ds, t1_ch = targets

    shift = get_rx_shift(r0_ds, r0_ch)
    applied_shift = int(round(shift + offset_hz))
    r0_center, _ = get_device_center_frequency(r0_ds)

    tx_changed = set_tx_shift_if_changed(t1_ds, t1_ch, applied_shift, deadband_hz=deadband_hz, verbose=verbose)
    r1_changed = set_device_center_frequency_if_changed(r1_ds, r0_center, deadband_hz=deadband_hz, verbose=verbose)

    if verbose:
        ts = now_ts()
        print(
            f"[{ts}] R0={r0_ds}:{r0_ch} shift={shift} Hz | offset={offset_hz} Hz -> "
            f"T1={t1_ds}:{t1_ch} shift={applied_shift} Hz | R0 center={r0_center} Hz -> R1={r1_ds}"
        )
        if tx_changed:
            print(f"[{ts}] Applied shift to T{t1_ds}:{t1_ch}")
        if r1_changed:
            print(f"[{ts}] Aligned R{r1_ds} center frequency to R0")


def main_loop(args):
    targets = None
    last_status = None
    try:
        while True:
            try:
                if targets is None:
                    targets = resolve_targets(args, verbose=args.verbose)
                    r0_ds, r0_ch, r1_ds, t1_ds, t1_ch = targets
                    print(f"[{now_ts()}] Sync active: R0={r0_ds}:{r0_ch}, R1={r1_ds}, T1={t1_ds}:{t1_ch}")
                    last_status = "active"

                run_once(targets, offset_hz=args.offset, deadband_hz=args.deadband, verbose=args.verbose)
                if args.once:
                    return
                time.sleep(args.delay)

            except SetupNotReadyError as e:
                targets = None
                msg = f"Waiting for SDRangel setup: {e}"
                if msg != last_status:
                    print(f"[{now_ts()}] {msg}. Checking every {RECONNECT_DELAY} s...")
                    last_status = msg
                if args.once:
                    return
                time.sleep(RECONNECT_DELAY)

            except (requests.ConnectionError, requests.Timeout):
                targets = None
                msg = f"SDRangel unreachable at {SDRANGEL_HOST}:{SDRANGEL_PORT}"
                if msg != last_status:
                    print(f"[{now_ts()}] {msg}. Retrying every {RECONNECT_DELAY} s...")
                    last_status = msg
                if args.once:
                    return
                time.sleep(RECONNECT_DELAY)

            except requests.HTTPError as e:
                targets = None
                status = e.response.status_code if e.response is not None else None
                if status == 404:
                    msg = "Waiting for SDRangel setup: device or channel closed/not ready (HTTP 404)"
                    if msg != last_status:
                        print(f"[{now_ts()}] {msg}. Checking every {RECONNECT_DELAY} s...")
                        last_status = msg
                else:
                    text = e.response.text if e.response is not None else None
                    req_url = e.response.url if e.response is not None else ""
                    print(f"[{now_ts()}] [ERROR] HTTP {status} on {req_url}: {text}. Retrying in {RECONNECT_DELAY} s...")
                    last_status = None
                if args.once:
                    return
                time.sleep(RECONNECT_DELAY)

            except Exception as e:
                targets = None
                last_status = None
                print(f"[{now_ts()}] [ERROR] Unexpected error: {e}. Retrying in {RECONNECT_DELAY} s...")
                if args.once:
                    return
                time.sleep(RECONNECT_DELAY)

    except KeyboardInterrupt:
        print("\nStopped by user")


def parse_args():
    global SDRANGEL_HOST, SDRANGEL_PORT

    p = argparse.ArgumentParser(description="General Rx/Tx frequency and offset synchronizer for SDRangel.")
    p.add_argument("--offset", type=int, default=0, help="Fixed Hz offset added to Rx shift before applying to Tx.")
    p.add_argument("--deadband", type=int, default=0, help="Ignore changes smaller than or equal to this many Hz.")
    p.add_argument("--host", type=str, default=SDRANGEL_HOST, help="SDRangel host (default: localhost).")
    p.add_argument("--port", type=int, default=SDRANGEL_PORT, help="SDRangel REST API port (default: 8091).")
    p.add_argument("--delay", type=float, default=SYNC_DELAY, help="Sync delay in seconds (default: 0.3).")
    p.add_argument("--r0-device-set", type=int, default=None, help="Override Rx device set index.")
    p.add_argument("--r0-channel", type=int, default=None, help="Override Rx channel index.")
    p.add_argument("--r1-device-set", type=int, default=None, help="Override frequency-aligned device set index.")
    p.add_argument("--t1-device-set", type=int, default=None, help="Override Tx device set index.")
    p.add_argument("--t1-channel", type=int, default=None, help="Override Tx channel index.")
    p.add_argument("--channel-hint", type=str, default="ssb", help="Preferred channel type substring (default: ssb).")
    p.add_argument("--once", action="store_true", help="Run one iteration and exit.")
    p.add_argument("--verbose", action="store_true", help="Verbose logging to stdout.")
    args = p.parse_args()

    SDRANGEL_HOST = args.host
    SDRANGEL_PORT = args.port
    return args


if __name__ == "__main__":
    main_loop(parse_args())
