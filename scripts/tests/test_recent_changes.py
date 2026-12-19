"""Regression probes for deferred chat activation and dictation completion."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from aorus_branding import patch_block_ads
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

    def test_dictation(self):
        code = (ROOT / "patches/submodules/AorusGramUI/Sources/Features/AI/AorusAIControllers.swift").read_text()
        methods = "\n".join(block(code, "private func " + name + "(") for name in (
            "toggleDictation", "finishDictationAndSend", "dictationDraft", "cancelDictation",
        ))
        fixture = Path(__file__).with_name("Dictation.fixture").read_text()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "main.swift"
            path.write_text(fixture.replace("// INSERT METHODS", methods))
            binary = Path(temp) / "dictation"
            subprocess.run(["swiftc", "-warnings-as-errors", str(path), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
