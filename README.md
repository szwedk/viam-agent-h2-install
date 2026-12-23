# Viam Agent for Unitree H2

Plug your computer into the H2 **PC2 development Ethernet port**. Leave the robot stationary. The installer checks the Intel i7, the PC2 hostname and the wired address before it offers to install anything.

On a Mac, [download the ZIP](https://github.com/szwedk/viam-agent-h2-install/archive/refs/heads/main.zip), unzip it and double-click **Install H2.command**. On macOS or Linux you can also use Terminal.

```sh
git clone https://github.com/szwedk/viam-agent-h2-install.git
cd viam-agent-h2-install
./install.py
```

Verify the SSH fingerprint on first use. Enter the robot’s `unitree` password when prompted. PC2 may ask again for administrator access.

| Choose | What happens |
| --- | --- |
| **Install only** | Copies Viam Agent to PC2 and leaves it stopped and unlinked. Run the installer again to finish. |
| **Viam app** | Enter your H2 [fragment ID](https://docs.viam.com/fleet/provision-devices/). In the app, add a machine, select the displayed `H2-…` name and choose Wi-Fi. |
| **Wi-Fi setup** | Join the displayed network with its unique password. Open `http://viam.setup` and follow the prompts. Save the password privately. |
| **Machine file** | Drag in [viam.json](https://docs.viam.com/set-up-a-machine/with-cli/) from a new, empty Viam machine. This starts the agent without giving it control of networking. |

**No Wi-Fi card is needed to install.** The computer downloads and verifies [Viam Agent 1.3.1](https://storage.googleapis.com/packages.viam.com/apps/viam-subsystems/viam-agent-v1.3.1-x86_64.json) once. PC2 needs its own internet connection to download Viam Server and appear **Live**. A direct cable alone does not provide internet.

**Phone setup** requires a working Bluetooth adapter, BlueZ and one usable Wi-Fi interface managed by NetworkManager 1.30 or later. Use a public H2 fragment for customers in other organizations. Only start this in a private area. A nearby phone can claim an unlinked robot. Viam can disconnect Wi-Fi, change Ethernet autoconnect and restart Bluetooth. The app option leaves the setup hotspot off.

**Wi-Fi setup** works without Bluetooth. It requires an adapter with access point mode, plus curl and dnsmasq on PC2. The setup hotspot takes over Wi-Fi.

Both wireless options enable Viam network management. Setup can return if the H2 goes offline. To end an unattended session until the next boot, run `sudo systemctl stop viam-agent` on PC2.

## Check a robot

```sh
./install.py --check
```

The check shows the radios and current installation without writing to PC2. Existing Viam installations and machine files are protected. Keep machine files private.

If discovery fails, set **only the laptop’s wired adapter** to `192.168.124.99/24` with no gateway and run `./install.py --host 192.168.124.162`. Restore its previous setting afterward. For the shared network, use the matching `192.168.123.x` addresses. Requires Python 3.8+, OpenSSH and curl on your computer, plus Ubuntu with systemd and sudo on PC2.

For batch installs use `./install.py --stage`. For the other options use `./install.py --help`.
