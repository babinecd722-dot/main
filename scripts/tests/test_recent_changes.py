"""Regression probes for chat, media, settings transfers and interface lifecycle."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from aorus_branding import _AORUS_PROXY_SNIPPET, patch_block_ads, patch_local_wallet_owner
from compiler_warnings_report import report
from telegram13_list_check import block


class RecentChangeTests(unittest.TestCase):
    def test_build_diagnostic_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "build.log"
            log.write_text("""CMake Warning (dev) at ConfigureChecks.cmake:37 (INCLUDE):
This warning is for project developers.
CMake Deprecation Warning at CMakeLists.txt:1 (cmake_minimum_required):
rm: conftest.dSYM: is a directory
warning: linker stderr: clang: overriding deployment target
warning: 1 warning emitted
Proofs/World.lean:42:8: warning: unused variable
models.fbs:4:1: warning: invalid field name
AorusTest.swift:12:3: warning: unused constant
""")
            result = report(log, None)
        self.assertIn("1 unique; in AorusGram's code: 1", result)
        for entry in ("2  CMake", "1  Configure cleanup", "1  Build tools", "1  Lean", "1  FlatBuffers"):
            self.assertIn(entry, [line.strip() for line in result.splitlines()])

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

    def test_atunnel_destinations(self):
        source = (ROOT / "patches/submodules/AorusGramUI/Sources/ATunnelStatusViewController.swift").read_text()
        manager = (ROOT / "AorusGram/Sources/Features/Network/AorusProxyManager.swift").read_text()
        self.assertNotIn("switch endpoint.priority", block(manager, "private func endpointLabel("))
        self.assertIn("ATunnelDestination(active).name", source)
        self.assertIn("ATunnelDestination(available).name", source)
        self.assertIn("FlagView(regionCode: destination.code, palette: palette)", source)
        self.assertNotIn("UnicodeScalar(127397", source)
        self.run_swift("""import Foundation
enum AorusLang { static let current = AorusLangStub() }
struct AorusLangStub { let localeIdentifier = "ru_RU" }
func aorusL(_ ru: String, _ en: String) -> String { ru }
""" + block(source, "private struct ATunnelServerEntry:") + "\n" + block(source, "private struct ATunnelDestination {") + """
private func server(_ country: String?, _ id: String?, _ region: String = "", _ bridge: Bool = false) -> ATunnelServerEntry {
    ATunnelServerEntry(region: region, available: true, active: true, latencyMs: nil, jitterMs: nil,
        lossCount: nil, id: id, country: country, routeType: bridge ? "bridge" : "direct",
        via: bridge ? "moscow" : nil, measuredAt: nil)
}
for value in ["Fr", " FR ", "fr_direct", "FRA", "France", "Франция"] {
    let france = ATunnelDestination(server(value, "de_direct", "DE"))
    precondition(france.name == "Франция" && france.code == "FR", value)
}
precondition(ATunnelDestination(server(nil, "fr_direct", "DE")).name == "Франция")
precondition(ATunnelDestination(server("", nil, "fr_direct")).name == "Франция")
precondition(ATunnelDestination(server(nil, "fi_via_moscow", "RU", true)).name == "Финляндия через Москву")
precondition(ATunnelDestination(server("de", nil), locale: Locale(identifier: "de")).name == "Deutschland")
precondition(ATunnelDestination(server(nil, nil, "Frankfurt")).code == "DE")
precondition(ATunnelDestination(server(nil, nil, "Australia")).code == "AU")
precondition(ATunnelDestination(server("uk", nil)).code == "GB")
precondition(ATunnelDestination(server("?", "xx_direct", "Node 4")).code == nil)
precondition(ATunnelDestination(server("ZZ", nil, "Node 4")).code == nil)
precondition(ATunnelDestination(server("XA", nil, "Node 4")).code == nil)
precondition(ATunnelDestination(server(nil, nil, "Node 4")).name == "Node 4")
precondition(ATunnelDestination.regions.count >= 245)
for code in ATunnelDestination.regions {
    let fromID = ATunnelDestination(server(nil, code.lowercased() + "_direct"))
    let fromCountry = ATunnelDestination(server(code, nil))
    precondition(fromID.code == code && fromID.code == fromCountry.code, code)
    precondition(fromID.name == fromCountry.name && !fromID.name.isEmpty, code)
}
""")

    def test_atunnel_flag_recipes(self):
        source = (ROOT / "patches/submodules/AorusGramUI/Sources/ATunnelStatusViewController.swift").read_text()
        self.run_swift("""import Foundation
private enum Flags {
""" + block(source, "private enum Recipe {") + "\n" + block(source, "private static func recipe(for code:") + """
    static func check() {
        guard case .vStripes([0x002494, 0xFFFFFF, 0xED2938], _)? = recipe(for: "FR"),
              case .jamaica? = recipe(for: "JM"),
              case .caribbean(0x002A8F, 0xCF142B)? = recipe(for: "CU"),
              case .caribbean(0xED0000, 0x0050F0)? = recipe(for: "PR"),
              case .syria? = recipe(for: "SY"),
              case .serrated(_, 9)? = recipe(for: "QA"),
              case .serrated(_, 5)? = recipe(for: "BH"),
              recipe(for: "ZZ") == nil else { fatalError("wrong flag") }
    }
}
Flags.check()
""")

    def test_local_wallet_editor(self):
        editor = (ROOT / "patches/submodules/AorusGramUI/Sources/AorusFakeGiftManageController.swift").read_text()
        store = Path("telegram-ios/submodules/TelegramCore/Sources/AorusFakeGiftsStore.swift")
        if not store.exists():
            self.skipTest("requires prepared Telegram sources")
        view = Path("telegram-ios/submodules/TelegramUI/Components/Gifts/GiftViewScreen/Sources/GiftViewScreen.swift").read_text()
        self.assertEqual(patch_local_wallet_owner(view), view)
        self.assertEqual(view.count('id: "address_owner"'), 1)
        self.assertNotIn("exported =", block(view, "func aorusAppendWalletOwner("))
        self.assertIn("state?.copyAddress(address)", block(view, "func aorusAppendWalletOwner("))
        entries = block(editor, "private enum ManageEntry:").split("    func item(")[0] + "}"
        self.run_swift("""import Foundation
final class PresentationTheme {}
typealias ItemListSectionId = Int32
protocol ItemListNodeEntry: Comparable {}
func aorusL(_ ru: String, _ en: String) -> String { en }
enum AorusStoredGift {
""" + block(store.read_text(), "public static func normalizedWalletOwner(") + """
}
""" + "\n".join([block(editor, "private enum ManageSection:"), block(editor, "private struct ManageState:"),
                 entries, block(editor, "private func manageEntries(")]) + """
private let theme = PresentationTheme()
private var state = ManageState(senderPeerId: 0, senderName: "", date: 1, wallet: nil, comment: "", showInProfile: true,
                                displayingDateSelection: false, displayingTimeSelection: false)
for value: String? in [nil, "", "one.ton", "bad", nil] {
    state.wallet = value
    let rows = manageEntries(state: state, theme: theme)
    let ids = rows.map { $0.stableId }
    precondition(ids == ids.sorted() && Set(ids).count == rows.count)
    precondition(ids.firstIndex(of: 11)! < ids.firstIndex(of: 12)! && ids.firstIndex(of: 12)! < ids.firstIndex(of: 20)!)
    precondition(ids.contains(13) == (value != nil) && ids.contains(14) == (value == "bad"))
    precondition(rows == manageEntries(state: state, theme: theme))
}
""")

    def test_ornament_sheet_rotation(self):
        ai = ROOT / "patches/submodules/AorusGramUI/Sources/Features/AI"
        winter = (ai / "AorusAIWinter.swift").read_text()
        self.assertIn("AorusAILandscapeSheet.present(sheet, from: self)", (ai / "AorusAIControllers.swift").read_text())
        self.assertIn("AorusAIToyLayout.sheet(in: bounds", (ai / "AorusAIWorkTrailSheet.swift").read_text())
        self.assertIn("closeButton.addTarget(self, action: #selector(closeSheet)", winter)
        self.assertIn("override func accessibilityPerformEscape()", winter)
        self.run_swift("""import Foundation
#if canImport(CoreGraphics)
import CoreGraphics
#endif
""" + block(winter, "enum AorusAIToyLayout") + """
let cases: [(CGFloat, CGFloat, CGFloat, CGFloat)] = [
    (568, 320, 0, 0), (844, 390, 47, 21), (932, 430, 59, 21), (1024, 768, 0, 20)
]
for (w, h, inset, bottom) in cases {
    for expanded in [false, true] {
        for landscape in [false, true, false] {
            let size = CGSize(width: landscape ? w : h, height: landscape ? h : w)
            let bounds = CGRect(origin: CGPoint(x: 2, y: 3), size: size)
            let frame = AorusAIToyLayout.sheet(in: bounds, topInset: 44, expanded: expanded)
            let expectedHeight: CGFloat = landscape || !expanded ? floor(size.height / 2) : size.height - 52
            precondition(frame.minX == bounds.minX && frame.width == size.width)
            precondition(frame.maxY == bounds.maxY && frame.height == expectedHeight)
            for lift in [CGFloat(35), 1000] {
                let pulled = AorusAIToyLayout.sheet(in: bounds, topInset: 44, expanded: expanded, lift: lift)
                precondition(pulled.maxY == frame.maxY && pulled.minY >= bounds.minY + 52)
                precondition(landscape || expanded ? pulled == frame : pulled.height > frame.height)
            }
            let width = frame.width - 30 - (landscape ? 2 * inset : 0)
            let height = frame.height - bottom - (landscape ? 62 : 82)
            let side = AorusAIToyLayout.side(width: width, height: height, landscape: landscape)
            let columns = floor((width + 5) / (side + 5))
            precondition(side >= 56 && side <= height && columns >= 3)
            precondition(width - (columns * (side + 5) - 5) < columns)
        }
    }
}
""")

    def test_companion_winter(self):
        ai = ROOT / "patches/submodules/AorusGramUI/Sources/Features/AI"
        winter = (ai / "AorusAIWinter.swift").read_text()
        controllers = (ai / "AorusAIControllers.swift").read_text()
        self.assertEqual(controllers.count("private let flurry = AorusAIFlurry()"), 2)
        self.assertEqual(controllers.count("self.displayNode.view.addSubview(flurry)"), 2)
        self.assertNotIn("UIWindow(", winter)
        self.assertNotIn("CADisplayLink", winter)
        self.assertIn("UIApplication.willResignActiveNotification", winter)
        self.assertIn("UIAccessibility.isReduceMotionEnabled", winter)
        chat = controllers.split("private final class AorusAIChatController:", 1)[1]
        home = controllers.split("private final class AorusAIConversationListController:", 1)[1].split("private final class AorusAIChatController:", 1)[0]
        self.assertNotIn("tableView.tableHeaderView = listHeader", home)
        self.assertIn("tableView.bounces = false", home)
        self.assertNotIn("flurry.visible = false", block(home, "private func chooseOrnaments()"))
        for view in ("tableView", "listHeader", "searchField"):
            self.assertLess(home.index(f"addSubview({view})"), home.index("addSubview(flurry)"))
        self.assertLess(home.index("addSubview(flurry)"), home.index("addSubview(garland)"))
        for controller in (home, chat):
            self.assertIn("flurry.visible = true", block(controller, "override func viewWillAppear("))
            self.assertIn("flurry.visible = false", block(controller, "override func viewWillDisappear("))
        renderer = (ROOT / "AorusGram/Sources/Features/UI/AorusPluginEffects.swift").read_text()
        snow = block(renderer, "public func makeCompanionSnow(")
        self.assertIn("prewarm: true", snow)
        self.assertNotIn("asyncAfter", snow)
        self.assertIn("if !prewarm", block(renderer, "private func stream("))
        self.run_swift("""import Foundation
enum Settings {
""" + block(winter, "static func enabled(") + "\n" + block(winter, "static func setEnabled(") + """
}
precondition(Settings.enabled(421))
Settings.setEnabled(false, account: 421)
precondition(!Settings.enabled(421) && Settings.enabled(422))
Settings.setEnabled(true, account: 421)
precondition(Settings.enabled(421))
UserDefaults.standard.removeObject(forKey: "ai.winter.enabled.421")
""")
        self.assertNotIn("garland", chat)
        self.assertLess(chat.index("addSubview(flurry)"), chat.index("addSubview(tableView)"))
        self.assertIn("height: max(0, composerFrame.minY - top)", chat)
        self.assertIn("flurry.enabled = AorusAIWinter.enabled(accountId)", block(chat, "override func viewWillAppear("))
        self.assertIn("!enabled || isHidden", block(winter, "func updateMotion("))
        self.assertIn("chatMessageAnimatedSticker(", winter)
        self.assertIn("AorusFakeGiftsStore.ownProfileGifts()", winter)
        self.assertIn("gifts?.loadMore()", winter)
        self.assertNotIn("AnimatedStickerNode(", winter)
        self.run_swift("""import Foundation
#if canImport(CoreGraphics)
import CoreGraphics
#endif
struct TelegramMediaFile: Codable { let id: Int }
struct Peer { let value: Int64; func toInt64() -> Int64 { value } }
struct Message { let peerId: Peer; let namespace: Int32; let id: Int32 }
enum Ref { case message(Message), peer(Peer, Int64), slug(String) }
enum Attribute { case model(String, TelegramMediaFile, Int, Bool), backdrop }
struct Generic { let id: Int64; let file: TelegramMediaFile; let title: String? }
struct Unique { let id: Int64; let title: String; let number: Int32; let attributes: [Attribute] }
enum StarGift { case generic(Generic), unique(Unique) }
typealias Gift = StarGift
enum ProfileGiftsContext { enum State { struct StarGift { let gift: Gift; let reference: Ref?; let date: Int32 } } }
func aorusAILocalized(_ a: String, _ b: String) -> String { a }
""" + block(winter, "struct AorusAIOrnament:") + "\n" + block(winter, "struct AorusAIWinterSelection {") + """
""" + block(winter, "enum AorusAIThreadAnchors {") + """
let n = AorusAIThreadAnchors.resolution
var pixels = [UInt8](repeating: 0, count: n * n * 4)
func points() -> [CGPoint] { pixels.withUnsafeBytes { AorusAIThreadAnchors.points(rgba: $0) } }
precondition(points().isEmpty)
for x in 9..<39 {
    for y in (x < 24 ? 7 : 13)..<n { pixels[(y * n + x) * 4 + 3] = 255 }
}
pixels[20 * 4 + 3] = 32
let anchors = points()
precondition(anchors.count == 2 && anchors[0].x < 0.5 && anchors[1].x > 0.5)
precondition(anchors[0].y == 7.5 / CGFloat(n) && anchors[1].y == 13.5 / CGFloat(n))
let toys = AorusAIOrnament.originals
precondition(toys.count == 12 && Set(toys.map { $0.id }).count == 12)
let old = AorusAIOrnament(id: "Snowman", file: nil, title: "Snowman")
let saved = [toys[7], old, toys[1]].compactMap { $0.restoredOriginal(in: toys) }
precondition(saved.map { $0.id } == ["Heart", "Year2027", "Fir"] && saved[1].title == "2027")
precondition(!toys.contains { $0.id == "Snowman" })
var choice = AorusAIWinterSelection([toys[0]] + toys)
precondition(choice.items.map { $0.id } == toys.prefix(4).map { $0.id })
let file = TelegramMediaFile(id: 42)
let unique = Unique(id: 23, title: "Star", number: 7, attributes: [.backdrop, .model("", file, 0, false)])
let real = AorusAIOrnament.received(.init(gift: .unique(unique), reference: .slug("ab"), date: 1))!
let local = AorusAIOrnament.gift(.generic(Generic(id: 1, file: file, title: nil)), id: "local:2")!
precondition(real.file?.id == 42 && local.file?.id == 42)
choice.toggle(real)
precondition(!choice.contains(toys[0]) && choice.items.count == 4)
choice.toggle(local)
precondition(choice.contains(real) && choice.contains(local))
choice.toggle(real)
precondition(choice.items.count == 3 && !choice.contains(real))
for item in choice.items { choice.toggle(item) }
precondition(choice.items.isEmpty)
for item in toys + toys + [real, local] {
    choice.toggle(item)
    precondition(choice.items.count <= 4 && Set(choice.items.map { $0.id }).count == choice.items.count)
}
let data = try JSONEncoder().encode(choice.items)
let decoded = try JSONDecoder().decode([AorusAIOrnament].self, from: data)
precondition(decoded.map { $0.id } == choice.items.map { $0.id })
""")

    @unittest.skipUnless(sys.platform == "darwin", "requires Apple Core Graphics")
    def test_ornament_bitmap(self):
        winter = (ROOT / "patches/submodules/AorusGramUI/Sources/Features/AI/AorusAIWinter.swift").read_text()
        assets = sorted((ROOT / "patches/assets/winter").glob("*@3x.png"))
        self.assertEqual(len(assets), 12)
        self.run_swift("""import Foundation
import CoreGraphics
import ImageIO
""" + block(winter, "enum AorusAIThreadAnchors {") + "\n" + block(winter, "extension AorusAIThreadAnchors {") + """
precondition(AorusAIThreadAnchors.points(in: nil).isEmpty)
let files = """ + json.dumps([str(asset) for asset in assets], ensure_ascii=False) + """
for file in files {
    let url = URL(fileURLWithPath: file) as CFURL
    let source = CGImageSourceCreateWithURL(url, nil)!
    let image = CGImageSourceCreateImageAtIndex(source, 0, nil)!
    let anchors = AorusAIThreadAnchors.points(in: image)
    precondition(anchors.count == 2 && anchors[0].x < anchors[1].x, file)
    precondition(anchors.allSatisfy { $0.y > 0 && $0.y < 0.5 }, file)
}
""")

    def test_pendant_pivot(self):
        winter = (ROOT / "patches/submodules/AorusGramUI/Sources/Features/AI/AorusAIWinter.swift").read_text()
        pendant = block(winter, "private final class AorusAIPendant:")
        sizes = "\n".join(line for line in pendant.splitlines() if "private static let" in line)
        self.run_swift("""import Foundation
#if canImport(CoreGraphics)
import CoreGraphics
#endif
final class Layer {
    var anchorPoint = CGPoint.zero
    var position = CGPoint.zero
}
final class Pendant {
    let layer = Layer()
    var bounds = CGRect.zero
""" + sizes + "\n" + block(pendant, "func place(at pivot:") + """
    func check(_ side: CGFloat) {
        let pivot = CGPoint(x: 25, y: 12)
        place(at: pivot, side: side)
        let top = layer.position.y - layer.anchorPoint.y * bounds.height
        precondition(layer.position == pivot && layer.anchorPoint.x == 0.5)
        precondition(abs(top + Self.headroom - pivot.y) < 0.0001)
        precondition(Self.headroom >= 2 && abs(top + bounds.height - pivot.y - side - 6) < 0.0001)
    }
}
let holder = Pendant()
for side: CGFloat in [0, 16, 31.5, 39, 22] { holder.check(side) }
""")

    def test_player_profile_and_winter_assets(self):
        tg = Path("telegram-ios/submodules/TelegramUI")
        if not tg.is_dir():
            self.skipTest("requires prepared Telegram sources")
        player = (tg / "Sources/OverlayAudioPlayerControllerNode.swift").read_text()
        header = (tg / "Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift").read_text()
        self.assertIn("self.aorusBlendBanner(size: bannerFrame.size", header)
        self.assertIn("1.0 - innerBackgroundTransitionFraction : backgroundBannerAlpha", header)
        self.assertIn("self.backgroundBannerView.layer, alpha: aorusBannerOpacity", header)
        self.assertIn("self.buttonsContainerNode, alpha: backgroundBannerAlpha", header)
        self.assertIn("let aorusHasPhotoTopFade = aorusOverlayPalette", header)
        self.assertIn("alpha: aorusHasPhotoTopFade ? 0.0 : 0.75", header)
        self.assertIn("self.aorusUpdateTopEdgeFade(peer: peer, size: edgeEffectFrame.size", header)
        self.assertIn("self.contentNode.view.subviews.first !== view", player)
        self.assertIn("UIBlurEffect(style: .systemUltraThinMaterialDark)", player)
        self.run_swift("""import Foundation
#if canImport(CoreGraphics)
import CoreGraphics
#endif
""" + block(player, "func aorusPlayerTop(") + """
for height: CGFloat in [320, 390, 844, 1024] {
    let controls = height - 230
    for offset: CGFloat in [-7, 0, 24, 54, 172, 780, .infinity, .nan] {
        let y = aorusPlayerTop(inset: 24, playlist: offset, controls: controls)
        precondition(y >= 24 && y <= controls && y.isFinite)
        if offset >= 24 && offset <= controls { precondition(y == offset) }
    }
}
""")
        originals = ROOT / "patches/assets/winter"
        images = list(originals.glob("*@3x.png"))
        self.assertEqual(len(images), 12)
        self.assertIn(originals / "Year2027@3x.png", images)
        self.assertNotIn(originals / "Snowman@3x.png", images)
        for png in images:
            asset = "AorusWinter" + png.name.split("@")[0]
            installed = tg / "Images.xcassets/Components" / (asset + ".imageset") / (asset + "@3x.png")
            self.assertEqual(installed.read_bytes(), png.read_bytes())
            self.assertEqual(png.read_bytes()[25], 6, "expected RGBA artwork")

    def test_tab_account_avatar(self):
        modules = Path("telegram-ios/submodules")
        if not modules.is_dir():
            self.skipTest("requires the prepared tab bar")
        components = modules / "TelegramUI/Components"
        for rel, item in (("PeerInfoScreen/Sources/PeerInfoScreen.swift", "strongSelf"),
                          ("ProfileScreen/Sources/Settings/SettingsScreen.swift", "self")):
            source = (components / "PeerInfo" / rel).read_text()
            prefix = item + ".tabBarItem."
            # Image setters notify the bar immediately, the two mode setters do not.
            for mode in ("animationName", "ringSelection"):
                for image in ("image", "selectedImage"):
                    self.assertLess(source.index(prefix + mode + " = "), source.index(prefix + image + " = "))
        classic = (modules / "TabBarUI/Sources/TabBarNode.swift").read_text()
        self.assertIn("node.aorusGlyphInk = item.item.ringSelection ? nil :", classic)
        for line in classic.splitlines():
            if "aorusTabBarImage(" in line:
                self.assertIn("isAvatar: item.item.ringSelection", line)
        bar = (components / "TabBarComponent/Sources/TabBarComponent.swift").read_text()
        identity = (modules / "Display/Source/AorusTabBarIdentity.swift").read_text()
        selection = bar[bar.index("let aorusRawIcon ="):bar.index("let aorusScaledImageSize:")]
        self.assertIn("tintColor: iconImage?.renderingMode == .alwaysTemplate ? iconTintColor : nil", bar)
        self.assertIn("let selectedAvatar = tabBarItem.ringSelection && component.isSelected", bar)
        self.run_swift("""
final class UIImage {
    enum Mode { case alwaysOriginal, alwaysTemplate }
    let renderingMode: Mode
    init(_ mode: Mode = .alwaysOriginal) { self.renderingMode = mode }
    func withRenderingMode(_ mode: Mode) -> UIImage { UIImage(mode) }
}
struct Item {
    var image: UIImage?
    var selectedImage: UIImage?
    var ringSelection: Bool
    var aorusTabIdentifier: String
}
struct Component { let isSelected: Bool }
""" + block(identity, "public func aorusTabBarImage(").replace("public func", "func") + """
func icon(_ tabBarItem: Item, _ component: Component, _ aorusV2BlurBar: Bool, _ aorusHasCustomInk: Bool, _ aorusStillImage: UIImage? = nil) -> UIImage? {
""" + selection + """
    return iconImage
}
let photo = UIImage(), initials = UIImage(), gear = UIImage()
for v2 in [false, true] {
    for tinted in [false, true] {
        for selected in [false, true] {
            let state = Component(isSelected: selected)
            var tab = Item(image: photo, selectedImage: initials, ringSelection: true, aorusTabIdentifier: "settings")
            precondition(icon(tab, state, v2, tinted) === (selected ? initials : photo))
            tab.selectedImage = nil
            precondition(icon(tab, state, v2, tinted) === photo)
            tab.image = nil
            precondition(icon(tab, state, v2, tinted) == nil)
            tab = Item(image: gear, selectedImage: gear, ringSelection: false, aorusTabIdentifier: "settings")
            let mode: UIImage.Mode = (v2 || tinted) ? .alwaysTemplate : .alwaysOriginal
            precondition(icon(tab, state, v2, tinted)?.renderingMode == mode)
            tab.aorusTabIdentifier = "wall"
            precondition(icon(tab, state, v2, tinted)?.renderingMode == mode)
            tab.aorusTabIdentifier = "plugin:test"
            precondition(icon(tab, state, v2, tinted, gear)?.renderingMode == mode)
        }
    }
}
""")

    def test_v2_tab_bar_fade(self):
        source = Path("telegram-ios/submodules/TabBarUI/Sources/TabBarContollerNode.swift")
        if not source.is_file():
            self.skipTest("requires the prepared tab bar")
        text = source.read_text()
        self.assertNotIn("aorusV2BlurSeparatorView", text)
        helper = block(text, "private func aorusUpdateV2BlurBackdrop(")
        for marker in ("effect.mask = mask", "let blurRadius: CGFloat = 5.0", "customBlurRadius: blurRadius", "CATransaction.setDisableActions(true)",
                       "UIAccessibility.isReduceTransparencyEnabled", "backdrop.isUserInteractionEnabled = false"):
            self.assertIn(marker, helper)
        method = block(text, "func aorusBackdropFrame(")
        self.run_swift("""import Foundation
#if canImport(CoreGraphics)
import CoreGraphics
#endif
""" + method + """
let layouts: [(CGFloat, CGFloat, CGFloat, CGFloat)] = [
    (390, 844, 28, 0), (844, 390, 4, 0), (1024, 1366, 8, 320), (375, 667, 0, 0)
]
for (width, height, padding, keyboard) in layouts {
    let size = CGSize(width: width, height: height)
    let barY = height - keyboard - padding - 46
    let bar = CGRect(x: 6, y: barY, width: width - 12, height: 46)
    for reduced in [false, true] {
        let frame = aorusBackdropFrame(containerSize: size, bar: bar, bottomPadding: padding, preview: false, reduced: reduced, blurRadius: 5)
        precondition(frame.minX == 0 && frame.width == size.width)
        precondition(frame.minY == bar.minY - (reduced ? 0 : 22))
        let margin: CGFloat = keyboard == 0 && !reduced ? 15 : 0
        precondition(frame.maxY == size.height - keyboard + margin)
        if margin > 0 {
            for scale: CGFloat in [2, 3] {
                let lastRow = height - 0.5 / scale
                precondition(lastRow - frame.minY >= 80 * 0.76 && frame.maxY - lastRow >= 15)
            }
        }
    }
    precondition(aorusBackdropFrame(containerSize: size, bar: bar, bottomPadding: 0, preview: true, reduced: false, blurRadius: 5).size == size)
}
""")

    def test_interrupted_navigation(self):
        root = Path("telegram-ios/submodules")
        if not (root / "TabBarUI/Sources/TabBarController.swift").is_file():
            self.skipTest("requires prepared Telegram sources")
        tabs = (root / "TabBarUI/Sources/TabBarController.swift").read_text()
        nav = (root / "Display/Source/Navigation/NavigationContainer.swift").read_text()
        self.assertNotIn("guard let strongSelf = self, let transition = strongSelf.state.transition else {", nav)
        for text, handler in [(tabs, "aorusInterruptTabs"), (nav, "aorusInterruptPop")]:
            self.assertIn("#selector(self." + handler + "(_:))", text)
        self.run_swift("""import Foundation
final class Pan {
    enum State { case began, changed, ended }
    var state = State.began
    var cancellations = 0
    func cancel() { cancellations += 1 }
}
final class Transition {
    var coordinator: Transition { self }
    var completions = 0
    func performCompletion(completion: () -> Void) { completions += 1; completion() }
}
struct Pop { let transition: Transition }
final class Host {
    var state: Host { self }
    var transition: Transition?
    var panRecognizer: Pan? = Pan()
    var interactivePop: Pop?
    var interrupted = 0
    var pendingControllerDisposable: Host { self }
    var pending = true
    var swipe = true
    var oldScreen = true
    func set(_ value: Int?) { pending = value != nil }
    func finishTabSwipeImmediately() { swipe = false }
    func completeTabSelectionTransitions() { oldScreen = false }
    func interactivePopEnded(translation: CGFloat, velocity: CGFloat, isCancelled: Bool) {
        precondition(isCancelled && translation == 0 && velocity == 0 && interactivePop != nil)
        interactivePop = nil
        interrupted += 1
    }
""" + block(nav, "private func aorusInterruptPop(") + "\n" + block(tabs, "private func aorusInterruptTabs(") + """
    func exercise() {
        let note = Notification(name: Notification.Name("inactive"))
        aorusInterruptPop(note)
        precondition(interrupted == 0 && panRecognizer?.cancellations == 0)
        for state in [Pan.State.began, .changed, .ended] {
            panRecognizer?.state = state
            let original = Transition()
            transition = original
            interactivePop = Pop(transition: original)
            for _ in 0..<2 {
                aorusInterruptPop(note)
                aorusInterruptTabs(note)
                precondition(!swipe && !pending && !oldScreen && interactivePop == nil)
            }
            precondition(original.completions == 1)
        }
        precondition(interrupted == 3 && panRecognizer?.cancellations == 2)
        let stale = Transition(), replacement = Transition()
        transition = replacement
        interactivePop = Pop(transition: stale)
        aorusInterruptPop(note)
        precondition(stale.completions == 0 && replacement.completions == 0)
    }
}
Host().exercise()
""")

    def test_interface_switches_preserve_glass_choice(self):
        sources = ROOT / "patches/submodules"
        ui = sources / "AorusGramUI/Sources"
        switches = (ui / "UI/GlassMorphism/AorusInterfaceV2.swift").read_text()
        maximum = (ui / "Features/MaxInterface/AorusMaxInterfaceSwitch.swift").read_text()
        # Exercise the actual writers against a private preferences domain.
        writers = []
        for mode, source, setter in (
            ("AorusInterfaceV2", switches, "setEnabled"),
            ("AorusOldInterface", switches, "setRequested"),
            ("AorusMaxInterface", maximum, "setRequested"),
        ):
            definition = switches if mode == "AorusInterfaceV2" else (sources / f"Display/Source/{mode}.swift").read_text()
            key = next(line for line in definition.splitlines() if "static let key =" in line)
            write = block(source, f"public static func {setter}(")
            write = write.replace("UserDefaults.standard", "testDefaults")
            write = write.replace("CFPreferencesAppSynchronize(kCFPreferencesCurrentApplication)", "")
            notice = 'static let changedNotification = Notification.Name("test")' if mode == "AorusInterfaceV2" else ""
            writers.append(f"enum {mode} {{\n{key}\n{notice}\n{write}\n}}")
        self.run_swift("""import Foundation
enum AorusLicenseAccess { static var isAllowed = true }
let domain = UUID().uuidString
let testDefaults = UserDefaults(suiteName: domain)!
defer { testDefaults.removePersistentDomain(forName: domain) }
""" + "\n".join(writers) + """
let keys = [AorusInterfaceV2.key, AorusOldInterface.key, AorusMaxInterface.key]
let writes = [AorusInterfaceV2.setEnabled, AorusOldInterface.setRequested, AorusMaxInterface.setRequested]
let glass = "aorusgram_feature_glass_ui"
for enabled in [false, true] {
    testDefaults.set(enabled, forKey: glass)
    for from in writes.indices {
        for to in writes.indices {
            writes[from](true)
            writes[to](true)
            precondition(keys.indices.allSatisfy { testDefaults.bool(forKey: keys[$0]) == ($0 == to) })
            writes[to](false)
            precondition(keys.allSatisfy { !testDefaults.bool(forKey: $0) })
            precondition(testDefaults.object(forKey: glass) as? Bool == enabled)
        }
    }
}
""")

    def test_installed_glass_switch(self):
        root = Path("telegram-ios/submodules")
        if not root.is_dir():
            self.skipTest("requires prepared Telegram sources")
        engine = (root / "TelegramUI/Components/GlassBackgroundComponent/Sources/GlassBackgroundComponent.swift").read_text()
        update = block(engine, "private func aorusUpdate(_ request:")
        native = block(engine, "private func aorusTelegramUpdate(")
        self.assertIn('boolPreference("aorusgram_feature_glass_ui", default: true)', native)
        self.assertIn("glassHighlightRecognizer.isEnabled = isInteractive && isVisible", native)
        self.assertIn("if isVisible { legacyView.update(", native)
        self.assertIn("if isVisible && (shadowShape !=", native)
        self.assertIn("if let foregroundView = self.foregroundView, !isVisible", native)
        self.assertIn("applyingGlassPreference", block(update, "if self.aorusUsesNativeAppearance"))
        self.assertIn("AorusGlassStyle.current(dark: request.isDark).applyingGlassPreference", update)
        display = (root / "Display/Source/AorusGlassStyle.swift").read_text()
        self.assertIn("applyingGlassPreference", block(display, "private func resolvedStyle("))
        self.assertIn("self.resolvedStyle(glassEnabled: glassEnabled)", block(display, "func styleDidChange()"))

    def test_glass_material_and_appearance_settings(self):
        sources = ROOT / "patches/submodules"
        style = (sources / "Display/Source/AorusGlassStyle.swift").read_text()
        # Use the real value type, preference resolver and fill, without allocating UIKit views.
        model = style[style.index("public struct AorusGlassStyle:"):style.index("    public var isPixel:")]
        model += block(style, "public func plate(clear:") + "\n}"
        self.run_swift("""import Foundation
public struct UIColor: Equatable { let white: CGFloat; let alpha: CGFloat }
""" + model + """
for dark in [false, true] {
    for material: AorusGlassStyle.Material? in [nil, .regular, .clear, .solid, .pixel] {
        var custom = AorusGlassStyle()
        custom.material = material
        custom.roundness = 0.6
        custom.isDark = dark
        custom.shine = 0.4
        custom.shadow = 0.7
        custom.glow = UIColor(white: 0.4, alpha: 1.0)
        custom.fill = [UIColor(white: 0.5, alpha: 0.2)]
        let original = custom
        let off = custom.applyingGlassPreference(false, dark: dark)
        precondition(off.isDark == dark && off.roundness == custom.roundness)
        precondition(off.replacesGlass)
        if material == .solid || material == .pixel {
            precondition(off == original)
        } else {
            precondition(off.material == .solid && !off.classicBlur)
            precondition(off.tint == nil && off.glow == nil && off.shadow == 0 && off.shine == 0)
            for clear in [false, true] {
                let fill = off.plate(clear: clear, isDark: dark)
                precondition(fill.count == 1 && fill[0].alpha > 0)
                precondition((fill[0].white < 0.5) == dark)
            }
        }
        precondition(custom.applyingGlassPreference(true, dark: dark) == original)
    }
}
""")
        ui = sources / "AorusGramUI/Sources"
        settings = (ui / "AorusGramController.swift").read_text()
        appearance = settings.split("case .appearance:\n        b.block", 1)[1].split("case .tabs:", 1)[0]
        for key in ("interfaceV2", "oldInterface", "maxInterface", "glassUI", "amoledMode",
                    "squareAvatars", "showStories", "profileReportButton", "subscriptionBanner"):
            self.assertEqual(appearance.count(f'b.toggle("{key}"'), 1)
            self.assertIn(fr"\.{key}, state", appearance)
            if key in ("interfaceV2", "oldInterface", "maxInterface"):
                self.assertIn(fr"keyPath == \AorusState.{key}", settings)
            else:
                self.assertIn(fr"\.{key}: {{", settings)
        for key in ("font", "bubbles", "messageSettings", "appBadge", "animatedWallpapers", "animatedBanner"):
            self.assertEqual(appearance.count(f'b.screen("{key}"'), 1)
        self.assertIn('b.toggle("glassUI"', block(appearance, "if !state.oldInterface && !state.maxInterface"))
        for root in (ui, ROOT / "AorusGram/Sources"):
            swiftui = (root / "UI/GlassMorphism/GlassMorphismComponents.swift").read_text()
            self.assertIn("!AorusOldInterface.isEnabled", block(swiftui, "private static func currentValue()"))

    def test_snapshot_media_layers(self):
        text = (ROOT / "AorusGram/Sources/Features/UI/AorusGlassSnapshot.swift").read_text()
        freeze = block(text, "private static func freeze()")
        self.assertNotIn("aorusgram_interface_v2", freeze)
        self.assertLess(freeze.index("guard AorusGramConfig.isEnabled(.glassUI) else"), freeze.index("self.windows()"))
        self.assertLess(freeze.index("self.canCapture(window.layer"), freeze.index("self.capture(window: window)"))
        self.assertIn('"AVPlayerLayer"', text)
        self.assertIn('"AVSampleBufferDisplayLayer"', text)
        self.run_swift("""import Foundation
typealias CFTimeInterval = Double
func CACurrentMediaTime() -> Double { 1.0 }
class CALayer: NSObject {
    var isHidden = false
    var opacity: Float = 1
    var sublayers: [CALayer]?
}
class Video: CALayer {}
final class VideoSubclass: Video {}
enum Snapshot {
    static let mediaLayerClasses: [AnyClass] = [Video.self]
""" + block(text, "private static func canCapture(") + """
    static func exercise() {
        let root = CALayer(), group = CALayer(), video = VideoSubclass()
        root.sublayers = [CALayer(), group]
        precondition(canCapture(root, deadline: 2))
        group.sublayers = [video]
        precondition(!canCapture(root, deadline: 2))
        group.isHidden = true
        precondition(canCapture(root, deadline: 2))
        group.isHidden = false
        video.opacity = 0
        precondition(canCapture(root, deadline: 2))
        precondition(!canCapture(root, deadline: 1))
    }
}
Snapshot.exercise()
""")

    def test_pending_tab_selection(self):
        source = Path("telegram-ios/submodules/TabBarUI/Sources/TabBarController.swift")
        if not source.is_file():
            self.skipTest("requires the prepared tab bar")
        text = source.read_text()
        selection = text.split("strongSelf.pendingControllerDisposable.set((", 1)[1]
        self.assertIn("|> filter { $0 } |> take(1) |> deliverOnMainQueue", " ".join(selection.split(".start(next:", 1)[0].split()))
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
