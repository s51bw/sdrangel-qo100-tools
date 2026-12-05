#!/usr/bin/env python3
"""
Keyboard SPACE PTT toggle for SDRangel (Tx SSBMod Audio input, with optional Rx SSBDemod audio mute).

Press SPACE to toggle:
  - TX mode: Enable Tx SSBMod Audio input (modAFInput = 3).
             If --mute-rx is set, also mute Rx SSBDemod audio (audioMute = 1).
  - RX mode: Disable Tx SSBMod Audio input (modAFInput = 0).
             If --mute-rx is set, also unmute Rx SSBDemod audio (audioMute = 0).
Press 'q' or Ctrl+C to quit.
"""

import argparse
import sys
import termios
import tty
from datetime import datetime
import requests

SDRANGEL_HOST = "localhost"
SDRANGEL_PORT = 8091
REQUEST_TIMEOUT = 5

SSB_MOD_INPUT_NONE = 0
SSB_MOD_INPUT_AUDIO = 3


def now_ts() -> str:
    return datetime.now().strftime("%H:%M:%S.%f")[:-3]


def http_url(path: str) -> str:
    return f"http://{SDRANGEL_HOST}:{SDRANGEL_PORT}{path}"


def get_json(path: str) -> dict:
    r = requests.get(http_url(path), timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    return r.json()


def patch_json(path: str, payload: dict) -> dict:
    r = requests.patch(http_url(path), json=payload, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    return r.json()


def is_active_sampling_device(sampling_dev) -> bool:
    if not isinstance(sampling_dev, dict) or not sampling_dev:
        return False
    hw_type = sampling_dev.get("hwType") or sampling_dev.get("deviceHwType")
    return isinstance(hw_type, str) and len(hw_type.strip()) > 0


def discover_devicesets():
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

    return rx_sets, tx_sets, sets_by_idx


def find_settings_key(channel_json: dict, role: str, kind_hint: str = "ssb"):
    if not isinstance(channel_json, dict):
        return None
    role_part = role.lower()
    hint_part = kind_hint.lower() if kind_hint else ""
    candidates = [
        k for k, v in channel_json.items()
        if isinstance(v, dict) and k.lower().endswith("settings") and role_part in k.lower()
    ]
    if hint_part:
        for k in candidates:
            if hint_part in k.lower():
                return k
    return candidates[0] if candidates else None


def discover_channel(device_set: int, sets_by_idx: dict, role: str, kind_hint: str = "ssb") -> int:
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

    raise RuntimeError(f"No {role} ({kind_hint}) channel found in deviceSet {device_set}")


def set_rx_audio_muted(device_set: int, channel: int, kind_hint: str, muted: bool, verbose: bool = False):
    path = f"/sdrangel/deviceset/{device_set}/channel/{channel}/settings"
    data = get_json(path)
    settings_key = find_settings_key(data, role="demod", kind_hint=kind_hint)
    if settings_key is None:
        raise KeyError(f"No demod settings block found in {path}")

    mute_val = 1 if muted else 0
    payload = {settings_key: {"audioMute": mute_val}}
    if "channelType" in data:
        payload["channelType"] = data["channelType"]

    patch_json(path, payload)
    if verbose:
        state_str = "MUTED" if muted else "ON"
        print(f" [{now_ts()}] RX ds={device_set} ch={channel} ({settings_key}.audioMute={mute_val} -> {state_str})")


def set_tx_audio_input(device_set: int, channel: int, kind_hint: str, enabled: bool, verbose: bool = False):
    path = f"/sdrangel/deviceset/{device_set}/channel/{channel}/settings"
    data = get_json(path)
    settings_key = find_settings_key(data, role="mod", kind_hint=kind_hint)
    if settings_key is None:
        raise KeyError(f"No mod settings block found in {path}")

    af_input_val = SSB_MOD_INPUT_AUDIO if enabled else SSB_MOD_INPUT_NONE
    payload = {settings_key: {"modAFInput": af_input_val}}
    if "channelType" in data:
        payload["channelType"] = data["channelType"]
    if "tx" in data:
        payload["tx"] = data["tx"]

    patch_json(path, payload)
    if verbose:
        state_str = "AUDIO INPUT ON" if enabled else "AUDIO INPUT OFF"
        print(f" [{now_ts()}] TX ds={device_set} ch={channel} ({settings_key}.modAFInput={af_input_val} -> {state_str})")


def resolve_channels(args):
    rx_sets, tx_sets, sets_by_idx = discover_devicesets()
    tx_ds = args.tx_device_set if args.tx_device_set is not None else (tx_sets[0] if tx_sets else 1)
    tx_ch = args.tx_channel if args.tx_channel is not None else discover_channel(tx_ds, sets_by_idx, "mod", args.channel_hint)

    if args.mute_rx:
        rx_ds = args.rx_device_set if args.rx_device_set is not None else (rx_sets[0] if rx_sets else 0)
        rx_ch = args.rx_channel if args.rx_channel is not None else discover_channel(rx_ds, sets_by_idx, "demod", args.channel_hint)
    else:
        rx_ds, rx_ch = None, None

    return rx_ds, rx_ch, tx_ds, tx_ch


def apply_ptt_state(
    tx_active: bool,
    rx_ds,
    rx_ch,
    tx_ds: int,
    tx_ch: int,
    kind_hint: str,
    mute_rx: bool,
    verbose: bool,
):
    if tx_active:
        set_tx_audio_input(tx_ds, tx_ch, kind_hint=kind_hint, enabled=True, verbose=verbose)
        if mute_rx:
            set_rx_audio_muted(rx_ds, rx_ch, kind_hint=kind_hint, muted=True, verbose=verbose)
            print(f"\r[{now_ts()}] MODE: TX (TX Audio input ON, RX audio MUTED)        ", flush=True)
        else:
            print(f"\r[{now_ts()}] MODE: TX (TX Audio input ON, RX monitor active)   ", flush=True)
    else:
        if mute_rx:
            set_rx_audio_muted(rx_ds, rx_ch, kind_hint=kind_hint, muted=False, verbose=verbose)
        set_tx_audio_input(tx_ds, tx_ch, kind_hint=kind_hint, enabled=False, verbose=verbose)
        if mute_rx:
            print(f"\r[{now_ts()}] MODE: RX (RX audio ON, TX Audio input OFF)       ", flush=True)
        else:
            print(f"\r[{now_ts()}] MODE: RX (TX Audio input OFF)                    ", flush=True)


def read_single_key() -> str:
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        return sys.stdin.read(1)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)


def main():
    global SDRANGEL_HOST, SDRANGEL_PORT

    parser = argparse.ArgumentParser(description="Toggle SDRangel TX SSB Audio input (and optionally RX audio mute) on SPACE.")
    parser.add_argument("--host", type=str, default=SDRANGEL_HOST, help="SDRangel REST API host (default: localhost)")
    parser.add_argument("--port", type=int, default=SDRANGEL_PORT, help="SDRangel REST API port (default: 8091)")
    parser.add_argument("--mute-rx", action="store_true", help="Also mute RX SSB demodulator audio during TX")
    parser.add_argument("--rx-device-set", type=int, default=None, help="Override Rx device set index (used with --mute-rx)")
    parser.add_argument("--rx-channel", type=int, default=None, help="Override Rx demodulator channel index (used with --mute-rx)")
    parser.add_argument("--tx-device-set", type=int, default=None, help="Override Tx device set index")
    parser.add_argument("--tx-channel", type=int, default=None, help="Override Tx modulator channel index")
    parser.add_argument("--channel-hint", type=str, default="ssb", help="Channel type hint (default: ssb)")
    parser.add_argument("--verbose", action="store_true", help="Print detailed REST PATCH logs")
    args = parser.parse_args()

    SDRANGEL_HOST = args.host
    SDRANGEL_PORT = args.port

    rx_ds, rx_ch, tx_ds, tx_ch = resolve_channels(args)
    if args.mute_rx:
        print(f"Mapped Rx={rx_ds}:{rx_ch} (demod audioMute) <-> Tx={tx_ds}:{tx_ch} (mod modAFInput)")
        print("Press SPACE to toggle TX Audio input / RX audio mute, 'q' or Ctrl+C to exit.")
    else:
        print(f"Mapped Tx={tx_ds}:{tx_ch} (mod modAFInput) [RX monitor left active]")
        print("Press SPACE to toggle TX Audio input, 'q' or Ctrl+C to exit.")

    tx_active = False
    try:
        while True:
            ch = read_single_key()
            if ch == " ":
                tx_active = not tx_active
                try:
                    apply_ptt_state(tx_active, rx_ds, rx_ch, tx_ds, tx_ch, args.channel_hint, args.mute_rx, args.verbose)
                except Exception as e:
                    print(f"\n[{now_ts()}] [ERROR] Failed to toggle audio: {e}")
            elif ch.lower() == "q":
                print("\nExiting.")
                break
    except KeyboardInterrupt:
        print("\nExiting.")


if __name__ == "__main__":
    main()
