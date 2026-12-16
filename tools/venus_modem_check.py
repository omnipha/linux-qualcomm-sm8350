#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Verify Xiaomi Mi 11 (venus) MPSS/IPA/QRTR/ModemManager readiness (#72)."""

import argparse
import json
import os
import re
import subprocess
import sys

REQUIRED_QRTR_SERVICES = {
    1: "WDS",
    2: "DMS",
    3: "NAS",
    11: "UIM",
    16: "LOC",
    49: "IPA",
}


def run_cmd(cmd: list[str]) -> str:
    try:
        return subprocess.check_output(cmd, text=True, stderr=subprocess.STDOUT).strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        return (exc.output or "").strip() if hasattr(exc, "output") else ""


def redact_modem_identifiers(text: str) -> str:
    """Strip ANSI color escapes and scrub IMEI/Equipment ID, IMSI, ICCID, MDN/MSISDN, and MACs."""
    scrubbed = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)
    scrubbed = re.sub(
        r"(?im)^(\s*(?:[^|\n]*\|\s*)?(?:equipment id|imei|imeisv|imsi|iccid|mdn|min|msisdn|own numbers?)\s*:\s*)(.+)$",
        r"\1<REDACTED>",
        scrubbed,
    )
    scrubbed = re.sub(r"\b([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b", "<MAC>", scrubbed)
    scrubbed = re.sub(r"\b\d{14,22}\b", "<NUM_ID>", scrubbed)
    return scrubbed


def parse_qrtr_lookup(raw: str) -> dict:
    """Parse `qrtr-lookup` output for core QMI modem/IPA/GNSS services."""
    found: dict[int, list[dict[str, int]]] = {}
    for line in raw.splitlines():
        m = re.match(r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)", line)
        if not m:
            continue
        svc = int(m.group(1))
        found.setdefault(svc, []).append(
            {
                "version": int(m.group(2)),
                "instance": int(m.group(3)),
                "node": int(m.group(4)),
                "port": int(m.group(5)),
            }
        )
    missing = [name for svc_id, name in REQUIRED_QRTR_SERVICES.items() if svc_id not in found]
    return {
        "service_count": sum(len(v) for v in found.values()),
        "services": {REQUIRED_QRTR_SERVICES[k]: found[k] for k in REQUIRED_QRTR_SERVICES if k in found},
        "missing": missing,
    }


def parse_uim_card_status(raw: str) -> dict:
    """Classify dual-slot QMI UIM status for SIM-less vs SIM-ready transitions."""
    slots: dict[int, dict[str, str | bool]] = {}
    cur_slot: int | None = None
    for line in raw.splitlines():
        sm = re.match(r"^\s*Slot\s*\[(\d+)\]:", line)
        if sm:
            cur_slot = int(sm.group(1))
            slots[cur_slot] = {"active": "(active)" in line, "card_state": "", "upin_state": ""}
            continue
        if cur_slot is None:
            continue
        if "(active)" in line and "Card state" not in line and not line.strip().startswith("Application"):
            pass
        cm = re.search(r"Card state:\s*'([^']+)'", line)
        if cm:
            slots[cur_slot]["card_state"] = cm.group(1)
        um = re.search(r"UPIN state:\s*'([^']+)'", line)
        if um:
            slots[cur_slot]["upin_state"] = um.group(1)
        if "(active)" in line and "Slot" not in line and "Card state" not in line:
            slots[cur_slot]["active"] = True

    # Handle header-style "Slot [2]: (active)" or adjacent active tag from qmicli.
    active_slots = [idx for idx, info in slots.items() if info["active"]]
    active_slot = active_slots[0] if active_slots else None

    if not slots:
        sim_state = "UIM_UNAVAILABLE"
    elif any(info["card_state"] == "present" for info in slots.values()):
        present_slots = [info for info in slots.values() if info["card_state"] == "present"]
        if any("not-verified" in str(info["upin_state"]) for info in present_slots):
            sim_state = "SIM_PIN_REQUIRED"
        else:
            sim_state = "SIM_PRESENT_READY"
    elif all("no-atr-received" in str(info["card_state"]) for info in slots.values()):
        sim_state = "NO_SIM_BOTH_SLOTS"
    else:
        sim_state = "SIM_ERROR_OTHER"

    return {
        "sim_state": sim_state,
        "active_slot": active_slot,
        "slots": slots,
    }


def parse_mmcli_status(raw: str) -> dict:
    """Parse redacted `mmcli -m <idx>` output for transport/SIM/registration status."""
    scrubbed = redact_modem_identifiers(raw)
    field = r"^\s*(?:[^|\n]*\|\s*)?"
    m_state = re.search(rf"(?im){field}state:\s*(.+)$", scrubbed)
    m_reason = re.search(rf"(?im){field}failed reason:\s*(.+)$", scrubbed)
    m_power = re.search(rf"(?im){field}power state:\s*(.+)$", scrubbed)
    m_primary = re.search(rf"(?im){field}primary port:\s*(.+)$", scrubbed)
    m_ports = re.search(rf"(?im){field}ports:\s*(.+)$", scrubbed)
    m_active_slot = re.search(r"(?im)\bslot\s+(\d+)\s*:[^\n]*\(active\)", scrubbed)
    ports = m_ports.group(1).strip() if m_ports else ""
    has_qrtr = "qrtr0" in ports or (m_primary is not None and "qrtr0" in m_primary.group(1))
    has_ipa_net = "rmnet_ipa0" in ports
    return {
        "present": bool(scrubbed.strip()),
        "state": m_state.group(1).strip() if m_state else "",
        "failed_reason": m_reason.group(1).strip() if m_reason else "",
        "power_state": m_power.group(1).strip() if m_power else "",
        "primary_port": m_primary.group(1).strip() if m_primary else "",
        "ports": ports,
        "has_qrtr_and_ipa": has_qrtr and has_ipa_net,
        "active_slot": int(m_active_slot.group(1)) if m_active_slot else None,
    }


def parse_ipa_rmnet_links(ip_br_raw: str) -> dict:
    """Parse `ip -br link show` for `rmnet_ipa0` and QMAP `rmnet_data*` netdevs."""
    links: dict[str, str] = {}
    for line in ip_br_raw.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            name = parts[0].split("@", 1)[0]
            if name.startswith("rmnet"):
                links[name] = parts[1]
    ipa_up = links.get("rmnet_ipa0", "").upper() in ("UP", "UNKNOWN")
    qmap_links = {k: v for k, v in links.items() if k != "rmnet_ipa0"}
    return {
        "rmnet_ipa0_state": links.get("rmnet_ipa0", "absent"),
        "rmnet_ipa0_up": ipa_up,
        "qmap_links": qmap_links,
    }


def qmap_mux_probe_commands(parent: str = "rmnet_ipa0", ifname: str = "rmnet_data0", mux_id: int = 1) -> list[list[str]]:
    """Return non-destructive QMAP rmnet mux bring-up / teardown probe commands."""
    return [
        ["ip", "link", "add", "link", parent, "name", ifname, "type", "rmnet", "mux_id", str(mux_id)],
        ["ip", "-br", "link", "show", ifname],
        ["ip", "link", "del", "dev", ifname],
    ]


def evaluate_modem_readiness(
    rproc_states: dict[str, str],
    qrtr_raw: str,
    uim_raw: str,
    mmcli_raw: str,
    ip_br_raw: str,
    rmnet_loaded: bool,
) -> dict:
    """Evaluate kernel/MPSS/IPA/QRTR readiness separately from the physical SIM gate."""
    qrtr = parse_qrtr_lookup(qrtr_raw)
    uim = parse_uim_card_status(uim_raw)
    mm = parse_mmcli_status(mmcli_raw)
    if uim["active_slot"] is None and mm["active_slot"] is not None:
        uim["active_slot"] = mm["active_slot"]
        if mm["active_slot"] in uim["slots"]:
            uim["slots"][mm["active_slot"]]["active"] = True
    links = parse_ipa_rmnet_links(ip_br_raw)

    transport_gaps: list[str] = []
    if rproc_states.get("modem") != "running":
        transport_gaps.append(f"remoteproc: modem state={rproc_states.get('modem', 'absent')}")
    if not rmnet_loaded:
        transport_gaps.append("kernel: rmnet module not loaded")
    if not links["rmnet_ipa0_up"]:
        transport_gaps.append(f"ipa: rmnet_ipa0 state={links['rmnet_ipa0_state']}")
    if qrtr["missing"]:
        transport_gaps.append(f"qrtr: missing QMI services {','.join(qrtr['missing'])}")
    if not mm["has_qrtr_and_ipa"]:
        transport_gaps.append("modemmanager: missing qrtr0 + rmnet_ipa0 ports")

    sim_blocked = uim["sim_state"] in ("NO_SIM_BOTH_SLOTS", "SIM_PIN_REQUIRED")
    if transport_gaps:
        overall = "TRANSPORT_GAPS"
    elif sim_blocked:
        overall = f"TRANSPORT_READY_BLOCKED_ON_SIM ({uim['sim_state']})"
    elif uim["sim_state"] == "SIM_PRESENT_READY":
        overall = "SIM_READY"
    else:
        overall = f"SIM_STATE_CHECK ({uim['sim_state']})"

    return {
        "status": overall,
        "transport_ready": not transport_gaps,
        "transport_gaps": transport_gaps,
        "qrtr": qrtr,
        "uim": uim,
        "modemmanager": mm,
        "links": links,
    }


def read_remoteprocs(sys_class_rproc: str = "/sys/class/remoteproc") -> dict[str, str]:
    states: dict[str, str] = {}
    if not os.path.isdir(sys_class_rproc):
        return states
    for entry in sorted(os.listdir(sys_class_rproc)):
        name_p = os.path.join(sys_class_rproc, entry, "name")
        state_p = os.path.join(sys_class_rproc, entry, "state")
        if os.path.isfile(name_p) and os.path.isfile(state_p):
            with open(name_p, encoding="utf-8") as fn, open(state_p, encoding="utf-8") as fs:
                states[fn.read().strip()] = fs.read().strip()
    return states


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit Xiaomi Mi 11 MPSS/IPA/QRTR/SIM readiness (#72)")
    ap.add_argument("--sys-remoteproc", default="/sys/class/remoteproc")
    ap.add_argument("--sys-module", default="/sys/module/rmnet")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    rproc = read_remoteprocs(args.sys_remoteproc)
    rmnet_loaded = os.path.isdir(args.sys_module)
    qrtr_raw = run_cmd(["qrtr-lookup"])
    uim_raw = run_cmd(["qmicli", "-p", "-d", "qrtr://0", "--uim-get-card-status"])
    mmcli_raw = run_cmd(["mmcli", "-m", "0"])
    ip_br_raw = run_cmd(["ip", "-br", "link", "show"])

    rep = evaluate_modem_readiness(rproc, qrtr_raw, uim_raw, mmcli_raw, ip_br_raw, rmnet_loaded)
    if args.json:
        print(json.dumps(rep, indent=2, sort_keys=True))
    else:
        print(f"status={rep['status']} transport_ready={rep['transport_ready']}")
        print(f"uim={rep['uim']}")
        print(f"links={rep['links']}")
        for g in rep["transport_gaps"]:
            print(f"gap: {g}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
