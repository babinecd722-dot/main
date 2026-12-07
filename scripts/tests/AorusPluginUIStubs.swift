import Foundation
import Network

enum AorusRealityManager {
    static func pluginWebProxyRoute() -> (required: Bool, port: UInt16?) { (false, nil) }
}
import UIKit

// Stand-ins for what `AorusPluginControllers.swift` borrows from Telegram, so that file can
// be type-checked in the preflight instead of forty minutes into the Bazel build.
//
// Three builds were lost to type errors in that one file — a property whose name a base
// class already used, a case pattern from a type with the same-looking name, an optional
// wrapped twice — and none of them could be seen by parsing, which is all CI could do with
// a file that names Telegram's modules. So the modules are stood in for here: the file's
// imports are stripped, these declarations take their place, and the body is checked for
// real against the iOS SDK.
//
// Every declaration below is copied from the pinned Telegram tree and must keep matching
// it. A stub that drifts is worse than no stub, so the two places most likely to drift —
// `AorusPluginRuntimeManager`, which is ours and changes with the feature — are checked
// against the real file by `release_security_check.py`, signature by signature.

// MARK: - AppBundle

public extension UIImage {
    convenience init?(bundleImageName: String) { self.init() }
}

// MARK: - AsyncDisplayKit

open class ASDisplayNode {
    public var view: UIView = UIView()
    public var backgroundColor: UIColor?
    public init() {}
}

// MARK: - Display

/// Display's `Font`, through which Telegram draws its text and the chosen font is swapped in.
public struct Font {
    public enum Design {
        case regular
        case serif
        case monospace
        case round
        case camera
    }

    public struct Traits: OptionSet {
        public var rawValue: Int32

        public init(rawValue: Int32) {
            self.rawValue = rawValue
        }

        public init() {
            self.rawValue = 0
        }

        public static let italic = Traits(rawValue: 1 << 0)
        public static let monospacedNumbers = Traits(rawValue: 1 << 1)
    }

    public enum Width {
        case standard
        case condensed
        case compressed
        case expanded
    }

    public enum Weight {
        case regular
        case thin
        case light
        case medium
        case semibold
        case bold
        case heavy
    }

    public static func with(size: CGFloat, design: Design = .regular, weight: Weight = .regular, width: Width = .standard, traits: Traits = []) -> UIFont {
        return UIFont.systemFont(ofSize: size)
    }

    public static func regular(_ size: CGFloat) -> UIFont {
        return UIFont.systemFont(ofSize: size)
    }

    public static func medium(_ size: CGFloat) -> UIFont {
        return UIFont.systemFont(ofSize: size, weight: .medium)
    }

    public static func semibold(_ size: CGFloat) -> UIFont {
        return UIFont.systemFont(ofSize: size, weight: .semibold)
    }

    public static func bold(_ size: CGFloat) -> UIFont {
        return UIFont.boldSystemFont(ofSize: size)
    }
}

public struct ContainerViewLayout: Equatable {
    public var size: CGSize
    public var intrinsicInsets: UIEdgeInsets
    public var safeInsets: UIEdgeInsets
    /// The keyboard's height when it is up, as Telegram's layout reports it.
    public var inputHeight: CGFloat?
    public func listSideMargins(base: CGFloat) -> (left: CGFloat, right: CGFloat) { (base, base) }
}

public enum ContainedViewLayoutTransitionCurve: Equatable {
    case linear
    case easeInOut
    case easeIn
    case spring
}

public enum ContainedViewLayoutTransition {
    case immediate
    case animated(duration: Double, curve: ContainedViewLayoutTransitionCurve)

    public func updateFrame(view: UIView, frame: CGRect, force: Bool = false, beginWithCurrentState: Bool = false, delay: Double = 0.0, completion: ((Bool) -> Void)? = nil) {
    }
}

public enum StatusBarStyle {
    case Black
    case White
    case Hide
    case Ignore
}

public final class StatusBar {
    public var statusBarStyle: StatusBarStyle = .Black
}

public enum NavigationBarStyle {
    case legacy
    case glass
}

public enum NavigationBar {
    public typealias Style = NavigationBarStyle
}

public final class NavigationBarPresentationData {
    public convenience init(presentationData: PresentationData, style: NavigationBarStyle = .legacy) {
        self.init()
    }

    public init() {}
}

public enum ViewControllerNavigationPresentation {
    case `default`
    case master
    case modal
    case flatModal
    case standaloneModal
    case standaloneFlatModal
    case modalInLargeLayout
    case modalInCompactLayout
}

@objc open class ViewController: UIViewController {
    public struct NavigationLayout {
        public var navigationFrame: CGRect
        public var defaultContentHeight: CGFloat
    }

    public let statusBar = StatusBar()
    open var navigationPresentation: ViewControllerNavigationPresentation = .default

    private var _displayNode: ASDisplayNode?
    public final var displayNode: ASDisplayNode {
        get {
            if let value = self._displayNode { return value }
            self.loadDisplayNode()
            return self._displayNode!
        } set(value) {
            self._displayNode = value
        }
    }

    public init(navigationBarPresentationData: NavigationBarPresentationData?) {
        super.init(nibName: nil, bundle: nil)
    }

    required public init(coder aDecoder: NSCoder) {
        super.init(nibName: nil, bundle: nil)
    }

    public final var isNodeLoaded: Bool {
        return self._displayNode != nil
    }

    open func loadDisplayNode() {
        self._displayNode = ASDisplayNode()
    }

    open func displayNodeDidLoad() {}

    open func containerLayoutUpdated(_ layout: ContainerViewLayout, transition: ContainedViewLayoutTransition) {}

    open func navigationLayout(layout: ContainerViewLayout) -> NavigationLayout {
        return NavigationLayout(navigationFrame: CGRect(), defaultContentHeight: 0.0)
    }
}

open class ViewControllerTracingNode: ASDisplayNode {
}

// MARK: - AorusLiveTheme (AorusGramUI/Sources/UI/AorusLiveTheme.swift)

final class AorusLiveThemeSubscription {}

enum AorusLiveTheme {
    static func follow(_ current: @escaping () -> PresentationTheme?, _ update: @escaping (PresentationData) -> Void) -> AorusLiveThemeSubscription {
        return AorusLiveThemeSubscription()
    }
}

extension ViewController {
    func aorusUpdateChrome(_ presentationData: PresentationData) {}
}

open class NavigationController: UINavigationController {
    public func pushViewController(_ controller: ViewController) {}
}

// MARK: - UIKitRuntimeUtils

// Declared in Objective-C as `bool (^)()` and `BOOL (^)(CGPoint)` on a UIView category; this is
// how Swift sees them.
extension UIView {
    public var disablesInteractiveTransitionGestureRecognizerNow: (() -> Bool)? {
        get { return nil }
        set {}
    }

    public var interactiveTransitionGestureRecognizerTest: ((CGPoint) -> Bool)? {
        get { return nil }
        set {}
    }
}

// MARK: - TelegramPresentationData

public final class PresentationThemeList {
    public let blocksBackgroundColor = UIColor.white
    public let plainBackgroundColor = UIColor.white
    public let itemBlocksBackgroundColor = UIColor.white
    public let itemPrimaryTextColor = UIColor.black
    public let itemSecondaryTextColor = UIColor.gray
    public let itemPlaceholderTextColor = UIColor.lightGray
    public let itemAccentColor = UIColor.blue
    public let itemDestructiveColor = UIColor.red
    public let itemBlocksSeparatorColor = UIColor.lightGray
}

public final class PresentationThemeStatusBar {
    public let style: StatusBarStyle = .Black
}

public final class PresentationThemeRootController {
    public let statusBarStyle = PresentationThemeStatusBar()
}

public final class PresentationThemeActionSheet {
    public let opaqueItemBackgroundColor = UIColor.white
    public let primaryTextColor = UIColor.black
}

public final class PresentationTheme {
    public let overallDarkAppearance = false
    public let list = PresentationThemeList()
    public let rootController = PresentationThemeRootController()
    public let actionSheet = PresentationThemeActionSheet()
}

public final class PresentationStrings {
    public let Common_Cancel = "Cancel"
    public let baseLanguageCode = "en"
}

public final class PresentationData {
    public let theme = PresentationTheme()
    public let strings = PresentationStrings()
}

// MARK: - SwiftSignalKit / AccountContext

public final class Atomic<T> {
    private var value: T

    public init(value: T) {
        self.value = value
    }

    public func with<R>(_ f: (T) -> R) -> R {
        return f(self.value)
    }
}

public protocol SharedAccountContext: AnyObject {
    var currentPresentationData: Atomic<PresentationData> { get }
}

public protocol AccountContext: AnyObject {
    var sharedContext: SharedAccountContext { get }
}

// MARK: - AorusGramUI's own module surface

public enum AorusLang: String, CaseIterable {
    case ru
    case en

    public static var current: AorusLang { return .en }
    public var localeIdentifier: String { return rawValue }
}

public func aorusL(_ ru: String, _ en: String) -> String {
    return aorusL(ru, en, AorusLang.current)
}

public func aorusL(_ ru: String, _ en: String, _ lang: AorusLang) -> String {
    return lang == .ru ? ru : en
}

/// The entitlement verdict, read by the editor's debug host. The real one is in the core
/// module and reaches the licence stack; only the shape matters here.
public enum AorusLicenseAccess {
    public static var isAllowed: Bool { return true }
}

/// The plugin runtime. It lives in the same module as the screens and pulls in TelegramCore,
/// so only what the screens call is stood in for. Signatures are checked against the real
/// file — see `check_plugin_ui_stubs` in `release_security_check.py`.
public final class AorusPluginRuntimeManager {
    public static let shared = AorusPluginRuntimeManager()

    public func configure(context: AccountContext) {}
    public func start(id: String, completion: ((AorusPluginRunError?) -> Void)? = nil) {}
    public func stop(id: String, completion: (() -> Void)? = nil) {}
    public func restart(id: String, completion: ((AorusPluginRunError?) -> Void)? = nil) {}
    public func sandbox(id: String) -> AorusPluginSandbox? { return nil }
    public func startFailure(id: String) -> String? { return nil }
    public func settingsSchema(id: String) -> [AorusPluginSettingField] { return [] }
    public func page(pluginId: String, pageId: String) -> AorusPluginUIPage? { return nil }
    public func pluginSettingsShortcuts() -> [(pluginId: String, shortcut: AorusPluginSettingsShortcut)] { return [] }
    public func performSettingsShortcut(pluginId: String, id: String) {}
    public func openURL(pluginId: String, url: String, completion: ((Error?) -> Void)? = nil) {}
    public func dispatchUIAction(pluginId: String, pageId: String, rowId: String, value: AorusPluginJSONValue?) {}
}

// MARK: - Plugin Market

/// The Market transport. The real one signs its writes with the licence stack, which cannot be
/// type-checked here, so only what the screens call is stood in for. Every signature is
/// checked against `AorusPluginMarketClient.swift` by `release_security_check.py`.
public final class AorusPluginMarketClient {
    public static let shared = AorusPluginMarketClient()
    public static let statsChangedNotification = Notification.Name("aorusgram.plugins.market.stats")
    public func confirmedVote(id: String) -> AorusPluginMarketVote { .none }
    public func vote(id: String, vote: AorusPluginMarketVote, completion: @escaping (Result<AorusPluginMarketStats, AorusPluginMarketError>) -> Void) {}
    public func downloadEvent(id: String, completion: @escaping (Result<AorusPluginMarketStats, AorusPluginMarketError>) -> Void) {}
    public func recordInstalledDownload(id: String) {}

    public func catalog(completion: @escaping (Result<[AorusPluginMarketCard], AorusPluginMarketError>) -> Void) {}
    public func card(id: String, completion: @escaping (Result<AorusPluginMarketCard, AorusPluginMarketError>) -> Void) {}
    public func source(id: String, version: String, completion: @escaping (Result<String, AorusPluginMarketError>) -> Void) {}
    public func icon(id: String, completion: @escaping (UIImage?) -> Void) {}
    public func cachedIcon(id: String) -> UIImage? { return nil }
    public func generate(prompt: String, code: String?, locale: String, completion: @escaping (Result<AorusPluginMarketDraft, AorusPluginMarketError>) -> Void) {}
    public func publish(id: String, version: String, name: String, description: String, code: String, permissions: [String], completion: @escaping (Result<AorusPluginMarketPublishResult, AorusPluginMarketError>) -> Void) {}
    public func uploadIcon(id: String, data: Data, contentType: String, completion: @escaping (Result<Void, AorusPluginMarketError>) -> Void) {}
    public func mine(completion: @escaping (Result<[AorusPluginMarketOwnedPlugin], AorusPluginMarketError>) -> Void) {}
    public func delete(id: String, completion: @escaping (Result<AorusPluginMarketDeleteResult, AorusPluginMarketError>) -> Void) {}
    public func forgetIcon(id: String) {}
    public var isAuthorBanned: Bool { return false }
}

/// The Market's Telegram side (`AorusPluginMarketBridge.swift`): its glass, avatars, names,
/// badges and profiles. The entry point's signature is checked against the real one.
func aorusPluginMarketHost(context: AccountContext, controller: UIViewController) -> AorusPluginMarketHost {
    return AorusPluginMarketStubHost()
}

private final class AorusPluginMarketStubHost: AorusPluginMarketHost {
    func makeGlassBackground() -> UIView & AorusPluginGlassBackground { return AorusPluginStubGlass() }
    func makeModeSwitch(items: [(title: String, symbol: String)], onSelect: @escaping (Int) -> Void) -> UIView { UIView() }
    func makeAvatarView(size: CGFloat) -> UIView & AorusPluginMarketAvatar { return AorusPluginStubAvatar() }
    func loadAuthor(telegramId: Int64, completion: @escaping (AorusPluginMarketAuthor?) -> Void) { completion(nil) }
    func badge(telegramId: Int64, height: CGFloat, accent: UIColor) -> UIImage? { return nil }
    func openProfile(telegramId: Int64, dismissing presenter: UIViewController?) {}
}

private final class AorusPluginStubGlass: UIView, AorusPluginGlassBackground {
    func updateGlass(size: CGSize, cornerRadius: CGFloat, isDark: Bool) {}
}

private final class AorusPluginStubAvatar: UIView, AorusPluginMarketAvatar {
    func show(author: AorusPluginMarketAuthor?, fallbackName: String) {}
}

/// The Market's order menu (`AorusPluginSortMenu.swift`) is Telegram's own ContextUI menu, which
/// these stubs do not carry; the screens need only its entry point, whose signature is held
/// to the real one.
func aorusPresentPluginSortMenu(context: AccountContext, presentationData: PresentationData, from controller: ViewController, sourceView: UIView, options: [AorusPluginMarketSortOption]) {}

func aorusPluginTableStyle() -> UITableView.Style { .grouped }

func aorusConfigureTable(_ table: AorusGroupedTableView, theme: PresentationTheme) {}
func aorusConfigureTableLayout(_ table: AorusGroupedTableView, layout: ContainerViewLayout) {}

func aorusConfigureSurface(_ surface: AorusUIKitSurfaceView, theme: PresentationTheme, isCapsule: Bool = false, legacyCornerRadius: CGFloat = 22, legacyBorderWidth: CGFloat = 0) {}

func aorusPluginPageColor(_ theme: PresentationTheme) -> UIColor { theme.list.blocksBackgroundColor }

extension PresentationTheme {
    var aorusGlassListTheme: PresentationTheme { self }
}
func aorusPluginFilterInk(_ theme: PresentationTheme, active: Bool) -> UIColor {
    active ? .white : theme.list.itemAccentColor
}

@available(iOS 17.0, *)
final class AorusPluginPublicRelay {
    static let shared = AorusPluginPublicRelay()
    func configuration(_ completion: @escaping ((port: UInt16, proxy: ProxyConfiguration)?) -> Void) {
        completion(nil)
    }
}

final class AorusPluginHTTPSession {
    private let session: URLSession
    init(configuration: URLSessionConfiguration, delegate: URLSessionDelegate) {
        session = URLSession(configuration: configuration, delegate: delegate, delegateQueue: nil)
    }
    func get(_ completion: @escaping (URLSession?) -> Void) { completion(session) }
}
