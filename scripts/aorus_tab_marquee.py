"""Use a bounded, one-line viewport for plugin titles in both tab bar renderers."""
from pathlib import Path
from aorus_attachment_drafts import edit


def patch_plugin_tab_titles(tg: Path) -> None:
    modern = tg / "submodules/TelegramUI/Components/TabBarComponent/Sources/TabBarComponent.swift"
    source = modern.read_text()
    source = edit(source, "        public let content: Content\n", "        public let content: Content\n        fileprivate let aorusPluginTitle: String?\n        fileprivate let aorusPluginTitleEpoch: CFTimeInterval?\n", "plugin title snapshot")
    source = edit(source, "            self.content = content\n            self.action = action\n", '''            self.content = content
            if case let .tabBarItem(item) = content, item.aorusIsPluginTab {
                let title = item.title ?? ""
                self.aorusPluginTitle = title
                self.aorusPluginTitleEpoch = item.aorusPluginTitleEpoch(for: title)
            } else {
                self.aorusPluginTitle = nil
                self.aorusPluginTitleEpoch = nil
            }
            self.action = action
''', "plugin title snapshot initialization")
    source = edit(source, "            if lhs.content != rhs.content {\n", "            if lhs.content != rhs.content || lhs.aorusPluginTitle != rhs.aorusPluginTitle {\n", "remeasure renamed plugin tabs")
    source = edit(source, "        private let title = ComponentView<Empty>()\n", "        private let title = ComponentView<Empty>()\n        private var aorusPluginTitleView: AorusPluginTabTitleView?\n", "modern plugin title view")
    marker = "            // `_UITabBarItemData`'s stacked title: 10pt medium, semibold when selected (its state 2).\n"
    if "let aorusPluginTitleLimit =" not in source:
        start = source.index(marker)
        end = source.index("            if let badgeText", start)
        normal = source[start:end].split("            let titleSize = self.title.update(\n", 1)[1]
        source = source[:start] + marker + '''            let titleFont = component.isSelected ? Font.semibold(10.0) : Font.medium(10.0)
            let titleSize: CGSize
            if let pluginTitle = component.item.aorusPluginTitle {
                self.title.view?.removeFromSuperview()
                let aorusPluginTitleLimit = max(0.0, availableSize.width - 6.0)
                // The lens overlays two color variants. Matching metrics and phase keep the same letters under its edge.
                let pluginTitleFont = Font.medium(10.0)
                if component.isUnconstrained {
                    titleSize = CGSize(width: AorusPluginTabTitleView.measure(pluginTitle, font: pluginTitleFont, available: aorusPluginTitleLimit), height: ceil(pluginTitleFont.lineHeight))
                } else if component.showsTitle && !component.isSearchActive && aorusPluginTitleLimit > 0.0 && !pluginTitle.isEmpty {
                    let viewport: AorusPluginTabTitleView
                    if let current = self.aorusPluginTitleView {
                        viewport = current
                    } else {
                        viewport = AorusPluginTabTitleView(frame: .zero)
                        self.aorusPluginTitleView = viewport
                        self.contextContainerView.contentView.addSubview(viewport)
                    }
                    let color = (component.isSelected && component.tintSelectedItem) ? component.theme.rootController.tabBar.selectedTextColor : unselectedColor
                    titleSize = viewport.update(text: pluginTitle, font: pluginTitleFont, color: color, available: aorusPluginTitleLimit, motionEpoch: component.item.aorusPluginTitleEpoch)
                    let inset: CGFloat = component.isSystemLayout ? 7.0 : 8.0
                    viewport.frame = CGRect(x: floor((availableSize.width - titleSize.width) * 0.5), y: availableSize.height - inset - titleSize.height, width: titleSize.width, height: titleSize.height)
                } else {
                    self.aorusPluginTitleView?.removeFromSuperview()
                    self.aorusPluginTitleView = nil
                    titleSize = .zero
                }
            } else {
                self.aorusPluginTitleView?.removeFromSuperview()
                self.aorusPluginTitleView = nil
                titleSize = self.title.update(
''' + "".join("    " + line if line.strip() else line for line in normal.rstrip().splitlines(keepends=True)) + '''
            }

''' + source[end:]
    modern.write_text(source)

    classic = tg / "submodules/TabBarUI/Sources/TabBarNode.swift"
    source = classic.read_text()
    source = edit(source, "imageMode: Bool, centered: Bool = false) -> (UIImage, CGFloat) {", "imageMode: Bool, centered: Bool = false, aorusPluginTitleWidth: CGFloat? = nil) -> (UIImage, CGFloat) {", "bitmap reservation for live tab titles")
    source = edit(source, "    let titleSize = (title as NSString).boundingRect(", "    let titleSize = aorusPluginTitleWidth.map { CGSize(width: $0, height: 0.0) } ?? (title as NSString).boundingRect(", "cap classic tab title bitmap")
    source = edit(source, "    if !imageMode {\n        if horizontal {", "    if !imageMode && aorusPluginTitleWidth == nil {\n        if horizontal {", "classic plugin text has a separate viewport")
    source = edit(source, "    let contextTextImageNode: ASImageNode\n", '''    let contextTextImageNode: ASImageNode
    var aorusPluginTabSlotWidth: CGFloat?
    private var aorusPluginTitleView: AorusPluginTabTitleView?
    private var aorusPluginTitleSize: CGSize = .zero
    private var aorusPluginTitleIconOffset: CGFloat?
    private var aorusPluginTitleInk: UIColor?
    private var aorusPluginTitleContextInk: UIColor?
    private var aorusPluginTitleExtracted = false

    func aorusUpdatePluginTitle(item: UITabBarItem, title: String, horizontal: Bool, centered: Bool, selected: Bool, ink: UIColor, contextInk: UIColor) -> CGFloat? {
        guard item.aorusIsPluginTab, !title.isEmpty, !centered else {
            self.aorusPluginTitleView?.removeFromSuperview()
            self.aorusPluginTitleView = nil
            return item.aorusIsPluginTab ? 0.0 : nil
        }
        let viewport: AorusPluginTabTitleView
        if let current = self.aorusPluginTitleView {
            viewport = current
        } else {
            viewport = AorusPluginTabTitleView(frame: .zero)
            self.aorusPluginTitleView = viewport
            self.extractedContainerNode.contentNode.view.addSubview(viewport)
        }
        let glyph = selected ? item.selectedImage : item.image
        let offset = horizontal ? floor((glyph?.size.width ?? 0.0) * 0.8) + 4.0 : 0.0
        let slot = self.aorusPluginTabSlotWidth ?? (AorusPluginTabTitleLayout.maximumWidth + offset + 6.0)
        let font = horizontal ? Font.regular(13.0) : Font.medium(10.0)
        self.aorusPluginTitleInk = ink
        self.aorusPluginTitleContextInk = contextInk
        self.aorusPluginTitleSize = viewport.update(text: title, font: font, color: self.aorusPluginTitleExtracted ? contextInk : ink, available: slot - offset - 6.0)
        self.aorusPluginTitleIconOffset = horizontal ? offset : nil
        self.aorusLayoutPluginTitle(size: self.bounds.size)
        return self.aorusPluginTitleSize.width
    }

    func aorusLayoutPluginTitle(size: CGSize) {
        guard let viewport = self.aorusPluginTitleView else { return }
        let titleSize = self.aorusPluginTitleSize
        let x = self.aorusPluginTitleIconOffset ?? floorToScreenPixels((size.width - titleSize.width) * 0.5)
        let y = self.aorusPluginTitleIconOffset == nil ? size.height - titleSize.height - 1.0 : floor((size.height - titleSize.height) * 0.5)
        viewport.frame = CGRect(origin: CGPoint(x: x, y: y), size: titleSize)
    }
''', "classic plugin title viewport")
    source = edit(source, "            transition.updateAlpha(node: strongSelf.textImageNode, alpha: isExtracted ? 0.0 : 1.0)\n", '''            transition.updateAlpha(node: strongSelf.textImageNode, alpha: isExtracted ? 0.0 : 1.0)
            strongSelf.aorusPluginTitleExtracted = isExtracted
            if let ink = isExtracted ? strongSelf.aorusPluginTitleContextInk : strongSelf.aorusPluginTitleInk {
                strongSelf.aorusPluginTitleView?.setInk(ink)
            }
''', "classic extracted title ink")
    selected = "            if let selectedIndex = self.selectedIndex, selectedIndex == {index} {{\n"
    for index, indent in (("i", "            "), ("index", "            ")):
        title = ('AorusTabBarSettings.current.title(item.item.title, selected: self.selectedIndex == ' + index
                 + ', hideAll: !AorusOldInterface.isEnabled && AorusProtectedAccess.boolPreference("aorusgram_hide_tab_titles"))')
        replacement = f"{indent}let renderedTitle = {title}\n"
        replacement += f"{indent}let aorusSelected = self.selectedIndex == {index}\n"
        replacement += f"{indent}let aorusTitleInk = aorusSelected ? self.theme.rootController.tabBar.selectedTextColor : self.theme.rootController.tabBar.textColor\n"
        replacement += f"{indent}let aorusPluginTitleWidth = node.aorusUpdatePluginTitle(item: item.item, title: renderedTitle, horizontal: self.horizontal, centered: self.centered, selected: aorusSelected, ink: aorusTitleInk, contextInk: self.theme.contextMenu.extractedContentTintColor)\n"
        source = edit(source, selected.format(index=index), replacement + selected.format(index=index), f"prepare classic plugin title ({index})")
        lines = source.splitlines(keepends=True)
        matched = [n for n, line in enumerate(lines) if "tabBarItemImage(" in line and title in line]
        if matched:
            if len(matched) != 8:
                raise RuntimeError(f"Classic tab title rendering changed ({index})")
            for n in matched:
                lines[n] = lines[n].replace(title, "renderedTitle").replace("centered: self.centered)", "centered: self.centered, aorusPluginTitleWidth: aorusPluginTitleWidth)")
            source = "".join(lines)
    source = edit(source, "                let nodeSize = node.aorusTitleImage?.size ?? CGSize()\n", '''                if container.item.aorusIsPluginTab, node.aorusPluginTabSlotWidth != distanceBetweenNodes,
                   let index = self.tabBarNodeContainers.firstIndex(where: { $0 === container }) {
                    node.aorusPluginTabSlotWidth = distanceBetweenNodes
                    self.updateNodeImage(index, layout: false)
                }
                let nodeSize = node.aorusTitleImage?.size ?? CGSize()
''', "retain independent classic tab widths")
    source = edit(source, "                node.textImageNode.frame = CGRect(origin: CGPoint(), size: nodeFrame.size)\n", '''                node.textImageNode.frame = CGRect(origin: CGPoint(), size: nodeFrame.size)
                node.aorusLayoutPluginTitle(size: nodeFrame.size)
''', "position classic title viewport in its slot")
    classic.write_text(source)
