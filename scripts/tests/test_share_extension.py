"""Check the actual Telegram fragments in CI, plus damaged release IPA cases."""
import io
import plistlib
import struct
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aorus_share_extension import patch_build, patch_controller, patch_provider
from ipa_check import SHARE_TYPES, application_binaries, share_executable, verify_native_sharing


APP = "Payload/Telegram.app"
PLUGIN = APP + "/PlugIns/ShareExtension.appex"
VERSION = {"CFBundleShortVersionString": "13.5", "CFBundleVersion": "1"}


class ShareTests(unittest.TestCase):
    def setUp(self):
        self.host = dict(VERSION, CFBundleIdentifier="com.aorusgram")
        self.share = dict(VERSION, CFBundleIdentifier="com.aorusgram.Share", CFBundlePackageType="XPC!",
                          CFBundleDisplayName="Aorusgram", CFBundleExecutable="ShareExtension",
                          NSExtension={
                              "NSExtensionPointIdentifier": "com.apple.share-services",
                              "NSExtensionPrincipalClass": "ShareRootController",
                              "NSExtensionAttributes": {
                                  "IntentsSupported": ["INSendMessageIntent"],
                                  "NSExtensionActivationRule": " || ".join(
                                      f'ANY $attachment.registeredTypeIdentifiers UTI-CONFORMS-TO "{uti}"'
                                      for uti in SHARE_TYPES),
                              },
                          })

    def archive(self, embed=True, binary=True):
        archive = zipfile.ZipFile(io.BytesIO(), "w")
        self.addCleanup(archive.close)
        archive.writestr(APP + "/Info.plist", plistlib.dumps(self.host))
        if embed:
            archive.writestr(PLUGIN + "/Info.plist", plistlib.dumps(self.share))
        if binary:
            archive.writestr(PLUGIN + "/ShareExtension", struct.pack("<8I", 0xfeedfacf, 0x100000c, 0, 2, 0, 0, 0, 0))
        return archive

    def test_extension_is_stripped_and_scanned_with_host(self):
        self.assertEqual(application_binaries(self.archive(), APP, APP + "/Telegram"),
                         [APP + "/Telegram", PLUGIN + "/ShareExtension"])

    def test_missing_plugin_or_executable(self):
        for archive in (self.archive(embed=False, binary=False), self.archive(binary=False)):
            with self.assertRaises(RuntimeError):
                share_executable(archive, APP, self.host)

    def test_wrong_bundle_version_or_unsafe_executable(self):
        for key, value in (("CFBundleIdentifier", "com.unrelated.Share"), ("CFBundleVersion", "2"),
                           ("CFBundleExecutable", "../../Telegram")):
            original = self.share[key]
            self.share[key] = value
            with self.assertRaises(RuntimeError):
                share_executable(self.archive(), APP, self.host)
            self.share[key] = original

    def test_rejects_lost_formats_and_blanket_predicate(self):
        attrs = self.share["NSExtension"]["NSExtensionAttributes"]
        original = attrs["NSExtensionActivationRule"]
        for rule in ["TRUEPREDICATE"] + [original.replace(uti, "invalid") for uti in SHARE_TYPES]:
            attrs["NSExtensionActivationRule"] = rule
            with self.assertRaisesRegex(RuntimeError, "activation"):
                share_executable(self.archive(), APP, self.host)

    def test_prepared_sources(self):
        root = Path("telegram-ios")
        if not root.exists():
            self.skipTest("Run from the staged Telegram workspace for integration checks")
        build = (root / "Telegram/BUILD").read_text()
        self.assertEqual(patch_build(build), build)
        self.assertIn('":aorusShareOnlySetting": [":ShareExtension"]', build)
        for rel, patch in (("Telegram/Share/ShareRootController.swift", patch_controller),
                           ("submodules/ShareItems/Impl/Sources/TGItemProviderSignals.m", patch_provider)):
            source = (root / rel).read_text()
            self.assertEqual(patch(source), source)

        def fragment(name):
            xml = build.split(f'name = "{name}"', 1)[1].split('"""', 2)[1]
            xml = xml.replace("{telegram_bundle_id}", "com.aorusgram")
            return plistlib.loads(("<plist><dict>" + xml + "</dict></plist>").encode())

        self.host = dict(fragment("TelegramInfoPlist"), **VERSION)
        self.share = dict(fragment("ShareInfoPlist"), **fragment("AppNameInfoPlist"), **VERSION,
                          CFBundleExecutable="ShareExtension")
        verify_native_sharing(self.host)
        self.assertEqual(share_executable(self.archive(), APP, self.host), PLUGIN + "/ShareExtension")


if __name__ == "__main__":
    unittest.main()
