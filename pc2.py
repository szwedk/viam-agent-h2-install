"""Check and prepare a Unitree H2 development computer. Run over SSH by install.py."""

import hashlib
import ipaddress
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

VERSION = "1.3.1"
SHA256 = "b4c4ab106a045b802ec5ca722b78e71acfd1980e410ac18dc33befa4548e0122"
ADDRESSES = ("192.168.124.162", "192.168.123.162")
AGENT = Path("/opt/viam/bin/viam-agent")
CREDENTIALS = Path("/etc/viam.json")
DEFAULTS = Path("/etc/viam-defaults.json")
OVERRIDE = Path("/etc/systemd/system/viam-agent.service.d/h2.conf")
EXEC = "/opt/viam/bin/viam-agent --config /etc/viam.json"
WAIT = f"[Unit]\nConditionFileNotEmpty={CREDENTIALS}\n[Service]\nUMask=0077\nExecStart=\nExecStart={EXEC}\n"
NETWORK = f"[Service]\nUMask=0077\nExecStart=\nExecStart={EXEC} --enable-networking\n"


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def run(*args, optional=False):
    if optional and not shutil.which(args[0]):
        return ""
    result = subprocess.run(args, capture_output=True, text=True, timeout=35,
                            env={**os.environ, "LC_ALL": "C"})
    if result.returncode and not optional:
        raise SystemExit(f"{args[0]} failed. Check PC2 before retrying.")
    return result.stdout.strip()


def prop(name, unit="viam-agent"):
    return run("systemctl", "show", unit, "-p", name, "--value")


def verify_pc2(hostname, arch, cpu, interfaces, endpoint):
    require(hostname.lower() == "unitree-h2-pc2" and arch == "x86_64"
            and "Intel" in cpu and "i7-" in cpu,
            "Expected the H2 Intel i7 development PC2. Check the cable and hostname.")
    target = ipaddress.ip_address(endpoint.split("%")[0])
    for dev in interfaces:
        ips = {ipaddress.ip_address(a["local"]) for a in dev["addr_info"]}
        if (target in ips and any(str(ip) in ADDRESSES for ip in ips)
                and dev["link_type"] == "ether" and not dev.get("wireless")):
            return
    raise SystemExit("Connect directly to the PC2 Ethernet port. Wi-Fi sessions are refused.")


def radio_status():
    wifi = sorted(p.name for p in Path("/sys/class/net").iterdir() if is_wifi(p))
    nm = run("nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device", optional=True)
    version = re.search(r"(\d+)\.(\d+)", run("nmcli", "--version", optional=True))
    ready = version and tuple(map(int, version.groups())) >= (1, 30)
    devices = {}
    for row in nm.splitlines():
        fields = row.split(":")
        if len(fields) == 3 and fields[1] == "wifi":
            devices[fields[0]] = fields[2]
    bt = Path("/sys/class/bluetooth/hci0").exists()
    bluetooth = (bt and bool(shutil.which("bluetoothctl")) and
                 prop("ActiveState", "bluetooth") == "active")
    usable = [d for d in wifi if devices.get(d) in ("connected", "disconnected")]
    interface = usable[0] if ready and len(usable) == 1 else None
    ap = (interface and shutil.which("curl") and shutil.which("dnsmasq")
          and run("nmcli", "-g", "WIFI-PROPERTIES.AP", "device", "show",
                  interface, optional=True) == "yes")
    return dict(wifi={d: devices.get(d, "unmanaged") for d in wifi},
                bluetooth="present" if bluetooth else "unavailable" if bt else "not detected",
                phone=interface if bluetooth else None, hotspot=interface if ap else None)


def is_wifi(path):
    return (path / "wireless").exists() or (path / "phy80211").exists()


def state():
    if os.path.lexists(CREDENTIALS):
        return "machine file present"
    previous = (DEFAULTS, "/etc/viam-agent.json", "/etc/viam-provisioning.json",
                "/usr/local/bin/viam-server", "/etc/viam.json.old", "/root/.viam/cached_cloud_config")
    if any(map(os.path.lexists, previous)) or prop("LoadState", "viam-server") != "not-found":
        return "existing Viam setup"
    if (prop("LoadState") == "not-found" and not prop("DropInPaths")
            and not any(map(os.path.lexists, ("/opt/viam", OVERRIDE.parent,
                                              "/etc/systemd/system/viam-agent.service",
                                              "/usr/local/lib/systemd/system/viam-agent.service",
                                              "/etc/systemd/system/multi-user.target.wants/viam-agent.service")))):
        return "new"
    if (prop("DropInPaths") == str(OVERRIDE) and prop("ActiveState") == "inactive"
            and prop("UnitFileState") == "enabled" and "--enable-" not in prop("ExecStart")):
        require(OVERRIDE.read_text() == WAIT and AGENT.is_file()
                and hashlib.sha256(AGENT.read_bytes()).hexdigest() == SHA256,
                "The staged files changed. Inspect PC2 before continuing.")
        return "staged"
    return "existing Viam setup"


def advertising_name():
    status = run("bluetoothctl", "show", optional=True)
    match = re.search(r"Alias:\s+(H2-[0-9A-F]{6})\b", status)
    if match and re.search(r"ActiveInstances:\s+0x0*[1-9a-fA-F]", status):
        return match.group(1)
    return None


def inspect(endpoint):
    cpu = Path("/proc/cpuinfo").read_text().split("\n\n")[0]
    interfaces = json.loads(run("ip", "-j", "address", "show"))
    for dev in interfaces:
        dev["wireless"] = is_wifi(Path("/sys/class/net") / dev["ifname"])
    verify_pc2(platform.node(), platform.machine(), cpu, interfaces, endpoint)
    info = dict(**radio_status(), state=state(), service=prop("ActiveState"))
    info["route"] = any(run("ip", family, "route", "show", "default") for family in ("-4", "-6"))
    if (info["bluetooth"] == "present" and prop("DropInPaths") == str(OVERRIDE)
            and info["service"] == "active" and not os.path.lexists(CREDENTIALS)):
        info["name"] = advertising_name()
    return info


def validate_config(data):
    try:
        cloud = json.loads(data)["cloud"]
        fields = [cloud["id"], cloud["app_address"]]
        if "api_key" in cloud:
            fields.extend([cloud["api_key"]["id"], cloud["api_key"]["key"]])
        else:
            fields.append(cloud["secret"])
        if all(isinstance(v, str) and v.strip() for v in fields):
            return
    except (TypeError, KeyError, ValueError):
        pass
    raise SystemExit("Choose a machine credentials file downloaded from Viam (viam.json).")


def write(path, data, replace=False):
    # A partial override could let the vendor unit enable networking at boot.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            if path == OVERRIDE:
                os.fchmod(f.fileno(), 0o644)
            os.fsync(f.fileno())
            if replace:
                tmp.replace(path)
            else:
                os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def stage(data):
    require(hashlib.sha256(data).hexdigest() == SHA256, "Agent checksum mismatch.")
    previous = os.umask(0o022)
    try:
        OVERRIDE.parent.mkdir()
        write(OVERRIDE, WAIT.encode())
        with tempfile.TemporaryDirectory(dir="/opt") as work:
            binary = Path(work) / "viam-agent"
            binary.write_bytes(data)
            binary.chmod(0o700)
            run(str(binary), "--install")
    finally:
        os.umask(previous)
    run("systemctl", "daemon-reload")
    require(state() == "staged" and "--enable-" not in prop("ExecStart"),
            "Cannot verify the installed service. Leave it stopped and inspect PC2.")


def settings_for(interface, fragment, phone):
    name = "H2-" + secrets.token_hex(3).upper()
    settings = dict(manufacturer="Unitree", model="H2", hotspot_ssid=name,
                    hotspot_interface=interface, disable_wifi_provisioning=phone,
                    disable_bt_provisioning=not phone, disable_captive_portal_redirect=True,
                    bluetooth_trust_all=False, device_reboot_after_offline_minutes=0)
    if phone:
        # The stock mobile app requires Viam's built-in Bluetooth passphrase.
        settings["fragment_id"] = str(uuid.UUID(fragment))
    else:
        settings["hotspot_password"] = secrets.token_hex(8)
    return {"network_configuration": settings}


def start_setup(interface, fragment, phone):
    settings = settings_for(interface, fragment, phone)
    network = settings["network_configuration"]
    name = network["hotspot_ssid"]
    write(DEFAULTS, json.dumps(settings).encode())
    try:
        write(OVERRIDE, NETWORK.encode(), replace=True)
        run("systemctl", "daemon-reload")
        require("--enable-networking" in prop("ExecStart") and "--enable-syscfg" not in prop("ExecStart"),
                "Unexpected service options.")
        run("systemctl", "start", "viam-agent")
        invocation = prop("InvocationID")
        require(re.fullmatch("[0-9a-f]{32}", invocation), "Could not identify the service start.")
        print("Waiting for Viam setup…", flush=True)
        for _ in range(45):
            logs = run("journalctl", "--no-pager", "-q", f"_SYSTEMD_INVOCATION_ID={invocation}", "-o", "cat")
            require(prop("InvocationID") == invocation and prop("ActiveState") == "active",
                    "Agent stopped or restarted during setup.")
            if phone and "BLE provisioning started in" in logs:
                if advertising_name() == name:
                    print(f"Open the Viam app → Add machine → {name}. Choose your Wi-Fi.")
                    return
            if not phone and "Hotspot provisioning set up successfully" in logs:
                result = run("curl", "-fsS", "--noproxy", "*", "--max-time", "2", "-H",
                             "Host: viam.setup", "http://10.42.0.1/", optional=True)
                if "<html" in result.lower():
                    print(f"Join Wi-Fi {name} with password {network['hotspot_password']}")
                    print("Visit http://viam.setup and follow the prompts. Save the password privately.")
                    return
            time.sleep(1)
        raise SystemExit("Setup did not start. Check the radio and NetworkManager.")
    except BaseException:
        if not os.path.lexists(CREDENTIALS):
            run("systemctl", "stop", "viam-agent")
            write(OVERRIDE, WAIT.encode(), replace=True)
            DEFAULTS.unlink()
            run("systemctl", "daemon-reload")
            print("Setup stopped. The agent is staged.")
        raise


def install(endpoint, mode, upload, fragment):
    require(os.geteuid() == 0, "PC2 administrator access is required.")
    os.umask(0o077)
    info = inspect(endpoint)
    require(info["state"] in ("new", "staged"), "Existing Viam files found. Nothing replaced.")
    require(mode in ("stage", "phone", "hotspot", "wired"), "Unknown setup option.")
    require(mode != "hotspot" or info["hotspot"], "A managed Wi-Fi adapter with AP support is required.")
    require(mode != "phone" or info["phone"], "Phone setup needs one managed Wi-Fi radio and Bluetooth.")
    if mode == "phone":
        uuid.UUID(fragment)
    if mode == "wired":
        config = (Path(upload) / "machine").read_bytes()
        validate_config(config)
    if info["state"] == "new":
        stage((Path(upload) / "agent").read_bytes())
    if mode == "stage":
        print("Agent installed and waiting. Run the installer again to finish setup.")
    elif mode == "wired":
        write(CREDENTIALS, config)
        run("systemctl", "start", "viam-agent")
        time.sleep(2)
        require(prop("ActiveState") == "active", "Check the agent with journalctl -u viam-agent.")
        print("Agent started. Check app.viam.com for Live once PC2 has internet.")
    else:
        start_setup(info[mode], fragment, mode == "phone")


if __name__ == "__main__":
    try:
        if len(sys.argv) == 2:
            print(json.dumps(inspect(sys.argv[1])))
        else:
            install(*sys.argv[1:])
    except (OSError, subprocess.TimeoutExpired, ValueError) as error:
        sys.exit(f"PC2 check or install failed ({type(error).__name__}). Run --check before retrying.")
