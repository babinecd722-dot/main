"""The old interface: Telegram as version 12.0 drew it, before the glass redesign.

Telegram 12.0 (release-12.0, September 2025) had no glass. 12.9.2 still carries what it was
drawn with, and this puts it back wherever the switch in AorusGram -> Interface is on
(Display/AorusOldInterface.swift, read once at launch):

  * Navigation bars: the classic bar, blurred, with its separator, plain text and icon
    buttons and the classic back arrow. Telegram builds every bar's theme through two
    initialisers; the classic style is chosen before the colours are, so the buttons take
    the accent colour as they did in 12.0 rather than the grey the glass capsules hold.
    Lists of settings, chats and the calls are 44 points tall again, 56 in an upright sheet,
    with the chat's avatar where 12.0 put it; sheets are rounded by 10 points.
  * Icons: the 39 that 12.9.2 redrew are served as 12.0 drew them, from an AorusClassic
    folder of the asset catalogue that AppBundle's lookup tries first.
  * The tab bar: Telegram's own classic TabBarNode, which 12.9.2 still compiles but no longer
    shows, full width along the bottom edge with its separator, and the classic toolbar for
    edit mode. Long-pressing a tab opens the same menu as before: the menu lifts a view of
    the tab out of the bar and puts it back.
  * Lists: grouped sections with 12.0's corner radius of 11 points instead of 26; the search
    field above a list 36 points tall, rounded by 10.5.
  * The message field: the full-width panel behind it, blurred, with a separator, and the
    attach, microphone and expand buttons as plain icons on it; the field itself in the
    theme's input colour with 12.0's hairline round it.
  * Long-press menus: 12.0's rows, the title 16 points in and the icon on the right, a
    hairline between rows and the same hairline between groups, the pressed row lit in the
    theme's colour, the menu in the theme's menu colour over a blur.
  * Tabs: folder and profile tabs with 12.0's accent line under the chosen one, the profile's
    strip full width with its line; the scroll-down buttons in a chat as 12.0's circles.
  * Searches inside a bar, the new alerts, toasts, the chat list's edit toolbar and the
    buttons under a profile's name are drawn as 12.0 drew them.
  * Components Telegram still draws two ways take their pre-glass way: settings rows (11
    points of padding, full-width separators), search fields in their modern style, the
    attachment menu, the media, location and contact pickers, the reaction bar, sheets,
    list sections, tab selectors, buttons; lists inset from 375 points as before, and the
    toolbar under a list is the full-width one again.
  * Plain alerts are 12.0's alert, which is still compiled.
  * Headers: no capsule round a chat's title or the chat list's and a profile's buttons,
    which take the accent colour again; 12.0's back arrow; the chat list's blurred bar with
    its line; the pinned-message panels full width under the bar; menus rounded by 14 points
    with the pressed row lit edge to edge.
  * Every remaining pane of glass is a 12.0 panel: the theme's panel colour over a blur
    (Display/AorusGlassStyle.swift). Action sheets and the small menu over text, which 12.9.2
    still draws as 12.0 did, are left to Telegram.

Every edit is guarded by AorusOldInterface.isEnabled, so with the switch off Telegram draws
exactly what it draws today. Anchors are those of the patched tree; a missing one raises.
"""
import shutil
import re
from pathlib import Path

MARK = "AorusGram: old interface"


def _read(path: Path) -> str:
    if not path.is_file():
        raise RuntimeError(f"OldInterface: {path.name} is missing")
    return path.read_text(encoding="utf-8")


def _replace(text: str, old: str, new: str, label: str, count: int = 1) -> str:
    found = text.count(old)
    if found != count:
        raise RuntimeError(f"OldInterface: {label}: expected {count} anchor(s), got {found}")
    return text.replace(old, new)


def _line_edit(text: str, required: tuple, old: str, new: str, label: str, comment: str = "") -> str:
    """Change `old` to `new` on the one line that holds every one of `required` and `old`.

    For a call whose other arguments a Telegram update reworded: what this edit is about stays
    the same, and the line is found by what it is rather than by every word on it.
    """
    lines = text.split("\n")
    # A second run leaves it alone: the line already says `new`.
    if sum(1 for line in lines if new in line and all(r in line for r in required)) == 1:
        return text
    hits = [i for i, line in enumerate(lines) if old in line and all(r in line for r in required)]
    if len(hits) != 1:
        raise RuntimeError(f"OldInterface: {label}: expected 1 line, got {len(hits)}")
    i = hits[0]
    indent = lines[i][: len(lines[i]) - len(lines[i].lstrip())]
    lines[i] = lines[i].replace(old, new, 1)
    if comment:
        lines.insert(i, indent + comment)
    return "\n".join(lines)


def _imports_display(text: str) -> bool:
    return text.startswith("import Display\n") or "\nimport Display\n" in text


def _edit(text: str, old: str, new: str, label: str, count: int = 1) -> str:
    """One edit that a second run leaves alone: once `new` is in, it is not put in again."""
    if new in text:
        return text
    # Classic constructor arguments are normalized before they are stored. That
    # extra line must not make an already installed style patch look absent.
    normalized = re.sub(r"^[ \t]*let (?:glass|isGlass|style|systemStyle|fieldStyle) = [^\n]* // AorusGram: classic components\n", "", text, flags=re.MULTILINE)
    if new in normalized:
        return text
    # Runtime entitlement rewriting runs after classic rendering. Recognize
    # that completed form when this patch is replayed; never restore raw flags.
    from aorus_feature_access import rewrite_preferences
    for ui in (False, True):
        protected_new = rewrite_preferences(new, ui=ui)
        if protected_new != new and protected_new in normalized:
            return text
        protected_old = rewrite_preferences(old, ui=ui)
        if protected_old != old and protected_old in text:
            return _replace(text, protected_old, protected_new, label, count)
    return _replace(text, old, new, label, count)


_CLASSIC_THEME_INIT = (
    "        let theme = rootControllerTheme.rootController.navigationBar\n"
    "        let buttonColor = rootControllerTheme.chat.inputPanel.panelControlColor\n"
    "        let badgeTextColor: UIColor = rootControllerTheme.overallDarkAppearance ? .black : rootControllerTheme.list.itemCheckColors.foregroundColor\n"
    "        self.init(overallDarkAppearance: rootControllerTheme.overallDarkAppearance, buttonColor: buttonColor, disabledButtonColor: buttonColor.withMultipliedAlpha(0.5), primaryTextColor: theme.primaryTextColor, badgeBackgroundColor: hideBadge ? .clear : buttonColor, badgeTextColor: hideBadge ? .clear : badgeTextColor, "
)
_CLASSIC_THEME_INIT_NEW = (
    "        let theme = rootControllerTheme.rootController.navigationBar\n"
    "        // " + MARK + ": the classic bar's buttons take the accent colour, as 12.0's did, where\n"
    "        // the glass capsules hold the panel control grey; its badge is the theme's.\n"
    "        let aorusClassic = AorusOldInterface.isEnabled && !aorusUsesNativeAppearance\n"
    "        let buttonColor = aorusClassic ? theme.buttonColor : rootControllerTheme.chat.inputPanel.panelControlColor\n"
    "        let badgeTextColor: UIColor = aorusClassic ? theme.badgeTextColor : (rootControllerTheme.overallDarkAppearance ? .black : rootControllerTheme.list.itemCheckColors.foregroundColor)\n"
    "        self.init(overallDarkAppearance: rootControllerTheme.overallDarkAppearance, buttonColor: buttonColor, disabledButtonColor: aorusClassic ? theme.disabledButtonColor : buttonColor.withMultipliedAlpha(0.5), primaryTextColor: theme.primaryTextColor, badgeBackgroundColor: hideBadge ? .clear : (aorusClassic ? theme.badgeBackgroundColor : buttonColor), badgeTextColor: hideBadge ? .clear : badgeTextColor, "
)

# Screens whose bar 12.0 drew without its panel or without its line, which 13.1.1 no longer
# says through the bar's theme: (file, anchor, replacement).
_CLASSIC_BAR_SITES = (
    ("submodules/ItemListUI/Sources/ItemListController.swift",
     "NavigationBarTheme(rootControllerTheme: presentationData.theme), strings: NavigationBarStrings(presentationStrings: presentationData.strings)))\n",
     "NavigationBarTheme(rootControllerTheme: presentationData.theme).aorusClassic(hidesBackground: hideNavigationBarBackground), strings: NavigationBarStrings(presentationStrings: presentationData.strings))) // " + MARK + "\n"),
    ("submodules/ItemListUI/Sources/ItemListController.swift",
     "strongSelf.navigationBar?.updatePresentationData(NavigationBarPresentationData(theme: NavigationBarTheme(rootControllerTheme: strongSelf.presentationData.theme, edgeEffectColor: state.0.style == .blocks ? strongSelf.presentationData.theme.list.blocksBackgroundColor : strongSelf.presentationData.theme.list.plainBackgroundColor), strings:",
     "strongSelf.navigationBar?.updatePresentationData(NavigationBarPresentationData(theme: NavigationBarTheme(rootControllerTheme: strongSelf.presentationData.theme, edgeEffectColor: state.0.style == .blocks ? strongSelf.presentationData.theme.list.blocksBackgroundColor : strongSelf.presentationData.theme.list.plainBackgroundColor).aorusClassic(hidesBackground: strongSelf.hideNavigationBarBackground), strings:"),
    ("submodules/PasswordSetupUI/Sources/SetupTwoStepVerificationController.swift",
     "        let navigationBarTheme = NavigationBarTheme(rootControllerTheme: self.presentationData.theme, edgeEffectColor: .clear)\n",
     "        let navigationBarTheme = NavigationBarTheme(rootControllerTheme: self.presentationData.theme, edgeEffectColor: .clear).aorusClassic(hidesBackground: true) // " + MARK + "\n"),
    ("submodules/PasswordSetupUI/Sources/TwoFactorAuthSplashScreen.swift",
     "        let navigationBarTheme = NavigationBarTheme(rootControllerTheme: self.presentationData.theme, edgeEffectColor: .clear)\n",
     "        let navigationBarTheme = NavigationBarTheme(rootControllerTheme: self.presentationData.theme, edgeEffectColor: .clear).aorusClassic(hidesBackground: true) // " + MARK + "\n"),
    ("submodules/PasswordSetupUI/Sources/TwoFactorAuthDataInputScreen.swift",
     "        let navigationBarTheme = NavigationBarTheme(rootControllerTheme: self.presentationData.theme, edgeEffectColor: .clear)\n",
     "        let navigationBarTheme = NavigationBarTheme(rootControllerTheme: self.presentationData.theme, edgeEffectColor: .clear).aorusClassic(hidesBackground: true) // " + MARK + "\n"),
    ("submodules/LocationUI/Sources/LocationPickerController.swift",
     "        let navigationBarPresentationData = NavigationBarPresentationData(theme: NavigationBarTheme(rootControllerTheme: self.presentationData.theme, edgeEffectColor: style == .glass ? .clear : nil), strings:",
     "        let navigationBarPresentationData = NavigationBarPresentationData(theme: NavigationBarTheme(rootControllerTheme: self.presentationData.theme, edgeEffectColor: style == .glass ? .clear : nil).aorusClassic(hidesBackground: style == .glass, hidesSeparator: true), strings:"),
    ("submodules/LocationUI/Sources/LocationPickerController.swift",
     "            let navigationBarPresentationData = NavigationBarPresentationData(theme: NavigationBarTheme(rootControllerTheme: strongSelf.presentationData.theme, edgeEffectColor: style == .glass ? .clear : nil), strings:",
     "            let navigationBarPresentationData = NavigationBarPresentationData(theme: NavigationBarTheme(rootControllerTheme: strongSelf.presentationData.theme, edgeEffectColor: style == .glass ? .clear : nil).aorusClassic(hidesBackground: style == .glass, hidesSeparator: true), strings:"),
    # The gallery's bar: 12.0's translucent black panel with its dark line, without blur.
    ("submodules/GalleryUI/Sources/GalleryController.swift",
     "accentButtonColor: .white, accentDisabledButtonColor: .white, accentForegroundColor: .black)\n",
     "accentButtonColor: .white, accentDisabledButtonColor: .white, accentForegroundColor: .black).aorusClassic(background: UIColor(white: 0.0, alpha: 0.6), separator: UIColor(white: 0.0, alpha: 0.8), enableBlur: false) // " + MARK + "\n"),
)


def _patch_navigation_bars(tg: Path) -> None:
    """Use the classic bar by default in the old interface.

    Telegram 13.1.1 has one bar, NavigationBarNode's glass capsules; the classic one 12.0 drew went
    with 13.0's NavigationBarImpl. AorusClassicNavigationBar (Display) is that bar carried over, and
    the app's factory hands it out while the old interface is on. The panel, its line and the
    accent of the buttons travel on the bar's theme, which no longer has them of its own.
    """
    bar = tg / "submodules/Display/Source/NavigationBar.swift"
    text = _read(bar)
    text = _edit(
        text,
        "    public let glassTintColor: UIColor?\n",
        "    public let glassTintColor: UIColor?\n"
        "    // " + MARK + ": the classic bar's panel, its line and its blur (AorusClassicNavigationBar).\n"
        "    // Nil draws none: a theme a screen builds itself for a bar over its own header.\n"
        "    public var aorusClassicBackgroundColor: UIColor?\n"
        "    public var aorusClassicSeparatorColor: UIColor?\n"
        "    public var aorusClassicEnableBlur: Bool = true\n",
        "classic bar colours",
    )
    text = _edit(
        text,
        "    public init(theme: NavigationBarTheme, strings: NavigationBarStrings) {\n"
        "        self.theme = theme\n        self.strings = strings\n",
        "    public let aorusUsesNativeAppearance: Bool\n\n"
        "    public init(theme: NavigationBarTheme, strings: NavigationBarStrings, aorusUsesNativeAppearance: Bool = false) {\n"
        "        self.theme = theme\n        self.strings = strings\n"
        "        self.aorusUsesNativeAppearance = aorusUsesNativeAppearance\n",
        "per-screen navigation appearance",
    )
    bar.write_text(text, encoding="utf-8")

    themes = tg / "submodules/TelegramPresentationData/Sources/ComponentsThemes.swift"
    text = _read(themes)
    text = _edit(
        text,
        "convenience init(rootControllerTheme: PresentationTheme, hideBadge: Bool = false, edgeEffectColor: UIColor? = nil, glassStyle: NavigationBar.GlassStyle = .default)",
        "convenience init(rootControllerTheme: PresentationTheme, hideBadge: Bool = false, edgeEffectColor: UIColor? = nil, glassStyle: NavigationBar.GlassStyle = .default, aorusUsesNativeAppearance: Bool = false)",
        "per-screen navigation theme",
    )
    text = _edit(text, _CLASSIC_THEME_INIT, _CLASSIC_THEME_INIT_NEW, "navigation bar theme")
    text = _edit(
        text,
        "accentForegroundColor: rootControllerTheme.list.itemCheckColors.foregroundColor, glassStyle: glassStyle)\n    }\n}\n",
        "accentForegroundColor: rootControllerTheme.list.itemCheckColors.foregroundColor, glassStyle: glassStyle)\n"
        "        self.aorusClassicBackgroundColor = theme.blurredBackgroundColor\n"
        "        self.aorusClassicSeparatorColor = theme.separatorColor\n"
        "    }\n}\n",
        "navigation bar classic panel",
    )
    for signature, arguments, ending in (
        ("presentationData: PresentationData, glassStyle: NavigationBar.GlassStyle = .default", "glassStyle: glassStyle", ""),
        ("presentationData: PresentationData, hideBackground: Bool, hideBadge: Bool, glassStyle: NavigationBar.GlassStyle = .default, edgeEffectColor: UIColor? = nil",
         "hideBadge: hideBadge, edgeEffectColor: hideBackground ? .clear : edgeEffectColor, glassStyle: glassStyle", ".aorusClassic(hidesBackground: hideBackground)"),
    ):
        body = f"\n        self.init(theme: NavigationBarTheme(rootControllerTheme: presentationData.theme, {arguments}"
        strings = ", strings: NavigationBarStrings(presentationStrings: presentationData.strings)"
        text = _edit(
            text,
            f"    convenience init({signature}) {{" + body + ")" + strings + ")\n",
            f"    convenience init({signature}, aorusUsesNativeAppearance: Bool = false) {{" + body
            + ", aorusUsesNativeAppearance: aorusUsesNativeAppearance)" + ending + strings
            + ", aorusUsesNativeAppearance: aorusUsesNativeAppearance)\n",
            "navigation presentation preserves the screen appearance",
        )
    themes.write_text(text, encoding="utf-8")

    for rel in ("submodules/TelegramUI/Sources/AppDelegate.swift", "submodules/TelegramUI/Components/ShareExtensionContext/Sources/ShareExtensionContext.swift"):
        path = tg / rel
        text = _read(path)
        text = _edit(
            text,
            "        defaultNavigationBarImpl = { presentationData in\n"
            "            return NavigationBarNode(presentationData: presentationData)\n"
            "        }\n",
            "        defaultNavigationBarImpl = { presentationData in\n"
            "            // " + MARK + ": use a classic bar unless the screen requests its native appearance.\n"
            "            if AorusOldInterface.isEnabled && !presentationData.aorusUsesNativeAppearance {\n"
            "                return AorusClassicNavigationBar(presentationData: presentationData)\n"
            "            }\n"
            "            return NavigationBarNode(presentationData: presentationData)\n"
            "        }\n",
            f"{path.name} classic bar factory",
        )
        if path.name == "AppDelegate.swift":
            anchor = (
                "        defaultNavigationExpansionRenderer = { source, destination, operation in\n"
                "            return NavigationExpansionRendererImpl.make(source: source, destination: destination, operation: operation)\n"
                "        }\n"
            )
            text = _edit(
                text,
                anchor,
                anchor
                + "        if AorusOldInterface.isEnabled {\n"
                "            // " + MARK + ": 12.0's bars slide with their screens and a profile opens as any\n"
                "            // screen does; the glass morph and the expansion have no classic form.\n"
                "            defaultNavigationBarTransitionRenderer = nil\n"
                "            defaultNavigationExpansionRenderer = nil\n"
                "        }\n",
                "classic bar transitions",
            )
        path.write_text(text, encoding="utf-8")

    for rel, old, new in _CLASSIC_BAR_SITES:
        path = tg / rel
        text = _read(path)
        if not _imports_display(text):
            raise RuntimeError(f"OldInterface: {path.name} does not import Display")
        text = _edit(text, old, new, f"{path.name} classic bar panel")
        path.write_text(text, encoding="utf-8")


def _classic_scroll_fade(indent: str, bar: str, alpha: str, threshold: str) -> str:
    """12.0's bar: its panel fades in over the first points a list scrolls under it."""
    i = indent
    return (
        f"{i}if AorusOldInterface.isEnabled {{\n"
        f"{i}    // " + MARK + ": 12.0's bar fades its panel in as the list scrolls under it.\n"
        f"{i}    var aorusPreviousValue: CGFloat?\n"
        f"{i}    if let previousContentOffset = strongSelf.previousContentOffset, case let .known(value) = previousContentOffset {{\n"
        f"{i}        aorusPreviousValue = value\n"
        f"{i}    }}\n"
        f"{i}    switch offset {{\n"
        f"{i}    case let .known(value):\n"
        f"{i}        let transition: ContainedViewLayoutTransition\n"
        f"{i}        if let aorusPreviousValue, value <= 0.0, aorusPreviousValue > {threshold} {{\n"
        f"{i}            transition = .animated(duration: 0.2, curve: .easeInOut)\n"
        f"{i}        }} else {{\n"
        f"{i}            transition = .immediate\n"
        f"{i}        }}\n"
        f"{i}        {bar}.setBackdropAlpha({alpha}, transition: transition)\n"
        f"{i}    case .unknown, .none:\n"
        f"{i}        {bar}.setBackdropAlpha(1.0, transition: .immediate)\n"
        f"{i}    }}\n"
        f"{i}}}\n"
    )


def _classic_clear_bar(indent: str, bar: str) -> str:
    return (f"{indent}if AorusOldInterface.isEnabled {{\n{indent}    {bar}.setBackdropAlpha(0.0, transition: .immediate) // " + MARK
            + f": 12.0's bar starts without its panel\n{indent}}}\n")


_ITEM_LIST_SCROLL_FADE = """            if AorusOldInterface.isEnabled {
                // AorusGram: old interface: 12.0's bar fades its panel in over the list's first 30
                // points; over a header item, and under an expanded search, it keeps none or all.
                if let navigationContentNode = strongSelf.navigationBar.contentNode, case .expansion = navigationContentNode.mode {
                    strongSelf.navigationBar.setBackdropAlpha(1.0, transition: .immediate)
                } else if strongSelf.headerItemNode != nil {
                    strongSelf.navigationBar.setBackdropAlpha(0.0, transition: .immediate)
                } else {
                    var aorusPreviousValue: CGFloat?
                    if let previousContentOffset = strongSelf.previousContentOffset {
                        if case let .known(value) = previousContentOffset {
                            aorusPreviousValue = value
                        } else {
                            aorusPreviousValue = 30.0
                        }
                    }
                    switch offset {
                    case let .known(value):
                        let transition: ContainedViewLayoutTransition
                        if let aorusPreviousValue, value <= 0.0, aorusPreviousValue >= 30.0 {
                            transition = .animated(duration: 0.2, curve: .easeInOut)
                        } else {
                            transition = .immediate
                        }
                        strongSelf.navigationBar.setBackdropAlpha(min(30.0, value) / 30.0, transition: transition)
                    case .unknown, .none:
                        strongSelf.navigationBar.setBackdropAlpha(1.0, transition: .immediate)
                    }
                }
            }
"""


def _patch_classic_backdrop(tg: Path) -> None:
    """Where 12.0's bar showed its panel only once a list scrolled under it.

    13.0 still made these calls on its classic bar; 13.1.1's glass bar has no panel to fade and
    the calls went with it. The classic bar has one, so the old interface makes them again.
    """
    sites = (
        ("submodules/ItemListUI/Sources/ItemListControllerNode.swift",
         "            strongSelf.contentOffsetChanged?(offset, inVoiceOver)\n",
         "            strongSelf.contentOffsetChanged?(offset, inVoiceOver)\n" + _ITEM_LIST_SCROLL_FADE),
        ("submodules/ItemListUI/Sources/ItemListControllerNode.swift",
         "    override open func didLoad() {\n        super.didLoad()\n",
         "    override open func didLoad() {\n        super.didLoad()\n" + _classic_clear_bar("        ", "self.navigationBar")),
        ("submodules/ItemListUI/Sources/ItemListController.swift",
         "                                    strongSelf.navigationBar?.setContentNode(tabsNavigationContentNode, animated: false)\n",
         "                                    strongSelf.navigationBar?.setContentNode(tabsNavigationContentNode, animated: false)\n"
         "                                    if AorusOldInterface.isEnabled {\n"
         "                                        strongSelf.navigationBar?.setBackdropAlpha(1.0, transition: .immediate) // " + MARK + ": the tabs sit on the panel\n"
         "                                    }\n"),
        ("submodules/CallListUI/Sources/CallListController.swift",
         "            self.controllerNode.navigationBar = self.navigationBar\n",
         "            self.controllerNode.navigationBar = self.navigationBar\n" + _classic_clear_bar("            ", "self.navigationBar?")),
        ("submodules/CallListUI/Sources/CallListControllerNode.swift",
         "            self.listNode.visibleContentOffsetChanged = { [weak self] offset, _ in\n                if let strongSelf = self {\n                    strongSelf.previousContentOffset = offset\n",
         "            self.listNode.visibleContentOffsetChanged = { [weak self] offset, _ in\n                if let strongSelf = self {\n"
         + _classic_scroll_fade("                    ", "strongSelf.navigationBar?", "min(30.0, value) / 30.0", "30.0")
         + "                    strongSelf.previousContentOffset = offset\n"),
        ("submodules/TelegramPermissionsUI/Sources/PermissionController.swift",
         "        self.displayNodeDidLoad()\n",
         "        self.displayNodeDidLoad()\n" + _classic_clear_bar("        ", "self.navigationBar?")),
        ("submodules/PasscodeUI/Sources/PasscodeSetupController.swift",
         "        self.displayNodeDidLoad()\n",
         "        self.displayNodeDidLoad()\n" + _classic_clear_bar("        ", "self.navigationBar?")),
        ("submodules/SettingsUI/Sources/Privacy and Security/PrivacyIntroController.swift",
         "        self.displayNodeDidLoad()\n",
         "        self.displayNodeDidLoad()\n" + _classic_clear_bar("        ", "self.navigationBar?")),
        ("submodules/PremiumUI/Sources/PremiumLimitsListScreen.swift",
         "            self.pagerView.addGestureRecognizer(UITapGestureRecognizer(target: self, action: #selector(self.pagerTapGesture(_:))))\n",
         "            self.pagerView.addGestureRecognizer(UITapGestureRecognizer(target: self, action: #selector(self.pagerTapGesture(_:))))\n"
         + _classic_clear_bar("            ", "self.controller?.navigationBar?")),
        ("submodules/TelegramUI/Components/PeerSelectionController/Sources/PeerSelectionControllerNode.swift",
         "                self.requirementsSeparatorNode?.isHidden = true\n\n                var emptyTitle: String\n",
         "                self.requirementsSeparatorNode?.isHidden = true\n"
         + _classic_clear_bar("                ", "self.navigationBar?")
         + "\n                var emptyTitle: String\n"),
        ("submodules/SettingsUI/Sources/Language Selection/LocalizationListController.swift",
         "                strongSelf.previousContentOffset = offset\n",
         _classic_scroll_fade("                ", "strongSelf.navigationBar?", "min(30.0, max(0.0, value - 54.0)) / 30.0", "30.0")
         + "                strongSelf.previousContentOffset = offset\n"),
        ("submodules/SettingsUI/Sources/Language Selection/LocalizationListController.swift",
         "        self.displayNodeDidLoad()\n",
         _classic_clear_bar("        ", "self.navigationBar?") + "        self.displayNodeDidLoad()\n"),
        ("submodules/TelegramUI/Components/Settings/WallpaperGridScreen/Sources/ThemeGridController.swift",
         "                strongSelf.previousContentOffset = offset\n",
         _classic_scroll_fade("                ", "strongSelf.navigationBar?", "min(30.0, max(0.0, value - 54.0)) / 30.0", "30.0")
         + "                strongSelf.previousContentOffset = offset\n"),
        ("submodules/TelegramUI/Components/Settings/WallpaperGridScreen/Sources/ThemeGridController.swift",
         "        self.displayNodeDidLoad()\n",
         _classic_clear_bar("        ", "self.navigationBar?") + "        self.displayNodeDidLoad()\n"),
        # A peer's colours scroll under the bar from 2 points, the app's from 30.
        ("submodules/TelegramUI/Components/Settings/WallpaperGridScreen/Sources/ThemeColorsGridController.swift",
         "                strongSelf.previousContentOffset = offset\n",
         "                let aorusTransitionOffset: CGFloat\n"
         "                if case .peer = strongSelf.mode {\n"
         "                    aorusTransitionOffset = 2.0\n"
         "                } else {\n"
         "                    aorusTransitionOffset = 30.0\n"
         "                }\n"
         + _classic_scroll_fade("                ", "strongSelf.navigationBar?", "min(aorusTransitionOffset, value) / aorusTransitionOffset", "aorusTransitionOffset")
         + "                strongSelf.previousContentOffset = offset\n"),
        ("submodules/TelegramUI/Components/Settings/WallpaperGridScreen/Sources/ThemeColorsGridController.swift",
         "        self.displayNodeDidLoad()\n",
         _classic_clear_bar("        ", "self.navigationBar?") + "        self.displayNodeDidLoad()\n"),
    )
    for rel, old, new in sites:
        path = tg / rel
        text = _read(path)
        if not _imports_display(text):
            raise RuntimeError(f"OldInterface: {path.name} does not import Display")
        # Telegram 13.2 makes the Premium limits list a component sheet with no navigation bar
        # (navigationBarAppearance: .none); 13.1.1's had none either, so there is no bar panel to
        # clear there.
        if rel.endswith("PremiumLimitsListScreen.swift") and old not in text and "navigationBarAppearance: .none" in text:
            continue
        text = _edit(text, old, new, f"{path.name} classic bar panel on scroll")
        path.write_text(text, encoding="utf-8")

    # The payment forms: no panel until the form scrolls.
    for name in ("BotCheckoutInfoControllerNode.swift", "BotCheckoutNativeCardEntryControllerNode.swift"):
        path = tg / "submodules/BotPaymentsUI/Sources" / name
        text = _read(path)
        text = _edit(
            text,
            "    override func didLoad() {\n        super.didLoad()\n",
            "    override func didLoad() {\n        super.didLoad()\n" + _classic_clear_bar("        ", "self.navigationBar?"),
            f"{name} classic bar panel",
        )
        text = _edit(
            text,
            "    func scrollViewDidScroll(_ scrollView: UIScrollView) {\n"
            "        guard !self.scrollNode.view.ignoreUpdateBounds else {\n"
            "            return\n"
            "        }\n",
            "    func scrollViewDidScroll(_ scrollView: UIScrollView) {\n"
            "        guard !self.scrollNode.view.ignoreUpdateBounds else {\n"
            "            return\n"
            "        }\n"
            "        if AorusOldInterface.isEnabled {\n"
            "            let value = scrollView.contentOffset.y + scrollView.contentInset.top\n"
            "            self.navigationBar?.setBackdropAlpha(min(30.0, value) / 30.0, transition: .immediate) // " + MARK + "\n"
            "        }\n",
            f"{name} classic bar panel on scroll",
        )
        path.write_text(text, encoding="utf-8")


def _patch_list_corners(tg: Path) -> None:
    path = tg / "submodules/TelegramPresentationData/Sources/Resources/PresentationResourcesItemList.swift"
    text = _read(path)
    if MARK in text:
        return
    text = _replace(
        text,
        "                let cornerRadius: CGFloat = glass ? 26.0 : 11.0\n",
        "                // " + MARK + ": 12.0 rounded every grouped section by 11 points.\n"
        "                let cornerRadius: CGFloat = glass && !AorusOldInterface.isEnabled ? 26.0 : 11.0\n",
        "list corners",
    )
    path.write_text(text, encoding="utf-8")


# Components that Telegram draws two ways, with glass and the way they were drawn before it,
# keep their style in one place. Each site is the line that stores it with the lines either
# side, so that the right one of several is taken.
_LEGACY_STYLE_SITES = (
    ("submodules/AttachmentUI/Sources/AttachmentController.swift",
     "        self.updatedPresentationData = updatedPresentationData\n", "        self.style = style\n", "        self.chatLocation = chatLocation\n"),
    ("submodules/AttachmentUI/Sources/AttachmentPanel.swift",
     "        self.context = context\n", "        self.style = style\n", "        self.type = type\n"),
    ("submodules/AttachmentUI/Sources/AttachmentPanel.swift",
     "        self.context = context\n", "        self.panelStyle = style\n", "        self.updatedPresentationData = updatedPresentationData\n"),
    ("submodules/AccountContext/Sources/ContactSelectionController.swift",
     "        self.context = context\n", "        self.style = style\n", "        self.updatedPresentationData = updatedPresentationData\n"),
    ("submodules/MediaPickerUI/Sources/MediaPickerScreen.swift",
     "        self.updatedPresentationData = updatedPresentationData\n", "        self.style = style\n", "        self.warpContentsOnEdges = warpContentsOnEdges\n"),
    ("submodules/LocationUI/Sources/LocationPickerController.swift",
     "        self.context = context\n", "        self.style = style\n", "        self.mode = mode\n"),
    ("submodules/Components/SheetComponent/Sources/SheetComponent.swift",
     "        self.headerContent = headerContent\n", "        self.style = style\n", "        self.backgroundColor = backgroundColor\n"),
    ("submodules/TelegramUI/Components/MessageInputActionButtonComponent/Sources/MessageInputActionButtonComponent.swift",
     "        self.mode = mode\n", "        self.style = style\n", "        self.storyId = storyId\n"),
    ("submodules/TelegramUI/Components/TabSelectorComponent/Sources/TabSelectorComponent.swift",
     "        self.theme = theme\n", "        self.style = style\n", "        self.customLayout = customLayout\n"),
    ("submodules/TelegramUI/Components/Gifts/GiftItemComponent/Sources/GiftItemComponent.swift",
     "        self.context = context\n", "        self.style = style\n", "        self.theme = theme\n"),
    ("submodules/TelegramUI/Components/ListTextFieldItemComponent/Sources/ListTextFieldItemComponent.swift",
     "    ) {\n", "        self.style = style\n", "        self.theme = theme\n"),
    ("submodules/TelegramUI/Components/ListActionItemComponent/Sources/ListActionItemComponent.swift",
     "        self.theme = theme\n", "        self.style = style\n", "        self.background = background\n"),
    ("submodules/TelegramUI/Components/ListMultilineTextFieldItemComponent/Sources/ListMultilineTextFieldItemComponent.swift",
     "        self.externalState = externalState\n", "        self.style = style\n", "        self.context = context\n"),
    ("submodules/TelegramUI/Components/ButtonComponent/Sources/ButtonComponent.swift",
     "        ) {\n", "            self.style = style\n", "            self.color = color\n"),
)

# A section is drawn plainly too, and that it keeps.
_LEGACY_SECTION_SITES = (
    ("            self.theme = theme\n", "            self.style = style\n", "            self.isModal = isModal\n"),
    ("        self.theme = theme\n", "        self.style = style\n", "        self.background = background\n"),
)


def _patch_legacy_styles(tg: Path) -> None:
    by_file: dict[str, list] = {}
    for rel, before, line, after in _LEGACY_STYLE_SITES:
        indent = line[: len(line) - len(line.lstrip())]
        name = line.strip().split(" = ")[0]
        value = line.strip().split(" = ")[1]
        new_line = f"{indent}{name} = AorusOldInterface.isEnabled ? .legacy : {value} // {MARK}\n"
        by_file.setdefault(rel, []).append((before + line + after, before + new_line + after))
    section = "submodules/TelegramUI/Components/ListSectionComponent/Sources/ListSectionComponent.swift"
    for before, line, after in _LEGACY_SECTION_SITES:
        indent = line[: len(line) - len(line.lstrip())]
        new_line = f"{indent}self.style = AorusOldInterface.isEnabled && style == .glass ? .legacy : style // {MARK}\n"
        by_file.setdefault(section, []).append((before + line + after, before + new_line + after))
    # The search field: 12.0 drew it in its modern style, with its own icon and Cancel.
    # A field inside a header that brings its own capsule and close button stays as it is.
    by_file.setdefault("submodules/SearchBarNode/Sources/SearchBarNode.swift", []).append((
        "        self.fieldStyle = fieldStyle\n        self.forceSeparator = forceSeparator\n",
        "        self.fieldStyle = AorusOldInterface.isEnabled && (fieldStyle == .glass || fieldStyle == .inlineNavigation) ? .modern : fieldStyle // " + MARK + "\n"
        "        self.forceSeparator = forceSeparator\n",
    ))
    by_file.setdefault("submodules/SearchBarNode/Sources/SearchBarPlaceholderNode.swift", []).append((
        "    init(fieldStyle: SearchBarStyle, hasOwnGlassContainer: Bool) {\n        self.fieldStyle = fieldStyle\n",
        "    init(fieldStyle: SearchBarStyle, hasOwnGlassContainer: Bool) {\n"
        "        self.fieldStyle = AorusOldInterface.isEnabled && (fieldStyle == .glass || fieldStyle == .inlineNavigation) ? .modern : fieldStyle // " + MARK + "\n",
    ))
    # The large buttons: no glass sheen, no room left for it.
    by_file.setdefault("submodules/SolidRoundedButtonNode/Sources/SolidRoundedButtonNode.swift", []).append((
        "        self.glass = glass\n        self.glassInset = glassInset\n",
        "        self.glass = glass && !AorusOldInterface.isEnabled // " + MARK + "\n"
        "        self.glassInset = glassInset && !AorusOldInterface.isEnabled\n",
    ))
    # The reaction bar over a menu reads its style straight from the argument.
    reaction_init = (
        "    public init(context: AccountContext, animationCache: AnimationCache, presentationData: PresentationData, style: Style = .legacy, items: [ReactionContextItem], selectedItems: Set<AnyHashable>, title: String? = nil, reactionsLocked: Bool, alwaysAllowPremiumReactions: Bool, allPresetReactionsAreAvailable: Bool, getEmojiContent: ((AnimationCache, MultiAnimationRenderer) -> Signal<EmojiPagerContentComponent, NoError>)?, isExpandedUpdated: @escaping (ContainedViewLayoutTransition) -> Void, requestLayout: @escaping (ContainedViewLayoutTransition) -> Void, requestUpdateOverlayWantsToBeBelowKeyboard: @escaping (ContainedViewLayoutTransition) -> Void) {\n"
    )
    by_file.setdefault("submodules/ReactionSelectionNode/Sources/ReactionContextNode.swift", []).append((
        reaction_init,
        reaction_init + "        let style: Style = AorusOldInterface.isEnabled ? .legacy : style // " + MARK + "\n",
    ))
    for rel, edits in by_file.items():
        path = tg / rel
        text = _read(path)
        if rel.endswith("ReactionContextNode.swift") and "        case legacy\n" not in text:
            # Telegram 13.2 dropped the legacy case (and 13.5 dropped isGlassStyle), but the
            # background node still draws the blurred bar when glass is nil: restore .legacy for OldInterface.
            legacy_edits = _REACTION_LEGACY_13_2 if "        self.isGlassStyle = true\n" in text else _REACTION_LEGACY_13_5
            edits = [(old, new) for old, new in edits if old != reaction_init] + legacy_edits
        if not _imports_display(text):
            raise RuntimeError(f"OldInterface: {path.name} does not import Display")
        for index, (old, new) in enumerate(edits):
            text = _edit(text, old, new, f"{path.name} style {index}")
        path.write_text(text, encoding="utf-8")


_REACTION_INIT_13_2 = (
    "    public init(context: AccountContext, animationCache: AnimationCache, presentationData: PresentationData, style: Style = .glass(isTinted: false), glassHasTail: Bool = true, items: [ReactionContextItem], selectedItems: Set<AnyHashable>, title: String? = nil, reactionsLocked: Bool, alwaysAllowPremiumReactions: Bool, allPresetReactionsAreAvailable: Bool, getEmojiContent: ((AnimationCache, MultiAnimationRenderer) -> Signal<EmojiPagerContentComponent, NoError>)?, isExpandedUpdated: @escaping (ContainedViewLayoutTransition) -> Void, requestLayout: @escaping (ContainedViewLayoutTransition) -> Void, requestUpdateOverlayWantsToBeBelowKeyboard: @escaping (ContainedViewLayoutTransition) -> Void) {\n"
)
_REACTION_LEGACY_13_2 = [
    (
        "    public enum Style {\n        case glass(isTinted: Bool)\n    }\n",
        "    public enum Style {\n"
        "        case glass(isTinted: Bool)\n"
        "        case legacy // " + MARK + ": 12.0's blurred bar, which the background node still draws\n"
        "    }\n",
    ),
    (
        _REACTION_INIT_13_2,
        _REACTION_INIT_13_2 + "        let style: Style = AorusOldInterface.isEnabled ? .legacy : style // " + MARK + "\n",
    ),
    (
        "        let backgroundGlassParams: ReactionContextBackgroundNode.GlassParams\n"
        "        switch style {\n"
        "        case let .glass(isTinted):\n"
        "            backgroundGlassParams = ReactionContextBackgroundNode.GlassParams(isDark: presentationData.theme.overallDarkAppearance, isTinted: isTinted, hasTail: glassHasTail)\n"
        "        }\n"
        "        self.isGlassStyle = true\n",
        "        let backgroundGlassParams: ReactionContextBackgroundNode.GlassParams?\n"
        "        switch style {\n"
        "        case let .glass(isTinted):\n"
        "            backgroundGlassParams = ReactionContextBackgroundNode.GlassParams(isDark: presentationData.theme.overallDarkAppearance, isTinted: isTinted, hasTail: glassHasTail)\n"
        "        case .legacy:\n"
        "            backgroundGlassParams = nil // " + MARK + "\n"
        "        }\n"
        "        self.isGlassStyle = backgroundGlassParams != nil\n",
    ),
]
_REACTION_LEGACY_13_5 = _REACTION_LEGACY_13_2[:2] + [
    (
        "        let backgroundGlassParams: ReactionContextBackgroundNode.GlassParams\n"
        "        switch style {\n"
        "        case let .glass(isTinted):\n"
        "            backgroundGlassParams = ReactionContextBackgroundNode.GlassParams(isDark: presentationData.theme.overallDarkAppearance, isTinted: isTinted, hasTail: glassHasTail)\n"
        "        }\n",
        "        let backgroundGlassParams: ReactionContextBackgroundNode.GlassParams?\n"
        "        switch style {\n"
        "        case let .glass(isTinted):\n"
        "            backgroundGlassParams = ReactionContextBackgroundNode.GlassParams(isDark: presentationData.theme.overallDarkAppearance, isTinted: isTinted, hasTail: glassHasTail)\n"
        "        case .legacy:\n"
        "            backgroundGlassParams = nil // " + MARK + "\n"
        "        }\n",
    ),
]


def _patch_item_lists(tg: Path) -> None:
    # Every row of a settings list keeps whether it is drawn with glass; 12.0 had only the
    # rows that are now called legacy: 11 points of padding, separators the full width.
    root = tg / "submodules"
    for path in sorted(root.rglob("*.swift")):
        text = path.read_text(encoding="utf-8")
        if "self.systemStyle = systemStyle\n" not in text:
            continue
        if "ItemListSystemStyle" not in text or not _imports_display(text):
            raise RuntimeError(f"OldInterface: {path.name} keeps a style that is not a list style")
        text = text.replace(
            "self.systemStyle = systemStyle\n",
            "self.systemStyle = AorusOldInterface.isEnabled ? .legacy : systemStyle // " + MARK + "\n",
        )
        path.write_text(text, encoding="utf-8")
    changed = sum(1 for path in root.rglob("*.swift") if "self.systemStyle = AorusOldInterface.isEnabled ? .legacy : systemStyle" in path.read_text(encoding="utf-8"))
    if changed < 50:
        raise RuntimeError(f"OldInterface: only {changed} list rows keep a style")

    # 12.0 inset and rounded its grouped lists from a width of 375 points, not 320.
    for rel in _ROUNDED_LIST_WIDTH_FILES:
        path = tg / "submodules" / rel
        text = _read(path)
        if "width >= 320.0" not in text:
            if "width >= (AorusOldInterface.isEnabled ? 375.0 : 320.0)" in text:
                continue
            raise RuntimeError(f"OldInterface: {path.name} no longer rounds lists from 320 points")
        if not _imports_display(text):
            raise RuntimeError(f"OldInterface: {path.name} does not import Display")
        text = text.replace("width >= 320.0", "width >= (AorusOldInterface.isEnabled ? 375.0 : 320.0)")
        path.write_text(text, encoding="utf-8")


_ITEM_LIST_CLASSIC_TOOLBAR = '''        if AorusOldInterface.isEnabled {
            // AorusGram: old interface: the toolbar under a list as 12.0 drew it, full width along
            // the bottom edge, with the list kept clear of it.
            if let toolbarItem = self.toolbarItem {
                var tabBarHeight: CGFloat
                let bottomInset: CGFloat = insets.bottom
                if !layout.safeInsets.left.isZero {
                    tabBarHeight = 34.0 + bottomInset
                    insets.bottom += 34.0
                } else {
                    tabBarHeight = 49.0 + bottomInset
                    insets.bottom += 49.0
                }
                let toolbarFrame = CGRect(origin: CGPoint(x: 0.0, y: layout.size.height - tabBarHeight), size: CGSize(width: layout.size.width, height: tabBarHeight))
                if let toolbarNode = self.aorusToolbarNode {
                    transition.updateFrame(node: toolbarNode, frame: toolbarFrame)
                    toolbarNode.updateLayout(size: toolbarFrame.size, leftInset: layout.safeInsets.left, rightInset: layout.safeInsets.right, additionalSideInsets: layout.additionalInsets, bottomInset: layout.intrinsicInsets.bottom, toolbar: toolbarItem.toolbar, transition: transition)
                } else if let theme = self.theme {
                    let toolbarNode = ToolbarNode(theme: ToolbarTheme(rootControllerTheme: theme), displaySeparator: true)
                    toolbarNode.frame = toolbarFrame
                    toolbarNode.updateLayout(size: toolbarFrame.size, leftInset: layout.safeInsets.left, rightInset: layout.safeInsets.right, additionalSideInsets: layout.additionalInsets, bottomInset: layout.intrinsicInsets.bottom, toolbar: toolbarItem.toolbar, transition: .immediate)
                    self.addSubnode(toolbarNode)
                    self.aorusToolbarNode = toolbarNode
                    if case let .animated(duration, curve) = transition {
                        toolbarNode.layer.animatePosition(from: CGPoint(x: 0.0, y: toolbarFrame.height), to: CGPoint(), duration: duration, mediaTimingFunction: curve.mediaTimingFunction, additive: true)
                    }
                }
                self.aorusToolbarNode?.left = {
                    toolbarItem.actions[0].action()
                }
                self.aorusToolbarNode?.right = {
                    if toolbarItem.actions.count == 2 {
                        toolbarItem.actions[1].action()
                    } else if toolbarItem.actions.count == 3 {
                        toolbarItem.actions[2].action()
                    }
                }
                self.aorusToolbarNode?.middle = {
                    if toolbarItem.actions.count == 1 {
                        toolbarItem.actions[0].action()
                    } else if toolbarItem.actions.count == 3 {
                        toolbarItem.actions[1].action()
                    }
                }
            } else if let toolbarNode = self.aorusToolbarNode {
                self.aorusToolbarNode = nil
                if case let .animated(duration, curve) = transition {
                    toolbarNode.layer.animatePosition(from: CGPoint(), to: CGPoint(x: 0.0, y: toolbarNode.frame.size.height), duration: duration, mediaTimingFunction: curve.mediaTimingFunction, removeOnCompletion: false, additive: true, completion: { [weak toolbarNode] _ in
                        toolbarNode?.removeFromSupernode()
                    })
                } else {
                    toolbarNode.removeFromSupernode()
                }
            }
        } else if let toolbarData = self.toolbarItem, let theme = self.theme {
'''


def _patch_item_list_toolbar(tg: Path) -> None:
    path = tg / "submodules/ItemListUI/Sources/ItemListControllerNode.swift"
    text = _read(path)
    text = _edit(
        text,
        "    private var toolbar: ComponentView<Empty>?\n",
        "    private var toolbar: ComponentView<Empty>?\n"
        "    // " + MARK + ": the classic toolbar under a list.\n"
        "    private var aorusToolbarNode: ToolbarNode?\n",
        "list toolbar field",
    )
    text = _edit(
        text,
        "        if let toolbarData = self.toolbarItem, let theme = self.theme {\n"
        "            var panelsBottomInset: CGFloat = layout.insets(options: []).bottom\n",
        _ITEM_LIST_CLASSIC_TOOLBAR + "            var panelsBottomInset: CGFloat = layout.insets(options: []).bottom\n",
        "list toolbar",
    )
    path.write_text(text, encoding="utf-8")



_CHAT_LIST_CLASSIC_TOOLBAR = '''        if AorusOldInterface.isEnabled {
            // AorusGram: old interface: the toolbar of an edited chat list as 12.0 drew it, full
            // width along the bottom edge, with the list kept clear of it.
            if let toolbar = self.toolbarData {
                var tabBarHeight: CGFloat
                var options: ContainerViewLayoutInsetOptions = []
                if layout.metrics.widthClass == .regular {
                    options.insert(.input)
                }
                var heightInset: CGFloat = 0.0
                if case .forum = self.location {
                    heightInset = 4.0
                }
                let bottomInset: CGFloat = layout.insets(options: options).bottom
                if !layout.safeInsets.left.isZero {
                    tabBarHeight = 34.0 + bottomInset
                    insets.bottom += 34.0
                } else {
                    tabBarHeight = 49.0 - heightInset + bottomInset
                    insets.bottom += 49.0 - heightInset
                }
                let toolbarFrame = CGRect(origin: CGPoint(x: 0.0, y: layout.size.height - tabBarHeight), size: CGSize(width: layout.size.width, height: tabBarHeight))
                if let toolbarNode = self.aorusToolbarNode {
                    transition.updateFrame(node: toolbarNode, frame: toolbarFrame)
                    toolbarNode.updateLayout(size: toolbarFrame.size, leftInset: layout.safeInsets.left, rightInset: layout.safeInsets.right, additionalSideInsets: layout.additionalInsets, bottomInset: bottomInset, toolbar: toolbar, transition: transition)
                } else {
                    let toolbarNode = ToolbarNode(theme: ToolbarTheme(rootControllerTheme: self.presentationData.theme), displaySeparator: true, left: { [weak self] in
                        self?.toolbarActionSelected?(.left)
                    }, right: { [weak self] in
                        self?.toolbarActionSelected?(.right)
                    }, middle: { [weak self] in
                        self?.toolbarActionSelected?(.middle)
                    })
                    toolbarNode.frame = toolbarFrame
                    toolbarNode.updateLayout(size: toolbarFrame.size, leftInset: layout.safeInsets.left, rightInset: layout.safeInsets.right, additionalSideInsets: layout.additionalInsets, bottomInset: bottomInset, toolbar: toolbar, transition: .immediate)
                    self.addSubnode(toolbarNode)
                    self.aorusToolbarNode = toolbarNode
                    if transition.isAnimated {
                        toolbarNode.layer.animateAlpha(from: 0.0, to: 1.0, duration: 0.2)
                    }
                }
            } else if let toolbarNode = self.aorusToolbarNode {
                self.aorusToolbarNode = nil
                transition.updateAlpha(node: toolbarNode, alpha: 0.0, completion: { [weak toolbarNode] _ in
                    toolbarNode?.removeFromSupernode()
                })
            }
        } else if let toolbarData = self.toolbarData {
'''


def _patch_chat_list_toolbar(tg: Path) -> None:
    path = tg / "submodules/ChatListUI/Sources/ChatListControllerNode.swift"
    text = _read(path)
    text = _edit(
        text,
        "    private var toolbar: ComponentView<Empty>?\n"
        "    var toolbarData: Toolbar?\n",
        "    private var toolbar: ComponentView<Empty>?\n"
        "    // " + MARK + ": the classic toolbar of an edited chat list.\n"
        "    private var aorusToolbarNode: ToolbarNode?\n"
        "    var toolbarData: Toolbar?\n",
        "chat list toolbar field",
    )
    text = _edit(
        text,
        "        if let toolbarData = self.toolbarData {\n"
        "            var panelsBottomInset: CGFloat = layout.insets(options: []).bottom\n",
        _CHAT_LIST_CLASSIC_TOOLBAR + "            var panelsBottomInset: CGFloat = layout.insets(options: []).bottom\n",
        "chat list toolbar",
    )
    text = _edit(
        text,
        "        self.backgroundColor = self.presentationData.theme.chatList.backgroundColor\n"
        "        \n"
        "        self.mainContainerNode.updatePresentationData(presentationData)\n",
        "        self.backgroundColor = self.presentationData.theme.chatList.backgroundColor\n"
        "        self.aorusToolbarNode?.updateTheme(ToolbarTheme(rootControllerTheme: presentationData.theme)) // " + MARK + "\n"
        "        \n"
        "        self.mainContainerNode.updatePresentationData(presentationData)\n",
        "chat list toolbar theme",
    )
    path.write_text(text, encoding="utf-8")

_CHAT_LIST_CLASSIC_BACKGROUND = '''            if AorusOldInterface.isEnabled {
                // AorusGram: old interface: 12.0's header, a blurred bar with a line under it,
                // bounded by its visible height, including the status bar and pull-down.
                let aorusVisibleHeight = visibleSize.height
                let aorusBackgroundView: BlurredBackgroundView
                let aorusSeparatorLayer: SimpleLayer
                if let current = self.aorusBackgroundView, let currentSeparator = self.aorusSeparatorLayer {
                    aorusBackgroundView = current
                    aorusSeparatorLayer = currentSeparator
                } else {
                    aorusBackgroundView = BlurredBackgroundView(color: component.theme.rootController.navigationBar.blurredBackgroundColor, enableBlur: !AorusMaxInterface.isEnabled)
                    aorusBackgroundView.isUserInteractionEnabled = false
                    aorusSeparatorLayer = SimpleLayer()
                    self.contentView.insertSubview(aorusBackgroundView, at: 0)
                    self.contentView.layer.insertSublayer(aorusSeparatorLayer, above: aorusBackgroundView.layer)
                    self.aorusBackgroundView = aorusBackgroundView
                    self.aorusSeparatorLayer = aorusSeparatorLayer
                }
                aorusBackgroundView.updateColor(color: component.theme.rootController.navigationBar.blurredBackgroundColor, transition: .immediate)
                aorusSeparatorLayer.backgroundColor = component.theme.rootController.navigationBar.separatorColor.cgColor
                let aorusBackgroundFrame = CGRect(origin: .zero, size: CGSize(width: currentLayout.size.width, height: aorusVisibleHeight))
                transition.setFrame(view: aorusBackgroundView, frame: aorusBackgroundFrame)
                aorusBackgroundView.update(size: aorusBackgroundFrame.size, transition: transition.containedViewLayoutTransition)
                transition.setFrame(layer: aorusSeparatorLayer, frame: CGRect(origin: CGPoint(x: 0.0, y: aorusVisibleHeight), size: CGSize(width: currentLayout.size.width, height: UIScreenPixel)))
            }
'''


def _patch_bars(tg: Path) -> None:
    comps = tg / "submodules/TelegramUI/Components"

    # The chat's title sat on the bar in 12.0, with no capsule round it.
    path = comps / "ChatTitleView/Sources/ChatTitleView.swift"
    text = _read(path)
    text = _edit(
        text,
        "        let aorusHidesTitleGlass = AorusInterfaceV2Run.isEnabled\n",
        "        let aorusHidesTitleGlass = AorusInterfaceV2Run.isEnabled || AorusOldInterface.isEnabled // " + MARK + "\n",
        "chat title capsule",
    )
    path.write_text(text, encoding="utf-8")
    path = comps / "ChatTitleView/Sources/ChatTitleComponent.swift"
    text = _read(path)
    if "tintColor: .init(kind: component.preferClearGlass ? .clear : .panel), isInteractive: isEnabled, transition: transition)\n" in text or "isInteractive: isEnabled, isVisible: !AorusOldInterface.isEnabled, transition: transition) // " + MARK in text:
        text = _edit(
            text,
            "tintColor: .init(kind: component.preferClearGlass ? .clear : .panel), isInteractive: isEnabled, transition: transition)\n",
            "tintColor: .init(kind: component.preferClearGlass ? .clear : .panel), isInteractive: isEnabled, isVisible: !AorusOldInterface.isEnabled, transition: transition) // " + MARK + "\n",
            "title component capsule",
        )
    else:
        # Telegram 13.2 words the call around the tint; the capsule is the one the title's glass
        # background draws with the clear-or-panel tint.
        text = _line_edit(
            text,
            ("tintColor: .init(kind: component.preferClearGlass ? .clear : .panel)", "isInteractive: isEnabled"),
            "isVisible: !hidesGlass,",
            "isVisible: !hidesGlass && !AorusOldInterface.isEnabled,",
            "title component capsule",
            "// " + MARK + ": no capsule round the title on the classic bar.",
        )
    path.write_text(text, encoding="utf-8")

    # The chat list's header as 12.0 drew it, on 12.0's own row (AorusClassicChatListHeader.swift)
    # in place of NavigationBarComponent's capsules, under the blurred bar with its line.
    _patch_classic_chat_list_header_view(tg)

    path = comps / "ChatListHeaderComponent/Sources/ChatListNavigationBar.swift"
    text = _read(path)
    text = _edit(
        text,
        "        private let edgeEffectView: EdgeEffectView\n",
        "        private let edgeEffectView: EdgeEffectView\n"
        "        // " + MARK + ": the header's blurred bar and its line.\n"
        "        private var aorusBackgroundView: BlurredBackgroundView?\n"
        "        private var aorusSeparatorLayer: SimpleLayer?\n",
        "chat list header fields",
    )
    anchor = "            self.edgeEffectView.update(content: nil, blur: true, alpha: ChatListNavigationBar.View.edgeEffectTintAlpha, rect: edgeEffectFrame, edge: .top, edgeSize: min(ChatListNavigationBar.View.edgeEffectEdgeLength, edgeEffectHeight), transition: transition)\n"
    text = _edit(
        text,
        anchor,
        "            if !AorusOldInterface.isEnabled {\n"
        "                self.edgeEffectView.update(content: nil, blur: true, alpha: ChatListNavigationBar.View.edgeEffectTintAlpha, rect: edgeEffectFrame, edge: .top, edgeSize: min(ChatListNavigationBar.View.edgeEffectEdgeLength, edgeEffectHeight), transition: transition)\n"
        "            }\n"
        + _CHAT_LIST_CLASSIC_BACKGROUND,
        "chat list header background",
    )
    text = _edit(
        text,
        "            self.edgeEffectView.isHidden = !component.hasEdgeEffect\n",
        "            self.edgeEffectView.isHidden = !component.hasEdgeEffect || AorusOldInterface.isEnabled // " + MARK + "\n",
        "chat list header fade",
    )
    path.write_text(text, encoding="utf-8")

    # The lists under the classic tab bar: no fade over it.
    for rel, anchor in (
        ("submodules/ChatListUI/Sources/ChatListContainerItemNode.swift", "        self.view.addSubview(self.edgeEffectView)\n"),
        ("submodules/ContactListUI/Sources/ContactsControllerNode.swift", "        self.view.addSubview(self.edgeEffectView)\n"),
        ("submodules/CallListUI/Sources/CallListControllerNode.swift", "        self.view.addSubview(self.edgeEffectView)\n"),
    ):
        path = tg / rel
        text = _read(path)
        text = _edit(
            text,
            anchor,
            anchor + "        self.edgeEffectView.isHidden = AorusOldInterface.isEnabled // " + MARK + "\n",
            f"{path.name} fade",
        )
        path.write_text(text, encoding="utf-8")


def _patch_chat_panels(tg: Path) -> None:
    # The panels under a header — the pinned message, the folder tabs: 12.0 laid them the full
    # width, square, as part of the bar above them. The container draws no glass; what is
    # behind it is the bar (the chat list's header) or, in a chat, the bar's own continuation.
    path = tg / "submodules/TelegramUI/Components/HeaderPanelContainerComponent/Sources/HeaderPanelContainerComponent.swift"
    text = _read(path)
    text = _edit(
        text,
        "            let sideInset: CGFloat = 16.0\n",
        "            let sideInset: CGFloat = AorusOldInterface.isEnabled ? 0.0 : 16.0 // " + MARK + "\n",
        "header panels width",
    )
    text = _edit(
        text,
        "                    containerSize: CGSize(width: availableSize.width - sideInset * 2.0, height: 40.0)\n",
        "                    containerSize: CGSize(width: availableSize.width - sideInset * 2.0, height: AorusOldInterface.isEnabled ? 46.0 : 40.0) // " + MARK + "\n",
        "header tabs height",
    )
    text = _edit(
        text,
        "            transition.setFrame(view: self.backgroundView, frame: backgroundFrame)\n",
        "            if AorusOldInterface.isEnabled {\n"
        "                cornerRadius = 0.0 // " + MARK + "\n"
        "            }\n"
        "            transition.setFrame(view: self.backgroundView, frame: backgroundFrame)\n",
        "header panels corners",
    )
    text = _edit(
        text,
        "tintColor: .init(kind: component.preferClearGlass ? .clear : .panel), isInteractive: true, transition: transition)\n",
        "tintColor: .init(kind: component.preferClearGlass ? .clear : .panel), isInteractive: true, isVisible: !AorusOldInterface.isEnabled, transition: transition) // " + MARK + "\n",
        "header panels glass",
    )
    path.write_text(text, encoding="utf-8")

    path = tg / "submodules/TelegramUI/Sources/ChatControllerNode.swift"
    text = _read(path)
    text = _edit(
        text,
        "    private var headerPanelsView: ComponentView<Empty>?\n",
        "    private var headerPanelsView: ComponentView<Empty>?\n"
        "    // " + MARK + ": the bar continued behind the panels under it, and the line under them.\n"
        "    private var aorusHeaderPanelsBackground: (background: BlurredBackgroundView, separator: SimpleLayer)?\n",
        "header panels background field",
    )
    text = _edit(
        text,
        "            sidePanelTopInset += 8.0\n            let headerPanelsFrame = ",
        "            sidePanelTopInset += AorusOldInterface.isEnabled ? 0.0 : 8.0 // " + MARK + "\n            let headerPanelsFrame = ",
        "header panels gap",
    )
    anchor = (
        "            headerPanelsTransition.setFrame(view: headerPanelsComponentView, frame: headerPanelsFrame)\n"
        "            sidePanelTopInset += headerPanelsSize.height + 2.0\n"
        "        }\n"
    )
    text = _edit(
        text,
        anchor,
        "            headerPanelsTransition.setFrame(view: headerPanelsComponentView, frame: headerPanelsFrame)\n"
        "            if AorusOldInterface.isEnabled {\n"
        "                // " + MARK + ": the bar goes on behind the panels, its line under them.\n"
        "                let aorusTheme = self.chatPresentationInterfaceState.theme\n"
        "                let aorusBackground: (background: BlurredBackgroundView, separator: SimpleLayer)\n"
        "                if let current = self.aorusHeaderPanelsBackground {\n"
        "                    aorusBackground = current\n"
        "                } else {\n"
        "                    aorusBackground = (BlurredBackgroundView(color: aorusTheme.rootController.navigationBar.blurredBackgroundColor, enableBlur: true), SimpleLayer())\n"
        "                    aorusBackground.background.isUserInteractionEnabled = false\n"
        "                    aorusBackground.background.layer.addSublayer(aorusBackground.separator)\n"
        "                    self.aorusHeaderPanelsBackground = aorusBackground\n"
        "                }\n"
        "                if aorusBackground.background.superview !== headerPanelsComponentView.superview {\n"
        "                    headerPanelsComponentView.superview?.insertSubview(aorusBackground.background, belowSubview: headerPanelsComponentView)\n"
        "                }\n"
        "                aorusBackground.background.updateColor(color: aorusTheme.rootController.navigationBar.blurredBackgroundColor, transition: .immediate)\n"
        "                aorusBackground.separator.backgroundColor = aorusTheme.rootController.navigationBar.separatorColor.cgColor\n"
        "                let aorusBackgroundFrame = CGRect(origin: CGPoint(x: 0.0, y: headerPanelsFrame.minY), size: CGSize(width: layout.size.width, height: headerPanelsFrame.height))\n"
        "                headerPanelsTransition.setFrame(view: aorusBackground.background, frame: aorusBackgroundFrame)\n"
        "                aorusBackground.background.update(size: aorusBackgroundFrame.size, transition: headerPanelsTransition.containedViewLayoutTransition)\n"
        "                headerPanelsTransition.setFrame(layer: aorusBackground.separator, frame: CGRect(origin: CGPoint(x: 0.0, y: aorusBackgroundFrame.height - UIScreenPixel), size: CGSize(width: aorusBackgroundFrame.width, height: UIScreenPixel)))\n"
        "                (self.navigationBar as? AorusClassicNavigationBar)?.stripeNode.isHidden = true\n"
        "            }\n"
        "            sidePanelTopInset += headerPanelsSize.height + 2.0\n"
        "        } else if AorusOldInterface.isEnabled {\n"
        "            if let aorusBackground = self.aorusHeaderPanelsBackground {\n"
        "                self.aorusHeaderPanelsBackground = nil\n"
        "                aorusBackground.background.removeFromSuperview()\n"
        "            }\n"
        "            (self.navigationBar as? AorusClassicNavigationBar)?.stripeNode.isHidden = false\n"
        "        }\n",
        "header panels background",
    )
    path.write_text(text, encoding="utf-8")

    # The buttons on the panel that stands in for the message field were plain in 12.0.
    path = tg / "submodules/TelegramUI/Components/Chat/ChatMessageSelectionInputPanelNode/Sources/ChatMessageSelectionInputPanelNode.swift"
    text = _read(path)
    text = _edit(
        text,
        "tintColor: .init(kind: params.preferClearGlass ? .clear : .panel), isInteractive: true, transition: transition)\n",
        "tintColor: .init(kind: params.preferClearGlass ? .clear : .panel), isInteractive: true, isVisible: !AorusOldInterface.isEnabled, transition: transition) // " + MARK + "\n",
        "selection buttons",
    )
    path.write_text(text, encoding="utf-8")
    path = tg / "submodules/TelegramUI/Sources/ChatRestrictedInputPanelNode.swift"
    text = _read(path)
    text = _edit(
        text,
        "        self.backgroundView.update(size: combinedFrame.size, cornerRadius: combinedFrame.height * 0.5, isDark: interfaceState.theme.overallDarkAppearance, tintColor: .init(kind: .panel), transition: ComponentTransition(transition))\n",
        "        self.backgroundView.update(size: combinedFrame.size, cornerRadius: combinedFrame.height * 0.5, isDark: interfaceState.theme.overallDarkAppearance, tintColor: .init(kind: .panel), isVisible: !AorusOldInterface.isEnabled, transition: ComponentTransition(transition)) // " + MARK + "\n",
        "restricted panel",
    )
    path.write_text(text, encoding="utf-8")
    path = tg / "submodules/TelegramUI/Sources/ChatUnblockInputPanelNode.swift"
    text = _read(path)
    text = _edit(
        text,
        "        self.backgroundView.update(size: buttonFrame.size, cornerRadius: buttonFrame.height * 0.5, isDark: interfaceState.theme.overallDarkAppearance, tintColor: .init(kind: .panel), transition: ComponentTransition(transition))\n",
        "        self.backgroundView.update(size: buttonFrame.size, cornerRadius: buttonFrame.height * 0.5, isDark: interfaceState.theme.overallDarkAppearance, tintColor: .init(kind: .panel), isVisible: !AorusOldInterface.isEnabled, transition: ComponentTransition(transition)) // " + MARK + "\n",
        "unblock button",
    )
    text = _edit(
        text,
        "font: Font.regular(17.0), textColor: theme.chat.inputPanel.panelControlColor))\n",
        "font: Font.regular(17.0), textColor: AorusOldInterface.isEnabled ? theme.chat.inputPanel.panelControlAccentColor : theme.chat.inputPanel.panelControlColor)) // " + MARK + "\n",
        "unblock title",
    )
    path.write_text(text, encoding="utf-8")


_APP_BUNDLE_FLAG_H = (
    "/// AorusGram: registers the single write-once licence entitlement check consulted by\n"
    "/// `aorusMaxInterfaceIsEnabled` and `aorusOldInterfaceIsEnabled`. Fails closed until installed.\n"
    "void aorusInstallInterfaceEntitlementAuthority(BOOL (^ _Nonnull check)(void));\n"
    "\n"
    "/// AorusGram: clears the short-lived entitlement verification cache so lock/unlock transitions\n"
    "/// take effect immediately across AppBundle, Display and every UI module.\n"
    "void aorusInvalidateInterfaceEntitlementCache(void);\n"
    "\n"
    "/// AorusGram: whether this run draws the MAXimal interface, MAX's look over the old\n"
    "/// interface (aorus_max_interface.py). Latched once the licence authority is installed and\n"
    "/// continuously gated on live entitlement.\n"
    "BOOL aorusMaxInterfaceIsEnabled(void);\n"
    "\n"
    "/// AorusGram: whether this run draws the old interface, Telegram 12.0's look. Latched once\n"
    "/// the licence authority is installed so every module agrees; a MAX run draws it too.\n"
    "BOOL aorusOldInterfaceIsEnabled(void);\n"
    "\n"
)

_APP_BUNDLE_FLAG_M = (
    "static BOOL (^aorusInterfaceEntitlementCheck)(void) = nil;\n"
    "static os_unfair_lock aorusInterfaceFlagLock = OS_UNFAIR_LOCK_INIT;\n"
    "static BOOL aorusInterfaceRunLatched = NO;\n"
    "static BOOL aorusMaxInterfaceRunLatched = NO;\n"
    "static BOOL aorusOldInterfaceRunLatched = NO;\n"
    "static BOOL aorusEntitlementCachedAllowed = NO;\n"
    "static NSTimeInterval aorusEntitlementCacheUntil = 0.0;\n"
    "\n"
    "void aorusInstallInterfaceEntitlementAuthority(BOOL (^ _Nonnull check)(void)) {\n"
    "    os_unfair_lock_lock(&aorusInterfaceFlagLock);\n"
    "    if (aorusInterfaceEntitlementCheck == nil) {\n"
    "        aorusInterfaceEntitlementCheck = [check copy];\n"
    "        aorusEntitlementCacheUntil = 0.0;\n"
    "    }\n"
    "    os_unfair_lock_unlock(&aorusInterfaceFlagLock);\n"
    "}\n"
    "\n"
    "void aorusInvalidateInterfaceEntitlementCache(void) {\n"
    "    os_unfair_lock_lock(&aorusInterfaceFlagLock);\n"
    "    aorusEntitlementCacheUntil = 0.0;\n"
    "    os_unfair_lock_unlock(&aorusInterfaceFlagLock);\n"
    "}\n"
    "\n"
    "static BOOL aorusVerifyInterfaceEntitlement(void) {\n"
    "    NSTimeInterval now = [[NSProcessInfo processInfo] systemUptime];\n"
    "    os_unfair_lock_lock(&aorusInterfaceFlagLock);\n"
    "    BOOL (^check)(void) = aorusInterfaceEntitlementCheck;\n"
    "    if (check == nil) {\n"
    "        os_unfair_lock_unlock(&aorusInterfaceFlagLock);\n"
    "        return NO;\n"
    "    }\n"
    "    if (now < aorusEntitlementCacheUntil) {\n"
    "        BOOL cached = aorusEntitlementCachedAllowed;\n"
    "        os_unfair_lock_unlock(&aorusInterfaceFlagLock);\n"
    "        return cached;\n"
    "    }\n"
    "    os_unfair_lock_unlock(&aorusInterfaceFlagLock);\n"
    "\n"
    "    // Never invoke Swift/Foundation entitlement code while holding the unfair lock.\n"
    "    BOOL allowed = check();\n"
    "\n"
    "    os_unfair_lock_lock(&aorusInterfaceFlagLock);\n"
    "    if (allowed && !aorusInterfaceRunLatched) {\n"
    "        aorusInterfaceRunLatched = YES;\n"
    "        NSUserDefaults *defaults = [NSUserDefaults standardUserDefaults];\n"
    "        BOOL maxOn = [defaults boolForKey:@\"aorusgram_max_interface\"];\n"
    "        BOOL oldOn = [defaults boolForKey:@\"aorusgram_old_interface\"] || maxOn;\n"
    "        aorusMaxInterfaceRunLatched = maxOn;\n"
    "        aorusOldInterfaceRunLatched = oldOn;\n"
    "    }\n"
    "    aorusEntitlementCachedAllowed = allowed;\n"
    "    aorusEntitlementCacheUntil = now + 0.25;\n"
    "    os_unfair_lock_unlock(&aorusInterfaceFlagLock);\n"
    "    return allowed;\n"
    "}\n"
    "\n"
    "BOOL aorusMaxInterfaceIsEnabled(void) {\n"
    "    os_unfair_lock_lock(&aorusInterfaceFlagLock);\n"
    "    BOOL latched = aorusInterfaceRunLatched;\n"
    "    BOOL maxOn = aorusMaxInterfaceRunLatched;\n"
    "    os_unfair_lock_unlock(&aorusInterfaceFlagLock);\n"
    "    if (latched && !maxOn) {\n"
    "        return NO;\n"
    "    }\n"
    "    if (!aorusVerifyInterfaceEntitlement()) {\n"
    "        return NO;\n"
    "    }\n"
    "    os_unfair_lock_lock(&aorusInterfaceFlagLock);\n"
    "    BOOL enabled = aorusMaxInterfaceRunLatched;\n"
    "    os_unfair_lock_unlock(&aorusInterfaceFlagLock);\n"
    "    return enabled;\n"
    "}\n"
    "\n"
    "BOOL aorusOldInterfaceIsEnabled(void) {\n"
    "    os_unfair_lock_lock(&aorusInterfaceFlagLock);\n"
    "    BOOL latched = aorusInterfaceRunLatched;\n"
    "    BOOL oldOn = aorusOldInterfaceRunLatched;\n"
    "    os_unfair_lock_unlock(&aorusInterfaceFlagLock);\n"
    "    if (latched && !oldOn) {\n"
    "        return NO;\n"
    "    }\n"
    "    if (!aorusVerifyInterfaceEntitlement()) {\n"
    "        return NO;\n"
    "    }\n"
    "    // The MAXimal interface is drawn on the old interface: a MAX run is an old-interface run.\n"
    "    os_unfair_lock_lock(&aorusInterfaceFlagLock);\n"
    "    BOOL enabled = aorusOldInterfaceRunLatched || aorusMaxInterfaceRunLatched;\n"
    "    os_unfair_lock_unlock(&aorusInterfaceFlagLock);\n"
    "    return enabled;\n"
    "}\n"
    "\n"
)

_CLASSIC_ICONS = Path(__file__).resolve().parent.parent / "patches/assets/classic-icons"

_NAMESPACE_CONTENTS = (
    '{\n  "info" : {\n    "author" : "xcode",\n    "version" : 1\n  },\n'
    '  "properties" : {\n    "provides-namespace" : true\n  }\n}\n'
)


def _patch_classic_icons(tg: Path) -> None:
    """The icons 12.9.2 drew anew, as 12.0 drew them, under AorusClassic/ in the catalogue;
    the one door every icon comes through takes them first while the old interface is on."""
    header = tg / "submodules/AppBundle/PublicHeaders/AppBundle/AppBundle.h"
    text = _read(header)
    text = _edit(text, "@interface UIImage (AppBundle)\n", _APP_BUNDLE_FLAG_H + "@interface UIImage (AppBundle)\n", "app bundle flag declaration")
    header.write_text(text, encoding="utf-8")

    sets = sorted(path for path in _CLASSIC_ICONS.rglob("*.imageset") if path.is_dir())
    if len(sets) < 39:
        raise RuntimeError(f"OldInterface: only {len(sets)} classic icons found")
    classic_names = [
        imageset.relative_to(_CLASSIC_ICONS).with_suffix("").as_posix().replace("\\", "\\\\").replace('"', '\\"')
        for imageset in sets
    ]
    classic_set_items = ",\n".join(f'            @"{name}"' for name in classic_names)
    classic_set_fn = (
        "static NSSet<NSString *> *aorusClassicIconNames(void) {\n"
        "    static NSSet<NSString *> *names = nil;\n"
        "    static dispatch_once_t onceToken;\n"
        "    dispatch_once(&onceToken, ^{\n"
        "        names = [NSSet setWithArray:@[\n"
        + classic_set_items
        + "\n        ]];\n"
        "    });\n"
        "    return names;\n"
        "}\n\n"
    )

    source = tg / "submodules/AppBundle/Sources/AppBundle/AppBundle.m"
    text = _read(source)
    text = _edit(text, "@implementation UIImage (AppBundle)\n", _APP_BUNDLE_FLAG_M + classic_set_fn + "@implementation UIImage (AppBundle)\n", "app bundle flag")
    text = _edit(
        text,
        "    UIImage *image = [UIImage imageNamed:bundleImageName inBundle:getAppBundle() compatibleWithTraitCollection:nil];\n",
        "    // AorusGram: old interface: 12.0's drawing of an icon 12.9.2 drew anew.\n"
        "    UIImage *image = nil;\n"
        "    if (aorusOldInterfaceIsEnabled() && [aorusClassicIconNames() containsObject:bundleImageName]) {\n"
        "        image = [UIImage imageNamed:[@\"AorusClassic/\" stringByAppendingString:bundleImageName] inBundle:getAppBundle() compatibleWithTraitCollection:nil];\n"
        "    }\n"
        "    if (image == nil) {\n"
        "        image = [UIImage imageNamed:bundleImageName inBundle:getAppBundle() compatibleWithTraitCollection:nil];\n"
        "    }\n",
        "classic icon lookup",
    )
    source.write_text(text, encoding="utf-8")

    catalogue = tg / "submodules/TelegramUI/Images.xcassets"
    if not catalogue.is_dir():
        raise RuntimeError("OldInterface: the asset catalogue is missing")
    root = catalogue / "AorusClassic"
    for imageset in sets:
        relative = imageset.relative_to(_CLASSIC_ICONS)
        # 12.0's renderers also request assets that the new interface no longer
        # uses. Keep them in the classic namespace for those renderers.
        target = root / relative
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(imageset, target)
        folder = target.parent
        while True:
            contents = folder / "Contents.json"
            if not contents.exists():
                contents.write_text(_NAMESPACE_CONTENTS, encoding="utf-8")
            if folder == root:
                break
            folder = folder.parent


def _patch_classic_panels(tg: Path) -> None:
    # The colour 12.0 drew its translucent panels in comes from the theme in force.
    delegate = tg / "submodules/TelegramUI/Sources/AppDelegate.swift"
    text = _read(delegate)
    anchor = "            presentationDataPromise.set(sharedContext.presentationData)\n"
    text = _edit(
        text,
        anchor,
        anchor
        + "            // " + MARK + ": the theme's panel and menu colours and the words 12.0's buttons\n"
        "            // said, for the panes and bars drawn as 12.0 drew them.\n"
        "            if AorusOldInterface.isEnabled {\n"
        "                let aorusOldInterfaceApply: (PresentationData) -> Void = { aorusOldInterfaceData in\n"
        "                    AorusOldInterface.updateColors(panel: aorusOldInterfaceData.theme.rootController.navigationBar.blurredBackgroundColor, menu: aorusOldInterfaceData.theme.contextMenu.backgroundColor, dark: aorusOldInterfaceData.theme.overallDarkAppearance)\n"
        "                    AorusOldInterface.updateTitles(done: aorusOldInterfaceData.strings.Common_Done, cancel: aorusOldInterfaceData.strings.Common_Cancel)\n"
        "                }\n"
        "                aorusOldInterfaceApply(sharedContext.currentPresentationData.with { $0 })\n"
        "                let _ = (sharedContext.presentationData |> deliverOnMainQueue).start(next: aorusOldInterfaceApply)\n"
        "            }\n",
        "panel colour observer",
    )
    delegate.write_text(text, encoding="utf-8")

    # The long-press menu: 12.0 drew it in the theme's menu colour over a blur — on iOS 26 in
    # the pane the menu grows from, and before it in the pane that stands in for that.
    path = tg / "submodules/TelegramUI/Components/ContextControllerImpl/Sources/ContextControllerActionsStackNode.swift"
    text = _read(path)
    anchor = "        self.aorusSurface.attach(host: self.glassView.contentView, backdrop: nil, haloHost: self, haloBelow: self.glassView)\n"
    if "LensTransitionContainerEffectViewImpl" in text:
        text = _edit(text, anchor, "        self.aorusSurface.classicMenu = true // " + MARK + "\n" + anchor, "menu colour")
    path.write_text(text, encoding="utf-8")
    path = tg / "submodules/TelegramUI/Components/LensTransition/Sources/LensTransitionContainer.swift"
    text = _read(path)
    text = _edit(
        text,
        "        self.backgroundView.update(size: size, cornerRadius: cornerRadius, isDark: isDark, tintColor: tintColor, transition: transition)\n",
        "        // " + MARK + ": the menu in 12.0's menu colour.\n"
        "        let aorusTint: GlassBackgroundView.TintColor = (AorusOldInterface.isEnabled ? AorusOldInterface.menuColor(dark: isDark) : nil).map { GlassBackgroundView.TintColor(kind: .custom(style: .default, color: $0)) } ?? tintColor\n"
        "        self.backgroundView.update(size: size, cornerRadius: cornerRadius, isDark: isDark, tintColor: aorusTint, transition: transition)\n",
        "fallback menu colour",
    )
    path.write_text(text, encoding="utf-8")

    # Action sheets and the small menu over text are drawn in 12.9.2 exactly as 12.0 drew
    # them; the old interface leaves them to Telegram.
    for rel, anchor in (
        ("submodules/Display/Source/ActionSheetItemGroupNode.swift", "        self.aorusSurface.attach(host: self.clippingNode.view, backdrop: self.backgroundEffectView, haloHost: self.view, haloBelow: self.clippingNode.view)\n"),
        ("submodules/Display/Source/ContextMenuContainerNode.swift", "        self.aorusSurface.attach(host: self.containerNode.view, backdrop: self.effectView, haloHost: self.view, haloBelow: self.containerNode.view)\n"),
    ):
        path = tg / rel
        text = _read(path)
        text = _edit(
            text,
            anchor,
            "        self.aorusSurface.keepsTelegramLook = true // " + MARK + "\n" + anchor,
            f"{path.name} native look",
        )
        path.write_text(text, encoding="utf-8")


_TABS_SELECTION_LINE = '''        // AorusGram: old interface: 12.0's accent line under the chosen tab's title, moving with a
        // swipe from one tab to the next.
        private func aorusUpdateSelectionLine(component: HorizontalTabsComponent, sizeHeight: CGFloat, transition: ComponentTransition) {
            if self.aorusSelectionLineTheme !== component.theme {
                self.aorusSelectionLineTheme = component.theme
                // The MAXimal interface draws the line in MAX's blue accent, as MAX does.
                let color = AorusMaxInterface.isEnabled ? AorusMaxInterface.accent : component.theme.list.itemAccentColor
                self.aorusSelectionLine.image = generateImage(CGSize(width: 5.0, height: 3.0), rotatedContext: { size, context in
                    context.clear(CGRect(origin: CGPoint(), size: size))
                    context.setFillColor(color.cgColor)
                    context.fillEllipse(in: CGRect(origin: CGPoint(), size: CGSize(width: 4.0, height: 4.0)))
                    context.fillEllipse(in: CGRect(origin: CGPoint(x: size.width - 4.0, y: 0.0), size: CGSize(width: 4.0, height: 4.0)))
                    context.fill(CGRect(x: 2.0, y: 0.0, width: size.width - 4.0, height: 4.0))
                    context.fill(CGRect(x: 0.0, y: 2.0, width: size.width, height: 2.0))
                })?.resizableImage(withCapInsets: UIEdgeInsets(top: 3.0, left: 3.0, bottom: 0.0, right: 3.0), resizingMode: .stretch)
            }
            guard let selectedTab = component.selectedTab, let index = component.tabs.firstIndex(where: { $0.id == selectedTab }), let itemView = self.itemViews[selectedTab] else {
                self.aorusSelectionLine.isHidden = true
                return
            }
            var frame = itemView.frame
            if self.tabSwitchFraction > 0.0 && index != component.tabs.count - 1, let nextItemView = self.itemViews[component.tabs[index + 1].id] {
                let fraction = self.tabSwitchFraction
                frame.origin.x = frame.minX * (1.0 - fraction) + nextItemView.frame.minX * fraction
                frame.size.width = frame.width * (1.0 - fraction) + nextItemView.frame.width * fraction
            } else if self.tabSwitchFraction < 0.0 && index != 0, let previousItemView = self.itemViews[component.tabs[index - 1].id] {
                let fraction = -self.tabSwitchFraction
                frame.origin.x = frame.minX * (1.0 - fraction) + previousItemView.frame.minX * fraction
                frame.size.width = frame.width * (1.0 - fraction) + previousItemView.frame.width * fraction
            }
            let titleInset: CGFloat = 13.0
            let lineFrame = CGRect(x: floorToScreenPixels(frame.minX + titleInset), y: sizeHeight - 3.0, width: floorToScreenPixels(max(0.0, frame.width - titleInset * 2.0)), height: 3.0)
            if self.aorusSelectionLine.isHidden {
                self.aorusSelectionLine.isHidden = false
                self.aorusSelectionLine.frame = lineFrame
            } else {
                transition.setFrame(view: self.aorusSelectionLine, frame: lineFrame)
            }
        }

'''


def _patch_tabs(tg: Path) -> None:
    # Folder tabs and a profile's media tabs: 12.0 set them on the bar, the titles grey and the
    # chosen one in the accent colour with a line under it, 26 points apart.
    path = tg / "submodules/TelegramUI/Components/HorizontalTabsComponent/Sources/HorizontalTabsComponent.swift"
    text = _read(path)
    if "private let aorusSelectionLine" not in text:
        text = _edit(
            text,
            "        private let lensView: LiquidLensView\n",
            "        private let lensView: LiquidLensView\n"
            "        // " + MARK + ": the line under the chosen tab.\n"
            "        private let aorusSelectionLine = UIImageView()\n"
            "        private var aorusSelectionLineTheme: PresentationTheme?\n",
            "tabs line field",
        )

    text = _edit(
        text,
        "            self.addSubview(self.lensView)\n"
        "            \n"
        "            self.lensView.contentView.addSubview(self.scrollView)\n"
        "            self.lensView.selectedContentView.addSubview(self.selectedScrollView)\n",
        "            if AorusOldInterface.isEnabled {\n"
        "                // " + MARK + ": the tabs on the bar, no lens.\n"
        "                self.addSubview(self.scrollView)\n"
        "                self.aorusSelectionLine.isHidden = true\n"
        "                self.scrollView.addSubview(self.aorusSelectionLine)\n"
        "            } else {\n"
        "                self.addSubview(self.lensView)\n"
        "                \n"
        "                self.lensView.contentView.addSubview(self.scrollView)\n"
        "                self.lensView.selectedContentView.addSubview(self.selectedScrollView)\n"
        "            }\n",
        "tabs hierarchy",
    )
    text = _edit(
        text,
        "        public func updateTabSwitchFraction(fraction: CGFloat, isDragging: Bool, transition: ComponentTransition) {\n",
        _TABS_SELECTION_LINE + "        public func updateTabSwitchFraction(fraction: CGFloat, isDragging: Bool, transition: ComponentTransition) {\n",
        "tabs line method",
    )
    text = _edit(
        text,
        "            let sideInset: CGFloat = 0.0\n            \n            var validIds: [Tab.Id] = []\n",
        "            let sideInset: CGFloat = AorusOldInterface.isEnabled ? 6.0 : 0.0 // " + MARK + "\n            \n            var validIds: [Tab.Id] = []\n",
        "tabs side inset",
    )
    text = _edit(
        text,
        "                        isSelected: false,\n",
        "                        isSelected: AorusOldInterface.isEnabled && tab.id == component.selectedTab, // " + MARK + "\n",
        "tabs selected title",
    )
    text = _edit(
        text,
        "                    containerSize: CGSize(width: 1000.0, height: sizeHeight - lensInset * 2.0)\n",
        "                    containerSize: CGSize(width: 1000.0, height: sizeHeight - (AorusOldInterface.isEnabled ? 0.0 : lensInset * 2.0))\n",
        "tabs item height",
        count=2,
    )
    text = _edit(
        text,
        "            let contentSize = CGSize(width: scrollContentWidth, height: sizeHeight - lensInset * 2.0)\n",
        "            if AorusOldInterface.isEnabled {\n"
        "                self.aorusUpdateSelectionLine(component: component, sizeHeight: sizeHeight, transition: transition) // " + MARK + "\n"
        "            }\n"
        "            \n"
        "            let contentSize = CGSize(width: scrollContentWidth, height: sizeHeight - lensInset * 2.0)\n",
        "tabs line update",
    )
    text = _edit(
        text,
        "            let scrollViewFrame = CGRect(origin: CGPoint(), size: lensSize)\n",
        "            let scrollViewFrame = AorusOldInterface.isEnabled ? CGRect(origin: CGPoint(), size: size) : CGRect(origin: CGPoint(), size: lensSize) // " + MARK + "\n",
        "tabs scroll frame",
    )
    text = _edit(
        text,
        "            self.scrollView.layer.cornerRadius = lensSize.height * 0.5\n",
        "            self.scrollView.layer.cornerRadius = AorusOldInterface.isEnabled ? 0.0 : lensSize.height * 0.5 // " + MARK + "\n",
        "tabs scroll corners",
    )
    text = _edit(
        text,
        "            let sideInset: CGFloat = 16.0\n            let badgeSpacing: CGFloat = 5.0\n",
        "            let sideInset: CGFloat = AorusOldInterface.isEnabled ? 13.0 : 16.0 // " + MARK + "\n            let badgeSpacing: CGFloat = 5.0\n",
        "tab title inset",
    )
    text = _edit(
        text,
        "                let font = Font.medium(15.0)\n",
        "                let font = AorusOldInterface.isEnabled ? Font.medium(14.0) : Font.medium(15.0) // " + MARK + "\n",
        "tab title font",
    )
    # Interface 2.0 tints the profile's tabs from the page; the old interface does not.
    interface_v2_colour = (
        "                    .foregroundColor: component.aorusSelectedAccent.flatMap { accent in\n"
        "                        return component.isSelected ? accent : accent.withAlphaComponent(0.5)\n"
        "                    } ?? component.theme.chat.inputPanel.panelControlColor\n"
    )
    # The chosen tab is the accent, or the text colour in the MAXimal interface, as MAX draws it.
    classic_colour = "AorusOldInterface.isEnabled ? (component.isSelected ? (AorusMaxInterface.isEnabled ? component.theme.list.itemPrimaryTextColor : component.theme.list.itemAccentColor) : component.theme.list.itemSecondaryTextColor) : "
    if interface_v2_colour in text:
        text = _edit(
            text,
            interface_v2_colour,
            "                    .foregroundColor: " + classic_colour + "(component.aorusSelectedAccent.flatMap { accent in\n"
            "                        return component.isSelected ? accent : accent.withAlphaComponent(0.5)\n"
            "                    } ?? component.theme.chat.inputPanel.panelControlColor)\n",
            "tab title colour",
        )
    elif "                    .foregroundColor: " + classic_colour not in text:
        text = _edit(
            text,
            "                    .foregroundColor: component.theme.chat.inputPanel.panelControlColor\n",
            "                    .foregroundColor: " + classic_colour + "component.theme.chat.inputPanel.panelControlColor\n",
            "tab title colour",
        )
    if "// AorusGram: classic tabs allocate no lens" not in text:
        text = _edit(text, "        private let lensView: LiquidLensView\n", "        private lazy var lensView = LiquidLensView(kind: .noContainer) // AorusGram: classic tabs allocate no lens\n", "lazy tab renderer")
        eager = "            self.lensView = LiquidLensView(kind: .noContainer)\n"
        if text.count(eager) != 1:
            raise RuntimeError("OldInterface: tab lens initializer is missing")
        text = text.replace(eager, "", 1)
        text = _edit(text, "            return CGSize(width: self.size.width - lensInset * 2.0, height: self.size.height - lensInset * 2.0)", "            return AorusOldInterface.isEnabled ? self.size : CGSize(width: self.size.width - lensInset * 2.0, height: self.size.height - lensInset * 2.0)", "classic full tab layout")
        text = _edit(text, "        private func updateScrolling(transition: ComponentTransition) {", "        private func updateScrolling(transition: ComponentTransition) {\n            if AorusOldInterface.isEnabled { return }", "classic tabs avoid morph work")
        frame = "            transition.setFrame(view: self.lensView, frame: CGRect(origin: CGPoint(x: lensInset, y: lensInset), size: lensSize))\n            self.lensView.clipsToBounds = true\n            self.lensView.layer.cornerRadius = lensSize.height * 0.5"
        text = _edit(text, frame, "            if !AorusOldInterface.isEnabled {\n" + "\n".join("    " + line for line in frame.split("\n")) + "\n            }", "classic tabs leave the unallocated lens alone")
    text = _edit(text,
        "            self.lensView.setLiftedContainer(view: overlayContainerView)\n",
        "            if !AorusOldInterface.isEnabled {\n                self.lensView.setLiftedContainer(view: overlayContainerView)\n            }\n",
        "classic tabs overlay")
    text = _edit(text,
        "        private func pointInLens(_ point: CGPoint) -> CGPoint {\n",
        "        private func pointInLens(_ point: CGPoint) -> CGPoint {\n            if AorusOldInterface.isEnabled { return point }\n",
        "classic tabs hit testing")
    path.write_text(text, encoding="utf-8")


def _patch_profile_tabs(tg: Path) -> None:
    # A profile's media tabs: 12.0 laid them as a strip 48 points high, the full width, on the
    # list's own colour with a line under it, the tabs spread across it when they fit.
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoPanes/Sources/PeerInfoPaneContainerNode.swift"
    if not path.is_file():
        path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoPaneContainerNode.swift"
    text = _read(path)
    text = _edit(
        text,
        "    private let tabsBackgroundView: GlassBackgroundView\n",
        "    private let tabsBackgroundView: GlassBackgroundView\n"
        "    // " + MARK + ": the line under the tab strip.\n"
        "    private let aorusTabsSeparator = SimpleLayer()\n",
        "profile tabs line field",
    )
    text = _edit(
        text,
        "        let tabsHeight: CGFloat = 40.0\n"
        "        let effectiveTabsHeight: CGFloat = areTabsHidden ? 0.0 : (10.0 + tabsHeight + 10.0 + 6.0)\n",
        "        let tabsHeight: CGFloat = AorusOldInterface.isEnabled ? 48.0 : 40.0 // " + MARK + "\n"
        "        let effectiveTabsHeight: CGFloat = areTabsHidden ? 0.0 : (AorusOldInterface.isEnabled ? tabsHeight : (10.0 + tabsHeight + 10.0 + 6.0))\n",
        "profile tabs height",
    )
    text = _edit(
        text,
        "        let tabsSideInset: CGFloat = sideInset + 16.0\n",
        "        let tabsSideInset: CGFloat = AorusOldInterface.isEnabled ? sideInset : sideInset + 16.0 // " + MARK + "\n",
        "profile tabs width",
    )
    text = _edit(
        text,
        "                layout: .fit,\n",
        "                layout: AorusOldInterface.isEnabled ? .fill : .fit, // " + MARK + "\n",
        "profile tabs layout",
    )
    text = _edit(
        text,
        "        let tabContainerFrame = CGRect(origin: CGPoint(x: tabContainerFrameOriginX, y: 10.0), size: tabsContainerEffectiveSize)\n",
        "        let tabContainerFrame = CGRect(origin: CGPoint(x: tabContainerFrameOriginX, y: AorusOldInterface.isEnabled ? 0.0 : 10.0), size: tabsContainerEffectiveSize) // " + MARK + "\n",
        "profile tabs position",
    )
    anchor_13_5 = "        self.tabsBackgroundView.update(size: tabContainerFrame.size, cornerRadius: tabContainerFrame.height * 0.5, isDark: aorusTabsDark, tintColor: aorusPlainPanes ? .init(kind: .clear) : (self.tabsBackgroundTint ?? .init(kind: .panel)), transition: ComponentTransition(transition))\n"
    anchor_old = "        self.tabsBackgroundView.update(size: tabContainerFrame.size, cornerRadius: tabContainerFrame.height * 0.5, isDark: aorusTabsDark, tintColor: .init(kind: aorusPlainPanes ? .clear : .panel), transition: ComponentTransition(transition))\n"
    anchor = anchor_13_5 if anchor_13_5 in text else anchor_old
    text = _edit(
        text,
        anchor,
        "        if AorusOldInterface.isEnabled {\n"
        "            // " + MARK + ": the strip in the list's colour, square, with its line; as the pane\n"
        "            // reaches the top, 12.0 laid the bar's opaque colour over it.\n"
        "            self.tabsBackgroundView.update(size: tabContainerFrame.size, cornerRadius: 0.0, isDark: presentationData.theme.overallDarkAppearance, tintColor: .init(kind: .custom(style: .default, color: presentationData.theme.list.itemBlocksBackgroundColor.mixedWith(presentationData.theme.rootController.navigationBar.opaqueBackgroundColor, alpha: expansionFraction))), transition: ComponentTransition(transition))\n"
        "            if self.aorusTabsSeparator.superlayer == nil {\n"
        "                self.tabsBackgroundContainer.layer.addSublayer(self.aorusTabsSeparator)\n"
        "            }\n"
        "            self.aorusTabsSeparator.backgroundColor = presentationData.theme.list.itemBlocksSeparatorColor.cgColor\n"
        "            transition.updateFrame(layer: self.aorusTabsSeparator, frame: CGRect(origin: CGPoint(x: 0.0, y: tabContainerFrame.height - UIScreenPixel), size: CGSize(width: tabContainerFrame.width, height: UIScreenPixel)))\n"
        "        } else {\n"
        "    " + anchor
        + "        }\n",
        "profile tabs strip",
    )
    path.write_text(text, encoding="utf-8")

    # The buttons under the name: rounded by 11 points, as 12.0 rounded them.
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderButtonNode.swift"
    text = _read(path)
    # Interface 2.0, off with the old interface, may already have made them round.
    text = _edit(
        text,
        "min(16.0, backgroundFrame.height * 0.5))",
        "min(AorusOldInterface.isEnabled ? 11.0 : 16.0, backgroundFrame.height * 0.5))",
        "profile button corners",
        count=2,
    )
    path.write_text(text, encoding="utf-8")


def _patch_history_buttons(tg: Path) -> None:
    # The round buttons over a chat — down, mentions, reactions: 12.0 drew them 38 points
    # across in the panel colour with a hairline ring, the arrow in the navigation colour and
    # the count in its badge colour.
    path = tg / "submodules/TelegramUI/Sources/ChatHistoryNavigationButtonNode.swift"
    text = _read(path)
    text = _edit(
        text,
        "    private let badgeBackgroundView: GlassBackgroundView\n",
        "    private let badgeBackgroundView: GlassBackgroundView\n"
        "    // " + MARK + ": the hairline ring 12.0 drew round the button.\n"
        "    private let aorusRingView = UIImageView()\n",
        "history button ring field",
    )
    text = _edit(
        text,
        "        let size = CGSize(width: 40.0, height: 40.0)\n",
        "        let size = AorusOldInterface.isEnabled ? CGSize(width: 38.0, height: 38.0) : CGSize(width: 40.0, height: 40.0) // " + MARK + "\n",
        "history button size",
    )
    text = _edit(
        text,
        "tintColor: .init(kind: self.preferClearGlass ? .clear : .panel)",
        "tintColor: AorusOldInterface.isEnabled ? .init(kind: .custom(style: .default, color: theme.chat.inputPanel.panelBackgroundColor)) : .init(kind: self.preferClearGlass ? .clear : .panel)",
        "history button plate",
        count=2,
    )
    text = _edit(
        text,
        "self.imageView.tintColor = theme.chat.inputPanel.panelControlColor\n",
        "self.imageView.tintColor = AorusOldInterface.isEnabled ? theme.chat.historyNavigation.foregroundColor : theme.chat.inputPanel.panelControlColor\n",
        "history button arrow",
        count=2,
    )
    text = _edit(
        text,
        "        self.backgroundView.contentView.addSubview(self.imageView)\n",
        "        self.backgroundView.contentView.addSubview(self.imageView)\n"
        "        if AorusOldInterface.isEnabled {\n"
        "            self.aorusRingView.image = PresentationResourcesChat.chatHistoryNavigationButtonBackground(theme)\n"
        "            self.aorusRingView.frame = CGRect(origin: CGPoint(), size: size)\n"
        "            self.backgroundView.contentView.addSubview(self.aorusRingView)\n"
        "        }\n",
        "history button ring",
    )
    text = _edit(
        text,
        "            switch self.type {\n            case .down:\n                self.imageView.image = PresentationResourcesChat.chatHistoryNavigationButtonImage(theme)\n",
        "            if AorusOldInterface.isEnabled {\n"
        "                self.aorusRingView.image = PresentationResourcesChat.chatHistoryNavigationButtonBackground(theme) // " + MARK + "\n"
        "            }\n"
        "            switch self.type {\n            case .down:\n                self.imageView.image = PresentationResourcesChat.chatHistoryNavigationButtonImage(theme)\n",
        "history button ring theme",
    )
    for owner in ("", "self."):
        text = _edit(
            text,
            f"tintColor: .init(kind: .custom(style: .default, color: {owner}theme.chat.inputPanel.actionControlFillColor))",
            f"tintColor: .init(kind: .custom(style: .default, color: AorusOldInterface.isEnabled ? {owner}theme.chat.historyNavigation.badgeBackgroundColor : {owner}theme.chat.inputPanel.actionControlFillColor))",
            "history badge colour",
        )
    text = _edit(
        text,
        "floor((40.0 - backgroundSize.width) / 2.0)",
        "floor(((AorusOldInterface.isEnabled ? 38.0 : 40.0) - backgroundSize.width) / 2.0)",
        "history badge position",
    )
    path.write_text(text, encoding="utf-8")


_NAVIGATION_SEARCH_LAYOUT = '''        if AorusOldInterface.isEnabled {
            // AorusGram: old interface: 12.0's search bar across the bar, with its own Cancel;
            // no capsule, no round close button.
            let aorusTransition = ComponentTransition(transition)
            aorusTransition.setFrame(view: self.backgroundContainer, frame: CGRect(origin: CGPoint(), size: size))
            self.backgroundContainer.update(size: size, isDark: self.theme.overallDarkAppearance, transition: aorusTransition)
            aorusTransition.setFrame(view: self.backgroundView, frame: CGRect(origin: CGPoint(), size: size))
            self.backgroundView.update(size: size, cornerRadius: 0.0, isDark: self.theme.overallDarkAppearance, tintColor: .init(kind: .panel), isInteractive: false, isVisible: false, transition: aorusTransition)
            self.iconView.isHidden = true
            self.close.background.isHidden = true
            let aorusSearchBarFrame = CGRect(origin: CGPoint(x: 0.0, y: size.height - 54.0), size: CGSize(width: size.width, height: 54.0))
            aorusTransition.setFrame(view: self.searchBar.view, frame: aorusSearchBarFrame)
            self.searchBar.updateLayout(boundingSize: aorusSearchBarFrame.size, leftInset: leftInset, rightInset: rightInset, transition: transition)
            return size
        }
'''


def _classic_search_theme(indent: str, theme: str) -> tuple:
    old = f"{indent}theme: SearchBarNodeTheme(\n{indent}    background: .clear,\n"
    new = (
        f"{indent}theme: AorusOldInterface.isEnabled ? SearchBarNodeTheme(theme: {theme}, hasBackground: false, hasSeparator: false) : SearchBarNodeTheme( // {MARK}\n"
        f"{indent}    background: .clear,\n"
    )
    return old, new


def _patch_navigation_searches(tg: Path) -> None:
    # Searching inside a chat, a group's members, its recent actions, its sticker sets: 12.0
    # put a search bar across the navigation bar, with the field drawn in its modern style and
    # a Cancel button of its own.
    sites = (
        ("submodules/TelegramUI/Components/Chat/ChatSearchNavigationContentNode/Sources/ChatSearchNavigationContentNode.swift",
         [_classic_search_theme("            ", "theme"), _classic_search_theme("                ", "presentationInterfaceState.theme")],
         "    override public var nominalHeight: CGFloat {\n        return 60.0\n",
         "        self.params = (size, leftInset, rightInset)\n"),
        ("submodules/PeerInfoUI/Sources/GroupInfoSearchNavigationContentNode.swift",
         [_classic_search_theme("            ", "theme")],
         "    override var nominalHeight: CGFloat {\n        return 60.0\n",
         "        self.params = Params(size: size, leftInset: leftInset, rightInset: rightInset)\n"),
        ("submodules/TelegramUI/Components/Chat/ChatRecentActionsController/Sources/ChatRecentActionsSearchNavigationContentNode.swift",
         [("    private static func searchBarTheme(_ theme: PresentationTheme) -> SearchBarNodeTheme {\n",
           "    private static func searchBarTheme(_ theme: PresentationTheme) -> SearchBarNodeTheme {\n"
           "        if AorusOldInterface.isEnabled {\n"
           "            return SearchBarNodeTheme(theme: theme, hasBackground: false, hasSeparator: false) // " + MARK + "\n"
           "        }\n")],
         "    override var nominalHeight: CGFloat {\n        return 60.0\n",
         "        self.params = (size, leftInset, rightInset)\n"),
        ("submodules/TelegramUI/Components/GroupStickerPackSetupController/Sources/GroupStickerSearchNavigationContentNode.swift",
         [_classic_search_theme("            ", "theme")],
         "    override var nominalHeight: CGFloat {\n        return 60.0\n",
         "        self.params = Params(size: size, leftInset: leftInset, rightInset: rightInset)\n"),
        ("submodules/PeerInfoUI/Sources/ChannelDiscussionGroupSetupSearchItem.swift",
         [_classic_search_theme("            ", "theme")],
         "    override var nominalHeight: CGFloat {\n        return 60.0\n",
         "        self.params = Params(size: size, leftInset: leftInset, rightInset: rightInset)\n"),
    )
    for rel, themes, nominal, params in sites:
        path = tg / rel
        text = _read(path)
        if not _imports_display(text):
            raise RuntimeError(f"OldInterface: {path.name} does not import Display")
        for old, new in themes:
            text = _edit(text, old, new, f"{path.name} search theme")
        text = _edit(
            text,
            "fieldStyle: .inlineNavigation,",
            "fieldStyle: AorusOldInterface.isEnabled ? .modern : .inlineNavigation,",
            f"{path.name} search field",
        )
        text = _edit(
            text,
            nominal,
            nominal.replace("return 60.0", "return AorusOldInterface.isEnabled ? 54.0 : 60.0 // " + MARK),
            f"{path.name} search height",
        )
        text = _edit(text, params, params + _NAVIGATION_SEARCH_LAYOUT, f"{path.name} search layout")
        path.write_text(text, encoding="utf-8")


_ALERT_SEPARATORS = '''                if AorusOldInterface.isEnabled {
                    // AorusGram: old interface: 12.0's hairlines over the buttons and between them.
                    var aorusLineFrames: [CGRect] = []
                    for frame in aorusActionFrames {
                        aorusLineFrames.append(CGRect(origin: CGPoint(x: 0.0, y: frame.minY), size: CGSize(width: alertWidth, height: UIScreenPixel)))
                        if frame.minX > 0.5 {
                            aorusLineFrames.append(CGRect(origin: CGPoint(x: frame.minX, y: frame.minY), size: CGSize(width: UIScreenPixel, height: frame.height)))
                        }
                    }
                    while self.aorusSeparators.count < aorusLineFrames.count {
                        let line = SimpleLayer()
                        self.backgroundView.contentView.layer.addSublayer(line)
                        self.aorusSeparators.append(line)
                    }
                    while self.aorusSeparators.count > aorusLineFrames.count {
                        self.aorusSeparators.removeLast().removeFromSuperlayer()
                    }
                    for (line, frame) in zip(self.aorusSeparators, aorusLineFrames) {
                        line.backgroundColor = environment.theme.actionSheet.itemHighlightedBackgroundColor.cgColor
                        transition.setFrame(layer: line, frame: frame)
                    }
                }
'''


def _classic_alert_theme(name: str, foreground: str, font: str) -> tuple:
    old = f"                let {name} = AlertActionComponent.Theme(\n"
    new = (
        f"                let {name} = AorusOldInterface.isEnabled ? AlertActionComponent.Theme(background: environment.theme.actionSheet.itemHighlightedBackgroundColor, foreground: {foreground}, secondary: environment.theme.actionSheet.secondaryTextColor, font: {font}) : AlertActionComponent.Theme( // {MARK}\n"
    )
    return old, new


def _patch_alert_screens(tg: Path) -> None:
    # The alerts that are screens of their own — web apps, gifts, transfers: 12.0's alert, 270
    # points wide and rounded by 14, its buttons plain text in the accent colour along the
    # bottom, hairlines over and between them.
    path = tg / "submodules/TelegramUI/Components/AlertComponent/Sources/AlertComponent.swift"
    text = _read(path)
    text = _edit(
        text,
        "        private let backgroundView = GlassBackgroundView()\n",
        "        private let backgroundView = GlassBackgroundView()\n"
        "        // " + MARK + ": the hairlines over and between the buttons.\n"
        "        private var aorusSeparators: [SimpleLayer] = []\n",
        "alert separators field",
    )
    for old, new in (
        ("            let alertWidth: CGFloat = 300.0\n", "            let alertWidth: CGFloat = AorusOldInterface.isEnabled ? 270.0 : 300.0 // " + MARK + "\n"),
        ("            let contentTopInset: CGFloat = 22.0\n", "            let contentTopInset: CGFloat = AorusOldInterface.isEnabled ? 20.0 : 22.0\n"),
        ("            let contentBottomInset: CGFloat = 21.0\n", "            let contentBottomInset: CGFloat = AorusOldInterface.isEnabled ? 20.0 : 21.0\n"),
        ("            let contentSideInset: CGFloat = 30.0\n", "            let contentSideInset: CGFloat = AorusOldInterface.isEnabled ? 18.0 : 30.0\n"),
        ("            let actionSideInset: CGFloat = 16.0\n", "            let actionSideInset: CGFloat = AorusOldInterface.isEnabled ? 0.0 : 16.0\n"),
        ("            let actionSpacing: CGFloat = 8.0\n", "            let actionSpacing: CGFloat = AorusOldInterface.isEnabled ? 0.0 : 8.0\n"),
        _classic_alert_theme("genericActionTheme", "environment.theme.actionSheet.controlAccentColor", ".regular"),
        _classic_alert_theme("defaultActionTheme", "environment.theme.actionSheet.controlAccentColor", ".bold"),
        _classic_alert_theme("destructiveActionTheme", "environment.theme.actionSheet.destructiveActionTextColor", ".regular"),
        _classic_alert_theme("defaultDestructiveActionTheme", "environment.theme.actionSheet.destructiveActionTextColor", ".bold"),
        ("                for action in actions {\n                    guard let item = self.actionItems[action.id], let itemView = item.view as? AlertActionComponent.View else {\n",
         "                var aorusActionFrames: [CGRect] = []\n"
         "                for action in actions {\n                    guard let item = self.actionItems[action.id], let itemView = item.view as? AlertActionComponent.View else {\n"),
        ("                    itemView.applySize(size: itemFrame.size, transition: itemTransition)\n"
         "                    itemTransition.setFrame(view: itemView, frame: itemFrame)\n"
         "                }\n",
         "                    itemView.applySize(size: itemFrame.size, transition: itemTransition)\n"
         "                    itemTransition.setFrame(view: itemView, frame: itemFrame)\n"
         "                    aorusActionFrames.append(itemFrame)\n"
         "                }\n" + _ALERT_SEPARATORS),
        ("            self.backgroundView.update(size: alertSize, cornerRadius: 35.0, isDark: environment.theme.overallDarkAppearance, tintColor: .init(kind: .panel), isInteractive: true, transition: transition)\n",
         "            self.backgroundView.update(size: alertSize, cornerRadius: AorusOldInterface.isEnabled ? 14.0 : 35.0, isDark: environment.theme.overallDarkAppearance, tintColor: AorusOldInterface.isEnabled ? .init(kind: .custom(style: .default, color: environment.theme.actionSheet.itemBackgroundColor)) : .init(kind: .panel), isInteractive: true, transition: transition) // " + MARK + "\n"),
    ):
        accessibility_tail = (
            "                    let actionId = AnyHashable(action.id)\n"
            "                    itemView.accessibilityPerform = { [weak self] in\n"
            "                        guard let self else {\n"
            "                            return\n"
            "                        }\n"
            "                        self.highlightedAction = actionId\n"
            "                        self.performHighlightedAction()\n"
            "                        self.highlightedAction = nil\n"
            "                    }\n"
            "                }\n"
        )
        frame_lines = (
            "                    itemView.applySize(size: itemFrame.size, transition: itemTransition)\n"
            "                    itemTransition.setFrame(view: itemView, frame: itemFrame)\n"
        )
        if old == frame_lines + "                }\n" and old not in text:
            # Telegram 13.2 lets VoiceOver perform an action after placing its button.
            thirteen_two_old = frame_lines + accessibility_tail
            thirteen_two_new = frame_lines + "                    aorusActionFrames.append(itemFrame)\n" + accessibility_tail + _ALERT_SEPARATORS
            if thirteen_two_old in text or thirteen_two_new in text:
                old, new = thirteen_two_old, thirteen_two_new
        text = _edit(text, old, new, "alert screen")
    path.write_text(text, encoding="utf-8")

    path = tg / "submodules/TelegramUI/Components/AlertComponent/Sources/AlertActionComponent.swift"
    text = _read(path)
    text = _edit(
        text,
        "    static let actionHeight: CGFloat = 48.0\n",
        "    static let actionHeight: CGFloat = AorusOldInterface.isEnabled ? 44.0 : 48.0 // " + MARK + "\n",
        "alert button height",
    )
    text = _edit(
        text,
        "            transition.setBackgroundColor(view: self.backgroundView, color: component.theme.background)\n"
        "            transition.setAlpha(view: self.backgroundView, alpha: buttonAlpha)\n"
        "            self.backgroundView.layer.cornerRadius = availableSize.height * 0.5\n",
        "            transition.setBackgroundColor(view: self.backgroundView, color: component.theme.background)\n"
        "            if AorusOldInterface.isEnabled {\n"
        "                // " + MARK + ": a plain button on the alert, lit only while pressed.\n"
        "                transition.setAlpha(view: self.backgroundView, alpha: self.isEnabled && component.isHighlighted ? 1.0 : 0.0)\n"
        "                self.backgroundView.layer.cornerRadius = 0.0\n"
        "                if let titleView = self.title.view {\n"
        "                    transition.setAlpha(view: titleView, alpha: self.hasProgress ? 0.0 : (self.isEnabled ? 1.0 : 0.5))\n"
        "                }\n"
        "            } else {\n"
        "                transition.setAlpha(view: self.backgroundView, alpha: buttonAlpha)\n"
        "                self.backgroundView.layer.cornerRadius = availableSize.height * 0.5\n"
        "            }\n",
        "alert button look",
    )
    path.write_text(text, encoding="utf-8")


def _patch_toasts(tg: Path) -> None:
    # The notice at the bottom of the screen: 12.0 rounded it by 14 points, 49 points high.
    path = tg / "submodules/UndoUI/Sources/UndoOverlayControllerNode.swift"
    text = _read(path)
    text = _edit(
        text,
        "        self.panelNode.cornerRadius = 25.0\n",
        "        self.panelNode.cornerRadius = AorusOldInterface.isEnabled ? 14.0 : 25.0 // " + MARK + "\n",
        "toast corners",
    )
    text = _edit(
        text,
        "        contentHeight = max(50.0, contentHeight)\n",
        "        contentHeight = max(AorusOldInterface.isEnabled ? 49.0 : 50.0, contentHeight) // " + MARK + "\n",
        "toast height",
    )
    path.write_text(text, encoding="utf-8")


def _patch_lens(tg: Path) -> None:
    # The selection in folder tabs and the other lens bars: a plain pill, as on systems
    # before iOS 26, rather than the lens that bends what is under it.
    path = tg / "submodules/TelegramUI/Components/LiquidLens/Sources/LiquidLensView.swift"
    text = _read(path)
    text = _edit(
        text,
        "public init(kind: Kind, backgroundTintColor: GlassBackgroundView.TintColor = GlassBackgroundView.TintColor(kind: .panel))",
        "public init(kind: Kind, backgroundTintColor: GlassBackgroundView.TintColor = GlassBackgroundView.TintColor(kind: .panel), aorusUsesNativeAppearance: Bool = false)",
        "native lens appearance for opt-in surfaces",
    )
    text = _edit(
        text,
        "        if #available(iOS 26.0, *) {\n",
        "        if #available(iOS 26.0, *), !AorusOldInterface.isEnabled || aorusUsesNativeAppearance { // " + MARK + "\n",
        "lens",
    )
    text = _edit(
        text, "self.backgroundView = GlassBackgroundView()",
        "self.backgroundView = GlassBackgroundView(frame: .zero, aorusUsesNativeAppearance: aorusUsesNativeAppearance)",
        "opt-in lens background",
    )
    path.write_text(text, encoding="utf-8")

    path = tg / "submodules/TelegramUI/Components/GlassBackgroundComponent/Sources/GlassBackgroundComponent.swift"
    text = _read(path)
    native = "    public override init(frame: CGRect) {\n        if #available(iOS 26.0, *), !GlassBackgroundView.useCustomGlassImpl {"
    classic = """    private let aorusUsesNativeAppearance: Bool

    public override convenience init(frame: CGRect) {
        self.init(frame: frame, aorusUsesNativeAppearance: false)
    }

    public init(frame: CGRect, aorusUsesNativeAppearance: Bool) {
        self.aorusUsesNativeAppearance = aorusUsesNativeAppearance
        if AorusOldInterface.isEnabled && !aorusUsesNativeAppearance {
            self.legacyView = nil
            self.legacyHighlightContainerView = nil
            self.legacyHighlightClippingContext = nil
            self.nativeView = nil
            self.nativeViewClippingContext = nil
            self.nativeParamsView = nil
            self.foregroundView = nil
            self.shadowView = nil
        } else if #available(iOS 26.0, *), !GlassBackgroundView.useCustomGlassImpl {"""
    text = _edit(text, native, classic, "plain classic background construction")
    native = "    public init(spacing: CGFloat = 7.0) {\n        self.spacing = spacing\n        if #available(iOS 26.0, *), !GlassBackgroundView.useCustomGlassImpl {"
    classic = "    public init(spacing: CGFloat = 7.0, aorusUsesNativeAppearance: Bool = false) {\n        self.spacing = spacing\n        if #available(iOS 26.0, *), !AorusOldInterface.isEnabled || aorusUsesNativeAppearance, !GlassBackgroundView.useCustomGlassImpl {"
    text = _edit(text, native, classic, "plain classic container construction")
    text = _edit(text, "        if let filter = CALayer.luminanceToAlpha() {",
                 "        if !AorusOldInterface.isEnabled || aorusUsesNativeAppearance, let filter = CALayer.luminanceToAlpha() {",
                 "classic backgrounds do not allocate the unused glass mask filter")
    text = _edit(
        text,
        "    init(maskContentView: UIView) {\n",
        "    private let aorusUsesNativeAppearance: Bool\n\n"
        "    init(maskContentView: UIView, aorusUsesNativeAppearance: Bool) {\n"
        "        self.aorusUsesNativeAppearance = aorusUsesNativeAppearance\n",
        "preserve the native glass mask",
    )
    text = _edit(
        text, "ContentContainer(maskContentView: self.maskContentView)",
        "ContentContainer(maskContentView: self.maskContentView, aorusUsesNativeAppearance: aorusUsesNativeAppearance)",
        "apply the mask mode to the glass content",
    )
    text = _edit(text, "        if let subview = subview as? GlassBackgroundView.ContentView {",
                 "        if !AorusOldInterface.isEnabled || self.aorusUsesNativeAppearance, let subview = subview as? GlassBackgroundView.ContentView {",
                 "classic content does not mount or access unused tint masks", count=2)
    path.write_text(text, encoding="utf-8")

    path = tg / "submodules/TelegramUI/Components/TabBarComponent/Sources/TabBarComponent.swift"
    text = _read(path)
    if "        aorusHeaderFont: UIFont? = nil\n" in text:
        return
    text = _edit(
        text, "    public let usesSystemLayout: Bool\n",
        "    public let usesSystemLayout: Bool\n"
        "    private let aorusUsesNativeAppearance: Bool\n"
        "    private let aorusHeaderFont: UIFont?\n",
        "native market bar appearance field",
    )
    last_option = "        compactPanel: Bool = false\n" if "        compactPanel: Bool = false\n" in text else "        usesSystemLayout: Bool = true\n"
    text = _edit(
        text, last_option,
        last_option.rstrip("\n") + ",\n"
        "        aorusUsesNativeAppearance: Bool = false,\n"
        "        aorusHeaderFont: UIFont? = nil\n",
        "native market bar appearance option",
    )
    text = _edit(
        text, "        self.usesSystemLayout = usesSystemLayout\n",
        "        self.usesSystemLayout = usesSystemLayout\n"
        "        self.aorusUsesNativeAppearance = aorusUsesNativeAppearance\n"
        "        self.aorusHeaderFont = aorusHeaderFont\n",
        "store the native market bar appearance",
    )
    text = _edit(
        text, "        if lhs.usesSystemLayout != rhs.usesSystemLayout {\n",
        "        if lhs.usesSystemLayout != rhs.usesSystemLayout || lhs.aorusUsesNativeAppearance != rhs.aorusUsesNativeAppearance || lhs.aorusHeaderFont != rhs.aorusHeaderFont {\n",
        "compare tab bar appearance",
    )
    text = _edit(
        text,
        "        public override init(frame: CGRect) {\n"
        "            self.backgroundContainer = GlassBackgroundContainerView()\n"
        "            self.liquidLensView = LiquidLensView(kind: .externalContainer, backgroundTintColor: GlassBackgroundView.TintColor(kind: .untinted))",
        "        public override convenience init(frame: CGRect) {\n"
        "            self.init(frame: frame, aorusUsesNativeAppearance: false)\n"
        "        }\n\n"
        "        fileprivate init(frame: CGRect, aorusUsesNativeAppearance: Bool) {\n"
        "            self.backgroundContainer = GlassBackgroundContainerView(aorusUsesNativeAppearance: aorusUsesNativeAppearance)\n"
        "            self.liquidLensView = LiquidLensView(kind: .externalContainer, backgroundTintColor: GlassBackgroundView.TintColor(kind: .untinted), aorusUsesNativeAppearance: aorusUsesNativeAppearance)",
        "leave native glass intact for the plugin bar",
    )
    text = _edit(
        text,
        "    public func makeView() -> View {\n        return View(frame: CGRect())\n",
        "    public func makeView() -> View {\n        return View(frame: CGRect(), aorusUsesNativeAppearance: self.aorusUsesNativeAppearance)\n",
        "instantiate the native plugin tab bar",
    )
    text = _edit(
        text,
        "    let isUnconstrained: Bool\n",
        "    let isUnconstrained: Bool\n"
        "    let aorusUsesNativeAppearance: Bool\n"
        "    let aorusHeaderFont: UIFont?\n",
        "keep native appearance through item layout",
    )
    text = _edit(
        text,
        "isSystemLayout: Bool, isUnconstrained: Bool) {\n",
        "isSystemLayout: Bool, isUnconstrained: Bool, aorusUsesNativeAppearance: Bool, aorusHeaderFont: UIFont?) {\n",
        "select native tab icon colours",
    )
    text = _edit(
        text,
        "        self.isUnconstrained = isUnconstrained\n",
        "        self.isUnconstrained = isUnconstrained\n"
        "        self.aorusUsesNativeAppearance = aorusUsesNativeAppearance\n"
        "        self.aorusHeaderFont = aorusHeaderFont\n",
        "store the native item appearance",
    )
    text = _edit(
        text,
        "        if lhs.isUnconstrained != rhs.isUnconstrained {\n",
        "        if lhs.isUnconstrained != rhs.isUnconstrained || lhs.aorusUsesNativeAppearance != rhs.aorusUsesNativeAppearance || lhs.aorusHeaderFont != rhs.aorusHeaderFont {\n",
        "compare the native item appearance",
    )
    text = _edit(
        text,
        "isUnconstrained: true\n",
        "isUnconstrained: true,\n"
        "                        aorusUsesNativeAppearance: component.aorusUsesNativeAppearance,\n"
        "                        aorusHeaderFont: component.aorusHeaderFont\n",
        "measure using the native item appearance",
    )
    text = _edit(
        text,
        "isUnconstrained: false\n",
        "isUnconstrained: false,\n"
        "                        aorusUsesNativeAppearance: component.aorusUsesNativeAppearance,\n"
        "                        aorusHeaderFont: component.aorusHeaderFont\n",
        "draw both layers with the native item appearance", count=2,
    )
    text = _edit(
        text, "            if isSystemLayout {\n                barHeight = tabBarSystemBarThickness\n",
        "            if component.aorusHeaderFont != nil {\n"
        "                barHeight = 40.0\n"
        "            } else if isSystemLayout {\n"
        "                barHeight = tabBarSystemBarThickness\n",
        "keep the title switcher 40 points tall",
    )
    text = _edit(
        text, "            if isSystemLayout {\n                itemsLayout = tabBarSystemItemsLayout",
        """            if component.aorusHeaderFont != nil {
                let widths = titleWidths.map { $0 + 52.0 }
                let contentWidth = widths.reduce(0.0, +)
                let ratio = min(1.0, max(0.0, availableLength - innerInset * 2.0) / max(1.0, contentWidth))
                var x = innerInset
                let frames = widths.map { width -> CGRect in
                    let width = width * ratio
                    defer { x += width }
                    return CGRect(x: x, y: innerInset, width: width, height: barHeight - innerInset * 2.0)
                }
                itemsLayout = TabBarItemsLayout(size: CGSize(width: x + innerInset, height: barHeight), itemFrames: frames)
            } else if isSystemLayout {
                itemsLayout = tabBarSystemItemsLayout""",
        "lay out navigation title segments using their original widths",
    )
    item_update = "        func update(component: ItemComponent, availableSize: CGSize, state: EmptyComponentState, environment: Environment<Empty>, transition: ComponentTransition) -> CGSize {\n"
    text = _edit(
        text, item_update,
        """        private var aorusHeaderLabel: UILabel?
        private var aorusHeaderIcon: UIImageView?

        private func updateAorusHeader(item: UITabBarItem, font: UIFont, component: ItemComponent, size: CGSize, transition: ComponentTransition) -> CGSize {
            let title = item.title ?? ""
            let idealTitleWidth = ceil((title as NSString).size(withAttributes: [.font: font]).width)
            if component.isUnconstrained {
                return CGSize(width: idealTitleWidth, height: size.height)
            }
            let label: UILabel
            let icon: UIImageView
            if let currentLabel = self.aorusHeaderLabel, let currentIcon = self.aorusHeaderIcon {
                label = currentLabel
                icon = currentIcon
            } else {
                label = UILabel()
                label.lineBreakMode = .byTruncatingTail
                label.isAccessibilityElement = false
                icon = UIImageView()
                icon.contentMode = .center
                self.aorusHeaderLabel = label
                self.aorusHeaderIcon = icon
                self.contextContainerView.contentView.addSubview(label)
                self.contextContainerView.contentView.addSubview(icon)
            }
            let color = component.isSelected && component.tintSelectedItem ? component.theme.rootController.tabBar.selectedTextColor : tabBarUnselectedItemColor(theme: component.theme)
            label.font = font
            label.text = title
            label.textColor = color
            icon.image = component.isSelected ? item.selectedImage : item.image
            icon.tintColor = color
            let glyphWidth: CGFloat = size.width >= 24.0 ? 18.0 : 0.0
            let gap: CGFloat = glyphWidth > 0.0 ? 6.0 : 0.0
            let titleWidth = min(idealTitleWidth, max(0.0, size.width - glyphWidth - gap - 8.0))
            let x = floor((size.width - glyphWidth - gap - titleWidth) / 2.0)
            icon.isHidden = glyphWidth == 0.0
            transition.setFrame(view: icon, frame: CGRect(x: x, y: 0.0, width: glyphWidth, height: size.height))
            transition.setFrame(view: label, frame: CGRect(x: x + glyphWidth + gap, y: 0.0, width: titleWidth, height: size.height))
            let frame = CGRect(origin: .zero, size: size)
            transition.setFrame(view: self.contextContainerView, frame: frame)
            transition.setFrame(view: self.contextContainerView.contentView, frame: frame)
            self.contextContainerView.contentRect = frame
            return size
        }

""" + item_update + """            if let font = component.aorusHeaderFont, case let .tabBarItem(item) = component.item.content {
                return self.updateAorusHeader(item: item, font: font, component: component, size: availableSize, transition: transition)
            }
""",
        "render horizontal navigation title content in the native lens layers",
    )
    path.write_text(text, encoding="utf-8")

def _patch_context_menus(tg: Path) -> None:
    # 12.0's menu: rounded by 14 points, the pressed row lit edge to edge.
    path = tg / "submodules/TelegramUI/Components/ContextControllerImpl/Sources/ContextControllerActionsStackNode.swift"
    text = _read(path)
    if "fromCornerRadius: normalCornerRadius" in text:
        text = _edit(
            text,
            "fromCornerRadius: normalCornerRadius, toCornerRadius: 30.0,",
            "fromCornerRadius: normalCornerRadius, toCornerRadius: AorusOldInterface.isEnabled ? 14.0 : 30.0,",
            "menu opening corners",
        )
        text = _edit(
            text,
            "toRect: toRect, fromCornerRadius: 30.0,",
            "toRect: toRect, fromCornerRadius: AorusOldInterface.isEnabled ? 14.0 : 30.0,",
            "menu closing corners",
        )
    text = _edit(
        text,
        "            self.contentContainer.update(size: size, cornerRadius: min(30.0, size.height * 0.5), isDark: presentationData.theme.overallDarkAppearance, tintColor:",
        "            self.contentContainer.update(size: size, cornerRadius: AorusOldInterface.isEnabled ? min(14.0, size.height * 0.5) : min(30.0, size.height * 0.5), isDark: presentationData.theme.overallDarkAppearance, tintColor:",
        "menu corners",
    )
    text = _edit(
        text,
        "                let highlightFrame = CGRect(origin: CGPoint(x: 10.0, y: highlightedItemFrame.minY), size: CGSize(width: combinedSize.width - 10.0 * 2.0, height: highlightedItemFrame.height))\n"
        "                highlightTransition.setFrame(view: self.highlightedItemBackgroundView, frame: highlightFrame)\n"
        "                highlightTransition.setCornerRadius(layer: self.highlightedItemBackgroundView.layer, cornerRadius: min(20.0, highlightFrame.height * 0.5))\n",
        "                let aorusHighlightInset: CGFloat = AorusOldInterface.isEnabled ? 0.0 : 10.0 // " + MARK + "\n"
        "                let highlightFrame = CGRect(origin: CGPoint(x: aorusHighlightInset, y: highlightedItemFrame.minY), size: CGSize(width: combinedSize.width - aorusHighlightInset * 2.0, height: highlightedItemFrame.height))\n"
        "                highlightTransition.setFrame(view: self.highlightedItemBackgroundView, frame: highlightFrame)\n"
        "                highlightTransition.setCornerRadius(layer: self.highlightedItemBackgroundView.layer, cornerRadius: AorusOldInterface.isEnabled ? 0.0 : min(20.0, highlightFrame.height * 0.5))\n",
        "menu highlight",
    )
    text = _edit(
        text,
        "                self.highlightedItemBackgroundView.backgroundColor = presentationData.theme.overallDarkAppearance ? UIColor.white : UIColor.black\n"
        "                self.highlightedItemBackgroundView.setMonochromaticEffect(tintColor: self.highlightedItemBackgroundView.backgroundColor)\n",
        "                if AorusOldInterface.isEnabled {\n"
        "                    // " + MARK + ": 12.0 lit the pressed row in the theme's own colour.\n"
        "                    self.highlightedItemBackgroundView.backgroundColor = presentationData.theme.contextMenu.itemHighlightedBackgroundColor\n"
        "                    self.highlightedItemBackgroundView.setMonochromaticEffect(tintColor: nil)\n"
        "                } else {\n"
        "                    self.highlightedItemBackgroundView.backgroundColor = presentationData.theme.overallDarkAppearance ? UIColor.white : UIColor.black\n"
        "                    self.highlightedItemBackgroundView.setMonochromaticEffect(tintColor: self.highlightedItemBackgroundView.backgroundColor)\n"
        "                }\n",
        "menu highlight colour",
    )
    text = _edit(
        text,
        "                    ComponentTransition(alphaTransition).setAlpha(view: self.highlightedItemBackgroundView, alpha: 0.1)\n",
        "                    ComponentTransition(alphaTransition).setAlpha(view: self.highlightedItemBackgroundView, alpha: AorusOldInterface.isEnabled ? 1.0 : 0.1)\n",
        "menu highlight alpha",
    )
    text = _patch_context_menu_items(text)
    path.write_text(text, encoding="utf-8")


_MENU_ITEM_SEPARATORS = '''            if AorusOldInterface.isEnabled {
                // AorusGram: old interface: 12.0's hairline between the rows of a menu, and between
                // its groups as well -- left out only under the last row and where a row asks for
                // none. The boundary between two groups is a hairline like any other; the band
                // Telegram draws there read as a hole in the menu.
                while self.aorusItemSeparators.count < self.itemNodes.count {
                    let separatorNode = ASDisplayNode()
                    separatorNode.isUserInteractionEnabled = false
                    self.insertSubnode(separatorNode, at: 0)
                    self.aorusItemSeparators.append(separatorNode)
                }
                for i in 0 ..< self.aorusItemSeparators.count {
                    let separatorNode = self.aorusItemSeparators[i]
                    guard i < self.itemNodes.count else {
                        separatorNode.isHidden = true
                        continue
                    }
                    let itemNode = self.itemNodes[i].node
                    // A group boundary has no height of its own, so the row above it draws the
                    // line; a row with nothing but boundaries below it is the last row.
                    var separatorHidden = itemNode is ContextControllerActionsListSeparatorItemNode
                    if !separatorHidden {
                        separatorHidden = !self.itemNodes[(i + 1)...].contains(where: { !($0.node is ContextControllerActionsListSeparatorItemNode) })
                    }
                    if let customItemNode = itemNode as? ContextControllerActionsListCustomItemNode, let customNode = customItemNode.itemNode, !customNode.needsSeparator {
                        separatorHidden = true
                    }
                    separatorNode.backgroundColor = presentationData.theme.contextMenu.itemSeparatorColor
                    separatorNode.isHidden = separatorHidden
                    let itemFrame = itemNode.frame
                    let separatorFrame = CGRect(origin: CGPoint(x: itemFrame.minX, y: itemFrame.maxY), size: CGSize(width: itemFrame.width, height: UIScreenPixel))
                    if separatorNode.frame.isEmpty {
                        separatorNode.frame = separatorFrame
                    } else {
                        transition.updateFrame(node: separatorNode, frame: separatorFrame, beginWithCurrentState: true)
                    }
                }
            }
            
'''


def _patch_context_menu_items(text: str) -> str:
    # A row of 12.0's long-press menu: its title 16 points in, its icon on the right 12 points
    # from the edge, a hairline between rows and between groups, and no padding above the first
    # row or under the last.
    text = _edit(
        text,
        "        let sideInset: CGFloat = 18.0\n"
        "        let verticalInset: CGFloat = 11.0\n"
        "        let titleSubtitleSpacing: CGFloat = 1.0\n"
        "        let iconSideInset: CGFloat = 20.0\n",
        "        let sideInset: CGFloat = AorusOldInterface.isEnabled ? 16.0 : 18.0 // " + MARK + "\n"
        "        let verticalInset: CGFloat = 11.0\n"
        "        let titleSubtitleSpacing: CGFloat = 1.0\n"
        "        let iconSideInset: CGFloat = AorusOldInterface.isEnabled ? 12.0 : 20.0\n",
        "menu row insets",
    )
    text = _edit(
        text,
        "            var subtitleFrame = CGRect(origin: CGPoint(x: titleFrame.minX, y: titleFrame.maxY + titleSubtitleSpacing), size: subtitleSize)\n"
        "            if iconSize != nil {\n"
        "                titleFrame.origin.x = iconSideInset + 40.0\n"
        "                subtitleFrame.origin.x = titleFrame.minX\n"
        "            }\n",
        "            var subtitleFrame = CGRect(origin: CGPoint(x: titleFrame.minX, y: titleFrame.maxY + titleSubtitleSpacing), size: subtitleSize)\n"
        "            if AorusOldInterface.isEnabled {\n"
        "                // " + MARK + ": 12.0's title, after the small icon on the left when there is one,\n"
        "                // or after the icon itself when the row puts it there.\n"
        "                if self.item.additionalLeftIcon != nil {\n"
        "                    titleFrame = titleFrame.offsetBy(dx: 26.0, dy: 0.0)\n"
        "                    subtitleFrame = subtitleFrame.offsetBy(dx: 26.0, dy: 0.0)\n"
        "                } else if iconSize != nil && self.item.iconPosition == .left {\n"
        "                    titleFrame = titleFrame.offsetBy(dx: 36.0, dy: 0.0)\n"
        "                    subtitleFrame = subtitleFrame.offsetBy(dx: 36.0, dy: 0.0)\n"
        "                }\n"
        "            } else if iconSize != nil {\n"
        "                titleFrame.origin.x = iconSideInset + 40.0\n"
        "                subtitleFrame.origin.x = titleFrame.minX\n"
        "            }\n",
        "menu row title",
    )
    text = _edit(
        text,
        "                        x: iconSideInset + floor((standardIconWidth - iconSize.width) * 0.5),\n",
        "                        x: AorusOldInterface.isEnabled && self.item.iconPosition != .left ? size.width - iconSideInset - max(standardIconWidth, iconSize.width) + floor((max(standardIconWidth, iconSize.width) - iconSize.width) / 2.0) : iconSideInset + floor((standardIconWidth - iconSize.width) * 0.5),\n",
        "menu row icon",
    )
    text = _edit(
        text,
        "                        x: size.width - iconSideInset - additionalIconSize.width,\n",
        "                        x: AorusOldInterface.isEnabled ? (self.item.iconPosition == .left ? size.width - additionalIconSize.width - 10.0 : 10.0) : size.width - iconSideInset - additionalIconSize.width,\n",
        "menu row small icon",
    )
    text = _edit(
        text,
        "    func update(presentationData: PresentationData, constrainedSize: CGSize) -> (minSize: CGSize, apply: (_ size: CGSize, _ transition: ContainedViewLayoutTransition) -> Void) {\n"
        "        return (minSize: CGSize(width: 0.0, height: 20.0), apply: { size, transition in\n",
        "    func update(presentationData: PresentationData, constrainedSize: CGSize) -> (minSize: CGSize, apply: (_ size: CGSize, _ transition: ContainedViewLayoutTransition) -> Void) {\n"
        "        if AorusOldInterface.isEnabled {\n"
        "            // " + MARK + ": the boundary between the groups of a menu takes no room: the\n"
        "            // row above it draws the same hairline as between any two rows. Telegram's band\n"
        "            // there, seven points of shade, read as a gap between two of the menu's rows.\n"
        "            return (minSize: CGSize(width: 0.0, height: 0.0), apply: { _, _ in\n"
        "                self.separatorView.isHidden = true\n"
        "                self.backgroundColor = nil\n"
        "            })\n"
        "        }\n"
        "        return (minSize: CGSize(width: 0.0, height: 20.0), apply: { size, transition in\n",
        "menu group band",
    )
    text = _edit(
        text,
        "            let verticalInset: CGFloat = 10.0\n"
        "            \n"
        "            var itemNodeLayouts: [(minSize: CGSize, apply: (_ size: CGSize, _ transition: ContainedViewLayoutTransition) -> Void)] = []\n",
        "            let verticalInset: CGFloat = AorusOldInterface.isEnabled ? 0.0 : 10.0 // " + MARK + "\n"
        "            \n"
        "            var itemNodeLayouts: [(minSize: CGSize, apply: (_ size: CGSize, _ transition: ContainedViewLayoutTransition) -> Void)] = []\n",
        "menu padding",
    )
    text = _edit(
        text,
        "        private let highlightedItemBackgroundView: UIView\n"
        "        private var highlightedItemNode: Item?\n",
        "        private let highlightedItemBackgroundView: UIView\n"
        "        private var highlightedItemNode: Item?\n"
        "        private var aorusItemSeparators: [ASDisplayNode] = [] // " + MARK + "\n",
        "menu separators field",
    )
    text = _edit(
        text,
        "            if let tip = self.tip {\n"
        "                let tipNode: InnerTextSelectionTipContainerNode\n",
        _MENU_ITEM_SEPARATORS
        + "            if let tip = self.tip {\n"
        "                let tipNode: InnerTextSelectionTipContainerNode\n",
        "menu separators",
    )
    return text



# The screens 12.0 drew under its own 44-point bar, rather than under a header a component lays
# out for the taller bar of 12.9.2: the lists of settings, a chat, the calls.
_CLASSIC_HEIGHT_SCREENS = (
    ("submodules/ItemListUI/Sources/ItemListController.swift", "        self._hasGlassStyle = true\n"),
    ("submodules/TelegramUI/Sources/ChatController.swift", "        self._hasGlassStyle = true\n"),
    ("submodules/CallListUI/Sources/CallListController.swift", "        self.tabBarItemContextActionType = .always\n"),
    ("submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreen.swift", "        self._hasGlassStyle = true\n"),
    # Screens built from components that 12.0 already had and laid out the same way, from the
    # bar's height down: they take 12.0's bar again. Those 12.9.2 redrew for its taller bar, or
    # added, keep the bar they were drawn for.
    ("submodules/TelegramUI/Components/ForumCreateTopicScreen/Sources/ForumCreateTopicScreen.swift", "        }), navigationBarAppearance: .default)\n"),
    ("submodules/TelegramUI/Components/ForumSettingsScreen/Sources/ForumSettingsScreen.swift", "        ), navigationBarAppearance: .default, theme: .default, updatedPresentationData: nil)\n"),
    ("submodules/TelegramUI/Components/PeerAllowedReactionsScreen/Sources/PeerAllowedReactionsScreen.swift", "        ), navigationBarAppearance: .default, theme: .default)\n"),
    ("submodules/TelegramUI/Components/Settings/BusinessIntroSetupScreen/Sources/BusinessIntroSetupScreen.swift", "        ), navigationBarAppearance: .default, theme: .default, updatedPresentationData: nil)\n"),
    ("submodules/TelegramUI/Components/Settings/BusinessHoursSetupScreen/Sources/BusinessHoursSetupScreen.swift", "        ), navigationBarAppearance: .default, theme: .default, updatedPresentationData: nil)\n"),
    ("submodules/TelegramUI/Components/Settings/BusinessHoursSetupScreen/Sources/BusinessDaySetupScreen.swift", "        ), navigationBarAppearance: .default, theme: .default, updatedPresentationData: nil)\n"),
    ("submodules/TelegramUI/Components/Settings/BusinessLocationSetupScreen/Sources/BusinessLocationSetupScreen.swift", "        ), navigationBarAppearance: .default, theme: .default, updatedPresentationData: nil)\n"),
    ("submodules/TelegramUI/Components/Settings/ChatbotSetupScreen/Sources/BusinessRecipientListScreen.swift", "        ), navigationBarAppearance: .default, theme: .default, updatedPresentationData: nil)\n"),
    ("submodules/TelegramUI/Components/Settings/AutomaticBusinessMessageSetupScreen/Sources/AutomaticBusinessMessageSetupScreen.swift", "        ), navigationBarAppearance: .default, theme: .default, updatedPresentationData: nil)\n"),
    ("submodules/TelegramUI/Components/Settings/AutomaticBusinessMessageSetupScreen/Sources/BusinessLinksSetupScreen.swift", "        ), navigationBarAppearance: .default, theme: .default, updatedPresentationData: nil)\n"),
    ("submodules/TelegramUI/Components/PeerInfo/PeerInfoStoryGridScreen/Sources/StorySearchGridScreen.swift", "        ), navigationBarAppearance: .default, theme: .default)\n"),
    ("submodules/TelegramUI/Components/PeerInfo/PeerInfoStoryGridScreen/Sources/PeerInfoStoryGridScreen.swift", "        ), navigationBarAppearance: .default, theme: .default)\n"),
    ("submodules/TelegramUI/Components/PeerInfo/AffiliateProgramSetupScreen/Sources/AffiliateProgramSetupScreen.swift", "        ), navigationBarAppearance: .default, theme: .default)\n"),
    ("submodules/TelegramUI/Components/PeerInfo/PostSuggestionsSettingsScreen/Sources/PostSuggestionsSettingsScreen.swift", "        ), navigationBarAppearance: .default, theme: .default, updatedPresentationData: nil)\n"),
    ("submodules/TelegramUI/Components/PeerInfo/PeerInfoVisualMediaPaneNode/Sources/AddGiftsScreen.swift", "        ), navigationBarAppearance: .default, theme: .default, updatedPresentationData: nil)\n"),
    # The media viewers: 12.0's 44-point black bar.
    ("submodules/GalleryUI/Sources/GalleryController.swift", "        super.init(navigationBarPresentationData: NavigationBarPresentationData(theme: GalleryController.darkNavigationTheme, strings: NavigationBarStrings(presentationStrings: self.presentationData.strings)))\n"),
    ("submodules/PeerAvatarGalleryUI/Sources/AvatarGalleryController.swift", "        super.init(navigationBarPresentationData: NavigationBarPresentationData(theme: GalleryController.darkNavigationTheme, strings: NavigationBarStrings(presentationStrings: self.presentationData.strings)))\n"),
    ("submodules/InstantPageUI/Sources/InstantPageGalleryController.swift", "        super.init(navigationBarPresentationData: NavigationBarPresentationData(theme: GalleryController.darkNavigationTheme, strings: NavigationBarStrings(presentationStrings: self.presentationData.strings)))\n"),
    ("submodules/PassportUI/Sources/SecureIdDocumentGalleryController.swift", "        super.init(navigationBarPresentationData: NavigationBarPresentationData(theme: GalleryController.darkNavigationTheme, strings: NavigationBarStrings(presentationStrings: self.presentationData.strings)))\n"),
)


def _patch_classic_heights(tg: Path) -> None:
    # 12.0's bar was 44 points tall, 56 in a sheet held upright; 12.9.2 made every bar 60, 68
    # in a sheet. Restore this consistently, including attachment controllers and
    # screens created by plugins, before their children compute navigation insets.
    path = tg / "submodules/Display/Source/ViewController.swift"
    text = _read(path)
    if "public var aorusClassicNavigationHeight:" not in text:
        text = _edit(
            text,
            "    open var _hasGlassStyle: Bool = false\n",
            "    open var _hasGlassStyle: Bool = false\n"
            "    public var aorusClassicNavigationHeight: Bool = false\n"
            "    public var aorusUsesClassicNavigationHeight: Bool {\n"
            "        return !self.aorusUsesNativeNavigationBar && AorusOldInterface.isEnabled\n"
            "    }\n",
            "classic bar height field",
        )
    text = _edit(
        text,
        "    open var _hasGlassStyle: Bool = false\n",
        "    private var aorusRequestedGlassStyle: Bool = false\n"
        "    public let aorusUsesNativeNavigationBar: Bool\n"
        "    open var _hasGlassStyle: Bool {\n"
        "        get { return self.aorusRequestedGlassStyle && (self.aorusUsesNativeNavigationBar || !AorusOldInterface.isEnabled) }\n"
        "        set { self.aorusRequestedGlassStyle = newValue }\n"
        "    }\n", "controller rendering style",
    )
    text = _edit(
        text,
        "    public init(navigationBarPresentationData: NavigationBarPresentationData?) {\n",
        "    public init(navigationBarPresentationData: NavigationBarPresentationData?) {\n"
        "        self.aorusUsesNativeNavigationBar = navigationBarPresentationData?.aorusUsesNativeAppearance ?? false\n",
        "read the navigation appearance before constructing the bar",
    )
    text = _edit(
        text,
        "if self._presentedInModal && self._hasGlassStyle {\n",
        "if self._presentedInModal && self._hasGlassStyle && !self.aorusUsesClassicNavigationHeight {\n",
        "glass sheet bar",
        count=3,
    )
    text = _edit(
        text,
        "            defaultNavigationBarHeight = 60.0\n"
        "        }\n",
        "            defaultNavigationBarHeight = 60.0\n"
        "        }\n"
        "        if self.aorusUsesClassicNavigationHeight {\n"
        "            defaultNavigationBarHeight = self._presentedInModal && layout.orientation == .portrait ? 56.0 : 44.0\n"
        "        }\n",
        "classic bar height",
    )
    path.write_text(text, encoding="utf-8")

    for rel, anchor in _CLASSIC_HEIGHT_SCREENS:
        path = tg / rel
        text = _read(path)
        text = _edit(
            text,
            anchor,
            anchor + "        self.aorusClassicNavigationHeight = true // " + MARK + "\n",
            f"{path.name} classic bar height",
        )
        path.write_text(text, encoding="utf-8")

    # The classic bar centres its buttons and title in the height it is given, as 12.0's did:
    # AorusClassicNavigationBar does it itself.

    # A sheet rounded by 10 points, as 12.0 rounded it.
    path = tg / "submodules/Display/Source/Navigation/NavigationModalContainer.swift"
    text = _read(path)
    text = _edit(
        text,
        "                if let controller = controllers.first, controller._hasGlassStyle {\n",
        "                if let controller = controllers.first, controller._hasGlassStyle, !AorusOldInterface.isEnabled {\n",
        "sheet corners",
    )
    text = _edit(
        text,
        "                self.container.cornerRadius = 38.0\n",
        "                self.container.cornerRadius = AorusOldInterface.isEnabled ? 10.0 : 38.0 // " + MARK + "\n",
        "regular sheet corners",
    )
    path.write_text(text, encoding="utf-8")

    # The search field above a list: 36 points tall and rounded by 10.5, 10 points in from the
    # edges, as 12.0 drew it.
    path = tg / "submodules/SearchUI/Sources/NavigationBarSearchContentNode.swift"
    text = _read(path)
    if not _imports_display(text):
        raise RuntimeError("OldInterface: NavigationBarSearchContentNode.swift does not import Display")
    text = _edit(
        text,
        "public let navigationBarSearchContentHeight: CGFloat = 60.0\n",
        "public let navigationBarSearchContentHeight: CGFloat = AorusOldInterface.isEnabled ? 54.0 : 60.0 // " + MARK + "\n",
        "list search height",
    )
    text = _edit(
        text,
        "    override public var nominalHeight: CGFloat {\n"
        "        return 60.0\n"
        "    }\n",
        "    override public var nominalHeight: CGFloat {\n"
        "        return navigationBarSearchContentHeight // " + MARK + "\n"
        "    }\n",
        "list search nominal height",
    )
    text = _edit(
        text,
        "        let padding: CGFloat = 16.0\n",
        "        let padding: CGFloat = AorusOldInterface.isEnabled ? 10.0 : 16.0 // " + MARK + "\n",
        "list search padding",
    )
    text = _edit(
        text,
        "        let fieldHeight: CGFloat = 44.0\n"
        "        let fraction = fieldHeight / self.nominalHeight\n",
        "        let fieldHeight: CGFloat = AorusOldInterface.isEnabled ? 36.0 : 44.0\n"
        "        let fraction = fieldHeight / self.nominalHeight\n",
        "list search field height",
    )
    text = _edit(
        text,
        "        if self.displayGlassBackgroundWhenInactive {\n",
        "        if AorusOldInterface.isEnabled || self.displayGlassBackgroundWhenInactive {\n",
        "list search background",
    )
    path.write_text(text, encoding="utf-8")
    path = tg / "submodules/SearchBarNode/Sources/SearchBarPlaceholderNode.swift"
    text = _read(path)
    text = _edit(
        text,
        "        let cornerRadius = height * 0.5\n",
        "        let cornerRadius = AorusOldInterface.isEnabled ? min(self.fieldStyle.cornerDiameter / 2.0, height / 2.0) : height * 0.5 // " + MARK + "\n",
        "search field corners",
    )
    path.write_text(text, encoding="utf-8")
    # On the chat list the field sat 6 points further in, in a row as wide as the screen less
    # 12 points.
    path = tg / "submodules/TelegramUI/Components/ChatListHeaderComponent/Sources/ChatListNavigationBar.swift"
    text = _read(path)
    text = _edit(
        text,
        "                let searchSize = CGSize(width: currentLayout.size.width, height: navigationBarSearchContentHeight)\n"
        "                var searchFrame = CGRect(origin: CGPoint(x: 0.0, y: ",
        "                let searchSize = CGSize(width: currentLayout.size.width - (AorusOldInterface.isEnabled ? 12.0 : 0.0), height: navigationBarSearchContentHeight) // " + MARK + "\n"
        "                var searchFrame = CGRect(origin: CGPoint(x: AorusOldInterface.isEnabled ? 6.0 : 0.0, y: ",
        "chat list search inset",
    )
    path.write_text(text, encoding="utf-8")

    # The avatar at the right of a chat's bar: 37 points, 10 points nearer the edge, as 12.0
    # placed it in its 44-point bar.
    path = tg / "submodules/TelegramUI/Components/Chat/ChatAvatarNavigationNode/Sources/ChatAvatarNavigationNode.swift"
    text = _read(path)
    text = _edit(
        text,
        "        self.containerNode.frame = CGRect(origin: CGPoint(), size: CGSize(width: 44.0, height: 44.0))\n"
        "        self.avatarNode.frame = self.containerNode.bounds.insetBy(dx: 3.0, dy: 3.0)\n",
        "        if AorusOldInterface.isEnabled {\n"
        "            // " + MARK + ": the avatar as 12.0 placed it.\n"
        "            self.containerNode.frame = CGRect(origin: CGPoint(), size: CGSize(width: 37.0, height: 37.0)).offsetBy(dx: 10.0, dy: 1.0)\n"
        "            self.avatarNode.frame = self.containerNode.bounds\n"
        "        } else {\n"
        "            self.containerNode.frame = CGRect(origin: CGPoint(), size: CGSize(width: 44.0, height: 44.0))\n"
        "            self.avatarNode.frame = self.containerNode.bounds.insetBy(dx: 3.0, dy: 3.0)\n"
        "        }\n",
        "chat avatar frame",
    )
    text = _edit(
        text,
        "        return CGSize(width: 44.0, height: 44.0)\n",
        "        return AorusOldInterface.isEnabled ? CGSize(width: 37.0, height: 37.0) : CGSize(width: 44.0, height: 44.0) // " + MARK + "\n",
        "chat avatar size",
    )
    path.write_text(text, encoding="utf-8")


_CLASSIC_HEADER_BRANCH = """            if AorusOldInterface.isEnabled {
                // AorusGram: old interface: the header 12.0 drew (AorusClassicChatListHeader.swift)
                // in place of the row of capsules.
                let aorusClassicView: AorusClassicChatListHeaderView
                if let current = self.aorusClassicView {
                    aorusClassicView = current
                } else {
                    aorusClassicView = AorusClassicChatListHeaderView(frame: CGRect())
                    aorusClassicView.storyPeerAction = { [weak self] peer in
                        self?.storyPeerAction?(peer)
                    }
                    aorusClassicView.storyContextPeerAction = { [weak self] sourceNode, gesture, peer in
                        self?.storyContextPeerAction?(sourceNode, gesture, peer)
                    }
                    aorusClassicView.storyComposeAction = { [weak self] offset in
                        self?.storyComposeAction?(offset)
                    }
                    self.aorusClassicView = aorusClassicView
                    self.addSubview(aorusClassicView)
                }
                transition.setFrame(view: aorusClassicView, frame: CGRect(origin: CGPoint(), size: availableSize))
                return aorusClassicView.update(component: component, availableSize: availableSize, transition: transition)
            }
"""

_CLASSIC_BACK_TITLES = """            if AorusOldInterface.isEnabled, let primaryContent {
                // AorusGram: old interface: 12.0's back buttons say where they go -- the screen
                // under this one, and, for a forum opened inline, this list (the archive says Back).
                if let previousItem = self.previousItem {
                    switch previousItem {
                    case let .item(item):
                        primaryContent.aorusBackTitle = item.title ?? self.presentationData.strings.Common_Back
                    case .close:
                        primaryContent.aorusBackTitle = self.presentationData.strings.Common_Close
                    }
                }
                if case .chatList(.archive) = self.location {
                    primaryContent.aorusNavigationBackTitle = self.presentationData.strings.Common_Back
                }
            }
"""


def _patch_classic_chat_list_header_view(tg: Path) -> None:
    comps = tg / "submodules/TelegramUI/Components"
    if not (comps / "ChatListHeaderComponent/Sources/AorusClassicChatListHeader.swift").is_file():
        raise RuntimeError("OldInterface: AorusClassicChatListHeader.swift was not copied into ChatListHeaderComponent")
    stories = _read(comps / "Stories/StoryPeerListComponent/Sources/StoryPeerListComponent.swift")
    if "contextPeerAction: @escaping (ContextExtractedContentContainingNode, ContextGesture?, EnginePeer) -> Void" in stories:
        # Telegram 13.2's story list opens a peer's menu from VoiceOver too, with no gesture to
        # hand on: the 12.0 header's action takes the gesture as optional, as the native one does.
        # classic_layout_check compares the snapshot with this one type put back.
        header = comps / "ChatListHeaderComponent/Sources/AorusClassicChatListHeader.swift"
        text = _read(header)
        old_action = "    var storyContextPeerAction: ((ContextExtractedContentContainingNode, ContextGesture, EnginePeer) -> Void)?\n"
        new_action = "    var storyContextPeerAction: ((ContextExtractedContentContainingNode, ContextGesture?, EnginePeer) -> Void)?\n"
        if text.count(old_action) == 1:
            header.write_text(text.replace(old_action, new_action), encoding="utf-8")
        elif text.count(new_action) != 1:
            raise RuntimeError("OldInterface: the classic header's story menu action is missing")

    path = comps / "ChatListHeaderComponent/BUILD"
    text = _read(path)
    text = _edit(
        text,
        '        "//submodules/TelegramUI/Components/NavigationBarComponent",\n',
        '        "//submodules/TelegramUI/Components/NavigationBarComponent",\n'
        '        "//submodules/TelegramUI/Components/MoreHeaderButton",\n',
        "chat list header classic deps",
    )
    path.write_text(text, encoding="utf-8")

    path = comps / "ChatListHeaderComponent/Sources/ChatListHeaderComponent.swift"
    text = _read(path)
    text = _edit(
        text,
        "        public let overflowInfo: [AnyHashable: NavigationBarComponent.OverflowInfo]\n",
        "        public let overflowInfo: [AnyHashable: NavigationBarComponent.OverflowInfo]\n"
        "        // " + MARK + ": what 12.0's back buttons say: this content's, and an inline forum's\n"
        "        // over it (nil: Back, and this content's title).\n"
        "        public var aorusBackTitle: String?\n"
        "        public var aorusNavigationBackTitle: String?\n",
        "chat list header back titles",
    )
    text = _edit(
        text,
        "            if lhs.overflowInfo != rhs.overflowInfo {\n"
        "                return false\n"
        "            }\n",
        "            if lhs.overflowInfo != rhs.overflowInfo {\n"
        "                return false\n"
        "            }\n"
        "            if lhs.aorusBackTitle != rhs.aorusBackTitle || lhs.aorusNavigationBackTitle != rhs.aorusNavigationBackTitle { // " + MARK + "\n"
        "                return false\n"
        "            }\n",
        "chat list header back titles equality",
    )
    text = _edit(
        text,
        "        private var navigationBarStrings: (source: PresentationStrings, value: NavigationBarStrings)?\n",
        "        private var navigationBarStrings: (source: PresentationStrings, value: NavigationBarStrings)?\n"
        "        private var aorusClassicView: AorusClassicChatListHeaderView? // " + MARK + "\n",
        "chat list header classic field",
    )
    text = _edit(
        text,
        "            self.state = state\n"
        "            self.component = component\n",
        "            self.state = state\n"
        "            self.component = component\n"
        + _CLASSIC_HEADER_BRANCH,
        "chat list header classic update",
    )
    text = _edit(
        text,
        "            return self.storyPeerList?.view as? StoryPeerListComponent.View\n",
        "            if let aorusClassicView = self.aorusClassicView { // " + MARK + "\n"
        "                return aorusClassicView.storyPeerListView()\n"
        "            }\n"
        "            return self.storyPeerList?.view as? StoryPeerListComponent.View\n",
        "chat list header classic stories",
    )
    text = _edit(
        text,
        "        override public func hitTest(_ point: CGPoint, with event: UIEvent?) -> UIView? {\n",
        "        override public func hitTest(_ point: CGPoint, with event: UIEvent?) -> UIView? {\n"
        "            if let aorusClassicView = self.aorusClassicView { // " + MARK + "\n"
        "                return aorusClassicView.hitTest(self.convert(point, to: aorusClassicView), with: event)\n"
        "            }\n",
        "chat list header classic hit test",
    )
    text = _edit(
        text,
        "        func openEmojiStatusSetup() {\n",
        "        func openEmojiStatusSetup() {\n"
        "            if let aorusClassicView = self.aorusClassicView { // " + MARK + "\n"
        "                aorusClassicView.openEmojiStatusSetup()\n"
        "                return\n"
        "            }\n",
        "chat list header classic status setup",
    )
    text = _edit(
        text,
        "            return (self.navigationBarView?.primaryTitleView as? ChatListTitleComponent.View)?.titleView\n",
        "            if let aorusClassicView = self.aorusClassicView { // " + MARK + "\n"
        "                return aorusClassicView.findTitleView()\n"
        "            }\n"
        "            return (self.navigationBarView?.primaryTitleView as? ChatListTitleComponent.View)?.titleView\n",
        "chat list header classic title",
    )
    text = _edit(
        text,
        "            return self.navigationBarView?.rightButtonViews ?? [:]\n",
        "            if let aorusClassicView = self.aorusClassicView { // " + MARK + "\n"
        "                return aorusClassicView.rightButtonViews\n"
        "            }\n"
        "            return self.navigationBarView?.rightButtonViews ?? [:]\n",
        "chat list header classic buttons",
    )
    path.write_text(text, encoding="utf-8")

    path = tg / "submodules/ChatListUI/Sources/ChatListController.swift"
    text = _read(path)
    text = _edit(
        text,
        "                overflowInfo: chatListHeaderOverflowInfo(strings: self.presentationData.strings)\n"
        "            )\n"
        "        }\n"
        "        var secondaryContent: ChatListHeaderComponent.Content?\n",
        "                overflowInfo: chatListHeaderOverflowInfo(strings: self.presentationData.strings)\n"
        "            )\n"
        + _CLASSIC_BACK_TITLES
        + "        }\n"
        "        var secondaryContent: ChatListHeaderComponent.Content?\n",
        "chat list back titles",
    )
    path.write_text(text, encoding="utf-8")


def _patch_classic_chat_list_header(tg: Path) -> None:
    # The chat list's header as 12.0 laid it out: the title 5 points under the status bar, the
    # search field right under the title row and 52 points of scroll to hide it, the stories
    # row 83 points tall, the buttons 8 points apart with the right ones at the edge, the back
    # button with a title, and the words and fonts 12.0's buttons had.
    comps = tg / "submodules/TelegramUI/Components"

    path = comps / "ChatListHeaderComponent/Sources/ChatListNavigationBar.swift"
    text = _read(path)
    text = _edit(
        text,
        "private func searchScrollHeightValue() -> CGFloat {\n    return 54.0\n}\n",
        "private func searchScrollHeightValue() -> CGFloat {\n    return AorusOldInterface.isEnabled ? 52.0 : 54.0 // " + MARK + "\n}\n",
        "chat list search scroll",
    )
    text = _edit(
        text,
        "private func storiesHeightValue() -> CGFloat {\n    return 96.0\n}\n",
        "private func storiesHeightValue() -> CGFloat {\n    return AorusOldInterface.isEnabled ? 83.0 : 96.0 // " + MARK + "\n}\n",
        "chat list stories height",
    )
    text = _edit(
        text,
        "visibleSize.height - searchSize.height - self.bottomContentsContainer.bounds.height - 2.0), size: searchSize)\n",
        "visibleSize.height - searchSize.height - self.bottomContentsContainer.bounds.height - (AorusOldInterface.isEnabled ? 0.0 : 2.0)), size: searchSize)\n",
        "chat list search position",
    )
    text = _edit(
        text,
        "                    searchFrame.origin.y = component.statusBarHeight + 8.0\n",
        # While searching, 12.0 kept the placeholder at the foot of the bar, the filters under
        # it: the field itself is laid over the bar's top row (aorus_classic_search).
        "                    searchFrame.origin.y = AorusOldInterface.isEnabled ? visibleSize.height - searchSize.height : component.statusBarHeight + 8.0 // " + MARK + "\n",
        "chat list active search position",
    )
    text = _edit(
        text,
        "                if searchOffsetFraction > 0.0 {\n"
        "                    searchFrame.origin.y -= (60.0 - 44.0) * 0.5 * searchOffsetFraction\n",
        "                if searchOffsetFraction > 0.0 && !AorusOldInterface.isEnabled {\n"
        "                    searchFrame.origin.y -= (60.0 - 44.0) * 0.5 * searchOffsetFraction\n",
        "chat list search shift",
    )
    text = _edit(
        text,
        "                headerContentY = component.statusBarHeight + 10.0\n",
        "                headerContentY = component.statusBarHeight + (AorusOldInterface.isEnabled ? 5.0 : 10.0) // " + MARK + "\n",
        "chat list header position",
    )
    text = _edit(
        text,
        "                contentHeight += 44.0\n"
        "                contentHeight += 9.0\n"
        "                \n"
        "                if component.search != nil {\n"
        "                    contentHeight += navigationBarSearchContentHeight + 2.0\n",
        "                contentHeight += 44.0\n"
        "                if !AorusOldInterface.isEnabled {\n"
        "                    contentHeight += 9.0\n"
        "                }\n"
        "                \n"
        "                if component.search != nil {\n"
        "                    contentHeight += navigationBarSearchContentHeight + (AorusOldInterface.isEnabled ? 0.0 : 2.0) // " + MARK + "\n",
        "chat list header height",
    )
    text = _edit(
        text,
        "            headersContentHeight += 3.0\n"
        "            transition.setBounds(view: self.bottomContentsContainer,",
        "            if !AorusOldInterface.isEnabled || headersContentHeight > 0.0 { // " + MARK + "\n"
        "                headersContentHeight += 3.0\n"
        "            }\n"
        "            transition.setBounds(view: self.bottomContentsContainer,",
        "chat list header panels gap",
    )
    path.write_text(text, encoding="utf-8")

    path = comps / "Stories/StoryPeerListComponent/Sources/StoryPeerListComponent.swift"
    text = _read(path)
    text = _edit(
        text,
        "            let collapsedItemOffsetY: CGFloat = -66.0\n",
        "            let collapsedItemOffsetY: CGFloat = AorusOldInterface.isEnabled ? -54.0 : -66.0 // " + MARK + "\n",
        "stories collapsed offset",
    )
    text = _edit(
        text,
        "y: collapsedItemOffsetY + 14.0 + floor((56.0 - ",
        "y: collapsedItemOffsetY + (AorusOldInterface.isEnabled ? 2.0 : 14.0) + floor((56.0 - ",
        "stories title offset",
        count=3,
    )
    text = _edit(
        text,
        "                containerInsets: UIEdgeInsets(top: 16.0, left: component.leftInset - 4.0,",
        "                containerInsets: UIEdgeInsets(top: AorusOldInterface.isEnabled ? 4.0 : 16.0, left: component.leftInset - 4.0,",
        "stories insets",
    )
    path.write_text(text, encoding="utf-8")

    # The bar's buttons -- 12.0's words where 13 draws a cross or a tick, its regular and bold
    # system fonts, one colour for every button, Close beside a modal stack's first screen -- are
    # AorusClassicNavigationBar's own.
    for rel, old, new in (
        ("submodules/TelegramUI/Sources/ChatInterfaceStateNavigationButtons.swift",
         "                let buttonItem = UIBarButtonItem(title: \"___close\", style: .plain, target: target, action: selector)\n",
         "                let buttonItem = UIBarButtonItem(title: AorusOldInterface.isEnabled ? strings.Common_Close : \"___close\", style: .plain, target: target, action: selector) // " + MARK + "\n"),
        ("submodules/TelegramUI/Components/Stars/StarsPurchaseScreen/Sources/StarsPurchaseScreen.swift",
         "        let cancelItem = UIBarButtonItem(title: \"___close\", style: .plain, target: self, action: #selector(self.cancelPressed))\n",
         "        let cancelItem = UIBarButtonItem(title: AorusOldInterface.isEnabled ? context.sharedContext.currentPresentationData.with { $0 }.strings.Common_Close : \"___close\", style: .plain, target: self, action: #selector(self.cancelPressed)) // " + MARK + "\n"),
        ("submodules/BrowserUI/Sources/BrowserBookmarksScreen.swift",
         "        self.navigationItem.leftBarButtonItem = UIBarButtonItem(title: \"___close\", style: .plain, target: self, action: #selector(self.cancelPressed))\n",
         "        self.navigationItem.leftBarButtonItem = UIBarButtonItem(title: AorusOldInterface.isEnabled ? self.presentationData.strings.Common_Close : \"___close\", style: .plain, target: self, action: #selector(self.cancelPressed)) // " + MARK + "\n"),
    ):
        path = tg / rel
        text = _read(path)
        if not _imports_display(text):
            raise RuntimeError(f"OldInterface: {path.name} does not import Display")
        text = _edit(text, old, new, f"{path.name} close word")
        path.write_text(text, encoding="utf-8")


_EDIT_ACCESSORY_PANEL = """    if let editMessage = chatPresentationInterfaceState.interfaceState.editMessage, chatPresentationInterfaceState.interfaceState.postSuggestionState == nil {
        // AorusGram: old interface: 12.0's panel over the field while a message is edited.
        if let editingUrlPreview = chatPresentationInterfaceState.editingUrlPreview, !editMessage.disableUrlPreviews.contains(editingUrlPreview.url) {
            if let previewPanelNode = currentPanel as? WebpagePreviewAccessoryPanelNode {
                previewPanelNode.interfaceInteraction = interfaceInteraction
                previewPanelNode.replaceWebpage(url: editingUrlPreview.url, webpage: editingUrlPreview.webPage)
                previewPanelNode.updateThemeAndStrings(theme: chatPresentationInterfaceState.theme, strings: chatPresentationInterfaceState.strings)
                return previewPanelNode
            } else {
                let panelNode = WebpagePreviewAccessoryPanelNode(context: context, url: editingUrlPreview.url, webpage: editingUrlPreview.webPage, theme: chatPresentationInterfaceState.theme, strings: chatPresentationInterfaceState.strings)
                panelNode.interfaceInteraction = interfaceInteraction
                return panelNode
            }
        }
        
        if let editPanelNode = currentPanel as? EditAccessoryPanelNode, editPanelNode.messageId == editMessage.messageId {
            editPanelNode.interfaceInteraction = interfaceInteraction
            editPanelNode.updateThemeAndStrings(theme: chatPresentationInterfaceState.theme, strings: chatPresentationInterfaceState.strings)
            return editPanelNode
        } else {
            let panelNode = EditAccessoryPanelNode(context: context, messageId: editMessage.messageId, theme: chatPresentationInterfaceState.theme, strings: chatPresentationInterfaceState.strings, nameDisplayOrder: chatPresentationInterfaceState.nameDisplayOrder, dateTimeFormat: chatPresentationInterfaceState.dateTimeFormat, animationCache: chatControllerInteraction?.presentationContext.animationCache, animationRenderer: chatControllerInteraction?.presentationContext.animationRenderer)
            panelNode.interfaceInteraction = interfaceInteraction
            return panelNode
        }
    } else if"""


def _patch_classic_message_panel(tg: Path) -> None:
    # The message panel as 12.0 laid it out: the field 33 points tall with 6 points above and
    # below it and 42 at each side, the clip on the left and the send button or microphone
    # in the 42 points on the right, outside the field, and the panels for a reply, a forward,
    # an edit or a link above the whole panel, full width, as 12.0's own accessory panels.
    path = tg / "submodules/TelegramUI/Sources/ChatInterfaceStateAccessoryPanels.swift"
    text = _read(path)
    # 13.1.1 returned one panel; 13.2 returns the candidates for the field's one slot, and nil
    # hides the slot without unsetting anything.
    accessory_signature = ") -> AnyComponentWithIdentity<ChatInputAccessoryPanelEnvironment>? {\n"
    if accessory_signature not in text:
        accessory_signature = (
            ") -> [ChatTextInputAccessoryPanelCandidate]? {\n"
            "    // nil hides the slot without unsetting anything, so the panels keep their order for when it shows again.\n"
        )
    text = _edit(
        text,
        accessory_signature +
        "    if case .standard(.previewing) = chatPresentationInterfaceState.mode {\n",
        accessory_signature +
        "    if AorusOldInterface.isEnabled {\n"
        "        // " + MARK + ": the panel above the field is 12.0's own, below.\n"
        "        return nil\n"
        "    }\n"
        "    if case .standard(.previewing) = chatPresentationInterfaceState.mode {\n",
        "message panel accessory off",
    )
    text = _edit(
        text,
        "    if \"\".isEmpty {\n        return nil\n    }\n",
        "    if !AorusOldInterface.isEnabled { // " + MARK + "\n        return nil\n    }\n",
        "classic accessory panels on",
    )
    text = _edit(
        text,
        "    if let editMessage = chatPresentationInterfaceState.interfaceState.editMessage, chatPresentationInterfaceState.interfaceState.postSuggestionState == nil {\n"
        "        let _ = editMessage\n"
        "        return nil\n"
        "    } else if",
        _EDIT_ACCESSORY_PANEL,
        "classic edit panel",
    )
    path.write_text(text, encoding="utf-8")

    path = tg / "submodules/TelegramUI/Sources/ChatControllerNode.swift"
    text = _read(path)
    if "        let inputPanelsInset: CGFloat = 8.0\n        let accessoryPanelsInset: CGFloat = 8.0\n" in text or "AorusOldInterface.isEnabled ? 0.0 : 8.0\n        let accessoryPanelsInset" in text:
        text = _edit(
            text,
            "        let inputPanelsInset: CGFloat = 8.0\n"
            "        let accessoryPanelsInset: CGFloat = 8.0\n",
            "        // " + MARK + ": the classic panel sits on the bottom edge, its accessory panel on it.\n"
            "        let inputPanelsInset: CGFloat = AorusOldInterface.isEnabled ? 0.0 : 8.0\n"
            "        let accessoryPanelsInset: CGFloat = AorusOldInterface.isEnabled ? 0.0 : 8.0\n",
            "message panel insets",
        )
    else:
        # 13.2 works the two out in separate places of the layout.
        text = _edit(
            text,
            "        let inputPanelsInset: CGFloat = 8.0\n",
            "        // " + MARK + ": the classic panel sits on the bottom edge.\n"
            "        let inputPanelsInset: CGFloat = AorusOldInterface.isEnabled ? 0.0 : 8.0\n",
            "message panel insets",
        )
        text = _edit(
            text,
            "        let accessoryPanelsInset: CGFloat = 8.0\n",
            "        // " + MARK + ": the classic accessory panel sits on the classic panel.\n"
            "        let accessoryPanelsInset: CGFloat = AorusOldInterface.isEnabled ? 0.0 : 8.0\n",
            "message accessory panel inset",
        )
    path.write_text(text, encoding="utf-8")

    # The panels that stand in for the field — join, unblock, the selection's actions — are
    # as tall as 12.0 made them, now that the panel sits on the bottom edge again.
    path = tg / "submodules/TelegramUI/Components/Chat/ChatInputPanelNode/Sources/ChatInputPanelNode.swift"
    text = _read(path)
    text = _edit(
        text,
        "    open func defaultHeight(metrics: LayoutMetrics) -> CGFloat {\n"
        "        if case .regular = metrics.widthClass, case .regular = metrics.heightClass {\n"
        "            return 40.0\n",
        "    open func defaultHeight(metrics: LayoutMetrics) -> CGFloat {\n"
        "        if AorusOldInterface.isEnabled {\n"
        "            // " + MARK + ": 12.0's height.\n"
        "            if case .regular = metrics.widthClass, case .regular = metrics.heightClass {\n"
        "                return 49.0\n"
        "            } else {\n"
        "                return 45.0\n"
        "            }\n"
        "        }\n"
        "        if case .regular = metrics.widthClass, case .regular = metrics.heightClass {\n"
        "            return 40.0\n",
        "panel default height",
    )
    path.write_text(text, encoding="utf-8")

    path = tg / "submodules/TelegramUI/Components/Chat/ChatTextInputActionButtonsNode/Sources/ChatTextInputActionButtonsNode.swift"
    text = _read(path)
    # 13.2 sizes the send button from its own width (sendButtonWidth).
    send_width = "        innerSize.width = 40.0 + 3.0 * 2.0\n"
    if send_width not in text and "self.sendButtonWidth + 3.0 * 2.0\n" in text:
        send_width = "        innerSize.width = self.sendButtonWidth + 3.0 * 2.0\n"
    text = _edit(
        text,
        send_width,
        "        // " + MARK + ": 12.0's round send button, as tall as it is wide.\n"
        "        innerSize.width = AorusOldInterface.isEnabled ? size.height : " + send_width.split(" = ", 1)[1],
        "send button size",
    )
    path.write_text(text, encoding="utf-8")

    path = tg / "submodules/TelegramUI/Components/Chat/ChatTextInputPanelNode/Sources/ChatTextInputPanelNode.swift"
    text = _read(path)
    edits = (
        ("        self.textInputViewInternalInsets = UIEdgeInsets(top: 5.0, left: 12.0, bottom: 4.0, right: 11.0)\n",
         "        self.textInputViewInternalInsets = AorusOldInterface.isEnabled ? UIEdgeInsets(top: 1.0, left: 13.0, bottom: 1.0, right: 13.0) : UIEdgeInsets(top: 5.0, left: 12.0, bottom: 4.0, right: 11.0) // " + MARK + "\n",
         "field inner insets"),
        ("    private let accessoryButtonInset: CGFloat = 4.0\n",
         "    private let accessoryButtonInset: CGFloat = AorusOldInterface.isEnabled ? 2.0 : 4.0 // " + MARK + "\n",
         "field button inset"),
        ("        var insets = UIEdgeInsets(top: 0.0, left: 8.0, bottom: 0.0, right: 8.0)\n"
         "        if let customLeftAction = self.customLeftAction, case let .toggleExpanded(isVisible, _, _) = customLeftAction, !isVisible {\n"
         "        } else if let customLeftAction = self.customLeftAction, case .empty = customLeftAction {\n"
         "        } else {\n"
         "            insets.left += 40.0 + 6.0\n"
         "        }\n",
         "        var insets = UIEdgeInsets(top: 0.0, left: 8.0, bottom: 0.0, right: 8.0)\n"
         "        if AorusOldInterface.isEnabled {\n"
         "            // " + MARK + ": 12.0's insets round the field.\n"
         "            insets = UIEdgeInsets(top: 6.0, left: 8.0, bottom: 6.0, right: 42.0)\n"
         "            if case .regular = metrics.widthClass, case .regular = metrics.heightClass {\n"
         "                insets.top += 1.0\n"
         "                insets.bottom += 1.0\n"
         "            }\n"
         "        }\n"
         "        if let customLeftAction = self.customLeftAction, case let .toggleExpanded(isVisible, _, _) = customLeftAction, !isVisible {\n"
         "        } else if let customLeftAction = self.customLeftAction, case .empty = customLeftAction {\n"
         "        } else {\n"
         "            insets.left += AorusOldInterface.isEnabled ? 34.0 : 40.0 + 6.0\n"
         "        }\n",
         "field insets"),
        ("                textFieldInsets.right = 54.0\n",
         "                textFieldInsets.right = AorusOldInterface.isEnabled ? 42.0 : 54.0 // " + MARK + "\n",
         "field right inset"),
        ("        if !UserDefaults.standard.bool(forKey: \"a7f3d9e1-4b82-4c60-9a15-6f8e2d7c1b04\") && mediaRecordingState == nil {\n"
         "            textFieldInsets.left += 4.0\n",
         "        if !UserDefaults.standard.bool(forKey: \"a7f3d9e1-4b82-4c60-9a15-6f8e2d7c1b04\") && mediaRecordingState == nil && !AorusOldInterface.isEnabled {\n"
         "            textFieldInsets.left += 4.0\n",
         "field glass gaps"),
        ("        let minimalInputHeight: CGFloat = self.textInputViewInternalInsets.top + self.textInputViewInternalInsets.bottom + textFieldMinHeight\n",
         "        let minimalInputHeight: CGFloat = self.textInputViewInternalInsets.top + self.textInputViewInternalInsets.bottom + textFieldMinHeight\n"
         "        // " + MARK + ": the space above and below the classic field, which 12.9.2's panel has none of.\n"
         "        let aorusFieldInsets: UIEdgeInsets = AorusOldInterface.isEnabled ? self.textFieldInsets(metrics: metrics, bottomInset: bottomInset) : UIEdgeInsets()\n",
         "field vertical insets"),
        ("        let menuButtonHeight: CGFloat = 40.0\n",
         "        let menuButtonHeight: CGFloat = AorusOldInterface.isEnabled ? 33.0 : 40.0 // " + MARK + "\n",
         "menu button height"),
        ("            menuButtonOriginY = panelHeight - minimalHeight + floorToScreenPixels((minimalHeight - menuButtonHeight) / 2.0)\n",
         "            menuButtonOriginY = panelHeight - aorusFieldInsets.bottom - minimalHeight + floorToScreenPixels((minimalHeight - menuButtonHeight) / 2.0)\n",
         "menu button position"),
        ("frame: CGRect(origin: CGPoint(x: 16.0, y: 11.0), size: menuTextSize))",
         "frame: CGRect(origin: CGPoint(x: 16.0, y: AorusOldInterface.isEnabled ? 7.0 - UIScreenPixel : 11.0), size: menuTextSize))",
         "menu button title"),
        ("frame: CGRect(x: 7.0, y: 7.0, width: 26.0, height: 26.0))",
         "frame: CGRect(x: AorusOldInterface.isEnabled ? 4.0 : 7.0, y: AorusOldInterface.isEnabled ? 3.5 : 7.0, width: 26.0, height: 26.0))",
         "menu button icon"),
        ("panelHeight - minimalHeight + floor((minimalHeight - audioRecordingCancelIndicator.bounds.size.height) / 2.0)",
         "panelHeight - aorusFieldInsets.top - aorusFieldInsets.bottom - minimalHeight + floor((minimalHeight - audioRecordingCancelIndicator.bounds.size.height) / 2.0)",
         "recording cancel position"),
        ("panelHeight - minimalHeight + floor((minimalHeight - audioRecordingTimeSize.height) / 2.0)",
         "panelHeight - aorusFieldInsets.bottom - minimalHeight + floor((minimalHeight - audioRecordingTimeSize.height) / 2.0)",
         "recording time position"),
        ("y: hideOffset.y + panelHeight - minimalHeight), size: slowModeButtonSize)",
         "y: hideOffset.y + panelHeight - aorusFieldInsets.bottom - minimalHeight), size: slowModeButtonSize)",
         "slow mode position"),
        ("y: hideOffset.y + textFieldInsets.top + actualTextInputViewInternalInsets.top",
         "y: hideOffset.y + textFieldInsets.top - aorusFieldInsets.top + actualTextInputViewInternalInsets.top",
         "context placeholder position"),
        ("y: textFieldInsets.top + actualTextInputViewInternalInsets.top + textInputViewRealInsets.top + UIScreenPixel + textFieldTopContentOffset)",
         "y: textFieldInsets.top - aorusFieldInsets.top + actualTextInputViewInternalInsets.top + textInputViewRealInsets.top + UIScreenPixel + textFieldTopContentOffset)",
         "slow mode placeholder position"),
        ("        contentHeight += textFieldInsets.bottom\n",
         "        if !AorusOldInterface.isEnabled {\n"
         "            contentHeight += textFieldInsets.bottom\n"
         "        }\n",
         "field height"),
        ("        let aorusToolbarOffset = self.aorusLayoutToolbar(transition: transition, panelHeight: contentHeight, width: width, leftInset: leftInset, rightInset: rightInset)\n"
         "        return contentHeight + aorusToolbarOffset\n",
         "        // " + MARK + ": the classic panel holds the space round its field.\n"
         "        let aorusToolbarOffset = self.aorusLayoutToolbar(transition: transition, panelHeight: contentHeight + (AorusOldInterface.isEnabled ? textFieldInsets.top : 0.0), width: width, leftInset: leftInset, rightInset: rightInset)\n"
         "        return contentHeight + aorusToolbarOffset + (AorusOldInterface.isEnabled ? textFieldInsets.top + textFieldInsets.bottom : 0.0)\n",
         "panel height"),
        ("        var attachmentButtonX: CGFloat = hideOffset.x + leftInset + leftMenuInset + 8.0\n",
         "        var attachmentButtonX: CGFloat = hideOffset.x + leftInset + leftMenuInset + (AorusOldInterface.isEnabled ? 2.0 : 8.0) // " + MARK + "\n",
         "attach button x"),
        ("y: textInputFrame.maxY - attachmentPillHeight), size: CGSize(width: 40.0, height: attachmentPillHeight))",
         "y: textInputFrame.maxY - attachmentPillHeight + (AorusOldInterface.isEnabled ? floor((40.0 - minimalInputHeight) * 0.5) : 0.0)), size: CGSize(width: 40.0, height: attachmentPillHeight))",
         "attach button y"),
        ("            sendActionButtonsSize = self.sendActionButtons.updateLayout(size: CGSize(width: 40.0, height: minimalHeight),",
         "            sendActionButtonsSize = self.sendActionButtons.updateLayout(size: CGSize(width: 40.0, height: AorusOldInterface.isEnabled ? 39.0 : minimalHeight),",
         "send button layout"),
        ("            mediaActionButtonsSize = self.mediaActionButtons.updateLayout(size: CGSize(width: 40.0, height: 40.0),",
         "            mediaActionButtonsSize = self.mediaActionButtons.updateLayout(size: CGSize(width: 40.0, height: AorusOldInterface.isEnabled ? 39.0 : 40.0),",
         "microphone layout"),
        ("        var mediaActionButtonsFrame = CGRect(origin: CGPoint(x: textInputContainerBackgroundFrame.maxX + aorusOuterActionSpacing, y: textInputContainerBackgroundFrame.maxY - mediaActionButtonsSize.height), size: mediaActionButtonsSize)\n",
         "        var mediaActionButtonsFrame = CGRect(origin: CGPoint(x: textInputContainerBackgroundFrame.maxX + aorusOuterActionSpacing, y: textInputContainerBackgroundFrame.maxY - mediaActionButtonsSize.height), size: mediaActionButtonsSize)\n"
         "        if AorusOldInterface.isEnabled {\n"
         "            // " + MARK + ": the microphone in the middle of the 42 points beside the field.\n"
         "            mediaActionButtonsFrame.origin = CGPoint(x: textInputContainerBackgroundFrame.maxX + 1.0, y: textInputContainerBackgroundFrame.maxY - floor((minimalInputHeight + mediaActionButtonsSize.height) * 0.5))\n"
         "        }\n",
         "microphone position"),
        ("        var sendActionButtonsFrame = CGRect(origin: CGPoint(x: textInputContainerBackgroundFrame.maxX - sendActionButtonsSize.width, y: textInputContainerBackgroundFrame.maxY - sendActionButtonsSize.height), size: sendActionButtonsSize)\n",
         "        var sendActionButtonsFrame = CGRect(origin: CGPoint(x: textInputContainerBackgroundFrame.maxX - sendActionButtonsSize.width, y: textInputContainerBackgroundFrame.maxY - sendActionButtonsSize.height), size: sendActionButtonsSize)\n"
         "        if AorusOldInterface.isEnabled {\n"
         "            // " + MARK + ": the send button outside the field, where the microphone is.\n"
         "            sendActionButtonsFrame.origin = CGPoint(x: textInputContainerBackgroundFrame.maxX + 40.5 - sendActionButtonsSize.width, y: textInputContainerBackgroundFrame.maxY - floor((minimalInputHeight + sendActionButtonsSize.height) * 0.5))\n"
         "        }\n",
         "send button position"),
        ("        } else if inputHasText || hasMediaDraft || hasForward || isEditingMedia {\n"
         "            nextButtonTopRight.x -= sendActionButtonsSize.width\n",
         "        } else if (inputHasText || hasMediaDraft || hasForward || isEditingMedia) && !AorusOldInterface.isEnabled {\n"
         "            nextButtonTopRight.x -= sendActionButtonsSize.width\n",
         "field buttons with send"),
        ("actionControlsWidth: sendButtonShown ? effectiveActionButtonsSize.width : 0.0)",
         "actionControlsWidth: sendButtonShown && !AorusOldInterface.isEnabled ? effectiveActionButtonsSize.width : 0.0)",
         "field text inset"),
        ("            if !sendButtonShown {\n",
         "            if !sendButtonShown && !AorusOldInterface.isEnabled {\n",
         "field text inset trim"),
        ("self.calculateTextFieldMetrics(width: baseWidth, sendActionControlsWidth: sendActionButtonsSize.width,",
         "self.calculateTextFieldMetrics(width: baseWidth, sendActionControlsWidth: AorusOldInterface.isEnabled ? 0.0 : sendActionButtonsSize.width,",
         "field metrics"),
        ("actionControlsWidth: self.sendActionButtons.frame.width)",
         "actionControlsWidth: AorusOldInterface.isEnabled ? 0.0 : self.sendActionButtons.frame.width)",
         "field initial text inset"),
        ("bottomInset: bottomInset) - textFieldInsets.top\n",
         "bottomInset: bottomInset) - textFieldInsets.top - (AorusOldInterface.isEnabled ? textFieldInsets.bottom : 0.0)\n",
         "three line height"),
        ("        let sendAsButtonFrame = CGRect(origin: CGPoint(x: 3.0, y: textInputContainerBackgroundFrame.height - 3.0 - 34.0), size: CGSize(width: 34.0, height: 34.0))\n",
         "        let aorusSendAsSize: CGFloat = AorusOldInterface.isEnabled ? 27.0 : 34.0 // " + MARK + "\n"
         "        let sendAsButtonFrame = CGRect(origin: CGPoint(x: 3.0, y: textInputContainerBackgroundFrame.height - 3.0 - aorusSendAsSize), size: CGSize(width: aorusSendAsSize, height: aorusSendAsSize))\n",
         "send as button"),
    )
    # Telegram 13.2 added the agent composer to this panel and moved a few lines with it. Where
    # an anchor above is gone, its 13.2 form takes its place; None means 13.2 needs no edit
    # (the context placeholder is laid out inside the field's container, which already sits
    # where the classic insets put it).
    variants_13_2 = {
        "field insets": (
            "        var insets = UIEdgeInsets(top: 0.0, left: 8.0, bottom: 0.0, right: 8.0)\n"
            "        if self.isAgentLayout {\n"
            "            return insets\n"
            "        }\n"
            "        if let customLeftAction = self.customLeftAction, case let .toggleExpanded(isVisible, _, _) = customLeftAction, !isVisible {\n"
            "        } else if let customLeftAction = self.customLeftAction, case .empty = customLeftAction {\n"
            "        } else {\n"
            "            insets.left += 40.0 + 6.0\n"
            "        }\n",
            "        var insets = UIEdgeInsets(top: 0.0, left: 8.0, bottom: 0.0, right: 8.0)\n"
            "        if self.isAgentLayout {\n"
            "            return insets\n"
            "        }\n"
            "        if AorusOldInterface.isEnabled {\n"
            "            // " + MARK + ": 12.0's insets round the field.\n"
            "            insets = UIEdgeInsets(top: 6.0, left: 8.0, bottom: 6.0, right: 42.0)\n"
            "            if case .regular = metrics.widthClass, case .regular = metrics.heightClass {\n"
            "                insets.top += 1.0\n"
            "                insets.bottom += 1.0\n"
            "            }\n"
            "        }\n"
            "        if let customLeftAction = self.customLeftAction, case let .toggleExpanded(isVisible, _, _) = customLeftAction, !isVisible {\n"
            "        } else if let customLeftAction = self.customLeftAction, case .empty = customLeftAction {\n"
            "        } else {\n"
            "            insets.left += AorusOldInterface.isEnabled ? 34.0 : 40.0 + 6.0\n"
            "        }\n",
        ),
        "context placeholder position": None,
        "send button layout": (
            "            sendActionButtonsSize = self.sendActionButtons.updateLayout(size: CGSize(width: 40.0, height: isAgentLayout ? 36.0 + 3.0 * 2.0 : minimalHeight),",
            "            sendActionButtonsSize = self.sendActionButtons.updateLayout(size: CGSize(width: 40.0, height: isAgentLayout ? 36.0 + 3.0 * 2.0 : (AorusOldInterface.isEnabled ? 39.0 : minimalHeight)),",
        ),
        "field text inset": (
            "(sendButtonShown ? effectiveActionButtonsSize.width : 0.0))",
            "(sendButtonShown && !AorusOldInterface.isEnabled ? effectiveActionButtonsSize.width : 0.0))",
        ),
        "field text inset trim": (
            "            if !sendButtonShown && !isAgentLayout {\n",
            "            if !sendButtonShown && !isAgentLayout && !AorusOldInterface.isEnabled {\n",
        ),
    }
    variants_13_5 = {
        "field text inset": (
            "let actionControlsWidth = chatTextInputActionControlsWidth(isAgentLayout: isAgentLayout, agentTextRightReserve: self.agentTextRightReserve, sendButtonShown: sendButtonShown, sendButtonWidth: sendActionButtonsSize.width)",
            "let actionControlsWidth = chatTextInputActionControlsWidth(isAgentLayout: isAgentLayout, agentTextRightReserve: self.agentTextRightReserve, sendButtonShown: sendButtonShown && !AorusOldInterface.isEnabled, sendButtonWidth: sendActionButtonsSize.width)",
        ),
    }
    for old, new, label in edits:
        if old not in text and new not in text and label in variants_13_5:
            cand_old, cand_new = variants_13_5[label]
            if cand_old in text or cand_new in text:
                old, new = cand_old, cand_new
        if old not in text and new not in text and label in variants_13_2:
            variant = variants_13_2[label]
            if variant is None:
                continue
            old, new = variant
        # The paid-composer pass runs after this one. Recognize its exact installed
        # forms on replay rather than putting the old fixed-width geometry back.
        paid_forms = {
            "send button position": new.replace("maxX + 40.5 - sendActionButtonsSize.width", "maxX + 1.5"),
            "field text inset": new.replace("effectiveActionButtonsSize.width", "sendActionButtonsSize.width"),
            "field metrics": new.replace("AorusOldInterface.isEnabled ? 0.0 : sendActionButtonsSize.width", "sendButtonIsLaidOut ? sendActionButtonsSize.width : 0.0"),
        }
        if label in paid_forms and paid_forms[label] in text:
            continue
        text = _edit(text, old, new, label)
    # 13.0 already derives text attributes from the chat font size. Its three-line
    # height cache must use that same font when drawing the classic field.
    text = _edit(
        text,
        "        let baseFontSize: CGFloat = 17.0   // the field is pinned to 17 (see calclulateTextFieldMinHeight)\n",
        "        let baseFontSize: CGFloat = AorusOldInterface.isEnabled ? self.presentationInterfaceState.map { chatTextInputBaseFontSize(for: $0.fontSize) } ?? 17.0 : 17.0 // " + MARK + "\n",
        "field text size",
    )
    text = _edit(
        text,
        "    return chatTextInputFieldMinHeight(for: presentationInterfaceState.fontSize)\n",
        "    let result = chatTextInputFieldMinHeight(for: presentationInterfaceState.fontSize)\n"
        "    if AorusOldInterface.isEnabled, case .regular = metrics.widthClass {\n"
        "        return max(33.0, result) // " + MARK + "\n"
        "    }\n"
        "    return result\n",
        "field minimal height",
    )
    if "        let minimalHeight: CGFloat = 14.0 + textFieldMinHeight\n        return minimalHeight\n" in text:
        text = _edit(
            text,
            "        let minimalHeight: CGFloat = 14.0 + textFieldMinHeight\n        return minimalHeight\n",
            "        var minimalHeight: CGFloat = 14.0 + textFieldMinHeight\n"
            "        if AorusOldInterface.isEnabled, case .regular = metrics.widthClass, case .regular = metrics.heightClass {\n"
            "            minimalHeight += 2.0 // " + MARK + "\n"
            "        }\n"
            "        return minimalHeight\n",
            "panel minimal height",
        )
    else:
        # 13.2/13.5 make it a var already, for the agent composer's extra height.
        text = _edit(
            text,
            "        var minimalHeight: CGFloat = 14.0 + textFieldMinHeight\n",
            "        var minimalHeight: CGFloat = 14.0 + textFieldMinHeight\n"
            "        if AorusOldInterface.isEnabled, case .regular = metrics.widthClass, case .regular = metrics.heightClass {\n"
            "            minimalHeight += 2.0 // " + MARK + "\n"
            "        }\n",
            "panel minimal height",
        )
    path.write_text(text, encoding="utf-8")

_PROFILE_CLASSIC_BACKGROUND_FRAMES = """        if AorusOldInterface.isEnabled {
            // AorusGram: old interface: 12.0's background reaches down to the header's edge,
            // and its line lies along that edge.
            let aorusSeparatorFrame: CGRect
            if state.isEditing {
                aorusSeparatorFrame = CGRect(origin: CGPoint(x: 0.0, y: max(navigationHeight, resolvedHeight - contentOffset)), size: CGSize(width: width, height: UIScreenPixel))
            } else {
                aorusSeparatorFrame = CGRect(origin: CGPoint(x: 0.0, y: apparentHeight), size: CGSize(width: width, height: UIScreenPixel))
            }
            if additive {
                transition.updateFrameAdditive(node: self.aorusClassicBackgroundNode, frame: backgroundFrame)
                self.aorusClassicBackgroundNode.update(size: self.aorusClassicBackgroundNode.bounds.size, transition: transition)
                transition.updateFrameAdditive(node: self.aorusClassicSeparatorNode, frame: aorusSeparatorFrame)
            } else {
                transition.updateFrame(node: self.aorusClassicBackgroundNode, frame: backgroundFrame)
                self.aorusClassicBackgroundNode.update(size: self.aorusClassicBackgroundNode.bounds.size, transition: transition)
                transition.updateFrame(node: self.aorusClassicSeparatorNode, frame: aorusSeparatorFrame)
            }
        }
"""

_PROFILE_CLASSIC_SEPARATOR_ALPHA = """        if AorusOldInterface.isEnabled {
            // AorusGram: old interface: 12.0's line shows once the header has closed, and the
            // tabs of the media below take over from it when they reach the bar.
            var aorusSeparatorAlpha: CGFloat = innerBackgroundTransitionFraction
            let aorusSecondarySeparatorAlpha = 1.0 - effectiveAreaExpansionFraction
            if !self.isSettings && aorusSeparatorAlpha == 1.0 && aorusSecondarySeparatorAlpha < 1.0 {
                aorusSeparatorAlpha = aorusSecondarySeparatorAlpha
            }
            if self.customNavigationContentNode != nil || state.isEditing || (AorusMaxInterface.isEnabled && self.isSettings) {
                aorusSeparatorAlpha = 0.0
            }
            self.aorusClassicSeparatorNode.backgroundColor = presentationData.theme.list.itemBlocksSeparatorColor
            transition.updateAlpha(node: self.aorusClassicSeparatorNode, alpha: aorusSeparatorAlpha)
        }
"""

_PROFILE_CLASSIC_EDITING_BAR = """        if AorusOldInterface.isEnabled {
            // AorusGram: old interface: while editing, 12.0's blurred bar with its line.
            if editingBackgroundAlpha > 0.001 || self.aorusClassicEditingBackgroundNode.alpha > 0.001 {
                self.aorusClassicEditingSeparatorNode.backgroundColor = presentationData.theme.rootController.navigationBar.separatorColor
                self.aorusClassicEditingBackgroundNode.updateColor(color: presentationData.theme.rootController.navigationBar.blurredBackgroundColor, transition: .immediate)
                let aorusEditingBackgroundFrame = CGRect(origin: CGPoint(), size: CGSize(width: width, height: navigationHeight))
                transition.updateFrame(node: self.aorusClassicEditingBackgroundNode, frame: aorusEditingBackgroundFrame)
                self.aorusClassicEditingBackgroundNode.update(size: aorusEditingBackgroundFrame.size, transition: transition)
                transition.updateFrame(node: self.aorusClassicEditingSeparatorNode, frame: CGRect(origin: CGPoint(x: 0.0, y: aorusEditingBackgroundFrame.maxY), size: CGSize(width: width, height: UIScreenPixel)))
                transition.updateAlpha(node: self.aorusClassicEditingBackgroundNode, alpha: editingBackgroundAlpha)
                transition.updateAlpha(node: self.aorusClassicEditingSeparatorNode, alpha: editingBackgroundAlpha)
            }
        }
"""


# The profile's buttons as 12.0 laid them out: 13.1.1 puts them in the bar as its items; while the
# old interface is on the bar stays empty (no items, no back button, no panel) and 12.0's container
# on the header shows them, the normal set fading into the expanded pane's as it did.
_PROFILE_CLASSIC_SCREEN_EDITS = (
    ("            strings: baseNavigationBarPresentationData.strings\n        ))\n",
     "            strings: baseNavigationBarPresentationData.strings\n        ))\n"
     "        if AorusOldInterface.isEnabled {\n"
     "            // " + MARK + ": the header has 12.0's own back button.\n"
     "            self.navigationBar?.enableAutomaticBackButton = false\n"
     "        }\n",
     "profile classic back button"),
    ("        self.navigationItems.performAction = { [weak self] key in\n"
     "            self?.performNavigationButtonAction?(key, nil, nil)\n"
     "        }\n",
     "        self.navigationItems.performAction = { [weak self] key in\n"
     "            self?.performNavigationButtonAction?(key, nil, nil)\n"
     "        }\n"
     "        self.headerNode.aorusClassicNavigationButtonContainer?.performAction = { [weak self] key, source, gesture in\n"
     "            if AorusMaxInterface.isEnabled, key == .back, let navigationBar = self?.controller?.navigationBar {\n"
     "                navigationBar.backPressed()\n"
     "                return\n"
     "            }\n"
     "            self?.performNavigationButtonAction?(key, source, gesture) // " + MARK + "\n"
     "        }\n",
     "profile classic button actions"),
    ("            navigationBar.layer.animateAlpha(from: 0.0, to: navigationBar.alpha, duration: 0.25)\n",
     "            navigationBar.layer.animateAlpha(from: 0.0, to: navigationBar.alpha, duration: 0.25)\n"
     "            if let aorusClassicNavigationButtonContainer = strongSelf.headerNode.aorusClassicNavigationButtonContainer { // " + MARK + "\n"
     "                aorusClassicNavigationButtonContainer.layer.animateAlpha(from: 0.0, to: aorusClassicNavigationButtonContainer.alpha, duration: 0.25)\n"
     "            }\n",
     "profile classic buttons fade in"),
    ("        self.controller?.navigationBar?.setRowHiddenByScreen(true, transition: .animated(duration: 0.3, curve: .easeInOut))\n",
     "        self.controller?.navigationBar?.setRowHiddenByScreen(true, transition: .animated(duration: 0.3, curve: .easeInOut))\n"
     "        self.headerNode.aorusClassicNavigationButtonContainer?.layer.animateAlpha(from: 1.0, to: 0.0, duration: 0.3, timingFunction: CAMediaTimingFunctionName.easeOut.rawValue) // " + MARK + "\n",
     "profile classic buttons on search"),
    ("    private func applyNavigationButtons(_ set: PeerInfoNavigationButtonSet) {\n"
     "        guard let controller = self.controller else {\n",
     "    private func applyNavigationButtons(_ set: PeerInfoNavigationButtonSet) {\n"
     "        guard let controller = self.controller, !AorusOldInterface.isEnabled else { // " + MARK + ": the header's buttons instead\n",
     "profile classic bar items"),
    ("    func navigationButtonView(for key: PeerInfoHeaderNavigationButtonKey) -> UIView? {\n",
     "    func navigationButtonView(for key: PeerInfoHeaderNavigationButtonKey) -> UIView? {\n"
     "        if let aorusClassicNavigationButtonContainer = self.headerNode.aorusClassicNavigationButtonContainer { // " + MARK + "\n"
     "            let classicKey: PeerInfoHeaderNavigationButtonKey = peerInfoNavigationKeyUsesSlot(key) ? .moreSearchSort : key\n"
     "            return (aorusClassicNavigationButtonContainer.rightButtonNodes[classicKey] ?? aorusClassicNavigationButtonContainer.leftButtonNodes[classicKey])?.view\n"
     "        }\n",
     "profile classic button views"),
    ("            self.applyNavigationButtons(showsPaneSet ? navigationSets.expanded : navigationSets.normal)\n",
     "            self.applyNavigationButtons(showsPaneSet ? navigationSets.expanded : navigationSets.normal)\n"
     "            if let aorusClassicNavigationButtonContainer = self.headerNode.aorusClassicNavigationButtonContainer {\n"
     "                // " + MARK + ": both sets on the header at once, the expanded pane's fading in\n"
     "                // over the normal one, and 12.0's back button while nothing else is on the left.\n"
     "                var leftNavigationButtons = navigationSets.normal.left.map { PeerInfoHeaderNavigationButtonSpec(key: $0, isForExpandedView: false) } + navigationSets.expanded.left.map { PeerInfoHeaderNavigationButtonSpec(key: $0, isForExpandedView: true) }\n"
     "                let rightNavigationButtons = navigationSets.normal.right.map { PeerInfoHeaderNavigationButtonSpec(key: $0, isForExpandedView: false) } + navigationSets.expanded.right.map { PeerInfoHeaderNavigationButtonSpec(key: $0, isForExpandedView: true) }\n"
     "                let showsBack = AorusMaxInterface.isEnabled ? !self.state.isEditing : leftNavigationButtons.isEmpty\n"
     "                if showsBack, self.controller?.previousItem != nil {\n"
     "                    leftNavigationButtons.append(PeerInfoHeaderNavigationButtonSpec(key: .back, isForExpandedView: false))\n"
     "                }\n"
     "                let aorusButtonsSize = CGSize(width: AorusMaxInterface.isEnabled ? navigationButtonsWidth : layout.size.width - layout.safeInsets.left * 2.0, height: navigationBarHeight)\n"
     "                transition.updateFrame(node: aorusClassicNavigationButtonContainer, frame: CGRect(origin: CGPoint(x: layout.safeInsets.left, y: layout.navigationBarStatusBarHeight ?? 0.0), size: aorusButtonsSize))\n"
     "                aorusClassicNavigationButtonContainer.update(size: aorusButtonsSize, presentationData: self.presentationData, leftButtons: leftNavigationButtons, rightButtons: rightNavigationButtons, expandFraction: effectiveAreaExpansionFraction, shouldAnimateIn: animateHeader, transition: transition)\n"
     "            }\n",
     "profile classic buttons layout"),
)


def _patch_classic_profile(tg: Path) -> None:
    # A profile as 12.0 drew it: under a 44-point bar, on a background that takes the bar's
    # colour as the header closes, with a line under it; a blurred bar while editing; and
    # 12.0's own buttons — "Back" with its arrow and plain text — instead of glass capsules.
    sources = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources"
    if not (sources / "AorusClassicPeerInfoNavigation.swift").is_file():
        raise RuntimeError("OldInterface: AorusClassicPeerInfoNavigation.swift was not copied into PeerInfoScreen")

    path = sources / "PeerInfoHeaderNode.swift"
    text = _read(path)
    # Interface 2.0 changes only the banner opacity argument after the classic
    # pass. Replaying the classic patch must preserve the installed expression.
    banner_update = "            navigationTransition.updateAlpha(layer: self.backgroundBannerView.layer, alpha: backgroundBannerAlpha)\n"
    v2_update = banner_update.replace("alpha: backgroundBannerAlpha", "alpha: aorusBannerOpacity")
    if v2_update in text:
        banner_update = v2_update
    edits = (
        ("    let editingEdgeEffectView: EdgeEffectView\n",
         "    let editingEdgeEffectView: EdgeEffectView\n"
         "    // " + MARK + ": 12.0's buttons, background under the header and its line, and the bar while editing.\n"
         "    var aorusClassicNavigationButtonContainer: AorusClassicPeerInfoNavigationButtonContainerNode?\n"
         "    let aorusClassicBackgroundNode: NavigationBackgroundNode\n"
         "    let aorusClassicSeparatorNode: ASDisplayNode\n"
         "    let aorusClassicEditingBackgroundNode: NavigationBackgroundNode\n"
         "    let aorusClassicEditingSeparatorNode: ASDisplayNode\n",
         "profile classic fields"),
        ("        self.editingEdgeEffectView = EdgeEffectView()\n"
         "        self.editingEdgeEffectView.isUserInteractionEnabled = false\n",
         "        self.editingEdgeEffectView = EdgeEffectView()\n"
         "        self.editingEdgeEffectView.isUserInteractionEnabled = false\n"
         "        \n"
         "        self.aorusClassicBackgroundNode = NavigationBackgroundNode(color: .clear)\n"
         "        self.aorusClassicBackgroundNode.isUserInteractionEnabled = false\n"
         "        self.aorusClassicSeparatorNode = ASDisplayNode()\n"
         "        self.aorusClassicSeparatorNode.isLayerBacked = true\n"
         "        self.aorusClassicEditingBackgroundNode = NavigationBackgroundNode(color: .clear, enableBlur: true)\n"
         "        self.aorusClassicEditingBackgroundNode.isUserInteractionEnabled = false\n"
         "        self.aorusClassicEditingSeparatorNode = ASDisplayNode()\n"
         "        self.aorusClassicEditingSeparatorNode.isLayerBacked = true\n",
         "profile classic init"),
        ("        self.view.addSubview(self.backgroundBannerView)\n",
         "        if AorusOldInterface.isEnabled {\n"
         "            self.addSubnode(self.aorusClassicBackgroundNode) // " + MARK + "\n"
         "        }\n"
         "        self.view.addSubview(self.backgroundBannerView)\n",
         "profile classic background"),
        ("        self.view.addSubview(self.editingEdgeEffectView)\n",
         "        if AorusOldInterface.isEnabled {\n"
         "            // " + MARK + ": the editing bar in place of the fade.\n"
         "            self.addSubnode(self.aorusClassicEditingBackgroundNode)\n"
         "            self.addSubnode(self.aorusClassicEditingSeparatorNode)\n"
         "        } else {\n"
         "            self.view.addSubview(self.editingEdgeEffectView)\n"
         "        }\n",
         "profile classic editing bar nodes"),
        ("        \n        self.addSubnode(self.searchContainer)\n        self.addSubnode(self.searchBarContainer)\n",
         "        if AorusOldInterface.isEnabled {\n"
         "            // " + MARK + ": 12.0's buttons on the header, and the line under it.\n"
         "            let aorusClassicNavigationButtonContainer = AorusClassicPeerInfoNavigationButtonContainerNode()\n"
         "            self.aorusClassicNavigationButtonContainer = aorusClassicNavigationButtonContainer\n"
         "            self.addSubnode(aorusClassicNavigationButtonContainer)\n"
         "            self.addSubnode(self.aorusClassicSeparatorNode)\n"
         "        }\n"
         "        \n        self.addSubnode(self.searchContainer)\n        self.addSubnode(self.searchBarContainer)\n",
         "profile classic line"),
        ("        ComponentTransition(transition).setAlpha(view: self.editingEdgeEffectView, alpha: editingBackgroundAlpha)\n",
         "        ComponentTransition(transition).setAlpha(view: self.editingEdgeEffectView, alpha: editingBackgroundAlpha)\n"
         + _PROFILE_CLASSIC_EDITING_BAR,
         "profile classic editing bar"),
        (banner_update,
         banner_update +
         "            if AorusOldInterface.isEnabled {\n"
         "                // " + MARK + ": the header's colour while it is open, the bar's once it has closed.\n"
         "                self.aorusClassicBackgroundNode.updateColor(color: presentationData.theme.rootController.navigationBar.opaqueBackgroundColor.mixedWith(presentationData.theme.list.blocksBackgroundColor, alpha: 1.0 - innerBackgroundTransitionFraction), forceKeepBlur: !AorusMaxInterface.isEnabled, transition: transition)\n"
         "                navigationTransition.updateAlpha(node: self.aorusClassicBackgroundNode, alpha: state.isEditing ? 0.0 : 1.0)\n"
         "            }\n",
         "profile classic background colour"),
        ("            realAreaExpansionFraction = effectiveAreaExpansionFraction\n        }\n        \n",
         "            realAreaExpansionFraction = effectiveAreaExpansionFraction\n        }\n        \n"
         + _PROFILE_CLASSIC_SEPARATOR_ALPHA + "        \n",
         "profile classic line alpha"),
        ("        transition.updateFrame(node: self.regularContentNode, frame: CGRect(origin: CGPoint(), size: CGSize(width: width, height: resolvedHeight)))\n",
         _PROFILE_CLASSIC_BACKGROUND_FRAMES
         + "        transition.updateFrame(node: self.regularContentNode, frame: CGRect(origin: CGPoint(), size: CGSize(width: width, height: resolvedHeight)))\n",
         "profile classic frames"),
        ("        navigationTransition.updateAlpha(layer: self.headerEdgeEffectView.layer, alpha: state.isEditing ? 0.0 : 1.0)\n",
         "        navigationTransition.updateAlpha(layer: self.headerEdgeEffectView.layer, alpha: state.isEditing || AorusOldInterface.isEnabled ? 0.0 : 1.0) // " + MARK + "\n",
         "profile header fade"),
        ("        self.expansionGlassTint = navigationContentsCanBeExpanded ? nil : headerButtonBackgroundColor\n",
         "        if let aorusClassicNavigationButtonContainer = self.aorusClassicNavigationButtonContainer {\n"
         "            // " + MARK + ": 12.0's buttons take the header's accent, white on a disc over a cover\n"
         "            // or the open photo.\n"
         "            aorusClassicNavigationButtonContainer.updateContentsColor(backgroundContentColor: headerButtonBackgroundColor, contentsColor: navigationContentsAccentColor, canBeExpanded: navigationContentsCanBeExpanded, transition: navigationTransition)\n"
         "        }\n"
         "        self.expansionGlassTint = navigationContentsCanBeExpanded ? nil : headerButtonBackgroundColor\n",
         "profile button accent"),
        ("        self.updateNavigationRowHidden?(self.customNavigationContentNode != nil || isSearching, transition)\n",
         "        self.updateNavigationRowHidden?(self.customNavigationContentNode != nil || isSearching, transition)\n"
         "        if let aorusClassicNavigationButtonContainer = self.aorusClassicNavigationButtonContainer { // " + MARK + "\n"
         "            transition.updateAlpha(node: aorusClassicNavigationButtonContainer, alpha: (self.customNavigationContentNode != nil || isSearching) ? 0.0 : 1.0)\n"
         "        }\n",
         "profile classic buttons while searching"),
        ("    override func hitTest(_ point: CGPoint, with event: UIEvent?) -> UIView? {\n"
         "        guard let result = super.hitTest(point, with: event) else {\n",
         "    override func hitTest(_ point: CGPoint, with event: UIEvent?) -> UIView? {\n"
         "        if AorusMaxInterface.isEnabled, !self.isSearching, self.customNavigationContentNode == nil,\n"
         "           let navigationButtons = self.aorusClassicNavigationButtonContainer,\n"
         "           let result = navigationButtons.view.hitTest(self.view.convert(point, to: navigationButtons.view), with: event) {\n"
         "            return result\n"
         "        }\n"
         "        guard let result = super.hitTest(point, with: event) else {\n",
         "MAX profile header control hit testing"),
        ("        if let subtitleRatingView = self.subtitleRating?.view, let result = subtitleRatingView.hitTest(self.view.convert(point, to: subtitleRatingView), with: event) {\n"
         "            return result\n"
         "        }\n",
         "        if let subtitleRatingView = self.subtitleRating?.view, let result = subtitleRatingView.hitTest(self.view.convert(point, to: subtitleRatingView), with: event) {\n"
         "            return result\n"
         "        }\n"
         "        \n"
         "        if let aorusClassicNavigationButtonContainer = self.aorusClassicNavigationButtonContainer, result.isDescendant(of: aorusClassicNavigationButtonContainer.view) { // " + MARK + "\n"
         "            return result\n"
         "        }\n",
         "profile classic buttons touches"),
        ("        let expandedAvatarHeaderButtonBackgroundColor: UIColor = UIColor(white: 0.0, alpha: 0.5)\n",
         "        let expandedAvatarHeaderButtonBackgroundColor: UIColor = AorusOldInterface.isEnabled ? UIColor(white: 1.0, alpha: 0.1) : UIColor(white: 0.0, alpha: 0.5) // " + MARK + "\n",
         "profile button disc"),
    )
    for old, new, label in edits:
        text = _edit(text, old, new, label)
    native_subtitle = (
        '            let subtitleLeadingInset = subtitleRatingInset\n'
        '            var effectiveSubtitleWidth = subtitleLeadingInset + subtitleSize.width\n'
        '            if let subtitleBadgeSize {\n'
        '                effectiveSubtitleWidth += (subtitleBadgeSize.width + 7.0) * (1.0 - titleCollapseFraction)\n'
        '            }\n'
        '            \n'
        '            let totalSubtitleWidth = effectiveSubtitleWidth + usernameSpacing + usernameSize.width\n'
        '            if usernameSize.width == 0.0 {\n'
        '                subtitleFrame = CGRect(origin: CGPoint(x: (hasStrip ? bandCenteredOrigin(width: effectiveSubtitleWidth, margin: 16.0) : floorToScreenPixels((width - effectiveSubtitleWidth) / 2.0)) + subtitleLeadingInset - subtitleButtonHorizontalOffset * (1.0 - titleCollapseFraction), y: titleFrame.maxY + 1.0), size: subtitleSize)\n'
        '                usernameFrame = CGRect(origin: CGPoint(x: hasStrip ? bandCenteredOrigin(width: usernameSize.width, margin: 16.0) : floorToScreenPixels((width - usernameSize.width) / 2.0), y: subtitleFrame.maxY + 1.0), size: usernameSize)\n'
        '            } else {\n'
        '                subtitleFrame = CGRect(origin: CGPoint(x: (hasStrip ? bandCenteredOrigin(width: totalSubtitleWidth, margin: 16.0) : floorToScreenPixels((width - totalSubtitleWidth) / 2.0)) + subtitleLeadingInset - subtitleButtonHorizontalOffset * (1.0 - titleCollapseFraction), y: titleFrame.maxY + 1.0), size: subtitleSize)\n'
        '                usernameFrame = CGRect(origin: CGPoint(x: subtitleFrame.maxX + usernameSpacing, y: titleFrame.maxY + 1.0), size: usernameSize)\n'
        '            }'
    )
    from classic_layout_reference import PROFILE_EXPANDED_SUBTITLE, PROFILE_COLLAPSED_SUBTITLE
    classic_collapsed = PROFILE_COLLAPSED_SUBTITLE.strip("\n")
    classic_subtitle = ("            if AorusOldInterface.isEnabled {\n"
        + "\n".join("    " + line for line in classic_collapsed.split("\n"))
        + "\n            } else {\n"
        + "\n".join("    " + line for line in native_subtitle.split("\n"))
        + "\n            }")
    text = _edit(text, native_subtitle, classic_subtitle, "collapsed classic profile labels")
    # The expanded header's status and username: Interface 2.0 has already centred them
    # (interface_v2_patch.py), so the old interface's branch wraps whichever form is there --
    # from the status's frame to the end of the expanded layout.
    classic_expanded = PROFILE_EXPANDED_SUBTITLE.strip("\n")
    if "if AorusOldInterface.isEnabled {\n" + "\n".join("    " + line for line in classic_expanded.split("\n")) not in text:
        starts = [marker for marker in (
            "            // A badge sits beside the status and a rating badge before it, so what has to end up\n",
            "            subtitleFrame = CGRect(origin: CGPoint(x: 16.0 + stripLeft - subtitleButtonHorizontalOffset * (1.0 - titleCollapseFraction), y: minTitleFrame.maxY + 2.0), size: subtitleSize)\n",
        ) if text.count(marker) == 1]
        end_marker = "        } else {\n            titleFrame = CGRect(origin: CGPoint(x: hasStrip ? bandCenteredOrigin(width: titleSize.width, margin: textSideInset)"
        if not starts or text.count(end_marker) != 1:
            raise RuntimeError("OldInterface: expanded classic profile labels: the expanded status layout moved")
        start = text.index(starts[0])
        end = text.index(end_marker)
        if not start < end or "usernameFrame = " not in text[start:end]:
            raise RuntimeError("OldInterface: expanded classic profile labels: the expanded status layout moved")
        block = text[start:end]
        expanded = ("            if AorusOldInterface.isEnabled {\n"
            + "\n".join("    " + line for line in classic_expanded.split("\n"))
            + "\n            } else {\n"
            + "".join(("    " + line if line.strip() else line) for line in block.splitlines(keepends=True))
            + "            }\n")
        text = text[:start] + expanded + text[end:]
    path.write_text(text, encoding="utf-8")

    path = sources / "PeerInfoScreen.swift"
    text = _read(path)
    text = _edit(
        text,
        "            let navigationBarHeight: CGFloat = !self.isSettings && layout.presentedInFormSheet ? 68.0 : 60.0\n",
        "            let navigationBarHeight: CGFloat = AorusOldInterface.isEnabled ? (!self.isSettings && layout.presentedInFormSheet ? 56.0 : 44.0) : (!self.isSettings && layout.presentedInFormSheet ? 68.0 : 60.0) // " + MARK + "\n",
        "profile bar height",
    )
    text = _edit(
        text,
        "        self.view.addSubview(self.edgeEffectView)\n",
        "        self.view.addSubview(self.edgeEffectView)\n"
        "        self.edgeEffectView.isHidden = AorusOldInterface.isEnabled // " + MARK + ": no fade over the classic tab bar\n",
        "settings bottom fade",
    )
    for old, new, label in _PROFILE_CLASSIC_SCREEN_EDITS:
        text = _edit(text, old, new, label)
    path.write_text(text, encoding="utf-8")


def _patch_classic_gallery(tg: Path) -> None:
    # The media viewer as 12.0 drew it: the black bar along the top with the author and the
    # date in it, a flat black band along the bottom, and plain white buttons on that band
    # instead of glass capsules over a fade. A channel's bottom panel says Mute or Join in the
    # accent colour on the panel, with its side buttons plain, as 12.0's did.
    path = tg / "submodules/TelegramUI/Components/GlassControls/Sources/GlassControlGroup.swift"
    text = _read(path)
    edits = (
        ("        case color(UIColor)\n    }\n",
         "        case color(UIColor)\n"
         "        // " + MARK + ": no capsule, the items in the given colour on whatever is behind them.\n"
         "        case aorusPlain(UIColor)\n"
         "    }\n",
         "plain controls case"),
        ("            case let .color(color):\n                foregroundColor = .white\n",
         "            case let .aorusPlain(color):\n"
         "                foregroundColor = color\n"
         "                tintColor = .init(kind: .panel)\n"
         "            case let .color(color):\n"
         "                foregroundColor = .white\n",
         "plain controls colour"),
        ("font: Font.medium(17.0), textColor: foregroundColor))\n",
         "font: component.background.aorusIsPlain ? Font.regular(17.0) : Font.medium(17.0), textColor: foregroundColor))\n",
         "plain controls font"),
        ("            self.backgroundView.update(size: size, cornerRadius: size.height * 0.5, isDark: component.theme.overallDarkAppearance, tintColor: tintColor, isInteractive: true, transition: transition)\n",
         "            self.backgroundView.update(size: size, cornerRadius: size.height * 0.5, isDark: component.theme.overallDarkAppearance, tintColor: tintColor, isInteractive: true, isVisible: !component.background.aorusIsPlain, transition: transition) // " + MARK + "\n",
         "plain controls capsule"),
    )
    # Telegram 13.2 colours each item on its own and hides the glass with a flag of its own.
    variants_13_2 = {
        "plain controls font": (
            "font: Font.medium(17.0), textColor: itemForegroundColor))\n",
            "font: component.background.aorusIsPlain ? Font.regular(17.0) : Font.medium(17.0), textColor: itemForegroundColor))\n",
        ),
        "plain controls capsule": (
            "tintColor: tintColor, isInteractive: true, isVisible: !self.isGlassHidden, transition: transition)\n",
            "tintColor: tintColor, isInteractive: true, isVisible: !self.isGlassHidden && !component.background.aorusIsPlain, transition: transition) // " + MARK + "\n",
        ),
    }
    for old, new, label in edits:
        if old not in text and new not in text and label in variants_13_2 and (variants_13_2[label][0] in text or variants_13_2[label][1] in text):
            old, new = variants_13_2[label]
        text = _edit(text, old, new, label)
    if "var aorusIsPlain: Bool" not in text:
        text = text.rstrip("\n") + (
            "\n\n"
            "extension GlassControlGroupComponent.Background {\n"
            "    // " + MARK + "\n"
            "    var aorusIsPlain: Bool {\n"
            "        if case .aorusPlain = self {\n"
            "            return true\n"
            "        } else {\n"
            "            return false\n"
            "        }\n"
            "    }\n"
            "}\n"
        )
    path.write_text(text, encoding="utf-8")

    plain_white = "AorusOldInterface.isEnabled ? .aorusPlain(.white) : .panel"
    for rel, old, count in (
        ("submodules/GalleryUI/Sources/ChatItemGalleryFooterContentNode.swift", "                    background: .panel\n", 3),
        ("submodules/PeerAvatarGalleryUI/Sources/AvatarGalleryItemFooterContentNode.swift", "                        background: .panel\n", 2),
    ):
        path = tg / rel
        text = _read(path)
        if not _imports_display(text):
            raise RuntimeError(f"OldInterface: {path.name} does not import Display")
        text = _edit(text, old, old.replace(".panel", plain_white + " // " + MARK), f"{path.name} plain buttons", count=count)
        path.write_text(text, encoding="utf-8")

    path = tg / "submodules/TelegramUI/Components/Chat/ChatChannelSubscriberInputPanelNode/Sources/ChatChannelSubscriberInputPanelNode.swift"
    text = _read(path)
    if not _imports_display(text):
        raise RuntimeError("OldInterface: ChatChannelSubscriberInputPanelNode.swift does not import Display")
    text = _edit(
        text,
        "                    background: .panel\n",
        "                    background: AorusOldInterface.isEnabled ? .aorusPlain(interfaceState.theme.chat.inputPanel.panelControlAccentColor) : .panel // " + MARK + "\n",
        "channel panel side buttons",
        count=2,
    )
    text = _edit(
        text,
        "                background: centerAction.isAccent ? .activeTint(inset: true) : .panel,\n",
        "                background: AorusOldInterface.isEnabled ? .aorusPlain(interfaceState.theme.chat.inputPanel.panelControlAccentColor) : (centerAction.isAccent ? .activeTint(inset: true) : .panel), // " + MARK + "\n",
        "channel panel button",
    )
    path.write_text(text, encoding="utf-8")

    path = tg / "submodules/GalleryUI/Sources/GalleryFooterNode.swift"
    text = _read(path)
    edits = (
        ("    private let edgeEffectView: EdgeEffectView\n",
         "    private let edgeEffectView: EdgeEffectView\n"
         "    // " + MARK + ": 12.0's flat band behind the footer, in place of the fade.\n"
         "    private let aorusClassicBackgroundNode = ASDisplayNode()\n",
         "gallery band field"),
        ("        self.view.addSubview(self.edgeEffectView)\n",
         "        if AorusOldInterface.isEnabled {\n"
         "            self.aorusClassicBackgroundNode.backgroundColor = UIColor(white: 0.0, alpha: 0.6)\n"
         "            self.aorusClassicBackgroundNode.isUserInteractionEnabled = false\n"
         "            self.addSubnode(self.aorusClassicBackgroundNode)\n"
         "        } else {\n"
         "            self.view.addSubview(self.edgeEffectView)\n"
         "        }\n",
         "gallery band"),
        ("        transition.setAlpha(view: self.edgeEffectView, alpha: alpha * self.defaultEdgeEffectAlpha)\n",
         "        transition.setAlpha(view: self.edgeEffectView, alpha: alpha * self.defaultEdgeEffectAlpha)\n"
         "        transition.setAlpha(view: self.aorusClassicBackgroundNode.view, alpha: alpha) // " + MARK + "\n",
         "gallery band visibility"),
        ("        self.edgeEffectView.alpha = 0.0\n"
         "        ComponentTransition(transition).setAlpha(view: self.edgeEffectView, alpha: self.defaultEdgeEffectAlpha * self.visibilityAlpha)\n",
         "        self.edgeEffectView.alpha = 0.0\n"
         "        ComponentTransition(transition).setAlpha(view: self.edgeEffectView, alpha: self.defaultEdgeEffectAlpha * self.visibilityAlpha)\n"
         "        self.aorusClassicBackgroundNode.alpha = 0.0 // " + MARK + "\n"
         "        ComponentTransition(transition).setAlpha(view: self.aorusClassicBackgroundNode.view, alpha: self.visibilityAlpha)\n",
         "gallery band in"),
        ("        ComponentTransition(transition).setAlpha(view: self.edgeEffectView, alpha: 0.0)\n",
         "        ComponentTransition(transition).setAlpha(view: self.edgeEffectView, alpha: 0.0)\n"
         "        ComponentTransition(transition).setAlpha(view: self.aorusClassicBackgroundNode.view, alpha: 0.0) // " + MARK + "\n",
         "gallery band out"),
        ("        edgeEffectTransition.setFrame(view: self.edgeEffectView, frame: edgeEffectFrame)\n",
         "        edgeEffectTransition.setFrame(view: self.edgeEffectView, frame: edgeEffectFrame)\n"
         "        edgeEffectTransition.setFrame(view: self.aorusClassicBackgroundNode.view, frame: backgroundFrame) // " + MARK + "\n",
         "gallery band frame"),
        ("        ComponentTransition(transition).setAlpha(view: self.edgeEffectView, alpha: self.visibilityAlpha * self.defaultEdgeEffectAlpha)\n",
         "        ComponentTransition(transition).setAlpha(view: self.edgeEffectView, alpha: self.visibilityAlpha * self.defaultEdgeEffectAlpha)\n"
         "        ComponentTransition(transition).setAlpha(view: self.aorusClassicBackgroundNode.view, alpha: self.visibilityAlpha) // " + MARK + "\n",
         "gallery band layout alpha"),
    )
    for old, new, label in edits:
        text = _edit(text, old, new, label)
    path.write_text(text, encoding="utf-8")

    path = tg / "submodules/GalleryUI/Sources/GalleryControllerNode.swift"
    text = _read(path)
    title_height_anchor = (
        "        let titleHeight: CGFloat = navigationBarHeight - titleStatusBarHeight - 3.0\n"
        if "\n        let titleHeight: CGFloat = navigationBarHeight - titleStatusBarHeight -" in text
        else "                let titleHeight: CGFloat = navigationBarHeight - titleStatusBarHeight - 3.0\n"
    )
    title_pos_anchor = (
        "y: titleStatusBarHeight + 4.0), size: bandSize)\n"
        if "), size: bandSize)\n" in text
        else "y: titleStatusBarHeight + 4.0), size: titleSize)\n"
    )
    edits = (
        ("            if self.headerEdgeEffectView.superview == nil {\n",
         "            if self.headerEdgeEffectView.superview == nil && !AorusOldInterface.isEnabled { // " + MARK + ": 12.0's bar brings its own background\n",
         "gallery header fade"),
        (title_height_anchor,
         title_height_anchor.replace("- 3.0\n", "- (AorusOldInterface.isEnabled ? 0.0 : 3.0) // " + MARK + "\n"),
         "gallery title height"),
        (title_pos_anchor,
         title_pos_anchor.replace("+ 4.0)", "+ (AorusOldInterface.isEnabled ? 0.0 : 4.0))"),
         "gallery title position"),
    )
    for old, new, label in edits:
        text = _edit(text, old, new, label)
    path.write_text(text, encoding="utf-8")

    path = tg / "submodules/GalleryUI/Sources/GalleryTitleView.swift"
    text = _read(path)
    is_13_5_tag = "            self.titleBackgroundContainer.isHidden = !isTagShown" in text
    edits = (
        ("private let titleFont = Font.semibold(17.0)\n",
         "private let titleFont = AorusOldInterface.isEnabled ? Font.medium(15.0) : Font.semibold(17.0) // " + MARK + "\n",
         "gallery title font"),
        ("private let dateFont = Font.regular(12.0)\n",
         "private let dateFont = AorusOldInterface.isEnabled ? Font.regular(14.0) : Font.regular(12.0) // " + MARK + "\n",
         "gallery date font"),
        ("font: dateFont, textColor: UIColor(white: 1.0, alpha: 0.5))\n",
         "font: dateFont, textColor: AorusOldInterface.isEnabled ? UIColor.white : UIColor(white: 1.0, alpha: 0.5)) // " + MARK + "\n",
         "gallery date colour"),
        ("                authorNameText = stringForFullAuthorName(message: message, strings: self.presentationData.strings, nameDisplayOrder: self.presentationData.nameDisplayOrder, accountPeerId: self.context.account.peerId).first ?? \"\"\n",
         "                let aorusAuthorNames = stringForFullAuthorName(message: message, strings: self.presentationData.strings, nameDisplayOrder: self.presentationData.nameDisplayOrder, accountPeerId: self.context.account.peerId)\n"
         "                // " + MARK + ": 12.0 named the whole chain a forward came through.\n"
         "                authorNameText = AorusOldInterface.isEnabled ? aorusAuthorNames.joined(separator: \" \\u{2192} \") : (aorusAuthorNames.first ?? \"\")\n",
         "gallery author"),
        ("            let labelsSpacing: CGFloat = 2.0\n",
         "            let labelsSpacing: CGFloat = AorusOldInterface.isEnabled ? 0.0 : 2.0 // " + MARK + "\n",
         "gallery title spacing"),
        ("tintColor: .init(kind: .panel), isInteractive: self.content?.action != nil, transition: ComponentTransition(transition))\n",
         "tintColor: .init(kind: .panel), isInteractive: self.content?.action != nil, isVisible: !AorusOldInterface.isEnabled, transition: ComponentTransition(transition)) // " + MARK + "\n",
         "gallery title capsule"),
        ("            self.titleBackgroundContainer.isHidden = !isTagShown\n"
         if is_13_5_tag
         else "            self.titleBackgroundContainer.isHidden = !(self.titleString != nil && self.titleString != \"\")\n",
         "            self.titleBackgroundContainer.isHidden = !isTagShown || AorusOldInterface.isEnabled // " + MARK + "\n"
         if is_13_5_tag
         else "            self.titleBackgroundContainer.isHidden = !(self.titleString != nil && self.titleString != \"\") || AorusOldInterface.isEnabled // " + MARK + "\n",
         "gallery counter pill"),
    )
    for old, new, label in edits:
        text = _edit(text, old, new, label)
    path.write_text(text, encoding="utf-8")


def _patch_classic_keyboard_panel(tg: Path) -> None:
    # The tabs under the emoji, sticker and GIF keyboard as 12.0 drew them: a blurred panel
    # 34 points tall over the bottom inset with a line along its top, the tabs plain on it,
    # 4 points apart, the open one on a rounded highlight, instead of a glass lens over a fade.
    path = tg / "submodules/TelegramUI/Components/EntityKeyboard/Sources/EntityKeyboardBottomPanelComponent.swift"
    text = _read(path)
    if not _imports_display(text):
        raise RuntimeError("OldInterface: EntityKeyboardBottomPanelComponent.swift does not import Display")
    edits = (
        # The tab itself: 12.0's font and colours, and a tap of its own (the lens took taps
        # in 12.9.2, and it is not shown here).
        ("            self.addSubview(self.contentView)\n        }\n",
         "            self.addSubview(self.contentView)\n"
         "            if AorusOldInterface.isEnabled {\n"
         "                self.addGestureRecognizer(UITapGestureRecognizer(target: self, action: #selector(self.aorusTapGesture(_:)))) // " + MARK + "\n"
         "            }\n"
         "        }\n"
         "        \n"
         "        @objc private func aorusTapGesture(_ recognizer: UITapGestureRecognizer) {\n"
         "            if case .ended = recognizer.state {\n"
         "                self.component?.action()\n"
         "            }\n"
         "        }\n",
         "keyboard tab tap"),
        ("font: Font.medium(14.0), textColor: .white)\n",
         "font: AorusOldInterface.isEnabled ? Font.medium(15.0) : Font.medium(14.0), textColor: .white) // " + MARK + "\n",
         "keyboard tab font"),
        ("            self.contentView.tintColor = component.theme.chat.inputPanel.panelControlColor\n",
         "            if AorusOldInterface.isEnabled {\n"
         "                // " + MARK + ": the open tab in 12.0's highlighted colour.\n"
         "                self.contentView.tintColor = component.isHighlighted ? component.theme.chat.inputMediaPanel.panelHighlightedIconColor : component.theme.chat.inputMediaPanel.panelIconColor\n"
         "            } else {\n"
         "                self.contentView.tintColor = component.theme.chat.inputPanel.panelControlColor\n"
         "            }\n",
         "keyboard tab colour"),
        ("y: (size.height - textSize.height) / 2.0), size: textSize))\n",
         "y: (size.height - textSize.height) / 2.0 - (AorusOldInterface.isEnabled ? 1.0 : 0.0)), size: textSize))\n",
         "keyboard tab text position"),
        # The panel.
        ("        private let edgeEffectView: EdgeEffectView\n",
         "        private let edgeEffectView: EdgeEffectView\n"
         "        // " + MARK + ": the highlight under the open tab.\n"
         "        private let aorusHighlightedIconBackgroundView = UIView()\n",
         "keyboard panel highlight field"),
        ("            self.addSubview(self.edgeEffectView)\n"
         "            \n"
         "            self.addSubview(self.backgroundContainer)\n"
         "            self.backgroundContainer.contentView.addSubview(self.liquidLensView)\n",
         "            if AorusOldInterface.isEnabled {\n"
         "                // " + MARK + ": 12.0's panel, its highlight and its line.\n"
         "                self.aorusHighlightedIconBackgroundView.isUserInteractionEnabled = false\n"
         "                self.aorusHighlightedIconBackgroundView.clipsToBounds = true\n"
         "                self.addSubview(self.backgroundView)\n"
         "                self.addSubview(self.aorusHighlightedIconBackgroundView)\n"
         "                self.addSubview(self.separatorView)\n"
         "            } else {\n"
         "                self.addSubview(self.edgeEffectView)\n"
         "                \n"
         "                self.addSubview(self.backgroundContainer)\n"
         "                self.backgroundContainer.contentView.addSubview(self.liquidLensView)\n"
         "            }\n",
         "keyboard panel views"),
        ("                self.separatorView.backgroundColor = component.theme.list.itemPlainSeparatorColor.withMultipliedAlpha(0.5)\n",
         "                self.separatorView.backgroundColor = AorusOldInterface.isEnabled ? component.theme.chat.inputMediaPanel.panelSeparatorColor : component.theme.list.itemPlainSeparatorColor.withMultipliedAlpha(0.5) // " + MARK + "\n"
         "                self.aorusHighlightedIconBackgroundView.backgroundColor = component.theme.chat.inputMediaPanel.panelHighlightedIconBackgroundColor\n",
         "keyboard panel colours"),
        ("            let height = intrinsicHeight + component.containerInsets.bottom + 20.0\n",
         "            let height = intrinsicHeight + component.containerInsets.bottom + (AorusOldInterface.isEnabled ? 0.0 : 20.0) // " + MARK + "\n",
         "keyboard panel height"),
        ("            if component.containerInsets.bottom > 0.0 {\n"
         "                accessoryButtonOffset = 0.0\n"
         "            } else {\n"
         "                accessoryButtonOffset = -2.0\n"
         "            }\n",
         "            if component.containerInsets.bottom > 0.0 {\n"
         "                accessoryButtonOffset = AorusOldInterface.isEnabled ? 2.0 : 0.0 // " + MARK + "\n"
         "            } else {\n"
         "                accessoryButtonOffset = -2.0\n"
         "            }\n",
         "keyboard panel button offset"),
        ("CGPoint(x: component.containerInsets.left + 18.0, y: accessoryButtonOffset)",
         "CGPoint(x: component.containerInsets.left + (AorusOldInterface.isEnabled ? 2.0 : 18.0), y: accessoryButtonOffset)",
         "keyboard panel left button"),
        ("CGPoint(x: availableSize.width - component.containerInsets.right - 18.0 - rightAccessoryButtonSize.width, y: accessoryButtonOffset)",
         "CGPoint(x: availableSize.width - component.containerInsets.right - (AorusOldInterface.isEnabled ? 2.0 : 18.0) - rightAccessoryButtonSize.width, y: accessoryButtonOffset)",
         "keyboard panel right button"),
        ("                        iconView.isUserInteractionEnabled = false\n",
         "                        iconView.isUserInteractionEnabled = AorusOldInterface.isEnabled // " + MARK + "\n",
         "keyboard tab interaction"),
        ("                        self.liquidLensView.contentView.addSubview(iconView)\n"
         "                        self.liquidLensView.selectedContentView.addSubview(selectedIconView)\n",
         "                        if AorusOldInterface.isEnabled {\n"
         "                            self.addSubview(iconView) // " + MARK + "\n"
         "                        } else {\n"
         "                            self.liquidLensView.contentView.addSubview(iconView)\n"
         "                            self.liquidLensView.selectedContentView.addSubview(selectedIconView)\n"
         "                        }\n",
         "keyboard tab placement"),
        ("            let iconSpacing: CGFloat = 0.0\n",
         "            let iconSpacing: CGFloat = AorusOldInterface.isEnabled ? 12.0 : 0.0 // " + MARK + ": 4 points apart, as in 12.0\n",
         "keyboard tab spacing"),
        ("            var nextIconOrigin = CGPoint(x: floor((tabsSize.width - iconTotalSize.width) / 2.0), y: floor((tabsSize.height - iconTotalSize.height) / 2.0))\n",
         "            var nextIconOrigin = CGPoint(x: floor((tabsSize.width - iconTotalSize.width) / 2.0), y: floor((tabsSize.height - iconTotalSize.height) / 2.0))\n"
         "            if AorusOldInterface.isEnabled {\n"
         "                // " + MARK + ": the tabs centred on the panel itself.\n"
         "                nextIconOrigin = CGPoint(x: floor((availableSize.width - iconTotalSize.width) / 2.0), y: floor((intrinsicHeight - iconTotalSize.height) / 2.0) + (component.containerInsets.bottom > 0.0 ? 3.0 : 0.0))\n"
         "                self.aorusHighlightedIconBackgroundView.isHidden = true\n"
         "            }\n",
         "keyboard tab origin"),
        ("                        lensSelection = (iconFrame.origin.x, iconFrame.width)\n",
         "                        lensSelection = (iconFrame.origin.x, iconFrame.width)\n"
         "                        if AorusOldInterface.isEnabled {\n"
         "                            self.aorusHighlightedIconBackgroundView.isHidden = false // " + MARK + "\n"
         "                            transition.setFrame(view: self.aorusHighlightedIconBackgroundView, frame: iconFrame)\n"
         "                            transition.setCornerRadius(layer: self.aorusHighlightedIconBackgroundView.layer, cornerRadius: min(iconFrame.width, iconFrame.height) / 2.0)\n"
         "                        }\n",
         "keyboard tab highlight"),
        ("            transition.setFrame(view: self.backgroundView, frame: CGRect(origin: CGPoint(x: 0.0, y: 0.0), size: CGSize(width: availableSize.width, height: height)))\n",
         "            transition.setFrame(view: self.backgroundView, frame: CGRect(origin: CGPoint(x: 0.0, y: 0.0), size: CGSize(width: availableSize.width, height: height)))\n"
         "            if AorusOldInterface.isEnabled {\n"
         "                self.backgroundView.update(size: CGSize(width: availableSize.width, height: height), transition: transition.containedViewLayoutTransition) // " + MARK + "\n"
         "            }\n",
         "keyboard panel background"),
    )
    for old, new, label in edits:
        text = _edit(text, old, new, label)
    path.write_text(text, encoding="utf-8")


def _patch_classic_keyboard_background(tg: Path) -> None:
    # The emoji, sticker and GIF keyboard as 12.0 laid it under the message panel: square, the
    # panel's own colour carried straight down. 12.9.2 floats it as a sheet rounded by 30 points
    # with a glass rim along its top, which under the flat classic panel left the wallpaper
    # showing in its two corners and a highlight with no glass to belong to.
    path = tg / "submodules/TelegramUI/Components/ChatEntityKeyboardInputNode/Sources/ChatEntityKeyboardInputNode.swift"
    text = _read(path)
    if not _imports_display(text):
        raise RuntimeError("OldInterface: ChatEntityKeyboardInputNode.swift does not import Display")
    edits = (
        ("        self.clippingView.layer.cornerRadius = keyboardCornerRadius\n",
         "        self.clippingView.layer.cornerRadius = AorusOldInterface.isEnabled ? 0.0 : keyboardCornerRadius // " + MARK + "\n",
         "keyboard clipping corners"),
        ("            if backgroundChromeView.image == nil {\n",
         "            backgroundChromeView.isHidden = AorusOldInterface.isEnabled // " + MARK + ": no glass rim\n"
         "            if backgroundChromeView.image == nil {\n",
         "keyboard glass rim"),
        ("                backgroundTintView.image = generateStretchableFilledCircleImage(diameter: keyboardCornerRadius * 2.0, color: .white)?.withRenderingMode(.alwaysTemplate)\n",
         "                backgroundTintView.image = generateStretchableFilledCircleImage(diameter: AorusOldInterface.isEnabled ? 2.0 : keyboardCornerRadius * 2.0, color: .white)?.withRenderingMode(.alwaysTemplate) // " + MARK + "\n",
         "keyboard tint corners"),
        ("            backgroundView.update(size: backgroundFrame.size, cornerRadius: keyboardCornerRadius, maskedCorners: [.layerMinXMinYCorner, .layerMaxXMinYCorner], transition: transition)\n",
         "            backgroundView.update(size: backgroundFrame.size, cornerRadius: AorusOldInterface.isEnabled ? 0.0 : keyboardCornerRadius, maskedCorners: [.layerMinXMinYCorner, .layerMaxXMinYCorner], transition: transition) // " + MARK + "\n",
         "keyboard background corners"),
    )
    for old, new, label in edits:
        text = _edit(text, old, new, label)
    path.write_text(text, encoding="utf-8")


_ROUNDED_LIST_WIDTH_FILES = (
    "ItemListUI/Sources/ItemListItem.swift",
    "ItemListUI/Sources/ItemListControllerNode.swift",
    "BotPaymentsUI/Sources/BotCheckoutInfoControllerNode.swift",
    "BotPaymentsUI/Sources/BotCheckoutNativeCardEntryControllerNode.swift",
    "CallListUI/Sources/CallListControllerNode.swift",
    "TelegramUI/Components/Settings/LanguageSelectionScreen/Sources/LanguageSelectionScreenNode.swift",
    "TelegramUI/Components/Settings/WallpaperGridScreen/Sources/ThemeGridControllerNode.swift",
    "TelegramUI/Components/Settings/WallpaperGridScreen/Sources/ThemeColorsGridControllerNode.swift",
    # 13.1.1 works out a profile's side insets in one place.
    "TelegramUI/Components/PeerInfo/PeerInfoPaneNode/Sources/PeerInfoSideInsets.swift",
    "SettingsUI/Sources/Privacy and Security/PrivacyIntroControllerNode.swift",
    "SettingsUI/Sources/Language Selection/LocalizationListControllerNode.swift",
    "TelegramUI/Sources/ContactSelectionControllerNode.swift",
    "TelegramUI/Components/AttachmentFileController/Sources/AttachmentFileSearchItem.swift",
)


def _patch_alerts(tg: Path) -> None:
    # Telegram 12.0's alert is still compiled: the plain alerts open it again, as 12.0 did.
    path = tg / "submodules/PresentationDataUtils/Sources/AlertTheme.swift"
    text = _read(path)
    text = _edit(
        text,
        "    let mappedActions: [AlertScreen.Action] = actions.map { action in\n",
        "    if AorusOldInterface.isEnabled {\n"
        "        // " + MARK + ": the alert as 12.0 drew it.\n"
        "        return textAlertController(alertContext: AlertControllerContext(theme: AlertControllerTheme(presentationData: presentationData), themeSignal: updatedPresentationDataSignal |> map { presentationData in AlertControllerTheme(presentationData: presentationData) }), title: title, text: text, actions: actions, actionLayout: actionLayout, allowInputInset: allowInputInset, parseMarkdown: parseMarkdown, dismissOnOutsideTap: dismissOnOutsideTap, linkAction: linkAction)\n"
        "    }\n"
        "    \n"
        "    let mappedActions: [AlertScreen.Action] = actions.map { action in\n",
        "classic alert",
    )
    path.write_text(text, encoding="utf-8")
    # The theme sheet lets touches through unless an alert is open over it.
    theme = tg / "submodules/TelegramUI/Components/ChatThemeScreen/Sources/ChatThemeScreen.swift"
    text = _read(theme)
    text = _edit(
        text,
        "            if c is AlertScreen {\n                presentingAlertController = true\n",
        "            if c is AlertScreen || (AorusOldInterface.isEnabled && c is AlertController) { // " + MARK + "\n"
        "                presentingAlertController = true\n",
        "theme sheet alert",
    )
    theme.write_text(text, encoding="utf-8")


_TAB_BAR_FIELDS = (
    "    // " + MARK + ": Telegram's classic tab bar, which this version still carries,\n"
    "    // full width along the bottom edge with its separator, and the classic toolbar.\n"
    "    private var aorusClassicTabBar: TabBarNode?\n"
    "    private var aorusClassicSeparator: ASDisplayNode?\n"
    "    private var aorusClassicToolbar: ToolbarNode?\n"
    "    private var aorusSwipeAction: ((Int, TabBarItemSwipeDirection) -> Void)?\n"
)

_TAB_BAR_METHODS = r'''    // AorusGram: old interface. The classic bar is laid out as Telegram 12.0 laid it out: 49
    // points above the bottom inset, 34 beside a landscape home indicator, and the space it
    // takes is what the screens above it keep clear.
    private func aorusClassicUpdate(params: Params, transition: ContainedViewLayoutTransition) -> CGFloat {
        let layout = params.layout
        var options: ContainerViewLayoutInsetOptions = []
        if layout.metrics.widthClass == .regular {
            options.insert(.input)
        }
        let bottomInset: CGFloat = layout.insets(options: options).bottom
        let tabBarHeight: CGFloat = (layout.safeInsets.left.isZero ? 49.0 : 34.0) + bottomInset
        let tabBarFrame = CGRect(origin: CGPoint(x: 0.0, y: layout.size.height - (self.tabBarHidden ? 0.0 : tabBarHeight)), size: CGSize(width: layout.size.width, height: tabBarHeight))

        let tabBar: TabBarNode
        let separator: ASDisplayNode
        if let current = self.aorusClassicTabBar, let currentSeparator = self.aorusClassicSeparator {
            tabBar = current
            separator = currentSeparator
        } else {
            tabBar = TabBarNode(theme: self.theme, itemSelected: { [weak self] index, longTap, nodes in
                self?.itemSelected(index, longTap, nodes)
            }, contextAction: { [weak self] index, node, gesture in
                self?.aorusClassicContextAction(index: index, node: node, gesture: gesture)
            }, swipeAction: { [weak self] index, direction in
                self?.aorusSwipeAction?(index, direction)
            }, lottieSettings: .init(backend: .rlottie))
            tabBar.selectedIndex = self.selectedIndex
            tabBar.tabBarItems = self.tabBarItems
            separator = ASDisplayNode()
            separator.isLayerBacked = true
            separator.backgroundColor = self.theme.rootController.tabBar.separatorColor
            tabBar.addSubnode(separator)
            self.aorusClassicTabBar = tabBar
            self.aorusClassicSeparator = separator
            self.addSubnode(tabBar)
            tabBar.frame = tabBarFrame
        }
        transition.updateFrame(node: tabBar, frame: tabBarFrame)
        tabBar.updateLayout(size: tabBarFrame.size, leftInset: layout.safeInsets.left, rightInset: layout.safeInsets.right, additionalSideInsets: layout.additionalInsets, bottomInset: bottomInset, transition: transition)
        transition.updateFrame(node: separator, frame: CGRect(origin: CGPoint(), size: CGSize(width: tabBarFrame.width, height: UIScreenPixel)))
        transition.updateAlpha(node: tabBar, alpha: params.toolbar == nil ? 1.0 : 0.0)
        transition.updateFrame(node: self.disabledOverlayNode, frame: tabBarFrame)

        if let toolbarData = params.toolbar {
            if let toolbarNode = self.aorusClassicToolbar {
                transition.updateFrame(node: toolbarNode, frame: tabBarFrame)
                toolbarNode.updateLayout(size: tabBarFrame.size, leftInset: layout.safeInsets.left, rightInset: layout.safeInsets.right, additionalSideInsets: layout.additionalInsets, bottomInset: bottomInset, toolbar: toolbarData, transition: transition)
            } else {
                let toolbarNode = ToolbarNode(theme: ToolbarTheme(rootControllerTheme: self.theme), displaySeparator: true, left: { [weak self] in
                    self?.toolbarActionSelected(.left)
                }, right: { [weak self] in
                    self?.toolbarActionSelected(.right)
                }, middle: { [weak self] in
                    self?.toolbarActionSelected(.middle)
                })
                toolbarNode.frame = tabBarFrame
                toolbarNode.updateLayout(size: tabBarFrame.size, leftInset: layout.safeInsets.left, rightInset: layout.safeInsets.right, additionalSideInsets: layout.additionalInsets, bottomInset: bottomInset, toolbar: toolbarData, transition: .immediate)
                self.addSubnode(toolbarNode)
                self.aorusClassicToolbar = toolbarNode
                if transition.isAnimated {
                    toolbarNode.layer.animateAlpha(from: 0.0, to: 1.0, duration: 0.2)
                }
            }
        } else if let toolbarNode = self.aorusClassicToolbar {
            self.aorusClassicToolbar = nil
            transition.updateAlpha(node: toolbarNode, alpha: 0.0, completion: { [weak toolbarNode] _ in
                toolbarNode?.removeFromSupernode()
            })
        }

        return layout.size.height - tabBarFrame.minY
    }

    // The menus a tab opens are built for the glass bar, which holds each tab in a view the
    // menu lifts out. The classic bar holds a tab in a node: a view showing the same tab is
    // laid over it for the menu to lift, the tab itself hidden while it is out, and the view
    // taken away once the menu has put it back.
    private func aorusClassicContextAction(index: Int, node: ContextExtractedContentContainingNode, gesture: ContextGesture) {
        guard node.isNodeLoaded, let snapshot = node.view.snapshotView(afterScreenUpdates: false) else {
            return
        }
        let frame = node.view.convert(node.view.bounds, to: self.view)
        let container = ContextExtractedContentContainingView(frame: frame)
        container.contentView.frame = CGRect(origin: CGPoint(), size: frame.size)
        container.contentRect = CGRect(origin: CGPoint(), size: frame.size)
        snapshot.frame = CGRect(origin: CGPoint(), size: frame.size)
        container.contentView.addSubview(snapshot)
        self.view.addSubview(container)
        container.isExtractedToContextPreviewUpdated = { [weak container, weak node] isExtracted in
            node?.alpha = isExtracted ? 0.0 : 1.0
            if !isExtracted {
                container?.removeFromSuperview()
            }
        }
        self.contextAction(index, container, gesture)
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.0, execute: { [weak container] in
            if let container, !container.isExtractedToContextPreview {
                container.removeFromSuperview()
            }
        })
    }

'''


def _patch_tab_bar(tg: Path) -> None:
    path = tg / "submodules/TabBarUI/Sources/TabBarContollerNode.swift"
    text = _read(path)
    if MARK in text:
        return
    text = _replace(
        text,
        "    private let activateSearch: () -> Void\n    private let deactivateSearch: () -> Void\n",
        "    private let activateSearch: () -> Void\n    private let deactivateSearch: () -> Void\n" + _TAB_BAR_FIELDS,
        "tab bar fields",
    )
    text = _replace(
        text,
        "        self.activateSearch = activateSearch\n        self.deactivateSearch = deactivateSearch\n",
        "        self.activateSearch = activateSearch\n        self.deactivateSearch = deactivateSearch\n"
        "        self.aorusSwipeAction = swipeAction\n",
        "tab bar swipe action",
    )
    text = _replace(
        text,
        "            if let tabBarView = self.tabBarView.view {\n"
        "                self.view.bringSubviewToFront(tabBarView)\n"
        "            }\n",
        "            if let tabBarView = self.tabBarView.view {\n"
        "                self.view.bringSubviewToFront(tabBarView)\n"
        "            }\n"
        "            if let tabBar = self.aorusClassicTabBar, tabBar.isNodeLoaded {\n"
        "                self.view.bringSubviewToFront(tabBar.view)\n"
        "            }\n"
        "            if let toolbarNode = self.aorusClassicToolbar, toolbarNode.isNodeLoaded {\n"
        "                self.view.bringSubviewToFront(toolbarNode.view)\n"
        "            }\n",
        "tab bar order",
    )
    text = _replace(
        text,
        "        self.disabledOverlayNode.backgroundColor = theme.rootController.tabBar.backgroundColor.withAlphaComponent(0.5)\n"
        "        self.requestUpdate()\n",
        "        self.disabledOverlayNode.backgroundColor = theme.rootController.tabBar.backgroundColor.withAlphaComponent(0.5)\n"
        "        self.aorusClassicTabBar?.updateTheme(theme)\n"
        "        self.aorusClassicSeparator?.backgroundColor = theme.rootController.tabBar.separatorColor\n"
        "        self.aorusClassicToolbar?.updateTheme(ToolbarTheme(rootControllerTheme: theme))\n"
        "        self.requestUpdate()\n",
        "tab bar theme",
    )
    text = _replace(
        text,
        "    private func updateImpl(params: Params, transition: ContainedViewLayoutTransition) -> CGFloat? {\n",
        "    private func updateImpl(params: Params, transition: ContainedViewLayoutTransition) -> CGFloat? {\n"
        "        if AorusOldInterface.isEnabled {\n"
        "            return self.aorusClassicUpdate(params: params, transition: transition)\n"
        "        }\n",
        "tab bar layout",
    )
    text = _replace(
        text,
        "    func frameForControllerTab(at index: Int) -> CGRect? {\n",
        (_TAB_BAR_METHODS if (tg / "submodules/LottieSettings").is_dir()
         # Telegram 13.2 removed the renderer choice with rlottie: the native tab bar takes none.
         else _TAB_BAR_METHODS.replace("            }, lottieSettings: .init(backend: .rlottie))\n", "            })\n"))
        + "    func frameForControllerTab(at index: Int) -> CGRect? {\n"
        "        if let tabBar = self.aorusClassicTabBar {\n"
        "            guard index >= 0 && index < tabBar.tabBarItems.count, let frame = tabBar.frameForControllerTab(at: index) else {\n"
        "                return nil\n"
        "            }\n"
        "            return self.view.convert(frame, from: tabBar.view)\n"
        "        }\n",
        "tab frame",
    )
    text = _replace(
        text,
        "    func isPointInsideContentArea(point: CGPoint) -> Bool {\n",
        "    func isPointInsideContentArea(point: CGPoint) -> Bool {\n"
        "        if let tabBar = self.aorusClassicTabBar {\n"
        "            return point.y < tabBar.frame.minY\n"
        "        }\n",
        "tab bar content area",
    )
    text = _replace(
        text,
        "        self.tabBarItems = items\n        self.requestUpdate()\n",
        "        self.tabBarItems = items\n"
        "        self.aorusClassicTabBar?.tabBarItems = items\n"
        "        self.requestUpdate()\n",
        "tab bar items",
    )
    text = _replace(
        text,
        "        self.selectedIndex = index\n        self.isChangingSelectedIndex = true\n",
        "        self.selectedIndex = index\n"
        "        self.aorusClassicTabBar?.selectedIndex = index\n"
        "        self.isChangingSelectedIndex = true\n",
        "tab bar selection",
    )
    path.write_text(text, encoding="utf-8")


def _patch_message_field(tg: Path) -> None:
    node = tg / "submodules/TelegramUI/Sources/ChatControllerNode.swift"
    text = _read(node)
    if MARK not in text:
        text = _replace(
            text,
            "            self.inputPanelBackgroundNode = NavigationBackgroundNode(color: .clear)\n"
            "            self.usePlainInputSeparator = true\n",
            "            // " + MARK + ": the panel behind the message field, as 12.0 drew it.\n"
            "            self.inputPanelBackgroundNode = NavigationBackgroundNode(color: AorusOldInterface.isEnabled ? self.chatPresentationInterfaceState.theme.chat.inputPanel.panelBackgroundColorNoWallpaper : .clear)\n"
            "            self.usePlainInputSeparator = true\n",
            "plain input panel background",
        )
        text = _replace(
            text,
            "            self.inputPanelBackgroundNode = NavigationBackgroundNode(color: .clear)\n"
            "            self.usePlainInputSeparator = false\n",
            "            self.inputPanelBackgroundNode = NavigationBackgroundNode(color: AorusOldInterface.isEnabled ? self.chatPresentationInterfaceState.theme.chat.inputPanel.panelBackgroundColor : .clear)\n"
            "            self.usePlainInputSeparator = false\n",
            "input panel background",
        )
        text = _replace(
            text,
            "        self.inputPanelBackgroundNode.isUserInteractionEnabled = false\n",
            "        self.inputPanelBackgroundNode.isUserInteractionEnabled = false\n"
            "        if AorusOldInterface.isEnabled {\n"
            "            self.aorusInputPanelSeparatorNode.isLayerBacked = true\n"
            "            self.aorusInputPanelSeparatorNode.backgroundColor = self.chatPresentationInterfaceState.theme.chat.inputPanel.panelSeparatorColor\n"
            "            self.inputPanelBackgroundNode.addSubnode(self.aorusInputPanelSeparatorNode)\n"
            "        }\n",
            "input panel separator",
        )
        text = _replace(
            text,
            "    let inputPanelBackgroundNode: NavigationBackgroundNode\n",
            "    let inputPanelBackgroundNode: NavigationBackgroundNode\n"
            "    // " + MARK + ": the line along the top of the panel behind the message field.\n"
            "    private let aorusInputPanelSeparatorNode = ASDisplayNode()\n",
            "input panel separator field",
        )
        text = _replace(
            text,
            "        transition.updateFrame(node: self.inputPanelBackgroundNode, frame: apparentInputBackgroundFrame, beginWithCurrentState: true)\n",
            "        if AorusOldInterface.isEnabled {\n"
            "            // The classic panel goes on to the screen's edge, as 12.0's did: under the home\n"
            "            // indicator, and under the system's keyboard, whose top corners iOS 26 rounds --\n"
            "            // ended at the keyboard, the panel left those corners open onto the black behind\n"
            "            // them. Telegram's own keyboard -- the sticker keyboard, a bot's buttons -- lies\n"
            "            // beneath this background and draws its own, so over it the panel ends where it\n"
            "            // begins: carried down, it covered the sticker keyboard and left an empty panel.\n"
            "            var aorusPanelFrame = apparentInputBackgroundFrame\n"
            "            if inputNodeHeightAndOverflow == nil {\n"
            "                aorusPanelFrame.size.height = max(aorusPanelFrame.height, layout.size.height - aorusPanelFrame.minY)\n"
            "            }\n"
            "            transition.updateFrame(node: self.inputPanelBackgroundNode, frame: aorusPanelFrame, beginWithCurrentState: true)\n"
            "            self.inputPanelBackgroundNode.update(size: aorusPanelFrame.size, transition: transition)\n"
            "            transition.updateFrame(node: self.aorusInputPanelSeparatorNode, frame: CGRect(origin: CGPoint(), size: CGSize(width: aorusPanelFrame.width, height: UIScreenPixel)))\n"
            "        } else {\n"
            "            transition.updateFrame(node: self.inputPanelBackgroundNode, frame: apparentInputBackgroundFrame, beginWithCurrentState: true)\n"
            "        }\n",
            "input panel frame",
        )
        text = _replace(
            text,
            "                self.updatePlainInputSeparator(transition: .immediate)\n",
            "                self.updatePlainInputSeparator(transition: .immediate)\n"
            "                if AorusOldInterface.isEnabled {\n"
            "                    self.inputPanelBackgroundNode.updateColor(color: self.usePlainInputSeparator ? chatPresentationInterfaceState.theme.chat.inputPanel.panelBackgroundColorNoWallpaper : chatPresentationInterfaceState.theme.chat.inputPanel.panelBackgroundColor, transition: .immediate)\n"
            "                    self.aorusInputPanelSeparatorNode.backgroundColor = chatPresentationInterfaceState.theme.chat.inputPanel.panelSeparatorColor\n"
            "                }\n",
            "input panel theme",
        )
        node.write_text(text, encoding="utf-8")

    panel = tg / "submodules/TelegramUI/Components/Chat/ChatTextInputPanelNode/Sources/ChatTextInputPanelNode.swift"
    text = _read(panel)
    if MARK not in text:
        # By the line rather than its every argument: 13.2 rounds the agent composer's field
        # differently and makes the field's glass interactive only where it can be pressed.
        text = _line_edit(
            text,
            ("self.textInputContainerBackgroundView.update(size: textInputContainerBackgroundFrame.size,",),
            "tintColor: defaultGlassTintColor,",
            "tintColor: AorusOldInterface.isEnabled ? GlassBackgroundView.TintColor(kind: .custom(style: .default, color: interfaceState.theme.chat.inputPanel.inputBackgroundColor)) : defaultGlassTintColor,",
            "message field",
            "// " + MARK + ": the field in the theme's input colour on the classic panel.",
        )
        text = _line_edit(
            text,
            ("self.attachmentButtonBackground.update(size: attachmentButtonFrame.size,",),
            "isInteractive: true, transition:",
            "isInteractive: true, isVisible: !AorusOldInterface.isEnabled, transition:",
            "attach button",
            "// " + MARK + ": the attach button is a plain icon on the classic panel.",
        )
    text = _edit(
        text,
        "        transition.updateFrame(layer: self.textInputBackgroundNode.layer, frame: textInputContainerBackgroundFrame)\n"
        "        transition.updateAlpha(node: self.textInputBackgroundNode, alpha: audioRecordingItemsAlpha)\n",
        "        transition.updateFrame(layer: self.textInputBackgroundNode.layer, frame: textInputContainerBackgroundFrame)\n"
        "        transition.updateAlpha(node: self.textInputBackgroundNode, alpha: audioRecordingItemsAlpha)\n"
        "        if AorusOldInterface.isEnabled {\n"
        "            // " + MARK + ": 12.0's hairline round the message field.\n"
        "            self.textInputBackgroundNode.layer.cornerRadius = floor(minimalInputHeight * 0.5)\n"
        "            self.textInputBackgroundNode.layer.borderWidth = UIScreenPixel\n"
        "            self.textInputBackgroundNode.layer.borderColor = interfaceState.theme.chat.inputPanel.inputStrokeColor.cgColor\n"
        "        }\n",
        "message field outline",
    )
    panel.write_text(text, encoding="utf-8")

    buttons = tg / "submodules/TelegramUI/Components/Chat/ChatTextInputActionButtonsNode/Sources/ChatTextInputActionButtonsNode.swift"
    text = _read(buttons)
    if MARK not in text:
        # 13.2 also hides the microphone's glass where the agent composer asks it to.
        text = _line_edit(
            text,
            ("self.micButtonBackgroundView.update(size: size,", "isVisible: !isRecording"),
            "isVisible: !isRecording",
            "isVisible: !isRecording && !AorusOldInterface.isEnabled",
            "microphone button",
            "// " + MARK + ": the microphone is a plain icon on the classic panel; the send button keeps its own filled circle.",
        )
        text = _replace(
            text,
            "        self.expandMediaInputButtonBackgroundView.update(size: size, cornerRadius: size.height * 0.5, isDark: interfaceState.theme.overallDarkAppearance, tintColor: defaultGlassTintColor, isInteractive: true, transition: ComponentTransition(transition))\n",
            "        self.expandMediaInputButtonBackgroundView.update(size: size, cornerRadius: size.height * 0.5, isDark: interfaceState.theme.overallDarkAppearance, tintColor: defaultGlassTintColor, isInteractive: true, isVisible: !AorusOldInterface.isEnabled, transition: ComponentTransition(transition))\n",
            "expand button",
        )
        buttons.write_text(text, encoding="utf-8")


def patch_old_interface(tg: Path) -> None:
    _patch_classic_icons(tg)
    _patch_classic_panels(tg)
    _patch_navigation_bars(tg)
    _patch_classic_backdrop(tg)
    _patch_list_corners(tg)
    _patch_tab_bar(tg)
    _patch_message_field(tg)
    _patch_legacy_styles(tg)
    _patch_item_lists(tg)
    _patch_item_list_toolbar(tg)
    _patch_chat_list_toolbar(tg)
    _patch_alerts(tg)
    _patch_bars(tg)
    _patch_chat_panels(tg)
    _patch_lens(tg)
    _patch_tabs(tg)
    _patch_profile_tabs(tg)
    _patch_history_buttons(tg)
    _patch_navigation_searches(tg)
    _patch_alert_screens(tg)
    _patch_toasts(tg)
    _patch_context_menus(tg)
    _patch_classic_heights(tg)
    _patch_classic_chat_list_header(tg)
    _patch_classic_message_panel(tg)
    _patch_classic_profile(tg)
    _patch_classic_gallery(tg)
    _patch_classic_keyboard_panel(tg)
    _patch_classic_keyboard_background(tg)
    from aorus_classic_components import patch_classic_components
    patch_classic_components(tg)
    from aorus_classic_layout import patch_classic_layout
    patch_classic_layout(tg)
    from aorus_classic_search import patch_classic_search
    patch_classic_search(tg)
    from aorus_classic_spacing import patch_classic_spacing
    patch_classic_spacing(tg)
    from aorus_classic_sheets import patch_classic_sheets
    patch_classic_sheets(tg)
    from aorus_telegram13 import patch_classic_lottie, patch_classic_list_item
    patch_classic_lottie(tg)
    patch_classic_list_item(tg)
    print("OldInterface: classic bars, tab bar, lists, alerts, menus and message panel behind the switch")


def verify_old_interface(tg: Path) -> list[str]:
    checks = {
        "submodules/Display/Source/AorusOldInterface.swift": ["public static var isEnabled: Bool", "public static let key = \"aorusgram_old_interface\""],
        "submodules/Display/Source/AorusGlassStyle.swift": [
            "if AorusOldInterface.isEnabled {\n            return AorusGlassStyle.classic(dark: dark)",
            "return AorusGlassStyle.classic(dark: self.isDark, menu: true)",
            "if style.classicBlur && fill.count == 1",
            "if self.keepsTelegramLook && AorusOldInterface.isEnabled {",
        ],
        "submodules/AppBundle/Sources/AppBundle/AppBundle.m": ["void aorusInstallInterfaceEntitlementAuthority(", "BOOL aorusOldInterfaceIsEnabled(void) {", "@\"AorusClassic/\""],
        "submodules/TelegramUI/Images.xcassets/AorusClassic/Chat/NavigateToMentions.imageset/Contents.json": ["\"images\""],
        "submodules/TelegramUI/Sources/AppDelegate.swift": ["AorusOldInterface.updateColors(panel:"],
        "submodules/Display/Source/ActionSheetItemGroupNode.swift": ["self.aorusSurface.keepsTelegramLook = true"],
        "submodules/TelegramUI/Components/HorizontalTabsComponent/Sources/HorizontalTabsComponent.swift": ["self.aorusUpdateSelectionLine(component: component, sizeHeight: sizeHeight, transition: transition)"],
        "submodules/TelegramUI/Sources/ChatHistoryNavigationButtonNode.swift": ["PresentationResourcesChat.chatHistoryNavigationButtonBackground(theme)"],
        "submodules/TelegramUI/Components/Chat/ChatSearchNavigationContentNode/Sources/ChatSearchNavigationContentNode.swift": ["fieldStyle: AorusOldInterface.isEnabled ? .modern : .inlineNavigation,"],
        "submodules/TelegramUI/Components/AlertComponent/Sources/AlertComponent.swift": ["let alertWidth: CGFloat = AorusOldInterface.isEnabled ? 270.0 : 300.0"],
        "submodules/TelegramPresentationData/Sources/ComponentsThemes.swift": [
            "let buttonColor = aorusClassic ? theme.buttonColor : rootControllerTheme.chat.inputPanel.panelControlColor",
            "self.aorusClassicBackgroundColor = theme.blurredBackgroundColor",
            ".aorusClassic(hidesBackground: hideBackground), strings:",
        ],
        "submodules/ItemListUI/Sources/Items/ItemListDisclosureItem.swift": ["self.systemStyle = AorusOldInterface.isEnabled ? .legacy : systemStyle"],
        "submodules/ItemListUI/Sources/ItemListItem.swift": ["width >= (AorusOldInterface.isEnabled ? 375.0 : 320.0)"],
        "submodules/ItemListUI/Sources/ItemListControllerNode.swift": [
            "private var aorusToolbarNode: ToolbarNode?",
            "} else if let toolbarData = self.toolbarItem, let theme = self.theme {",
        ],
        "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderButtonNode.swift": ["min(AorusOldInterface.isEnabled ? 11.0 : 16.0, backgroundFrame.height * 0.5)"],
        "submodules/ChatListUI/Sources/ChatListControllerNode.swift": ["private var aorusToolbarNode: ToolbarNode?", "} else if let toolbarData = self.toolbarData {"],
        "submodules/SearchBarNode/Sources/SearchBarNode.swift": ["let fieldStyle = AorusOldInterface.isEnabled && (fieldStyle == .glass || fieldStyle == .inlineNavigation) ? .modern : fieldStyle"],
        "submodules/SearchBarNode/Sources/SearchBarPlaceholderNode.swift": ["let fieldStyle = AorusOldInterface.isEnabled && (fieldStyle == .glass || fieldStyle == .inlineNavigation) ? .modern : fieldStyle"],
        "submodules/AttachmentUI/Sources/AttachmentController.swift": ["self.style = AorusOldInterface.isEnabled ? .legacy : style"],
        "submodules/AttachmentUI/Sources/AttachmentPanel.swift": ["self.panelStyle = AorusOldInterface.isEnabled ? .legacy : style"],
        "submodules/MediaPickerUI/Sources/MediaPickerScreen.swift": ["self.style = AorusOldInterface.isEnabled ? .legacy : style"],
        "submodules/TelegramUI/Components/ButtonComponent/Sources/ButtonComponent.swift": ["self.style = AorusOldInterface.isEnabled ? .legacy : style"],
        "submodules/TelegramUI/Components/ListSectionComponent/Sources/ListSectionComponent.swift": ["self.style = AorusOldInterface.isEnabled && style == .glass ? .legacy : style"],
        "submodules/PresentationDataUtils/Sources/AlertTheme.swift": ["return textAlertController(alertContext: AlertControllerContext("],
        "submodules/TelegramUI/Components/ChatTitleView/Sources/ChatTitleView.swift": ["|| AorusOldInterface.isEnabled"],
        "submodules/TelegramUI/Components/ChatListHeaderComponent/Sources/ChatListNavigationBar.swift": [
            "private var aorusBackgroundView: BlurredBackgroundView?",
            "self.edgeEffectView.isHidden = !component.hasEdgeEffect || AorusOldInterface.isEnabled",
            "return AorusOldInterface.isEnabled ? 52.0 : 54.0",
            "headerContentY = component.statusBarHeight + (AorusOldInterface.isEnabled ? 5.0 : 10.0)",
        ],
        "submodules/TelegramUI/Components/ChatListHeaderComponent/Sources/ChatListHeaderComponent.swift": [
            "return aorusClassicView.update(component: component, availableSize: availableSize, transition: transition)",
            "public var aorusBackTitle: String?",
            "return aorusClassicView.storyPeerListView()",
        ],
        "submodules/TelegramUI/Components/ChatListHeaderComponent/Sources/AorusClassicChatListHeader.swift": [
            "final class AorusClassicChatListHeaderView: UIView",
            "NavigationBarTheme.generateBackArrowImage(color: theme.rootController.navigationBar.accentTextColor)",
            "font: isBold ? Font.bold(17.0) : Font.regular(17.0), textColor: color)",
        ],
        "submodules/TelegramUI/Components/ChatListHeaderComponent/BUILD": ['"//submodules/TelegramUI/Components/MoreHeaderButton",'],
        "submodules/TelegramUI/Components/HeaderPanelContainerComponent/Sources/HeaderPanelContainerComponent.swift": ["let sideInset: CGFloat = AorusOldInterface.isEnabled ? 0.0 : 16.0"],
        "submodules/TelegramUI/Components/ContextControllerImpl/Sources/ContextControllerActionsStackNode.swift": [
            "AorusOldInterface.isEnabled ? min(14.0, size.height * 0.5) : min(30.0, size.height * 0.5)",
            "let iconSideInset: CGFloat = AorusOldInterface.isEnabled ? 12.0 : 20.0",
            "private var aorusItemSeparators: [ASDisplayNode] = []",
            "return (minSize: CGSize(width: 0.0, height: 0.0), apply: { _, _ in",
            "self.contentContainer.updateClassicTheme(color: menuColor, enableBlur: false)",
        ],
        "submodules/TelegramUI/Components/LensTransition/Sources/LensTransitionContainer.swift": ["(AorusOldInterface.isEnabled ? AorusOldInterface.menuColor(dark: isDark) : nil).map {"],
        "submodules/TelegramUI/Components/LiquidLens/Sources/LiquidLensView.swift": ["if #available(iOS 26.0, *), !AorusOldInterface.isEnabled || aorusUsesNativeAppearance {"],
        "submodules/UndoUI/Sources/UndoOverlayControllerNode.swift": ["self.panelNode.cornerRadius = AorusOldInterface.isEnabled ? 14.0 : 25.0"],
        "submodules/SolidRoundedButtonNode/Sources/SolidRoundedButtonNode.swift": ["self.glass = glass && !AorusOldInterface.isEnabled"],
        "submodules/Display/Source/NavigationBar.swift": ["public var aorusClassicBackgroundColor: UIColor?", "public var aorusClassicEnableBlur: Bool = true"],
        "submodules/Display/Source/AorusClassicNavigationBar.swift": [
            "public final class AorusClassicNavigationBar: ASDisplayNode, NavigationBar",
            "if let classicTitle = AorusOldInterface.classicTitle(items[i].title) {",
        ],
        "submodules/TelegramUI/Components/Stories/StoryPeerListComponent/Sources/StoryPeerListComponent.swift": ["let collapsedItemOffsetY: CGFloat = AorusOldInterface.isEnabled ? -54.0 : -66.0"],
        "submodules/TelegramUI/Sources/AppDelegate.swift#classic": [
            "return AorusClassicNavigationBar(presentationData: presentationData)",
            "defaultNavigationBarTransitionRenderer = nil",
            "defaultNavigationExpansionRenderer = nil",
        ],
        "submodules/ChatListUI/Sources/ChatListController.swift": ["primaryContent.aorusBackTitle = item.title ?? self.presentationData.strings.Common_Back"],
        "submodules/TelegramUI/Sources/ChatInterfaceStateAccessoryPanels.swift": ["if !AorusOldInterface.isEnabled { //", "let panelNode = EditAccessoryPanelNode(context: context"],
        "submodules/Display/Source/ViewController.swift": ["defaultNavigationBarHeight = self._presentedInModal && layout.orientation == .portrait ? 56.0 : 44.0"],
        "submodules/ItemListUI/Sources/ItemListController.swift": ["self.aorusClassicNavigationHeight = true"],
        "submodules/ItemListUI/Sources/ItemListControllerNode.swift#backdrop": ["strongSelf.navigationBar.setBackdropAlpha(min(30.0, value) / 30.0, transition: transition)"],
        "submodules/CallListUI/Sources/CallListControllerNode.swift": ["strongSelf.navigationBar?.setBackdropAlpha(min(30.0, value) / 30.0, transition: transition)"],
        "submodules/BotPaymentsUI/Sources/BotCheckoutInfoControllerNode.swift": ["self.navigationBar?.setBackdropAlpha(min(30.0, value) / 30.0, transition: .immediate)"],
        "submodules/TelegramUI/Components/Chat/ChatAvatarNavigationNode/Sources/ChatAvatarNavigationNode.swift": ["AorusOldInterface.isEnabled ? CGSize(width: 37.0, height: 37.0) : CGSize(width: 44.0, height: 44.0)"],
        "submodules/TelegramUI/Sources/ChatController.swift": ["self.aorusClassicNavigationHeight = true"],
        "submodules/SearchUI/Sources/NavigationBarSearchContentNode.swift": ["let fieldHeight: CGFloat = AorusOldInterface.isEnabled ? 36.0 : 44.0"],
        "submodules/TelegramPresentationData/Sources/Resources/PresentationResourcesItemList.swift": ["glass && !AorusOldInterface.isEnabled ? 26.0 : 11.0"],
        "submodules/TabBarUI/Sources/TabBarContollerNode.swift": [
            "return self.aorusClassicUpdate(params: params, transition: transition)",
            "self.aorusClassicTabBar?.tabBarItems = items",
            "self.aorusClassicTabBar?.selectedIndex = index",
            "self.aorusSwipeAction = swipeAction",
            "self.contextAction(index, container, gesture)",
        ],
        "submodules/TelegramUI/Sources/ChatControllerNode.swift": [
            "self.inputPanelBackgroundNode.update(size: aorusPanelFrame.size, transition: transition)",
            "self.inputPanelBackgroundNode.addSubnode(self.aorusInputPanelSeparatorNode)",
            # The panel reaches the screen's edge under the system's keyboard, whose corners are
            # round, and ends where Telegram's own keyboard begins: the sticker keyboard lies beneath it.
            "            if inputNodeHeightAndOverflow == nil {\n                aorusPanelFrame.size.height = max(aorusPanelFrame.height, layout.size.height - aorusPanelFrame.minY)\n            }\n",
        ],
        "submodules/TelegramUI/Components/ChatEntityKeyboardInputNode/Sources/ChatEntityKeyboardInputNode.swift": [
            "self.clippingView.layer.cornerRadius = AorusOldInterface.isEnabled ? 0.0 : keyboardCornerRadius",
            "backgroundChromeView.isHidden = AorusOldInterface.isEnabled",
            "cornerRadius: AorusOldInterface.isEnabled ? 0.0 : keyboardCornerRadius, maskedCorners:",
        ],
        "submodules/TelegramUI/Components/Chat/ChatTextInputPanelNode/Sources/ChatTextInputPanelNode.swift": [
            "color: interfaceState.theme.chat.inputPanel.inputBackgroundColor)) : defaultGlassTintColor",
            "isVisible: !AorusOldInterface.isEnabled, transition:",
            "self.textInputBackgroundNode.layer.borderColor = interfaceState.theme.chat.inputPanel.inputStrokeColor.cgColor",
            "insets = UIEdgeInsets(top: 6.0, left: 8.0, bottom: 6.0, right: 42.0)",
            "return contentHeight + aorusToolbarOffset + (AorusOldInterface.isEnabled ? textFieldInsets.top + textFieldInsets.bottom : 0.0)",
            "let baseFontSize: CGFloat = AorusOldInterface.isEnabled ? self.presentationInterfaceState.map { chatTextInputBaseFontSize(for: $0.fontSize) } ?? 17.0 : 17.0",
            "if AorusOldInterface.isEnabled, case .regular = metrics.widthClass {",
        ],
        "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/AorusClassicPeerInfoNavigation.swift": ["final class AorusClassicPeerInfoNavigationButtonContainerNode: SparseNode"],
        "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift": [
            "self.addSubnode(self.aorusClassicBackgroundNode)",
            "self.aorusClassicBackgroundNode.updateColor(color: presentationData.theme.rootController.navigationBar.opaqueBackgroundColor.mixedWith(",
            "transition.updateAlpha(node: self.aorusClassicSeparatorNode, alpha: aorusSeparatorAlpha)",
            "transition.updateFrame(node: self.aorusClassicSeparatorNode, frame: aorusSeparatorFrame)",
            "transition.updateAlpha(node: self.aorusClassicEditingBackgroundNode, alpha: editingBackgroundAlpha)",
            "alpha: state.isEditing || AorusOldInterface.isEnabled ? 0.0 : 1.0)",
        ],
        "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift#buttons": [
            "let aorusClassicNavigationButtonContainer = AorusClassicPeerInfoNavigationButtonContainerNode()",
            "aorusClassicNavigationButtonContainer.updateContentsColor(backgroundContentColor: headerButtonBackgroundColor, contentsColor: navigationContentsAccentColor, canBeExpanded: navigationContentsCanBeExpanded, transition: navigationTransition)",
        ],
        "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreen.swift": [
            "AorusOldInterface.isEnabled ? (!self.isSettings && layout.presentedInFormSheet ? 56.0 : 44.0)",
            "self.aorusClassicNavigationHeight = true",
            "aorusClassicNavigationButtonContainer.update(size: aorusButtonsSize, presentationData: self.presentationData, leftButtons: leftNavigationButtons, rightButtons: rightNavigationButtons,",
            "guard let controller = self.controller, !AorusOldInterface.isEnabled else {",
            "self.navigationBar?.enableAutomaticBackButton = false",
        ],
        "submodules/TelegramUI/Components/GlassControls/Sources/GlassControlGroup.swift": ["case aorusPlain(UIColor)", "!component.background.aorusIsPlain, transition: transition)"],
        "submodules/GalleryUI/Sources/ChatItemGalleryFooterContentNode.swift": ["background: AorusOldInterface.isEnabled ? .aorusPlain(.white) : .panel"],
        "submodules/TelegramUI/Components/Chat/ChatChannelSubscriberInputPanelNode/Sources/ChatChannelSubscriberInputPanelNode.swift": [".aorusPlain(interfaceState.theme.chat.inputPanel.panelControlAccentColor) : (centerAction.isAccent"],
        "submodules/GalleryUI/Sources/GalleryFooterNode.swift": ["self.addSubnode(self.aorusClassicBackgroundNode)", "edgeEffectTransition.setFrame(view: self.aorusClassicBackgroundNode.view, frame: backgroundFrame)"],
        "submodules/GalleryUI/Sources/GalleryControllerNode.swift": ["if self.headerEdgeEffectView.superview == nil && !AorusOldInterface.isEnabled"],
        "submodules/GalleryUI/Sources/GalleryTitleView.swift": ["isVisible: !AorusOldInterface.isEnabled, transition: ComponentTransition(transition))", "aorusAuthorNames.joined(separator:"],
        "submodules/GalleryUI/Sources/GalleryController.swift": ["self.aorusClassicNavigationHeight = true"],
        "submodules/TelegramUI/Components/EntityKeyboard/Sources/EntityKeyboardBottomPanelComponent.swift": [
            "self.addSubview(self.aorusHighlightedIconBackgroundView)",
            "self.addSubview(iconView) // " + MARK,
            "self.contentView.tintColor = component.isHighlighted ? component.theme.chat.inputMediaPanel.panelHighlightedIconColor",
        ],
        "submodules/TelegramUI/Components/Chat/ChatTextInputActionButtonsNode/Sources/ChatTextInputActionButtonsNode.swift": [
            "innerSize.width = AorusOldInterface.isEnabled ? size.height : ",
            "self.micButtonBackgroundView.update(size: size, cornerRadius: size.height * 0.5, isDark:  interfaceState.theme.overallDarkAppearance, tintColor: defaultGlassTintColor, isInteractive: true, isVisible: !isRecording && !AorusOldInterface.isEnabled",
        ],
    }
    errors = []
    for name, markers in checks.items():
        # A second entry for the same file carries a "#" suffix.
        name = name.split("#", 1)[0]
        path = tg / name
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        for marker in markers:
            if marker not in text:
                errors.append(f"OldInterface: missing {marker!r} in {name}")
    # The reaction bar over a menu takes 12.0's legacy style; on 13.2 the case is restored and
    # draws without glass.
    reaction = tg / "submodules/ReactionSelectionNode/Sources/ReactionContextNode.swift"
    reaction_text = reaction.read_text(encoding="utf-8") if reaction.is_file() else ""
    if "let style: Style = AorusOldInterface.isEnabled ? .legacy : style" not in reaction_text:
        errors.append("OldInterface: the reaction bar does not take the legacy style")
    if "glassHasTail: Bool" in reaction_text and "            backgroundGlassParams = nil // " + MARK not in reaction_text:
        errors.append("OldInterface: the restored legacy reaction bar still draws glass")
    from aorus_classic_components import verify_classic_components
    from aorus_classic_values import verify_classic_values
    from aorus_classic_search import verify_classic_search
    from aorus_classic_spacing import verify_classic_spacing
    return errors + verify_classic_components(tg) + verify_classic_values(tg) + verify_classic_search(tg) + verify_classic_spacing(tg)
