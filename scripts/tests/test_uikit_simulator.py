"""Simulate the CoreSimulator responses from the UIKit preflight, including run 945."""
import json
from pathlib import Path
import subprocess
import tempfile
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plugin_icons_check import compile_uikit_app, prepare_uikit_simulator, simulator_inventory, uikit_devices


class UIKitBuildTests(unittest.TestCase):
    def test_multi_file_swift_app_links_native_object(self):
        # Exercise the same number of Swift inputs as the simulator app on both
        # Linux and macOS. The entry point depends on every source and the C object.
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            native = work / "native.o"
            subprocess.run(["clang", "-x", "c", "-c", "-", "-o", str(native)],
                           input="int nativeValue(void) { return 7; }", text=True, check=True)
            sources = [work / f"Fixture{i}.swift" for i in range(36)]
            sources[0].write_text("""
                @_silgen_name("nativeValue") func nativeValue() -> Int32
                @main struct App {
                    static func main() { print(nativeValue() + value1()) }
                }
            """)
            for index, source in enumerate(sources[1:], 1):
                rest = f"value{index + 1}()" if index + 1 < len(sources) else "0"
                source.write_text(f"func value{index}() -> Int32 {{ 1 + {rest} }}")
            app = work / "test-app"
            compile_uikit_app(["swiftc"], sources, [native], work / "fixtures.o", app, None)
            self.assertEqual(subprocess.check_output([str(app)], text=True).strip(), "42")

    @patch("plugin_icons_check.checked_compile")
    def test_missing_or_empty_object_stops_before_link(self, compile_command):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            obj = work / "fixtures.o"
            native = work / "native.o"
            native.touch()
            for missing in (obj, native):
                with self.assertRaisesRegex(RuntimeError, missing.name):
                    compile_uikit_app(["swiftc"], [work / "Test.swift"], [native], obj, work / "app", None)
                compile_command.assert_called_once()
                compile_command.reset_mock()
                obj.write_bytes(b"object")


class UIKitSimulatorTests(unittest.TestCase):
    def setUp(self):
        self.created = []
        self.actions = []
        self.boots = {}
        self.states = {}
        self.install_error = None

    def query(self, command, **kwargs):
        if command[2] == "create":
            self.created.append(f"owned-{len(self.created)}")
            return self.created[-1]
        self.assertEqual(command[2:], ["list", "devices", "--json"])
        device = self.created[-1]
        return json.dumps({"devices": {"runtime": [
            {"udid": "shared", "state": "Booted"},
            {"udid": device, "state": self.states.get(device, "Booted")},
        ]}})

    def simulate(self, command, **kwargs):
        action, device = command[2:4]
        self.assertIn(device, self.created)
        self.actions.append((action, device))
        if action == "bootstatus":
            output = self.boots.get(device, "Finished")
            if output is None:
                raise subprocess.TimeoutExpired(command, kwargs["timeout"])
            return subprocess.CompletedProcess(command, 0, output, "")
        if action == "install" and self.install_error and device == "owned-0":
            return subprocess.CompletedProcess(command, 149, "", self.install_error)
        output = "/test/container" if action == "get_app_container" else ""
        return subprocess.CompletedProcess(command, 0, output, "")

    def prepare(self):
        with patch.object(subprocess, "check_output", self.query), patch.object(subprocess, "run", self.simulate):
            device = {"deviceTypeIdentifier": "iPhone", "aorusRuntime": "runtime"}
            return prepare_uikit_simulator("test", (device, device), "Test.app", "test.bundle")

    def test_inventory_filters_and_timeout(self):
        for kind, extra in (("devices", ["available"]), ("devicetypes", [])):
            with patch.object(subprocess, "check_output", return_value=json.dumps({kind: ["test"]})) as query:
                self.assertEqual(simulator_inventory(kind), ["test"])
                query.assert_called_once_with(["xcrun", "simctl", "list", kind, *extra, "--json"], text=True, timeout=180)
        with patch.object(subprocess, "check_output", side_effect=subprocess.TimeoutExpired("simctl", 180)):
            with self.assertRaises(subprocess.TimeoutExpired):
                simulator_inventory("devices")

    def test_prefer_sdk_over_device_specific_image(self):
        phone = {"name": "iPhone 16", "isAvailable": True}
        duo = {"name": "iPhone Duo", "isAvailable": True}
        runtimes = {
            "SimRuntime.iOS-27-2-iPhone19-4": [duo],
            "SimRuntime.iOS-27-2": [phone],
            "SimRuntime.iOS-27-1": [phone],
            "SimRuntime.iOS-26-5": [phone],
        }
        first, retry = uikit_devices(runtimes, "27.1")
        self.assertEqual(first["aorusRuntime"], "SimRuntime.iOS-27-1")
        self.assertEqual(retry["aorusRuntime"], "SimRuntime.iOS-27-2")
        del runtimes["SimRuntime.iOS-27-1"]
        self.assertEqual(uikit_devices(runtimes, "27.1")[0]["name"], "iPhone 16")

    def test_no_downgrade_to_older_compositor(self):
        with self.assertRaises(RuntimeError):
            uikit_devices({"SimRuntime.iOS-26-5": [{"name": "iPhone 16", "isAvailable": True}]}, "27.1")

    def test_only_duo_on_matching_sdk(self):
        first, _ = uikit_devices({
            "SimRuntime.iOS-27-1": [{"name": "iPhone Duo", "isAvailable": True}],
            "SimRuntime.iOS-27-0": [{"name": "iPhone 17", "isAvailable": True}],
        }, "27.1")
        self.assertEqual(first["name"], "iPhone 17")

    def test_migration_warning_on_booted_phone_run_944(self):
        self.boots["owned-0"] = "Status=3, isTerminal=YES, Elapsed=01:36.\n\tData Migration Failed\n"
        self.assertEqual(self.prepare(), ("owned-0", "/test/container"))
        self.assertEqual(self.created, ["owned-0"])

    def test_migration_failed_despite_zero_exit_run_945(self):
        self.states["owned-0"] = "Shutdown"
        self.boots["owned-0"] = "Status=3, isTerminal=YES, Elapsed=01:05.\n\tData Migration Failed\n"
        self.assertEqual(self.prepare(), ("owned-1", "/test/container"))
        self.assertEqual(self.actions, [
            ("bootstatus", "owned-0"), ("shutdown", "owned-0"), ("delete", "owned-0"),
            ("bootstatus", "owned-1"), ("install", "owned-1"), ("get_app_container", "owned-1")
        ])

    def test_shutdown_before_install(self):
        self.states["owned-0"] = "Shutdown"
        self.assertEqual(self.prepare()[0], "owned-1")
        self.assertNotIn(("install", "owned-0"), self.actions)

    def test_shutdown_during_install(self):
        self.install_error = "Unable to lookup in current state: Shutdown"
        self.assertEqual(self.prepare()[0], "owned-1")
        self.assertNotIn(("get_app_container", "owned-0"), self.actions)

    def test_timeout_then_permanent_failure(self):
        self.boots = {"owned-0": None, "owned-1": "Data Migration Failed"}
        self.states["owned-1"] = "Shutdown"
        with self.assertRaisesRegex(RuntimeError, "Shutdown"):
            self.prepare()
        self.assertEqual(len(self.created), 2)
        self.assertEqual([device for action, device in self.actions if action == "delete"], self.created)

    def test_bad_bundle_is_not_retried(self):
        self.install_error = "Invalid signature"
        with self.assertRaises(subprocess.CalledProcessError):
            self.prepare()
        self.assertEqual(self.created, ["owned-0"])
        self.assertEqual(self.actions[-1], ("delete", "owned-0"))


if __name__ == "__main__":
    unittest.main()
