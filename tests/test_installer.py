import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid

import install
import pc2


def options(**args):
    defaults = dict(check=False, stage=False, fragment=None, config=None)
    return argparse.Namespace(**{**defaults, **args})


class Installer(unittest.TestCase):
    def test_scoped_ethernet_discovery(self):
        answer = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("fe80::1", 22, 0, 7))
        with patch("socket.getaddrinfo", return_value=[answer]), \
                patch("socket.getnameinfo", return_value=("fe80::1%en0", "22")):
            self.assertEqual(install.discover(), "fe80::1%en0")

    def test_pc2_only(self):
        host = "unitree-H2-pc2"
        dev = dict(link_type="ether", addr_info=[dict(local="fe80::1"), dict(local=pc2.ADDRESSES[0])])

        def verify(name=host, arch="x86_64", cpu="Intel Core i7-1355U", endpoint="fe80::1"):
            pc2.verify_pc2(name, arch, cpu, [dev], endpoint)

        verify()
        for kw in [dict(name="unitree-H2-pc1"), dict(arch="aarch64"), dict(cpu="Intel Core i5-1235U"),
                   dict(endpoint="fe80::2")]:
            with self.subTest(kw), self.assertRaises(SystemExit):
                verify(**kw)
        dev["wireless"] = True
        with self.assertRaises(SystemExit):
            verify()

    def test_untrusted_host(self):
        with self.assertRaises(SystemExit), install.connection("-oProxyCommand=bad"):
            self.fail("SSH should not start")

    def test_machine_file_forms(self):
        fields = dict(id="test", app_address="https://example.invalid")
        for credentials in [dict(secret="x"), dict(api_key=dict(id="id", key="x"))]:
            pc2.validate_config(json.dumps(dict(cloud={**fields, **credentials})))
        for bad in ["{}", "invalid", '{"cloud":{}}', json.dumps(dict(cloud=fields)),
                    json.dumps(dict(cloud={**fields, "secret": "x", "api_key": {}}))]:
            with self.assertRaises(SystemExit):
                pc2.validate_config(bad)

    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "file"
            pc2.write(path, b"first")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                pc2.write(path, b"second")
            self.assertEqual(path.read_bytes(), b"first")
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_protect_existing_config_and_check_only(self):
        for state, args in [("machine file present", options(stage=True)),
                            ("existing Viam setup", options(config=Path("absent"))),
                            ("new", options(check=True)), ("staged", options(stage=True))]:
            info = dict(state=state, service="inactive", wifi={}, bluetooth="not detected",
                        route=False, phone=None, hotspot=None)
            remote = Mock(return_value=json.dumps(info))
            with self.subTest(state), redirect_stdout(io.StringIO()), patch("install.agent") as fetch:
                if state in ("new", "staged"):
                    install.setup(remote, pc2.ADDRESSES[0], args)
                else:
                    with self.assertRaises(SystemExit):
                        install.setup(remote, pc2.ADDRESSES[0], args)
                self.assertEqual(remote.call_count, 1)
                fetch.assert_not_called()

    def test_no_radio_required_to_stage(self):
        info = dict(state="new", phone=None, hotspot=None)
        with patch("builtins.input", return_value="1"), redirect_stdout(io.StringIO()):
            self.assertEqual(install.choose(info, options()), "stage")
        with self.assertRaises(SystemExit):
            install.choose(info, options(fragment=uuid.uuid4()))

    def test_reject_bad_download_before_writes(self):
        with self.assertRaises(SystemExit):
            pc2.stage(b"corrupt")

    def test_waiting_service(self):
        self.assertIn("ConditionFileNotEmpty=/etc/viam.json", pc2.WAIT)
        self.assertNotIn("--enable-", pc2.WAIT)
        self.assertNotIn("--enable-syscfg", pc2.NETWORK)

    def test_separate_radio_modes(self):
        fragment = str(uuid.uuid4())
        phone = pc2.settings_for("wlan0", fragment, True)["network_configuration"]
        self.assertEqual(phone["fragment_id"], fragment)
        self.assertNotIn("hotspot_password", phone)
        self.assertTrue(phone["disable_wifi_provisioning"])
        self.assertFalse(phone["bluetooth_trust_all"])
        portal = pc2.settings_for("wlan0", "", False)["network_configuration"]
        self.assertTrue(portal["disable_bt_provisioning"])
        self.assertTrue(len(portal["hotspot_password"]) >= 12)
        self.assertNotEqual(portal["hotspot_ssid"], phone["hotspot_ssid"])

    def test_stale_alias_is_not_an_advertisement(self):
        with patch("pc2.run", return_value="Alias: H2-ABCDEF\nActiveInstances: 0x00 (0)"):
            self.assertIsNone(pc2.advertising_name())


if __name__ == "__main__":
    unittest.main()
