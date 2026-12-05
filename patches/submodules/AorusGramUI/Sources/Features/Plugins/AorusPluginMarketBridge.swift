import Foundation
import UIKit
import Display
import AccountContext
import Postbox
import TelegramCore
import TelegramPresentationData
import SwiftSignalKit
import AvatarNode
import LocalizedPeerData
import ComponentFlow
import GlassBackgroundComponent
import TabBarComponent
import AorusBadge
import AorusGram

// Telegram's side of the Market screens: its glass, a person's avatar and name, the badge
// roster and opening a profile. Kept apart from `AorusPluginMarketControllers.swift` so that
// file can be type-checked against the SDK without Telegram's modules; this one is the only
// place in the feature that names them. `AorusPluginUIStubs.swift` declares the same entry
// point, and `release_security_check.py` holds the two signatures together.

/// The Market host for a screen of this account.
func aorusPluginMarketHost(context: AccountContext, controller: UIViewController) -> AorusPluginMarketHost {
    return AorusPluginMarketTelegramHost(context: context, controller: controller)
}

private final class AorusPluginMarketTelegramHost: AorusPluginMarketHost {
    private let context: AccountContext
    private weak var controller: UIViewController?

    init(context: AccountContext, controller: UIViewController) {
        self.context = context
        self.controller = controller
    }

    private var presentationData: PresentationData {
        return context.sharedContext.currentPresentationData.with { $0 }
    }

    func makeGlassBackground() -> UIView & AorusPluginGlassBackground {
        return AorusPluginGlassCapsule()
    }

    func makeModeSwitch(items: [(title: String, symbol: String)], onSelect: @escaping (Int) -> Void) -> UIView {
        return AorusPluginMarketTabBar(context: context, items: items, onSelect: onSelect)
    }

    func makeAvatarView(size: CGFloat) -> UIView & AorusPluginMarketAvatar {
        return AorusPluginMarketAvatarView(context: context, theme: presentationData.theme, side: size)
    }

    private static func peerId(_ telegramId: Int64) -> PeerId {
        return PeerId(namespace: Namespaces.Peer.CloudUser, id: PeerId.Id._internalFromInt64Value(telegramId))
    }

    func loadAuthor(telegramId: Int64, completion: @escaping (AorusPluginMarketAuthor?) -> Void) {
        let data = presentationData
        let _ = (context.engine.data.get(TelegramEngine.EngineData.Item.Peer.Peer(id: Self.peerId(telegramId)))
        |> deliverOnMainQueue).start(next: { peer in
            guard let peer else {
                completion(nil)
                return
            }
            completion(AorusPluginMarketAuthor(
                name: peer.displayTitle(strings: data.strings, displayOrder: data.nameDisplayOrder),
                username: peer.addressName,
                peer: AorusPluginPeerBox(peer)
            ))
        })
    }

    func badge(telegramId: Int64, height: CGFloat, accent: UIColor) -> UIImage? {
        return AorusBadge.image(forPeerRawId: telegramId, height: height, accent: accent)
    }

    /// The profile, pushed onto the navigation stack the Market lives in once the sheet over it
    /// has gone. Someone this account has never seen cannot be looked up from an id alone, so
    /// then the link the contract names is opened, and Telegram resolves it as far as it can.
    func openProfile(telegramId: Int64, dismissing presenter: UIViewController?) {
        let context = self.context
        let _ = (context.engine.data.get(TelegramEngine.EngineData.Item.Peer.Peer(id: Self.peerId(telegramId)))
        |> deliverOnMainQueue).start(next: { [weak self] peer in
            let open: () -> Void = {
                Task { @MainActor [weak self] in
                    guard let peer,
                          let navigation = self?.controller?.navigationController as? NavigationController,
                          let profile = await context.sharedContext.makePeerInfoController(context: context, updatedPresentationData: nil, peer: peer, mode: .generic, avatarInitiallyExpanded: false, fromChat: false, requestsContext: nil) else {
                        context.sharedContext.applicationBindings.openUrl("tg://user?id=\(telegramId)")
                        return
                    }
                    navigation.pushViewController(profile)
                }
            }
            if let presenter, presenter.presentingViewController != nil {
                presenter.dismiss(animated: true, completion: open)
            } else {
                open()
            }
        })
    }
}

private final class AorusPluginMarketTabBar: UIView {
    private let titleFont = aorusUIFont(15, .semibold)
    private let context: AccountContext
    private let tabs: [UITabBarItem]
    private let onSelect: (Int) -> Void
    private let tabBar = ComponentView<Empty>()
    private var selectedIndex = 0

    init(context: AccountContext, items: [(title: String, symbol: String)], onSelect: @escaping (Int) -> Void) {
        self.context = context
        self.tabs = items.map { item in
            let image = UIImage(systemName: item.symbol, withConfiguration: UIImage.SymbolConfiguration(pointSize: 14, weight: .semibold))?.withRenderingMode(.alwaysTemplate)
            return UITabBarItem(title: item.title, image: image, selectedImage: image)
        }
        self.onSelect = onSelect
        super.init(frame: .zero)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override var intrinsicContentSize: CGSize {
        let width = tabs.reduce(CGFloat(8.0)) { width, item in
            width + ceil(((item.title ?? "") as NSString).size(withAttributes: [.font: titleFont]).width) + 52.0
        }
        return CGSize(width: width, height: 40.0)
    }

    override func sizeThatFits(_ size: CGSize) -> CGSize {
        let ideal = intrinsicContentSize
        return CGSize(width: size.width > 0.0 ? min(size.width, ideal.width) : ideal.width, height: ideal.height)
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        updateTabBar(transition: .immediate)
    }

    private func updateTabBar(transition: ComponentTransition) {
        guard bounds.width > 0, tabs.indices.contains(selectedIndex) else { return }
        let data = context.sharedContext.currentPresentationData.with { $0 }
        let items = tabs.enumerated().map { index, item in
            TabBarComponent.Item(content: .tabBarItem(item), action: { [weak self] _ in
                guard let self, self.selectedIndex != index else { return }
                self.selectedIndex = index
                self.updateTabBar(transition: .spring(duration: 0.4))
                self.onSelect(index)
            }, doubleTapAction: nil, contextAction: nil)
        }
        let size = tabBar.update(
            transition: transition,
            component: AnyComponent(TabBarComponent(
                theme: data.theme.aorusGlassListTheme,
                strings: data.strings,
                items: items,
                search: nil,
                selectedId: AnyHashable(ObjectIdentifier(tabs[selectedIndex])),
                outerInsets: .zero,
                axis: .horizontal,
                isCompact: false,
                usesSystemLayout: false,
                aorusUsesNativeAppearance: true,
                aorusHeaderFont: titleFont
            )),
            environment: {},
            containerSize: bounds.size
        )
        if let view = tabBar.view {
            if view.superview == nil { addSubview(view) }
            transition.setFrame(view: view, frame: CGRect(
                x: floor((bounds.width - size.width) / 2.0),
                y: floor((bounds.height - size.height) / 2.0),
                width: size.width,
                height: size.height
            ))
        }
    }
}

private final class AorusPluginPeerBox {
    let peer: EnginePeer

    init(_ peer: EnginePeer) {
        self.peer = peer
    }
}

/// Telegram's glass capsule, sized from outside.
private final class AorusPluginGlassCapsule: UIView, AorusPluginGlassBackground {
    private let glass = GlassBackgroundView(frame: CGRect())

    override init(frame: CGRect) {
        super.init(frame: frame)
        glass.isUserInteractionEnabled = false
        addSubview(glass)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    func updateGlass(size: CGSize, cornerRadius: CGFloat, isDark: Bool) {
        glass.frame = CGRect(origin: CGPoint(), size: size)
        glass.update(
            size: size,
            cornerRadius: cornerRadius,
            isDark: isDark,
            tintColor: GlassBackgroundView.TintColor(kind: .panel),
            isInteractive: false,
            transition: .immediate
        )
    }
}

/// A person's avatar the way Telegram draws it, or their monogram until it is known.
private final class AorusPluginMarketAvatarView: UIView, AorusPluginMarketAvatar {
    private let context: AccountContext
    private let theme: PresentationTheme
    private let side: CGFloat
    private let avatarNode: AvatarNode

    init(context: AccountContext, theme: PresentationTheme, side: CGFloat) {
        self.context = context
        self.theme = theme
        self.side = side
        self.avatarNode = AvatarNode(font: aorusUIFont(floor(side * 0.4), .semibold))
        super.init(frame: CGRect(x: 0, y: 0, width: side, height: side))
        addSubview(avatarNode.view)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override func layoutSubviews() {
        super.layoutSubviews()
        avatarNode.frame = bounds
        avatarNode.updateSize(size: bounds.size)
    }

    func show(author: AorusPluginMarketAuthor?, fallbackName: String) {
        if let box = author?.peer as? AorusPluginPeerBox {
            let size = CGSize(width: side, height: side)
            avatarNode.setPeer(context: context, theme: theme, peer: box.peer, clipStyle: .round, synchronousLoad: false, displayDimensions: size)
        } else {
            // Letters only: "User 123456789" is drawn as "U", not "U1".
            let words = fallbackName.split(separator: " ").filter { $0.first?.isLetter == true }.prefix(2)
            let letters = words.compactMap { $0.first.map { String($0).uppercased() } }
            avatarNode.setCustomLetters(letters.isEmpty ? ["?"] : letters)
        }
        setNeedsLayout()
    }
}
