"""Check the actual Telegram fragments in CI, plus damaged release IPA cases."""
import io
import plistlib
import struct
import subprocess
import tempfile
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aorus_share_extension import (
    FILES, SHARE_BODY, SHARE_COORDINATOR, SHARE_SCREEN, patch_build, patch_context, patch_controller,
    patch_provider, patch_share_body, patch_share_coordinator, patch_share_screen, patch_video_loading,
)
from ipa_check import SHARE_TYPES, application_binaries, share_executable, verify_native_sharing, verify_share_animations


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

    def test_missing_handoff_scheme(self):
        with self.assertRaisesRegex(RuntimeError, "URL scheme"):
            verify_native_sharing(self.host)

    def test_share_does_not_read_the_account(self):
        controller = (FILES / "ShareRootController.swift").read_text()
        for symbol in ("PasscodeEnvironment", "forSecurityApplicationGroupIdentifier", "TelegramUI", "UserDefaults"):
            self.assertNotIn(symbol, controller)
        self.assertIn("app.open(packet.url", controller)
        self.assertIn("result.map(AorusSharePhoto.prepare)", controller)
        self.assertIn(".localOnly: true", controller)
        self.assertIn(".expirationDate: packet.expires", controller)
        host = (FILES / "AorusShareHandoff.swift").read_text()
        for token in ("runOn(processing)", "scaledImageData", "scaledImageDimensions", "lock.isCurrentlyLocked", "board.changeCount == revision", "makeShareScreen(",
                      "ShareControllerSubject.fromExternal", "preparedShareItems(", "sentShareItems("):
            self.assertIn(token, host)

    def test_ai_max_accent(self):
        ai = FILES.parent / "submodules/AorusGramUI/Sources/Features/AI"
        design = (ai / "AorusAIDesign.swift").read_text()
        self.assertIn("AorusMaxInterface.isEnabled ? AorusMaxInterface.accent : theme.list.itemAccentColor", design)
        self.assertNotIn("aorusOriginalPresentationTheme(", design)
        for filename in ("AorusAIControllers.swift", "AorusAIMention.swift", "AorusAIConversationShare.swift"):
            source = (ai / filename).read_text()
            self.assertNotIn("theme.list.itemAccentColor", source)
            self.assertIn("AorusAIPalette.accentColor(theme)", source)

    def test_native_progress_callbacks(self):
        path = Path("telegram-ios") / SHARE_SCREEN
        if not path.is_file():
            self.skipTest("Requires the prepared ShareScreen source")
        from telegram13_list_check import block
        source = path.read_text()
        self.assertEqual(patch_share_screen(source), source)
        fixture = Path(__file__).with_name("ShareProgress.fixture").read_text()
        fixture = fixture.replace("// INSERT SENDER CALLBACK", block(source, "self.sender.updated = {"))
        fixture = fixture.replace("// INSERT STATUS HANDLER", block(source, "private func updateExternalStatus("))
        self.run_swift(fixture)

    @unittest.skipUnless(sys.platform == "darwin", "requires Apple UniformTypeIdentifiers")
    def test_provider_type_priority(self):
        from telegram13_list_check import block
        controller = (FILES / "ShareRootController.swift").read_text()
        selection = block(controller, "static func preferredType(")
        self.run_swift("""
import Foundation
import UniformTypeIdentifiers
enum Input {
""" + selection + """
}
precondition(Input.preferredType([.png, .pdf], suggested: nil) == .pdf)
precondition(Input.preferredType([.jpeg, .zip], suggested: "docs.zip") == .zip)
precondition(Input.preferredType([.jpeg, .plainText], suggested: "notes.txt") == .plainText)
precondition(Input.preferredType([.jpeg, .url], suggested: nil) == .url)
precondition(Input.preferredType([.jpeg, .fileURL], suggested: nil) == .jpeg)
precondition(Input.preferredType([.jpeg, .mpeg4Movie], suggested: nil) == .mpeg4Movie)
precondition(Input.preferredType([.plainText], suggested: nil) == nil)
""")

    def test_archive_progress(self):
        from telegram13_list_check import block
        host = (FILES / "AorusShareHandoff.swift").read_text()
        fixture = Path(__file__).with_name("ShareArchive.fixture").read_text()
        self.run_swift(fixture.replace("// INSERT UPLOAD", block(host, "private struct AorusShareUpload {")))
        self.assertIn("combineLatest(queue: processing, transfers)", host)
        self.assertIn("guard !contents.isEmpty else { return .fail(.generic) }", host)

    def test_max_chat_colors(self):
        from aorus_feature_access import rewrite_preferences
        from telegram13_list_check import block
        relative = "submodules/Display/Source/AorusMaxInterface.swift"
        source = (FILES.parent / relative).read_text()
        root = Path("telegram-ios")
        if root.is_dir():
            # Branding routes MAX preference reads through the entitlement bridge.
            # Verify the entire installed file and execute its actual palette below.
            expected = "import AorusFeatureAccess\n" + rewrite_preferences(source)
            source = (root / relative).read_text()
            self.assertEqual(expected, source)
            presentation = root / "submodules/TelegramPresentationData/Sources"
            self.assertIn('panelControlColor: c("input.icons")', (presentation / "PresentationData.swift").read_text())
            resources = (presentation / "Resources/PresentationResourcesRootController.swift").read_text()
            for icon in ("Search", "SearchTag", "CompactSearch", "CompactTagsSearch"):
                self.assertIn("theme.chat.inputPanel.panelControlColor", block(resources, f"func navigation{icon}Icon("))
            pinned = (root / "submodules/TelegramUI/Sources/ChatPinnedMessageTitlePanelNode.swift").read_text()
            for key in ("Conversation_PinnedMessage", "Conversation_PinnedPreviousMessage", "PinnedList"):
                lines = [line for line in pinned.splitlines() if key in line and "color:" in line.lower()]
                self.assertTrue(lines and all("theme.chat.inputPanel.panelControlColor" in line for line in lines))
        fixture = Path(__file__).with_name("MaxChatColors.fixture").read_text()
        fixture = fixture.replace("// INSERT TAB MAPPING", block(source, "public static func tabAnimationName("))
        self.run_swift(fixture.replace("// INSERT APPEARANCE", block(source, "public static var appearance:")))

    def test_hosted_sheet(self):
        root = Path("telegram-ios")
        if not (root / SHARE_SCREEN).is_file():
            self.skipTest("Requires Telegram's prepared ShareScreen")
        body = (root / SHARE_BODY).read_text()
        sender = (root / SHARE_COORDINATOR).read_text()
        screen = (root / SHARE_SCREEN).read_text()
        self.assertEqual(patch_share_body(body), body)
        self.assertEqual(patch_share_coordinator(sender), sender)
        self.assertIn("max(contentSize.height, component.loadingHeight)", body)
        self.assertIn("slidesOutBottomItem: isEmbedded || hostedShare", screen)
        self.assertIn("loadingHeight: hostedShare ? hostedHeight", screen)
        self.assertNotIn("if !didComplete { self?.externalStatusUpdated?(.done)", sender)
        self.assertIn("if !didComplete, let self, let peer", sender)
        fixture = Path(__file__).with_name("ShareHeight.fixture").read_text()
        heights = "\n".join(line for line in screen.splitlines() if line.strip().startswith((
            "let centeredSize: CGSize? = environment.presentsFloatingPanels", "let height = isEmbedded",
            "let hostedHeight =", "let sheetDefaultHeight: CGFloat")))
        self.run_swift(fixture.replace("// INSERT HEIGHTS", heights))

    @staticmethod
    def run_swift(fixture):
        with tempfile.TemporaryDirectory() as folder:
            swift = Path(folder) / "main.swift"
            swift.write_text(fixture)
            binary = Path(folder) / "share-progress"
            subprocess.run(["swiftc", "-warnings-as-errors", str(swift), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True, timeout=15)

    def test_native_animation_resources(self):
        resources = Path("telegram-ios/Telegram/Telegram-iOS/Resources")
        if not resources.is_dir():
            self.skipTest("Requires the prepared Telegram resources")
        archive = self.archive()
        with self.assertRaisesRegex(RuntimeError, "ShareProgress"):
            verify_share_animations(archive, APP)
        for asset in ("ShareProgress.tgs", "ShareDone.tgs"):
            archive.write(resources / asset, APP + "/" + asset)
        verify_share_animations(archive, APP)

    def test_prepared_sources(self):
        root = Path("telegram-ios")
        if not root.exists():
            self.skipTest("Run from the staged Telegram workspace for integration checks")
        build = (root / "Telegram/BUILD").read_text()
        self.assertEqual(patch_build(build), build)
        self.assertIn('":aorusShareOnlySetting": [":ShareExtension"]', build)
        self.assertNotIn("ShareExtensionEntitlements", build)
        for folder in ("Telegram/Share", "submodules/TelegramUI/Sources"):
            self.assertEqual((root / folder / "AorusSharePacket.swift").read_bytes(),
                             (FILES / "AorusSharePacket.swift").read_bytes())
        self.assertEqual((root / "submodules/TelegramUI/Sources/AorusShareHandoff.swift").read_bytes(),
                         (FILES / "AorusShareHandoff.swift").read_bytes())
        for rel, patch in (("Telegram/Share/ShareRootController.swift", patch_controller),
                           ("submodules/TelegramUI/Sources/ApplicationContext.swift", patch_context),
                           ("submodules/ShareItems/Sources/ShareItems.swift", patch_video_loading),
                           ("submodules/ShareItems/Impl/Sources/TGItemProviderSignals.m", patch_provider)):
            source = (root / rel).read_text()
            self.assertEqual(patch(source), source)

        def fragment(name):
            xml = build.split(f'name = "{name}"', 1)[1].split('"""', 2)[1]
            xml = xml.replace("{telegram_bundle_id}", "com.aorusgram")
            return plistlib.loads(("<plist><dict>" + xml + "</dict></plist>").encode())

        self.host = dict(fragment("TelegramInfoPlist"), **fragment("UrlTypesInfoPlist"), **VERSION)
        self.share = dict(fragment("ShareInfoPlist"), **fragment("AppNameInfoPlist"), **VERSION,
                          CFBundleExecutable="ShareExtension")
        verify_native_sharing(self.host)
        self.assertEqual(share_executable(self.archive(), APP, self.host), PLUGIN + "/ShareExtension")


if __name__ == "__main__":
    unittest.main()
