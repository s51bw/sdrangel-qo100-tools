#!/usr/bin/env python3
"""
General Rx/Tx frequency and offset synchronizer for SDRangel.

- Auto-discovers Rx / Tx device sets and demod / mod channels (with CLI overrides).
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


def fetch_devicesets_map(verbose: bool = False):
    """
    Query /sdrangel/devicesets and return:
      - rx_indices: list of Rx device set indices
      - tx_indices: list of Tx device set indices
      - sets_by_idx: dict mapping deviceSet index -> entry dict (includes 'channels')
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
        direction = sampling_dev.get("direction") if isinstance(sampling_dev, dict) else None
        if direction == 1:
            tx_sets.append(ds_index)
        else:
            rx_sets.append(ds_index)

    if verbose:
        print(f"[{now_ts()}] Discovered device sets -> Rx: {rx_sets}, Tx: {tx_sets}")
    return rx_sets, tx_sets, sets_by_idx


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
    Find a matching channel index inside a device set using the channel list from /sdrangel/devicesets
    (or /sdrangel/deviceset/{device_set}), falling back to probing channel settings.
    """
    entry = sets_by_idx.get(device_set)
    if not isinstance(entry, dict) or "channels" not in entry:
        entry = get_json(f"/sdrangel/deviceset/{device_set}")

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

    # Fallback: probe sequential channel indices 0..15 until 404
    for ch_idx in range(16):
        try:
            ch_json = get_json(f"/sdrangel/deviceset/{device_set}/channel/{ch_idx}/settings")
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code == 404:
                break
            raise
        if find_channel_settings_key(ch_json, role=role, kind_hint=kind_hint) is not None:
            return ch_idx

    raise KeyError(f"No {role} channel with inputFrequencyOffset found in deviceSet {device_set}")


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

    raise KeyError(f"Cannot find centerFrequency in settings or report for deviceSet {device_set}")


def get_rx_shift(device_set: int, channel: int):
    data = get_json(f"/sdrangel/deviceset/{device_set}/channel/{channel}/settings")
    demod_key = find_channel_settings_key(data, role="demod", kind_hint="ssb")
    if demod_key is None:
        raise KeyError(f"Cannot find demod settings in deviceSet {device_set} channel {channel}")
    settings = data[demod_key]
    if "inputFrequencyOffset" not in settings:
        raise KeyError(f"inputFrequencyOffset not in {demod_key}")
    return settings["inputFrequencyOffset"]


def set_tx_shift_if_changed(device_set: int, channel: int, shift_hz: int, deadband_hz: int = 0, verbose: bool = False) -> bool:
    data = get_json(f"/sdrangel/deviceset/{device_set}/channel/{channel}/settings")
    mod_key = find_channel_settings_key(data, role="mod", kind_hint="ssb")
    if mod_key is None:
        raise KeyError(f"Cannot find mod settings in deviceSet {device_set} channel {channel}")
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
        raise ValueError("Target centerFrequency is None")

    dev_settings = get_json(f"/sdrangel/deviceset/{device_set}/device/settings")
    wrapper_key, container = find_center_freq_container(dev_settings)
    if container is None:
        raise KeyError(f"Cannot find centerFrequency settings container for deviceSet {device_set}")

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

    r0_ds = args.r0_device_set if args.r0_device_set is not None else (rx_sets[0] if rx_sets else 0)
    t1_ds = args.t1_device_set if args.t1_device_set is not None else (tx_sets[0] if tx_sets else (1 if r0_ds == 0 else 0))
    r1_ds = args.r1_device_set if args.r1_device_set is not None else t1_ds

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
    try:
        while True:
            try:
                if targets is None:
                    targets = resolve_targets(args, verbose=args.verbose)
                    if args.verbose:
                        r0_ds, r0_ch, r1_ds, t1_ds, t1_ch = targets
                        print(f"[{now_ts()}] Active mapping: R0={r0_ds}:{r0_ch}, R1={r1_ds}, T1={t1_ds}:{t1_ch}")

                run_once(targets, offset_hz=args.offset, deadband_hz=args.deadband, verbose=args.verbose)
                if args.once:
                    return
                time.sleep(args.delay)
            except (requests.ConnectionError, requests.Timeout) as e:
                targets = None
                print(f"[ERROR] SDRangel unreachable: {e}. Retrying in {RECONNECT_DELAY} s...")
                time.sleep(RECONNECT_DELAY)
            except requests.HTTPError as e:
                targets = None
                status = e.response.status_code if e.response is not None else None
                text = e.response.text if e.response is not None else None
                req_url = e.response.url if e.response is not None else ""
                print(f"[ERROR] HTTP {status} on {req_url}: {text}. Retrying in {RECONNECT_DELAY} s...")
                time.sleep(RECONNECT_DELAY)
            except Exception as e:
                targets = None
                print(f"[ERROR] Unexpected error: {e}. Retrying in {RECONNECT_DELAY} s...")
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
