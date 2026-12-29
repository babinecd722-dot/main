"""Regression probes for chat, media, settings transfers and interface lifecycle."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from aorus_branding import _AORUS_PROXY_SNIPPET, patch_block_ads
from telegram13_list_check import block


class RecentChangeTests(unittest.TestCase):
    def test_activation_migrations(self):
        relative = Path("submodules/TelegramCore/Sources/TelegramEngine/Messages/AdMessages.swift")
        source = Path("telegram-ios-pristine") / relative
        if not source.exists():
            self.skipTest("requires pristine Telegram sources")
        original = source.read_text()
        old = original.replace("        if messageId == nil {", "        if messageId == nil && !AorusProtectedAccess.isAllowed {", 1)
        old = old.replace("    func activate() {", """    func activate() {
        // AorusGram: licensed sponsored message filter
        guard !AorusProtectedAccess.isAllowed else { return }""", 1)
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / relative
            target.parent.mkdir(parents=True)
            for version in (original, old):
                target.write_text(version)
                patch_block_ads(Path(temp))
                patched = target.read_text()
                patch_block_ads(Path(temp))
                self.assertEqual(target.read_text(), patched)
                self.assertEqual(patched, (Path("telegram-ios") / relative).read_text())
                initializer = block(patched, "init(queue: Queue, account: Account, peerId:")
                self.assertLess(initializer.index("if AorusProtectedAccess.isAllowed"), initializer.index("if messageId == nil"))
                for method in (initializer, block(patched, "func activate() {")):
                    gate = block(method, "if AorusProtectedAccess.isAllowed {")
                    self.assertIn("self.state.set(.single(State(interPostInterval: nil, messages: [])))", gate)
                    self.assertLess(gate.index("self.state.set"), gate.index("return"))
                self.assertIn("self.state.set(CachedState.getCached(", initializer)

    def test_atunnel_policy_and_consumers(self):
        network = ROOT / "AorusGram/Sources/Features/Network"
        patches = ROOT / "patches/submodules"
        manager = (network / "AorusRealityManager.swift").read_text()
        calls = (patches / "TelegramCallsUI/Sources/AorusCallProxy.swift").read_text()
        web = (patches / "WebUI/Sources/AorusWebTunnel.swift").read_text()
        fixture = Path(__file__).with_name("ATunnel.fixture").read_text()
        for name, code in {
            "POLICY": "\n".join(block(manager, marker) for marker in (
                "private var authorizationAllowsTunnel:", "var tunnelIsAuthorized:",
                "func routeModeDidChange()", "private func publishTunnelRequirement()",
                "private func publishRequirement(required:", "public static func pluginWebProxyRoute()",
                "private func userLaneBlockTelegramLocked()", "private func clearEndpoint(postUpdate:",
            )),
            "SOCKS": (patches / "AorusFeatureAccess/Sources/AorusLocalSOCKS.swift").read_text(),
            "ROUTE": (network / "AorusHybridRoute.swift").read_text().replace("import Network", ""),
            "CALLS": calls.replace("import AorusFeatureAccess", "").replace("import TelegramCore", ""),
            "WEB": web[web.index("private let aorusTunnelSuiteName"):web.index("/// Whether a mini app")],
            "EXPRESSION": _AORUS_PROXY_SNIPPET,
        }.items():
            fixture = fixture.replace("// INSERT " + name, code)
        self.run_swift(fixture.replace('"ng.session.store"', 'testSuite'))

    def test_v2_tab_bar_fade(self):
        source = Path("telegram-ios/submodules/TabBarUI/Sources/TabBarContollerNode.swift")
        if not source.is_file():
            self.skipTest("requires the prepared tab bar")
        text = source.read_text()
        self.assertNotIn("aorusV2BlurSeparatorView", text)
        helper = block(text, "private func aorusUpdateV2BlurBackdrop(")
        for marker in ("effect.mask = mask", "customBlurRadius: 5.0", "CATransaction.setDisableActions(true)",
                       "UIAccessibility.isReduceTransparencyEnabled", "backdrop.isUserInteractionEnabled = false"):
            self.assertIn(marker, helper)
        method = block(text, "func aorusBackdropFrame(")
        self.run_swift("""import Foundation
#if canImport(CoreGraphics)
import CoreGraphics
#endif
""" + method + """
let layouts: [(CGFloat, CGFloat, CGFloat, CGFloat)] = [
    (390, 844, 28, 0), (844, 390, 4, 0), (1024, 1366, 8, 320)
]
for (width, height, padding, keyboard) in layouts {
    let size = CGSize(width: width, height: height)
    let barY = height - keyboard - padding - 46
    let bar = CGRect(x: 6, y: barY, width: width - 12, height: 46)
    for reduced in [false, true] {
        let frame = aorusBackdropFrame(containerSize: size, bar: bar, bottomPadding: padding, preview: false, reduced: reduced)
        precondition(frame.minX == 0 && frame.width == size.width)
        precondition(frame.minY == bar.minY - (reduced ? 0 : 22))
        precondition(frame.maxY == size.height - keyboard)
    }
    precondition(aorusBackdropFrame(containerSize: size, bar: bar, bottomPadding: 0, preview: true, reduced: false).size == size)
}
""")

    def test_pending_tab_selection(self):
        source = Path("telegram-ios/submodules/TabBarUI/Sources/TabBarController.swift")
        if not source.is_file():
            self.skipTest("requires the prepared tab bar")
        text = source.read_text()
        selection = text.split("strongSelf.pendingControllerDisposable.set((", 1)[1]
        from swift_protocol_conformance_check import matching_brace, strip_comments
        start = selection.index("{", selection.index(".start(next:"))
        callback = selection[start:matching_brace(strip_comments(selection), start)]
        fixture = Path(__file__).with_name("TabSelection.fixture").read_text()
        self.run_swift(fixture.replace("// CALLBACK", callback))

    def test_transfer_and_media_lifecycle(self):
        core = ROOT / "AorusGram/Sources/Features"
        ui = ROOT / "patches/submodules/AorusGramUI/Sources"
        vpn = (core / "Network/AorusUserVPNStore.swift").read_text()
        archive = (core / "Settings/AorusSettingsArchive.swift").read_text()
        wall = (ui / "AorusWallSettingsController.swift").read_text()
        renderer = (ui / "Features/UI/AorusAnimatedProfileBackground.swift").read_text()
        fixture = Path(__file__).with_name("TransferLifecycle.fixture").read_text()
        for label, source, markers in (
            ("VPN CONFIG", vpn, ["public struct AorusVlessConfig:"]),
            ("VPN METHODS", vpn, ["private struct Stored:", "struct ArchiveState:", "func exportedState(",
                                  "static func decodeArchiveState(", "func importState("]),
            ("ARCHIVE METHODS", archive, ["private static func validateKeychainRows(", "public static func fileName("]),
            ("WALL METHOD", wall, ["public static func displayedMessageIds("]),
            ("RENDERER METHODS", renderer, ["private func decoderFailed(", "func setPlaying(", "private func scheduleRetry("]),
        ):
            fixture = fixture.replace("// INSERT " + label, "\n".join(block(source, marker) for marker in markers))
        self.run_swift(fixture)

    def test_dictation(self):
        code = (ROOT / "patches/submodules/AorusGramUI/Sources/Features/AI/AorusAIControllers.swift").read_text()
        methods = "\n".join(block(code, "private func " + name + "(") for name in (
            "toggleDictation", "finishDictationAndSend", "dictationDraft", "cancelDictation",
        ))
        fixture = Path(__file__).with_name("Dictation.fixture").read_text()
        self.run_swift(fixture.replace("// INSERT METHODS", methods))

    @staticmethod
    def run_swift(source):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "main.swift"
            path.write_text(source)
            binary = Path(temp) / "probe"
            subprocess.run(["swiftc", "-warnings-as-errors", str(path), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
