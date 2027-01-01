"""Use the client's tab renderer and real account items for tab customisation."""
from pathlib import Path
import shutil
from aorus_attachment_drafts import edit
from aorus_tab_preview import CONTROLLER, CLASSIC, patch_modern_preview


_GUTTER_OVERFLOW = '''public protocol ItemListGutterOverflowNode: AnyObject {
    var itemListGutterOverflowRect: CGRect { get }
}

'''

_GUTTER_MASKS = '''    private func aorusUpdateGutterMasks() {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        defer { CATransaction.commit() }
        var overflow: [CGRect] = []
        self.listNode.forEachItemNode { node in
            if let item = node as? ItemListGutterOverflowNode {
                overflow.append(node.layer.convert(item.itemListGutterOverflowRect, to: self.listNodeContainer.layer))
            }
        }
        for overlay in [self.leftOverlayNode, self.rightOverlayNode] {
            guard !overflow.isEmpty, !overlay.bounds.isEmpty else {
                overlay.layer.mask = nil
                continue
            }
            let path = UIBezierPath(rect: overlay.bounds)
            for rect in overflow {
                let cutout = overlay.layer.convert(rect, from: self.listNodeContainer.layer).intersection(overlay.bounds)
                if !cutout.isNull && !cutout.isEmpty { path.append(UIBezierPath(rect: cutout)) }
            }
            let mask = (overlay.layer.mask as? CAShapeLayer) ?? CAShapeLayer()
            mask.frame = overlay.bounds
            mask.fillRule = .evenOdd
            mask.path = path.cgPath
            overlay.layer.mask = mask
        }
    }

'''


def patch_theme_tab_colours(s: str) -> str:
    """Telegram 13.2 paints an unselected tab in UIKit's label colour (white on the dark side,
    black on the light) and a tab's badge in system red, whatever the theme says. AorusGram's
    themes, the tab colours chosen in its settings and a plugin's appearance all set them through
    the theme, so the tabs keep the theme's colours, as they did on 13.1.1: a tab drawn from the
    theme's precoloured images (the wall, a plugin's tab) would otherwise sit grey beside white
    ones. The search button keeps Telegram's colour; on 13.1.1 it was the input panel's, the same
    white or black."""
    if 'tabBarUnselectedItemColor(theme: component.theme)' not in s:
        return s
    s = edit(s, '            let unselectedColor = tabBarUnselectedItemColor(theme: component.theme)\n',
             '            // AorusGram: the theme\'s colour for a tab not chosen (aorus_tab_settings.patch_theme_tab_colours).\n'
             '            let unselectedColor = component.aorusUsesNativeAppearance ? tabBarUnselectedItemColor(theme: component.theme) : component.theme.rootController.tabBar.textColor\n', 'unselected tab in the theme colour')
    s = edit(s, '    func update(text: String, isDark: Bool) -> CGSize {\n        self.label.text = text\n',
             '    func update(text: String, isDark: Bool, aorusBackground: UIColor? = nil, aorusForeground: UIColor? = nil) -> CGSize {\n'
             '        self.label.text = text\n        self.label.textColor = aorusForeground ?? .white\n', 'badge in the theme colours')
    s = edit(s, '        self.backgroundColor = isDark ? UIColor(red: 1.0, green: 66.0 / 255.0, blue: 69.0 / 255.0, alpha: 1.0) : UIColor(red: 1.0, green: 56.0 / 255.0, blue: 60.0 / 255.0, alpha: 1.0)\n',
             '        self.backgroundColor = aorusBackground ?? (isDark ? UIColor(red: 1.0, green: 66.0 / 255.0, blue: 69.0 / 255.0, alpha: 1.0) : UIColor(red: 1.0, green: 56.0 / 255.0, blue: 60.0 / 255.0, alpha: 1.0))\n', 'badge fill in the theme colour')
    s = edit(s, 'let badgeSize = badge.update(text: badgeText, isDark: component.theme.overallDarkAppearance)',
             'let badgeSize = badge.update(text: badgeText, isDark: component.theme.overallDarkAppearance, aorusBackground: component.theme.rootController.tabBar.badgeBackgroundColor, aorusForeground: component.theme.rootController.tabBar.badgeTextColor)', 'badge takes the theme')
    return s


def _patch_avatar_updates(tg: Path) -> None:
    # UIKitRuntimeUtils notifies listeners synchronously for both images, but not
    # for animationName or ringSelection. Publish the new mode before either image.
    peer = tg / 'submodules/TelegramUI/Components/PeerInfo'
    for rel, target, value, indent in (
        ('PeerInfoScreen/Sources/PeerInfoScreen.swift', 'strongSelf', '', 20),
        ('ProfileScreen/Sources/Settings/SettingsScreen.swift', 'self', 'value.', 12),
    ):
        path = peer / rel
        item = ' ' * indent + target + '.tabBarItem.'
        images = f'{item}image = {value}image\n{item}selectedImage = {value}selectedImage\n'
        mode = (f'{item}animationName = {value}isAvatar || {value}reduceMotion ? nil : "TabSettings"\n'
                f'{item}ringSelection = {value}isAvatar\n')
        path.write_text(edit(path.read_text(), images + mode, mode + images, f'{rel} avatar mode before image callbacks'))


def patch_tab_settings(tg: Path) -> None:
    _patch_avatar_updates(tg)
    repo = Path(__file__).resolve().parents[1]
    for rel in ('Display/Source/AorusTabBarLayout.swift', 'Display/Source/AorusTabBarIdentity.swift', 'Display/Source/AorusPluginTabTitleView.swift', 'TelegramPresentationData/Sources/AorusTabBarTheme.swift', 'TabBarUI/Sources/AorusTabBarPreviewView.swift', 'TelegramUI/Sources/AorusTabSettings.swift'):
        target = tg / 'submodules' / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(repo / 'patches/submodules' / rel, target)

    # The native gutters cover full-width row fills, but must not crop a native
    # tab bar's glass and shadow. Exclude only the preview row, not the other rows
    # or their gesture boundaries. The same scroll/transaction hooks update both.
    path = tg / 'submodules/ItemListUI/Sources/ItemListControllerNode.swift'
    s = path.read_text()
    s = edit(s, 'open class ItemListControllerNode:', _GUTTER_OVERFLOW + 'open class ItemListControllerNode:', 'list gutter overflow contract')
    s = edit(s, '    private func aorusUpdateListGlass() {', _GUTTER_MASKS + '    private func aorusUpdateListGlass() {\n        self.aorusUpdateGutterMasks()', 'unobscured preview gutter masks')
    path.write_text(s)

    path = tg / 'submodules/TabBarUI/Sources/TabBarContollerNode.swift'
    s = path.read_text()
    if 'aorusPreviewLayout' not in s:
        s = edit(s, '    private var theme: PresentationTheme\n', '    private var aorusBaseTheme: PresentationTheme\n    private var aorusSettingsObserver: NSObjectProtocol?\n    private var aorusIsPreview = false\n    private var aorusPreviewDragItem: UITabBarItem?\n    private var aorusPreviewDragCenter: CGPoint?\n    private var theme: PresentationTheme\n', 'tab base theme')
        s = edit(s, '        self.theme = theme\n        self.strings = strings', '        self.aorusBaseTheme = theme\n        let theme = aorusTabBarTheme(theme)\n        self.theme = theme\n        self.strings = strings', 'initial tab theme')
        s = edit(s, '        super.init()\n', '''        super.init()
        self.aorusSettingsObserver = NotificationCenter.default.addObserver(forName: AorusTabBarSettings.changedNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self else { return }
            self.updateTheme(self.aorusBaseTheme)
        }
''', 'tab preference observation')
        s = edit(s, '    func updateTheme(_ theme: PresentationTheme) {\n        self.theme = theme', '''    deinit {
        if let observer = self.aorusSettingsObserver { NotificationCenter.default.removeObserver(observer) }
    }

''' + CONTROLLER + '''    func updateTheme(_ theme: PresentationTheme) {
        self.aorusBaseTheme = theme
        let theme = aorusTabBarTheme(theme)
        self.theme = theme''', 'tab theme and preview hooks')
    s = edit(s, '        self.backgroundColor = theme.list.plainBackgroundColor\n', '        self.backgroundColor = self.aorusIsPreview ? UIColor.clear : theme.list.plainBackgroundColor\n', 'preview excludes the controller page background', count=2)
    s = edit(s, '    private func updateImpl(params: Params, transition: ContainedViewLayoutTransition) -> CGFloat? {', '    private func updateImpl(params: Params, transition: ContainedViewLayoutTransition) -> CGFloat? {\n        self.aorusStagePreviewDrag()\n        defer { self.aorusApplyPreviewDrag(transition: transition) }', 'preview visibility survives native relayout')
    path.write_text(s)

    path = tg / 'submodules/TelegramUI/Components/TabBarComponent/Sources/TabBarComponent.swift' 
    s = path.read_text()
    s = patch_modern_preview(s)
    s = edit(s, '                        showsTitle: aorusShowsTitles,\n', '                        showsTitle: aorusShowsTitles && (component.aorusUsesNativeAppearance || !(AorusTabBarSettings.current.selectedTitleOnly && item.id != component.selectedId)),\n', 'selected tab title only', count=2)
    s = edit(s, 'if let badgeText = badgeValue, !badgeText.isEmpty {', 'if let badgeText = AorusTabBarSettings.current.badge(badgeValue), !badgeText.isEmpty {', 'native badge style')
    # A native still image is precoloured. Only a chosen colour makes it a template.
    s = edit(s, '            let iconTintColor = (component.isSelected', '            let aorusAppearance = AorusTabBarSettings.current.appearance(dark: component.theme.overallDarkAppearance)\n            let aorusHasCustomInk = !component.aorusUsesNativeAppearance && (component.isSelected ? aorusAppearance.active : aorusAppearance.inactive) != nil\n            let iconTintColor = (component.isSelected', 'chosen tab icon colour')
    # A template is tinted by the item itself (13.1.1), so a chosen colour only has to make one.
    s = edit(s, 'let iconImage = aorusStillImage ?? (component.isSelected ? tabBarItem.selectedImage : tabBarItem.image)\n', 'let iconImage = aorusTabBarImage(aorusStillImage ?? (component.isSelected ? tabBarItem.selectedImage : tabBarItem.image), customInk: aorusHasCustomInk, isAvatar: tabBarItem.ringSelection)\n', 'static tab icon template')
    s = patch_theme_tab_colours(s)
    # The Wall's still icon springs when its tab is tapped, as the animated icons play.
    s = edit(s, '        func playSelectionAnimation() {\n            if let animationIconView = self.animationIcon?.view as? LottieComponent.View {\n                animationIconView.playOnce()\n            }\n        }',
             '        func playSelectionAnimation() {\n            if let animationIconView = self.animationIcon?.view as? LottieComponent.View {\n                animationIconView.playOnce()\n            } else if let imageIconView = self.imageIcon?.view, let component = self.component, case let .tabBarItem(tabBarItem) = component.item.content, tabBarItem.aorusTabIdentifier == "wall" {\n                AorusTabIconBounce.play(imageIconView.layer)\n            }\n        }', 'wall icon springs on selection')
    path.write_text(s)

    path = tg / 'submodules/TabBarUI/Sources/TabBarNode.swift'
    s = path.read_text()
    s = edit(s, '                    if let selectedIndex = self.selectedIndex, let _ = self.tabBarItems[selectedIndex].item.animationName {\n                        container.imageNode.animationNode.play(firstFrame: false, fromIndex: nil)\n                    }',
             '                    if let selectedIndex = self.selectedIndex, let _ = self.tabBarItems[selectedIndex].item.animationName {\n                        container.imageNode.animationNode.play(firstFrame: false, fromIndex: nil)\n                    } else if let selectedIndex = self.selectedIndex, self.tabBarItems[selectedIndex].item.aorusTabIdentifier == "wall" {\n                        AorusTabIconBounce.play(container.imageNode.imageNode.layer)\n                    }', 'classic wall icon springs on selection')
    s = edit(s, '    func frameForControllerTab(at index: Int) -> CGRect? {', CLASSIC + '    func frameForControllerTab(at index: Int) -> CGRect? {', 'classic preview native movement')
    s = edit(s, '    func updateLayout(size: CGSize, leftInset: CGFloat, rightInset: CGFloat, additionalSideInsets: UIEdgeInsets, bottomInset: CGFloat, transition: ContainedViewLayoutTransition) {', '\n'.join([
        '    func updateLayout(size: CGSize, leftInset: CGFloat, rightInset: CGFloat, additionalSideInsets: UIEdgeInsets, bottomInset: CGFloat, transition: ContainedViewLayoutTransition) {',
        '        defer {',
        '            if let item = self.aorusPreviewDragItem, let container = self.tabBarNodeContainers.first(where: { $0.item === item }) {',
        '                self.aorusPreviewSlot = container.imageNode.frame',
        '                if let center = self.aorusPreviewDragCenter { self.aorusPreviewMoveItem(item, center: center, transition: .immediate) }',
        '            }',
        '        }']), 'remember the native classic drop slot')
    # The preview's order places the tabs; their nodes stay in the bar's own order.
    s = edit(s, '                let originX = floor(leftNodeOriginX + CGFloat(i) * distanceBetweenNodes - nodeSize.width / 2.0)', '                let originX = floor(leftNodeOriginX + CGFloat(self.aorusPreviewPlace(of: container.item, at: i)) * distanceBetweenNodes - nodeSize.width / 2.0)', 'classic preview places')
    s = edit(s, '        let container = self.tabBarNodeContainers[index]\n        return container.imageNode.frame', '        let container = self.tabBarNodeContainers[self.aorusPreviewContainerIndex(at: index)]\n        return container.imageNode.frame', 'classic preview frames by place')
    before, after = s.split('    private func updateNodeImage(_ index: Int, layout: Bool)', 1)
    for index, part in [('i', before), ('index', after)]:
        part = part.replace('title: item.item.title ?? "",', 'title: AorusTabBarSettings.current.title(item.item.title, selected: self.selectedIndex == ' + index + ', hideAll: !AorusOldInterface.isEnabled && UserDefaults.standard.bool(forKey: "aorusgram_hide_tab_titles")),')
        if index == 'i': before = part
        else: after = part
    s = before + '    private func updateNodeImage(_ index: Int, layout: Bool)' + after
    for image, state in (('selectedImage', 'active'), ('image', 'inactive')):
        s = s.replace('tabBarItemImage(item.item.' + image + ', title:', 'tabBarItemImage(aorusTabBarImage(item.item.' + image + ', customInk: AorusTabBarSettings.current.appearance(dark: self.theme.overallDarkAppearance).' + state + ' != nil, isAvatar: item.item.ringSelection), title:')
    s = edit(s, '''                if container.badgeValue != container.appliedBadgeValue {
                    container.appliedBadgeValue = container.badgeValue
                    if let badgeValue = container.badgeValue, !badgeValue.isEmpty {''', '''                let aorusBadge = AorusTabBarSettings.current.badge(container.badgeValue)
                if aorusBadge != container.appliedBadgeValue {
                    container.appliedBadgeValue = aorusBadge
                    if let badgeValue = aorusBadge, !badgeValue.isEmpty {''', 'classic badge style')
    s = edit(s, '        self.badgeContainerNode = ASDisplayNode()\n', '        self.badgeContainerNode = ASDisplayNode()\n        self.badgeContainerNode.isHidden = true\n', 'classic empty badge starts hidden')
    path.write_text(s)

    path = tg / 'submodules/TabBarUI/Sources/TabBarController.swift'
    s = edit(path.read_text(), '                let timestamp = CACurrentMediaTime()', '''                if strongSelf.selectedIndex != index { AorusTabBarFeedback.selection() }
                let timestamp = CACurrentMediaTime()''', 'native tab selection feedback')
    path.write_text(s)

    path = tg / 'submodules/TelegramUI/Sources/TelegramRootController.swift'
    s = path.read_text()
    if 'aorusOrderTabs' not in s:
        s = edit(s, '    deinit {', '''    private var aorusTabSettingsObserver: NSObjectProtocol?
    private var aorusAppliedTabOrder: [String] = []

    private func aorusOrderTabs(_ controllers: [ViewController]) -> [ViewController] {
        self.aorusAppliedTabOrder = AorusTabBarSettings.current.order
        AorusTabBarCatalogue.publish(owner: self, account: self.context.account.peerId.toInt64(), items: controllers.map { $0.tabBarItem }, selection: { [weak self] in (self?.rootTabController as? TabBarControllerImpl)?.currentController?.tabBarItem.aorusTabIdentifier })
        let lookup = Dictionary(controllers.compactMap { controller in controller.tabBarItem.aorusTabIdentifier.map { ($0, controller) } }, uniquingKeysWith: { first, _ in first })
        return AorusTabBarSettings.current.sorted(controllers.compactMap { $0.tabBarItem.aorusTabIdentifier }).compactMap { lookup[$0] } + controllers.filter { $0.tabBarItem.aorusTabIdentifier == nil }
    }

    deinit {
        if let observer = self.aorusTabSettingsObserver { NotificationCenter.default.removeObserver(observer) }''', 'root tab ordering')
        # Telegram 13.2 has no Contacts tab (Settings ▸ Contacts opens them).
        contacts_identity = '        contactsController.tabBarItem.aorusTabIdentifier = "contacts"\n' if 'controllers.append(contactsController)' in s else ''
        s = edit(s, '        controllers.append(contentsOf: aorusPluginTabs.controllers())\n                ', '''        controllers.append(contentsOf: aorusPluginTabs.controllers())
''' + contacts_identity + '''        callListController.tabBarItem.aorusTabIdentifier = "calls"
        chatListController.tabBarItem.aorusTabIdentifier = "chats"
        accountSettingsController.tabBarItem.aorusTabIdentifier = "settings"
        newsController.tabBarItem.aorusTabIdentifier = "news"
        aorusWallController?.tabBarItem.aorusTabIdentifier = "wall"
        controllers = self.aorusOrderTabs(controllers)
                ''', 'initial stable tab identities')
        s = edit(s, '        self.rootTabController = tabBarController', '''        self.rootTabController = tabBarController
        self.aorusTabSettingsObserver = NotificationCenter.default.addObserver(forName: AorusTabBarSettings.changedNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self, self.aorusAppliedTabOrder != AorusTabBarSettings.current.order else { return }
            self.updateRootControllers(showCallsTab: self.aorusShowCallsTab, showNewsTab: self.aorusShowNewsTab)
        }''', 'root tab settings observer')
        # 13.2 dropped "(Contacts)" from the comment, the Contacts tab being gone.
        removed_tab_comment = '        // A removed selected tab would otherwise fall back to index 0 (Contacts): select Chats instead.'
        if removed_tab_comment not in s:
            removed_tab_comment = '        // A removed selected tab would otherwise fall back to index 0: select Chats instead.'
        s = edit(s, removed_tab_comment, '''        self.aorusWallController?.tabBarItem.aorusTabIdentifier = "wall"
        controllers = self.aorusOrderTabs(controllers)
''' + removed_tab_comment, 'live stable tab ordering')
    path.write_text(s)
    path = tg / 'submodules/TelegramUI/Sources/AppDelegate.swift'
    s = edit(path.read_text(), '        aorusInstallBubbleSettings()', '        aorusInstallBubbleSettings()\n        aorusInstallTabSettings()', 'tab settings registration')
    path.write_text(s)

    path = tg / 'submodules/ComponentFlow/Source/Components/Image.swift'
    s = path.read_text()
    s = edit(s, '        if lhs.tintColor != rhs.tintColor {', '        if !AorusRGBColors.sameSource(lhs.tintColor, rhs.tintColor) {', 'native image RGB source equality')
    if 'AorusRGBColors.tintImage' not in s:
        s = s.replace('import UIKit\n', 'import UIKit\nimport Display\n')
        s = edit(s, '            transition.setTintColor(view: self, color: component.tintColor ?? .white)', '''            if component.tintColor.map(AorusRGBColors.isAnimated) != true { transition.setTintColor(view: self, color: component.tintColor ?? .white) }
            if let color = component.tintColor {
                if AorusRGBColors.isAnimated(color) { self.image = self.image?.withRenderingMode(.alwaysTemplate) }
                AorusRGBColors.tintImage(self, color: color)
            } else { AorusRGBColors.tintImage(self, color: .white) }''', 'animated native image colour')
    path.write_text(s)
    path = tg / 'submodules/TelegramUI/Components/LottieComponent/Sources/LottieComponent.swift'
    s = path.read_text()
    s = edit(s, '            self.image = self.currentTemplateFrameImage\n', '            self.image = self.currentTemplateFrameImage\n            AorusRGBColors.tintImage(self, color: self.component?.color ?? .white)\n', 'animated lottie frame ink')
    s = edit(s, '            if component.loop && !self.isPlaying {', '            AorusRGBColors.tintImage(self, color: component.color ?? .white)\n\n            if component.loop && !self.isPlaying {', 'animated lottie colour change')
    s = edit(s, '        if lhs.color != rhs.color {', '        if !AorusRGBColors.sameSource(lhs.color, rhs.color) {', 'lottie RGB source equality')
    s = edit(s, '            if let color = component.color, self.tintColor != color {', '            if let color = component.color, !AorusRGBColors.isAnimated(color), self.tintColor != color {', 'lottie uses one animated colour layer')
    s = edit(s, '            var redrawImage = false\n', '            var redrawImage = !AorusRGBColors.sameSource(previousComponent?.color, component.color)\n', 'lottie colour reset restores original frame')
    path.write_text(s)
    path = tg / 'submodules/TabBarUI/Sources/TabBarNode.swift'
    s = path.read_text()
    if 'aorusApplyInk' not in s:
        s = edit(s, '    var contentWidth: CGFloat?\n', '''    var aorusGlyphImage: UIImage?
    var aorusTitleImage: UIImage?
    var aorusGlyphInk: UIColor?
    var aorusTitleInk: UIColor?
    func aorusApplyInk() {
        if AorusRGBColors.drawImage(on: self.imageNode.layer, image: self.aorusGlyphImage, color: self.aorusGlyphInk) { self.imageNode.image = nil } else { self.imageNode.image = self.aorusGlyphImage }
        if AorusRGBColors.drawImage(on: self.textImageNode.layer, image: self.aorusTitleImage, color: self.aorusTitleInk) { self.textImageNode.image = nil } else { self.textImageNode.image = self.aorusTitleImage }
    }
    var contentWidth: CGFloat?
''', 'classic tab animated ink storage')
        for selected in ('true', 'false'):
            old = '                node.isSelected = ' + selected
            prefix = 'selected' if selected == 'true' else ''
            icon = 'selectedIconColor' if prefix else 'iconColor'
            text = 'selectedTextColor' if prefix else 'textColor'
            new = old + '\n                node.aorusGlyphImage = image\n                node.aorusTitleImage = textImage\n                node.aorusGlyphInk = item.item.ringSelection ? nil : self.theme.rootController.tabBar.' + icon + '\n                node.aorusTitleInk = self.theme.rootController.tabBar.' + text
            s = edit(s, old, new, 'classic tab ink ' + selected, count=2)
        s = s.replace('node.imageNode.image?.size', 'node.aorusGlyphImage?.size').replace('node.textImageNode.image?.size', 'node.aorusTitleImage?.size')
        s = s.replace('if let _ = item.item.animationName {', 'if let _ = item.item.animationName, !AorusRGBColors.isAnimated(self.theme.rootController.tabBar.selectedIconColor) {')
        s = edit(s, '                let aorusBadge = AorusTabBarSettings.current.badge(container.badgeValue)', '                node.aorusApplyInk()\n                let aorusBadge = AorusTabBarSettings.current.badge(container.badgeValue)', 'classic ink laid out at native size')
    path.write_text(s)
