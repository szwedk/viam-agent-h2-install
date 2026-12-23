#!/usr/bin/env python3
"""Install Viam Agent on a Unitree H2 over a direct Ethernet cable."""

import argparse
from contextlib import contextmanager
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import uuid

import pc2

URL = f"https://storage.googleapis.com/packages.viam.com/apps/viam-agent/viam-agent-v{pc2.VERSION}-x86_64"


def discover():
    # A scoped link-local address works even when the laptop has no static IPv4.
    try:
        answers = socket.getaddrinfo("unitree-h2-pc2.local", 22, 0, socket.SOCK_STREAM)
    except socket.gaierror:
        answers = []
    links = {socket.getnameinfo(addr, socket.NI_NUMERICHOST | socket.NI_NUMERICSERV)[0]
             for family, _, _, _, addr in answers if family == socket.AF_INET6
             and addr[3] and ipaddress.ip_address(addr[0]).is_link_local}
    if len(links) == 1:
        return links.pop()
    if len(links) > 1:
        raise SystemExit("More than one connection found. Keep only the PC2 cable connected or use --host.")
    return pc2.ADDRESSES[0]


@contextmanager
def connection(host):
    pc2.require(host in pc2.ADDRESSES or (re.fullmatch(r"[a-fA-F0-9:]+%[\w.-]+", host)
                and ipaddress.ip_address(host.split("%")[0]).is_link_local),
                "Use the wired PC2 address, such as 192.168.124.162.")
    print(f"Connecting to PC2 at {host}…", flush=True)
    print("Use the robot’s unitree password if asked. Typing stays hidden.", flush=True)
    with tempfile.TemporaryDirectory(prefix="h2-", dir="/tmp") as tmp:
        ssh = ["ssh", "-S", f"{tmp}/ssh", "-o", "ConnectTimeout=6",
               "-o", "ServerAliveInterval=10", "-o", "StrictHostKeyChecking=ask",
               "-o", "ClearAllForwardings=yes", "-o", "ForwardAgent=no", "-o", "ForwardX11=no"]
        target = f"unitree@{host}"
        result = subprocess.run(ssh + ["-M", "-fN", "-o", "ControlPersist=300", target])
        if result.returncode:
            raise SystemExit("Cannot sign in. Check the PC2 port, SSH host key and unitree login. See README.md.")
        try:
            def remote(command, data=None, interactive=False, check=True):
                flags = ["-t"] if interactive else ["-T"]
                # Do not reconnect to a different robot if the cable moves during setup.
                result = subprocess.run(
                    ssh + ["-o", "ProxyCommand=false", *flags, target, command],
                    input=data if interactive else data or b"",
                    stdout=None if interactive else subprocess.PIPE,
                )
                if check and result.returncode:
                    raise SystemExit("PC2 command failed. Run ./install.py --check for the current state.")
                return result.stdout
            yield remote
        finally:
            subprocess.run(ssh + ["-O", "exit", target], capture_output=True)


def agent():
    cache = Path.home() / ".cache" / "viam-h2" / URL.split("/")[-1]
    if cache.is_file():
        cached = cache.read_bytes()
        if hashlib.sha256(cached).hexdigest() == pc2.SHA256:
            return cached
    print(f"Downloading Viam Agent {pc2.VERSION} on this computer…", flush=True)
    result = subprocess.run(["curl", "-fsSL", "--proto", "=https", "--max-time", "120", URL],
                            stdout=subprocess.PIPE)
    pc2.require(result.returncode == 0 and hashlib.sha256(result.stdout).hexdigest() == pc2.SHA256,
                "Could not verify the agent download. Check this computer’s internet connection.")
    cache.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=cache.parent, delete=False) as f:
        f.write(result.stdout)
    Path(f.name).replace(cache)
    return result.stdout


def choose(info, args):
    if args.stage:
        return "stage"
    if args.config:
        return "wired"
    if not args.fragment:
        options = {}
        if info["state"] == "new":
            options["stage"] = "Install only     Keep Viam stopped and unlinked"
        if info["phone"]:
            options["phone"] = "Viam app         Set up over Bluetooth with a fragment ID"
        if info["hotspot"]:
            options["hotspot"] = "Wi-Fi setup      Use a browser without Bluetooth"
        options["wired"] = "Machine file     Connect using viam.json"
        print()
        for index, label in enumerate(options.values(), 1):
            print(f"  {index}   {label}")
        choice = input("\nChoose a number or press Return to exit   ").strip()
        if not choice:
            return None
        if choice not in {str(i) for i in range(1, len(options) + 1)}:
            raise SystemExit("Choose one of the displayed numbers. No changes made.")
        mode = list(options)[int(choice) - 1]
        if mode == "stage":
            return mode
        if mode == "wired":
            paths = shlex.split(input("Drag viam.json here and press Return   ").strip())
            pc2.require(len(paths) == 1, "Choose one file.")
            args.config = Path(paths[0])
            return mode
        if mode == "hotspot":
            print("Viam will switch Wi-Fi to a setup hotspot and can change Ethernet autoconnect.")
            if input("Start the hotspot now? [y/N] ").lower().strip() in ("y", "yes"):
                return mode
            raise SystemExit("No changes made.")
        try:
            args.fragment = uuid.UUID(input("H2 fragment ID from Viam → Fleet → Fragments   ").strip())
        except ValueError:
            raise SystemExit("Enter a valid fragment ID from Viam. No changes made.")
    pc2.require(info["phone"], "Phone setup needs one managed Wi-Fi radio and Bluetooth on PC2.")
    print("Viam can disconnect Wi-Fi, change Ethernet autoconnect and restart Bluetooth.")
    print("Anyone nearby could claim an unlinked H2. Setup can reappear when offline.")
    if input("Start phone setup now? [y/N] ").lower().strip() in ("y", "yes"):
        return "phone"
    raise SystemExit("No changes made.")


def setup(remote, host, args):
    endpoint = host.split("%")[0]
    script = shlex.join(["/usr/bin/python3", "-I", "-c", Path(pc2.__file__).read_text(), endpoint])
    info = json.loads(remote(script))
    radios = ", ".join(f"{device} ({status})" for device, status in info["wifi"].items())
    print("\nUnitree H2  ·  Intel i7  ·  PC2")
    print("Wi-Fi       ", radios or "No adapter detected")
    print("Bluetooth   ", info["bluetooth"])
    status = {"new": "Not installed", "staged": f"Agent {pc2.VERSION} installed · waiting for setup"}
    print("Viam        ", status.get(info["state"], f"{info['state']} · {info['service']}"))
    if not info["route"]:
        print("Internet     No default route. PC2 needs internet to go Live.")
    if info["state"] in ("new", "staged"):
        print("Viam app    ", "Radios detected" if info["phone"] else "Needs managed Wi-Fi and Bluetooth")
        if not info["phone"] and info["hotspot"]:
            print("Wi-Fi setup  Available in a browser")
    if info.get("name"):
        print("App name    ", info["name"])
    if args.check:
        return
    if info["state"] not in ("new", "staged"):
        if not (args.stage or args.config or args.fragment):
            print("Existing setup left in place.")
            return
        raise SystemExit("Stopped to protect the existing setup. No Viam files were replaced.")
    mode = choose(info, args)
    if not mode:
        print("No changes made.")
        return
    if mode == "stage" and info["state"] == "staged":
        print("Already staged. No changes needed.")
        return
    payload = {}
    if mode == "wired":
        data = args.config.expanduser().read_bytes()
        pc2.validate_config(data)
        payload["machine"] = data
        print("This starts the selected machine and its configured software. Use a blank machine for a new H2.")
        if input("Connect this H2 to that machine? [y/N] ").strip().lower() not in ("y", "yes"):
            raise SystemExit("No changes made.")
    if info["state"] == "new":
        payload["agent"] = agent()
    upload = remote("mktemp -d /tmp/h2.XXXXXXXXXX").decode().strip()
    pc2.require(re.fullmatch(r"/tmp/h2\.[a-zA-Z0-9]{10}", upload), "Could not prepare the transfer.")
    try:
        print("Preparing Viam on PC2…", flush=True)
        for filename, data in payload.items():
            remote(f"umask 077 && cat > {upload}/{filename}", data)
        options = shlex.join([mode, upload, str(args.fragment or "")])
        remote("sudo -p 'PC2 administrator password: ' " + script + " " + options, interactive=True)
    finally:
        remote(f"rm -f {upload}/agent {upload}/machine && rmdir {upload}", check=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", help="PC2 wired IP address (default finds the H2 automatically)")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", action="store_true", help="check PC2 without making changes")
    action.add_argument("--stage", action="store_true", help="install and wait for setup without changing networking")
    action.add_argument("--config", type=Path, metavar="FILE", help="connect using an existing viam.json")
    action.add_argument("--fragment", type=uuid.UUID, metavar="ID", help="use a public Viam fragment during phone setup")
    args = parser.parse_args()
    host = args.host or discover()
    with connection(host) as remote:
        setup(remote, host, args)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("Cancelled. Run --check to see the current state.")
    except (OSError, ValueError) as error:
        sys.exit(f"Could not complete setup ({type(error).__name__}). Check the file path and PC2 connection.")
