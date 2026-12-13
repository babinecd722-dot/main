"""Compile the production Swift paths with deterministic media and UIKit substitutes."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from classic_sheets_check import block


def run_swift(source):
    with tempfile.TemporaryDirectory() as work:
        unit = Path(work) / "main.swift"
        unit.write_text(source)
        subprocess.run(["swift", "-module-cache-path", work + "/cache", unit], check=True)


class FeedAndBackupTests(unittest.TestCase):
    def test_backup_rows(self):
        picker = (ROOT / "patches/submodules/AuthorizationUI/Sources/AorusLoginBackupPicker.swift").read_text()
        parts = [block(picker, marker) for marker in (
            "struct AccountMeta:", "struct KeychainBackupMeta:", "struct PickerAccount {",
            "static func resolveAccounts(",
        )]
        run_swift("""
import Foundation
struct UIImage { init?(data: Data) {} }
func aorusL(_ ru: String, _ en: String) -> String { en }
enum Picker {
""" + "\n".join(parts) + """
    static func test() {
        var meta = KeychainBackupMeta(chunkCount: 1, sizeBytes: 1, date: 0, accountCount: 3,
            accountIds: ["a", "a", "b"], accounts: [
                AccountMeta(id: "a", name: "old"), AccountMeta(id: "a", name: "new")
            ])
        let rows = resolveAccounts(meta: meta, isRu: false)
        precondition(rows.map { $0.id } == ["a", "b"])
        precondition(rows.map { $0.name } == ["new", "Account 2"])
        meta.accounts = nil
        precondition(resolveAccounts(meta: meta, isRu: false).first?.name == "Account 1")
    }
}
Picker.test()
""")

    def test_feed_window(self):
        wall = (ROOT / "patches/submodules/TelegramUI/Sources/AorusWall.swift").read_text()
        merge = wall[wall.index("            var merged = preserveCurrent"):wall.index(
            "            let removed =", wall.index("            var merged = preserveCurrent"))]
        methods = [block(wall, marker) for marker in (
            "private func preloadInitialVideoThumbnails(", "private func remainingBelow(",
        )]
        fixture = (ROOT / "scripts/tests/WallWindow.fixture").read_text()
        run_swift(fixture.replace("// MERGE", merge).replace("// METHODS", "\n".join(methods)))


if __name__ == "__main__":
    unittest.main()
