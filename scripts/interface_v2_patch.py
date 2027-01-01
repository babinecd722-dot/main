"""Interface 2.0: native glass, centred header, frosted placeholders.

Everything here restyles code Telegram already ships rather than drawing a replacement.
The glass is Telegram's own `GlassBackgroundView`, which uses `UIGlassEffect` on the iOS 26
SDK and its `LegacyGlassView` below it. That matters for three
reasons: it is the actual system material rather than a blur with a white sheen painted on
top, it needs no SDK shims of ours, and it already answers to the fork's global glass
toggle. `TintColor(kind: .clear)` is the variant with no tint, no rim and no inner fill.

Anchors in this file were checked byte for byte against Telegram-iOS at the pinned commit.
A missing one raises, which fails the build in seconds instead of an hour into compilation.
"""

from pathlib import Path

INTERFACE_V2_KEY = "aorusgram_interface_v2"

_GLASS_IMPORT = "import GlassBackgroundComponent\n"


def _replace_once(text: str, old: str, new: str, label: str) -> str:
    if old not in text:
        raise RuntimeError(f"InterfaceV2: missing {label} anchor")
    return text.replace(old, new, 1)


def _replace_once_reindented(text: str, old: str, new: str, label: str) -> str:
    """`_replace_once` for code Telegram moved to another depth (out of a class into a function).

    `old` and `new` are written at the depth they had; when `old` is not found as written, it is
    looked for at any depth, and `new` is moved to the depth it was found at.
    """
    if old in text:
        return text.replace(old, new, 1)
    first = old.split("\n", 1)[0]
    written = len(first) - len(first.lstrip(" "))
    stripped_old = "\n".join(line[written:] if line.startswith(" " * written) else line for line in old.split("\n"))
    import re as _re
    for match in _re.finditer(r"^( *)" + _re.escape(stripped_old.split("\n", 1)[0]) + r"$", text, _re.M):
        indent = match.group(1)
        candidate = "\n".join((indent + line) if line else line for line in stripped_old.split("\n"))
        if candidate in text:
            moved = "\n".join((indent + line[written:]) if line.startswith(" " * written) else line for line in new.split("\n"))
            return text.replace(candidate, moved, 1)
    raise RuntimeError(f"InterfaceV2: missing {label} anchor")


def _replace_span(text: str, start: str, end: str, new: str, label: str) -> str:
    """Swap out everything from `start` through `end`, both ends included.

    For replacing a whole function whose middle is not worth transcribing: upstream's own text is
    still the anchor at both ends, so a rebase that touches either one fails here instead of
    quietly leaving the old body in place.
    """
    first = text.find(start)
    if first < 0:
        raise RuntimeError(f"InterfaceV2: missing {label} start anchor")
    last = text.find(end, first)
    if last < 0:
        raise RuntimeError(f"InterfaceV2: missing {label} end anchor")
    return text[:first] + new + text[last + len(end):]


def _read(path: Path, label: str) -> str:
    if not path.is_file():
        raise RuntimeError(f"InterfaceV2: {label} is missing")
    return path.read_text(encoding="utf-8")


def _add_build_deps(build: Path, deps: list, label: str) -> None:
    text = _read(build, f"{label} BUILD")
    missing = [dep for dep in deps if f'"{dep}"' not in text]
    if not missing:
        print(f"InterfaceV2: {label} dependencies already present")
        return
    anchor = "    deps = [\n"
    if anchor not in text:
        raise RuntimeError(f"InterfaceV2: {label} BUILD deps anchor is missing")
    insertion = "".join(f'        "{dep}",\n' for dep in missing)
    build.write_text(text.replace(anchor, anchor + insertion, 1), encoding="utf-8")
    print(f"InterfaceV2: added {label} dependencies")


_GLASS_THEME_SWIFT = '''

// MARK: - AorusGram Interface 2.0

// Ordinary lists keep Telegram's palette and its own opaque cards. Profile pages derive their
// contrast separately, because their backdrop follows the avatar, and only they carry the marker
// that has their blocks drawn as blur instead of as cards.
//
// The derived theme has to be cached. Both ItemListPresentationData and the item nodes compare
// themes by identity (===), so handing out a fresh instance per read would make every
// comparison report a change and every list relayout itself on every pass.

/// How a block on a profile page finds out it is a block.
///
/// Under Interface 2.0 a row on a profile paints no fill of its own: the material comes from one
/// `AorusBlurBlockView` laid behind the whole run of rows that share a section, because a card that
/// paints anything over that material flattens it back into the opaque panel it used to be. Rows
/// anywhere else -- Settings, every screen of Telegram's and of ours -- keep Telegram's own card
/// and never see the marker: only a theme derived for a profile page carries it.
///
/// Which leaves the problem of knowing where the runs are, and there is no answer to that in any one
/// place -- a block is however many consecutive rows happen to share a section id, and each of those
/// rows is drawn by one of dozens of item classes spread across the app. So the fill becomes a
/// marker instead of a colour. Every blocks-style row in Telegram fills its background node with
/// `itemBlocksBackgroundColor`, so handing them this colour makes the nodes wearing it exactly the
/// set of card rectangles, already laid out, already overlapping their neighbours by the hairline
/// that joins them. `ItemListControllerNode` reads them back and groups them.
///
/// It is a colour rather than a flag because a colour is what those hundreds of assignments already
/// pass around, and it is 1/255 of an alpha rather than `.clear` because `.clear` is a value plenty
/// of unrelated code also produces -- this one nothing else in the app can be mistaken for, and at
/// that alpha it is invisible on any background.
public enum AorusGlassPane {
    public static var isEnabled: Bool {
        return AorusInterfaceV2Run.isEnabled
    }

    /// The two forms the marker takes: the page's own ink, at an alpha nothing can see.
    ///
    /// The first version of this was magenta, on the grounds that no other colour in the app could
    /// be mistaken for it. The alpha is what makes it unmistakable, though -- nothing else in
    /// Telegram builds a colour at 1/255 -- and the hue is the part that survives when somebody
    /// derives a new colour from a card: `withAlphaComponent(0.6)` over a row that cannot be
    /// tapped, `mixedWith` under an avatar placeholder, `.rgb` into a mini app's palette. Eighty
    /// odd places in the app do exactly that, and every one of them was turning the marker into
    /// magenta paint -- which is what the pink rectangle over an administrator's rights was. Ink at
    /// the same invisible alpha is still unique, and it is neutral everywhere it is amplified.
    ///
    /// Two of them because the amplified form has to fall on the right side of the pane it lands
    /// on: a wash over dark glass is dark, and over pale glass it is pale. That also puts every
    /// derivation back where upstream aimed it, since upstream's own card is near-black on a dark
    /// theme and near-white on a light one -- amplifying black or white lands within a shade of the
    /// colour that code was written for.
    public static let blockMarker = UIColor(red: 0.0, green: 0.0, blue: 0.0, alpha: 1.0 / 255.0)
    public static let blockMarkerLight = UIColor(red: 1.0, green: 1.0, blue: 1.0, alpha: 1.0 / 255.0)

    /// Whether a colour is one of the two markers -- i.e. whether the node wearing it is a card.
    public static func isBlockMarker(_ color: UIColor) -> Bool {
        return color.isEqual(AorusGlassPane.blockMarker) || color.isEqual(AorusGlassPane.blockMarkerLight)
    }

    /// The wash a row gets when it has to read as unavailable.
    ///
    /// Upstream fills a disabled row with its own card colour at 40 to 60 percent, which on an
    /// opaque card is most of the way back to the page and reads as washed out. Under Interface 2.0
    /// the card is a marker, and `withAlphaComponent` replaces an alpha rather than scaling it: the
    /// same expression does not fade the marker, it makes it visible -- a slab of it at 60%, opaque
    /// enough to hide the material the row is sitting on. Which is the whole point of the row.
    ///
    /// So the wash is stated here instead: the page's own ink, deep enough to read as unavailable
    /// and shallow enough to leave the glass showing through.
    ///
    /// `ink` is the colour the row draws its text in, white on a dark pane and near-black on a pale
    /// one. Asking it rather than the theme is what lets one helper serve the settings lists and the
    /// profile, whose pane follows the avatar rather than the appearance.
    public static func rowWash(over color: UIColor, ink: UIColor, alpha: CGFloat) -> UIColor {
        guard AorusGlassPane.isBlockMarker(color) else {
            return color.withAlphaComponent(alpha)
        }
        return AorusGlassPane.isLight(ink) ? UIColor(white: 0.0, alpha: 0.25) : UIColor(white: 1.0, alpha: 0.5)
    }

    /// The radius the panes are drawn with, and the one the rows have to agree with when they clip
    /// their own content.
    public static let blockCornerRadius: CGFloat = 26.0

    /// The side inset a block needs when it has to read as a card on the page rather than a band
    /// across it. Upstream lays the editing header's name fields out edge to edge and rounds them
    /// only in landscape; a pane at `blockCornerRadius` needs room on both sides for the corner to
    /// be visible at all. Shared so the pane and the rows inside it cannot drift apart.
    public static let blockSideInset: CGFloat = 16.0

    // MARK: - Ink over the profile page

    /// Where the profile header publishes the colour it sampled off the avatar. Pinned against
    /// `AorusGlassProfileTint.pageKey`, which is the writing side.
    ///
    /// Read out of shared defaults rather than imported. The module that samples the avatar sits
    /// far above this one in the build graph -- it depends on ItemListUI, which depends on this --
    /// so an import in this direction closes a cycle and nothing links.
    public static let profilePageKey = "aorusgram_profile_page_background"

    /// Whether a colour is light enough that white text on it would be unreadable.
    ///
    /// Relative luminance rather than HSB brightness, because brightness is the largest of the
    /// three channels and calls pure blue as bright as pure white. The weights are the sRGB ones:
    /// the eye reads green as most of the light in a colour and blue as almost none of it.
    public static func isLight(_ color: UIColor) -> Bool {
        var red: CGFloat = 0.0
        var green: CGFloat = 0.0
        var blue: CGFloat = 0.0
        var alpha: CGFloat = 0.0
        guard color.getRed(&red, green: &green, blue: &blue, alpha: &alpha) else {
            return false
        }
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue > 0.55
    }

    /// The colour text and icons should be drawn in over `color`.
    ///
    /// Not quite black on the light side: a profile page is a photograph's own colour, and pure
    /// black over one reads as a hole punched in it where near-black reads as ink.
    public static func ink(over color: UIColor) -> UIColor {
        return AorusGlassPane.isLight(color) ? UIColor(white: 0.08, alpha: 1.0) : UIColor(white: 1.0, alpha: 1.0)
    }

    /// The page colour the profile is on right now, or nil before any avatar has been sampled.
    public static var profilePageColor: UIColor? {
        guard let value = UserDefaults.standard.object(forKey: AorusGlassPane.profilePageKey) as? Int else {
            return nil
        }
        return UIColor(
            red: CGFloat((value >> 16) & 0xff) / 255.0,
            green: CGFloat((value >> 8) & 0xff) / 255.0,
            blue: CGFloat(value & 0xff) / 255.0,
            alpha: 1.0
        )
    }

    /// A page so close to white that a pane of clear glass over it reads as a grey slab, with the
    /// switches on it white against grey, rather than as glass. On such a page a block is the
    /// page itself, white as the dark theme's block over black is black.
    public static func isWhitePage(_ color: UIColor?) -> Bool {
        guard let color else {
            return false
        }
        var red: CGFloat = 0.0, green: CGFloat = 0.0, blue: CGFloat = 0.0, alpha: CGFloat = 0.0
        guard color.getRed(&red, green: &green, blue: &blue, alpha: &alpha) else {
            return false
        }
        return alpha >= 0.99 && min(red, green, blue) >= 0.97
    }

    /// True when the profile page wants light ink. Defaults to true, which is what an unsampled
    /// page is: the theme background, and the page a photo settles on is dark far more often than
    /// not.
    public static var profilePageIsDark: Bool {
        guard let color = AorusGlassPane.profilePageColor else {
            return true
        }
        return !AorusGlassPane.isLight(color)
    }

    /// Ink for everything drawn over the profile page: the name, the status, the header buttons,
    /// the selected tab. One place, so all of them flip together the moment the page does.
    public static var profilePageInk: UIColor {
        return AorusGlassPane.profilePageIsDark ? UIColor(white: 1.0, alpha: 1.0) : UIColor(white: 0.08, alpha: 1.0)
    }

    public static func profilePageInk(_ alpha: CGFloat) -> UIColor {
        return AorusGlassPane.profilePageIsDark ? UIColor(white: 1.0, alpha: alpha) : UIColor(white: 0.0, alpha: alpha)
    }

    /// The fill a control gets when it needs to be a shade off the page rather than a panel on it:
    /// the page's own ink at the alpha a pane of glass would have refracted to anyway.
    public static var profilePageScrim: UIColor {
        return AorusGlassPane.profilePageIsDark ? UIColor(white: 1.0, alpha: 0.12) : UIColor(white: 0.0, alpha: 0.1)
    }
}

private final class AorusGlassThemeCache {
    static let shared = AorusGlassThemeCache()

    /// One source theme, the ink it was derived for, and the result -- all three held strongly.
    ///
    /// Retaining the source is not an optimisation. This cache used to remember themes by
    /// `ObjectIdentifier` alone, and an object identifier is an address: the allocator hands it out
    /// again as soon as the object that held it is freed. Themes are minted and dropped constantly --
    /// `withModalBlocksBackground()` returns a brand new one on every emission of a modal screen's
    /// state, which on the folder screen is every keystroke and every tap -- so a fresh, underived
    /// theme could arrive at the address of a derived one that had just been released, be recognised
    /// as already derived, and be handed straight back untouched. Every block on that screen then
    /// painted its own opaque fill, the pane finder found no markers, and the screen came out as
    /// flat rectangles with no glass behind them. Holding the objects is what makes an identity
    /// comparison mean what it says.
    private final class Entry {
        let source: PresentationTheme
        let dark: Bool
        let derived: PresentationTheme

        init(source: PresentationTheme, dark: Bool, derived: PresentationTheme) {
            self.source = source
            self.dark = dark
            self.derived = derived
        }
    }

    private let lock = NSLock()
    private var entries: [Entry] = []

    func derive(from theme: PresentationTheme, dark: Bool) -> PresentationTheme {
        // Deriving from an already derived theme would compound the alpha of every colour. Which of
        // the two a theme is, it carries with it: the marker fill below is written by this method
        // and by nothing else in the app, so the test is exact and needs no memory of what was
        // handed out before -- and cannot be fooled by an address that has changed hands.
        let expectedMarker = dark ? AorusGlassPane.blockMarker : AorusGlassPane.blockMarkerLight
        if theme.list.itemBlocksBackgroundColor.isEqual(expectedMarker),
           theme.list.itemAccentColor.isEqual(dark ? UIColor.white : UIColor.black) {
            return theme
        }

        self.lock.lock()
        defer { self.lock.unlock() }

        for entry in self.entries {
            if entry.dark == dark && entry.source === theme {
                return entry.derived
            }
        }

        // A profile's controls and extracted previews follow the page side too. A light
        // application theme over a dark photograph must not carry white preview fills.
        let palette: PresentationTheme
        if theme.overallDarkAppearance == dark {
            palette = theme
        } else {
            let native = makeDefaultPresentationTheme(reference: dark ? .night : .day, serviceBackgroundColor: nil)
            palette = customizePresentationTheme(native, editing: false, accentColor: theme.list.itemCheckColors.fillColor, outgoingAccentColor: nil, backgroundColors: [], bubbleColors: [], animateBubbleColors: false)
        }

        // Ink and pane, and both of them flip with the appearance. That flip is the whole of
        // light-theme support: black letters on a pale pane, where the dark theme has white
        // letters on a dark one. No border and no sheen in either -- those are the two things
        // that make a hand-drawn panel read as a fake next to the real material behind it.
        let ink: UIColor = dark ? UIColor(white: 1.0, alpha: 1.0) : UIColor(white: 0.0, alpha: 1.0)
        let hairline: UIColor = dark ? UIColor(white: 1.0, alpha: 0.12) : UIColor(white: 0.0, alpha: 0.1)
        func aorusInk(_ alpha: CGFloat) -> UIColor {
            return dark ? UIColor(white: 1.0, alpha: alpha) : UIColor(white: 0.0, alpha: alpha)
        }

        let list = palette.list.withUpdated(
            modalBlocksBackgroundColor: dark ? UIColor.black : UIColor.white,
            plainBackgroundColor: dark ? UIColor.black : UIColor.white,
            modalPlainBackgroundColor: dark ? UIColor.black : UIColor.white,
            itemPrimaryTextColor: ink,
            // Full ink, not a dimmed shade of it. Interface 2.0 is one page of ink over one page
            // of colour, and every grey in the middle read as a third colour that belonged to
            // neither -- the phone number under a name, a section title, the caption under a
            // switch. Only the two placeholder shades below stay dim, because a field with no
            // value in it and a row that cannot be tapped are states rather than text.
            itemSecondaryTextColor: ink,
            itemDisabledTextColor: aorusInk(0.35),
            itemAccentColor: ink,
            itemPlaceholderTextColor: aorusInk(0.4),
            // The row paints no fill. What it paints instead is the marker the pane finder looks
            // for, so that a whole run of rows can be backed by one sheet of real glass. Every row
            // in the section carries it, not just the two at the ends, which is what stops a block
            // from coming out striped the way the corner-image version did.
            itemBlocksBackgroundColor: dark ? AorusGlassPane.blockMarker : AorusGlassPane.blockMarkerLight,
            itemModalBlocksBackgroundColor: dark ? AorusGlassPane.blockMarker : AorusGlassPane.blockMarkerLight,
            // A rectangular pressed fill leaks outside the rounded glass pane. Native controls
            // already provide their own interaction feedback, so the list itself stays clear.
            itemHighlightedBackgroundColor: .clear,
            itemBlocksSeparatorColor: hairline,
            itemPlainSeparatorColor: hairline,
            disclosureArrowColor: aorusInk(0.35),
            sectionHeaderTextColor: ink,
            freeTextColor: ink,
            controlSecondaryColor: aorusInk(0.2)
        )
        // A profile can contain a chat-list row: the personal channel a user pins to their page is
        // a real ChatListItem, laid out by ChatListUI inside a peer-info section. It takes its
        // colours from here and not from theme.list, which is why its last post stayed grey while
        // everything around it turned white -- the one complaint this block was reported for.
        let chatList = palette.chatList.withUpdated(
            itemSeparatorColor: hairline,
            itemBackgroundColor: .clear,
            pinnedItemBackgroundColor: .clear,
            itemHighlightedBackgroundColor: .clear,
            pinnedItemHighlightedBackgroundColor: .clear,
            titleColor: ink,
            secretTitleColor: ink,
            dateTextColor: ink,
            authorNameColor: ink,
            messageTextColor: ink,
            messageHighlightedTextColor: ink,
            messageDraftTextColor: ink,
            checkmarkColor: ink,
            muteIconColor: aorusInk(0.5),
            sectionHeaderTextColor: ink
        )
        let derived = PresentationTheme(
            name: theme.name,
            index: theme.index,
            referenceTheme: dark ? .night : .day,
            overallDarkAppearance: dark,
            intro: palette.intro,
            passcode: palette.passcode,
            rootController: palette.rootController,
            list: list,
            chatList: chatList,
            chat: palette.chat,
            actionSheet: palette.actionSheet,
            contextMenu: palette.contextMenu,
            inAppNotification: palette.inAppNotification,
            chart: palette.chart,
            preview: theme.preview
        )
        derived.forceSync = theme.forceSync
        derived.starGift = theme.starGift

        // Four, which is a modal screen's theme and the plain theme of the screen behind it in each
        // of the two inks. Oldest out first: a screen that mints a theme per emission wants the one
        // it asked for last, and the run of dead ones it left behind is what has to be let go of.
        self.entries.append(Entry(source: theme, dark: dark, derived: derived))
        if self.entries.count > 4 {
            self.entries.removeFirst(self.entries.count - 4)
        }
        return derived
    }
}

public extension PresentationTheme {
    /// The theme an ordinary list is drawn in under Interface 2.0: the theme itself.
    ///
    /// Settings, Telegram's screens and ours are no longer on glass. Their blocks are Telegram's
    /// own opaque cards on Telegram's own page -- the grey one in the light theme, with white
    /// cards on it -- so the rows paint their fills, round their corners and highlight a press as
    /// upstream draws them, and no block is looked for behind them. Kept as the one name every
    /// such screen asks, so that a list's palette has a single place to change again.
    var aorusGlassListTheme: PresentationTheme {
        return self
    }

    /// The same, for the peer-info list. The pair is chosen by the page the list sits on rather
    /// than by the theme: that page is the colour sampled off the avatar, so a pale photo gets
    /// black letters on it and a dark one white, whichever theme the app is in.
    var aorusGlassProfileTheme: PresentationTheme {
        return self.aorusGlassTheme(dark: AorusGlassPane.profilePageIsDark)
    }

    /// The same derivation, for a page whose ink the caller already knows.
    ///
    /// `profilePageIsDark` above reads one slot shared by the whole app, and the last profile to
    /// lay out owns it. A pane belongs to one peer and outlives that ownership: opening a member
    /// from a group's member list publishes the member's page into the slot, the page notification
    /// wakes every pane in the stack -- the group's member list among them, still alive behind the
    /// profile that was just pushed -- and it rebuilt its rows in the member's ink. Nothing ever
    /// rebuilt them again, so the list came back with black names on a dark page. That was the
    /// report, and the slot is why: a pane that knows which peer it belongs to has no business
    /// asking a global what colour its own page is.
    func aorusGlassTheme(dark: Bool) -> PresentationTheme {
        guard AorusInterfaceV2Run.isEnabled else {
            return self
        }
        return AorusGlassThemeCache.shared.derive(from: self, dark: dark)
    }

    /// The same theme with the list page painted in `color`, for one screen at a time.
    ///
    /// "Подробнее" is an ItemList screen pushed out of a profile, and
    /// `ItemListControllerNode` paints its page from `list.blocksBackgroundColor` — one
    /// property shared by every ItemList screen in the app. Repainting it there would
    /// repaint Settings and every other list along with it. Handing this one screen a
    /// theme of its own changes that screen and nothing else, which is the whole point:
    /// opened from a profile it continues that profile's page instead of arriving as a
    /// flat near-black rectangle in the middle of a tinted one.
    ///
    /// The rows keep the ink, separators and block marker the caller already derived, so
    /// a screen that has been through `aorusGlassTheme` keeps its glass and its readable
    /// labels. The bar over the page takes the same ink: the title, the back button and the
    /// status bar are drawn on the page too, and from the app theme they would be white on
    /// a light page under a dark theme, or black on a dark one under a light theme.
    func aorusWithPageBackground(_ color: UIColor) -> PresentationTheme {
        let list = self.list.withUpdated(blocksBackgroundColor: color, modalBlocksBackgroundColor: color, plainBackgroundColor: color, modalPlainBackgroundColor: color)
        let lightPage = AorusGlassPane.isLight(color)
        let ink = self.list.itemPrimaryTextColor
        let rootController = self.rootController.withUpdated(
            statusBarStyle: lightPage ? PresentationThemeStatusBarStyle.black : PresentationThemeStatusBarStyle.white,
            navigationBar: self.rootController.navigationBar.withUpdated(buttonColor: ink, primaryTextColor: ink)
        )
        // The glass bar draws its buttons in the input panel's control colour.
        let chat = self.chat.withUpdated(inputPanel: self.chat.inputPanel.withUpdated(panelControlColor: ink))
        let derived = PresentationTheme(
            name: self.name,
            index: self.index,
            referenceTheme: lightPage ? .day : .night,
            // Glass panes, the bar's buttons and the system controls on this one screen
            // take the page's lightness, not the app's.
            overallDarkAppearance: !lightPage,
            intro: self.intro,
            passcode: self.passcode,
            rootController: rootController,
            list: list,
            chatList: self.chatList,
            chat: chat,
            actionSheet: self.actionSheet,
            contextMenu: self.contextMenu,
            inAppNotification: self.inAppNotification,
            chart: self.chart,
            preview: self.preview
        )
        derived.forceSync = self.forceSync
        derived.starGift = self.starGift
        return derived
    }

    /// A legible foreground for a badge, pill or icon disc filled with `fill`.
    ///
    /// Telegram fills these with the accent and draws on them in the check foreground, which its
    /// own themes compute from that accent. Two things in AorusGram move the accent on its own.
    /// Interface 2.0 makes `list.itemAccentColor` the page's ink, white letters on a dark pane and
    /// black on a pale one, so that accent-coloured *text* stays legible on glass; a plugin theme
    /// can set `list.accent` to white on a dark page. Either way the pill turns white while the
    /// letters on it stay white: the unread count beside an account in Settings, and the "Open"
    /// button of a mini app in search, read only as the shape they left in the pill.
    ///
    /// Answered from the fill rather than from a flag. A badge that carries a colour of its own --
    /// the red "!" on notifications, the blue pill on a new bot -- has legible white digits already
    /// and keeps them, and so does every pairing a stock theme makes; only a foreground that has
    /// stopped being readable on its fill is replaced, by black or white (`UIColor.aorusLegible`).
    func aorusBadgeForegroundColor(over fill: UIColor?) -> UIColor {
        return self.list.itemCheckColors.foregroundColor.aorusLegible(over: fill)
    }

    /// Contrast-safe capsule fill for an extracted profile row (username, phone, bio, address,
    /// personal channel) so long-pressing a row in the light theme never draws white-on-white.
    var aorusExtractedProfileRowColor: UIColor {
        guard AorusInterfaceV2Run.isEnabled else {
            return self.list.plainBackgroundColor.isEqual(UIColor.white) ? UIColor(rgb: 0xf2f2f7) : self.list.plainBackgroundColor
        }
        let lightInk = AorusGlassPane.isLight(self.list.itemPrimaryTextColor)
        if lightInk {
            if let page = AorusGlassPane.profilePageColor, !AorusGlassPane.isLight(page) {
                return page.withAlphaComponent(0.92)
            }
            return UIColor(white: 0.14, alpha: 0.92)
        } else {
            if let page = AorusGlassPane.profilePageColor, AorusGlassPane.isLight(page) {
                return page.mixedWith(UIColor.black, alpha: 0.06).withAlphaComponent(0.94)
            }
            return UIColor(rgb: 0xf2f2f7, alpha: 0.94)
        }
    }
}
'''


def _patch_glass_theme(tg: Path) -> None:
    path = tg / "submodules/TelegramPresentationData/Sources/PresentationTheme.swift"
    text = _read(path, "PresentationTheme.swift")
    if "aorusGlassListTheme" in text:
        print("InterfaceV2: glass theme already present")
        return
    if "public final class PresentationTheme: Equatable {" not in text:
        raise RuntimeError("InterfaceV2: PresentationTheme class declaration is missing")
    text = text.rstrip("\n") + "\n" + _GLASS_THEME_SWIFT
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: added the glass list theme")


def _patch_item_list_theme(tg: Path) -> None:
    """Route every settings list through the glass theme from the one place they share."""
    path = tg / "submodules/ItemListUI/Sources/ItemListItem.swift"
    text = _read(path, "ItemListItem.swift")
    if "aorusGlassListTheme" in text:
        print("InterfaceV2: settings lists already routed through the glass theme")
        return
    text = _replace_once(
        text,
        "        self.init(theme: presentationData.theme, fontSize: presentationData.listsFontSize,",
        "        // AorusGram: every ItemList screen in the app builds its rows from this one\n"
        "        // convenience init, which makes it the only place Interface 2.0 has to touch to\n"
        "        // restyle all of them.\n"
        "        self.init(theme: presentationData.theme.aorusGlassListTheme, fontSize: presentationData.listsFontSize,",
        "settings list theme",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: routed settings lists through the glass theme")


def _patch_profile_section_glass(tg: Path) -> None:
    """Put a blur block behind each section of a profile, and leave Settings' sections Telegram's.

    The stock section is an opaque rectangle in `itemBlocksBackgroundColor`. On a profile Interface
    2.0 keeps the rectangle's geometry -- it is what the rows are laid out against -- and swaps what
    fills it for an `AorusBlurBlockView`, sized and cornered from the same frame, with the rows in a
    theme derived for the page so that their labels are its ink.

    Settings is the same screen in another mode, and its sections are the reader's own list of
    options rather than a profile's blocks: they keep Telegram's card, its palette and its corners.
    The screen tells each section which it is as it makes it.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreenItemSectionContainerNode.swift"
    text = _read(path, "PeerInfoScreenItemSectionContainerNode.swift")
    if "aorusGlassBackgroundView" in text:
        print("InterfaceV2: profile sections already blurred")
        return
    if _GLASS_IMPORT not in text:
        # ComponentFlow alongside it: the `transition:` argument is a ComponentTransition, and
        # `.immediate` only resolves where that type is imported. Every other file this patch
        # touches already has it; this one does not.
        text = _replace_once(
            text,
            "import Display\n",
            "import Display\n" + _GLASS_IMPORT + "import ComponentFlow\n",
            "section glass import",
        )
    text = _replace_once(
        text,
        "    private let itemContainerNode: ASDisplayNode\n",
        "    private let itemContainerNode: ASDisplayNode\n"
        "    // AorusGram: created lazily, so a profile opened with Interface 2.0 off, and Settings,\n"
        "    // never pay for a visual effect view they will not show.\n"
        "    private var aorusGlassBackgroundView: AorusBlurBlockView?\n"
        "    // Set by the screen that makes this section: Settings' sections are not a profile's.\n"
        "    var aorusIsSettings = false\n",
        "section glass property",
    )
    text = _replace_once(
        text,
        "        self.backgroundNode.backgroundColor = presentationData.theme.list.itemBlocksBackgroundColor\n",
        "        // AorusGram: on a profile under Interface 2.0 the section is a blur block over the\n"
        "        // page, and its rows take a theme whose labels are the page's ink, so the whole block\n"
        "        // reads as one surface rather than as tinted text on a tinted card. Settings keeps\n"
        "        // Telegram's card.\n"
        "        let aorusGlass = AorusInterfaceV2Run.isEnabled && !self.aorusIsSettings\n"
        "        var presentationData = presentationData\n"
        "        if aorusGlass {\n"
        "            presentationData = presentationData.withUpdated(theme: presentationData.theme.aorusGlassProfileTheme)\n"
        "        }\n"
        "        self.backgroundNode.backgroundColor = aorusGlass ? .clear : presentationData.theme.list.itemBlocksBackgroundColor\n",
        "section glass colours",
    )
    # The personalization pass clears the card and inks the hairlines from the profile page;
    # Settings is not on that page.
    text = _replace_once(
        text,
        "        if let aorusColors = AorusGlassProfileTint.listSectionColors {\n",
        "        if aorusGlass, let aorusColors = AorusGlassProfileTint.listSectionColors {\n",
        "section page colours only on a profile",
    )
    text = _replace_once(
        text,
        "        transition.updateFrame(node: self.backgroundNode, frame: CGRect(origin: CGPoint(x: 0.0, y: contentWithBackgroundOffset), size: CGSize(width: width, height: max(0.0, contentWithBackgroundHeight - contentWithBackgroundOffset))))\n",
        "        let aorusBackgroundFrame = CGRect(origin: CGPoint(x: 0.0, y: contentWithBackgroundOffset), size: CGSize(width: width, height: max(0.0, contentWithBackgroundHeight - contentWithBackgroundOffset)))\n"
        "        transition.updateFrame(node: self.backgroundNode, frame: aorusBackgroundFrame)\n"
        "        if aorusGlass {\n"
        "            let glassView: AorusBlurBlockView\n"
        "            if let current = self.aorusGlassBackgroundView {\n"
        "                glassView = current\n"
        "            } else {\n"
        "                glassView = AorusBlurBlockView()\n"
        "                glassView.frame = aorusBackgroundFrame\n"
        "                self.aorusGlassBackgroundView = glassView\n"
        "                self.view.insertSubview(glassView, at: 0)\n"
        "            }\n"
        "            glassView.isHidden = aorusBackgroundFrame.height <= 0.0\n"
        "            transition.updateFrame(view: glassView, frame: aorusBackgroundFrame)\n"
        "            glassView.update(\n"
        "                size: aorusBackgroundFrame.size,\n"
        "                // 26, not 11: the rows in this section cut their corners at the radius\n"
        "                // Telegram uses for an iOS 26 block, and a block rounded any tighter shows\n"
        "                // its own square shoulders outside theirs.\n"
        "                cornerRadius: hasCorners ? 26.0 : 0.0,\n"
        "                // The page this block sits on, not the app's theme. A pale avatar puts a\n"
        "                // light page under a dark theme; the same signal the ink over this page is\n"
        "                // chosen from, so the block and its letters cannot disagree.\n"
        "                page: AorusBlurBlockView.Page(color: AorusGlassPane.profilePageColor, isDark: AorusGlassPane.profilePageIsDark),\n"
        "                transition: .immediate\n"
        "            )\n"
        "        } else if let glassView = self.aorusGlassBackgroundView {\n"
        "            self.aorusGlassBackgroundView = nil\n"
        "            glassView.removeFromSuperview()\n"
        "        }\n",
        "section glass frame",
    )
    path.write_text(text, encoding="utf-8")

    screen = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreen.swift"
    screen_text = _read(screen, "PeerInfoScreen.swift")
    for sections in ("regularSections", "editingSections"):
        old = (
            "                    sectionNode = PeerInfoScreenItemSectionContainerNode()\n"
            f"                    self.{sections}[sectionId] = sectionNode\n"
        )
        screen_text = _replace_once(
            screen_text,
            old,
            "                    sectionNode = PeerInfoScreenItemSectionContainerNode()\n"
            "                    sectionNode.aorusIsSettings = self.isSettings\n"
            f"                    self.{sections}[sectionId] = sectionNode\n",
            f"settings sections keep Telegram's card ({sections})",
        )
    screen.write_text(screen_text, encoding="utf-8")
    print("InterfaceV2: blur blocks behind a profile's sections; Settings keeps Telegram's")


_EDITING_FIELD_UPDATE_ANCHOR = (
    "    func update(width: CGFloat, leftInset: CGFloat, rightInset: CGFloat, isSettings: Bool, hasPrevious: Bool,"
    " hasNext: Bool, placeholder: String, isEnabled: Bool, presentationData: PresentationData,"
    " updateText: String?) -> CGFloat {\n"
)


def _inset_editing_field(path: Path, label: str) -> None:
    """Move one editing text field in by the block inset when Interface 2.0 is on.

    Every frame in these nodes -- the fill, the text, the top separator, the clear button, the
    corner mask -- is laid out from `leftInset` and `rightInset`, the horizontal safe area (and,
    from 13.1, a side strip), which are zero in portrait. That is why the field is a full-width
    rectangle there. Widening both at the top of `update` moves all of those together, which is
    the whole reason to do it here rather than at each frame: there is one number to keep in
    step with the pane behind them.
    """
    text = _read(path, path.name)
    # Migrate branded working copies too: Telegram 13.1 already supplies section insets.
    if "leftInset + AorusGlassPane.blockSideInset" in text or "rightInset + AorusGlassPane.blockSideInset" in text:
        text = text.replace("leftInset + AorusGlassPane.blockSideInset", "max(leftInset, AorusGlassPane.blockSideInset)")
        text = text.replace("rightInset + AorusGlassPane.blockSideInset", "max(rightInset, AorusGlassPane.blockSideInset)")
        path.write_text(text, encoding="utf-8")
    if "AorusGlassPane.blockSideInset" in text:
        print(f"InterfaceV2: editing {label} field already inset")
        return
    text = _replace_once(
        text,
        _EDITING_FIELD_UPDATE_ANCHOR,
        _EDITING_FIELD_UPDATE_ANCHOR
        + "        // AorusGram: Interface 2.0 draws this run of fields as a card on the profile\n"
        "        // page instead of a band across it. The pane of glass behind them is inset by\n"
        "        // AorusGlassPane.blockSideInset, retaining larger native section/safe-area insets.\n"
        "        // 13.1 already supplies section insets: never add the margin a second time.\n"
        "        let leftInset = AorusGlassPane.isEnabled ? max(leftInset, AorusGlassPane.blockSideInset) : leftInset\n"
        "        let rightInset = AorusGlassPane.isEnabled ? max(rightInset, AorusGlassPane.blockSideInset) : rightInset\n",
        f"editing {label} field inset",
    )
    path.write_text(text, encoding="utf-8")
    print(f"InterfaceV2: inset the editing {label} field")


def _patch_editing_fields_glass(tg: Path) -> None:
    """Put the name and description fields of a profile's editing header on a blur block.

    In edit mode the header keeps the profile page behind it, and the fields are the only block on
    that page still painted as an opaque card: their fill is `itemBlocksBackgroundColor` and their
    rounding is the page colour painted over their corners. So they end up a rectangle in
    list-background grey over the avatar's colour.

    The fix is the one every other block of a profile gets: hand the rows a derived theme, so the
    fill becomes the invisible marker colour and the labels become ink, and put a single
    `AorusBlurBlockView` behind the whole run of them. One block, not one per field -- the fields
    are rows of a block, and each of them carrying its own would show a seam at every separator.
    Settings edits the same fields over its own page, and there they keep Telegram's card, like
    the sections under them.
    """
    base = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources"
    _inset_editing_field(base / "PeerInfoHeaderSingleLineTextFieldNode.swift", "single line")
    _inset_editing_field(base / "PeerInfoHeaderMultiLineTextFieldNode.swift", "multi line")

    path = base / "PeerInfoHeaderEditingContentNode.swift"
    text = _read(path, "PeerInfoHeaderEditingContentNode.swift")
    # Migrate branded working copies too: Telegram 13.1 already supplies section insets.
    if "leftInset + AorusGlassPane.blockSideInset" in text or "rightInset + AorusGlassPane.blockSideInset" in text:
        text = text.replace("leftInset + AorusGlassPane.blockSideInset", "max(leftInset, AorusGlassPane.blockSideInset)")
        text = text.replace("rightInset + AorusGlassPane.blockSideInset", "max(rightInset, AorusGlassPane.blockSideInset)")
        path.write_text(text, encoding="utf-8")
    if "aorusFieldsGlassView" in text:
        print("InterfaceV2: editing header fields already glass")
        return
    if _GLASS_IMPORT not in text:
        # ComponentFlow with it: `transition:` on GlassBackgroundView.update is a ComponentTransition
        # and `.immediate` only resolves where that type is imported.
        text = _replace_once(
            text,
            "import Display\n",
            "import Display\n" + _GLASS_IMPORT + "import ComponentFlow\n",
            "editing header glass import",
        )
    text = _replace_once(
        text,
        "    var itemNodes: [PeerInfoHeaderTextFieldNodeKey: PeerInfoHeaderTextFieldNode] = [:]\n",
        "    var itemNodes: [PeerInfoHeaderTextFieldNodeKey: PeerInfoHeaderTextFieldNode] = [:]\n"
        "    // AorusGram: created lazily, so a profile edited with Interface 2.0 off, and Settings,\n"
        "    // never pay for a visual effect view they will not show.\n"
        "    private var aorusFieldsGlassView: AorusBlurBlockView?\n"
        "    // AorusGram: set by the header -- whether these fields stand on the profile's own page,\n"
        "    // the colour taken from the avatar. Your own profile is edited with Settings' fields\n"
        "    // (`isSettings` arrives true for it) but over that page, not over Settings'.\n"
        "    var aorusOnProfilePage = false\n",
        "editing header glass property",
    )
    text = _replace_once(
        text,
        "        let avatarSize: CGFloat = presentedInFormSheet ? 200.0 : 100.0\n",
        "        // AorusGram: the derived theme is what makes the rows readable on the page -- their\n"
        "        // fill becomes the marker colour the blur shows through, their text and cursor\n"
        "        // become ink, and their separators become a hairline of it. The Set Photo button\n"
        "        // above them takes its colour from the same accent, which is what puts it on the\n"
        "        // page rather than in the palette's blue. Settings keeps Telegram's card; your own\n"
        "        // profile, edited with the same fields, stands on its page and takes the block, or\n"
        "        // its dark card and the black wedges at its corners read as a black square there.\n"
        "        let aorusGlass = AorusGlassPane.isEnabled && (!isSettings || self.aorusOnProfilePage)\n"
        "        var presentationData = presentationData\n"
        "        if aorusGlass {\n"
        "            presentationData = presentationData.withUpdated(theme: presentationData.theme.aorusGlassProfileTheme)\n"
        "        }\n"
        "        let avatarSize: CGFloat = presentedInFormSheet ? 200.0 : 100.0\n",
        "editing header glass theme",
    )
    text = _replace_once(
        text,
        "        var hasPrevious = false\n",
        "        // Where the block starts: the loop below advances contentHeight field by field, so\n"
        "        // the pane spans from here to wherever it stops.\n"
        "        let aorusFieldsTop = contentHeight\n"
        "        var hasPrevious = false\n",
        "editing header glass top",
    )
    text = _replace_once(
        text,
        "        var removeKeys: [PeerInfoHeaderTextFieldNodeKey] = []\n",
        "        if aorusGlass && !fieldKeys.isEmpty {\n"
        "            // 13.1.1 insets each side on its own -- the fields follow the band of a Duo strip.\n"
        "            let aorusLeftInset = max(leftInset, AorusGlassPane.blockSideInset)\n"
        "            let aorusRightInset = max(rightInset, AorusGlassPane.blockSideInset)\n"
        "            let aorusGlassFrame = CGRect(\n"
        "                origin: CGPoint(x: aorusLeftInset, y: aorusFieldsTop),\n"
        "                size: CGSize(width: max(1.0, width - aorusLeftInset - aorusRightInset), height: max(0.0, contentHeight - aorusFieldsTop))\n"
        "            )\n"
        "            let glassView: AorusBlurBlockView\n"
        "            if let current = self.aorusFieldsGlassView {\n"
        "                glassView = current\n"
        "            } else {\n"
        "                glassView = AorusBlurBlockView()\n"
        "                glassView.frame = aorusGlassFrame\n"
        "                self.aorusFieldsGlassView = glassView\n"
        "                // At the back: the field nodes are already subviews by now, and a field\n"
        "                // created on a later pass is appended above this one anyway.\n"
        "                self.view.insertSubview(glassView, at: 0)\n"
        "            }\n"
        "            glassView.isHidden = aorusGlassFrame.height <= 0.0\n"
        "            transition.updateFrame(view: glassView, frame: aorusGlassFrame)\n"
        "            glassView.update(\n"
        "                size: aorusGlassFrame.size,\n"
        "                cornerRadius: AorusGlassPane.blockCornerRadius,\n"
        "                // The page this block sits on, not the app's theme: the same signal the ink\n"
        "                // over this page is chosen from, so the block and its letters cannot disagree.\n"
        "                page: AorusBlurBlockView.Page(color: AorusGlassPane.profilePageColor, isDark: AorusGlassPane.profilePageIsDark),\n"
        "                transition: .immediate\n"
        "            )\n"
        "        } else if let glassView = self.aorusFieldsGlassView {\n"
        "            self.aorusFieldsGlassView = nil\n"
        "            glassView.removeFromSuperview()\n"
        "        }\n"
        "        var removeKeys: [PeerInfoHeaderTextFieldNodeKey] = []\n",
        "editing header glass pane",
    )
    path.write_text(text, encoding="utf-8")
    header = base / "PeerInfoHeaderNode.swift"
    header_text = _read(header, "PeerInfoHeaderNode.swift")
    if "self.editingContentNode.aorusOnProfilePage" not in header_text:
        anchor = "        let editingContentHeight = self.editingContentNode.update(width: width, leftInset: sideInsets.sectionLeft, rightInset: sideInsets.sectionRight,"
        header_text = _replace_once(
            header_text,
            anchor,
            "        // AorusGram: the editing fields stand on the profile's page wherever the header\n"
            "        // draws one -- every profile but Settings', your own included.\n"
            "        self.editingContentNode.aorusOnProfilePage = AorusInterfaceV2Run.isEnabled && !isSettings && !isMediaOnly\n"
            + anchor,
            "editing fields on the profile page",
        )
        header.write_text(header_text, encoding="utf-8")
    print("InterfaceV2: a profile's editing header fields are on a blur block")


def _patch_badge_contrast(tg: Path) -> None:
    """Digits inside a badge, not the hole they leave in it.

    Every badge in the client is drawn as two independent things: a filled pill, whose colour the
    row picks, and a string on top of it, whose colour comes from `list.itemCheckColors.foreground`.
    Stock can keep those two apart because the fill is always the accent and the foreground always
    white. Interface 2.0 breaks that pairing -- the derived theme makes `itemAccentColor` the page's
    own ink so that accent-coloured *text* stays legible on glass -- and a pill filled with white ink
    then has white digits on it. That is the unread count beside an account in Settings: the number
    is there, drawn white on white, readable only as the shape it leaves in the pane.

    Fixed by asking the theme for a foreground that suits the fill, at each of the three rows that
    draw a badge from the list theme. `aorusBadgeForegroundColor(over:)` answers with the stock
    colour unless the fill has landed on the same side of the luminance split as that colour, so a
    red or blue pill is untouched and so is every one of these rows with Interface 2.0 off.
    """
    peer_item = tg / "submodules/ItemListPeerItem/Sources/ItemListPeerItem.swift"
    text = _read(peer_item, "ItemListPeerItem.swift")
    if "aorusBadgeForegroundColor" in text:
        print("InterfaceV2: badge contrast already applied")
        return
    # The fill is `itemAccentColor`, chosen a few hundred lines up where `badgeColor` is decided.
    text = _replace_once(
        text,
        "            case let .badge(text):\n"
        "                labelAttributedString = NSAttributedString(string: text, font: badgeFont, "
        "textColor: item.presentationData.theme.list.itemCheckColors.foregroundColor)\n",
        "            case let .badge(text):\n"
        "                // AorusGram: over the accent, which Interface 2.0 turns into the pane's ink.\n"
        "                labelAttributedString = NSAttributedString(string: text, font: badgeFont, "
        "textColor: item.presentationData.theme.aorusBadgeForegroundColor("
        "over: item.presentationData.theme.list.itemAccentColor))\n",
        "peer item badge foreground",
    )
    peer_item.write_text(text, encoding="utf-8")

    disclosure = tg / "submodules/ItemListUI/Sources/Items/ItemListDisclosureItem.swift"
    text = _read(disclosure, "ItemListDisclosureItem.swift")
    # `badgeColor` is the pill this same closure is about to generate, and nil when there is no pill.
    text = _replace_once(
        text,
        "            switch item.labelStyle {\n"
        "            case .badge:\n"
        "                labelBadgeColor = item.presentationData.theme.list.itemCheckColors.foregroundColor\n",
        "            switch item.labelStyle {\n"
        "            case .badge:\n"
        "                // AorusGram: over the pill this row is about to fill, whatever colour it took.\n"
        "                labelBadgeColor = item.presentationData.theme.aorusBadgeForegroundColor(over: badgeColor)\n",
        "disclosure item badge foreground",
    )
    disclosure.write_text(text, encoding="utf-8")

    info_item = tg / (
        "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/ListItems/"
        "PeerInfoScreenDisclosureItem.swift"
    )
    text = _read(info_item, "PeerInfoScreenDisclosureItem.swift")
    # Both arms carry their fill on the label itself; `.labelBadge` is left alone because its fill is
    # the check *fill* colour, which stock already pairs with this foreground.
    text = _replace_once(
        text,
        "        } else if case .badge = item.label {\n"
        "            labelColorValue = presentationData.theme.list.itemCheckColors.foregroundColor\n"
        "            labelFont = Font.regular(15.0)\n",
        "        } else if case .badge = item.label {\n"
        "            // AorusGram: over the fill the label carries.\n"
        "            labelColorValue = presentationData.theme.aorusBadgeForegroundColor(over: item.label.badgeColor)\n"
        "            labelFont = Font.regular(15.0)\n",
        "peer info badge foreground",
    )
    text = _replace_once(
        text,
        "        } else if case .titleBadge = item.label {\n"
        "            labelColorValue = presentationData.theme.list.itemCheckColors.foregroundColor\n"
        "            labelFont = Font.medium(11.0)\n",
        "        } else if case .titleBadge = item.label {\n"
        "            // AorusGram: same, for the pill that sits beside a title rather than after it.\n"
        "            labelColorValue = presentationData.theme.aorusBadgeForegroundColor(over: item.label.badgeColor)\n"
        "            labelFont = Font.medium(11.0)\n",
        "peer info title badge foreground",
    )
    info_item.write_text(text, encoding="utf-8")
    print("InterfaceV2: gave badges a foreground their fill can be read against")


# Rows whose glyph disc changes colour with the row's state: the glyph is generated only when the
# theme or the state changes, so each remembers the colour it was drawn in and redraws when the
# colour it needs has changed.
_GLYPH_COLOR_PROPERTY = "    private let iconNode: ASImageNode\n"


def _patch_accent_fill_contrast(tg: Path) -> None:
    """Letters and glyphs on a fill that is not the check fill, made to stand out from that fill.

    Telegram fills a few dozen pills, discs and buttons with the accent, or with the action
    sheet's accent, and draws on them in the check foreground -- correct in its own themes, which
    compute that foreground from the same accent. AorusGram can move the accent alone: Interface
    2.0 makes it the page's ink and a plugin theme can make it white on the dark side. The
    "Open" button of a mini app in search then read as an empty white pill, and so did every site
    below. Each now asks the theme for a foreground against the fill it actually draws on
    (`aorusBadgeForegroundColor(over:)`), which returns the stock colour unless that colour has
    stopped being readable there, so nothing changes in Telegram's own themes.
    """
    root = tg / "submodules"
    accent = "item.presentationData.theme.list.itemAccentColor"

    def edit(relative: str, pairs: list) -> None:
        path = root / relative
        text = _read(path, relative)
        for old, new, count, label in pairs:
            found = text.count(old)
            if found != count:
                raise RuntimeError(f"InterfaceV2: {label} anchor found {found} times, expected {count}")
            text = text.replace(old, new)
        path.write_text(text, encoding="utf-8")

    # The report: the "Open" button beside a mini app in search, over its accent pill.
    edit("ContactsPeerItem/Sources/ContactsPeerItem.swift", [(
        "font: Font.semibold(15.0), textColor: item.presentationData.theme.list.itemCheckColors.foregroundColor, paragraphAlignment: .center)",
        f"font: Font.semibold(15.0), textColor: item.presentationData.theme.aorusBadgeForegroundColor(over: {accent}), paragraphAlignment: .center)",
        1, "search open button",
    )])
    # Hashtag suggestions: the count badge and the "#" disc, both filled with the accent.
    edit("TelegramUI/Sources/HashtagChatInputPanelItem.swift", [
        (
            "font: badgeFont, textColor: item.presentationData.theme.list.itemCheckColors.foregroundColor)",
            f"font: badgeFont, textColor: item.presentationData.theme.aorusBadgeForegroundColor(over: {accent}))",
            1, "hashtag badge",
        ),
        (
            "strongSelf.iconLayer.layerTintColor = item.presentationData.theme.list.itemCheckColors.foregroundColor.cgColor",
            f"strongSelf.iconLayer.layerTintColor = item.presentationData.theme.aorusBadgeForegroundColor(over: {accent}).cgColor",
            1, "hashtag icon",
        ),
    ])
    # The play glyph of a voice message or a track in shared media, on its accent disc.
    edit("ListMessageItem/Sources/ListMessageFileItemNode.swift", [(
        "iconStatusForegroundColor = item.presentationData.theme.theme.list.itemCheckColors.foregroundColor",
        "iconStatusForegroundColor = item.presentationData.theme.theme.aorusBadgeForegroundColor(over: item.presentationData.theme.theme.list.itemAccentColor)",
        2, "shared media play glyph",
    )])
    edit("TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderActionButtonNode.swift", [(
        "font: Font.semibold(16.0), textColor: presentationData.theme.list.itemCheckColors.foregroundColor)",
        "font: Font.semibold(16.0), textColor: presentationData.theme.aorusBadgeForegroundColor(over: presentationData.theme.list.itemAccentColor))",
        1, "profile action button",
    )])
    # Link rows: a glyph on a disc whose colour follows the link's state.
    for relative, fill, old_condition, new_condition, glyphs, label in (
        (
            "InviteLinksUI/Sources/AdditionalLinkItem.swift", "iconColor",
            "                    if updatedIsActive || updatedTheme != nil {\n",
            "                    if updatedIsActive || updatedTheme != nil || strongSelf.aorusIconGlyphColor != aorusIconGlyphColor {\n",
            (("\"Chat/Context Menu/Unlink\"), color: item.presentationData.theme.list.itemCheckColors.foregroundColor)",
              "\"Chat/Context Menu/Unlink\"), color: aorusIconGlyphColor)"),),
            "username link",
        ),
        (
            "InviteLinksUI/Sources/ItemListInviteLinkItem.swift", "topIconColor",
            "                    if updatedTheme != nil || strongSelf.currentIsPaid != isPaid {\n",
            "                    if updatedTheme != nil || strongSelf.currentIsPaid != isPaid || strongSelf.aorusIconGlyphColor != aorusIconGlyphColor {\n",
            (("\"Item List/SubscriptionLink\"), color: item.presentationData.theme.list.itemCheckColors.foregroundColor)",
              "\"Item List/SubscriptionLink\"), color: aorusIconGlyphColor)"),
             ("\"Item List/InviteLink\"), color: item.presentationData.theme.list.itemCheckColors.foregroundColor)",
              "\"Item List/InviteLink\"), color: aorusIconGlyphColor)")),
            "invite link",
        ),
    ):
        pairs = [
            (_GLYPH_COLOR_PROPERTY, _GLYPH_COLOR_PROPERTY + "    private var aorusIconGlyphColor: UIColor?\n", 1, label + " glyph colour"),
            (
                "            return (layout, { [weak self] in\n",
                "            // AorusGram: the glyph against the disc it sits on.\n"
                f"            let aorusIconGlyphColor = item.presentationData.theme.aorusBadgeForegroundColor(over: {fill})\n"
                "            return (layout, { [weak self] in\n",
                1, label + " glyph colour value",
            ),
            (old_condition, new_condition + "                        strongSelf.aorusIconGlyphColor = aorusIconGlyphColor\n", 1, label + " glyph redraw"),
        ]
        pairs += [(old, new, 1, label + " glyph") for old, new in glyphs]
        edit(relative, pairs)
    edit("InviteLinksUI/Sources/ItemListFolderInviteLinkListItem.swift", [
        (_GLYPH_COLOR_PROPERTY, _GLYPH_COLOR_PROPERTY + "    private var aorusIconGlyphColor: UIColor?\n", 1, "folder link glyph colour"),
        (
            "            return (layout, { [weak self] in\n",
            "            // AorusGram: the glyph against the disc it sits on.\n"
            "            let aorusIconGlyphColor = item.presentationData.theme.aorusBadgeForegroundColor(over: iconColor)\n"
            "            return (layout, { [weak self] in\n",
            1, "folder link glyph colour value",
        ),
        (
            "                        strongSelf.iconNode.image = generateTintedImage(image: UIImage(bundleImageName: \"Chat/Context Menu/Link\"), color: item.presentationData.theme.list.itemCheckColors.foregroundColor)\n"
            "                    }\n",
            "                    }\n"
            "                    if updatedTheme != nil || strongSelf.aorusIconGlyphColor != aorusIconGlyphColor {\n"
            "                        strongSelf.aorusIconGlyphColor = aorusIconGlyphColor\n"
            "                        strongSelf.iconNode.image = generateTintedImage(image: UIImage(bundleImageName: \"Chat/Context Menu/Link\"), color: aorusIconGlyphColor)\n"
            "                    }\n",
            1, "folder link glyph",
        ),
    ])
    # The "Pay" button of a bot checkout, filled with the accent.
    edit("BotPaymentsUI/Sources/BotCheckoutControllerNode.swift", [(
        "foregroundColor: self.presentationData.theme.list.itemCheckColors.foregroundColor)",
        "foregroundColor: self.presentationData.theme.aorusBadgeForegroundColor(over: self.presentationData.theme.list.itemAccentColor))",
        1, "checkout pay button",
    )])
    # Premium's plan picker: the tick in the accent check, and the discount on its accent tag.
    edit("PremiumUI/Sources/PremiumIntroScreen.swift", [(
        "checkForegroundColor: environment.theme.list.itemCheckColors.foregroundColor,",
        "checkForegroundColor: environment.theme.aorusBadgeForegroundColor(over: environment.theme.list.itemAccentColor),",
        1, "premium plan tick",
    )])
    edit("PremiumUI/Sources/PremiumOptionComponent.swift", [(
        "                                textColor: .white\n",
        "                                textColor: UIColor.white.aorusLegible(over: component.accentColor)\n",
        1, "premium discount tag",
    )])
    # Audio and file blocks of a rich message: the glyph on the accent control.
    edit("TelegramUI/Components/RichTextAttachmentScreen/Sources/RichTextAttachmentScreen.swift", [(
        "controlForeground: theme.list.itemCheckColors.foregroundColor,",
        "controlForeground: theme.aorusBadgeForegroundColor(over: theme.list.itemAccentColor),",
        2, "rich text control glyph",
    )])
    # On the action sheet's accent, which a plugin colours on its own (`sheet.accent`).
    edit("TelegramUI/Components/AlertComponent/Sources/AlertComponent.swift", [
        (
            "foreground: environment.theme.list.itemCheckColors.foregroundColor,",
            "foreground: environment.theme.aorusBadgeForegroundColor(over: environment.theme.actionSheet.controlAccentColor),",
            1, "alert default action",
        ),
        (
            "secondary: environment.theme.list.itemCheckColors.foregroundColor.withMultipliedAlpha(0.85),",
            "secondary: environment.theme.aorusBadgeForegroundColor(over: environment.theme.actionSheet.controlAccentColor).withMultipliedAlpha(0.85),",
            1, "alert default action subtitle",
        ),
    ])
    edit("MediaPickerUI/Sources/MediaPickerScreen.swift", [(
        "background: .color(self.presentationData.theme.actionSheet.controlAccentColor), textColor: self.presentationData.theme.list.itemCheckColors.foregroundColor,",
        "background: .color(self.presentationData.theme.actionSheet.controlAccentColor), textColor: self.presentationData.theme.aorusBadgeForegroundColor(over: self.presentationData.theme.actionSheet.controlAccentColor),",
        1, "media picker send button",
    )])
    edit("TelegramUI/Sources/ChatControllerOpenAttachmentMenu.swift", [(
        "background: .color(presentationData.theme.actionSheet.controlAccentColor), textColor: presentationData.theme.list.itemCheckColors.foregroundColor,",
        "background: .color(presentationData.theme.actionSheet.controlAccentColor), textColor: presentationData.theme.aorusBadgeForegroundColor(over: presentationData.theme.actionSheet.controlAccentColor),",
        1, "attachment menu button",
    )])
    edit("TelegramUI/Components/Gifts/GiftViewScreen/Sources/GiftValueScreen.swift", [(
        "                        textColor: theme.list.itemCheckColors.foregroundColor,\n",
        "                        textColor: theme.aorusBadgeForegroundColor(over: theme.actionSheet.controlAccentColor),\n",
        1, "gift value title",
    )])
    edit("InviteLinksUI/Sources/InviteLinkInviteHeaderItem.swift", [(
        "\"Chat/Links/LargeLink\"), color: item.theme.list.itemCheckColors.foregroundColor)",
        "\"Chat/Links/LargeLink\"), color: item.theme.aorusBadgeForegroundColor(over: item.theme.actionSheet.controlAccentColor))",
        1, "invite header glyph",
    )])
    edit("SelectablePeerNode/Sources/SelectablePeerNode.swift", [(
        "weight: .bold), textColor: theme.list.itemCheckColors.foregroundColor)",
        "weight: .bold), textColor: theme.aorusBadgeForegroundColor(over: theme.actionSheet.controlAccentColor))",
        1, "share star price badge",
    )])
    edit("TelegramPresentationData/Sources/ComponentsThemes.swift", [
        (
            "accentColor: actionSheet.controlAccentColor, contrastColor: presentationTheme.list.itemCheckColors.foregroundColor,",
            "accentColor: actionSheet.controlAccentColor, contrastColor: presentationTheme.aorusBadgeForegroundColor(over: actionSheet.controlAccentColor),",
            1, "alert check theme",
        ),
        (
            "accentColor: actionSheet.controlAccentColor, contrastColor: presentationData.theme.list.itemCheckColors.foregroundColor,",
            "accentColor: actionSheet.controlAccentColor, contrastColor: presentationData.theme.aorusBadgeForegroundColor(over: actionSheet.controlAccentColor),",
            1, "alert check theme from data",
        ),
    ])
    # The spinner on the send button while a scheduled send is prepared, on the send fill.
    edit("ChatSendMessageActionUI/Sources/SendButton.swift", [(
        "                    color: presentationData.theme.list.itemCheckColors.foregroundColor,\n",
        "                    color: presentationData.theme.aorusBadgeForegroundColor(over: presentationData.theme.chat.inputPanel.actionControlFillColor),\n",
        1, "send button spinner",
    )])
    print("InterfaceV2: gave accent-filled buttons and glyphs a foreground their fill can be read against")


def _patch_corner_wedges(tg: Path) -> None:
    """Stop rounding a profile's block by painting the page colour over its corners.

    This is the single function every blocks-style row in the client rounds itself with, and the
    way it works is a lie that only holds while the card is opaque: the row is a square node
    filled with `itemBlocksBackgroundColor`, and an image of `blocksBackgroundColor` -- the *page*
    colour -- is laid over the two corners that need cutting. Over a blur block those two corners
    are opaque wedges of a colour that is no longer behind anything, which is the black corner in
    every screen that was reported.

    On a profile page the shape comes from the block instead: an `AorusBlurBlockView` with a corner
    radius, one per block, put there by `_patch_item_list_glass` and by the peer-info section
    container. So for a row whose card is the marker the mask has nothing left to do and returns
    nothing -- nil rather than a transparent image, because every caller assigns this straight to
    an `ASImageNode`, and a nil image is the cheaper way to say "draw nothing" to one of those.

    Every other row keeps the wedges, which on an opaque card are exactly right, at the radius its
    own screen asks for: Telegram's card, drawn as Telegram draws it.
    """
    path = tg / "submodules/TelegramPresentationData/Sources/Resources/PresentationResourcesItemList.swift"
    text = _read(path, "PresentationResourcesItemList.swift")
    if "aorusNoCornerWedges" in text:
        print("InterfaceV2: corner wedges already dropped")
        return
    text = _replace_once(
        text,
        "    public static func cornersImage(_ theme: PresentationTheme, top: Bool, bottom: Bool, glass: Bool = false) -> UIImage? {\n"
        "        if !top && !bottom {\n"
        "            return nil\n"
        "        }\n",
        "    public static func cornersImage(_ theme: PresentationTheme, top: Bool, bottom: Bool, glass: Bool = false) -> UIImage? {\n"
        "        // AorusGram: on a profile page the blur block behind the rows is their shape, so\n"
        "        // there is no corner left to paint over -- and a profile's rows are the only ones\n"
        "        // whose card is the marker. Checked before the early exit below rather than after,\n"
        "        // because both answers here are the same one.\n"
        "        let aorusNoCornerWedges = AorusGlassPane.isEnabled && AorusGlassPane.isBlockMarker(theme.list.itemBlocksBackgroundColor)\n"
        "        if aorusNoCornerWedges {\n"
        "            return nil\n"
        "        }\n"
        "        if !top && !bottom {\n"
        "            return nil\n"
        "        }\n",
        "corner wedge exit",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: dropped the corner wedges")


def _patch_header_centering(tg: Path) -> None:
    """Centre the name, the status and the username while the photo is expanded.

    Telegram left-aligns all three over an expanded photo and pushes the username to the
    opposite edge, because its expanded header is a caption over a picture. Interface 2.0
    wants the stacked, centred arrangement the collapsed header already uses, so the three
    origins are recomputed and nothing else about the state is touched -- the collapse
    fraction, the scale and the navigation-bar handoff all still come from the stock code.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    text = _read(path, "PeerInfoHeaderNode.swift")
    if "aorusCentredHeader" in text:
        print("InterfaceV2: header already centred")
        return
    text = _replace_once(
        text,
        "        var titleFrame: CGRect\n"
        "        var subtitleFrame: CGRect\n"
        "        let usernameFrame: CGRect\n",
        "        // AorusGram: Interface 2.0 stacks the name, the status and the username down the\n"
        "        // middle in both states instead of only the collapsed one.\n"
        "        let aorusCentredHeader = AorusInterfaceV2Run.isEnabled\n"
        "        var titleFrame: CGRect\n"
        "        var subtitleFrame: CGRect\n"
        "        let usernameFrame: CGRect\n",
        "centred header flag",
    )
    # The expanded name carries its badges as the collapsed one does -- a status, a premium star
    # or a check after it, a bot's verification before it -- and Telegram moves it right by the
    # width of the one before it, because its expanded name is pinned to the left margin and that
    # badge needs the room. Centred, that shift is the whole of the error: with a badge on each
    # side the run was symmetric already and still stood a badge's width right of the middle. What
    # is centred here is the run, badges included, as the collapsed state centres it -- at the
    # scale the expanded name is drawn at, because the badges are laid out in its own points.
    text = _replace_once(
        text,
        "        let expandedTitleScale: CGFloat = 0.8\n",
        "        let expandedTitleScale: CGFloat = 0.8\n"
        "        if aorusCentredHeader {\n"
        "            var aorusLeadingBadge: CGFloat = 0.0\n"
        "            if let verifiedIconSize = self.verifiedIconSize, let titleExpandedVerifiedIconSize = self.titleExpandedVerifiedIconSize, verifiedIconSize.width > 0.0 {\n"
        "                if case .verified = verifiedIcon {\n"
        "                    aorusLeadingBadge = 0.0\n"
        "                } else {\n"
        "                    aorusLeadingBadge = titleExpandedVerifiedIconSize.width + 4.0\n"
        "                }\n"
        "            }\n"
        "            let aorusTrailingBadges = nextExpandedIconX - titleExpandedSize.width\n"
        "            titleExpandedHorizontalOffset = floorToScreenPixels((aorusLeadingBadge - aorusTrailingBadges) * expandedTitleScale / 2.0)\n"
        "        }\n",
        "centred header badges",
    )
    # titleFrame is derived from minTitleFrame.midX, so centring that frame centres the title. 13.1
    # lays the header out in the band between the side strips (iPhone Duo); the collapsed state
    # centres with bandCenteredOrigin there, and the expanded one does the same here.
    text = _replace_once(
        text,
        "            var minTitleFrame = CGRect(origin: CGPoint(x: 16.0 + stripLeft, y: expandedAvatarHeight - bottomInset - 58.0 - UIScreenPixel + (subtitleSize.height.isZero ? 10.0 : 0.0)), size: minTitleSize)\n",
        "            let aorusMinTitleX: CGFloat = aorusCentredHeader ? (hasStrip ? bandCenteredOrigin(width: minTitleSize.width, margin: 16.0) : floorToScreenPixels((width - minTitleSize.width) / 2.0)) : 16.0 + stripLeft\n"
        "            var minTitleFrame = CGRect(origin: CGPoint(x: aorusMinTitleX, y: expandedAvatarHeight - bottomInset - 58.0 - UIScreenPixel + (subtitleSize.height.isZero ? 10.0 : 0.0)), size: minTitleSize)\n",
        "centred header title",
    )
    text = _replace_once(
        text,
        "            subtitleFrame = CGRect(origin: CGPoint(x: 16.0 + stripLeft - subtitleButtonHorizontalOffset * (1.0 - titleCollapseFraction), y: minTitleFrame.maxY + 2.0), size: subtitleSize)\n"
        "            subtitleFrame.origin.x += subtitleRatingInset\n"
        "            if let ratingView = self.subtitleRating?.view as? PeerInfoRatingComponent.View {\n"
        "                subtitleFrame.origin.x -= ratingView.visibleLeftInset\n"
        "            }\n"
        "            usernameFrame = CGRect(origin: CGPoint(x: width - usernameSize.width - 16.0 - stripRight, y: minTitleFrame.midY - usernameSize.height / 2.0), size: usernameSize)\n",
        "            // A badge sits beside the status and a rating badge before it, so what has to end up\n"
        "            // centred is the run, not the words -- measured as the collapsed state measures it.\n"
        "            var aorusCentredSubtitleWidth = subtitleRatingInset + subtitleSize.width\n"
        "            if let subtitleBadgeSize {\n"
        "                aorusCentredSubtitleWidth += subtitleBadgeSize.width + 7.0\n"
        "            }\n"
        "            let aorusSubtitleX: CGFloat = aorusCentredHeader\n"
        "                ? (hasStrip ? bandCenteredOrigin(width: aorusCentredSubtitleWidth, margin: 16.0) : floorToScreenPixels((width - aorusCentredSubtitleWidth) / 2.0))\n"
        "                : (16.0 + stripLeft - subtitleButtonHorizontalOffset * (1.0 - titleCollapseFraction))\n"
        "            subtitleFrame = CGRect(origin: CGPoint(x: aorusSubtitleX, y: minTitleFrame.maxY + 2.0), size: subtitleSize)\n"
        "            subtitleFrame.origin.x += subtitleRatingInset\n"
        "            if let ratingView = self.subtitleRating?.view as? PeerInfoRatingComponent.View {\n"
        "                subtitleFrame.origin.x -= ratingView.visibleLeftInset\n"
        "            }\n"
        "            if aorusCentredHeader {\n"
        "                // Under the status rather than opposite the name: at the edge it reads as a\n"
        "                // second, unrelated label once the name is no longer beside it.\n"
        "                usernameFrame = CGRect(origin: CGPoint(x: hasStrip ? bandCenteredOrigin(width: usernameSize.width, margin: 16.0) : floorToScreenPixels((width - usernameSize.width) / 2.0), y: subtitleFrame.maxY + 2.0), size: usernameSize)\n"
        "            } else {\n"
        "                usernameFrame = CGRect(origin: CGPoint(x: width - usernameSize.width - 16.0 - stripRight, y: minTitleFrame.midY - usernameSize.height / 2.0), size: usernameSize)\n"
        "            }\n",
        "centred header subtitle",
    )

    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: centred the profile header")


def _patch_multi_scale_centering(tg: Path) -> None:
    """Centre the header's text in its own box, which is what makes a long status sit straight.

    The title, the status and the username are each a MultiScaleTextNode: the same string laid
    out at two font sizes, one of which is shown at a time. Every size is positioned against the
    box measured from the *main* size, pinned to that box's left edge -- and the size on screen is
    not always the main one. The expanded profile header shows the 16pt status inside a box
    measured at 17pt, so it hangs left of centre by half the difference: nothing on "online",
    several points on a bot's "1 234 567 monthly users", which is the drift that reads as a
    status sliding off to the left for no reason.

    Centring rather than remeasuring, and only under Interface 2.0: the stock header anchors this
    box at the left margin, where pinning the text to its left edge is exactly right.
    """
    path = tg / "submodules/TelegramUI/Components/MultiScaleTextNode/Sources/MultiScaleTextNode.swift"
    text = _read(path, "MultiScaleTextNode.swift")
    if "aorusTextOriginX" in text:
        print("InterfaceV2: header text already centred in its box")
        return
    text = _replace_once(
        text,
        "                    let textFrame = CGRect(origin: CGPoint(x: mainBounds.minX, y: mainBounds.minY + floor((mainBounds.height - nodeLayout.size.height) / 2.0)), size: nodeLayout.size)\n",
        "                    // AorusGram: centred in the main state's box rather than pinned to its\n"
        "                    // left edge, because the state on screen is not the state the box was\n"
        "                    // measured from -- see this pass in scripts/interface_v2_patch.py.\n"
        "                    var aorusTextOriginX = mainBounds.minX\n"
        "                    if AorusInterfaceV2Run.isEnabled {\n"
        "                        aorusTextOriginX += floor((mainBounds.width - nodeLayout.size.width) / 2.0)\n"
        "                    }\n"
        "                    let textFrame = CGRect(origin: CGPoint(x: aorusTextOriginX, y: mainBounds.minY + floor((mainBounds.height - nodeLayout.size.height) / 2.0)), size: nodeLayout.size)\n",
        "multi-scale text centring",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: centred the header text in its box")


def _patch_subtitle_button_glass(tg: Path) -> None:
    """The chip under a forum profile's title: glass, and clear of the buttons.

    On a group that has topics the subtitle is a button -- the topic's name with a
    disclosure arrow -- and Telegram draws it as a flat rounded rectangle filled with the
    theme's `contentButtonBackgroundColor`. Under Interface 2.0 that leaves it as the one
    control on the header that is not glass, sitting directly above two action buttons
    that are.

    It also sits eleven points below the title, and that figure was chosen against stock
    geometry. Over glass buttons the chip's bottom edge crosses their top arcs and the
    overlap shows straight through them, which is what it does today.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    text = _read(path, "PeerInfoHeaderNode.swift")
    if "aorusSubtitleGlass" in text:
        print("InterfaceV2: subtitle chip already glass")
        return
    if _GLASS_IMPORT not in text:
        text = _replace_once(text, "import Display\n", "import Display\n" + _GLASS_IMPORT, "subtitle glass import")
    text = _replace_once(
        text,
        "    var subtitleArrowNode: ASImageNode?\n",
        "    var subtitleArrowNode: ASImageNode?\n"
        "    // AorusGram: what the topic chip is made of under Interface 2.0. Its INK is not\n"
        "    // set here: _patch_overlay_palette already routes both the text and the arrow\n"
        "    // through `aorusOverlayInk`, which is the header's own reading of the page and a\n"
        "    // better one than anything this patch could invent beside it. The arrow's last\n"
        "    // ink is remembered there rather than here for the same reason, and only the slot\n"
        "    // to keep it in is declared alongside the pane.\n"
        "    private var aorusSubtitleGlass: GlassBackgroundView?\n"
        "    private var aorusSubtitleArrowInk: UIColor?\n",
        "subtitle glass property",
    )
    text = _replace_once(
        text,
        "            transition.updateBackgroundColor(node: subtitleBackgroundNode, color: contentButtonBackgroundColor)\n",
        "            // The fill is the chip under Interface 1; under 2.0 the glass below is, and a\n"
        "            // colour behind it would be a slab showing through the material.\n"
        "            transition.updateBackgroundColor(node: subtitleBackgroundNode, color: AorusInterfaceV2Run.isEnabled ? UIColor.clear : contentButtonBackgroundColor)\n",
        "subtitle chip fill",
    )
    text = _replace_once(
        text,
        "            transition.updateCornerRadius(node: subtitleBackgroundNode, cornerRadius: subtitleBackgroundFrame.height * 0.5)\n",
        "            transition.updateCornerRadius(node: subtitleBackgroundNode, cornerRadius: subtitleBackgroundFrame.height * 0.5)\n"
        "            if AorusInterfaceV2Run.isEnabled {\n"
        "                let aorusGlass: GlassBackgroundView\n"
        "                if let current = self.aorusSubtitleGlass {\n"
        "                    aorusGlass = current\n"
        "                } else {\n"
        "                    aorusGlass = GlassBackgroundView(frame: CGRect())\n"
        "                    aorusGlass.isUserInteractionEnabled = false\n"
        "                    self.aorusSubtitleGlass = aorusGlass\n"
        "                }\n"
        "                // Inside the chip's own node rather than beside it. The chip is a subnode of\n"
        "                // the subtitle, which the header scales as it collapses; a sibling would have\n"
        "                // to be given that frame a second time and kept in step with it through the\n"
        "                // whole collapse. At index 0 it stays behind the arrow and the text.\n"
        "                if aorusGlass.superview !== subtitleBackgroundNode.view {\n"
        "                    subtitleBackgroundNode.view.insertSubview(aorusGlass, at: 0)\n"
        "                }\n"
        "                let aorusGlassFrame = CGRect(origin: CGPoint(), size: subtitleBackgroundFrame.size)\n"
        "                transition.updateFrame(view: aorusGlass, frame: aorusGlassFrame)\n"
        "                aorusGlass.update(\n"
        "                    size: aorusGlassFrame.size,\n"
        "                    cornerRadius: aorusGlassFrame.height * 0.5,\n"
        "                    // The page, not the theme -- the same signal the ink above is chosen from.\n"
        "                    isDark: AorusGlassPane.profilePageIsDark,\n"
        "                    tintColor: GlassBackgroundView.TintColor(kind: .clear),\n"
        "                    isInteractive: false,\n"
        "                    isVisible: true,\n"
        "                    transition: .immediate\n"
        "                )\n"
        "            }\n",
        "subtitle chip glass",
    )
    text = _replace_once(
        text,
        "        if subtitleIsButton {\n"
        "            subtitleFrame.origin.y += 11.0 * (1.0 - titleCollapseFraction)\n",
        "        if subtitleIsButton {\n"
        "            // AorusGram: six points up. Eleven is stock, and stock draws the buttons below\n"
        "            // as one blurred strip that the chip's bottom edge merely touches; under\n"
        "            // Interface 2.0 each button is its own pane and the overlap reads through them.\n"
        "            // Six is what clears their top arcs while leaving the chip clear of the title,\n"
        "            // which is only nine points above it to begin with.\n"
        "            subtitleFrame.origin.y += (AorusInterfaceV2Run.isEnabled ? 5.0 : 11.0) * (1.0 - titleCollapseFraction)\n",
        "subtitle chip offset",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: made the topic chip glass and lifted it clear of the buttons")


def _patch_glass_action_buttons(tg: Path) -> None:
    """Give each action button its own pane of glass, and drop the shared blur behind them.

    Telegram draws one blurred strip behind the whole row and masks it to the union of the
    button shapes. That is the blur Interface 2.0 is meant to replace: a mask cannot be handed
    to a system glass effect, and a strip of glass behind four circles is not four circles of
    glass. So each button gets its own, and the strip is faded out.
    """
    button = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderButtonNode.swift"
    text = _read(button, "PeerInfoHeaderButtonNode.swift")
    if "aorusGlassBackground" in text:
        print("InterfaceV2: action buttons already glass")
    else:
        if _GLASS_IMPORT not in text:
            text = _replace_once(text, "import Display\n", "import Display\n" + _GLASS_IMPORT, "button glass import")
        text = _replace_once(
            text,
            "    let backgroundContainerView: UIView\n    let backgroundView: UIView\n",
            "    let backgroundContainerView: UIView\n"
            "    let backgroundView: UIView\n"
            "    // AorusGram: nil unless Interface 2.0 is on, in which case this is what the button\n"
            "    // is actually made of and backgroundView is left as the row mask's white shape.\n"
            "    private let aorusGlassBackground: GlassBackgroundView?\n",
            "button glass property",
        )
        text = _replace_once(
            text,
            "        self.backgroundView.backgroundColor = .white\n"
            "        self.backgroundContainerView.addSubview(self.backgroundView)\n",
            "        self.backgroundView.backgroundColor = .white\n"
            "        self.backgroundContainerView.addSubview(self.backgroundView)\n"
            "\n"
            "        if AorusInterfaceV2Run.isEnabled {\n"
            "            let glassBackground = GlassBackgroundView(frame: CGRect())\n"
            "            // It takes the touches: the button's content goes inside it below, as it is in\n"
            "            // Telegram's own glass buttons, and the glass stretches under a press only when\n"
            "            // the press lands in it.\n"
            "            glassBackground.isUserInteractionEnabled = true\n"
            "            self.aorusGlassBackground = glassBackground\n"
            "        } else {\n"
            "            self.aorusGlassBackground = nil\n"
            "        }\n",
            "button glass creation",
        )
        text = _replace_once(
            text,
            "        transition.updateFrame(view: self.backgroundView, frame: backgroundFrame)\n",
            "        transition.updateFrame(view: self.backgroundView, frame: backgroundFrame)\n"
            "        if let glassBackground = self.aorusGlassBackground {\n"
            "            // Attached here rather than in init: this runs inside the header's layout\n"
            "            // pass, and reaching for a node's view off the main thread is a trap in\n"
            "            // AsyncDisplayKit. Index 0 keeps it below the icon and the context-menu\n"
            "            // reference node, both of which stay exactly where they were.\n"
            "            if glassBackground.superview == nil {\n"
            "                self.view.insertSubview(glassBackground, at: 0)\n"
            "            }\n"
            "            // The icon, the label and the context-menu source inside the glass, as a\n"
            "            // Telegram glass button's content is: the press reaches the glass, which\n"
            "            // stretches toward the finger and springs back with the content in it, and\n"
            "            // the button's own tap and long press still get the touches through it.\n"
            "            if self.containerNode.view.superview !== glassBackground.contentView {\n"
            "                glassBackground.contentView.addSubview(self.containerNode.view)\n"
            "            }\n"
            "            transition.updateFrame(view: glassBackground, frame: backgroundFrame)\n"
            "            glassBackground.update(\n"
            "                size: backgroundFrame.size,\n"
            "                cornerRadius: aorusIsRound ? backgroundFrame.height * 0.5 : min(16.0, backgroundFrame.height * 0.5),\n"
            "                // The page this block sits on, not the app's theme. A pale avatar puts a\n"
            "                // light page under a dark theme, and dark material over a light page is a\n"
            "                // grey slab a shade off the page rather than glass -- which is what a\n"
            "                // profile with a white photograph was photographed as. The same signal\n"
            "                // the ink over this page is chosen from, so the two cannot disagree.\n"
            "                isDark: AorusGlassPane.profilePageIsDark,\n"
            "                tintColor: GlassBackgroundView.TintColor(kind: .clear),\n"
            "                // Liquid glass, as Telegram's buttons are: held and dragged, it stretches.\n"
            "                isInteractive: true,\n"
            "                isVisible: true,\n"
            "                transition: .immediate\n"
            "            )\n"
            "        }\n",
            "button glass frame",
        )
        text = _replace_once(
            text,
            "    func update(size: CGSize, text: String, icon: PeerInfoHeaderButtonIcon, isActive: Bool, presentationData: PresentationData, backgroundColor: UIColor, foregroundColor: UIColor, fraction: CGFloat, transition: ContainedViewLayoutTransition) {\n",
            "    func update(size: CGSize, text: String, icon: PeerInfoHeaderButtonIcon, isActive: Bool, presentationData: PresentationData, backgroundColor: UIColor, foregroundColor: UIColor, fraction: CGFloat, transition: ContainedViewLayoutTransition) {\n"
            "        // AorusGram: the page's own ink in every profile under Interface 2.0. The colour\n"
            "        // the header hands down is the theme's accent whenever the photo is not expanded --\n"
            "        // which is every profile that has no photo at all -- and an accent-coloured glyph on\n"
            "        // glass is the one thing these buttons must never be. Ink rather than a flat white,\n"
            "        // because the pane is over the page sampled off the photo and a pale photo makes that\n"
            "        // page pale; the glyph is drawn as a white template and tinted from here, so this one\n"
            "        // value carries the icon, the label and the caption together.\n"
            "        var foregroundColor = foregroundColor\n"
            "        if AorusInterfaceV2Run.isEnabled {\n"
            "            foregroundColor = AorusGlassPane.profilePageInk\n"
            "        }\n",
            "button white foreground",
        )
        text = _replace_once(
            text,
            "        transition.updateFrame(node: self.containerNode, frame: CGRect(origin: CGPoint(), size: size))\n",
            "        // AorusGram: inside the glass under Interface 2.0, whose top edge moves down as the\n"
            "        // header collapses; the content keeps the place it has in the button.\n"
            "        let aorusContainerY: CGFloat = self.aorusGlassBackground != nil ? -(size.height * (1.0 - fraction)) : 0.0\n"
            "        transition.updateFrame(node: self.containerNode, frame: CGRect(origin: CGPoint(x: 0.0, y: aorusContainerY), size: size))\n",
            "button content inside the glass",
        )
        text = _replace_once(
            text,
            "        self.highligthedChanged = { [weak self] highlighted in\n"
            "            if let strongSelf = self {\n"
            "                if highlighted {\n",
            "        self.highligthedChanged = { [weak self] highlighted in\n"
            "            // AorusGram: liquid glass answers a press itself; dimming the whole button to\n"
            "            // 0.4 under it is what made these read as something other than Telegram's.\n"
            "            if let strongSelf = self, strongSelf.aorusGlassBackground == nil {\n"
            "                if highlighted {\n",
            "button glass press",
        )
        # The long press. Telegram arms its context gesture on More, Mute and Voice Chat, and
        # 0.32 s into a hold it opens the menu and cancels every other gesture in the window --
        # the glass's own among them, so a held More button was "pressed" exactly when it
        # should have started to stretch. More opens the very same menu on a tap, so on glass
        # it has no long press at all and behaves as the buttons around it do: it stretches
        # while held and opens on release. Mute and Voice Chat keep theirs (a menu a tap does
        # not always give), but a finger that moves is stretching the glass rather than
        # waiting for a menu, and the first movement a pan recognises calls the press off.
        text = _replace_once(
            text,
            "            self.containerNode.isGestureEnabled = isGestureEnabled\n",
            "            if self.aorusGlassBackground != nil && icon == .more {\n"
            "                isGestureEnabled = false\n"
            "            }\n"
            "            self.containerNode.isGestureEnabled = isGestureEnabled\n",
            "button glass long press",
        )
        text = _replace_once(
            text,
            "            if self.containerNode.view.superview !== glassBackground.contentView {\n"
            "                glassBackground.contentView.addSubview(self.containerNode.view)\n"
            "            }\n",
            "            if self.containerNode.view.superview !== glassBackground.contentView {\n"
            "                glassBackground.contentView.addSubview(self.containerNode.view)\n"
            "            }\n"
            "            if self.aorusDragGuard == nil {\n"
            "                let dragGuard = UIPanGestureRecognizer(target: self, action: #selector(self.aorusGlassDragged(_:)))\n"
            "                // Watches without taking anything: the tap still fires on release, the\n"
            "                // glass still follows the finger, the page still scrolls.\n"
            "                dragGuard.cancelsTouchesInView = false\n"
            "                dragGuard.delaysTouchesEnded = false\n"
            "                dragGuard.delegate = AorusGlassDragGuardDelegate.shared\n"
            "                self.containerNode.view.addGestureRecognizer(dragGuard)\n"
            "                self.aorusDragGuard = dragGuard\n"
            "            }\n",
            "button glass drag guard",
        )
        text = _replace_once(
            text,
            "    private let aorusGlassBackground: GlassBackgroundView?\n",
            "    private let aorusGlassBackground: GlassBackgroundView?\n"
            "    // Calls the long press off once the finger moves; see aorusGlassDragged.\n"
            "    private var aorusDragGuard: UIPanGestureRecognizer?\n",
            "button glass drag guard property",
        )
        text = _replace_once(
            text,
            "    @objc private func buttonPressed() {\n",
            "    // AorusGram: a press that has started to travel is a stretch of the glass, not a\n"
            "    // long press, so the context menu it would open 0.32 s in is called off. Only before\n"
            "    // the menu opens: once it is open, its own gesture cancelled this one with the rest.\n"
            "    @objc private func aorusGlassDragged(_ recognizer: UIPanGestureRecognizer) {\n"
            "        if recognizer.state == .began, self.containerNode.isGestureEnabled {\n"
            "            self.containerNode.cancelGesture()\n"
            "        }\n"
            "    }\n"
            "\n"
            "    @objc private func buttonPressed() {\n",
            "button glass drag handler",
        )
        text = text.rstrip("\n") + (
            "\n\n"
            "// AorusGram: lets the drag guard on a glass header button see a pan alongside every\n"
            "// other recogniser -- the page's scroll, the glass's own, the button's tracking.\n"
            "private final class AorusGlassDragGuardDelegate: NSObject, UIGestureRecognizerDelegate {\n"
            "    static let shared = AorusGlassDragGuardDelegate()\n"
            "\n"
            "    func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer, shouldRecognizeSimultaneouslyWith otherGestureRecognizer: UIGestureRecognizer) -> Bool {\n"
            "        return true\n"
            "    }\n"
            "}\n"
        )
        button.write_text(text, encoding="utf-8")
        print("InterfaceV2: made the action buttons glass")

    header = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    head = _read(header, "PeerInfoHeaderNode.swift")
    if "aorusHidesButtonsBlur" in head:
        print("InterfaceV2: shared button blur already hidden")
        return
    head = _replace_once(
        head,
        "        if isReduceTransparencyEnabled() {\n"
        "            self.buttonsBackgroundNode.alpha = 0.1\n"
        "        }\n",
        "        if isReduceTransparencyEnabled() {\n"
        "            self.buttonsBackgroundNode.alpha = 0.1\n"
        "        }\n"
        "        // AorusGram: each button carries its own glass under Interface 2.0, so the strip\n"
        "        // behind the row would only add a second, differently blurred layer. Hidden after\n"
        "        // the reduce-transparency branch rather than before it, or that branch would put\n"
        "        // a tenth of it back.\n"
        "        let aorusHidesButtonsBlur = AorusInterfaceV2Run.isEnabled\n"
        "        if aorusHidesButtonsBlur {\n"
        "            self.buttonsBackgroundNode.alpha = 0.0\n"
        "        }\n",
        "shared button blur",
    )
    header.write_text(head, encoding="utf-8")
    print("InterfaceV2: hid the shared button blur")


def _patch_avatar_tint_publish(tg: Path) -> None:
    """Publish the colour of the photo on screen from the layout pass that already has it.

    "The photo on screen" and not "the peer's photo": a peer with three avatars is paged
    through inside the header, and each of the three gets the page its own colour. The layout
    pass publishes, and the pan that changes the page republishes -- see the second patch here,
    on the screen's own currentIndexUpdated handler.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    text = _read(path, "PeerInfoHeaderNode.swift")
    if "publishAvatarTint" in text:
        print("InterfaceV2: avatar tint already published")
    else:
        text = _replace_once(
            text,
            "        self.avatarListNode.update(size: CGSize(), avatarSize: avatarSize, isExpanded: self.isAvatarExpanded, peer: peer, isForum: isForum, threadId: self.forumTopicThreadId, threadInfo: threadData?.info, theme: presentationData.theme, transition: transition)\n",
            "        self.avatarListNode.update(size: CGSize(), avatarSize: avatarSize, isExpanded: self.isAvatarExpanded, peer: peer, isForum: isForum, threadId: self.forumTopicThreadId, threadInfo: threadData?.info, theme: presentationData.theme, transition: transition)\n"
            "        // AorusGram: read the colour off the photo that was just laid out, so the page\n"
            "        // under the whole screen can be that colour. The strip this header adds below the\n"
            "        // square picture is taken from the size that was just used to lay the list out,\n"
            "        // rather than written down as the 98 a phone in portrait works out to: the same\n"
            "        // min() PeerInfoAvatarListItemNode squares the photo with, so the two cannot\n"
            "        // disagree on a shape where the container is wider than it is tall.\n"
            "        if aorusCentredHeader {\n"
            "            self.aorusMirroredTail = expandedAvatarListSize.height - min(expandedAvatarListSize.width, expandedAvatarListSize.height)\n"
            "            self.aorusPictureSide = min(expandedAvatarListSize.width, expandedAvatarListSize.height)\n"
            "            self.aorusPublishAvatarTint(peer: peer)\n"
            "        }\n"
            "        // AorusGram: every photo sent for once the photos are shown, and each read into its\n"
            "        // page as it arrives. See aorusPrepareAvatarPages.\n"
            "        self.aorusPrepareAvatarPages(peer: peer)\n",
            "avatar tint publish",
        )
        text = _replace_once(
            text,
            "    func updateAvatarIsHidden(entry: AvatarGalleryEntry?) {\n",
            "    // AorusGram: hand the page under the profile the colour of the photo that is on\n"
            "    // screen right now. Sampling the rendered view rather than the peer's palette is\n"
            "    // the point -- the page has to match the photo, and a photo has no palette entry --\n"
            "    // and sampling *this* photo rather than the peer's first one is what makes paging\n"
            "    // through three avatars repaint the page three times.\n"
            "    //\n"
            "    // Which photo that is comes from currentEntry rather than the list container's own\n"
            "    // index, which is internal to its module; the entries are Equatable, so the index is\n"
            "    // simply where the current one sits among them.\n"
            "    //\n"
            "    // How far this header reaches below the square picture -- the strip it fills by\n"
            "    // mirroring it, and the one figure that says which row of the photo the bottom edge of\n"
            "    // the header shows. Kept from the layout pass rather than worked out here: it is built\n"
            "    // from that pass's own width and container height, and the swipe between avatars\n"
            "    // publishes from a callback that has neither. Ninety-eight is what a phone in portrait\n"
            "    // computes, so a first publish that somehow preceded a layout would still be right.\n"
            "    var aorusMirroredTail: CGFloat = 98.0\n"
            "    // How wide the square picture is, from the same layout pass as the tail: the page of a\n"
            "    // photo read from its file is read off a square this wide, as the node draws it.\n"
            "    var aorusPictureSide: CGFloat = 0.0\n"
            "    // The photos already sent for, so a layout pass that finds the same set does nothing.\n"
            "    private var aorusPreparedAvatarIds: [AvatarGalleryEntryId] = []\n"
            "    private let aorusAvatarPreparation = MetaDisposable()\n"
            "\n"
            "    // AorusGram: every photo of this peer sent for as soon as the photos are shown, rather\n"
            "    // than only the two either side of the one on the screen, and -- under Interface 2.0 --\n"
            "    // each read into its page from the photo itself the moment its file is complete.\n"
            "    //\n"
            "    // The pager builds nodes, and so fetches, two photos either way of the current one; a\n"
            "    // reader swiping on quickly outran that and landed on a photo still arriving over its\n"
            "    // blurred placeholder, which then changed all at once. And the page under the profile\n"
            "    // was read off the photo on the screen, so it could only change after the swipe had\n"
            "    // landed: a new photo over the previous photo's page, then the page jumping to it. With\n"
            "    // every photo here and every page known ahead of time, the page follows the drag.\n"
            "    //\n"
            "    // Sixteen at most: more than the pager shows dots for, and a bound on what one visit to\n"
            "    // a profile asks the network for. Dropped when the header goes, with the profile.\n"
            "    func aorusPrepareAvatarPages(peer: EnginePeer?) {\n"
            "        guard let peer, self.isAvatarExpanded else {\n"
            "            return\n"
            "        }\n"
            "        let entries = self.avatarListNode.listContainerNode.galleryEntries\n"
            "        let ids = entries.map { $0.id }\n"
            "        guard !ids.isEmpty, ids != self.aorusPreparedAvatarIds else {\n"
            "            return\n"
            "        }\n"
            "        self.aorusPreparedAvatarIds = ids\n"
            "        let mediaBox = self.context.account.postbox.mediaBox\n"
            "        let peerId = peer.id.id._internalGetInt64Value()\n"
            "        let side = self.aorusPictureSide\n"
            "        let tail = self.aorusMirroredTail\n"
            "        let count = entries.count\n"
            "        let requestLayout: () -> Void = { [weak self] in\n"
            "            self?.requestUpdateLayout?(false)\n"
            "        }\n"
            "        let preparation = DisposableSet()\n"
            "        for (index, entry) in entries.prefix(16).enumerated() {\n"
            "            let representations = entry.representations\n"
            "            guard let largest = largestImageRepresentation(representations.map { $0.representation }),\n"
            "                  let largestIndex = representations.firstIndex(where: { $0.representation == largest }) else {\n"
            "                continue\n"
            "            }\n"
            "            // The same request the pager's own node makes for the same photo, so the two are\n"
            "            // one download and the node finds the photo already on disk.\n"
            "            preparation.add(fetchedMediaResource(mediaBox: mediaBox, userLocation: .other, userContentType: .avatar, reference: representations[largestIndex].reference).start())\n"
            "            preparation.add((mediaBox.resourceData(largest.resource)\n"
            "            |> filter { $0.complete }\n"
            "            |> take(1)\n"
            "            |> deliverOnMainQueue).start(next: { data in\n"
            "                // Under Interface 2.0 only: the side is the picture's, and it is only laid\n"
            "                // out as the page's photo there. Elsewhere this was only ever the download.\n"
            "                guard side > 0.0 else {\n"
            "                    return\n"
            "                }\n"
            "                AorusGlassProfileTint.prepareAvatarPage(for: peerId, photo: index, photoCount: count, path: data.path, side: side, mirroredTail: tail, onUpdate: requestLayout)\n"
            "            }))\n"
            "        }\n"
            "        self.aorusAvatarPreparation.set(preparation)\n"
            "    }\n"
            "\n"
            "    // AorusGram: the pager has been dragged `fraction` of a page from photo `index` -- to the\n"
            "    // left brings the next photo in, to the right the previous one -- and the page follows.\n"
            "    func aorusFollowAvatarPage(index: Int, fraction: CGFloat) {\n"
            "        guard let peer = self.avatarListNode.listContainerNode.peer else {\n"
            "            return\n"
            "        }\n"
            "        let count = self.avatarListNode.listContainerNode.galleryEntries.count\n"
            "        let target = fraction < 0.0 ? index + 1 : index - 1\n"
            "        let photo: Int? = fraction != 0.0 && target >= 0 && target < count ? target : nil\n"
            "        AorusGlassProfileTint.followPage(for: peer.id.id._internalGetInt64Value(), from: index, photo: photo, photoCount: count, progress: fraction, fallbackView: photo.flatMap { self.avatarListNode.listContainerNode.aorusAvatarPageView(at: $0) }, mirroredTail: self.aorusMirroredTail)\n"
            "    }\n"
            "\n"
            "    // AorusGram: the drag let go, from photo `from` onto photo `to`. The page settles with the\n"
            "    // pager onto the photo it lands on, read now off that photo if no page of it is known.\n"
            "    func aorusReleaseAvatarPage(from: Int, to: Int) {\n"
            "        guard let peer = self.avatarListNode.listContainerNode.peer else {\n"
            "            return\n"
            "        }\n"
            "        let count = self.avatarListNode.listContainerNode.galleryEntries.count\n"
            "        AorusGlassProfileTint.releasePage(for: peer.id.id._internalGetInt64Value(), from: from, to: to, photoCount: count, landingView: self.avatarListNode.listContainerNode.aorusAvatarPageView(at: to), mirroredTail: self.aorusMirroredTail)\n"
            "    }\n"
            "\n"
            "    func aorusPublishAvatarTint(peer: EnginePeer?) {\n"
            "        guard let peer, AorusInterfaceV2Run.isEnabled else {\n"
            "            return\n"
            "        }\n"
            "        let listContainerNode = self.avatarListNode.listContainerNode\n"
            "        var photo = 0\n"
            "        // The collapsed avatar is always the first of the peer's photos, so it is the\n"
            "        // right thing to sample until the gallery has pages of its own. It is only good\n"
            "        // for the colour though: it is a centre crop behind a circular mask, so the\n"
            "        // stretched backdrop has to wait for the full-width photo.\n"
            "        var sampledView: UIView? = self.avatarListNode.avatarContainerNode.avatarNode.view\n"
            "        var isFullPhoto = false\n"
            "        if let currentEntry = listContainerNode.currentEntry,\n"
            "           let currentIndex = listContainerNode.galleryEntries.firstIndex(of: currentEntry) {\n"
            "            photo = currentIndex\n"
            "            if let itemNode = listContainerNode.currentItemNode {\n"
            "                sampledView = itemNode.imageNode.view\n"
            "                isFullPhoto = true\n"
            "            } else if currentIndex != 0 {\n"
            "                // The page exists but its node has not been built yet. Nothing to sample:\n"
            "                // the round avatar below it is a different photo, and sampling that would\n"
            "                // paint the page the colour of the one the reader just swiped away from.\n"
            "                // The next layout pass, which the pan is about to cause, finds the node.\n"
            "                sampledView = nil\n"
            "            }\n"
            "        }\n"
            "        // The page a profile opens on. On a first visit nothing has been read off this\n"
            "        // peer's photo, and the full-width photo the reading needs comes with the gallery's\n"
            "        // list of photos, from the network: the profile pushed in on the theme's page and\n"
            "        // took the photo's a second later. The peer's photo is on the disk already, the copy\n"
            "        // its chat draws, so the first page is read from that file in this pass, and the\n"
            "        // profile's first frame has the page and the photo together.\n"
            "        let aorusPeerIdValue = peer.id.id._internalGetInt64Value()\n"
            "        if !isFullPhoto, AorusGlassProfileTint.pageBackgroundColor(for: aorusPeerIdValue) == nil {\n"
            "            let mediaBox = self.context.account.postbox.mediaBox\n"
            "            for representation in [peer.smallProfileImage, peer.largeProfileImage] {\n"
            "                guard let representation, let path = mediaBox.completedResourcePath(representation.resource) else {\n"
            "                    continue\n"
            "                }\n"
            "                if AorusGlassProfileTint.prepareOpeningPage(for: aorusPeerIdValue, path: path, side: self.aorusPictureSide, mirroredTail: self.aorusMirroredTail, onUpdate: { [weak self] in\n"
            "                    self?.requestUpdateLayout?(false)\n"
            "                }) {\n"
            "                    break\n"
            "                }\n"
            "            }\n"
            "        }\n"
            "        // The page under the profile is Telegram's own bottom blur block carried the rest\n"
            "        // of the way down. One number places that block on the photo: the strip this header\n"
            "        // adds below the square picture and fills by mirroring it, which is what decides\n"
            "        // the row the header's own bottom edge shows. The block's height is not a second\n"
            "        // number -- every gradient it is drawn with is at its extreme along that bottom\n"
            "        // edge whatever the block's height, so the height cannot reach the page's colour.\n"
            "        AorusGlassProfileTint.publishAvatarTint(\n"
            "            for: peer.id.id._internalGetInt64Value(),\n"
            "            photo: photo,\n"
            "            photoCount: listContainerNode.galleryEntries.count,\n"
            "            view: sampledView,\n"
            "            mirroredTail: self.aorusMirroredTail,\n"
            "            isFullPhoto: isFullPhoto,\n"
            "            onUpdate: { [weak self] in\n"
            "                self?.requestUpdateLayout?(false)\n"
            "            }\n"
            "        )\n"
            "        // A peer with no photograph gives the sampler nothing to read, so it publishes\n"
            "        // nothing and the page stays at its unsampled default -- the black under a\n"
            "        // Premium profile background on someone who never set an avatar.\n"
            "        //\n"
            "        // But there is something to read. The header is not empty: it is the background\n"
            "        // that peer chose, drawn by `PeerInfoCoverComponent` -- its colours, its pattern,\n"
            "        // its gradient. So the cover is sampled exactly as a photo would be, by the same\n"
            "        // sampler reading the same bottom band, and the page continues the colour the\n"
            "        // header ends in for the same reason it does under a photo. No colour is chosen\n"
            "        // here and none is looked up: what the page gets is what the header shows.\n"
            "        //\n"
            "        // The tail is zero because there is no mirrored strip to account for -- that\n"
            "        // strip exists to extend a square photo, and the cover is drawn to the header's\n"
            "        // own bottom edge already.\n"
            "        // Narrow on purpose, to exactly the case this is for: a peer with no\n"
            "        // photograph who does have a profile background. `smallProfileImage` answers\n"
            "        // the first question immediately, where `galleryEntries` is empty for a\n"
            "        // moment while a real photo loads; both are required so that moment cannot\n"
            "        // repaint anything. `effectiveProfileColor` answers the second -- without one\n"
            "        // the cover draws nothing of its own, and such a profile keeps the page it\n"
            "        // has always had.\n"
            "        // A header that is a profile background rather than a photograph.\n"
            "        //\n"
            "        // Not sampled, deliberately. Sampling exists because a photograph has no\n"
            "        // palette entry -- its colour can only be learnt by rendering it. A profile\n"
            "        // background has one: the cover is handed two colours and draws its gradient\n"
            "        // between them, so the colour its bottom edge ends on is known outright.\n"
            "        // Reading it back off the screen only added ways to fail, and each was hit in\n"
            "        // turn: a component view with no size, a cover filled with `.clear`, a band\n"
            "        // clamped to a third of a point, a banner faded out mid-scroll.\n"
            "        //\n"
            "        // Which colour it is comes from the same branch that chooses the cover\'s\n"
            "        // subject a few hundred lines up, so the two cannot disagree. A star-gift\n"
            "        // status makes the cover a `.status`, drawn as a radial gradient from the\n"
            "        // avatar outwards between the gift\'s inner and outer colours -- the bottom\n"
            "        // edge is the far end of it, which is the outer one. Anything else is a\n"
            "        // `.peer`, drawn as an axial gradient with `startPoint` at the bottom and the\n"
            "        // profile palette\'s main colour first, so the bottom edge is that main colour.\n"
            "        if listContainerNode.galleryEntries.isEmpty, peer.smallProfileImage == nil {\n"
            "            var aorusBottomEdgeColor: UIColor?\n"
            "            if let status = peer.emojiStatus, case let .starGift(_, _, _, _, _, _, outerColor, _, _) = status.content {\n"
            "                aorusBottomEdgeColor = UIColor(rgb: UInt32(bitPattern: outerColor))\n"
            "            } else if let profileColor = peer.profileColor, let presentationData = self.presentationData {\n"
            "                aorusBottomEdgeColor = self.context.peerNameColors.getProfile(profileColor, dark: presentationData.theme.overallDarkAppearance).main\n"
            "            }\n"
            "            if let aorusBottomEdgeColor {\n"
            "                AorusGlassProfileTint.publishCoverColor(\n"
            "                    aorusBottomEdgeColor,\n"
            "                    for: peer.id.id._internalGetInt64Value(),\n"
            "                    onUpdate: { [weak self] in\n"
            "                        self?.requestUpdateLayout?(false)\n"
            "                    }\n"
            "                )\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "\n"
            "    func updateAvatarIsHidden(entry: AvatarGalleryEntry?) {\n",
            "avatar tint method",
        )
        # And the structural half of it. Everything above predicts what the bottom line of
        # Telegram's blur block comes out as, from its own recipe; this makes the two sides of the
        # join the same pixels instead of two computations of the same pixels, so that whatever is
        # left of the model's error is a gradient over the block's height and not a step at one line.
        text = _replace_once(
            text,
            "        self.avatarListNode.listContainerNode.bottomShadowNode.update(size: bottomShadowFrame.size, transition: transition)\n",
            "        self.avatarListNode.listContainerNode.bottomShadowNode.update(size: bottomShadowFrame.size, transition: transition)\n"
            "        // AorusGram: and lay the page's own row over the bottom of that block, faded up\n"
            "        // from nothing, so the block's last line and the page's first cannot disagree.\n"
            "        // Here rather than in the publish because this is the pass that knows how tall the\n"
            "        // block is. See AorusProfileHeaderFadeView.\n"
            "        self.aorusUpdateHeaderFade(peer: peer, size: bottomShadowFrame.size, transition: transition)\n",
            "header fade layout",
        )
        text = _replace_once(
            text,
            "    func aorusPublishAvatarTint(peer: EnginePeer?) {\n",
            "    // AorusGram: the page's own row, laid over the bottom of Telegram's blur block and\n"
            "    // faded in, so that the join has no two sides to disagree.\n"
            "    //\n"
            "    // The block cannot be photographed -- its blur is a private CAFilter behind a\n"
            "    // UIVisualEffectView, and layer.render(in:) over a live backdrop filter copies the\n"
            "    // gradient and none of the blur -- so the page is a model of its recipe, and a model is\n"
            "    // never exact. Rather than chase the last few levels of it, this puts the page's own row\n"
            "    // over the bottom of the block and fades it up from nothing across the block's height:\n"
            "    // what the page is painted with then *is* what the block's last line shows, by\n"
            "    // construction. Whatever error the model has left costs a gradient a hundred and eighty\n"
            "    // points tall instead of a step at one line, and only one of those two can be seen.\n"
            "    var aorusHeaderFadeView: AorusProfileHeaderFadeView?\n"
            "    private var aorusTopEdgeFadeView: AorusProfileTopEdgeFadeView?\n"
            "    private var aorusBannerMask: CAGradientLayer?\n"
            "\n"
            "    private func aorusBlendBanner(size: CGSize, enabled: Bool) {\n"
            "        let layer = self.backgroundBannerView.layer\n"
            "        guard enabled, size.height > 0 else {\n"
            "            if let mask = self.aorusBannerMask, layer.mask === mask { layer.mask = nil }\n"
            "            return\n"
            "        }\n"
            "        let mask: CAGradientLayer\n"
            "        if let existing = self.aorusBannerMask {\n"
            "            mask = existing\n"
            "        } else {\n"
            "            mask = CAGradientLayer()\n"
            "            mask.colors = [CGFloat(1), 0.94, 0.72, 0.36, 0.1, 0].map { UIColor(white: 1, alpha: $0).cgColor }\n"
            "            self.aorusBannerMask = mask\n"
            "        }\n"
            "        if mask.bounds.size != size {\n"
            "            CATransaction.begin()\n"
            "            CATransaction.setDisableActions(true)\n"
            "            mask.frame = CGRect(origin: .zero, size: size)\n"
            "            mask.startPoint = CGPoint(x: 0.5, y: max(0, 1 - 72 / size.height))\n"
            "            mask.endPoint = CGPoint(x: 0.5, y: 1 - min(0.5, 4 / size.height))\n"
            "            CATransaction.commit()\n"
            "        }\n"
            "        if layer.mask !== mask { layer.mask = mask }\n"
            "    }\n"
            "\n"
            "    func aorusUpdateHeaderFade(peer: EnginePeer?, size: CGSize, transition: ContainedViewLayoutTransition) {\n"
            "        guard let peer, AorusInterfaceV2Run.isEnabled else {\n"
            "            // Interface 2.0 off, or no peer yet: the block goes back to being Telegram's own.\n"
            "            self.aorusHeaderFadeView?.removeFromSuperview()\n"
            "            self.aorusHeaderFadeView = nil\n"
            "            return\n"
            "        }\n"
            "        let image = AorusGlassProfileTint.pageBackgroundImage(for: peer.id.id._internalGetInt64Value())\n"
            "        if image == nil && self.aorusHeaderFadeView == nil {\n"
            "            // A peer with no photo has no page, so there is nothing to continue and nothing\n"
            "            // built earlier that would need hiding. The publish asks for another layout pass\n"
            "            // once it has sampled one, and this runs again then.\n"
            "            return\n"
            "        }\n"
            "        let fadeView: AorusProfileHeaderFadeView\n"
            "        if let current = self.aorusHeaderFadeView {\n"
            "            fadeView = current\n"
            "        } else {\n"
            "            fadeView = AorusProfileHeaderFadeView(frame: CGRect())\n"
            "            self.aorusHeaderFadeView = fadeView\n"
            "        }\n"
            "        let shadowView = self.avatarListNode.listContainerNode.bottomShadowNode.view\n"
            "        if fadeView.superview !== shadowView {\n"
            "            shadowView.addSubview(fadeView)\n"
            "        } else if shadowView.subviews.last !== fadeView {\n"
            "            // PeerAvatarBottomShadowNode builds its blur on its first update and adds it\n"
            "            // above whatever is already there, so being on top is something to re-assert\n"
            "            // rather than to arrange once. Only when it is actually out of order, because\n"
            "            // reordering the layer tree from every layout pass is work for nothing.\n"
            "            shadowView.bringSubviewToFront(fadeView)\n"
            "        }\n"
            "        transition.updateFrame(view: fadeView, frame: CGRect(origin: CGPoint(), size: size))\n"
            "        fadeView.update(image: image, peerId: peer.id.id._internalGetInt64Value())\n"
            "    }\n"
            "\n"
            "    private func aorusUpdateTopEdgeFade(peer: EnginePeer?, size: CGSize, edgeSize: CGFloat, enabled: Bool, transition: ContainedViewLayoutTransition) {\n"
            "        guard enabled, let peer, size.width > 0.0, size.height > 0.0,\n"
            "              let image = AorusGlassProfileTint.pageBackgroundImage(for: peer.id.id._internalGetInt64Value()) else {\n"
            "            self.aorusTopEdgeFadeView?.removeFromSuperview()\n"
            "            self.aorusTopEdgeFadeView = nil\n"
            "            return\n"
            "        }\n"
            "        let fadeView: AorusProfileTopEdgeFadeView\n"
            "        if let current = self.aorusTopEdgeFadeView {\n"
            "            fadeView = current\n"
            "        } else {\n"
            "            fadeView = AorusProfileTopEdgeFadeView(frame: CGRect(origin: CGPoint(), size: size))\n"
            "            self.aorusTopEdgeFadeView = fadeView\n"
            "        }\n"
            "        let edgeView = self.headerEdgeEffectView\n"
            "        if fadeView.superview !== edgeView {\n"
            "            edgeView.addSubview(fadeView)\n"
            "        } else if edgeView.subviews.last !== fadeView {\n"
            "            edgeView.bringSubviewToFront(fadeView)\n"
            "        }\n"
            "        transition.updateFrame(view: fadeView, frame: CGRect(origin: CGPoint(), size: size))\n"
            "        fadeView.update(image: image, peerId: peer.id.id._internalGetInt64Value(), edgeSize: edgeSize)\n"
            "    }\n"
            "\n"
            "    func aorusPublishAvatarTint(peer: EnginePeer?) {\n",
            "header fade method",
        )
        text = _replace_once(
            text,
            "    deinit {\n"
            "        self.emojiStatusPackDisposable.dispose()\n"
            "    }\n",
            "    deinit {\n"
            "        self.emojiStatusPackDisposable.dispose()\n"
            "        // AorusGram: photos still being sent for stop with the profile that asked for them.\n"
            "        self.aorusAvatarPreparation.dispose()\n"
            "    }\n",
            "avatar preparation teardown",
        )
        path.write_text(text, encoding="utf-8")
        print("InterfaceV2: published the avatar tint")

    screen_path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreen.swift"
    screen = _read(screen_path, "PeerInfoScreen.swift")
    if "aorusPublishAvatarTint" in screen:
        print("InterfaceV2: paged avatar tint already hooked")
        return
    # Ahead of updateNavigation, not after it: that call is where the background colour is read
    # back and applied, so publishing first lets the page change in the same pass as the swipe
    # instead of waiting for the repaint the publish itself asks for.
    screen = _replace_once(
        screen,
        "        self.headerNode.avatarListNode.listContainerNode.currentIndexUpdated = { [weak self] in\n"
        "            self?.updateNavigation(transition: .immediate, additive: true, animateHeader: true)\n"
        "        }\n",
        "        self.headerNode.avatarListNode.listContainerNode.currentIndexUpdated = { [weak self] in\n"
        "            guard let self else {\n"
        "                return\n"
        "            }\n"
        "            // AorusGram: the page under the profile follows the photo being paged to.\n"
        "            self.headerNode.aorusPublishAvatarTint(peer: self.headerNode.avatarListNode.listContainerNode.peer)\n"
        "            self.updateNavigation(transition: .immediate, additive: true, animateHeader: true)\n"
        "        }\n"
        "        // AorusGram: and follows it while it is being dragged, not only once it has landed.\n"
        "        self.headerNode.avatarListNode.listContainerNode.aorusPageProgressUpdated = { [weak self] index, fraction in\n"
        "            self?.headerNode.aorusFollowAvatarPage(index: index, fraction: fraction)\n"
        "        }\n"
        "        self.headerNode.avatarListNode.listContainerNode.aorusPageReleased = { [weak self] from, to in\n"
        "            self?.headerNode.aorusReleaseAvatarPage(from: from, to: to)\n"
        "        }\n",
        "paged avatar tint",
    )
    screen_path.write_text(screen, encoding="utf-8")
    print("InterfaceV2: hooked the paged avatar tint")


def _patch_avatar_pager_progress(tg: Path) -> None:
    """Let the page under a profile follow the avatar pager while it is being dragged.

    The pager keeps how far it has been dragged to itself and says nothing until the drag has
    let go and the index has changed, so the page could only ever change after the photo had.
    Two callbacks say it as it happens: how far towards the next or previous photo on every
    frame of the drag, and where it let go, just ahead of the index changing.
    """
    path = tg / "submodules/PeerInfoAvatarListNode/Sources/PeerInfoAvatarListNode.swift"
    text = _read(path, "PeerInfoAvatarListNode.swift")
    if "aorusPageProgressUpdated" in text:
        print("InterfaceV2: avatar pager progress already published")
        return
    text = _replace_once(
        text,
        "    public var currentIndexUpdated: (() -> Void)?\n",
        "    public var currentIndexUpdated: (() -> Void)?\n"
        "    // AorusGram: the photo being dragged from and how far, as a fraction of the page: below\n"
        "    // zero the next photo is coming in, above it the previous one.\n"
        "    public var aorusPageProgressUpdated: ((Int, CGFloat) -> Void)?\n"
        "    // AorusGram: the drag let go, from one photo onto another -- or onto the same one.\n"
        "    public var aorusPageReleased: ((Int, Int) -> Void)?\n"
        "    // AorusGram: the photo itself, not its item: the item is taller than the square picture,\n"
        "    // and the band the page is read from lies below the picture inside it.\n"
        "    public func aorusAvatarPageView(at index: Int) -> UIView? {\n"
        "        guard self.items.indices.contains(index) else { return nil }\n"
        "        return self.itemNodes[self.items[index].id]?.imageNode.view\n"
        "    }\n",
        "pager progress callbacks",
    )
    text = _replace_once(
        text,
        "            self.transitionFraction = transitionFraction\n"
        "            if let size = self.validLayout {\n",
        "            self.transitionFraction = transitionFraction\n"
        "            self.aorusPageProgressUpdated?(self.currentIndex, transitionFraction)\n"
        "            if let size = self.validLayout {\n",
        "pager progress",
    )
    text = _replace_once(
        text,
        "            let previousIndex = self.currentIndex\n"
        "            self.currentIndex = updatedIndex\n"
        "            if self.currentIndex != previousIndex {\n"
        "                self.pageChangedByPan = true\n",
        "            let previousIndex = self.currentIndex\n"
        "            // AorusGram: before the index changes, so what follows the drag knows it let go.\n"
        "            self.aorusPageReleased?(previousIndex, updatedIndex)\n"
        "            self.currentIndex = updatedIndex\n"
        "            if self.currentIndex != previousIndex {\n"
        "                self.pageChangedByPan = true\n",
        "pager release",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: published the avatar pager progress")


def _patch_avatar_placeholder(tg: Path) -> None:
    """Replace the coloured placeholder gradient with frosted glass, everywhere at once.

    A peer with no photo gets initials on one of Telegram's fixed colour gradients, drawn into
    an image by AvatarNode. Interface 2.0 wants those initials on glass instead -- in the chat
    list, in search, in the contact list and in the profile. All four draw through this one
    routine, so all four change together, and because it stays a drawn image there is no
    per-row effect view and no cost to scrolling.

    A drawn frost is as close to glass as a rasterised image gets, and for a row 40 points tall
    it is indistinguishable. At the size the profile header draws it, it is not: it reads as a
    dimmed disc, which is the complaint. So the node also takes a switch -- set only by the
    profile header, which puts one real GlassBackgroundView behind that one avatar -- that stops
    the plate being drawn at all and leaves just the initials over the material.
    """
    path = tg / "submodules/AvatarNode/Sources/AvatarNode.swift"
    text = _read(path, "AvatarNode.swift")
    if "aorusPlaceholderColors" in text:
        print("InterfaceV2: avatar placeholders already frosted")
        return
    # Telegram 13.2 draws the avatar in a free function (drawAvatarNodeContent), shared with
    # AvatarComponent, at a shallower depth than 13.1.1's class method.
    text = _replace_once_reindented(
        text,
        "            let colorsArray: NSArray = colors.map(\\.cgColor) as NSArray\n",
        "            // AorusGram: initials on frosted glass instead of on a colour. Translucent\n"
        "            // neutral greys, so what shows through is whatever the avatar sits on -- the\n"
        "            // chat list, the search results or the profile header -- and never a tint of\n"
        "            // its own. Only the lettered placeholder is touched: the archive, deleted and\n"
        "            // saved-messages avatars are icons that have to keep their meaning.\n"
        "            //\n"
        "            // A light theme gets the plate and the letters the other way round -- a pale\n"
        "            // frost with black initials -- because white letters on a pale frost cannot be\n"
        "            // read. A nil theme is the custom-letters path -- phone contacts, shared contact\n"
        "            // cards, forward headers -- which draws on the app's own surfaces, so it takes\n"
        "            // the side of the theme the app last recorded.\n"
        "            var aorusPlaceholderColors = colors\n"
        "            var aorusLetterColor = UIColor.white\n"
        "            if AorusInterfaceV2Run.isEnabled,\n"
        "               let parameters = parameters as? AvatarNodeParameters,\n"
        "               parameters.icon == .none,\n"
        "               !parameters.letters.isEmpty {\n"
        "                if !(parameters.theme?.overallDarkAppearance ?? AorusAppearanceRecord.current.isDark) {\n"
        "                    aorusPlaceholderColors = [\n"
        "                        UIColor(white: 1.0, alpha: 0.62),\n"
        "                        UIColor(white: 0.86, alpha: 0.62)\n"
        "                    ]\n"
        "                    aorusLetterColor = UIColor(white: 0.0, alpha: 0.85)\n"
        "                } else {\n"
        "                    aorusPlaceholderColors = [\n"
        "                        UIColor(white: 0.52, alpha: 0.5),\n"
        "                        UIColor(white: 0.32, alpha: 0.5)\n"
        "                    ]\n"
        "                }\n"
        "                if parameters.aorusHasGlassBackdrop {\n"
        "                    // A real pane of glass is already behind this one -- the profile header\n"
        "                    // puts it there -- so nothing is drawn for the plate. Frosting over a\n"
        "                    // pane of glass is exactly how it stops looking like one. Clear rather\n"
        "                    // than skipped, because this fill runs in copy blend mode, so clearing\n"
        "                    // is what leaves the material behind it visible.\n"
        "                    aorusPlaceholderColors = [UIColor.clear, UIColor.clear]\n"
        "                }\n"
        "            }\n"
        "            let colorsArray: NSArray = aorusPlaceholderColors.map(\\.cgColor) as NSArray\n",
        "avatar placeholder colours",
    )
    text = _replace_once_reindented(
        text,
        "                    let attributedString = NSAttributedString(string: string, attributes: [NSAttributedString.Key.font: parameters.font, NSAttributedString.Key.foregroundColor: UIColor.white])\n",
        "                    let attributedString = NSAttributedString(string: string, attributes: [NSAttributedString.Key.font: parameters.font, NSAttributedString.Key.foregroundColor: aorusLetterColor])\n",
        "avatar placeholder letters",
    )
    text = _replace_once(
        text,
        "    let cutoutRect: CGRect?\n",
        "    let cutoutRect: CGRect?\n"
        "    // AorusGram: set per display pass rather than at construction -- see drawParameters.\n"
        "    var aorusHasGlassBackdrop: Bool = false\n",
        "avatar params glass flag",
    )
    text = _replace_once(
        text,
        "        private var parameters: AvatarNodeParameters?\n",
        "        // AorusGram: raised by whoever puts a real pane of glass behind this avatar, so the\n"
        "        // drawn placeholder plate steps out of the way instead of frosting over it.\n"
        "        public var aorusHasGlassBackdrop: Bool = false {\n"
        "            didSet {\n"
        "                if self.aorusHasGlassBackdrop != oldValue, !self.displaySuspended {\n"
        "                    self.setNeedsDisplay()\n"
        "                }\n"
        "            }\n"
        "        }\n"
        "        private var parameters: AvatarNodeParameters?\n",
        "avatar content glass flag",
    )
    text = _replace_once(
        text,
        "            return parameters ?? NSObject()\n",
        "            // AorusGram: carried in here because the node is told about the glass behind it\n"
        "            // by the profile header, which happens after setPeer has built these\n"
        "            // parameters -- and a photoless peer builds them exactly once.\n"
        "            if let parameters = self.parameters {\n"
        "                parameters.aorusHasGlassBackdrop = self.aorusHasGlassBackdrop\n"
        "                return parameters\n"
        "            }\n"
        "            return NSObject()\n",
        "avatar draw parameters glass flag",
    )
    text = _replace_once(
        text,
        "    public var unroundedImage: UIImage? {\n"
        "        get {\n"
        "            return self.contentNode.unroundedImage\n"
        "        } set(value) {\n"
        "            self.contentNode.unroundedImage = value\n"
        "        }\n"
        "    }\n",
        "    public var unroundedImage: UIImage? {\n"
        "        get {\n"
        "            return self.contentNode.unroundedImage\n"
        "        } set(value) {\n"
        "            self.contentNode.unroundedImage = value\n"
        "        }\n"
        "    }\n"
        "    \n"
        "    // AorusGram: forwarded like the rest of the content node's drawing state.\n"
        "    public var aorusHasGlassBackdrop: Bool {\n"
        "        get {\n"
        "            return self.contentNode.aorusHasGlassBackdrop\n"
        "        } set(value) {\n"
        "            self.contentNode.aorusHasGlassBackdrop = value\n"
        "        }\n"
        "    }\n",
        "avatar node glass flag forwarding",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: frosted the avatar placeholders")


def _patch_glass_placeholder_avatar(tg: Path) -> None:
    """Put a real blur under the initials of a peer that has no photo.

    The drawn frost `_patch_avatar_placeholder` installs is the right answer for a 40-point row:
    it is a rasterised image, so a list can scroll a hundred of them for nothing. At the size the
    profile draws the same avatar it stops passing for frost and reads as a dimmed disc, which is
    the whole of the complaint. Here there is exactly one avatar on screen, so it can afford a
    live blur -- the same `AorusBlurBlockView` the profile's blocks are made of -- and the node is
    told to stop drawing its plate, since a frost painted over a live one flattens it.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoAvatarTransformContainerNode.swift"
    text = _read(path, "PeerInfoAvatarTransformContainerNode.swift")
    if "aorusUpdateGlassPlaceholder" in text:
        print("InterfaceV2: placeholder avatar already glass")
        return
    if _GLASS_IMPORT not in text:
        text = _replace_once(
            text,
            "import Display\n",
            "import Display\n" + _GLASS_IMPORT,
            "placeholder avatar glass import",
        )
    # On the placeholder font's line alone: 13.2 lays out an accessibility area beside the avatar.
    text = _replace_once(
        text,
        "            self.avatarNode.font = avatarPlaceholderFont(size: floor(avatarSize * 16.0 / 37.0))\n",
        "            self.avatarNode.font = avatarPlaceholderFont(size: floor(avatarSize * 16.0 / 37.0))\n"
        "            // AorusGram: initials on a real blur when there is no photo to show. A thread's\n"
        "            // avatar is its emoji and a deleted account's is an icon -- neither draws\n"
        "            // letters, so neither gets one.\n"
        "            self.aorusUpdateGlassPlaceholder(\n"
        "                isPlaceholder: threadInfo == nil && !peer.isDeleted\n"
        "                    && (overrideImage != nil || peer.profileImageRepresentations.isEmpty),\n"
        "                cornerRadius: avatarCornerRadius,\n"
        "                theme: theme\n"
        "            )\n",
        "placeholder avatar glass call",
    )
    text = _replace_once(
        text,
        "    private func updateFromParams() {\n",
        "    private var aorusGlassPlaceholderView: AorusBlurBlockView?\n"
        "\n"
        "    /// One blur behind the lettered avatar, or none at all.\n"
        "    ///\n"
        "    /// Created only for a peer without a photo and released the moment one appears, so a\n"
        "    /// profile that has an avatar never pays for an effect view it cannot see. It goes\n"
        "    /// behind the avatar node rather than inside it: that node rasterises what it draws and\n"
        "    /// clips to its own rounded bounds, and a live effect view cannot be part of an image.\n"
        "    private func aorusUpdateGlassPlaceholder(isPlaceholder: Bool, cornerRadius: CGFloat, theme: PresentationTheme) {\n"
        "        let isEnabled = isPlaceholder && AorusInterfaceV2Run.isEnabled\n"
        "        self.avatarNode.aorusHasGlassBackdrop = isEnabled\n"
        "        guard isEnabled else {\n"
        "            if let glassView = self.aorusGlassPlaceholderView {\n"
        "                self.aorusGlassPlaceholderView = nil\n"
        "                glassView.removeFromSuperview()\n"
        "            }\n"
        "            return\n"
        "        }\n"
        "        let glassView: AorusBlurBlockView\n"
        "        if let current = self.aorusGlassPlaceholderView {\n"
        "            glassView = current\n"
        "        } else {\n"
        "            glassView = AorusBlurBlockView()\n"
        "            self.aorusGlassPlaceholderView = glassView\n"
        "            self.containerNode.view.insertSubview(glassView, at: 0)\n"
        "        }\n"
        "        glassView.frame = self.avatarNode.frame\n"
        "        // The initials are drawn for the theme's side, black on a light one, so the disc\n"
        "        // takes that side too.\n"
        "        glassView.update(\n"
        "            size: self.avatarNode.frame.size,\n"
        "            cornerRadius: cornerRadius,\n"
        "            page: AorusBlurBlockView.Page(color: AorusGlassPane.profilePageColor, isDark: theme.overallDarkAppearance),\n"
        "            transition: .immediate\n"
        "        )\n"
        "    }\n"
        "\n"
        "    private func updateFromParams() {\n",
        "placeholder avatar glass view",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: the placeholder avatar's initials are on a blur")


def _patch_action_sheet_glass(tg: Path) -> None:
    """Put every chooser in the client on system glass.

    An action sheet is how Telegram asks nearly every question: audio or video call, which camera,
    which account, delete for whom. All of them are built from one group node and one theme, so
    both are patched here and every sheet in the client changes at once -- there is no per-screen
    list to keep up to date.

    Two halves. The group's blur becomes the real material, which on iOS 26 is a UIGlassEffect in
    the same plain effect view the group already had -- and on anything older the stock blur stays,
    because there is no glass to fall back to. Then the items stop painting themselves: an opaque
    row over the material would flatten it into a card, so their fill goes clear and the hairline
    between them becomes the faint translucent rule that a pane of glass can carry.
    """
    theme_path = tg / "submodules/Display/Source/ActionSheetTheme.swift"
    theme_text = _read(theme_path, "ActionSheetTheme.swift")
    if "aorusGlassSheet" in theme_text:
        print("InterfaceV2: action sheets already glass")
        return
    theme_text = _replace_once(
        theme_text,
        "        self.itemBackgroundColor = itemBackgroundColor\n"
        "        self.itemHighlightedBackgroundColor = itemHighlightedBackgroundColor\n",
        "        // AorusGram: the sheet is a pane of glass under Interface 2.0, so its rows are not\n"
        "        // painted -- an opaque row on top of the material is how the material stops being\n"
        "        // one. The hairline between rows is drawn with the highlight colour, which is why\n"
        "        // that one stays a colour and becomes a translucent rule instead of clear.\n"
        "        let aorusGlassSheet = AorusInterfaceV2Run.isEnabled\n"
        "        if aorusGlassSheet {\n"
        "            self.itemBackgroundColor = .clear\n"
        "            switch backgroundType {\n"
        "            case .light:\n"
        "                self.itemHighlightedBackgroundColor = UIColor(white: 0.0, alpha: 0.08)\n"
        "            case .dark:\n"
        "                self.itemHighlightedBackgroundColor = UIColor(white: 1.0, alpha: 0.12)\n"
        "            }\n"
        "        } else {\n"
        "            self.itemBackgroundColor = itemBackgroundColor\n"
        "            self.itemHighlightedBackgroundColor = itemHighlightedBackgroundColor\n"
        "        }\n",
        "action sheet item colours",
    )
    theme_path.write_text(theme_text, encoding="utf-8")

    group_path = tg / "submodules/Display/Source/ActionSheetItemGroupNode.swift"
    group_text = _read(group_path, "ActionSheetItemGroupNode.swift")
    group_text = _replace_once(
        group_text,
        "        self.backgroundEffectView = UIVisualEffectView(effect: UIBlurEffect(style: self.theme.backgroundType == .light ? .light : .dark))\n",
        "        // AorusGram: the same native material the rest of Interface 2.0 uses, in the effect\n"
        "        // view this node already had. The radius matches the clipping node's, so the glass is\n"
        "        // shaped like the sheet rather than clipped to it -- a capsule cut by a rounded rect\n"
        "        // would leave the corners empty. Older systems keep the blur; glass is iOS 26 and up.\n"
        "        if #available(iOS 26.0, *), AorusInterfaceV2Run.isEnabled {\n"
        "            let aorusGlassEffect = UIGlassEffect(style: .regular)\n"
        "            aorusGlassEffect.isInteractive = false\n"
        "            let aorusGlassView = UIVisualEffectView(effect: aorusGlassEffect)\n"
        "            aorusGlassView.layer.cornerRadius = 16.0\n"
        "            // The sheet's theme, not the phone's appearance, which is what the glass follows\n"
        "            // by itself: the blur it replaces chose its style from the theme as well.\n"
        "            aorusGlassView.overrideUserInterfaceStyle = self.theme.backgroundType == .light ? .light : .dark\n"
        "            self.backgroundEffectView = aorusGlassView\n"
        "        } else {\n"
        "            self.backgroundEffectView = UIVisualEffectView(effect: UIBlurEffect(style: self.theme.backgroundType == .light ? .light : .dark))\n"
        "        }\n",
        "action sheet glass effect",
    )
    group_path.write_text(group_text, encoding="utf-8")
    print("InterfaceV2: made the action sheets glass")


def _patch_action_sheet_icon_rows(tg: Path) -> None:
    """Teach a sheet row to carry an icon, leading edge first.

    A row of a stock action sheet is a centred title and nothing else, which is the right shape
    for a question with two words of answer and the wrong one for a chooser: "Аудиозвонок" and
    "Видеозвонок" are told apart by their glyph long before they are read. So the row gets an
    optional image, and the one row in the client that passes one -- the call chooser the phone
    button opens -- comes out as an icon at the leading edge with its title beside it.

    The capability goes into `ActionSheetButtonItem` rather than into a class of our own because
    the item node is what carries the highlight, the pointer interaction, the accessibility
    element and the hairline the group draws between rows; a parallel item would have to
    reimplement all four and would still be a stranger to `ActionSheetItemGroupNode`. The new
    parameter is defaulted and sits before `action`, so every existing call site still compiles,
    and a row without an icon keeps the centred title exactly as it is drawn today.
    """
    path = tg / "submodules/Display/Source/ActionSheetButtonItem.swift"
    text = _read(path, "ActionSheetButtonItem.swift")
    if "aorusIcon" in text:
        print("InterfaceV2: action sheet rows already carry icons")
        return
    text = _replace_once(
        text,
        "    public let action: () -> Void\n"
        "    \n"
        "    public init(title: String, color: ActionSheetButtonColor = .accent,"
        " font: ActionSheetButtonFont = .default, enabled: Bool = true,"
        " action: @escaping () -> Void) {\n",
        "    public let action: () -> Void\n"
        "    // AorusGram: nil for every row Telegram builds, which is what keeps those rows\n"
        "    // centred; a row that is given one is laid out around it instead.\n"
        "    public let aorusIcon: UIImage?\n"
        "    \n"
        "    public init(title: String, color: ActionSheetButtonColor = .accent,"
        " font: ActionSheetButtonFont = .default, enabled: Bool = true,"
        " aorusIcon: UIImage? = nil, action: @escaping () -> Void) {\n",
        "action sheet row icon property",
    )
    text = _replace_once(
        text,
        "        self.enabled = enabled\n"
        "        self.action = action\n",
        "        self.enabled = enabled\n"
        "        self.aorusIcon = aorusIcon\n"
        "        self.action = action\n",
        "action sheet row icon assignment",
    )
    text = _replace_once(
        text,
        "    private let label: ImmediateTextNode\n"
        "    private let accessibilityArea: AccessibilityAreaNode\n",
        "    private let label: ImmediateTextNode\n"
        "    private let aorusIconNode: ASImageNode\n"
        "    private let accessibilityArea: AccessibilityAreaNode\n",
        "action sheet row icon node",
    )
    text = _replace_once(
        text,
        "        self.accessibilityArea = AccessibilityAreaNode()\n"
        "        \n"
        "        super.init(theme: theme)\n",
        "        let aorusIconNode = ASImageNode()\n"
        "        aorusIconNode.isUserInteractionEnabled = false\n"
        "        aorusIconNode.displaysAsynchronously = false\n"
        "        aorusIconNode.displayWithoutProcessing = true\n"
        "        self.aorusIconNode = aorusIconNode\n"
        "        \n"
        "        self.accessibilityArea = AccessibilityAreaNode()\n"
        "        \n"
        "        super.init(theme: theme)\n",
        "action sheet row icon setup",
    )
    text = _replace_once(
        text,
        "        self.label.isUserInteractionEnabled = false\n"
        "        self.addSubnode(self.label)\n",
        "        self.label.isUserInteractionEnabled = false\n"
        "        self.addSubnode(self.aorusIconNode)\n"
        "        self.addSubnode(self.label)\n",
        "action sheet row icon subnode",
    )
    text = _replace_once(
        text,
        "        self.label.attributedText = NSAttributedString(string: item.title,"
        " font: textFont, textColor: textColor)\n",
        "        self.label.attributedText = NSAttributedString(string: item.title,"
        " font: textFont, textColor: textColor)\n"
        "        // AorusGram: tinted with the row's own text colour, so an icon follows the theme\n"
        "        // and the disabled state without the caller having to know either.\n"
        "        self.aorusIconNode.image = item.aorusIcon.flatMap {"
        " generateTintedImage(image: $0, color: textColor) }\n",
        "action sheet row icon tint",
    )
    text = _replace_once(
        text,
        "        let size = CGSize(width: constrainedSize.width, height: 57.0)\n"
        "        \n"
        "        self.button.frame = CGRect(origin: CGPoint(), size: size)\n"
        "        \n"
        "        let labelSize = self.label.updateLayout(CGSize(width: max(1.0, size.width - 10.0),"
        " height: size.height))\n"
        "        self.label.frame = CGRect(origin: CGPoint(x: floorToScreenPixels((size.width -"
        " labelSize.width) / 2.0), y: floorToScreenPixels((size.height - labelSize.height) / 2.0)),"
        " size: labelSize)\n",
        "        // AorusGram: a row with an icon is laid out the way iOS lays out one -- glyph at the\n"
        "        // leading edge, title beside it, both on the row's centre line -- and is given the\n"
        "        // three points of extra height that stops a 30pt glyph from touching the hairline.\n"
        "        let aorusIcon = self.aorusIconNode.image\n"
        "        let size = CGSize(width: constrainedSize.width, height: aorusIcon == nil ? 57.0 : 60.0)\n"
        "        \n"
        "        self.button.frame = CGRect(origin: CGPoint(), size: size)\n"
        "        \n"
        "        if let aorusIcon = aorusIcon {\n"
        "            let iconInset: CGFloat = 16.0\n"
        "            let iconColumn: CGFloat = 30.0\n"
        "            let titleInset = iconInset + iconColumn + 14.0\n"
        "            self.aorusIconNode.frame = CGRect(origin: CGPoint(x: iconInset +"
        " floorToScreenPixels((iconColumn - aorusIcon.size.width) / 2.0),"
        " y: floorToScreenPixels((size.height - aorusIcon.size.height) / 2.0)), size: aorusIcon.size)\n"
        "            let labelSize = self.label.updateLayout(CGSize(width: max(1.0, size.width -"
        " titleInset - iconInset), height: size.height))\n"
        "            self.label.frame = CGRect(origin: CGPoint(x: titleInset,"
        " y: floorToScreenPixels((size.height - labelSize.height) / 2.0)), size: labelSize)\n"
        "        } else {\n"
        "            let labelSize = self.label.updateLayout(CGSize(width: max(1.0, size.width - 10.0),"
        " height: size.height))\n"
        "            self.label.frame = CGRect(origin: CGPoint(x: floorToScreenPixels((size.width -"
        " labelSize.width) / 2.0), y: floorToScreenPixels((size.height - labelSize.height) / 2.0)),"
        " size: labelSize)\n"
        "        }\n",
        "action sheet row icon layout",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: taught the action sheet rows to carry icons")


def _patch_share_sheet_glass(tg: Path) -> None:
    """Put "Отправить" on glass -- the sheet a tap on a username in a profile opens.

    It is not an action sheet, which is why the pass above never reached it. `ShareControllerNode`
    draws its own card out of stretchable images it generates in its initialiser: a rounded rectangle
    behind the peer grid, the same rectangle with its top squared off behind the comment field and
    the send button, and a third copy of the first behind Cancel -- all filled with
    `opaqueItemBackgroundColor`. So under Interface 2.0 this was the last plainly opaque panel left in
    the client, and it is the one a profile puts on screen most often.

    Three panes, then, one per shape, and the fills they take over go clear rather than being deleted.
    The highlighted pair stays a colour: Cancel and Send still have to answer a finger, and a
    translucent wash over the material is how the action sheets already answer one.

    Two of the panes live inside the node that used to hold the card's image, and the third inside
    Cancel's, which is what keeps all three in place for nothing: those are the nodes the sheet
    already moves. A view of our own tracking three frames would have to be told about the drag, the
    keyboard, the peer that was just selected and the search that was just opened, and told again
    every time upstream changes one of them.

    The card's pane stops where the strip's begins instead of running the height of the card. Glass
    over glass comes out brighter than either, and a sheet with a brighter rectangle across its foot
    reads as a bug; two panes tiling the card exactly read as the footer it is. Leaving the strip
    clear is not an option in the other direction -- the peer grid scrolls underneath it, which is
    why Telegram's own strip there is opaque to begin with. Which is also why the strip's pane hangs
    off the card and not off the node whose fill it replaces: that node is faded out while a search
    is open, and a pane that faded with it would leave a hole at the foot of the card.
    """
    path = tg / "submodules/ShareController/Sources/ShareControllerNode.swift"
    if not path.is_file() and (tg / "submodules/TelegramUI/Components/ShareScreen/Sources/ShareScreen.swift").is_file():
        print("InterfaceV2: ShareScreen uses native glass sheet")
        return
    text = _read(path, "ShareControllerNode.swift")
    if "aorusSheetFill" in text:
        print("InterfaceV2: share sheet already glass")
        return
    text = _replace_once(
        text,
        "import ContextUI\n",
        "import ContextUI\n" + _GLASS_IMPORT,
        "share sheet import",
    )
    text = _replace_once(
        text,
        "    private let contentContainerNode: ASDisplayNode\n"
        "    private let contentBackgroundNode: ASImageNode\n",
        "    private let contentContainerNode: ASDisplayNode\n"
        "    private let contentBackgroundNode: ASImageNode\n"
        "    // AorusGram: the three panes Interface 2.0 stands this sheet on -- the card, the strip\n"
        "    // at its foot, and Cancel. Held here only so that a second layout pass finds the pane it\n"
        "    // made the first time instead of adding another one behind it.\n"
        "    private var aorusCardBackgroundView: GlassBackgroundView?\n"
        "    private var aorusActionsBackgroundView: GlassBackgroundView?\n"
        "    private var aorusCancelBackgroundView: GlassBackgroundView?\n",
        "share sheet panes",
    )

    # Written twice over: the initialiser and updatePresentationData generate the same four images
    # from the same lines, and a sheet that goes glass only until the theme changes is worse than one
    # that never did.
    images_old = (
        "        let roundedBackground = generateStretchableFilledCircleImage(radius: 16.0, color: self.presentationData.theme.actionSheet.opaqueItemBackgroundColor)\n"
        "        let highlightedRoundedBackground = generateStretchableFilledCircleImage(radius: 16.0, color: self.presentationData.theme.actionSheet.opaqueItemHighlightedBackgroundColor)\n"
        "        \n"
        "        let theme = self.presentationData.theme\n"
        "        let halfRoundedBackground = generateImage(CGSize(width: 32.0, height: 32.0), rotatedContext: { size, context in\n"
        "            context.clear(CGRect(origin: CGPoint(), size: size))\n"
        "            context.setFillColor(theme.actionSheet.opaqueItemBackgroundColor.cgColor)\n"
        "            context.fillEllipse(in: CGRect(origin: CGPoint(), size: CGSize(width: size.width, height: size.height)))\n"
        "            context.fill(CGRect(origin: CGPoint(), size: CGSize(width: size.width, height: size.height / 2.0)))\n"
        "        })?.stretchableImage(withLeftCapWidth: 16, topCapHeight: 1)\n"
        "        \n"
        "        let highlightedHalfRoundedBackground = generateImage(CGSize(width: 32.0, height: 32.0), rotatedContext: { size, context in\n"
        "            context.clear(CGRect(origin: CGPoint(), size: size))\n"
        "            context.setFillColor(theme.actionSheet.opaqueItemHighlightedBackgroundColor.cgColor)\n"
        "            context.fillEllipse(in: CGRect(origin: CGPoint(), size: CGSize(width: size.width, height: size.height)))\n"
        "            context.fill(CGRect(origin: CGPoint(), size: CGSize(width: size.width, height: size.height / 2.0)))\n"
        "        })?.stretchableImage(withLeftCapWidth: 16, topCapHeight: 1)\n"
    )
    images_new = (
        "        let theme = self.presentationData.theme\n"
        "        // AorusGram: the sheet's own paint, or nothing at all under Interface 2.0, where the\n"
        "        // panes below are what the card is made of and an opaque image over one of them is how\n"
        "        // a pane of glass stops being one. The highlight and the hairline stay colours: a row\n"
        "        // has to answer a finger, and two panes that meet need a line where they do.\n"
        "        // With the glass turned off in AorusGram's settings the panes are not drawn, and\n"
        "        // the sheet keeps its own paint rather than leaving its text over the dim.\n"
        "        let aorusGlassSheet = AorusGlassPane.isEnabled && ((UserDefaults.standard.object(forKey: \"aorusgram_feature_glass_ui\") as? Bool) ?? true)\n"
        "        let aorusSheetFill: UIColor = aorusGlassSheet ? .clear : theme.actionSheet.opaqueItemBackgroundColor\n"
        "        let aorusSheetHighlight: UIColor\n"
        "        let aorusSheetRule: UIColor\n"
        "        if aorusGlassSheet, theme.overallDarkAppearance {\n"
        "            aorusSheetHighlight = UIColor(white: 1.0, alpha: 0.12)\n"
        "            aorusSheetRule = UIColor(white: 1.0, alpha: 0.12)\n"
        "        } else if aorusGlassSheet {\n"
        "            aorusSheetHighlight = UIColor(white: 0.0, alpha: 0.08)\n"
        "            aorusSheetRule = UIColor(white: 0.0, alpha: 0.1)\n"
        "        } else {\n"
        "            aorusSheetHighlight = theme.actionSheet.opaqueItemHighlightedBackgroundColor\n"
        "            aorusSheetRule = theme.actionSheet.opaqueItemSeparatorColor\n"
        "        }\n"
        "        let roundedBackground = generateStretchableFilledCircleImage(radius: 16.0, color: aorusSheetFill)\n"
        "        let highlightedRoundedBackground = generateStretchableFilledCircleImage(radius: 16.0, color: aorusSheetHighlight)\n"
        "        \n"
        "        let halfRoundedBackground = generateImage(CGSize(width: 32.0, height: 32.0), rotatedContext: { size, context in\n"
        "            context.clear(CGRect(origin: CGPoint(), size: size))\n"
        "            context.setFillColor(aorusSheetFill.cgColor)\n"
        "            context.fillEllipse(in: CGRect(origin: CGPoint(), size: CGSize(width: size.width, height: size.height)))\n"
        "            context.fill(CGRect(origin: CGPoint(), size: CGSize(width: size.width, height: size.height / 2.0)))\n"
        "        })?.stretchableImage(withLeftCapWidth: 16, topCapHeight: 1)\n"
        "        \n"
        "        let highlightedHalfRoundedBackground = generateImage(CGSize(width: 32.0, height: 32.0), rotatedContext: { size, context in\n"
        "            context.clear(CGRect(origin: CGPoint(), size: size))\n"
        "            context.setFillColor(aorusSheetHighlight.cgColor)\n"
        "            context.fillEllipse(in: CGRect(origin: CGPoint(), size: CGSize(width: size.width, height: size.height)))\n"
        "            context.fill(CGRect(origin: CGPoint(), size: CGSize(width: size.width, height: size.height / 2.0)))\n"
        "        })?.stretchableImage(withLeftCapWidth: 16, topCapHeight: 1)\n"
    )
    text = _replace_once(text, images_old, images_new, "share sheet images")
    text = _replace_once(text, images_old, images_new, "share sheet images on theme change")

    text = _replace_once(
        text,
        "        self.actionSeparatorNode.backgroundColor = self.presentationData.theme.actionSheet.opaqueItemSeparatorColor\n",
        "        self.actionSeparatorNode.backgroundColor = aorusSheetRule\n",
        "share sheet separator",
    )
    text = _replace_once(
        text,
        "        self.actionSeparatorNode.backgroundColor = presentationData.theme.actionSheet.opaqueItemSeparatorColor\n",
        "        self.actionSeparatorNode.backgroundColor = aorusSheetRule\n",
        "share sheet separator on theme change",
    )

    text = _replace_once(
        text,
        "    private func contentNodeDidBeginDragging() {\n",
        "    // AorusGram: the three panes, laid out from the frames the caller has just computed.\n"
        "    //\n"
        "    // `footerHeight` is the strip at the foot of the card that the comment field and the send\n"
        "    // button stand in -- `bottomGridInset` where it is worked out, and zero when neither of them\n"
        "    // is on screen, which is also when the card gets its bottom corners back.\n"
        "    //\n"
        "    // The card's two panes are sized in the card node's own coordinates, and Cancel's in its\n"
        "    // button's, so none of them has a position of its own to keep up to date. The strip's pane\n"
        "    // hangs off the card rather than off the node it replaces because that node is faded out\n"
        "    // while a search is open, and the material underneath the send button has to stay.\n"
        "    private func aorusUpdateSheetGlass(cardSize: CGSize, footerHeight: CGFloat, cancelSize: CGSize, transition: ContainedViewLayoutTransition) {\n"
        "        guard AorusGlassPane.isEnabled, (UserDefaults.standard.object(forKey: \"aorusgram_feature_glass_ui\") as? Bool) ?? true else {\n"
        "            return\n"
        "        }\n"
        "        let cornerRadius: CGFloat = 16.0\n"
        "        let isDark = self.presentationData.theme.overallDarkAppearance\n"
        "        let tintColor = GlassBackgroundView.TintColor(kind: .clear)\n"
        "        \n"
        "        let cardHeight = max(0.0, cardSize.height - footerHeight)\n"
        "        if cardSize.width > 0.0, cardHeight > 0.0 {\n"
        "            let cardView = self.aorusSheetPane(self.aorusCardBackgroundView, host: self.contentBackgroundNode.view)\n"
        "            self.aorusCardBackgroundView = cardView\n"
        "            let cardFrame = CGRect(origin: CGPoint(), size: CGSize(width: cardSize.width, height: cardHeight))\n"
        "            transition.updateFrame(view: cardView, frame: cardFrame)\n"
        "            cardView.update(\n"
        "                size: cardFrame.size,\n"
        "                cornerRadii: GlassBackgroundView.CornerRadii(\n"
        "                    topLeft: cornerRadius,\n"
        "                    topRight: cornerRadius,\n"
        "                    bottomLeft: footerHeight > 0.0 ? 0.0 : cornerRadius,\n"
        "                    bottomRight: footerHeight > 0.0 ? 0.0 : cornerRadius\n"
        "                ),\n"
        "                isDark: isDark,\n"
        "                tintColor: tintColor,\n"
        "                isInteractive: false,\n"
        "                isVisible: true,\n"
        "                transition: .immediate\n"
        "            )\n"
        "        }\n"
        "        \n"
        "        if cardSize.width > 0.0, footerHeight > 0.0 {\n"
        "            let actionsView = self.aorusSheetPane(self.aorusActionsBackgroundView, host: self.contentBackgroundNode.view)\n"
        "            self.aorusActionsBackgroundView = actionsView\n"
        "            actionsView.isHidden = false\n"
        "            let actionsFrame = CGRect(origin: CGPoint(x: 0.0, y: cardHeight), size: CGSize(width: cardSize.width, height: footerHeight))\n"
        "            transition.updateFrame(view: actionsView, frame: actionsFrame)\n"
        "            actionsView.update(\n"
        "                size: actionsFrame.size,\n"
        "                cornerRadii: GlassBackgroundView.CornerRadii(topLeft: 0.0, topRight: 0.0, bottomLeft: cornerRadius, bottomRight: cornerRadius),\n"
        "                isDark: isDark,\n"
        "                tintColor: tintColor,\n"
        "                isInteractive: false,\n"
        "                isVisible: true,\n"
        "                transition: .immediate\n"
        "            )\n"
        "        } else {\n"
        "            // Nothing standing at the foot of the card: the card's own pane has taken the\n"
        "            // corners back and covers the whole of it.\n"
        "            self.aorusActionsBackgroundView?.isHidden = true\n"
        "        }\n"
        "        \n"
        "        if cancelSize.width > 0.0, cancelSize.height > 0.0 {\n"
        "            let cancelView = self.aorusSheetPane(self.aorusCancelBackgroundView, host: self.cancelButtonNode.view)\n"
        "            self.aorusCancelBackgroundView = cancelView\n"
        "            transition.updateFrame(view: cancelView, frame: CGRect(origin: CGPoint(), size: cancelSize))\n"
        "            cancelView.update(\n"
        "                size: cancelSize,\n"
        "                cornerRadius: cornerRadius,\n"
        "                isDark: isDark,\n"
        "                tintColor: tintColor,\n"
        "                isInteractive: false,\n"
        "                isVisible: true,\n"
        "                transition: .immediate\n"
        "            )\n"
        "        }\n"
        "    }\n"
        "    \n"
        "    // AorusGram: the pane a host already has, or a new one under everything it holds -- the\n"
        "    // title of a button and the highlight of one both have to stay above the material.\n"
        "    private func aorusSheetPane(_ existing: GlassBackgroundView?, host: UIView) -> GlassBackgroundView {\n"
        "        if let existing {\n"
        "            return existing\n"
        "        }\n"
        "        let view = GlassBackgroundView(frame: CGRect())\n"
        "        view.isUserInteractionEnabled = false\n"
        "        host.insertSubview(view, at: 0)\n"
        "        return view\n"
        "    }\n"
        "    \n"
        "    private func contentNodeDidBeginDragging() {\n",
        "share sheet glass helpers",
    )

    text = _replace_once(
        text,
        "        transition.updateFrame(node: self.actionSeparatorNode, frame: CGRect(origin: CGPoint(x: 0.0, y: contentContainerFrame.size.height - bottomGridInset - UIScreenPixel), size: CGSize(width: contentContainerFrame.size.width, height: UIScreenPixel)), beginWithCurrentState: true)\n",
        "        transition.updateFrame(node: self.actionSeparatorNode, frame: CGRect(origin: CGPoint(x: 0.0, y: contentContainerFrame.size.height - bottomGridInset - UIScreenPixel), size: CGSize(width: contentContainerFrame.size.width, height: UIScreenPixel)), beginWithCurrentState: true)\n"
        "        \n"
        "        // AorusGram: the card's own size is read back off its node rather than taken from here,\n"
        "        // because this pass never sets it -- the drag handler below is the only thing that does.\n"
        "        // Selecting a peer changes the footer's height without moving the card, which is why the\n"
        "        // panes are laid out from both places.\n"
        "        self.aorusUpdateSheetGlass(cardSize: self.contentBackgroundNode.bounds.size, footerHeight: bottomGridInset, cancelSize: CGSize(width: width, height: buttonHeight), transition: transition)\n",
        "share sheet layout panes",
    )
    text = _replace_once(
        text,
        "        if let (layout, _, _) = self.containerLayout {\n",
        "        // AorusGram: the third of these is the height of the strip at the foot of the card, and\n"
        "        // the card's pane needs it to know where to stop.\n"
        "        if let (layout, _, bottomGridInset) = self.containerLayout {\n",
        "share sheet drag layout",
    )
    text = _replace_once(
        text,
        "            transition.updateFrame(node: self.contentBackgroundNode, frame: backgroundFrame)\n",
        "            transition.updateFrame(node: self.contentBackgroundNode, frame: backgroundFrame)\n"
        "            self.aorusUpdateSheetGlass(cardSize: backgroundFrame.size, footerHeight: bottomGridInset, cancelSize: CGSize(width: width, height: buttonHeight), transition: transition)\n",
        "share sheet drag panes",
    )
    path.write_text(text, encoding="utf-8")

    peers = tg / "submodules/ShareController/Sources/SharePeersContainerNode.swift"
    peers_text = _read(peers, "SharePeersContainerNode.swift")
    peers_text = _replace_once(
        peers_text,
        "        self.contentSeparatorNode.backgroundColor = self.theme.actionSheet.opaqueItemSeparatorColor\n",
        "        // AorusGram: the rule under the sheet's title, translucent over the material for the\n"
        "        // same reason as the one above the send button.\n"
        "        if AorusGlassPane.isEnabled {\n"
        "            self.contentSeparatorNode.backgroundColor = self.theme.overallDarkAppearance ? UIColor(white: 1.0, alpha: 0.12) : UIColor(white: 0.0, alpha: 0.1)\n"
        "        } else {\n"
        "            self.contentSeparatorNode.backgroundColor = self.theme.actionSheet.opaqueItemSeparatorColor\n"
        "        }\n",
        "share sheet title rule",
    )
    peers.write_text(peers_text, encoding="utf-8")
    print("InterfaceV2: made the share sheet glass")


def _patch_avatar_expansion(tg: Path) -> None:
    """Let a collapsed header scroll away at its own size instead of folding into the navigation bar.

    This pass is about the header a peer with no photo gets. Interface 2.0 opens a profile with a
    photo at full width -- see `_patch_keep_avatar_expanded`, which is what keeps it there -- and
    the letter placeholder cannot be expanded into anything, so those profiles open in Telegram's
    collapsed arrangement: the round avatar above a centred name.

    In that arrangement stock shrinks the avatar to 0.55 from the first point the list moves,
    which turns the header from content into chrome. Here the avatar keeps its size and offset --
    `avatarScale` stays 1 and `avatarOffset` 0 -- and slides up behind the dynamic island through
    the clipping node that is already there, with the page.

    The labels travel with it at full size and then do what they do on a profile with a photo:
    they stop in the bar. The name and the line under it are what a profile's bar shows once its
    page has scrolled, and the line is where Telegram puts the open tab's count ("12 gifts") once
    the tabs reach the top. They used to fade out under the status bar instead, so a profile with
    no photo scrolled to its gifts showed an empty bar, the name and the count both gone. They
    shrink to the bar's size over the last stretch before they stop, not from the first point of
    movement, so the header still reads as content while it scrolls.

    Only the collapsed branch is touched. The expanded one keeps stock's fraction on purpose: it
    is what hands the name to the navigation bar as the photo scrolls past it, and the photo
    itself is not sized from that fraction, so nothing shrinks there either.

    Settings keeps the stock header: its own avatar is small and it has no photo to preserve.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    text = _read(path, "PeerInfoHeaderNode.swift")
    if "aorusScrollingHeader" in text:
        print("InterfaceV2: header already scrolls at full size")
        return
    # The same two lines appear in the expanded branch, so the anchor starts at the centred
    # titleFrame that only the collapsed branch computes.
    text = _replace_once(
        text,
        "            titleFrame = CGRect(origin: CGPoint(x: hasStrip ? bandCenteredOrigin(width: titleSize.width, margin: textSideInset) : floorToScreenPixels((width - titleSize.width) / 2.0), y: avatarFrame.maxY + 9.0 + (subtitleSize.height.isZero ? 11.0 : 0.0)), size: titleSize)\n"
        "            \n"
        "            var titleCollapseOffset = titleFrame.midY - statusBarHeight - titleLockOffset\n"
        "            if case .regular = metrics.widthClass, !isSettings, !isMyProfile {\n"
        "                titleCollapseOffset -= 7.0\n"
        "            }\n"
        "            titleOffset = -min(titleCollapseOffset, contentOffset)\n"
        "            titleCollapseFraction = max(0.0, min(1.0, contentOffset / titleCollapseOffset))\n",
        "            titleFrame = CGRect(origin: CGPoint(x: hasStrip ? bandCenteredOrigin(width: titleSize.width, margin: textSideInset) : floorToScreenPixels((width - titleSize.width) / 2.0), y: avatarFrame.maxY + 9.0 + (subtitleSize.height.isZero ? 11.0 : 0.0)), size: titleSize)\n"
        "            \n"
        "            var titleCollapseOffset = titleFrame.midY - statusBarHeight - titleLockOffset\n"
        "            if case .regular = metrics.widthClass, !isSettings, !isMyProfile {\n"
        "                titleCollapseOffset -= 7.0\n"
        "            }\n"
        "            if aorusScrollingHeader {\n"
        "                // AorusGram: the labels travel with the page at full size and stop in the\n"
        "                // bar, as they do over a photo; this fraction now sizes the labels alone\n"
        "                // (the photo keeps its size, see avatarScale). It runs over the last\n"
        "                // stretch before they stop, so the name shrinks into the bar as it\n"
        "                // arrives rather than from the first point the list moves.\n"
        "                titleOffset = -min(titleCollapseOffset, contentOffset)\n"
        "                let aorusDockStretch = max(1.0, min(titleCollapseOffset, 64.0))\n"
        "                titleCollapseFraction = max(0.0, min(1.0, (contentOffset - (titleCollapseOffset - aorusDockStretch)) / aorusDockStretch))\n"
        "            } else {\n"
        "                titleOffset = -min(titleCollapseOffset, contentOffset)\n"
        "                titleCollapseFraction = max(0.0, min(1.0, contentOffset / titleCollapseOffset))\n"
        "            }\n",
        "scrolling header collapse fraction",
    )
    text = _replace_once(
        text,
        "        let titleOffset: CGFloat\n"
        "        let titleCollapseFraction: CGFloat\n",
        "        let titleOffset: CGFloat\n"
        "        let titleCollapseFraction: CGFloat\n"
        "        // Settings is left with the stock header: its avatar is small to begin with and\n"
        "        // there is no photo there worth keeping at full size.\n"
        "        let aorusScrollingHeader = AorusInterfaceV2Run.isEnabled\n"
        "            && !isSettings\n",
        "scrolling header flag",
    )
    # The photo keeps the size it was drawn at and scrolls away with the page: the collapse
    # fraction above sizes the labels alone now. Only on the collapsed header -- over a photo
    # the photo is not sized from these two.
    text = _replace_once(
        text,
        "        avatarScale = 1.0 * (1.0 - titleCollapseFraction) + avatarMinScale * titleCollapseFraction\n"
        "        avatarOffset = apparentTitleLockOffset + 0.0 * (1.0 - titleCollapseFraction) + 10.0 * titleCollapseFraction\n",
        "        if aorusScrollingHeader && !self.isAvatarExpanded {\n"
        "            // AorusGram: the photo is never shrunk into the corner; it slides up behind the\n"
        "            // dynamic island through its clipping node while the labels stop in the bar.\n"
        "            avatarScale = 1.0\n"
        "            avatarOffset = 0.0\n"
        "        } else {\n"
        "            avatarScale = 1.0 * (1.0 - titleCollapseFraction) + avatarMinScale * titleCollapseFraction\n"
        "            avatarOffset = apparentTitleLockOffset + 0.0 * (1.0 - titleCollapseFraction) + 10.0 * titleCollapseFraction\n"
        "        }\n",
        "scrolling header keeps the photo's size",
    )
    # The cover and the gifts around the avatar follow the avatar, which does not shrink.
    old_cover = "avatarTransitionFraction: max(0.0, min(1.0, titleCollapseFraction)),\n"
    if text.count(old_cover) != 2:
        raise RuntimeError(f"InterfaceV2: cover avatar fraction anchor found {text.count(old_cover)} times")
    text = text.replace(
        old_cover,
        "avatarTransitionFraction: (aorusScrollingHeader && !self.isAvatarExpanded) ? 0.0 : max(0.0, min(1.0, titleCollapseFraction)),\n",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: header scrolls at full size; its labels stop in the bar")


def _patch_keep_avatar_expanded(tg: Path) -> None:
    """Keep the photo at full width, and never expand one that is not there.

    Interface 2.0 opens a profile on the photo itself, edge to edge, because that photo is what
    the page under the whole screen takes its colour from: the page continues the colour the
    photo ends in, so the two have to meet. scripts/profile_personalization_patch.py opens the
    header in that state; this pass is what stops the screen from immediately taking it back.

    Eight places take it back, and each is a different reason.

    Telegram collapses the expanded photo as soon as the list scrolls a single point, which is
    what would make the photo snap into the corner on the first touch. It stays expanded and
    simply scrolls away instead -- nothing is pinned and no offset is faked, the header keeps
    the size it was drawn at.

    Four more collapse it to bring the tab strip to the top of the screen: choosing a tab,
    the panes asking for the strip to be expanded, scrolling a selection into view, and the
    controller's own expandTabs. All four already scroll the content afterwards, which is the
    part that was wanted; shrinking the photo as well is what made tapping Media snap it into
    the corner. Each asks the shared test below first.

    The header is built before the peer is loaded, so the flag alone cannot tell whether there
    is a photo to expand, and expanding a profile that has none is what breaks its layout. That
    is corrected on the pass that first learns there is no photo.

    Coming back from the avatar gallery and cancelling an edit both collapse the header
    deliberately, and both have to hand the photo back afterwards, because Interface 2.0 never
    opens on a small one and offers no way back to the big one except dragging.

    And one rule holds over all of them. Telegram collapses the photo whenever the profile is laid
    out in landscape, because its full-width photo does not fit there. Interface 2.0 keeps it open
    in landscape as well, at the height `_patch_landscape_profile` gives a wide screen: collapsing
    left the profile on Telegram's small round photo, turning the phone back expanded it again in
    the middle of the rotation, and iOS lays a backgrounded app out in the other orientation for
    its snapshots, so a profile left in landscape collapsed and expanded behind the reader's back.
    Every layout also restores the photo whenever nothing on the profile wants the small header --
    the same test that guards the collapses above -- so no path, listed here or not, can leave it
    small.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreen.swift"
    text = _read(path, "PeerInfoScreen.swift")
    if "aorusKeepsAvatarExpanded" in text:
        print("InterfaceV2: avatar expansion already patched")
        return
    text = _replace_once(
        text,
        "    fileprivate func resetHeaderExpansion() {\n",
        "    // AorusGram: whether Interface 2.0 is holding this profile's photo at full width right\n"
        "    // now.\n"
        "    //\n"
        "    // Every path that collapses the header on its own initiative has to ask this first, or\n"
        "    // the mode lasts exactly until the first tap on a tab. Editing and an avatar upload are\n"
        "    // excluded because both need the small header to lay their own controls out, a forum\n"
        "    // topic because its header is the topic's and not a peer's, and a peer with no photo\n"
        "    // because there is nothing to hold open -- expanding one is what breaks its layout.\n"
        "    var aorusKeepsAvatarExpandedNow: Bool {\n"
        "        return AorusInterfaceV2Run.isEnabled\n"
        "            && !self.isSettings\n"
        "            && !self.isMediaOnly\n"
        "            && self.chatLocation.threadId == nil\n"
        "            && self.state.updatingAvatar == nil\n"
        "            && !self.state.isEditing\n"
        "            && self.data?.peer?.smallProfileImage != nil\n"
        "    }\n"
        "    \n"
        "    fileprivate func resetHeaderExpansion() {\n",
        "keeps avatar expanded test",
    )
    text = _replace_once(
        text,
        "            } else if offsetY >= 1.0 {\n"
        "                shouldBeExpanded = false\n"
        "                self.canOpenAvatarByDragging = false\n"
        "            }\n",
        "            } else if offsetY >= 1.0 {\n"
        "                // AorusGram: Interface 2.0 keeps the photo at full width for the whole\n"
        "                // scroll instead of shrinking it into the corner on the first point of\n"
        "                // movement. Nothing is pinned and no offsets are faked -- the header just\n"
        "                // keeps the size it already had and scrolls with the content.\n"
        "                if !self.aorusKeepsAvatarExpandedNow {\n"
        "                    shouldBeExpanded = false\n"
        "                }\n"
        "                self.canOpenAvatarByDragging = false\n"
        "            }\n",
        "keep avatar expanded",
    )
    # The four tab-strip collapses. Each is `if <receiver>.headerNode.isAvatarExpanded {` followed by
    # the same spring transition, and they are told apart by their indentation and their receiver --
    # the pane callbacks capture strongSelf, ensurePaneRectVisible and expandTabs are on self.
    for label, receiver, indent in (
        ("current pane", "strongSelf", " " * 16),
        ("expand tabs request", "strongSelf", " " * 12),
        ("pane rect visible", "self", " " * 16),
        ("expand tabs", "self", " " * 8),
    ):
        text = _replace_once(
            text,
            indent + "if " + receiver + ".headerNode.isAvatarExpanded {\n"
            + indent + "    let transition: ContainedViewLayoutTransition = .animated(duration: 0.35, curve: .spring)\n",
            indent + "// AorusGram: bringing the tabs to the top is the scroll below, not this. Under\n"
            + indent + "// Interface 2.0 the photo stays the size it was drawn at and scrolls away with\n"
            + indent + "// the content, so tapping a tab no longer snaps it into the corner.\n"
            + indent + "if " + receiver + ".headerNode.isAvatarExpanded, !" + receiver + ".aorusKeepsAvatarExpandedNow {\n"
            + indent + "    let transition: ContainedViewLayoutTransition = .animated(duration: 0.35, curve: .spring)\n",
            "keep avatar expanded on " + label,
        )
    text = _replace_once(
        text,
        "        self.data = data\n",
        "        self.data = data\n"
        "        // AorusGram: the header opens expanded under Interface 2.0, which is right for a\n"
        "        // peer with a photo and wrong for one without -- and at init, before this peer\n"
        "        // existed, there was no way to tell the two apart. Corrected here, on the pass\n"
        "        // that first learns there is no photo, before it can be laid out that way.\n"
        "        if self.headerNode.isAvatarExpanded, !self.isSettings, !self.isMediaOnly,\n"
        "           AorusInterfaceV2Run.isEnabled,\n"
        "           data.peer?.smallProfileImage == nil {\n"
        "            self.headerNode.ignoreCollapse = true\n"
        "            self.headerNode.updateIsAvatarExpanded(false, transition: .immediate)\n"
        "            self.headerNode.ignoreCollapse = false\n"
        "        }\n",
        "collapse without photo",
    )
    text = _replace_once(
        text,
        "    fileprivate func resetHeaderExpansion() {\n"
        "        if self.headerNode.isAvatarExpanded {\n",
        "    fileprivate func resetHeaderExpansion() {\n"
        "        // AorusGram: returning from the avatar gallery calls this, and under Interface 2.0\n"
        "        // collapsing there would leave the photo small until the user dragged it back --\n"
        "        // the one thing the mode exists to stop. The settings screen still resets, which is\n"
        "        // where the other caller lives.\n"
        "        if self.aorusKeepsAvatarExpandedNow {\n"
        "            return\n"
        "        }\n"
        "        if self.headerNode.isAvatarExpanded {\n",
        "keep avatar expanded after gallery",
    )
    text = _replace_once(
        text,
        "                    strongSelf.state = strongSelf.state.withIsEditing(false).withUpdatingBio(nil).withUpdatingBirthDate(nil).withIsEditingBirthDate(false).withUpdatingNote(nil)\n"
        "                    if let (layout, navigationHeight) = strongSelf.validLayout {\n",
        "                    strongSelf.state = strongSelf.state.withIsEditing(false).withUpdatingBio(nil).withUpdatingBirthDate(nil).withIsEditingBirthDate(false).withUpdatingNote(nil)\n"
        "                    // AorusGram: activateEdit collapsed the photo to make room for the\n"
        "                    // editing header, and leaving edit mode has to put it back. Without this,\n"
        "                    // Edit then Cancel is a way to reach a small-photo profile that Interface\n"
        "                    // 2.0 never opens on and offers no way back from. The state above already\n"
        "                    // reads as not editing, which is what the shared test needs.\n"
        "                    if !strongSelf.headerNode.isAvatarExpanded, strongSelf.aorusKeepsAvatarExpandedNow {\n"
        "                        strongSelf.headerNode.updateIsAvatarExpanded(true, transition: .immediate)\n"
        "                    }\n"
        "                    if let (layout, navigationHeight) = strongSelf.validLayout {\n",
        "re-expand avatar after editing",
    )
    thirteen_two_collapse = (
        "        if self.headerNode.isAvatarExpanded && !peerInfoAvatarExpansionFits(containerSize: layout.size, bottomHeight: self.headerNode.expandedAvatarBottomHeight) {\n"
        "            self.headerNode.updateIsAvatarExpanded(false, transition: transition)\n"
        "        }\n"
    )
    if thirteen_two_collapse in text:
        # Telegram 13.2 collapses the photo wherever the list would not stay on screen below it
        # (peerInfoAvatarExpansionFits): landscape, as before, and a portrait container hardly
        # taller than wide (iPhone Duo unfolded, an iPad's split pane), where the photo took every
        # drag and the profile could not scroll. Interface 2.0 keeps it open on a wide screen at
        # the height its landscape layout gives, and lets the short portrait one collapse.
        text = _replace_once(
            text,
            thirteen_two_collapse,
            "        // AorusGram: Interface 2.0 keeps the photo open on a wide screen too, at the\n"
            "        // height the header gives it there. Telegram's collapse for landscape turned the\n"
            "        // profile into its small round photo, and turning back expanded it again in the\n"
            "        // middle of the rotation; and iOS lays a backgrounded app out in the other\n"
            "        // orientation for its snapshots, so leaving the app in landscape collapsed and\n"
            "        // expanded the header behind the reader's back, leaving it in pieces on return.\n"
            "        let aorusExpansionFits = peerInfoAvatarExpansionFits(containerSize: layout.size, bottomHeight: self.headerNode.expandedAvatarBottomHeight)\n"
            "        let aorusHoldsPhotoOpen = self.aorusKeepsAvatarExpandedNow && (aorusExpansionFits || layout.size.width > layout.size.height)\n"
            "        if self.headerNode.isAvatarExpanded && !aorusExpansionFits && !aorusHoldsPhotoOpen {\n"
            "            self.headerNode.updateIsAvatarExpanded(false, transition: transition)\n"
            "        } else if !self.headerNode.isAvatarExpanded, aorusHoldsPhotoOpen, !self.headerNode.avatarListNode.listContainerNode.galleryEntries.isEmpty {\n"
            "            // AorusGram: Interface 2.0 has no small-photo profile. Asked on every layout,\n"
            "            // which makes it the rule rather than one more exception: whatever collapsed\n"
            "            // the photo, it does not stay collapsed while nothing on the profile needs the\n"
            "            // small header. A photo deleted from the gallery leaves the list empty until\n"
            "            // the peer catches up, and an empty list has nothing to hold open.\n"
            "            self.headerNode.updateIsAvatarExpanded(true, transition: transition)\n"
            "        }\n",
            "restore avatar expansion on layout",
        )
    else:
        text = _replace_once(
            text,
            "        if self.headerNode.isAvatarExpanded && layout.size.width > layout.size.height {\n"
            "            self.headerNode.updateIsAvatarExpanded(false, transition: transition)\n"
            "        }\n",
            "        // AorusGram: Interface 2.0 keeps the photo open on a wide screen too, at the\n"
            "        // height the header gives it there. Telegram's collapse for landscape turned the\n"
            "        // profile into its small round photo, and turning back expanded it again in the\n"
            "        // middle of the rotation; and iOS lays a backgrounded app out in the other\n"
            "        // orientation for its snapshots, so leaving the app in landscape collapsed and\n"
            "        // expanded the header behind the reader's back, leaving it in pieces on return.\n"
            "        if self.headerNode.isAvatarExpanded && layout.size.width > layout.size.height && !self.aorusKeepsAvatarExpandedNow {\n"
            "            self.headerNode.updateIsAvatarExpanded(false, transition: transition)\n"
            "        } else if !self.headerNode.isAvatarExpanded, self.aorusKeepsAvatarExpandedNow, !self.headerNode.avatarListNode.listContainerNode.galleryEntries.isEmpty {\n"
            "            // AorusGram: Interface 2.0 has no small-photo profile. Asked on every layout,\n"
            "            // which makes it the rule rather than one more exception: whatever collapsed\n"
            "            // the photo, it does not stay collapsed while nothing on the profile needs the\n"
            "            // small header. A photo deleted from the gallery leaves the list empty until\n"
            "            // the peer catches up, and an empty list has nothing to hold open.\n"
            "            self.headerNode.updateIsAvatarExpanded(true, transition: transition)\n"
            "        }\n",
            "restore avatar expansion on layout",
        )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: patched avatar expansion")


def _patch_header_glass_merge(tg: Path) -> None:
    """Let the header's other glass merge with the buttons too: the music capsule, the wallet balance.

    The buttons flow into each other because they share one glass container (see
    `_patch_action_buttons_merge`). The music capsule under the row and the wallet balance above it
    were panes of their own, laid straight in the header, so a button stretched towards either slid
    under it instead. They now live in the same container, with every frame they are given still
    worked out in the header's coordinates and put into the container's -- which sits at the buttons
    row -- on the way in. A capsule that has to change hosts (the container is made with the first
    button) takes its frame at once instead of animating from a place in the other host.

    The music capsule now sits six points below the row at least, the container's spacing, so it
    stands apart at rest and only a button pulled into it merges with it. The balance row is further
    away than that already.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    text = _read(path, "PeerInfoHeaderNode.swift")
    if "aorusHostHeaderGlass" in text:
        print("InterfaceV2: header glass already merges with the buttons")
        return
    text = _replace_once(
        text,
        "    private func aorusButtonsGlassContainer() -> GlassBackgroundContainerView? {\n",
        "    /// AorusGram: the header's other glass (the music capsule, the wallet balance) goes in the\n"
        "    /// buttons' glass container too where there is one, so a button stretched into it merges\n"
        "    /// with it. Returns whether the view changed hosts.\n"
        "    @discardableResult\n"
        "    private func aorusHostHeaderGlass(_ view: UIView) -> Bool {\n"
        "        let host: UIView = self.aorusButtonsGlassContainerView?.contentView ?? self.regularContentNode.view\n"
        "        guard view.superview !== host else {\n"
        "            return false\n"
        "        }\n"
        "        host.addSubview(view)\n"
        "        return true\n"
        "    }\n"
        "\n"
        "    /// A frame worked out in the header's coordinates, in the coordinates of the view's host:\n"
        "    /// the glass container sits at the buttons row, whose frame is set before the capsules'.\n"
        "    private func aorusHeaderGlassFrame(_ frame: CGRect, of view: UIView) -> CGRect {\n"
        "        guard let container = self.aorusButtonsGlassContainerView, view.superview === container.contentView else {\n"
        "            return frame\n"
        "        }\n"
        "        let origin = self.buttonsContainerNode.frame.origin\n"
        "        return frame.offsetBy(dx: -origin.x, dy: -origin.y)\n"
        "    }\n"
        "\n"
        "    private func aorusButtonsGlassContainer() -> GlassBackgroundContainerView? {\n",
        "header glass helpers",
    )
    text = _replace_once(
        text,
        "                        if self.aorusMusicCapsule.superview == nil {\n"
        "                            self.aorusMusicCapsule.isUserInteractionEnabled = true\n"
        "                            self.regularContentNode.view.addSubview(self.aorusMusicCapsule)\n"
        "                        }\n",
        "                        if self.aorusMusicCapsule.superview == nil {\n"
        "                            self.aorusMusicCapsule.isUserInteractionEnabled = true\n"
        "                        }\n"
        "                        let aorusMusicMoved = self.aorusHostHeaderGlass(self.aorusMusicCapsule)\n",
        "music capsule host",
    )
    text = _replace_once(
        text,
        "                        if additive {\n"
        "                            musicTransition.updateFrameAdditiveToCenter(view: self.aorusMusicCapsule, frame: aorusCapsuleFrame)\n"
        "                        } else {\n"
        "                            musicTransition.updateFrame(view: self.aorusMusicCapsule, frame: aorusCapsuleFrame)\n"
        "                        }\n",
        "                        let aorusMusicGlassFrame = self.aorusHeaderGlassFrame(aorusCapsuleFrame, of: self.aorusMusicCapsule)\n"
        "                        if aorusMusicMoved {\n"
        "                            ContainedViewLayoutTransition.immediate.updateFrame(view: self.aorusMusicCapsule, frame: aorusMusicGlassFrame)\n"
        "                        } else if additive {\n"
        "                            musicTransition.updateFrameAdditiveToCenter(view: self.aorusMusicCapsule, frame: aorusMusicGlassFrame)\n"
        "                        } else {\n"
        "                            musicTransition.updateFrame(view: self.aorusMusicCapsule, frame: aorusMusicGlassFrame)\n"
        "                        }\n",
        "music capsule frame",
    )
    text = _replace_once(
        text,
        "                    if aorusCapsule.superview == nil {\n"
        "                        ContainedViewLayoutTransition.immediate.updateFrame(view: aorusCapsule, frame: balanceFrame)\n"
        "                        self.regularContentNode.view.addSubview(aorusCapsule)\n"
        "                        if transition.isAnimated {\n"
        "                            aorusCapsule.layer.animateAlpha(from: 0.0, to: 1.0, duration: 0.2)\n"
        "                        }\n"
        "                    } else if additive {\n"
        "                        transition.updateFrameAdditiveToCenter(view: aorusCapsule, frame: balanceFrame)\n"
        "                    } else {\n"
        "                        transition.updateFrame(view: aorusCapsule, frame: balanceFrame)\n"
        "                    }\n",
        "                    let aorusBalanceIsNew = aorusCapsule.superview == nil\n"
        "                    let aorusBalanceMoved = self.aorusHostHeaderGlass(aorusCapsule)\n"
        "                    let aorusBalanceGlassFrame = self.aorusHeaderGlassFrame(balanceFrame, of: aorusCapsule)\n"
        "                    if aorusBalanceIsNew {\n"
        "                        ContainedViewLayoutTransition.immediate.updateFrame(view: aorusCapsule, frame: aorusBalanceGlassFrame)\n"
        "                        if transition.isAnimated {\n"
        "                            aorusCapsule.layer.animateAlpha(from: 0.0, to: 1.0, duration: 0.2)\n"
        "                        }\n"
        "                    } else if aorusBalanceMoved {\n"
        "                        ContainedViewLayoutTransition.immediate.updateFrame(view: aorusCapsule, frame: aorusBalanceGlassFrame)\n"
        "                    } else if additive {\n"
        "                        transition.updateFrameAdditiveToCenter(view: aorusCapsule, frame: aorusBalanceGlassFrame)\n"
        "                    } else {\n"
        "                        transition.updateFrame(view: aorusCapsule, frame: aorusBalanceGlassFrame)\n"
        "                    }\n",
        "balance capsule host and frame",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: music capsule and balance merge with the buttons' glass")


def _patch_action_buttons_merge(tg: Path) -> None:
    """Let the profile's glass buttons flow into each other when one is pulled towards the next.

    Each button under Interface 2.0 is its own pane of liquid glass, which stretches towards a finger
    that holds and drags it. Stretched far enough it reached the button beside it and slid over or
    under it, two panes overlapping, where iOS's own controls -- the Phone app's call and video
    buttons -- run into one another and merge into a single drop of glass. That is a property of
    the glass, not of the buttons: panes merge when they share a glass container
    (`UIGlassContainerEffect`, `GlassBackgroundContainerView` in Telegram) and come within its
    spacing of each other.

    So under Interface 2.0, where the system draws the glass and merges it, the row's buttons are
    laid inside one such container. Each keeps its own pane, its content inside the pane and its
    own tap, long press and stretch -- the button views move as they are, so nothing about how a
    touch reaches them changes. The spacing is six points against the row's eight: at rest every
    button stands apart, and only one pulled towards its neighbour flows into it, and back out as
    it springs home.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    text = _read(path, "PeerInfoHeaderNode.swift")
    if "aorusButtonsGlassContainer" in text:
        print("InterfaceV2: action buttons already merge")
        return
    text = _replace_once(
        text,
        "    let buttonsContainerNode: SparseNode\n",
        "    let buttonsContainerNode: SparseNode\n"
        "    /// AorusGram: the one glass container the row's buttons are laid in under Interface 2.0, so\n"
        "    /// that a button stretched into its neighbour merges with it. Nil until the first button,\n"
        "    /// and where the system draws no glass that merges.\n"
        "    private var aorusButtonsGlassContainerView: GlassBackgroundContainerView?\n"
        "\n"
        "    private func aorusButtonsGlassContainer() -> GlassBackgroundContainerView? {\n"
        "        guard AorusInterfaceV2Run.isEnabled, GlassBackgroundContainerView.mergesShapes else {\n"
        "            return nil\n"
        "        }\n"
        "        if let current = self.aorusButtonsGlassContainerView {\n"
        "            return current\n"
        "        }\n"
        "        let container = GlassBackgroundContainerView(spacing: 6.0)\n"
        "        self.buttonsContainerNode.view.insertSubview(container, aboveSubview: self.buttonsBackgroundNode.view)\n"
        "        self.aorusButtonsGlassContainerView = container\n"
        "        return container\n"
        "    }\n",
        "action buttons glass container",
    )
    text = _replace_once(
        text,
        "                self.buttonNodes[buttonKey] = buttonNode\n"
        "                self.buttonsContainerNode.addSubnode(buttonNode)\n"
        "                self.buttonsMaskView.addSubview(buttonNode.backgroundContainerView)\n",
        "                self.buttonNodes[buttonKey] = buttonNode\n"
        "                // AorusGram: in the row's glass container under Interface 2.0, where it merges\n"
        "                // with a neighbour it is stretched into. The view moves, the node and its\n"
        "                // touches stay as they are; removal takes the view out either way.\n"
        "                if let aorusGlassContainer = self.aorusButtonsGlassContainer() {\n"
        "                    aorusGlassContainer.contentView.addSubview(buttonNode.view)\n"
        "                } else {\n"
        "                    self.buttonsContainerNode.addSubnode(buttonNode)\n"
        "                }\n"
        "                self.buttonsMaskView.addSubview(buttonNode.backgroundContainerView)\n",
        "action buttons into the glass container",
    )
    text = _replace_once(
        text,
        "        transition.updateFrameAdditive(node: self.buttonsContainerNode, frame: CGRect(origin: CGPoint(x: 0.0, y: apparentBackgroundHeight - backgroundHeight), size: CGSize(width: width, height: 1000.0)))\n",
        "        transition.updateFrameAdditive(node: self.buttonsContainerNode, frame: CGRect(origin: CGPoint(x: 0.0, y: apparentBackgroundHeight - backgroundHeight), size: CGSize(width: width, height: 1000.0)))\n"
        "        if let aorusGlassContainer = self.aorusButtonsGlassContainerView {\n"
        "            // The container is the row's own coordinates: the buttons' frames are set in it\n"
        "            // exactly as they were set in the row.\n"
        "            let aorusContainerSize = CGSize(width: width, height: 1000.0)\n"
        "            if aorusGlassContainer.frame.size != aorusContainerSize {\n"
        "                aorusGlassContainer.frame = CGRect(origin: CGPoint(), size: aorusContainerSize)\n"
        "            }\n"
        "            aorusGlassContainer.update(size: aorusContainerSize, isDark: AorusGlassPane.profilePageIsDark, transition: .immediate)\n"
        "        }\n",
        "action buttons glass container frame",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: action buttons merge as liquid glass")


def _patch_landscape_profile(tg: Path) -> None:
    """Lay the open header out for a wide screen, and settle the profile on return.

    Interface 2.0 keeps the header open in landscape (`_patch_keep_avatar_expanded`). Telegram sizes
    the open photo square, up to the screen's height less the 61 points it leaves for the page,
    and adds the room for the name and the buttons under it -- which on a phone turned on its side
    is taller than the screen, so the buttons and the page fell below its bottom edge.

    A phone on its side shows no photo at all: a band cut out of a square photo is neither the
    photo nor a page. The open header there is only as tall as the name under the navigation
    buttons and the header's buttons under it, on the page the photo gave the profile, and the
    photo is faded out and takes no touches. Turning back to tall lays the photo out where it ends
    at once, while it is still invisible, and fades it in over the second half of the turn, so it
    never shows as a band growing into a square. Turning to wide fades it out over the first half.
    A tablet keeps the photo, capped so that it, the buttons under it and a strip of the page fit.
    A tall screen reaches neither, and nothing changes there.

    And the profile is laid out once more, at once, when the app comes back to the foreground.
    iOS lays a backgrounded app out in other orientations for its snapshots, and those layouts are
    animated: one cut short by the app being suspended can leave the header between two of them.
    The layout the screen actually has puts every piece back where it belongs.
    """
    header_path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    header = _read(header_path, "PeerInfoHeaderNode.swift")
    if "aorusWideHeaderControls" not in header:
        # Telegram 13.2 works the expanded photo's height out in one formula with the title and
        # buttons' part added (peerInfoExpandedAvatarHeight). Interface 2.0 sizes the photo's
        # own part, so it takes the formula without that part and adds it after, as 13.1.1 did.
        thirteen_two_height = "        let expandedAvatarListHeight = peerInfoExpandedAvatarHeight(containerSize: CGSize(width: width, height: containerHeight), bottomHeight: self.expandedAvatarBottomHeight)\n"
        if thirteen_two_height in header:
            header = header.replace(
                thirteen_two_height,
                "        // AorusGram: the photo's own part; the title and buttons' part is added below.\n"
                "        let expandedAvatarControlsHeight: CGFloat = 61.0\n"
                "        var expandedAvatarListHeight = min(width, containerHeight - expandedAvatarControlsHeight)\n",
                1,
            )
            aorus_height_tail = "        expandedAvatarListHeight += self.expandedAvatarBottomHeight\n"
        else:
            aorus_height_tail = ""
        header = _replace_once(
            header,
            "        var expandedAvatarListHeight = min(width, containerHeight - expandedAvatarControlsHeight)\n",
            "        var expandedAvatarListHeight = min(width, containerHeight - expandedAvatarControlsHeight)\n"
            "        // AorusGram: the header stays open on a wide screen under Interface 2.0. A phone on\n"
            "        // its side shows no photo: the open header is the name, just under the navigation\n"
            "        // buttons, and the header's buttons under it -- the slot is sized so that the name,\n"
            "        // which sits 43 points (my profile: -2) above the slot's end less the music, starts\n"
            "        // there. A tablet keeps the photo, capped so that it, the name and buttons added\n"
            "        // under it below and a strip of the page fit. A tall screen reaches neither.\n"
            "        let aorusWideHeader = AorusInterfaceV2Run.isEnabled && !self.isSettings && width > containerHeight\n"
            "        let aorusPhotolessHeader = aorusWideHeader && deviceMetrics.type != .tablet\n"
            "        if aorusPhotolessHeader {\n"
            "            expandedAvatarListHeight = navigationHeight + 4.0 + (self.isMyProfile ? -2.0 : 43.0) + bottomInset\n"
            "        } else if aorusWideHeader {\n"
            "            let aorusWideHeaderControls: CGFloat = self.isMyProfile ? 60.0 : 98.0\n"
            "            expandedAvatarListHeight = min(expandedAvatarListHeight, max(160.0, containerHeight - expandedAvatarControlsHeight - aorusWideHeaderControls))\n"
            "        }\n" + aorus_height_tail,
            "wide header photo height",
        )
        header = _replace_once(
            header,
            "        self.avatarListNode.listContainerNode.update(size: expandedAvatarListSize, peer: peer, isExpanded: self.isAvatarExpanded, transition: transition)\n",
            "        self.avatarListNode.listContainerNode.update(size: expandedAvatarListSize, peer: peer, isExpanded: self.isAvatarExpanded, transition: transition)\n"
            "        // AorusGram: no photo on a phone on its side (see the slot's height above). Hidden\n"
            "        // by its alpha, which also keeps it from taking a touch. Coming back, the photo is\n"
            "        // laid out where it ends at once, while it is still invisible, and fades in over the\n"
            "        // second half of the turn: animated with the turn, a band of the photo grew into a\n"
            "        // square on screen. Going, it fades out over the first half.\n"
            "        let aorusPhotoAlpha: CGFloat = aorusPhotolessHeader && self.isAvatarExpanded ? 0.0 : 1.0\n"
            "        if self.avatarListNode.alpha != aorusPhotoAlpha {\n"
            "            if case let .animated(duration, _) = transition {\n"
            "                if aorusPhotoAlpha > 0.0 && self.isAvatarExpanded {\n"
            "                    func aorusSettle(_ layer: CALayer) {\n"
            "                        layer.removeAllAnimations()\n"
            "                        layer.sublayers?.forEach(aorusSettle)\n"
            "                    }\n"
            "                    aorusSettle(self.avatarListNode.layer)\n"
            "                    ContainedViewLayoutTransition.animated(duration: duration * 0.6, curve: .easeInOut).updateAlpha(node: self.avatarListNode, alpha: aorusPhotoAlpha, delay: duration * 0.4)\n"
            "                } else {\n"
            "                    ContainedViewLayoutTransition.animated(duration: duration * 0.5, curve: .easeInOut).updateAlpha(node: self.avatarListNode, alpha: aorusPhotoAlpha)\n"
            "                }\n"
            "            } else {\n"
            "                self.avatarListNode.alpha = aorusPhotoAlpha\n"
            "            }\n"
            "        }\n",
            "photoless wide header",
        )
        # The cover goes with the photo. A profile with a colour of its own or a collectible gift
        # draws Telegram's cover under the header, and while the photo is there the photo hides
        # it; on a phone on its side the photo was faded out and left the cover standing over the
        # top of the page, in the profile's premium colour, where every other profile shows the
        # page the photo gave it. Same alpha, same timing as the photo's, so turning back never
        # shows the cover through a photo that is still fading in.
        header = _replace_once(
            header,
            "        if let backgroundCoverView = self.backgroundCover.view as? PeerInfoCoverComponent.View {\n"
            "            if backgroundCoverView.superview == nil {\n"
            "                self.backgroundBannerView.addSubview(backgroundCoverView)\n"
            "            }\n",
            "        if let backgroundCoverView = self.backgroundCover.view as? PeerInfoCoverComponent.View {\n"
            "            if backgroundCoverView.superview == nil {\n"
            "                self.backgroundBannerView.addSubview(backgroundCoverView)\n"
            "                backgroundCoverView.alpha = aorusPhotoAlpha\n"
            "            }\n"
            "            if backgroundCoverView.alpha != aorusPhotoAlpha {\n"
            "                if case let .animated(duration, _) = transition {\n"
            "                    let aorusFadesIn = aorusPhotoAlpha > 0.0 && self.isAvatarExpanded\n"
            "                    UIView.animate(withDuration: duration * (aorusFadesIn ? 0.6 : 0.5), delay: aorusFadesIn ? duration * 0.4 : 0.0, options: [.beginFromCurrentState, .curveEaseInOut], animations: {\n"
            "                        backgroundCoverView.alpha = aorusPhotoAlpha\n"
            "                    })\n"
            "                } else {\n"
            "                    backgroundCoverView.alpha = aorusPhotoAlpha\n"
            "                }\n"
            "            }\n",
            "photoless wide header cover",
        )
        # The label under a photo someone else set is hit-tested by its own frame; it is part of
        # the photo, and takes no touch while the photo is hidden.
        header = _replace_once(
            header,
            "        if self.avatarListNode.listContainerNode.setByYouNode.alpha > 0.0, setByFrame.contains(point) {\n",
            "        if self.avatarListNode.listContainerNode.setByYouNode.alpha > 0.0, self.avatarListNode.alpha > 0.0, setByFrame.contains(point) {\n",
            "photoless header label touches",
        )
        header_path.write_text(header, encoding="utf-8")
    screen_path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreen.swift"
    screen = _read(screen_path, "PeerInfoScreen.swift")
    if "aorusForegroundObserver" not in screen:
        # Beside the lines the plugin pass anchors on later, never across them.
        screen = _replace_once(
            screen,
            "    private(set) var validLayout: (ContainerViewLayout, CGFloat)?\n",
            "    private var aorusForegroundObserver: NSObjectProtocol?\n"
            "    private(set) var validLayout: (ContainerViewLayout, CGFloat)?\n",
            "foreground observer storage",
        )
        screen = _replace_once(
            screen,
            "        self.autoTranslateDisposable?.dispose()\n"
            "    }\n"
            "    \n"
            "    override func didLoad() {\n",
            "        self.autoTranslateDisposable?.dispose()\n"
            "        if let aorusForegroundObserver = self.aorusForegroundObserver {\n"
            "            NotificationCenter.default.removeObserver(aorusForegroundObserver)\n"
            "        }\n"
            "    }\n"
            "    \n"
            "    override func didLoad() {\n",
            "foreground observer teardown",
        )
        screen = _replace_once(
            screen,
            "                return strongSelf.state.isEditing\n"
            "            } else {\n"
            "                return false\n"
            "            }\n"
            "        }\n"
            "    }\n",
            "                return strongSelf.state.isEditing\n"
            "            } else {\n"
            "                return false\n"
            "            }\n"
            "        }\n"
            "        \n"
            "        // AorusGram: back from the background, the profile is laid out at once at the\n"
            "        // size it has. iOS lays a backgrounded app out in other orientations for its\n"
            "        // snapshots, and an animated layout cut short by the suspension can leave the\n"
            "        // header between two of them.\n"
            "        if AorusInterfaceV2Run.isEnabled && !self.isSettings {\n"
            "            self.aorusForegroundObserver = NotificationCenter.default.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in\n"
            "                guard let self, let (layout, navigationHeight) = self.validLayout else {\n"
            "                    return\n"
            "                }\n"
            "                self.containerLayoutUpdated(layout: layout, navigationHeight: navigationHeight, transition: .immediate)\n"
            "            }\n"
            "        }\n"
            "    }\n",
            "foreground settle",
        )
        screen_path.write_text(screen, encoding="utf-8")
    if "aorusMenuStaysOnScreen" not in screen:
        # A menu that does not fit under its button scrolls the whole menu scene up to show its
        # end; on a phone on its side, a screen as short as a menu, that carried the profile's
        # menus away from their buttons and off the top. A list menu is never shorter than its
        # rows, so holding it under the button does not help: it slides up over the button until
        # its end is on screen instead (`_patch_menus_on_screen`).
        screen = _replace_once(
            screen,
            "final class PeerInfoContextReferenceContentSource: ContextReferenceContentSource {\n"
            "    private let controller: ViewController\n"
            "    private let sourceView: UIView\n",
            "final class PeerInfoContextReferenceContentSource: ContextReferenceContentSource {\n"
            "    private let controller: ViewController\n"
            "    private let sourceView: UIView\n"
            "    \n"
            "    // AorusGram: a menu that does not fit under its button scrolls the whole menu scene\n"
            "    // up to show its end. On a phone on its side the screen is as short as a menu, and\n"
            "    // the profile's menus went off towards the top, away from their buttons. On a wide\n"
            "    // screen a menu slides up over its button until its end is on screen instead.\n"
            "    var aorusKeepsActionsOnScreen: Bool {\n"
            "        guard AorusInterfaceV2Run.isEnabled, let window = self.sourceView.window else {\n"
            "            return false\n"
            "        }\n"
            "        let aorusMenuStaysOnScreen = window.bounds.width > window.bounds.height\n"
            "        return aorusMenuStaysOnScreen\n"
            "    }\n",
            "menus stay on screen",
        )
        screen_path.write_text(screen, encoding="utf-8")
    print("InterfaceV2: profile laid out for a wide screen")


def _patch_menus_on_screen(tg: Path) -> None:
    """Let a context menu's source keep the menu on screen, as a system menu stays.

    A menu that does not fit under its source makes Telegram's context controller scroll the
    whole menu scene up by what is left over, so that the menu's end shows. A list menu is as
    tall as its rows whatever the room, so on a short screen -- a phone on its side -- that
    carried the start of the menu and its source off the top. A source can now ask for its menu
    to slide up over the source instead, until its end is on screen, the way an iOS menu sits;
    one taller than the screen starts at the top and scrolls from there. Nothing asks for it
    but the profile's own menus on a wide screen, so every other menu keeps Telegram's placement.
    """
    path = tg / "submodules/ContextUI/Sources/ContextController.swift"
    text = _read(path, "ContextController.swift")
    if "aorusKeepsActionsOnScreen" not in text:
        text = _replace_once(
            text,
            "public protocol ContextReferenceContentSource: AnyObject {\n"
            "    var keepInPlace: Bool { get }\n"
            "    var shouldBeDismissed: Signal<Bool, NoError> { get }\n"
            "    var forceDisplayBelowKeyboard: Bool { get }\n",
            "public protocol ContextReferenceContentSource: AnyObject {\n"
            "    var keepInPlace: Bool { get }\n"
            "    var shouldBeDismissed: Signal<Bool, NoError> { get }\n"
            "    var forceDisplayBelowKeyboard: Bool { get }\n"
            "    // AorusGram: the menu slides over its source to stay on screen rather than the\n"
            "    // menu scene scrolling up to show its end.\n"
            "    var aorusKeepsActionsOnScreen: Bool { get }\n",
            "menu on screen requirement",
        )
        text = _replace_once(
            text,
            "public extension ContextReferenceContentSource {\n"
            "    var keepInPlace: Bool {\n"
            "        return false\n"
            "    }\n",
            "public extension ContextReferenceContentSource {\n"
            "    var keepInPlace: Bool {\n"
            "        return false\n"
            "    }\n"
            "    \n"
            "    var aorusKeepsActionsOnScreen: Bool {\n"
            "        return false\n"
            "    }\n",
            "menu on screen default",
        )
        path.write_text(text, encoding="utf-8")
    path = tg / "submodules/TelegramUI/Components/ContextControllerImpl/Sources/ContextControllerExtractedPresentationNode.swift"
    text = _read(path, "ContextControllerExtractedPresentationNode.swift")
    if "aorusKeepsActionsOnScreen" not in text:
        text = _replace_once(
            text,
            "                if stripLeft > 0.0, actionsFrame.minX < stripLeft + actionsEdgeInset {\n"
            "                    actionsFrame.origin.x = stripLeft + actionsEdgeInset\n"
            "                }\n"
            "            }\n"
            "            \n"
            "            var additionalActionsFrame: CGRect\n",
            "                if stripLeft > 0.0, actionsFrame.minX < stripLeft + actionsEdgeInset {\n"
            "                    actionsFrame.origin.x = stripLeft + actionsEdgeInset\n"
            "                }\n"
            "            }\n"
            "            // AorusGram: a menu whose source asks to stay on screen slides up over the\n"
            "            // source until its end is on screen, as a system menu does, instead of the\n"
            "            // whole scene scrolling up and taking the start of the menu off the top. One\n"
            "            // taller than the screen starts at the top and scrolls from there (below).\n"
            "            var aorusKeepsActionsOnScreen = false\n"
            "            if morphMenuAnchor == nil, case let .reference(reference) = self.source, reference.aorusKeepsActionsOnScreen {\n"
            "                aorusKeepsActionsOnScreen = true\n"
            "                let aorusBottomLimit = layout.size.height - bottomInset - layout.intrinsicInsets.bottom\n"
            "                actionsFrame.origin.y = max(contentTopInset, min(actionsFrame.origin.y, aorusBottomLimit - totalActionsHeight))\n"
            "            }\n"
            "            \n"
            "            var additionalActionsFrame: CGRect\n",
            "menu slides onto the screen",
        )
        text = _replace_once(
            text,
            "            defaultScrollY = contentSize.height - layout.size.height\n"
            "            if defaultScrollY < 0.0 {\n"
            "                defaultScrollY = 0.0\n"
            "            }\n",
            "            defaultScrollY = contentSize.height - layout.size.height\n"
            "            if defaultScrollY < 0.0 {\n"
            "                defaultScrollY = 0.0\n"
            "            }\n"
            "            if aorusKeepsActionsOnScreen {\n"
            "                // AorusGram: a menu taller than the screen opens at its start.\n"
            "                defaultScrollY = 0.0\n"
            "            }\n",
            "tall menu opens at its start",
        )
        path.write_text(text, encoding="utf-8")
    print("InterfaceV2: a source can keep its menu on screen")


def _patch_undo_glass(tg: Path) -> None:
    """Make every toast in the app a pane of system glass.

    Telegram shows all of them through one node: the archive pill, "Link copied", the fork's own
    "restart required". It fills that pill with the tab bar's colour and lays a dark blur over it,
    which is the look Interface 2.0 replaces. `effectView` is already typed as a plain UIView, so
    the glass goes in as that view and the panel's own colour steps aside -- the layout, the
    corner radius, the timer and the action button are all untouched. Every label in this node is
    white, so the pane is dark in both themes: clear glass on the dark one, and on the light one a
    pane with a dark tint of its own, because clear glass over a white screen is white.
    """
    path = tg / "submodules/UndoUI/Sources/UndoOverlayControllerNode.swift"
    text = _read(path, "UndoOverlayControllerNode.swift")
    if "aorusGlassToast" in text:
        print("InterfaceV2: toasts already glass")
        return
    if _GLASS_IMPORT not in text:
        text = _replace_once(text, "import Display\n", "import Display\n" + _GLASS_IMPORT, "toast glass import")
    text = _replace_once(
        text,
        "        if presentationData.theme.overallDarkAppearance && !(self.appearance?.isBlurred == true) {\n"
        "            self.panelNode.backgroundColor = presentationData.theme.rootController.tabBar.backgroundColor\n"
        "        } else {\n"
        "            self.panelNode.backgroundColor = .clear\n"
        "        }\n",
        "        // AorusGram: the glass is the material under Interface 2.0, so the panel's own\n"
        "        // fill would sit on top of it and flatten it back into a tinted card. With the\n"
        "        // glass turned off in AorusGram's settings there is no material to stand on, and\n"
        "        // the toast keeps Telegram's own dark panel under its white labels.\n"
        "        let aorusGlassToast = AorusInterfaceV2Run.isEnabled && ((UserDefaults.standard.object(forKey: \"aorusgram_feature_glass_ui\") as? Bool) ?? true)\n"
        "        if aorusGlassToast {\n"
        "            self.panelNode.backgroundColor = .clear\n"
        "        } else if presentationData.theme.overallDarkAppearance && !(self.appearance?.isBlurred == true) {\n"
        "            self.panelNode.backgroundColor = presentationData.theme.rootController.tabBar.backgroundColor\n"
        "        } else {\n"
        "            self.panelNode.backgroundColor = .clear\n"
        "        }\n",
        "toast panel colour",
    )
    text = _replace_once(
        text,
        "        self.effectView = UIVisualEffectView(effect: UIBlurEffect(style: .dark))\n",
        "        if aorusGlassToast {\n"
        "            let glassView = GlassBackgroundView(frame: CGRect())\n"
        "            glassView.isUserInteractionEnabled = false\n"
        "            self.effectView = glassView\n"
        "        } else {\n"
        "            self.effectView = UIVisualEffectView(effect: UIBlurEffect(style: .dark))\n"
        "        }\n",
        "toast effect view",
    )
    text = _replace_once(
        text,
        "        self.effectView.frame = CGRect(x: 0.0, y: 0.0, width: panelWidth, height: contentHeight)\n",
        "        self.effectView.frame = CGRect(x: 0.0, y: 0.0, width: panelWidth, height: contentHeight)\n"
        "        if let aorusGlassView = self.effectView as? GlassBackgroundView {\n"
        "            // A toast is dark in both themes, as Telegram draws it, because its labels are\n"
        "            // white: clear glass on the dark side, whatever the theme is.\n"
        "            aorusGlassView.update(\n"
        "                size: CGSize(width: panelWidth, height: contentHeight),\n"
        "                cornerRadius: min(25.0, contentHeight * 0.5),\n"
        "                isDark: true,\n"
        "                tintColor: GlassBackgroundView.TintColor(kind: .clear),\n"
        "                isInteractive: false,\n"
        "                isVisible: true,\n"
        "                transition: .immediate\n"
        "            )\n"
        "        }\n",
        "toast effect frame",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: made the toasts glass")


def _patch_header_button_set(tg: Path) -> None:
    """Always four buttons in a profile header, whatever the peer is.

    Telegram's count swings between two and five: a bot loses the call button and gains "stop",
    a channel trades search for a leave button, a support account has no overflow menu at all.
    A row of glass circles only reads as a row when it is the same row in every profile, so
    Interface 2.0 fixes it at four -- one action, mute, search, more -- and lets the overflow
    menu carry whatever the peer's own list would have added, which is where the stock header
    already puts everything it cannot fit.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoData/Sources/PeerInfoData.swift"
    if not path.is_file():
        path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoData.swift"
    text = _read(path, "PeerInfoData.swift")
    if "aorusForcedButtons" in text:
        print("InterfaceV2: header button set already fixed at four")
        return
    if "import Display\n" not in text:
        text = _replace_once(text, "import UIKit\n", "import UIKit\nimport Display\n", "peer info data display import")
    # Which peers have no messages at all, written by the header and read by the button set.
    #
    # `peerInfoHeaderButtons` is a free function over a peer and its cached data, and neither
    # of those knows whether a conversation exists. Threading an argument through would touch
    # three call sites for a fact only one of them can supply, so the header -- which has the
    # account context and is already laying itself out -- publishes it here instead. Main
    # thread only, because that is the only thread either side runs on.
    header_fn_13_5 = "public func peerInfoHeaderButtons(peer: EnginePeer?"
    header_fn_old = "func peerInfoHeaderButtons(peer: EnginePeer?"
    header_fn = header_fn_13_5 if header_fn_13_5 in text else header_fn_old
    text = _replace_once(
        text,
        header_fn,
        "public enum AorusEmptyChatRegistry {\n"
        "    private static var emptyPeerIds = Set<EnginePeer.Id>()\n"
        "\n"
        "    public static func isEmpty(_ peerId: EnginePeer.Id) -> Bool {\n"
        "        return AorusEmptyChatRegistry.emptyPeerIds.contains(peerId)\n"
        "    }\n"
        "\n"
        "    /// Returns true when this is news, so the caller can ask for the header to be laid\n"
        "    /// out again and only then.\n"
        "    @discardableResult\n"
        "    public static func set(_ isEmpty: Bool, for peerId: EnginePeer.Id) -> Bool {\n"
        "        if isEmpty {\n"
        "            return AorusEmptyChatRegistry.emptyPeerIds.insert(peerId).inserted\n"
        "        }\n"
        "        return AorusEmptyChatRegistry.emptyPeerIds.remove(peerId) != nil\n"
        "    }\n"
        "}\n"
        "\n"
        + header_fn,
        "empty chat registry",
    )
    text = _replace_once(
        text,
        "        result.append(.mute)\n"
        "        result.append(.search)\n"
        "        result.append(.more)\n"
        "    }\n"
        "    \n"
        "    return result\n"
        "}\n",
        "        result.append(.mute)\n"
        "        result.append(.search)\n"
        "        result.append(.more)\n"
        "    }\n"
        "    \n"
        "    // AorusGram: Interface 2.0 shows the same four buttons in every profile, bots and\n"
        "    // channels included. The leading one is whichever action the peer actually supports,\n"
        "    // so a user with calls gets the phone and a channel gets its chat; the other three are\n"
        "    // supported by every peer kind. An empty result is left alone -- that is a peer with no\n"
        "    // header buttons at all, not one with too few.\n"
        "    if AorusInterfaceV2Run.isEnabled, threadInfo == nil, !result.isEmpty {\n"
        "        var aorusForcedButtons: [PeerInfoHeaderButtonKey] = []\n"
        "        // A conversation with nothing in it leads the row with the way into it. Search is\n"
        "        // what it replaces, because searching no messages is the one button here that\n"
        "        // cannot do anything -- and writing the first message is what the profile of\n"
        "        // someone you have never spoken to is for. The row becomes Message, Call, Mute,\n"
        "        // More; it is still four, still in the order the other profiles use.\n"
        "        let aorusIsEmptyChat = peer.flatMap({ AorusEmptyChatRegistry.isEmpty($0.id) }) ?? false\n"
        "        if aorusIsEmptyChat {\n"
        "            aorusForcedButtons.append(.message)\n"
        "        }\n"
        "        for candidate in [PeerInfoHeaderButtonKey.call, .voiceChat, .message, .discussion] {\n"
        "            if result.contains(candidate), !aorusForcedButtons.contains(candidate) {\n"
        "                aorusForcedButtons.append(candidate)\n"
        "                break\n"
        "            }\n"
        "        }\n"
        "        if aorusForcedButtons.isEmpty {\n"
        "            // Opening the chat: the one action that means something for every peer, and the\n"
        "            // fallback for a bot or a deleted account whose own list offered nothing else.\n"
        "            aorusForcedButtons.append(.message)\n"
        "        }\n"
        "        aorusForcedButtons.append(.mute)\n"
        "        // Search stays unless it was the thing traded away for Message. A peer whose own\n"
        "        // list offered no second action keeps it regardless, so the row is never three.\n"
        "        if !aorusIsEmptyChat || aorusForcedButtons.count < 3 {\n"
        "            aorusForcedButtons.append(.search)\n"
        "        }\n"
        "        aorusForcedButtons.append(.more)\n"
        "        return aorusForcedButtons\n"
        "    }\n"
        "    \n"
        "    return result\n"
        "}\n",
        "four header buttons",
    )
    path.write_text(text, encoding="utf-8")

    # And the side that fills the registry. The header owns an account context and is laid out
    # whenever the profile changes, so it is where the subscription belongs.
    header_path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    header = _read(header_path, "PeerInfoHeaderNode.swift")
    if "aorusEmptinessPeerId" not in header:
        opened_anchor = "    private let isInUserChat: Bool\n" if "    private let isInUserChat: Bool\n" in header else "    private let isOpenedFromChat: Bool\n"
        header = _replace_once(
            header,
            opened_anchor,
            opened_anchor
            + "    // AorusGram: one subscription per peer, feeding AorusEmptyChatRegistry.\n"
            "    private var aorusEmptinessPeerId: EnginePeer.Id?\n"
            "    private let aorusEmptinessDisposable = MetaDisposable()\n",
            "emptiness state",
        )
        header = _replace_once(
            header,
            "    deinit {\n",
            "    deinit {\n"
            "        self.aorusEmptinessDisposable.dispose()\n",
            "emptiness dispose",
        )
        header = _replace_once(
            header,
            "        let buttonKeys: [PeerInfoHeaderButtonKey] = (self.isSettings || self.isMyProfile) ? [] : peerInfoHeaderButtons(",
            "        // AorusGram: whether this peer has any messages, read from a postbox view rather\n"
            "        // than requested -- `TopMessage` is nil exactly when the chat is empty and it\n"
            "        // updates itself, so the first message sent puts Search back without the screen\n"
            "        // being reopened. Subscribed once per peer; the button set reads the registry.\n"
            "        if let peer, !self.isSettings, !self.isMyProfile, self.aorusEmptinessPeerId != peer.id {\n"
            "            self.aorusEmptinessPeerId = peer.id\n"
            "            let aorusPeerId = peer.id\n"
            "            self.aorusEmptinessDisposable.set((self.context.engine.data.subscribe(\n"
            "                TelegramEngine.EngineData.Item.Messages.TopMessage(id: aorusPeerId)\n"
            "            )\n"
            "            |> map { $0 == nil }\n"
            "            |> distinctUntilChanged\n"
            "            |> deliverOnMainQueue).start(next: { [weak self] isEmpty in\n"
            "                guard AorusEmptyChatRegistry.set(isEmpty, for: aorusPeerId) else {\n"
            "                    return\n"
            "                }\n"
            "                self?.requestUpdateLayout?(false)\n"
            "            }))\n"
            "        }\n"
            "        let buttonKeys: [PeerInfoHeaderButtonKey] = (self.isSettings || self.isMyProfile) ? [] : peerInfoHeaderButtons(",
            "emptiness subscription",
        )
        header_path.write_text(header, encoding="utf-8")

    print("InterfaceV2: fixed the header button set at four")


_LIST_GLASS_SWIFT = '''    // MARK: - AorusGram Interface 2.0

    /// Collects the card rectangles of the rows this node is showing.
    ///
    /// A row hands its background node `AorusGlassPane.blockMarker` under Interface 2.0, which makes
    /// the marked nodes exactly the set of cards -- laid out by the item that owns them, already
    /// overlapping their neighbours by the hairline that joins two rows of one section. Reading the
    /// geometry back beats recomputing it: there is no list of block item classes anywhere in the
    /// app to enumerate, and the items disagree about insets in ways that only they know.
    ///
    /// Two levels deep is enough for every item in the app: the background node is a direct child of
    /// the item node, and the one exception is an item that wraps its row in a container.
    ///
    /// `clip` is the row that owns these nodes, and every rect is cut to it. A card belongs to a
    /// row and cannot be taller than one, but the marker is a colour and not every node wearing it
    /// is a card: `DatePickerTheme` hands `itemBlocksBackgroundColor` to the calendar's own interior
    /// -- the node itself and the three panels inside it -- and a `DatePickerNode` is laid out at
    /// its full expanded height whether the row is expanded or not. Uncut, that one content node
    /// claimed some four hundred points of card inside a fifty-two point row, and the pane behind
    /// the date block was drawn to match: the block stretched far past its own row. Cutting to the
    /// row leaves the deliberate overhang intact -- a card overlaps its neighbours by a hairline so
    /// the runs join, which is a fraction of a point against the four allowed here.
    private func aorusCollectCardRects(_ node: ASDisplayNode, depth: Int, clip: CGRect, into rects: inout [CGRect]) {
        guard let subnodes = node.subnodes else {
            return
        }
        for subnode in subnodes {
            if let color = subnode.backgroundColor, AorusGlassPane.isBlockMarker(color) {
                // Through the layer tree rather than the node tree, because the list is drawn in a
                // rotated coordinate space and a layer conversion is what accounts for that.
                let rect = subnode.layer.convert(subnode.bounds, to: self.layer).intersection(clip)
                if !rect.isNull, rect.height > 1.0 {
                    rects.append(rect)
                }
            } else if depth > 0 {
                self.aorusCollectCardRects(subnode, depth: depth - 1, clip: clip, into: &rects)
            }
        }
    }

    /// One blur block per block, on a screen that continues a profile's page.
    ///
    /// Only such a screen has blocks to find: its theme is derived for that page, and that theme is
    /// the only one whose rows wear the marker. Every other list -- Settings and everything opened
    /// from it -- draws Telegram's own opaque cards, and this returns before walking a single row.
    ///
    /// Blocks go under the list and over this node's own background, so the page colour is what
    /// they blur. Rounding both ends of every run is safe because the list keeps a node for
    /// everything inside its bounds: a run that ends where the retained rows end, rather than where
    /// its section does, ends off screen, and a corner nobody can see costs nothing.
    private func aorusUpdateListGlass() {
        var isEnabled = AorusGlassPane.isEnabled && AorusGlassPane.isBlockMarker(self.theme?.list.itemBlocksBackgroundColor ?? UIColor.clear)
        if let listStyle = self.listStyle, case .blocks = listStyle {
        } else {
            isEnabled = false
        }
        guard isEnabled, let (aorusLayout, _, _) = self.validLayout else {
            if let container = self.aorusGlassPaneContainer {
                self.aorusGlassPaneContainer = nil
                self.aorusGlassPanes.removeAll()
                container.removeFromSupernode()
            }
            return
        }

        var rects: [CGRect] = []
        self.listNode.forEachItemNode { itemNode in
            // The row's *content*, not its bounds: a list item node's bounds carry its
            // section insets as well -- thirty-five points of page above a section and
            // below it -- and a card is only ever as tall as the content. Four points of
            // slack on each side is room for the hairline a card deliberately overhangs by
            // so that two rows of one section join into one run, and for nothing else.
            var content = itemNode.bounds
            if let listItemNode = itemNode as? ListViewItemNode {
                content.origin.y += listItemNode.insets.top
                content.size.height -= listItemNode.insets.top + listItemNode.insets.bottom
            }
            let clip = itemNode.layer.convert(content.insetBy(dx: 0.0, dy: -4.0), to: self.layer)
            self.aorusCollectCardRects(itemNode, depth: 2, clip: clip, into: &rects)
        }
        rects.sort(by: { $0.minY < $1.minY })

        // Rows of one section overlap by a hairline and sections are 35pt apart, so anything closer
        // than a couple of points is the same block and nothing else comes near the threshold.
        let minX = self.aorusListInsets.left
        let width = max(0.0, aorusLayout.size.width - self.aorusListInsets.left - self.aorusListInsets.right)
        var runs: [CGRect] = []
        for rect in rects {
            if let last = runs.last, rect.minY - last.maxY < 3.0 {
                runs[runs.count - 1] = CGRect(x: minX, y: last.minY, width: width, height: max(last.maxY, rect.maxY) - last.minY)
            } else {
                runs.append(CGRect(x: minX, y: rect.minY, width: width, height: rect.height))
            }
        }

        let container: ASDisplayNode
        if let current = self.aorusGlassPaneContainer {
            container = current
        } else {
            container = ASDisplayNode()
            container.isUserInteractionEnabled = false
            container.clipsToBounds = true
            self.aorusGlassPaneContainer = container
            self.listNodeContainer.insertSubnode(container, belowSubnode: self.listNode)
        }
        container.frame = CGRect(origin: CGPoint(), size: aorusLayout.size)

        // The theme was derived for the page it continues, so its appearance is that page's side
        // and its grouped background is that page.
        let page = AorusBlurBlockView.Page(color: self.theme?.list.blocksBackgroundColor, isDark: self.theme?.overallDarkAppearance ?? true)
        while self.aorusGlassPanes.count > runs.count {
            self.aorusGlassPanes.removeLast().removeFromSuperview()
        }
        for i in 0 ..< runs.count {
            let run = runs[i]
            let paneView: AorusBlurBlockView
            if i < self.aorusGlassPanes.count {
                paneView = self.aorusGlassPanes[i]
            } else {
                paneView = AorusBlurBlockView()
                self.aorusGlassPanes.append(paneView)
                container.view.addSubview(paneView)
            }
            paneView.frame = run
            paneView.update(size: run.size, cornerRadius: AorusGlassPane.blockCornerRadius, page: page, transition: .immediate)
        }
    }

'''


def _patch_item_list_glass(tg: Path) -> None:
    """Put one blur block behind every block of a list that continues a profile's page.

    The stock blocks screen is an opaque page with opaque cards on it, and so is every settings
    screen under Interface 2.0. A screen pushed out of a profile -- "Подробнее", the lists a row of
    a profile opens -- continues that profile's page instead, in a theme derived for it: there the
    cards go clear and an `AorusBlurBlockView` is laid under each run of rows that share a section.
    The rows keep their labels, their hairlines and their controls, and nothing else.

    Finding the runs is the interesting part, and it is done by reading back the marker fill: see
    `AorusGlassPane.blockMarker`. This is the one file every ItemList screen in the app is hosted
    by, so the username screen, the appearance screen and the several hundred others change
    together, with no per-item patches to keep in step.
    """
    path = tg / "submodules/ItemListUI/Sources/ItemListControllerNode.swift"
    text = _read(path, "ItemListControllerNode.swift")
    if "aorusGlassPanes" in text:
        print("InterfaceV2: settings lists already on glass")
        return
    if _GLASS_IMPORT not in text:
        text = _replace_once(
            text,
            "import GlassControls\n",
            "import GlassControls\n" + _GLASS_IMPORT,
            "list glass import",
        )
    text = _replace_once(
        text,
        "    private var previousContentOffset: ListViewVisibleContentOffset?\n",
        "    private var previousContentOffset: ListViewVisibleContentOffset?\n"
        "    // AorusGram: created on the first pass that finds a marked row -- a screen continuing a\n"
        "    // profile's page -- so every other screen never builds an effect view it will not show.\n"
        "    private var aorusGlassPaneContainer: ASDisplayNode?\n"
        "    private var aorusGlassPanes: [AorusBlurBlockView] = []\n"
        "    // The side insets the rows were laid out with. A row is as wide as the whole list and\n"
        "    // relies on the overlay nodes to cover its overhang, so the pane has to be told where\n"
        "    // the visible card actually starts and ends.\n"
        "    private var aorusListInsets = UIEdgeInsets()\n",
        "list glass properties",
    )
    # Both copies of the blocks branch: one runs on a theme change, the other when the style itself
    # changes. The anchor is the same text, so the same replacement is applied twice.
    blocks_old = (
        "                        case .blocks:\n"
        "                            self.backgroundColor = transition.theme.list.blocksBackgroundColor\n"
        "                            self.listNode.backgroundColor = transition.theme.list.blocksBackgroundColor\n"
    )
    blocks_new = (
        "                        case .blocks:\n"
        "                            // AorusGram: the page colour stays on this node's own layer,\n"
        "                            // which is what the panes above it refract. The list itself has\n"
        "                            // to go clear or it would cover them. The two side overlays keep\n"
        "                            // the page colour, and covering the row overhang is exactly the\n"
        "                            // job they already had.\n"
        "                            self.backgroundColor = transition.theme.list.blocksBackgroundColor\n"
        "                            self.listNode.backgroundColor = AorusGlassPane.isEnabled ? UIColor.clear : transition.theme.list.blocksBackgroundColor\n"
    )
    text = _replace_once(text, blocks_old, blocks_new, "list glass colours on theme change")
    text = _replace_once(text, blocks_old, blocks_new, "list glass colours on style change")
    text = _replace_once(
        text,
        "    private func dequeueTransitions() {\n",
        _LIST_GLASS_SWIFT + "    private func dequeueTransitions() {\n",
        "list glass helper",
    )
    # Three moments change where the blocks are: a scroll, a new set of rows, and a relayout.
    text = _replace_once(
        text,
        "            strongSelf.previousContentOffset = offset\n"
        "        }\n",
        "            strongSelf.previousContentOffset = offset\n"
        "            strongSelf.aorusUpdateListGlass()\n"
        "        }\n",
        "list glass scroll hook",
    )
    text = _replace_once(
        text,
        "                    strongSelf.afterTransactionCompleted?()\n",
        "                    strongSelf.aorusUpdateListGlass()\n"
        "                    strongSelf.afterTransactionCompleted?()\n",
        "list glass transaction hook",
    )
    text = _replace_once(
        text,
        "    private func updateMarginOverlays(layout: ContainerViewLayout, listInsets: UIEdgeInsets) {\n",
        "    private func updateMarginOverlays(layout: ContainerViewLayout, listInsets: UIEdgeInsets) {\n"
        "        // AorusGram: the panes are cut to the same gutter the block overlays cover.\n"
        "        self.aorusListInsets = listInsets\n",
        "list glass insets capture",
    )
    text = _replace_once(
        text,
        "        var layout = layout\n"
        "        layout.intrinsicInsets.left = 4.0\n",
        "        // AorusGram: follows the page through rotation and split-view resizes.\n"
        "        self.aorusUpdateListGlass()\n"
        "\n"
        "        var layout = layout\n"
        "        layout.intrinsicInsets.left = 4.0\n",
        "list glass layout hook",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: blur blocks behind the lists that continue a profile's page")


def _patch_nav_button_glass(tg: Path) -> None:
    """Take the peer's colour out of the glass behind the profile's navigation buttons.

    The profile's buttons are the bar's own capsules (13.1.1), and the profile chooses their
    glass: plain over the page, tinted with the colour sampled from the photo over a coloured
    header. Interface 2.0 asks for the material and nothing else -- clear glass, dark over the
    photo with white glyphs, the page's side otherwise -- so the back chevron and Edit read as
    glass rather than as tinted discs, and every button on the bar, a pane's search included,
    takes the same white over the photo.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoPaneNode/Sources/PeerInfoNavigationButtons.swift"
    text = _read(path, "PeerInfoNavigationButtons.swift")
    if "aorusPlainNavGlass" in text:
        print("InterfaceV2: navigation button glass already untinted")
        return
    text = _replace_once(
        text,
        "public func peerInfoNavigationBarTheme(glass: PeerInfoNavigationGlass, base: NavigationBarTheme) -> NavigationBarTheme {\n",
        "public func peerInfoNavigationBarTheme(glass: PeerInfoNavigationGlass, base: NavigationBarTheme) -> NavigationBarTheme {\n"
        "    // AorusGram: plain material under Interface 2.0. The sampled colour is what makes the\n"
        "    // back button read as a tinted disc instead of glass, and the panel variant brings a rim.\n"
        "    let aorusPlainNavGlass = AorusInterfaceV2Run.isEnabled\n"
        "    if aorusPlainNavGlass {\n"
        "        var isOverColoredContents = false\n"
        "        if case .tinted = glass {\n"
        "            isOverColoredContents = true\n"
        "        }\n"
        "        return NavigationBarTheme(overallDarkAppearance: isOverColoredContents ? true : base.overallDarkAppearance, buttonColor: isOverColoredContents ? .white : base.buttonColor, disabledButtonColor: base.disabledButtonColor, primaryTextColor: base.primaryTextColor, badgeBackgroundColor: base.badgeBackgroundColor, badgeTextColor: base.badgeTextColor, edgeEffectColor: .clear, accentButtonColor: base.accentButtonColor, accentDisabledButtonColor: base.accentDisabledButtonColor, accentForegroundColor: base.accentForegroundColor, glassStyle: .clear, glassTintColor: nil)\n"
        "    }\n",
        "navigation button glass tint",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: untinted the navigation button glass")


def _patch_gift_glass(tg: Path) -> None:
    """Give a plain gift card on a profile page a wash of that page instead of a flat slab.

    A gift with a cover brings its own colours and keeps every one of them -- those cards are the
    gift, not chrome. The plain card is the one that fills itself with `list.itemBlocksBackgroundColor`.
    Drawn in a theme derived for a profile's page that colour is the marker, the card of a block on
    that page, and there the fill drops and the card takes the page's wash: an `AorusBlurBlockView`
    of the `.wash` material, with no blur of its own, because a screenful of gifts is a dozen cards
    and a dozen live blurs on every frame would buy nothing the softened page under them does not
    already show. Anywhere else -- the gift shop, a gift being sent -- the card is Telegram's own.

    One wash per card view, reused as the grid recycles them and released the moment a card turns
    out to have a cover, so a screenful of gifts costs a screenful of plain views and nothing is
    held for cards that are scrolled away.
    """
    path = tg / "submodules/TelegramUI/Components/Gifts/GiftItemComponent/Sources/GiftItemComponent.swift"
    text = _read(path, "GiftItemComponent.swift")
    if "aorusUpdateGlassBackground" in text:
        print("InterfaceV2: gift cards already glass")
        return
    if _GLASS_IMPORT not in text:
        text = _replace_once(
            text,
            "import BundleIconComponent\n",
            "import BundleIconComponent\n" + _GLASS_IMPORT,
            "gift glass import",
        )
    gift_fill_13_5 = (
        "            if component.glassBackground {\n"
        "                backgroundLayer.backgroundColor = UIColor.clear.cgColor\n"
        "            } else if let backgroundColor, let _ = secondBackgroundColor {\n"
        "                setBackground(backgroundColor)\n"
        "            } else {\n"
        "                if [.buttonIcon, .tableIcon].contains(component.mode) {\n"
        "\n"
        "                } else if case .upgradePreview = component.mode {\n"
        "                    setBackground(component.theme.list.itemModalBlocksBackgroundColor)\n"
        "                } else {\n"
        "                    setBackground(component.theme.list.itemBlocksBackgroundColor)\n"
        "                }\n"
        "            }\n"
    )
    if gift_fill_13_5 in text:
        text = _replace_once(
            text,
            gift_fill_13_5,
            "            // AorusGram: true only for the card that would be a flat block of theme colour.\n"
            "            // A gift with a cover of its own is left exactly as it is.\n"
            "            var aorusPlainCard = false\n"
            "            if component.glassBackground {\n"
            "                backgroundLayer.backgroundColor = UIColor.clear.cgColor\n"
            "            } else if let backgroundColor, let _ = secondBackgroundColor {\n"
            "                setBackground(backgroundColor)\n"
            "            } else {\n"
            "                if [.buttonIcon, .tableIcon].contains(component.mode) {\n"
            "\n"
            "                } else if case .upgradePreview = component.mode {\n"
            "                    aorusPlainCard = true\n"
            "                    setBackground(component.theme.list.itemModalBlocksBackgroundColor)\n"
            "                } else {\n"
            "                    aorusPlainCard = true\n"
            "                    setBackground(component.theme.list.itemBlocksBackgroundColor)\n"
            "                }\n"
            "            }\n"
            "            // On a profile's page the card's colour is the marker, and the card is a wash of that\n"
            "            // page; anywhere else it keeps the fill it was just given.\n"
            "            aorusPlainCard = aorusPlainCard && AorusInterfaceV2Run.isEnabled && AorusGlassPane.isBlockMarker(component.theme.list.itemBlocksBackgroundColor)\n"
            "            if aorusPlainCard {\n"
            "                // The fill goes, or it would sit on the wash and flatten it back into a card.\n"
            "                self.backgroundLayer.backgroundColor = nil\n"
            "            }\n",
            "gift card plain fill",
        )
    else:
        text = _replace_once(
            text,
            "            if let backgroundColor, let _ = secondBackgroundColor {\n"
            "                self.backgroundLayer.backgroundColor = backgroundColor.cgColor\n"
            "            } else {\n"
            "                if [.buttonIcon, .tableIcon].contains(component.mode) {\n"
            "                    \n"
            "                } else if case .upgradePreview = component.mode {\n"
            "                    self.backgroundLayer.backgroundColor = component.theme.list.itemModalBlocksBackgroundColor.cgColor\n"
            "                } else {\n"
            "                    self.backgroundLayer.backgroundColor = component.theme.list.itemBlocksBackgroundColor.cgColor\n"
            "                }\n"
            "            }\n",
            "            // AorusGram: true only for the card that would be a flat block of theme colour.\n"
            "            // A gift with a cover of its own is left exactly as it is.\n"
            "            var aorusPlainCard = false\n"
            "            if let backgroundColor, let _ = secondBackgroundColor {\n"
            "                self.backgroundLayer.backgroundColor = backgroundColor.cgColor\n"
            "            } else {\n"
            "                if [.buttonIcon, .tableIcon].contains(component.mode) {\n"
            "                    \n"
            "                } else if case .upgradePreview = component.mode {\n"
            "                    aorusPlainCard = true\n"
            "                    self.backgroundLayer.backgroundColor = component.theme.list.itemModalBlocksBackgroundColor.cgColor\n"
            "                } else {\n"
            "                    aorusPlainCard = true\n"
            "                    self.backgroundLayer.backgroundColor = component.theme.list.itemBlocksBackgroundColor.cgColor\n"
            "                }\n"
            "            }\n"
            "            // On a profile's page the card's colour is the marker, and the card is a wash of that\n"
            "            // page; anywhere else it keeps the fill it was just given.\n"
            "            aorusPlainCard = aorusPlainCard && AorusInterfaceV2Run.isEnabled && AorusGlassPane.isBlockMarker(component.theme.list.itemBlocksBackgroundColor)\n"
            "            if aorusPlainCard {\n"
            "                // The fill goes, or it would sit on the wash and flatten it back into a card.\n"
            "                self.backgroundLayer.backgroundColor = nil\n"
            "            }\n",
            "gift card plain fill",
        )
    text = _replace_once(
        text,
        "            transition.setFrame(layer: self.backgroundLayer, frame: backgroundFrame)\n",
        "            transition.setFrame(layer: self.backgroundLayer, frame: backgroundFrame)\n"
        "            self.aorusUpdateGlassBackground(\n"
        "                frame: backgroundFrame,\n"
        "                cornerRadius: cornerRadius,\n"
        "                isPlain: aorusPlainCard,\n"
        "                page: AorusBlurBlockView.Page(color: AorusGlassPane.profilePageColor, isDark: component.theme.overallDarkAppearance)\n"
        "            )\n",
        "gift card glass call",
    )
    text = _replace_once(
        text,
        "        public var pattern: UIView? {\n",
        "        private var aorusGlassBackgroundView: AorusBlurBlockView?\n"
        "\n"
        "        /// The card's wash of the profile page, or none.\n"
        "        ///\n"
        "        /// Behind every other subview and above the card's own background layer, which then\n"
        "        /// paints nothing -- so the icon, the title and the ribbon all keep the order they had\n"
        "        /// and only what was behind them changes.\n"
        "        private func aorusUpdateGlassBackground(frame: CGRect, cornerRadius: CGFloat, isPlain: Bool, page: AorusBlurBlockView.Page) {\n"
        "            guard isPlain else {\n"
        "                if let glassView = self.aorusGlassBackgroundView {\n"
        "                    self.aorusGlassBackgroundView = nil\n"
        "                    glassView.removeFromSuperview()\n"
        "                }\n"
        "                return\n"
        "            }\n"
        "            let glassView: AorusBlurBlockView\n"
        "            if let current = self.aorusGlassBackgroundView {\n"
        "                glassView = current\n"
        "            } else {\n"
        "                glassView = AorusBlurBlockView(material: .wash)\n"
        "                self.aorusGlassBackgroundView = glassView\n"
        "                self.insertSubview(glassView, at: 0)\n"
        "            }\n"
        "            glassView.frame = frame\n"
        "            glassView.update(size: frame.size, cornerRadius: cornerRadius, page: page, transition: .immediate)\n"
        "        }\n"
        "\n"
        "        public var pattern: UIView? {\n",
        "gift card glass view",
    )
    path.write_text(text, encoding="utf-8")

    # The profile's own gift grid draws its cards in the app's theme, which is no longer marked
    # anywhere but on a profile's page. Handed the theme derived for this peer's page instead, its
    # plain cards are that page's blocks, and their titles and prices take the page's ink as the
    # rest of the profile does. This peer's page, not the shared slot: a profile pushed over this
    # one owns the slot while this grid may still be laid out behind it.
    grid = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoVisualMediaPaneNode/Sources/GiftsListView.swift"
    grid_text = _read(grid, "GiftsListView.swift")
    if "aorusCardTheme" not in grid_text:
        if "import AorusGramUI\n" not in grid_text:
            grid_text = _replace_once(grid_text, "import GiftItemComponent\n", "import GiftItemComponent\nimport AorusGramUI\n", "profile gift grid import")
        grid_text = _replace_once(
            grid_text,
            "                        GiftItemComponent(\n"
            "                            context: self.context,\n"
            "                            style: .glass,\n"
            "                            theme: params.presentationData.theme,\n",
            "                        GiftItemComponent(\n"
            "                            context: self.context,\n"
            "                            style: .glass,\n"
            "                            theme: self.aorusCardTheme(params.presentationData.theme),\n",
            "profile gift card theme",
        )
        grid_text = _replace_once(
            grid_text,
            "final class GiftsListView: UIView {\n",
            "final class GiftsListView: UIView {\n"
            "    // AorusGram: under Interface 2.0 a plain card on this profile is a block of its page:\n"
            "    // drawn in the theme derived for that page, which is what marks it as one.\n"
            "    private func aorusCardTheme(_ theme: PresentationTheme) -> PresentationTheme {\n"
            "        guard AorusInterfaceV2Run.isEnabled, !AorusOldInterface.isEnabled,\n"
            "              let page = AorusGlassProfileTint.pageBackgroundColor(for: self.peerId.id._internalGetInt64Value()) ?? AorusGlassProfileTint.pageBackgroundColor else {\n"
            "            return theme\n"
            "        }\n"
            "        return theme.aorusGlassTheme(dark: !AorusGlassPane.isLight(page))\n"
            "    }\n"
            "\n",
            "profile gift card theme helper",
        )
        grid.write_text(grid_text, encoding="utf-8")
    print("InterfaceV2: plain gift cards on a profile are a wash of its page")


def _patch_pane_container_glass(tg: Path) -> None:
    """Carry the page under the tabs, so the profile has no edge across it.

    The pane container paints a block of `list.blocksBackgroundColor` over everything from the
    tabs strip down. On a page tinted from the avatar that block is a hard horizontal edge
    partway down the profile -- the seam. Going transparent instead continues whatever the screen
    is painted with, which is the tint on a profile and the theme colour everywhere else, without
    this node having to know either.

    The tabs themselves are already real glass upstream, but asked for as `.panel`, which is the
    variant that brings a tint and a rim. Interface 2.0 asks for the plain material here for the
    same reason it does behind the navigation buttons. The glass, the lens and the labels take the
    page's side rather than the theme's, as everything else drawn on the page does: in the light
    theme the strip was light glass with a darkening lens under white labels on a dark page, and
    read as a black bar until it scrolled away from the photo.

    The wrapper also gets one line, for a fault that belongs to it rather than to any pane. A pane
    that draws the page inside itself lays that picture over the screen's backdrop rectangle
    converted into its own coordinates, and the conversion is only true while the pane is where it
    was when the conversion was made. Dragging between two tabs moves every pane's frame on every
    frame of the drag and changes none of the parameters the wrapper memoises, so no pane is ever
    laid out again and each one's copy of the page slides along with it. The reader sees the frame
    around a block showing the page's colour from a couple of hundred points further along -- a grey
    gutter around a card that is otherwise correct, which is what was photographed mid-swipe.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoPanes/Sources/PeerInfoPaneContainerNode.swift"
    if not path.is_file():
        path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoPaneContainerNode.swift"
    text = _read(path, "PeerInfoPaneContainerNode.swift")
    if "aorusPlainPanes" in text:
        print("InterfaceV2: pane container already continues the page")
        return
    wrapper_13_5 = "public final class PeerInfoPaneWrapper {\n"
    wrapper_old = "final class PeerInfoPaneWrapper {\n"
    wrapper_decl = wrapper_13_5 if wrapper_13_5 in text else wrapper_old
    text = _replace_once(
        text,
        wrapper_decl,
        "// AorusGram: a pane that draws the profile's page inside itself, and so has a picture whose\n"
        "// place on screen has to be corrected whenever the pane moves without being laid out.\n"
        "//\n"
        "// Declared here because this is where it is called from, and the panes that adopt it are in\n"
        "// the same module. Answered with one convert and one frame assignment rather than by\n"
        "// defeating the wrapper's memo: a full pass rebuilds rows and re-runs the list's\n"
        "// transaction, which is not what a horizontal drag has changed.\n"
        "protocol AorusPageBackdropPane: AnyObject {\n"
        "    func aorusUpdatePageBackdropPosition()\n"
        "}\n"
        "\n"
        + wrapper_decl,
        "pane backdrop protocol",
    )
    text = _replace_once(
        text,
        "        if let (currentSize, currentTopInset, currentSideInset, currentBottomInset, _, currentVisibleHeight, currentIsScrollingLockedAtTop, currentExpandProgress, currentNavigationHeight, currentPresentationData) = self.appliedParams {\n",
        "        // AorusGram: before the memo, not after it. The whole point is the case where none of\n"
        "        // the parameters have changed and the pane has moved anyway.\n"
        "        (self.node as? AorusPageBackdropPane)?.aorusUpdatePageBackdropPosition()\n"
        "        if let (currentSize, currentTopInset, currentSideInset, currentBottomInset, _, currentVisibleHeight, currentIsScrollingLockedAtTop, currentExpandProgress, currentNavigationHeight, currentPresentationData) = self.appliedParams {\n",
        "pane backdrop position hook",
    )
    pane_bg_13_5 = (
        "        if self.drawsBackground {\n"
        "            self.backgroundColor = backgroundColor\n"
        "        } else if self.backgroundColor != nil {\n"
        "            self.backgroundColor = nil\n"
        "        }\n"
    )
    if pane_bg_13_5 in text:
        text = _replace_once(
            text,
            pane_bg_13_5,
            "        // AorusGram: under Interface 2.0 the panes continue the page rather than covering\n"
            "        // it. Cleared rather than tinted here: the screen behind is already painted with\n"
            "        // the avatar's colour, so transparency inherits it and stays right through a\n"
            "        // push, when the colour belongs to whichever profile is being laid out.\n"
            "        let aorusPlainPanes = AorusInterfaceV2Run.isEnabled\n"
            "        if self.drawsBackground {\n"
            "        if aorusPlainPanes {\n"
            "            // Opaque is what an ASDisplayNode is by default, and this one has always had\n"
            "            // a colour to justify it. Painting nothing while keeping the flag is how a\n"
            "            // node ends up showing black instead of what is behind it.\n"
            "            self.isOpaque = false\n"
            "            self.backgroundColor = nil\n"
            "        } else {\n"
            "            self.backgroundColor = backgroundColor\n"
            "        }\n"
            "        } else if self.backgroundColor != nil {\n"
            "            self.backgroundColor = nil\n"
            "        }\n",
            "pane container background",
        )
    else:
        text = _replace_once(
            text,
            "        self.backgroundColor = backgroundColor\n",
            "        // AorusGram: under Interface 2.0 the panes continue the page rather than covering\n"
            "        // it. Cleared rather than tinted here: the screen behind is already painted with\n"
            "        // the avatar's colour, so transparency inherits it and stays right through a\n"
            "        // push, when the colour belongs to whichever profile is being laid out.\n"
            "        let aorusPlainPanes = AorusInterfaceV2Run.isEnabled\n"
            "        if aorusPlainPanes {\n"
            "            // Opaque is what an ASDisplayNode is by default, and this one has always had\n"
            "            // a colour to justify it. Painting nothing while keeping the flag is how a\n"
            "            // node ends up showing black instead of what is behind it.\n"
            "            self.isOpaque = false\n"
            "            self.backgroundColor = nil\n"
            "        } else {\n"
            "            self.backgroundColor = backgroundColor\n"
            "        }\n",
            "pane container background",
        )
    text = _replace_once(
        text,
        "        self.tabsBackgroundContainer.update(size: tabContainerFrame.size, isDark: presentationData.theme.overallDarkAppearance, transition: ComponentTransition(transition))\n",
        "        // AorusGram: the strip is glass on the page, so it takes the page's side, as the\n"
        "        // labels on it do. From the theme, a light theme put light glass and a darkening\n"
        "        // lens under white labels on a dark page, and the strip came out black.\n"
        "        let aorusTabsDark = aorusPlainPanes ? AorusGlassPane.profilePageIsDark : presentationData.theme.overallDarkAppearance\n"
        "        self.tabsBackgroundContainer.update(size: tabContainerFrame.size, isDark: aorusTabsDark, transition: ComponentTransition(transition))\n",
        "tabs glass container side",
    )
    tabs_bg_13_5 = (
        "        self.tabsBackgroundView.update(size: tabContainerFrame.size, cornerRadius: tabContainerFrame.height * 0.5, isDark: presentationData.theme.overallDarkAppearance, tintColor: self.tabsBackgroundTint ?? .init(kind: .panel), transition: ComponentTransition(transition))\n"
        "        self.appliedTabsBackground = (tabContainerFrame.size, presentationData.theme.overallDarkAppearance)\n"
    )
    if tabs_bg_13_5 in text:
        text = _replace_once(
            text,
            tabs_bg_13_5,
            "        self.tabsBackgroundView.update(size: tabContainerFrame.size, cornerRadius: tabContainerFrame.height * 0.5, isDark: aorusTabsDark, tintColor: aorusPlainPanes ? .init(kind: .clear) : (self.tabsBackgroundTint ?? .init(kind: .panel)), transition: ComponentTransition(transition))\n"
            "        self.appliedTabsBackground = (tabContainerFrame.size, aorusTabsDark)\n",
            "tabs glass tint",
        )
        tabs_tint_update = "        self.tabsBackgroundView.update(size: applied.size, cornerRadius: applied.size.height * 0.5, isDark: applied.isDark, tintColor: tint ?? .init(kind: .panel), transition: .immediate)\n"
        if tabs_tint_update in text:
            text = _replace_once(
                text,
                tabs_tint_update,
                "        self.tabsBackgroundView.update(size: applied.size, cornerRadius: applied.size.height * 0.5, isDark: applied.isDark, tintColor: AorusInterfaceV2Run.isEnabled ? .init(kind: .clear) : (tint ?? .init(kind: .panel)), transition: .immediate)\n",
                "tabs glass tint updater",
            )
    else:
        text = _replace_once(
            text,
            "        self.tabsBackgroundView.update(size: tabContainerFrame.size, cornerRadius: tabContainerFrame.height * 0.5, isDark: presentationData.theme.overallDarkAppearance, tintColor: .init(kind: .panel), transition: ComponentTransition(transition))\n",
            "        self.tabsBackgroundView.update(size: tabContainerFrame.size, cornerRadius: tabContainerFrame.height * 0.5, isDark: aorusTabsDark, tintColor: .init(kind: aorusPlainPanes ? .clear : .panel), transition: ComponentTransition(transition))\n",
            "tabs glass tint",
        )
    # The labels and the lens take the page through the component's own parameters; every other
    # bar of tabs in the app leaves them nil and keeps Telegram's colours.
    tabs_ink_13_5 = (
        "                liftWhileSwitching: deviceMetrics.type != .tablet,\n"
        "                tintsTitles: self.tintsTabTitles\n"
        "            )),\n"
    )
    if tabs_ink_13_5 in text:
        text = _replace_once(
            text,
            tabs_ink_13_5,
            "                liftWhileSwitching: deviceMetrics.type != .tablet,\n"
            "                tintsTitles: self.tintsTabTitles,\n"
            "                aorusPageInk: aorusPlainPanes ? AorusGlassPane.profilePageInk : nil,\n"
            "                aorusPageIsDark: aorusPlainPanes ? AorusGlassPane.profilePageIsDark : nil\n"
            "            )),\n",
            "tabs page ink",
        )
    else:
        text = _replace_once(
            text,
            "                liftWhileSwitching: deviceMetrics.type != .tablet\n"
            "            )),\n",
            "                liftWhileSwitching: deviceMetrics.type != .tablet,\n"
            "                aorusPageInk: aorusPlainPanes ? AorusGlassPane.profilePageInk : nil,\n"
            "                aorusPageIsDark: aorusPlainPanes ? AorusGlassPane.profilePageIsDark : nil\n"
            "            )),\n",
            "tabs page ink",
        )
    # The gifts tab draws its own title, in the bar's control colour: black in the light theme
    # whatever page it was on.
    gifts_tab_init_13_5 = (
        "    /// The title's colour animates as a layer property (v2's look switch: `PeerInfoPaneContainerNode.tintsTabTitles`).\n"
        "    let tintsTitle: Bool\n"
        "\n"
        "    init(\n"
        "        context: AccountContext,\n"
        "        icons: [ProfileGiftsContext.State.StarGift],\n"
        "        title: String,\n"
        "        theme: PresentationTheme,\n"
        "        tintsTitle: Bool = false\n"
        "    ) {\n"
        "        self.context = context\n"
        "        self.icons = icons\n"
        "        self.title = title\n"
        "        self.theme = theme\n"
        "        self.tintsTitle = tintsTitle\n"
        "    }\n"
    )
    if gifts_tab_init_13_5 in text:
        text = _replace_once(
            text,
            gifts_tab_init_13_5,
            "    /// The title's colour animates as a layer property (v2's look switch: `PeerInfoPaneContainerNode.tintsTabTitles`).\n"
            "    let tintsTitle: Bool\n"
            "    // AorusGram: the page's ink under Interface 2.0, as the titles beside it.\n"
            "    let aorusInk: UIColor?\n"
            "\n"
            "    init(\n"
            "        context: AccountContext,\n"
            "        icons: [ProfileGiftsContext.State.StarGift],\n"
            "        title: String,\n"
            "        theme: PresentationTheme,\n"
            "        tintsTitle: Bool = false,\n"
            "        aorusInk: UIColor? = nil\n"
            "    ) {\n"
            "        self.context = context\n"
            "        self.icons = icons\n"
            "        self.title = title\n"
            "        self.theme = theme\n"
            "        self.tintsTitle = tintsTitle\n"
            "        self.aorusInk = aorusInk\n"
            "    }\n",
            "gifts tab ink field",
        )
        text = _replace_once(
            text,
            "        if lhs.tintsTitle != rhs.tintsTitle {\n"
            "            return false\n"
            "        }\n"
            "        return true\n"
            "    }\n"
            "\n"
            "    final class View: UIView {\n"
            "        private let title = ComponentView<Empty>()\n",
            "        if lhs.tintsTitle != rhs.tintsTitle {\n"
            "            return false\n"
            "        }\n"
            "        if lhs.aorusInk != rhs.aorusInk {\n"
            "            return false\n"
            "        }\n"
            "        return true\n"
            "    }\n"
            "\n"
            "    final class View: UIView {\n"
            "        private let title = ComponentView<Empty>()\n",
            "gifts tab ink equality",
        )
    else:
        text = _replace_once(
            text,
            "    let theme: PresentationTheme\n"
            "    \n"
            "    init(\n"
            "        context: AccountContext,\n"
            "        icons: [ProfileGiftsContext.State.StarGift],\n"
            "        title: String,\n"
            "        theme: PresentationTheme\n"
            "    ) {\n"
            "        self.context = context\n"
            "        self.icons = icons\n"
            "        self.title = title\n"
            "        self.theme = theme\n"
            "    }\n",
            "    let theme: PresentationTheme\n"
            "    // AorusGram: the page's ink under Interface 2.0, as the titles beside it.\n"
            "    let aorusInk: UIColor?\n"
            "    \n"
            "    init(\n"
            "        context: AccountContext,\n"
            "        icons: [ProfileGiftsContext.State.StarGift],\n"
            "        title: String,\n"
            "        theme: PresentationTheme,\n"
            "        aorusInk: UIColor? = nil\n"
            "    ) {\n"
            "        self.context = context\n"
            "        self.icons = icons\n"
            "        self.title = title\n"
            "        self.theme = theme\n"
            "        self.aorusInk = aorusInk\n"
            "    }\n",
            "gifts tab ink field",
        )
        text = _replace_once(
            text,
            "        if lhs.theme !== rhs.theme {\n"
            "            return false\n"
            "        }\n"
            "        return true\n"
            "    }\n"
            "    \n"
            "    final class View: UIView {\n"
            "        private let title = ComponentView<Empty>()\n",
            "        if lhs.theme !== rhs.theme {\n"
            "            return false\n"
            "        }\n"
            "        if lhs.aorusInk != rhs.aorusInk {\n"
            "            return false\n"
            "        }\n"
            "        return true\n"
            "    }\n"
            "    \n"
            "    final class View: UIView {\n"
            "        private let title = ComponentView<Empty>()\n",
            "gifts tab ink equality",
        )
    text = _replace_once(
        text,
        "            let normalColor = component.theme.chat.inputPanel.panelControlColor\n",
        "            let normalColor = component.aorusInk ?? component.theme.chat.inputPanel.panelControlColor\n",
        "gifts tab ink colour",
    )
    gifts_call_13_5 = "GiftsTabItemComponent(context: self.context, icons: icons, title: presentationData.strings.PeerInfo_PaneGifts, theme: presentationData.theme, tintsTitle: self.tintsTabTitles)"
    if gifts_call_13_5 in text:
        text = _replace_once(
            text,
            gifts_call_13_5,
            "GiftsTabItemComponent(context: self.context, icons: icons, title: presentationData.strings.PeerInfo_PaneGifts, theme: presentationData.theme, tintsTitle: self.tintsTabTitles, aorusInk: aorusPlainPanes ? AorusGlassPane.profilePageInk : nil)",
            "gifts tab ink",
        )
    else:
        text = _replace_once(
            text,
            "GiftsTabItemComponent(context: self.context, icons: icons, title: presentationData.strings.PeerInfo_PaneGifts, theme: presentationData.theme)",
            "GiftsTabItemComponent(context: self.context, icons: icons, title: presentationData.strings.PeerInfo_PaneGifts, theme: presentationData.theme, aorusInk: aorusPlainPanes ? AorusGlassPane.profilePageInk : nil)",
            "gifts tab ink",
        )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: pane container continues the page")


def _patch_pane_page_background(tg: Path) -> None:
    """Let the gifts pane show the page instead of covering it.

    The pane container above this one already goes transparent under Interface 2.0, but the gifts
    pane paints a second opaque rectangle of its own, from the tabs strip all the way down. That
    rectangle is the dark band below the tabs: the top half of the profile is the avatar's colour
    and the bottom half is the theme's, with a hard edge between them.

    The bottom fade goes with it. It is a gradient of the same page colour drawn under the pin
    panel, and the colour it faded to is no longer the colour of anything on this screen, so the
    fade would read as a smear of the wrong grey rather than as depth. Clear leaves the gifts
    running under the panel, which is already real glass and reads them perfectly well.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoVisualMediaPaneNode/Sources/PeerInfoGiftsPaneNode.swift"
    text = _read(path, "PeerInfoGiftsPaneNode.swift")
    if "aorusContinuesPage" in text:
        print("InterfaceV2: gifts pane already continues the page")
        return
    gifts_bg_13_5 = (
        "        let backgroundColor = self.pageColor ?? presentationData.theme.list.blocksBackgroundColor\n"
        "        if self.receivesPageColor {\n"
        "            peerInfoApplyPageColor(layer: self.backgroundNode.layer, keyPath: \"backgroundColor\", previous: self.backgroundNode.backgroundColor?.cgColor, color: backgroundColor, transition: transition, set: {\n"
        "                self.backgroundNode.backgroundColor = backgroundColor\n"
        "            })\n"
        "        } else {\n"
        "            self.backgroundNode.backgroundColor = backgroundColor\n"
        "        }\n"
    )
    if gifts_bg_13_5 in text:
        text = _replace_once(
            text,
            gifts_bg_13_5,
            "        // AorusGram: nothing at all under Interface 2.0, so that the page the profile is\n"
            "        // painted with -- the colour the avatar ends on -- carries on through the gifts.\n"
            "        // isOpaque has to go with the colour: a node that keeps the flag while painting\n"
            "        // nothing is how a view ends up black instead of transparent.\n"
            "        let backgroundColor = self.pageColor ?? presentationData.theme.list.blocksBackgroundColor\n"
            "        let aorusContinuesPage = AorusGlassPane.isEnabled\n"
            "        self.backgroundNode.isOpaque = !aorusContinuesPage\n"
            "        if aorusContinuesPage {\n"
            "            self.backgroundNode.backgroundColor = nil\n"
            "        } else {\n"
            "            if self.receivesPageColor {\n"
            "                peerInfoApplyPageColor(layer: self.backgroundNode.layer, keyPath: \"backgroundColor\", previous: self.backgroundNode.backgroundColor?.cgColor, color: backgroundColor, transition: transition, set: {\n"
            "                    self.backgroundNode.backgroundColor = backgroundColor\n"
            "                })\n"
            "            } else {\n"
            "                self.backgroundNode.backgroundColor = backgroundColor\n"
            "            }\n"
            "        }\n",
            "gifts pane background",
        )
        panel_edge_page_13_5 = "        if self.receivesPageColor, let panelEdgeEffectView = self.panelEdgeEffectView {\n"
        if panel_edge_page_13_5 in text:
            text = _replace_once(
                text,
                panel_edge_page_13_5,
                "        if !aorusContinuesPage, self.receivesPageColor, let panelEdgeEffectView = self.panelEdgeEffectView {\n",
                "gifts pane panel edge page color",
            )
    else:
        text = _replace_once(
            text,
            "        self.backgroundNode.backgroundColor = presentationData.theme.list.blocksBackgroundColor\n",
            "        // AorusGram: nothing at all under Interface 2.0, so that the page the profile is\n"
            "        // painted with -- the colour the avatar ends on -- carries on through the gifts.\n"
            "        // isOpaque has to go with the colour: a node that keeps the flag while painting\n"
            "        // nothing is how a view ends up black instead of transparent.\n"
            "        let aorusContinuesPage = AorusGlassPane.isEnabled\n"
            "        self.backgroundNode.isOpaque = !aorusContinuesPage\n"
            "        self.backgroundNode.backgroundColor = aorusContinuesPage ? nil : presentationData.theme.list.blocksBackgroundColor\n",
            "gifts pane background",
        )
    gifts_edge_13_5 = "            panelEdgeEffectView.update(content: edgeContent, blur: false, rect: edgeEffectFrame, edge: .bottom, edgeSize: 40.0, transition: panelTransition)\n"
    if gifts_edge_13_5 in text:
        text = _replace_once(
            text,
            gifts_edge_13_5,
            "            panelEdgeEffectView.update(content: AorusGlassPane.isEnabled ? UIColor.clear : edgeContent, blur: false, rect: edgeEffectFrame, edge: .bottom, edgeSize: 40.0, transition: panelTransition)\n",
            "gifts pane edge fade",
        )
    else:
        text = _replace_once(
            text,
            "            panelEdgeEffectView.update(content: presentationData.theme.list.blocksBackgroundColor, blur: false, rect: edgeEffectFrame, edge: .bottom, edgeSize: 40.0, transition: panelTransition)\n",
            "            panelEdgeEffectView.update(content: AorusGlassPane.isEnabled ? UIColor.clear : presentationData.theme.list.blocksBackgroundColor, blur: false, rect: edgeEffectFrame, edge: .bottom, edgeSize: 40.0, transition: panelTransition)\n",
            "gifts pane edge fade",
        )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: gifts pane continues the page")


def _patch_sparse_grid_tiles(tg: Path) -> None:
    """Teach the media grid two things it only ever did one way: the gap between items and the
    corners they are drawn with.

    Upstream the gap is a hard-coded point and the corners are square except while reordering,
    which is right for the edge-to-edge photo walls Telegram draws everywhere. The posts on a
    profile under Interface 2.0 are a block on the page instead, like every other block there, and
    a block of photos reads as one only when the photos are cards of their own: rounded, apart, and
    rounded to match the pane they sit in. Both are carried in the grid's container layout next to
    the insets, so that pinching to another zoom level and every transition in between lay the
    items out with the same gap the grid was asked for.

    The defaults are upstream's own values, and nothing outside the posts pane changes them, so the
    media tabs, the story archive and every other grid in the app are untouched.
    """
    path = tg / "submodules/SparseItemGrid/Sources/SparseItemGrid.swift"
    text = _read(path, "SparseItemGrid.swift")
    if "aorusItemSpacing" in text:
        print("InterfaceV2: media grid already takes a gap and corners")
        return
    text = _replace_once(
        text,
        "        var fixedItemAspect: CGFloat?\n"
        "        var adjustForSmallCount: Bool\n"
        "    }\n",
        "        var fixedItemAspect: CGFloat?\n"
        "        var adjustForSmallCount: Bool\n"
        "        // AorusGram: upstream's values unless the grid is told otherwise.\n"
        "        var itemSpacing: CGFloat = 1.0\n"
        "        var itemCornerRadius: CGFloat = 0.0\n"
        "    }\n",
        "grid container layout fields",
    )
    text = _replace_once(
        text,
        "                    self.itemSpacing = 1.0\n",
        "                    self.itemSpacing = containerLayout.itemSpacing\n",
        "grid item spacing",
    )
    text = _replace_once(
        text,
        "        let containerLayout = ContainerLayout(size: size, insets: insets, useSideInsets: useSideInsets, scrollIndicatorInsets: scrollIndicatorInsets, lockScrollingAtTop: lockScrollingAtTop, fixedItemHeight: fixedItemHeight, fixedItemAspect: fixedItemAspect, adjustForSmallCount: adjustForSmallCount)\n",
        "        let containerLayout = ContainerLayout(size: size, insets: insets, useSideInsets: useSideInsets, scrollIndicatorInsets: scrollIndicatorInsets, lockScrollingAtTop: lockScrollingAtTop, fixedItemHeight: fixedItemHeight, fixedItemAspect: fixedItemAspect, adjustForSmallCount: adjustForSmallCount, itemSpacing: self.aorusItemSpacing, itemCornerRadius: self.aorusItemCornerRadius)\n",
        "grid container layout construction",
    )
    text = _replace_once(
        text,
        "                        } else {\n"
        "                            itemScale = 1.0\n"
        "                            itemCornerRadius = 0.0\n"
        "                        }\n",
        "                        } else {\n"
        "                            itemScale = 1.0\n"
        "                            itemCornerRadius = layout.containerLayout.itemCornerRadius\n"
        "                        }\n",
        "grid item corner radius",
    )
    text = _replace_once(
        text,
        "                        if transition.animation.isImmediate || isNewlyAdded {\n",
        "                        // AorusGram: a rounded item clips its picture and its badges to the corner.\n"
        "                        // Only when the grid was asked for corners, so every other grid keeps\n"
        "                        // exactly the layers it had.\n"
        "                        if layout.containerLayout.itemCornerRadius > 0.0, let itemLayerValue = itemLayer.layer {\n"
        "                            itemLayerValue.masksToBounds = true\n"
        "                            itemLayerValue.cornerCurve = .continuous\n"
        "                        }\n"
        "                        if transition.animation.isImmediate || isNewlyAdded {\n",
        "grid item clipping",
    )
    text = _replace_once(
        text,
        "                            placeholderLayer.update(size: itemFrame.size)\n",
        "                            placeholderLayer.update(size: itemFrame.size)\n"
        "                            if layout.containerLayout.itemCornerRadius > 0.0 {\n"
        "                                placeholderLayer.cornerRadius = layout.containerLayout.itemCornerRadius\n"
        "                                placeholderLayer.masksToBounds = true\n"
        "                            }\n",
        "grid item shimmer corners",
    )
    text = _replace_once(
        text,
        "                        placeholderLayer.update(size: itemFrame.size)\n"
        "                        usedPlaceholderCount += 1\n",
        "                        placeholderLayer.update(size: itemFrame.size)\n"
        "                        if layout.containerLayout.itemCornerRadius > 0.0 {\n"
        "                            placeholderLayer.cornerRadius = layout.containerLayout.itemCornerRadius\n"
        "                            placeholderLayer.masksToBounds = true\n"
        "                        }\n"
        "                        usedPlaceholderCount += 1\n",
        "grid hole shimmer corners",
    )
    grid_pub_anchor = (
        "    public var cancelExternalContentGestures: (() -> Void)?\n"
        if "    public var cancelExternalContentGestures: (() -> Void)?\n" in text
        else "    public var isScrollEnabled: Bool = true {\n"
    )
    text = _replace_once(
        text,
        grid_pub_anchor,
        "    /// AorusGram: the gap between items and the corners they are drawn with. Read at the next\n"
        "    /// `update`, like the insets are.\n"
        "    public var aorusItemSpacing: CGFloat = 1.0\n"
        "    public var aorusItemCornerRadius: CGFloat = 0.0\n"
        "\n"
        + grid_pub_anchor,
        "grid public tile parameters",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: media grid takes a gap and corners")


def _patch_posts_block(tg: Path) -> None:
    """Lay a profile's posts out as tiles on the page, with badges that read on any picture.

    Upstream lays a profile's posts out edge to edge, doubles one or two of them and centres a
    single one -- one large picture with the page showing down both sides of it -- and marks each
    with small white figures over a dark gradient in its corners: a gallery wall from before the
    profile was a page. Under Interface 2.0 the page is the colour of the photo, and the wall with
    its corner shadows on it is what was reported as looking old.

    So under Interface 2.0, and only on a profile, the posts are tiles laid on the page itself:
    three to a row however many there are, inset from the edges as every block of the page is, a
    few points apart and rounded on a continuous curve. Nothing stands behind them -- a picture is
    its own surface, the way the gift cards on the same page are, and a pane behind the pictures
    only framed them, at the price of a blur the size of the grid. The figures on a tile are
    capsules: the view count with its eye at the bottom left, a video's length at the bottom right
    and the pin or the audience at the top right, each on a pill of translucent black that reads
    over white as well as over black, so the corner gradients go.

    A post opened from a tile grows out of the tile's rounded corners, and one closed goes back into
    them: the viewer was told the tile was square, and closed into a square that turned round only
    once it had landed. The tile handed to the viewer for its way back rounds on the same clock, from
    the viewer's twelve points to the tile's own, and the copy a long press lifts keeps the tile's
    corners while it is on screen and returns to them.

    Cheap where it runs. The badges are drawn once per text and kept, so a grid scrolled back and
    forth asks for no new images; the tiles drop four corner gradients each; and the blur that stood
    behind the grid is gone.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoVisualMediaPaneNode/Sources/PeerInfoStoryPaneNode.swift"
    text = _read(path, "PeerInfoStoryPaneNode.swift")
    if "aorusTileCornerRadius" in text:
        print("InterfaceV2: posts already tiles on the page")
        return
    if _GLASS_IMPORT not in text:
        text = _replace_once(
            text,
            "import ComponentFlow\n",
            "import ComponentFlow\n" + _GLASS_IMPORT,
            "posts glass import",
        )
    posts_update_line = "            self.itemGrid.update(size: size, insets: UIEdgeInsets(top: gridTopInset, left: sideInset, bottom:  listBottomInset, right: sideInset), useSideInsets: !isList, scrollIndicatorInsets: UIEdgeInsets(top: 0.0, left: sideInset, bottom: bottomInset, right: sideInset), lockScrollingAtTop: isScrollingLockedAtTop, fixedItemHeight: fixedItemHeight, fixedItemAspect: fixedItemAspect, adjustForSmallCount: adjustForSmallCount, items: items, theme: self.itemGridBinding.chatPresentationData.theme.theme, synchronous: wasFirstTime ? .full : .none, transition: animateGridItems ? .spring(duration: 0.35) : .immediate)\n"
    posts_pinch_line = "            self.itemGrid.pinchEnabled = items.count > 2 && !self.isReordering\n"
    has_pinch = (posts_pinch_line + posts_update_line) in text
    posts_old = (posts_pinch_line + posts_update_line) if has_pinch else posts_update_line
    text = _replace_once(
        text,
        posts_old,
        "            // AorusGram: under Interface 2.0 a profile's posts are tiles on the page: inset as\n"
        "            // every block of the page is, three to a row however few there are, apart and\n"
        "            // rounded. A bot's preview media keeps its own layout: a footer is laid out\n"
        "            // against the last row there.\n"
        "            var aorusPostsBlock = self.isProfileEmbedded && AorusGlassPane.isEnabled\n"
        "            if case .botPreview = self.scope {\n"
        "                aorusPostsBlock = false\n"
        "            }\n"
        "            var aorusGridInsets = UIEdgeInsets(top: gridTopInset, left: sideInset, bottom: listBottomInset, right: sideInset)\n"
        "            if aorusPostsBlock {\n"
        "                adjustForSmallCount = false\n"
        "                aorusGridInsets.left += AorusGlassPane.blockSideInset\n"
        "                aorusGridInsets.right += AorusGlassPane.blockSideInset\n"
        "                aorusGridInsets.top += 10.0\n"
        "                aorusGridInsets.bottom += 16.0\n"
        "            }\n"
        "            self.itemGrid.aorusItemSpacing = aorusPostsBlock ? PeerInfoStoryPaneNode.aorusTileSpacing : 1.0\n"
        "            self.itemGrid.aorusItemCornerRadius = aorusPostsBlock ? PeerInfoStoryPaneNode.aorusTileCornerRadius : 0.0\n"
        "            self.itemGridBinding.aorusTiles = aorusPostsBlock\n"
        + (posts_pinch_line if has_pinch else "")
        + "            self.itemGrid.update(size: size, insets: aorusGridInsets, useSideInsets: !isList, scrollIndicatorInsets: UIEdgeInsets(top: 0.0, left: sideInset, bottom: bottomInset, right: sideInset), lockScrollingAtTop: isScrollingLockedAtTop, fixedItemHeight: fixedItemHeight, fixedItemAspect: fixedItemAspect, adjustForSmallCount: adjustForSmallCount, items: items, theme: self.itemGridBinding.chatPresentationData.theme.theme, synchronous: wasFirstTime ? .full : .none, transition: animateGridItems ? .spring(duration: 0.35) : .immediate)\n",
        "posts grid layout",
    )
    text = _replace_once(
        text,
        "    private func gridScrollingOffsetUpdated(transition: ContainedViewLayoutTransition) {\n",
        "    /// AorusGram: Interface 2.0's tiles: the gap between two and the corner of each.\n"
        "    static let aorusTileSpacing: CGFloat = 4.0\n"
        "    static let aorusTileCornerRadius: CGFloat = 14.0\n"
        "\n"
        "    private func gridScrollingOffsetUpdated(transition: ContainedViewLayoutTransition) {\n",
        "posts tile metrics",
    )

    # The binding knows whether its tiles are Interface 2.0's, and tells each layer it binds.
    text = _replace_once(
        text,
        "    var revealedSpoilerMessageIds = Set<EngineMessage.Id>()\n",
        "    var revealedSpoilerMessageIds = Set<EngineMessage.Id>()\n"
        "    /// AorusGram: the posts are Interface 2.0's tiles, badged with capsules.\n"
        "    var aorusTiles: Bool = false\n",
        "posts binding tiles",
    )
    text = _replace_once(
        text,
        "        layer.updateDuration(size: layer.bounds.size, viewCount: viewCount,",
        "        layer.aorusTiles = self.aorusTiles\n"
        "        layer.updateDuration(size: layer.bounds.size, viewCount: viewCount,",
        "posts layer tiles",
    )
    text = _replace_once(
        text,
        "    var minFactor: CGFloat = 1.0\n",
        "    var minFactor: CGFloat = 1.0\n"
        "    /// AorusGram: badged as Interface 2.0's tiles, and what the badges were last drawn as.\n"
        "    var aorusTiles: Bool = false\n"
        "    private var aorusAppliedTiles: Bool = false\n",
        "posts layer tiles storage",
    )
    text = _replace_once(
        text,
        "        if self.currentParams == params {\n"
        "            return\n"
        "        }\n",
        "        if self.currentParams == params, self.aorusAppliedTiles == self.aorusTiles {\n"
        "            return\n"
        "        }\n"
        "        self.aorusAppliedTiles = self.aorusTiles\n",
        "posts layer tiles change",
    )
    # Each badge layer is told, before it draws, whether it is a capsule.
    for name in ("viewCountLayer", "durationLayer", "privacyTypeLayer"):
        update = {
            "viewCountLayer": "update(viewCount: viewCount, isMin: isMin)",
            "durationLayer": "update(duration: duration, isMin: isMin)",
            "privacyTypeLayer": "update(topRightIcon: topRightIcon, isMin: isMin)",
        }[name]
        text = _replace_once(
            text,
            f"            if let {name} = self.{name} {{\n"
            f"                {name}.{update}\n",
            f"            if let {name} = self.{name} {{\n"
            f"                {name}.aorusCapsule = self.aorusTiles\n"
            f"                {name}.{update}\n",
            f"posts {name} capsule",
        )
        text = _replace_once(
            text,
            f"                let {name} = DurationLayer()\n",
            f"                let {name} = DurationLayer()\n"
            f"                {name}.aorusCapsule = self.aorusTiles\n",
            f"posts new {name} capsule",
        )
    # No corner gradients under capsules: each pill carries its own contrast.
    # The author's line keeps its own: it is a name, not a capsule.
    for badge, shadow in (("viewCountLayer", "leftShadowLayer"), ("durationLayer", "rightShadowLayer"), ("privacyTypeLayer", "topRightShadowLayer")):
        text = _replace_once(
            text,
            f"        if self.{badge} != nil {{\n"
            f"            if self.{shadow} == nil {{\n",
            f"        if self.{badge} != nil, !self.aorusTiles {{\n"
            f"            if self.{shadow} == nil {{\n",
            f"posts {shadow}",
        )
    # Capsules sit six points in from the tile's edges, on both creation and every layout.
    text = _replace_once(
        text,
        "        let size = self.bounds.size\n"
        "        \n"
        "        if self.viewCountLayer != nil, !self.aorusTiles",
        "        let size = self.bounds.size\n"
        "        self.aorusPlaceCapsules(size: size)\n"
        "        \n"
        "        if self.viewCountLayer != nil, !self.aorusTiles",
        "posts capsules placed on update",
    )
    text = _replace_once(
        text,
        "        if let authorLayer = self.authorLayer {\n"
        "            authorLayer.frame = CGRect(origin: CGPoint(x: 17.0, y: 3.0), size: CGSize())\n"
        "        }\n"
        "        \n"
        "        if let leftShadowLayer = self.leftShadowLayer {\n",
        "        if let authorLayer = self.authorLayer {\n"
        "            authorLayer.frame = CGRect(origin: CGPoint(x: 17.0, y: 3.0), size: CGSize())\n"
        "        }\n"
        "        self.aorusPlaceCapsules(size: size)\n"
        "        \n"
        "        if let leftShadowLayer = self.leftShadowLayer {\n",
        "posts capsules placed on layout",
    )
    text = _replace_once(
        text,
        "    func updateSelection(theme: CheckNodeTheme, isSelected: Bool?, animated: Bool) {\n"
        "        if let isSelected = isSelected {\n"
        "            if let selectionLayer = self.selectionLayer {\n"
        "                selectionLayer.updateSelected(isSelected, animated: animated)\n"
        "            } else {\n"
        "                let selectionLayer = GridMessageSelectionLayer(theme: theme)\n"
        "                selectionLayer.updateSelected(isSelected, animated: false)\n"
        "                self.selectionLayer = selectionLayer\n"
        "                self.addSublayer(selectionLayer)\n",
        "    /// AorusGram: a capsule's corner six points in from the tile's, each layer anchored where\n"
        "    /// its contents' gravity anchors it -- the same zero-sized frames the stock badges use.\n"
        "    private func aorusPlaceCapsules(size: CGSize) {\n"
        "        guard self.aorusTiles else {\n"
        "            return\n"
        "        }\n"
        "        let inset = AorusPostBadge.inset\n"
        "        self.viewCountLayer?.frame = CGRect(origin: CGPoint(x: inset, y: size.height - inset), size: CGSize())\n"
        "        self.durationLayer?.frame = CGRect(origin: CGPoint(x: size.width - inset, y: size.height - inset), size: CGSize())\n"
        "        self.privacyTypeLayer?.frame = CGRect(origin: CGPoint(x: size.width - inset, y: inset), size: CGSize())\n"
        "    }\n"
        "\n"
        "    func updateSelection(theme: CheckNodeTheme, isSelected: Bool?, animated: Bool) {\n"
        "        if let isSelected = isSelected {\n"
        "            if let selectionLayer = self.selectionLayer {\n"
        "                selectionLayer.updateSelected(isSelected, animated: animated)\n"
        "            } else {\n"
        "                let selectionLayer = GridMessageSelectionLayer(theme: theme)\n"
        "                selectionLayer.updateSelected(isSelected, animated: false)\n"
        "                self.selectionLayer = selectionLayer\n"
        "                self.addSublayer(selectionLayer)\n",
        "posts capsule placement",
    )

    # The capsules themselves.
    text = _replace_once(
        text,
        "    func update(viewCount: Int32, isMin: Bool) {\n"
        "        if isMin {\n",
        "    /// AorusGram: drawn as Interface 2.0's capsule rather than as figures over a gradient.\n"
        "    var aorusCapsule: Bool = false\n"
        "\n"
        "    func update(viewCount: Int32, isMin: Bool) {\n"
        "        if self.aorusCapsule, !isMin {\n"
        "            self.contents = AorusPostBadge.viewCount(viewCount)?.cgImage\n"
        "            return\n"
        "        }\n"
        "        if isMin {\n",
        "posts view count capsule",
    )
    text = _replace_once(
        text,
        "    func update(duration: Int32, isMin: Bool) {\n"
        "        if isMin {\n",
        "    func update(duration: Int32, isMin: Bool) {\n"
        "        if self.aorusCapsule, !isMin {\n"
        "            self.contents = AorusPostBadge.duration(duration)?.cgImage\n"
        "            return\n"
        "        }\n"
        "        if isMin {\n",
        "posts duration capsule",
    )
    text = _replace_once(
        text,
        "    func update(topRightIcon: ItemTopRightIcon, isMin: Bool) {\n"
        "        if isMin {\n",
        "    func update(topRightIcon: ItemTopRightIcon, isMin: Bool) {\n"
        "        if self.aorusCapsule, !isMin {\n"
        "            self.contents = AorusPostBadge.icon(topRightIcon)?.cgImage\n"
        "            return\n"
        "        }\n"
        "        if isMin {\n",
        "posts icon capsule",
    )
    text = _replace_once(
        text,
        "private enum ItemTopRightIcon {\n",
        "/// AorusGram: Interface 2.0's badges on a profile's posts: a pill of translucent black with\n"
        "/// white on it, which reads on a white picture and on a black one alike. Each text is drawn once\n"
        "/// and kept -- a grid reuses its layers as it scrolls and rebinds them every time -- and the cache\n"
        "/// is emptied as a whole once it holds more than a screenful of different ones.\n"
        "private enum AorusPostBadge {\n"
        "    static let inset: CGFloat = 6.0\n"
        "    private static let height: CGFloat = 20.0\n"
        "    private static let fill = UIColor(white: 0.0, alpha: 0.42)\n"
        "    private static let font = Font.with(size: 11.0, design: .round, weight: .semibold, traits: [.monospacedNumbers])\n"
        "    private static var cache: [String: UIImage] = [:]\n"
        "\n"
        "    private static let eye: UIImage? = AorusPostBadge.glyph(UIImage(systemName: \"eye.fill\", withConfiguration: UIImage.SymbolConfiguration(pointSize: 9.0, weight: .semibold)), side: 11.0)\n"
        "    private static let pin: UIImage? = AorusPostBadge.glyph(UIImage(bundleImageName: \"Chat/Message/Pinned\"), side: 11.0)\n"
        "    private static let contacts: UIImage? = AorusPostBadge.glyph(privacyTypeContactsImage, side: 12.0)\n"
        "    private static let closeFriends: UIImage? = AorusPostBadge.glyph(privacyTypeCloseFriendsImage, side: 12.0)\n"
        "    private static let selected: UIImage? = AorusPostBadge.glyph(privacyTypeSelectedImage, side: 12.0)\n"
        "\n"
        "    static func viewCount(_ count: Int32) -> UIImage? {\n"
        "        let text: String\n"
        "        if count >= 1_000_000 {\n"
        "            text = AorusPostBadge.abbreviated(Double(count) / 1_000_000.0, suffix: \"M\")\n"
        "        } else if count >= 1_000 {\n"
        "            text = AorusPostBadge.abbreviated(Double(count) / 1_000.0, suffix: \"K\")\n"
        "        } else {\n"
        "            text = \"\\(count)\"\n"
        "        }\n"
        "        return AorusPostBadge.capsule(key: \"v\" + text, icon: AorusPostBadge.eye, text: text)\n"
        "    }\n"
        "\n"
        "    static func duration(_ duration: Int32) -> UIImage? {\n"
        "        let text = stringForDuration(duration)\n"
        "        return AorusPostBadge.capsule(key: \"d\" + text, icon: nil, text: text)\n"
        "    }\n"
        "\n"
        "    static func icon(_ icon: ItemTopRightIcon) -> UIImage? {\n"
        "        switch icon {\n"
        "        case .pinned:\n"
        "            return AorusPostBadge.capsule(key: \"p\", icon: AorusPostBadge.pin, text: nil)\n"
        "        case .privacyContacts:\n"
        "            return AorusPostBadge.capsule(key: \"c\", icon: AorusPostBadge.contacts, text: nil)\n"
        "        case .privacyCloseFriends:\n"
        "            return AorusPostBadge.capsule(key: \"f\", icon: AorusPostBadge.closeFriends, text: nil)\n"
        "        case .privacySelected:\n"
        "            return AorusPostBadge.capsule(key: \"s\", icon: AorusPostBadge.selected, text: nil)\n"
        "        }\n"
        "    }\n"
        "\n"
        "    /// One decimal while it says something -- 1.5K, 12K -- and none once it would not.\n"
        "    private static func abbreviated(_ value: Double, suffix: String) -> String {\n"
        "        if value < 10.0 {\n"
        "            let tenths = (value * 10.0).rounded(.down) / 10.0\n"
        "            if tenths == tenths.rounded(.down) {\n"
        "                return \"\\(Int(tenths))\\(suffix)\"\n"
        "            }\n"
        "            return String(format: \"%.1f\", tenths) + suffix\n"
        "        }\n"
        "        return \"\\(Int(value))\\(suffix)\"\n"
        "    }\n"
        "\n"
        "    /// A glyph in white, fitted inside a square of `side`.\n"
        "    private static func glyph(_ image: UIImage?, side: CGFloat) -> UIImage? {\n"
        "        guard let image, let tinted = generateTintedImage(image: image, color: .white), tinted.size.width > 0.0, tinted.size.height > 0.0 else {\n"
        "            return nil\n"
        "        }\n"
        "        let scale = min(1.0, side / max(tinted.size.width, tinted.size.height))\n"
        "        let size = CGSize(width: floor(tinted.size.width * scale), height: floor(tinted.size.height * scale))\n"
        "        return generateImage(size, rotatedContext: { size, context in\n"
        "            context.clear(CGRect(origin: CGPoint(), size: size))\n"
        "            UIGraphicsPushContext(context)\n"
        "            tinted.draw(in: CGRect(origin: CGPoint(), size: size))\n"
        "            UIGraphicsPopContext()\n"
        "        })\n"
        "    }\n"
        "\n"
        "    /// A pill as tall as `height`: round at the ends, the glyph and the text in its middle, and a\n"
        "    /// circle when there is a glyph and nothing else.\n"
        "    private static func capsule(key: String, icon: UIImage?, text: String?) -> UIImage? {\n"
        "        if let cached = AorusPostBadge.cache[key] {\n"
        "            return cached\n"
        "        }\n"
        "        var string: NSAttributedString?\n"
        "        var textSize = CGSize()\n"
        "        if let text {\n"
        "            let value = NSAttributedString(string: text, font: AorusPostBadge.font, textColor: .white)\n"
        "            let bounds = value.boundingRect(with: CGSize(width: 200.0, height: 100.0), options: .usesLineFragmentOrigin, context: nil)\n"
        "            textSize = CGSize(width: ceil(bounds.width), height: ceil(bounds.height))\n"
        "            string = value\n"
        "        }\n"
        "        let iconSize = icon?.size ?? CGSize()\n"
        "        let spacing: CGFloat = icon != nil && string != nil ? 3.0 : 0.0\n"
        "        let content = iconSize.width + spacing + textSize.width\n"
        "        let height = AorusPostBadge.height\n"
        "        let width = string == nil ? height : max(height, ceil(content + 14.0))\n"
        "        let image = generateImage(CGSize(width: width, height: height), rotatedContext: { size, context in\n"
        "            context.clear(CGRect(origin: CGPoint(), size: size))\n"
        "            context.setFillColor(AorusPostBadge.fill.cgColor)\n"
        "            context.addPath(UIBezierPath(roundedRect: CGRect(origin: CGPoint(), size: size), cornerRadius: size.height * 0.5).cgPath)\n"
        "            context.fillPath()\n"
        "            UIGraphicsPushContext(context)\n"
        "            var x = floor((size.width - content) * 0.5)\n"
        "            if let icon {\n"
        "                icon.draw(in: CGRect(origin: CGPoint(x: x, y: floor((size.height - iconSize.height) * 0.5)), size: iconSize))\n"
        "                x += iconSize.width + spacing\n"
        "            }\n"
        "            string?.draw(at: CGPoint(x: x, y: floor((size.height - textSize.height) * 0.5)))\n"
        "            UIGraphicsPopContext()\n"
        "        })\n"
        "        if AorusPostBadge.cache.count >= 96 {\n"
        "            AorusPostBadge.cache.removeAll()\n"
        "        }\n"
        "        AorusPostBadge.cache[key] = image\n"
        "        return image\n"
        "    }\n"
        "}\n"
        "\n"
        "private enum ItemTopRightIcon {\n",
        "posts badge capsules",
    )

    # A post opens out of the tile's corners and closes back into them.
    text = _replace_once(
        text,
        "                        sourceCornerRadius: 0.0,\n",
        "                        sourceCornerRadius: self.itemGrid.aorusItemCornerRadius,\n",
        "posts open from rounded tile",
    )
    text = _replace_once(
        text,
        "                            let itemRect = self.itemGrid.frameForItem(layer: foundItemLayer)\n"
        "                            return StoryContainerScreen.TransitionOut(\n",
        "                            let itemRect = self.itemGrid.frameForItem(layer: foundItemLayer)\n"
        "                            let aorusTileCornerRadius = self.itemGrid.aorusItemCornerRadius\n"
        "                            return StoryContainerScreen.TransitionOut(\n",
        "posts close radius",
    )
    text = _replace_once(
        text,
        "                                        return ItemTransitionView(itemLayer: foundItemLayer)\n",
        "                                        return ItemTransitionView(itemLayer: foundItemLayer, aorusCornerRadius: aorusTileCornerRadius)\n",
        "posts close copy rounds",
    )
    text = _replace_once(
        text,
        "                                destinationCornerRadius: 0.0,\n",
        "                                destinationCornerRadius: aorusTileCornerRadius,\n",
        "posts close into rounded tile",
    )
    text = _replace_once(
        text,
        "destinationRect: foundItemLayer?.frame ?? .zero, destinationCornerRadius: 0.0),",
        "destinationRect: foundItemLayer?.frame ?? .zero, destinationCornerRadius: self.itemGrid.aorusItemCornerRadius),",
        "posts editor closes into rounded tile",
    )
    text = _replace_once(
        text,
        "    init(itemLayer: CALayer?) {\n"
        "        self.itemLayer = itemLayer\n"
        "        \n"
        "        super.init(frame: CGRect())\n",
        "    /// AorusGram: the tile's corner this copy lands in, and the viewer's it leaves: rounded on\n"
        "    /// the clock that moves it. Zero leaves the copy square, as upstream's is.\n"
        "    private let aorusCornerRadius: CGFloat\n"
        "    private static let aorusViewerCornerRadius: CGFloat = 12.0\n"
        "\n"
        "    init(itemLayer: CALayer?, aorusCornerRadius: CGFloat = 0.0) {\n"
        "        self.itemLayer = itemLayer\n"
        "        self.aorusCornerRadius = aorusCornerRadius\n"
        "        \n"
        "        super.init(frame: CGRect())\n"
        "        \n"
        "        if aorusCornerRadius > 0.0 {\n"
        "            self.layer.masksToBounds = true\n"
        "            self.layer.cornerCurve = .continuous\n"
        "            self.layer.cornerRadius = ItemTransitionView.aorusViewerCornerRadius\n"
        "        }\n",
        "posts transition copy corners",
    )
    text = _replace_once(
        text,
        "    func update(state: StoryContainerScreen.TransitionState, transition: ComponentTransition) {\n"
        "        let size = state.sourceSize.interpolate(to: state.destinationSize, amount: state.progress)\n",
        "    func update(state: StoryContainerScreen.TransitionState, transition: ComponentTransition) {\n"
        "        let size = state.sourceSize.interpolate(to: state.destinationSize, amount: state.progress)\n"
        "        if self.aorusCornerRadius > 0.0 {\n"
        "            let viewer = ItemTransitionView.aorusViewerCornerRadius\n"
        "            transition.setCornerRadius(layer: self.layer, cornerRadius: viewer + (self.aorusCornerRadius - viewer) * state.progress)\n"
        "        }\n",
        "posts transition copy rounds on the clock",
    )
    # A long press lifts a copy of the tile; it keeps the tile's corners at rest.
    text = _replace_once(
        text,
        "        self.itemView = ItemTransitionView(itemLayer: itemLayer)\n"
        "        self.itemLayer = itemLayer\n",
        "        self.itemView = ItemTransitionView(itemLayer: itemLayer)\n"
        "        self.itemLayer = itemLayer\n"
        "        // AorusGram: the tile's own corner, which is not square under Interface 2.0.\n"
        "        let aorusRestCornerRadius = itemLayer.cornerRadius\n",
        "posts lifted copy corner",
    )
    text = _replace_once(
        text,
        "        self.contextSourceNode.contentNode.view.addSubview(self.itemView)\n"
        "        self.itemView.clipsToBounds = true\n",
        "        self.contextSourceNode.contentNode.view.addSubview(self.itemView)\n"
        "        self.itemView.clipsToBounds = true\n"
        "        self.itemView.layer.cornerRadius = aorusRestCornerRadius\n"
        "        self.itemView.layer.cornerCurve = .continuous\n",
        "posts lifted copy corners",
    )
    text = _replace_once(
        text,
        "            transition.updateCornerRadius(layer: self.itemView.layer, cornerRadius: isExtracted ? 10.0 : 0.0)\n",
        "            transition.updateCornerRadius(layer: self.itemView.layer, cornerRadius: isExtracted ? max(10.0, aorusRestCornerRadius) : aorusRestCornerRadius)\n",
        "posts lifted copy returns to its corners",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: posts are tiles on the page")


def _patch_media_list_block(tg: Path) -> None:
    """Make a profile's list tabs -- files, music, voice messages -- a blur block of its page.

    Those three tabs are the media pane in its list form: rows laid one under another over a card
    Telegram draws as a rounded rectangle tinted with `itemBlocksBackgroundColor`. Over a page
    sampled from the photo that card is the dark slab the voice messages were reported sitting
    on. Under Interface 2.0 the card becomes an `AorusBlurBlockView`, laid where the card is and
    following it as the list scrolls, and the rows are bound in a palette derived for this peer's
    page, so their titles, dates and play buttons are the page's ink over the block. The page is
    asked of this peer rather than of the shared slot, and followed when paging through the
    avatars repaints it.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoVisualMediaPaneNode/Sources/PeerInfoVisualMediaPaneNode.swift"
    text = _read(path, "PeerInfoVisualMediaPaneNode.swift")
    if "aorusListBlockView" in text:
        print("InterfaceV2: list tabs already a blur block")
        return
    for module in ("GlassBackgroundComponent", "AorusGramUI"):
        if f"import {module}\n" not in text:
            text = _replace_once(text, "import ComponentFlow\n", f"import ComponentFlow\nimport {module}\n", f"list tab {module} import")
    text = _replace_once(
        text,
        "    private let listMaskView: UIImageView\n",
        "    private let listMaskView: UIImageView\n"
        "    // AorusGram: under Interface 2.0 the card behind a list tab is a blur block of this peer's\n"
        "    // page, and the rows on it are drawn in that page's palette.\n"
        "    private var aorusListBlockView: AorusBlurBlockView?\n"
        "    private var aorusListPage: AorusBlurBlockView.Page?\n"
        "    private var aorusPageObserver: NSObjectProtocol?\n"
        "    private var aorusPageTheme: (source: PresentationTheme, page: UIColor, derived: PresentationTheme)?\n",
        "list tab block storage",
    )
    text = _replace_once(
        text,
        "    deinit {\n        self.listDisposable.dispose()\n",
        "    deinit {\n"
        "        if let aorusPageObserver = self.aorusPageObserver {\n"
        "            NotificationCenter.default.removeObserver(aorusPageObserver)\n"
        "        }\n"
        "        self.listDisposable.dispose()\n",
        "list tab page observer teardown",
    )
    # A theme emission rebinds the rows; in the page's palette, not the application's.
    if "        self.itemGridBinding.updatePresentationData(presentationData: presentationData)\n" in text:
        text = _replace_once(
            text,
            "        self.itemGridBinding.updatePresentationData(presentationData: presentationData)\n",
            "        let presentationData = self.aorusPagePresentationData(presentationData)\n"
            "        self.itemGridBinding.updatePresentationData(presentationData: presentationData)\n",
            "list tab palette on theme change",
        )
    else:
        text = _replace_once(
            text,
            "            strongSelf.itemGridBinding.updatePresentationData(presentationData: presentationData)\n",
            "            let presentationData = strongSelf.aorusPagePresentationData(presentationData)\n"
            "            strongSelf.itemGridBinding.updatePresentationData(presentationData: presentationData)\n",
            "list tab palette on theme change",
        )
    list_bg_frame_13_5 = (
        "        transition.updateFrame(view: self.listBackgroundView, frame: listBackgroundFrame)\n"
        "        transition.updateFrame(view: self.listMaskView, frame: listMaskFrame)\n"
        "        transition.updateFrame(view: self.islandView, frame: listBackgroundFrame)\n"
        "    }\n"
    )
    list_bg_frame_old = (
        "        transition.updateFrame(view: self.listBackgroundView, frame: listBackgroundFrame)\n"
        "        transition.updateFrame(view: self.listMaskView, frame: listMaskFrame)\n"
        "    }\n"
    )
    list_bg_frame = list_bg_frame_13_5 if list_bg_frame_13_5 in text else list_bg_frame_old
    text = _replace_once(
        text,
        list_bg_frame,
        list_bg_frame[:-6]
        + "        self.aorusLayoutListBlock(frame: listBackgroundFrame, transition: transition)\n"
        "    }\n"
        "\n"
        "    /// AorusGram: whether this pane is a list tab of a profile under Interface 2.0.\n"
        "    private var aorusUsesPageBlock: Bool {\n"
        "        guard AorusInterfaceV2Run.isEnabled, !AorusOldInterface.isEnabled else {\n"
        "            return false\n"
        "        }\n"
        "        switch self.contentType {\n"
        "        case .files, .music, .voiceAndVideoMessages:\n"
        "            return true\n"
        "        default:\n"
        "            return false\n"
        "        }\n"
        "    }\n"
        "\n"
        "    /// AorusGram: this peer's page: its own sampled colour, the profile on screen's before it\n"
        "    /// has one, the theme's page before either.\n"
        "    private func aorusPageColor(_ presentationData: PresentationData) -> UIColor? {\n"
        "        guard self.aorusUsesPageBlock else {\n"
        "            return nil\n"
        "        }\n"
        "        return AorusGlassProfileTint.pageBackgroundColor(for: self.peerId.id._internalGetInt64Value()) ?? AorusGlassProfileTint.pageBackgroundColor ?? presentationData.theme.list.blocksBackgroundColor\n"
        "    }\n"
        "\n"
        "    /// AorusGram: the palette of this peer's page, derived once per theme and page.\n"
        "    private func aorusPagePresentationData(_ presentationData: PresentationData) -> PresentationData {\n"
        "        guard let page = self.aorusPageColor(presentationData) else {\n"
        "            return presentationData\n"
        "        }\n"
        "        if let cached = self.aorusPageTheme, cached.source === presentationData.theme, cached.page.isEqual(page) {\n"
        "            return presentationData.withUpdated(theme: cached.derived)\n"
        "        }\n"
        "        let derived = presentationData.theme.aorusGlassTheme(dark: !AorusGlassPane.isLight(page))\n"
        "        self.aorusPageTheme = (presentationData.theme, page, derived)\n"
        "        return presentationData.withUpdated(theme: derived)\n"
        "    }\n"
        "\n"
        "    /// AorusGram: the rows in the page's palette, rebound only when it is not the one they\n"
        "    /// already have; and, once, the page followed, since paging through the avatars changes it\n"
        "    /// and none of the parameters the wrapper lays this pane out with.\n"
        "    private func aorusFollowPage(_ presentationData: PresentationData) {\n"
        "        guard self.aorusUsesPageBlock else {\n"
        "            return\n"
        "        }\n"
        "        if self.aorusPageObserver == nil {\n"
        "            self.aorusPageObserver = NotificationCenter.default.addObserver(forName: AorusGlassProfileTint.pageDidChangeNotification, object: nil, queue: .main) { [weak self] _ in\n"
        "                guard let self, let source = self.currentParams?.presentationData else {\n"
        "                    return\n"
        "                }\n"
        "                self.aorusApplyPagePalette(source)\n"
        "                self.updateListBackground(transition: .immediate)\n"
        "            }\n"
        "        }\n"
        "        self.aorusApplyPagePalette(presentationData)\n"
        "    }\n"
        "\n"
        "    private func aorusApplyPagePalette(_ presentationData: PresentationData) {\n"
        "        let derived = self.aorusPagePresentationData(presentationData)\n"
        "        guard self.itemGridBinding.chatPresentationData.theme.theme !== derived.theme else {\n"
        "            return\n"
        "        }\n"
        "        self.itemGridBinding.updatePresentationData(presentationData: derived)\n"
        "        self.itemGrid.updatePresentationData(theme: derived.theme)\n"
        "        guard let (size, topInset, sideInset, bottomInset, _, _, _, _, _, _) = self.currentParams else {\n"
        "            return\n"
        "        }\n"
        "        let listSideInset = sideInset + 16.0\n"
        "        self.itemGrid.forEachVisibleItem { item in\n"
        "            guard let itemView = item.view as? ItemView, let item = itemView.item else {\n"
        "                return\n"
        "            }\n"
        "            itemView.bind(\n"
        "                item: item,\n"
        "                presentationData: self.itemGridBinding.chatPresentationData,\n"
        "                context: self.itemGridBinding.context,\n"
        "                chatLocation: self.itemGridBinding.chatLocation,\n"
        "                interaction: self.itemGridBinding.listItemInteraction,\n"
        "                isSelected: self.chatControllerInteraction.selectionState?.selectedIds.contains(item.message.id),\n"
        "                size: CGSize(width: size.width, height: itemView.bounds.height),\n"
        + (
            "                insets: UIEdgeInsets(top: topInset, left: listSideInset, bottom: bottomInset, right: listSideInset),\n"
            "                tintsText: self.itemGridBinding.tintsListItems,\n"
            "                baseTheme: self.itemGridBinding.baseTheme?(),\n"
            "                tintTransition: nil\n"
            if "tintsText: self.itemGridBinding.tintsListItems" in text
            else "                insets: UIEdgeInsets(top: topInset, left: listSideInset, bottom: bottomInset, right: listSideInset)\n"
        )
        + "            )\n"
        "        }\n"
        "    }\n"
        "\n"
        "    /// AorusGram: the blur block in the place of the card, following it as the list scrolls.\n"
        "    /// The material is only redone when its size or the page under it changes.\n"
        "    private func aorusLayoutListBlock(frame: CGRect, transition: ContainedViewLayoutTransition) {\n"
        "        guard self.aorusUsesPageBlock else {\n"
        "            return\n"
        "        }\n"
        "        self.listBackgroundView.isHidden = true\n"
        "        let blockView: AorusBlurBlockView\n"
        "        if let current = self.aorusListBlockView {\n"
        "            blockView = current\n"
        "        } else {\n"
        "            blockView = AorusBlurBlockView()\n"
        "            blockView.frame = frame\n"
        "            self.aorusListBlockView = blockView\n"
        "            (self.listBackgroundView.superview ?? self.view).insertSubview(blockView, aboveSubview: self.listBackgroundView)\n"
        "        }\n"
        "        let pageColor = self.aorusPageTheme?.page ?? AorusGlassPane.profilePageColor\n"
        "        let page = AorusBlurBlockView.Page(color: pageColor, isDark: pageColor.map { !AorusGlassPane.isLight($0) } ?? AorusGlassPane.profilePageIsDark)\n"
        "        let sizeChanged = blockView.bounds.size != frame.size\n"
        "        transition.updateFrame(view: blockView, frame: frame)\n"
        "        if sizeChanged || self.aorusListPage != page {\n"
        "            self.aorusListPage = page\n"
        "            blockView.update(size: frame.size, cornerRadius: AorusGlassPane.blockCornerRadius, page: page, transition: .immediate)\n"
        "        }\n"
        "    }\n",
        "list tab blur block",
    )
    text = _replace_once(
        text,
        "    public func update(size: CGSize, topInset: CGFloat, sideInset: CGFloat, bottomInset: CGFloat, deviceMetrics: DeviceMetrics, visibleHeight: CGFloat, isScrollingLockedAtTop: Bool, expandProgress: CGFloat, navigationHeight: CGFloat, presentationData: PresentationData, synchronous: Bool, transition: ContainedViewLayoutTransition) {\n"
        "        self.currentParams = (size, topInset, sideInset, bottomInset, deviceMetrics, visibleHeight, isScrollingLockedAtTop, expandProgress, navigationHeight, presentationData)\n",
        "    public func update(size: CGSize, topInset: CGFloat, sideInset: CGFloat, bottomInset: CGFloat, deviceMetrics: DeviceMetrics, visibleHeight: CGFloat, isScrollingLockedAtTop: Bool, expandProgress: CGFloat, navigationHeight: CGFloat, presentationData: PresentationData, synchronous: Bool, transition: ContainedViewLayoutTransition) {\n"
        "        self.currentParams = (size, topInset, sideInset, bottomInset, deviceMetrics, visibleHeight, isScrollingLockedAtTop, expandProgress, navigationHeight, presentationData)\n"
        "        // AorusGram: before the grid is laid out, so its rows are made in the page's palette.\n"
        "        self.aorusFollowPage(presentationData)\n",
        "list tab palette on layout",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: a profile's list tabs are a blur block of its page")


def _patch_links_page_ink(tg: Path) -> None:
    """Draw a profile's links tab in the ink of the page it is on.

    The links tab is a chat history list in its list form, which lays its rows straight over the
    pane, and the pane is the profile's page under Interface 2.0. Its rows took the application's
    palette, white letters in the dark theme over whatever the photo made the page. They are
    handed this peer's page palette instead, kept in step with the page as the avatars are paged
    through, the way the other tabs follow it.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoPanes/Sources/Panes/PeerInfoListPaneNode.swift"
    if not path.is_file():
        path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/Panes/PeerInfoListPaneNode.swift"
    text = _read(path, "PeerInfoListPaneNode.swift")
    if "aorusPagePresentationData" in text:
        print("InterfaceV2: links tab already in the page's ink")
        return
    if "import AorusGramUI\n" not in text:
        text = _replace_once(text, "import PeerInfoPaneNode\n", "import PeerInfoPaneNode\nimport AorusGramUI\n", "links tab import")
    text = _replace_once(
        text,
        "        self.listNode = context.sharedContext.makeChatHistoryListNode(context: context, updatedPresentationData: updatedPresentationData ?? (context.sharedContext.currentPresentationData.with({ $0 }), context.sharedContext.presentationData),",
        "        // AorusGram: under Interface 2.0 the rows lie on this peer's page, and are drawn in its ink.\n"
        "        let aorusPresentationData = PeerInfoListPaneNode.aorusPagePresentationData(updatedPresentationData ?? (context.sharedContext.currentPresentationData.with({ $0 }), context.sharedContext.presentationData), peerId: peerId)\n"
        "        self.listNode = context.sharedContext.makeChatHistoryListNode(context: context, updatedPresentationData: aorusPresentationData,",
        "links tab page palette",
    )
    list_cls_13_5 = "public final class PeerInfoListPaneNode: ASDisplayNode, PeerInfoPaneNode {\n"
    list_cls_old = "final class PeerInfoListPaneNode: ASDisplayNode, PeerInfoPaneNode {\n"
    list_cls = list_cls_13_5 if list_cls_13_5 in text else list_cls_old
    text = _replace_once(
        text,
        list_cls,
        list_cls +
        "    /// AorusGram: the presentation data the rows are drawn from, in the palette of this peer's\n"
        "    /// page and re-sent whenever the page changes. Unchanged outside Interface 2.0.\n"
        "    private static func aorusPagePresentationData(_ base: (initial: PresentationData, signal: Signal<PresentationData, NoError>), peerId: EnginePeer.Id) -> (initial: PresentationData, signal: Signal<PresentationData, NoError>) {\n"
        "        guard AorusInterfaceV2Run.isEnabled, !AorusOldInterface.isEnabled else {\n"
        "            return base\n"
        "        }\n"
        "        let peerKey = peerId.id._internalGetInt64Value()\n"
        "        let derive: (PresentationData) -> PresentationData = { presentationData in\n"
        "            guard let page = AorusGlassProfileTint.pageBackgroundColor(for: peerKey) ?? AorusGlassProfileTint.pageBackgroundColor else {\n"
        "                return presentationData\n"
        "            }\n"
        "            return presentationData.withUpdated(theme: presentationData.theme.aorusGlassTheme(dark: !AorusGlassPane.isLight(page)))\n"
        "        }\n"
        "        let pageChanges = Signal<Void, NoError> { subscriber in\n"
        "            subscriber.putNext(Void())\n"
        "            let observer = NotificationCenter.default.addObserver(forName: AorusGlassProfileTint.pageDidChangeNotification, object: nil, queue: .main) { _ in\n"
        "                subscriber.putNext(Void())\n"
        "            }\n"
        "            return ActionDisposable {\n"
        "                NotificationCenter.default.removeObserver(observer)\n"
        "            }\n"
        "        }\n"
        "        return (initial: derive(base.initial), signal: combineLatest(base.signal, pageChanges) |> map { presentationData, _ in derive(presentationData) })\n"
        "    }\n"
        "\n",
        "links tab palette helper",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: the links tab is drawn in its page's ink")


def _patch_members_pane_glass(tg: Path) -> None:
    """Give the members list the page it sits on instead of a black card.

    Every other pane in a profile goes transparent under Interface 2.0 and lets the page show
    through. This one cannot, because its block is not drawn the way the rest of the client draws
    blocks: it is two opaque rectangles instead of a row background. A rounded one tinted with
    `itemBlocksBackgroundColor` behind the list, and a second one above it -- white everywhere
    except a rounded hole punched in the middle -- tinted with the page colour so that the hole
    reads as the block's shape. That second rectangle is the black frame around the members list,
    the 16pt gutter down each side and the four corners the radius leaves out.

    Turning it off is not an option: the hole is what keeps the first row's avatar inside the
    block's rounded corner, and the tap highlight, which runs the full width of a row, inside its
    sides. So it goes on painting -- the page instead of the theme.

    Which is two different things, because the page has two forms. For a peer with no photo the
    page is a flat colour, and it is `blocksBackgroundColor`, the very colour this mask already
    uses: nothing to change. For a peer with a photo the page is Telegram's own bottom blur block
    kept as one row and stretched over the whole screen, so there the mask stops painting and
    becomes the mask of a view holding that same row -- laid over the screen backdrop's own
    rectangle, converted into this pane's coordinates. Not over the pane's bounds: the two are
    stretched to different heights, and anything with a gradient down it would meet itself at the
    pane's top edge as a join.

    The block behind the rows becomes a blur block, cornered at the same 26 as every other block on
    the page.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoPanes/Sources/Panes/PeerInfoMembersPane.swift"
    if not path.is_file():
        path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/Panes/PeerInfoMembersPane.swift"
    text = _read(path, "PeerInfoMembersPane.swift")
    if "aorusPageFillView" in text:
        print("InterfaceV2: members pane already shows the page")
        return
    if _GLASS_IMPORT not in text:
        text = _replace_once(
            text,
            "import Display\n",
            "import Display\n" + _GLASS_IMPORT + "import ComponentFlow\nimport AorusGramUI\n",
            "members pane import",
        )
    members_cls_13_5 = "public final class PeerInfoMembersPaneNode: ASDisplayNode, PeerInfoPaneNode, PeerInfoIslandPane {\n"
    members_cls_old = "final class PeerInfoMembersPaneNode: ASDisplayNode, PeerInfoPaneNode {\n"
    members_cls = members_cls_13_5 if members_cls_13_5 in text else members_cls_old
    text = _replace_once(
        text,
        members_cls,
        members_cls.replace(" {\n", ", AorusPageBackdropPane {\n", 1),
        "members pane backdrop conformance",
    )
    text = _replace_once(
        text,
        "    private let listMaskView: UIImageView\n",
        "    private let listMaskView: UIImageView\n"
        "    // AorusGram: the peer whose page this pane sits on, kept in the form the tint is\n"
        "    // keyed by, and the blur block and page fill that replace the card under Interface 2.0.\n"
        "    private let aorusPeerId: Int64\n"
        "    private var aorusGlassBackgroundView: AorusBlurBlockView?\n"
        "    // The fill is two views: a plain one cut to the shape of the rows, and the picture\n"
        "    // inside it. They have to be two, because the shape is measured in the pane's own\n"
        "    // coordinates and the picture is laid over the screen's backdrop -- which begins a few\n"
        "    // hundred points above the pane, and often at a negative y from here.\n"
        "    private var aorusPageFillView: UIView?\n"
        "    private var aorusPageImageView: UIImageView?\n"
        "    // The screen's own backdrop, so its rectangle can be asked for rather than guessed at.\n"
        "    // Weak and re-found on demand: it belongs to the screen, not to this pane.\n"
        "    private weak var aorusPageBackdropView: UIView?\n"
        "    // What the two rectangles were last laid out at, and the theme they were laid out from,\n"
        "    // so a page that changes under a pane that is not being laid out can still be answered.\n"
        "    private var aorusLastBackgroundFrame: CGRect?\n"
        "    private var aorusPresentationData: PresentationData?\n"
        "    private var aorusPageObserver: NSObjectProtocol?\n"
        "    // The flat colour the page is when there is no stretched photo to lay under it, and\n"
        "    // what the mask is handed back if a photo it was shaping ever goes away.\n"
        "    //\n"
        "    // The peer\'s own page colour comes first. A profile whose header is a Premium\n"
        "    // background rather than a photograph publishes a colour and no image, so that\n"
        "    // colour is the whole of what its page is -- and falling straight to the theme is\n"
        "    // what left this pane a black rectangle inside a page that was the right colour\n"
        "    // everywhere around it.\n"
        "    private var aorusPageFallbackColor: UIColor = .clear\n"
        "    \n"
        "    // The colour to paint the page with *right now*, resolved at the moment of drawing\n"
        "    // rather than remembered.\n"
        "    //\n"
        "    // The frame around the card is what gives the block its rounded corners: it is a\n"
        "    // stretched image of the page with a rounded hole in it, and it only reads as a shape\n"
        "    // if it is actually painted. Reading a stored property here is what made the tab come\n"
        "    // out square on one visit and rounded on the next -- the property starts at `.clear`,\n"
        "    // and whether it had been filled in yet depended on whether `update(presentationData:)`\n"
        "    // had run before the first layout pass.\n"
        "    //\n"
        "    // The peer\'s own colour first, then the theme's page, which is what a peer without a\n"
        "    // photo stands on and what its profile publishes for it. The slot the screens share\n"
        "    // comes after both: while a member opened from this list is on top, it holds the\n"
        "    // member's page, not this one.\n"
        "    private var aorusResolvedPageColor: UIColor {\n"
        "        return AorusGlassProfileTint.pageBackgroundColor(for: self.aorusPeerId)\n"
        "            ?? self.aorusPresentationData?.theme.list.blocksBackgroundColor\n"
        "            ?? AorusGlassProfileTint.pageBackgroundColor\n"
        "            ?? self.aorusPageFallbackColor\n"
        "    }\n"
        "    \n"
        "    // Which way this pane's rows have to read, asked of this pane's own peer rather\n"
        "    // than of the slot the whole app shares.\n"
        "    //\n"
        "    // The slot belongs to whichever profile laid out last. Opening a member from this\n"
        "    // list publishes the member's page into it and posts the page notification, which\n"
        "    // wakes every pane in the stack -- this one included, still alive behind the profile\n"
        "    // that was just pushed -- and it rebuilt its rows in the member's ink. Nothing ever\n"
        "    // rebuilt them again, so the list came back with black names on a dark page. Asking\n"
        "    // this peer removes the question rather than answering it later.\n"
        "    private var aorusPageIsDark: Bool {\n"
        "        if let color = AorusGlassProfileTint.pageBackgroundColor(for: self.aorusPeerId) {\n"
        "            return !AorusGlassPane.isLight(color)\n"
        "        }\n"
        "        // No colour of its own: a peer without a photo stands on the theme's page, which\n"
        "        // is what its profile publishes for it -- not the last profile's, which is what\n"
        "        // the shared slot holds while a member opened from this list is on top.\n"
        "        if let theme = self.aorusPresentationData?.theme {\n"
        "            return !AorusGlassPane.isLight(theme.list.blocksBackgroundColor)\n"
        "        }\n"
        "        return AorusGlassPane.profilePageIsDark\n"
        "    }\n",
        "members pane properties",
    )
    text = _replace_once(
        text,
        "        self.context = context\n"
        "        self.membersContext = membersContext\n",
        "        self.context = context\n"
        "        self.membersContext = membersContext\n"
        "        self.aorusPeerId = peerId.id._internalGetInt64Value()\n",
        "members pane peer id",
    )
    text = _replace_once(
        text,
        "        self.listNode.visibleContentOffsetChanged = { [weak self] _, transition in\n",
        "        // AorusGram: paging through a peer's avatars changes the page under the profile, and\n"
        "        // nothing tells a pane about it. PeerInfoPaneWrapper.update memoises its parameters\n"
        "        // and returns early when none of them have changed -- and a swipe between two photos\n"
        "        // changes none of them: same size, same insets, same visible height. So the pane kept\n"
        "        // the previous photo's backdrop until the reader happened to scroll it, which is the\n"
        "        // report this answers. Listened for here instead, where the pane can lay its own two\n"
        "        // rectangles out again without the wrapper being involved at all.\n"
        "        self.aorusPageObserver = NotificationCenter.default.addObserver(forName: AorusGlassProfileTint.pageDidChangeNotification, object: nil, queue: .main) { [weak self] _ in\n"
        "            self?.aorusPageDidChange()\n"
        "        }\n"
        "        \n"
        "        self.listNode.visibleContentOffsetChanged = { [weak self] _, transition in\n",
        "members pane page observer",
    )
    text = _replace_once(
        text,
        "    deinit {\n"
        "        self.disposable?.dispose()\n"
        "    }\n",
        "    deinit {\n"
        "        self.disposable?.dispose()\n"
        "        if let aorusPageObserver = self.aorusPageObserver {\n"
        "            NotificationCenter.default.removeObserver(aorusPageObserver)\n"
        "        }\n"
        "    }\n",
        "members pane observer teardown",
    )
    text = _replace_once(
        text,
        "        self.currentParams = (size, isScrollingLockedAtTop)\n",
        "        self.currentParams = (size, isScrollingLockedAtTop)\n"
        "        // AorusGram: the rows are built from the theme this promise carries, so routing it\n"
        "        // here is what gives them the white labels and hairline separators of every section\n"
        "        // on the page above them. It also turns their block fill into the marker colour,\n"
        "        // which is the other half of why the card below can be cleared rather than painted.\n"
        "        //\n"
        "        // The underived one is kept as well, because the derivation depends on the page: the\n"
        "        // ink is whatever reads over it, and a peer's photos are not all light or all dark.\n"
        "        // Swiping to a pale avatar has to re-derive from here rather than reuse a theme whose\n"
        "        // labels were white for the one before it.\n"
        "        self.aorusPresentationData = presentationData\n"
        "        var presentationData = presentationData\n"
        "        if AorusGlassPane.isEnabled {\n"
        "            presentationData = presentationData.withUpdated(theme: presentationData.theme.aorusGlassTheme(dark: self.aorusPageIsDark))\n"
        "        }\n"
        "        self.aorusPageFallbackColor = presentationData.theme.list.blocksBackgroundColor\n",
        "members pane theme",
    )
    members_tints_13_5 = (
        "        if self.animatesThemeChanges {\n"
        "            transition.updateTintColor(view: self.listBackgroundView, color: presentationData.theme.list.itemBlocksBackgroundColor)\n"
        "        } else {\n"
        "            self.listBackgroundView.tintColor = presentationData.theme.list.itemBlocksBackgroundColor\n"
        "        }\n"
        "        // The corner masks follow a theme change as the list background does: a template image whose tint animates (v2's\n"
        "        // coloured profile switching to the plain page as its tabs pin); today's sets it.\n"
        "        let maskColor = self.islandMaskColor ?? presentationData.theme.list.blocksBackgroundColor\n"
        "        if self.animatesThemeChanges {\n"
        "            peerInfoApplyPageTint(view: self.listMaskView, color: maskColor, transition: transition)\n"
        "        } else {\n"
        "            self.listMaskView.tintColor = maskColor\n"
        "        }\n"
    )
    members_tints_old = (
        "        self.listBackgroundView.tintColor = presentationData.theme.list.itemBlocksBackgroundColor\n"
        "        self.listMaskView.tintColor = presentationData.theme.list.blocksBackgroundColor\n"
    )
    if members_tints_13_5 in text:
        text = _replace_once(
            text,
            members_tints_13_5,
            "        // AorusGram: clear, because the blur block laid behind it under Interface 2.0 is the\n"
            "        // card now, and anything painted over that material flattens it. The mask keeps\n"
            "        // the page colour it always had unless it has been taken over as the shape of the\n"
            "        // page fill, where opaque white is what gives the template image an alpha to cut\n"
            "        // with -- updateListBackground above has already decided which of the two it is.\n"
            "        let aorusBgTint = AorusGlassPane.isEnabled ? UIColor.clear : presentationData.theme.list.itemBlocksBackgroundColor\n"
            "        if self.animatesThemeChanges {\n"
            "            transition.updateTintColor(view: self.listBackgroundView, color: aorusBgTint)\n"
            "        } else {\n"
            "            self.listBackgroundView.tintColor = aorusBgTint\n"
            "        }\n"
            "        let maskColor = self.aorusPageFillView != nil ? UIColor.white : (AorusGlassPane.isEnabled ? self.aorusResolvedPageColor : (self.islandMaskColor ?? presentationData.theme.list.blocksBackgroundColor))\n"
            "        if self.animatesThemeChanges {\n"
            "            peerInfoApplyPageTint(view: self.listMaskView, color: maskColor, transition: transition)\n"
            "        } else {\n"
            "            self.listMaskView.tintColor = maskColor\n"
            "        }\n",
            "members pane tints",
        )
    else:
        text = _replace_once(
            text,
            members_tints_old,
            "        // AorusGram: clear, because the blur block laid behind it under Interface 2.0 is the\n"
            "        // card now, and anything painted over that material flattens it. The mask keeps\n"
            "        // the page colour it always had unless it has been taken over as the shape of the\n"
            "        // page fill, where opaque white is what gives the template image an alpha to cut\n"
            "        // with -- updateListBackground above has already decided which of the two it is.\n"
            "        self.listBackgroundView.tintColor = AorusGlassPane.isEnabled ? UIColor.clear : presentationData.theme.list.itemBlocksBackgroundColor\n"
            "        self.listMaskView.tintColor = self.aorusPageFillView != nil ? UIColor.white : self.aorusResolvedPageColor\n",
            "members pane tints",
        )
    members_frame_13_5 = (
        "        transition.updateFrame(view: self.listBackgroundView, frame: listBackgroundFrame)\n"
        "        transition.updateFrame(view: self.listMaskView, frame: listMaskFrame)\n"
        "        transition.updateFrame(view: self.islandView, frame: listBackgroundFrame)\n"
        "    }\n"
    )
    members_frame_old = (
        "        transition.updateFrame(view: self.listBackgroundView, frame: listBackgroundFrame)\n"
        "        transition.updateFrame(view: self.listMaskView, frame: listMaskFrame)\n"
        "    }\n"
    )
    members_frame = members_frame_13_5 if members_frame_13_5 in text else members_frame_old
    text = _replace_once(
        text,
        members_frame,
        members_frame[:-6]
        + "        self.aorusUpdateGlass(backgroundFrame: listBackgroundFrame, transition: transition)\n"
        "    }\n"
        "    \n"
        "    // AorusGram: the blur this pane's block is made of, and the page that shows through\n"
        "    // the frame around it. Called from the same place the two rectangles are laid out, so\n"
        "    // it tracks them through every scroll without a second pass.\n"
        "    private func aorusUpdateGlass(backgroundFrame: CGRect, transition: ContainedViewLayoutTransition) {\n"
        "        self.aorusLastBackgroundFrame = backgroundFrame\n"
        "        guard AorusGlassPane.isEnabled else {\n"
        "            self.aorusReleaseMask()\n"
        "            if let glassView = self.aorusGlassBackgroundView {\n"
        "                self.aorusGlassBackgroundView = nil\n"
        "                glassView.removeFromSuperview()\n"
        "            }\n"
        "            return\n"
        "        }\n"
        "        \n"
        "        let glassView: AorusBlurBlockView\n"
        "        if let current = self.aorusGlassBackgroundView {\n"
        "            glassView = current\n"
        "        } else {\n"
        "            glassView = AorusBlurBlockView()\n"
        "            glassView.frame = backgroundFrame\n"
        "            self.aorusGlassBackgroundView = glassView\n"
        "            self.view.insertSubview(glassView, at: 0)\n"
        "        }\n"
        "        transition.updateFrame(view: glassView, frame: backgroundFrame)\n"
        "        glassView.update(\n"
        "            size: backgroundFrame.size,\n"
        "            cornerRadius: 26.0,\n"
        "            // The page this block sits on, not the app's theme. This pane's own peer, as\n"
        "            // the rows ask it, so the block and the names on it can never disagree about\n"
        "            // which side of readable the page is -- and a profile opened from this list\n"
        "            // cannot repaint it behind its back.\n"
        "            page: AorusBlurBlockView.Page(color: self.aorusResolvedPageColor, isDark: self.aorusPageIsDark),\n"
        "            transition: .immediate\n"
        "        )\n"
        "        \n"
        "        // No picture means a peer with no photo, and there the page is one flat colour that\n"
        "        // the mask is already painting. Nothing to take over.\n"
        "        guard let pageImage = AorusGlassProfileTint.pageBackgroundImage(for: self.aorusPeerId) else {\n"
        "            self.aorusReleaseMask()\n"
        "            return\n"
        "        }\n"
        "        let fillView: UIView\n"
        "        let imageView: UIImageView\n"
        "        if let currentFill = self.aorusPageFillView, let currentImage = self.aorusPageImageView {\n"
        "            fillView = currentFill\n"
        "            imageView = currentImage\n"
        "        } else {\n"
        "            fillView = UIView()\n"
        "            fillView.isUserInteractionEnabled = false\n"
        "            imageView = AorusProfilePageImageView(peerId: self.aorusPeerId)\n"
        "            imageView.contentMode = .scaleToFill\n"
        "            imageView.layer.magnificationFilter = .linear\n"
        "            imageView.isUserInteractionEnabled = false\n"
        "            fillView.addSubview(imageView)\n"
        "            self.aorusPageFillView = fillView\n"
        "            self.aorusPageImageView = imageView\n"
        "            // The mask leaves the hierarchy to become one: a view cannot both be a subview\n"
        "            // and shape another. Its frame goes on being set by the caller above, and it\n"
        "            // still lands in the right place, because the view it now cuts covers the\n"
        "            // pane's own bounds -- the same space that frame was always measured in.\n"
        "            self.listMaskView.removeFromSuperview()\n"
        "            self.listMaskView.tintColor = .white\n"
        "            fillView.mask = self.listMaskView\n"
        "            self.view.addSubview(fillView)\n"
        "        }\n"
        "        fillView.frame = CGRect(origin: CGPoint(), size: self.listNode.visibleSize)\n"
        "        if imageView.image !== pageImage {\n"
        "            imageView.image = pageImage\n"
        "        }\n"
        "        // The picture goes exactly where the screen's own backdrop is, converted into this\n"
        "        // pane's coordinates -- not over the pane's bounds. Both views then stretch one image\n"
        "        // over one rectangle, so the row of it at the pane's top edge is the row the page has\n"
        "        // immediately above that edge, whatever the pane's height happens to be. Stretching\n"
        "        // the same picture over two different rectangles is what put a visible join across the\n"
        "        // top of the members tab; the page is a single row again now and has nothing down it to\n"
        "        // line up, but the alignment is what keeps that true of any page it is handed.\n"
        "        //\n"
        "        // With no backdrop found -- which would mean the screen has not laid one out -- the\n"
        "        // pane's own bounds are the honest fallback rather than nothing at all.\n"
        "        var imageFrame = CGRect(origin: CGPoint(), size: self.listNode.visibleSize)\n"
        "        if let backdropView = self.aorusPageBackdrop() {\n"
        "            imageFrame = self.view.convert(backdropView.bounds, from: backdropView)\n"
        "        }\n"
        "        imageView.frame = imageFrame\n"
        "    }\n"
        "    \n"
        "    // AorusGram: the screen's backdrop, looked up once and kept until it goes away. Walking\n"
        "    // up from here rather than being handed down: the pane is built by the pane container,\n"
        "    // which knows nothing about the page, and every view between the two is Telegram's.\n"
        "    private func aorusPageBackdrop() -> UIView? {\n"
        "        if let existing = self.aorusPageBackdropView, existing.superview != nil {\n"
        "            return existing\n"
        "        }\n"
        "        var ancestor: UIView? = self.view.superview\n"
        "        while let current = ancestor {\n"
        "            for subview in current.subviews {\n"
        "                if subview.tag == AorusGlassProfileTint.backdropTag {\n"
        "                    self.aorusPageBackdropView = subview\n"
        "                    return subview\n"
        "                }\n"
        "            }\n"
        "            ancestor = current.superview\n"
        "        }\n"
        "        return nil\n"
        "    }\n"
        "    \n"
        "    // AorusGram: put the page back where the screen has it, without a layout pass.\n"
        "    //\n"
        "    // The picture is laid over the screen's backdrop rectangle converted into this\n"
        "    // pane's coordinates, and that conversion stops being true the moment the pane\n"
        "    // moves. Dragging between two tabs moves it on every frame of the drag and changes\n"
        "    // none of the parameters PeerInfoPaneWrapper.update memoises, so the pane is never\n"
        "    // laid out again and the picture slides along with it -- the frame around the block\n"
        "    // then shows the page's colour from a couple of hundred points further along, which\n"
        "    // is the grey gutter that was photographed mid-swipe. Called from the wrapper ahead\n"
        "    // of its memo; one convert and one frame, so it costs nothing to call per frame.\n"
        "    func aorusUpdatePageBackdropPosition() {\n"
        "        guard let imageView = self.aorusPageImageView, let backdropView = self.aorusPageBackdrop() else {\n"
        "            return\n"
        "        }\n"
        "        let imageFrame = self.view.convert(backdropView.bounds, from: backdropView)\n"
        "        if imageView.frame != imageFrame {\n"
        "            imageView.frame = imageFrame\n"
        "        }\n"
        "    }\n"
        "    \n"
        "    // AorusGram: the page changed under a pane nobody is laying out -- an avatar was swiped.\n"
        "    // Both halves have to follow it: the picture, and the ink the rows are drawn in, which is\n"
        "    // derived from the page and so is not the same ink for a pale photo as for a dark one.\n"
        "    private func aorusPageDidChange() {\n"
        "        guard AorusGlassPane.isEnabled else {\n"
        "            return\n"
        "        }\n"
        "        if let presentationData = self.aorusPresentationData {\n"
        "            let aorusTheme = presentationData.theme.aorusGlassTheme(dark: self.aorusPageIsDark)\n"
        "            self.aorusPageFallbackColor = aorusTheme.list.blocksBackgroundColor\n"
        "            self.presentationDataPromise.set(.single(presentationData.withUpdated(theme: aorusTheme)))\n"
        "        }\n"
        "        if let backgroundFrame = self.aorusLastBackgroundFrame {\n"
        "            self.aorusUpdateGlass(backgroundFrame: backgroundFrame, transition: .immediate)\n"
        "        }\n"
        "        if self.aorusPageFillView == nil {\n"
        "            self.listMaskView.tintColor = self.aorusResolvedPageColor\n"
        "        }\n"
        "    }\n"
        "    \n"
        "    // AorusGram: hand the mask back its place above the list, and its own paint with it.\n"
        "    private func aorusReleaseMask() {\n"
        "        guard let fillView = self.aorusPageFillView else {\n"
        "            return\n"
        "        }\n"
        "        self.aorusPageFillView = nil\n"
        "        self.aorusPageImageView = nil\n"
        "        fillView.mask = nil\n"
        "        fillView.removeFromSuperview()\n"
        "        self.listMaskView.tintColor = self.aorusResolvedPageColor\n"
        "        self.view.addSubview(self.listMaskView)\n"
        "    }\n",
        "members pane glass",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: members pane shows the page")


def _patch_groups_pane_glass(tg: Path) -> None:
    """Give the groups tab the same blur block the members tab has, instead of a black rectangle.

    This is the tab a bot's profile calls "Groups" -- the groups it has been added to -- and on any
    other peer the groups you have in common. It is built the way the members tab is built, out of
    the same two opaque rectangles: a rounded one behind the list and a second one above it with a
    rounded hole punched in the middle, so the hole reads as the block's shape and keeps the first
    row's avatar inside its corner. Everything `_patch_members_pane_glass` says about why those two
    cannot simply be turned off applies here word for word, and so does what it does about it: the
    card becomes a blur block at the same 26, and the frame around it paints the page.

    What is different is the rows, and it is the whole of what was reported. The members tab is
    built from `ContactsPeerItem` at `hideBackground: true`, which never assigns its background node
    a colour at all; this one is built from `ItemListPeerItem` at `style: .plain`, which paints
    `plainBackgroundColor` behind every row -- pure black under the dark theme. So the rows covered
    the card, corners and all, and the tab came out as the black oval the reader photographed. Even
    upstream that is a rough edge: black rows over a near-black card. Here they take the block style
    instead, whose fill is the marker Interface 2.0 paints everywhere else -- a 255th of an alpha,
    which the glass below shows straight through -- and the glass style's own metrics, which is what
    puts their height and their separator insets where the members tab already has them.

    `displayBackground: false` is the parameter that looks like it does this, and it does nothing.
    `ItemListPeerItemNode` sets `backgroundNode.isHidden` from it and then, later in the same apply
    block, assigns that property again from `displayDecorations`, which defaults to true. The second
    assignment wins for every caller, so the fill was never hidden. That is why this tab was still
    being photographed as a black oval after it had supposedly been fixed, and it is worth knowing
    before anyone reaches for that parameter again.

    The rows also have to be told when the ink changes. This pane has no `presentationDataPromise`
    to push a theme through -- its rows are built by `updatePeers` out of `currentParams` -- so the
    derived theme is routed in at the top of `update`, and the entry carries the page it was built
    for so that the list's merge can see a swipe to a paler photo as a change worth rebuilding.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoPanes/Sources/Panes/PeerInfoGroupsInCommonPaneNode.swift"
    if not path.is_file():
        path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/Panes/PeerInfoGroupsInCommonPaneNode.swift"
    text = _read(path, "PeerInfoGroupsInCommonPaneNode.swift")
    if "aorusPageFillView" in text:
        print("InterfaceV2: groups pane already shows the page")
        return
    if _GLASS_IMPORT not in text:
        text = _replace_once(
            text,
            "import Display\n",
            "import Display\n" + _GLASS_IMPORT + "import ComponentFlow\nimport AorusGramUI\n",
            "groups pane import",
        )
    groups_cls_13_5 = "public final class PeerInfoGroupsInCommonPaneNode: ASDisplayNode, PeerInfoPaneNode, PeerInfoIslandPane, ListViewItemNodeAccessibilityFocusHost {\n"
    groups_cls_old = "final class PeerInfoGroupsInCommonPaneNode: ASDisplayNode, PeerInfoPaneNode {\n"
    groups_cls = groups_cls_13_5 if groups_cls_13_5 in text else groups_cls_old
    text = _replace_once(
        text,
        groups_cls,
        groups_cls.replace(" {\n", ", AorusPageBackdropPane {\n", 1),
        "groups pane backdrop conformance",
    )
    is_13_5_groups = "private enum GroupsInCommonListEntry:" in text
    if not is_13_5_groups:
        text = _replace_once(
            text,
            "private struct GroupsInCommonListEntry: Comparable, Identifiable {\n"
            "    var index: Int\n"
            "    var peer: EnginePeer\n",
            "private struct GroupsInCommonListEntry: Comparable, Identifiable {\n"
            "    var index: Int\n"
            "    var peer: EnginePeer\n"
            "    // AorusGram: which of the two inks this row was built for. Interface 2.0 takes a row's\n"
            "    // colours from the page under the profile, and the page is whatever the avatar sampled to,\n"
            "    // so a pale photo wants near-black labels where a dark one wants white. The list's merge\n"
            "    // only rebuilds an entry it can see a difference in, and without this it can see none --\n"
            "    // the group has not changed -- so paging to a photo the other side of readable would leave\n"
            "    // the labels behind.\n"
            "    //\n"
            "    // Passed in rather than defaulted from the shared page slot. That slot belongs to\n"
            "    // whichever profile laid out last, and an entry that reads it is stamped with a stranger's\n"
            "    // ink the moment another profile is pushed over this one.\n"
            "    var aorusPageIsDark: Bool\n",
            "groups pane entry page",
        )
        text = _replace_once(
            text,
            "                entries.append(GroupsInCommonListEntry(index: entries.count, peer: EnginePeer(peer)))\n",
            "                entries.append(GroupsInCommonListEntry(index: entries.count, peer: EnginePeer(peer), aorusPageIsDark: self.aorusPageIsDark))\n",
            "groups pane entry ink",
        )
        text = _replace_once(
            text,
            "    static func ==(lhs: GroupsInCommonListEntry, rhs: GroupsInCommonListEntry) -> Bool {\n"
            "        return lhs.peer == rhs.peer\n"
            "    }\n",
            "    static func ==(lhs: GroupsInCommonListEntry, rhs: GroupsInCommonListEntry) -> Bool {\n"
            "        return lhs.peer == rhs.peer && lhs.aorusPageIsDark == rhs.aorusPageIsDark\n"
            "    }\n",
            "groups pane entry equality",
        )
    groups_item_13_5 = "            let item = ItemListPeerItem(presentationData: ItemListPresentationData(presentationData), dateTimeFormat:"
    groups_item_old = "        return ItemListPeerItem(presentationData: ItemListPresentationData(presentationData), dateTimeFormat:"
    if groups_item_13_5 in text:
        text = _replace_once(
            text,
            groups_item_13_5,
            "            // AorusGram: glass metrics and block style under Interface 2.0 so rows stay transparent over the blur block.\n"
            "            let item = ItemListPeerItem(presentationData: ItemListPresentationData(presentationData), systemStyle: AorusGlassPane.isEnabled ? .glass : .legacy, dateTimeFormat:",
            "groups pane item style",
        )
        text = _replace_once(
            text,
            "            }, hasTopStripe: false, hasBottomStripe: !isLast, noInsets: true, noCorners: true, style: .plain, displayBackground: false)\n",
            "            }, hasTopStripe: false, hasBottomStripe: !isLast, noInsets: true, noCorners: true, style: AorusGlassPane.isEnabled ? .blocks : .plain, displayBackground: false)\n",
            "groups pane item background",
        )
    else:
        text = _replace_once(
            text,
            groups_item_old,
            "        // AorusGram: the glass style's own metrics -- a row a point taller and its separator\n"
            "        // held 16 off the right edge -- so this tab and the members tab, which is built from a\n"
            "        // different item entirely, do not sit at two different rhythms inside the same profile.\n"
            "        //\n"
            "        // And the block style below, which is the whole of what stops this tab painting itself\n"
            "        // black. `style` decides two colours inside ItemListPeerItem and nothing else -- the\n"
            "        // row's fill and its separator. Every inset, corner and stripe comes from the\n"
            "        // neighbours and from noInsets/noCorners, which are passed either way. Plain fills with\n"
            "        // plainBackgroundColor, black under the dark theme, and a run of those rows covered the\n"
            "        // glass card completely: the black oval this tab was photographed as. Blocks fills with\n"
            "        // itemBlocksBackgroundColor, which under Interface 2.0's derived theme is the block\n"
            "        // marker -- black at one 255th of an alpha, the same not-quite-nothing every other row\n"
            "        // on the page paints -- so the glass below shows through. The separator moves from\n"
            "        // itemPlainSeparatorColor to itemBlocksSeparatorColor, and the derived theme sets both\n"
            "        // to the same hairline, so that half of the switch is a no-op by construction.\n"
            "        //\n"
            "        // Asking for displayBackground: false is what this did before, and it does nothing at\n"
            "        // all: the item node sets backgroundNode.isHidden from it and then, five hundred lines\n"
            "        // later in the same apply block, assigns it again from displayDecorations, which\n"
            "        // defaults to true. The second assignment wins, so the fill was never hidden -- which\n"
            "        // is why the tab went on being reported as black after it had supposedly been fixed.\n"
            "        return ItemListPeerItem(presentationData: ItemListPresentationData(presentationData), systemStyle: AorusGlassPane.isEnabled ? .glass : .legacy, dateTimeFormat:",
            "groups pane item style",
        )
        text = _replace_once(
            text,
            "        }, hasTopStripe: false, noInsets: true, noCorners: true, style: .plain)\n",
            "        }, hasTopStripe: false, noInsets: true, noCorners: true, style: AorusGlassPane.isEnabled ? .blocks : .plain)\n",
            "groups pane item background",
        )
    text = _replace_once(
        text,
        "    private let listMaskView: UIImageView\n",
        "    private let listMaskView: UIImageView\n"
        "    // AorusGram: the peer whose page this pane sits on, in the form the tint is keyed by.\n"
        "    // Computed rather than stored: the pane is handed the id already and one form of it is\n"
        "    // enough to keep in sync.\n"
        "    private var aorusPeerId: Int64 {\n"
        "        return self.peerId.id._internalGetInt64Value()\n"
        "    }\n"
        "    // The blur block and the page fill that replace the card under Interface 2.0. The fill is two\n"
        "    // views: a plain one cut to the shape of the rows, and the picture inside it. They have to\n"
        "    // be two, because the shape is measured in the pane's own coordinates and the picture is\n"
        "    // laid over the screen's backdrop -- which begins a few hundred points above the pane, and\n"
        "    // often at a negative y from here.\n"
        "    private var aorusGlassBackgroundView: AorusBlurBlockView?\n"
        "    private var aorusPageFillView: UIView?\n"
        "    private var aorusPageImageView: UIImageView?\n"
        "    // The screen's own backdrop, so its rectangle can be asked for rather than guessed at.\n"
        "    // Weak and re-found on demand: it belongs to the screen, not to this pane.\n"
        "    private weak var aorusPageBackdropView: UIView?\n"
        "    // What the two rectangles were last laid out at, and the theme they were laid out from,\n"
        "    // so a page that changes under a pane that is not being laid out can still be answered.\n"
        "    private var aorusLastBackgroundFrame: CGRect?\n"
        "    private var aorusPresentationData: PresentationData?\n"
        "    private var aorusPageObserver: NSObjectProtocol?\n"
        "    // The flat colour the page is when there is no stretched photo to lay under it, and\n"
        "    // what the mask is handed back if a photo it was shaping ever goes away.\n"
        "    //\n"
        "    // The peer\'s own page colour comes first. A profile whose header is a Premium\n"
        "    // background rather than a photograph publishes a colour and no image, so that\n"
        "    // colour is the whole of what its page is -- and falling straight to the theme is\n"
        "    // what left this pane a black rectangle inside a page that was the right colour\n"
        "    // everywhere around it.\n"
        "    private var aorusPageFallbackColor: UIColor = .clear\n"
        "    \n"
        "    // The colour to paint the page with *right now*, resolved at the moment of drawing\n"
        "    // rather than remembered.\n"
        "    //\n"
        "    // The frame around the card is what gives the block its rounded corners: it is a\n"
        "    // stretched image of the page with a rounded hole in it, and it only reads as a shape\n"
        "    // if it is actually painted. Reading a stored property here is what made the tab come\n"
        "    // out square on one visit and rounded on the next -- the property starts at `.clear`,\n"
        "    // and whether it had been filled in yet depended on whether `update(presentationData:)`\n"
        "    // had run before the first layout pass.\n"
        "    //\n"
        "    // The peer\'s own colour first, then the theme's page, which is what a peer without a\n"
        "    // photo stands on and what its profile publishes for it. The slot the screens share\n"
        "    // comes after both: while a member opened from this list is on top, it holds the\n"
        "    // member's page, not this one.\n"
        "    private var aorusResolvedPageColor: UIColor {\n"
        "        return AorusGlassProfileTint.pageBackgroundColor(for: self.aorusPeerId)\n"
        "            ?? self.aorusPresentationData?.theme.list.blocksBackgroundColor\n"
        "            ?? AorusGlassProfileTint.pageBackgroundColor\n"
        "            ?? self.aorusPageFallbackColor\n"
        "    }\n"
        "    \n"
        "    // Which way this pane's rows have to read, asked of this pane's own peer rather\n"
        "    // than of the slot the whole app shares.\n"
        "    //\n"
        "    // The slot belongs to whichever profile laid out last. Opening a member from this\n"
        "    // list publishes the member's page into it and posts the page notification, which\n"
        "    // wakes every pane in the stack -- this one included, still alive behind the profile\n"
        "    // that was just pushed -- and it rebuilt its rows in the member's ink. Nothing ever\n"
        "    // rebuilt them again, so the list came back with black names on a dark page. Asking\n"
        "    // this peer removes the question rather than answering it later.\n"
        "    private var aorusPageIsDark: Bool {\n"
        "        if let color = AorusGlassProfileTint.pageBackgroundColor(for: self.aorusPeerId) {\n"
        "            return !AorusGlassPane.isLight(color)\n"
        "        }\n"
        "        // No colour of its own: a peer without a photo stands on the theme's page, which\n"
        "        // is what its profile publishes for it -- not the last profile's, which is what\n"
        "        // the shared slot holds while a member opened from this list is on top.\n"
        "        if let theme = self.aorusPresentationData?.theme {\n"
        "            return !AorusGlassPane.isLight(theme.list.blocksBackgroundColor)\n"
        "        }\n"
        "        return AorusGlassPane.profilePageIsDark\n"
        "    }\n",
        "groups pane properties",
    )
    groups_obs_anchor = (
        "        self.listView.onVisibleWindowChanged = { [weak self] in\n"
        if "        self.listView.onVisibleWindowChanged = { [weak self] in\n" in text
        else "        self.listNode.visibleContentOffsetChanged = { [weak self] _, transition in\n"
    )
    text = _replace_once(
        text,
        groups_obs_anchor,
        "        // AorusGram: paging through a peer's avatars changes the page under the profile, and\n"
        "        // nothing tells a pane about it -- PeerInfoPaneWrapper.update memoises its parameters\n"
        "        // and a swipe between two photos changes none of them. Listened for here instead,\n"
        "        // where the pane can lay its own rectangles out again and rebuild its rows in the new\n"
        "        // ink without the wrapper being involved at all.\n"
        "        self.aorusPageObserver = NotificationCenter.default.addObserver(forName: AorusGlassProfileTint.pageDidChangeNotification, object: nil, queue: .main) { [weak self] _ in\n"
        "            self?.aorusPageDidChange()\n"
        "        }\n"
        "        \n"
        + groups_obs_anchor,
        "groups pane page observer",
    )
    text = _replace_once(
        text,
        "    deinit {\n"
        "        self.disposable?.dispose()\n"
        "    }\n",
        "    deinit {\n"
        "        self.disposable?.dispose()\n"
        "        if let aorusPageObserver = self.aorusPageObserver {\n"
        "            NotificationCenter.default.removeObserver(aorusPageObserver)\n"
        "        }\n"
        "    }\n",
        "groups pane observer teardown",
    )
    groups_params_13_5 = (
        "        let previousParams = self.currentParams\n"
        "        let isFirstLayout = previousParams == nil\n"
        "        let themeUpdated = previousParams.flatMap { $0.presentationData.theme !== presentationData.theme } ?? false\n"
        "        let sideInsetUpdated = previousParams.flatMap { $0.sideInset != sideInset } ?? false\n"
        "        self.currentParams = (size, topInset, sideInset, bottomInset, isScrollingLockedAtTop, presentationData)\n"
    )
    if groups_params_13_5 in text:
        text = _replace_once(
            text,
            groups_params_13_5,
            "        let previousParams = self.currentParams\n"
            "        let isFirstLayout = previousParams == nil\n"
            "        // AorusGram: derive the page theme before themeUpdated and currentParams so rows track the page ink.\n"
            "        self.aorusPresentationData = presentationData\n"
            "        var presentationData = presentationData\n"
            "        if AorusGlassPane.isEnabled {\n"
            "            presentationData = presentationData.withUpdated(theme: presentationData.theme.aorusGlassTheme(dark: self.aorusPageIsDark))\n"
            "        }\n"
            "        self.aorusPageFallbackColor = presentationData.theme.list.blocksBackgroundColor\n"
            "        let themeUpdated = previousParams.flatMap { $0.presentationData.theme !== presentationData.theme } ?? false\n"
            "        let sideInsetUpdated = previousParams.flatMap { $0.sideInset != sideInset } ?? false\n"
            "        self.currentParams = (size, topInset, sideInset, bottomInset, isScrollingLockedAtTop, presentationData)\n",
            "groups pane theme",
        )
    else:
        text = _replace_once(
            text,
            "        let isFirstLayout = self.currentParams == nil\n"
            "        self.currentParams = (size, isScrollingLockedAtTop, presentationData)\n",
            "        let isFirstLayout = self.currentParams == nil\n"
            "        // AorusGram: the rows are built from whatever theme currentParams is holding, so the\n"
            "        // derived one goes in here -- that is what gives them the white labels and hairline\n"
            "        // separators of every section on the page above them.\n"
            "        //\n"
            "        // The underived one is kept as well, because the derivation depends on the page: the\n"
            "        // ink is whatever reads over it, and a peer's photos are not all light or all dark.\n"
            "        // Swiping to a pale avatar has to re-derive from that rather than from a theme whose\n"
            "        // labels were already white for the photo before it -- deriving twice is a no-op.\n"
            "        self.aorusPresentationData = presentationData\n"
            "        var presentationData = presentationData\n"
            "        if AorusGlassPane.isEnabled {\n"
            "            presentationData = presentationData.withUpdated(theme: presentationData.theme.aorusGlassTheme(dark: self.aorusPageIsDark))\n"
            "        }\n"
            "        self.aorusPageFallbackColor = presentationData.theme.list.blocksBackgroundColor\n"
            "        self.currentParams = (size, isScrollingLockedAtTop, presentationData)\n",
            "groups pane theme",
        )
    groups_tints_13_5 = (
        "        if self.animatesThemeChanges {\n"
        "            transition.updateTintColor(view: self.listBackgroundView, color: presentationData.theme.list.itemBlocksBackgroundColor)\n"
        "        } else {\n"
        "            self.listBackgroundView.tintColor = presentationData.theme.list.itemBlocksBackgroundColor\n"
        "        }\n"
        "        // The corner masks follow a theme change as the list background does: a template image whose tint animates (v2's\n"
        "        // coloured profile switching to the plain page as its tabs pin); today's sets it.\n"
        "        let maskColor = self.islandMaskColor ?? presentationData.theme.list.blocksBackgroundColor\n"
        "        if self.animatesThemeChanges {\n"
        "            peerInfoApplyPageTint(view: self.listMaskView, color: maskColor, transition: transition)\n"
        "        } else {\n"
        "            self.listMaskView.tintColor = maskColor\n"
        "        }\n"
    )
    if groups_tints_13_5 in text:
        text = _replace_once(
            text,
            groups_tints_13_5,
            "        // AorusGram: clear under Interface 2.0 because the blur block behind it is the card now.\n"
            "        let aorusBgTint = AorusGlassPane.isEnabled ? UIColor.clear : presentationData.theme.list.itemBlocksBackgroundColor\n"
            "        if self.animatesThemeChanges {\n"
            "            transition.updateTintColor(view: self.listBackgroundView, color: aorusBgTint)\n"
            "        } else {\n"
            "            self.listBackgroundView.tintColor = aorusBgTint\n"
            "        }\n"
            "        let maskColor = self.aorusPageFillView != nil ? UIColor.white : (AorusGlassPane.isEnabled ? self.aorusResolvedPageColor : (self.islandMaskColor ?? presentationData.theme.list.blocksBackgroundColor))\n"
            "        if self.animatesThemeChanges {\n"
            "            peerInfoApplyPageTint(view: self.listMaskView, color: maskColor, transition: transition)\n"
            "        } else {\n"
            "            self.listMaskView.tintColor = maskColor\n"
            "        }\n",
            "groups pane tints",
        )
    else:
        text = _replace_once(
            text,
            "        self.listBackgroundView.tintColor = presentationData.theme.list.itemBlocksBackgroundColor\n"
            "        self.listMaskView.tintColor = presentationData.theme.list.blocksBackgroundColor\n",
            "        // AorusGram: clear, because the blur block laid behind it under Interface 2.0 is the card\n"
            "        // now, and anything painted over that material flattens it. The mask keeps the page\n"
            "        // colour it always had unless it has been taken over as the shape of the page fill,\n"
            "        // where opaque white is what gives the template image an alpha to cut with --\n"
            "        // updateListBackground above has already decided which of the two it is.\n"
            "        self.listBackgroundView.tintColor = AorusGlassPane.isEnabled ? UIColor.clear : presentationData.theme.list.itemBlocksBackgroundColor\n"
            "        self.listMaskView.tintColor = self.aorusPageFillView != nil ? UIColor.white : self.aorusResolvedPageColor\n",
            "groups pane tints",
        )
    groups_frame_13_5 = (
        "        transition.updateFrame(view: self.listBackgroundView, frame: listBackgroundFrame)\n"
        "        transition.updateFrame(view: self.listMaskView, frame: listMaskFrame)\n"
        "        transition.updateFrame(view: self.islandView, frame: listBackgroundFrame)\n"
        "    }\n"
    )
    groups_frame_old = (
        "        transition.updateFrame(view: self.listBackgroundView, frame: listBackgroundFrame)\n"
        "        transition.updateFrame(view: self.listMaskView, frame: listMaskFrame)\n"
        "    }\n"
    )
    groups_frame = groups_frame_13_5 if groups_frame_13_5 in text else groups_frame_old
    groups_uses_mirrors = "self.listBackgroundMirror" in text
    groups_bg_host = "self.listBackgroundMirror" if groups_uses_mirrors else "self.view"
    groups_mask_host = "self.listMaskMirror" if groups_uses_mirrors else "self.view"
    groups_size_expr = "self.listView.bounds.size" if groups_uses_mirrors else "self.listNode.visibleSize"
    groups_params_update = (
        "            self.currentParams = (currentParams.size, currentParams.topInset, currentParams.sideInset, currentParams.bottomInset, currentParams.isScrollingLockedAtTop, updated)\n"
        if groups_uses_mirrors
        else "            self.currentParams = (currentParams.size, currentParams.isScrollingLockedAtTop, updated)\n"
    )
    text = _replace_once(
        text,
        groups_frame,
        groups_frame[:-6]
        + "        self.aorusUpdateGlass(backgroundFrame: listBackgroundFrame, transition: transition)\n"
        "    }\n"
        "    \n"
        "    // AorusGram: the blur this pane's block is made of, and the page that shows through the\n"
        "    // frame around it. Called from the same place the two rectangles are laid out, so it\n"
        "    // tracks them through every scroll without a second pass.\n"
        "    private func aorusUpdateGlass(backgroundFrame: CGRect, transition: ContainedViewLayoutTransition) {\n"
        "        self.aorusLastBackgroundFrame = backgroundFrame\n"
        "        guard AorusGlassPane.isEnabled else {\n"
        "            self.aorusReleaseMask()\n"
        "            if let glassView = self.aorusGlassBackgroundView {\n"
        "                self.aorusGlassBackgroundView = nil\n"
        "                glassView.removeFromSuperview()\n"
        "            }\n"
        "            return\n"
        "        }\n"
        "        \n"
        "        let glassView: AorusBlurBlockView\n"
        "        if let current = self.aorusGlassBackgroundView {\n"
        "            glassView = current\n"
        "        } else {\n"
        "            glassView = AorusBlurBlockView()\n"
        "            glassView.frame = backgroundFrame\n"
        "            self.aorusGlassBackgroundView = glassView\n"
        f"            {groups_bg_host}.insertSubview(glassView, at: 0)\n"
        "        }\n"
        "        transition.updateFrame(view: glassView, frame: backgroundFrame)\n"
        "        glassView.update(\n"
        "            size: backgroundFrame.size,\n"
        "            cornerRadius: 26.0,\n"
        "            // The page this block sits on, not the app's theme. This pane's own peer, as\n"
        "            // the rows ask it, so the block and the names on it can never disagree about\n"
        "            // which side of readable the page is -- and a profile opened from this list\n"
        "            // cannot repaint it behind its back.\n"
        "            page: AorusBlurBlockView.Page(color: self.aorusResolvedPageColor, isDark: self.aorusPageIsDark),\n"
        "            transition: .immediate\n"
        "        )\n"
        "        \n"
        "        // No picture means a peer with no photo, and there the page is one flat colour that\n"
        "        // the mask is already painting. Nothing to take over.\n"
        "        guard let pageImage = AorusGlassProfileTint.pageBackgroundImage(for: self.aorusPeerId) else {\n"
        "            self.aorusReleaseMask()\n"
        "            return\n"
        "        }\n"
        "        let fillView: UIView\n"
        "        let imageView: UIImageView\n"
        "        if let currentFill = self.aorusPageFillView, let currentImage = self.aorusPageImageView {\n"
        "            fillView = currentFill\n"
        "            imageView = currentImage\n"
        "        } else {\n"
        "            fillView = UIView()\n"
        "            fillView.isUserInteractionEnabled = false\n"
        "            imageView = AorusProfilePageImageView(peerId: self.aorusPeerId)\n"
        "            imageView.contentMode = .scaleToFill\n"
        "            imageView.layer.magnificationFilter = .linear\n"
        "            imageView.isUserInteractionEnabled = false\n"
        "            fillView.addSubview(imageView)\n"
        "            self.aorusPageFillView = fillView\n"
        "            self.aorusPageImageView = imageView\n"
        "            // The mask leaves the hierarchy to become one: a view cannot both be a subview\n"
        "            // and shape another. Its frame goes on being set by the caller above, and it\n"
        "            // still lands in the right place, because the view it now cuts covers the\n"
        "            // pane's own bounds -- the same space that frame was always measured in.\n"
        "            self.listMaskView.removeFromSuperview()\n"
        "            self.listMaskView.tintColor = .white\n"
        "            fillView.mask = self.listMaskView\n"
        f"            {groups_mask_host}.addSubview(fillView)\n"
        "        }\n"
        f"        fillView.frame = CGRect(origin: CGPoint(), size: {groups_size_expr})\n"
        "        if imageView.image !== pageImage {\n"
        "            imageView.image = pageImage\n"
        "        }\n"
        "        // The picture goes exactly where the screen's own backdrop is, converted into this\n"
        "        // pane's coordinates, so the page inside this pane and the page around it are one\n"
        "        // stretch of one image rather than two of different heights. With no backdrop found --\n"
        "        // which would mean the screen has not laid one out -- the pane's own bounds are the\n"
        "        // honest fallback rather than nothing at all.\n"
        f"        var imageFrame = CGRect(origin: CGPoint(), size: {groups_size_expr})\n"
        "        if let backdropView = self.aorusPageBackdrop() {\n"
        "            imageFrame = fillView.convert(backdropView.bounds, from: backdropView)\n"
        "        }\n"
        "        imageView.frame = imageFrame\n"
        "    }\n"
        "    \n"
        "    // AorusGram: the screen's backdrop, looked up once and kept until it goes away. Walking\n"
        "    // up from here rather than being handed down: the pane is built by the pane container,\n"
        "    // which knows nothing about the page, and every view between the two is Telegram's.\n"
        "    private func aorusPageBackdrop() -> UIView? {\n"
        "        if let existing = self.aorusPageBackdropView, existing.superview != nil {\n"
        "            return existing\n"
        "        }\n"
        "        var ancestor: UIView? = self.view.superview\n"
        "        while let current = ancestor {\n"
        "            for subview in current.subviews {\n"
        "                if subview.tag == AorusGlassProfileTint.backdropTag {\n"
        "                    self.aorusPageBackdropView = subview\n"
        "                    return subview\n"
        "                }\n"
        "            }\n"
        "            ancestor = current.superview\n"
        "        }\n"
        "        return nil\n"
        "    }\n"
        "    \n"
        "    // AorusGram: put the page back where the screen has it, without a layout pass.\n"
        "    //\n"
        "    // The picture is laid over the screen's backdrop rectangle converted into this\n"
        "    // pane's coordinates, and that conversion stops being true the moment the pane\n"
        "    // moves. Dragging between two tabs moves it on every frame of the drag and changes\n"
        "    // none of the parameters PeerInfoPaneWrapper.update memoises, so the pane is never\n"
        "    // laid out again and the picture slides along with it -- the frame around the block\n"
        "    // then shows the page's colour from a couple of hundred points further along, which\n"
        "    // is the grey gutter that was photographed mid-swipe. Called from the wrapper ahead\n"
        "    // of its memo; one convert and one frame, so it costs nothing to call per frame.\n"
        "    func aorusUpdatePageBackdropPosition() {\n"
        "        guard let fillView = self.aorusPageFillView, let imageView = self.aorusPageImageView, let backdropView = self.aorusPageBackdrop() else {\n"
        "            return\n"
        "        }\n"
        "        let imageFrame = fillView.convert(backdropView.bounds, from: backdropView)\n"
        "        if imageView.frame != imageFrame {\n"
        "            imageView.frame = imageFrame\n"
        "        }\n"
        "    }\n"
        "    \n"
        "    // AorusGram: the page changed under a pane nobody is laying out -- an avatar was swiped.\n"
        "    // Both halves have to follow it: the picture, and the ink the rows are drawn in, which is\n"
        "    // derived from the page and so is not the same ink for a pale photo as for a dark one.\n"
        "    // The rows are rebuilt rather than repainted, because this pane has no promise to push a\n"
        "    // theme down; the entry carries the page it was built for, so the merge sees the change.\n"
        "    private func aorusPageDidChange() {\n"
        "        guard AorusGlassPane.isEnabled else {\n"
        "            return\n"
        "        }\n"
        "        if let presentationData = self.aorusPresentationData, let currentParams = self.currentParams {\n"
        "            let aorusTheme = presentationData.theme.aorusGlassTheme(dark: self.aorusPageIsDark)\n"
        "            let updated = presentationData.withUpdated(theme: aorusTheme)\n"
        "            self.aorusPageFallbackColor = aorusTheme.list.blocksBackgroundColor\n"
        + groups_params_update
        + "            if let state = self.state {\n"
        "                self.updatePeers(state: state, presentationData: updated)\n"
        "            }\n"
        "        }\n"
        "        if let backgroundFrame = self.aorusLastBackgroundFrame {\n"
        "            self.aorusUpdateGlass(backgroundFrame: backgroundFrame, transition: .immediate)\n"
        "        }\n"
        "        if self.aorusPageFillView == nil {\n"
        "            self.listMaskView.tintColor = self.aorusResolvedPageColor\n"
        "        }\n"
        "    }\n"
        "    \n"
        "    // AorusGram: hand the mask back its place above the list, and its own paint with it.\n"
        "    private func aorusReleaseMask() {\n"
        "        guard let fillView = self.aorusPageFillView else {\n"
        "            return\n"
        "        }\n"
        "        self.aorusPageFillView = nil\n"
        "        self.aorusPageImageView = nil\n"
        "        fillView.mask = nil\n"
        "        fillView.removeFromSuperview()\n"
        "        self.listMaskView.tintColor = self.aorusResolvedPageColor\n"
        f"        {groups_mask_host}.addSubview(self.listMaskView)\n"
        "    }\n",
        "groups pane glass",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: groups pane shows the page")


def _patch_recommended_pane_glass(tg: Path) -> None:
    """The same black rows, one tab over: "Similar channels" and "Similar bots".

    Found by looking for the rest of the fault `_patch_groups_pane_glass` fixes rather than waiting
    for it to be reported -- an `ItemListPeerItem` at `style: .plain` inside a profile pane, which
    paints `plainBackgroundColor` behind every row and so paints black over the page.

    It needs much less than the groups tab does, because upstream gives it no card: the rows run
    edge to edge over the pane's own background, and that background is already the page, because
    the pane container above it goes transparent under Interface 2.0. So there is no glass to lay
    and no rounded hole to keep an avatar out of -- only the fill to take down to the marker, the
    glass row metrics to match the rest of the profile, and the ink. Taken down by the block style
    rather than by `displayBackground: false`, which the item node overwrites from
    `displayDecorations` a few hundred lines later and so ignores.

    The ink is free here. This entry already carries the theme it was built with and compares it by
    identity, which is exactly the test a derived theme answers: deriving for the other ink returns
    a different object, so routing the derived theme in at the top of `update` is enough for the
    list's merge to see a swipe to a paler photo as a change and rebuild the rows in readable
    colours. The pane's own promise carries it the rest of the way, which is also how a swipe is
    answered while nobody is laying this pane out -- the notification re-pushes it.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoPanes/Sources/Panes/PeerInfoRecommendedPeersPane.swift"
    if not path.is_file():
        path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/Panes/PeerInfoRecommendedPeersPane.swift"
    text = _read(path, "PeerInfoRecommendedPeersPane.swift")
    if "aorusPageDidChange" in text:
        print("InterfaceV2: recommended peers pane already shows the page")
        return
    text = _replace_once(
        text,
        "import ComponentFlow\nimport TelegramCore\n",
        "import ComponentFlow\nimport AorusGramUI\nimport TelegramCore\n",
        "recommended pane import",
    )
    text = _replace_once(
        text,
        "            return ItemListPeerItem(presentationData: ItemListPresentationData(presentationData), dateTimeFormat:",
        "            // AorusGram: no fill of its own, and the glass style's own metrics. A plain row\n"
        "            // paints plainBackgroundColor -- black under the dark theme -- and a run of them\n"
        "            // is a black band over the page the profile is painted with. The block style takes\n"
        "            // that fill down to the marker instead, which is a 255th of an alpha of black and\n"
        "            // shows the page; style decides the fill and the separator here and nothing else,\n"
        "            // and the derived theme gives both separators the same hairline. Its tap highlight\n"
        "            // comes from that theme too, so nothing is lost but the sheet of paint.\n"
        "            //\n"
        "            // Not displayBackground: false, which is the obvious way to ask for this and does\n"
        "            // nothing: the item node sets backgroundNode.isHidden from it and then assigns it\n"
        "            // again from displayDecorations, which defaults to true, in the same apply block.\n"
        "            return ItemListPeerItem(presentationData: ItemListPresentationData(presentationData), systemStyle: AorusGlassPane.isEnabled ? .glass : .legacy, dateTimeFormat:",
        "recommended pane item style",
    )
    text = _replace_once(
        text,
        "            }, hasTopStripe: false, noInsets: true, noCorners: true, style: .plain, disableInteractiveTransitionIfNecessary: true)\n",
        "            }, hasTopStripe: false, noInsets: true, noCorners: true, style: AorusGlassPane.isEnabled ? .blocks : .plain, disableInteractiveTransitionIfNecessary: true)\n",
        "recommended pane item background",
    )
    # Telegram 13.2 keeps no theme of its own in this pane; ours goes after the promise either way.
    recommended_head = "    private var theme: PresentationTheme?\n" if "    private var theme: PresentationTheme?\n    private let presentationDataPromise = Promise<PresentationData>()\n" in text else ""
    text = _replace_once(
        text,
        recommended_head +
        "    private let presentationDataPromise = Promise<PresentationData>()\n",
        recommended_head +
        "    private let presentationDataPromise = Promise<PresentationData>()\n"
        "    // AorusGram: the theme as it arrived, before the page was taken into account. Kept\n"
        "    // because the derivation depends on the page: the ink is whatever reads over it, and a\n"
        "    // peer's photos are not all light or all dark, so a swipe has to re-derive from this\n"
        "    // rather than from a theme whose labels were already white for the photo before it.\n"
        "    private var aorusPresentationData: PresentationData?\n"
        "    private var aorusPageObserver: NSObjectProtocol?\n"
        "    // The peer whose page this pane sits on. Upstream keeps no reference to it -- the pane\n"
        "    // asks the context for its recommendations and never needs the id again -- but the ink\n"
        "    // does need it: it is a property of this peer's page and not of whichever profile the\n"
        "    // app laid out last.\n"
        "    private let aorusPeerId: Int64\n"
        "    \n"
        "    // Which way this pane's rows have to read, asked of this pane's own peer rather than of\n"
        "    // the slot the whole app shares. The slot belongs to whichever profile laid out last,\n"
        "    // and a pane woken by the page notification while another profile is on top of it would\n"
        "    // otherwise rebuild its rows in that profile's ink and keep them.\n"
        "    private var aorusPageIsDark: Bool {\n"
        "        if let color = AorusGlassProfileTint.pageBackgroundColor(for: self.aorusPeerId) {\n"
        "            return !AorusGlassPane.isLight(color)\n"
        "        }\n"
        "        // No colour of its own: a peer without a photo stands on the theme's page, which\n"
        "        // is what its profile publishes for it -- not the last profile's, which is what\n"
        "        // the shared slot holds while a member opened from this list is on top.\n"
        "        if let theme = self.aorusPresentationData?.theme {\n"
        "            return !AorusGlassPane.isLight(theme.list.blocksBackgroundColor)\n"
        "        }\n"
        "        return AorusGlassPane.profilePageIsDark\n"
        "    }\n",
        "recommended pane properties",
    )
    text = _replace_once(
        text,
        "        self.context = context\n"
        "        self.chatControllerInteraction = chatControllerInteraction\n"
        "        self.openPeerContextAction = openPeerContextAction\n",
        "        self.context = context\n"
        "        self.chatControllerInteraction = chatControllerInteraction\n"
        "        self.openPeerContextAction = openPeerContextAction\n"
        "        self.aorusPeerId = peerId.id._internalGetInt64Value()\n",
        "recommended pane peer id",
    )
    text = _replace_once(
        text,
        "        self.listNode.visibleBottomContentOffsetChanged = { [weak self] offset in\n"
        "            if let self {\n"
        "                self.layoutUnlockPanel(transition: .animated(duration: 0.4, curve: .spring))\n"
        "            }\n"
        "        }\n",
        "        // AorusGram: paging through a peer's avatars changes the page under the profile, and\n"
        "        // nothing tells a pane about it -- PeerInfoPaneWrapper.update memoises its parameters\n"
        "        // and a swipe between two photos changes none of them.\n"
        "        self.aorusPageObserver = NotificationCenter.default.addObserver(forName: AorusGlassProfileTint.pageDidChangeNotification, object: nil, queue: .main) { [weak self] _ in\n"
        "            self?.aorusPageDidChange()\n"
        "        }\n"
        "        \n"
        "        self.listNode.visibleBottomContentOffsetChanged = { [weak self] offset in\n"
        "            if let self {\n"
        "                self.layoutUnlockPanel(transition: .animated(duration: 0.4, curve: .spring))\n"
        "            }\n"
        "        }\n",
        "recommended pane page observer",
    )
    text = _replace_once(
        text,
        "    deinit {\n"
        "        self.disposable?.dispose()\n"
        "    }\n",
        "    deinit {\n"
        "        self.disposable?.dispose()\n"
        "        if let aorusPageObserver = self.aorusPageObserver {\n"
        "            NotificationCenter.default.removeObserver(aorusPageObserver)\n"
        "        }\n"
        "    }\n",
        "recommended pane observer teardown",
    )
    rec_params_13_5 = (
        "        let isFirstLayout = self.currentParams == nil\n"
        "        let previousVisibleHeight = self.currentParams?.visibleHeight\n"
        "        self.currentParams = (size, topInset, sideInset, bottomInset, visibleHeight, isScrollingLockedAtTop, presentationData)\n"
    )
    rec_params_old = (
        "        let isFirstLayout = self.currentParams == nil\n"
        "        self.currentParams = (size, sideInset, bottomInset, isScrollingLockedAtTop, presentationData)\n"
    )
    is_13_5_rec = rec_params_13_5 in text
    if is_13_5_rec:
        text = _replace_once(
            text,
            rec_params_13_5,
            "        let isFirstLayout = self.currentParams == nil\n"
            "        let previousVisibleHeight = self.currentParams?.visibleHeight\n"
            "        // AorusGram: the rows, the footer and the button are all built from whatever theme\n"
            "        // goes in here, so the derived one goes in -- that is what gives them the white\n"
            "        // labels and hairline separators of every section on the page above them.\n"
            "        self.aorusPresentationData = presentationData\n"
            "        var presentationData = presentationData\n"
            "        if AorusGlassPane.isEnabled {\n"
            "            presentationData = presentationData.withUpdated(theme: presentationData.theme.aorusGlassTheme(dark: self.aorusPageIsDark))\n"
            "        }\n"
            "        self.currentParams = (size, topInset, sideInset, bottomInset, visibleHeight, isScrollingLockedAtTop, presentationData)\n",
            "recommended pane theme",
        )
    else:
        text = _replace_once(
            text,
            rec_params_old,
            "        let isFirstLayout = self.currentParams == nil\n"
            "        // AorusGram: the rows, the footer and the button are all built from whatever theme\n"
            "        // goes in here, so the derived one goes in -- that is what gives them the white\n"
            "        // labels and hairline separators of every section on the page above them.\n"
            "        self.aorusPresentationData = presentationData\n"
            "        var presentationData = presentationData\n"
            "        if AorusGlassPane.isEnabled {\n"
            "            presentationData = presentationData.withUpdated(theme: presentationData.theme.aorusGlassTheme(dark: self.aorusPageIsDark))\n"
            "        }\n"
            "        self.currentParams = (size, sideInset, bottomInset, isScrollingLockedAtTop, presentationData)\n",
            "recommended pane theme",
        )
    rec_params_assign = (
        "            self.currentParams = (currentParams.size, currentParams.topInset, currentParams.sideInset, currentParams.bottomInset, currentParams.visibleHeight, currentParams.isScrollingLockedAtTop, updated)\n"
        if is_13_5_rec
        else "            self.currentParams = (currentParams.size, currentParams.sideInset, currentParams.bottomInset, currentParams.isScrollingLockedAtTop, updated)\n"
    )
    text = _replace_once(
        text,
        "    @objc private func unlockPressed() {\n",
        "    // AorusGram: the page changed under a pane nobody is laying out -- an avatar was swiped.\n"
        "    // Re-derived and pushed back through the pane's own promise, which is what builds the\n"
        "    // rows: the entry holds the theme it was built with and compares it by identity, so a\n"
        "    // theme derived for the other ink is a difference the list's merge can see.\n"
        "    private func aorusPageDidChange() {\n"
        "        guard AorusGlassPane.isEnabled, let presentationData = self.aorusPresentationData else {\n"
        "            return\n"
        "        }\n"
        "        let updated = presentationData.withUpdated(theme: presentationData.theme.aorusGlassTheme(dark: self.aorusPageIsDark))\n"
        "        if let currentParams = self.currentParams {\n"
        + rec_params_assign
        + "        }\n"
        "        self.presentationDataPromise.set(.single(updated))\n"
        "    }\n"
        "    \n"
        "    @objc private func unlockPressed() {\n",
        "recommended pane page change",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: recommended peers pane shows the page")


def _patch_rating_shield(tg: Path) -> None:
    """One shield, and it is the white one.

    Stock chooses between two badges. A plain header gets the accent-blue one with the level
    written on it in the check foreground; an expanded photo gets a white shield with the digits
    knocked out of it, because the only thing behind it then is somebody's photograph. Interface
    2.0 leaves the header in the second situation permanently -- the page is the colour the photo
    ends on whether or not the photo itself is open -- so the blue one, sized and shaped for a
    theme-coloured header, is the wrong one on every profile.

    A clear foreground is not an invisible number. `PeerInfoRatingComponent` switches to `.copy`
    for any foreground below full alpha and cuts the digits out of the shield, which is what makes
    the white badge legible against a page it knows nothing about.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    text = _read(path, "PeerInfoHeaderNode.swift")
    if "aorusWhiteShield" in text:
        print("InterfaceV2: rating shield already white")
        return
    text = _replace_once(
        text,
        "        let ratingBackgroundColor: UIColor\n"
        "        let ratingBorderColor: UIColor\n"
        "        let ratingForegroundColor: UIColor\n",
        "        // AorusGram: var, because Interface 2.0 overrides all three after the chain below\n"
        "        // has picked whichever pair of them stock would have used.\n"
        "        var ratingBackgroundColor: UIColor\n"
        "        var ratingBorderColor: UIColor\n"
        "        var ratingForegroundColor: UIColor\n",
        "rating shield declarations",
    )
    text = _replace_once(
        text,
        "                ratingBackgroundColor = accentRatingBackgroundColor\n"
        "                ratingBorderColor = UIColor.clear\n"
        "                ratingForegroundColor = presentationData.theme.list.itemCheckColors.foregroundColor\n"
        "            }\n"
        "        }\n"
        "        \n"
        "        do {\n"
        "            self.currentCredibilityIcon = credibilityIcon\n",
        "                ratingBackgroundColor = accentRatingBackgroundColor\n"
        "                ratingBorderColor = UIColor.clear\n"
        "                ratingForegroundColor = presentationData.theme.list.itemCheckColors.foregroundColor\n"
        "            }\n"
        "        }\n"
        "        \n"
        "        // AorusGram: the knocked-out shield, on every profile and in every state, because\n"
        "        // every one of them puts it on the page the photo is the colour of. This is the same\n"
        "        // triple the expanded-photo branch above sets, taken out of that one condition --\n"
        "        // except for the shield itself, which is the page's ink rather than always white.\n"
        "        // A profile whose photo ends pale is drawn in near-black text, and a white badge\n"
        "        // beside near-black digits was the one thing on the page not reading as part of it.\n"
        "        let aorusWhiteShield = AorusGlassPane.isEnabled\n"
        "        if aorusWhiteShield {\n"
        "            ratingBackgroundColor = AorusGlassPane.profilePageInk\n"
        "            ratingBorderColor = .clear\n"
        "            ratingForegroundColor = .clear\n"
        "        }\n"
        "        \n"
        "        do {\n"
        "            self.currentCredibilityIcon = credibilityIcon\n",
        "rating shield override",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: made the rating shield white")


def _patch_overlay_palette(tg: Path) -> None:
    """Keep every label in a profile header white, whatever the peer happens to have.

    Stock picks the header's palette from what is behind it, and it only knows two answers: the
    theme's own accent and primary text when the header sits on the theme background, white when the
    photo is expanded or the peer has a profile colour or a gift status. Interface 2.0 gives it a
    third case it has no branch for -- a page painted with the avatar's own colour -- and a peer
    with neither a profile colour nor an expanded photo lands on the first answer: near-black text
    on that page.

    The saved-music capsule is where it shows most, because it is laid out from `isOverlay`, which
    asks the same question: a peer with music gets the track in the theme's accent blue and the
    artist in the theme's grey, sitting on the avatar's colour, while a peer with nothing there
    keeps the white name above it. That is the reading of "labels take the theme colour where there
    is music, white where there is not".

    So the theme-coloured ends of all three pairs go white under Interface 2.0, and the two capsule
    fills that carried them go to the same white-on-glass the expanded state uses -- both ends, not
    just the text, or a white label lands on a white card in the light theme. Only the values change;
    which branch runs is left alone, because that is also what decides whether the navigation bar may
    take the title over, and a profile that scrolls has to keep doing that.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    text = _read(path, "PeerInfoHeaderNode.swift")
    if "aorusOverlayPalette" in text:
        print("InterfaceV2: header labels already on the overlay palette")
        return
    text = _replace_once(
        text,
        "        let isLandscape = containerInset > 16.0\n",
        "        // AorusGram: this header is over the avatar's colour, not over the theme's page.\n"
        "        let aorusOverlayPalette = AorusInterfaceV2Run.isEnabled\n"
        "            && !isSettings\n"
        "            && !isMediaOnly\n"
        "\n"
        "        // Ink taken from the page instead of fixed at white. The page is the colour sampled\n"
        "        // off the bottom of the photo and is no longer forced dark, so a light photo gives a\n"
        "        // light page -- and every label, capsule and icon over it has to follow, or it comes\n"
        "        // out white on white. Off Interface 2.0 these are the values the stock code had.\n"
        "        let aorusHeaderPage = peer.flatMap { AorusGlassProfileTint.pageBackgroundColor(for: $0.id.id._internalGetInt64Value()) } ?? presentationData.theme.list.blocksBackgroundColor\n"
        "        let aorusHeaderPageIsDark = !AorusGlassPane.isLight(aorusHeaderPage)\n"
        "        let aorusOverlayInk: UIColor = aorusOverlayPalette ? AorusGlassPane.ink(over: aorusHeaderPage) : UIColor.white\n"
        "        let aorusOverlaySecondaryInk: UIColor = aorusOverlayPalette ? aorusOverlayInk.withAlphaComponent(0.7) : UIColor(white: 1.0, alpha: 0.7)\n"
        "        let aorusOverlayScrim: UIColor = aorusOverlayPalette ? UIColor(white: aorusHeaderPageIsDark ? 1.0 : 0.0, alpha: aorusHeaderPageIsDark ? 0.12 : 0.1) : UIColor(white: 1.0, alpha: 0.1)\n"
        "\n"
        "        let isLandscape = containerInset > 16.0\n",
        "overlay palette flag",
    )
    text = _replace_once(
        text,
        "        let regularNavigationContentsAccentColor: UIColor = peer?.effectiveProfileColor != nil ? .white : presentationData.theme.list.itemAccentColor\n"
        "        let collapsedHeaderNavigationContentsAccentColor = presentationData.theme.list.itemAccentColor\n"
        "        let expandedAvatarNavigationContentsAccentColor: UIColor = .white\n",
        "        let regularNavigationContentsAccentColor: UIColor = (aorusOverlayPalette || peer?.effectiveProfileColor != nil) ? aorusOverlayInk : presentationData.theme.list.itemAccentColor\n"
        "        let collapsedHeaderNavigationContentsAccentColor: UIColor = aorusOverlayPalette ? aorusOverlayInk : presentationData.theme.list.itemAccentColor\n"
        "        // The expanded palette is the one that runs for every peer with a photo now, since\n"
        "        // Interface 2.0 keeps the photo expanded, so it is the one the ink matters most for.\n"
        "        let expandedAvatarNavigationContentsAccentColor: UIColor = aorusOverlayInk\n",
        "overlay palette accent",
    )
    text = _replace_once(
        text,
        "        let regularNavigationContentsPrimaryColor: UIColor = peer?.effectiveProfileColor != nil ? .white : presentationData.theme.list.itemPrimaryTextColor\n"
        "        let collapsedHeaderNavigationContentsPrimaryColor = presentationData.theme.list.itemPrimaryTextColor\n"
        "        let expandedAvatarNavigationContentsPrimaryColor: UIColor = .white\n",
        "        let regularNavigationContentsPrimaryColor: UIColor = (aorusOverlayPalette || peer?.effectiveProfileColor != nil) ? aorusOverlayInk : presentationData.theme.list.itemPrimaryTextColor\n"
        "        let collapsedHeaderNavigationContentsPrimaryColor: UIColor = aorusOverlayPalette ? aorusOverlayInk : presentationData.theme.list.itemPrimaryTextColor\n"
        "        let expandedAvatarNavigationContentsPrimaryColor: UIColor = aorusOverlayInk\n",
        "overlay palette primary",
    )
    text = _replace_once(
        text,
        "        let collapsedHeaderContentButtonBackgroundColor = presentationData.theme.list.itemBlocksBackgroundColor\n"
        "        let expandedAvatarContentButtonBackgroundColor: UIColor = UIColor(white: 1.0, alpha: 0.1)\n",
        "        // Same fill the expanded state uses: a card the theme picked would be opaque, and in\n"
        "        // the light theme it would be white under white text.\n"
        "        let collapsedHeaderContentButtonBackgroundColor: UIColor = aorusOverlayPalette ? aorusOverlayScrim : presentationData.theme.list.itemBlocksBackgroundColor\n"
        "        let expandedAvatarContentButtonBackgroundColor: UIColor = aorusOverlayScrim\n",
        "overlay palette collapsed capsule",
    )
    text = _replace_once(
        text,
        "        let regularContentButtonForegroundColor: UIColor = peer?.effectiveProfileColor != nil ? UIColor.white : presentationData.theme.list.itemAccentColor\n"
        "        let collapsedHeaderContentButtonForegroundColor = presentationData.theme.list.itemAccentColor\n"
        "        let expandedAvatarContentButtonForegroundColor: UIColor = .white\n",
        "        let regularContentButtonForegroundColor: UIColor = (aorusOverlayPalette || peer?.effectiveProfileColor != nil) ? aorusOverlayInk : presentationData.theme.list.itemAccentColor\n"
        "        let collapsedHeaderContentButtonForegroundColor: UIColor = aorusOverlayPalette ? aorusOverlayInk : presentationData.theme.list.itemAccentColor\n"
        "        let expandedAvatarContentButtonForegroundColor: UIColor = aorusOverlayInk\n",
        "overlay palette capsule label",
    )
    text = _replace_once(
        text,
        "            regularNavigationContentsSecondaryColor = presentationData.theme.list.itemSecondaryTextColor\n"
        "            regularContentButtonBackgroundColor = presentationData.theme.list.itemBlocksBackgroundColor\n",
        "            regularNavigationContentsSecondaryColor = aorusOverlayPalette ? aorusOverlaySecondaryInk : presentationData.theme.list.itemSecondaryTextColor\n"
        "            regularContentButtonBackgroundColor = aorusOverlayPalette ? aorusOverlayScrim : presentationData.theme.list.itemBlocksBackgroundColor\n",
        "overlay palette secondary",
    )
    text = _replace_once(
        text,
        "        let collapsedHeaderNavigationContentsSecondaryColor = presentationData.theme.list.itemSecondaryTextColor\n"
        "        let expandedAvatarNavigationContentsSecondaryColor: UIColor = .white\n",
        "        let collapsedHeaderNavigationContentsSecondaryColor: UIColor = aorusOverlayPalette ? aorusOverlaySecondaryInk : presentationData.theme.list.itemSecondaryTextColor\n"
        "        let expandedAvatarNavigationContentsSecondaryColor: UIColor = aorusOverlayInk\n",
        "overlay palette collapsed secondary",
    )
    # Anchored on the line after it: Telegram 13.1 put the same declaration in the wallet
    # balance above the music row, and the first match is that one -- which left the balance
    # white on a pale page and the music capsule without the page's ink.
    text = _replace_once(
        text,
        "            let isOverlay = self.isAvatarExpanded || hasBackground\n"
        "            let stripSecondaryColor = hasCoverColor ?",
        "            // AorusGram: the capsule is over the avatar's colour whether or not the photo is\n"
        "            // expanded, so the track and the artist take the page's ink either way.\n"
        "            let isOverlay = self.isAvatarExpanded || hasBackground || aorusOverlayPalette\n"
        "            let stripSecondaryColor = hasCoverColor ?",
        "overlay palette music capsule",
    )
    text = _replace_once(
        text,
        "            if subtitleArrowNode.image == nil || themeUpdated {\n"
        "                subtitleArrowNode.image = generateTintedImage(image: UIImage(bundleImageName: \"Item List/DisclosureArrow\"), color: presentationData.theme.list.itemSecondaryTextColor)\n"
        "            }\n",
        "            // AorusGram: the ink, and when it is time to redraw the arrow with it.\n"
        "            //\n"
        "            // Stock regenerates the arrow on a theme change alone. Under Interface 2.0 the\n"
        "            // colour comes from the PAGE, and the page changes without the theme changing:\n"
        "            // it is sampled off the avatar after the first layout has already run, and it\n"
        "            // changes again every time the reader pages to another photo. So the arrow kept\n"
        "            // whatever ink the very first pass produced -- white, before anything had been\n"
        "            // sampled -- and stayed white over a light page, while the text beside it\n"
        "            // corrected itself. The text is tinted on every pass; the arrow is a baked\n"
        "            // image, and nothing was asking for a new one.\n"
        "            let aorusArrowInk: UIColor = aorusOverlayPalette ? aorusOverlayInk : presentationData.theme.list.itemSecondaryTextColor\n"
        "            if subtitleArrowNode.image == nil || themeUpdated || self.aorusSubtitleArrowInk != aorusArrowInk {\n"
        "                subtitleArrowNode.image = generateTintedImage(image: UIImage(bundleImageName: \"Item List/DisclosureArrow\"), color: aorusArrowInk)\n"
        "                self.aorusSubtitleArrowInk = aorusArrowInk\n"
        "            }\n",
        "overlay palette subtitle arrow",
    )
    text = _replace_once(
        text,
        "            self.subtitleNode.updateTintColor(color: presentationData.theme.list.itemSecondaryTextColor, transition: navigationTransition)\n",
        "            self.subtitleNode.updateTintColor(color: aorusOverlayPalette ? aorusOverlayInk : presentationData.theme.list.itemSecondaryTextColor, transition: navigationTransition)\n",
        "overlay palette subtitle tint",
    )
    # The fade under the navigation bar is drawn from the plain page: white in the light theme,
    # over a profile whose page is the photo's colour. It read as a white haze across the top of
    # every profile, and over a profile without a photo page as white over the grouped grey. It
    # is drawn from this profile's page instead, as the dark theme's black already matched it.
    text = _replace_once(
        text,
        "        self.headerEdgeEffectView.update(content: presentationData.theme.list.plainBackgroundColor, blur: true, rect: edgeEffectFrame, edge: .top, edgeSize: edgeEffectHeight, transition: ComponentTransition(transition))\n",
        "        let aorusHasPhotoTopFade = aorusOverlayPalette && peer.flatMap { AorusGlassProfileTint.pageBackgroundImage(for: $0.id.id._internalGetInt64Value()) } != nil\n"
        "        self.headerEdgeEffectView.update(content: aorusOverlayPalette ? aorusHeaderPage : presentationData.theme.list.plainBackgroundColor, blur: true, alpha: aorusHasPhotoTopFade ? 0.0 : 0.75, rect: edgeEffectFrame, edge: .top, edgeSize: edgeEffectHeight, transition: ComponentTransition(transition))\n"
        "        self.aorusUpdateTopEdgeFade(peer: peer, size: edgeEffectFrame.size, edgeSize: edgeEffectHeight, enabled: aorusHasPhotoTopFade, transition: transition)\n",
        "overlay palette top fade",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: header labels stay white on the avatar's page")


_SECTION_GLASS_SWIFT = '''    // MARK: - AorusGram Interface 2.0

    /// Whether this section is drawn as a blur block instead of a coloured card.
    ///
    /// Only on a profile's page: a section drawn in a theme derived for that page is the one whose
    /// card colour is the marker, the same signal `ItemListControllerNode` answers for the older
    /// screens. Everywhere else -- gifts, stars, business and the other screens built out of
    /// components -- the card is Telegram's own opaque one. A plain-style section is the page
    /// itself rather than a card standing on it, so it keeps its colour either way.
    private func aorusUsesGlass(_ configuration: Configuration) -> Bool {
        guard AorusGlassPane.isEnabled, AorusGlassPane.isBlockMarker(configuration.theme.list.itemBlocksBackgroundColor) else {
            return false
        }
        if case .plain = configuration.style {
            return false
        }
        return true
    }

    /// The fill the card carries, given that a pane behind it is doing the work.
    ///
    /// Clear, except while a row is held down: there this colour *is* the touch feedback, and it has
    /// to sit on the glass rather than instead of it.
    private func aorusCardColor(_ configuration: Configuration, isHighlighted: Bool, _ color: UIColor) -> UIColor {
        if self.aorusUsesGlass(configuration), !isHighlighted {
            return .clear
        }
        return color
    }

    private func aorusUpdateGlass(configuration: Configuration, size: CGSize, corners: DynamicCornerRadiusView.Corners, isVisible: Bool, transition: ComponentTransition) {
        guard self.aorusUsesGlass(configuration), isVisible, size.width > 1.0, size.height > 1.0 else {
            if let glassView = self.aorusGlassView {
                self.aorusGlassView = nil
                glassView.removeFromSuperview()
            }
            return
        }
        let glassView: AorusBlurBlockView
        if let current = self.aorusGlassView {
            glassView = current
        } else {
            // Inside the card's own view, so the block inherits the frame this section already
            // keeps up to date and there is no second copy of that geometry to hold in step. The
            // card is a shape layer and does not clip, so the block cuts its own corners below.
            glassView = AorusBlurBlockView()
            self.aorusGlassView = glassView
            self.externalContentBackgroundView.insertSubview(glassView, at: 0)
        }
        glassView.frame = CGRect(origin: CGPoint(), size: size)
        glassView.update(
            size: size,
            cornerRadii: GlassBackgroundView.CornerRadii(
                topLeft: corners.minXMinY,
                topRight: corners.maxXMinY,
                bottomLeft: corners.minXMaxY,
                bottomRight: corners.maxXMaxY
            ),
            page: AorusBlurBlockView.Page(color: configuration.theme.list.blocksBackgroundColor, isDark: configuration.theme.overallDarkAppearance),
            transition: transition
        )
    }

'''


def _patch_component_section_glass(tg: Path) -> None:
    """Put the same blur block behind a profile's sections built out of components.

    `ItemListControllerNode` covers the screens made of `ItemListItem`s, which is most of the app but
    not the newer half of Settings: gifts, stars, business, the affiliate and verification screens and
    some fifty others lay their sections out with `ListSectionComponent` instead, which draws its own
    card and never goes through an ItemList at all. Those were the blocks still coming out flat.

    One file covers all of them, because the card is drawn in exactly one place: a shape layer filled
    with `itemBlocksBackgroundColor`. On a profile's page -- a theme derived for it, whose card colour
    is the marker -- the fill goes clear and an `AorusBlurBlockView` goes inside that same view, cut
    with the same corners, including the asymmetric ones a `.range` section asks for, where only the
    rows below a given item are meant to be carded. Everywhere else the card is left as Telegram
    draws it.
    """
    path = tg / "submodules/TelegramUI/Components/ListSectionComponent/Sources/ListSectionComponent.swift"
    text = _read(path, "ListSectionComponent.swift")
    if "aorusUsesGlass" in text:
        print("InterfaceV2: component sections already on glass")
        return
    text = _replace_once(
        text,
        "import DynamicCornerRadiusView\n",
        "import DynamicCornerRadiusView\n" + _GLASS_IMPORT,
        "section glass import",
    )
    text = _replace_once(
        text,
        "    public let externalContentBackgroundView: DynamicCornerRadiusView\n",
        "    public let externalContentBackgroundView: DynamicCornerRadiusView\n"
        "    // AorusGram: built on the first pass that draws a profile's block, so every other\n"
        "    // section never allocates an effect view it will not show.\n"
        "    private var aorusGlassView: AorusBlurBlockView?\n",
        "section glass property",
    )
    text = _replace_once(
        text,
        "            self.externalContentBackgroundView.updateColor(color: backgroundColor, transition: transition)\n"
        "        } else {\n",
        "            self.externalContentBackgroundView.updateColor(color: self.aorusCardColor(configuration, isHighlighted: itemId != nil, backgroundColor), transition: transition)\n"
        "        } else {\n",
        "section glass highlight colour",
    )
    text = _replace_once(
        text,
        "        self.externalContentBackgroundView.updateColor(color: backgroundColor, transition: transition)\n"
        "        \n"
        "        let cornerRadius: CGFloat\n",
        "        self.externalContentBackgroundView.updateColor(color: self.aorusCardColor(configuration, isHighlighted: self.highlightedItemId != nil && configuration.extendsItemHighlightToSection, backgroundColor), transition: transition)\n"
        "        \n"
        "        let cornerRadius: CGFloat\n",
        "section glass card colour",
    )
    text = _replace_once(
        text,
        "        var contentCornerRadius: CGFloat = cornerRadius\n",
        "        var contentCornerRadius: CGFloat = cornerRadius\n"
        "        // AorusGram: the corners the card is cut with, so the pane behind it is cut to match.\n"
        "        var aorusCorners = DynamicCornerRadiusView.Corners(minXMinY: cornerRadius, maxXMinY: cornerRadius, minXMaxY: cornerRadius, maxXMaxY: cornerRadius)\n",
        "section glass corners",
    )
    text = _replace_once(
        text,
        "            self.externalContentBackgroundView.update(size: backgroundFrame.size, corners: corners, transition: transition)\n",
        "            aorusCorners = corners\n"
        "            self.externalContentBackgroundView.update(size: backgroundFrame.size, corners: corners, transition: transition)\n",
        "section glass range corners",
    )
    text = _replace_once(
        text,
        "        transition.setAlpha(view: self.externalContentBackgroundView, alpha: backgroundAlpha)\n",
        "        self.aorusUpdateGlass(configuration: configuration, size: backgroundFrame.size, corners: aorusCorners, isVisible: backgroundAlpha > 0.0, transition: transition)\n"
        "        transition.setAlpha(view: self.externalContentBackgroundView, alpha: backgroundAlpha)\n",
        "section glass update hook",
    )
    text = _replace_once(
        text,
        "    public func update(configuration: Configuration, width: CGFloat, leftInset: CGFloat, readyItems: [ReadyItem], transition: ComponentTransition) -> UpdateResult {\n",
        _SECTION_GLASS_SWIFT
        + "    public func update(configuration: Configuration, width: CGFloat, leftInset: CGFloat, readyItems: [ReadyItem], transition: ComponentTransition) -> UpdateResult {\n",
        "section glass helper",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: blur blocks behind a profile's component sections")


def _patch_static_avatar(tg: Path) -> None:
    """Make the photo an ordinary block: it scrolls with the content and nothing else.

    Stock treats the expanded photo as a backdrop rather than as part of the page, and does two
    things to it that a block never does. It moves the photo at half the speed of the finger, so
    the list slides over a picture that drifts the other way. And on a dynamic-island device it
    masks the photo into the island and fades a black cover in over it as the offset grows, so the
    top of the picture darkens on the way out.

    Under Interface 2.0 both go. What is left is the frame the layout already computes minus the
    content offset, exactly once -- the same arithmetic the title, the status and the buttons
    above it already use, which is why they now travel together instead of sliding apart.

    The pull past the top, which opens the photo, keeps Telegram's own drawing: the photo stays
    against the top of the screen and grows down to meet the list. An earlier version moved it
    down with the list like any block, and that opened a band of the page above it for the whole
    pull -- black, or the backdrop of a Premium profile -- which is what was reported. Its bottom
    edge is where the static block's would be either way, so everything laid out from it holds.

    The mask branch is skipped rather than emptied, and its `else` gains the one line that branch
    owned outright: the top shadow's visibility. Everything else in there only ever set the covers
    and the mask, which the `else` already clears.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    text = _read(path, "PeerInfoHeaderNode.swift")
    if "aorusStaticAvatar" in text:
        print("InterfaceV2: photo already static")
        return
    text = _replace_once(
        text,
        "        var apparentAvatarFrame: CGRect\n"
        "        var apparentAvatarListFrame: CGRect\n"
        "        let controlsClippingFrame: CGRect\n"
        "        if self.isAvatarExpanded {\n"
        "            let expandedAvatarCenter = CGPoint(x: expandedAvatarListSize.width / 2.0, y: expandedAvatarListSize.width / 2.0 - contentOffset / 2.0)\n",
        "        // AorusGram: the photo is a block on the page, not a backdrop behind it. A block\n"
        "        // moves by exactly what the list moved. Pulled past the top it is the one thing\n"
        "        // that does not move: it stays against the top of the screen and grows down to\n"
        "        // meet the list, the way Telegram draws that pull, because a block that slid down\n"
        "        // with the list would open a band of the page above it -- black, or a Premium\n"
        "        // profile's own backdrop -- for the whole length of the pull that opens the photo.\n"
        "        let aorusStaticAvatar = AorusInterfaceV2Run.isEnabled\n"
        "        let aorusAvatarScrollOffset: CGFloat = aorusStaticAvatar && contentOffset > 0.0 ? contentOffset : contentOffset / 2.0\n"
        "        var apparentAvatarFrame: CGRect\n"
        "        var apparentAvatarListFrame: CGRect\n"
        "        let controlsClippingFrame: CGRect\n"
        "        if self.isAvatarExpanded {\n"
        "            let expandedAvatarCenter = CGPoint(x: expandedAvatarListSize.width / 2.0, y: expandedAvatarListSize.width / 2.0 - aorusAvatarScrollOffset)\n",
        "static avatar centre",
    )
    text = _replace_once(
        text,
        "            let expandedAvatarListCenter = CGPoint(x: expandedAvatarListSize.width / 2.0, y: expandedAvatarListSize.height / 2.0 - contentOffset / 2.0)\n",
        "            let expandedAvatarListCenter = CGPoint(x: expandedAvatarListSize.width / 2.0, y: expandedAvatarListSize.height / 2.0 - aorusAvatarScrollOffset)\n",
        "static avatar list centre",
    )
    text = _replace_once(
        text,
        "        if deviceMetrics.hasDynamicIsland && statusBarHeight > 0.0 && self.forumTopicThreadId == nil && !isLandscape {\n"
        "            let maskValue = max(0.0, min(1.0, contentOffset / 120.0))\n",
        "        if !aorusStaticAvatar && deviceMetrics.hasDynamicIsland && statusBarHeight > 0.0 && self.forumTopicThreadId == nil && !isLandscape {\n"
        "            let maskValue = max(0.0, min(1.0, contentOffset / 120.0))\n",
        "static avatar island mask",
    )
    text = _replace_once(
        text,
        "        } else {\n"
        "            self.avatarListNode.bottomCoverNode.isHidden = true\n"
        "            self.avatarListNode.topCoverNode.isHidden = true\n"
        "            self.avatarListNode.containerNode.view.mask = nil\n"
        "        }\n",
        "        } else {\n"
        "            self.avatarListNode.bottomCoverNode.isHidden = true\n"
        "            self.avatarListNode.topCoverNode.isHidden = true\n"
        "            self.avatarListNode.containerNode.view.mask = nil\n"
        "            // The only line the island branch owned that this one did not: the shadow that\n"
        "            // keeps the status bar legible over a photo. Skipping the branch must not take it.\n"
        "            self.avatarListNode.listContainerNode.topShadowNode.isHidden = !self.isAvatarExpanded\n"
        "            // AorusGram: and it is faded out the moment the profile is scrolled.\n"
        "            //\n"
        "            // This shadow is laid at the TOP of the avatar list container -- origin zero,\n"
        "            // navigationHeight + 20 tall -- and it is shown whenever the photo is expanded.\n"
        "            // Upstream that is safe, because expanded means the photograph fills the top of\n"
        "            // the screen and the shadow is what keeps white status-bar content legible on it.\n"
        "            // Interface 2.0 broke that equivalence: it keeps the photo expanded permanently,\n"
        "            // so the shadow stays on while the container scrolls up, and on the way past it\n"
        "            // drags a dark gradient across the navigation title. Under a peer whose page is\n"
        "            // light -- a white avatar -- the title's ink is near-black, and near-black on that\n"
        "            // gradient is the unreadable name that was photographed. Measured off that shot:\n"
        "            // glyphs at 15-20 over a background of 42.\n"
        "            //\n"
        "            // The answer is not to flip the ink. The ink is right: it is chosen from the page,\n"
        "            // and the page is what is actually behind the title everywhere except inside this\n"
        "            // gradient. What is wrong is the gradient being there at all once the photograph\n"
        "            // has stopped being the backdrop. So it keeps its full strength while the profile\n"
        "            // sits at the top -- where the photo does fill the screen and the status bar needs\n"
        "            // it -- and is gone within forty points of scroll, long before the title reaches\n"
        "            // the navigation bar. Nothing then darkens the page, and the page's own ink reads\n"
        "            // on it in every state.\n"
        "            if aorusStaticAvatar {\n"
        "                self.avatarListNode.listContainerNode.topShadowNode.alpha = 1.0 - max(0.0, min(1.0, contentOffset / 40.0))\n"
        "            }\n"
        "        }\n",
        "static avatar top shadow",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: made the profile photo static")


def _patch_avatar_gallery_gesture(tg: Path) -> None:
    """Open the photo on a deliberate pull, show no page while it opens, close it onto itself.

    Interface 2.0 holds the photo at full width, and Telegram arms the pull that opens it whenever
    a drag starts with the photo expanded -- which under Interface 2.0 is every drag. A drag that
    started halfway down the profile, or a touch that stopped the bounce of a flick back to the
    top, ran on into the pull and opened the photo nobody asked for. It is armed now only when the
    drag starts with the profile at rest at its top, which is the one place a pull can be meant.

    Once it fires, the list goes back to the top the way Telegram puts it back: the offset is set
    to zero inside an animation block, so the header is laid out for zero in the same block and
    its stretched photo shrinks back with the list. An earlier version scrolled back instead, and
    an animated scroll can be cut short -- the profile is laid out again while the gallery is
    presented -- which left the list resting a little below its top. A pull is only armed from
    rest at the top, so that one cut-short scroll was enough to make the photo impossible to open
    a second time without leaving the profile.

    The gallery hides the header's photo the moment it is presented, so that the photo seems to
    lift out of the page -- and for the length of the fade the page showed where it had been:
    black, or a Premium profile's backdrop. Under Interface 2.0 the photo stays in place until the
    gallery's own fade has covered it, and is only then hidden for the rest of the gallery's life.

    Closing was drawn for Telegram's round avatar: the picture rounded into a circle as it flew
    back onto a square photo, and only the first photo flew back at all, because a round avatar
    shows only the first. The header photo is square here, every photo has its slot, and paging
    in the gallery now pages the header with it, so the gallery closes onto the very photo it
    shows, with square corners.

    And it closed in two layers at once. Telegram flies a copy of the picture back inside the
    header, where the profile's name and buttons are drawn over it, and fades the gallery's own
    picture out on top of everything for the whole flight -- so the photo crossed over the name and
    then dropped behind it as that fade ran out. And the copy was clipped to the photo's slot, so
    only the gallery's picture could carry the part still below the slot. Closing onto a square
    photo, the gallery's picture now dissolves with the gallery's black, in the same tenth of a
    second, and the copy flies the rest of the way unclipped beneath the name and the buttons:
    the photo is under them from the first frame the profile shows to the last.
    """
    screen = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreen.swift"
    text = _read(screen, "PeerInfoScreen.swift")
    if "aorusRevealUntil" in text:
        print("InterfaceV2: avatar gallery gesture already patched")
        return
    text = _replace_once(
        text,
        "        self.canOpenAvatarByDragging = self.headerNode.isAvatarExpanded\n",
        "        // AorusGram: under Interface 2.0 the photo is always expanded, so this used to arm\n"
        "        // the pull that opens it for every drag. It is armed only for a drag that starts\n"
        "        // with the profile at rest at its top: a drag that starts further down, or a touch\n"
        "        // that stops a flick bouncing at the top, is a scroll and opens nothing.\n"
        "        self.canOpenAvatarByDragging = self.headerNode.isAvatarExpanded && (!self.aorusKeepsAvatarExpandedNow || abs(scrollView.contentOffset.y) < 1.0)\n",
        "deliberate avatar pull",
    )
    text = _replace_once(
        text,
        "        let entriesPromise = Promise<[AvatarGalleryEntry]>(entries)\n"
        "        let galleryController = AvatarGalleryController(context: self.context, peer: peer, sourceCorners: .round, remoteEntries: entriesPromise,",
        "        let entriesPromise = Promise<[AvatarGalleryEntry]>(entries)\n"
        "        // AorusGram: the photo the gallery opens from and closes onto is the full-width\n"
        "        // square one under Interface 2.0, and stays that after the gallery has gone.\n"
        "        // Telegram's round corners are for its small avatar, which it collapses to on the\n"
        "        // way back: drawn here, they rounded the picture into a circle on the way down.\n"
        "        let aorusSquareSource = self.headerNode.isAvatarExpanded && self.aorusKeepsAvatarExpandedNow\n"
        "        let galleryController = AvatarGalleryController(context: self.context, peer: peer, sourceCorners: aorusSquareSource ? .none : .round, remoteEntries: entriesPromise,",
        "square avatar gallery corners",
    )
    text = _replace_once(
        text,
        "        self.hiddenAvatarRepresentationDisposable.set((galleryController.hiddenMedia |> deliverOnMainQueue).startStrict(next: { [weak self] entry in\n",
        "        // AorusGram: the gallery hides the photo it opened from at once, and until its own\n"
        "        // fade has covered the profile the page showed through where the photo had been.\n"
        "        // With a square source the photo stays until the picture has flown out (0.25 s)\n"
        "        // over a backdrop that is opaque after 0.15 s. Every later change -- paging, and the\n"
        "        // reveal when the gallery closes -- is applied as it comes, and a close within the\n"
        "        // window cancels the hide that was waiting.\n"
        "        let aorusRevealUntil = CACurrentMediaTime() + (aorusSquareSource ? 0.3 : 0.0)\n"
        "        let aorusHiddenMedia: Signal<AvatarGalleryEntry?, NoError> = galleryController.hiddenMedia\n"
        "        |> mapToSignal { entry -> Signal<AvatarGalleryEntry?, NoError> in\n"
        "            let wait = aorusRevealUntil - CACurrentMediaTime()\n"
        "            if entry != nil && wait > 0.0 {\n"
        "                return .single(entry) |> delay(wait, queue: Queue.mainQueue())\n"
        "            }\n"
        "            return .single(entry)\n"
        "        }\n"
        "        self.hiddenAvatarRepresentationDisposable.set((aorusHiddenMedia |> deliverOnMainQueue).startStrict(next: { [weak self] entry in\n",
        "delayed avatar hide",
    )
    text = _replace_once(
        text,
        "        let arguments = AvatarGalleryControllerPresentationArguments(transitionArguments: { [weak self] _ in\n"
        "            if animateTransition, let entry = centralEntry, let transitionNode = self?.headerNode.avatarTransitionArguments(entry: entry) {\n",
        "        let arguments = AvatarGalleryControllerPresentationArguments(transitionArguments: { [weak self] shownEntry in\n"
        "            // AorusGram: a square source closes onto the photo the gallery shows, which the\n"
        "            // header has been paged to; Telegram's round one only ever onto its first.\n"
        "            if animateTransition, let entry = aorusSquareSource ? Optional(shownEntry) : centralEntry, let transitionNode = self?.headerNode.avatarTransitionArguments(entry: entry) {\n",
        "avatar gallery shown entry",
    )
    screen.write_text(text, encoding="utf-8")

    header = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    text = _read(header, "PeerInfoHeaderNode.swift")
    text = _replace_once(
        text,
        "    func updateAvatarIsHidden(entry: AvatarGalleryEntry?) {\n",
        "    func updateAvatarIsHidden(entry: AvatarGalleryEntry?) {\n"
        "        // AorusGram: the gallery is open over the full-width photo, and pages it as it pages\n"
        "        // itself, so that it closes onto the photo it is showing.\n"
        "        if let entry, self.isAvatarExpanded, AorusInterfaceV2Run.isEnabled {\n"
        "            self.avatarListNode.listContainerNode.aorusShowEntry(entry)\n"
        "        }\n",
        "header follows avatar gallery",
    )
    text = _replace_once(
        text,
        "    func addToAvatarTransitionSurface(view: UIView) {\n"
        "        if self.isAvatarExpanded {\n"
        "            self.avatarListNode.listContainerNode.view.addSubview(view)\n",
        "    func addToAvatarTransitionSurface(view: UIView) {\n"
        "        if self.isAvatarExpanded, AorusInterfaceV2Run.isEnabled {\n"
        "            // AorusGram: the picture flying between the gallery and the full-width photo is\n"
        "            // drawn where the photo is -- under the name, the buttons and the photo's own\n"
        "            // controls -- but not clipped to the photo's slot, which it is still below for\n"
        "            // most of the way. Inside the list it was cut off at the slot's bottom edge.\n"
        "            self.regularContentNode.view.insertSubview(view, aboveSubview: self.avatarClippingNode.view)\n"
        "        } else if self.isAvatarExpanded {\n"
        "            self.avatarListNode.listContainerNode.view.addSubview(view)\n",
        "unclipped avatar transition surface",
    )
    header.write_text(text, encoding="utf-8")

    gallery_item = tg / "submodules/PeerAvatarGalleryUI/Sources/PeerAvatarImageGalleryItem.swift"
    text = _read(gallery_item, "PeerAvatarImageGalleryItem.swift")
    # Only a square source adds the copy to the profile's surface; round ones keep Telegram's
    # copy inside the gallery, so the block below runs for the square photo alone.
    text = _replace_once(
        text,
        "        if let transformedSurfaceFrame = transformedSurfaceFrame, let transformedSurfaceCopyViewInitialFrame = transformedSurfaceCopyViewInitialFrame {\n"
        "            surfaceCopyView.layer.animateAlpha(from: 0.0, to: 1.0, duration: 0.1 * durationFactor, removeOnCompletion: false)\n",
        "        // AorusGram: closing onto a square photo, the copy in the profile carries the picture\n"
        "        // all the way back, under the profile's name and buttons. It is whole from the first\n"
        "        // frame: the gallery's black covers it until the gallery's own picture has gone.\n"
        "        let aorusReturnsUnderProfile = transformedSurfaceFrame != nil && !sourceHasRoundCorners\n"
        "        if let transformedSurfaceFrame = transformedSurfaceFrame, let transformedSurfaceCopyViewInitialFrame = transformedSurfaceCopyViewInitialFrame {\n"
        "            if !aorusReturnsUnderProfile {\n"
        "                surfaceCopyView.layer.animateAlpha(from: 0.0, to: 1.0, duration: 0.1 * durationFactor, removeOnCompletion: false)\n"
        "            }\n",
        "square close copy",
    )
    text = _replace_once(
        text,
        "        if let _ = self.videoNode {\n"
        "            self.contentNode.view.superview?.bringSubviewToFront(self.contentNode.view)\n"
        "        } else {\n"
        "            self.contentNode.layer.animateAlpha(from: 1.0, to: 0.0, duration: 0.25 * durationFactor, removeOnCompletion: false)\n"
        "        }\n"
        "        \n"
        "        self.contentNode.layer.animatePosition(from: self.contentNode.layer.position, to: CGPoint(x: transformedSuperFrame.midX, y: transformedSuperFrame.midY), duration: 0.25 * durationFactor,",
        "        if aorusReturnsUnderProfile {\n"
        "            // AorusGram: the gallery's picture is drawn over the whole profile, name and all.\n"
        "            // Faded over the flight, it crossed the name and then dropped behind it; it goes\n"
        "            // with the gallery's black instead, in the same tenth of a second, and a video\n"
        "            // goes the same way, landing as the header's own photo.\n"
        "            self.contentNode.layer.animateAlpha(from: 1.0, to: 0.0, duration: 0.1 * durationFactor, timingFunction: CAMediaTimingFunctionName.linear.rawValue, removeOnCompletion: false)\n"
        "        } else if let _ = self.videoNode {\n"
        "            self.contentNode.view.superview?.bringSubviewToFront(self.contentNode.view)\n"
        "        } else {\n"
        "            self.contentNode.layer.animateAlpha(from: 1.0, to: 0.0, duration: 0.25 * durationFactor, removeOnCompletion: false)\n"
        "        }\n"
        "        \n"
        "        self.contentNode.layer.animatePosition(from: self.contentNode.layer.position, to: CGPoint(x: transformedSuperFrame.midX, y: transformedSuperFrame.midY), duration: 0.25 * durationFactor,",
        "square close dissolve",
    )
    gallery_item.write_text(text, encoding="utf-8")

    avatar_list = tg / "submodules/PeerInfoAvatarListNode/Sources/PeerInfoAvatarListNode.swift"
    text = _read(avatar_list, "PeerInfoAvatarListNode.swift")
    text = _replace_once(
        text,
        "    public func updateEntryIsHidden(entry: AvatarGalleryEntry?) {\n",
        "    /// AorusGram: turns the list to `entry` at once, for the avatar gallery open over it.\n"
        "    ///\n"
        "    /// The gallery closes onto whichever photo of this list is current. Paging in the\n"
        "    /// gallery did not page the list, so closing on the third photo flew it onto the first\n"
        "    /// and the picture changed as it landed. Kept on the gallery's photo, the list is what\n"
        "    /// the gallery closes onto, and the page under the profile has taken that photo's\n"
        "    /// colour by the time it shows again.\n"
        "    public func aorusShowEntry(_ entry: AvatarGalleryEntry) {\n"
        "        guard let index = self.galleryEntries.firstIndex(of: entry), index != self.currentIndex, index < self.items.count else {\n"
        "            return\n"
        "        }\n"
        "        // The photo being left was hidden for the gallery; the caller hides the one it\n"
        "        // turns to as soon as that is current.\n"
        "        self.currentItemNode?.isHidden = false\n"
        "        self.currentIndex = index\n"
        "        self.currentIndexUpdated?()\n"
        "        if let size = self.validLayout {\n"
        "            self.updateItems(size: size, transition: .immediate, stripTransition: .immediate, synchronous: true)\n"
        "        }\n"
        "    }\n"
        "    \n"
        "    public func updateEntryIsHidden(entry: AvatarGalleryEntry?) {\n",
        "avatar list shows gallery entry",
    )
    avatar_list.write_text(text, encoding="utf-8")
    print("InterfaceV2: avatar pull, gallery reveal and close patched")


def _patch_compact_music(tg: Path) -> None:
    """Size the saved-music capsule to the mockup and sit it in the gap under the buttons.

    Stock sizes this row for a full-width strip across the bottom of the header: 24pt of content at
    12pt type, and the capsule pass wraps it in a pill, which came out 38pt tall and read as the
    loudest thing on the screen. The mockup has a small pill under the buttons, so the content drops
    to 18pt -- 24pt of pill once the capsule's own 3pt of padding is counted at each end -- and the
    header reserves proportionally less room beneath the photo for it. The type stays at 12pt, the
    size the rest of the header is set in: 11pt made the pill smaller than the mockup's and the
    track unreadable at arm's length, which is not the same thing as compact.

    Where it sits is measured from the bottom of the button row rather than from the bottom of the
    photo. The row does not always end in the same place -- an action button such as "Add to
    contacts" pushes it down by its own height -- so a pill placed a fixed distance off the header's
    edge slid under the buttons in exactly those profiles. Centred in whatever is left between the
    two instead, which for the ordinary profile is 5pt of photo above the pill and 5pt below it.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    text = _read(path, "PeerInfoHeaderNode.swift")
    if "aorusCompactMusic" in text:
        print("InterfaceV2: music capsule already compact")
        return
    text = _replace_once(
        text,
        "        let musicHeight: CGFloat = hasBackground || self.isAvatarExpanded ? 24.0 : 16.0\n",
        "        // AorusGram: read here rather than reused from the flags further down, because this\n"
        "        // is the first line in the pass that needs it -- the height it picks feeds the inset\n"
        "        // the whole header is measured with, and through that the gap the pill is centred in.\n"
        "        let aorusCompactMusic = AorusInterfaceV2Run.isEnabled\n"
        "        let musicHeight: CGFloat = aorusCompactMusic ? 18.0 : (hasBackground || self.isAvatarExpanded ? 24.0 : 16.0)\n",
        "compact music height",
    )
    text = _replace_once(
        text,
        "                musicString.append(NSAttributedString(string: track ?? \"\", font: Font.semibold(12.0), textColor: isOverlay ? .white : presentationData.theme.list.itemAccentColor))\n"
        "                let artistSeparatorIndex = musicString.length\n"
        "                musicString.append(NSAttributedString(string: \" \\(artist)\", font: Font.regular(12.0), textColor: stripSecondaryColor))\n",
        # In Interface 2.0 the pill sits on the header's own page, whose ink every other label
        # there is drawn in -- the name, the status, the equalizer in this very pill. The theme's
        # accent was left on the track alone when there was no photo behind it, and with the
        # AorusGram accent that read as a different control.
        "                musicString.append(NSAttributedString(string: track ?? \"\", font: Font.semibold(12.0), textColor: (isOverlay || aorusOverlayPalette) ? aorusOverlayInk : presentationData.theme.list.itemAccentColor))\n"
        "                let artistSeparatorIndex = musicString.length\n"
        "                musicString.append(NSAttributedString(string: \" \\(artist)\", font: Font.regular(12.0), textColor: (isOverlay || aorusOverlayPalette) ? aorusOverlayInk.withAlphaComponent(0.7) : stripSecondaryColor))\n",
        "compact music font",
    )
    # The two glyphs in the pill, for the same reason as its text: white on a pale page is a hole
    # in it. Outside Interface 2.0 aorusOverlayInk is UIColor.white, which is what these were.
    text = _replace_once(
        text,
        "                                    component: AnyComponent(BundleIconComponent(name: \"Media Editor/SmallAudio\", tintColor: isOverlay ? .white : presentationData.theme.list.itemAccentColor))\n",
        "                                    component: AnyComponent(BundleIconComponent(name: \"Media Editor/SmallAudio\", tintColor: isOverlay ? aorusOverlayInk : presentationData.theme.list.itemAccentColor))\n",
        "compact music icon",
    )
    text = _replace_once(
        text,
        "                                        component: AnyComponent(BundleIconComponent(name: \"Item List/InlineTextRightArrow\", tintColor: stripSecondaryColor))\n",
        "                                        component: AnyComponent(BundleIconComponent(name: \"Item List/InlineTextRightArrow\", tintColor: (isOverlay || aorusOverlayPalette) ? aorusOverlayInk.withAlphaComponent(0.7) : stripSecondaryColor))\n",
        "compact music arrow",
    )
    # The pill's padding is written by the music-capsule pass, one script earlier. Pinned rather
    # than re-written here: the height this pass picks and the padding that pass adds are the same
    # measurement seen from two sides, and there is no way to notice they have drifted at runtime.
    if "insetBy(dx: -12.0, dy: -3.0)" not in text:
        raise RuntimeError("InterfaceV2: the saved-music capsule padding is no longer the compact one")
    # Where the button row ends, taken at the point its y is final -- the line above moves it down
    # by an action button's height, and reading it any earlier is how the pill ended up over the
    # buttons on profiles that have one.
    text = _replace_once(
        text,
        "        if !actionButtonKeys.isEmpty {\n"
        "            buttonRightOrigin.y += actionButtonSize.height + 24.0\n"
        "        }\n",
        "        if !actionButtonKeys.isEmpty {\n"
        "            buttonRightOrigin.y += actionButtonSize.height + 24.0\n"
        "        }\n"
        "        // AorusGram: the bottom of the button row, for the saved-music pill below it.\n"
        "        let aorusButtonsBottom = buttonRightOrigin.y + buttonSize.height\n",
        "buttons bottom edge",
    )
    # Centred in the gap between the buttons and the bottom of the photo. For the ordinary profile
    # that gap is 34pt -- 18 of reserved inset and 16 of button margin -- and the pill is 24 with its
    # padding, so 5pt of picture is left above it and 5pt below. The 4pt floor is for a header with
    # no room to centre anything in: it puts the pill under the buttons rather than through them,
    # which is the one arrangement that must not happen. Measured off musicSize and not musicHeight
    # because the capsule is drawn around the row's real size, whatever the component returned.
    #
    # The frame computed here is the row, and the pill is 3pt taller at each end, so the row starts
    # 3pt inside the pill's top. The x term is the capsule pass's centring, which is why this
    # anchors on its line.
    text = _replace_once(
        text,
        "                let musicFrame = CGRect(origin: CGPoint(x: aorusMusicX, y: (apparentBackgroundHeight - backgroundHeight) + backgroundHeight - musicHeight - (hasBackground || self.isAvatarExpanded ? 0.0 : 4.0) + 1.0 - UIScreenPixel), size: musicSize)\n",
        "                let aorusMusicPillHeight = musicSize.height + 6.0\n"
        # Six points at least below the buttons, the spacing at which their glass container
        # starts drawing two shapes together: closer, and the capsule would lean into the row at
        # rest once it shares their container (_patch_header_glass_merge).
        "                let aorusMusicPillTop = aorusButtonsBottom + max(6.0, floor((backgroundHeight - aorusButtonsBottom - aorusMusicPillHeight) / 2.0))\n"
        "                let aorusMusicY: CGFloat = aorusCompactMusic ? (aorusMusicPillTop + 3.0) : (backgroundHeight - musicHeight - (hasBackground || self.isAvatarExpanded ? 0.0 : 4.0) + 1.0 - UIScreenPixel)\n"
        "                let musicFrame = CGRect(origin: CGPoint(x: aorusMusicX, y: (apparentBackgroundHeight - backgroundHeight) + aorusMusicY), size: musicSize)\n",
        "compact music placement",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: made the saved-music capsule compact")


def patch_v2_profile_join(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    text = _read(path, "PeerInfoHeaderNode.swift")
    if "self.aorusBlendBanner(size:" in text:
        return
    anchor = "        let bannerFrame = CGRect(origin: CGPoint(x: -bannerInset, y: -2000.0 + apparentBackgroundHeight), size: CGSize(width: width + bannerInset * 2.0, height: 2000.0))\n"
    text = _replace_once(text, anchor, anchor +
        "        self.aorusBlendBanner(size: bannerFrame.size, enabled: aorusOverlayPalette && !state.isEditing && !AorusMaxInterface.isEnabled)\n", "blend profile banner into the page")
    # Only the backdrop fades. The same stock flag also drives hit targets,
    # the music capsule and the balance view. Keep those at their native opacity.
    anchor = "            navigationTransition.updateAlpha(layer: self.backgroundBannerView.layer, alpha: backgroundBannerAlpha)\n"
    text = _replace_once(text, anchor,
        "            let aorusBannerOpacity = aorusOverlayPalette && !state.isEditing && !AorusMaxInterface.isEnabled ? 1.0 - innerBackgroundTransitionFraction : backgroundBannerAlpha\n"
        "            navigationTransition.updateAlpha(layer: self.backgroundBannerView.layer, alpha: aorusBannerOpacity)\n", "continuous profile banner opacity")
    path.write_text(text, encoding="utf-8")


def _patch_music_player_glass(tg: Path) -> None:
    """Stand the whole music player on one blur, and put its button in the page's ink.

    The player a tap on the profile's music pill opens is built out of four opaque fills: a backdrop
    behind the playlist, a 16pt strip down each side of it, a band behind the header, and a flat panel
    across the bottom with a shadow over it that the controls stand in. Under Interface 2.0 all four go
    clear and one `AorusBlurBlockView` runs from the top of the modal to the bottom of the screen.

    One blur and not four. A wash over a wash comes out brighter than either, so a player with one
    per fill would have a bright rectangle across its foot where the controls overlap the playlist,
    and a brighter band at the top where the header does. One pane also means the seams between those
    fills stop existing rather than being painted over: the wedges Telegram draws to round the
    playlist's top corners into the header band are hidden here, because they are painted in the
    modal's own colour and there is no such colour any more.

    The pane is laid out from both places that move the player -- the layout pass, which is what runs
    when it opens, and the floating-header pass, which is what moves the top edge as the playlist is
    dragged. It goes in below everything the content node holds, so the playlist, the header buttons
    and the controls all stay above the material rather than through it.

    "Добавить в профиль" was the one control left in the player wearing a colour that belonged to no
    surface behind it -- the accent fill, over the blur. It becomes the page's ink, white on a dark theme
    and near-black on a light one, with its label and glyph in the inverse: the pair the profile's own
    header buttons already use. The remove state keeps its own translucent fill, which reads over the
    material as it always did.
    """
    path = tg / "submodules/TelegramUI/Sources/OverlayAudioPlayerControllerNode.swift"
    text = _read(path, "OverlayAudioPlayerControllerNode.swift")
    if "aorusPlayerBackgroundView" in text:
        print("InterfaceV2: music player already on its blur")
        return
    text = _replace_once(
        text,
        "import GlassControls\nimport PhotoResources\n",
        "import GlassControls\nimport PhotoResources\n" + _GLASS_IMPORT,
        "music player import",
    )
    text = _replace_once(
        text,
        "    private let historyBackgroundNode: ASDisplayNode\n"
        "    private let historyBackgroundContentNode: ASDisplayNode\n",
        "    private let historyBackgroundNode: ASDisplayNode\n"
        "    private let historyBackgroundContentNode: ASDisplayNode\n"
        "    // AorusGram: the blur the whole player stands on under Interface 2.0. Held so that the\n"
        "    // second layout pass finds the one the first made instead of laying another behind it.\n"
        "    private var aorusPlayerBackgroundView: UIVisualEffectView?\n",
        "music player pane",
    )
    text = _replace_once(
        text,
        "        self.historyBackgroundContentNode.backgroundColor = self.presentationData.theme.list.itemModalBlocksBackgroundColor\n"
        "        \n"
        "        self.historyBackgroundNode.addSubnode(self.historyBackgroundContentNode)\n"
        "        \n"
        "        self.historyFrameNode = SparseNode()\n"
        "        self.historyFrameLeftOverlayNode = ASDisplayNode()\n"
        "        self.historyFrameLeftOverlayNode.backgroundColor = self.presentationData.theme.list.modalBlocksBackgroundColor\n"
        "        \n"
        "        self.historyFrameRightOverlayNode = ASDisplayNode()\n"
        "        self.historyFrameRightOverlayNode.backgroundColor = self.presentationData.theme.list.modalBlocksBackgroundColor\n",
        "        // AorusGram: the four fills the player is made of in stock, and nothing at all under\n"
        "        // Interface 2.0 -- the pane laid in below them is what the player is made of there, and a\n"
        "        // panel painted over a pane of glass is how it stops being one.\n"
        "        let aorusPlayerGlass = AorusGlassPane.isEnabled\n"
        "        let aorusListFill: UIColor = aorusPlayerGlass ? UIColor.clear : self.presentationData.theme.list.itemModalBlocksBackgroundColor\n"
        "        let aorusFrameFill: UIColor = aorusPlayerGlass ? UIColor.clear : self.presentationData.theme.list.modalBlocksBackgroundColor\n"
        "        self.historyBackgroundContentNode.backgroundColor = aorusListFill\n"
        "        \n"
        "        self.historyBackgroundNode.addSubnode(self.historyBackgroundContentNode)\n"
        "        \n"
        "        self.historyFrameNode = SparseNode()\n"
        "        self.historyFrameLeftOverlayNode = ASDisplayNode()\n"
        "        self.historyFrameLeftOverlayNode.backgroundColor = aorusFrameFill\n"
        "        \n"
        "        self.historyFrameRightOverlayNode = ASDisplayNode()\n"
        "        self.historyFrameRightOverlayNode.backgroundColor = aorusFrameFill\n",
        "music player fills",
    )
    text = _replace_once(
        text,
        "        self.historyFrameTopOverlayNode.backgroundColor = self.presentationData.theme.list.modalBlocksBackgroundColor\n"
        "        self.historyFrameTopOverlayNode.layer.maskedCorners = [.layerMinXMinYCorner, .layerMaxXMinYCorner]\n",
        "        self.historyFrameTopOverlayNode.backgroundColor = aorusFrameFill\n"
        "        self.historyFrameTopOverlayNode.layer.maskedCorners = [.layerMinXMinYCorner, .layerMaxXMinYCorner]\n",
        "music player header fill",
    )
    text = _replace_once(
        text,
        "        self.historyBackgroundContentNode.backgroundColor = self.hasAnyHistoryMessages == true ? self.presentationData.theme.list.itemModalBlocksBackgroundColor : self.presentationData.theme.list.modalPlainBackgroundColor\n"
        "        self.historyFrameLeftOverlayNode.backgroundColor = self.hasAnyHistoryMessages == true ? self.presentationData.theme.list.modalBlocksBackgroundColor : self.presentationData.theme.list.modalPlainBackgroundColor\n"
        "        self.historyFrameRightOverlayNode.backgroundColor = self.hasAnyHistoryMessages == true ? self.presentationData.theme.list.modalBlocksBackgroundColor : self.presentationData.theme.list.modalPlainBackgroundColor\n"
        "        self.historyFrameTopOverlayNode.backgroundColor = self.hasAnyHistoryMessages == true ? self.presentationData.theme.list.modalBlocksBackgroundColor : self.presentationData.theme.list.modalPlainBackgroundColor\n",
        "        // AorusGram: the same four fills as the initialiser, cleared for the same reason. A\n"
        "        // player that was glass until the theme changed under it would be worse than one that\n"
        "        // never was, and this line runs on every theme change and every empty-playlist flip.\n"
        "        let aorusPlayerGlass = AorusGlassPane.isEnabled\n"
        "        let aorusListFill = self.hasAnyHistoryMessages == true ? self.presentationData.theme.list.itemModalBlocksBackgroundColor : self.presentationData.theme.list.modalPlainBackgroundColor\n"
        "        let aorusFrameFill = self.hasAnyHistoryMessages == true ? self.presentationData.theme.list.modalBlocksBackgroundColor : self.presentationData.theme.list.modalPlainBackgroundColor\n"
        "        self.historyBackgroundContentNode.backgroundColor = aorusPlayerGlass ? UIColor.clear : aorusListFill\n"
        "        self.historyFrameLeftOverlayNode.backgroundColor = aorusPlayerGlass ? UIColor.clear : aorusFrameFill\n"
        "        self.historyFrameRightOverlayNode.backgroundColor = aorusPlayerGlass ? UIColor.clear : aorusFrameFill\n"
        "        self.historyFrameTopOverlayNode.backgroundColor = aorusPlayerGlass ? UIColor.clear : aorusFrameFill\n",
        "music player fills on theme change",
    )
    text = _replace_once(
        text,
        "        self.presentationData = context.sharedContext.currentPresentationData.with { $0 }\n"
        "        self.type = type\n",
        "        self.presentationData = OverlayAudioPlayerControllerNode.aorusPlayerPresentationData(context.sharedContext.currentPresentationData.with { $0 })\n"
        "        self.type = type\n",
        "music player palette",
    )
    for owner in ("context", "self.context"):
        text = _replace_once(
            text,
            "            updatedPresentationData: (" + owner + ".sharedContext.currentPresentationData.with({ $0 }), " + owner + ".sharedContext.presentationData),\n",
            "            updatedPresentationData: (OverlayAudioPlayerControllerNode.aorusPlayerPresentationData(" + owner + ".sharedContext.currentPresentationData.with({ $0 })), " + owner + ".sharedContext.presentationData |> map { OverlayAudioPlayerControllerNode.aorusPlayerPresentationData($0) }),\n",
            "music playlist palette " + owner,
        )
    text = _replace_once(
        text,
        "        self.presentationDataDisposable = context.sharedContext.presentationData.startStrict(next: { [weak self] presentationData in\n",
        "        self.presentationDataDisposable = (context.sharedContext.presentationData |> map { OverlayAudioPlayerControllerNode.aorusPlayerPresentationData($0) }).startStrict(next: { [weak self] presentationData in\n",
        "music player palette updates",
    )
    text = _replace_once(
        text,
        "    private var aorusPlayerBackgroundView: UIVisualEffectView?\n",
        "    private var aorusPlayerBackgroundView: UIVisualEffectView?\n"
        "    // AorusGram: under Interface 2.0 the player is a blur over the modal's dim, which is dark\n"
        "    // whatever the theme. In a light theme its words were drawn black on that dark glass: there\n"
        "    // the player is drawn in the night palette with the person's accent, so its titles, times and\n"
        "    // controls read white. Made once per theme, so a theme emission does not rebuild the player.\n"
        "    private static var aorusNightPlayerTheme: (source: PresentationTheme, night: PresentationTheme)?\n"
        "    static func aorusPlayerPresentationData(_ presentationData: PresentationData) -> PresentationData {\n"
        "        guard AorusGlassPane.isEnabled, !presentationData.theme.overallDarkAppearance else {\n"
        "            return presentationData\n"
        "        }\n"
        "        if let cached = OverlayAudioPlayerControllerNode.aorusNightPlayerTheme, cached.source === presentationData.theme {\n"
        "            return presentationData.withUpdated(theme: cached.night)\n"
        "        }\n"
        "        let native = makeDefaultPresentationTheme(reference: .night, serviceBackgroundColor: nil)\n"
        "        let night = customizePresentationTheme(native, editing: false, accentColor: presentationData.theme.list.itemAccentColor, outgoingAccentColor: nil, backgroundColors: [], bubbleColors: [], animateBubbleColors: false)\n"
        "        OverlayAudioPlayerControllerNode.aorusNightPlayerTheme = (presentationData.theme, night)\n"
        "        return presentationData.withUpdated(theme: night)\n"
        "    }\n",
        "music player night palette",
    )
    text = _replace_once(
        text,
        "        self.historyFrameTopMaskNode.isHidden = self.controlsNode.hasPlainBackground\n",
        "        // AorusGram: those two wedges round the playlist's corners into the header band by\n"
        "        // painting the modal's own fill over them, and Interface 2.0 has no such fill -- one pane\n"
        "        // of glass runs behind both, with nothing between them to round.\n"
        "        self.historyFrameTopMaskNode.isHidden = self.controlsNode.hasPlainBackground || AorusGlassPane.isEnabled\n",
        "music player corner wedges",
    )
    text = _replace_once(
        text,
        "    private func updateFloatingHeaderOffset(offset: CGFloat, transition: ContainedViewLayoutTransition) {\n",
        "    // A delayed playlist offset can belong to the previous orientation. Always\n"
        "    // cover the controls, including when the new list has not emitted an offset.\n"
        "    private static func aorusPlayerTop(inset: CGFloat, playlist: CGFloat, controls: CGFloat) -> CGFloat {\n"
        "        let lastTop = controls > inset ? controls : inset\n"
        "        return min(lastTop, max(inset, playlist.isFinite ? playlist : inset))\n"
        "    }\n"
        "\n"
        "    private func aorusUpdatePlayerGlass(transition: ContainedViewLayoutTransition) {\n"
        "        guard AorusGlassPane.isEnabled, let layout = self.validLayout else { return }\n"
        "        let top = Self.aorusPlayerTop(inset: max(layout.statusBarHeight ?? 0, layout.safeInsets.top),\n"
        "            playlist: self.historyFrameNode.frame.minY, controls: self.controlsNode.frame.minY)\n"
        "        let frame = CGRect(x: 0, y: top, width: layout.size.width, height: max(0, layout.size.height - top))\n"
        "        guard !frame.isEmpty else { return }\n"
        "        let view: UIVisualEffectView\n"
        "        if let current = self.aorusPlayerBackgroundView {\n"
        "            view = current\n"
        "        } else {\n"
        "            // UIKit owns the material and can restore it after a theme change,\n"
        "            // fullscreen artwork or reattachment without private filter edits.\n"
        "            view = UIVisualEffectView(effect: UIBlurEffect(style: .systemUltraThinMaterialDark))\n"
        "            view.contentView.backgroundColor = UIColor(white: 1, alpha: 0.08)\n"
        "            view.isUserInteractionEnabled = false\n"
        "            view.layer.cornerCurve = .continuous\n"
        "            view.layer.cornerRadius = 38\n"
        "            view.layer.maskedCorners = [.layerMinXMinYCorner, .layerMaxXMinYCorner]\n"
        "            view.clipsToBounds = true\n"
        "            view.frame = frame\n"
        "            self.aorusPlayerBackgroundView = view\n"
        "        }\n"
        "        if self.contentNode.view.subviews.first !== view {\n"
        "            self.contentNode.view.insertSubview(view, at: 0)\n"
        "        }\n"
        "        transition.updateFrame(view: view, frame: frame)\n"
        "    }\n"
        "\n"
        "    private func updateFloatingHeaderOffset(offset: CGFloat, transition: ContainedViewLayoutTransition) {\n",
        "music player glass helper",
    )
    text = _replace_once(
        text,
        "        if self.hasAnyHistoryMessages != previousHasAnyHistoryMessages {\n"
        "            self.updatePresentationData(self.presentationData)\n"
        "        }\n",
        "        self.aorusUpdatePlayerGlass(transition: transition)\n"
        "        \n"
        "        if self.hasAnyHistoryMessages != previousHasAnyHistoryMessages {\n"
        "            self.updatePresentationData(self.presentationData)\n"
        "        }\n",
        "music player glass follows the drag",
    )
    text = _replace_once(
        text,
        "        let controlsTransition = self.controlsNode.frame.width > 0.0 ? transition : .immediate\n"
        "        controlsTransition.updateFrame(node: self.controlsNode, frame: controlsFrame)\n",
        "        let controlsTransition = self.controlsNode.frame.width > 0.0 ? transition : .immediate\n"
        "        controlsTransition.updateFrame(node: self.controlsNode, frame: controlsFrame)\n"
        "        \n"
        "        // AorusGram: laid out here as well as from the drag, because this is the pass that runs\n"
        "        // when the player opens and when the device is turned.\n"
        "        self.aorusUpdatePlayerGlass(transition: transition)\n",
        "music player glass on layout",
    )
    path.write_text(text, encoding="utf-8")

    controls = tg / "submodules/TelegramUI/Sources/OverlayAudioPlayerControlsNode.swift"
    controls_text = _read(controls, "OverlayAudioPlayerControlsNode.swift")
    # The panel across the foot of the player, and the taller version of it the player wears when the
    # playlist is empty. Answered at the source rather than at the three places the image is assigned
    # -- the initialiser, the theme change and the empty-playlist flip -- because the shadow over it
    # has to go too, and a shadow is not a colour that can be cleared.
    for name in ("generateBackground", "generatePlainBackground"):
        controls_text = _replace_once(
            controls_text,
            "private func " + name + "(theme: PresentationTheme) -> UIImage? {\n"
            "    return generateImage(",
            "private func " + name + "(theme: PresentationTheme) -> UIImage? {\n"
            "    // AorusGram: no panel and no shadow under Interface 2.0 -- the controls stand on the\n"
            "    // same pane of glass as the playlist above them, and this is the fill that used to cut\n"
            "    // the player in two across the middle.\n"
            "    if AorusGlassPane.isEnabled {\n"
            "        return nil\n"
            "    }\n"
            "    return generateImage(",
            "music controls panel " + name,
        )
    controls_text = _replace_once(
        controls_text,
        "        self.addSubnode(self.scrubberNode)\n",
        "        // AorusGram: the position line is drawn as a wave under Interface 2.0. Shape only: the\n"
        "        // two colours it is drawn in are the ones handed to the content above, unchanged.\n"
        "        self.scrubberNode.aorusWaveStyle = AorusGlassPane.isEnabled\n"
        "        self.addSubnode(self.scrubberNode)\n",
        "music controls wave",
    )
    # Playback controls keep the native accent and foreground roles in both themes.
    controls.write_text(controls_text, encoding="utf-8")
    print("InterfaceV2: stood the music player on glass")


def _patch_wave_scrubber(tg: Path) -> None:
    """Teach the scrubbing node to draw its line as a wave, and leave every colour where it was.

    The music player's position line is a 7pt bar: a stretchable rounded rectangle in the background
    colour, a second rectangle in the foreground colour, and a clipping node over the second one whose
    width is the progress. Interface 2.0 asks for a wave in the same two colours -- the shape changes
    and nothing else does.

    Off by default, and set from one place. Every other scrubber in the app -- the video player, the
    voice message, the chat's own music panel -- is a bar and stays one, so this is a property rather
    than a change to what `.standard` means; adding a case to that enum would have to be answered at
    every construction site in the client.

    Drawn at the width it is laid out at rather than tiled. A layer stretches an image, it does not
    repeat one, and a stretched wave is a different wave: the crests slide off the ones behind them.
    So the pair of images is regenerated when the size or the colours change, which for a player
    already on screen is never -- the layout pass runs on every frame of playback, and the key below
    is what keeps it from redrawing two images sixty times a second.

    The played part is the same wave in the other colour, clipped by the foreground node. Both images
    are generated for the same size and pinned to the same left edge, so a crest sits exactly over the
    crest behind it however far along the track is, and the cut edge falls wherever the playhead is --
    which is what a played waveform looks like everywhere else in the app.
    """
    path = tg / "submodules/MediaPlayer/Sources/MediaPlayerScrubbingNode.swift"
    text = _read(path, "MediaPlayerScrubbingNode.swift")
    if "aorusWaveStyle" in text:
        print("InterfaceV2: scrubber already waves")
        return
    text = _replace_once(
        text,
        "    public var ignoreSeekId: Int?\n",
        "    public var ignoreSeekId: Int?\n"
        "    \n"
        "    // AorusGram: Interface 2.0's designer line -- a wave rather than a bar, in the two colours\n"
        "    // the content already carries. Set from the overlay music player and nowhere else.\n"
        "    public var aorusWaveStyle: Bool = false {\n"
        "        didSet {\n"
        "            if self.aorusWaveStyle != oldValue {\n"
        "                self.aorusWaveKey = nil\n"
        "                self.updateProgressAnimations()\n"
        "            }\n"
        "        }\n"
        "    }\n"
        "    \n"
        "    // What the pair of wave images was last drawn for: size and colours. The layout pass runs\n"
        "    // on every frame of playback, so this is what stops two images being generated per frame.\n"
        "    private var aorusWaveKey: String?\n"
        "    \n"
        "    // The colours to draw the wave in. Kept because the content is not: the node holds the\n"
        "    // nodes it built out of it and lets the enum go.\n"
        "    private var aorusWaveColors: (background: UIColor, foreground: UIColor)?\n"
        "    \n"
        "    // One cubic per half period, alternating side. Symmetric control points at four thirds of\n"
        "    // the amplitude put the crest exactly on it -- a cubic reaches three quarters of the way to\n"
        "    // a pair of controls that agree -- so the curve fills the box it is given and overshoots\n"
        "    // neither, which is the difference between a wave and a wave with its crests clipped flat.\n"
        "    private static func aorusWaveImage(size: CGSize, color: UIColor, lineWidth: CGFloat, halfPeriod: CGFloat) -> UIImage? {\n"
        "        return generateImage(size, rotatedContext: { size, context in\n"
        "            context.clear(CGRect(origin: CGPoint(), size: size))\n"
        "            let midY = size.height / 2.0\n"
        "            let amplitude = max(0.0, (size.height - lineWidth) / 2.0)\n"
        "            context.setStrokeColor(color.cgColor)\n"
        "            context.setLineWidth(lineWidth)\n"
        "            context.setLineCap(.round)\n"
        "            context.setLineJoin(.round)\n"
        "            context.beginPath()\n"
        "            context.move(to: CGPoint(x: 0.0, y: midY))\n"
        "            var x: CGFloat = 0.0\n"
        "            var isUp = true\n"
        "            while x < size.width {\n"
        "                let nextX = min(x + halfPeriod, size.width)\n"
        "                let control = isUp ? midY - amplitude * 4.0 / 3.0 : midY + amplitude * 4.0 / 3.0\n"
        "                context.addCurve(\n"
        "                    to: CGPoint(x: nextX, y: midY),\n"
        "                    control1: CGPoint(x: x + (nextX - x) * 0.36, y: control),\n"
        "                    control2: CGPoint(x: x + (nextX - x) * 0.64, y: control)\n"
        "                )\n"
        "                x = nextX\n"
        "                isUp = !isUp\n"
        "            }\n"
        "            context.strokePath()\n"
        "        })\n"
        "    }\n"
        "    \n"
        "    // The wave, redrawn when its size or its colours change and left alone every other time.\n"
        "    //\n"
        "    // The bar's own rounding and its buffering line both go: a pill behind a wave, or a fat\n"
        "    // rounded line through it, is the shape the wave was put there instead of.\n"
        "    private func aorusUpdateWave(node: StandardMediaPlayerScrubbingNodeContentNode, size: CGSize) {\n"
        "        guard size.width > 1.0, size.height > 1.0, let colors = self.aorusWaveColors else {\n"
        "            return\n"
        "        }\n"
        "        let key = \"\\(size.width)x\\(size.height)|\\(colors.background.hashValue)|\\(colors.foreground.hashValue)\"\n"
        "        if self.aorusWaveKey == key {\n"
        "            return\n"
        "        }\n"
        "        self.aorusWaveKey = key\n"
        "        let lineWidth: CGFloat = 3.0\n"
        "        let halfPeriod: CGFloat = 15.0\n"
        "        node.backgroundNode.backgroundColor = nil\n"
        "        node.backgroundNode.image = MediaPlayerScrubbingNode.aorusWaveImage(size: size, color: colors.background, lineWidth: lineWidth, halfPeriod: halfPeriod)\n"
        "        node.foregroundContentNode.backgroundColor = nil\n"
        "        node.foregroundContentNode.image = MediaPlayerScrubbingNode.aorusWaveImage(size: size, color: colors.foreground, lineWidth: lineWidth, halfPeriod: halfPeriod)\n"
        "        node.foregroundNode.layer.cornerRadius = 0.0\n"
        "        node.bufferingNode.isHidden = true\n"
        "    }\n",
        "wave scrubber state",
    )
    text = _replace_once(
        text,
        "    public init(content: MediaPlayerScrubbingNodeContent) {\n"
        "        self.contentNodes = MediaPlayerScrubbingNode.contentNodesFromContent(content, enableScrubbing: self.enableScrubbing)\n",
        "    public init(content: MediaPlayerScrubbingNodeContent) {\n"
        "        self.contentNodes = MediaPlayerScrubbingNode.contentNodesFromContent(content, enableScrubbing: self.enableScrubbing)\n"
        "        // AorusGram: the colours the wave is drawn in, taken while the content is still here.\n"
        "        if case let .standard(_, _, _, backgroundColor, foregroundColor, _, _) = content {\n"
        "            self.aorusWaveColors = (background: backgroundColor, foreground: foregroundColor)\n"
        "        }\n",
        "wave scrubber colours at init",
    )
    text = _replace_once(
        text,
        "    public func updateContent(_ content: MediaPlayerScrubbingNodeContent) {\n"
        "        self.contentNodes = MediaPlayerScrubbingNode.contentNodesFromContent(content, enableScrubbing: self.enableScrubbing)\n",
        "    public func updateContent(_ content: MediaPlayerScrubbingNodeContent) {\n"
        "        self.contentNodes = MediaPlayerScrubbingNode.contentNodesFromContent(content, enableScrubbing: self.enableScrubbing)\n"
        "        // AorusGram: a new set of nodes, so the wave has to be drawn into them again -- and the\n"
        "        // colours come off the new content, which is where a track change puts them.\n"
        "        if case let .standard(_, _, _, backgroundColor, foregroundColor, _, _) = content {\n"
        "            self.aorusWaveColors = (background: backgroundColor, foreground: foregroundColor)\n"
        "        }\n"
        "        self.aorusWaveKey = nil\n",
        "wave scrubber colours on content change",
    )
    text = _replace_once(
        text,
        "                    case .square:\n"
        "                        node.backgroundNode.backgroundColor = backgroundColor\n"
        "                        node.foregroundContentNode.backgroundColor = foregroundColor\n"
        "                }\n",
        "                    case .square:\n"
        "                        node.backgroundNode.backgroundColor = backgroundColor\n"
        "                        node.foregroundContentNode.backgroundColor = foregroundColor\n"
        "                }\n"
        "                // AorusGram: the wave takes the new pair over the bar's, and is redrawn in place.\n"
        "                // A theme can change while the player is open, and the two lines above have just\n"
        "                // put a bar back where the wave was.\n"
        "                if self.aorusWaveStyle {\n"
        "                    self.aorusWaveColors = (background: backgroundColor, foreground: foregroundColor)\n"
        "                    self.aorusWaveKey = nil\n"
        "                    self.aorusUpdateWave(node: node, size: node.backgroundNode.bounds.size)\n"
        "                }\n",
        "wave scrubber colours on theme change",
    )
    text = _replace_once(
        text,
        "                let backgroundFrame = CGRect(origin: CGPoint(x: 0.0, y: floor((bounds.size.height - node.lineHeight) / 2.0)), size: CGSize(width: bounds.size.width, height: node.lineHeight))\n",
        "                // AorusGram: a wave needs room to be one -- 16pt of box for a 3pt line with 6.5pt\n"
        "                // of crest either side of the middle, where the bar it replaces asked for 7. Never\n"
        "                // more than the height the scrubber was laid out at: a caller with less room than\n"
        "                // that gets a shorter wave rather than a clipped one. Every frame below is measured\n"
        "                // off this one, so the played part and the handle follow it without being told.\n"
        "                let aorusLineHeight: CGFloat = self.aorusWaveStyle ? min(bounds.size.height, max(node.lineHeight, 16.0)) : node.lineHeight\n"
        "                let backgroundFrame = CGRect(origin: CGPoint(x: 0.0, y: floor((bounds.size.height - aorusLineHeight) / 2.0)), size: CGSize(width: bounds.size.width, height: aorusLineHeight))\n"
        "                if self.aorusWaveStyle {\n"
        "                    self.aorusUpdateWave(node: node, size: backgroundFrame.size)\n"
        "                }\n",
        "wave scrubber layout",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: made the player's position line a wave")


def _patch_chat_nav_glass(tg: Path) -> None:
    """Take the tablet out from behind the chat's title and its avatar, and leave the rest.

    A chat's navigation bar has three panes of glass in it: one behind the back button, one behind
    the name and status, and one behind whatever is on the right -- in a chat, the peer's avatar, or
    the ghost-mode badge that replaces it. Interface 2.0 keeps the first and drops the other two, so
    the name reads straight off the wallpaper and the avatar is a photo rather than a photo in a
    lozenge.

    The right-hand pane is shared with every text button in the app -- Edit, Done, Cancel, Select --
    and those keep theirs, because a bare word floating in a navigation bar has nothing to say it is
    a button. A lone `.node` button is exactly that distinction: a bar item built from a display node
    of its own, which the avatar and the ghost badge are and a title button is not.

    Telegram 13.1.1 draws the bar's glass in NavigationBarComponent and hands it to the navigation
    transition, which morphs each right pill into the other bar's. A pill without glass takes no
    part in that: the avatar stays in its bar and rides its screen, as the name beside it does,
    instead of being drawn in a capsule for the length of the push and losing it at the end.

    The title pane is written twice over, because there are two title views. `ChatTitleView` is the
    older one and still carries a `backgroundView` of its own; the one a chat actually installs is
    `ChatNavigationBarTitleView`, whose pane belongs to the `ChatTitleComponent` inside it. Hiding
    only the first is why the capsule under the name survived a build that took the avatar's away.
    """
    title = tg / "submodules/TelegramUI/Components/ChatTitleView/Sources/ChatTitleView.swift"
    text = _read(title, "ChatTitleView.swift")
    if "aorusHidesTitleGlass" in text:
        print("InterfaceV2: chat title tablet already hidden")
    else:
        text = _replace_once(
            text,
            "        self.backgroundView.update(size: backgroundFrame.size, cornerRadius: backgroundFrame.height * 0.5, isDark: self.theme.overallDarkAppearance, tintColor: .init(kind: .panel), isInteractive: false, transition: componentTransition)\n",
            "        // AorusGram: no tablet behind the name and the status under Interface 2.0. The pane\n"
            "        // is told not to draw *and* hidden: isVisible is what actually takes the glass\n"
            "        // away, and isHidden keeps a stale snapshot of it from showing through during a\n"
            "        // push. It is still laid out, so switching the setting off puts it back with the\n"
            "        // geometry this pass just computed.\n"
            "        let aorusHidesTitleGlass = AorusInterfaceV2Run.isEnabled\n"
            "        self.backgroundView.update(size: backgroundFrame.size, cornerRadius: backgroundFrame.height * 0.5, isDark: self.theme.overallDarkAppearance, tintColor: .init(kind: .panel), isInteractive: false, isVisible: !aorusHidesTitleGlass, transition: componentTransition)\n"
            "        self.backgroundView.isHidden = aorusHidesTitleGlass\n",
            "chat title glass",
        )
        title.write_text(text, encoding="utf-8")
        print("InterfaceV2: hid the chat title tablet")

    component = tg / "submodules/TelegramUI/Components/ChatTitleView/Sources/ChatTitleComponent.swift"
    text = _read(component, "ChatTitleComponent.swift")
    if "aorusHidesTitlePill" in text:
        print("InterfaceV2: chat title pill already dropped")
    else:
        # Not the pane's isVisible, as in the older view above: here the name and the status are
        # subviews of the pane's own contentView, so a hidden pane takes them with it. The component
        # already has the branch for a title with no pane -- displayBackground: false lifts the two
        # lines back out into the view itself, gives them the frame the capsule would have had and
        # clears the corner radius -- so the pass supplies the flag it was waiting for instead of
        # inventing a second way to do it. The tap that opens the profile is on the content, not on
        # the pane, so it survives; turning the setting off restores the capsule exactly.
        text = _replace_once(
            text,
            "            let displayBackground: Bool = true\n",
            "            // AorusGram: Interface 2.0 stands the name and the status on the wallpaper\n"
            "            // with no tablet under them. The back button keeps its own pane, which is a\n"
            "            // different view in the navigation bar.\n"
            "            let aorusHidesTitlePill = AorusInterfaceV2Run.isEnabled\n"
            "            let displayBackground: Bool = !aorusHidesTitlePill\n",
            "chat title pill",
        )
        component.write_text(text, encoding="utf-8")
        print("InterfaceV2: dropped the chat title pill")

    sources = tg / "submodules/TelegramUI/Components/NavigationBarComponent/Sources"
    content_path = sources / "NavigationBarComponentContent.swift"
    text = _read(content_path, "NavigationBarComponentContent.swift")
    if "aorusGlasslessRightNode" in text:
        print("InterfaceV2: chat avatar tablet already hidden")
        return
    text = text.rstrip("\n") + "\n\n" + (
        "public extension NavigationBarComponent.Content {\n"
        "    /// AorusGram: Interface 2.0 shows a lone screen node on the right -- a chat's avatar, or the\n"
        "    /// ghost-mode badge that stands in for it -- without the glass behind it. Only those: they\n"
        "    /// say so (`AorusGlasslessNavigationNode`). A profile's \"…\", search or sort is a lone node\n"
        "    /// too, and taking its glass away turned the bar's change from Edit to \"…\" into a pane\n"
        "    /// that vanished half way through its own morph.\n"
        "    var aorusGlasslessRightNode: Bool {\n"
        "        guard AorusInterfaceV2Run.isEnabled, self.rightButtons.count == 1, case let .node(node) = self.rightButtons[0].content, node is AorusGlasslessNavigationNode else {\n"
        "            return false\n"
        "        }\n"
        "        return true\n"
        "    }\n"
        "}\n"
    )
    content_path.write_text(text, encoding="utf-8")

    # The chat's avatar is the one lone node that stands on the bar without glass.
    avatar_path = tg / "submodules/TelegramUI/Components/Chat/ChatAvatarNavigationNode/Sources/ChatAvatarNavigationNode.swift"
    avatar = _read(avatar_path, "ChatAvatarNavigationNode.swift")
    if "AorusGlasslessNavigationNode" not in avatar:
        avatar = avatar.rstrip("\n") + "\n\n// AorusGram: stands on the bar without a pane of glass under Interface 2.0.\nextension ChatAvatarNavigationNode: AorusGlasslessNavigationNode {\n}\n"
        avatar_path.write_text(avatar, encoding="utf-8")

    bar = sources / "NavigationBarComponent.swift"
    text = _read(bar, "NavigationBarComponent.swift")
    text = _replace_once(
        text,
        "    /// The tint the last layout gave the glass.\n"
        "    var appliedTint: NavigationBarComponent.Button.Tint = .generic\n",
        "    /// The tint the last layout gave the glass.\n"
        "    var appliedTint: NavigationBarComponent.Button.Tint = .generic\n"
        "    /// AorusGram: the pill holds a lone screen node shown without glass (Interface 2.0).\n"
        "    var aorusGlassless = false\n",
        "glassless pill state",
    )
    text = _replace_once(
        text,
        "                rightPillTargets.append((slot, frame, tint))\n",
        "                rightPillTargets.append((slot, frame, tint))\n"
        "                // AorusGram: a lone avatar has no glass under Interface 2.0. Its pill keeps a\n"
        "                // pane, never shown, so the avatar has the host, the frame and the context menu\n"
        "                // source it always had; no in-place morph draws one for it either.\n"
        "                pill.aorusGlassless = slot == 0 && rightPillMetrics.count == 1 && secondaryPills == nil && (component.primaryContent?.aorusGlasslessRightNode ?? false)\n"
        "                if pill.aorusGlassless {\n"
        "                    let aorusBackground: GlassContextExtractableContainer\n"
        "                    var aorusTransition = transition\n"
        "                    if let current = pill.background {\n"
        "                        aorusBackground = current\n"
        "                    } else {\n"
        "                        aorusTransition = aorusTransition.withAnimation(.none)\n"
        "                        aorusBackground = GlassContextExtractableContainer()\n"
        "                        pill.background = aorusBackground\n"
        "                        self.addSubview(aorusBackground)\n"
        "                    }\n"
        "                    if pill.itemsContainer.superview !== aorusBackground.contentView {\n"
        "                        aorusBackground.contentView.addSubview(pill.itemsContainer)\n"
        "                    }\n"
        "                    aorusTransition.setFrame(view: aorusBackground, frame: frame)\n"
        "                    aorusBackground.update(size: frame.size, cornerRadius: frame.height * 0.5, isDark: isDark, tintColor: tintColor, isInteractive: true, isVisible: false, transition: aorusTransition)\n"
        "                    aorusTransition.setFrame(view: pill.itemsContainer, frame: CGRect(origin: CGPoint(), size: frame.size))\n"
        "                    aorusBackground.morphsIntoContextMenu = false\n"
        "                    continue\n"
        "                }\n",
        "glassless chat avatar pill",
    )
    text = _replace_once(
        text,
        "            for container in containers {\n"
        "                if self.plattersDetached || (self.isLeftCapsuleLent && container === self.leftButtonsBackgroundContainer) {\n",
        "            for container in containers {\n"
        "                // AorusGram: a pill without glass stays with its bar through a transition, which draws\n"
        "                // no capsule for it: the avatar rides its screen beside the name.\n"
        "                let aorusKept = self.rightPills.contains(where: { $0.aorusGlassless && $0.background === container })\n"
        "                if (self.plattersDetached && !aorusKept) || (self.isLeftCapsuleLent && container === self.leftButtonsBackgroundContainer) {\n",
        "glassless pill stays in its bar",
    )
    bar.write_text(text, encoding="utf-8")

    renderer = tg / "submodules/TelegramUI/Components/NavigationBarNode/Sources/NavigationBarTransitionRenderer.swift"
    text = _read(renderer, "NavigationBarTransitionRenderer.swift")
    text = _replace_once(
        text,
        "        var bottomContent = navigationBarTransitionCapsuleContent(bottomState)\n",
        "        var bottomContent = aorusWithoutGlasslessPill(navigationBarTransitionCapsuleContent(bottomState))\n",
        "glassless pill out of the bottom capsules",
    )
    text = _replace_once(
        text,
        "        let topContent = navigationBarTransitionCapsuleContent(topState)\n",
        "        let topContent = aorusWithoutGlasslessPill(navigationBarTransitionCapsuleContent(topState))\n",
        "glassless pill out of the top capsules",
    )
    text = text.rstrip("\n") + "\n\n" + (
        "/// AorusGram: a content's capsules without a pill Interface 2.0 shows without glass; its node stays\n"
        "/// in its own bar for the transition.\n"
        "private func aorusWithoutGlasslessPill(_ content: NavigationBarComponent.Content) -> NavigationBarComponent.Content {\n"
        "    guard content.aorusGlasslessRightNode else {\n"
        "        return content\n"
        "    }\n"
        "    return NavigationBarComponent.Content(title: content.title, back: content.back, leftButton: content.leftButton, rightButtons: [], backPressed: content.backPressed, badge: content.badge, backContextAction: content.backContextAction)\n"
        "}\n"
    )
    renderer.write_text(text, encoding="utf-8")
    print("InterfaceV2: hid the chat avatar tablet")


def _patch_legacy_menu_glass(tg: Path) -> None:
    """Give the old-style tap menu the real material, the one a username in a profile opens.

    Telegram has two context menus. The one a long press opens is ContextControllerImpl, which is
    already glass on iOS 26. The one a *tap* on a username, a phone number or a link opens is the
    older ContextMenuNode, and it paints a flat 0x2f2f2f rectangle -- which under Interface 2.0 is
    the one obviously opaque panel left on the profile.

    Both halves of it are already written. The container takes an isBlurred flag that swaps its
    fill for an effect view, and every row takes the same flag and swaps its opaque grey for a
    translucent highlight; nothing else in either class depends on it. So this pass turns that flag
    on and upgrades the effect behind it from UIBlurEffect to UIGlassEffect, leaving the arrow, the
    mask that cuts it, the paging and the layout exactly as they were.
    """
    container = tg / "submodules/Display/Source/ContextMenuContainerNode.swift"
    text = _read(container, "ContextMenuContainerNode.swift")
    if "aorusGlassMenu" in text:
        print("InterfaceV2: legacy menu container already glass")
    else:
        text = _replace_once(
            text,
            "        if isBlurred {\n"
            "            let effectView = UIVisualEffectView(effect: UIBlurEffect(style: isDark ? .dark : .light))\n"
            "            self.containerNode.view.addSubview(effectView)\n"
            "            self.effectView = effectView\n"
            "        } else {\n",
            "        if isBlurred {\n"
            "            // AorusGram: the system material under Interface 2.0, the stock blur before\n"
            "            // it and on anything older than iOS 26. The corner radius matches the one the\n"
            "            // mask below cuts, so the glass edge lands on the shape that is actually\n"
            "            // visible; the arrow keeps its own edge from the mask.\n"
            "            let aorusGlassMenu = AorusInterfaceV2Run.isEnabled\n"
            "            let effectView: UIVisualEffectView\n"
            "            if #available(iOS 26.0, *), aorusGlassMenu {\n"
            "                effectView = UIVisualEffectView(effect: UIGlassEffect(style: .regular))\n"
            "                effectView.cornerConfiguration = .corners(radius: UICornerRadius(floatLiteral: 10.0))\n"
            "                // The glass takes the menu's side, as its text does: a tooltip and a tap\n"
            "                // menu are dark with white text in both themes, and glass left to the\n"
            "                // screen's own style went light under that white text in the light one.\n"
            "                effectView.overrideUserInterfaceStyle = isDark ? .dark : .light\n"
            "            } else {\n"
            "                effectView = UIVisualEffectView(effect: UIBlurEffect(style: isDark ? .dark : .light))\n"
            "            }\n"
            "            self.containerNode.view.addSubview(effectView)\n"
            "            self.effectView = effectView\n"
            "        } else {\n",
            "legacy menu container glass",
        )
        container.write_text(text, encoding="utf-8")
        print("InterfaceV2: made the legacy menu container glass")

    node = tg / "submodules/TelegramUI/Components/ContextMenuScreen/Sources/ContextMenuNode.swift"
    text = _read(node, "ContextMenuNode.swift")
    if "aorusBlurredMenu" in text:
        print("InterfaceV2: legacy menu already blurred")
        return
    # A separate name rather than shadowing the parameter: the flag has to reach the container and
    # every row, and a local of the same name as the argument is the kind of thing that reads as a
    # typo in review.
    text = _replace_once(
        text,
        "        self.blurred = blurred\n"
        "        self.isDark = isDark\n",
        "        // AorusGram: a tap menu is glass under Interface 2.0, the same as the long-press one\n"
        "        // has been since iOS 26. One flag, because the container and the rows both already\n"
        "        // take it.\n"
        "        let aorusBlurredMenu = blurred || AorusInterfaceV2Run.isEnabled\n"
        "        self.blurred = aorusBlurredMenu\n"
        "        self.isDark = isDark\n",
        "legacy menu blurred flag",
    )
    text = _replace_once(
        text,
        "        self.containerNode = ContextMenuContainerNode(isBlurred: blurred, isDark: isDark)\n",
        "        self.containerNode = ContextMenuContainerNode(isBlurred: aorusBlurredMenu, isDark: isDark)\n",
        "legacy menu container flag",
    )
    text = _replace_once(
        text,
        "            return ContextMenuActionNode(action: action, blurred: blurred, isDark: isDark)\n",
        "            return ContextMenuActionNode(action: action, blurred: aorusBlurredMenu, isDark: isDark)\n",
        "legacy menu action flag",
    )
    # Rasterizing the fade is a group-opacity optimisation from when this menu was a flat grey
    # rectangle. Flattening a UIVisualEffectView into a bitmap is how a material comes out as a grey
    # slab for the length of the animation, so a menu that is blurred at all now skips it -- the
    # existing dark case already did, and the light one only ever rasterized a blur.
    for _ in range(2):
        text = _replace_once(
            text,
            "        if !(self.blurred && self.isDark) {\n",
            "        if !self.blurred {\n",
            "legacy menu fade rasterization",
        )
    node.write_text(text, encoding="utf-8")
    print("InterfaceV2: made the legacy menu rows translucent")


_TAP_MENU_SWIFT = '''
// MARK: - AorusGram Interface 2.0

// The five menus a *tap* opens in a profile -- on a birthday, a bio, a phone number, a username, a
// business address -- are the last ones in the app built on ContextMenuNode, and next to the system
// menu a long press brings up on the very same rows they read as a panel from an older version of
// iOS. Under Interface 2.0 they are presented through the controller everything else uses, so they
// arrive in the same material, with the same rows and the same dismissal. Answering false leaves
// the caller to present the old menu exactly as it always did.
//
// The anchor is a point and not a view: sourceRect is the rect of the one username that was tapped
// inside a row that may list several of them, and a reference source can only be handed a view.
extension PeerInfoScreenNode {
    func aorusPresentTapMenu(actions: [ContextMenuAction], sourceNode: ASDisplayNode, sourceRect: CGRect?) -> Bool {
        guard AorusGlassPane.isEnabled, let controller = self.controller else {
            return false
        }
        let strings = self.presentationData.strings
        var items: [ContextMenuItem] = []
        for action in actions {
            let title: String
            switch action.content {
            case let .text(text, _):
                title = text
            case let .textWithIcon(text, _):
                title = text
            case let .textWithSubtitleAndIcon(text, _, _):
                title = text
            case .icon:
                // An action carrying a picture in place of a title has nothing to put in a list
                // row. No caller here makes one; if one ever does, the old menu draws it correctly.
                return false
            }
            // Copy and Translate are the only two titles these five menus ever carry. Reading the
            // icon off the string is what lets the rows keep the glyphs every other menu shows.
            let iconName: String?
            if title == strings.Conversation_ContextMenuCopy {
                iconName = "Chat/Context Menu/Copy"
            } else if title == strings.Conversation_ContextMenuTranslate {
                iconName = "Chat/Context Menu/Translate"
            } else {
                iconName = nil
            }
            let performAction = action.action
            items.append(.action(ContextMenuActionItem(text: title, icon: { theme in
                guard let iconName else {
                    return nil
                }
                return generateTintedImage(image: UIImage(bundleImageName: iconName), color: theme.contextMenu.primaryColor)
            }, action: { c, _ in
                c?.dismiss {
                    performAction()
                }
            })))
        }
        if items.isEmpty {
            return false
        }
        // The left edge and the bottom of the tapped text, in the window's own coordinates: a
        // location source lays the menu out downwards from its left edge, which is where the old
        // menu opened too.
        let anchorRect = sourceRect ?? sourceNode.bounds
        let location = sourceNode.view.convert(CGPoint(x: anchorRect.minX, y: anchorRect.maxY), to: nil)
        let contextController = makeContextController(
            presentationData: self.presentationData.withUpdated(theme: self.presentationData.theme.aorusGlassProfileTheme),
            source: .location(AorusTapMenuLocationSource(location: location)),
            items: .single(ContextController.Items(content: .list(items))),
            gesture: nil
        )
        controller.present(contextController, in: .window(.root))
        return true
    }
}

private final class AorusTapMenuLocationSource: ContextLocationContentSource {
    private let location: CGPoint

    init(location: CGPoint) {
        self.location = location
    }

    func transitionInfo() -> ContextControllerLocationViewInfo? {
        return ContextControllerLocationViewInfo(location: self.location, contentAreaInScreenSpace: UIScreen.main.bounds)
    }
}
'''


def _legacy_tap_present(indent: str) -> str:
    """The present block all five branches end on, byte for byte, at whatever depth it sits."""
    return (
        indent + "controller.present(contextMenuController, in: .window(.root), with: ContextMenuControllerPresentationArguments(sourceNodeAndRect: { [weak self, weak sourceNode] in\n"
        + indent + "    if let controller = self?.controller, let sourceNode = sourceNode {\n"
        + indent + "        var rect = sourceNode.bounds.insetBy(dx: 0.0, dy: 2.0)\n"
        + indent + "        if let sourceRect = sourceRect {\n"
        + indent + "            rect = sourceRect.insetBy(dx: 0.0, dy: 2.0)\n"
        + indent + "        }\n"
        + indent + "        return (sourceNode, rect, controller.displayNode, controller.view.bounds)\n"
        + indent + "    } else {\n"
        + indent + "        return nil\n"
        + indent + "    }\n"
        + indent + "}))\n"
    )


def _glass_tap_present(indent: str, call: str, actions: str) -> str:
    return (
        indent + "// AorusGram: the glass menu under Interface 2.0, the old panel without it.\n"
        + indent + "if " + call + " {\n"
        + indent + "    let contextMenuController = makeContextMenuController(actions: " + actions + ")\n"
        + _legacy_tap_present(indent + "    ")
        + indent + "}\n"
    )


def _patch_profile_tap_menu_glass(tg: Path) -> None:
    """Send the profile's tap menus through the system context controller.

    The container and the rows of the old menu were taught the material in the pass above, and it
    is still the right fix for the menus elsewhere in the app that use it. In a profile it is not
    enough: what a username opens there sits inches from the long-press menu on the same row, and
    side by side the difference in shape, in the arrow and in the spring is the whole complaint.
    So these five present the real thing instead.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreenOpenPeerInfoContextMenu.swift"
    text = _read(path, "PeerInfoScreenOpenPeerInfoContextMenu.swift")
    if "aorusPresentTapMenu" in text:
        print("InterfaceV2: profile tap menus already glass")
        return

    text = _replace_once(
        text,
        "import AsyncDisplayKit\nimport UndoUI\n",
        "import AsyncDisplayKit\nimport ContextUI\nimport TelegramPresentationData\nimport UndoUI\n",
        "profile tap menu imports",
    )

    # A birthday, a bio and a business address build their actions into a local first. The bio does
    # it inside a `[weak self]` closure, so there self is an optional and the call has to be one.
    #
    # Deepest first: each of these keeps the old menu nested one level inside the new branch, which
    # leaves a second copy of the block four spaces further in. Working outwards means that copy is
    # always deeper than anything still to be matched -- run the other way round and the bio's
    # pattern finds the birthday's leftovers instead of the bio.
    for indent, call, label in (
        (" " * 20, "self?.aorusPresentTapMenu(actions: actions, sourceNode: sourceNode, sourceRect: sourceRect) != true", "bio"),
        (" " * 16, "!self.aorusPresentTapMenu(actions: actions, sourceNode: sourceNode, sourceRect: sourceRect)", "birthday"),
        (" " * 12, "!self.aorusPresentTapMenu(actions: actions, sourceNode: sourceNode, sourceRect: sourceRect)", "business address"),
    ):
        text = _replace_once(
            text,
            indent + "let contextMenuController = makeContextMenuController(actions: actions)\n" + _legacy_tap_present(indent),
            _glass_tap_present(indent, call, "actions"),
            f"profile tap menu ({label})",
        )

    # A phone number and a username pass their one action straight into the call. Naming the array
    # is what lets both menus read it, and both branches are the same two lines.
    for label in ("phone", "username"):
        text = _replace_once(
            text,
            "            let contextMenuController = makeContextMenuController(actions: [ContextMenuAction(content: .text(title: self.presentationData.strings.Conversation_ContextMenuCopy, accessibilityLabel: self.presentationData.strings.Conversation_ContextMenuCopy), action: { [weak self] in\n",
            "            let aorusTapActions: [ContextMenuAction] = [ContextMenuAction(content: .text(title: self.presentationData.strings.Conversation_ContextMenuCopy, accessibilityLabel: self.presentationData.strings.Conversation_ContextMenuCopy), action: { [weak self] in\n",
            f"profile tap menu actions ({label})",
        )
    for label in ("phone", "username"):
        text = _replace_once(
            text,
            "            })])\n" + _legacy_tap_present(" " * 12),
            "            })]\n"
            + _glass_tap_present(
                " " * 12,
                "!self.aorusPresentTapMenu(actions: aorusTapActions, sourceNode: sourceNode, sourceRect: sourceRect)",
                "aorusTapActions",
            ),
            f"profile tap menu ({label})",
        )

    path.write_text(text + _TAP_MENU_SWIFT, encoding="utf-8")
    print("InterfaceV2: made the profile tap menus glass")


_PROXY_ORDER_SWIFT = '''    /// Ordering by one number per case instead of a switch over every pair of them.
    ///
    /// Upstream compared each case against all the others, which means four new cases would have
    /// meant a new arm inside each of the seven existing ones -- seven places to get wrong, and a
    /// comparison that disagrees with itself sorts a list into nonsense. One number per case says
    /// the same thing once. Servers keep their own relative order because a server's index is added
    /// to its base, and the three trailing rows are parked far above any list of servers.
    private var sortIndex: Int {
        switch self {
            case .aorusHeader:
                return 0
            case .aorusBypass:
                return 1
            case .aorusDiagnostics:
                return 2
            case .aorusInfo:
                return 3
            case let .aorusUserVPN(_, row):
                // Every new block sorts by the row's own index, offset to sit between the saved
                // proxies and the three rows upstream keeps at the bottom -- which is where the
                // configurations belong: under the proxies, above "Поделиться списком".
                return 2000000 + row.sortIndex
            case .enabled:
                return 5
            case .serversHeader:
                return 6
            case .addServer:
                return 7
            case let .server(index, _, _, _, _, _, _, _):
                return 1000 + index
            case .shareProxyList:
                return 10000000
            case .useForCalls:
                return 10000001
            case .useForCallsInfo:
                return 10000002
        }
    }

    static func <(lhs: ProxySettingsControllerEntry, rhs: ProxySettingsControllerEntry) -> Bool {
        return lhs.sortIndex < rhs.sortIndex
    }
'''


def _patch_switch_item_leading_icon(tg: Path) -> None:
    """A leading glyph that lines up with the title rather than with the two-line block, and turns.

    Upstream centres a switch row's icon on the whole content block: with a status line present its
    centre lands on the gap between title and status, which is right for a settings glyph that
    stands for the row, and wrong for a *status* glyph that stands for the title beside it -- it
    reads as crooked, roughly half the status line's height low.

    The second half is the turning. A row whose status is "connecting" needs the same indefinite
    spinner the rest of Telegram uses, and the row already has an icon slot in exactly the right
    place; giving that slot Telegram's own rotation is a great deal less invasive than threading an
    `ActivityIndicator` subnode through the item's layout. The animation is upstream's to the
    parameter: `transform.rotation.z` from 0 to 2*pi, half a second, linear, forever.

    So both halves are opt-in and nothing else moves: two defaulted parameters, false everywhere
    they are not asked for, and the only branches they add are the ones they ask for. Rows without a
    status line are untouched either way, since with `text == nil` upstream already centres on the
    row.
    """
    path = tg / "submodules/ItemListUI/Sources/Items/ItemListSwitchItem.swift"
    text = _read(path, "ItemListSwitchItem.swift")
    if "aorusIconAlignsWithTitle" in text:
        print("InterfaceV2: switch item leading icon already applied")
        return

    text = _replace_once(
        text,
        "    let icon: UIImage?\n"
        "    let title: String\n",
        "    let icon: UIImage?\n"
        "    // AorusGram: put `icon` on the title's line instead of the content block's centre.\n"
        "    let aorusIconAlignsWithTitle: Bool\n"
        "    // AorusGram: turn `icon` the way an indefinite activity indicator turns.\n"
        "    let aorusIconSpins: Bool\n"
        "    let title: String\n",
        "switch item icon alignment property",
    )
    text = _replace_once(
        text,
        "icon: UIImage? = nil, title: String,",
        "icon: UIImage? = nil, aorusIconAlignsWithTitle: Bool = false, aorusIconSpins: Bool = false, title: String,",
        "switch item icon alignment parameter",
    )
    text = _replace_once(
        text,
        "        self.icon = icon\n"
        "        self.title = title\n",
        "        self.icon = icon\n"
        "        self.aorusIconAlignsWithTitle = aorusIconAlignsWithTitle\n"
        "        self.aorusIconSpins = aorusIconSpins\n"
        "        self.title = title\n",
        "switch item icon alignment assignment",
    )
    text = _replace_once(
        text,
        "    private let iconNode: ASImageNode\n",
        "    private let iconNode: ASImageNode\n"
        "    // AorusGram: dedicated layer for the connecting spinner so `iconNode` (cross/check)\n"
        "    // never carries a rotation animation or non-identity transform under any lifecycle race.\n"
        "    private var aorusSpinnerNode: ASImageNode?\n",
        "switch item dedicated spinner node property",
    )
    # The title sits at `topInset + 1.0` and is `titleLayout.size.height` tall, so this is its
    # centre less half the glyph -- clamped, because a glyph taller than the title would otherwise
    # be asked to start above the row.
    text = _replace_once(
        text,
        "                    if let icon = item.icon {\n"
        "                        var iconTransition = transition\n"
        "                        if strongSelf.iconNode.supernode == nil {\n"
        "                            iconTransition = .immediate\n"
        "                            strongSelf.addSubnode(strongSelf.iconNode)\n"
        "                        }\n"
        "                        if updateIcon {\n"
        "                            strongSelf.iconNode.image = icon\n"
        "                        }\n"
        "                        let iconY: CGFloat\n"
        "                        if item.text == nil {\n"
        "                            iconY = floor((layout.contentSize.height - icon.size.height) / 2.0)\n"
        "                        } else {\n"
        "                            iconY = max(0.0, floor(topInset + titleLayout.size.height + 1.0 - icon.size.height * 0.5))\n"
        "                        }\n"
        "                        iconTransition.updateFrame(node: strongSelf.iconNode, frame: CGRect(origin: CGPoint(x: params.leftInset + floor((leftInset - params.leftInset - icon.size.width) / 2.0), y: iconY), size: icon.size))\n"
        "                    } else if strongSelf.iconNode.supernode != nil {\n"
        "                        strongSelf.iconNode.image = nil\n"
        "                        strongSelf.iconNode.removeFromSupernode()\n"
        "                    }\n",
        "                    if let icon = item.icon {\n"
        "                        let iconY: CGFloat\n"
        "                        if item.text == nil {\n"
        "                            iconY = floor((layout.contentSize.height - icon.size.height) / 2.0)\n"
        "                        } else if item.aorusIconAlignsWithTitle {\n"
        "                            iconY = max(0.0, floor(topInset + 1.0 + (titleLayout.size.height - icon.size.height) / 2.0))\n"
        "                        } else {\n"
        "                            iconY = max(0.0, floor(topInset + titleLayout.size.height + 1.0 - icon.size.height * 0.5))\n"
        "                        }\n"
        "                        let iconFrame = CGRect(origin: CGPoint(x: params.leftInset + floor((leftInset - params.leftInset - icon.size.width) / 2.0), y: iconY), size: icon.size)\n"
        "                        if item.aorusIconSpins {\n"
        "                            if strongSelf.iconNode.supernode != nil {\n"
        "                                strongSelf.iconNode.layer.removeAnimation(forKey: \"aorusIconRotation\")\n"
        "                                strongSelf.iconNode.layer.transform = CATransform3DIdentity\n"
        "                                strongSelf.iconNode.isHidden = true\n"
        "                                strongSelf.iconNode.image = nil\n"
        "                            }\n"
        "                            strongSelf.aorusUpdateSpinner(image: icon, frame: iconFrame)\n"
        "                        } else {\n"
        "                            strongSelf.aorusStopSpinner()\n"
        "                            var iconTransition = transition\n"
        "                            if strongSelf.iconNode.supernode == nil {\n"
        "                                iconTransition = .immediate\n"
        "                                strongSelf.addSubnode(strongSelf.iconNode)\n"
        "                            }\n"
        "                            if strongSelf.iconNode.isHidden {\n"
        "                                iconTransition = .immediate\n"
        "                                strongSelf.iconNode.isHidden = false\n"
        "                            }\n"
        "                            strongSelf.iconNode.layer.removeAnimation(forKey: \"aorusIconRotation\")\n"
        "                            strongSelf.iconNode.layer.transform = CATransform3DIdentity\n"
        "                            if updateIcon || strongSelf.iconNode.image !== icon {\n"
        "                                strongSelf.iconNode.image = icon\n"
        "                            }\n"
        "                            iconTransition.updateFrame(node: strongSelf.iconNode, frame: iconFrame)\n"
        "                        }\n"
        "                    } else {\n"
        "                        strongSelf.aorusStopSpinner()\n"
        "                        if strongSelf.iconNode.supernode != nil {\n"
        "                            strongSelf.iconNode.layer.removeAnimation(forKey: \"aorusIconRotation\")\n"
        "                            strongSelf.iconNode.layer.transform = CATransform3DIdentity\n"
        "                            strongSelf.iconNode.isHidden = false\n"
        "                            strongSelf.iconNode.image = nil\n"
        "                            strongSelf.iconNode.removeFromSupernode()\n"
        "                        }\n"
        "                    }\n",
        "switch item icon layout and isolated spinner",
    )
    # After didLoad, on the gesture's line and the end of the method: 13.2 hides the switch from
    # VoiceOver between the two lines this used to span.
    text = _replace_once(
        text,
        "        self.switchGestureNode.view.addGestureRecognizer(UITapGestureRecognizer(target: self, action: #selector(self.tapGesture(_:))))\n"
        "    }\n",
        "        self.switchGestureNode.view.addGestureRecognizer(UITapGestureRecognizer(target: self, action: #selector(self.tapGesture(_:))))\n"
        "    }\n"
        + _SWITCH_ITEM_ICON_SWIFT,
        "switch item icon reconcile",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: switch item leading icon aligned with title")


_SWITCH_ITEM_ICON_SWIFT = '''
    /// Isolated spinning indicator layer. Because `iconNode` itself is never rotated, a static
    /// glyph (cross or checkmark) can never inherit a leftover rotation animation or crooked
    /// transform across navigation, hierarchy re-entry, or list node updates.
    private func aorusUpdateSpinner(image: UIImage, frame: CGRect) {
        let spinner: ASImageNode
        if let existing = self.aorusSpinnerNode {
            spinner = existing
        } else {
            let node = ASImageNode()
            node.isLayerBacked = true
            node.displaysAsynchronously = false
            self.addSubnode(node)
            self.aorusSpinnerNode = node
            spinner = node
        }
        if spinner.supernode == nil {
            self.addSubnode(spinner)
        }
        if spinner.image !== image {
            spinner.image = image
        }
        // Position via bounds + position rather than `frame`, which is undefined while rotated.
        spinner.bounds = CGRect(origin: CGPoint(), size: frame.size)
        spinner.position = CGPoint(x: frame.midX, y: frame.midY)
        self.aorusEnsureSpinnerRotation(on: spinner)
    }

    private func aorusEnsureSpinnerRotation(on spinner: ASImageNode) {
        guard spinner.layer.animation(forKey: "aorusIconRotation") == nil else {
            return
        }
        spinner.layer.transform = CATransform3DIdentity
        let rotation = CABasicAnimation(keyPath: "transform.rotation.z")
        rotation.fromValue = NSNumber(value: Float(0.0))
        rotation.toValue = NSNumber(value: Float.pi * 2.0)
        rotation.duration = 0.5
        rotation.timingFunction = CAMediaTimingFunction(name: CAMediaTimingFunctionName.linear)
        rotation.repeatCount = Float.infinity
        spinner.layer.add(rotation, forKey: "aorusIconRotation")
    }

    private func aorusStopSpinner() {
        guard let spinner = self.aorusSpinnerNode else {
            return
        }
        spinner.layer.removeAnimation(forKey: "aorusIconRotation")
        spinner.layer.transform = CATransform3DIdentity
        spinner.image = nil
        spinner.removeFromSupernode()
        self.aorusSpinnerNode = nil
    }

    private func aorusReconcileIcon() {
        self.iconNode.layer.removeAnimation(forKey: "aorusIconRotation")
        self.iconNode.layer.transform = CATransform3DIdentity
        if let item = self.item, item.aorusIconSpins, let icon = item.icon {
            self.iconNode.isHidden = true
            self.iconNode.image = nil
            if let spinner = self.aorusSpinnerNode {
                if spinner.image !== icon {
                    spinner.image = icon
                }
                self.aorusEnsureSpinnerRotation(on: spinner)
            }
        } else {
            self.aorusStopSpinner()
            if let item = self.item, let icon = item.icon {
                if self.iconNode.supernode == nil {
                    self.addSubnode(self.iconNode)
                }
                self.iconNode.isHidden = false
                if self.iconNode.image !== icon {
                    self.iconNode.image = icon
                }
            }
        }
    }

    override public func willEnterHierarchy() {
        super.willEnterHierarchy()

        self.aorusReconcileIcon()
    }

    override public func didExitHierarchy() {
        super.didExitHierarchy()

        self.aorusSpinnerNode?.layer.removeAnimation(forKey: "aorusIconRotation")
    }
'''


def _patch_proxy_connection_section(tg: Path) -> None:
    """AorusGram's own transport, on Telegram's own Proxy screen.

    Two switches. One decides whether this client carries a tunnel at all; the other whether calls
    go through it instead of straight out. They belong on this screen rather than on a screen of
    ours: it is where a user goes when a connection will not come up, and the rest of it is already
    about that. Under them, in the same block, "Диагностика прокси" opens the tunnel's diagnostics;
    the AorusGram screen links here as "Настройки соединения".

    Under the saved proxies come the user's own VLESS configurations -- a switch that hands this
    client's transport to them, the configurations themselves with a "+" row that imports whatever
    is on the clipboard, each with its own servers under it.

    The rows themselves, the state signals and the support-chat jump live in AorusGramUI, in
    AorusConnectionSection.swift and AorusUserVPNSection.swift. What is added here is five entries
    -- five for the connection block, one carrying every row of the configuration blocks -- their
    place in the order, and the closures behind them. Nothing upstream draws is changed, and with
    the switches left alone the screen behaves exactly as it shipped.
    """
    path = tg / "submodules/SettingsUI/Sources/Data and Storage/ProxyListSettingsController.swift"
    text = _read(path, "ProxyListSettingsController.swift")
    if "aorusConnectionSwitchItem" in text:
        print("InterfaceV2: proxy connection section already applied")
        return

    text = _replace_once(
        text,
        "import ShareController\nimport UrlEscaping\n",
        "import ShareController\nimport UrlEscaping\nimport AorusGramUI\n",
        "proxy list imports",
    )

    # The three halves of the arguments object: fields, init parameters, assignments.
    text = _replace_once(
        text,
        "    let shareProxyList: () -> Void\n",
        "    let shareProxyList: () -> Void\n"
        "    // The context is what the caption's tappable link needs; the second entry point can be\n"
        "    // built without one, and the block is then left out rather than drawn half-working.\n"
        "    let aorusContext: AccountContext?\n"
        "    let aorusToggleBypass: (Bool) -> Void\n"
        "    let aorusOpenDiagnostics: () -> Void\n"
        "    let aorusOpenSupport: () -> Void\n"
        "    // The user's own VLESS configurations. Three closures and no more: everything that is\n"
        "    // a mutation goes straight to AorusGramUI's own free functions, and only what needs\n"
        "    // this controller -- a screen to present on, a stack to push on -- comes through here.\n"
        "    let aorusPresent: (ViewController) -> Void\n"
        "    let aorusOpenUserVPNConfig: (String) -> Void\n"
        "    let aorusAddUserVPNConfig: () -> Void\n",
        "proxy arguments fields",
    )
    text = _replace_once(
        text,
        "toggleUseForCalls: @escaping (Bool) -> Void, shareProxyList: @escaping () -> Void) {\n",
        "toggleUseForCalls: @escaping (Bool) -> Void, shareProxyList: @escaping () -> Void, "
        "aorusContext: AccountContext?, aorusToggleBypass: @escaping (Bool) -> Void, "
        "aorusOpenDiagnostics: @escaping () -> Void, "
        "aorusOpenSupport: @escaping () -> Void, "
        "aorusPresent: @escaping (ViewController) -> Void, "
        "aorusOpenUserVPNConfig: @escaping (String) -> Void, "
        "aorusAddUserVPNConfig: @escaping () -> Void) {\n",
        "proxy arguments init",
    )
    text = _replace_once(
        text,
        "        self.shareProxyList = shareProxyList\n",
        "        self.shareProxyList = shareProxyList\n"
        "        self.aorusContext = aorusContext\n"
        "        self.aorusToggleBypass = aorusToggleBypass\n"
        "        self.aorusOpenDiagnostics = aorusOpenDiagnostics\n"
        "        self.aorusOpenSupport = aorusOpenSupport\n"
        "        self.aorusPresent = aorusPresent\n"
        "        self.aorusOpenUserVPNConfig = aorusOpenUserVPNConfig\n"
        "        self.aorusAddUserVPNConfig = aorusAddUserVPNConfig\n",
        "proxy arguments assignments",
    )

    text = _replace_once(
        text,
        "private enum ProxySettingsControllerSection: Int32 {\n    case enabled\n",
        "private enum ProxySettingsControllerSection: Int32 {\n"
        "    case aorusConnection\n"
        "    // The switch, then a block per configuration -- its card, its traffic and its own\n"
        "    // servers -- and the button and caption under all of them. Two of the three names are\n"
        "    // bases the per-configuration and footer ids are offset from, not single sections.\n"
        "    case aorusUserVPNToggle\n"
        "    case aorusUserVPNConfigs\n"
        "    case aorusUserVPNServers\n"
        "    case enabled\n",
        "proxy section enum",
    )

    text = _replace_once(
        text,
        "private enum ProxySettingsControllerEntry: ItemListNodeEntry {\n"
        "    case enabled(PresentationTheme, String, Bool, Bool)\n",
        "private enum ProxySettingsControllerEntry: ItemListNodeEntry {\n"
        "    case aorusHeader(PresentationTheme, String)\n"
        "    case aorusBypass(PresentationTheme, String, String?, AorusConnectionIndicator, Bool)\n"
        "    case aorusDiagnostics(PresentationTheme, String)\n"
        "    case aorusInfo(PresentationTheme, String, String)\n"
        "    // One case for both new blocks: what the rows are, in what order and what a tap does\n"
        "    // are decided in AorusGramUI, so a change to the VPN screen is a change to one module.\n"
        "    case aorusUserVPN(PresentationTheme, AorusUserVPNRow)\n"
        "    case enabled(PresentationTheme, String, Bool, Bool)\n",
        "proxy entry cases",
    )

    text = _replace_once(
        text,
        "            case .enabled:\n"
        "                return ProxySettingsControllerSection.enabled.rawValue\n",
        "            case .aorusHeader, .aorusBypass, .aorusDiagnostics, .aorusInfo:\n"
        "                return ProxySettingsControllerSection.aorusConnection.rawValue\n"
        "            case let .aorusUserVPN(_, row):\n"
        "                switch row.section {\n"
        "                    case .toggle:\n"
        "                        return ProxySettingsControllerSection.aorusUserVPNToggle.rawValue\n"
        "                    case let .config(index):\n"
        "                        // One block per configuration: a card, its traffic and its own\n"
        "                        // servers read as one thing, and two lists of the same kind of row\n"
        "                        // never end up next to each other. Offset past every section id on\n"
        "                        // this screen, and clamped so a pathological number of imports\n"
        "                        // merges the tail of the list into one block instead of colliding\n"
        "                        // with the caption below it.\n"
        "                        return ProxySettingsControllerSection.aorusUserVPNConfigs.rawValue + 1000 + Int32(min(index, 1900))\n"
        "                    case .footer:\n"
        "                        return ProxySettingsControllerSection.aorusUserVPNServers.rawValue + 5000\n"
        "                }\n"
        "            case .enabled:\n"
        "                return ProxySettingsControllerSection.enabled.rawValue\n",
        "proxy entry section",
    )

    # Well clear of upstream's 0...5 so a row added upstream cannot collide with one of these.
    text = _replace_once(
        text,
        "            case .enabled:\n                return .index(0)\n",
        "            case .aorusHeader:\n"
        "                return .index(20)\n"
        "            case .aorusBypass:\n"
        "                return .index(21)\n"
        "            case .aorusDiagnostics:\n"
        "                return .index(24)\n"
        "            case .aorusInfo:\n"
        "                return .index(23)\n"
        "            case let .aorusUserVPN(_, row):\n"
        "                // The row's own index is unique across both blocks, so it is the stable id\n"
        "                // as well as the order -- offset past every id on this screen.\n"
        "                return .index(2000000 + row.sortIndex)\n"
        "            case .enabled:\n"
        "                return .index(0)\n",
        "proxy entry stable id",
    )

    text = _replace_once(
        text,
        "        switch lhs {\n"
        "            case let .enabled(lhsTheme, lhsText, lhsValue, lhsCreatesNew):\n",
        "        switch lhs {\n"
        "            case let .aorusHeader(lhsTheme, lhsText):\n"
        "                if case let .aorusHeader(rhsTheme, rhsText) = rhs, lhsTheme === rhsTheme, "
        "lhsText == rhsText {\n"
        "                    return true\n"
        "                } else {\n"
        "                    return false\n"
        "                }\n"
        "            case let .aorusBypass(lhsTheme, lhsText, lhsStatus, lhsIndicator, lhsValue):\n"
        "                if case let .aorusBypass(rhsTheme, rhsText, rhsStatus, rhsIndicator, rhsValue) = rhs, "
        "lhsTheme === rhsTheme, lhsText == rhsText, lhsStatus == rhsStatus, "
        "lhsIndicator == rhsIndicator, lhsValue == rhsValue {\n"
        "                    return true\n"
        "                } else {\n"
        "                    return false\n"
        "                }\n"
        "            case let .aorusDiagnostics(lhsTheme, lhsText):\n"
        "                if case let .aorusDiagnostics(rhsTheme, rhsText) = rhs, "
        "lhsTheme === rhsTheme, lhsText == rhsText {\n"
        "                    return true\n"
        "                } else {\n"
        "                    return false\n"
        "                }\n"
        "            case let .aorusInfo(lhsTheme, lhsText, lhsLink):\n"
        "                if case let .aorusInfo(rhsTheme, rhsText, rhsLink) = rhs, "
        "lhsTheme === rhsTheme, lhsText == rhsText, lhsLink == rhsLink {\n"
        "                    return true\n"
        "                } else {\n"
        "                    return false\n"
        "                }\n"
        "            case let .aorusUserVPN(lhsTheme, lhsRow):\n"
        "                if case let .aorusUserVPN(rhsTheme, rhsRow) = rhs, "
        "lhsTheme === rhsTheme, lhsRow == rhsRow {\n"
        "                    return true\n"
        "                } else {\n"
        "                    return false\n"
        "                }\n"
        "            case let .enabled(lhsTheme, lhsText, lhsValue, lhsCreatesNew):\n",
        "proxy entry equality",
    )

    text = _replace_span(
        text,
        "    static func <(lhs: ProxySettingsControllerEntry, rhs: ProxySettingsControllerEntry) -> Bool {\n",
        "            case .useForCallsInfo:\n                return false\n        }\n    }\n",
        _PROXY_ORDER_SWIFT,
        "proxy entry ordering",
    )

    text = _replace_once(
        text,
        "            case let .enabled(_, text, value, createsNew):\n",
        "            case let .aorusHeader(_, text):\n"
        "                return ItemListSectionHeaderItem(presentationData: presentationData, text: text, "
        "sectionId: self.section)\n"
        "            case let .aorusBypass(_, text, status, indicator, value):\n"
        "                return aorusConnectionSwitchItem(presentationData: presentationData, title: text, "
        "statusText: status, indicator: indicator, value: value, sectionId: self.section, updated: { value in\n"
        "                    arguments.aorusToggleBypass(value)\n"
        "                })\n"
        "            case let .aorusDiagnostics(_, text):\n"
        "                return aorusConnectionDiagnosticsItem(presentationData: presentationData, title: text, "
        "sectionId: self.section, action: {\n"
        "                    arguments.aorusOpenDiagnostics()\n"
        "                })\n"
        "            case let .aorusInfo(_, text, linkText):\n"
        "                guard let aorusContext = arguments.aorusContext else {\n"
        "                    return ItemListTextItem(presentationData: presentationData, text: .plain(text), "
        "sectionId: self.section)\n"
        "                }\n"
        "                return aorusConnectionFooterItem(presentationData: presentationData, "
        "context: aorusContext, text: text, linkText: linkText, sectionId: self.section, openSupport: {\n"
        "                    arguments.aorusOpenSupport()\n"
        "                })\n"
        "            case let .aorusUserVPN(_, row):\n"
        "                // The \"+\" row is built here rather than in AorusGramUI because "
        "ProxySettingsActionItem is internal to this module: the button under the configurations has\n"
        "                // to be the same button as \"Добавить прокси\" above it, not a lookalike.\n"
        "                return aorusUserVPNRowItem(presentationData: presentationData, "
        "context: arguments.aorusContext, row: row, sectionId: self.section, present: { controller in\n"
        "                    arguments.aorusPresent(controller)\n"
        "                }, openConfig: { configId in\n"
        "                    arguments.aorusOpenUserVPNConfig(configId)\n"
        "                }, buildAddRow: { text in\n"
        "                    return ProxySettingsActionItem(presentationData: presentationData, "
        "systemStyle: .glass, title: text, icon: .add, sectionId: self.section, editing: false, action: {\n"
        "                        arguments.aorusAddUserVPNConfig()\n"
        "                    })\n"
        "                })\n"
        "            case let .enabled(_, text, value, createsNew):\n",
        "proxy entry items",
    )

    text = _replace_once(
        text,
        "connectionStatus: ConnectionStatus) -> [ProxySettingsControllerEntry] {\n",
        "connectionStatus: ConnectionStatus, aorusContext: AccountContext?, "
        "aorusState: AorusConnectionSectionState, "
        "aorusUserVPNState: AorusUserVPNSectionState) -> [ProxySettingsControllerEntry] {\n",
        "proxy entries signature",
    )
    text = _replace_once(
        text,
        "    entries.append(.enabled(theme, strings.ChatSettings_ConnectionType_UseProxy, "
        "proxySettings.enabled, proxySettings.servers.isEmpty))\n",
        "    if aorusContext != nil {\n"
        "        let l10n = AorusL10n(strings.baseLanguageCode)\n"
        "        // A switch that is off is not waiting for anything, so it carries no status at all.\n"
        "        let indicator = aorusState.bypassIndicator\n"
        "        let status: String?\n"
        "        switch indicator {\n"
        "            case .none:\n"
        "                status = nil\n"
        "            case .connecting:\n"
        "                status = l10n.connectionConnecting\n"
        "            case .connected:\n"
        "                status = l10n.connectionConnected\n"
        "            case .suspended:\n"
        "                status = aorusState.isUnavailable ? l10n.connectionUnreachable : l10n.connectionSuspended\n"
        "        }\n"
        "        entries.append(.aorusHeader(theme, l10n.connectionHeader))\n"
        "        entries.append(.aorusBypass(theme, l10n.connectionBypass, status, indicator, "
        "aorusState.bypassEnabled))\n"
        "        // The tunnel's diagnostics, right under the unified ATunnel switch.\n"
        "        entries.append(.aorusDiagnostics(theme, l10n.proxyDiagnostics))\n"
        "        entries.append(.aorusInfo(theme, l10n.connectionFooter, l10n.connectionSupportLink))\n"
        "        // The configuration blocks. They sort themselves under the saved proxies, so\n"
        "        // they are appended with the rest of the AorusGram rows rather than spliced into\n"
        "        // the middle of upstream's own list.\n"
        "        for row in aorusUserVPNRows(state: aorusUserVPNState, languageCode: strings.baseLanguageCode) {\n"
        "            entries.append(.aorusUserVPN(theme, row))\n"
        "        }\n"
        "    }\n"
        "\n"
        "    entries.append(.enabled(theme, strings.ChatSettings_ConnectionType_UseProxy, "
        "proxySettings.enabled, proxySettings.servers.isEmpty))\n",
        "proxy entries block",
    )

    text = _replace_once(
        text,
        "    var shareProxyListImpl: (() -> Void)?\n",
        "    var shareProxyListImpl: (() -> Void)?\n"
        "    var aorusOpenSupportImpl: (() -> Void)?\n"
        "    var aorusOpenDiagnosticsImpl: (() -> Void)?\n"
        "    // Upstream has no present impl on this screen -- everything it does either pushes or\n"
        "    // dismisses -- and the import pill and its error alert need one.\n"
        "    var aorusPresentImpl: ((ViewController) -> Void)?\n",
        "proxy support impl declaration",
    )
    text = _replace_once(
        text,
        "    }, shareProxyList: {\n       shareProxyListImpl?()\n    })\n",
        "    }, shareProxyList: {\n"
        "       shareProxyListImpl?()\n"
        "    }, aorusContext: context, aorusToggleBypass: { value in\n"
        "        aorusConnectionSetBypassEnabled(value)\n"
        "    }, aorusOpenDiagnostics: {\n"
        "        aorusOpenDiagnosticsImpl?()\n"
        "    }, aorusOpenSupport: {\n"
        "        aorusOpenSupportImpl?()\n"
        "    }, aorusPresent: { controller in\n"
        "        aorusPresentImpl?(controller)\n"
        "    }, aorusOpenUserVPNConfig: { configId in\n"
        "        guard let context = context else {\n"
        "            return\n"
        "        }\n"
        "        // Pushed the same way upstream pushes a proxy's own screen from this list.\n"
        "        pushControllerImpl?(aorusUserVPNSettingsController(context: context, configId: configId))\n"
        "    }, aorusAddUserVPNConfig: {\n"
        "        guard let context = context else {\n"
        "            return\n"
        "        }\n"
        "        aorusUserVPNImportFromClipboard(context: context, present: { controller in\n"
        "            aorusPresentImpl?(controller)\n"
        "        })\n"
        "    })\n",
        "proxy arguments construction",
    )

    text = _replace_once(
        text,
        "    let signal = combineLatest(updatedPresentationData, statePromise.get(), proxySettings.get(), "
        "statusesContext.statuses(), network.connectionStatus)\n"
        "    |> map { presentationData, state, proxySettings, statuses, connectionStatus -> "
        "(ItemListControllerState, (ItemListNodeState, Any)) in\n",
        "    // The two AorusGram states are combined into one argument rather than added as two:\n"
        "    // upstream's own five are already at this combineLatest's widest proven arity here.\n"
        "    let signal = combineLatest(updatedPresentationData, statePromise.get(), proxySettings.get(), "
        "statusesContext.statuses(), network.connectionStatus, "
        "combineLatest(aorusConnectionSectionState(), aorusUserVPNSectionState()))\n"
        "    |> map { presentationData, state, proxySettings, statuses, connectionStatus, aorusStates -> "
        "(ItemListControllerState, (ItemListNodeState, Any)) in\n",
        "proxy state signal",
    )
    text = _replace_once(
        text,
        "statuses: statuses, connectionStatus: connectionStatus), style: .blocks, "
        "ensureVisibleItemTag: focusOnItemTag)\n",
        "statuses: statuses, connectionStatus: connectionStatus, aorusContext: context, "
        "aorusState: aorusStates.0, aorusUserVPNState: aorusStates.1), style: .blocks, "
        "ensureVisibleItemTag: focusOnItemTag)\n",
        "proxy list state",
    )

    text = _replace_once(
        text,
        "    shareProxyListImpl = { [weak controller] in\n",
        "    aorusOpenSupportImpl = { [weak controller] in\n"
        "        guard let context = context, let strongController = controller else {\n"
        "            return\n"
        "        }\n"
        "        // This screen is a modal container, and anything pushed after it joins that container:\n"
        "        // the support chat would open inside the sheet. Taking the screen out of the stack first\n"
        "        // leaves the chat on the main one, where a chat opened from settings belongs. Filtering a\n"
        "        // controller that is not in the stack -- the modally presented variant -- does nothing.\n"
        "        let navigationController = strongController.navigationController as? NavigationController\n"
        "        navigationController?.filterController(strongController, animated: true)\n"
        "        aorusOpenConnectionSupportChat(context: context, navigationController: navigationController)\n"
        "    }\n"
        "    \n"
        "    aorusPresentImpl = { [weak controller] presented in\n"
        "        controller?.present(presented, in: .window(.root))\n"
        "    }\n"
        "    \n"
        "    aorusOpenDiagnosticsImpl = { [weak controller] in\n"
        "        guard let context = context, let strongController = controller else {\n"
        "            return\n"
        "        }\n"
        "        aorusPresentProxyDiagnostics(context: context, from: strongController)\n"
        "    }\n"
        "    \n"
        "    shareProxyListImpl = { [weak controller] in\n",
        "proxy support impl",
    )

    path.write_text(text, encoding="utf-8")
    # The AorusGramUI dep is also added by patch_custom_font, which runs later; asking here as well
    # keeps this pass standing on its own, and both write the same line so neither can double it.
    # AorusGram itself is named in nothing this file writes, but the state it hands the screen
    # carries a route mode out of that module, so the module has to be loadable from here rather
    # than only reachable through AorusGramUI's own deps.
    _add_build_deps(
        tg / "submodules/SettingsUI/BUILD",
        ["//submodules/AorusGramUI", "//submodules/AorusGram:AorusGram"],
        "SettingsUI",
    )
    print("InterfaceV2: put the AorusGram connection and VLESS blocks on the Proxy screen")


# A row that cannot be tapped is dimmed by painting the card's own colour over it at a raised
# alpha: on an opaque card that reads as "this row is the block, only fainter". Under glass the
# card has no colour of its own -- it is the marker -- and `withAlphaComponent` keeps a colour's
# hue while replacing only its alpha, so the expression does not fade the marker, it makes it
# opaque enough to see: a slab at 60% that hides the material underneath. That is what put a pink
# rectangle over an administrator's default-granted rights -- `ItemListExpandableSwitchItem`
# disables those rows, and its wash took the marker from 1/255 to 153/255. With the marker
# neutralised the slab is ink rather than magenta, which is the right colour and still far too
# much of it.
#
# `AorusGlassPane.rowWash` restates the intent instead of the mechanism: over a real card it is
# still `withAlphaComponent`, byte for byte what upstream did; over the marker it returns a scrim
# shallow enough to leave the glass visible through the dimmed row. Each site hands it the ink
# beside it, which is why the receiver differs from file to file.
_ROW_WASH_SITES = (
    (
        "submodules/ItemListUI/Sources/Items/ItemListSwitchItem.swift",
        "currentDisabledOverlayNode.backgroundColor = itemBackgroundColor.withAlphaComponent(0.6)",
        "currentDisabledOverlayNode.backgroundColor = AorusGlassPane.rowWash(over: itemBackgroundColor, ink: item.presentationData.theme.list.itemPrimaryTextColor, alpha: 0.6)",
    ),
    (
        "submodules/ItemListUI/Sources/Items/ItemListExpandableSwitchItem.swift",
        "currentDisabledOverlayNode.backgroundColor = itemBackgroundColor.withAlphaComponent(0.6)",
        "currentDisabledOverlayNode.backgroundColor = AorusGlassPane.rowWash(over: itemBackgroundColor, ink: item.presentationData.theme.list.itemPrimaryTextColor, alpha: 0.6)",
    ),
    (
        "submodules/PeerInfoUI/Sources/ItemListReactionItem.swift",
        "currentDisabledOverlayNode.backgroundColor = itemBackgroundColor.withAlphaComponent(0.6)",
        "currentDisabledOverlayNode.backgroundColor = AorusGlassPane.rowWash(over: itemBackgroundColor, ink: item.presentationData.theme.list.itemPrimaryTextColor, alpha: 0.6)",
    ),
    (
        "submodules/ItemListPeerItem/Sources/ItemListPeerItem.swift",
        "currentDisabledOverlayNode?.backgroundColor = item.presentationData.theme.list.itemBlocksBackgroundColor.withAlphaComponent(0.5)",
        "currentDisabledOverlayNode?.backgroundColor = AorusGlassPane.rowWash(over: item.presentationData.theme.list.itemBlocksBackgroundColor, ink: item.presentationData.theme.list.itemPrimaryTextColor, alpha: 0.5)",
    ),
    (
        "submodules/ItemListStickerPackItem/Sources/ItemListStickerPackItem.swift",
        "currentDisabledOverlayNode?.backgroundColor = item.presentationData.theme.list.itemBlocksBackgroundColor.withAlphaComponent(0.5)",
        "currentDisabledOverlayNode?.backgroundColor = AorusGlassPane.rowWash(over: item.presentationData.theme.list.itemBlocksBackgroundColor, ink: item.presentationData.theme.list.itemPrimaryTextColor, alpha: 0.5)",
    ),
    (
        "submodules/PeerInfoUI/Sources/PeerAutoremoveTimeoutItem.swift",
        "strongSelf.disabledOverlayNode.backgroundColor = item.presentationData.theme.list.itemBlocksBackgroundColor.withAlphaComponent(0.4)",
        "strongSelf.disabledOverlayNode.backgroundColor = AorusGlassPane.rowWash(over: item.presentationData.theme.list.itemBlocksBackgroundColor, ink: item.presentationData.theme.list.itemPrimaryTextColor, alpha: 0.4)",
    ),
    (
        "submodules/SettingsUI/Sources/Text Size/TextSizeSelectionItem.swift",
        "strongSelf.disabledOverlayNode.backgroundColor = item.theme.list.itemBlocksBackgroundColor.withAlphaComponent(0.4)",
        "strongSelf.disabledOverlayNode.backgroundColor = AorusGlassPane.rowWash(over: item.theme.list.itemBlocksBackgroundColor, ink: item.theme.list.itemPrimaryTextColor, alpha: 0.4)",
    ),
    (
        "submodules/SettingsUI/Sources/Themes/ThemeSettingsFontSizeItem.swift",
        "strongSelf.disabledOverlayNode.backgroundColor = item.theme.list.itemBlocksBackgroundColor.withAlphaComponent(0.4)",
        "strongSelf.disabledOverlayNode.backgroundColor = AorusGlassPane.rowWash(over: item.theme.list.itemBlocksBackgroundColor, ink: item.theme.list.itemPrimaryTextColor, alpha: 0.4)",
    ),
    (
        "submodules/ListMessageItem/Sources/ListMessageFileItemNode.swift",
        "strongSelf.restrictionNode.backgroundColor = item.presentationData.theme.theme.list.itemBlocksBackgroundColor.withAlphaComponent(0.6)",
        "strongSelf.restrictionNode.backgroundColor = AorusGlassPane.rowWash(over: item.presentationData.theme.theme.list.itemBlocksBackgroundColor, ink: item.presentationData.theme.theme.list.itemPrimaryTextColor, alpha: 0.6)",
    ),
    (
        "submodules/ListMessageItem/Sources/ListMessageFileItemNode.swift",
        "(strongSelf.restrictionNode.layer, theme.list.itemBlocksBackgroundColor.withAlphaComponent(0.6))",
        "(strongSelf.restrictionNode.layer, AorusGlassPane.rowWash(over: theme.list.itemBlocksBackgroundColor, ink: theme.list.itemPrimaryTextColor, alpha: 0.6))",
    ),
)


def _patch_disabled_row_wash(tg: Path) -> None:
    """Dim a disabled row without repainting the card's colour over it.

    Nine sites, each the same shape and each already importing TelegramPresentationData, so this
    adds no dependency anywhere. The other seventy-odd derivations of the card colour -- shimmer
    placeholders, gradient blends, the mini-app palettes -- are left to the marker alone, and they
    are right by construction now that it carries the page's ink: upstream's card is near-black on
    a dark theme and near-white on a light one, so a derivation that amplifies black or white lands
    within a shade of where upstream aimed it. These nine are the ones where landing on upstream's
    own value is still wrong, because upstream's own value is an opaque slab and the point of the
    row is that the glass shows through it.
    """
    for relative, old, new in _ROW_WASH_SITES:
        path = tg / relative
        text = _read(path, Path(relative).name)
        if new in text:
            print(f"InterfaceV2: disabled row wash already applied in {Path(relative).name}")
            continue
        text = _replace_once(text, old, new, f"{Path(relative).name} disabled row wash")
        path.write_text(text, encoding="utf-8")
    print("InterfaceV2: dimmed disabled rows with a neutral scrim instead of the card colour")


def _patch_profile_expansion(tg: Path) -> None:
    """Let Telegram's chat -> profile expansion run under Interface 2.0, and draw the 2.0 page in it.

    13.1.1 opens a profile from a chat by growing the chat's title pill into the profile: the pill's
    glass becomes a card the profile is seen through, the avatar flies from the bar to the header,
    and the name and the status cross between the two screens. It asks the chat for the pill's
    frame and runs only when there is one -- and Interface 2.0 stands the title on the wallpaper
    with no pill, so the expansion never ran there and every profile slid in as in 13.0.

    The title view now answers a second question, where an expansion grows from: the pill, or the
    frame the pill would have had. `glassPillFrame` itself keeps meaning the pill alone, because the
    bars' transition draws a glass platter for whatever it returns. With nothing to start from, the
    drops' glass rises in over the first fifth of the clock instead of being there at once, and
    still clears at the end as Telegram's does; the chat's avatar, glassless under 2.0 as well,
    takes the same curve.

    On the profile's side, what 2.0 adds to the page has to be lent with Telegram's own parts or it
    stands in the card at full strength from the first frame: the photo stretched behind the whole
    screen fades in with the page's colour, and the glass capsule behind the music strip rides and
    fades with the strip. The page colour 2.0 sets is the expansion's background view's while one
    is lent, as Telegram's own colour is, rather than the node's, which the expansion keeps clear.

    The photo itself is not lent to the flying circle under 2.0: it is the page's top, and it fades
    in with the page in its own place while everything else moves as Telegram moves it.
    """
    component = tg / "submodules/TelegramUI/Components/ChatTitleView/Sources/ChatTitleComponent.swift"
    text = _read(component, "ChatTitleComponent.swift")
    if "aorusExpansionOriginFrame" in text:
        print("InterfaceV2: profile expansion already patched")
        return
    # Telegram 13.2 makes the accessor public; ours sits beside it either way.
    pill_access = "        public var glassPillFrame: CGRect? {\n" if "        public var glassPillFrame: CGRect? {\n            guard let backgroundView" in text else "        var glassPillFrame: CGRect? {\n"
    text = _replace_once(
        text,
        pill_access +
        "            guard let backgroundView = self.backgroundView, !backgroundView.frame.isEmpty else {\n"
        "                return nil\n"
        "            }\n"
        "            return backgroundView.frame\n"
        "        }\n",
        pill_access +
        "            guard let backgroundView = self.backgroundView, !backgroundView.frame.isEmpty else {\n"
        "                return nil\n"
        "            }\n"
        "            return backgroundView.frame\n"
        "        }\n"
        "\n"
        "        /// AorusGram: where an expansion grows from: the pill, or without one (Interface 2.0) the frame it would have.\n"
        "        var aorusExpansionOriginFrame: CGRect? {\n"
        "            if let frame = self.glassPillFrame {\n"
        "                return frame\n"
        "            }\n"
        "            guard self.backgroundView == nil, let frame = self.expansionLayout?.containerFrame, !frame.isEmpty else {\n"
        "                return nil\n"
        "            }\n"
        "            return frame\n"
        "        }\n",
        "title component expansion origin",
    )
    text = _replace_once(
        text,
        "    public var glassPillFrame: CGRect? {\n"
        "        guard let titleView = self.title.view as? ChatTitleComponent.View, let frame = titleView.glassPillFrame else {\n"
        "            return nil\n"
        "        }\n"
        "        return titleView.convert(frame, to: self)\n"
        "    }\n",
        "    public var glassPillFrame: CGRect? {\n"
        "        guard let titleView = self.title.view as? ChatTitleComponent.View, let frame = titleView.glassPillFrame else {\n"
        "            return nil\n"
        "        }\n"
        "        return titleView.convert(frame, to: self)\n"
        "    }\n"
        "\n"
        "    /// AorusGram: an expansion's origin, also where Interface 2.0 draws no pill. `glassPillFrame` stays the pill's\n"
        "    /// alone: the bars' transition draws a platter for it.\n"
        "    public var aorusExpansionOriginFrame: CGRect? {\n"
        "        guard let titleView = self.title.view as? ChatTitleComponent.View, let frame = titleView.aorusExpansionOriginFrame else {\n"
        "            return nil\n"
        "        }\n"
        "        return titleView.convert(frame, to: self)\n"
        "    }\n",
        "title view expansion origin",
    )
    component.write_text(text, encoding="utf-8")

    controller = tg / "submodules/TelegramUI/Sources/ChatController.swift"
    text = _read(controller, "ChatController.swift")
    text = _replace_once(
        text,
        "        guard let titleView = self.chatTitleView, titleView.glassPillFrame != nil, case let .peer(peerId) = self.chatLocation,",
        "        guard let titleView = self.chatTitleView, titleView.aorusExpansionOriginFrame != nil, case let .peer(peerId) = self.chatLocation,",
        "chat expansion source guard",
    )
    controller.write_text(text, encoding="utf-8")

    source = tg / "submodules/TelegramUI/Sources/Chat/ChatExpansionSource.swift"
    text = _read(source, "ChatExpansionSource.swift")
    text = _replace_once(
        text,
        "        guard let titleView = self.titleView, let pillFrame = titleView.glassPillFrame, let labels = titleView.lendExpansionLabels() else {\n",
        "        guard let titleView = self.titleView, let pillFrame = titleView.aorusExpansionOriginFrame, let labels = titleView.lendExpansionLabels() else {\n",
        "chat expansion origin",
    )
    text = _replace_once(
        text,
        "        return NavigationExpansionSourceLoan(origin: origin, originTint: .init(kind: self.preferClearGlass ? .clear : .panel), isDark: self.isDark, companion: companion, companionPhotoDiameter: 38.0, companionView: self.avatarNode?.view, labels: expansionLabels, press: press)\n",
        "        let loan = NavigationExpansionSourceLoan(origin: origin, originTint: .init(kind: self.preferClearGlass ? .clear : .panel), isDark: self.isDark, companion: companion, companionPhotoDiameter: 38.0, companionView: self.avatarNode?.view, labels: expansionLabels, press: press)\n"
        "        // AorusGram: no pill to grow from (Interface 2.0): the drops' glass rises in from nothing.\n"
        "        loan.aorusGlassRisesIn = titleView.glassPillFrame == nil\n"
        "        return loan\n",
        "chat expansion loan",
    )
    source.write_text(text, encoding="utf-8")

    sources = tg / "submodules/TelegramUI/Components/NavigationExpansionTransition/Sources"
    providing = sources / "NavigationExpansionProviding.swift"
    text = _read(providing, "NavigationExpansionProviding.swift")
    text = _replace_once(
        text,
        "    public let press: ExpansionPress\n"
        "    public let originContent: UIView?\n",
        "    public let press: ExpansionPress\n"
        "    public let originContent: UIView?\n"
        "    /// AorusGram: the origin shows no glass at rest (Interface 2.0's title), so the drops' glass rises in.\n"
        "    public var aorusGlassRisesIn: Bool = false\n",
        "expansion source loan glass",
    )
    providing.write_text(text, encoding="utf-8")

    geometry = sources / "ExpansionGeometry.swift"
    text = _read(geometry, "ExpansionGeometry.swift")
    text = _replace_once(
        text,
        "    public var backgroundClosing: ClosedRange<CGFloat> = 0.30 ... 0.85\n",
        "    public var backgroundClosing: ClosedRange<CGFloat> = 0.30 ... 0.85\n"
        "    /// AorusGram: the drops' glass rises in from nothing (`NavigationExpansionSourceLoan.aorusGlassRisesIn`).\n"
        "    public var aorusGlassRisesIn: Bool = false\n",
        "expansion geometry glass",
    )
    geometry.write_text(text, encoding="utf-8")

    renderer = sources / "NavigationExpansionRendererImpl.swift"
    text = _read(renderer, "NavigationExpansionRendererImpl.swift")
    text = _replace_once(
        text,
        "        geometry.avatarCornerFraction = destinationLoan.avatarCornerFraction\n",
        "        geometry.avatarCornerFraction = destinationLoan.avatarCornerFraction\n"
        "        geometry.aorusGlassRisesIn = sourceLoan.aorusGlassRisesIn\n",
        "expansion renderer glass",
    )
    renderer.write_text(text, encoding="utf-8")

    choreography = sources / "ExpansionChoreography.swift"
    text = _read(choreography, "ExpansionChoreography.swift")
    text = _replace_once(
        text,
        "            glass: 1.0 - ExpansionCurve.smooth(ExpansionCurve.ramp(fill, 0.75, 0.97)),\n",
        "            glass: g.aorusGlassRisesIn ? min(1.0 - ExpansionCurve.smooth(ExpansionCurve.ramp(fill, 0.75, 0.97)), ExpansionCurve.smooth(ExpansionCurve.ramp(fill, 0.0, 0.2))) : 1.0 - ExpansionCurve.smooth(ExpansionCurve.ramp(fill, 0.75, 0.97)),\n",
        "expansion glass curve",
    )
    choreography.write_text(text, encoding="utf-8")

    profile = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources"
    destination = profile / "PeerInfoExpansionDestination.swift"
    text = _read(destination, "PeerInfoExpansionDestination.swift")
    text = _replace_once(text, "import AsyncDisplayKit\n", "import AsyncDisplayKit\nimport AorusGramUI\n", "expansion destination import")
    text = _replace_once(
        text,
        "            backgroundViews: [background, banner],\n",
        "            // AorusGram: Interface 2.0's photo behind the whole page fades in with the page's colour,\n"
        "            // and so does the photo itself, which is that page's top rather than an avatar.\n"
        "            backgroundViews: [background, banner] + node.view.subviews.filter { $0.tag == AorusGlassProfileTint.backdropTag } + (aorusPhotoIsPage ? [header.avatarListNode.view] : []),\n",
        "expansion destination backdrop",
    )
    # The photo under 2.0 arrives as the page arrives. Telegram's photo path lends the expanded photo
    # to the flying circle and grows it out of the chat's avatar into the header; under 2.0 that
    # photo is the top of the page and the page is made of it, so a picture zooming out of a circle
    # in front of a page of its own colour read as the photo being stretched into place. Here the
    # photo is not lent: it stays where it is, in the profile seen through the card, and fades in
    # with the page and its backdrop, while the card, the name, the status and the buttons move
    # exactly as Telegram's do. The expansion takes the path without a photo for that, the name and
    # status still lent from their expanded state, which is the one on screen.
    text = _replace_once(
        text,
        "        let header = node.headerNode\n",
        "        let header = node.headerNode\n"
        "        // AorusGram: Interface 2.0's photo is the top of the page, not an avatar to fly.\n"
        "        let aorusPhotoIsPage = AorusInterfaceV2Run.isEnabled && header.isAvatarExpanded\n",
        "expansion destination photo is page",
    )
    text = _replace_once(
        text,
        "        let avatarView = header.avatarListNode.view\n"
        "        self.remember(avatarView)\n",
        "        let avatarView: UIView? = aorusPhotoIsPage ? nil : header.avatarListNode.view\n"
        "        if let avatarView {\n"
        "            self.remember(avatarView)\n"
        "        }\n",
        "expansion destination photo not lent",
    )
    text = _replace_once(
        text,
        "        let key: AnyHashable = self.expansionPath == .photo ? TitleNodeStateExpanded : TitleNodeStateRegular\n",
        "        let key: AnyHashable = (self.expansionPath == .photo || aorusPhotoIsPage) ? TitleNodeStateExpanded : TitleNodeStateRegular\n",
        "expansion destination expanded labels",
    )
    text = _replace_once(
        text,
        "            photoControls.append(header.avatarListNode.listContainerNode.controlsContainerNode.view)\n"
        "        }\n",
        "            photoControls.append(header.avatarListNode.listContainerNode.controlsContainerNode.view)\n"
        "        }\n"
        "        if aorusPhotoIsPage {\n"
        "            photoControls.append(header.avatarListNode.listContainerNode.controlsContainerNode.view)\n"
        "        }\n",
        "expansion destination photo controls",
    )
    text = _replace_once(
        text,
        "            avatar: avatarFrame,\n",
        "            avatar: aorusPhotoIsPage ? nil : avatarFrame,\n",
        "expansion destination no circle",
    )
    # The page stays where it is under 2.0. Telegram's page rides the status on the expansion's
    # spring: it starts a whole header above its place, comes down, passes it and comes back up,
    # and while it is below its place the strip it has left between itself and the header shows
    # through as a black band. Under 2.0 the page is the photo continued downwards, already where
    # it belongs, so it holds still and fades in with the list as everything else on it does; the
    # buttons and the music strip with it, and the cover and the gifts round the avatar, which
    # land with the page, likewise.
    for line, label in (
        ("            pageViews: [node.scrollNode.view] + header.expansionPageViews,\n", "pages"),
        ("            pageEdgeViews: [banner],\n", "page edges"),
        ("            landingViews: header.giftsCover.view.flatMap { [$0] } ?? [],\n", "landing views"),
    ):
        name, value = line.strip().rstrip(",").split(": ", 1)
        text = _replace_once(
            text,
            line,
            f"            {name}: AorusInterfaceV2Run.isEnabled ? [] : {value},\n",
            f"expansion destination still {label}",
        )
    destination.write_text(text, encoding="utf-8")

    screen = profile / "PeerInfoScreen.swift"
    text = _read(screen, "PeerInfoScreen.swift")
    text = _replace_once(
        text,
        "        let path: ExpansionPath = peerInfoExpansionPath(isAvatarExpanded: node.headerNode.isAvatarExpanded) == .photo ? .photo : .origin\n",
        "        // AorusGram: under Interface 2.0 the photo arrives with the page; see PeerInfoExpansionDestination.\n"
        "        let path: ExpansionPath = !AorusInterfaceV2Run.isEnabled && peerInfoExpansionPath(isAvatarExpanded: node.headerNode.isAvatarExpanded) == .photo ? .photo : .origin\n",
        "expansion path under Interface 2.0",
    )
    screen.write_text(text, encoding="utf-8")

    header = profile / "PeerInfoHeaderNode.swift"
    text = _read(header, "PeerInfoHeaderNode.swift")
    text = _replace_once(
        text,
        "        if let view = self.musicBackground {\n"
        "            views.append(view)\n"
        "        }\n"
        "        return views\n"
        "    }\n",
        "        if let view = self.musicBackground {\n"
        "            views.append(view)\n"
        "        }\n"
        "        // AorusGram: Interface 2.0's glass behind the strip.\n"
        "        if self.aorusMusicCapsule.superview != nil {\n"
        "            views.append(self.aorusMusicCapsule)\n"
        "        }\n"
        "        return views\n"
        "    }\n",
        "expansion decoration capsule",
    )
    text = _replace_once(
        text,
        "        var views: [UIView] = [self.buttonsContainerNode.view]\n"
        "        if let view = self.music?.view {\n"
        "            views.append(view)\n"
        "        }\n",
        "        var views: [UIView] = [self.buttonsContainerNode.view]\n"
        "        if let view = self.music?.view {\n"
        "            views.append(view)\n"
        "        }\n"
        "        if self.aorusMusicCapsule.superview != nil {\n"
        "            views.append(self.aorusMusicCapsule)\n"
        "        }\n",
        "expansion page capsule",
    )
    header.write_text(text, encoding="utf-8")
    print("InterfaceV2: profile expansion runs from the pill-less title")


def _patch_build(tg: Path) -> None:
    _add_build_deps(
        tg / "submodules/UndoUI/BUILD",
        ["//submodules/TelegramUI/Components/GlassBackgroundComponent"],
        "UndoUI",
    )
    _add_build_deps(
        tg / "submodules/TelegramUI/Components/Gifts/GiftItemComponent/BUILD",
        ["//submodules/TelegramUI/Components/GlassBackgroundComponent"],
        "GiftItemComponent",
    )
    _add_build_deps(
        tg / "submodules/TelegramUI/Components/ListSectionComponent/BUILD",
        ["//submodules/TelegramUI/Components/GlassBackgroundComponent"],
        "ListSectionComponent",
    )
    if (tg / "submodules/ShareController/Sources/ShareControllerNode.swift").is_file():
        _add_build_deps(
            tg / "submodules/ShareController/BUILD",
            ["//submodules/TelegramUI/Components/GlassBackgroundComponent"],
            "ShareController",
        )
    if (tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoData/BUILD").is_file():
        _add_build_deps(
            tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoData/BUILD",
            ["//submodules/Display"],
            "PeerInfoData",
        )
    if (tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoPanes/BUILD").is_file():
        _add_build_deps(
            tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoPanes/BUILD",
            ["//submodules/AorusGramUI"],
            "PeerInfoPanes",
        )
    _add_build_deps(
        tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoVisualMediaPaneNode/BUILD",
        ["//submodules/TelegramUI/Components/GlassBackgroundComponent"],
        "PeerInfoVisualMediaPaneNode",
    )


# Where the switch's key may still be spelled out: the run's choice itself, the settings switch
# that writes it, and the core module, which sits below Display, draws nothing, and only asks
# whether there is any glass to freeze when the app goes to the background.
_RUN_SWITCH_KEY_HOLDERS = (
    "submodules/Display/Source/AorusInterfaceV2Run.swift",
    "submodules/AorusGramUI/Sources/UI/GlassMorphism/AorusInterfaceV2.swift",
    "submodules/AorusGram/",
)


def _module_build(path: Path, tg: Path) -> Path:
    for parent in path.parents:
        if parent == tg:
            break
        build = parent / "BUILD"
        if build.is_file():
            return build
    raise RuntimeError(f"InterfaceV2: no BUILD file above {path}")



def _patch_wallet_balance(tg: Path) -> None:
    """The public wallet balance of Telegram 13.1, laid out the Interface 2.0 way.

    Telegram puts the balance on the right of the status line once the photo is expanded,
    which matches a header whose name and status start at the left. Interface 2.0 keeps the
    photo expanded and centres the name, the status and the username, so the pill stood off
    to the right of a centred line, in white even on a pale page.

    Under Interface 2.0 it is a row of its own, centred under the status, on the same glass as
    the music capsule and in the page's ink; the name and the status move up by that row so the
    buttons below keep their place. The old interface and the settings keep Telegram's layout.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    text = path.read_text(encoding="utf-8")
    if "aorusGlassBalance" in text:
        return
    if "if let currentWalletBalance {" not in text:
        print("InterfaceV2: no wallet balance in this Telegram — skipped")
        return
    text = _replace_once(
        text,
        "    let aorusMusicCapsule = GlassBackgroundView(frame: CGRect())\n",
        "    let aorusMusicCapsule = GlassBackgroundView(frame: CGRect())\n"
        "    /// The wallet balance's glass under Interface 2.0, made with the balance and let go with it.\n"
        "    private var aorusBalanceCapsule: GlassBackgroundView?\n",
        "wallet balance glass",
    )
    text = _replace_once(
        text,
        "            if !self.isSettings && !self.isMyProfile {\n"
        "                minTitleFrame.origin.y -= 83.0\n"
        "            }\n",
        "            if !self.isSettings && !self.isMyProfile {\n"
        "                minTitleFrame.origin.y -= 83.0\n"
        "            }\n"
        "            // AorusGram: the balance is a centred row of its own under the status in\n"
        "            // Interface 2.0, so the text above makes room for it rather than meeting the\n"
        "            // buttons.\n"
        "            if aorusCentredHeader && !AorusOldInterface.isEnabled && currentWalletBalance != nil {\n"
        "                minTitleFrame.origin.y -= 30.0\n"
        "            }\n",
        "wallet balance room",
    )
    text = _replace_once(
        text,
        "            let isOverlay = self.isAvatarExpanded || hasBackground\n"
        "            let primaryColor = isOverlay ? UIColor.white : presentationData.theme.list.itemPrimaryTextColor\n",
        "            let isOverlay = self.isAvatarExpanded || hasBackground\n"
        "            // AorusGram: on glass and in the page's ink under Interface 2.0, as the music\n"
        "            // capsule is; white was unreadable on a pale page.\n"
        "            let aorusGlassBalance = aorusCentredHeader && !AorusOldInterface.isEnabled\n"
        "            let primaryColor = aorusGlassBalance ? aorusOverlayInk : (isOverlay ? UIColor.white : presentationData.theme.list.itemPrimaryTextColor)\n",
        "wallet balance ink",
    )
    text = _replace_once(
        text,
        "            let iconColor: UIColor\n"
        "            if isColoredBackground {\n",
        "            var iconColor: UIColor\n"
        "            if isColoredBackground {\n",
        "wallet balance icon colour",
    )
    text = _replace_once(
        text,
        "                iconColor = presentationData.theme.list.itemAccentColor\n"
        "            }\n",
        "                iconColor = presentationData.theme.list.itemAccentColor\n"
        "            }\n"
        "            if aorusGlassBalance {\n"
        "                iconColor = aorusOverlayInk.withAlphaComponent(0.55)\n"
        "            }\n",
        "wallet balance icon ink",
    )
    text = _replace_once(
        text,
        "                    background: AnyComponent(RoundedRectangle(color: contentButtonBackgroundColor, cornerRadius: 10.0)),\n"
        "                    minSize: CGSize(width: 0.0, height: 20.0),\n"
        "                    contentInsets: UIEdgeInsets(top: 1.0, left: 8.0, bottom: 1.0, right: 8.0),\n",
        "                    background: aorusGlassBalance ? nil : AnyComponent(RoundedRectangle(color: contentButtonBackgroundColor, cornerRadius: 10.0)),\n"
        "                    minSize: CGSize(width: 0.0, height: aorusGlassBalance ? 24.0 : 20.0),\n"
        "                    contentInsets: aorusGlassBalance ? UIEdgeInsets(top: 3.0, left: 12.0, bottom: 3.0, right: 10.0) : UIEdgeInsets(top: 1.0, left: 8.0, bottom: 1.0, right: 8.0),\n",
        "wallet balance capsule shape",
    )
    text = _replace_once(
        text,
        "                containerSize: CGSize(width: maximumBalanceWidth, height: 20.0)\n",
        "                containerSize: CGSize(width: maximumBalanceWidth, height: aorusGlassBalance ? 24.0 : 20.0)\n",
        "wallet balance capsule height",
    )
    text = _replace_once(
        text,
        "            let balanceFrame: CGRect\n"
        "            if self.isAvatarExpanded {\n",
        "            let balanceFrame: CGRect\n"
        "            if aorusGlassBalance {\n"
        "                // A row of its own, centred under the status and the username like the rest\n"
        "                // of the header.\n"
        "                let lastRowFrame = usernameFrame.maxY > subtitleFrame.maxY ? usernameFrame : subtitleFrame\n"
        "                balanceFrame = CGRect(origin: CGPoint(\n"
        "                    x: hasStrip ? bandCenteredOrigin(width: balanceSize.width, margin: 16.0) : floorToScreenPixels((width - balanceSize.width) / 2.0),\n"
        "                    y: lastRowFrame.maxY + titleOffset + 6.0\n"
        "                ), size: balanceSize)\n"
        "            } else if self.isAvatarExpanded {\n",
        "wallet balance centred row",
    )
    stock_frames = (
        "                if balanceView.superview == nil {\n"
        "                    // Newly loaded balance fades in at its final position.\n"
        "                    ContainedViewLayoutTransition.immediate.updateFrame(view: balanceView, frame: balanceFrame)\n"
        "                    self.regularContentNode.view.addSubview(balanceView)\n"
        "                    if transition.isAnimated {\n"
        "                        balanceView.layer.animateAlpha(from: 0.0, to: 1.0, duration: 0.2)\n"
        "                    }\n"
        "                } else if additive {\n"
        "                    transition.updateFrameAdditiveToCenter(view: balanceView, frame: balanceFrame)\n"
        "                } else {\n"
        "                    transition.updateFrame(view: balanceView, frame: balanceFrame)\n"
        "                }\n"
        "                ContainedViewLayoutTransition.animated(duration: 0.2, curve: .easeInOut).updateAlpha(layer: balanceView.layer, alpha: backgroundBannerAlpha * (1.0 - titleCollapseFraction))\n"
    )
    indented_stock = "".join("    " + line + "\n" for line in stock_frames.rstrip("\n").split("\n"))
    text = _replace_once(
        text,
        stock_frames,
        "                if aorusGlassBalance {\n"
        "                    // The row inside its own glass, as a Telegram glass button's content is: a\n"
        "                    // press reaches the glass, which stretches toward the finger and springs\n"
        "                    // back with the row in it. The glass carries the row's place and alpha.\n"
        "                    let aorusCapsule: GlassBackgroundView\n"
        "                    if let current = self.aorusBalanceCapsule {\n"
        "                        aorusCapsule = current\n"
        "                    } else {\n"
        "                        aorusCapsule = GlassBackgroundView(frame: CGRect())\n"
        "                        self.aorusBalanceCapsule = aorusCapsule\n"
        "                    }\n"
        "                    if aorusCapsule.superview == nil {\n"
        "                        ContainedViewLayoutTransition.immediate.updateFrame(view: aorusCapsule, frame: balanceFrame)\n"
        "                        self.regularContentNode.view.addSubview(aorusCapsule)\n"
        "                        if transition.isAnimated {\n"
        "                            aorusCapsule.layer.animateAlpha(from: 0.0, to: 1.0, duration: 0.2)\n"
        "                        }\n"
        "                    } else if additive {\n"
        "                        transition.updateFrameAdditiveToCenter(view: aorusCapsule, frame: balanceFrame)\n"
        "                    } else {\n"
        "                        transition.updateFrame(view: aorusCapsule, frame: balanceFrame)\n"
        "                    }\n"
        "                    aorusCapsule.update(\n"
        "                        size: balanceFrame.size,\n"
        "                        cornerRadius: balanceFrame.height * 0.5,\n"
        "                        isDark: aorusHeaderPageIsDark,\n"
        "                        tintColor: GlassBackgroundView.TintColor(kind: .clear),\n"
        "                        isInteractive: true,\n"
        "                        isVisible: true,\n"
        "                        transition: .immediate\n"
        "                    )\n"
        "                    if balanceView.superview !== aorusCapsule.contentView {\n"
        "                        aorusCapsule.contentView.addSubview(balanceView)\n"
        "                    }\n"
        "                    ContainedViewLayoutTransition.immediate.updateFrame(view: balanceView, frame: CGRect(origin: CGPoint(), size: balanceFrame.size))\n"
        "                    balanceView.alpha = 1.0\n"
        "                    ContainedViewLayoutTransition.animated(duration: 0.2, curve: .easeInOut).updateAlpha(layer: aorusCapsule.layer, alpha: backgroundBannerAlpha * (1.0 - titleCollapseFraction))\n"
        "                } else {\n"
        + indented_stock
        + "                }\n",
        "wallet balance glass layout",
    )
    text = _replace_once(
        text,
        "        if currentWalletBalance == nil, let balance = self.walletBalance {\n"
        "            self.walletBalance = nil\n",
        "        if currentWalletBalance == nil, let balance = self.walletBalance {\n"
        "            self.walletBalance = nil\n"
        "            // AorusGram: its glass goes with it, and the next balance gets a glass of its own.\n"
        "            if let aorusCapsule = self.aorusBalanceCapsule {\n"
        "                self.aorusBalanceCapsule = nil\n"
        "                if transition.isAnimated {\n"
        "                    aorusCapsule.layer.animateAlpha(from: CGFloat(aorusCapsule.layer.presentation()?.opacity ?? aorusCapsule.layer.opacity), to: 0.0, duration: 0.2, removeOnCompletion: false, completion: { _ in\n"
        "                        aorusCapsule.removeFromSuperview()\n"
        "                    })\n"
        "                } else {\n"
        "                    aorusCapsule.removeFromSuperview()\n"
        "                }\n"
        "            }\n",
        "wallet balance glass removal",
    )
    # An expansion moves the balance with the status; inside its glass, the glass is what moves.
    text = _replace_once(
        text,
        "        if let view = self.walletBalance?.view {\n"
        "            views.append(view)\n"
        "        }\n",
        "        if let view = self.walletBalance?.view {\n"
        "            if let aorusCapsule = self.aorusBalanceCapsule, view.superview === aorusCapsule.contentView {\n"
        "                views.append(aorusCapsule)\n"
        "            } else {\n"
        "                views.append(view)\n"
        "            }\n"
        "        }\n",
        "wallet balance glass expansion",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: wallet balance centred on glass under the status")



def _patch_music_capsule_content(tg: Path) -> None:
    """The saved-music row inside its glass, and the glass liquid, as Telegram's glass buttons are.

    A Telegram glass button keeps its content in the glass's `contentView` and turns the
    material's interaction on: held and dragged, the glass stretches toward the finger and
    springs back, carrying what is in it. The capsule this header draws for the saved track
    lay under the row as a separate, untouchable view, so a press never reached it and the
    pill stayed rigid. The row now lives in the capsule, which places it and carries its alpha;
    an expansion moves the capsule, and with it the row.
    """
    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    text = path.read_text(encoding="utf-8")
    if "aorusMusicRowFrame" in text:
        return
    start = text.index("                        self.aorusMusicCapsule.update(")
    end = text.index("                        )", start)
    body = text[start:end]
    body = _replace_once(body, "isInteractive: false,", "isInteractive: true,", "music capsule liquid glass")
    text = text[:start] + body + text[end:]
    text = _replace_once(
        text,
        "self.aorusMusicCapsule.isUserInteractionEnabled = false\n",
        "self.aorusMusicCapsule.isUserInteractionEnabled = true\n",
        "music capsule takes touches",
    )
    stock = (
        "                    if musicView.superview == nil {\n"
        "                        // A newly loaded strip item fades in at its final position.\n"
        "                        ContainedViewLayoutTransition.immediate.updateFrame(view: musicView, frame: musicFrame)\n"
        "                        self.regularContentNode.view.addSubview(musicView)\n"
        "                        if transition.isAnimated {\n"
        "                            musicView.layer.animateAlpha(from: 0.0, to: 1.0, duration: 0.2)\n"
        "                        }\n"
        "                    } else if additive {\n"
        "                        musicTransition.updateFrameAdditiveToCenter(view: musicView, frame: musicFrame)\n"
        "                    } else {\n"
        "                        musicTransition.updateFrame(view: musicView, frame: musicFrame)\n"
        "                    }\n"
        "\n"
        "                    ContainedViewLayoutTransition.animated(duration: 0.2, curve: .easeInOut).updateAlpha(layer: musicView.layer, alpha: backgroundBannerAlpha)\n"
    )
    indented = "".join(("    " + line if line else line) + "\n" for line in stock.rstrip("\n").split("\n"))
    text = _replace_once(
        text,
        stock,
        "                    if self.aorusMusicCapsule.superview != nil {\n"
        "                        // AorusGram: in its glass, which is where the press has to land for the\n"
        "                        // glass to stretch under it. The capsule is the row inset by 12 and 3.\n"
        "                        let aorusMusicRowFrame = CGRect(origin: CGPoint(x: 12.0, y: 3.0), size: musicFrame.size)\n"
        "                        if musicView.superview !== self.aorusMusicCapsule.contentView {\n"
        "                            self.aorusMusicCapsule.contentView.addSubview(musicView)\n"
        "                            ContainedViewLayoutTransition.immediate.updateFrame(view: musicView, frame: aorusMusicRowFrame)\n"
        "                        } else {\n"
        "                            musicTransition.updateFrame(view: musicView, frame: aorusMusicRowFrame)\n"
        "                        }\n"
        "                        // Above the playback's fill, which shares the glass with it.\n"
        "                        self.aorusMusicCapsule.contentView.bringSubviewToFront(musicView)\n"
        "                        musicView.alpha = 1.0\n"
        "                    } else {\n"
        + indented
        + "                    }\n",
        "music row inside its glass",
    )
    # An expansion moves the capsule; the row inside it is not moved a second time.
    music_entry = (
        "        if let view = self.music?.view {\n"
        "            views.append(view)\n"
        "        }\n"
    )
    if text.count(music_entry) != 2:
        raise RuntimeError("InterfaceV2: the expansion's music entries have changed")
    text = text.replace(
        music_entry,
        "        if let view = self.music?.view, view.superview !== self.aorusMusicCapsule.contentView {\n"
        "            views.append(view)\n"
        "        }\n",
    )
    path.write_text(text, encoding="utf-8")
    print("InterfaceV2: the saved-music row is inside its glass, which stretches under a press")


def _patch_v2_tab_bar_and_transitions(tg: Path) -> None:
    """Interface 2.0: full-width blurred icon-only tab bar (no glass capsule/lens, no icon tap
    animations, crisp gray inactive / white active icons) plus ultra-smooth navigation & tab transitions.

    Strictly gated on `AorusInterfaceV2Run.isEnabled && !AorusOldInterface.isEnabled && !AorusMaxInterface.isEnabled`
    so Classic, MAX, and stock interfaces remain completely unchanged.
    """
    v2_cond = "AorusInterfaceV2Run.isEnabled && !AorusOldInterface.isEnabled && !AorusMaxInterface.isEnabled"

    # 1. Silky fluid navigation push/pop springs in Interface 2.0.
    nav_spring = tg / "submodules/Display/Source/NavigationTransitionSpring.swift"
    if nav_spring.is_file():
        text = nav_spring.read_text(encoding="utf-8")
        if "aorusV2SmoothSpring" not in text:
            text = _replace_once(
                text,
                "    /// A tap push or pop: critically damped, 99% there after about 0.32 s.\n"
                "    public static let noninteractive = NavigationTransitionSpring(dampingRatio: 1.0, response: 0.3)\n"
                "    /// A released swipe finishing or cancelling; it carries the finger's velocity.\n"
                "    public static let interactive = NavigationTransitionSpring(dampingRatio: 0.85, response: 0.3)\n"
                "    /// Follows the finger while it drags.\n"
                "    public static let tracking = NavigationTransitionSpring(dampingRatio: 0.85, response: 0.08)\n",
                "    private static var aorusV2SmoothSpring: Bool {\n"
                f"        return {v2_cond}\n"
                "    }\n"
                "    /// A tap push or pop: critically damped, 99% there after about 0.32 s.\n"
                "    public static var noninteractive: NavigationTransitionSpring {\n"
                "        return NavigationTransitionSpring.aorusV2SmoothSpring ? NavigationTransitionSpring(dampingRatio: 0.98, response: 0.38) : NavigationTransitionSpring(dampingRatio: 1.0, response: 0.3)\n"
                "    }\n"
                "    /// A released swipe finishing or cancelling; it carries the finger's velocity.\n"
                "    public static var interactive: NavigationTransitionSpring {\n"
                "        return NavigationTransitionSpring.aorusV2SmoothSpring ? NavigationTransitionSpring(dampingRatio: 0.90, response: 0.35) : NavigationTransitionSpring(dampingRatio: 0.85, response: 0.3)\n"
                "    }\n"
                "    /// Follows the finger while it drags.\n"
                "    public static var tracking: NavigationTransitionSpring {\n"
                "        return NavigationTransitionSpring.aorusV2SmoothSpring ? NavigationTransitionSpring(dampingRatio: 0.92, response: 0.065) : NavigationTransitionSpring(dampingRatio: 0.85, response: 0.08)\n"
                "    }\n",
                "V2 smooth navigation springs",
            )
            nav_spring.write_text(text, encoding="utf-8")
            print("InterfaceV2: tuned fluid navigation transition springs")

    # 1b. ComponentFlow Transition.swift: fix upstream UIView setTintColor bug where `previousColor`
    #     was passed as `UIColor` instead of `CGColor` into `contentsMultiplyColor` CAAnimation
    #     (which caused template UIImageViews like the Wall tab icon to flash solid black on tap
    #     and snap back stale when the spring animation ended), and cancel stale tint animations
    #     on `.none` transitions just like `setTintColor(layer:)` already does.
    transition_path = tg / "submodules/ComponentFlow/Source/Base/Transition.swift"
    if transition_path.is_file():
        text = transition_path.read_text(encoding="utf-8")
        if "aorusFixedViewTintColor" not in text:
            text = _replace_once(
                text,
                "        switch self.animation {\n"
                "        case .none:\n"
                "            view.tintColor = color\n"
                "            completion?(true)\n"
                "        case let .curve(duration, curve):\n"
                "            let previousColor: UIColor = view.tintColor ?? UIColor.clear\n"
                "            view.tintColor = color\n"
                "            \n"
                "            view.layer.animate(\n"
                "                from: previousColor,\n"
                "                to: color.cgColor,\n"
                "                keyPath: \"contentsMultiplyColor\",\n",
                "        // AorusGram: aorusFixedViewTintColor — pass CGColor (not UIColor) to contentsMultiplyColor\n"
                "        // and clear running tint animations on immediate transitions.\n"
                "        switch self.animation {\n"
                "        case .none:\n"
                "            view.layer.removeAnimation(forKey: \"contentsMultiplyColor\")\n"
                "            view.tintColor = color\n"
                "            completion?(true)\n"
                "        case let .curve(duration, curve):\n"
                "            let previousColor: CGColor = ComponentTransition.shownTintColor(layer: view.layer) ?? (view.tintColor ?? UIColor.clear).cgColor\n"
                "            view.tintColor = color\n"
                "            \n"
                "            view.layer.animate(\n"
                "                from: previousColor,\n"
                "                to: color.cgColor,\n"
                "                keyPath: \"contentsMultiplyColor\",\n",
                "ComponentFlow setTintColor(view:) CGColor fix",
            )
            transition_path.write_text(text, encoding="utf-8")
            print("InterfaceV2: fixed ComponentFlow Transition.setTintColor(view:) CGColor animation bug")

    # 2. LiquidLensView: allow hiding all glass capsule & selection bubble chrome while keeping
    #    unmasked `contentView` visible for Interface 2.0's clean icon-only blur tab bar.
    #    IMPORTANT: `self.containerView` is normally a subview of `self.backgroundView.contentView`,
    #    so hiding `backgroundView` without reparenting `containerView` directly onto `self` would
    #    hide every tab icon! Reparent `containerView` first, hide all glass/lens layers, and skip
    #    lens/glass updates while chrome is hidden so no old glass bar can ever show through.
    lens_path = tg / "submodules/TelegramUI/Components/LiquidLens/Sources/LiquidLensView.swift"
    if lens_path.is_file():
        text = lens_path.read_text(encoding="utf-8")
        if "setAorusChromeHidden" not in text:
            text = _replace_once(
                text,
                "    public func setLiftedContainer(view: UIView) {\n",
                "    private var aorusChromeHidden = false\n\n"
                "    /// Interface 2.0: hide glass capsule, selection lens, and punchout masks while\n"
                "    /// reparenting `containerView` onto `self` so tab icons render cleanly over\n"
                "    /// the full-width frosted blur backdrop with zero glass chrome behind them.\n"
                "    public func setAorusChromeHidden(_ hidden: Bool) {\n"
                "        guard self.aorusChromeHidden != hidden else {\n"
                "            return\n"
                "        }\n"
                "        self.aorusChromeHidden = hidden\n"
                "        if hidden {\n"
                "            self.cancelPendingUnlift()\n"
                "            if self.containerView.superview !== self {\n"
                "                self.addSubview(self.containerView)\n"
                "            }\n"
                "            self.backgroundView?.isHidden = true\n"
                "            self.backgroundContainer?.isHidden = true\n"
                "            self.genericBackgroundContainer?.isHidden = true\n"
                "            self.restingBackgroundView.isHidden = true\n"
                "            self.restingBackgroundView.alpha = 0.0\n"
                "            self.lensView?.isHidden = true\n"
                "            self.legacySelectionView?.isHidden = true\n"
                "            self.punchoutView.isHidden = true\n"
                "            self.liftedContainerView.isHidden = true\n"
                "            self.contentView.mask = nil\n"
                "            self.contentView.clipsToBounds = false\n"
                "            self.contentView.layer.cornerRadius = 0.0\n"
                "            if let params = self.params {\n"
                "                let bounds = CGRect(origin: CGPoint(), size: params.size)\n"
                "                self.containerView.frame = bounds\n"
                "                self.contentView.frame = bounds\n"
                "            }\n"
                "        } else {\n"
                "            if let backgroundView = self.backgroundView {\n"
                "                if self.containerView.superview !== backgroundView.contentView {\n"
                "                    backgroundView.contentView.addSubview(self.containerView)\n"
                "                }\n"
                "            } else if let genericBackgroundContainer = self.genericBackgroundContainer {\n"
                "                if self.containerView.superview !== genericBackgroundContainer {\n"
                "                    genericBackgroundContainer.addSubview(self.containerView)\n"
                "                }\n"
                "            }\n"
                "            self.backgroundView?.isHidden = false\n"
                "            self.backgroundContainer?.isHidden = false\n"
                "            self.genericBackgroundContainer?.isHidden = false\n"
                "            self.restingBackgroundView.isHidden = false\n"
                "            self.lensView?.isHidden = false\n"
                "            self.legacySelectionView?.isHidden = false\n"
                "            self.punchoutView.isHidden = false\n"
                "            self.liftedContainerView.isHidden = false\n"
                "            self.contentView.mask = self.legacyContentMaskView\n"
                "            if let params = self.params {\n"
                "                self.update(params: params, transition: .immediate)\n"
                "            }\n"
                "        }\n"
                "    }\n\n"
                "    public func setLiftedContainer(view: UIView) {\n",
                "LiquidLensView chrome toggle",
            )
            text = _replace_once(
                text,
                "        self.params = params\n\n"
                "        transition.setFrame(view: self.containerView, frame: CGRect(origin: CGPoint(), size: params.size))\n",
                "        self.params = params\n\n"
                "        transition.setFrame(view: self.containerView, frame: CGRect(origin: CGPoint(), size: params.size))\n"
                "        if self.aorusChromeHidden {\n"
                "            if self.containerView.superview !== self {\n"
                "                self.addSubview(self.containerView)\n"
                "            }\n"
                "            self.contentView.clipsToBounds = false\n"
                "            self.contentView.layer.cornerRadius = 0.0\n"
                "            transition.setFrame(view: self.contentView, frame: CGRect(origin: CGPoint(), size: params.size))\n"
                "            return\n"
                "        }\n",
                "LiquidLensView skip glass update when chrome hidden",
            )
            text = _replace_once(
                text,
                "    private func updateRestingBackgroundAlpha(transition: ComponentTransition) {\n"
                "        guard let params = self.params else {\n"
                "            return\n"
                "        }\n",
                "    private func updateRestingBackgroundAlpha(transition: ComponentTransition) {\n"
                "        if self.aorusChromeHidden {\n"
                "            self.restingBackgroundView.alpha = 0.0\n"
                "            return\n"
                "        }\n"
                "        guard let params = self.params else {\n"
                "            return\n"
                "        }\n",
                "LiquidLensView resting alpha guard",
            )
            lens_path.write_text(text, encoding="utf-8")
            print("InterfaceV2: added glass-chrome hide hook with containerView reparenting to LiquidLensView")

    # 3. TabBarComponent: hide glass chrome, render sleek icon-only bar just slightly taller than
    #    native Telegram (54pt bar / 50pt items / 1.12x crisp icons), zero tap animations, instant
    #    glitch-free active/inactive ink transitions (including Wall), and skip redundant
    #    measureItemViews + selectedItemViews allocation/layout in V2 (~67% fewer views).
    tab_component_path = tg / "submodules/TelegramUI/Components/TabBarComponent/Sources/TabBarComponent.swift"
    if tab_component_path.is_file():
        text = tab_component_path.read_text(encoding="utf-8")
        if "aorusV2FlatBlur" not in text:
            text = _replace_once(
                text,
                "            let search = component.axis == .horizontal ? component.search : nil\n",
                f"            let aorusV2FlatBlur = {v2_cond} && component.axis == .horizontal && !component.aorusUsesNativeAppearance && component.aorusHeaderFont == nil\n"
                "            let search = (component.axis == .horizontal && !aorusV2FlatBlur) ? component.search : nil\n"
                "            self.liquidLensView.setAorusChromeHidden(aorusV2FlatBlur)\n",
                "TabBarComponent V2 flat blur flag",
            )
            text = _replace_once(
                text,
                "                barHeight = (component.hideTitles && component.axis == .horizontal ? tabBarCompactItemThickness : 56.0) + innerInset * 2.0\n",
                "                barHeight = aorusV2FlatBlur ? 54.0 : ((component.hideTitles && component.axis == .horizontal ? tabBarCompactItemThickness : 56.0) + innerInset * 2.0)\n",
                "TabBarComponent V2 sleek bar height",
            )
            text = _replace_once(
                text,
                "            var titleWidths: [CGFloat] = []\n"
                "            var validIds: [AnyHashable] = []\n"
                "            for index in 0 ..< component.items.count {\n",
                "            var titleWidths: [CGFloat] = []\n"
                "            var validIds: [AnyHashable] = []\n"
                "            if aorusV2FlatBlur {\n"
                "                titleWidths = Array(repeating: 0.0, count: component.items.count)\n"
                "                validIds = component.items.map { $0.id }\n"
                "                if !self.measureItemViews.isEmpty {\n"
                "                    self.measureItemViews.removeAll()\n"
                "                }\n"
                "            } else {\n"
                "            for index in 0 ..< component.items.count {\n",
                "TabBarComponent V2 skip title measurement loop",
            )
            text = _replace_once(
                text,
                "                titleWidths.append(itemSize.width)\n"
                "            }\n\n"
                "            var availableLength: CGFloat = availableSize.width\n",
                "                titleWidths.append(itemSize.width)\n"
                "            }\n"
                "            }\n\n"
                "            var availableLength: CGFloat = availableSize.width\n",
                "TabBarComponent V2 close title measurement skip",
            )
            text = _replace_once(
                text,
                "            let tabsSize = itemsLayout.size\n",
                "            let tabsSize = aorusV2FlatBlur ? CGSize(width: itemsLayout.size.width, height: barHeight) : itemsLayout.size\n",
                "TabBarComponent V2 tabsSize height",
            )
            text = _replace_once(
                text,
                "                var itemFrame = itemsLayout.itemFrames[index]\n",
                "                var itemFrame = itemsLayout.itemFrames[index]\n"
                "                if aorusV2FlatBlur {\n"
                "                    itemFrame = CGRect(x: itemFrame.minX, y: floor((barHeight - 50.0) * 0.5), width: itemFrame.width, height: 50.0)\n"
                "                }\n",
                "TabBarComponent V2 sleek item frame height",
            )
            text = _replace_once(
                text,
                "                let selectedItemView: ComponentView<Empty>\n"
                "                if let current = self.selectedItemViews[item.id] {\n"
                "                    selectedItemView = current\n"
                "                } else {\n"
                "                    selectedItemView = ComponentView()\n"
                "                    self.selectedItemViews[item.id] = selectedItemView\n"
                "                }\n",
                "                let selectedItemView: ComponentView<Empty>?\n"
                "                if aorusV2FlatBlur {\n"
                "                    selectedItemView = nil\n"
                "                    if let staleSelected = self.selectedItemViews.removeValue(forKey: item.id) {\n"
                "                        staleSelected.view?.removeFromSuperview()\n"
                "                    }\n"
                "                } else if let current = self.selectedItemViews[item.id] {\n"
                "                    selectedItemView = current\n"
                "                } else {\n"
                "                    let created = ComponentView<Empty>()\n"
                "                    self.selectedItemViews[item.id] = created\n"
                "                    selectedItemView = created\n"
                "                }\n",
                "TabBarComponent V2 skip hidden selectedItemViews allocation",
            )
            text = _replace_once(
                text,
                "                let _ = itemView.update(\n"
                "                    transition: self.aorusIsPreview ? .immediate : itemTransition,\n"
                "                    component: AnyComponent(ItemComponent(\n"
                "                        item: item,\n"
                "                        theme: component.theme,\n"
                "                        isSearchActive: search?.isActive == true,\n"
                "                        showsTitle: aorusShowsTitles && (component.aorusUsesNativeAppearance || !(AorusTabBarSettings.current.selectedTitleOnly && item.id != component.selectedId)),\n"
                "                        isSelected: false,\n"
                "                        tintSelectedItem: component.tintSelectedItem,\n"
                "                        isSystemLayout: isSystemLayout,\n"
                "                        isUnconstrained: false,\n"
                "                        aorusUsesNativeAppearance: component.aorusUsesNativeAppearance,\n"
                "                        aorusHeaderFont: component.aorusHeaderFont\n"
                "                    )),\n"
                "                    environment: {},\n"
                "                    containerSize: itemSize\n"
                "                )\n"
                "                let _ = selectedItemView.update(\n",
                "                let _ = itemView.update(\n"
                "                    transition: self.aorusIsPreview ? .immediate : itemTransition,\n"
                "                    component: AnyComponent(ItemComponent(\n"
                "                        item: item,\n"
                "                        theme: component.theme,\n"
                "                        isSearchActive: search?.isActive == true,\n"
                "                        showsTitle: aorusShowsTitles && (component.aorusUsesNativeAppearance || !(AorusTabBarSettings.current.selectedTitleOnly && item.id != component.selectedId)),\n"
                "                        isSelected: aorusV2FlatBlur ? isItemSelected : false,\n"
                "                        tintSelectedItem: component.tintSelectedItem,\n"
                "                        isSystemLayout: isSystemLayout,\n"
                "                        isUnconstrained: false,\n"
                "                        aorusUsesNativeAppearance: component.aorusUsesNativeAppearance,\n"
                "                        aorusHeaderFont: component.aorusHeaderFont,\n"
                "                        isV2FlatBlur: aorusV2FlatBlur\n"
                "                    )),\n"
                "                    environment: {},\n"
                "                    containerSize: itemSize\n"
                "                )\n"
                "                if let selectedItemView {\n"
                "                let _ = selectedItemView.update(\n",
                "TabBarComponent V2 direct selected tint and skip selectedItemView update",
            )
            text = _replace_once(
                text,
                "                    environment: {},\n"
                "                    containerSize: itemSize\n"
                "                )\n"
                "                \n"
                "                if isItemSelected {\n"
                "                    selectedItemFrame = itemFrame\n"
                "                }\n"
                "                \n"
                "                if let itemComponentView = itemView.view as? ItemComponent.View, let selectedItemComponentView = selectedItemView.view as? ItemComponent.View {\n",
                "                    environment: {},\n"
                "                    containerSize: itemSize\n"
                "                )\n"
                "                }\n"
                "                \n"
                "                if isItemSelected {\n"
                "                    selectedItemFrame = itemFrame\n"
                "                }\n"
                "                \n"
                "                if aorusV2FlatBlur {\n"
                "                    if let itemComponentView = itemView.view as? ItemComponent.View {\n"
                "                        if itemComponentView.superview == nil {\n"
                "                            itemComponentView.isUserInteractionEnabled = false\n"
                "                            self.liquidLensView.contentView.addSubview(itemComponentView)\n"
                "                        }\n"
                "                        itemTransition.setAlpha(view: itemComponentView, alpha: 1.0)\n"
                "                        itemTransition.setFrame(view: itemComponentView, frame: itemFrame)\n"
                "                    }\n"
                "                } else if let itemComponentView = itemView.view as? ItemComponent.View, let selectedItemComponentView = selectedItemView?.view as? ItemComponent.View {\n",
                "TabBarComponent V2 fast single-layer item layout",
            )
            text = _replace_once(
                text,
                "                    if let previousComponent, previousComponent.selectedId != item.id, isItemSelected {\n"
                "                        itemComponentView.playSelectionAnimation()\n"
                "                        selectedItemComponentView.playSelectionAnimation()\n"
                "                    }\n",
                "                    if !aorusV2FlatBlur, let previousComponent, previousComponent.selectedId != item.id, isItemSelected {\n"
                "                        itemComponentView.playSelectionAnimation()\n"
                "                        selectedItemComponentView.playSelectionAnimation()\n"
                "                    }\n",
                "TabBarComponent disable tap animations in V2",
            )
            text = _replace_once(
                text,
                "    let aorusUsesNativeAppearance: Bool\n"
                "    let aorusHeaderFont: UIFont?\n"
                "    \n"
                "    init(item: TabBarComponent.Item, theme: PresentationTheme, isSearchActive: Bool, showsTitle: Bool, isSelected: Bool, tintSelectedItem: Bool, isSystemLayout: Bool, isUnconstrained: Bool, aorusUsesNativeAppearance: Bool, aorusHeaderFont: UIFont?) {\n"
                "        self.item = item\n"
                "        self.theme = theme\n"
                "        self.isSearchActive = isSearchActive\n"
                "        self.showsTitle = showsTitle\n"
                "        self.isSelected = isSelected\n"
                "        self.tintSelectedItem = tintSelectedItem\n"
                "        self.isSystemLayout = isSystemLayout\n"
                "        self.isUnconstrained = isUnconstrained\n"
                "        self.aorusUsesNativeAppearance = aorusUsesNativeAppearance\n"
                "        self.aorusHeaderFont = aorusHeaderFont\n"
                "    }\n",
                "    let aorusUsesNativeAppearance: Bool\n"
                "    let aorusHeaderFont: UIFont?\n"
                "    let isV2FlatBlur: Bool\n"
                "    \n"
                "    init(item: TabBarComponent.Item, theme: PresentationTheme, isSearchActive: Bool, showsTitle: Bool, isSelected: Bool, tintSelectedItem: Bool, isSystemLayout: Bool, isUnconstrained: Bool, aorusUsesNativeAppearance: Bool, aorusHeaderFont: UIFont?, isV2FlatBlur: Bool = false) {\n"
                "        self.item = item\n"
                "        self.theme = theme\n"
                "        self.isSearchActive = isSearchActive\n"
                "        self.showsTitle = showsTitle\n"
                "        self.isSelected = isSelected\n"
                "        self.tintSelectedItem = tintSelectedItem\n"
                "        self.isSystemLayout = isSystemLayout\n"
                "        self.isUnconstrained = isUnconstrained\n"
                "        self.aorusUsesNativeAppearance = aorusUsesNativeAppearance\n"
                "        self.aorusHeaderFont = aorusHeaderFont\n"
                "        self.isV2FlatBlur = isV2FlatBlur\n"
                "    }\n",
                "ItemComponent isV2FlatBlur property",
            )
            text = _replace_once(
                text,
                "        if lhs.isUnconstrained != rhs.isUnconstrained || lhs.aorusUsesNativeAppearance != rhs.aorusUsesNativeAppearance || lhs.aorusHeaderFont != rhs.aorusHeaderFont {\n"
                "            return false\n"
                "        }\n"
                "        return true\n",
                "        if lhs.isUnconstrained != rhs.isUnconstrained || lhs.aorusUsesNativeAppearance != rhs.aorusUsesNativeAppearance || lhs.aorusHeaderFont != rhs.aorusHeaderFont || lhs.isV2FlatBlur != rhs.isV2FlatBlur {\n"
                "            return false\n"
                "        }\n"
                "        return true\n",
                "ItemComponent isV2FlatBlur equality",
            )
            text = _replace_once(
                text,
                "            // AorusGram: the theme's colour for a tab not chosen (aorus_tab_settings.patch_theme_tab_colours).\n"
                "            let unselectedColor = component.aorusUsesNativeAppearance ? tabBarUnselectedItemColor(theme: component.theme) : component.theme.rootController.tabBar.textColor\n"
                "            let aorusAppearance = AorusTabBarSettings.current.appearance(dark: component.theme.overallDarkAppearance)\n"
                "            let aorusHasCustomInk = !component.aorusUsesNativeAppearance && (component.isSelected ? aorusAppearance.active : aorusAppearance.inactive) != nil\n"
                "            let iconTintColor = (component.isSelected && component.tintSelectedItem && !component.isSearchActive) ? component.theme.rootController.tabBar.selectedTextColor : unselectedColor\n",
                "            // AorusGram: the theme's colour for a tab not chosen (aorus_tab_settings.patch_theme_tab_colours).\n"
                "            let unselectedColor = component.aorusUsesNativeAppearance ? tabBarUnselectedItemColor(theme: component.theme) : component.theme.rootController.tabBar.textColor\n"
                "            let aorusV2BlurBar = component.isV2FlatBlur\n"
                "            let aorusV2IconScale: CGFloat = aorusV2BlurBar ? 1.12 : 1.0\n"
                "            let aorusAppearance = AorusTabBarSettings.current.appearance(dark: component.theme.overallDarkAppearance)\n"
                "            let aorusHasCustomInk = !component.aorusUsesNativeAppearance && (component.isSelected ? aorusAppearance.active : aorusAppearance.inactive) != nil\n"
                "            let aorusUnselectedColor: UIColor = (aorusV2BlurBar && !aorusHasCustomInk) ? (component.theme.overallDarkAppearance ? UIColor(white: 1.0, alpha: 0.56) : UIColor(white: 0.0, alpha: 0.44)) : unselectedColor\n"
                "            let aorusSelectedColor: UIColor = (aorusV2BlurBar && !aorusHasCustomInk) ? (component.theme.overallDarkAppearance ? UIColor.white : UIColor.black) : component.theme.rootController.tabBar.selectedTextColor\n"
                "            let iconTintColor = (component.isSelected && component.tintSelectedItem && !component.isSearchActive) ? aorusSelectedColor : aorusUnselectedColor\n",
                "TabBarComponent V2 gray inactive / white active colors and icon scale",
            )
            text = _replace_once(
                text,
                "            let animationIconHalfWidth: CGFloat = 27.0 * 0.5 + 3.0\n",
                "            let animationIconHalfWidth: CGFloat = (27.0 * 0.5 + 3.0) * aorusV2IconScale\n",
                "TabBarComponent V2 badge anchor width",
            )
            text = _replace_once(
                text,
                "                    let iconSize = animationIcon.update(\n"
                "                        transition: iconTransition,\n"
                "                        component: AnyComponent(LottieComponent(\n"
                "                            content: LottieComponent.AppBundleContent(\n"
                "                                name: animationName\n"
                "                            ),\n"
                "                            color: iconTintColor,\n"
                "                            placeholderColor: nil,\n"
                "                            startingPosition: .end,\n"
                "                            size: CGSize(width: floor(48.0 * animationScale), height: floor(48.0 * animationScale)),\n"
                "                            loop: false\n"
                "                        )),\n"
                "                        environment: {},\n"
                "                        containerSize: CGSize(width: floor(48.0 * animationScale), height: floor(48.0 * animationScale))\n",
                "                    let iconSize = animationIcon.update(\n"
                "                        transition: aorusV2BlurBar ? .immediate : iconTransition,\n"
                "                        component: AnyComponent(LottieComponent(\n"
                "                            content: LottieComponent.AppBundleContent(\n"
                "                                name: animationName\n"
                "                            ),\n"
                "                            color: iconTintColor,\n"
                "                            placeholderColor: nil,\n"
                "                            startingPosition: .end,\n"
                "                            size: CGSize(width: floor(48.0 * animationScale * aorusV2IconScale), height: floor(48.0 * animationScale * aorusV2IconScale)),\n"
                "                            loop: false\n"
                "                        )),\n"
                "                        environment: {},\n"
                "                        containerSize: CGSize(width: floor(48.0 * animationScale * aorusV2IconScale), height: floor(48.0 * animationScale * aorusV2IconScale))\n",
                "TabBarComponent V2 crisp animated tab icons with instant tint",
            )
            text = _replace_once(
                text,
                "let iconImage = aorusTabBarImage(aorusStillImage ?? (component.isSelected ? tabBarItem.selectedImage : tabBarItem.image), customInk: aorusHasCustomInk, isAvatar: tabBarItem.ringSelection)\n"
                "                    let iconSize = imageIcon.update(\n"
                "                        transition: iconTransition,\n"
                "                        component: AnyComponent(Image(\n"
                "                            image: iconImage,\n"
                "                            tintColor: iconImage?.renderingMode == .alwaysTemplate ? iconTintColor : nil,\n"
                "                            contentMode: .center\n"
                "                        )),\n",
                "let aorusRawIcon = aorusStillImage ?? ((component.isSelected || (aorusV2BlurBar && tabBarItem.aorusTabIdentifier == \"wall\")) ? (tabBarItem.selectedImage ?? tabBarItem.image) : tabBarItem.image)\n"
                "                    let iconImage = aorusTabBarImage(aorusRawIcon, customInk: aorusHasCustomInk || aorusV2BlurBar, isAvatar: tabBarItem.ringSelection)\n"
                "                    let aorusScaledImageSize: CGSize? = aorusV2BlurBar ? iconImage.map { CGSize(width: round($0.size.width * aorusV2IconScale), height: round($0.size.height * aorusV2IconScale)) } : nil\n"
                "                    let iconSize = imageIcon.update(\n"
                "                        transition: aorusV2BlurBar ? .immediate : iconTransition,\n"
                "                        component: AnyComponent(Image(\n"
                "                            image: iconImage,\n"
                "                            tintColor: iconImage?.renderingMode == .alwaysTemplate ? iconTintColor : nil,\n"
                "                            size: aorusScaledImageSize,\n"
                "                            contentMode: aorusV2BlurBar ? .scaleAspectFit : .center\n"
                "                        )),\n",
                "TabBarComponent V2 crisp static template icons (including Wall) with instant tint",
            )
            text = _replace_once(
                text,
                "                        iconTransition.setFrame(view: imageIconView, frame: iconFrame)\n",
                "                        iconTransition.setFrame(view: imageIconView, frame: iconFrame)\n"
                "                        if aorusV2BlurBar {\n"
                "                            let selectedAvatar = tabBarItem.ringSelection && component.isSelected\n"
                "                            aorusUpdateTabAvatarRing(imageIconView, size: iconSize, color: selectedAvatar ? aorusSelectedColor : nil)\n"
                "                        }\n",
                "TabBarComponent V2 avatar selection ring",
            )
            text = _replace_once(
                text,
                "                            size: CGSize(width: 48.0, height: 48.0),\n"
                "                            loop: false\n"
                "                        )),\n"
                "                        environment: {},\n"
                "                        containerSize: CGSize(width: 48.0, height: 48.0)\n",
                "                            size: CGSize(width: floor(48.0 * aorusV2IconScale), height: floor(48.0 * aorusV2IconScale)),\n"
                "                            loop: false\n"
                "                        )),\n"
                "                        environment: {},\n"
                "                        containerSize: CGSize(width: floor(48.0 * aorusV2IconScale), height: floor(48.0 * aorusV2IconScale))\n",
                "TabBarComponent V2 crisp custom animated icons",
            )
            tab_component_path.write_text(text, encoding="utf-8")
            print("InterfaceV2: configured sleek optimized flat-blur TabBarComponent with instant tint and no tap animations")

    # 4. Feather one light blur into the scrolling content. Keep the child's bottom
    # edge effect out of the same area to avoid stacking a second shadow.
    for rel, anchor in (
        ("submodules/ChatListUI/Sources/ChatListContainerItemNode.swift", "        self.edgeEffectView.isHidden = AorusOldInterface.isEnabled // AorusGram: old interface\n"),
        ("submodules/ContactListUI/Sources/ContactsControllerNode.swift", "        self.edgeEffectView.isHidden = AorusOldInterface.isEnabled // AorusGram: old interface\n"),
        ("submodules/CallListUI/Sources/CallListControllerNode.swift", "        self.edgeEffectView.isHidden = AorusOldInterface.isEnabled // AorusGram: old interface\n"),
        ("submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreen.swift", "        self.edgeEffectView.isHidden = AorusOldInterface.isEnabled // AorusGram: old interface: no fade over the classic tab bar\n"),
    ):
        child_path = tg / rel
        if child_path.is_file():
            ctext = child_path.read_text(encoding="utf-8")
            v2_hide = f"        if {v2_cond} {{ self.edgeEffectView.isHidden = true }}\n"
            if v2_hide not in ctext and anchor in ctext:
                # Keep the exact `anchor` line untouched so downstream patches (e.g. aorus_max_interface)
                # that anchor on it continue to match cleanly.
                ctext = _replace_once(ctext, anchor, anchor + v2_hide, f"{child_path.name} hide bottom black fade in V2")
                child_path.write_text(ctext, encoding="utf-8")

    node_path = tg / "submodules/TabBarUI/Sources/TabBarContollerNode.swift"
    if node_path.is_file():
        text = node_path.read_text(encoding="utf-8")
        if "aorusV2BlurBackdropView" not in text:
            text = _replace_once(
                text,
                "    private var aorusPreviewDragCenter: CGPoint?\n",
                "    private var aorusPreviewDragCenter: CGPoint?\n"
                "    private var aorusV2BlurBackdropView: BlurredBackgroundView?\n"
                "    private var aorusV2BackdropState: (size: CGSize, isDark: Bool, cornerRadius: CGFloat, reduced: Bool)?\n",
                "TabBarContollerNode V2 blur backdrop property",
            )
            text = _replace_once(
                text,
                "            if let tabBarView = self.tabBarView.view {\n"
                "                self.view.bringSubviewToFront(tabBarView)\n"
                "            }\n",
                "            if let tabBarView = self.tabBarView.view {\n"
                "                self.view.bringSubviewToFront(tabBarView)\n"
                "                if let backdrop = self.aorusV2BlurBackdropView, tabBarView.superview === self.view {\n"
                "                    self.view.insertSubview(backdrop, belowSubview: tabBarView)\n"
                "                }\n"
                "            }\n",
                "TabBarContollerNode keep V2 blur backdrop above new tab on tab switch",
            )
            text = _replace_once(
                text,
                "        if let current = self.tabBarView.view, current !== previous {\n"
                "            self.view.insertSubview(current, belowSubview: previous)\n"
                "        }\n",
                "        if let current = self.tabBarView.view, current !== previous {\n"
                "            self.view.insertSubview(current, belowSubview: previous)\n"
                "            if let backdrop = self.aorusV2BlurBackdropView {\n"
                "                self.view.insertSubview(backdrop, belowSubview: current)\n"
                "            }\n"
                "        }\n",
                "TabBarContollerNode keep V2 blur backdrop below rebuilt bar on resume",
            )
            text = _replace_once(
                text,
                "                hideTitles: UserDefaults.standard.bool(forKey: \"aorusgram_hide_tab_titles\"),\n"
                "                compactPanel: UserDefaults.standard.bool(forKey: \"aorusgram_compact_tab_bar\")\n",
                f"                hideTitles: UserDefaults.standard.bool(forKey: \"aorusgram_hide_tab_titles\") || ({v2_cond}),\n"
                "                compactPanel: UserDefaults.standard.bool(forKey: \"aorusgram_compact_tab_bar\") && !aorusV2FlatBlur\n",
                "TabBarContollerNode V2 hideTitles and full-width spacing",
            )
            text = _replace_once(
                text,
                "        if isSystemLayout {\n"
                "            // iOS 27 floats the bar at least 21pt above the bottom edge and from the sides (`minimumPlatterInsets`),\n"
                "            // and higher by as much as the safe area reaches past the home affordance's 21pt allowance in a 34pt\n"
                "            // portrait inset.\n"
                "            tabBarBottomInset = max(max(21.0, params.layout.insets(options: []).bottom - 13.0), keyboardBottomInset)\n"
                "            tabBarSideInset = 21.0\n"
                "        } else {\n"
                "            tabBarBottomInset = max(panelsBottomInset, keyboardBottomInset)\n"
                "            tabBarSideInset = sideInset\n"
                "        }\n",
                f"        let aorusV2FlatBlur = {v2_cond} && sidePlacement == nil\n"
                "        if aorusV2FlatBlur {\n"
                "            tabBarBottomInset = max(max(4.0, params.layout.insets(options: []).bottom - 6.0), keyboardBottomInset)\n"
                "            tabBarSideInset = 6.0\n"
                "        } else if isSystemLayout {\n"
                "            // iOS 27 floats the bar at least 21pt above the bottom edge and from the sides (`minimumPlatterInsets`),\n"
                "            // and higher by as much as the safe area reaches past the home affordance's 21pt allowance in a 34pt\n"
                "            // portrait inset.\n"
                "            tabBarBottomInset = max(max(21.0, params.layout.insets(options: []).bottom - 13.0), keyboardBottomInset)\n"
                "            tabBarSideInset = 21.0\n"
                "        } else {\n"
                "            tabBarBottomInset = max(panelsBottomInset, keyboardBottomInset)\n"
                "            tabBarSideInset = sideInset\n"
                "        }\n",
                "TabBarContollerNode V2 bar insets",
            )
            text = _replace_once(
                text,
                "            tabBarFrameTransition.updateFrame(view: tabBarComponentView, frame: tabBarFrame)\n"
                "            transition.updateAlpha(layer: tabBarComponentView.layer, alpha: tabBarAlpha)\n",
                "            if aorusV2FlatBlur {\n"
                "                self.aorusUpdateV2BlurBackdrop(containerSize: params.layout.size, tabBarFrame: tabBarFrame, bottomPadding: keyboardBottomInset > 0.0 ? 8.0 : tabBarBottomInset, tabBarComponentView: tabBarComponentView, alpha: self.tabBarHidden ? 0.0 : tabBarAlpha, frameTransition: tabBarFrameTransition, alphaTransition: transition)\n"
                "            } else if let backdrop = self.aorusV2BlurBackdropView {\n"
                "                backdrop.removeFromSuperview()\n"
                "                self.aorusV2BlurBackdropView = nil\n"
                "                self.aorusV2BackdropState = nil\n"
                "            }\n"
                "            tabBarFrameTransition.updateFrame(view: tabBarComponentView, frame: tabBarFrame)\n"
                "            transition.updateAlpha(layer: tabBarComponentView.layer, alpha: tabBarAlpha)\n",
                "TabBarContollerNode V2 blur backdrop layout",
            )
            text = _replace_once(
                text,
                "        self.aorusLifecycleObservers = [\n",
                "        self.aorusLifecycleObservers = [\n"
                "            aorusCenter.addObserver(forName: UIAccessibility.reduceTransparencyStatusDidChangeNotification, object: nil, queue: .main) { [weak self] _ in\n"
                "                guard let self, self.aorusV2BlurBackdropView != nil else { return }\n"
                "                self.requestUpdate()\n"
                "            },\n",
                "TabBarContollerNode V2 transparency settings",
            )
            text = _replace_once(
                text,
                "        self.tabBarView = ComponentView()\n",
                f"        if {v2_cond}, self.aorusV2BlurBackdropView != nil {{\n"
                "            self.aorusV2BackdropState = nil\n"
                "            self.requestUpdate()\n"
                "            return\n"
                "        }\n"
                "        previous.isUserInteractionEnabled = false\n"
                "        self.tabBarView = ComponentView()\n",
                "V2 preserve the flat tab bar on resume",
            )
            backdrop_helper = (
                """    private final class AorusFadeMask: UIView {
        override class var layerClass: AnyClass { return CAGradientLayer.self }
    }

    private static func aorusBackdropFrame(containerSize: CGSize, bar: CGRect, bottomPadding: CGFloat, preview: Bool, reduced: Bool, blurRadius: CGFloat) -> CGRect {
        if preview { return CGRect(origin: .zero, size: containerSize) }
        // Keep the fade attached to the icons even when the keyboard lifts the bar.
        let top = max(0.0, bar.minY - (reduced ? 0.0 : 22.0))
        // Put the filter's lower edge outside the last visible pixel. A lifted bar
        // ends at the keyboard, and an opaque bar needs no sampling margin.
        let bottom = bar.maxY + bottomPadding
        let overscan = !reduced && abs(bottom - containerSize.height) < 0.5 ? ceil(3.0 * blurRadius) : 0.0
        return CGRect(x: 0.0, y: top, width: containerSize.width, height: max(0.0, bottom + overscan - top))
    }

    private func aorusUpdateV2BlurBackdrop(containerSize: CGSize, tabBarFrame: CGRect, bottomPadding: CGFloat, tabBarComponentView: UIView, alpha: CGFloat, frameTransition: ContainedViewLayoutTransition, alphaTransition: ContainedViewLayoutTransition) {
        let isDark = self.theme.overallDarkAppearance
        let reduced = UIAccessibility.isReduceTransparencyEnabled
        let blurRadius: CGFloat = 5.0
        let cornerRadius: CGFloat = self.aorusIsPreview ? 22.0 : 0.0
        let backdrop: BlurredBackgroundView
        if let existing = self.aorusV2BlurBackdropView {
            backdrop = existing
        } else {
            backdrop = BlurredBackgroundView(color: nil, enableBlur: !reduced, customBlurRadius: blurRadius)
            backdrop.isUserInteractionEnabled = false
            self.aorusV2BlurBackdropView = backdrop
        }
        guard tabBarComponentView.superview === self.view else {
            backdrop.isHidden = true
            return
        }
        if backdrop.superview !== self.view || (self.view.subviews.firstIndex(of: backdrop) ?? 0) > (self.view.subviews.firstIndex(of: tabBarComponentView) ?? 0) {
            self.view.insertSubview(backdrop, belowSubview: tabBarComponentView)
        }
        let backdropFrame = Self.aorusBackdropFrame(containerSize: containerSize, bar: tabBarFrame, bottomPadding: bottomPadding, preview: self.aorusIsPreview, reduced: reduced, blurRadius: blurRadius)
        frameTransition.updateFrame(view: backdrop, frame: backdropFrame)
        let needsUpdate = self.aorusV2BackdropState.map { $0.size != backdropFrame.size || $0.isDark != isDark || $0.cornerRadius != cornerRadius || $0.reduced != reduced } ?? true
        if needsUpdate {
            self.aorusV2BackdropState = (backdropFrame.size, isDark, cornerRadius, reduced)
            let solid = UIColor(white: isDark ? 0.12 : 0.96, alpha: 1.0)
            backdrop.updateColor(color: reduced ? solid : .clear, enableBlur: !reduced, forceKeepBlur: !reduced, transition: .immediate)
            backdrop.update(size: backdropFrame.size, cornerRadius: cornerRadius, transition: frameTransition)
            if let effect = backdrop.effectView {
                // Mask the effect itself so UIKit can forward the mask to its backdrop.
                // Tint lives inside the same mask. Nothing draws a line above the fade.
                effect.contentView.backgroundColor = solid.withAlphaComponent(isDark ? 0.08 : 0.12)
                let mask = (effect.mask as? AorusFadeMask) ?? AorusFadeMask()
                CATransaction.begin()
                CATransaction.setDisableActions(true)
                mask.frame = CGRect(origin: .zero, size: backdropFrame.size)
                if let gradient = mask.layer as? CAGradientLayer {
                    gradient.colors = [CGFloat(0), 0.05, 0.3, 0.72, 0.96, 1.0].map { UIColor(white: 0.0, alpha: $0).cgColor }
                    gradient.locations = [0.0, 0.12, 0.28, 0.47, 0.63, 0.76]
                    gradient.startPoint = CGPoint(x: 0.5, y: 0.0)
                    gradient.endPoint = CGPoint(x: 0.5, y: min(1.0, 80.0 / max(1.0, backdropFrame.height)))
                }
                effect.mask = mask
                CATransaction.commit()
            } else if !reduced {
                backdrop.updateColor(color: solid, enableBlur: false, transition: .immediate)
            }
        }
"""
                "        if alpha > 0.001 {\n"
                "            backdrop.isHidden = false\n"
                "            alphaTransition.updateAlpha(layer: backdrop.layer, alpha: alpha)\n"
                "        } else if case .immediate = alphaTransition {\n"
                "            backdrop.layer.opacity = 0.0\n"
                "            backdrop.isHidden = true\n"
                "        } else {\n"
                "            alphaTransition.updateAlpha(layer: backdrop.layer, alpha: 0.0, completion: { [weak backdrop] completed in\n"
                "                if completed, let backdrop, backdrop.layer.opacity <= 0.001 {\n"
                "                    backdrop.isHidden = true\n"
                "                }\n"
                "            })\n"
                "        }\n"
                "    }\n\n"
            )
            text = _replace_once(
                text,
                "    func updateTheme(_ theme: PresentationTheme) {\n",
                backdrop_helper + "    func updateTheme(_ theme: PresentationTheme) {\n",
                "TabBarContollerNode V2 blur backdrop helper",
            )
            node_path.write_text(text, encoding="utf-8")
            print("InterfaceV2: added feathered tab bar blur")

    # 5. TabBarController: silky crossfade/depth tab switching in Interface 2.0 with clean
    #    allowsGroupOpacity teardown on interrupted/rapid tab switches and crisp Taptic feedback.
    controller_path = tg / "submodules/TabBarUI/Sources/TabBarController.swift"
    if controller_path.is_file():
        text = controller_path.read_text(encoding="utf-8")
        if "aorusV2SmoothTabs" not in text:
            text = _replace_once(
                text,
                "        var transitionScale: CGFloat = 0.998\n"
                "        if let currentView = self.currentController?.view, currentView.frame.height > 3.0 {\n"
                "            transitionScale = (currentView.frame.height - 3.0) / currentView.frame.height\n"
                "        }\n",
                f"        let aorusV2SmoothTabs = {v2_cond}\n"
                "        if aorusV2SmoothTabs && UIAccessibility.isReduceMotionEnabled { animated = false }\n"
                "        var transitionScale: CGFloat = aorusV2SmoothTabs ? 0.988 : 0.998\n"
                "        if !aorusV2SmoothTabs, let currentView = self.currentController?.view, currentView.frame.height > 3.0 {\n"
                "            transitionScale = (currentView.frame.height - 3.0) / currentView.frame.height\n"
                "        }\n",
                "TabBarController V2 smooth transition scale",
            )
            text = _replace_once(
                text,
                "            if animated {\n"
                "                currentController.view.layer.animateScale(from: 1.0, to: transitionScale, duration: 0.12, timingFunction: kCAMediaTimingFunctionSpring, removeOnCompletion: false, completion: { completed in\n"
                "                    if completed {\n"
                "                        currentController.view.layer.removeAllAnimations()\n"
                "                    }\n"
                "                })\n"
                "            }\n",
                "            if animated {\n"
                "                currentController.view.layer.allowsGroupOpacity = false\n"
                "                if aorusV2SmoothTabs {\n"
                "                    // The incoming tab owns the commit. No delayed completion may clear a later selection's animations.\n"
                "                    currentController.view.layer.animateScale(from: 1.0, to: transitionScale, duration: 0.18, timingFunction: kCAMediaTimingFunctionSpring)\n"
                "                    currentController.view.layer.animateAlpha(from: 1.0, to: 0.0, duration: 0.18, timingFunction: CAMediaTimingFunctionName.easeOut.rawValue)\n"
                "                } else {\n"
                "                    currentController.view.layer.animateScale(from: 1.0, to: transitionScale, duration: 0.12, timingFunction: kCAMediaTimingFunctionSpring, removeOnCompletion: false, completion: { completed in\n"
                "                        if completed {\n"
                "                            currentController.view.layer.removeAllAnimations()\n"
                "                        }\n"
                "                    })\n"
                "                }\n"
                "            }\n",
                "TabBarController V2 smooth outgoing tab animation",
            )
            text = _replace_once(
                text,
                "                currentController.view.layer.animateScale(from: transitionScale, to: 1.0, duration: 0.15, delay: 0.1, timingFunction: kCAMediaTimingFunctionSpring)\n"
                "                currentController.view.layer.allowsGroupOpacity = true\n"
                "                currentController.view.layer.animateAlpha(from: 0.0, to: 1.0, duration: 0.1, completion: { [weak self] completed in\n"
                "                    if completed {\n"
                "                        currentController.view.layer.allowsGroupOpacity = false\n"
                "                    }\n"
                "                    selectionTransition.complete()\n"
                "                    self?.tabSelectionTransitions.removeAll(where: { $0 === selectionTransition })\n"
                "                })\n",
                "                currentController.view.layer.removeAnimation(forKey: \"opacity\")\n"
                "                currentController.view.layer.removeAnimation(forKey: \"transform.scale\")\n"
                "                currentController.view.layer.opacity = 1.0\n"
                "                if aorusV2SmoothTabs {\n"
                "                    currentController.view.layer.animateScale(from: 0.988, to: 1.0, duration: 0.24, delay: 0.0, timingFunction: kCAMediaTimingFunctionSpring)\n"
                "                    currentController.view.layer.allowsGroupOpacity = true\n"
                "                    currentController.view.layer.animateAlpha(from: 0.0, to: 1.0, duration: 0.18, timingFunction: CAMediaTimingFunctionName.easeOut.rawValue, completion: { [weak self] _ in\n"
                "                        currentController.view.layer.allowsGroupOpacity = false\n"
                "                        selectionTransition.complete()\n"
                "                        self?.tabSelectionTransitions.removeAll(where: { $0 === selectionTransition })\n"
                "                    })\n"
                "                } else {\n"
                "                    currentController.view.layer.animateScale(from: transitionScale, to: 1.0, duration: 0.15, delay: 0.1, timingFunction: kCAMediaTimingFunctionSpring)\n"
                "                    currentController.view.layer.allowsGroupOpacity = true\n"
                "                    currentController.view.layer.animateAlpha(from: 0.0, to: 1.0, duration: 0.1, completion: { [weak self] completed in\n"
                "                        if completed {\n"
                "                            currentController.view.layer.allowsGroupOpacity = false\n"
                "                        }\n"
                "                        selectionTransition.complete()\n"
                "                        self?.tabSelectionTransitions.removeAll(where: { $0 === selectionTransition })\n"
                "                    })\n"
                "                }\n",
                "TabBarController V2 smooth incoming tab animation",
            )
            text = _replace_once(
                text,
                "                if strongSelf.selectedIndex != index { AorusTabBarFeedback.selection() }\n",
                f"                if strongSelf.selectedIndex != index {{ AorusTabBarFeedback.selection(v2DefaultSoft: {v2_cond}) }}\n",
                "TabBarController V2 crisp haptic feedback",
            )
            controller_path.write_text(text, encoding="utf-8")
            print("InterfaceV2: upgraded tab switch animations")


def patch_interface_v2_run_switch(tg: Path) -> None:
    """Hold every place that draws Interface 2.0 to the choice the run started with.

    Telegram, the old interface and Interface 2.0 are three whole interfaces, and a run draws one.
    The old interface is decided once at start. Interface 2.0 was read from its switch at every
    place that draws it -- some forty, written by this file, the personalization pass and a few
    others -- and a switch read live is how the three got mixed: flipping it, or turning the old
    interface on, which turns it off, changed whatever was built afterwards and left the rest. The
    old interface came out with a glass profile over it; an Interface 2.0 profile came back with
    Telegram's small round photo, its first-touch collapse and its stretch.

    Every pass now writes the run's choice (`AorusInterfaceV2Run`, Display) where it used to read
    the switch. Run last, this gives each file outside Display that uses it the import it needs,
    and refuses any spelling of the switch's key left outside the three files meant to hold it,
    so a live read added later in any form fails the build here rather than bringing the mixing
    back.
    """
    _patch_v2_tab_bar_and_transitions(tg)
    submodules = tg / "submodules"
    readers = 0
    leftovers = []
    for path in sorted(submodules.rglob("*")):
        if path.suffix not in (".swift", ".m", ".mm", ".h"):
            continue
        relative = path.relative_to(tg).as_posix()
        if relative.startswith(_RUN_SWITCH_KEY_HOLDERS):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if '"' + INTERFACE_V2_KEY + '"' in text:
            leftovers.append(relative)
        if path.suffix != ".swift" or "AorusInterfaceV2Run." not in text:
            continue
        readers += 1
        if relative.startswith("submodules/Display/") or "\nimport Display\n" in "\n" + text:
            continue
        build_text = _module_build(path, tg).read_text(encoding="utf-8")
        if '"//submodules/Display"' not in build_text and '"//submodules/Display:Display"' not in build_text:
            raise RuntimeError(f"InterfaceV2: {relative} asks the run's choice from a module without Display")
        lines = text.split("\n")
        last_import = max(index for index, line in enumerate(lines) if line.startswith("import "))
        lines.insert(last_import + 1, "import Display")
        path.write_text("\n".join(lines), encoding="utf-8")
    if leftovers:
        raise RuntimeError("InterfaceV2: the switch is still read live in " + ", ".join(leftovers))
    if readers == 0:
        raise RuntimeError("InterfaceV2: nothing asks the run's choice -- the passes that draw Interface 2.0 have moved")
    print(f"InterfaceV2: {readers} files draw from the run's choice")


def _patch_native_light_base(tg: Path) -> None:
    path = tg / "submodules/TelegramPresentationData/Sources/MakePresentationTheme.swift"
    source = path.read_text()
    if "let aorusNativeLight" in source:
        return
    source = _replace_once(source, "import TelegramCore\n", "import TelegramCore\nimport Display\n", "native light base import")
    source = _replace_once(source,
        "            let defaultTheme = makeDefaultPresentationTheme(reference: reference, extendingThemeReference: extendingThemeReference, serviceBackgroundColor: serviceBackgroundColor, preview: preview)",
        "            let aorusNativeLight = AorusInterfaceV2Run.isEnabled && reference == .dayClassic\n"
        "            let defaultTheme = makeDefaultPresentationTheme(reference: aorusNativeLight ? .day : reference, extendingThemeReference: extendingThemeReference ?? (aorusNativeLight ? themeReference : nil), serviceBackgroundColor: serviceBackgroundColor, preview: preview)",
        "native Day palette before accent customization")
    path.write_text(source)
    path = tg / "submodules/TelegramPresentationData/Sources/DefaultDayPresentationTheme.swift"
    source = _replace_once(path.read_text(),
        "public let defaultPresentationTheme = makeDefaultDayPresentationTheme(serviceBackgroundColor: defaultServiceBackgroundColor, day: false, preview: false)",
        "public let defaultPresentationTheme = makeDefaultDayPresentationTheme(extendingThemeReference: AorusInterfaceV2Run.isEnabled ? .builtin(.dayClassic) : nil, serviceBackgroundColor: defaultServiceBackgroundColor, day: AorusInterfaceV2Run.isEnabled, preview: false)",
        "native Day fallback keeps the original persisted identity")
    path.write_text(source)


def patch_interface_v2(tg: Path) -> None:
    """Interface 2.0, end to end.

    Runs after patch_profile_personalization, not before: the glass behind an action button is
    cornered from the round-button flag that patch inserts, and the section pane has to be put in
    place after the code that used to colour those sections has been pointed at a clear fill.
    """
    _patch_native_light_base(tg)
    _patch_glass_theme(tg)
    _patch_item_list_theme(tg)
    _patch_badge_contrast(tg)
    _patch_accent_fill_contrast(tg)
    _patch_corner_wedges(tg)
    _patch_profile_section_glass(tg)
    _patch_editing_fields_glass(tg)
    _patch_header_centering(tg)
    _patch_multi_scale_centering(tg)
    _patch_glass_action_buttons(tg)
    _patch_subtitle_button_glass(tg)
    _patch_avatar_tint_publish(tg)
    _patch_avatar_pager_progress(tg)
    _patch_avatar_placeholder(tg)
    _patch_glass_placeholder_avatar(tg)
    _patch_avatar_expansion(tg)
    _patch_keep_avatar_expanded(tg)
    _patch_landscape_profile(tg)
    _patch_menus_on_screen(tg)
    _patch_overlay_palette(tg)
    _patch_static_avatar(tg)
    _patch_avatar_gallery_gesture(tg)
    _patch_compact_music(tg)
    _patch_wallet_balance(tg)
    _patch_music_player_glass(tg)
    header = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    header_text = header.read_text()
    music_start = header_text.index("                    self.aorusMusicCapsule.update(")
    music_end = header_text.index("                    )", music_start)
    music_body = header_text[music_start:music_end]
    if "isDark: aorusHeaderPageIsDark," not in music_body:
        music_body = _replace_once(music_body, "isDark: AorusGlassPane.profilePageIsDark,", "isDark: aorusHeaderPageIsDark,", "peer-local music glass side")
    header.write_text(header_text[:music_start] + music_body + header_text[music_end:])
    _patch_wave_scrubber(tg)
    _patch_chat_nav_glass(tg)
    _patch_legacy_menu_glass(tg)
    _patch_profile_tap_menu_glass(tg)
    _patch_action_sheet_glass(tg)
    _patch_action_sheet_icon_rows(tg)
    _patch_share_sheet_glass(tg)
    _patch_gift_glass(tg)
    _patch_undo_glass(tg)
    _patch_header_button_set(tg)
    _patch_item_list_glass(tg)
    _patch_component_section_glass(tg)
    _patch_nav_button_glass(tg)
    _patch_pane_container_glass(tg)
    _patch_pane_page_background(tg)
    _patch_sparse_grid_tiles(tg)
    _patch_posts_block(tg)
    _patch_media_list_block(tg)
    _patch_links_page_ink(tg)
    _patch_members_pane_glass(tg)
    _patch_groups_pane_glass(tg)
    _patch_recommended_pane_glass(tg)
    _patch_rating_shield(tg)
    _patch_switch_item_leading_icon(tg)
    _patch_disabled_row_wash(tg)
    _patch_proxy_connection_section(tg)
    _patch_profile_expansion(tg)
    _patch_action_buttons_merge(tg)
    # After the expansion pass, which anchors on the strip's stock entries this one rewrites.
    _patch_music_capsule_content(tg)
    # After the capsules are made and filled, whose placement it rewrites.
    _patch_header_glass_merge(tg)
    _patch_build(tg)
