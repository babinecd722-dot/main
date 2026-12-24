#!/usr/bin/env python3
"""Check the installed 13.0 gift constructors and legacy UIKit integration."""
import argparse
from pathlib import Path
import platform
import re
import subprocess
import tempfile
import hashlib


def check_classic_screen_routes(tg):
    from swift_protocol_conformance_check import matching_brace, strip_comments

    source = (tg / "submodules/TelegramUI/Sources/SharedAccountContext.swift").read_text(encoding="utf-8")
    code = strip_comments(source)
    for name, expected in (
        ("latchChatListV2", "return self.chatListV2Latch.decide { false }"),
        ("latchSettingsV2", "return self.settingsV2Latch.decide { false }"),
    ):
        opening = code.index("{", code.index(f"func {name}("))
        end = matching_brace(code, opening)
        if code[opening + 1:end - 1].strip() != expected:
            raise RuntimeError(f"Telegram13.5: {name} must route to the classic screen without unreachable code")
    print("Telegram 13.5 classic chat list and Settings routes passed")


def check_experimental_profile_route(tg, swiftc, work):
    from telegram13_list_check import block

    telegram_ui = tg / "submodules/TelegramUI"
    components = telegram_ui / "Components"
    shared = (telegram_ui / "Sources/SharedAccountContext.swift").read_text()
    peer_info = components / "PeerInfo"
    killswitch = (peer_info / "PeerInfoPaneNode/Sources/ProfileV2Routing.swift").read_text()
    for entry in ("makePeerInfoController", "pushPeerInfoController"):
        source = block(shared, f"public func {entry}(")
        if "profileScreenRoute(context: context, peer: peer)" not in source or "self.profileScreenAfterLoading(" not in source:
            raise RuntimeError(f"Telegram13.5: {entry} no longer opens the experimental profile")
    settings = (peer_info / "PeerInfoScreen/Sources/PeerInfoScreenSettingsActions.swift").read_text()
    if not re.search(r"pushPeerInfoController\([^\n]+mode: \.myProfile", settings):
        raise RuntimeError("Telegram13.5: My Profile no longer uses the shared profile route")

    profile = (peer_info / "ProfileScreen/Sources/ProfileScreen.swift").read_text()
    if "aorusUsesNativeNavigationBar: true" not in profile:
        raise RuntimeError("Telegram13.5: Profile V2 did not opt in to native navigation")
    for name in ("ProfileActionButtonsView", "ProfileHeaderPillView", "ProfileMusicIslandView", "ProfileWidgetPage"):
        source = (peer_info / f"ProfileScreen/Sources/{name}.swift").read_text()
        if "GlassBackgroundContainerView(aorusUsesNativeAppearance: true)" not in source or "GlassBackgroundView(frame: .zero, aorusUsesNativeAppearance: true)" not in source:
            raise RuntimeError(f"Telegram13.5: {name} did not opt in to native glass")
    factories = []
    for name, path in (
        ("appNavigationBar", telegram_ui / "Sources/AppDelegate.swift"),
        ("shareNavigationBar", components / "ShareExtensionContext/Sources/ShareExtensionContext.swift"),
    ):
        source = block(path.read_text(), "defaultNavigationBarImpl = {")
        factories.append(f"let {name}: (NavigationBarPresentationData) -> NavigationBar = " + source.split(" = ", 1)[1])
    controller = (tg / "submodules/Display/Source/ViewController.swift").read_text()
    layout = "\n".join(block(controller, marker) for marker in (
        "open var _hasGlassStyle:", "public var aorusUsesClassicNavigationHeight:",
    ))

    fixture = work / "ProfileV2Route.swift"
    fixture.write_text('''
struct ExperimentalUISettings { var profileV2 = false }
final class SharedContext { var immediateExperimentalUISettings = ExperimentalUISettings() }
final class AccountContext {
    let sharedContext = SharedContext()
    var configuration: [String: Any] = [:]
    func getAppConfigValue(_ key: String) -> Any? { configuration[key] }
}
struct User { var botInfo: Bool? = nil }
enum EnginePeer { case user(User), channel }
enum AorusOldInterface { static var isEnabled = false }
struct NavigationBarPresentationData { let aorusUsesNativeAppearance: Bool }
class NavigationBar { init(presentationData: NavigationBarPresentationData) {} }
final class AorusClassicNavigationBar: NavigationBar {}
final class NavigationBarNode: NavigationBar {}
class ViewController {
    private var aorusRequestedGlassStyle = false
    let aorusUsesNativeNavigationBar: Bool
    init(native: Bool) { self.aorusUsesNativeNavigationBar = native }
''' + layout + "\n}\n" + block(killswitch, "public enum ProfileV2Killswitch {") + "\n"
        + block(shared, "private enum ProfileScreenRoute {") + "\n"
        + block(shared, "private func profileScreenRoute(") + "\n" + "\n".join(factories) + '''
let context = AccountContext()
let user = EnginePeer.user(User())
let bot = EnginePeer.user(User(botInfo: true))
precondition(profileScreenRoute(context: context, peer: user) == .today)
precondition(profileScreenRoute(context: context, peer: bot) == .v2IfBotWidgetPage)
context.sharedContext.immediateExperimentalUISettings.profileV2 = true
for peer in [user, bot, .channel] {
    precondition(profileScreenRoute(context: context, peer: peer) == .v2)
}
context.configuration[ProfileV2Killswitch.appConfigurationKey] = false
for peer in [user, bot, .channel] {
    precondition(profileScreenRoute(context: context, peer: peer) == .today)
}
context.configuration = [:]
precondition(profileScreenRoute(context: context, peer: user) == .v2)
context.sharedContext.immediateExperimentalUISettings.profileV2 = false
precondition(profileScreenRoute(context: context, peer: user) == .today)
for factory in [appNavigationBar, shareNavigationBar] {
    AorusOldInterface.isEnabled = false
    precondition(factory(NavigationBarPresentationData(aorusUsesNativeAppearance: false)) is NavigationBarNode)
    AorusOldInterface.isEnabled = true
    precondition(factory(NavigationBarPresentationData(aorusUsesNativeAppearance: false)) is AorusClassicNavigationBar)
    precondition(factory(NavigationBarPresentationData(aorusUsesNativeAppearance: true)) is NavigationBarNode)
}
for classic in [false, true] {
    AorusOldInterface.isEnabled = classic
    for native in [false, true] {
        let controller = ViewController(native: native)
        let usesClassicBar = classic && !native
        precondition(controller.aorusUsesClassicNavigationHeight == usesClassicBar)
        precondition(!controller._hasGlassStyle)
        controller._hasGlassStyle = true
        precondition(controller._hasGlassStyle == !usesClassicBar)
    }
}
print("Telegram 13.5 experimental Profile V2 routing and native appearance checks passed")
''')
    executable = work / "profile-v2-route"
    subprocess.run([swiftc, "-warnings-as-errors", "-module-cache-path", str(work / "cache"), str(fixture), "-o", str(executable)], check=True)
    subprocess.run([str(executable)], check=True)


def check_channel_tab_selection(tg, swiftc, work):
    from telegram13_list_check import block

    manager = (tg / "submodules/AorusGramUI/Sources/AorusGramManager.swift").read_text()
    selection = manager[manager.index("    private enum ChannelTab"):manager.index("    public var voiceTranscription:")]
    root = (tg / "submodules/TelegramUI/Sources/TelegramRootController.swift").read_text()
    if root.count("!aorusNewsEnabled &&") != 2 or root.count("controllers.append(news)") != 2:
        raise RuntimeError("Telegram13.5: initial and live tab composition must exclude Wall while News is enabled")
    if root.count("aorusNewsRequested && showNewsTab") != 2 or "aorusLocalNewsController" in root:
        raise RuntimeError("Telegram13.5: the News tab must use Telegram's availability and controller")
    factory = block(root, "private func aorusNativeNewsTab(")
    fixture = work / "ChannelTabSelection.swift"
    fixture.write_text(
        '''
import Foundation
extension Notification.Name { static let aorusSettingsChanged = Notification.Name("settingsChanged") }
final class TabItem { var aorusTabIdentifier: String? }
class ViewController { let tabBarItem = TabItem() }
final class NewsScreen: ViewController { init(context: Int) {} }
final class Manager {
    private func save() {}
''' + selection + '''
}
final class Root {
    let context = 0
    private var newsController: NewsScreen?
''' + factory + '''
    func tab(enabled: Bool, eligible: Bool) -> ViewController? {
        aorusNativeNewsTab(enabled: enabled && eligible)
    }
}
let manager = Manager()
precondition(manager.wallEnabled && !manager.newsFeedEnabled)
precondition(!manager.isNewsFeedAvailable(accountId: 1))
manager.setNewsFeedAvailable(true, accountId: 1)
precondition(manager.isNewsFeedAvailable(accountId: 1))
precondition(!manager.isNewsFeedAvailable(accountId: 2))
manager.setNewsFeedAvailable(false, accountId: 1)
precondition(!manager.isNewsFeedAvailable(accountId: 1))
manager.newsFeedEnabled = true
precondition(!manager.wallEnabled && manager.newsFeedEnabled)
manager.wallEnabled = false
precondition(manager.newsFeedEnabled)
manager.wallEnabled = true
precondition(manager.wallEnabled && !manager.newsFeedEnabled)
manager.wallEnabled = false
precondition(!manager.wallEnabled && !manager.newsFeedEnabled)
let root = Root()
precondition(root.tab(enabled: false, eligible: true) == nil)
precondition(root.tab(enabled: true, eligible: false) == nil)
let native = root.tab(enabled: true, eligible: true)!
precondition(native is NewsScreen && native.tabBarItem.aorusTabIdentifier == "news")
precondition(root.tab(enabled: true, eligible: true) === native)
precondition(root.tab(enabled: true, eligible: false) == nil)
precondition(root.tab(enabled: true, eligible: true) !== native)
'''
    )
    binary = work / "channel-tab-selection"
    subprocess.run([swiftc, "-warnings-as-errors", "-module-cache-path", str(work / "cache"),
                    str(fixture), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
    print("Telegram 13.5 exclusive channel tabs and native News eligibility passed")


def check_max_channel_controls(tg, swiftc, work):
    from telegram13_list_check import block

    components = tg / "submodules/TelegramUI/Components"
    panel = (components / "Chat/ChatChannelSubscriberInputPanelNode/Sources/ChatChannelSubscriberInputPanelNode.swift").read_text()
    start = panel.index("        let aorusMaxChannelLayout = AorusMaxInterface.isEnabled")
    routing = panel[start:panel.index("        var centerPanelItem:", start)]
    routes = "        if !aorusMaxChannelLayout && !canJoinInaccessibleCommunityChat(interfaceState) {"
    assert routes in panel
    motion = (components / "News/NewsFeedSupport/Sources/NewsIslandMotion.swift").read_text()
    geometry = "\n".join(block(motion, marker) for marker in (
        "public enum NewsIslandMetrics", "public func aorusCenteredNewsIslandLimits",
        "public func newsIslandWidth", "public func newsIslandCapsuleFrame", "public func newsIslandHitFrame",
    ))
    island = (components / "News/NewsChannelIsland/Sources/NewsChannelIslandView.swift").read_text()
    width_layout = island[island.index("        let availableWidth = max(0.0, self.rightLimit - self.leftLimit)"):
                          island.index("        let size = frame.size")]
    scale = next(line for line in island.splitlines() if "let scale = self.aorusKeepsCentered" in line)
    fixture = work / "MaxChannelControls.swift"
    fixture.write_text('''
import Foundation
#if canImport(CoreGraphics)
import CoreGraphics
#endif
enum AorusMaxInterface { static var isEnabled = false }
enum GlassControlGroupComponent {
    enum Content { case icon(String) }
    struct Item { let id: String; let content: Content; let action: () -> Void }
}
final class Panel {
    var pressed: [String] = []
    func suggestedPostPressed() { pressed.append("messages") }
    func giftPressed() { pressed.append("gift") }
    func helpPressed() { pressed.append("help") }
    func layout(width: CGFloat, left: CGFloat, right: CGFloat, displaySuggestPost: Bool,
                displayGift: Bool, displayHelp: Bool) -> (CGFloat, CGFloat, [String], [String]) {
        var leftInset = left, rightInset = right
''' + routing + r'''
        for item in leftPanelItems + rightPanelItems { item.action() }
        return (leftInset, rightInset, leftPanelItems.map(\.id), rightPanelItems.map(\.id))
    }
}
''' + geometry + '''
struct Island {
    let bounds: CGRect, leftLimit: CGFloat, rightLimit: CGFloat, aorusKeepsCentered: Bool
    let animatedWidth: CGFloat
    func currentWidth(now: Double) -> CGFloat { animatedWidth }
    func layout(now: Double, pressScale: CGFloat) -> (CGRect, CGFloat) {
''' + width_layout + scale + '''
        return (frame, scale)
    }
}
let panel = Panel()
for isMax in [false, true] {
    AorusMaxInterface.isEnabled = isMax
    let result = panel.layout(width: 350, left: 18, right: 38, displaySuggestPost: true, displayGift: true, displayHelp: false)
    precondition(result.0 == (isMax ? 38 : 18) && result.1 == 38)
    precondition(result.2 == (isMax ? ["gift"] : ["suggestPost", "gift"]))
    precondition(result.3 == (isMax ? ["suggestPost"] : []))
    precondition(panel.pressed == (isMax ? ["gift", "messages"] : ["messages", "gift"]))
    panel.pressed.removeAll()
}
let sizes: [CGFloat] = [168, 268, 304, 382, 700]
let sides: [(CGFloat, CGFloat)] = [(0, 0), (56, 0), (0, 56), (56, 56), (103, 56)]
let animationWidths: [CGFloat] = [0, 90, 185, 260, 400]
for width in sizes {
    for (left, right) in sides {
        let (minX, maxX) = aorusCenteredNewsIslandLimits(width: width, leftLimit: left, rightLimit: width - right)
        for animatedWidth in animationWidths {
            let island = Island(bounds: CGRect(x: 0, y: 0, width: width, height: 45), leftLimit: minX, rightLimit: maxX,
                                aorusKeepsCentered: true, animatedWidth: animatedWidth)
            let (frame, press) = island.layout(now: 0, pressScale: NewsIslandMetrics.pressScale)
            precondition(abs(frame.midX - width * 0.5) < 0.001)
            precondition(frame.width >= 0 && frame.width * press <= maxX - minX + 0.001)
            let hit = newsIslandHitFrame(capsuleFrame: frame, leftLimit: minX, rightLimit: maxX)
            precondition(hit.minX >= minX && hit.maxX <= maxX + 0.001)
        }
    }
}
''')
    binary = work / "max-channel-controls"
    subprocess.run([swiftc, "-warnings-as-errors", "-module-cache-path", str(work / "cache"),
                    str(fixture), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
    print("MAX channel controls: native callbacks, symmetric insets, 125 width and press cases passed")


def check_wall_tab_and_max_menus(tg):
    from telegram13_list_check import block

    tab_bar = (tg / "submodules/TabBarUI/Sources/TabBarContollerNode.swift").read_text()
    action = block(tab_bar, "private func aorusClassicContextAction(")
    max_path = block(action, "        if AorusMaxInterface.isEnabled {")
    assert "gesture.cancel()" in max_path and "return" in max_path
    assert "self.contextAction(" not in max_path

    tab_node = (tg / "submodules/TabBarUI/Sources/TabBarNode.swift").read_text()
    assert "!AorusMaxInterface.isEnabled && item.contextActionType != .none" in tab_node
    assert "func aorusMaxPressGesture(_ recognizer: UILongPressGestureRecognizer)" in tab_node
    assert "CGAffineTransform(scaleX: 0.86, y: 0.86)" in tab_node
    assert "node.extractedContainerNode.contentNode.bounds = node.extractedContainerNode.bounds" in tab_node
    assert "pressRecognizer.minimumPressDuration = 0.0" in tab_node
    assert "pressRecognizer.cancelsTouchesInView = false" in tab_node
    assert "self.view.addGestureRecognizer(pressRecognizer)" in tab_node
    assert "self.contextAction(index, container, gesture)" in action
    assert "self.tapped(at: location, longTap: false)" in tab_node

    wall = (tg / "submodules/TelegramUI/Sources/AorusWall.swift").read_text()
    assert 'UIImage(systemName: "house.fill"' in wall
    assert "tabBarItem.animationName" not in wall
    for tint in ("iconColor", "selectedIconColor"):
        # Both initial creation and theme changes must keep the plugin-aware static icon.
        icon = f'AorusPluginIconValues.own(aorusFilledHouseTabImage(color: tabBarTheme.{tint}), named: "AorusGram/Tabs/Wall")'
        assert wall.count(icon) == 2, tint
    assert "controller.tabBarItemContextActionType = .always" in wall

    tab_controller = (tg / "submodules/TabBarUI/Sources/TabBarController.swift").read_text()
    assert "if longTap, !AorusMaxInterface.isEnabled, let controller = strongSelf.controllers[index] as? TabBarContainedController" in tab_controller
    assert "if AorusMaxInterface.isEnabled {\n                gesture.cancel()\n                return\n            }" in tab_controller
    assert "controller.longTapWithTabBar?()" in block(tab_controller, "if !AorusMaxInterface.isEnabled {")
    print("Static Wall icons, MAX tab press feedback and MAX-only tab menu suppression passed")


def check_notification_expansion(tg, swiftc, work):
    from swift_protocol_conformance_check import matching_brace, strip_comments

    item = tg / "submodules/TelegramUI/Components/Chat/ChatMessageNotificationItem/Sources/ChatMessageNotificationItem.swift"
    declaration, = (line for line in item.read_text().splitlines() if "public init(" in line and "expandAction:" in line)
    callback = declaration.split(", expandAction: ", 1)[1].removesuffix(") {")
    source = (tg / "submodules/TelegramUI/Sources/ApplicationContext.swift").read_text()
    opening = source.index("{", source.index("}, expandAction: {"))
    closure = source[opening:matching_brace(strip_comments(source), opening)]
    # Compile the installed callback and overlay body together. Parsing alone accepts
    # a closure that captures a non-escaping parameter across authentication.
    fixture = work / "NotificationExpansion.swift"
    fixture.write_text(
        '''
class ASDisplayNode {}
struct ChatControllerOverlayPresentationData {
    init(expandData: (ASDisplayNode?, () -> Void)) {}
}
enum Window { case root }
enum Presentation { case window(Window) }
class ViewController {
    func present(_ controller: ChatControllerImpl, in presentation: Presentation,
                 with arguments: ChatControllerOverlayPresentationData) {}
}
class RootController { var viewControllers: [Any] = [] }
enum ChatMode { case overlay(RootController) }
class ChatControllerImpl {
    var presentationArguments: ChatControllerOverlayPresentationData?
    init(context: Context, chatLocation: Int, mode: ChatMode) {}
}
struct AccountId { var int64: Int64 = 0 }
struct Account { var id = AccountId() }
struct Context { var account = Account() }
struct ChatLocation {
    var asChatLocation: Int = 0
    var peerId: Int64 = 0
}
extension Int64 { func toInt64() -> Int64 { self } }
func aorusChatLockRequiresAuth(_ accountId: Int64, _ peerId: Int64) -> Bool { true }
func aorusChatLockAuthenticate(_ accountId: Int64, _ completion: @escaping (Bool) -> Void) {}
func notificationItem(expandAction: ''' + callback + ''') {}
class ApplicationContext {
    let context = Context(), rootController = RootController()
    func show(chatLocation: ChatLocation) {
        notificationItem(expandAction: { [weak self] expandData in
''' + closure.split("expandData in", 1)[1] + ''')
    }
}
'''
    )
    subprocess.run([swiftc, "-warnings-as-errors", "-module-cache-path", str(work / "cache"),
                    "-c", str(fixture), "-o", str(work / "NotificationExpansion.o")], check=True)
    print("Telegram 13.5 notification overlay callback compilation passed")


def check_native_send(tg):
    from telegram13_list_check import block
    from aorus_telegram13 import install_native_enqueue_hook
    source = (tg / "submodules/TelegramCore/Sources/PendingMessages/EnqueueMessage.swift").read_text()
    # Bodies from the pinned official Telegram (13.5), before any client patches.
    expected = {
        "enqueueMessages": "837e10718fad734eb71b01e2aee702b070204e55b473b4954114b215d8e799bf",
        "enqueueWelcomeMessages": "0b047a177fa53c68e82b4b34c39dead77c624b5bbbe69b42a3de019de22d374d",
    }
    native = block(source, "private func aorusEnqueueNativeMessages(account:").replace(
        "private func aorusEnqueueNativeMessages", "public func enqueueMessages", 1).strip()
    welcome = block(source, "public func enqueueWelcomeMessages(account:").strip()
    for name, body in (("enqueueMessages", native), ("enqueueWelcomeMessages", welcome)):
        if hashlib.sha256(body.encode()).hexdigest() != expected[name]:
            raise RuntimeError("Telegram13: original native send body changed: " + name)
    wrapper = block(source, "public func enqueueMessages(account:").strip()
    if "return aorusEnqueueNativeMessages(account: account, peerId: peerId, messages: outboundMessages)" not in wrapper:
        raise RuntimeError("Telegram13: outgoing transforms must feed the native send helper")
    original = native + "\n\n" + welcome + "\n\npublic func resendMessages() {}\n"
    installed = install_native_enqueue_hook(original, wrapper)
    if block(installed, "public func enqueueWelcomeMessages(account:").strip() != welcome:
        raise RuntimeError("Telegram13: send installation changed the welcome queue")
    if install_native_enqueue_hook(installed, wrapper) != installed:
        raise RuntimeError("Telegram13: send hook is not stable on replay")
    print("Telegram 13 native regular, ephemeral and welcome send bodies and replay passed")


def balanced(source, start):
    opening = source.index("(", start)
    depth, end = 1, opening + 1
    while depth:
        depth += (source[end] == "(") - (source[end] == ")")
        end += 1
    return source[start:end]


def gift_test_source(tg):
    native = (tg / "submodules/TelegramCore/Sources/SyncCore/SyncCore_TelegramMediaAction.swift").read_text()
    cases = [next(line.strip() for line in native.splitlines() if line.strip().startswith("case " + name + "("))
             for name in ("starGift", "starGiftUnique")]
    store = (tg / "submodules/TelegramCore/Sources/AorusFakeGiftsStore.swift").read_text()
    calls = ["TelegramMediaActionType" + balanced(store, match.start())
             for match in re.finditer(r"\.starGiftUnique\(", store)]
    if len(calls) != 3:
        raise RuntimeError("Expected native collectible actions for transfer, purchase and upgrade")
    upgrade = store[store.index("    static func recordLocalUpgrade("):]
    scan = upgrade[upgrade.index("                for media in message.media {"):upgrade.index("            })")]
    labels = re.findall(r"\b(\w+): ", cases[1])
    bindings = [name if name in ("isUpgrade", "isTransferred", "text", "entities", "nameHidden") else "_" for name in labels]
    price_bindings = [name if name == "resaleAmount" else "_" for name in labels]
    return r'''
import Foundation
struct PeerId: Equatable { let value: Int64; func toInt64() -> Int64 { value } }
enum EnginePeer { typealias Id = PeerId }
struct MessageTextEntity: Equatable { let offset: Int; let length: Int }
enum StarGift { struct Gift { let id: Int64 }; struct UniqueGift {}; case generic(Gift), unique(UniqueGift) }
struct StarsAmount { let value: Int64; let nanos: Int32 }
struct CurrencyAmount { enum Currency { case stars, ton }; let amount: StarsAmount; let currency: Currency }
enum TelegramMediaActionType {
''' + "\n".join(cases) + r'''
}
struct TelegramMediaAction { let action: TelegramMediaActionType }
struct Message { let timestamp: Int32; let media: [Any] }
let generic = StarGift.Gift(id: 42)
let unique = StarGift.UniqueGift()
let ownedGift = StarGift.unique(unique)
let accountPeerId = PeerId(value: 1), recipientPeerId = PeerId(value: 2), senderPeerId = PeerId(value: 1)
var currency = CurrencyAmount.Currency.stars
let stars: Int64 = 500, instanceId: Int64 = 101
let purchaseDate: Int32 = 12345
let savedToProfile = true
var text = "Gift message", entities = [MessageTextEntity(offset: 0, length: 4)]
let hideName = true
var original: Message?
var originalGiftText: String?
var originalGiftEntities: [MessageTextEntity]?
var originalGiftNameHidden = false
var keepOriginalInfo = true
func scanMessage(_ message: Message) -> Bool {
''' + scan + r'''
}
var checks = 0
func expect(_ value: Bool, _ label: String) { checks += 1; if !value { fatalError(label) } }
func metadata(_ action: TelegramMediaActionType) -> (Bool, Bool, String?, [MessageTextEntity]?, Bool) {
    guard case let .starGiftUnique(''' + ", ".join(bindings) + r''') = action else { fatalError("collectible action") }
    return (isUpgrade, isTransferred, text, entities, nameHidden)
}
func paidAmount(_ action: TelegramMediaActionType) -> CurrencyAmount? {
    guard case let .starGiftUnique(''' + ", ".join(price_bindings) + r''') = action else { return nil }
    return resaleAmount
}
let transferred = metadata(''' + calls[0] + r''')
expect(!transferred.0 && transferred.1, "transfer retains native action flags")
expect(transferred.2 == nil && transferred.3 == nil && !transferred.4, "transfer has no purchase caption")
let purchased = metadata(''' + calls[1] + r''')
expect(!purchased.0 && !purchased.1, "purchase retains native action flags")
expect(purchased.2 == text && purchased.3 == entities && purchased.4 == hideName, "purchase retains caption, entities and sender visibility")
expect(paidAmount(''' + calls[1] + r''')?.currency == .stars, "Stars purchases keep their currency")
currency = .ton
expect(paidAmount(''' + calls[1] + r''')?.currency == .ton, "GRAM purchases keep their currency in the local gift card")

let message = Message(timestamp: purchaseDate, media: [TelegramMediaAction(action: .starGift(gift: .generic(generic), convertStars: nil, text: text, entities: entities, nameHidden: hideName, savedToProfile: true, converted: false, upgraded: false, canUpgrade: true, upgradeStars: 100, isRefunded: false, isPrepaidUpgrade: false, upgradeMessageId: nil, peerId: accountPeerId, senderId: accountPeerId, savedId: instanceId, prepaidUpgradeHash: nil, giftMessageId: nil, upgradeSeparate: false, isAuctionAcquired: false, toPeerId: accountPeerId, number: nil))])
expect(!scanMessage(message) && original != nil, "upgrade finds its original gift card")
let upgraded = metadata(''' + calls[2] + r''')
expect(upgraded.0 && !upgraded.1, "upgrade retains native action flags")
expect(upgraded.2 == text && upgraded.3 == entities && upgraded.4 == hideName, "upgrade retains the original caption and hidden sender")
original = nil; originalGiftText = nil; originalGiftEntities = nil; originalGiftNameHidden = false; keepOriginalInfo = false
expect(!scanMessage(message) && original != nil, "upgrade without original info still locates original gift card")
expect(originalGiftText == nil && originalGiftEntities == nil && originalGiftNameHidden, "upgrade with keepOriginalInfo=false drops original caption and hides sender")
keepOriginalInfo = true
text = ""; entities = []
let empty = metadata(''' + calls[1] + r''')
expect(empty.2 == nil && empty.3 == nil && empty.4, "empty purchase metadata remains absent")
print("Telegram 13 collectible integration passed: \(checks) assertions")
'''


def button_test_source(tg):
    text = (tg / "submodules/LegacyComponents/Sources/TGMediaPickerGalleryInterfaceView.m").read_text()
    start = text.index("        _aorusRoundButton = [[TGModernButton alloc]")
    end = text.index("        [_wrapperView addSubview:_aorusRoundButton];", start) + len("        [_wrapperView addSubview:_aorusRoundButton];")
    return '''#import <UIKit/UIKit.h>
@interface TGModernButton: UIButton @end
@interface TGPhotoEditorInterfaceAssets: NSObject
+ (UIImage *)gifBackgroundImage;
@end
static NSString *TGLocalized(NSString *key) { return key; }
@interface RoundButtonOwner: NSObject { TGModernButton *_aorusRoundButton; UIView *_wrapperView; }
- (void)aorusToggleRoundVideo;
- (void)setup;
@end
@implementation RoundButtonOwner
- (void)aorusToggleRoundVideo {}
- (void)setup {
''' + text[start:end] + "\n}\n@end\n"


def toolbar_test_source(tg):
    from telegram13_list_check import block
    text = (tg / "submodules/TelegramUI/Components/Chat/ChatTextInputPanelNode/Sources/ChatTextInputPanelNode.swift").read_text()
    if text.count("import SwiftUI\n") != 1:
        raise RuntimeError("Formatting panel must explicitly import SwiftUI once")
    imports = "\n".join(line for line in text.splitlines() if line in ("import Foundation", "import UIKit", "import SwiftUI"))
    start = text.index("        let hosting = UIHostingController(rootView: toolbarView)")
    end = text.index("        self.aorusToolbarHostBox = hosting", start)
    hosting = text[start:end]
    animation = block(text, "withAnimation(.easeInOut(duration: 0.16))")
    return imports + '''
final class ToolbarModel { var isTranslatorExpanded = false }
@MainActor func verifyToolbarHosting() {
    let toolbarView = Text("Formatting toolbar")
''' + hosting + '''
    let model = ToolbarModel()
    let expanded = true
''' + animation + "\n}\n"


def attachment_test_source(tg):
    from telegram13_list_check import block
    from classic_layout_reference import ATTACHMENT_CONTAINER_LAYOUT
    container = (tg / "submodules/AttachmentUI/Sources/AttachmentContainer.swift").read_text()
    panel = (tg / "submodules/AttachmentUI/Sources/AttachmentPanel.swift").read_text()
    pan = next(line for line in container.splitlines() if "private var panGestureArguments:" in line)
    start = container.index("        let topInset: CGFloat", container.index("if AorusOldInterface.isEnabled {", container.index("    func update(layout:")))
    end = container.index("        transition.updateFrame(node: self.wrappingNode", start)
    installed = container[start:end]
    start = ATTACHMENT_CONTAINER_LAYOUT.index("        let topInset: CGFloat")
    end = ATTACHMENT_CONTAINER_LAYOUT.index("        transition.updateFrame(node: self.wrappingNode", start)
    reference = ATTACHMENT_CONTAINER_LAYOUT[start:end]
    first = panel.index("private final class AttachButtonComponent:")
    begin = panel.index("    enum Style", first)
    init = panel.index("    init(", begin)
    definition = panel[begin:init] + block(panel, "    init(\n        context: AccountContext,")
    first = panel.index("    func updateViews(transition: ComponentTransition) {")
    call_start = panel.index("AttachButtonComponent(", first)
    call = balanced(panel, call_start)
    call = call[:call.index("                    action:")] + "action: {}, longPressAction: {})"
    # 13.2 also keeps the scrollable content the pan started on.
    pan_content = "content: AttachmentScrollableContent?" in pan
    pan_tuple = "(40.0, $0, nil, nil, nil, capturedFull)" if pan_content else "(40.0, $0, nil, nil, capturedFull)"
    return '''import Foundation
class UIScrollView {}
class ListView {}
''' + ("class AttachmentScrollableContent {}\n" if pan_content else "") + '''class AccountContext {}
enum AorusOldInterface { static let isEnabled = true }
enum AttachmentButtonType { case gallery, file, contact }
class PresentationStrings {}
class PresentationTheme {}
struct PresentationData { let strings = PresentationStrings(); let theme = PresentationTheme() }
final class AttachButtonComponent {
''' + definition + '''
}
final class ButtonOwner {
    let context = AccountContext()
    let presentationData = PresentationData()
    var buttons: [AttachmentButtonType] = [.gallery, .file, .contact]
    var selectedIndex = 0
    func make(_ i: Int, _ type: AttachmentButtonType) -> AttachButtonComponent {
        return ''' + call + '''
    }
}
final class PanOwner {
''' + pan + '''
    var isFullSize = false
    func inset(_ full: Bool, _ expanded: Bool, _ offset: CGFloat?, _ capturedFull: Bool) -> CGFloat {
        self.isFullSize = full
        self.panGestureArguments = offset.map { ''' + pan_tuple + ''' }
        let effectiveExpanded = expanded
        let edgeTopInset: CGFloat = 100.0
''' + installed + '''
        return topInset
    }
}
final class ReferencePanOwner {
    var panGestureArguments: (CGFloat, CGFloat, UIScrollView?, ListView?)?
    var isFullSize = false
    func inset(_ full: Bool, _ expanded: Bool, _ offset: CGFloat?) -> CGFloat {
        self.isFullSize = full
        self.panGestureArguments = offset.map { (40.0, $0, nil, nil) }
        let effectiveExpanded = expanded
        let edgeTopInset: CGFloat = 100.0
''' + reference + '''
        return topInset
    }
}
var checks = 0
func expect(_ value: Bool, _ label: String) { checks += 1; if !value { fatalError(label) } }
let owner = ButtonOwner()
for selected in 0..<owner.buttons.count {
    owner.selectedIndex = selected
    for (i, type) in owner.buttons.enumerated() {
        let button = owner.make(i, type)
        expect(button.isSelected == (i == selected), "classic selected tab retains its native tint")
        expect(button.isAnimating == (i == selected), "only the selected classic tab animates")
        expect(button.style == .legacy && button.isFirstOrLast == (i == 0 || i == 2), "classic style and tab edge metadata")
    }
}
let pan = PanOwner(), reference = ReferencePanOwner()
for full in [false, true] { for expanded in [false, true] {
    for offset: CGFloat? in [nil, -120, -40, 0, 20, 80, 140] {
        for capturedFull in [false, true] {
            expect(pan.inset(full, expanded, offset, capturedFull) == reference.inset(full, expanded, offset), "13.0 pan metadata preserves the 12.0 sheet geometry")
        }
    }
} }
print("Telegram 13 classic attachments passed: \\(checks) assertions")
'''


def check_gift_patterns(tg):
    native = (tg / "submodules/TelegramCore/Sources/SyncCore/SyncCore_TelegramMediaAction.swift").read_text()
    case = next(line for line in native.splitlines() if line.strip().startswith("case starGiftUnique("))
    expected = len(re.findall(r"\b\w+: ", case))
    checks = 0
    for root in (tg / "submodules/TelegramCore/Sources", tg / "submodules/TelegramUI"):
        for path in root.rglob("*.swift"):
            source = path.read_text()
            for match in re.finditer(r"case\s+(?:let\s+)?\.starGiftUnique\(", source):
                arguments = balanced(source, match.start()).split("(", 1)[1][:-1]
                if "(" in arguments:
                    continue
                count = len(arguments.split(","))
                # Api.StarGift wraps one generated object; the media action exposes all fields.
                if count == 1:
                    continue
                if count != expected:
                    raise RuntimeError(f"{path}: collectible pattern has {count} fields; native action has {expected}")
                checks += 1
    print(f"Telegram 13 collectible patterns passed: {checks} installed native matches")


def has_lottie_settings(tg):
    # Telegram 13.1 let callers pick rlottie or tlottie; 13.2 removed rlottie and the module.
    return (tg / "submodules/LottieSettings").is_dir()


def _lottie_calls(tg):
    source = (tg / "submodules/AnimatedStickerNode/Sources/AnimatedStickerNode.swift").read_text()
    constructor = balanced(source, source.index("    public init(useMetalCache:"))
    tab_source = (tg / "submodules/TabBarUI/Sources/TabBarNode.swift").read_text()
    tab_constructor = balanced(tab_source, tab_source.index("    init(theme: PresentationTheme, itemSelected:"))
    controller = (tg / "submodules/TabBarUI/Sources/TabBarContollerNode.swift").read_text()
    tab_call = balanced(controller, controller.index("TabBarNode(theme: self.theme, itemSelected:"))
    files = (
        "submodules/AorusGram/Sources/Features/Subscription/SubscriptionDuckView.swift",
        "submodules/AorusGramUI/Sources/ATunnelStatusViewController.swift",
        "submodules/AorusGramUI/Sources/AorusBackupHeaderItem.swift",
        "submodules/QrCodeUI/Sources/AorusClassicQrCodeScreen.swift",
        "submodules/TelegramUI/Components/ChatThemeScreen/Sources/AorusClassicChatThemeNodes.swift",
    )
    calls = []
    for relative in files:
        text = (tg / relative).read_text()
        calls.append(balanced(text, text.index("DefaultAnimatedStickerNodeImpl(")))
    managed = (tg / "submodules/ManagedAnimationNode/Sources/ManagedAnimationNode.swift").read_text()
    managed_constructor = balanced(managed, managed.index("    public init(size:"))
    profile = (tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/AorusClassicPeerInfoNavigation.swift").read_text()
    managed_call = balanced(profile, profile.index("super.init(size:"))
    return constructor, tab_constructor, tab_call, calls, managed_constructor, managed_call


def lottie_test_source(tg):
    if has_lottie_settings(tg):
        return _lottie_settings_test_source(tg)
    # Telegram 13.2: one renderer. The installed local and classic constructors must
    # still match the native signatures, with nothing left that names the old settings.
    constructor, tab_constructor, tab_call, calls, managed_constructor, managed_call = _lottie_calls(tg)
    return r'''import Foundation
struct PresentationTheme {}
class ASDisplayNode {}
class ContextExtractedContentContainingNode {}
class ContextGesture {}
enum TabBarItemSwipeDirection { case left, right }
class DefaultAnimatedStickerNodeImpl {
''' + constructor + r''' {}
}
class TabBarNode {
''' + tab_constructor + r''' {}
}
class ClassicTabOwner {
    let theme = PresentationTheme()
    var aorusSwipeAction: ((Int, TabBarItemSwipeDirection) -> Void)?
    func itemSelected(_ index: Int, _ longTap: Bool, _ nodes: [ASDisplayNode]) {}
    func aorusClassicContextAction(index: Int, node: ContextExtractedContentContainingNode, gesture: ContextGesture) {}
    func makeTab() -> TabBarNode { return ''' + tab_call + r''' }
}
class ManagedAnimationNode {
    let size: CGSize
''' + managed_constructor + r''' { self.size = size }
}
class ClassicProfileAnimation: ManagedAnimationNode {
    init() { ''' + managed_call + r''' }
}
var checks = 0
func expect(_ value: Bool, _ label: String) { checks += 1; if !value { fatalError(label) } }
let installed: [DefaultAnimatedStickerNodeImpl] = [
''' + ",\n".join("    " + call for call in calls) + r'''
]
expect(installed.count == ''' + str(len(calls)) + r''', "installed local and classic animation renderers")
_ = ClassicTabOwner().makeTab()
expect(true, "classic tab matches the native tab bar")
let profileSize = ClassicProfileAnimation().size
// CGSize is Equatable only through CoreGraphics' overlay; compare its fields on every platform.
expect(profileSize.width == 30.0 && profileSize.height == 30.0, "classic profile animation keeps 12.0's size")
print("Telegram 13 Lottie integration passed: \(checks) assertions")
'''


def _lottie_settings_test_source(tg):
    source = (tg / "submodules/AnimatedStickerNode/Sources/AnimatedStickerNode.swift").read_text()
    constructor = balanced(source, source.index("    public init(useMetalCache:"))
    tab_source = (tg / "submodules/TabBarUI/Sources/TabBarNode.swift").read_text()
    tab_constructor = balanced(tab_source, tab_source.index("    init(theme: PresentationTheme, itemSelected:"))
    controller = (tg / "submodules/TabBarUI/Sources/TabBarContollerNode.swift").read_text()
    tab_call = balanced(controller, controller.index("TabBarNode(theme: self.theme, itemSelected:"))
    files = (
        "submodules/AorusGram/Sources/Features/Subscription/SubscriptionDuckView.swift",
        "submodules/AorusGramUI/Sources/ATunnelStatusViewController.swift",
        "submodules/AorusGramUI/Sources/AorusBackupHeaderItem.swift",
        "submodules/QrCodeUI/Sources/AorusClassicQrCodeScreen.swift",
        "submodules/TelegramUI/Components/ChatThemeScreen/Sources/AorusClassicChatThemeNodes.swift",
    )
    calls = []
    for relative in files:
        text = (tg / relative).read_text()
        calls.append(balanced(text, text.index("DefaultAnimatedStickerNodeImpl(")))
    managed = (tg / "submodules/ManagedAnimationNode/Sources/ManagedAnimationNode.swift").read_text()
    managed_constructor = balanced(managed, managed.index("    public init(size:"))
    profile = (tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/AorusClassicPeerInfoNavigation.swift").read_text()
    managed_call = balanced(profile, profile.index("super.init(size:"))
    native_settings = (tg / "submodules/LottieSettings/Sources/LottieRenderingSettings.swift").read_text()
    return native_settings + r'''
class DefaultAnimatedStickerNodeImpl {
    let backend: LottieBackend
''' + constructor + r''' { self.backend = lottieSettings.backend }
}
struct PresentationTheme {}
class ASDisplayNode {}
class ContextExtractedContentContainingNode {}
class ContextGesture {}
enum TabBarItemSwipeDirection { case left, right }
class TabBarNode {
    let backend: LottieBackend
''' + tab_constructor + r''' { self.backend = lottieSettings.backend }
}
class ClassicTabOwner {
    let theme = PresentationTheme()
    var aorusSwipeAction: ((Int, TabBarItemSwipeDirection) -> Void)?
    func itemSelected(_ index: Int, _ longTap: Bool, _ nodes: [ASDisplayNode]) {}
    func aorusClassicContextAction(index: Int, node: ContextExtractedContentContainingNode, gesture: ContextGesture) {}
    func makeTab() -> TabBarNode { return ''' + tab_call + r''' }
}
class ManagedAnimationNode {
    let backend: LottieBackend
''' + managed_constructor + r''' { self.backend = lottieSettings.backend }
}
class ClassicProfileAnimation: ManagedAnimationNode {
    init() { ''' + managed_call + r''' }
}
var checks = 0
func expect(_ value: Bool, _ label: String) { checks += 1; if !value { fatalError(label) } }
''' + "\n".join(f'expect({call}.backend == .rlottie, "installed local or classic animation renderer {index}")' for index, call in enumerate(calls)) + r'''
expect(ClassicTabOwner().makeTab().backend == .rlottie, "classic tab uses the renderer from 12.0")
expect(ClassicProfileAnimation().backend == .rlottie, "classic profile uses the renderer from 12.0")
print("Telegram 13 Lottie integration passed: \(checks) assertions")
'''


def check_lottie_calls(tg):
    from uikit_required_init_check import strip
    settings = has_lottie_settings(tg)
    checks = 0
    for path in (tg / "submodules").rglob("*.swift"):
        if "Tests" in path.parts:
            continue
        source = path.read_text()
        if "DefaultAnimatedStickerNodeImpl" not in source:
            continue
        code = strip(source)
        for match in re.finditer(r"\bDefaultAnimatedStickerNodeImpl\s*\(", code):
            call = balanced(code, match.start())
            if ("lottieSettings:" in call) != settings:
                raise RuntimeError(f"{path}: animation constructor does not match the native renderer settings")
            checks += 1
    if not settings:
        for path in (tg / "submodules").rglob("*"):
            if path.suffix != ".swift" and path.name not in ("BUILD", "BUILD.bazel"):
                continue
            if not path.is_file():
                continue
            source = path.read_text(errors="replace")
            if "import LottieSettings" in source or "//submodules/LottieSettings" in source:
                raise RuntimeError(f"{path}: refers to LottieSettings, which Telegram 13.2 removed")
    print(f"Telegram 13 Lottie calls passed: {checks} installed constructors")


def check_font_mode(tg, swiftc, work):
    """Exercise the installed Display getters with only the AppBundle callback simulated."""
    from telegram13_list_check import block

    display = tg / "submodules/Display/Source"
    font = (display / "Font.swift").read_text().replace("import AorusFeatureAccess\n", "")
    interface = (display / "AorusMaxInterface.swift").read_text()
    header = (tg / "submodules/AppBundle/PublicHeaders/AppBundle/AppBundle.h").read_text()
    if "BOOL aorusMaxInterfaceIsEnabled(void);" not in header:
        raise RuntimeError("AppBundle does not expose the MAX interface flag")
    bridge = work / "MaxFontInterface.swift"
    bridge.write_text("""
var testMaxMode = false
func aorusMaxInterfaceIsEnabled() -> Bool { testMaxMode }
public enum AorusMaxInterface {
""" + block(interface, "public static var isEnabled: Bool") + """
}
""")
    probe = work / "MaxFontTests.swift"
    probe.write_text("""
@main enum MaxFontTests {
""" + block(font, "private static var isMaxRun: Bool") + """
    static func main() {
        for enabled in [false, true, false] {
            testMaxMode = enabled
            precondition(isMaxRun == enabled)
        }
    }
}
""")
    binary = work / "max-font-tests"
    subprocess.run([swiftc, "-warnings-as-errors", "-module-cache-path", str(work / "cache"),
                    str(bridge), str(probe), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
    print("Telegram 13 MAX font mode follows the installed Display getter")
    return font, bridge


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("telegram_source", type=Path)
    parser.add_argument("--swiftc", default="swiftc")
    args = parser.parse_args()
    check_classic_screen_routes(args.telegram_source)
    from telegram13_list_check import check_lists
    check_lists(args.telegram_source, args.swiftc)
    from telegram13_proxy_check import check_proxies
    check_proxies(args.telegram_source, args.swiftc)
    from telegram13_profile_check import check_profile
    check_profile(args.telegram_source, args.swiftc)
    from telegram13_gift_metadata_check import check_gift_metadata
    check_gift_metadata(args.telegram_source, args.swiftc)
    from telegram13_ai_layout_check import check_companion_layout
    check_companion_layout(args.telegram_source, args.swiftc)
    from attachment_drafts_check import check_drafts
    check_drafts(args.telegram_source, args.swiftc)
    from composer_profile_refinements_check import check_refinements
    check_refinements(args.telegram_source, args.swiftc)
    from telegram13_preview_check import check_previews, native_overlay_source
    check_previews(args.telegram_source, args.swiftc)
    check_native_send(args.telegram_source)
    check_gift_patterns(args.telegram_source)
    check_lottie_calls(args.telegram_source)
    toolbar_source = toolbar_test_source(args.telegram_source)
    with tempfile.TemporaryDirectory(prefix="aorus-telegram13-") as directory:
        work = Path(directory)
        check_experimental_profile_route(args.telegram_source, args.swiftc, work)
        check_channel_tab_selection(args.telegram_source, args.swiftc, work)
        check_max_channel_controls(args.telegram_source, args.swiftc, work)
        check_wall_tab_and_max_menus(args.telegram_source)
        check_notification_expansion(args.telegram_source, args.swiftc, work)
        attachments = work / "AttachmentTests.swift"
        attachments.write_text(attachment_test_source(args.telegram_source))
        subprocess.run([args.swiftc, "-warnings-as-errors", "-module-cache-path", str(work / "cache"), str(attachments), "-o", str(work / "attachment-tests")], check=True)
        subprocess.run([str(work / "attachment-tests")], check=True)
        gifts = work / "GiftTests.swift"
        gifts.write_text(gift_test_source(args.telegram_source))
        subprocess.run([args.swiftc, "-warnings-as-errors", "-module-cache-path", str(work / "cache"), str(gifts), "-o", str(work / "gift-tests")], check=True)
        subprocess.run([str(work / "gift-tests")], check=True)
        lottie = work / "LottieTests.swift"
        lottie.write_text(lottie_test_source(args.telegram_source))
        subprocess.run([args.swiftc, "-warnings-as-errors", "-module-cache-path", str(work / "cache"), str(lottie), "-o", str(work / "lottie-tests")], check=True)
        subprocess.run([str(work / "lottie-tests")], check=True)
        font_source, font_bridge = check_font_mode(args.telegram_source, args.swiftc, work)
        if platform.system() == "Darwin":
            sdk = subprocess.check_output(["xcrun", "--sdk", "iphoneos", "--show-sdk-path"], text=True).strip()
            # Use the same Display dependency in the full iOS SDK type check.
            font = work / "Font.swift"
            font.write_text(font_source)
            access = Path(__file__).resolve().parent.parent / "patches/submodules/AorusFeatureAccess/Sources/AorusProtectedAccess.swift"
            subprocess.run([args.swiftc, "-typecheck", "-warnings-as-errors", "-module-cache-path", str(work / "cache"), "-sdk", sdk, "-target", "arm64-apple-ios15.0", str(access), str(font_bridge), str(font)], check=True)
            button = work / "RoundButton.m"
            button.write_text(button_test_source(args.telegram_source))
            subprocess.run(["xcrun", "clang", "-fobjc-arc", "-fsyntax-only", "-Werror", "-Wdeprecated-declarations", "-isysroot", sdk, "-target", "arm64-apple-ios15.0", str(button)], check=True)
            toolbar = work / "ToolbarTests.swift"
            toolbar.write_text(toolbar_source)
            subprocess.run([args.swiftc, "-typecheck", "-warnings-as-errors", "-module-cache-path", str(work / "cache"), "-sdk", sdk, "-target", "arm64-apple-ios15.0", str(toolbar)], check=True)
            overlays = work / "OverlayTests.swift"
            overlays.write_text(native_overlay_source(args.telegram_source))
            subprocess.run([args.swiftc, "-typecheck", "-warnings-as-errors", "-module-cache-path", str(work / "cache"), "-sdk", sdk, "-target", "arm64-apple-ios15.0", str(overlays)], check=True)
            print("Telegram 13 font, round button and formatting toolbar SDK checks passed")


if __name__ == "__main__":
    main()
