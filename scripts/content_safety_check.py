"""Verify the installed profile, sticker, and navigation changes before the Bazel build."""

import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from aorus_content_safety import patch_content_safety


_SWIFT_CHECKS = r'''
func expect(_ condition: @autoclosure () -> Bool, _ message: String) {
    precondition(condition(), message)
}

for name in ["Alice Martin", "Анна Мария", "أحمد", "山田 太郎", "ผู้ใช้", "می‌روم", "José", "Jose\u{301}", "👩🏽‍💻", "🏳️‍🌈"] {
    expect(aorusProfileDisplayText(name) == name, "preserve ordinary text: \(name)")
}
expect(aorusProfileDisplayText("  ") == "", "empty profile title uses Telegram's fallback")
expect(aorusProfileDisplayText("Anna\nMaria") == "Anna Maria", "names stay on one line")
let biography = "First line\nSecond line https://example.com"
expect(aorusProfileDisplayText(biography, multiline: true) == biography, "biography line breaks and URL")
expect(aorusProfileDisplayText("first\u{200b}second", multiline: true) == "first second", "discarded controls must not merge link tokens")
expect(aorusProfileDisplayText(String(repeating: "A", count: 520)).utf16.count == 512, "bound profile title output")
expect(aorusProfileDisplayText(String(repeating: "👩🏽‍💻", count: 80)).hasSuffix("👩🏽‍💻"), "truncate at a character boundary")
expect(aorusStickerYUVAByteCount(width: 512, height: 512) == 655360, "all three planes must fit")
expect(aorusStickerYUVAByteCount(width: 15, height: 12) == 456, "each odd-width row rounds its alpha plane up")
expect(aorusStickerYUVAByteCount(width: 0, height: 12) == nil, "empty frames are rejected")

let normal = headerLayout(titleWidths: [70, 110], availableLength: 292)
expect(normal.size == CGSize(width: 292, height: 40), "original navigation title dimensions")
expect(normal.itemFrames.map(\.width) == [122, 162], "preserve each tab's original width")
expect(normal.itemFrames.map(\.height) == [32, 32], "keep the glass inset inside the 40pt title")
let narrow = headerLayout(titleWidths: [70, 110], availableLength: 150)
expect(narrow.size == CGSize(width: 150, height: 40), "fit the available navigation space")
expect(narrow.itemFrames[0].maxX == narrow.itemFrames[1].minX, "the native drag areas share a boundary")
print("Profile text, sticker frame geometry and the compact navigation tab layout passed")
'''


_GZIP_CHECKS = r'''
#import "GZip.h"

int main(void) {
    @autoreleasepool {
        NSMutableData *text = [NSMutableData data];
        NSData *row = [@"Plugin notes — Проверка профиля\n" dataUsingEncoding:NSUTF8StringEncoding];
        for (int i = 0; i < 700; i++) {
            [text appendData:row];
        }
        NSData *gzip = TGGZipData(text, -1.0);
        assert(gzip != nil && gzip.length < text.length);
        assert([TGGUnzipData(gzip, (uint)text.length) isEqualToData:text]);
        assert([TGGUnzipData(gzip, 0) isEqualToData:text]);
        assert(TGGUnzipData(gzip, (uint)text.length - 1) == nil);
        NSData *incomplete = [gzip subdataWithRange:NSMakeRange(0, gzip.length - 1)];
        assert(TGGUnzipData(incomplete, (uint)text.length) == nil);
        assert(TGGUnzipData(text, (uint)text.length) == nil);
    }
}
'''


def _checked(command: list[str]) -> None:
    subprocess.run(command, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("telegram", type=Path)
    parser.add_argument("--swiftc", default="swiftc")
    parser.add_argument("--native-gzip", action="store_true")
    args = parser.parse_args()
    root = args.telegram
    sources = root / "submodules"
    header = sources / "TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    sticker = sources / "AnimatedStickerNode/Sources/AnimatedStickerFrameSource.swift"
    tabbar = sources / "TelegramUI/Components/TabBarComponent/Sources/TabBarComponent.swift"
    plugin_controller = Path(__file__).resolve().parents[1] / "patches/submodules/AorusGramUI/Sources/Features/Plugins/AorusPluginControllers.swift"
    chat_search = sources / "ChatListUI/Sources/ChatListSearchListPaneNode.swift"
    contacts_search = sources / "ContactListUI/Sources/ContactsSearchContainerNode.swift"

    before = header.read_text()
    if "End AORUS_CONTENT_SAFETY profile display text." not in before:
        raise SystemExit("Content safety was not installed before preflight")
    patch_content_safety(root)
    if header.read_text() != before:
        raise SystemExit("Replaying the content safety patch changed the profile")
    ajpeg = (sources / "StickerResources/Sources/StickerResources.swift").read_text()
    if ajpeg.count("if let maskedImage = aorusMaskedAJpeg(") != 5 or "masking(mask!)!" in ajpeg:
        raise SystemExit("Every sticker mask consumer must handle decoding failure")
    bridge = (sources / "FFMpegBinding/Sources/FFMpegAVFormatContext.m").read_text()
    (format_library,) = sorted(sources.glob("ffmpeg/Sources/FFMpeg/ffmpeg-*/libavformat"))
    probe = (format_library / "demux.c").read_text()
    if ("avformat_find_stream_info_with_max_video_pixels(_impl, maximumVideoPixels)" not in bridge
            or "_impl->max_streams = MIN(_impl->max_streams, 16)" not in bridge
            or probe.count("avctx->max_pixels = FFMIN(avctx->max_pixels, maximum_video_pixels);") != 3):
        raise SystemExit("FFmpeg must limit probing before opening codecs for both known and newly discovered streams")
    if "navigationItem.titleView = modeSwitch" not in plugin_controller.read_text():
        raise SystemExit("The plugin switcher must live in the navigation title")
    tlottie = (sources / "tlottie/TLottieAnimation.mm").read_text()
    if "frameRate > 360.0f" not in tlottie:
        raise SystemExit("TLottieAnimation must allow Telegram's 360 fps animations (BinRed.json)")
    for search in (chat_search, contacts_search):
        source = search.read_text()
        for token in ("aorusRevealsPeerResults", "cached.query == query", ".AnimateInsertion", "UIAccessibility.isReduceMotionEnabled"):
            if token not in source:
                raise SystemExit(f"Missing search transition contract in {search.name}: {token}")

    profile_helper = before.split("// AORUS_CONTENT_SAFETY: bound shaping work", 1)[1]
    profile_helper = profile_helper[profile_helper.index("\n"):].split("// End AORUS_CONTENT_SAFETY", 1)[0]
    sticker_helper = "func aorusStickerYUVAByteCount" + sticker.read_text().split("func aorusStickerYUVAByteCount", 1)[1]
    tab_source = tabbar.read_text()
    start = tab_source.index("                let widths = titleWidths.map { $0 + 52.0 }")
    end = tab_source.index("            } else if isSystemLayout {", start)
    geometry = tab_source[start:end].replace("itemsLayout = TabBarItemsLayout", "return TabBarItemsLayout")
    with TemporaryDirectory(prefix="aorus-content-safety-") as workdir:
        work = Path(workdir)
        swift = work / "main.swift"
        swift.write_text("""import Foundation
#if canImport(CoreGraphics)
import CoreGraphics
#endif
""" + profile_helper + sticker_helper + """
struct TabBarItemsLayout {
    var size: CGSize
    var itemFrames: [CGRect]
}
func headerLayout(titleWidths: [CGFloat], availableLength: CGFloat) -> TabBarItemsLayout {
    let innerInset: CGFloat = 4
    let barHeight: CGFloat = 40
""" + geometry + "}\n" + _SWIFT_CHECKS)
        _checked([args.swiftc, "-module-cache-path", str(work / "modules"), str(swift), "-o", str(work / "content-safety")])
        _checked([str(work / "content-safety")])
        if args.native_gzip:
            gzip = sources / "GZip/Sources"
            fixture = work / "gzip-check.m"
            fixture.write_text("#include <assert.h>\n" + _GZIP_CHECKS)
            _checked([
                shutil.which("clang") or "clang", "-fobjc-arc", "-I", str(gzip),
                str(fixture), str(gzip / "GZip.m"), "-framework", "Foundation", "-lz",
                "-o", str(work / "gzip-check"),
            ])
            _checked([str(work / "gzip-check")])
            print("Shared gzip round-trip and exact decompression limits passed")


if __name__ == "__main__":
    main()
