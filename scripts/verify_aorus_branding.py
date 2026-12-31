#!/usr/bin/env python3
"""Post-branding checks for CI (telegram-ios tree after aorus_branding + icon fill + PlistBuddy)."""
from __future__ import annotations

import plistlib
import os
import re
import sys
from pathlib import Path

from aorus_l10n_check import verify_language_tables


def _update_replay_text(tg: Path) -> str:
    # Telegram 13.1 replayed server updates in AccountStateManagementUtils.swift; 13.2 split
    # that replay into State/Sync (StateReplay+*, UpdateInterpreter+*).
    legacy = tg / "submodules/TelegramCore/Sources/State/AccountStateManagementUtils.swift"
    if legacy.is_file():
        return legacy.read_text(encoding="utf-8")
    sync = tg / "submodules/TelegramCore/Sources/State/Sync"
    return "\n".join(path.read_text(encoding="utf-8") for path in sorted(sync.glob("*.swift")))


def drawn_own_icon_names(tg: Path) -> set[str]:
    """Resolve direct icon calls and the SwiftUI toolbar's named-symbol route."""
    root = tg / "submodules"
    renderer = root / "Display/Source/AorusPluginIconValues.swift"
    renderer_text = renderer.read_text(encoding="utf-8") if renderer.is_file() else ""
    symbol_owns_image = "guard let image = own(original, named: name)" in renderer_text
    loaders = "(?:own|symbol)" if symbol_owns_image else "own"
    direct = re.compile(r"AorusPluginIconValues\." + loaders + r'\([\s\S]*?named:\s*"((?:AorusGram|Telegram)/[^"\n]+)"')
    asked: set[str] = set()
    for swift_file in root.rglob("*.swift"):
        try:
            text = swift_file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        asked.update(direct.findall(text))

    panel = root / "TelegramUI/Components/Chat/ChatTextInputPanelNode/Sources"
    helper = panel / "AorusToolbarIcon.swift"
    toolbar = panel / "AorusInputToolbar.swift"
    if not symbol_owns_image or not helper.is_file() or not toolbar.is_file():
        return asked
    helper_text = helper.read_text(encoding="utf-8")
    toolbar_text = toolbar.read_text(encoding="utf-8")
    route = (
        'if let image = aorusToolbarSymbolImage(name, size: size, weight: weight)',
        'Image(uiImage: image)',
        'return AorusPluginIconValues.symbol(name, pointSize: size, weight: weight, named: "AorusGram/Input/Formatting/" + name)',
    )
    if all(marker in helper_text for marker in route):
        names = set(re.findall(r'AorusToolbarSymbol\(name:\s*"([^"]+)"', toolbar_text))
        if "AorusToolbarSymbol(name: systemName)" in toolbar_text:
            names.update(re.findall(r'formatButton\(systemName:\s*"([^"]+)"', toolbar_text))
        asked.update("AorusGram/Input/Formatting/" + name for name in names)
    return asked


def main() -> None:
    tg = Path(sys.argv[1]).resolve()
    from aorus_message_details import verify_message_details
    err: list[str] = []
    err.extend(verify_message_details(tg))
    from aorus_round_video import verify_round_video
    err.extend(verify_round_video(tg))
    from aorus_old_interface import verify_old_interface
    err.extend(verify_old_interface(tg))
    from aorus_local_profile import verify_local_profile
    err.extend(verify_local_profile(tg))
    from aorus_navigation_icons import verify_navigation_icons
    err.extend(verify_navigation_icons(tg))
    from aorus_native_theme import verify_native_theme
    err.extend(verify_native_theme(tg))
    from aorus_plugin_screens import verify_plugin_screens
    err.extend(verify_plugin_screens(tg))

    here = Path(__file__).resolve().parent
    branding_source = (here / "aorus_branding.py").read_text(encoding="utf-8")
    glass_snapshot_source = here.parent / "AorusGram" / "Sources" / "Features" / "UI" / "AorusGlassSnapshot.swift"
    if not glass_snapshot_source.is_file():
        err.append("GlassSnapshot: AorusGlassSnapshot.swift is missing")
    else:
        glass_snapshot_text = glass_snapshot_source.read_text(encoding="utf-8")
        for marker in ("containerEffectName", '"UIGlassContainerEffect"'):
            if marker not in glass_snapshot_text:
                err.append(f"GlassSnapshot: container-effect exclusion lost {marker}")
        # The pictures wait out of sight until the app is in the background: under a system
        # panel the app is only inactive, its glass still live, and a picture over it is a
        # frozen, square copy of the pane.
        for marker in ("picture.isHidden = true", "self.reveal()", "picture.cornerConfiguration = pane.cornerConfiguration"):
            if marker not in glass_snapshot_text:
                err.append(f"GlassSnapshot: pictures shown over a live app ({marker} is missing)")
    for marker in (
        "patch_tgcalls_v2_set_proxy(tg)",
        "patch_tgcalls_reflector_socks5_udp(tg)",
    ):
        if branding_source.count(marker) != 1:
            err.append(f"CallTransport: expected exactly one active invocation of {marker}")
    if "    patch_tgcalls_reflector_socks5(tg)" in branding_source:
        err.append("CallTransport: legacy reflector TCP SOCKS5 patch is enabled")

    candidates = [
        tg.parent / "aorusgram" / "patches" / "assets" / "AorusGramAppIcon.png",
        Path("aorusgram/patches/assets/AorusGramAppIcon.png"),
        here.parent / "patches" / "assets" / "AorusGramAppIcon.png",
    ]
    master = next((p for p in candidates if p.is_file()), candidates[0])
    if not master.is_file():
        err.append("Missing aorusgram/patches/assets/AorusGramAppIcon.png")
    elif master.stat().st_size < 50_000:
        err.append("Master icon file suspiciously small")
    else:
        try:
            from PIL import Image

            im = Image.open(master)
            if im.size != (1024, 1024):
                err.append(f"Master icon must be 1024x1024, got {im.size}")
        except ImportError:
            pass

    # This legacy crop overlay is a transparency mask. A previous PNG-normalizing
    # step converted its 1-bit tRNS image to opaque grayscale, so the transparent
    # center rendered as a solid black rectangle over the photo editor.
    crop_corners = (
        tg
        / "submodules"
        / "LegacyComponents"
        / "Resources"
        / "LegacyComponentsResources.bundle"
        / "PhotoEditorCropCorners@2x.png"
    )
    if crop_corners.is_file():
        try:
            from PIL import Image

            crop_image = Image.open(crop_corners)
            if "A" not in crop_image.getbands():
                err.append("PhotoEditorCropCorners: alpha channel was lost during PNG normalization")
            elif crop_image.getchannel("A").getextrema()[0] != 0:
                err.append("PhotoEditorCropCorners: crop mask has no transparent pixels")
        except ImportError:
            pass
    else:
        err.append("PhotoEditorCropCorners: legacy crop overlay resource is missing")
    plist_path = tg / "Telegram" / "Telegram-iOS" / "Info.plist"
    with plist_path.open("rb") as f:
        pl = plistlib.load(f)
    for k in pl:
        if isinstance(k, str) and k.startswith("CFBundleIcons"):
            name = pl[k].get("CFBundlePrimaryIcon", {}).get("CFBundleIconName")
            if name != "AppIconLLC":
                err.append(f"{k} primary CFBundleIconName expected AppIconLLC, got {name!r}")
    schemes = pl.get("CFBundleURLTypes", [{}])[0].get("CFBundleURLSchemes", [])
    if schemes != ["aorusgram"]:
        err.append(f"First CFBundleURLSchemes expected ['aorusgram'], got {schemes}")

    if pl.get("CFBundleDisplayName") != "Aorusgram":
        err.append(f"CFBundleDisplayName expected Aorusgram, got {pl.get('CFBundleDisplayName')!r}")
    if pl.get("CFBundleName") != "Aorusgram":
        err.append(f"CFBundleName expected Aorusgram, got {pl.get('CFBundleName')!r}")
    if pl.get("UIFileSharingEnabled") is True:
        err.append("Info.plist: the whole Documents directory must not be exposed in Files.app")
    if pl.get("LSSupportsOpeningDocumentsInPlace") is True:
        err.append("Info.plist: in-place access must not expose the whole Documents directory")

    ad = tg / "submodules" / "TelegramUI" / "Sources" / "AppDelegate.swift"
    t = ad.read_text(encoding="utf-8")
    if "AorusgramGroupFallback" not in t:
        err.append("AppDelegate: missing App Group sandbox fallback (AltStore / no shared container)")
    if "self.nativeWindow = window\n        self.window?.makeKeyAndVisible()" not in t:
        err.append("AppDelegate: missing early makeKeyAndVisible after window wiring")
    # Accept either the legacy guard pattern or the improved hasAppGroup pattern
    has_url_guard = (
        "if FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: appGroupName) != nil" in t
        or "hasAppGroup" in t
    )
    if not has_url_guard:
        err.append("AppDelegate: missing URLSession App Group guard (hasAppGroup or containerURL check)")

    build_path = tg / "Telegram" / "BUILD"
    if build_path.is_file():
        bt = build_path.read_text(encoding="utf-8")
        needle = "<key>CFBundleDisplayName</key>\n    <string>Telegram</string>"
        if needle in bt:
            err.append("Telegram/BUILD: CFBundleDisplayName still Telegram (Bazel plist_fragment not patched)")
        want_scheme = (
            "<key>CFBundleURLSchemes</key>\n            <array>\n                <string>aorusgram</string>\n            </array>"
        )
        if want_scheme not in bt:
            err.append("Telegram/BUILD: primary URL scheme should be aorusgram (UrlTypesInfoPlist template)")

    # Keep Telegram's native frame-based WindowHost implementation. This is an upstream
    # lifecycle primitive and should not be replaced by a branding-time scene override.
    nw = tg / "submodules" / "Display" / "Source" / "NativeWindowHostView.swift"
    if nw.is_file():
        nt = nw.read_text(encoding="utf-8")
        if "let window = NativeWindow(frame: UIScreen.main.bounds)" not in nt:
            err.append("NativeWindowHostView: stock frame-based NativeWindow constructor is missing")
        if "override init(windowScene: UIWindowScene)" in nt or "window = NativeWindow(windowScene: windowScene)" in nt:
            err.append("NativeWindowHostView: unexpected branding-time UIWindowScene override is present")

    chat_input = (
        tg
        / "submodules"
        / "TelegramUI"
        / "Components"
        / "Chat"
        / "ChatTextInputPanelNode"
        / "Sources"
        / "ChatTextInputPanelNode.swift"
    )
    if chat_input.is_file():
        chat_text = chat_input.read_text(encoding="utf-8")
        if "self.textInputNode?.textView" in chat_text:
            err.append("ChatTextInputPanelNode: removed legacy textInputNode API is still referenced")
        if "let cover = self.text" not in chat_text:
            err.append("AorusCode: cover text is not read through the current ChatTextInputPanelNode API")
        if "reserve voice button in initial text-node insets" not in chat_text:
            err.append("VoiceToText: initial text-node insets do not reserve the voice button")
        if "keep liquid-glass composer clear of its outer buttons" not in chat_text:
            err.append("VoiceToText: composer side-gap correction is missing")
        if "let aorusOuterActionSpacing: CGFloat" not in chat_text:
            err.append("VoiceToText: outer action spacing correction is missing")
        if "onClipboard: { [weak self] in self?.aorusPresentClipboard() }" not in chat_text:
            err.append("FormattingPanel: clipboard action is not wired")
        if "private func aorusPresentClipboard()" not in chat_text:
            err.append("FormattingPanel: native clipboard presenter is missing")
        if "model.canClearFormatting" not in chat_text or "chatTextInputClearFormattingAttributes(fullInputState)" not in chat_text:
            err.append("FormattingPanel: clear button state is not driven by native formatting attributes")
        if "self?.aorusUpdateToolbarSelectionState()" not in chat_text:
            err.append("FormattingPanel: formatting actions do not refresh the clear-button state")
        if "aorusMediaInputIsActive" not in chat_text:
            err.append("FormattingPanel: toolbar is not hidden for emoji/sticker media input")
        if "onTranslator: { [weak self] in self?.aorusToggleComposerTranslator() }" not in chat_text:
            err.append("ComposerTranslator: toolbar action is not wired")
        if "context.engine.messages.translate(text: text, toLang: targetLanguage)" not in chat_text:
            err.append("ComposerTranslator: Telegram native translation API is not used")
        if "DispatchQueue.main.asyncAfter(deadline: .now() + 0.35" not in chat_text or "aorusTranslationRevision" not in chat_text:
            err.append("ComposerTranslator: debounce or stale-result protection is missing")
        if "self.aorusTranslatorExpanded ? 142.0 : 44.0" not in chat_text:
            err.append("ComposerTranslator: formatting panel height is not dynamic")
        if "theme.chat.inputPanel.panelControlAccentColor" not in chat_text or "model.themeAccentColor = accentColor" not in chat_text:
            err.append("ComposerTranslator: active controls do not follow Telegram's current chat theme")
        if "private var aorusTranslatorExpanded: Bool" not in chat_text:
            err.append("ComposerTranslator: UIKit layout state is not synchronized with the SwiftUI model")
        if "self.updateHeight(true)" not in chat_text or "only lays out this node and discards its new height" not in chat_text:
            err.append("ComposerTranslator: expansion does not notify Telegram's parent input-panel layout")
        if "withAnimation(.easeInOut(duration: 0.16))" not in chat_text:
            err.append("ComposerTranslator: SwiftUI state is not synchronized with the native height animation")
        if "DispatchQueue.main.asyncAfter(deadline: .now() + 0.12)" in chat_text:
            err.append("ComposerTranslator: delayed collapse still causes a second layout pass")
        if "leftInset - self.leftMenuInset" not in chat_text:
            err.append("FormattingPanel: bot-menu inset incorrectly shifts the full-width toolbar")
        if "self.isFocused || aorusTranslatorIsExpanded" not in chat_text:
            err.append("ComposerTranslator: panel does not survive focus transfer to its text field")
        if "self.aorusTranslationDisposable?.dispose()" not in chat_text:
            err.append("ComposerTranslator: request cancellation is missing")
        if "AorusGram: dismiss keyboard when media recording starts" not in chat_text or "strongSelf.ensureUnfocused()" not in chat_text:
            err.append("MediaRecording: keyboard is not dismissed at the native recording start callback")
    else:
        err.append("VoiceToText: ChatTextInputPanelNode.swift is missing")

    timestamp_status = (
        tg
        / "submodules"
        / "TelegramUI"
        / "Components"
        / "Chat"
        / "ChatMessageDateAndStatusNode"
        / "Sources"
        / "StringForMessageTimestampStatus.swift"
    )
    if not timestamp_status.is_file():
        err.append("MessageSeconds: central timestamp formatter is missing")
    else:
        timestamp_text = timestamp_status.read_text(encoding="utf-8")
        if timestamp_text.count("aorusgram_feature_message_seconds") != 5:
            err.append("MessageSeconds: all five central timestamp call sites must use the setting")
        if timestamp_text.count("withSeconds: AorusProtectedAccess.boolPreference") != 5:
            err.append("MessageSeconds: Telegram's locale-aware formatter is not used consistently")

    multipart_fetch = tg / "submodules" / "TelegramCore" / "Sources" / "Network" / "MultipartFetch.swift"
    if not multipart_fetch.is_file():
        err.append("DownloadAccelerator: MultipartFetch.swift is missing")
    else:
        multipart_text = multipart_fetch.read_text(encoding="utf-8")
        accelerator_line = (
            'self.parallelParts = AorusProtectedAccess.boolPreference('
            '"aorusgram_feature_download_accel") ? 16 : 8'
        )
        if multipart_text.count(accelerator_line) != 1:
            err.append("DownloadAccelerator: large-file MTProto concurrency patch is missing or duplicated")
        if "self.defaultPartSize = 512 * 1024" not in multipart_text:
            err.append("DownloadAccelerator: Telegram's native large-file part size changed")

    spoof_controller = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusDeviceSpoofController.swift"
    if not spoof_controller.is_file():
        err.append("DeviceSpoof: native settings controller is missing")
    else:
        spoof_text = spoof_controller.read_text(encoding="utf-8")
        for marker in (
            "animateChanges: true",
            "aorusDeviceStableId",
            "Add Custom Device",
            "ItemListCheckboxItem",
            "aorusAddCustomDeviceController",
            "AorusSpoofPlatform.allCases",
            "deleteCustom",
            'UIImage(systemName: "trash.fill")',
        ):
            if marker not in spoof_text:
                err.append(f"DeviceSpoof: screen invariant is missing {marker}")
        if "UIAlertController" in spoof_text:
            err.append("DeviceSpoof: custom device editor regressed to an alert")
        if 'title: "\\(device.model) · \\(device.systemVersion)"' in spoof_text:
            err.append("DeviceSpoof: device rows must not append the OS version")

    aorus_controller = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusGramController.swift"
    if aorus_controller.is_file():
        aorus_controller_text = aorus_controller.read_text(encoding="utf-8")
        if "navigationController.topViewController as? ViewController" not in aorus_controller_text:
            err.append("DeviceSpoof: restart notice is not anchored to the visible controller")

    formatting_toolbar = (
        tg
        / "submodules"
        / "TelegramUI"
        / "Components"
        / "Chat"
        / "ChatTextInputPanelNode"
        / "Sources"
        / "AorusInputToolbar.swift"
    )
    if formatting_toolbar.is_file():
        toolbar_text = formatting_toolbar.read_text(encoding="utf-8")
        clipboard_index = toolbar_text.find("clipboardButton()")
        code_index = toolbar_text.find('formatButton(systemName: "chevron.left.forwardslash.chevron.right"')
        if clipboard_index < 0 or code_index < 0 or clipboard_index > code_index:
            err.append("FormattingPanel: clipboard button must be immediately before Code")
        if "@Published var canClearFormatting" not in toolbar_text or "clearFormattingButton()" not in toolbar_text:
            err.append("FormattingPanel: clear-formatting button does not expose disabled/enabled state")
        if 'UIImage(bundleImageName: "Chat/Context Menu/Translate")' not in toolbar_text:
            err.append("ComposerTranslator: Telegram's native translation glyph is not used")
        if "@Published var themeAccentColor: UIColor" not in toolbar_text or ".accentColor(Color(self.model.themeAccentColor))" not in toolbar_text:
            err.append("ComposerTranslator: SwiftUI controls do not inherit the current Telegram theme accent")
        if ".transition(.move(edge: .top)" in toolbar_text or ".padding(.vertical, 8)" in toolbar_text:
            err.append("ComposerTranslator: obsolete double animation or overflowing toolbar padding remains")
        if ".scale(scale: 0.985, anchor: .top)" not in toolbar_text or ".animation(.easeInOut(duration: 0.16)" not in toolbar_text:
            err.append("ComposerTranslator: panel open/close transition is missing")
        spoiler_index = toolbar_text.find('formatButton(systemName: "eye.slash"')
        translator_index = toolbar_text.find("translatorButton()")
        bold_index = toolbar_text.find('formatButton(systemName: "bold"')
        if spoiler_index < 0 or translator_index < 0 or bold_index < 0 or not (spoiler_index < translator_index < bold_index):
            err.append("ComposerTranslator: button must be directly after Spoiler")
        if "AorusTranslationLanguagePicker" not in toolbar_text or "Search Languages" not in toolbar_text:
            err.append("ComposerTranslator: searchable language picker is missing")
        if 'sourceLanguageCode = AorusTranslationLanguage' not in toolbar_text or '?? "auto"' not in toolbar_text or '?? "en"' not in toolbar_text:
            err.append("ComposerTranslator: automatic source or English target defaults are missing")
        if "localizedName(for code:" not in toolbar_text or "localizedString(forLanguageCode:" not in toolbar_text:
            err.append("ComposerTranslator: full localized language names are missing")
        # The old interface draws the row without glass, in the message field's own colours.
        if "if let classic {" not in toolbar_text or ".environment(\\.aorusToolbarClassicColors, AorusOldInterface.isEnabled ? self.model.classicColors : nil)" not in toolbar_text:
            err.append("FormattingPanel: the old interface still draws the row in glass")
        panel_source = formatting_toolbar.parent / "ChatTextInputPanelNode.swift"
        if panel_source.is_file() and "model.updateClassicColors(fill: inputPanel.inputBackgroundColor" not in panel_source.read_text(encoding="utf-8"):
            err.append("FormattingPanel: the old interface's row is not given the theme's field colours")
    else:
        err.append("FormattingPanel: AorusInputToolbar.swift is missing")

    account_text = _update_replay_text(tg)
    if account_text:
        if "(transaction.getPeer(mid.peerId) as? TelegramUser)?.botInfo == nil else { continue }" not in account_text:
            err.append("AntiSpam: prefilter does not exclude bot chats")
        if "((transaction.getPeer(mid.peerId) as? TelegramUser)?.botInfo == nil)" not in account_text:
            err.append("AntiSpam: incoming eligibility does not exclude bot chats")
    else:
        err.append("AntiSpam: the update replay is missing")

    quick_replies = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusQuickRepliesController.swift"
    if quick_replies.is_file():
        quick_text = quick_replies.read_text(encoding="utf-8")
        if "Queue.mainQueue().after(0.12)" in quick_text or "Queue.mainQueue().after(0.16)" in quick_text:
            err.append("QuickReplies: delayed two-phase list mutation reintroduces jumping rows")
        if quick_text.count("override func updateAnimationDuration() -> Double?") < 2:
            err.append("QuickReplies: input/reply animation timing overrides are missing")
        if "next.replies.append(QRReply(id: next.nextId, text: draft))" not in quick_text:
            err.append("QuickReplies: reply commit is not an atomic state update")
    else:
        err.append("QuickReplies: AorusQuickRepliesController.swift is missing")

    aorus_manager = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusGramManager.swift"
    if not aorus_manager.is_file():
        err.append("ProfilePersonalization: AorusGramManager.swift is missing")
    else:
        manager_text = aorus_manager.read_text(encoding="utf-8")
        if "var squareAvatars: Bool" not in manager_text or 'forKey: "aorusgram_square_avatars"' not in manager_text:
            err.append("ProfilePersonalization: square-avatar setting is not persisted/mirrored")

    animated_profile = tg / "submodules" / "AorusGramUI" / "Sources" / "Features" / "UI" / "AorusAnimatedProfileBackground.swift"
    if not animated_profile.is_file():
        err.append("ProfilePersonalization: animated profile background implementation is missing")
    else:
        animated_text = animated_profile.read_text(encoding="utf-8")
        if "AorusAnimatedProfileBackgroundStore" not in animated_text or "AorusAnimatedProfileBackgroundPicker" not in animated_text:
            err.append("ProfilePersonalization: animated background storage/picker is incomplete")
        if "AVSampleBufferDisplayLayer" not in animated_text or "AVAssetReaderTrackOutput" not in animated_text:
            err.append("ProfilePersonalization: video-only looping renderer is incomplete")
        if "AVQueuePlayer" in animated_text or "AVPlayerLooper" in animated_text:
            err.append("ProfilePersonalization: AVPlayer playback can activate the shared audio session")
        if "AVAudioSession" in animated_text or "withMediaType: .audio" in animated_text:
            err.append("ProfilePersonalization: profile background must not create an audio track/session")
        if "prepareForLifecyclePause" not in animated_text or "rendererHasDisplayedFrame" not in animated_text:
            err.append("ProfilePersonalization: foreground/background poster continuity is incomplete")
        if "canPreserveCurrentVisual" not in animated_text or "teardownRenderer(clearVisuals:" not in animated_text:
            err.append("ProfilePersonalization: same-banner visual continuity is incomplete")
        if "lastPlaybackRequest" not in animated_text or "self.updatePlayback()" not in animated_text:
            err.append("ProfilePersonalization: post-layout playback recovery is incomplete")
        if "remoteRefreshTimer" not in animated_text or "requestCurrentRemoteBanner(force: true)" not in animated_text:
            err.append("ProfilePersonalization: visible remote banners do not refresh live")
        if "stableMediaViewportHeight" not in animated_text or "viewportFrame.height - mediaHeight" not in animated_text:
            err.append("ProfilePersonalization: animated banner can still rescale during profile overscroll")
        if "self.backdropView.frame = self.bounds" not in animated_text:
            err.append("ProfilePersonalization: full-height overscroll guard is not preserved")
        if "let guardSize = CGSize(width: 8.0, height: 24.0)" not in animated_text or ".resizableImage(" in animated_text:
            err.append("ProfilePersonalization: overscroll guard can still stretch banner details into artifacts")
        if "guard seconds <= 30.0" not in animated_text or "guard totalDuration <= 30.0" not in animated_text:
            err.append("ProfilePersonalization: video/GIF duration must be capped at 30 seconds")
        if 'sourceType as String == "com.compuserve.gif"' not in animated_text:
            err.append("ProfilePersonalization: imported images are not validated as GIF")
        if "maximumEncodedBytes = 5_750_000" not in animated_text or "AVAssetExportPresetLowQuality" not in animated_text:
            err.append("ProfilePersonalization: imported media is not bounded below the banner API upload limit")
        required_crop_markers = [
            "AorusAnimatedProfileMediaGalleryController",
            "PHAsset.fetchAssets(with: .video",
            ".smartAlbumAnimated",
            "asset.duration <= 30.0",
            'sourceType as String == "com.compuserve.gif"',
            "AorusAnimatedProfileCropController",
            "static let aspectRatio: CGFloat = 16.0 / 9.0",
            "static let outputSize = CGSize(width: 1280.0, height: 720.0)",
            "AVMutableVideoComposition()",
            "exporter.videoComposition = videoComposition",
            "let croppedImage = image.cropping(to: sourceCrop)",
            "videoOnlyPreviewAsset",
        ]
        for marker in required_crop_markers:
            if marker not in animated_text:
                err.append(f"ProfilePersonalization: filtered banner crop flow is missing {marker}")
        if "PHPickerViewController" in animated_text or "UIImagePickerController" in animated_text:
            err.append("ProfilePersonalization: unfiltered system media picker is still used for banners")
        if "self.showHUD()" not in animated_text or "private func hideHUD()" not in animated_text:
            err.append("ProfilePersonalization: banner gallery loading has no immediate user feedback")
        reset_start = animated_text.find("private static func resetLocally(accountId: Int64)")
        reset_end = animated_text.find("fileprivate static func installProcessedFile", reset_start)
        reset_body = animated_text[reset_start:reset_end] if reset_start != -1 and reset_end != -1 else ""
        if 'UserDefaults.standard.set(true, forKey: key(enabledPrefix, accountId: accountId))' not in reset_body:
            err.append("ProfilePersonalization: resetting media incorrectly disables the banner feature")
        if "self.exportVideoAsset(asset, to: destination)" not in animated_text:
            err.append("ProfilePersonalization: iCloud-backed video import has no AVAsset export fallback")

    banner_service = tg / "submodules" / "AorusGram" / "Sources" / "Features" / "Profile" / "AorusBannerService.swift"
    if not banner_service.is_file():
        err.append("ProfilePersonalization: public banner service is missing")
    else:
        banner_text = banner_service.read_text(encoding="utf-8")
        required_banner_markers = [
            "X-Aorus-Telegram-Id",
            "X-Aorus-Body-Sha256",
            "AorusBannerPublicationMode",
            "lookupCompletions",
            "URLSessionConfiguration.ephemeral",
            "tracks(withMediaType: .audio).isEmpty",
            "LicenseKeyProvider.withLicenseHmacKey",
        ]
        for marker in required_banner_markers:
            if marker not in banner_text:
                err.append(f"ProfilePersonalization: banner service is missing {marker}")
        if "forceRefresh: Bool = false" not in banner_text or "if !forceRefresh," not in banner_text:
            err.append("ProfilePersonalization: forced banner version refresh is missing")
        if r".download-\(UUID().uuidString).mp4" not in banner_text or "sourceURL: retainedURL" not in banner_text:
            err.append("ProfilePersonalization: remote banner download is not retained beyond URLSession completion")
        if "BANNER_HMAC_KEY" in banner_text or "__AORUS_BANNER_KEY" in banner_text:
            err.append("ProfilePersonalization: banner key material must not be stored in source")

    video_message_camera = tg / "submodules" / "TelegramUI" / "Components" / "VideoMessageCameraScreen" / "Sources" / "VideoMessageCameraScreen.swift"
    if not video_message_camera.is_file():
        err.append("VideoMessagesRearCamera: VideoMessageCameraScreen.swift is missing")
    else:
        video_message_camera_text = video_message_camera.read_text(encoding="utf-8")
        if "rear camera for video messages (native initial state)" not in video_message_camera_text:
            err.append("VideoMessagesRearCamera: native initial camera state patch is missing")
        if "let isFrontPosition = !aorusStartWithRearCamera" not in video_message_camera_text:
            err.append("VideoMessagesRearCamera: preview and camera state are not synchronized")
        if "? .back : self.cameraState.position" in video_message_camera_text:
            err.append("VideoMessagesRearCamera: legacy configuration-only override is still present")

    camera_core = tg / "submodules" / "Camera" / "CameraLegacy" / "Sources" / "LegacyCamera.swift"
    if not camera_core.is_file():
        err.append("VideoMessagesRearCamera: Camera.swift is missing")
    else:
        camera_core_text = camera_core.read_text(encoding="utf-8")
        if "synchronize round-video recorder position" not in camera_core_text or "output.markPositionChange(position: configuration.position)" not in camera_core_text:
            err.append("VideoMessagesRearCamera: recorder source is not synchronized with preview position")

    profile_header = tg / "submodules" / "TelegramUI" / "Components" / "PeerInfo" / "PeerInfoScreen" / "Sources" / "PeerInfoHeaderNode.swift"
    avatar_renderer = tg / "submodules" / "TelegramUI" / "Components" / "PeerInfo" / "PeerInfoScreen" / "Sources" / "PeerInfoAvatarTransformContainerNode.swift"
    editing_avatar = tg / "submodules" / "TelegramUI" / "Components" / "PeerInfo" / "PeerInfoScreen" / "Sources" / "PeerInfoEditingAvatarNode.swift"
    editing_overlay = tg / "submodules" / "TelegramUI" / "Components" / "PeerInfo" / "PeerInfoScreen" / "Sources" / "PeerInfoEditingAvatarOverlayNode.swift"
    profile_preview = tg / "submodules" / "TelegramUI" / "Components" / "Settings" / "PeerNameColorScreen" / "Sources" / "PeerNameColorProfilePreviewItem.swift"
    personal_colors = tg / "submodules" / "TelegramUI" / "Components" / "Settings" / "PeerNameColorScreen" / "Sources" / "UserApperanceScreen.swift"
    profile_sentinels = [
        (profile_header, "AorusGram: animated profile background layer"),
        (avatar_renderer, "AorusGram: square avatar story ring"),
        (editing_avatar, "AorusGram: square avatar while editing"),
        (editing_overlay, "AorusGram: square editing overlay"),
        (profile_preview, "AorusGram: animated background in profile preview"),
        (personal_colors, "AorusGram: animated profile background controls"),
    ]
    for profile_path, sentinel in profile_sentinels:
        if not profile_path.is_file():
            err.append(f"ProfilePersonalization: {profile_path.name} is missing")
        elif sentinel not in profile_path.read_text(encoding="utf-8"):
            err.append(f"ProfilePersonalization: {profile_path.name} patch is missing")
    if profile_header.is_file() and "aorusAnimatedProfileBackgroundView.updateContentFrame(aorusBackgroundContentFrame, transition: transition, additive: additive)" not in profile_header.read_text(encoding="utf-8"):
        err.append("ProfilePersonalization: the animated cover must move in the header's own transition")
    if profile_header.is_file():
        profile_header_text = profile_header.read_text(encoding="utf-8")
        if "Prepare the first frame synchronously" not in profile_header_text:
            err.append("ProfilePersonalization: first-frame stock-cover guard is missing")
        geometry_index = profile_header_text.find("self.aorusAnimatedProfileBackgroundView.frame = aorusBackgroundFrame")
        configure_index = profile_header_text.find("self.aorusAnimatedProfileBackgroundView.configure(")
        insert_index = profile_header_text.find("self.backgroundBannerView.insertSubview(self.aorusAnimatedProfileBackgroundView")
        if min(geometry_index, configure_index, insert_index) < 0 or not geometry_index < configure_index < insert_index:
            err.append("ProfilePersonalization: animated view must be sized before configure/insertion")
        if "content: .universalImage(image: aorusImg" not in profile_header_text:
            err.append("Badges: profile badge must use Telegram's native UndoOverlay UI")
        if "let aorusToastSize" not in profile_header_text or "size: aorusToastSize" not in profile_header_text:
            err.append("Badges: profile toast icon must preserve the badge aspect ratio")
        if "AorusBadgeToast.present" in profile_header_text:
            err.append("Badges: legacy custom profile toast is still wired")

    badge_source = tg / "submodules" / "AorusBadge" / "Sources" / "AorusBadge.swift"
    if not badge_source.is_file():
        err.append("Badges: AorusBadge.swift is missing")
    else:
        badge_text = badge_source.read_text(encoding="utf-8")
        if "Гл. Администратор AorusGram" not in badge_text or "является жопой" in badge_text:
            err.append("Badges: administrator badge text is not production-ready")
        if "peerName) —" in badge_text:
            err.append("Badges: administrator toast must not include the peer nickname")
        for marker in ("replaceServerBadgeSnapshot", "selfBadgeRegistryKey", "snapshotRevisionKey"):
            if marker not in badge_text:
                err.append(f"Badges: signed snapshot registry is missing {marker}")

    window_content = tg / "submodules" / "Display" / "Source" / "WindowContent.swift"
    if window_content.is_file():
        window_text = window_content.read_text(encoding="utf-8")
        # Both places that set the app badge's frame -- the layout pass and the live badge
        # switch -- put it in the sensor housing; Telegram's own y = 5 shows above an island.
        if window_text.count("self.badgeView.frame = self.aorusAppBadgeFrame(image.size)") != 2:
            err.append("AppBadge: both badge frames must come from aorusAppBadgeFrame")
        if "y: 5.0), size: image.size)" in window_text:
            err.append("AppBadge: a badge frame still uses the notch's fixed place")

    animated_background = tg / "submodules" / "AorusGramUI" / "Sources" / "Features" / "UI" / "AorusAnimatedProfileBackground.swift"
    if animated_background.is_file():
        animated_background_text = animated_background.read_text(encoding="utf-8")
        lifecycle_resume_guard = "self.lastPlaybackRequest = false\n        self.renderer?.setPlaying(false, suspending: true)"
        if (lifecycle_resume_guard not in animated_background_text
                or "if suspending { self.restartOnResume = true }" not in animated_background_text
                or "self.restartOnResume || layerBroken" not in animated_background_text):
            err.append("ProfilePersonalization: animated background lifecycle resume guard is missing")

    aorus_l10n = tg / "submodules" / "AorusGramUI" / "Sources" / "Core" / "AorusL10n.swift"
    if aorus_l10n.is_file():
        aorus_l10n_text = aorus_l10n.read_text(encoding="utf-8")
        if 't("Анимированный баннер", "Animated Banner")' not in aorus_l10n_text:
            err.append("ProfilePersonalization: animated banner title is not localized consistently")
        if 't("Сбросить анимированный баннер", "Reset Animated Banner")' not in aorus_l10n_text:
            err.append("ProfilePersonalization: animated banner reset title is not localized consistently")

    personal_colors_build = tg / "submodules" / "TelegramUI" / "Components" / "Settings" / "PeerNameColorScreen" / "BUILD"
    if personal_colors_build.is_file():
        personal_colors_build_text = personal_colors_build.read_text(encoding="utf-8")
        if "//submodules/AorusGramUI" not in personal_colors_build_text:
            err.append("ProfilePersonalization: Personal Colors BUILD dependencies are incomplete")
    else:
        err.append("ProfilePersonalization: PeerNameColorScreen BUILD is missing")

    if personal_colors.is_file():
        personal_colors_text = personal_colors.read_text(encoding="utf-8")
        if "AorusGram: animated banner shortcut focus" not in personal_colors_text or "aorusAnimatedBackgroundTag" not in personal_colors_text:
            err.append("SettingsShortcuts: animated banner focus/highlight patch is missing")
        if "let targetView = self.profileColorSection.findTaggedView(tag: aorusAnimatedBackgroundTag)" not in personal_colors_text:
            err.append("SettingsShortcuts: animated banner focus must wait for the exact toggle view")
        if "let aorusCanResetAnimatedBackground = aorusAnimatedBackgroundEnabled && aorusAnimatedBackgroundHasMedia" not in personal_colors_text:
            err.append("ProfilePersonalization: animated banner reset must require an enabled stored banner")
        if "if aorusCanResetAnimatedBackground {" not in personal_colors_text:
            err.append("ProfilePersonalization: disabled animated banner still exposes its reset action")
        if "aorusAnimatedBackgroundEnabled || aorusAnimatedBackgroundHasMedia" in personal_colors_text:
            err.append("ProfilePersonalization: reset button must stay hidden until banner media exists")
        # The banner switch is a row of the profile section, not a card of its own
        if "accessory: .toggle(ListActionItemComponent.Toggle(style: .regular, isOn: aorusAnimatedBackgroundEnabled," not in personal_colors_text:
            err.append("ProfilePersonalization: animated banner switch must be a native row of the profile section")
        if "ListSwitchItemComponent(" in personal_colors_text:
            err.append("ProfilePersonalization: animated banner switch draws its own card inside the section")

    peer_info_build = tg / "submodules" / "TelegramUI" / "Components" / "PeerInfo" / "PeerInfoScreen" / "BUILD"
    if not peer_info_build.is_file():
        err.append("ProfilePersonalization: PeerInfoScreen BUILD is missing")
    else:
        peer_info_build_text = peer_info_build.read_text(encoding="utf-8")
        if "//submodules/AorusGramUI" not in peer_info_build_text:
            err.append("ProfilePersonalization: PeerInfoScreen AorusGramUI dependency is missing")
        if "//submodules/TelegramUI/Components/Settings/WallpaperGridScreen" not in peer_info_build_text:
            err.append("SettingsShortcuts: PeerInfoScreen wallpaper dependency is missing")
        if "//submodules/TelegramUI/Components/Settings/PeerNameColorScreen" not in peer_info_build_text:
            err.append("SettingsShortcuts: PeerInfoScreen appearance dependency is missing")

    peer_info_actions = tg / "submodules" / "TelegramUI" / "Components" / "PeerInfo" / "PeerInfoScreen" / "Sources" / "PeerInfoScreenSettingsActions.swift"
    if not peer_info_actions.is_file():
        err.append("SettingsShortcuts: PeerInfoScreenSettingsActions.swift is missing")
    else:
        peer_info_actions_text = peer_info_actions.read_text(encoding="utf-8")
        if "shortcutRoutes: AorusSettingsShortcutRoutes(" not in peer_info_actions_text:
            err.append("SettingsShortcuts: appearance routes are not passed to AorusGram")
        if "ThemeGridController(context: context)" not in peer_info_actions_text:
            err.append("SettingsShortcuts: native wallpaper route is missing")
        if "focusOnItemTag: .aorusAnimatedBackground" not in peer_info_actions_text:
            err.append("SettingsShortcuts: animated banner route is missing")

    font_picker = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusFontPickerController.swift"
    if not font_picker.is_file():
        err.append("SettingsShortcuts: font picker is missing")
    else:
        font_picker_text = font_picker.read_text(encoding="utf-8")
        if "highlightFontBlock" not in font_picker_text or "highlightFirstFont" in font_picker_text:
            err.append("SettingsShortcuts: font shortcut must highlight the complete font block")

    display_font = tg / "submodules" / "Display" / "Source" / "Font.swift"
    if display_font.is_file() and 'if designKey == "monospace"' not in display_font.read_text(encoding="utf-8"):
        err.append("CustomFont: formatting panel monospace must override the selected client font")

    aorus_controller = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusGramController.swift"
    # The Other page is gone: its rows are on the AorusGram screen's sections, which alone
    # take the routes now.
    for controller_path in (aorus_controller,):
        if not controller_path.is_file():
            err.append(f"SettingsShortcuts: {controller_path.name} is missing")
        elif "shortcutRoutes: AorusSettingsShortcutRoutes? = nil" in controller_path.read_text(encoding="utf-8"):
            err.append(f"SettingsShortcuts: {controller_path.name} must require non-optional routes")

    wallpaper_grid = tg / "submodules" / "TelegramUI" / "Components" / "Settings" / "WallpaperGridScreen" / "Sources" / "ThemeGridControllerNode.swift"
    if not wallpaper_grid.is_file() or "AorusGram: animated wallpaper shortcut highlight" not in wallpaper_grid.read_text(encoding="utf-8"):
        err.append("SettingsShortcuts: animated wallpaper highlight patch is missing")

    mask_processor = tg / "submodules" / "AorusGram" / "Sources" / "Features" / "AorusVideoMaskProcessor.swift"
    if not mask_processor.is_file():
        err.append("VideoMasks: AorusVideoMaskProcessor.swift is missing")
    else:
        mask_text = mask_processor.read_text(encoding="utf-8")
        if "RenderSnapshot" not in mask_text or "private let stateLock" not in mask_text or "VNDetectFaceLandmarksRequest" not in mask_text:
            err.append("VideoMasks: stable Vision/render state pipeline is incomplete")
        if "processingLock.try()" in mask_text:
            err.append("VideoMasks: lock contention can still emit unmasked video frames")
        if "detectionQueue.async" not in mask_text or "detectionInFlight" not in mask_text:
            err.append("VideoMasks: face detection must stay off the WebRTC capture thread")
        if "processCallFrame(" not in mask_text or "callRenderQueue.async" not in mask_text or "callRenderInFlight" not in mask_text:
            err.append("VideoMasks: call compositor still blocks Telegram's native camera preview")
        if "publishesPreview: false,\n                        realtimeTracking: true" not in mask_text:
            err.append("VideoMasks: calls still publish unused local preview updates or lost realtime tracking")
        if "aorusgram_video_mask_call_phase" not in mask_text or "needsPreparedFrame" not in mask_text or "needsActiveRefresh" not in mask_text:
            err.append("VideoMasks: pre-answer compositor still competes with the native local preview")
        if "lastCallRenderTime" not in mask_text or "renderInterval" not in mask_text:
            err.append("VideoMasks: outgoing call-mask renderer has no bounded refresh cadence")
        if "private let detectionContext" not in mask_text or "self.detectionContext.createCGImage" not in mask_text:
            err.append("VideoMasks: Vision proxy generation can still block outgoing camera delivery")
        detection_schedule_start = mask_text.find("if snapshot.needsDetection {")
        pose_guard_start = mask_text.find("guard let tracked = snapshot.pose", detection_schedule_start)
        detection_schedule = mask_text[detection_schedule_start:pose_guard_start]
        if (detection_schedule_start == -1 or pose_guard_start == -1
                or "if prepareDetectionFrameOnCurrentQueue {" not in detection_schedule
                or "makeFrame = { [weak self] in self?.makeDetectionFrame(from: image) }" not in detection_schedule
                or "prepareDetectionFrameOnCurrentQueue: true" not in mask_text):
            err.append("VideoMasks: Vision proxy work still runs synchronously in the capture callback")
        if "private let poolLock" not in mask_text or "isPlausible" not in mask_text or "FrameGeometry" not in mask_text:
            err.append("VideoMasks: output-buffer isolation or pose outlier rejection is missing")
        if "processingEnabled" not in mask_text or "deactivateTrackingIfNeeded" not in mask_text:
            err.append("VideoMasks: enable/disable tracking lifecycle reset is missing")
        if "shouldDiscardUnmaskedVideoFrame" not in mask_text or "hasRenderedMaskedFrame" not in mask_text:
            err.append("VideoMasks: initial masked-frame recording latch is missing")
        if "let result = self.processingEnabled && !self.hasRenderedMaskedFrame" not in mask_text:
            err.append("VideoMasks: recording gate must close only before the first masked frame")
        if "DetectionFrame" not in mask_text or "VNImageRequestHandler(cgImage:" not in mask_text:
            err.append("VideoMasks: Vision must own an immutable camera-frame snapshot")
        if "roundVideoBack" not in mask_text or "roundVideoFront" not in mask_text or "publishesPreview" not in mask_text:
            err.append("VideoMasks: front and rear round-video streams are not isolated")
        if "CIPerspectiveTransform" not in mask_text or "AorusFaceGeometry.solvePose(input, frameSize:" not in mask_text or "landmarks?.leftEye" not in mask_text:
            err.append("VideoMasks: landmark-anchored perspective tracking is incomplete")
        # The pose is solved from the eyes, the nose and the mouth and carried forward between
        # readings; the blur preset blurs the face rather than drawing over it.
        for marker, message in (
            ("request.constellation = .constellation76Points", "VideoMasks: landmarks are read from the coarse constellation"),
            ("AorusFaceGeometry.extrapolate(tracked.pose, velocity: snapshot.velocity", "VideoMasks: the mask is drawn where the face was, not where it is"),
            ("reading.pose.pitch = measuredPitch - ", "VideoMasks: a constant nod draws every mask as a trapezoid"),
            ("if snapshot.preset == Self.blurPreset {", "VideoMasks: the blur preset is not composited"),
            ("private static func blurringFace(in image: CIImage, pose: AorusFacePose) -> CIImage", "VideoMasks: the face blur is missing"),
            ('let hold: CFTimeInterval = self.lastPreset == Self.blurPreset ? 2.5 : 0.9', "VideoMasks: a blurred face is shown again the moment tracking falters"),
        ):
            if marker not in mask_text:
                err.append(message)
        if "AorusVideoMaskAssets" not in mask_text or "custom-mask.png" not in mask_text:
            err.append("VideoMasks: PNG asset/custom-mask loading is incomplete")
        if 'Self.customPreset + ":"' not in mask_text or "customMaskURL(for preset:" not in mask_text:
            err.append("VideoMasks: named custom-mask loading is incomplete")
        if "verticalStretch: AorusFaceGeometry.verticalStretch(chinDrop: pose.chinDrop)" not in mask_text:
            err.append("VideoMasks: full-face mask coverage geometry is missing")
        if ".cropped(to: image.extent)" not in mask_text:
            err.append("VideoMasks: transformed masks can expand the frame and produce black borders")

    mask_assets = tg / "submodules" / "AorusGram" / "Resources" / "VideoMasks"
    expected_mask_assets = {"skull.png", "cyber.png", "oni.png", "phantom.png", "chrome.png", "aurora.png", "neoncat.png"}
    if not mask_assets.is_dir() or not expected_mask_assets.issubset({path.name for path in mask_assets.glob("*.png")}):
        err.append("VideoMasks: generated PNG mask assets are incomplete")

    mask_overlay = tg / "submodules" / "AorusGram" / "Sources" / "Features" / "AorusVideoMaskOverlayView.swift"
    if not mask_overlay.is_file():
        err.append("VideoMasks: local preview overlay implementation is missing")
    else:
        overlay_text = mask_overlay.read_text(encoding="utf-8")
        if "self.preset != preset || self.imageView.image == nil" not in overlay_text:
            err.append("VideoMasks: local preview must reuse its cached artwork")
        if "updateMaskFrame(animated: true)" in overlay_text or "shouldRasterize = true" in overlay_text:
            err.append("VideoMasks: local preview reintroduces delayed/rasterized tracking")
        if "self.isOpaque = false" not in overlay_text or "self.imageView.isOpaque = false" not in overlay_text:
            err.append("VideoMasks: local call overlay can render transparent pixels as black")
        if "target.layer.transform = CATransform3DIdentity" not in overlay_text or "CATransform3DRotate" in overlay_text:
            err.append("VideoMasks: local call overlay can freeze the native preview through 3D flattening")
        if 'if let values = info["quad"] as? [NSNumber], values.count == 8 {' not in overlay_text:
            err.append("VideoMasks: the local preview is not laid on the compositor's corners")
        if "private final class AorusFaceBlurPreviewView: UIView" not in overlay_text:
            err.append("VideoMasks: the local preview shows no blur for the blur preset")

    camera_output = tg / "submodules" / "Camera" / "CameraLegacy" / "Sources" / "CameraOutput.swift"
    if not camera_output.is_file():
        err.append("VideoMasks: CameraOutput.swift is missing")
    else:
        camera_output_text = camera_output.read_text(encoding="utf-8")
        if "stream-isolated round-video mask" not in camera_output_text or "sourcePosition == .front" not in camera_output_text:
            err.append("VideoMasks: round-video source streams are not isolated by physical camera")
        if "synchronouslyAcquireInitialPose" in camera_output_text:
            err.append("VideoMasks: CameraOutput still blocks capture on synchronous Vision detection")
        if "discard unmasked recording frames" not in camera_output_text or "if shouldRecordSampleBuffer {" not in camera_output_text:
            err.append("VideoMasks: unmasked round-video frames can still reach the recorder")
        if "processor.shouldDiscardUnmaskedVideoFrame" not in camera_output_text:
            err.append("VideoMasks: CameraOutput is not connected to the masked-frame latch")

    mask_editor = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusMaskEditorController.swift"
    if not mask_editor.is_file():
        err.append("VideoMasks: custom mask editor is missing")
    else:
        editor_text = mask_editor.read_text(encoding="utf-8")
        if "renderedImage()" not in editor_text or "setBlendMode(stroke.erasing ? .clear : .normal)" not in editor_text:
            err.append("VideoMasks: custom mask drawing/eraser pipeline is incomplete")
        if "AorusMaskLayer" not in editor_text or "UIImagePickerController" not in editor_text or "addText(" not in editor_text:
            err.append("VideoMasks: layered photo/text mask editor is incomplete")
        if "AorusCustomMaskStore" not in editor_text or "Mask Name" not in editor_text:
            err.append("VideoMasks: named custom-mask persistence is incomplete")
        if "UIPinchGestureRecognizer" not in editor_text or "UIRotationGestureRecognizer" not in editor_text or "movingPhoto" not in editor_text:
            err.append("VideoMasks: custom photo/text transforms are incomplete")
        if "context.addEllipse(in: faceClip)" not in editor_text:
            err.append("VideoMasks: imported photos must be clipped to the face template")
        if "static func delete(_ record: AorusCustomMaskRecord)" not in editor_text:
            err.append("VideoMasks: custom-mask deletion storage is incomplete")
        if "maximumZoomScale = 4.0" not in editor_text or "pinchStartTextSize" not in editor_text:
            err.append("VideoMasks: precision canvas/text zoom is incomplete")
        if "Keep an explicitly selected text item active" not in editor_text:
            err.append("VideoMasks: selected text does not support canvas-wide pinch")
        if "disablesInteractiveTransitionGestureRecognizerNow = { true }" not in editor_text:
            err.append("VideoMasks: editor must block swipe-back while drawing")
        if "override func gestureRecognizerShouldBegin" not in editor_text:
            err.append("VideoMasks: canvas gesture gate must override UIView's implementation")

    # Phone spoofing and the Stars amount sit on the AorusGram screen's Privacy and
    # Premium & Gifts sections since the Other page was dissolved.
    misc_controller = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusGramController.swift"
    if not misc_controller.is_file():
        err.append("PhoneSpoof: AorusGramController.swift is missing")
    else:
        misc_text = misc_controller.read_text(encoding="utf-8")
        if "returnKeyType: .done" not in misc_text or "#selector(UIResponder.resignFirstResponder)" not in misc_text:
            err.append("PhoneSpoof: Return must apply the number and dismiss the keyboard")
        if "shouldUpdateText: { text in" not in misc_text or "text.allSatisfy { $0.isNumber }" not in misc_text:
            err.append("FakeStars: Return input must remain numeric-only")
        if "AorusFakeStarsStore.changedNotification" not in misc_text:
            err.append("FakeStars: settings amount does not observe local purchases")

    fake_store = tg / "submodules" / "TelegramCore" / "Sources" / "AorusFakeGiftsStore.swift"
    if not fake_store.is_file():
        err.append("FakeStars: local gift store is missing")
    else:
        fake_store_text = fake_store.read_text(encoding="utf-8")
        required_store_markers = (
            "public var ownerPeerId: Int64",
            "public var instanceId: Int64",
            "public var purchasedLocally: Bool",
            "public static func ownProfileGifts()",
            "public static func remove(instanceId: Int64)",
            "storedOwner == 0 && !isEnabled",
            "public static func recordLocalGiftMessage",
            "public static func recordLocalPremiumMessage",
            "public static func spend(_ value: Int64)",
            "public static func setProfileVisibility(reference: StarGiftReference",
            "public static func transfer(reference: StarGiftReference",
            "public static func updateCollectionOrder(collectionId: Int32",
            "public static func isWorn(reference: StarGiftReference)",
            # The badges around the avatar in the settings preview read this one, and they cache
            # what it returns until changedNotification fires -- so the switch has to be checked
            # inside it, or switching fake gifts off leaves them pinned to the profile.
            "public static func pinnedProfileWrappers() -> [ProfileGiftsContext.State.StarGift] {\n"
            "        guard isEnabled else {",
        )
        if any(marker not in fake_store_text for marker in required_store_markers):
            err.append("FakeStars: local balance/gift persistence pipeline is incomplete")
        if "where gifts[index].ownerPeerId == 0" not in fake_store_text:
            err.append("FakeGifts: own-profile mutations are not isolated from recipient gifts")
        if "Keep every regular purchase as its own local instance" not in fake_store_text:
            err.append("FakeGifts: repeated regular purchases are not stored independently")
        if 'dict["fromPeerId"] = ["iv": renderedSenderPeerId]' not in fake_store_text:
            err.append("FakeGifts: edited sender is not reflected by regular gift wrappers")
        if '"savedToProfile": stored.showInProfile' not in fake_store_text:
            err.append("FakeGifts: hidden local gifts do not expose Telegram's native savedToProfile state")
        if "let ownGifts = all().filter { $0.ownerPeerId == 0 && !$0.convertedLocally }" not in fake_store_text:
            err.append("FakeGifts: hidden own-profile gifts are removed instead of remaining manageable")
        if "if !normalized.showInProfile" not in fake_store_text or "normalized.pinnedToTop = false" not in fake_store_text:
            err.append("FakeGifts: local manager can leave a hidden gift pinned")
        if "if value {\n                gifts[index].showInProfile = true" not in fake_store_text:
            err.append("FakeGifts: pinning a hidden local gift does not restore profile visibility")
        if "senderPeer.id.toInt64() == renderedSenderPeerId" not in fake_store_text or "fromPeer: senderPeer" not in fake_store_text:
            err.append("FakeGifts: non-anonymous local purchases do not resolve their sender peer")
        # A collectible bought with local Stars has to deliver the same card a real purchase does:
        # into the recipient's chat, or into Saved Messages when the buyer gifts themselves.
        # Returning early here is what left the purchase as a bare toast.
        if "action = .starGiftUnique(gift: ownedGift, isUpgrade: false, isTransferred: false, savedToProfile: true" not in fake_store_text:
            err.append("FakeGifts: a local collectible purchase does not deliver its gift card")
        # Wearing a local gift writes an emoji-status override, and the switch that hides the gifts
        # has to take that override back off the name. The badge is a field on the peer and nothing
        # re-reads the override between server syncs, so without the reconcile a worn fake kept
        # showing as «Носится» with the gifts switched off, until some unrelated sync came along.
        premium_registry = tg / "submodules" / "TelegramCore" / "Sources" / "Utils" / "AorusGramPremium.swift"
        premium_text = premium_registry.read_text(encoding="utf-8")
        required_premium_markers = (
            "if !AorusFakeGiftsStore.isEnabled && (wornFakeGift || isStoredStatusFromWornGift(rawId)) {",
            "public static func reconcileEmojiStatus(account: Account)",
            # The override exactly as it sits on disk, so a status the account really has can be
            # told apart from ours and is left alone when ours is taken off.
            "private static func storedEmojiStatus(_ rawId: Int64)",
            "public static func observeFakeGiftsSwitch(account: Account)",
            "AorusFakeGiftsStore.changedNotification",
        )
        if any(marker not in premium_text for marker in required_premium_markers):
            err.append(
                "FakeGifts: Utils/AorusGramPremium.swift does not follow the local gifts switch out of the emoji status"
            )
        account_context_text = (tg / "submodules" / "TelegramUI" / "Sources" / "AccountContext.swift").read_text(
            encoding="utf-8"
        )
        if "AorusGramPremium.observeFakeGiftsSwitch(account: account)" not in account_context_text:
            err.append("FakeGifts: AccountContext.swift does not observe the local gifts switch for the signed-in account")
        fake_gift_view = (
            tg
            / "submodules"
            / "TelegramUI"
            / "Components"
            / "Gifts"
            / "GiftViewScreen"
            / "Sources"
            / "GiftViewScreen.swift"
        )
        fake_gift_view_text = fake_gift_view.read_text(encoding="utf-8") if fake_gift_view.is_file() else ""
        if not all(token in fake_gift_view_text for token in (
            "if case let .profileGift(profileId, profileItem) = subject, profileId == component.context.account.peerId",
            "AorusFakeGiftsStore.displayedWalletOwner(for: profileItem.gift, reference: profileItem.reference",
            "switch (aorusWalletOwner == nil ? uniqueGift.owner : nil)",
            "state?.copyAddress(address)",
        )) or fake_gift_view_text.count("aorusAppendWalletOwner(address)") != 2:
            err.append("FakeGifts: missing scoped, native copyable TON owner row")
        # Opened from the profile, a local Pin goes through the profile's own toggle; opened from
        # anywhere else it goes through aorusPinLocalGift, which keeps the same limit and the same
        # replacement sheet. Neither may pin straight into the store.
        if "if let aorusToggle = controller.togglePinnedToTop" not in fake_gift_view_text:
            err.append("FakeGifts: local Pin/Unpin no longer uses the established toggle route")
        for marker in ("private func aorusPinLocalGift(", "GiftUnpinScreen(context: context, gift: gift, pinnedGifts: pinned"):
            if marker not in fake_gift_view_text:
                err.append("FakeGifts: a local gift pinned outside the profile skips the pinned limit")
        if "AorusFakeGiftsStore.setPinned(reference: aorusReference, !aorusPinned)" in fake_gift_view_text:
            err.append("FakeGifts: a local gift is pinned straight into the store with no limit")
        fake_gifts_list = (
            tg
            / "submodules"
            / "TelegramUI"
            / "Components"
            / "PeerInfo"
            / "PeerInfoVisualMediaPaneNode"
            / "Sources"
            / "GiftsListView.swift"
        )
        fake_gifts_list_text = fake_gifts_list.read_text(encoding="utf-8") if fake_gifts_list.is_file() else ""
        if "private var aorusSenderPeer: EnginePeer?" not in fake_gifts_list_text or "senderPeer: self.aorusSenderPeer" not in fake_gifts_list_text:
            err.append("FakeGifts: profile UI does not attach the loaded sender to local regular gifts")
        if (
            "stargifts_pinned_to_top_limit" not in fake_gifts_list_text
            or "self.pinnedReferences.count >= self.maxPinnedCount" not in fake_gifts_list_text
            or "AorusFakeGiftsStore.setPinned(reference: reference, pinnedToTop)" not in fake_gifts_list_text
            or "self.displayUnpinScreen?(product" not in fake_gifts_list_text
            or "// AorusGram: native detail Hide/Show for local fake gifts" not in fake_gifts_list_text
            or "AorusFakeGiftsStore.updateCollectionOrder(collectionId: collectionId" not in fake_gifts_list_text
            or "let orderedServer = ordered.filter { !localReferences.contains($0) }" not in fake_gifts_list_text
            or "self.aorusApplyGiftDraftToGrid()" not in fake_gifts_list_text
        ):
            err.append("FakeGifts: detail Hide/Show or native Pin/Unpin replacement route is incomplete")
        fake_gifts_pane = (
            tg
            / "submodules"
            / "TelegramUI"
            / "Components"
            / "PeerInfo"
            / "PeerInfoVisualMediaPaneNode"
            / "Sources"
            / "PeerInfoGiftsPaneNode.swift"
        )
        fake_gifts_pane_text = fake_gifts_pane.read_text(encoding="utf-8") if fake_gifts_pane.is_file() else ""
        if (
            "// AorusGram: local fake gift context Pin/Unpin" not in fake_gifts_pane_text
            or "// AorusGram: native mixed-gift replacement screen" not in fake_gifts_pane_text
            or "AorusFakeGiftsStore.setPinned(reference: reference, pinnedToTop)" not in fake_gifts_pane_text
            or "AorusFakeGiftsStore.updatePinnedReferences(updatedPinnedGifts" not in fake_gifts_pane_text
            or "let serverPinnedReferences = updatedPinnedGifts.filter" not in fake_gifts_pane_text
            or "profileGifts.updateStarGiftPinnedToTop(reference: reference, pinnedToTop: pinnedToTop)" not in fake_gifts_pane_text
            or "self.displayUnpinScreen(gift: gift)" not in fake_gifts_pane_text
            or "AorusFakeGiftsStore.hasPinnedProfileGifts" not in fake_gifts_pane_text
        ):
            err.append("FakeGifts: native mixed local/server pin replacement is incomplete")
        context_action_markers = (
            "// AorusGram: local fake gift context Wear/TakeOff",
            "// AorusGram: local fake gift context Hide/Show",
            "// AorusGram: local fake gift context Transfer",
            "AorusFakeGiftsStore.setProfileVisibility(reference: reference, added)",
            "AorusFakeGiftsStore.transfer(reference: reference, gift: gift.gift",
            "profileGifts.updateStarGiftAddedToProfile(reference: reference, added: added)",
            "return profileGifts.transferStarGift(prepaid: transferStars == 0, reference: reference, peerId: peerId)",
        )
        if any(marker not in fake_gifts_pane_text for marker in context_action_markers):
            err.append("FakeGifts: long-press Wear/Hide/Transfer routes are incomplete or replace native gift behavior")
        if (
            "strings.Gift_View_Header_TakeOff" not in fake_gifts_pane_text
            or "AorusFakeGiftsStore.isWorn(reference:" not in fake_gifts_pane_text
            or "setEmojiStatus(file: nil, expirationDate: nil)" not in fake_gifts_pane_text
        ):
            err.append("FakeGifts: long-press Wear action does not reflect or clear the local worn state")
        if "case let .slug(slug)" not in fake_store_text:
            err.append("FakeGifts: collectible slug references cannot resolve to local gifts")
        if 'dict["transferStars"] = 0' not in fake_store_text:
            err.append("FakeGifts: local collectibles do not expose Telegram's native Transfer button")
        if (
            "preservePurchasedCollectibleProvenance" not in fake_store_text
            or "if stored.purchasedLocally, let storedGift = stored.gift, case .unique = storedGift" not in fake_store_text
        ):
            err.append("FakeGifts: collectible purchases replace immutable original gift provenance")
        if (
            "// AorusGram: native header Transfer for local fake gifts" not in fake_gifts_list_text
            or "AorusFakeGiftsStore.transfer(reference: reference, gift: product.gift" not in fake_gifts_list_text
            or "return self.profileGifts.transferStarGift(prepaid: prepaid, reference: reference, peerId: peerId)" not in fake_gifts_list_text
        ):
            err.append("FakeGifts: native Transfer header is not routed locally without replacing Telegram's server route")
        fake_gift_view = (
            tg
            / "submodules"
            / "TelegramUI"
            / "Components"
            / "Gifts"
            / "GiftViewScreen"
            / "Sources"
            / "GiftViewScreen.swift"
        )
        fake_gift_view_text = fake_gift_view.read_text(encoding="utf-8") if fake_gift_view.is_file() else ""
        if (
            (
                "if let _ = arguments.transferStars {" not in fake_gift_view_text
                and "if arguments.transferStars != nil || self.isMyWalletGift(gift) {" not in fake_gift_view_text
            )
            or "presentationData.strings.Gift_View_Context_Transfer" not in fake_gift_view_text
        ):
            err.append("FakeGifts: Telegram's native Transfer overflow action is missing")
        if "StarsContext.State.Transaction.Flags = [.isLocal" in fake_store_text:
            err.append("FakeStars: completed local transactions are incorrectly non-interactive")
        if "if gift != nil { flags.insert(.isGift) }" not in fake_store_text:
            err.append("FakeStars: transaction type flags do not distinguish StarGift from Premium")
        if "revenueGraph: serverStats?.revenueGraph ?? .Empty" not in fake_store_text:
            err.append("FakeStars: native server revenue graph is replaced by local spending data")
        if "public static func statisticsGraph(" in fake_store_text:
            err.append("FakeStars: obsolete custom spending graph is still generated")

    gift_setup = tg / "submodules" / "TelegramUI" / "Components" / "Gifts" / "GiftSetupScreen" / "Sources" / "GiftSetupScreen.swift"
    if not gift_setup.is_file() or "AorusGram: local-only Stars purchase" not in gift_setup.read_text(encoding="utf-8"):
        err.append("FakeStars: native gift/Premium purchase hook is missing")

    gift_buy = tg / "submodules" / "TelegramUI" / "Components" / "Gifts" / "GiftViewScreen" / "Sources" / "GiftViewBuyGift.swift"
    if not gift_buy.is_file() or "AorusGram: local-only collectible purchase" not in gift_buy.read_text(encoding="utf-8"):
        err.append("FakeStars: native collectible purchase hook is missing")

    # Sold-out gifts are buyable, and only with "Show all gifts" and the local store on.
    #
    # Upstream has three gates: the picker routes a sold-out gift to a read-only card, the
    # setup screen disables its own send button, and the server refuses with
    # STARGIFT_USAGE_LIMITED. The first two are lifted here, and every one of them has to
    # stay behind `!AorusFakeGiftsStore.sellsWholeCatalogue` -- the switch, and fake Stars to
    # pay: the third gate is real, so without the local purchase replacing the request,
    # lifting the first two would only walk the user into a server error, and without the
    # switch the marketplace is Telegram's own. Counting the guards catches a future edit
    # that drops one.
    gift_options = tg / "submodules" / "TelegramUI" / "Components" / "Gifts" / "GiftOptionsScreen" / "Sources" / "GiftOptionsScreen.swift"
    if not gift_options.is_file():
        err.append("FakeStars: GiftOptionsScreen.swift is missing")
    else:
        gift_options_text = gift_options.read_text(encoding="utf-8")
        if "AorusGram: every gift is buyable locally" not in gift_options_text:
            err.append("FakeStars: sold-out gifts are still diverted to the read-only card")
        guards = gift_options_text.count("!AorusFakeGiftsStore.sellsWholeCatalogue")
        if guards != 6:
            err.append(f"FakeStars: gift picker has {guards} local-store guards, expected 6")
        # The two per-visible-item branches read a hoisted local instead of the store, so
        # a card being drawn on a scroll frame costs no UserDefaults lookup. They are
        # counted separately from the guards above for that reason: a future edit that
        # "simplifies" them back to `AorusFakeGiftsStore.sellsWholeCatalogue` would still pass
        # the count above while putting the lookup back into the scroll path.
        if "let aorusLocalGifts = AorusFakeGiftsStore.sellsWholeCatalogue" not in gift_options_text:
            err.append("FakeStars: the picker no longer hoists the local-store flag per layout pass")
        if gift_options_text.count("!aorusLocalGifts") != 2:
            err.append("FakeStars: the sold-out ribbon and the auction price label are not both gated")
        # With the prunes lifted the picker holds the whole catalogue, so the item walk has
        # to stop at the bottom of the screen instead of running the list every frame.
        if "if itemFrame.minY > visibleBounds.maxY {" not in gift_options_text:
            err.append("FakeStars: the gift grid walks the whole catalogue on every layout pass")
    if gift_setup.is_file():
        gift_setup_text = gift_setup.read_text(encoding="utf-8")
        if "AorusGram: a sold-out gift can still be sent locally" not in gift_setup_text:
            err.append("FakeStars: the send button is still disabled for a sold-out gift")
        if "if !AorusFakeGiftsStore.sellsWholeCatalogue, let availability = starGift.availability" not in gift_setup_text:
            err.append("FakeStars: the send button's sold-out guard is not tied to the local store")
        # The remaining-count bar states the sold-out claim in another shape, and the
        # auction context is what turns this screen into a bidding screen at all — the
        # send button alone is not enough to make a retired or auction gift buyable.
        if "if !AorusFakeGiftsStore.sellsWholeCatalogue, case let .starGift(starGift, _) = component.subject, let availability = starGift.availability {" not in gift_setup_text:
            err.append("FakeStars: the setup screen still shows the remaining-count bar")
        if "if !AorusFakeGiftsStore.sellsWholeCatalogue, case let .starGift(gift, _) = component.subject, gift.flags.contains(.isAuction)" not in gift_setup_text:
            err.append("FakeStars: the setup screen still subscribes to the auction context")

    fake_gifts_store = tg / "submodules" / "TelegramCore" / "Sources" / "AorusFakeGiftsStore.swift"
    fake_gifts_store_text = fake_gifts_store.read_text(encoding="utf-8") if fake_gifts_store.is_file() else ""
    if "return showsAllGifts && AorusFakeStarsStore.isEnabled" not in fake_gifts_store_text:
        err.append("FakeGifts: the whole catalogue is not tied to both Show all gifts and fake Stars")
    fake_gifts_controller = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusFakeGiftsController.swift"
    fake_gift_manage_controller = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusFakeGiftManageController.swift"
    fake_gifts_controller_text = fake_gifts_controller.read_text(encoding="utf-8") if fake_gifts_controller.is_file() else ""
    if "AorusFakeGiftsStore.ownProfileGifts()" not in fake_gifts_controller_text:
        err.append("FakeGifts: recipient gifts can leak into the manager list")
    if "AorusFakeGiftsStore.setShowsAllGifts(value)" not in fake_gifts_controller_text:
        err.append("FakeGifts: the Show all gifts switch is missing from the fake gifts screen")
    if (
        "genericGift.title?.trimmingCharacters" not in fake_gifts_controller_text
        or 'return (aorusL("Подарок", "Gift"), nil)' not in fake_gifts_controller_text
        or 'genericGift.id)' in fake_gifts_controller_text
    ):
        err.append("FakeGifts: regular gift list does not use Telegram titles without exposing internal ids")
    if not fake_gift_manage_controller.is_file() or "AorusFakeGiftsStore.ownProfileGifts()" not in fake_gift_manage_controller.read_text(encoding="utf-8"):
        err.append("FakeGifts: recipient gifts can leak into the manager editor")
    elif "AorusFakeGiftsStore.remove(instanceId: giftInstanceId)" not in fake_gift_manage_controller.read_text(encoding="utf-8"):
        err.append("FakeGifts: manager does not remove the selected gift instance")

    # The profile page colour for a header that is a background rather than a photograph.
    # Taken from the same two colours the cover is drawn between, not read back off the screen:
    # sampling exists because a photograph has no palette entry, and a background does.
    profile_tint = tg / "submodules" / "AorusGramUI" / "Sources" / "UI" / "GlassMorphism" / "AorusGlassProfileTint.swift"
    if profile_tint.is_file():
        profile_tint_text = profile_tint.read_text(encoding="utf-8")
        if "public static func publishCoverColor(_ color: UIColor, for peerId: Int64" not in profile_tint_text:
            err.append("ProfileTint: the direct page-colour publish is missing")
        # The sampler must stay exactly as upstream left it — every avatar in the app is shaded
        # through it.
        if "let shade = 1.0 - AorusGlassProfileTint.bandShadow" not in profile_tint_text:
            err.append("ProfileTint: the photo sampler's shade is no longer the plain constant")
        if "func bottomBandSample(of view: UIView, tail: CGFloat) -> Sample?" not in profile_tint_text:
            err.append("ProfileTint: the photo sampler's signature changed")

    # A pane paints the page through a stretched frame with a rounded hole in it — that frame
    # is what gives the block its corners, so it has to be painted with a colour that is
    # actually there. Reading a stored property made the tab square on one visit and rounded
    # on the next, depending on whether the theme had been pushed before the first layout.
    #
    # Checked line by line rather than by counting substrings: one of these assignments is a
    # ternary picking between the mask's `.white` and the page, and a count of exact matches
    # scored it as a stored-colour paint and failed a build on correct code.
    def _peer_info_pane(pane_name: str) -> Path:
        p = tg / "submodules" / "TelegramUI" / "Components" / "PeerInfo" / "PeerInfoPanes" / "Sources" / pane_name
        if p.is_file():
            return p
        return tg / "submodules" / "TelegramUI" / "Components" / "PeerInfo" / "PeerInfoScreen" / "Sources" / pane_name

    for pane_name in ("Panes/PeerInfoMembersPane.swift", "Panes/PeerInfoGroupsInCommonPaneNode.swift"):
        pane = _peer_info_pane(pane_name)
        if not pane.is_file():
            continue
        pane_text = pane.read_text(encoding="utf-8")
        if "aorusPageFallbackColor" not in pane_text:
            continue
        if "private var aorusResolvedPageColor: UIColor {" not in pane_text:
            err.append(f"InterfaceV2: {pane_name} no longer resolves its page colour at draw time")
        if "cornerRadius: 26.0" not in pane_text:
            err.append(f"InterfaceV2: {pane_name} lost the glass behind its card")
        # The material follows the page, not the app's theme. A pale avatar puts a light page
        # under a dark theme, and dark glass over a light page is the black card again — this
        # pane's own peer, the signal the rows take their ink from, so the two cannot disagree
        # and a profile opened from the list cannot repaint it.
        if "isDark: self.aorusPageIsDark" not in pane_text or "isDark: AorusGlassPane.profilePageIsDark" in pane_text:
            err.append(f"InterfaceV2: {pane_name} glass no longer follows the page's own ink")
        if "isDark: true" in pane_text:
            err.append(f"InterfaceV2: {pane_name} pins its glass dark regardless of the page")
        # The page inside a pane is laid over the screen's backdrop converted into the pane's
        # own coordinates, and a horizontal drag between two tabs moves the pane without laying
        # it out again. Without this the picture slides with the pane and the frame around the
        # block shows the page from a couple of hundred points further along.
        if "func aorusUpdatePageBackdropPosition()" not in pane_text:
            err.append(f"InterfaceV2: {pane_name} cannot follow the page while it is dragged")
        if "AorusPageBackdropPane" not in pane_text:
            err.append(f"InterfaceV2: {pane_name} no longer declares itself a page-backdrop pane")
        for number, line in enumerate(pane_text.splitlines(), start=1):
            if "self.listMaskView.tintColor" not in line or "=" not in line:
                continue
            value = line.split("=", 1)[1]
            # Legitimate: the page resolved at draw time, or the plain white the view takes
            # when it stops being a frame and becomes a mask for the stretched photo.
            if "aorusResolvedPageColor" in value or value.strip() == "maskColor":
                continue
            if value.strip() in (".white", "UIColor.white"):
                continue
            err.append(
                f"InterfaceV2: {pane_name}:{number} paints the page frame with "
                f"{value.strip()[:60]} instead of the colour resolved at draw time"
            )

    # An ItemListPeerItem in the plain style paints `plainBackgroundColor` behind every row —
    # black under the dark theme — and inside a profile pane that is a black slab over the glass
    # and over the page. It is what the groups tab was reported as, twice. `displayBackground:
    # false` reads like the fix and is not one: ItemListPeerItemNode assigns
    # `backgroundNode.isHidden` from it and then assigns that property again from
    # `displayDecorations` further down the same apply block, so the fill was never hidden. The
    # style is what actually decides the colour, so the style is what these panes switch.
    for pane_name in (
        "Panes/PeerInfoGroupsInCommonPaneNode.swift",
        "Panes/PeerInfoRecommendedPeersPane.swift",
    ):
        pane = _peer_info_pane(pane_name)
        if not pane.is_file():
            continue
        pane_text = pane.read_text(encoding="utf-8")
        if "style: AorusGlassPane.isEnabled ? .blocks : .plain" not in pane_text:
            err.append(f"InterfaceV2: {pane_name} rows are not switched off the plain fill")
        for number, line in enumerate(pane_text.splitlines(), start=1):
            if line.lstrip().startswith("//"):
                continue
            if "style: .plain" in line:
                err.append(
                    f"InterfaceV2: {pane_name}:{number} still builds a row at style: .plain, "
                    "which paints the theme's own background over the page"
                )
            # In code, not in the comment that explains why the parameter is useless;
            # Telegram 13.5 upstream passes displayBackground: false alongside our .blocks switch.
            if "displayBackground:" in line and "style: AorusGlassPane.isEnabled ? .blocks : .plain" not in line:
                err.append(
                    f"InterfaceV2: {pane_name}:{number} asks for displayBackground, which the "
                    "item node overwrites from displayDecorations and therefore ignores"
                )

    # A pane's ink is a property of the peer whose page it sits on, and of nothing else.
    #
    # `profilePageIsDark` reads one slot the whole app shares, owned by whichever profile laid
    # out last. Opening a member from a group's member list publishes that member's page into it
    # and posts the page notification, which wakes every pane in the stack — the group's member
    # list among them, still alive behind the profile that was just pushed. It rebuilt its rows in
    # the member's ink, nothing ever rebuilt them again, and the list came back with black names
    # on a dark page. That was the report; a pane that asks its own peer cannot have it.
    for pane_name in (
        "Panes/PeerInfoMembersPane.swift",
        "Panes/PeerInfoGroupsInCommonPaneNode.swift",
        "Panes/PeerInfoRecommendedPeersPane.swift",
    ):
        pane = _peer_info_pane(pane_name)
        if not pane.is_file():
            continue
        pane_text = pane.read_text(encoding="utf-8")
        if "private var aorusPageIsDark: Bool {" not in pane_text:
            err.append(f"InterfaceV2: {pane_name} no longer knows its own peer's ink")
        if "aorusGlassTheme(dark: self.aorusPageIsDark)" not in pane_text:
            err.append(f"InterfaceV2: {pane_name} does not build its rows from its own peer's ink")
        for number, line in enumerate(pane_text.splitlines(), start=1):
            if line.lstrip().startswith("//"):
                continue
            if "aorusGlassProfileTheme" in line:
                err.append(
                    f"InterfaceV2: {pane_name}:{number} derives its theme from the shared page "
                    "slot, which belongs to whichever profile laid out last"
                )

    # The glass on a profile page follows that page, not the app's theme: a pale avatar puts a
    # light page under a dark theme, and dark material over a light page is a grey slab a shade
    # off the page rather than glass. Reported as "different shades" on a channel with a white
    # photograph, and it is the same signal the ink over that page is already chosen from.
    for glass_name in (
        "PeerInfoScreenItemSectionContainerNode.swift",
        "PeerInfoHeaderEditingContentNode.swift",
        "PeerInfoHeaderButtonNode.swift",
    ):
        glass = tg / "submodules" / "TelegramUI" / "Components" / "PeerInfo" / "PeerInfoScreen" / "Sources" / glass_name
        if not glass.is_file():
            continue
        glass_text = glass.read_text(encoding="utf-8")
        if "GlassBackgroundView" not in glass_text:
            continue
        if "isDark: AorusGlassPane.profilePageIsDark" not in glass_text:
            err.append(f"InterfaceV2: {glass_name} glass no longer follows the page it sits on")
        if "isDark: true" in glass_text:
            err.append(f"InterfaceV2: {glass_name} pins its glass dark regardless of the page")

    presentation_theme = tg / "submodules" / "TelegramPresentationData" / "Sources" / "PresentationTheme.swift"
    if presentation_theme.is_file():
        presentation_theme_text = presentation_theme.read_text(encoding="utf-8")
        if "func aorusGlassTheme(dark: Bool) -> PresentationTheme {" not in presentation_theme_text:
            err.append("InterfaceV2: the per-page glass derivation is missing")

    masks_controller = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusMasksController.swift"
    if not masks_controller.is_file():
        err.append("VideoMasks: mask preset controller is missing")
    else:
        masks_controller_text = masks_controller.read_text(encoding="utf-8")
        if "AorusMaskPresetItemNode: ItemListRevealOptionsItemNode" not in masks_controller_text or "trash.fill" not in masks_controller_text:
            err.append("VideoMasks: custom-mask swipe deletion is incomplete")

    camera_output = tg / "submodules" / "Camera" / "CameraLegacy" / "Sources" / "CameraOutput.swift"
    if not camera_output.is_file() or "AorusGram: real-time video mask" not in camera_output.read_text(encoding="utf-8"):
        err.append("VideoMasks: round-video capture hook is missing")
    camera_preview = tg / "submodules" / "Camera" / "CameraLegacy" / "Sources" / "CameraPreviewView.swift"
    if not camera_preview.is_file() or "AorusGram: local round-video mask preview" not in camera_preview.read_text(encoding="utf-8"):
        err.append("VideoMasks: local round-video preview overlay is missing")

    call_capturer = tg / "submodules" / "TgVoipWebrtc" / "tgcalls" / "tgcalls" / "platform" / "darwin" / "VideoCameraCapturer.mm"
    if not call_capturer.is_file():
        err.append("VideoMasks: WebRTC camera capturer is missing")
    else:
        call_text = call_capturer.read_text(encoding="utf-8")
        if "AorusGram: real-time outgoing call mask" not in call_text:
            err.append("VideoMasks: outgoing call frame hook is missing")
        if "libyuv::ARGBToI420" not in call_text:
            err.append("VideoMasks: BGRA-to-WebRTC converter is missing")
        if 'int32_t orientation, int32_t mirrored' not in call_text or "@import AorusGram" in call_text:
            err.append("VideoMasks: module-free C bridge is missing")
        if "keep native call preview responsive under mask load" not in call_text or "alwaysDiscardsLateVideoFrames = YES" not in call_text:
            err.append("VideoMasks: outgoing mask processing can still backpressure the native call preview")
    call_preview = tg / "submodules" / "TgVoipWebrtc" / "tgcalls" / "tgcalls" / "platform" / "darwin" / "VideoCaptureView.mm"
    if not call_preview.is_file():
        err.append("VideoMasks: native call preview source is missing")
    else:
        call_preview_text = call_preview.read_text(encoding="utf-8")
        if any(token in call_preview_text for token in (
            "AorusGram: local call mask preview",
            "AorusVideoMaskCreateOverlayView",
            "_aorusMaskOverlayView",
            "AorusGram.AorusVideoMaskOverlayView",
        )):
            err.append("VideoMasks: local call preview still runs the duplicate mask overlay")
        if "[AVCaptureVideoPreviewLayer class]" not in call_preview_text:
            err.append("VideoMasks: local call preview no longer uses Telegram's native preview layer")

    presentation_call = tg / "submodules" / "TelegramCallsUI" / "Sources" / "PresentationCall.swift"
    if not presentation_call.is_file():
        err.append("VideoMasks: PresentationCall.swift is missing")
    else:
        presentation_call_text = presentation_call.read_text(encoding="utf-8")
        if "publish video-mask call phase" not in presentation_call_text or presentation_call_text.count('UserDefaults.standard.set(2, forKey: "aorusgram_video_mask_call_phase")') < 2:
            err.append("VideoMasks: Telegram call lifecycle is not connected to the mask compositor")
        if 'UserDefaults.standard.set(0, forKey: "aorusgram_video_mask_call_phase")' not in presentation_call_text:
            err.append("VideoMasks: call-mask phase is not cleared after calls and conferences")

    login_phone_entry = tg / "submodules" / "AuthorizationUI" / "Sources" / "AuthorizationSequencePhoneEntryController.swift"
    if not login_phone_entry.is_file():
        err.append("LoginBackupKey: phone-entry controller is missing")
    else:
        login_phone_entry_text = login_phone_entry.read_text(encoding="utf-8")
        if "private func aorusInstallBackupKeyButton()" not in login_phone_entry_text:
            err.append("LoginBackupKey: persistent backup-key installer is missing")
        if "!self.otherAccountPhoneNumbers.1.isEmpty || AorusLoginBackupPickerController.hasBackup()" not in login_phone_entry_text:
            err.append("LoginBackupKey: add-account flow is not guaranteed to expose the backup entry")
        if login_phone_entry_text.count("self.aorusInstallBackupKeyButton()") < 3:
            err.append("LoginBackupKey: key is not restored after navigation/layout updates")
        if "private var aorusBackupPickerPresented = false" not in login_phone_entry_text:
            err.append("LoginBackupKey: picker/passkey presentation guard is missing")
        if "guard !self.aorusBackupPickerPresented else { return }" not in login_phone_entry_text:
            err.append("LoginBackupKey: async passkey result can race the backup picker")
        if "isAddingAccount: !self.otherAccountPhoneNumbers.1.isEmpty" not in login_phone_entry_text:
            err.append("LoginBackupKey: add-account mode is not passed to the backup picker")

    login_backup_picker = tg / "submodules" / "AuthorizationUI" / "Sources" / "AorusLoginBackupPicker.swift"
    if not login_backup_picker.is_file():
        err.append("LoginBackupKey: backup picker source is missing")
    else:
        login_backup_picker_text = login_backup_picker.read_text(encoding="utf-8")
        if "No saved accounts yet" not in login_backup_picker_text:
            err.append("LoginBackupKey: empty backup state is missing")
        if "aorusgram_login_backup_selected_account_id" not in login_backup_picker_text:
            err.append("LoginBackupKey: selected backup account is not persisted")
        if "aorusgram_login_backup_add_account" not in login_backup_picker_text:
            err.append("LoginBackupKey: add-account restore mode is not persisted")

    account_backup_manager = tg / "submodules" / "AorusGram" / "Sources" / "Features" / "Accounts" / "AccountBackupManager.swift"
    if not account_backup_manager.is_file():
        err.append("LoginBackupKey: account backup manager is missing")
    else:
        account_backup_text = account_backup_manager.read_text(encoding="utf-8")
        for marker, message in (
            ("prepareRestore(selectedAccountId:", "selected-account restore is missing"),
            ("mergeIntoExisting", "add-account merge mode is missing"),
            ("mergedAtomicStateData", "Telegram account-state merge is missing"),
            ("continueMerge(journal, root: root)", "pending add-account merge is not applied at launch"),
            # A restore cut short between two moves is finished or undone at the next launch,
            # before any postbox opens, never left half old and half new.
            ("private static let journalName = \".aorus-restore-journal\"", "restore has no journal on disk"),
            ("case let .valid(journal):", "an unfinished restore is not resumed at launch"),
            ("outcome = resume(journal, root: root)", "an unfinished restore is not resumed at launch"),
            ("private static func rollBackRestore(", "an unfinished restore cannot be undone"),
            # A journal that is there but cannot be read or decoded is a restore under way whose
            # state is unknown: it must hold the launch, never pass for "no restore".
            ("case .unreadable, .corrupt:", "an unreadable or corrupt restore journal is taken for no restore"),
            ("public var blocksAccountAccess: Bool", "the restore outcome no longer says when the launch must stop"),
            # The rollback's clean-up only follows a recorded rollback, so a rerun can never take
            # slots already put back for the backup's.
            ("case rolledBack", "a finished rollback is not recorded before its clean-up"),
        ):
            if marker not in account_backup_text:
                err.append(f"LoginBackupKey: {message}")

    # The launch stops before any postbox opens when a restore can be neither finished nor
    # undone, and offers to retry or to cancel the restore instead of opening half-restored data.
    for marker, message in (
        ("AccountBackupManager.applyPendingRestoreIfNeeded(rootPath: rootPath).blocksAccountAccess", "a restore that could not finish does not stop the launch"),
        ("AccountBackupManager.retryUnfinishedRestore(rootPath: rootPath)", "the restore recovery prompt has no retry"),
        ("AccountBackupManager.abandonUnfinishedRestore(rootPath: rootPath)", "the restore recovery prompt cannot cancel the restore"),
    ):
        if marker not in t:
            err.append(f"LoginBackupKey: {message}")
    if "AccountBackupManager.applyPendingRestoreIfNeeded(rootPath: rootPath).blocksAccountAccess" in t:
        gate = t.index("AccountBackupManager.applyPendingRestoreIfNeeded(rootPath: rootPath).blocksAccountAccess")
        upgrades = t.find("performAppGroupUpgrades(appGroupPath:", gate)
        if upgrades == -1 or "return true" not in t[gate:upgrades]:
            err.append("LoginBackupKey: the restore gate does not end the launch before the app-group upgrades")

    if "selectedAccountId: selectedAccountId" not in t or "mergeIntoExisting: isAddingAccount" not in t:
        err.append("LoginBackupKey: AppDelegate ignores the selected account or add-account mode")

    # AorusGramBootstrap must run before Telegram creates either an authorized or
    # unauthorized account.  The latter owns the phone/code authorization network,
    # so moving this call below AccountManager would allow a cold-login connection
    # to be created before the fail-closed VLESS requirement is published.
    prepare_call = "AorusGramBootstrap.shared.prepareEntitlements()"
    icon_install_call = "AorusPluginIconValues.install()"
    if prepare_call not in t:
        err.append("AppDelegate: missing AorusGramBootstrap.shared.prepareEntitlements() before interface flags")
    elif icon_install_call in t and t.index(prepare_call) > t.index(icon_install_call):
        err.append("AppDelegate: prepareEntitlements() runs after AorusPluginIconValues.install()")
    elif "if AorusOldInterface.isEnabled" in t and t.index(prepare_call) > t.index("if AorusOldInterface.isEnabled"):
        err.append("AppDelegate: prepareEntitlements() runs after AorusOldInterface.isEnabled")

    bootstrap_call = "AorusGramBootstrap.shared.setup(accountPath: rootPath)"
    encryption_anchor = "let deviceSpecificEncryptionParameters = BuildConfig.deviceSpecificEncryptionParameters"
    account_manager_anchor = "let accountManager: AccountManager<TelegramAccountManagerTypes> = setupAccountManager"
    shared_context_anchor = "SharedAccountContextImpl("
    if bootstrap_call not in t:
        err.append("AppDelegate: missing AorusGramBootstrap.shared.setup() call (feature initialisation)")
    else:
        bootstrap_position = t.index(bootstrap_call)
        for anchor, message in (
            (encryption_anchor, "bootstrap no longer follows encryption/root-path setup"),
            (account_manager_anchor, "bootstrap runs after AccountManager; cold-login VLESS can be bypassed"),
            (shared_context_anchor, "bootstrap runs after SharedAccountContext; cold-login VLESS can be bypassed"),
        ):
            if anchor not in t:
                err.append(f"AppDelegate: source drift, missing ordering anchor {anchor}")
            elif anchor == encryption_anchor and t.index(anchor) > bootstrap_position:
                err.append(f"AppDelegate: {message}")
            elif anchor != encryption_anchor and bootstrap_position > t.index(anchor):
                err.append(f"AppDelegate: {message}")

    # Login completion is event-driven. Fixed launch delays miss users who finish
    # phone/code authorization later and leave the new authorized Network attached
    # to the closed bootstrap endpoint forever.
    for marker in (
        "AorusGram: publish the exact authorized-context transition",
        "self.contextValue = context",
        "AorusRealityManager.shared.ensureRunning()",
        'NSNotification.Name("aorusgram.activeAccountId")',
    ):
        if marker not in t:
            err.append(f"RealityProxy: authorized-account handoff is missing {marker}")
    if "for aorusDelay in [2.0, 5.0, 12.0, 30.0]" in t:
        err.append("RealityProxy: authorized-account handoff still depends on launch timers")
    handoff_assignment = t.find("            self.contextValue = context\n")
    handoff_sentinel = t.find("AorusGram: publish the exact authorized-context transition", handoff_assignment)
    handoff_restart = t.find("AorusRealityManager.shared.ensureRunning()", handoff_sentinel)
    if handoff_assignment < 0 or handoff_sentinel < handoff_assignment or handoff_restart < handoff_sentinel:
        err.append("RealityProxy: authorized-account VLESS handoff is not attached after contextValue assignment")

    license_provider = tg / "submodules" / "AorusGram" / "Sources" / "Features" / "Subscription" / "LicenseKeyProvider.swift"
    if not license_provider.is_file():
        err.append("LicenseKeyProvider.swift is missing")
    else:
        license_text = license_provider.read_text(encoding="utf-8")
        if "/*__AORUS_LICENSE_KEY_OBFUSCATED__*/" in license_text:
            err.append("LicenseKeyProvider: build-time key was not injected")
        if "keyChunks" in license_text:
            err.append("LicenseKeyProvider: legacy committed key material is present")
        if "/* AORUS-BUILD-KEY-INJECTED */" not in license_text:
            err.append("LicenseKeyProvider: trusted build-time injection sentinel is missing")

    build_provider = tg / "submodules" / "AorusGram" / "Sources" / "Features" / "Subscription" / "AorusBuildKeyProvider.swift"
    if not build_provider.is_file():
        err.append("AorusBuildKeyProvider.swift is missing")
    else:
        build_text = build_provider.read_text(encoding="utf-8")
        if "/*__AORUS_BUILD_POLICY_KEY_OBFUSCATED__*/" in build_text:
            err.append("AorusBuildKeyProvider: build-time key was not injected")
        if "/* AORUS-BUILD-POLICY-KEY-INJECTED */" not in build_text:
            err.append("AorusBuildKeyProvider: trusted build-time injection sentinel is missing")

    proxy_manager = tg / "submodules" / "AorusGram" / "Sources" / "Features" / "Network" / "AorusProxyManager.swift"
    if not proxy_manager.is_file():
        err.append("AorusProxyManager.swift is missing")
    else:
        proxy_text = proxy_manager.read_text(encoding="utf-8")
        if "/*__AORUS_PROXY_KEY_OBFUSCATED__*/" in proxy_text:
            err.append("AorusProxyManager: build-time proxy key was not injected")
        if "/* AORUS-BUILD-PROXY-KEY-INJECTED */" not in proxy_text:
            err.append("AorusProxyManager: trusted build-time proxy injection sentinel is missing")
        if "URLSession.shared.dataTask(with: request)" in proxy_text:
            err.append("AorusProxyManager: getProxy bypasses the protected API session")
        for marker in (
            "URLSessionConfiguration.ephemeral",
            "delegate: AorusPinnedSessionDelegate.shared",
            "apiSession.dataTask(with: signedRequest)",
            'forHTTPHeaderField: "X-Aorus-Device-Key"',
            'forHTTPHeaderField: "X-Aorus-Device-Proof"',
            "AorusRealityDeviceIdentity.proof",
            "AorusRealityEnvelopeVerifier.decode",
            "worker.schema == 2",
            "(1 ... 3600).contains(worker.ttl)",
            'mtprotoUnhealthyKey = "aorusgram_proxy_unhealthy_since"',
            'mtprotoConnectionStateKey = "aorusgram_vless_connection_state"',
            "mtprotoStallThreshold",
            "penalizedEndpoints[endpointKey(activeEndpoint)]",
        ):
            if marker not in proxy_text:
                err.append(f"AorusProxyManager: protected dynamic provision invariant is missing {marker}")
        for forbidden in (
            "ProxyKeychain",
            "ProxyVault",
            "AorusProxyConfig",
            "AorusProxyCandidate",
            "AorusCallProxyConfig",
        ):
            if forbidden in proxy_text:
                err.append(f"AorusProxyManager: legacy persisted/static proxy path remains {forbidden}")

    mt_tcp_connection = tg / "submodules" / "MtProtoKit" / "Sources" / "MTTcpConnection.m"
    if not mt_tcp_connection.is_file():
        err.append("MTProxyAntiDPI: MTTcpConnection.m is missing")
    else:
        mt_tcp_text = mt_tcp_connection.read_text(encoding="utf-8")
        for marker in (
            "generate_ml_kem_public_key",
            "HelloGenerationCommandMlKemKey",
            "HelloGenerationCommandBeginChoice",
            "MTCreateSafariClientHello",
        ):
            if marker not in mt_tcp_text:
                err.append(f"MTProxyAntiDPI: current Safari ClientHello marker is missing {marker}")

    network_source = tg / "submodules" / "TelegramCore" / "Sources" / "Network" / "Network.swift"
    if network_source.is_file():
        network_text = network_source.read_text(encoding="utf-8")
        for marker in (
            "AorusLocalSOCKS.port",
            "username: credentials.username, password: credentials.password",
            'dictionary(forKey: "b4f013e2-54e9-4e4d-b2e1-30edc1e5b7ca")',
            "aorusRequirementPid?.int32Value == aorusCurrentPid",
            "AorusLocalSOCKS.launchID",
            "guard aorusRequired || AorusLocalSOCKS.selectionRequiresTunnel(in: aorusStore)",
            "let initialActiveServer = aorusInitialSystemProxy.map",
            "network.aorusSeedNativeProxyServer(proxySettings?.effectiveActiveServer)\n            network.refreshAorusProxySettings()",
            'Bundle.main.bundleURL.pathExtension.lowercased() == "appex"',
            'MTSocksProxySettings(ip: "127.0.0.1"',
            "port: 38190",
            "secret: nil",
        ):
            if marker not in network_text:
                err.append(f"RealityProxy: loopback bridge is missing {marker}")
        for forbidden in (
            "aorusSecret.insert(0xdd, at: 0)",
            "aorusIsPadded",
        ):
            if forbidden in network_text:
                err.append(f"MTProxyAntiDPI: legacy dd downgrade path remains {forbidden}")
        for marker in (
            "private let aorusNativeProxyServer = Atomic<ProxyServerSettings?>(value: nil)",
            "func refreshAorusProxySettings()",
            "self.aorusNativeProxyServer.with { $0 }",
            "let _ = self.aorusNativeProxyServer.swap(activeServer)",
            "ProxyServerSettings(host: $0.ip",
            "WebProxyTransport.shared.apply(configuration:",
            "self.dropConnectionStatus()",
            'self.switchEngine(to: .rust, reason: "WEB proxy turned off")',
        ):
            if marker not in network_text:
                err.append(f"RealityProxy: native 13.0 proxy routing is missing {marker}")
        # initializedNetwork() is shared by authorized accounts and by both
        # UnauthorizedAccount creation paths.  Keep the system proxy mutation before
        # MTContext construction so phone-number and code requests cannot escape it.
        proxy_marker = "AorusGram: system proxy overrides any user setting"
        context_anchor = "let context = MTContext"
        if proxy_marker not in network_text:
            err.append("RealityProxy: system proxy injection marker is missing")
        elif context_anchor not in network_text:
            err.append("RealityProxy: Network.swift source drift, MTContext anchor is missing")
        elif network_text.index(proxy_marker) > network_text.index(context_anchor):
            err.append("RealityProxy: system proxy is applied after MTContext creation")

    account_source = tg / "submodules" / "TelegramCore" / "Sources" / "Account" / "Account.swift"
    if not account_source.is_file():
        err.append("RealityProxy: Account.swift is missing")
    else:
        account_text = account_source.read_text(encoding="utf-8")
        for marker in (
            'aorusgram_proxy_config_updated',
            'aorusgram_vless_connection_state',
            '"since": aorusStateSince',
            'aorusConnectionState = "online"',
            'aorusConnectionState = aorusProxyHasIssues ? "proxy_issue" : "connecting"',
            'network?.refreshAorusProxySettings()',
        ):
            if marker not in account_text:
                err.append(f"RealityProxy: runtime enforcement is missing {marker}")
        unauthorized_start = account_text.find("public class UnauthorizedAccount")
        unauthorized_end = account_text.find("func accountNetworkUsageInfoPath", unauthorized_start)
        if unauthorized_start < 0 or unauthorized_end < 0:
            err.append("RealityProxy: UnauthorizedAccount source boundaries are missing")
        else:
            unauthorized_text = account_text[unauthorized_start:unauthorized_end]
            for marker in (
                "AorusGram: hot-apply REALITY to the unauthorized login network",
                "private var aorusProxyObserver: NSObjectProtocol?",
                "private var aorusConnectionStatusDisposable: Disposable?",
                'NSNotification.Name("aorusgram_proxy_config_updated")',
                "network.refreshAorusProxySettings()",
                "network.connectionStatus.start",
                '"aorusgram_vless_unauthorized_connection_state"',
                '"since": since',
                "NotificationCenter.default.removeObserver(aorusProxyObserver)",
                "self.aorusConnectionStatusDisposable?.dispose()",
            ):
                if marker not in unauthorized_text:
                    err.append(f"RealityProxy: cold-login hot-apply is missing {marker}")
            for forbidden in (
                '"aorusgram_vless_connection_state"',
                '"aorusgram_proxy_unhealthy_since"',
            ):
                if forbidden in unauthorized_text:
                    err.append(f"RealityProxy: cold-login state can overwrite authorized watchdog {forbidden}")
        # Telegram's phone/code screen uses UnauthorizedAccount.  Guard both the
        # persisted-unauthorized and first-account branches against upstream drift.
        if account_text.count("return initializedNetwork(accountId: id") < 3:
            err.append("RealityProxy: Account.swift no longer exposes all initializedNetwork account paths")
        if account_text.count(".unauthorized(UnauthorizedAccount(") < 2:
            err.append("RealityProxy: one of the cold-login UnauthorizedAccount paths is missing")

    call_context = tg / "submodules" / "TelegramVoip" / "Sources" / "OngoingCallContext.swift"
    call_context_text = call_context.read_text(encoding="utf-8") if call_context.is_file() else ""
    if "AorusGram: additive proxied TCP reflector" in call_context_text:
        err.append("CallProxyUDP: obsolete forced TCP media patch is still present")
    for legacy_marker in (
        "AorusGramCallLogs",
        "AorusGram call diagnostics schema:",
        "aorusWriteBoundedCallLog",
        "aorusAppendCallDiagnostic",
    ):
        if legacy_marker in call_context_text:
            err.append(f"CallProxyUDP: removed call-log code is still present {legacy_marker}")

    call_proxy = tg / "submodules" / "TelegramCallsUI" / "Sources" / "AorusCallProxy.swift"
    call_proxy_text = call_proxy.read_text(encoding="utf-8") if call_proxy.is_file() else ""
    for marker in (
        "aorusgram_call_proxy_diagnostics",
        'status: "reality_required_not_ready"',
        'status: "direct_without_subscription"',
        'status: "reality_ready"',
        'udp: "xudp"',
        'host: "127.0.0.1"',
        "AorusLocalSOCKS.port",
        "username: credentials.username, password: credentials.password",
        'aorusRealityRequirementKey = "b4f013e2-54e9-4e4d-b2e1-30edc1e5b7ca"',
        "aorusClosedProxyPort",
        'requirementPid = requirement?["pid"] as? NSNumber',
        "requirementPid?.int32Value == currentPid",
        "required?.boolValue == true",
    ):
        if marker not in call_proxy_text:
            err.append(f"CallProxyREALITY: provisioning invariant is missing {marker}")

    # A call's media takes the call proxy as it is when the media starts, not as it was when the
    # call began to ring: the tunnel's endpoint may have come up or moved since.
    presentation_call_file = tg / "submodules" / "TelegramCallsUI" / "Sources" / "PresentationCall.swift"
    presentation_call_file_text = presentation_call_file.read_text(encoding="utf-8") if presentation_call_file.is_file() else ""
    if "proxyServer: aorusCallProxyServerSettings() ?? proxyServer, " not in presentation_call_file_text:
        err.append("CallProxy: the call's media no longer reads the call proxy as it starts")

    # Background work (docs/background-work.md): a call has the audio session to itself from its
    # first ring to its end, both features take effect as they are switched, and each presence
    # switch is remembered as it is now, so switching Always Online on again, or showing the
    # online status again, says "online" at once.
    wakeup_manager = tg / "submodules" / "TelegramUI" / "Sources" / "SharedWakeupManager.swift"
    wakeup_manager_text = wakeup_manager.read_text(encoding="utf-8") if wakeup_manager.is_file() else ""
    if "$0.2.backgroundAudio || $0.2.activeCalls" in wakeup_manager_text:
        err.append("BackgroundWork: the keep-alive still waits underneath a call instead of letting go")
    notifier = tg / "submodules" / "TelegramUI" / "Sources" / "AorusBackgroundPresence.swift"
    notifier_text = notifier.read_text(encoding="utf-8") if notifier.is_file() else ""
    if 'appendingPathComponent("Library/Sounds")' in notifier_text:
        err.append("BackgroundWork: notification tones are copied beside Telegram's data again, where iOS does not look for them")
    for relative, markers in (
        ("submodules/TelegramUI/Sources/SharedWakeupManager.swift", (
            "let hasCall = self.accountsAndTasks.contains(where: { $0.2.activeCalls })",
            "guard isAway && !hasCall && !self.accountsAndTasks.isEmpty && AorusBackgroundWork.isWanted else {",
            "private func aorusBackgroundSettingsChanged() {",
            "self?.aorusBackgroundSettingsChanged()",
        )),
        # A notification's tone goes where iOS looks for the sound of a notification the app posts:
        # the app's own Library/Sounds, not beside Telegram's data, which a re-signed build keeps
        # in AorusgramGroupFallback, where iOS never looks.
        ("submodules/TelegramUI/Sources/AorusBackgroundPresence.swift", (
            "FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask).first",
            "library.appendingPathComponent(\"Sounds\", isDirectory: true)",
            "case .default, .bundledModern, .bundledClassic:",
        )),
        ("submodules/TelegramCore/Sources/State/ManagedAccountPresence.swift", (
            "let wasAlwaysOnline = aorusAlwaysOnline.swap(alwaysOnline)",
            "let revealed = wasConcealing && !conceals",
            "NotificationCenter.default.removeObserver(aorusSettingsObserver)",
        )),
        # The caches' auto-clean is started at launch, from the module that sees AorusGramUI;
        # its only call used to be in a bootstrap nothing runs.
        ("submodules/TelegramUI/Sources/AppDelegate.swift", (
            "AorusInterfaceLaunch.start()",
        )),
        ("submodules/TelegramUI/Sources/AorusInterfaceLaunch.swift", (
            "AorusCacheManager.shared.refresh()",
        )),
    ):
        source = tg / relative
        source_text = source.read_text(encoding="utf-8") if source.is_file() else ""
        for marker in markers:
            if marker not in source_text:
                err.append(f"BackgroundWork: {relative} is missing {marker}")

    web_tunnel = tg / "submodules" / "WebUI" / "Sources" / "AorusWebTunnel.swift"
    web_tunnel_text = web_tunnel.read_text(encoding="utf-8") if web_tunnel.is_file() else ""
    for marker in (
        'aorusTunnelRequirementKey = "b4f013e2-54e9-4e4d-b2e1-30edc1e5b7ca"',
        'let pid = requirement["pid"] as? NSNumber',
        "pid.int32Value == ProcessInfo.processInfo.processIdentifier",
        "return required.boolValue",
    ):
        if marker not in web_tunnel_text:
            err.append(f"WebTunnelREALITY: process-bound requirement invariant is missing {marker}")

    atunnel_status = tg / "submodules" / "AorusGramUI" / "Sources" / "ATunnelStatusViewController.swift"
    atunnel_status_text = atunnel_status.read_text(encoding="utf-8") if atunnel_status.is_file() else ""
    for marker in (
        "processBoundTunnelState()",
        'UserDefaults(suiteName: "ng.session.store")',
        'requirement?["pid"] as? NSNumber',
        "requirementPID == currentPID",
        'requirement?["required"] as? NSNumber',
        "AorusLocalSOCKS.port != nil",
        "currentTunnelBlocked()",
    ):
        if marker not in atunnel_status_text:
            err.append(f"ATunnelDiagnostics: process-bound invariant is missing {marker}")

    reality_profile = tg / "submodules" / "AorusGram" / "Sources" / "Features" / "Network" / "AorusRealityProfile.swift"
    reality_manager = tg / "submodules" / "AorusGram" / "Sources" / "Features" / "Network" / "AorusRealityManager.swift"
    reality_proxy = tg / "submodules" / "AorusGram" / "Sources" / "Features" / "Network" / "AorusProxyManager.swift"
    if not reality_profile.is_file() or not reality_manager.is_file() or not reality_proxy.is_file():
        err.append("RealityProxy: embedded core sources are missing")
    else:
        reality_profile_text = reality_profile.read_text(encoding="utf-8")
        reality_manager_text = reality_manager.read_text(encoding="utf-8")
        reality_proxy_text = reality_proxy.read_text(encoding="utf-8")
        for marker in (
            "AorusRealityEnvelopeVerifier",
            "Curve25519.Signing.PublicKey",
            "AorusRealityDeviceIdentity",
            "ecdsaSignatureMessageX962SHA256",
            "envelope.requestNonce",
        ):
            if marker not in reality_profile_text:
                err.append(f"RealityProxy: dynamic profile invariant is missing {marker}")
        for forbidden in (
            "AorusRealityProfileProvider",
            "__AORUS_REALITY_PROFILE_",
            "AORUS-BUILD-REALITY-PROFILE-INJECTED",
        ):
            if forbidden in reality_profile_text:
                err.append(f"RealityProxy: static profile path remains {forbidden}")
        for marker in (
            "import LibXray",
            '"runXrayFromJson"',
            '"packetEncoding": "xudp"',
            '"security": "reality"',
            # The requirement Telegram reads is the route's decision, not the licence's: an
            # authorized account whose direct route works must not be redirected at all. The
            # authorization is still a gate, one step earlier -- the route refuses to escalate
            # without it -- so what is published here is the route and nothing else.
            "publishRequirement(required: AorusHybridRoute.shared.tunnelIsRequired)",
            '"required": required',
            "AorusLicenseAccess.isAllowed",
            "waitForCoreAndLocalSocks(",
            "localSocksIsReady(port:",
            "realityPreflight(port:",
            "telegramPreflightTargets",
            "reality_preflight_ready",
            "reality_preflight_failed",
            "local_socks_connect_timeout",
            "local_socks_negotiation_timeout",
            "reality_connect_timeout",
            "var isRemotePathFailure: Bool",
            "case .tunnelConnectFailed, .tunnelConnectTimedOut:",
            "socksConnectRequest(host:",
            "aorusgram_reality_bootstrap_trace",
            "profileDidVerify()",
            "recordEndpointProbe(priority:",
            "bridge_tcp_reachable",
            "profile_applied",
            "realityEndpointDidFail(endpoint)",
            "rankedEndpoints.remove(at: index)",
            "rankedEndpoints.append(endpoint)",
            "rankedEndpoints = [endpoint] + rankedEndpoints.filter",
            "Data([0x05, 0x01, 0x02])",
            "Data([0x05, 0x02])",
            "AorusLocalSOCKS.authenticationRequest",
            "Data([0x01, 0x00])",
            "waitForCoreStop()",
            "restartRetryDelays",
            "scheduleRestartRetryLocked()",
            "cancelRestartRetryLocked(resetAttempt: true)",
            "let endpointOrder = rankedEndpoints.isEmpty ? profile.validEndpoints : rankedEndpoints",
            "let activeEndpoint = self.activeEndpoint",
            "nextRanked.contains(activeEndpoint)",
            "previousCredential == profile.credential",
            # Selection speed. One preflight budget cannot both sweep candidates cheaply and
            # wait out a slow radio, so there are three, and only the endpoints that ran out
            # of time earn the patient retry. Collapsing them back to one figure is how a
            # blocked bridge became half a minute of a client that looks offline.
            "preflightFastTimeout",
            "preflightPatientTimeout",
            "preflightConfirmTimeout",
            "case slowRemotePath",
            "for endpoint in slowEndpoints",
            "localPortIsAvailable(localPort)",
            # A watchdog failover has to be able to move: without this the core defends the
            # endpoint it was called about, because its own preflight still passes.
            "reselectEndpoint: Bool = false",
            "!reselectEndpoint,",
        ):
            if marker not in reality_manager_text:
                err.append(f"RealityProxy: core invariant is missing {marker}")
        for marker in (
            # Start on the signed order, measure afterwards. Ranking before the first apply()
            # leaves Telegram with no route for the whole sweep, which is the cold start that
            # never receives a login code.
            "provisionalOrder(profile.validEndpoints)",
            "defendActive: false",
            "rememberGoodEndpoint(endpoint)",
            "reselectEndpoint: reselectEndpoint",
            "reprobeCurrentProfile(reselectEndpoint: true)",
            # Nothing to fail over to is the state this watchdog exists for, not a reason to
            # give up on it.
            "AorusRealityManager.shared.ensureRunning()",
        ):
            if marker not in reality_proxy_text:
                err.append(f"RealityProxy: recovery invariant is missing {marker}")
        provisional_index = reality_proxy_text.find("apply(profile: profile, rankedEndpoints: provisional)")
        sweep_index = reality_proxy_text.find("rankEndpoints(profile.validEndpoints, defendActive: false)")
        if provisional_index < 0 or sweep_index < 0 or sweep_index < provisional_index:
            err.append("RealityProxy: endpoint ranking runs before Telegram is given a route")
        keep_start = reality_manager_text.find("if previousCredential == profile.credential")
        keep_end = reality_manager_text.find('self.recordDiagnostic(stage: "profile_applied")', keep_start)
        keep_block = reality_manager_text[keep_start:keep_end]
        if "let preflight = self.realityPreflight(" not in keep_block or "canKeepRunning = preflight == .ready" not in keep_block:
            err.append("RealityProxy: active endpoint can survive reranking without a fresh full preflight")
        for marker in (
            "AorusRealityManager.shared.profileDidVerify()",
            "AorusRealityManager.shared.recordEndpointProbe(",
            "func realityEndpointDidFail(_ endpoint:",
            "penalizedEndpoints[endpointKey(endpoint)]",
        ):
            if marker not in reality_proxy_text:
                err.append(f"RealityProxy: provisioner trace invariant is missing {marker}")
        preflight_index = reality_manager_text.find("let preflight = realityPreflight(")
        publish_index = reality_manager_text.find("publishEndpoint(port: localPort)", preflight_index)
        if preflight_index < 0 or publish_index < 0 or publish_index < preflight_index:
            err.append("RealityProxy: endpoint can be published before full tunnel preflight")
        if 'normalizedAddress != "0.0.0.0"' not in reality_profile_text:
            err.append("RealityProxy: endpoint validation accepts an unspecified address")

    # The runtime integrity guard must not leak what it is. It was defeated once because
    # every jailbreak path and framework name shipped as a plain literal and the type and
    # methods were named after what they detect — `strings | grep -i cydia|frida` found the
    # lot. The generator obfuscates the literals and neutralises the symbol names; pin that
    # so a hand-edit cannot quietly reintroduce a give-away.
    guard_src = Path(__file__).parent.parent / "patches" / "submodules" / "AorusGramUI" / "Sources" / "Security" / "AorusTamperGuard.swift"
    guard_app = Path(__file__).parent.parent / "AorusGram" / "Sources" / "Security" / "AorusTamperGuard.swift"
    for guard in (guard_src, guard_app):
        if not guard.is_file():
            err.append(f"TamperGuard: {guard.name} is missing")
            continue
        gtext = guard.read_text(encoding="utf-8")
        if "GENERATED by scripts/gen_tamper_guard.py" not in gtext:
            err.append(f"TamperGuard: {guard} is not the generated file — run gen_tamper_guard.py")
        # No plaintext indicator may appear as a Swift string literal (comments are fine —
        # they are stripped at compile). Scan only for the telltale words inside quotes and
        # in identifier positions.
        code_lines = [ln for ln in gtext.splitlines() if not ln.lstrip().startswith("//")]
        code = "\n".join(code_lines)
        for leak in ("Cydia", "MobileSubstrate", "frida", "Frida", "jailbreak", "Jailbreak",
                     "ellekit", "cynject", "AorusTamperGuard", "isFridaDetected", "markFrida",
                     "Powered by Claude", "AORUS-AUTH"):
            if leak in code:
                err.append(f"TamperGuard: {guard.name} leaks '{leak}' outside comments")
    # Only the core owns the runtime state and its accumulator.
    if guard_app.is_file() and "AorusSessionCounter.shared.increment()" not in guard_app.read_text(encoding="utf-8"):
        err.append("TamperGuard: the app copy no longer feeds the accumulator")
    if guard_src.is_file() and "typealias AorusSessionMetrics = AorusGram.AorusSessionMetrics" not in guard_src.read_text(encoding="utf-8"):
        err.append("TamperGuard: UI must use the runtime integrity state from AorusGram")

    aorus_build = tg / "submodules" / "AorusGram" / "BUILD"
    aorus_build_text = aorus_build.read_text(encoding="utf-8") if aorus_build.is_file() else ""
    for marker in ("apple_static_xcframework_import", 'name = "LibXray"', '":LibXray"'):
        if marker not in aorus_build_text:
            err.append(f"RealityProxy: Bazel libXray import is missing {marker}")
    xray_info = tg / "submodules" / "AorusGram" / "ThirdParty" / "LibXray.xcframework" / "Info.plist"
    if not xray_info.is_file():
        err.append("RealityProxy: pinned LibXray.xcframework was not staged")

    call_log_export = tg / "submodules" / "AorusGramUI" / "Sources" / "Core" / "AorusCallLogsExport.swift"
    if call_log_export.exists():
        err.append("CallLogsExport: removed exporter source is still present")

    presentation_call_manager = (
        tg / "submodules" / "TelegramCallsUI" / "Sources" / "PresentationCallManager.swift"
    )
    presentation_call_text = (
        presentation_call_manager.read_text(encoding="utf-8")
        if presentation_call_manager.is_file()
        else ""
    )
    if "ignore the per-user useForCalls toggle" not in presentation_call_text:
        err.append("CallProxyUDP: active proxy is no longer forced for calls")

    native_networking = (
        tg
        / "submodules"
        / "TgVoipWebrtc"
        / "tgcalls"
        / "tgcalls"
        / "v2"
        / "NativeNetworkingImpl.cpp"
    )
    native_networking_text = native_networking.read_text(encoding="utf-8") if native_networking.is_file() else ""
    if "AorusGram: apply SOCKS5 proxy to the port allocator" not in native_networking_text:
        err.append("CallProxyUDP: v2 port allocator does not receive the SOCKS5 proxy")
    if "AorusGram: keep UDP reflector relay enabled for SOCKS5" not in native_networking_text:
        err.append("CallProxyUDP: proxied reflector UDP remains disabled")

    reflector_port = (
        tg
        / "submodules"
        / "TgVoipWebrtc"
        / "tgcalls"
        / "tgcalls"
        / "v2"
        / "ReflectorPort.cpp"
    )
    reflector_text = reflector_port.read_text(encoding="utf-8") if reflector_port.is_file() else ""
    is_m159_reflector = "proxy_.has_value()" in reflector_text
    for marker in (
        "AorusGram SOCKS5 UDP diagnostics schema: 3",
        "class AorusSocks5UdpProxySocket final",
        "SOCKS5 UDP ASSOCIATE",
        "proxy_.has_value()" if is_m159_reflector else "proxy().type == rtc::ProxyType::PROXY_SOCKS5",
        "first UDP payload sent",
        "first UDP payload received",
        "rejected relay datagram source=",
        "malformed relay datagram reason=",
        "controlPeer=",
        "pre-handshake queue",
        "unexpectedRelayPackets",
        "malformedPackets",
        "LogSummary",
    ):
        if marker not in reflector_text:
            err.append(f"CallProxyUDP: reflector transport is missing {marker}")
    if "class AorusSocks5ProxySocket" in reflector_text:
        err.append("CallProxyUDP: obsolete TCP SOCKS5 reflector wrapper is still present")
    # The relay is the in-process VLESS core, so it answers on loopback. A media
    # socket bound to the interface address cannot reach it, and the failure is
    # silent — the call negotiates and carries nothing. Pin the bind decision.
    loopback_markers = (
        (
            "const bool aorusProxyIsLocal = aorusProxyAddress.IsLoopbackIP();",
            "? webrtc::SocketAddress(aorusProxyAddress.ipaddr(), 0)",
            "socket_factory()->CreateUdpSocket(env(), aorusUdpBindAddress, min_port(), max_port());",
        )
        if is_m159_reflector
        else (
            "const bool aorusProxyIsLocal = aorusUsesSocks5 && proxy().address.IsLoopbackIP();",
            "? rtc::SocketAddress(proxy().address.ipaddr(), 0)",
            "socket_factory()->CreateUdpSocket(aorusUdpBindAddress, min_port(), max_port());",
        )
    )
    for marker in loopback_markers:
        if marker not in reflector_text:
            err.append(f"CallProxyUDP: loopback media bind is missing {marker}")
    if "CreateUdpSocket(rtc::SocketAddress(Network()->GetBestIP(), 0), min_port(), max_port())" in reflector_text:
        err.append("CallProxyUDP: media socket still binds unconditionally to the interface address")

    chat_lock = tg / "submodules" / "AorusGramUI" / "Sources" / "Features" / "Privacy" / "AorusChatLock.swift"
    chat_lock_text = chat_lock.read_text(encoding="utf-8") if chat_lock.is_file() else ""
    for marker in (
        "enabledKey(accountId:",
        "peersKey(accountId:",
        "aorusChatLockIsProtected(_ accountId:",
        "aorusChatLockAuthenticate(_ accountId:",
        "completion(false)",
    ):
        if marker not in chat_lock_text:
            err.append(f"ChatProtection: account-scoped fail-closed invariant is missing {marker}")

    chat_list_controller = tg / "submodules" / "ChatListUI" / "Sources" / "ChatListController.swift"
    chat_list_controller_text = chat_list_controller.read_text(encoding="utf-8") if chat_list_controller.is_file() else ""
    if "aorusChatLockRequiresAuth(strongSelf.context.account.id.int64, aorusPeer.id.toInt64())" not in chat_list_controller_text:
        err.append("ChatProtection: preview gate must reuse Telegram's unwrapped strongSelf")
    if "AorusGram: Chat Lock — never reveal" in chat_list_controller_text and "guard let self else" in chat_list_controller_text[
        chat_list_controller_text.find("AorusGram: Chat Lock — never reveal"):
        chat_list_controller_text.find("AorusGram: Chat Lock — never reveal") + 500
    ]:
        err.append("ChatProtection: preview gate introduces a duplicate self unwrap")

    chat_search = tg / "submodules" / "ChatListUI" / "Sources" / "ChatListSearchListPaneNode.swift"
    chat_search_text = chat_search.read_text(encoding="utf-8") if chat_search.is_file() else ""
    if "aorusChatLockRequiresAuth(context.account.id.int64, aorusMessageId.peerId.toInt64())" not in chat_search_text:
        err.append("ChatProtection: search filter must use the captured non-optional account context")
    if "aorusChatLockRequiresAuth(self.context.account.id.int64, aorusMessageId.peerId.toInt64())" in chat_search_text:
        err.append("ChatProtection: search filter dereferences optional self")

    chat_list_item = tg / "submodules" / "ChatListUI" / "Sources" / "Node" / "ChatListItem.swift"
    chat_list_item_text = chat_list_item.read_text(encoding="utf-8") if chat_list_item.is_file() else ""
    for marker in (
        "AorusGram: Chat Protection — hide drafts while locked",
        "draftState = aorusHideProtectedDraft ? nil : draftStateValue",
        "mediaDraftContentType = aorusHideProtectedDraft ? nil : peerData.mediaDraftContentType",
    ):
        if marker not in chat_list_item_text:
            err.append(f"ChatProtection: locked chat rows can still leak drafts — missing {marker}")

    # The retired Chat Summary must not leave a switch, state flag, localization, feature
    # identifier, or compiled manager behind in the copied AorusGram module.
    aorusgram_root = tg / "submodules" / "AorusGramUI" / "Sources"
    retired_summary_tokens = ("chatSummary", "chat_summary", "Chat Summary", "Сводка чата")
    if aorusgram_root.is_dir():
        for swift_path in aorusgram_root.rglob("*.swift"):
            swift_text = swift_path.read_text(encoding="utf-8")
            for token in retired_summary_tokens:
                if token in swift_text:
                    err.append(f"ChatSummary: retired feature token remains in {swift_path.name}: {token}")
    if (aorusgram_root / "Features" / "AI" / "ChatSummaryManager.swift").exists():
        err.append("ChatSummary: retired manager is still compiled")

    recent_sticker_paths = (
        tg / "submodules" / "TelegramCore" / "Sources" / "State" / "SynchronizeRecentlyUsedMediaOperations.swift",
        tg / "submodules" / "TelegramCore" / "Sources" / "State" / "ApplyUpdateMessage.swift",
        tg / "submodules" / "TelegramCore" / "Sources" / "State" / "AccountStateManagementUtils.swift"
        if (tg / "submodules" / "TelegramCore" / "Sources" / "State" / "AccountStateManagementUtils.swift").is_file()
        else tg / "submodules" / "TelegramCore" / "Sources" / "State" / "Sync" / "StateReplay+Finalize.swift",
    )
    for recent_path in recent_sticker_paths:
        recent_text = recent_path.read_text(encoding="utf-8") if recent_path.is_file() else ""
        if "AorusGram: unlimited recent stickers" not in recent_text:
            err.append(f"RecentStickers: unlimited-history marker missing from {recent_path.name}")
        for line in recent_text.splitlines():
            if "CloudRecentStickers" in line and "removeTailIfCountExceeds: 20" in line:
                err.append(f"RecentStickers: stock 20-item limit remains in {recent_path.name}")
    managed_recent = tg / "submodules" / "TelegramCore" / "Sources" / "State" / "ManagedRecentStickers.swift"
    managed_recent_text = managed_recent.read_text(encoding="utf-8") if managed_recent.is_file() else ""
    for marker in (
        "AorusGram: hash only Telegram's cloud window",
        "itemIds = Array(itemIds.prefix(20))",
        "AorusGram: unlimited recent stickers — retain the local tail",
        "transaction.getOrderedListItems(collectionId: collectionId)",
        "mergedIds.insert(localId).inserted",
    ):
        if marker not in managed_recent_text:
            err.append(f"RecentStickers: cloud synchronization can truncate local history — missing {marker}")

    clipboard_history = tg / "submodules" / "AorusGramUI" / "Sources" / "Core" / "AorusClipboardHistory.swift"
    clipboard_text = clipboard_history.read_text(encoding="utf-8") if clipboard_history.is_file() else ""
    for marker in (
        "clipboard-history.json",
        "completeUntilFirstUserAuthentication",
        "maxStoredBytes",
        "retention:",
    ):
        if marker not in clipboard_text:
            err.append(f"ClipboardHistory: protected bounded storage is missing {marker}")

    wall = tg / "submodules" / "TelegramUI" / "Sources" / "AorusWall.swift"
    wall_text = wall.read_text(encoding="utf-8") if wall.is_file() else ""
    for marker in (
        "title: AorusL10n.current.wallRefresh",
        'image: UIImage(systemName: "gearshape")',
        "private func aorusFilledHouseTabImage(color: UIColor)",
        'UIImage(systemName: "house.fill", withConfiguration: configuration)',
        "context.cgContext.setBlendMode(.clear)",
        "controller.tabBarItem.image = AorusPluginIconValues.own(aorusFilledHouseTabImage(",
        "controller.tabBarItem.selectedImage = AorusPluginIconValues.own(aorusFilledHouseTabImage(",
        # The tab bar draws plain images with `tintColor: nil` (only Lottie-backed stock tabs
        # get themed), so the house must be rendered in the theme colour and refreshed when
        # the theme changes — otherwise it stays the inherited tint (white) forever.
        "tabBarTheme.iconColor",
        "tabBarTheme.selectedIconColor",
    ):
        if marker not in wall_text:
            err.append(f"Wall: stable native header/tab integration is missing {marker}")
    for marker in (
        "recommendedChannels(peerId: nil)",
        "for peerId in peerIds",
        "addAdditionalPreloadHistoryPeerId(peerId: peerId)",
        "transaction.aorusWallMessages(",
        "private var expansionPreloadDisposable = DisposableSet()",
        "self.expansionPreloadDisposable = DisposableSet()",
        "self?.expansionPreloadDisposable.remove(preload)",
        "discoveredRecommendationPeerIds",
        "private static let subscribedScanBatch = 24",
        "private static let recommendedScanBatch = 24",
        "private static let maxExpansionAdditions = 8",
        "private static let minimumHealthySourceCount = 8",
        "currentSourceCounts",
        "var candidatesByRank:",
        "appendTier(prioritySources)",
        "messages.sort(by: { $0.index < $1.index })",
        "removingExactCrossChannelTextDuplicates",
        "groups[Data(message.text.utf8), default: []]",
        "Set(group.map { $0.id.peerId }).count > 1",
        "messages = self.removingExactCrossChannelTextDuplicates(",
        "preserving: preserveCurrent ? Set(self.currentMessageIds) : []",
        "return self.observedMessageIds.union(self.previousVisibleMessageIds)",
        "!self.viewportMessageIds.contains(message.id)",
        # topUp derives the frontier once and reuses it for both gates and the request —
        # readerFrontier walks the whole feed, and asking for it three times per top-up was
        # pure waste. The invariant that matters is that the page is requested at the
        # reader's frontier, not the expression it was spelled with.
        # Reactions and poll votes are the reader's own action and must publish at once;
        # a bare stableVersion bump is a view counter and is batched, because every publish
        # costs a full-feed diff on the main thread.
        "let aorusIsUrgent = existingReactions != updatedReactions || pollDidChange",
        "if didChangeUrgently {",
        "self.queue.after(Impl.deferredContentPublishDelay)",
        # Trimming must never reach the rows around the viewport.
        "!aorusProtectedIds.contains(message.id)",
        "private static let trimSafetyMargin = 80",
        "let frontier = self.readerFrontier",
        "guard let requestedFrontier = frontier else {",
        "collectPage(frontier: requestedFrontier, span: span)",
        "appendableMessages.removeAll(where: { !($0.index < appendFrontier) })",
        "func settingsDidChange()",
        "self.updateRecommendationsIfNeeded(forceRefresh: true)",
        "let pollDidChange: Bool",
        "pollDidChange = !existingPoll.isEqual(to: updatedPoll)",
        "|| pollDidChange",
    ):
        if marker not in wall_text:
            err.append(f"Wall: recommendation/top-to-bottom pipeline is missing {marker}")
    for forbidden in (
        "transaction.scanTopMessages(",
        "private let expansionPreloadDisposable = DisposableSet()",
        "for peerId in Set(peerIds) {",
        "page.sort(by: { $0.index > $1.index })",
    ):
        if forbidden in wall_text:
            err.append(f"Wall: obsolete pagination/ranking path is still present {forbidden}")

    # An excluded channel must be gone from every stage, not merely filtered out of a page:
    # it may not be recommended, preloaded, or used as a seed for similar channels.
    for marker in (
        "func applyExclusions()",
        "seedPool = seedPool.filter { !self.isExcluded($0) }",
        "!self.discoveredRecommendationPeerIds.contains($0) && !self.isExcluded($0)",
        "let filtered = current.filter { !excluded.contains($0.id.peerId.toInt64()) && !removed.contains($0.id) }",
        "self.applyMessages(filtered, updateType: .Generic, preserveCurrent: false)",
        "self.applyExclusions()",
    ):
        if marker not in wall_text:
            err.append(f"Wall: channel exclusions are not enforced across sources — missing {marker}")
    if "self?.reload()" in wall_text:
        err.append("Wall: settings observer still rebuilds the feed and can teleport the viewport")
    if "transaction.scanTopMessages(" in wall_text or "badgeScanBudget" in wall_text:
        err.append("Wall: badge must use the rendered Wall snapshot, not a global Postbox scan")
    if "badgeTimer" in wall_text:
        err.append("Wall: redundant periodic badge timer is still present")
    for marker in (
        "private func publishCurrentBadge()",
        "self.currentMessageIds.count - self.markedInCurrentView.count",
    ):
        if marker not in wall_text:
            err.append(f"Wall: single-source badge publication is missing {marker}")
    # A rebuilt feed holds nothing the reader has read, and opens on posts other than those
    # just on screen; Refresh and a tab tap take the top-to-bottom list to its top (Telegram's
    # tab tap moved it a few screens down).
    for marker in (
        "let messages = self.beginRebuiltFeed(messages)",
        "holdBack: self.refreshHoldBack()",
        "self.placedIds = holdBack",
        "self.recordSeen(self.currentMessageIds)",
        "controller.tabBarItemContextActionType = .always",
        "controller.chatDisplayNode.historyNode.scrollToEndOfHistory()",
        "controller.scrollToTop = { [weak contents] in",
    ):
        if marker not in wall_text:
            err.append(f"Wall: Refresh can bring back posts the reader has read — missing {marker}")
    for forbidden in ("recordScrolledPast", "recordDisplayed"):
        if forbidden in wall_text:
            err.append(f"Wall: a post on screen is marked seen without being read — {forbidden}")
    # Telegram repeated a custom list's scroll request with every update until the location
    # changed; on the Wall that would pull the reader back to the top with each new page.
    history_list = tg / "submodules" / "TelegramUI" / "Sources" / "ChatHistoryListNode.swift"
    history_list_text = history_list.read_text(encoding="utf-8") if history_list.is_file() else ""
    for marker in ("// AorusGram: a scroll request applies once", "if let location, isFirstView {"):
        if marker not in history_list_text:
            err.append(f"Wall: a scroll to the top repeats with every update — missing {marker}")
    # Media opened in the Wall pages through the feed rather than opening as a lone message.
    wall_open_text = (tg / "submodules" / "TelegramUI" / "Sources" / "ChatController.swift").read_text(encoding="utf-8") if (tg / "submodules" / "TelegramUI" / "Sources" / "ChatController.swift").is_file() else ""
    for marker in ("aorusWallGallerySource = aorusWall.gallerySource(opening: message)", "gallerySource: aorusWallGallerySource,"):
        if marker not in wall_open_text:
            err.append(f"Wall: opened media cannot be swiped to the rest of the feed — missing {marker}")
    if "public func gallerySource(opening message: Message) -> GalleryControllerItemSource {" not in wall_text:
        err.append("Wall: the feed no longer hands the gallery its media")

    account_details = tg / "submodules" / "AorusGramUI" / "Sources" / "AccountDetailsController.swift"
    account_details_text = account_details.read_text(encoding="utf-8") if account_details.is_file() else ""
    for marker in (
        'value.split(separator: ".")',
        "private enum AorusPeerNoteStore",
        "private func aorusNoteEditorController(",
        "peerKey: Int64",
        "registrationDate: String?",
        "valuePromise.set(value.modify { _ in normalized })",
        "let secondsPerId = (last.1 - previous.1) / Double(idSpan)",
        "var persistedToFile = false",
        "AorusDetailsPageBackdropView",
        # Flat, from the band's own average. The stretched page IMAGE belongs to the
        # profile, where the photo it was read from is directly above it; here it read as
        # vertical bands cut off at both edges.
        "AorusGlassProfileTint.pageBackgroundColor(for: peerId) ?? .clear",
        ".aorusGlassTheme(dark: !AorusGlassPane.isLight(aorusPage))",
    ):
        if marker not in account_details_text:
            err.append(f"AccountDetails: official registration date / peer notes are missing {marker}")
    for forbidden in (
        "valuePromise.set(value.swap(",
        "Telegram не предоставил месяц регистрации",
        "Telegram did not provide a registration month",
    ):
        if forbidden in account_details_text:
            err.append(f"AccountDetails: stale note/date fallback remains {forbidden}")

    peer_info_items = tg / "submodules" / "TelegramUI" / "Components" / "PeerInfo" / "PeerInfoScreen" / "Sources" / "PeerInfoProfileItems.swift"
    peer_info_items_text = peer_info_items.read_text(encoding="utf-8") if peer_info_items.is_file() else ""
    if peer_info_items_text.count("// AorusGram: account details v2") != 3:
        err.append("AccountDetails: expected one current injection for user, channel and group")
    for marker in (
        "let aorusPeerKey =",
        "let aorusRegistrationDate: String? =",
        "peerStatusSettings?.registrationDate",
        "peerKey: aorusPeerKey",
        "registrationDate: aorusRegistrationDate",
    ):
        if marker not in peer_info_items_text:
            err.append(f"AccountDetails: PeerInfo integration is missing {marker}")

    wall_settings = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusWallSettingsController.swift"
    wall_settings_text = wall_settings.read_text(encoding="utf-8") if wall_settings.is_file() else ""
    if wall_settings_text.count("object: NSNumber(value: accountId)") < 4:
        err.append("Wall: settings notifications are not scoped to their account")

    # Run the same translation checks as the early repository preflight.
    err.extend(verify_language_tables(tg, here.parent))

    # A multi-line quote must reach the server as one BlockQuote entity. Upstream splits it
    # per line and its own merge pass cannot join the pieces, so the fix has to be present:
    # without it every quote of more than one line is sent as a stack of one-line quotes.
    entities_file = tg / "submodules" / "TextFormat" / "Sources" / "GenerateTextEntities.swift"
    if entities_file.is_file():
        entities_text = entities_file.read_text(encoding="utf-8")
        for marker in ("aorusQuotesJoin", "aorusQuoteText.character(at: lower) == 0x0a"):
            if marker not in entities_text:
                err.append(f"BlockQuote: multi-line quotes are still split — missing {marker}")
        # The upstream loop opens with `if case .BlockQuote` and breaks out after the first
        # one; the fix opens with `guard case .BlockQuote ... else { continue scan }`. The
        # neighbouring .Pre loop has the same shape and must not be matched, so pin the
        # blockquote line itself rather than the shared `break scan`.
        if "if case .BlockQuote = entities[i].type {" in entities_text:
            err.append("BlockQuote: the upstream merge pass still stops at the first quote")

    # The picker is a leaf module and carries its own copy of the strings it shows,
    # generated from AorusL10nTable. Re-check the two agree: a translation fixed in the main
    # phrase book but not regenerated here would leave the call screen showing the old wording,
    # and nothing else in the build would notice.
    mask_strings = Path(__file__).parent.parent / "patches" / "submodules" / "AorusMaskPicker" / "Sources" / "AorusMaskStrings.swift"
    main_table = Path(__file__).parent.parent / "patches" / "submodules" / "AorusGramUI" / "Sources" / "Core" / "AorusL10nTable.swift"
    if mask_strings.is_file() and main_table.is_file():
        picker_text = mask_strings.read_text(encoding="utf-8")
        table_text = main_table.read_text(encoding="utf-8")
        wanted = {
            "_button": "Mask", "skull": "Crystal Skull", "cyber": "Cyber Visor",
            "oni": "Oni Mask", "phantom": "Phantom", "chrome": "Liquid Chrome",
            "aurora": "Aurora", "neonCat": "Neon Cat", "blur": "Blur", "custom": "My Mask",
        }
        raw_codes = {"zhHans": "zh-hans", "zhHant": "zh-hant"}
        picker_tables = {
            m.group(1): dict(re.findall(r'^\s*"([\w_]+)"\s*:\s*"((?:[^"\\]|\\.)*)",\s*$', m.group(2), re.M))
            for m in re.finditer(r"private static let (\w+): \[String: String\] = \[(.*?)\n    \]", picker_text, re.S)
        }
        for name, body in re.findall(r"private static let (\w+): \[String: String\] = \[(.*?)\n    \]", table_text, re.S):
            source = dict(re.findall(r'^\s*"((?:[^"\\]|\\.)*)"\s*:\s*"((?:[^"\\]|\\.)*)",\s*$', body, re.M))
            mirrored = picker_tables.get(name)
            if mirrored is None:
                err.append(f"MaskPicker: AorusMaskStrings has no {name} table — regenerate it")
                continue
            for key, english in wanted.items():
                if source.get(english) != mirrored.get(key):
                    err.append(
                        f"MaskPicker: {name} {english!r} differs between AorusL10nTable and "
                        f"AorusMaskStrings — regenerate the picker's table"
                    )
        missing_codes = [c for c in raw_codes.values() if f'"{c}": ' not in picker_text]
        if missing_codes:
            err.append(f"MaskPicker: AorusMaskStrings is missing language codes {missing_codes}")

        # Russian and English never reach AorusL10nTable — they are written inline at the call
        # site — so the loop above cannot see them. Check them against that inline source, or a
        # reworded Russian mask name would drift here unnoticed.
        inline_source = Path(__file__).parent.parent / "patches" / "submodules" / "AorusGramUI" / "Sources" / "Core" / "AorusL10n.swift"
        if inline_source.is_file():
            inline_text = inline_source.read_text(encoding="utf-8")
            picker_ru = picker_tables.get("ru", {})
            picker_en = dict(re.findall(
                r'^\s*"([\w_]+)"\s*:\s*"((?:[^"\\]|\\.)*)",\s*$',
                re.search(r"static let english: \[String: String\] = \[(.*?)\n    \]", picker_text, re.S).group(1)
                if re.search(r"static let english: \[String: String\] = \[(.*?)\n    \]", picker_text, re.S) else "",
                re.M))
            for key, english in wanted.items():
                match = re.search(r't\("((?:[^"\\]|\\.)*)",\s*"%s"\)' % re.escape(english), inline_text)
                if match is None:
                    err.append(f"MaskPicker: no inline source for {english!r} — the generator cannot run")
                elif picker_ru.get(key) != match.group(1):
                    err.append(f"MaskPicker: Russian {english!r} differs from AorusL10n — regenerate the picker's table")
                if picker_en.get(key) != english:
                    err.append(f"MaskPicker: English {english!r} differs in AorusMaskStrings — regenerate the picker's table")

    # Mini apps are the one surface with its own network stack: WKWebView never sees the
    # proxy TelegramCore is pointed at. All four parts have to land or the mini app quietly
    # becomes the only traffic leaving on a direct route, which nothing else would catch.
    web_tunnel = tg / "submodules" / "WebUI" / "Sources" / "AorusWebTunnel.swift"
    web_tunnel_strings = tg / "submodules" / "WebUI" / "Sources" / "AorusWebTunnelStrings.swift"
    if not web_tunnel.is_file():
        err.append("WebAppTunnel: AorusWebTunnel.swift was not copied into WebUI")
    else:
        web_tunnel_text = web_tunnel.read_text(encoding="utf-8")
        for marker in (
            "AorusLocalSOCKS.port",
            "proxy.applyCredential(username: credentials.username, password: credentials.password)",
            '"b4f013e2-54e9-4e4d-b2e1-30edc1e5b7ca"',
            "aorusTunnelClosedPort: UInt16 = 38_190",
            "proxyConfigurations = [proxy]",
            "ProxyConfiguration(socksv5Proxy:",
            "pid.int32Value == ProcessInfo.processInfo.processIdentifier",
        ):
            if marker not in web_tunnel_text:
                err.append(f"WebAppTunnel: helper is missing {marker}")
        # A verdict that cannot be read has to keep the tunnel on, exactly like the
        # network and call layers. Flipping either default silently reopens direct routes.
        for marker in (
            'let required = requirement["required"] as? NSNumber else {\n        return true\n    }',
            "?? aorusTunnelClosedPort",
        ):
            if marker not in web_tunnel_text:
                err.append(f"WebAppTunnel: fail-closed default is missing {marker}")
    if not web_tunnel_strings.is_file():
        err.append("WebAppTunnel: AorusWebTunnelStrings.swift was not copied into WebUI")
    web_view_path = tg / "submodules" / "WebUI" / "Sources" / "WebAppWebView.swift"
    web_view_text = web_view_path.read_text(encoding="utf-8") if web_view_path.is_file() else ""
    if "aorusWebTunnelApply(to: configuration)" not in web_view_text:
        err.append("WebAppTunnel: the mini app web view is not pointed at the tunnel")
    web_controller_path = tg / "submodules" / "WebUI" / "Sources" / "WebAppController.swift"
    web_controller_text = web_controller_path.read_text(encoding="utf-8") if web_controller_path.is_file() else ""
    if "if !aorusWebTunnelAllowsMiniApps() {" not in web_controller_text:
        err.append("WebAppTunnel: the mini app load is not gated on an applicable tunnel")

    # Same drift rule as the picker: WebUI cannot import AorusGramUI, so it carries its own
    # generated copy of the one message it shows. Regenerate with gen_module_strings.py.
    web_strings_src = Path(__file__).parent.parent / "patches" / "submodules" / "WebUI" / "Sources" / "AorusWebTunnelStrings.swift"
    if web_strings_src.is_file() and main_table.is_file():
        web_text = web_strings_src.read_text(encoding="utf-8")
        english = "Mini apps need iOS 17 or later while the tunnel is on."
        web_tables = {
            m.group(1): dict(re.findall(r'^\s*"([\w_]+)"\s*:\s*"((?:[^"\\]|\\.)*)",\s*$', m.group(2), re.M))
            for m in re.finditer(r"private static let (\w+): \[String: String\] = \[(.*?)\n    \]", web_text, re.S)
        }
        for name, body in re.findall(r"private static let (\w+): \[String: String\] = \[(.*?)\n    \]", main_table.read_text(encoding="utf-8"), re.S):
            source = dict(re.findall(r'^\s*"((?:[^"\\]|\\.)*)"\s*:\s*"((?:[^"\\]|\\.)*)",\s*$', body, re.M))
            mirrored = web_tables.get(name)
            if mirrored is None:
                err.append(f"WebAppTunnel: AorusWebTunnelStrings has no {name} table — run gen_module_strings.py")
            elif source.get(english) != mirrored.get("unavailable"):
                err.append(
                    f"WebAppTunnel: {name} differs between AorusL10nTable and "
                    f"AorusWebTunnelStrings — run gen_module_strings.py"
                )
        inline_source = Path(__file__).parent.parent / "patches" / "submodules" / "AorusGramUI" / "Sources" / "Core" / "AorusL10n.swift"
        if inline_source.is_file():
            match = re.search(r't\("((?:[^"\\]|\\.)*)",\s*"%s"\)' % re.escape(english), inline_source.read_text(encoding="utf-8"))
            if match is None:
                err.append("WebAppTunnel: no inline source for the mini app message — the generator cannot run")
            elif web_tables.get("ru", {}).get("unavailable") != match.group(1):
                err.append("WebAppTunnel: Russian differs from AorusL10n — run gen_module_strings.py")

    # The connection title has to say what is actually happening. Stock Telegram cannot:
    # the tunnel never reaches ProxySettings, so it writes plain "Connecting" whether the
    # core is coming up, the servers are gone, or there is no signal.
    conn_helper = tg / "submodules" / "ChatListUI" / "Sources" / "AorusConnectionStatus.swift"
    conn_strings_tree = tg / "submodules" / "ChatListUI" / "Sources" / "AorusConnectionStrings.swift"
    if not conn_helper.is_file():
        err.append("ConnectionTitle: AorusConnectionStatus.swift was not copied into ChatListUI")
    else:
        conn_text = conn_helper.read_text(encoding="utf-8")
        for marker in (
            '"b4f013e2-54e9-4e4d-b2e1-30edc1e5b7ca"',
            '"aorusgram_proxy_unhealthy_since"',
            'let pid = requirement["pid"] as? NSNumber',
            "pid.int32Value == ProcessInfo.processInfo.processIdentifier",
            "aorusUnhealthyThreshold: Double = 8.0",
            'AorusConnectionStrings.localized("failed")',
            'AorusConnectionStrings.localized("connecting")',
        ):
            if marker not in conn_text:
                err.append(f"ConnectionTitle: helper is missing {marker}")
    if not conn_strings_tree.is_file():
        err.append("ConnectionTitle: AorusConnectionStrings.swift was not copied into ChatListUI")
    chat_list_path = tg / "submodules" / "ChatListUI" / "Sources" / "ChatListController.swift"
    chat_list_text = chat_list_path.read_text(encoding="utf-8") if chat_list_path.is_file() else ""
    # Two sites: the root chat list and the per-folder one. Missing either leaves one
    # screen saying "Connecting" while the other names the proxy.
    routed = chat_list_text.count("aorusConnectingTitle(fallback: presentationData.strings.State_Connecting)")
    if routed != 2:
        err.append(f"ConnectionTitle: expected 2 routed connecting titles, found {routed}")

    # Same drift rule as the other generated tables.
    conn_strings_src = Path(__file__).parent.parent / "patches" / "submodules" / "ChatListUI" / "Sources" / "AorusConnectionStrings.swift"
    if conn_strings_src.is_file() and main_table.is_file():
        conn_src_text = conn_strings_src.read_text(encoding="utf-8")
        conn_wanted = {"connecting": "Connecting to proxy\u2026", "failed": "Can't connect to proxy"}
        conn_tables = {
            m.group(1): dict(re.findall(r'^\s*"([\w_]+)"\s*:\s*"((?:[^"\\]|\\.)*)",\s*$', m.group(2), re.M))
            for m in re.finditer(r"private static let (\w+): \[String: String\] = \[(.*?)\n    \]", conn_src_text, re.S)
        }
        for name, body in re.findall(r"private static let (\w+): \[String: String\] = \[(.*?)\n    \]", main_table.read_text(encoding="utf-8"), re.S):
            source = dict(re.findall(r'^\s*"((?:[^"\\]|\\.)*)"\s*:\s*"((?:[^"\\]|\\.)*)",\s*$', body, re.M))
            mirrored = conn_tables.get(name)
            if mirrored is None:
                err.append(f"ConnectionTitle: AorusConnectionStrings has no {name} table — run gen_module_strings.py")
                continue
            for key, english in conn_wanted.items():
                if source.get(english) != mirrored.get(key):
                    err.append(
                        f"ConnectionTitle: {name} {english!r} differs between AorusL10nTable and "
                        f"AorusConnectionStrings — run gen_module_strings.py"
                    )
        inline_conn = Path(__file__).parent.parent / "patches" / "submodules" / "AorusGramUI" / "Sources" / "Core" / "AorusL10n.swift"
        if inline_conn.is_file():
            inline_conn_text = inline_conn.read_text(encoding="utf-8")
            for key, english in conn_wanted.items():
                match = re.search(r't\("((?:[^"\\]|\\.)*)",\s*"%s"\)' % re.escape(english), inline_conn_text)
                if match is None:
                    err.append(f"ConnectionTitle: no inline source for {english!r} — the generator cannot run")
                elif conn_tables.get("ru", {}).get(key) != match.group(1):
                    err.append(f"ConnectionTitle: Russian {english!r} differs from AorusL10n — run gen_module_strings.py")

    # Search by Telegram ID: the helper has to be in the tree and the search pane has to
    # actually call it, or a numeric query silently goes back to finding nothing.
    id_search = tg / "submodules" / "ChatListUI" / "Sources" / "AorusPeerIdSearch.swift"
    if not id_search.is_file():
        err.append("PeerIdSearch: AorusPeerIdSearch.swift was not copied into ChatListUI")
    else:
        id_search_text = id_search.read_text(encoding="utf-8")
        for marker in (
            "func aorusPeerIdCandidates(for query: String)",
            "func aorusMergeIdSearch(",
            "maximumTelegramPeerId: Int64 = 0x00ff_ffff_ffff_ffff",
            "Namespaces.Peer.CloudUser",
            "Namespaces.Peer.CloudChannel",
            "Namespaces.Peer.CloudGroup",
        ):
            if marker not in id_search_text:
                err.append(f"PeerIdSearch: helper is missing {marker}")
    search_pane = tg / "submodules" / "ChatListUI" / "Sources" / "ChatListSearchListPaneNode.swift"
    search_pane_text = search_pane.read_text(encoding="utf-8") if search_pane.is_file() else ""
    if "foundRemotePeers = aorusMergeIdSearch(engine: context.engine, query: query, into: foundRemotePeers)" not in search_pane_text:
        err.append("PeerIdSearch: the search pane does not merge id results")

    # Auto-formatting: the store, the send hook and the settings row all have to line up,
    # and the style vocabulary is duplicated across two modules that cannot import each
    # other — so pin the two lists against each other rather than trusting they match.
    auto_format = tg / "submodules" / "TextFormat" / "Sources" / "AorusAutoFormat.swift"
    if not auto_format.is_file():
        err.append("AutoFormat: AorusAutoFormat.swift was not copied into TextFormat")
    else:
        auto_format_text = auto_format.read_text(encoding="utf-8")
        for marker in (
            'styleKey = "aorusgram_auto_format_style"',
            'public static let styles = ["bold", "italic", "monospace", "strikethrough", "underline", "spoiler"]',
            "func aorusApplyBaseTextStyle(",
        ):
            if marker not in auto_format_text:
                err.append(f"AutoFormat: store is missing {marker}")
        if "entities.filter { $0.type != type }" not in auto_format_text:
            err.append("AutoFormat: outgoing base style can duplicate an existing entity of the same type")
    entities_path = tg / "submodules" / "TextFormat" / "Sources" / "GenerateTextEntities.swift"
    entities_source = entities_path.read_text(encoding="utf-8") if entities_path.is_file() else ""
    if "entities = aorusApplyBaseTextStyle(to: entities, length: text.length)" not in entities_source:
        err.append("AutoFormat: outgoing entities do not carry the base style")
    # The live half: without it the composer shows plain text under an active style, which
    # reads as the setting being broken even though the sent message is correct.
    live_style = tg / "submodules" / "TelegramUI" / "Components" / "Chat" / "ChatInputTextNode" / "Sources" / "AorusBaseStyle.swift"
    if not live_style.is_file():
        err.append("AutoFormat: AorusBaseStyle.swift was not copied into ChatInputTextNode")
    else:
        live_style_text = live_style.read_text(encoding="utf-8")
        for marker in (
            'private let aorusBaseStyleKey = "aorusgram_auto_format_style"',
            "func aorusApplyBaseStyle(to textView: UITextView)",
            "ChatTextInputAttributes.bold",
            "ChatTextInputAttributes.spoiler",
        ):
            if marker not in live_style_text:
                err.append(f"AutoFormat: live composer helper is missing {marker}")
        # Must mutate storage in place and stand down during IME composition — a full
        # attributedText reassignment on every keystroke cancels marked-text input.
        if "textView.markedTextRange != nil" not in live_style_text:
            err.append("AutoFormat: live styling does not guard against IME marked text")
        if "storage.addAttribute(key" not in live_style_text:
            err.append("AutoFormat: live styling no longer mutates storage in place")
        if "aorusManagedBaseStyle" not in live_style_text or "storage.removeAttribute(key" not in live_style_text:
            err.append("AutoFormat: live styling cannot clean up its managed style after disable/change")
    rich_node = tg / "submodules" / "TelegramUI" / "Components" / "Chat" / "ChatInputTextNode" / "Sources" / "ChatRichTextInputNode.swift"
    rich_node_text = rich_node.read_text(encoding="utf-8") if rich_node.is_file() else ""
    # Injected into the concrete refreshTextInputAttributes, right before fonts are re-derived.
    if "aorusApplyBaseStyle(to: self.textInputNodeImpl.textView)" not in rich_node_text:
        err.append("AutoFormat: the composer does not draw the base style while typing")
    if rich_node_text.count("aorusApplyBaseStyle(to: self.textInputNodeImpl.textView)") > 1:
        err.append("AutoFormat: base-style stamp injected more than once")

    # The style vocabulary lives with the auto-format screen; the row that opens it is on the
    # Messages section of the AorusGram screen.
    ui_sources = Path(__file__).parent.parent / "patches" / "submodules" / "AorusGramUI" / "Sources"
    misc = ui_sources / "AorusGramController.swift"
    if misc.is_file():
        misc_text = misc.read_text(encoding="utf-8")
        vocabulary = ui_sources / "AorusAutoFormatController.swift"
        vocabulary_text = vocabulary.read_text(encoding="utf-8") if vocabulary.is_file() else ""
        for marker, text in (
            ('let aorusAutoFormatKey = "aorusgram_auto_format_style"', vocabulary_text),
            ('let aorusAutoFormatStyles = ["bold", "italic", "monospace", "strikethrough", "underline", "spoiler"]', vocabulary_text),
            ('b.screen("autoFormat", icon("bold.italic.underline")', misc_text),
            ("aorusAutoFormatController(context: context, onChange:", misc_text),
        ):
            if marker not in text:
                err.append(f"AutoFormat: settings screen is missing {marker}")
        # The row opens a pushed screen, not an action sheet.
        if "ActionSheetController(presentationData: presentationData)\n            // \"Off\" is only offered" in misc_text:
            err.append("AutoFormat: settings row still opens the old action sheet")
    auto_format_screen = Path(__file__).parent.parent / "patches" / "submodules" / "AorusGramUI" / "Sources" / "AorusAutoFormatController.swift"
    if not auto_format_screen.is_file():
        err.append("AutoFormat: AorusAutoFormatController.swift is missing")
    elif "public func aorusAutoFormatController(context: AccountContext" not in auto_format_screen.read_text(encoding="utf-8"):
        err.append("AutoFormat: the picker screen entry point is missing")
        # AorusGramUI cannot import TextFormat, so the store's type must never be named
        # here — it compiles nowhere and the failure is a wall of inference errors that
        # point everywhere except the one line at fault.
        if "AorusAutoFormat." in misc_text:
            err.append("AutoFormat: settings screen references AorusAutoFormat, which it cannot import")

    # The mask strip has three moving parts that must all land: the leaf module has to be
    # in the tree, the call screen has to link it, and the button has to exist. Any one of
    # them silently missing means the button never appears and nobody notices until a user
    # reports it, so each is checked separately.
    mask_module = tg / "submodules" / "AorusMaskPicker" / "Sources" / "AorusMaskPickerView.swift"
    if not mask_module.is_file():
        err.append("MaskPicker: AorusMaskPicker module was not copied into the tree")
    call_build = tg / "submodules" / "TelegramUI" / "Components" / "Calls" / "CallScreen" / "BUILD"
    if call_build.is_file() and "//submodules/AorusMaskPicker:AorusMaskPicker" not in call_build.read_text(encoding="utf-8"):
        err.append("MaskPicker: CallScreen BUILD is missing the AorusMaskPicker dep")
    group_view = tg / "submodules" / "TelegramUI" / "Components" / "Calls" / "CallScreen" / "Sources" / "Components" / "ButtonGroupView.swift"
    if group_view.is_file():
        group_text = group_view.read_text(encoding="utf-8")
        for marker in ("case mask(isActive: Bool)", "AorusMaskPickerView.buttonIcon()", "aorusButtonRowTop"):
            if marker not in group_text:
                err.append(f"MaskPicker: ButtonGroupView is missing {marker}")
        # Five buttons overflow at the stock metrics; if these ever go back to `let`
        # the row is clipped rather than resized.
        if "var buttonSize: CGFloat = 56.0" not in group_text:
            err.append("MaskPicker: the call button row is no longer resizable for five buttons")
    call_screen = tg / "submodules" / "TelegramUI" / "Components" / "Calls" / "CallScreen" / "Sources" / "PrivateCallScreen.swift"
    if call_screen.is_file():
        call_text = call_screen.read_text(encoding="utf-8")
        for marker in ("aorusToggleMaskPicker", "AorusMaskCatalogue.isEnabled", "AorusMaskPickerView.panelHeight"):
            if marker not in call_text:
                err.append(f"MaskPicker: PrivateCallScreen is missing {marker}")

    # The Wall's media reclaim has three parts in three files, and a break in any one of them
    # is silent: the sweep simply stops freeing anything and storage grows again. Pin each.
    wall_store = Path(__file__).parent.parent / "patches" / "submodules" / "AorusGramUI" / "Sources" / "AorusWallSettingsController.swift"
    if wall_store.is_file() and "func noteDisplayedMessages" not in wall_store.read_text(encoding="utf-8"):
        err.append("WallCache: AorusWallSettingsStore no longer records the posts the Wall displayed")
    cache_manager = Path(__file__).parent.parent / "patches" / "submodules" / "AorusGramUI" / "Sources" / "Features" / "UI" / "AorusCacheManager.swift"
    if cache_manager.is_file():
        cache_manager_text = cache_manager.read_text(encoding="utf-8")
        for marker in ("registerWallMediaCleanup(accountId:", "wallMediaCleanups.values"):
            if marker not in cache_manager_text:
                err.append(f"WallCache: account-scoped auto-clean is missing {marker}")
    wall_source = Path(__file__).parent.parent / "patches" / "submodules" / "TelegramUI" / "Sources" / "AorusWall.swift"
    if wall_source.is_file():
        wall_text = wall_source.read_text(encoding="utf-8")
        for marker in (
            "aorusInstallWallCacheCleanup",
            "noteDisplayedMessages",
            "clearStorage(\n",
            "aorusVisibleInstances",
            "aorusUpdateVisibility(self, isVisible:",
        ):
            if marker not in wall_text:
                err.append(f"WallCache: AorusWall.swift is missing {marker}")
        if wall_text.count("guard !AorusWallChatContents.aorusIsAnyWallVisible else") < 2:
            err.append("WallCache: visibility must be checked both before and after the async Postbox lookup")

    # "none" is spelled out in three modules that cannot import one another: the processor
    # that skips compositing, the picker that offers the entry, and the settings screen that
    # restores a real mask when the feature is switched back on. If one is reworded the mask
    # silently never comes back, so pin them together.
    off_sources = [
        (Path(__file__).parent.parent / "AorusGram" / "Sources" / "Features" / "AorusVideoMaskProcessor.swift",
         'static let offPreset = "none"'),
        (Path(__file__).parent.parent / "patches" / "submodules" / "AorusMaskPicker" / "Sources" / "AorusMaskCatalogue.swift",
         'static let offKey = "none"'),
        (Path(__file__).parent.parent / "patches" / "submodules" / "AorusGramUI" / "Sources" / "AorusMasksController.swift",
         'videoMaskPreset == "none"'),
    ]
    for source, marker in off_sources:
        if source.is_file() and marker not in source.read_text(encoding="utf-8"):
            err.append(f"MaskPicker: {source.name} no longer agrees on the off-mask value ({marker})")

    # Round videos get the same strip, hosted by two components injected into the camera
    # screen. The button is easy to lose silently — it only appears when masks are on — so
    # each piece is pinned separately, as on the call side.
    rv_screen = tg / "submodules" / "TelegramUI" / "Components" / "VideoMessageCameraScreen" / "Sources" / "VideoMessageCameraScreen.swift"
    if rv_screen.is_file():
        rv_text = rv_screen.read_text(encoding="utf-8")
        for marker in (
            "final class AorusMaskButtonComponent: Component",
            "final class AorusMaskPickerComponent: Component",
            "var aorusMaskPickerVisible = false",
            "Child(AorusMaskPickerComponent.self)",
            "AorusMaskCatalogue.isEnabled",
        ):
            if marker not in rv_text:
                err.append(f"MaskPickerRV: VideoMessageCameraScreen is missing {marker}")
    rv_build = tg / "submodules" / "TelegramUI" / "Components" / "VideoMessageCameraScreen" / "BUILD"
    if rv_build.is_file() and "//submodules/AorusMaskPicker:AorusMaskPicker" not in rv_build.read_text(encoding="utf-8"):
        err.append("MaskPickerRV: VideoMessageCameraScreen BUILD is missing the AorusMaskPicker dep")

    # The same quote must also be ONE box in the composer. The input keeps a structural
    # ChatInputContent and derives its attributed string from it, and upstream gives every
    # quoted paragraph its own block — which leaves the newline between them unattributed and
    # draws a box per line while the user types, whatever the send path does afterwards.
    conversion_file = tg / "submodules" / "TextFormat" / "Sources" / "ChatInputContentConversion.swift"
    if conversion_file.is_file():
        conversion_text = conversion_file.read_text(encoding="utf-8")
        for marker in ("case quote(collapsed: Bool)", "paragraphBlocks(in: carve.range)"):
            if marker not in conversion_text:
                err.append(f"InputQuote: 13.0 contiguous quote conversion is missing {marker}")

    # AccountBackupManager must stay byte-identical across the core and UI modules, so it
    # carries its own table instead of reaching for either module's. Nothing else checks it,
    # and a message added without an entry would silently show English.
    backup_manager = tg / "submodules" / "AorusGramUI" / "Sources" / "Features" / "Accounts" / "AccountBackupManager.swift"
    if backup_manager.is_file():
        backup_text = backup_manager.read_text(encoding="utf-8")
        backup_keys = {
            match.group(2)
            for match in re.finditer(
                r'localized\(\s*"((?:[^"\\]|\\.)*)"\s*,\s*"((?:[^"\\]|\\.)*)"', backup_text, re.S
            )
        }
        backup_tables = re.findall(r'"(\w\w)": \[\n(.*?)\n        \],', backup_text, re.S)
        if len(backup_tables) < 6:
            err.append("Language: AccountBackupManager is missing translation tables")
        for lang, table_body in backup_tables:
            ordered = re.findall(r'^\s*"((?:[^"\\]|\\.)*)"\s*:', table_body, re.M)
            for repeated in sorted({k for k in ordered if ordered.count(k) > 1}):
                err.append(f"Language: AccountBackupManager {lang} lists {repeated!r} twice")
            present = set(ordered)
            for missing in sorted(backup_keys - present):
                err.append(f"Language: AccountBackupManager {lang} is missing {missing!r}")

    # AorusGram and AorusGramUI ship 21 byte-identical files, so a file that imports both
    # sees every shared public symbol twice. AppDelegate uses several of them and already
    # imports AorusGram; its strings go through aorusGramL instead.
    app_delegate = tg / "submodules" / "TelegramUI" / "Sources" / "AppDelegate.swift"
    if app_delegate.is_file():
        app_delegate_text = app_delegate.read_text(encoding="utf-8")
        if "import AorusGramUI" in app_delegate_text:
            err.append("Language: AppDelegate imports AorusGramUI — shared symbols become ambiguous")
        if "aorusL(" in "\n".join(l.split("//")[0] for l in app_delegate_text.split("\n")):
            err.append("Language: AppDelegate calls aorusL() — it must use aorusGramL()")

    # aorusL() lives in AorusGramUI. A file that calls it without the import, or in a package
    # without the Bazel dep, is a link error 40 minutes into the build — catch it here.
    for swift_file in sorted((tg / "submodules").rglob("*.swift")):
        body = swift_file.read_text(encoding="utf-8", errors="replace")
        # Comments mention the helper by name; only real call sites need the dep.
        code = "\n".join(line.split("//")[0] for line in body.split("\n"))
        if "aorusL(" not in code and "AorusLang." not in code:
            continue
        parts = swift_file.parts
        if "AorusGramUI" in parts:
            continue
        if "import AorusGramUI" not in body:
            err.append(f"Language: {swift_file.name} calls aorusL() without importing AorusGramUI")
        package = swift_file.parent
        while package != tg and not (package / "BUILD").is_file():
            package = package.parent
        build_file = package / "BUILD"
        if not build_file.is_file():
            err.append(f"Language: {swift_file.name} calls aorusL() but its package has no BUILD")
        elif "//submodules/AorusGramUI" not in build_file.read_text(encoding="utf-8"):
            err.append(
                f"Language: {swift_file.name} calls aorusL() but "
                f"{package.relative_to(tg)} has no AorusGramUI dep"
            )

    # Everything AorusGram shows follows the language selected inside Telegram. The device
    # language may only ever be a fallback for a fresh install that has no account yet, so a
    # bare Locale lookup with no Telegram key ahead of it is a regression.
    lang_bridge = tg / "submodules" / "TelegramUI" / "Sources" / "AppDelegate.swift"
    lang_bridge_text = lang_bridge.read_text(encoding="utf-8") if lang_bridge.is_file() else ""
    if 'forKey: "aorusgram_lang_code"' not in lang_bridge_text:
        err.append("Language: the full Telegram language code is no longer published")

    sub_l10n = tg / "submodules" / "AorusGram" / "Sources" / "Features" / "Subscription" / "SubscriptionL10n.swift"
    sub_l10n_text = sub_l10n.read_text(encoding="utf-8") if sub_l10n.is_file() else ""
    for marker in ('static var telegramLanguageCode: String?', "telegramLanguageCode\n"):
        if marker.strip() not in sub_l10n_text:
            err.append("Language: subscription screens no longer follow the Telegram language")
            break

    aorus_l10n = tg / "submodules" / "AorusGramUI" / "Sources" / "Core" / "AorusL10n.swift"
    aorus_l10n_text = aorus_l10n.read_text(encoding="utf-8") if aorus_l10n.is_file() else ""
    for marker in ('public static var telegramCode: String?', "if let code = telegramCode {"):
        if marker not in aorus_l10n_text:
            err.append(f"Language: AorusL10n does not prefer the Telegram language — missing {marker}")

    # Action confirmation: the prompt must sit at the single choke point for each action, and
    # the original bodies must survive under their aorusPerform... names.
    action_confirm = tg / "submodules" / "AorusGramUI" / "Sources" / "Security" / "AorusActionConfirmation.swift"
    action_confirm_text = action_confirm.read_text(encoding="utf-8") if action_confirm.is_file() else ""
    for marker in (
        "public enum AorusActionConfirmation",
        "aorusgram_action_confirmation",
        "public func aorusConfirmCall(",
        "public func aorusConfirmGroupCall(",
        "public func aorusConfirmRecordedMessage(",
    ):
        if marker not in action_confirm_text:
            err.append(f"ActionConfirm: confirmation module is missing {marker}")
    if "as? Bool) ?? true" not in action_confirm_text:
        err.append("ActionConfirm: the feature must default to on")

    branding_script = Path(__file__).with_name("aorus_branding.py")
    branding_text = branding_script.read_text(encoding="utf-8") if branding_script.is_file() else ""
    for marker in (
        "AorusLocalMessageEditing.canEdit(aorusEditMsg",
        "!isEmbeddedMode, !isReplyThreadHead, !isPinnedMessages, !isMigrated",
        "AorusLocalMessageEditing.canEdit(currentMessage",
    ):
        if marker not in branding_text:
            err.append(f"EditLocally: shared content eligibility is missing {marker}")
    eligibility = tg / "submodules/TelegramCore/Sources/AorusLocalMessageEditing.swift"
    if not eligibility.is_file() or "else if !(media is TelegramMediaWebpage)" not in eligibility.read_text():
        err.append("EditLocally: native media whitelist is missing")


    audio_session = tg / "submodules" / "TelegramAudio" / "Sources" / "ManagedAudioSession.swift"
    audio_session_text = audio_session.read_text(encoding="utf-8") if audio_session.is_file() else ""
    for marker in (
        "// AorusGram: built-in device microphone preference",
        "aorusApplyDeviceMicrophone(for type: ManagedAudioSessionType)",
        'AorusProtectedAccess.boolPreference("aorusgram_device_microphone")',
        "self.aorusApplyDeviceMicrophone(for: type)",
        "DeviceMicrophone: restored Telegram input routing",
    ):
        if marker not in audio_session_text:
            err.append(f"DeviceMicrophone: central audio route patch is missing {marker}")

    aorus_controller = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusGramController.swift"
    aorus_controller_text = aorus_controller.read_text(encoding="utf-8") if aorus_controller.is_file() else ""
    for marker in (
        'b.toggle("hideTabTitles", icon("textformat.abc"), l10n.hideTabTitles',
        "\\.hideTabTitles, state, inverted: true)",
        "args.set(keyPath, inverted ? !value : value)",
        'b.block(aorusL("ГОЛОСОВЫЕ И КРУЖКИ", "VOICE & VIDEO MESSAGES"))',
        'b.toggle("deviceMicrophone", icon("mic.fill"), l10n.deviceMicrophone',
    ):
        if marker not in aorus_controller_text:
            err.append(f"AorusSettings: tab-name/device-microphone UI is missing {marker}")

    # Every page of the AorusGram settings holds a copy of all the switches. A switch writes only
    # itself, and a page shows what is stored when another page, a plugin or Siri changes it:
    # writing the whole copy put the Wall back on after it had been turned off elsewhere.
    for marker in (
        "aorusPersisters[keyPath]?(value)",
        "\\.wallEnabled: { mgr.wallEnabled = $0 }",
        "updateState { _ in aorusStoredState(accountId: accountId) }",
        "forName: .aorusSettingsChanged,",
    ):
        if marker not in aorus_controller_text:
            err.append(f"AorusSettings: a page writes switches it did not touch — missing {marker}")
    for stale in ("mgr.wallEnabled = s.wallEnabled", "mgr.ghostMode = s.ghostMode"):
        if stale in aorus_controller_text:
            err.append(f"AorusSettings: a page writes its whole copy of the switches again — {stale}")

    # Hot paths stay cheap: each of these used to repeat work on every draw or every parse.
    for relative_path, markers in (
        ("submodules/AorusGramUI/Sources/Features/AI/AorusAIControllers.swift", (
            "private static func cachedRegex(_ pattern: String, options: NSRegularExpression.Options = []) -> NSRegularExpression? {",
            "private static let mediumDateFormatter: DateFormatter = {",
        )),
        ("submodules/TelegramCore/Sources/AorusFakeGiftsStore.swift", (
            "let (gifts, migratedData) = decoded(data)",
            "return AorusStoredGift.decodedGift(self.giftData)",
            "let knownMissing = keychainMisses.contains(account)",
        )),
        ("submodules/TelegramCore/Sources/Utils/AorusGramPremium.swift", (
            "guard keychainMayHave(account) else {",
            "public static func reloadFromStorage() {",
        )),
        ("submodules/AorusGramUI/Sources/AntiSpoofManager.swift", (
            'public static let lastSeenKey = "aorusgram_peer_activity_v2"',
            "private static func dropLegacyLastSeenKeys() {",
        )),
        ("submodules/AorusGramUI/Sources/AorusWallSettingsController.swift", (
            "public static func reloadFromStorage() {",
        )),
        # Reading the stored switches back assigns every one of them, and each assignment
        # saved the whole table and told every screen and plugin: fifty times per read.
        ("submodules/AorusGramUI/Sources/AorusGramManager.swift", (
            "private var isLoading = false",
            "guard !isLoading else { return }",
        )),
        ("submodules/AorusGramUI/Sources/AntiSpoofManager.swift", (
            "guard !isLoading else { return }",
        )),
        # Both copies of the anti-spam follow each other's saves, guard their state, and hand
        # their notifications to the main queue instead of waiting on it from the database.
        ("submodules/AorusGram/Sources/Features/AntiSpam/AntiSpamManager.swift", (
            "private let stateLock = NSRecursiveLock()",
            "guard let self, (note.object as AnyObject?) !== self else { return }",
            "AntiSpamManager.postOnMain(Notification(name: .aorusSpamDetected, object: nil, userInfo: userInfo))",
            "AorusStopWords.firstMatch(in: text ?? \"\", words: keywords)",
        )),
        ("submodules/AorusGramUI/Sources/Features/AntiSpam/AntiSpamManager.swift", (
            "private let stateLock = NSRecursiveLock()",
        )),
        # Siri is asked only when its own switch turns, not on every setting anyone changes.
        ("submodules/AorusGramUI/Sources/Core/AorusGramBootstrap.swift", (
            "guard enabled != self.siriShortcutsDonated else { return }",
        )),
        ("submodules/AorusGram/Sources/Core/AorusGramBootstrap.swift", (
            "guard enabled != self.siriShortcutsDonated else { return }",
        )),
        ("submodules/AorusBadge/Sources/AorusBadge.swift", (
            "private static func cachedImage(_ key: String, _ make: () -> UIImage?) -> UIImage? {",
        )),
        ("submodules/AorusGramUI/Sources/Features/Plugins/AorusPluginTabs.swift", (
            "if imageCache.count >= 64 {",
        )),
    ):
        hot = tg / relative_path
        hot_text = hot.read_text(encoding="utf-8") if hot.is_file() else ""
        for marker in markers:
            if marker not in hot_text:
                err.append(f"Performance: {relative_path} is missing {marker}")
    # The music capsule of a profile without a photo sits on the page, whose ink the rest of
    # the header already takes: the track in the accent colour stood out of it.
    header_node = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    header_node_text = header_node.read_text(encoding="utf-8") if header_node.is_file() else ""
    if "(isOverlay || aorusOverlayPalette) ? aorusOverlayInk : presentationData.theme.list.itemAccentColor" not in header_node_text:
        err.append("InterfaceV2: the profile music capsule paints the track in the accent colour")
    # Liquid glass: the content of every Interface 2.0 glass control is inside its glass, which is
    # interactive, so a press stretches it as Telegram's own glass buttons stretch.
    for marker in (
        "let aorusMusicRowFrame = CGRect(origin: CGPoint(x: 12.0, y: 3.0), size: musicFrame.size)",
        "self.aorusMusicCapsule.isUserInteractionEnabled = true",
        "aorusCapsule.contentView.addSubview(balanceView)",
        # The wallet balance is a centred row on glass in the page's ink, not a white pill at the right.
        "let aorusGlassBalance = aorusCentredHeader && !AorusOldInterface.isEnabled",
    ):
        if marker not in header_node_text:
            err.append(f"InterfaceV2: the profile header is missing {marker}")
    button_node = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderButtonNode.swift"
    button_node_text = button_node.read_text(encoding="utf-8") if button_node.is_file() else ""
    for marker in (
        "glassBackground.contentView.addSubview(self.containerNode.view)",
        "glassBackground.isUserInteractionEnabled = true",
    ):
        if marker not in button_node_text:
            err.append(f"InterfaceV2: the profile action buttons are missing {marker}")
    # The stop words hide a message where it is drawn, in every chat: the history, the chat
    # list and in-app notifications. They used to work only in a stranger's DM, inside the
    # prefilter, which dropped the message from storage for good.
    for relative_path, marker in (
        ("submodules/TelegramUI/Sources/ChatHistoryEntriesForView.swift", "if let aorusStopWords, aorusStopWords.hides(message) {"),
        ("submodules/ChatListUI/Sources/Node/ChatListItem.swift", "messageText = aorusStopWordHiddenText(item.presentationData.strings.baseLanguageCode)"),
        ("submodules/ChatListUI/Sources/Node/ChatListItem.swift", "if let aorusStopWords = AorusStopWordScreen.current(), aorusStopWords.hides(message) {"),
        ("submodules/TelegramUI/Sources/ApplicationContext.swift", "if let aorusStopWords = AorusStopWordScreen.current(), messages.allSatisfy({ aorusStopWords.hides($0) }) {"),
    ):
        stop_path = tg / relative_path
        stop_text = stop_path.read_text(encoding="utf-8") if stop_path.is_file() else ""
        if marker not in stop_text:
            err.append(f"StopWords: {relative_path} is missing {marker}")
    state_utils_text = _update_replay_text(tg)
    if "aorusUserKeywords" in state_utils_text:
        err.append("StopWords: the TelegramCore prefilter still drops stop-word messages from storage")
    title_view = tg / "submodules/TelegramUI/Components/ChatTitleView/Sources/ChatTitleView.swift"
    title_text = title_view.read_text(encoding="utf-8") if title_view.is_file() else ""
    if "aorusgram_peer_last_seen_" in title_text:
        err.append("Performance: the chat header still reads a defaults key per person")
    for relative_path in (
        "submodules/AorusGramUI/Sources/Features/Plugins/AorusPluginMarketControllers.swift",
        "submodules/AorusGramUI/Sources/Features/Plugins/AorusPluginControllers.swift",
    ):
        plugin_text = (tg / relative_path).read_text(encoding="utf-8") if (tg / relative_path).is_file() else ""
        if "showsMenuAsPrimaryAction" in plugin_text:
            err.append(f"Plugins: {relative_path} opens a UIKit menu that lifts its button away")
    market_text = (tg / "submodules/AorusGramUI/Sources/Features/Plugins/AorusPluginMarketControllers.swift").read_text(encoding="utf-8") \
        if (tg / "submodules/AorusGramUI/Sources/Features/Plugins/AorusPluginMarketControllers.swift").is_file() else ""
    for marker in ("onSortMenu?(filterControl, options)", "scrollView.showsVerticalScrollIndicator = false"):
        if marker not in market_text:
            err.append(f"Plugins: the Market is missing {marker}")

    # Save and Load sit in a block of their own on the Accounts & Data section, and a load is
    # put in force at once: the stores read their data again and the screens are told.
    for marker in (
        'b.block(aorusL("НАСТРОЙКИ AORUSGRAM", "AORUSGRAM SETTINGS"))',
        'b.action("saveSettings", icon("square.and.arrow.down.fill"), aorusL("Сохранить настройки", "Save Settings")',
        'b.action("loadSettings", icon("square.and.arrow.up.fill"), aorusL("Загрузить настройки", "Load Settings")',
        "AorusSettingsTransfer.present(.save, context: context, from: weakController)",
        "AorusSettingsTransfer.present(.load, context: context, from: weakController)",
    ):
        if marker not in aorus_controller_text:
            err.append(f"SettingsTransfer: the AorusGram screen is missing {marker}")
    transfer = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusSettingsTransferController.swift"
    transfer_text = transfer.read_text(encoding="utf-8") if transfer.is_file() else ""
    for marker in (
        "modalPresentationStyle = .overFullScreen",
        "AorusLiveTheme.follow(",
        "AorusSettingsArchive.prepareCapture()",
        "try AorusSettingsVault.save(name: name, password: password)",
        "try? AorusSettingsVault.saves()",
        "AorusSettingsVault.delete(summary)",
        "AorusSettingsArchive.prepare(from: summary.url, password: password)",
        "AorusSettingsArchive.apply(prepared)",
        "AorusFakeGramStore.reloadFromStorage()",
        "AorusFakeUsernamesStore.reloadFromStorage()",
        "AorusLocalStarRating.reloadFromStorage()",
        "AorusPluginRuntimeManager.shared.reloadAutostart()",
        "LaunchState.interfaceDiffersFromRun",
    ):
        if marker not in transfer_text:
            err.append(f"SettingsTransfer: the save and load card is missing {marker}")
    # The client keeps the saves itself: nobody is asked for a folder. A save is brought in from
    # another device as a copy of the file, with the picker offering save files alone, and one is
    # sent out through the share sheet.
    for stale in ("startAccessingSecurityScopedResource", "bookmarkData(", "UTType.folder", "[.folder"):
        if stale in transfer_text:
            err.append(f"SettingsTransfer: the card still asks for a folder — {stale}")
    for marker in (
        "UIActivityViewController(activityItems: [summary.url], applicationActivities: nil)",
        "forOpeningContentTypes: [AorusSettingsTransferSheet.saveType], asCopy: true",
        "try AorusSettingsVault.importSave(from: url)",
        "UTType(AorusSettingsArchive.typeIdentifier)",
    ):
        if marker not in transfer_text:
            err.append(f"SettingsTransfer: moving saves between devices is missing {marker}")
    telegram_build_text = (tg / "Telegram" / "BUILD").read_text(encoding="utf-8") if (tg / "Telegram" / "BUILD").is_file() else ""
    if "org.aorusgram.settings" not in telegram_build_text or "UTExportedTypeDeclarations" not in telegram_build_text:
        err.append("SettingsTransfer: the app no longer declares the settings file type")
    settings_vault = here.parent / "AorusGram" / "Sources" / "Features" / "Settings" / "AorusSettingsVault.swift"
    settings_vault_text = settings_vault.read_text(encoding="utf-8") if settings_vault.is_file() else ""
    for marker in (
        'public static let folderName = "AorusGram Settings"',
        "fm.urls(for: .documentDirectory, in: .userDomainMask)",
        'private static let service = "aorusgram.settings.saves"',
        "adoptLegacyFolder(into: directory)",
        "restoreMissing(into: directory)",
        "guard data.count == header.size, digest(data) == header.digest else { return nil }",
        "for (fileName, header) in headers() where isSaveFileName(fileName) {",
        "public static func importSave(from source: URL) throws -> AorusSettingsArchive.Summary {",
        "let info = try AorusSettingsArchive.summary(of: source)",
    ):
        if marker not in settings_vault_text:
            err.append(f"SettingsTransfer: the saves' store is missing {marker}")
    settings_archive = here.parent / "AorusGram" / "Sources" / "Features" / "Settings" / "AorusSettingsArchive.swift"
    settings_archive_text = settings_archive.read_text(encoding="utf-8") if settings_archive.is_file() else ""
    for marker in (
        "try AorusBackupArchive.write(to: temporary, key: key, limits: limits, prefix: prefix)",
        "try AorusBackupArchive.read(url: readable, key: key, limits: limits, prefix: prefix ?? Data())",
        'guard entry.path == Path.meta, let decoded',
        "guard decoded.format <= Meta.currentFormat else { throw Failure.newerFormat }",
        '"aorusgram_lic", "aorusgram_license"',
        '"aorusgram_settings_folder"',
        "guard !relative.contains(where: { $0.isEmpty || $0 == \".\" || $0 == \"..\" }) else { return nil }",
        "NotificationCenter.default.post(name: AorusSettingsLifecycle.didImport, object: nil)",
    ):
        if marker not in settings_archive_text:
            err.append(f"SettingsTransfer: the settings archive is missing {marker}")
    # A store that keeps its data in memory reads it again after a load.
    for relative_path, marker in (
        ("Features/DeletedMessages/DeletedMessagesCache.swift", "AorusSettingsLifecycle.willImport"),
        ("Features/UI/PinboardManager.swift", "AorusSettingsLifecycle.willImport"),
        ("Features/GhostMode/GhostModeManager.swift", "AorusSettingsLifecycle.didImport"),
        ("Features/AntiSpam/AntiSpamManager.swift", "AorusSettingsLifecycle.didImport"),
        ("Features/Messaging/AutoReplyManager.swift", "AorusSettingsLifecycle.didImport"),
        ("Features/UI/StreakManager.swift", "AorusSettingsLifecycle.didImport"),
        ("AntiSpoofManager.swift", "AorusSettingsLifecycle.didImport"),
    ):
        for root in (here.parent / "AorusGram" / "Sources", tg / "submodules" / "AorusGramUI" / "Sources"):
            store = root / relative_path
            store_text = store.read_text(encoding="utf-8") if store.is_file() else ""
            if marker not in store_text:
                err.append(f"SettingsTransfer: {store} does not read its data again after a load ({marker})")
    for relative_path in ("AorusGramManager.swift", "Features/Privacy/AorusChatLock.swift", "AccountDetailsController.swift"):
        store = tg / "submodules" / "AorusGramUI" / "Sources" / relative_path
        store_text = store.read_text(encoding="utf-8") if store.is_file() else ""
        if "AorusSettingsLifecycle.didImport" not in store_text:
            err.append(f"SettingsTransfer: {relative_path} does not read its data again after a load")

    for relative_path in (
        "submodules/AorusGramUI/Sources/UI/Messaging/AorusVoiceToText.swift",
        "submodules/AorusGramUI/Sources/UI/Settings/VoiceTranscriberView.swift",
    ):
        recorder = tg / relative_path
        recorder_text = recorder.read_text(encoding="utf-8") if recorder.is_file() else ""
        for marker in (
            'UserDefaults.standard.bool(forKey: "aorusgram_device_microphone")',
            ".portType == .builtInMic",
            "session.setPreferredInput(builtInMicrophone)",
            "session.setPreferredInput(nil)",
        ):
            if marker not in recorder_text:
                err.append(f"DeviceMicrophone: custom recorder {relative_path} is missing {marker}")

    action_context = tg / "submodules" / "TelegramUI" / "Sources" / "AccountContext.swift"
    action_context_text = action_context.read_text(encoding="utf-8") if action_context.is_file() else ""
    for marker in (
        "private func aorusPerformRequestCall(",
        "private func aorusPerformJoinGroupCall(",
        "private func aorusPerformJoinConferenceCall(",
    ):
        if marker not in action_context_text:
            err.append(f"ActionConfirm: call entry point is not gated — missing {marker}")

    action_recording = (
        tg / "submodules" / "TelegramUI" / "Sources" / "Chat" / "ChatControllerMediaRecording.swift"
    )
    action_recording_text = (
        action_recording.read_text(encoding="utf-8") if action_recording.is_file() else ""
    )
    for marker in (
        "func aorusPerformDismissMediaRecorder(",
        "func aorusPerformSendMediaRecording(",
        "func aorusSendRecordedMessageWhenReady(",
    ):
        if marker not in action_recording_text:
            err.append(f"ActionConfirm: recorded-message send is not gated — missing {marker}")

    misc = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusGramController.swift"
    misc_text = misc.read_text(encoding="utf-8") if misc.is_file() else ""
    for marker in ('b.toggle("actionConfirmation"', "AorusActionConfirmation.isEnabled = value"):
        if marker not in misc_text:
            err.append(f"ActionConfirm: the Security toggle is missing {marker}")

    wall_settings = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusWallSettingsController.swift"
    wall_settings_text = wall_settings.read_text(encoding="utf-8") if wall_settings.is_file() else ""
    for marker in (
        "private static var seenCache:",
        "private static var excludedCache:",
        "func seenMessageIds(accountId: Int64) -> Set<MessageId>",
        "appendSeenJournalLocked(newValues, accountId: accountId)",
        "writeSeenSnapshotLocked(entry, accountId: accountId)",
    ):
        if marker not in wall_settings_text:
            err.append(f"Wall: settings store caching is missing {marker}")
    if "return Set(UserDefaults.standard.stringArray(" in wall_settings_text:
        err.append("Wall: seen lookups are reading UserDefaults on every call again")

    postbox = tg / "submodules" / "Postbox" / "Sources" / "Postbox.swift"
    postbox_text = postbox.read_text(encoding="utf-8") if postbox.is_file() else ""
    for marker in (
        "public func aorusWallMessages(",
        "from: before",
        "to: MessageIndex.lowerBound(peerId: peerId, namespace: namespace)",
    ):
        if marker not in postbox_text:
            err.append(f"Wall: cursor-based Postbox pagination is missing {marker}")
    if postbox_text.count("public func aorusWallMessages(") != 1:
        err.append("Wall: cursor-based Postbox pagination must be injected exactly once")

    wall_title = tg / "submodules" / "TelegramUI" / "Sources" / "ChatControllerContentData.swift"
    wall_title_text = wall_title.read_text(encoding="utf-8") if wall_title.is_file() else ""
    if "customChatContents as? AorusWallChatContents" not in wall_title_text or "content: .text(aorusWall.title)" not in wall_title_text:
        err.append("Wall: native centered chat title is not connected to AorusWallChatContents")

    wall_account_context = tg / "submodules" / "AccountContext" / "Sources" / "ChatController.swift"
    wall_account_context_text = wall_account_context.read_text(encoding="utf-8") if wall_account_context.is_file() else ""
    for marker in ("var aorusIsWall: Bool { get }", "public extension ChatCustomContentsProtocol"):
        if marker not in wall_account_context_text:
            err.append(f"Wall: shared custom-content marker is missing {marker}")

    wall_contents = tg / "submodules" / "TelegramUI" / "Sources" / "AorusWall.swift"
    wall_contents_text = wall_contents.read_text(encoding="utf-8") if wall_contents.is_file() else ""
    if "public let aorusIsWall = true" not in wall_contents_text:
        err.append("Wall: AorusWallChatContents does not expose the shared Wall marker")
    for marker in (
        "existingReactions != updatedReactions",
        "aorusgram.wallExcludePeerRequested",
        "AorusWallSettingsStore.addExcludedPeer(peerId, accountId: accountId)",
    ):
        if marker not in wall_contents_text:
            err.append(f"Wall: live reaction/exclusion pipeline is missing {marker}")

    wall_node = tg / "submodules" / "TelegramUI" / "Sources" / "ChatControllerNode.swift"
    wall_node_text = wall_node.read_text(encoding="utf-8") if wall_node.is_file() else ""
    if "AorusGram: Wall top-to-bottom history" not in wall_node_text:
        err.append("Wall: history is not configured for top-to-bottom reading")
    if "AorusGram: Wall has no bottom-navigation button" not in wall_node_text:
        err.append("Wall: native scroll-to-bottom controls are still visible")

    wall_controller = tg / "submodules" / "TelegramUI" / "Sources" / "ChatController.swift"
    wall_controller_text = wall_controller.read_text(encoding="utf-8") if wall_controller.is_file() else ""
    for marker in ("aorusWallAllowsQuickReaction", "aorusWallAllowsMenuReaction"):
        if marker not in wall_controller_text:
            err.append(f"Wall: recommended-channel reaction route is missing {marker}")
    for marker in (
        "var liveResult = Set<MessageId>()",
        "var readableResult = Set<MessageId>()",
        "return (live: liveResult, readable: readableResult)",
    ):
        if marker not in wall_controller_text:
            err.append(f"Wall: live reactions are still coupled to read tracking — missing {marker}")

    wall_bubble = tg / "submodules" / "TelegramUI" / "Components" / "Chat" / "ChatMessageBubbleItemNode" / "Sources" / "ChatMessageBubbleItemNode.swift"
    wall_bubble_text = wall_bubble.read_text(encoding="utf-8") if wall_bubble.is_file() else ""
    if "contents is AorusWallChatContents" in wall_bubble_text:
        err.append("Wall: bubble component illegally depends on TelegramUI's concrete AorusWallChatContents type")
    if "contents.aorusIsWall" not in wall_bubble_text:
        err.append("Wall: bubble component does not use the shared Wall marker")
    # A round video in the Wall carries the buttons of every post: no comment counts, a column
    # clear of the circle, and transcription of its sound.
    for marker in (
        "// AorusGram: a round video in the Wall is transcribed",
        "|| aorusIsWallRoundVideo) && aorusHasVoiceMedia))",
        "shareButtonOffset = CGPoint(x: contentOrigin.x + 1.0 + aorusCircleWidth + 8.0, y: offset.y)",
        "f.isVoice || (aorusInWall && f.isInstantVideo)",
    ):
        if marker not in wall_bubble_text:
            err.append(f"Wall: a round video post shows Telegram's comment buttons — missing {marker}")
    if "        var disablesComments = !hasInstantVideo\n        if case let .customChatContents(contents) = item.associatedData.subject, contents.aorusIsWall {\n            disablesComments = true\n" not in wall_bubble_text:
        err.append("Wall: a round video post shows reply counts under its buttons")
    for marker in (
        "aorusWallExcludeSwipe",
        ".aorusWallExclude",
        "aorusgram.wallExcludePeerRequested",
        '"peerTitle": item.message.peers[item.message.id.peerId].map { EnginePeer($0).compactDisplayTitle }',
    ):
        if marker not in wall_bubble_text:
            err.append(f"Wall: swipe-to-exclude route is missing {marker}")

    for marker in (
        "import UndoUI",
        "private weak var navigationController: ViewController?",
        "Канал «%@» добавлен в исключения",
        # The channel title is substituted after translation — interpolating it first made
        # the string differ on every toast, so it could never match a key in the table.
        "Channel “%@” added to exclusions",
        "content: .succeed(text: text, timeout: nil, customUndoText: nil)",
        # The toast is presented in .window(.root), whose insets are the safe area only — the
        # tab bar belongs to the tab controller, not the window. elevatedLayout must therefore
        # be true so the 49pt tab-bar height is added exactly once; with false the toast sits
        # underneath the tab bar, and with .current as the container it would be counted twice.
        "elevatedLayout: true",
        "in: .window(.root)",
    ):
        if marker not in wall_contents_text:
            err.append(f"Wall: exclusion toast is missing {marker}")

    wall_swipe_node = (
        tg
        / "submodules"
        / "TelegramUI"
        / "Components"
        / "Chat"
        / "ChatMessageSwipeToReplyNode"
        / "Sources"
        / "ChatMessageSwipeToReplyNode.swift"
    )
    wall_swipe_text = wall_swipe_node.read_text(encoding="utf-8") if wall_swipe_node.is_file() else ""
    for marker in (
        "case aorusWallExclude",
        "context.setStrokeColor(UIColor.systemRed.cgColor)",
        "context.strokeEllipse(in:",
        "context.addLine(to:",
        "self.backgroundNode = NavigationBackgroundNode(color: fillColor, enableBlur: enableBlur)",
        "if backgroundNode?.hasExtraBubbleBackground() == true",
    ):
        if marker not in wall_swipe_text:
            err.append(f"Wall: crossed-circle exclusion swipe icon is missing {marker}")
    for forbidden in (
        "let aorusWallExcludeStyle: Bool",
        "color: aorusWallExcludeStyle ? .systemRed : fillColor",
        'UIImage(systemName: "nosign"',
        ".withTintColor(.white, renderingMode: .alwaysOriginal)",
        "if !aorusWallExcludeStyle, backgroundNode?.hasExtraBubbleBackground() == true",
    ):
        if forbidden in wall_swipe_text:
            err.append(f"Wall: exclusion swipe must retain Telegram's original background — found {forbidden}")

    wall_context_menu = tg / "submodules" / "TelegramUI" / "Sources" / "Chat" / "ChatControllerOpenMessageContextMenu.swift"
    wall_context_menu_text = wall_context_menu.read_text(encoding="utf-8") if wall_context_menu.is_file() else ""
    for marker in ("aorusWallAllowsContextReaction", "aorusWallAllowsSelectedReaction"):
        if marker not in wall_context_menu_text:
            err.append(f"Wall: recommended-channel context reaction route is missing {marker}")

    wall_bubble = (
        tg
        / "submodules"
        / "TelegramUI"
        / "Components"
        / "Chat"
        / "ChatMessageBubbleItemNode"
        / "Sources"
        / "ChatMessageBubbleItemNode.swift"
    )
    wall_bubble_text = wall_bubble.read_text(encoding="utf-8") if wall_bubble.is_file() else ""
    for marker in (
        "aorusWallShareButtonNode",
        "aorusWallShareButtonPressed",
        "aorusForceShare: true",
    ):
        if marker not in wall_bubble_text:
            err.append(f"Wall: translate/share/navigate stack is missing {marker}")

    app_context = tg / "submodules" / "TelegramUI" / "Sources" / "ApplicationContext.swift"
    app_context_text = app_context.read_text(encoding="utf-8") if app_context.is_file() else ""
    if "aorusgram_wall_visibility_changed" not in app_context_text:
        err.append("Wall: live tab visibility observer is missing")
    if "private var aorusLastWallEnabled" not in app_context_text:
        err.append("Wall: live tab visibility state property is missing")
    if "guard wallEnabled != strongSelf.aorusLastWallEnabled" in app_context_text:
        err.append("Wall: stale cached visibility guard can ignore disabling the tab")

    # AorusGram tab controls must change the native component's composition and
    # measured height, then trigger the existing root-controller rebuild live.
    aorus_controller = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusGramController.swift"
    aorus_controller_text = aorus_controller.read_text(encoding="utf-8") if aorus_controller.is_file() else ""
    for marker in (
        "case tabs",
        'case .tabs:\n        b.block()\n        b.screen("tabSettings"',
        'b.toggle("hideCallsTab", icon("phone.fill"), l10n.hideCallsTab',
        'b.toggle("hideSearchButton", icon("magnifyingglass"), l10n.hideSearchButton',
        'b.toggle("hideTabTitles", icon("textformat.abc"), l10n.hideTabTitles',
        'b.toggle("compactTabBar", icon("rectangle.compress.vertical"), l10n.compactTabBar',
        "\\.hideSearchButton, state, inverted: true)",
    ):
        if marker not in aorus_controller_text:
            err.append(f"TabBarVisibility: settings section is missing {marker}")

    aorus_manager = tg / "submodules" / "AorusGramUI" / "Sources" / "AorusGramManager.swift"
    aorus_manager_text = aorus_manager.read_text(encoding="utf-8") if aorus_manager.is_file() else ""
    for marker in (
        'forKey: "aorusgram_hide_search_button"',
        'forKey: "aorusgram_hide_tab_titles"',
        'forKey: "aorusgram_compact_tab_bar"',
        '"hideSearchButton":',
        '"hideTabTitles":',
        '"compactTabBar":',
    ):
        if marker not in aorus_manager_text:
            err.append(f"TabBarVisibility: persisted setting is missing {marker}")

    tab_component = (
        tg / "submodules" / "TelegramUI" / "Components" / "TabBarComponent"
        / "Sources" / "TabBarComponent.swift"
    )
    tab_component_text = tab_component.read_text(encoding="utf-8") if tab_component.is_file() else ""
    for marker in (
        "public let hideTitles: Bool",
        "public let compactPanel: Bool",
        "let aorusShowsTitles = !component.isCompact && !(component.hideTitles && component.axis == .horizontal)",
        "component.hideTitles && component.axis == .horizontal ? tabBarCompactItemThickness : 56.0",
        "itemsLayout = aorusTabBarItemsLayout(axis: component.axis, isCompact: component.isCompact, hideTitles: component.hideTitles, compactPanel: component.compactPanel,",
        "private func aorusTabBarItemsLayout(",
        "// AorusGram: compact search position",
    ):
        if marker not in tab_component_text:
            err.append(f"TabBarVisibility: native compact layout is missing {marker}")

    tab_node = tg / "submodules" / "TabBarUI" / "Sources" / "TabBarContollerNode.swift"
    tab_node_text = tab_node.read_text(encoding="utf-8") if tab_node.is_file() else ""
    for marker in (
        'sidePlacement != nil || AorusProtectedAccess.boolPreference("aorusgram_hide_search_button") ? nil',
        'hideTitles: AorusProtectedAccess.boolPreference("aorusgram_hide_tab_titles")',
        'compactPanel: AorusProtectedAccess.boolPreference("aorusgram_compact_tab_bar")',
    ):
        if marker not in tab_node_text:
            err.append(f"TabBarVisibility: tab composition is missing {marker}")

    tab_controller = tg / "submodules" / "TabBarUI" / "Sources" / "TabBarController.swift"
    tab_controller_text = tab_controller.read_text(encoding="utf-8") if tab_controller.is_file() else ""
    if tab_controller_text.count("AorusGram: compact tab titles") != 2:
        err.append("TabBarVisibility: temporary controller insets are not aligned at both sites")
    for marker in (
        "private var aorusLastHideSearch",
        "private var aorusLastHideTabTitles",
        "private var aorusLastCompactTabBar",
        "hideSearch != strongSelf.aorusLastHideSearch",
        "hideTabTitles != strongSelf.aorusLastHideTabTitles",
        "compactTabBar != strongSelf.aorusLastCompactTabBar",
    ):
        if marker not in app_context_text:
            err.append(f"TabBarVisibility: live refresh is missing {marker}")

    account_context = tg / "submodules" / "TelegramUI" / "Sources" / "AccountContext.swift"
    account_context_text = account_context.read_text(encoding="utf-8") if account_context.is_file() else ""
    for marker in (
        "private var aorusLocalPremiumObserver: NSObjectProtocol?",
        'Notification.Name("aorusgram_local_premium_changed")',
        "private func aorusRefreshLocalPremiumState()",
        "self.userLimitsConfigurationDisposable?.dispose()",
        "self.audioTranscriptionTrialDisposable?.dispose()",
    ):
        if marker not in account_context_text:
            err.append(f"LocalPremium: live AccountContext refresh is missing {marker}")

    local_premium = tg / "submodules" / "AorusGramUI" / "Sources" / "Core" / "AorusLocalPremium.swift"
    local_premium_text = local_premium.read_text(encoding="utf-8") if local_premium.is_file() else ""
    for marker in (
        'Notification.Name("aorusgram_local_premium_changed")',
        "NotificationCenter.default.post(name: changedNotification",
        'Notification.Name("aorusgram_settings_changed")',
    ):
        if marker not in local_premium_text:
            err.append(f"LocalPremium: live setting notification is missing {marker}")

    subscription_config = tg / "submodules" / "AorusGram" / "Sources" / "Features" / "Subscription" / "SubscriptionConfig.swift"
    if not subscription_config.is_file():
        err.append("SubscriptionConfig.swift is missing")
    else:
        config_text = subscription_config.read_text(encoding="utf-8")
        if "static let requireSignedResponse = true" not in config_text:
            err.append("SubscriptionConfig: signed license responses must be mandatory")
        public_key = re.search(r'responseSigningPublicKeyHex\s*=\s*"([0-9a-fA-F]+)"', config_text)
        if public_key is None or len(public_key.group(1)) != 64:
            err.append("SubscriptionConfig: Ed25519 response public key must be 32 bytes")
        for host in ("license.aorusgram.com", "api.aorusgram.com"):
            if f'"{host}": protectedAPISPKIPins' not in config_text:
                err.append(f"SubscriptionConfig: SPKI pin set is missing for {host}")
        # AorusAI transports prompts and approved chat excerpts. It carries the most
        # sensitive payload the client sends, so it may never fall back to system trust.
        if '"ai.aorusgram.com": aiAPISPKIPins' not in config_text:
            err.append("SubscriptionConfig: SPKI pin set is missing for ai.aorusgram.com")
        if len(re.findall(r'"[A-Za-z0-9+/]{43}="', config_text)) < 3:
            err.append("SubscriptionConfig: protected API SPKI rotation set is incomplete")

    pinning_delegate = tg / "submodules" / "AorusGram" / "Sources" / "Features" / "Subscription" / "AorusPinnedSessionDelegate.swift"
    if not pinning_delegate.is_file():
        err.append("AorusPinnedSessionDelegate.swift is missing")
    else:
        pinning_text = pinning_delegate.read_text(encoding="utf-8")
        for marker in (
            "SubscriptionConfig.pinnedSPKIHashesByHost[host]",
            "SecTrustEvaluateWithError",
            "completionHandler(.cancelAuthenticationChallenge, nil)",
        ):
            if marker not in pinning_text:
                err.append(f"AorusPinnedSessionDelegate: fail-closed pinning is missing {marker}")

    glass_components = tg / "submodules" / "AorusGramUI" / "Sources" / "UI" / "GlassMorphism" / "GlassMorphismComponents.swift"
    if not glass_components.is_file():
        err.append("GlassEffects: component implementation is missing")
    elif 'AorusGram_feature_glass_ui' in glass_components.read_text(encoding="utf-8"):
        err.append("GlassEffects: invalid settings key casing")
    elif 'aorusgram_feature_glass_ui' not in glass_components.read_text(encoding="utf-8"):
        err.append("GlassEffects: switch is not connected to glass components")
    elif "@AppStorage" in glass_components.read_text(encoding="utf-8"):
        err.append("GlassEffects: AppStorage is unavailable at the iOS 13 deployment target")

    # Interface 2.0. Each patch already raises when its anchor moves, so what is checked here is
    # the other failure: a pass that reported success against a file the build does not compile,
    # or an "already present" short-circuit hiding a half-applied edit from a previous run.
    interface_v2_expectations = (
        (
            "submodules/TelegramPresentationData/Sources/PresentationTheme.swift",
            (
                "aorusGlassListTheme",
                "aorusGlassProfileTheme",
                # "Подробнее" is an ItemList screen pushed from a profile, and
                # ItemListControllerNode paints every such page from one shared
                # property. This gives that one screen a theme of its own so it can
                # continue the profile's page without repainting Settings too.
                "func aorusWithPageBackground(_ color: UIColor) -> PresentationTheme {",
                "AorusGlassThemeCache",
                "blockMarker",
                # The cache holds its source themes, and asks the theme itself whether it has been
                # derived by looking for the marker fill. It used to remember them by
                # ObjectIdentifier alone, and an object identifier is an address: a screen that
                # mints a theme per state emission (the chat-folder editor does, through
                # withModalBlocksBackground) could put a fresh, underived theme at the address of a
                # derived one that had just been freed, whereupon it was handed back untouched --
                # no marker, nothing for the pane finder to find, and every block on that screen
                # came out as a flat rectangle with no glass behind it.
                "private final class Entry",
                "entry.source === theme",
                "let expectedMarker = dark ? AorusGlassPane.blockMarker : AorusGlassPane.blockMarkerLight",
                "theme.list.itemBlocksBackgroundColor.isEqual(expectedMarker)",
                # Two markers, not one: the sentinel carries the page's own ink at 1/255 of an alpha
                # rather than a hue of its own. A marker with a hue is invisible only while nothing
                # touches it, and upstream derives a new colour from the card colour in eighty-odd
                # places -- most of them keep the hue and raise the alpha, which is how a magenta
                # marker became a solid rectangle over an administrator's default-granted rights.
                "blockMarkerLight",
                "func isBlockMarker",
                # …and the wash itself, restated so a disabled row dims without going opaque over
                # the material it is meant to be sitting on.
                "func rowWash",
                # The inset a block takes when it has to read as a card rather than a band. Shared,
                # because the editing header's rows are laid out from it and so is the pane behind
                # them: the two disagreeing by a point shows as glass sticking out past the text.
                "blockSideInset",
                # The page ink: one source for the name, the status, the header glyphs and the
                # selected tab, so a pale photo cannot leave white text on a white page.
                "profilePageKey",
                "profilePageInk",
                "profilePageScrim",
                # A badge is a pill the row fills and a string the theme colours, and the derived
                # theme moves the first without moving the second: the accent became the pane's ink
                # so accent *text* would stay legible, which left the unread count beside an account
                # in Settings drawn white on a white pill.
                "aorusBadgeForegroundColor",
                # The profile's personal-channel row is a real ChatListItem, so its greys come from
                # theme.chatList and not theme.list -- it needs its own derivation.
                "palette.chatList.withUpdated",
            ),
        ),
        # cornersImage returns nil under Interface 2.0. Those wedges are an opaque overlay painted
        # in the page colour, not a mask, so over glass they are exactly the black corners the
        # blocks used to show.
        (
            "submodules/TelegramPresentationData/Sources/Resources/PresentationResourcesItemList.swift",
            ("aorusNoCornerWedges",),
        ),
        ("submodules/ItemListUI/Sources/ItemListItem.swift", ("theme.aorusGlassListTheme",)),
        # The three rows that draw a badge out of the list theme. All three ask the theme for a
        # foreground that suits the fill instead of taking the check foreground unconditionally.
        (
            "submodules/ItemListPeerItem/Sources/ItemListPeerItem.swift",
            ("aorusBadgeForegroundColor(over: item.presentationData.theme.list.itemAccentColor)",),
        ),
        (
            "submodules/ItemListUI/Sources/Items/ItemListDisclosureItem.swift",
            ("aorusBadgeForegroundColor(over: badgeColor)",),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/ListItems/PeerInfoScreenDisclosureItem.swift",
            ("aorusBadgeForegroundColor(over: item.label.badgeColor)",),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreenItemSectionContainerNode.swift",
            (
                "aorusGlassBackgroundView",
                "import GlassBackgroundComponent",
                "private var aorusGlassBackgroundView: AorusBlurBlockView?",
                "let aorusGlass = AorusInterfaceV2Run.isEnabled && !self.aorusIsSettings",
                "if aorusGlass, let aorusColors = AorusGlassProfileTint.listSectionColors {",
            ),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift",
            (
                "aorusCentredHeader",
                "publishAvatarTint",
                # Taken from the size the avatar list was actually laid out with, because the row of
                # the photo the page has to match is worked out from it. Hardcoding the 98 a phone in
                # portrait computes made the page a container-shape away from the header on any other.
                "self.aorusMirroredTail = expandedAvatarListSize.height",
                # And the structural guarantee beside it: the page's own row over the bottom of
                # Telegram's blur block, faded up from nothing across its height, so the block's last
                # line and the page's first are one set of pixels rather than two computations of it.
                "aorusUpdateHeaderFade",
                "aorusHidesButtonsBlur",
                "aorusScrollingHeader",
                # The topic chip on a forum profile: glass like the buttons beside it, its
                # ink from the page it sits on, and lifted clear of their top arcs. Stock
                # fills it with a theme colour and drops it eleven points below the title.
                "aorusSubtitleGlass",
                "? 5.0 : 11.0",
                "aorusOverlayPalette",
                # The palette that actually runs: the photo is permanently expanded under
                # Interface 2.0, so the expandedAvatar* branch is the one every profile with a
                # picture takes, and it has to be inked like the other two.
                "aorusOverlayInk",
                # The darkening that made a near-black name unreadable is the expanded photo's own
                # top shadow, which Interface 2.0 keeps on permanently because it keeps the photo
                # expanded. It is faded out as soon as the profile is scrolled, so nothing darkens
                # the page under the navigation title and the page's ink reads in every state.
                "self.avatarListNode.listContainerNode.topShadowNode.alpha = 1.0 - max(0.0, min(1.0, contentOffset / 40.0))",
                # The photo stands still and the capsule under it is the small one, lifted clear of
                # the join between the picture and the page.
                "aorusStaticAvatar",
                "aorusCompactMusic",
                # The pill is placed against the bottom of the button row, not the bottom of the
                # photo: an action button pushes that row down by its own height, and a pill measured
                # off the header's edge went under the buttons on exactly those profiles.
                "aorusButtonsBottom",
                "aorusMusicPillTop",
                "insetBy(dx: -12.0, dy: -3.0)",
                # The pill takes the row's own frame path and the row's own alpha. Pinned at 1.0 and
                # moved non-additively it slid out from under its text and stayed behind as a bare
                # lozenge, which is what "becomes an artefact while scrolling" was.
                "updateFrameAdditiveToCenter(view: self.aorusMusicCapsule",
                "updateAlpha(layer: self.aorusMusicCapsule.layer, alpha: backgroundBannerAlpha)",
                "// AorusGram: Interface 2.0 opens the photo at full width",
                # The rating shield sits on the page next to the name, where the accent-coloured
                # one it draws by default disappears into whatever the avatar happened to be.
                "aorusWhiteShield",
                # One phone button stands where the stock header shows Call and Video, so the tap
                # has to ask which one. Both answers go back through performButtonAction, which is
                # the same code the two stock buttons ran.
                "aorusPresentCallTypeSheet",
            ),
        ),
        # The members tab of a group or channel. It paints its own background and fades the list
        # into it, both in the theme's own colours, which is the black the tab showed while the
        # page around it carried the avatar's.
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/Panes/PeerInfoMembersPane.swift",
            (
                "aorusUpdateGlass",
                "aorusPageFillView",
                # Its own peer's ink, not the slot the whole app shares — see the per-peer rule
                # above, which forbids the shared one by name. Two rules over one string have to
                # agree: this table asked for the very spelling that rule rejects, and the build
                # failed on the contradiction rather than on the code.
                "aorusGlassTheme(dark: self.aorusPageIsDark)",
                "import GlassBackgroundComponent",
                # The pane draws the screen's own backdrop rectangle, found by tag, so page and tab
                # stretch one image over one frame and cannot meet in a seam.
                "aorusPageBackdrop",
                # And it is told when the avatar changed: its update memoises its parameters, none
                # of which a swipe between avatars touches, so without this the tab kept the
                # previous avatar's backdrop until the list was scrolled.
                "AorusGlassProfileTint.pageDidChangeNotification",
                "aorusPageDidChange",
            ),
        ),
        # The groups tab of a bot or a user. Same band and same fade as the members tab, plus one
        # thing that tab does not have: its rows are ItemListPeerItems in the plain style, and a
        # plain row paints plainBackgroundColor -- black under the dark theme -- straight over the
        # card. That fill is the black oval the tab was photographed as. The block style takes it
        # down to the marker; displayBackground: false, which is the parameter that looks like it
        # does this, is overwritten from displayDecorations later in the same apply block and so
        # does nothing at all.
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/Panes/PeerInfoGroupsInCommonPaneNode.swift",
            (
                "style: AorusGlassPane.isEnabled ? .blocks : .plain",
                "systemStyle: AorusGlassPane.isEnabled ? .glass : .legacy",
                "aorusUpdateGlass",
                "aorusPageFillView",
                # Its own peer's ink, not the slot the whole app shares — see the per-peer rule
                # above, which forbids the shared one by name. Two rules over one string have to
                # agree: this table asked for the very spelling that rule rejects, and the build
                # failed on the contradiction rather than on the code.
                "aorusGlassTheme(dark: self.aorusPageIsDark)",
                "import GlassBackgroundComponent",
                "aorusPageBackdrop",
                "AorusGlassProfileTint.pageDidChangeNotification",
                "aorusPageDidChange",
                # The rows are merged by stable id, so the ink has to be part of what makes a row
                # equal to itself -- otherwise flipping the page's ink rebuilds nothing.
                "aorusPageIsDark",
            ),
        ),
        # "Similar channels" / "Similar bots" -- the same plain-style rows as the groups tab, and so
        # the same black band over the page, but with no card of its own to keep: upstream lets these
        # rows run edge to edge over the pane, and under Interface 2.0 the pane shows the page.
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/Panes/PeerInfoRecommendedPeersPane.swift",
            (
                "style: AorusGlassPane.isEnabled ? .blocks : .plain",
                "systemStyle: AorusGlassPane.isEnabled ? .glass : .legacy",
                "import AorusGramUI",
                # Its own peer's ink, not the slot the whole app shares — see the per-peer rule
                # above, which forbids the shared one by name. Two rules over one string have to
                # agree: this table asked for the very spelling that rule rejects, and the build
                # failed on the contradiction rather than on the code.
                "aorusGlassTheme(dark: self.aorusPageIsDark)",
                "AorusGlassProfileTint.pageDidChangeNotification",
                "aorusPageDidChange",
                # The entry holds the theme it was built with and compares it by identity, so the
                # derived theme has to reach the promise the rows are built from, not just the layout.
                "aorusPresentationData",
            ),
        ),
        # Editing a profile keeps the page behind the header, and the name fields were the last
        # block on it still painted as an opaque card: upstream fills them with the list's block
        # colour and rounds them through cornersImage, which Interface 2.0 returns nil for.
        # The wrapper memoises its parameters, and a horizontal drag between two tabs changes
        # none of them while moving every pane's frame on every frame. A pane that draws the
        # page inside itself has to be told, or its copy of the page slides with it and the
        # frame around its block shows the page from a couple of hundred points further along.
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoPaneContainerNode.swift",
            (
                "aorusPlainPanes",
                "protocol AorusPageBackdropPane",
                "(self.node as? AorusPageBackdropPane)?.aorusUpdatePageBackdropPosition()",
            ),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderEditingContentNode.swift",
            (
                "aorusFieldsGlassView",
                "aorusGlassProfileTheme",
                "import GlassBackgroundComponent",
                "AorusGlassPane.blockSideInset",
            ),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderSingleLineTextFieldNode.swift",
            ("AorusGlassPane.blockSideInset",),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderMultiLineTextFieldNode.swift",
            ("AorusGlassPane.blockSideInset",),
        ),
        (
            "submodules/TelegramUI/Components/MultiScaleTextNode/Sources/MultiScaleTextNode.swift",
            ("aorusTextOriginX",),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderButtonNode.swift",
            (
                "aorusGlassBackground",
                "import GlassBackgroundComponent",
                "AorusGlassPane.profilePageInk",
                # Held glass stretches instead of opening a menu: More has no long press on
                # glass, and a moving finger calls the long press off on Mute and Voice Chat.
                "if self.aorusGlassBackground != nil && icon == .more {",
                "self.containerNode.cancelGesture()",
            ),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreen.swift",
            (
                "aorusPublishAvatarTint",
                # The photo stays open when a tab is tapped, which is eight separate collapse sites
                # all asking one shared test. Spelled out in full so that renaming the test without
                # updating the sites fails here.
                "aorusKeepsAvatarExpandedNow",
                # The page is the photo's own lower half stretched behind the whole screen, not one
                # flat colour: a colour alone met the picture in a visible line.
                "aorusUpdatePageBackdrop",
                "AorusGlassProfileTint.pageBackgroundImage",
                # One slot holds the ink for every module that draws over the page and cannot import
                # the sampler. The profile being laid out claims it at the top of both layout
                # passes; leaving the previous peer's colour there is how a profile came out
                # near-black on near-black.
                "aorusUpdatePageColor",
                "AorusGlassProfileTint.publishPageColor",
                # Settings laid out off screen borrows the slot for the pass and hands it back, and
                # any screen a pop brings back claims it as it appears. Without either it was drawn
                # in the page of the profile last opened: grey glass and white labels.
                "let aorusBorrowedSlot = self.aorusBorrowPageSlot()",
                "self.aorusReturnPageSlot(aorusBorrowedSlot)",
                "AorusGlassProfileTint.setPageBackgroundColor(borrowed.previous)",
                "self.controllerNode.aorusClaimPageSlotOnAppear()",
            ),
        ),
        (
            "submodules/AvatarNode/Sources/AvatarNode.swift",
            ("aorusPlaceholderColors", "aorusLetterColor", "aorusHasGlassBackdrop"),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoAvatarTransformContainerNode.swift",
            ("aorusUpdateGlassPlaceholder", "aorusHasGlassBackdrop", "import GlassBackgroundComponent"),
        ),
        (
            "submodules/Display/Source/ActionSheetTheme.swift",
            ("aorusGlassSheet",),
        ),
        (
            "submodules/Display/Source/ActionSheetItemGroupNode.swift",
            ("UIGlassEffect(style: .regular)",),
        ),
        # A sheet row can carry a glyph at its leading edge with the title beside it. The call-type
        # sheet is the only caller, and without the row the two answers are two lines of text.
        (
            "submodules/Display/Source/ActionSheetButtonItem.swift",
            ("aorusIcon", "aorusIconNode"),
        ),
        # The music player opened from a profile. Four opaque fills (the list, the two side strips
        # and the header) plus the controls panel are all replaced by one pane spanning the sheet,
        # so a fill left behind here is an opaque slab over the glass.
        (
            "submodules/TelegramUI/Sources/OverlayAudioPlayerControllerNode.swift",
            (
                "aorusPlayerBackgroundView",
                "aorusUpdatePlayerGlass",
                "import GlassBackgroundComponent",
                "aorusListFill",
                "aorusFrameFill",
                # Light theme: the player over its dark glass is drawn in the night palette.
                "static func aorusPlayerPresentationData(_ presentationData: PresentationData) -> PresentationData {",
                "self.presentationData = OverlayAudioPlayerControllerNode.aorusPlayerPresentationData(",
            ),
        ),
        # The panel under the transport controls draws its own fill and shadow in two generators;
        # both have to decline to draw. Controls retain the native theme's accent/foreground.
        (
            "submodules/TelegramUI/Sources/OverlayAudioPlayerControlsNode.swift",
            ("var buttonBackgroundColor = self.presentationData.theme.list.itemCheckColors.fillColor", "tintColor: self.presentationData.theme.list.itemCheckColors.foregroundColor", "self.scrubberNode.aorusWaveStyle"),
        ),
        # The playback position reads as a wave rather than a bar: both copies are drawn at the
        # laid-out width and pinned to the same edge, so the crests line up and clipping the played
        # copy horizontally still reads as progress.
        (
            "submodules/MediaPlayer/Sources/MediaPlayerScrubbingNode.swift",
            ("public var aorusWaveStyle", "aorusWaveImage", "aorusUpdateWave"),
        ),
        (
            "submodules/UndoUI/Sources/UndoOverlayControllerNode.swift",
            ("aorusGlassToast", "import GlassBackgroundComponent"),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoData.swift",
            ("aorusForcedButtons",),
        ),
        (
            "submodules/ItemListUI/Sources/ItemListControllerNode.swift",
            (
                "aorusUpdateListGlass",
                "aorusGlassPanes",
                "AorusGlassPane.isBlockMarker(color)",
                "import GlassBackgroundComponent",
                # Blur blocks only behind a list continuing a profile's page; every other list is
                # Telegram's own cards and is not walked at all.
                "AorusGlassPane.isEnabled && AorusGlassPane.isBlockMarker(self.theme?.list.itemBlocksBackgroundColor ?? UIColor.clear)",
                "private var aorusGlassPanes: [AorusBlurBlockView] = []",
            ),
        ),
        # The profile's block: Telegram's frosted blur and a wash, never glass, never live outside
        # a profile.
        (
            "submodules/TelegramUI/Components/GlassBackgroundComponent/Sources/AorusBlurBlock.swift",
            ("public final class AorusBlurBlockView: UIView", "case wash", "UIAccessibility.isReduceTransparencyEnabled", "\"colorSaturate\""),
        ),
        (
            "submodules/TelegramPresentationData/Sources/Resources/PresentationResourcesItemList.swift",
            ("let aorusNoCornerWedges = AorusGlassPane.isEnabled && AorusGlassPane.isBlockMarker(theme.list.itemBlocksBackgroundColor)",),
        ),
        # Settings is a PeerInfoScreen too: its sections keep Telegram's card while a profile's are
        # blurred, and each section is told which it is as it is made.
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreen.swift",
            ("sectionNode.aorusIsSettings = self.isSettings",),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoVisualMediaPaneNode/Sources/GiftsListView.swift",
            ("theme: self.aorusCardTheme(params.presentationData.theme),", "theme.aorusGlassTheme(dark: !AorusGlassPane.isLight(page))"),
        ),
        (
            "submodules/TelegramUI/Components/Gifts/GiftItemComponent/Sources/GiftItemComponent.swift",
            ("AorusBlurBlockView(material: .wash)", "AorusGlassPane.isBlockMarker(component.theme.list.itemBlocksBackgroundColor)"),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoPaneNode/Sources/PeerInfoNavigationButtons.swift",
            ("aorusPlainNavGlass", "glassStyle: .clear, glassTintColor: nil"),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoPaneContainerNode.swift",
            ("aorusPlainPanes", "aorusPlainPanes ? .init(kind: .clear)"),
        ),
        # The newer half of Settings lays its sections out with components rather than with
        # ItemListItems, so it never passes through ItemListControllerNode. Without this the gifts,
        # stars and business screens keep flat cards while everything around them is glass.
        (
            "submodules/TelegramUI/Components/ListSectionComponent/Sources/ListSectionComponent.swift",
            ("aorusUsesGlass", "aorusGlassView", "import GlassBackgroundComponent", "AorusGlassPane.isBlockMarker(configuration.theme.list.itemBlocksBackgroundColor)", "AorusBlurBlockView()"),
        ),
        # The band under the profile tabs. This pane paints its own opaque background and fades
        # the list into it, both in the theme's blocks colour, which is the black the gifts tab
        # used to show under a tinted page.
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoVisualMediaPaneNode/Sources/PeerInfoGiftsPaneNode.swift",
            ("aorusContinuesPage",),
        ),
        # A profile's posts: tiles on the page, three to a row, apart and rounded, with capsule
        # badges instead of figures over corner gradients -- a single post is no longer one large
        # photo with the page down both sides of it, and the wall no longer reads as old.
        (
            "submodules/SparseItemGrid/Sources/SparseItemGrid.swift",
            (
                "self.itemSpacing = containerLayout.itemSpacing",
                "itemCornerRadius = layout.containerLayout.itemCornerRadius",
            ),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoVisualMediaPaneNode/Sources/PeerInfoStoryPaneNode.swift",
            (
                "static let aorusTileCornerRadius: CGFloat = 14.0",
                "self.itemGridBinding.aorusTiles = aorusPostsBlock",
                "private enum AorusPostBadge {",
                "if self.viewCountLayer != nil, !self.aorusTiles {",
                # A post opens out of the tile's corners and closes back into them, the copy that
                # lands rounding on the viewer's clock instead of turning round after it lands.
                "sourceCornerRadius: self.itemGrid.aorusItemCornerRadius,",
                "destinationCornerRadius: aorusTileCornerRadius,",
                "return ItemTransitionView(itemLayer: foundItemLayer, aorusCornerRadius: aorusTileCornerRadius)",
                "transition.setCornerRadius(layer: self.layer, cornerRadius: viewer + (self.aorusCornerRadius - viewer) * state.progress)",
                # The album tabs, the empty state and the grid take this peer's page palette:
                # the application theme was black ink on a dark avatar page in the light theme.
                "let presentationData = self.aorusPagePresentationData(presentationData)",
                "theme: aorusTabTheme,",
                "theme: aorusPostsBlock ? presentationData.theme : self.itemGridBinding.chatPresentationData.theme.theme,",
            ),
        ),
        # A bot's styled inline button: the light theme letters the plain pill in the accent with
        # no wallpaper, so a green button read in violet. Its title, glyph and emoji take the ink
        # of the button's own colour.
        (
            "submodules/TelegramUI/Components/Chat/ChatMessageActionButtonsNode/Sources/ChatMessageActionButtonsNode.swift",
            (
                "titleColor = titleColor.aorusLegible(over: aorusStyleFill)",
                "aorusStyleFill = theme.theme.list.freeTextSuccessColor",
                "node.iconNode?.image = generateTintedImage(image: iconImage, color: titleColor)",
            ),
        ),
        # The header calls this with photo:/photoCount:, so a stale copy of the table here would
        # only surface as a missing-argument error deep inside a CI compile.
        (
            "submodules/AorusGramUI/Sources/UI/GlassMorphism/AorusGlassProfileTint.swift",
            (
                "photoCount: Int",
                "sampledColors",
                "pageKey",
                # The page is the band Telegram itself blurs under the header buttons, stretched
                # behind the whole screen: the one number that places that band on the photo -- the
                # mirrored strip below the square picture, which is what says which row of it the
                # bottom edge of the header shows -- the band around that row, and the weight that
                # keeps the average on the row itself rather than a third of the way off it. The
                # block's own height is deliberately not among them: every gradient it is drawn with
                # is at its extreme along that bottom edge whatever its height, and a version that
                # reached `shadowHeight - tail` into the picture averaged ninety points of it and
                # landed the page a visible step away from the row it joins.
                "mirroredTail",
                "bandRange(tail:",
                "bandDepth",
                "seamRow",
                "bottomBandSample",
                "bandShadow",
                # The tab panes draw the same rectangle the screen does, and find it by tag rather
                # than by walking a fixed number of superviews.
                "backdropTag",
                # A swipe between avatars changes none of the parameters a pane's update memoises,
                # so the panes are told the page changed instead of discovering it on the next
                # scroll -- which is how the Members tab kept the previous avatar's backdrop.
                "pageDidChangeNotification",
                # The stretched backdrop, and the flag that keeps it from being sampled off the
                # round centre-cropped fallback avatar.
                "pageBackgroundImage",
                "isFullPhoto",
                # A peer with no photo has no band to sample, so the colour its letter avatar is
                # drawn from is published instead. Without this the page stays black and the whole
                # profile disappears into it.
                "publishPageColor",
                # The band is blurred with the block's own fifteen-point gaussian, converted from
                # points into the sample's pixels -- spending them as pixels is a kernel half the
                # width of the sample, which is the flat wash that was reported as "too blurred".
                # The gaussian is this file's own, because ImageBlur's `radius` is the width of a box
                # it convolves three times against a clamped edge: the wrong unit and the wrong edge
                # policy, and handing it a sigma cost two and a half times the blur asked for, which
                # measured as two and a quarter times the block's contrast at the join. Flattened
                # afterwards into a buffer of our own, so the stretched copy has neither alpha to let
                # the black behind it through nor rows left for the screen and the panes to draw at
                # two different heights.
                "nativeBlurRadius",
                "sampleBlurSigma(width:",
                "horizontallyBlurred(",
                "flattenedRow(of image:",
                # A silhouette on a plain background -- a face on white -- is a sharp edge in the
                # row, and stretched down the screen it was a dark line to the bottom. Rows whose
                # steepest edge is past a third of black-to-white are dissolved into their own broad
                # light; every other row is left exactly as sampled.
                "dissolvingLines(",
                "pageEdgeLimit",
                # The vertical weight is half a gaussian and not a tent: the block's bottom edge is
                # both where the page joins and where its kernel is renormalised, so its last line
                # averages rows from inside the block only. A symmetric tent spent half its weight
                # on rows the join never shows.
                "bandSigma",
                # The structural half of the fix -- the page's own row laid over the bottom of the
                # block and faded up from nothing, so the join has no two sides to disagree. Without
                # it every residual error in the model above is a step at one line.
                "AorusProfileHeaderFadeView",
                # A gallery item is given its picture twice -- chatAvatarGalleryPhoto emits the
                # stripped thumbnail, blurred nearly flat, and only later the full-size photo over
                # it -- and both fill the node opaquely, so nothing here can tell them apart from
                # one reading. The band is therefore read until two readings agree, which is the
                # difference between a page painted from the real photo and the permanent step at
                # the join that was reported three times.
                "sampleAndSettle",
                "settledKeys",
                "settleReads",
                "currentKeys[key.peerId] == key",
            ),
        ),
        # The chat's navigation bar keeps the pane behind the back button and loses the two that
        # Interface 2.0 has no use for: the one behind the name and status, and the one behind the
        # avatar or the ghost-mode badge that replaces it.
        (
            "submodules/TelegramUI/Components/ChatTitleView/Sources/ChatTitleView.swift",
            ("aorusHidesTitleGlass", "isVisible: !aorusHidesTitleGlass"),
        ),
        # The title view a chat actually installs is ChatNavigationBarTitleView, whose pane belongs
        # to the ChatTitleComponent inside it -- the file above is the older view. Hiding only that
        # one is why the capsule under the name outlived the build that took the avatar's away.
        # Here the pane owns the two lines of text, so it is dropped through the component's own
        # no-background branch rather than hidden with them still inside it.
        (
            "submodules/TelegramUI/Components/ChatTitleView/Sources/ChatTitleComponent.swift",
            ("aorusHidesTitlePill", "let displayBackground: Bool = !aorusHidesTitlePill"),
        ),
        (
            "submodules/TelegramUI/Components/NavigationBarComponent/Sources/NavigationBarComponentContent.swift",
            # Only the chat's avatar and its ghost: a profile's lone "…" keeps its glass.
            ("var aorusGlasslessRightNode: Bool", "self.rightButtons.count == 1, case let .node(node) = self.rightButtons[0].content, node is AorusGlasslessNavigationNode"),
        ),
        (
            "submodules/TelegramUI/Components/NavigationBarComponent/Sources/NavigationBarComponent.swift",
            (
                # isVisible and not isHidden: the bar button is a subview of this container's own
                # contentView, so hiding the container took the avatar and the ghost badge with it.
                "isInteractive: true, isVisible: false, transition: aorusTransition)",
                "let aorusKept = self.rightPills.contains(where: { $0.aorusGlassless && $0.background === container })",
            ),
        ),
        (
            "submodules/TelegramUI/Components/NavigationBarNode/Sources/NavigationBarTransitionRenderer.swift",
            ("aorusWithoutGlasslessPill(navigationBarTransitionCapsuleContent(bottomState))", "aorusWithoutGlasslessPill(navigationBarTransitionCapsuleContent(topState))"),
        ),
        # The avatar/ghost item carries a pill of its own inside the bar's right-hand pane, so both
        # have to go or the capsule survives the one that was hidden.
        (
            "submodules/TelegramUI/Sources/ChatController.swift",
            ("aorusHidesNavCapsule",),
        ),
        # The menu a *tap* on a username opens is the older ContextMenuNode, which paints a flat
        # grey rectangle unless it is told it is blurred. Both files, because the flag and the
        # material it selects live one in each.
        (
            "submodules/Display/Source/ContextMenuContainerNode.swift",
            ("aorusGlassMenu", "UIGlassEffect(style: .regular)"),
        ),
        (
            "submodules/TelegramUI/Components/ContextMenuScreen/Sources/ContextMenuNode.swift",
            (
                "aorusBlurredMenu",
                "ContextMenuContainerNode(isBlurred: aorusBlurredMenu",
                # A rasterized fade would flatten the material into a grey slab.
                "if !self.blurred {",
            ),
        ),
        # And in a profile the old menu is not shown at all: what a tap on a username opens sits
        # inches from the long-press menu on the same row, so it is presented through the same
        # controller. All five branches, or the one left behind is the one that gets tapped.
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreenOpenPeerInfoContextMenu.swift",
            (
                "aorusPresentTapMenu",
                "AorusTapMenuLocationSource",
                "import ContextUI",
                "!self.aorusPresentTapMenu(actions: actions",
                "self?.aorusPresentTapMenu(actions: actions",
                "!self.aorusPresentTapMenu(actions: aorusTapActions",
            ),
        ),
        # The connection section on Telegram's own Proxy screen. Its rows are added by anchor
        # surgery into a file we do not ship a copy of, so this is the only place that can tell a
        # half-applied edit from a clean one: the section reaching the screen without the state
        # signal behind it would draw two switches that forget themselves on the next redraw.
        (
            "submodules/SettingsUI/Sources/Data and Storage/ProxyListSettingsController.swift",
            (
                "import AorusGramUI",
                "case aorusConnection",
                "aorusConnectionSwitchItem",
                "aorusConnectionFooterItem",
                # The entries builder is fed the live state, and the switches write through the
                # preference store rather than into a local copy of it.
                "aorusState: AorusConnectionSectionState",
                "aorusConnectionSectionState()",
                "aorusConnectionSetBypassEnabled(value)",
                # The support chat opens on the main stack. This screen is a modal container and
                # anything pushed after it joins that container, so the screen leaves the stack
                # first or the chat opens inside the sheet.
                "navigationController?.filterController(strongController, animated: true)",
                "aorusOpenConnectionSupportChat(context: context",
                # The КОНФИГУРАЦИИ block. One entry case carries every row of it, so a
                # half-applied patch shows up as a missing case rather than as a screen that draws
                # the header and nothing under it.
                "case aorusUserVPNToggle",
                "case aorusUserVPNServers",
                "case aorusUserVPN(PresentationTheme, AorusUserVPNRow)",
                "aorusUserVPNState: AorusUserVPNSectionState",
                "aorusUserVPNRows(state: aorusUserVPNState",
                "aorusUserVPNRowItem(",
                # The "+" row is a SettingsUI-internal item, so it is built here and handed in.
                "systemStyle: .glass, title: text, icon: .add, sectionId: self.section, editing: false",
                # Tapping a configuration pushes its own screen; the "+" row reads the clipboard.
                "aorusUserVPNSettingsController(context: context, configId: configId)",
                "aorusUserVPNImportFromClipboard(context: context",
            ),
        ),
        # And the section's own implementation, which is copied rather than patched.
        (
            "submodules/AorusGramUI/Sources/Features/Network/AorusConnectionSection.swift",
            (
                "aorusgram_support",
                # The two switches are the hybrid route's input, not a display of its output: the
                # bypass one re-evaluates the route immediately instead of waiting for the next
                # connection failure to notice the preference changed.
                "AorusConnectionPreferences.shared.bypassEnabled",
                'AorusHybridRoute.shared.evaluate(reason: "user_bypass_toggle", force: true)',
                # The indicator sits in the row's leading gutter, aligned with the title rather than
                # centred on the whole row, and while a route is being found it turns the way
                # Telegram's own indefinite indicator does -- so the row reads as a native one at
                # every stage. Drawn into a bitmap, not an SF Symbol: the icon ends up as a layer's
                # contents, where a symbol's tint is lost and it renders black.
                "aorusIconAlignsWithTitle: true",
                "aorusIconSpins: indicator == .connecting",
                "let cutoutAngle: CGFloat = CGFloat.pi * 30.0 / 180.0",
                # Direct working means the tunnel was stood down on purpose, and the row has to say
                # so: a cross and "приостановлен", not a check and not a spinner that never ends.
                "case .suspended:",
                # The other half of the two-tunnel exclusion. The user's own VPN yields to this
                # switch because this switch is the one that was just touched.
                "AorusUserVPNManager.shared.bypassDidTurnOn()",
                # A signal, so the row follows the route rather than the moment it was built.
                "|> distinctUntilChanged",
            ),
        ),
        # The user's own VLESS lane: the rows of the КОНФИГУРАЦИИ blocks, which are copied
        # rather than patched. The Proxy screen only knows there is a list of rows to draw, so
        # everything that decides what a row *is* has to be here.
        (
            "submodules/AorusGramUI/Sources/Features/Network/AorusUserVPNSection.swift",
            (
                "aorusUserVPNSectionState()",
                "AorusUserVPNManager.shared.setEnabled(value)",
                # A configuration with no servers cannot be switched on, and the switch says so
                # instead of flipping back by itself a moment later.
                "activatedWhileDisabled",
                # The "+" row belongs to SettingsUI, so it arrives as a closure.
                "buildAddRow: (String) -> ListViewItem",
                # Import is a clipboard read, an alert on failure and a pill on success -- never a
                # silent no-op, which is what a paste that missed looks like otherwise.
                "aorusUserVPNImportFromClipboard(",
                "UIPasteboard.general",
                # Selecting a server is a checkmark on the right, swiping one removes it.
                "ItemListCheckboxItem(",
                "|> distinctUntilChanged",
            ),
        ),
        # And the per-configuration screen behind the name row.
        (
            "submodules/AorusGramUI/Sources/Features/Network/AorusUserVPNSettingsController.swift",
            (
                "public func aorusUserVPNSettingsController(",
                # Calls are UDP: the calls switch is the reason the UDP one exists.
                "manager.setCallsEnabled(configId: configId, value: value)",
                "manager.setUdpEnabled(configId: configId, value: value)",
                "manager.refreshSubscription(configId: configId)",
                # Renaming writes through the store, never an empty string, and the screen leaves
                # the stack the way a pushed screen does: it pops, it does not dismiss the sheet
                # that contains it.
                "manager.rename(configId: configId, name:",
                "navigationController.setViewControllers(filtered, animated: true)",
            ),
        ),
    )
    # AorusGram's own screens build rows out of ListViewItem subclasses that take a
    # PresentationTheme directly, so they never pass through the ItemListPresentationData
    # initializer the glass theme is injected into. Every one of them has to ask for the derived
    # theme by hand, and a new screen that forgets to is a grey card sitting on a pane of glass --
    # which is exactly how the broken sliders got shipped once.
    for name in (
        "AorusGramController.swift",
        "AorusAntiSpamController.swift",
        "AorusQuickRepliesController.swift",
        "AorusFontPickerController.swift",
        "AorusMasksController.swift",
        "AorusDeviceSpoofController.swift",
        "AccountBackupController.swift",
        "Features/Network/AorusUserVPNSettingsController.swift",
    ):
        source = tg / "submodules/AorusGramUI/Sources" / name
        if not source.is_file():
            err.append(f"InterfaceV2: AorusGramUI/{name} is missing")
        elif "aorusGlassListTheme" not in source.read_text(encoding="utf-8"):
            err.append(f"InterfaceV2: AorusGramUI/{name} does not use the glass list theme")

    # Session backup ships as two screens: a SwiftUI port that draws its own opaque cards, and an
    # ItemList in .blocks style that gets real glass for free from ItemListControllerNode. The port
    # cannot be turned into glass without rewriting it, so under Interface 2.0 the factory has to
    # pick the list -- and with the switch off it has to keep picking the port.
    backup_controller = tg / "submodules/AorusGramUI/Sources/AccountBackupController.swift"
    backup_text = backup_controller.read_text(encoding="utf-8") if backup_controller.is_file() else ""
    if backup_controller.is_file():
        if "!AorusInterfaceV2.isEnabled" not in backup_text:
            err.append("InterfaceV2: the backup screen still opens its opaque SwiftUI port")
        if "accountBackupControllerLegacy" not in backup_text:
            err.append("InterfaceV2: the backup screen has no glass list to fall back to")
        if "entries.append(.header(" in backup_text:
            err.append("InterfaceV2: account backups must not display the animated illustration")

    backup_header = tg / "submodules/AorusGramUI/Sources/AorusBackupHeaderItem.swift"
    if not backup_header.is_file():
        err.append("InterfaceV2: AorusBackupHeaderItem.swift is missing")
    else:
        backup_header_text = backup_header.read_text(encoding="utf-8")
        # The .tgs has to actually be in the bundle: a missing one costs no build error and no
        # crash, it just leaves a blank 128pt gap where the illustration should be.
        for animation in re.findall(r'animationName: "([^"]+)"', backup_text):
            if not (tg / "Telegram" / "Telegram-iOS" / "Resources" / f"{animation}.tgs").is_file():
                err.append(f"InterfaceV2: backup header animation {animation}.tgs is not bundled")
        # These used to be `still(.start)` and `play(firstFrame: false` — the handshake that
        # plays an illustration once and leaves it on its last frame. That is right for the
        # Devices screen, which is where it was copied from, and wrong for a settings header:
        # the duck ran through and froze. The markers now assert the looping construction, so
        # a future edit that quietly goes back to a one-shot is caught here.
        for marker in ("AnimatedStickerNodeSource", "playbackMode: .loop", "visibility = true"):
            if marker not in backup_header_text:
                err.append(f"InterfaceV2: backup header is missing {marker}")

    # A row that cannot be tapped is dimmed by painting the card's own colour over it at a raised
    # alpha. Under glass the card is the marker, and `withAlphaComponent` keeps a hue and replaces
    # only its alpha, so that expression paints a slab of the marker over the material: magenta
    # once, which is the pink rectangle that appeared over an administrator's default-granted
    # rights, and ink now, which is the right colour and still too much of it. Every such site has
    # to go through AorusGlassPane.rowWash, and the scan below is the part that matters, since an
    # upstream bump adding a tenth site would otherwise bring the slab back with nothing to catch it.
    row_wash_sites = (
        ("submodules/ItemListUI/Sources/Items/ItemListSwitchItem.swift", "itemBackgroundColor.withAlphaComponent(0.6)"),
        ("submodules/ItemListUI/Sources/Items/ItemListExpandableSwitchItem.swift", "itemBackgroundColor.withAlphaComponent(0.6)"),
        ("submodules/PeerInfoUI/Sources/ItemListReactionItem.swift", "itemBackgroundColor.withAlphaComponent(0.6)"),
        ("submodules/ItemListPeerItem/Sources/ItemListPeerItem.swift", "itemBlocksBackgroundColor.withAlphaComponent(0.5)"),
        ("submodules/ItemListStickerPackItem/Sources/ItemListStickerPackItem.swift", "itemBlocksBackgroundColor.withAlphaComponent(0.5)"),
        ("submodules/PeerInfoUI/Sources/PeerAutoremoveTimeoutItem.swift", "itemBlocksBackgroundColor.withAlphaComponent(0.4)"),
        ("submodules/SettingsUI/Sources/Text Size/TextSizeSelectionItem.swift", "itemBlocksBackgroundColor.withAlphaComponent(0.4)"),
        ("submodules/SettingsUI/Sources/Themes/ThemeSettingsFontSizeItem.swift", "itemBlocksBackgroundColor.withAlphaComponent(0.4)"),
        ("submodules/ListMessageItem/Sources/ListMessageFileItemNode.swift", "itemBlocksBackgroundColor.withAlphaComponent(0.6)"),
    )
    for relative_path, stale in row_wash_sites:
        target = tg / relative_path
        if not target.is_file():
            err.append(f"InterfaceV2: {relative_path} is missing")
            continue
        target_text = target.read_text(encoding="utf-8")
        if "AorusGlassPane.rowWash" not in target_text:
            err.append(f"InterfaceV2: {relative_path} still washes a disabled row with the card colour")
        if stale in target_text:
            err.append(f"InterfaceV2: {relative_path} still contains {stale}")

    overlay_wash = re.compile(
        r"(?:\w*[Dd]isabledOverlayNode|\w*[Rr]estrictionNode)\??\.backgroundColor\s*=\s*[^\n]*"
        r"(?:itemBlocksBackgroundColor|itemModalBlocksBackgroundColor|itemBackgroundColor)\s*\.\s*withAlphaComponent"
    )
    for swift_file in sorted((tg / "submodules").rglob("*.swift")):
        match = overlay_wash.search(swift_file.read_text(encoding="utf-8", errors="replace"))
        if match:
            relative_path = swift_file.relative_to(tg)
            err.append(f"InterfaceV2: {relative_path} washes a disabled row with the card colour: {match.group(0).strip()}")

    # The transparency slider in the profile's Personal Colors section is a Component rather than a
    # row, and the section it sits in already draws one pane for all of its items, so this one has
    # to paint nothing at all instead of asking for the derived theme.
    opacity_component = tg / "submodules/AorusGramUI/Sources/Features/UI/AorusAnimatedProfileBackground.swift"
    if not opacity_component.is_file():
        err.append("InterfaceV2: AorusAnimatedProfileBackground.swift is missing")
    elif "AorusInterfaceV2.isEnabled ? UIColor.clear" not in opacity_component.read_text(encoding="utf-8"):
        err.append("InterfaceV2: the profile transparency slider still paints an opaque card")

    for relative_path, markers in interface_v2_expectations:
        target = tg / relative_path
        if not target.is_file() and "PeerInfoScreen/Sources/" in relative_path:
            for alt_mod in ("PeerInfoPanes/Sources/", "PeerInfoData/Sources/"):
                cand = tg / relative_path.replace("PeerInfoScreen/Sources/", alt_mod)
                if cand.is_file():
                    target = cand
                    break
        if not target.is_file():
            err.append(f"InterfaceV2: {relative_path} is missing")
            continue
        target_text = target.read_text(encoding="utf-8")
        for marker in markers:
            if marker not in target_text:
                err.append(f"InterfaceV2: {relative_path} is missing {marker}")

    # One interface per run. Interface 2.0 is decided once at start, like the old interface, and
    # every place that draws it asks that choice: a switch read live is how a glass profile came
    # to be drawn over the old interface, and how an Interface 2.0 profile fell back to Telegram's
    # small round photo. The pass that rewrites the reads refuses leftovers too; this repeats it
    # on the finished tree, after every later pass has had its turn.
    run_switch = tg / "submodules/Display/Source/AorusInterfaceV2Run.swift"
    if not run_switch.is_file() or "public static var isEnabled: Bool" not in run_switch.read_text(encoding="utf-8") or "latchedRunChoice" not in run_switch.read_text(encoding="utf-8"):
        err.append("InterfaceV2: the run's choice (AorusInterfaceV2Run) is missing")
    run_switch_holders = (
        "submodules/Display/Source/AorusInterfaceV2Run.swift",
        "submodules/AorusGramUI/Sources/UI/GlassMorphism/AorusInterfaceV2.swift",
        "submodules/AorusGram/",
    )
    for source in sorted((tg / "submodules").rglob("*.swift")):
        relative = source.relative_to(tg).as_posix()
        if relative.startswith(run_switch_holders):
            continue
        if '"aorusgram_interface_v2"' in source.read_text(encoding="utf-8", errors="ignore"):
            err.append(f"InterfaceV2: {relative} reads the switch live instead of the run's choice")

    # The profile photo under Interface 2.0, and the pills whose letters follow their fill.
    photo_and_contrast_expectations = (
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreen.swift",
            (
                # Whatever collapsed it, the photo is full width again on the next layout, and a
                # wide layout no longer collapses it: landscape keeps the photo open.
                # (13.2 asks peerInfoAvatarExpansionFits instead of comparing the sides.)
                "self.headerNode.updateIsAvatarExpanded(true, transition: transition)",
                "!self.headerNode.avatarListNode.listContainerNode.galleryEntries.isEmpty {",
                "aorusKeepsAvatarExpandedNow",
                # Back from the background the profile is laid out at the size it has.
                "self.aorusForegroundObserver = NotificationCenter.default.addObserver(forName: UIApplication.didBecomeActiveNotification",
                # On a wide screen a profile menu slides over its button to stay on screen.
                "let aorusMenuStaysOnScreen = window.bounds.width > window.bounds.height",
                # The pull is armed only from rest at the top.
                "abs(scrollView.contentOffset.y) < 1.0",
                # The gallery opens and closes onto a square photo, which stays until it is covered.
                "sourceCorners: aorusSquareSource ? .none : .round",
                "crossfadeContent: aorusSquareSource",
                "aorusSquareSource ? Optional(shownEntry) : centralEntry",
            ),
        ),
        # A menu whose source asks for it slides over the source to stay on screen.
        ("submodules/ContextUI/Sources/ContextController.swift", ("var aorusKeepsActionsOnScreen: Bool { get }",)),
        (
            "submodules/TelegramUI/Components/ContextControllerImpl/Sources/ContextControllerExtractedPresentationNode.swift",
            (
                "actionsFrame.origin.y = max(contentTopInset, min(actionsFrame.origin.y, aorusBottomLimit - totalActionsHeight))",
                "if aorusKeepsActionsOnScreen {\n                // AorusGram: a menu taller than the screen opens at its start.\n                defaultScrollY = 0.0",
            ),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift",
            (
                # The open photo fits a wide tablet with its buttons and a strip of the page.
                "expandedAvatarListHeight = min(expandedAvatarListHeight, max(160.0, containerHeight - expandedAvatarControlsHeight - aorusWideHeaderControls))",
                # A phone on its side shows the name and the buttons and no photo, which comes back
                # laid out where it ends and fades in over the turn.
                "expandedAvatarListHeight = navigationHeight + 4.0 + (self.isMyProfile ? -2.0 : 43.0) + bottomInset",
                "let aorusPhotoAlpha: CGFloat = aorusPhotolessHeader && self.isAvatarExpanded ? 0.0 : 1.0",
                "aorusSettle(self.avatarListNode.layer)",
                # The premium cover goes with the photo, so the top of a turned profile is its page.
                "            if backgroundCoverView.alpha != aorusPhotoAlpha {\n",
                # The expanded name is centred with its badges, a bot's verification before it
                # included -- not pushed a badge's width right of the middle.
                "titleExpandedHorizontalOffset = floorToScreenPixels((aorusLeadingBadge - aorusTrailingBadges) * expandedTitleScale / 2.0)",
            ),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift",
            (
                "self.avatarListNode.listContainerNode.aorusShowEntry(entry)",
                # Pulled past the top the photo grows from the top of the screen, never sliding down
                # to show the page above it.
                "aorusStaticAvatar && contentOffset > 0.0 ? contentOffset : contentOffset / 2.0",
                "if !isSettings, !isMediaOnly, forumTopicThreadId == nil, AorusInterfaceV2Run.isEnabled {",
                # The picture flies back under the name and buttons, not clipped to the photo's slot.
                "self.regularContentNode.view.insertSubview(view, aboveSubview: self.avatarClippingNode.view)",
            ),
        ),
        (
            "submodules/PeerAvatarGalleryUI/Sources/PeerAvatarImageGalleryItem.swift",
            (
                # Closing onto the square photo, the gallery's own picture goes with its black.
                "let aorusReturnsUnderProfile = transformedSurfaceFrame != nil && !sourceHasRoundCorners",
                "duration: 0.1 * durationFactor, timingFunction: CAMediaTimingFunctionName.linear.rawValue, removeOnCompletion: false)",
            ),
        ),
        ("submodules/PeerInfoAvatarListNode/Sources/PeerInfoAvatarListNode.swift", ("public func aorusShowEntry(_ entry: AvatarGalleryEntry)",)),
        # The profile's tab strip takes the page's ink and side, handed in by its pane container;
        # every other bar of tabs keeps Telegram's.
        (
            "submodules/TelegramUI/Components/HorizontalTabsComponent/Sources/HorizontalTabsComponent.swift",
            (
                "isDark: component.aorusPageIsDark ?? component.theme.overallDarkAppearance",
                "aorusSelectedAccent: component.aorusPageInk",
                # The gifts tab is drawn at full strength, as the titles beside it.
                "// AorusGram: in full ink and the gifts' own colours, as the titles beside it.\n                    customContent.view?.alpha = 1.0",
            ),
        ),
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoPanes/Sources/PeerInfoPaneContainerNode.swift",
            (
                "aorusPageInk: aorusPlainPanes ? AorusGlassPane.profilePageInk : nil",
                "aorusPageIsDark: aorusPlainPanes ? AorusGlassPane.profilePageIsDark : nil",
                "self.tabsBackgroundContainer.update(size: tabContainerFrame.size, isDark: aorusTabsDark,",
                "aorusPlainPanes ? .init(kind: .clear)",
                "aorusInk: aorusPlainPanes ? AorusGlassPane.profilePageInk : nil)",
            ),
        ),
        ("submodules/Display/Source/AorusLegibleInk.swift", ("func aorusLegible(over fill: UIColor?) -> UIColor",)),
        # A profile's first frame has its page, read from the photo already on the disk.
        (
            "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift",
            ("AorusGlassProfileTint.prepareOpeningPage(for: aorusPeerIdValue, path: path,",),
        ),
        ("submodules/AorusGramUI/Sources/UI/GlassMorphism/AorusGlassProfileTint.swift", ("public static func prepareOpeningPage(for peerId: Int64, path: String,",)),
        # The native palette keeps all its roles, the light grouped page included -- Telegram's
        # grey with white cards, now that blocks outside a profile are cards -- and is recorded
        # for licence screens.
        (
            "submodules/TelegramPresentationData/Sources/PresentationData.swift",
            (
                "AorusAppearanceRecord.record(isDark: theme.overallDarkAppearance, page: theme.list.blocksBackgroundColor,",
            ),
        ),
        ("submodules/TelegramPresentationData/Sources/MakePresentationTheme.swift", ("let aorusNativeLight = AorusInterfaceV2Run.isEnabled && reference == .dayClassic", "reference: aorusNativeLight ? .day : reference", "extendingThemeReference ?? (aorusNativeLight ? themeReference : nil)")),
        ("submodules/Display/Source/AorusAppearanceRecord.swift", ("public enum AorusAppearanceRecord",)),
        (
            "submodules/AorusGram/Sources/Features/Subscription/SubscriptionStyle.swift",
            ("static var background: UIColor { UIColor { _ in look.page } }",),
        ),
        (
            "submodules/AorusGram/Sources/Features/Subscription/ActivateKeyController.swift",
            ("return contentStack.arrangedSubviews + buttonStack.arrangedSubviews",),
        ),
        (
            "submodules/ContactsPeerItem/Sources/ContactsPeerItem.swift",
            ("textColor: item.presentationData.theme.aorusBadgeForegroundColor(over: item.presentationData.theme.list.itemAccentColor), paragraphAlignment: .center)",),
        ),
        ("submodules/TelegramUI/Sources/HashtagChatInputPanelItem.swift", ("aorusBadgeForegroundColor(over: item.presentationData.theme.list.itemAccentColor).cgColor",)),
        ("submodules/ListMessageItem/Sources/ListMessageFileItemNode.swift", ("aorusBadgeForegroundColor(over: item.presentationData.theme.theme.list.itemAccentColor)",)),
        ("submodules/InviteLinksUI/Sources/AdditionalLinkItem.swift", ("aorusIconGlyphColor",)),
        ("submodules/InviteLinksUI/Sources/ItemListInviteLinkItem.swift", ("aorusIconGlyphColor",)),
        ("submodules/InviteLinksUI/Sources/ItemListFolderInviteLinkListItem.swift", ("aorusIconGlyphColor",)),
        ("submodules/BotPaymentsUI/Sources/BotCheckoutControllerNode.swift", ("aorusBadgeForegroundColor(over:",)),
        ("submodules/PremiumUI/Sources/PremiumOptionComponent.swift", ("UIColor.white.aorusLegible(over: component.accentColor)",)),
        ("submodules/TelegramUI/Components/AlertComponent/Sources/AlertComponent.swift", ("aorusBadgeForegroundColor(over: environment.theme.actionSheet.controlAccentColor)",)),
        ("submodules/TelegramPresentationData/Sources/ComponentsThemes.swift", ("contrastColor: presentationTheme.aorusBadgeForegroundColor(over: actionSheet.controlAccentColor)",)),
        # A plugin theme that recolours a fill and not the text on it keeps that text readable.
        ("submodules/TelegramPresentationData/Sources/PresentationData.swift", ("func on(_ fill: UIColor?, _ key: String, _ current: UIColor) -> UIColor? {",)),
        # The light theme under Interface 2.0. The ghost beside a chat's avatar is drawn in the
        # bar's ink rather than in white, and the music capsule in a profile takes the page's side
        # as the ink inside it does. Toasts and the share sheet stay clear glass in both themes:
        # a frosted or tinted pane there is the matte look Interface 2.0 does not have.
        ("submodules/TelegramUI/Sources/ChatInterfaceStateNavigationButtons.swift", ("func aorusGhostIconColor(_ theme: PresentationTheme) -> UIColor {", "ctx.setBlendMode(.clear)")),
        # The ghost beside a chat's avatar is there only while Ghost Mode and its own switch are on,
        # comes and goes animated, and stands for one rule shared with the TelegramCore guards:
        # Ghost Mode, less the chats it turned off while it is in use (docs/ghost-mode.md).
        ("submodules/TelegramUI/Sources/ChatInterfaceStateNavigationButtons.swift", (
            "func aorusGhostChatButtonIsShown() -> Bool {",
            "return !(aorusGhostChatButtonIsShown() && aorusGhostPeerIsExcluded(peerId: peerId))",
        )),
        ("submodules/TelegramUI/Sources/ChatController.swift", (
            "return self.ghostPeerId != nil && aorusGhostChatButtonIsShown()",
            "self.requestNavigationLayout?(transition)",
            "self.avatarLayoutPending = true",
            "func aorusNavigationBarLayout(updateFrame: (UIView, CGRect) -> Void)",
            "updateFrame(self.avatarNode.view, self.avatarFrame)",
            "UserDefaults.standard.set(-1, forKey: overrideKey)",
        )),
        ("submodules/TelegramUI/Sources/Chat/UpdateChatPresentationInterfaceState.swift", (
            "self?.navigationBar?.requestContainerLayout?(transition)",
            "theme: presentationInterfaceState.theme, transition: transition, action:",
        )),
        # 13.1.1's bar measures a node only when its button changes: the ghost's capsule says when
        # its width does, or the avatar is left 40 points to the right, half off the screen.
        ("submodules/Display/Source/NavigationBar.swift", ("public protocol AorusNavigationBarLayoutNode: AnyObject",)),
        ("submodules/TelegramUI/Sources/ChatController.swift", (
            "final class AorusGhostAvatarNavigationNode: ASDisplayNode, AorusNavigationBarResizingNode, AorusGlasslessNavigationNode {",
            "self.aorusNavigationBarLayoutRevision += 1",
        )),
        ("submodules/TelegramUI/Components/NavigationBarNode/Sources/NavigationBarItemContent.swift", ("button.aorusNodeLayoutRevision = (item.customDisplayNode as? AorusNavigationBarResizingNode)?.aorusNavigationBarLayoutRevision",)),
        ("submodules/TelegramUI/Components/NavigationBarComponent/Sources/NavigationBarComponentContent.swift", ("if lhs.aorusNodeLayoutRevision != rhs.aorusNodeLayoutRevision {", "button.aorusNodeLayoutRevision = self.aorusNodeLayoutRevision")),
        ("submodules/TelegramUI/Components/NavigationBarComponent/Sources/NavigationButtonComponent.swift", ("if lhs.aorusNodeLayoutRevision != rhs.aorusNodeLayoutRevision {", "(node as? AorusNavigationBarLayoutNode)?.aorusNavigationBarLayout(updateFrame:")),
        ("submodules/Display/Source/AorusClassicNavigationBar.swift", ("node.aorusLayoutTransition = transition", "(node as? AorusNavigationBarLayoutNode)?.aorusNavigationBarLayout(updateFrame:")),
        ("submodules/TelegramUI/Components/NavigationBarComponent/Sources/NavigationBarContentView.swift", ("aorusNodeLayoutRevision: button.aorusNodeLayoutRevision",)),
        # The ghost fades with the chat's avatar through the profile's expansion, both ways.
        ("submodules/TelegramUI/Sources/Chat/ChatExpansionSource.swift", ("loan.aorusCompanionFollowers = (self.avatarItem?.customDisplayNode as? AorusGhostAvatarNavigationNode)?.expansionFollowers ?? []",)),
        ("submodules/TelegramUI/Components/NavigationExpansionTransition/Sources/NavigationExpansionRendererImpl.swift", (
            "follower.alpha = f.companionContent",
            "add(follower.layer, \"opacity\", frames.map { number($0.companionContent) })",
            "for follower in self.sourceLoan?.aorusCompanionFollowers ?? [] {",
        )),
        # Each guard holds back only what is chosen on the Ghost Mode screen (docs/ghost-mode.md).
        ("submodules/TelegramCore/Sources/State/ManagedLocalInputActivities.swift", ("let aorusGhostActive = AorusProtectedAccess.boolPreference(\"aorusgram_ghost_mode\") && (AorusProtectedAccess.boolPreference(\"aorusgram_ghost_conceal_typing\", default: true)) && !aorusGhostExcluded",)),
        ("submodules/TelegramCore/Sources/State/SynchronizePeerReadState.swift", ("let aorusGhostActive = AorusProtectedAccess.boolPreference(\"aorusgram_ghost_mode\") && (AorusProtectedAccess.boolPreference(\"aorusgram_ghost_conceal_read\", default: true)) && !aorusGhostExcluded",)),
        ("submodules/TelegramCore/Sources/TelegramEngine/Messages/Stories.swift", ("let aorusGhostActive = AorusProtectedAccess.boolPreference(\"aorusgram_ghost_mode\") && (AorusProtectedAccess.boolPreference(\"aorusgram_ghost_conceal_stories\", default: true)) && !aorusGhostExcluded",)),
        ("submodules/TelegramCore/Sources/State/ManagedSynchronizeConsumeMessageContentsOperations.swift", (
            "// AorusGram: ghost mode hides listening",
            "let aorusGhostActive = AorusProtectedAccess.boolPreference(\"aorusgram_ghost_mode\") && (AorusProtectedAccess.boolPreference(\"aorusgram_ghost_conceal_listened\", default: true)) && !aorusGhostExcluded",
        )),
        ("submodules/TelegramCore/Sources/State/ManagedAccountPresence.swift", ("if isOnline && AorusProtectedAccess.boolPreference(\"aorusgram_ghost_mode\") && (AorusProtectedAccess.boolPreference(\"aorusgram_ghost_conceal_online\", default: true)) {",)),
        ("submodules/TelegramUI/Sources/ChatInterfaceStateNavigationButtons.swift", ("guard aorusHidesInChats else {",)),
        # The Wall tab keeps its own still house and springs it when tapped, in both bars, as
        # Telegram's tabs play their icons (docs/tab-bar.md).
        ("submodules/TelegramUI/Components/TabBarComponent/Sources/TabBarComponent.swift", ('tabBarItem.aorusTabIdentifier == "wall" {\n                AorusTabIconBounce.play(imageIconView.layer)',)),
        ("submodules/TabBarUI/Sources/TabBarNode.swift", ('AorusTabIconBounce.play(container.imageNode.imageNode.layer)',)),
        ("submodules/Display/Source/AorusTabBarIdentity.swift", ("public enum AorusTabIconBounce {",)),
        # AorusGram's own screens follow the app's theme as it changes, from the shared context the
        # app hands AorusLiveTheme as its first account context is made (docs/appearance.md).
        ("submodules/TelegramUI/Sources/AccountContext.swift", ("AorusLiveTheme.attach(sharedContext)",)),
        ("submodules/AorusGramUI/Sources/UI/AorusLiveTheme.swift", ("static func follow(_ current: @escaping () -> PresentationTheme?, _ update: @escaping (PresentationData) -> Void) -> AorusLiveThemeSubscription",)),
        ("submodules/UndoUI/Sources/UndoOverlayControllerNode.swift", ("isDark: true,\n                tintColor: GlassBackgroundView.TintColor(kind: .clear),",)),
        (
            "submodules/TelegramUI/Components/ShareScreen/Sources/ShareScreen.swift"
            if (tg / "submodules/TelegramUI/Components/ShareScreen/Sources/ShareScreen.swift").is_file()
            else "submodules/ShareController/Sources/ShareControllerNode.swift",
            ("ResizableSheetComponent",)
            if (tg / "submodules/TelegramUI/Components/ShareScreen/Sources/ShareScreen.swift").is_file()
            else ("let tintColor = GlassBackgroundView.TintColor(kind: .clear)",),
        ),
        # The QR scanner follows the app theme around the camera picture.
        ("submodules/QrCodeUI/Sources/QrCodeScanScreen.swift", ("aorusQrScanIsDark = self.presentationData.theme.overallDarkAppearance", "self.backgroundColor = aorusPage", "isDark: aorusQrScanIsDark,")),
        ("submodules/QrCodeUI/Sources/GlassButtonNode.swift", ("isDark: aorusQrScanIsDark, tintColor: .init(kind: .panel)",)),
        # 13.1's chat -> profile expansion runs from Interface 2.0's pill-less title, its glass rising
        # in, and lends the 2.0 page (the photo behind it, the music capsule) with Telegram's own.
        ("submodules/TelegramUI/Sources/Chat/ChatExpansionSource.swift", ("titleView.aorusExpansionOriginFrame", "loan.aorusGlassRisesIn = titleView.glassPillFrame == nil")),
        ("submodules/TelegramUI/Sources/ChatController.swift", ("titleView.aorusExpansionOriginFrame != nil",)),
        ("submodules/TelegramUI/Components/NavigationExpansionTransition/Sources/ExpansionChoreography.swift", ("glass: g.aorusGlassRisesIn ? min(",)),
        ("submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoExpansionDestination.swift", ("$0.tag == AorusGlassProfileTint.backdropTag",)),
        ("submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreen.swift", ("expansionBackgroundView.backgroundColor = aorusPageColor",)),
        # The photo under 2.0 is the top of the page: it is not lent to the flying circle and arrives
        # with the page, and the chat's avatar fades where it is instead of popping out.
        ("submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreen.swift", ("let path: ExpansionPath = !AorusInterfaceV2Run.isEnabled && peerInfoExpansionPath(",)),
        ("submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoExpansionDestination.swift", ("let aorusPhotoIsPage = AorusInterfaceV2Run.isEnabled && header.isAvatarExpanded", "(aorusPhotoIsPage ? [header.avatarListNode.view] : [])", "avatar: aorusPhotoIsPage ? nil : avatarFrame,")),
        # The page holds still under 2.0: riding the status it came down past its place and back,
        # and a black strip showed above it while it was below.
        ("submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoExpansionDestination.swift", ("pageViews: AorusInterfaceV2Run.isEnabled ? [] :", "pageEdgeViews: AorusInterfaceV2Run.isEnabled ? [] :", "landingViews: AorusInterfaceV2Run.isEnabled ? [] :")),
        # The profile's glass buttons merge when one is stretched into the next.
        ("submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift", ("let container = GlassBackgroundContainerView(spacing: 6.0)", "aorusGlassContainer.contentView.addSubview(buttonNode.view)")),
        ("submodules/TelegramUI/Components/NavigationExpansionTransition/Sources/NavigationExpansionRendererImpl.swift", ("private let aorusFadesUncarriedCompanion = AorusInterfaceV2Run.isEnabled", "if destinationLoan.avatarView == nil, self.aorusFadesUncarriedCompanion,")),
        # The fade under a profile's top bar is the profile's page, not the plain theme white.
        ("submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift", ("isDark: aorusHeaderPageIsDark,\n                            tintColor: GlassBackgroundView.TintColor(kind: .clear)", "self.headerEdgeEffectView.update(content: aorusOverlayPalette ? aorusHeaderPage :")),
    )
    ghost_buttons = tg / "submodules/TelegramUI/Sources/ChatInterfaceStateNavigationButtons.swift"
    if ghost_buttons.is_file() and "let ghostColor = UIColor.white" in ghost_buttons.read_text(encoding="utf-8"):
        err.append("InterfaceV2: the ghost badge is still drawn white, which the light theme shows as white on white")
    for relative_path, markers in photo_and_contrast_expectations:
        target = tg / relative_path
        if not target.is_file() and "PeerInfoPanes/Sources/" in relative_path:
            alt = tg / relative_path.replace("PeerInfoPanes/Sources/", "PeerInfoScreen/Sources/")
            if alt.is_file():
                target = alt
        if not target.is_file():
            err.append(f"InterfaceV2: {relative_path} is missing")
            continue
        target_text = target.read_text(encoding="utf-8")
        for marker in markers:
            if marker not in target_text:
                err.append(f"InterfaceV2: {relative_path} is missing {marker}")
    # The bar of tabs draws the chat list's folders as well; a profile's ink read inside it
    # reached every one of them.
    tabs_component = tg / "submodules/TelegramUI/Components/HorizontalTabsComponent/Sources/HorizontalTabsComponent.swift"
    if tabs_component.is_file() and "UserDefaults" in tabs_component.read_text(encoding="utf-8"):
        err.append("InterfaceV2: HorizontalTabsComponent reads a profile's ink from shared defaults")

    # This checker's own consistency, which has now cost two builds.
    #
    # Neither was a fault in the code. Both were two rules in this file disagreeing about one
    # string: the per-peer ink rule above rejects `aorusGlassProfileTheme` inside a profile pane,
    # because that spelling reads the slot the whole app shares, while the table above went on
    # demanding exactly that spelling in the same three files. A contradiction like that fails
    # every build and passes every test of the code, so it is tested here instead of there.
    aorus_pane_expectations = {
        "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/Panes/PeerInfoMembersPane.swift",
        "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/Panes/PeerInfoGroupsInCommonPaneNode.swift",
        "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/Panes/PeerInfoRecommendedPeersPane.swift",
    }
    for relative_path, markers in interface_v2_expectations:
        if relative_path not in aorus_pane_expectations:
            continue
        for marker in markers:
            if "aorusGlassProfileTheme" in marker:
                err.append(
                    f"InterfaceV2: the expectations table demands {marker!r} in {relative_path}, "
                    "which the per-peer ink rule in this same file rejects"
                )

    undo_build = tg / "submodules" / "UndoUI" / "BUILD"
    if not undo_build.is_file():
        err.append("InterfaceV2: UndoUI BUILD is missing")
    elif "//submodules/TelegramUI/Components/GlassBackgroundComponent" not in undo_build.read_text(encoding="utf-8"):
        err.append("InterfaceV2: UndoUI cannot see GlassBackgroundComponent")

    # Upstream already declares this edge, which is why no pass adds it; checked here so that an
    # upstream bump dropping it fails on this line instead of a hundred lines into swiftc.
    item_list_build = tg / "submodules" / "ItemListUI" / "BUILD"
    if not item_list_build.is_file():
        err.append("InterfaceV2: ItemListUI BUILD is missing")
    elif "//submodules/TelegramUI/Components/GlassBackgroundComponent" not in item_list_build.read_text(encoding="utf-8"):
        err.append("InterfaceV2: ItemListUI cannot see GlassBackgroundComponent")

    if formatting_toolbar.is_file():
        toolbar_text = formatting_toolbar.read_text(encoding="utf-8")
        if 'aorusgram_feature_glass_ui' not in toolbar_text:
            err.append("GlassEffects: formatting toolbar ignores the setting")
        if "@AppStorage" in toolbar_text:
            err.append("GlassEffects: formatting toolbar uses iOS 14-only AppStorage")

    performance_hud = tg / "submodules" / "AorusGramUI" / "Sources" / "Features" / "UI" / "AorusPerformanceHUDManager.swift"
    if not performance_hud.is_file() or "updateGlassAppearance(enabled: settings.glassUI)" not in performance_hud.read_text(encoding="utf-8"):
        err.append("GlassEffects: performance HUD ignores the setting")

    # Files are imported into the app container before Telegram's stock bookmark and
    # metadata pipeline sees them. The old coordinator rewrite remains forbidden: it
    # bookmarked a coordinator-presented URL and silently lost uploads.
    document_picker = tg / "submodules" / "LegacyMediaPickerUI" / "Sources" / "LegacyICloudFilePicker.swift"
    if not document_picker.is_file():
        err.append("DocumentPicker: LegacyICloudFilePicker.swift is missing")
    else:
        document_picker_text = document_picker.read_text(encoding="utf-8")
        if "AorusGram: copy mode" not in document_picker_text:
            err.append("DocumentPicker: default picker copy mode was not integrated")
        if "case .default:\n            return .open" in document_picker_text:
            err.append("DocumentPicker: default picker still opens security-scoped URLs in place")

    document_resources = tg / "submodules" / "ICloudResources" / "Sources" / "ICloudResources.swift"
    document_resources_text = document_resources.read_text(encoding="utf-8") if document_resources.is_file() else ""
    for regression_marker in (
        "AorusGram: coordinate user-selected documents through Files providers",
        "descriptionWithUrl(accessIntent.url)",
    ):
        if regression_marker in document_resources_text:
            err.append(f"DocumentPicker: coordinator rewrite is back — it breaks uploads ({regression_marker})")
    for marker in (
        "AorusGram: picked documents are local copies",
        "AorusGram: local copies have no security scope",
    ):
        if marker not in document_resources_text:
            err.append(f"DocumentPicker: local-copy support is missing ({marker})")

    notification_sound = tg / "submodules" / "NotificationSoundSelectionUI" / "Sources" / "NotificationSoundSelection.swift"
    if not notification_sound.is_file():
        err.append("DocumentPicker: NotificationSoundSelection.swift is missing")
    elif "AorusGram: the picker returns a local copy" not in notification_sound.read_text(encoding="utf-8"):
        err.append("DocumentPicker: notification sound local-copy support was not integrated")

    document_size_gate_marker = "AorusGram: let Telegram validate the selected document size"
    document_size_gate_files = (
        tg / "submodules" / "TelegramUI" / "Sources" / "ChatControllerOpenAttachmentMenu.swift",
        tg / "submodules" / "TelegramUI" / "Components" / "Stories" / "StoryContainerScreen" / "Sources" / "StoryItemSetContainerViewSendMessage.swift",
    )
    for document_size_gate_file in document_size_gate_files:
        document_size_gate_text = document_size_gate_file.read_text(encoding="utf-8") if document_size_gate_file.is_file() else ""
        if document_size_gate_marker not in document_size_gate_text:
            err.append(f"DocumentPicker: local file-size gate remains in {document_size_gate_file.name}")
        if "item.fileSize > Int64(premiumLimits.maxUploadFileParts)" in document_size_gate_text:
            err.append(f"DocumentPicker: premium file-size check remains in {document_size_gate_file.name}")
        if "let (accountPeer, limits, premiumLimits) = result" in document_size_gate_text:
            err.append(f"DocumentPicker: removed file-size gate left unused limit bindings in {document_size_gate_file.name}")

    # AorusAI: the request contract, the module boundary and the nested message menu
    # are all load-bearing and all silently breakable, so pin them here.
    ai_core_dir = tg / "submodules" / "AorusGram" / "Sources" / "Features" / "AI"
    ai_ui = tg / "submodules" / "AorusGramUI" / "Sources" / "Features" / "AI" / "AorusAIControllers.swift"
    ai_design = tg / "submodules" / "AorusGramUI" / "Sources" / "Features" / "AI" / "AorusAIDesign.swift"
    ai_design_text = ai_design.read_text(encoding="utf-8") if ai_design.is_file() else ""
    ai_context_menu = tg / "submodules" / "AorusGramUI" / "Sources" / "Features" / "AI" / "AorusAIMessageContextMenu.swift"
    ai_context_menu_text = ai_context_menu.read_text(encoding="utf-8") if ai_context_menu.is_file() else ""
    ai_models = ai_core_dir / "AorusAIModels.swift"
    ai_client = ai_core_dir / "AorusAIClient.swift"

    if not ai_models.is_file():
        err.append("AorusAI: missing submodules/AorusGram/Sources/Features/AI/AorusAIModels.swift")
    else:
        models_text = ai_models.read_text(encoding="utf-8")
        # §2 of the backend contract: the body is exactly {model, stream, messages}.
        for required_key in ('public var model: String', 'public var stream: Bool', 'public var messages: [Message]'):
            if required_key not in models_text:
                err.append(f"AorusAI: agent payload lost {required_key}")
        if "AorusAIAgentPayload(history:" not in models_text and "init(history:" not in models_text:
            err.append("AorusAI: agent payload lost its history-budgeting initializer")

    if not ai_client.is_file():
        err.append("AorusAI: missing submodules/AorusGram/Sources/Features/AI/AorusAIClient.swift")

    for ai_core_file in sorted(ai_core_dir.glob("*.swift")) if ai_core_dir.is_dir() else []:
        core_text = ai_core_file.read_text(encoding="utf-8")
        # aorusL lives in AorusGramUI; the core files are typechecked standalone in the
        # preflight above, so a call here breaks CI before Bazel even starts.
        if "aorusL(" in core_text or "aorusAILocalized(" in core_text:
            err.append(f"AorusAI: {ai_core_file.name} calls the AorusGramUI localizer from the core module")
        # Invented request fields were the original structural defect: the backend
        # documents no conversation_id / protocol / input / history keys.
        for forbidden_key in ('"conversation_id"', '"protocol"', '"input"', '"history"'):
            if forbidden_key in core_text:
                err.append(f"AorusAI: {ai_core_file.name} still serializes {forbidden_key}")

    for ai_source in ([ai_ui, ai_design, ai_context_menu] + (sorted(ai_core_dir.glob("*.swift")) if ai_core_dir.is_dir() else [])):
        if not ai_source.is_file():
            continue
        if "debugDisplayTitle" in ai_source.read_text(encoding="utf-8"):
            err.append(f"AorusAI: {ai_source.name} shows a debug peer description to the user")

    if not ai_ui.is_file():
        err.append("AorusAI: missing submodules/AorusGramUI/Sources/Features/AI/AorusAIControllers.swift")
    else:
        ai_ui_text = ai_ui.read_text(encoding="utf-8")
        for exported in ("public func aorusAIMessageMenuTitle()", "public func aorusAIMessageMenuIconName()", "public func aorusAIPresentMessageActions("):
            if exported not in ai_ui_text + ai_design_text + ai_context_menu_text:
                err.append(f"AorusAI: message menu export missing — {exported}")
        # Presenting on a NavigationController is preconditionFailure() in Display, and
        # the reported crash was exactly that. Every UIKit modal raised from a menu
        # action has to go through the window's root controller instead.
        if "navigationController.present(" in ai_ui_text or "navigationController.present(" in ai_design_text:
            err.append("AorusAI: a UIKit modal is presented on the navigation controller (Display traps there)")

    if not ai_design.is_file():
        err.append("AorusAI: missing submodules/AorusGramUI/Sources/Features/AI/AorusAIDesign.swift")
    else:
        # The bespoke sheet is gone: the message actions are a native context menu level.
        for removed in (
            "AorusAIActionSheetController",
            "aorusAIPresentMessageActions(",
        ):
            if removed in ai_design_text:
                err.append(f"AorusAI: the replaced action sheet is still present — {removed}")
        # A literal colour here is a colour that ignores the theme the user chose.
        strays = re.findall(r"UIColor\(rgb: 0x[0-9A-Fa-f]+\)", ai_design_text)
        if strays:
            err.append(f"AorusAI: the palette must come from the theme, found {strays[0]}")
        if "list.itemAccentColor" not in ai_design_text:
            err.append("AorusAI: the accent must be the theme's own itemAccentColor")
        # A card has to be opaque. Interface 2.0 hands `itemBlocksBackgroundColor` out as a
        # 1/255 marker for the settings lists to find their cards by, and nothing draws
        # glass behind an AorusAI surface — taken at face value it made every card
        # invisible and let the composer show through the share sheet.
        if "AorusAIPalette.opaque(list.itemBlocksBackgroundColor" not in ai_design_text:
            err.append("AorusAI: the card colour is used without checking that it is opaque")
        # And a bare control's plate is a mixed colour, not a wash: over a card that is
        # itself translucent, a wash has no defined result.
        if "static func mix(" not in ai_design_text or "controlFill: AorusAIPalette.mix(" not in ai_design_text:
            err.append("AorusAI: the control plate is no longer an opaque mixed colour")
        # The chat shows ONE line for a turn's work — the phase being worked on, with the
        # highlight crossing it, or what the turn cost. The trail itself is a sheet. An
        # inline trail that folds out changes a chat row's height under the reader.
        for marker in (
            "private final class PhaseLabel",
            'sweep.add(animation, forKey: "aorusPhaseSweep")',
            "public var onOpen: (() -> Void)?",
            "renderedText != text",
        ):
            if marker not in ai_design_text:
                err.append(f"AorusAI: the work-trail line is missing {marker}")
        if "stack.addArrangedSubview(BranchRow(" in ai_design_text:
            err.append("AorusAI: the work trail is drawn inline again instead of in its sheet")

    # The trail itself: a half-screen sheet of the same kind the companion menu uses.
    ai_trail = tg / "submodules" / "AorusGramUI" / "Sources" / "Features" / "AI" / "AorusAIWorkTrailSheet.swift"
    if not ai_trail.is_file():
        err.append("AorusAI: missing submodules/AorusGramUI/Sources/Features/AI/AorusAIWorkTrailSheet.swift")
    else:
        ai_trail_text = ai_trail.read_text(encoding="utf-8", errors="replace")
        for marker in (
            "public func aorusAIPresentWorkTrail(",
            # Same sheet family as the AI companion menu, not a second invention.
            ".detents = [.medium(), .large()]",
            "prefersGrabberVisible = true",
            # A finished task is a checkmark; the running one turns.
            'systemName: "checkmark"',
            "spinner.setSpinning(isActive)",
            # Its files hang off it as a branch, drawn by the one branch drawing there is.
            "AorusAIWorkTrailView.BranchRow(",
            # A task that touched nothing does not react at all.
            "guard !renderableFiles(index).isEmpty else { return }",
        ):
            if marker not in ai_trail_text:
                err.append(f"AorusAI: the work-trail sheet is missing {marker}")

    # Handles are drawn as people, inline, wherever they appear.
    ai_mention = tg / "submodules" / "AorusGramUI" / "Sources" / "Features" / "AI" / "AorusAIMention.swift"
    if not ai_mention.is_file():
        err.append("AorusAI: missing submodules/AorusGramUI/Sources/Features/AI/AorusAIMention.swift")
    if ai_ui.is_file() and "AorusAIMentionRenderer.map(entities:" not in ai_ui_text:
        err.append("AorusAI: message bodies no longer draw their mentions inline")
    if ai_mention.is_file():
        ai_mention_text = ai_mention.read_text(encoding="utf-8")
        # Two rules the composer's input depends on, and they pull against each other:
        # a handle still being written must stay letters so a longer name can be finished,
        # and a finished pill must go in one press of backspace. Both are easy to lose to
        # a "simplification" that keeps the screen looking identical until someone types.
        if "static func handleBeingTyped(" not in ai_mention_text:
            err.append("AorusAI: a handle being typed is no longer held back from becoming a pill")
        if "override func deleteBackward()" not in ai_mention_text or "onDeleteBackward" not in ai_mention_text:
            err.append("AorusAI: a mention pill no longer deletes in one press")
        if "func mentionRun(endingAt" not in ai_mention_text:
            err.append("AorusAI: the pill-under-the-caret lookup is gone")
    if ai_ui.is_file():
        for marker, message in (
            ("private func updateTypingHandle(", "AorusAI: the composer no longer tracks the handle being typed"),
            ("private func deleteMentionBeforeCaret(", "AorusAI: the composer no longer deletes a pill whole"),
            ("func refreshMentionStyling(", "AorusAI: moving the caret no longer finishes a handle"),
            # The share sheet's avatar draws through the same cache as the pills in the
            # thread. An AvatarNode needs a peer and a size at once, and this sheet learns
            # them at different times — that mismatch is what left a grey monogram beside a
            # message whose pill was showing the same peer's photo.
            ("private func refreshAvatar()", "AorusAI: the share sheet no longer draws its avatar through the mention cache"),
            ("AorusAIMentionAvatarCache.shared.image(for: mention", "AorusAI: the share sheet's avatar is not asking the cache for a picture"),
            # A hidden glass bar of Telegram's still shows its back capsule, a second arrow
            # over the screen's own: Interface 2.0 builds no bar at all.
            ("super.init(navigationBarPresentationData: AorusOldInterface.isEnabled ? aorusAINavigationBarPresentationData(presentationData) : nil)", "AorusAI: a hidden Telegram bar draws a second back arrow"),
            # Native clear Liquid Glass through Telegram's GlassBackgroundView (luminance-clamped
            # and gently tinted darker so scrolling text never turns capsules white), with the old
            # interface staying non-glass.
            ("GlassBackgroundView(frame: CGRect(), aorusUsesNativeAppearance: !AorusOldInterface.isEnabled)", "AorusAI: glass must use native GlassBackgroundView when not in old interface"),
            ("GlassBackgroundView.TintColor(kind: .custom(style: .clear, color: tint))", "AorusAI: glass must keep clear Liquid Glass style with darkened tint"),
            ("self.glassView = AorusOldInterface.isEnabled ? nil : AorusAIGlassView(interactive: true)", "AorusAI: centered header capsule must be interactive native glass"),
            ("glassView.contentView.addSubview(titleLabel)", "AorusAI: centered header labels must sit inside glassView.contentView"),
            ("private func layoutClassicTitle(hasStatus: Bool, transition: ComponentTransition)", "AorusAI: the old interface's title sits in a capsule"),
            ("private func updateClassicLayout(size: CGSize, panel: BlurredBackgroundView, transition: ContainedViewLayoutTransition)", "AorusAI: the old interface's composer is not 12.0's input panel"),
            ("composer.classicPanelExtension = max(0.0, layout.size.height - composerFrame.maxY)", "AorusAI: the old interface's input panel stops short of the screen's edge"),
            ("classicRing.image = PresentationResourcesChat.chatHistoryNavigationButtonBackground(theme)", "AorusAI: the old interface's scroll button is not 12.0's"),
            ("bubble.backgroundColor = isUser && bubbleGlass == nil ? palette.controlFill : .clear", "AorusAI: the old interface's own turn is drawn in glass"),
            ("topBlurView.isHidden = AorusOldInterface.isEnabled", "AorusAI: the old interface draws the newer scroll edges"),
            ("private func aorusAIPresentDialog(", "AorusAI: the old interface asks in UIKit's glass dialogs"),
            # The bubble's pane is laid out in the bubble's own pass, where its size is final: from
            # the cell it took the previous pass's size, half a pane under a message just sent.
            ("bubble.onLayout = { [weak self] size in", "AorusAI: a sent message's pane is sized from the layout before"),
            ("private func updatePresentationData(_ presentationData: PresentationData) {", "AorusAI: the screens keep the theme they opened with"),
            ("presentationDataDisposable.set((context.sharedContext.presentationData", "AorusAI: the screens do not follow a theme change"),
        ):
            if marker not in ai_ui_text:
                err.append(message)
        if ai_ui_text.count("private func updatePresentationData(_ presentationData: PresentationData) {") != 2:
            err.append("AorusAI: the list and the conversation must both follow a theme change")
        # The message tools: the user's message held into Telegram's own menu, edited in place
        # or selected; the row under an answer with copy, the PDF and the menu that reads
        # aloud and retries; and a greeting drawn from the pool, by the first name.
        ai_dir = ai_ui.parent
        ai_tools_text = ai_ui_text
        for name in ("AorusAIMessageMenus.swift", "AorusAIReadAloud.swift", "AorusAIConversationShare.swift", "AorusAIGreetings.swift"):
            path = ai_dir / name
            if not path.is_file():
                err.append(f"AorusAI: missing {name}")
            else:
                ai_tools_text += path.read_text(encoding="utf-8")
        for marker, message in (
            ("source: .extracted(AorusAIExtractedBubbleSource(container: container))", "AorusAI: the user's message does not lift into Telegram's menu"),
            ("AorusAIContextMenuItems.header(AorusAIMessageTime.title(for: message.createdAt))", "AorusAI: a message's menu does not say when it was sent"),
            ("private func commitEdit() {", "AorusAI: an edited message is not sent in place of the original"),
            ("final class AorusAIEditOverlayView: UIView {", "AorusAI: editing has no cover with its title and cross"),
            ("func beginTextSelection() {", "AorusAI: the user's message cannot be selected"),
            ("source: .reference(AorusAIReferenceSource(view: sourceView))", "AorusAI: an answer's \"more\" menu is missing"),
            ("final class AorusAIReadAloudController: NSObject, AVSpeechSynthesizerDelegate {", "AorusAI: answers cannot be read aloud"),
            ("enum AorusAIConversationPDF {", "AorusAI: a conversation cannot be shared as a PDF"),
            ("sheet.largestUndimmedDetentIdentifier = .medium", "AorusAI: the share sheet dims the slide above it"),
            ("listHeader.setDisplayName(name)", "AorusAI: the greeting does not know the user's name"),
            ("greeting.text(name: displayName)", "AorusAI: the greeting is not drawn from the pool"),
        ):
            if marker not in ai_tools_text:
                err.append(message)

    if not ai_context_menu.is_file():
        err.append("AorusAI: missing submodules/AorusGramUI/Sources/Features/AI/AorusAIMessageContextMenu.swift")
    else:
        # One native page sheet owns all categories. It must switch content in place;
        # ContextUI push levels are forbidden because they overlap on compact hosts.
        #
        # `UIVisualEffectView` used to be on this list. It was standing in for "a native
        # sheet with a material behind it", but the material of a page sheet is drawn by
        # UIKit — the only effect view in the file was a property that was never added to
        # the hierarchy, so the marker was guarding dead code and failed the build the
        # moment that code was removed. `modalPresentationStyle = .pageSheet` asserts the
        # same thing about the real construction.
        # The category selector keeps the system's own indicator. `selectedSegmentTintColor`
        # replaces it with a flat rectangle, and every colour this palette can offer for it
        # is a page or card surface — which is what made the selected tab impossible to find
        # once the card colour was made opaque for the share sheet.
        # Matched as an assignment, not as a mention: the source explains in a comment why
        # this property is left alone, and a substring check would fail on that comment.
        if ".selectedSegmentTintColor =" in ai_context_menu_text:
            err.append("AorusAI: the category selector paints over the system's selection indicator")
        # It is put on screen by AorusAISheetLayout, shared with the work trail: the system's page
        # sheet in portrait; opened in landscape, AorusAILandscapeSheet across the whole screen
        # from edge to edge at three quarters of its height. A system sheet in landscape either
        # covers the whole screen or is laid out in the safe area, its corners cut by the screen.
        for marker in (
            "UISegmentedControl",
            "UITableViewDataSource",
            "AorusAISheetLayout.present(controller, from: presenter, configureSheet:",
            "AorusAISheetLayout.change(for: self, from: appliedCompactHeight)",
            "AorusAIMessageMenu.run(",
        ):
            if marker not in ai_context_menu_text:
                err.append(f"AorusAI: single-sheet message actions lost {marker}")
        ai_work_trail = tg / "submodules" / "AorusGramUI" / "Sources" / "Features" / "AI" / "AorusAIWorkTrailSheet.swift"
        ai_work_trail_text = ai_work_trail.read_text(encoding="utf-8") if ai_work_trail.is_file() else ""
        for marker in (
            "enum AorusAISheetLayout {",
            "AorusAILandscapeSheet.present(controller, from: presenter)",
            "enum AorusAILandscapeSheet {",
            "return CGRect(x: 0.0, y: bounds.height - height, width: bounds.width, height: height)",
            "presentedView.layer.maskedCorners = [.layerMinXMinYCorner, .layerMaxXMinYCorner]",
            "floor(context.maximumDetentValue * 0.74)",
            "AorusAISheetLayout.present(controller, from: presenter, configureSheet:",
        ):
            if marker not in ai_work_trail_text:
                err.append(f"AorusAI: the sheets' landscape layout lost {marker}")
        if "prefersEdgeAttachedInCompactHeight = false" in ai_work_trail_text + ai_context_menu_text or "widthFollowsPreferredContentSizeWhenEdgeAttached = true" in ai_work_trail_text + ai_context_menu_text:
            err.append("AorusAI: a system sheet is stretched across landscape again, which covers the screen or cuts its corners")
        if "pushItems(" in ai_context_menu_text:
            err.append("AorusAI: message actions brought back overlapping ContextUI push levels")

    ai_ui_build = tg / "submodules" / "AorusGramUI" / "BUILD"
    if ai_ui_build.is_file():
        ai_ui_build_text = ai_ui_build.read_text(encoding="utf-8")
        if "//submodules/LocalizedPeerData:LocalizedPeerData" not in ai_ui_build_text:
            err.append("AorusAI: AorusGramUI BUILD is missing LocalizedPeerData (peer display titles)")
        # The native menu items are ContextUI types; without the dep the module does not
        # compile, and the failure is 50 minutes into the build.
        if "//submodules/ContextUI:ContextUI" not in ai_ui_build_text:
            err.append("AorusAI: AorusGramUI BUILD is missing ContextUI (the native message menu)")

    # Edit History: versions are kept apart from the message and shown on their own screen;
    # nothing writes a history into a message's text any more. One-time round videos show
    # their picture while they play in the chat and can be saved from their menu.
    edit_state_text = _update_replay_text(tg)
    if edit_state_text:
        if "AorusEditHistory.capture(transaction: transaction, basePath: mediaBox.basePath" not in edit_state_text:
            err.append("EditHistory: edits are not captured into the store")
        if "rebuild the FULL edit history" in edit_state_text or "aorusHistPattern" in edit_state_text:
            err.append("EditHistory: the history is still written into message texts")
    for relative, markers in (
        ("submodules/TelegramCore/Sources/AorusEditHistory.swift", ("public static func migrateLegacy(postbox: Postbox)", "!newEdit.isHidden")),
        ("submodules/TelegramUI/Sources/AorusEditHistoryScreen.swift", ("public final class AorusEditHistoryChatContents", "public func openAorusEditHistory(")),
        ("submodules/TelegramUI/Sources/ChatInterfaceStateContextMenus.swift", ("// AorusGram: edit history v1", "let aorusHistory = aorusContents as? AorusEditHistoryChatContents", "// AorusGram: one-time media unlocked v1", "(!message.containsSecretMedia || aorusOneTimeUnlocked(message)) && !isCopyProtected", "(!message.containsSecretMedia || aorusOneTimeUnlocked(message)) && !isAction")),
        ("submodules/TelegramUI/Sources/ChatHistoryListNode.swift", ("AorusGram: a one-time item playing in the chat is the playing message.",)),
        ("submodules/TelegramUI/Components/Chat/ChatMessageInstantVideoBubbleContentNode/Sources/ChatMessageInstantVideoBubbleContentNode.swift", ("(aorusOneTimeInChat && item.associatedData.currentlyPlayingMessageId == item.message.index)",)),
        ("submodules/TelegramCore/Sources/AorusAntiSearch.swift", ("sourceMessage.minAutoremoveOrClearTimeout == viewOnceTimeout",)),
        ("submodules/TelegramUI/Sources/ChatControllerForwardMessages.swift", ("// AorusGram: hide-name forward default v2", "let aorusHideNames = aorusTakeHideNamesRequest()")),
        ("submodules/TelegramUI/Sources/ChatControllerContentData.swift", ("customChatContents as? AorusEditHistoryChatContents",)),
        ("submodules/TelegramUI/Sources/AppDelegate.swift", ("AorusEditHistory.migrateLegacy(postbox: context.context.account.postbox)",)),
        ("submodules/TelegramUI/Components/Chat/ChatMessageInteractiveInstantVideoNode/Sources/ChatMessageInteractiveInstantVideoNode.swift", ("|| item.associatedData.isStandalone || aorusOneTimeInChat {",)),
    ):
        path = tg / relative
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        for marker in markers:
            if marker not in text:
                err.append(f"EditHistory/OneTimeRound: {relative} is missing {marker!r}")

    ai_menu_host = tg / "submodules" / "TelegramUI" / "Sources" / "ChatInterfaceStateContextMenus.swift"
    if not ai_menu_host.is_file():
        err.append("AorusAI: missing ChatInterfaceStateContextMenus.swift")
    else:
        ai_menu_text = ai_menu_host.read_text(encoding="utf-8")
        if "// AorusGram: AorusAI message action v8" not in ai_menu_text:
            err.append("AorusAI: single-sheet message menu hand-off (v8) was not integrated")
        for legacy in ("v1", "v2", "v3", "v4", "v5", "v6", "v7"):
            if f"// AorusGram: AorusAI message action {legacy}" in ai_menu_text:
                err.append(f"AorusAI: legacy message action ({legacy}) is still present")
        for removed in ("aorusAIOpenMessageActions", "aorusAIMessageMenuSections()"):
            if removed in ai_menu_text:
                err.append(f"AorusAI: message menu still calls the removed {removed}")
        # The generated block, bounded by its sentinel and the native anchor it precedes.
        # Everything below is asserted inside it: the file's own native menu code also
        # pushes levels, and those must not be touched.
        ai_menu_index = ai_menu_text.find("// AorusGram: AorusAI message action v8")
        if ai_menu_index >= 0:
            ai_menu_end = ai_menu_text.find("if !isReplyThreadHead, (!data.messageActions.options", ai_menu_index)
            ai_menu_block = ai_menu_text[ai_menu_index:ai_menu_end if ai_menu_end > ai_menu_index else ai_menu_index + 6000]
            # The old menu must be fully gone before the sheet appears. This exact order is
            # what prevents the two extracted panels shown in the regression screenshot.
            if "c?.dismiss(completion:" not in ai_menu_block:
                err.append("AorusAI: message menu row does not dismiss ContextUI before presenting the sheet")
            if ai_menu_block.count("aorusAIPresentMessageActions(") != 1:
                err.append("AorusAI: message menu row does not present the single sheet exactly once")
            if "pushItems(" in ai_menu_block:
                err.append("AorusAI: message menu row still pushes an overlapping ContextUI level")
            # Icons have to be native bundle assets tinted like every other row; SF Symbols
            # went through withTintColor and rendered black inside the menu.
            if "UIImage(systemName:" in ai_menu_block or "withTintColor" in ai_menu_block:
                err.append("AorusAI: message menu icons must be tinted bundle images, not SF Symbols")
            if "generateTintedImage(image: UIImage(bundleImageName:" not in ai_menu_block:
                err.append("AorusAI: message menu icons are not tinted through generateTintedImage")
            if "aorusAIMessageMenuIconName()" not in ai_menu_block:
                err.append("AorusAI: message menu row does not use the native AorusAI bundle icon")

    # The message menu ends as Telegram ends it -- Delete, one separator, Select -- with every
    # AorusGram row in one group above it, Hide Name under Forward and plugin rows last.
    menu_host = tg / "submodules" / "TelegramUI" / "Sources" / "ChatInterfaceStateContextMenus.swift"
    if menu_host.is_file():
        menu_text = menu_host.read_text(encoding="utf-8")
        group_markers = (
            "        // AorusGram: wall post actions\n",
            "        // AorusGram: AorusAI message action v8\n",
            "        // AorusGram: edit locally v3\n",
            "        // AorusGram: edit history v1\n",
            "        // AorusGram: media metadata v1\n",
            "        // AorusGram: user messages v1\n",
            "        // AorusGram plugins: declarative context actions\n",
        )
        positions = [menu_text.find(marker) for marker in group_markers]
        group_end = menu_text.find("        if let aorusWallContents {\n")
        reply = menu_text.find("Conversation_ContextMenuReply, icon:")
        forward = menu_text.find("        if data.messageActions.options.contains(.forward) {\n            if !isCopyProtected {\n")
        hide_name = menu_text.find("        // AorusGram: hide-name forward v1\n")
        if min(positions) < 0 or group_end < 0 or reply < 0 or forward < 0 or hide_name < 0:
            err.append("MessageMenu: a row of the message menu is missing")
        else:
            if positions != sorted(positions) or positions[-1] > group_end:
                err.append("MessageMenu: AorusGram rows are not in one ordered group above Delete")
            if min(positions) < reply:
                err.append("MessageMenu: an AorusGram row stands above Reply")
            if "actions.append(.separator)" in menu_text[positions[0]:group_end]:
                err.append("MessageMenu: an AorusGram row adds a separator of its own")
            if not forward < hide_name < menu_text.find("Conversation_ContextMenuReport, icon:", forward):
                err.append("MessageMenu: Hide Name does not follow Forward")
            metadata = menu_text[positions[4]:positions[5]]
            if "c?.dismiss(completion:" not in metadata or "asyncAfter" in metadata:
                err.append("MessageMenu: Metadata opens before the menu is gone")

    # Poll results seen before voting: Telegram's own results, faint, until the vote is in.
    poll_bubble = tg / "submodules/TelegramUI/Components/Chat/ChatMessagePollBubbleContentNode/Sources/ChatMessagePollBubbleContentNode.swift"
    if not poll_bubble.is_file():
        err.append("PollPreview: missing ChatMessagePollBubbleContentNode.swift")
    else:
        poll_text = poll_bubble.read_text(encoding="utf-8")
        for marker in (
            "var aorusPreviewPressed: (() -> Void)?",
            "isPreview: aorusPreview)",
            "AorusPollResultsStore.shared.preview(for: poll)",
            "!poll.hideResultsUntilClose",
            "optionResult?.isPreview == true ? ChatMessagePollOptionNode.aorusPreviewAlpha : 1.0",
        ):
            if marker not in poll_text:
                err.append(f"PollPreview: poll bubble is missing {marker!r}")
    # The counts a poll comes with before this account votes are kept as every poll update is
    # applied; without that, each refresh of the poll takes them away again.
    poll_store = tg / "submodules/TelegramCore/Sources/AorusPollResultsStore.swift"
    if not poll_store.is_file() or "public func preview(for poll: TelegramMediaPoll)" not in poll_store.read_text(encoding="utf-8"):
        err.append("PollPreview: TelegramCore is missing AorusPollResultsStore")
    if "AorusPollResultsStore.shared.record(pollId: pollId" not in _update_replay_text(tg):
        err.append("PollPreview: poll updates are applied without keeping their counts")

    # Fake gifts: a gift bought for oneself upgrades from its Saved Messages card, and an
    # upgrade draws a number from the copies issued instead of always the last one.
    gift_view = tg / "submodules/TelegramUI/Components/Gifts/GiftViewScreen/Sources/GiftViewScreen.swift"
    if not gift_view.is_file() or "AorusFakeGiftsStore.savedMessagesGift(" not in gift_view.read_text(encoding="utf-8"):
        err.append("FakeGifts: Saved Messages gift cards cannot upgrade local gifts")
    gift_store = tg / "submodules/TelegramCore/Sources/AorusFakeGiftsStore.swift"
    gift_store_text = gift_store.read_text(encoding="utf-8") if gift_store.is_file() else ""
    for marker in (
        "public static func savedMessagesGift(",
        "AorusFakeGiftsStore.recordLocalUpgrade(",
        "var number = Int32.random(in: 1 ... issued)",
    ):
        if marker not in gift_store_text:
            err.append(f"FakeGifts: gift store is missing {marker!r}")

    # Plugin appearance: every key the catalogue accepts is drawn by Telegram's code. A key the
    # check takes but nothing reads is a plugin told its look applied when it did not.
    appearance_core = here.parent / "AorusGram" / "Sources" / "Features" / "Plugins" / "AorusPluginAppearance.swift"
    presentation_data = tg / "submodules/TelegramPresentationData/Sources/PresentationData.swift"
    glass_component = tg / "submodules/TelegramUI/Components/GlassBackgroundComponent/Sources/GlassBackgroundComponent.swift"
    # The glass keys are read and drawn by the style every pane of glass is laid out with: one
    # engine in Display, under the glass module, the menus and the action sheet alike.
    glass_style = tg / "submodules/Display/Source/AorusGlassStyle.swift"
    display_values = tg / "submodules/Display/Source/AorusPluginAppearanceValues.swift"
    settings_resources = tg / "submodules/TelegramPresentationData/Sources/Resources/PresentationResourcesSettings.swift"
    profile_header = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderNode.swift"
    # Names and titles over group messages are drawn by the bubble's own layout.
    bubble_node = tg / "submodules/TelegramUI/Components/Chat/ChatMessageBubbleItemNode/Sources/ChatMessageBubbleItemNode.swift"
    # Message text is set where Telegram builds a chat's fonts.
    chat_presentation = tg / "submodules/TelegramPresentationData/Sources/ChatPresentationData.swift"
    if not appearance_core.is_file() or not display_values.is_file() or not glass_style.is_file():
        err.append("PluginAppearance: the appearance catalogue, its reader or the glass style is missing")
    else:
        import re as _re_look
        core_text = appearance_core.read_text(encoding="utf-8")
        drawn = "".join(
            path.read_text(encoding="utf-8")
            for path in (presentation_data, glass_component, glass_style, settings_resources, profile_header, bubble_node, chat_presentation, tg / "submodules/TelegramStringFormatting/Sources/PresenceStrings.swift", tg / "submodules/TelegramUI/Components/Chat/ChatMessageDateAndStatusNode/Sources/ChatMessageDateAndStatusNode.swift", tg / "submodules/Display/Source/AorusMessageDetails.swift")
        )
        if "aorusApplyPluginAppearance(aorusApplyAmoledTheme(theme))" not in drawn or "aorusApplyPluginAppearance(aorusApplyAmoledTheme(themeValue))" not in drawn:
            err.append("PluginAppearance: the theme is built without the plugin look")
        if "aorusgram.pluginAppearanceChanged" not in drawn:
            err.append("PluginAppearance: a changed look does not rebuild the theme")
        # The person's own look from Message Settings is laid over the plugins' in the one
        # table everything reads.
        display_text = display_values.read_text(encoding="utf-8")
        if 'messageLookKey = "aorusgram_message_look"' not in display_text or "values.merge(own" not in display_text:
            err.append("PluginAppearance: the look set in Message Settings is not read")
        if 'defaultsKey = "aorusgram_message_look"' not in core_text:
            err.append("PluginAppearance: Message Settings and the drawing code keep the look under different keys")
        if 'defaultsKey = "aorusgram_glass_look"' not in core_text or 'Notification.Name("aorusgram.glassLookChanged")' not in core_text:
            err.append("PluginAppearance: Bubble Settings and the drawing code keep the glass under different keys")
        for name in _re_look.findall(r'Key\("([^"]+)"', core_text):
            if "\\(side)" in name:
                tail = name.split(".", 2)[2]
                if f'pc("{tail}")' not in drawn and f'prefix + "{tail}"' not in drawn:
                    err.append(f"PluginAppearance: bubble key {tail} is accepted but not drawn")
            elif f'"{name}"' not in drawn:
                err.append(f"PluginAppearance: {name} is accepted but not drawn")

    # Message Settings: the screen is built in TelegramUI and registered at launch for the
    # Interface row to open, and Telegram's preview item draws the words of its message
    # rather than the placeholder lines it draws under a title.
    message_settings_checks = [
        # Joined corners use their own radius wherever Telegram decides it, and a see-through
        # gradient keeps its alpha.
        ("submodules/TelegramPresentationData/Sources/PresentationThemeEssentialGraphics.swift", "bubbleCorners.mergeBubbleCorners ? min(bubbleCorners.auxiliaryRadius, maxCornerRadius)"),
        ("submodules/TelegramPresentationData/Sources/PresentationThemeEssentialGraphics.swift", "opaque: outgoingGradientColors.allSatisfy({ $0.cgColor.alpha >= 1.0 })"),
        ("submodules/TelegramPresentationData/Sources/ChatMessageBubbleImages.swift", "bubbleCorners.mergeBubbleCorners ? min(bubbleCorners.auxiliaryRadius, largeRadius)"),
        ("submodules/TelegramUI/Components/Chat/ChatMessageItemView/Sources/ChatMessageItemView.swift", "presentationData.chatBubbleCorners.mergeBubbleCorners ? min(presentationData.chatBubbleCorners.auxiliaryRadius"),
        # No bubble rounder than it can be drawn.
        ("submodules/TelegramPresentationData/Sources/PresentationData.swift", "result.mainRadius = max(0.0, min(16.0, radius))"),
        # Width, avatars and the weight of message text.
        ("submodules/TelegramUI/Components/Chat/ChatMessageBubbleItemNode/Sources/ChatMessageBubbleItemNode.swift", "if let aorusShare = aorusMessageWidthShare() {"),
        ("submodules/TelegramUI/Components/Chat/ChatMessageBubbleItemNode/Sources/ChatMessageBubbleItemNode.swift", "if hasAvatar, aorusMessageHidesAvatar(firstMessage) {"),
        ("submodules/TelegramUI/Components/Chat/ChatMessageItemImpl/Sources/ChatMessageItemImpl.swift", "if hasAvatar, !isBroadcastChannel, aorusHidesGroupAvatar(message) {"),
        ("submodules/TelegramPresentationData/Sources/ChatPresentationData.swift", "self.messageFont = aorusMessageTextFont(baseFontSize)"),
        # A join is never rounder than the corners, wherever it is read.
        ("submodules/TelegramPresentationData/Sources/PresentationData.swift", "result.auxiliaryRadius = min(result.auxiliaryRadius, result.mainRadius)"),
        ("submodules/ChatMessageBackground/Sources/ChatMessageBackground.swift", "let minRadius = bubbleCorners.mergeBubbleCorners ? min(bubbleCorners.auxiliaryRadius, bubbleCorners.mainRadius) : bubbleCorners.mainRadius"),
        # Shadows and outlines that were set are drawn on any wallpaper.
        ("submodules/ChatMessageBackground/Sources/ChatMessageBackground.swift", "if hasWallpaper || aorusBubbleDrawsShadow(type) {"),
        ("submodules/TelegramUI/Components/Chat/ChatMessageBubbleItemNode/Sources/ChatMessageBubbleItemNode.swift", "hasWallpaper: hasWallpaper || aorusBubbleDrawsOutline(backgroundType, dark: item.presentationData.theme.theme.overallDarkAppearance)"),
        # A gradient fill is cut by the bubble's shape, never by a rectangle in the wallpaper's colour.
        ("submodules/TelegramUI/Components/Chat/ChatMessageBubbleItemNode/Sources/ChatMessageBubbleItemNode.swift", "|| !self.disablesComments || aorusBubbleGradientNeedsMask(dark: self.item?.presentationData.theme.theme.overallDarkAppearance ?? false)"),
        # See-through bubbles show the wallpaper itself, not a dimmed copy of it.
        ("submodules/WallpaperBackgroundNode/Sources/WallpaperBackgroundNode.swift", "return !hasPlainWallpaper && !aorusBubbleSeeThrough(bubbleTheme, incoming: true)"),
        ("submodules/WallpaperBackgroundNode/Sources/WallpaperBackgroundNode.swift", "return !hasPlainWallpaper && !aorusBubbleSeeThrough(bubbleTheme, incoming: false)"),
        ("submodules/WallpaperBackgroundNode/Sources/WallpaperBackgroundNode.swift", "withWallpaper.fill.contains(where: { $0.alpha <= 0.99 }) && !aorusBubbleSeeThrough(bubbleTheme, incoming: true)"),
        ("submodules/WallpaperBackgroundNode/Sources/WallpaperBackgroundNode.swift", "withWallpaper.fill.contains(where: { $0.alpha <= 0.99 }) && !aorusBubbleSeeThrough(bubbleTheme, incoming: false)"),
        # The preview keeps its messages' shadows under them, as a chat's list does.
        ("submodules/TelegramUI/Sources/AorusMessageSettings.swift", "strongSelf.shadowsNode.addSubnode(shadowNode)"),
        ("submodules/TelegramUI/Sources/AorusMessageSettings.swift", "AorusMessageSettingsRoute.register"),
        ("submodules/TelegramUI/Sources/AorusMessageSettings.swift", "func aorusMessagePreviewShowsText("),
        ("submodules/TelegramUI/Sources/AppDelegate.swift", "aorusInstallMessageSettings()"),
        ("submodules/TelegramUI/Sources/SharedAccountContext.swift", "showTextAsPlaceholder: rank != nil && !aorusMessagePreviewShowsText(messages)"),
        ("submodules/AorusGramUI/Sources/AorusSettingsShortcuts.swift", "public enum AorusMessageSettingsRoute"),
        ("submodules/AorusGramUI/Sources/AorusGramController.swift", "AorusMessageSettingsRoute.make(context)"),
        # Bubble Settings: every pane of glass is laid out through the style, which draws the
        # plate, outline, highlight, shadow and glow around Telegram's own glass; the person's
        # glass is read from a table of its own that rebuilds no theme.
        ("submodules/TelegramUI/Components/GlassBackgroundComponent/Sources/GlassBackgroundComponent.swift", "private func aorusTelegramUpdate("),
        ("submodules/TelegramUI/Components/GlassBackgroundComponent/Sources/GlassBackgroundComponent.swift", "self.aorusUpdateDecoration(style: style, request: request, transition: transition"),
        ("submodules/TelegramUI/Components/GlassBackgroundComponent/Sources/GlassBackgroundComponent.swift", "isVisible: request.isVisible && !style.replacesGlass"),
        ("submodules/TelegramUI/Components/GlassBackgroundComponent/Sources/GlassBackgroundComponent.swift", "AorusGlassStyle.current(dark: isDark).tint"),
        ("submodules/TelegramUI/Components/GlassBackgroundComponent/Sources/GlassBackgroundComponent.swift", "name: AorusPluginAppearanceValues.glassDidChangeNotification"),
        ("submodules/TelegramUI/Components/GlassBackgroundComponent/Sources/GlassBackgroundComponent.swift", "AorusGram: global glass gate"),
        ("submodules/Display/Source/AorusGlassStyle.swift", "AorusPluginAppearanceValues.glassSnapshot()"),
        ("submodules/TelegramUI/Components/GlassBackgroundComponent/Sources/AorusGlassShape.swift", "func shape(_ shape: GlassBackgroundView.Shape) -> GlassBackgroundView.Shape"),
        # The panes that draw their own material take the same style: the long-press menu and
        # the button it grows out of, what it holds, the tap menu with its arrow, the action sheet.
        ("submodules/TelegramUI/Components/ContextControllerImpl/Sources/ContextControllerActionsStackNode.swift", "self.contentContainer.updateClassicTheme(color: menuColor, enableBlur: false)"),
        ("submodules/TelegramUI/Components/LensTransition/Sources/LensTransitionContainer.swift", "AorusGlassStyle.applyPixelClip(self.contentsView.layer"),
        ("submodules/TelegramUI/Components/LensTransition/Sources/LensTransitionContainer.swift", "private lazy var backgroundView = GlassBackgroundView()"),
        # UIKit's liquid morph draws the glass of a header button and its menu itself; the
        # style's shadow and glow beside that glass are held out of sight while it does, or they
        # hang where the panes stood as glowing frames.
        ("submodules/TelegramUI/Components/GlassBackgroundComponent/Sources/GlassBackgroundComponent.swift", "public func aorusHoldHalo() -> AorusHaloHold"),
        ("submodules/TelegramUI/Components/GlassBackgroundComponent/Sources/GlassBackgroundComponent.swift", "view.alpha = self.aorusHaloHolds > 0 ? 0.0 : 1.0"),
        ("submodules/TelegramUI/Components/LensTransition/Sources/LensTransitionContainer.swift", "let aorusToken = self.aorusHoldHalos(preview: previewView, source: sourceView)"),
        ("submodules/TelegramUI/Components/LensTransition/Sources/LensTransitionContainer.swift", "self.aorusMenuHaloHold = self.backgroundView.aorusHoldHalo()"),
        ("submodules/TelegramUI/Components/LensTransition/Sources/LensTransitionContainer.swift", "        self.aorusSourceHaloHold = nil\n        self.aorusMenuHaloHold = nil\n"),
        ("submodules/Display/Source/ContextMenuContainerNode.swift", "self.aorusSurface.attach(host: self.containerNode.view"),
        ("submodules/Display/Source/ContextMenuContainerNode.swift", "aorusPath = outline.copy(using: &shift) ?? outline"),
        ("submodules/Display/Source/ActionSheetItemGroupNode.swift", "self.aorusUpdateSurface(clippingNodeFrame: clippingNodeFrame"),
        ("submodules/Display/Source/ActionSheetItemGroupNode.swift", "style.surroundImage(radius: 16.0, color: self.theme.dimColor)"),
        ("submodules/Display/Source/AorusPluginAppearanceValues.swift", 'glassLookKey = "aorusgram_glass_look"'),
        ("submodules/Display/Source/AorusPluginAppearanceValues.swift", 'Notification.Name("aorusgram.glassLookChanged")'),
        ("submodules/TelegramUI/Sources/AppDelegate.swift", "aorusInstallBubbleSettings()"),
        # A deleted message's side buttons, stickers and round videos are dimmed with it.
        ("submodules/TelegramUI/Components/Chat/ChatMessageBubbleItemNode/Sources/ChatMessageBubbleItemNode.swift", "aorusSideButton.alpha = aorusSideButtonAlpha"),
        ("submodules/TelegramUI/Components/Chat/ChatMessageBubbleItemNode/Sources/ChatMessageBubbleItemNode.swift", "alpha: (isCurrentlyPlayingMedia || isSidePanelOpen) ? 0.0 : aorusSideButtonAlpha"),
        ("submodules/TelegramUI/Components/Chat/ChatMessageStickerItemNode/Sources/ChatMessageStickerItemNode.swift", "strongSelf.contextSourceNode.contentNode.alpha = aorusDeletedFree ? 0.5 : 1.0"),
        ("submodules/TelegramUI/Components/Chat/ChatMessageAnimatedStickerItemNode/Sources/ChatMessageAnimatedStickerItemNode.swift", "strongSelf.contextSourceNode.contentNode.alpha = aorusDeletedFree ? 0.5 : 1.0"),
        ("submodules/TelegramUI/Components/Chat/ChatMessageInstantVideoItemNode/Sources/ChatMessageInstantVideoItemNode.swift", "strongSelf.contextSourceNode.contentNode.alpha = aorusDeletedFree ? 0.5 : 1.0"),
        ("submodules/TelegramUI/Sources/AorusBubbleSettings.swift", "AorusBubbleSettingsRoute.register"),
        ("submodules/TelegramUI/Sources/AorusBubbleSettings.swift", "bar.previousItem = .item(self.previousBarItem)"),
        # Pixel is the whole pixel look: the icons follow the material, and the screen offers
        # every icon style the plugins have.
        ("submodules/TelegramUI/Sources/AorusBubbleSettings.swift", "aorusPixelModeChanged(from: previous, to: aorusGlassMaterialNow(dark: dark))"),
        ("submodules/TelegramUI/Sources/AorusBubbleSettings.swift", "return AorusIconLookItem(presentationData: presentationData, row: row"),
        # A pixel pane is square to Telegram, whose glass clips what it holds round, and a new
        # material is put in at once when the tint would otherwise hide the change.
        ("submodules/TelegramUI/Components/GlassBackgroundComponent/Sources/AorusGlassShape.swift", "let factor = self.isPixel ? 0.0 : self.roundness"),
        ("submodules/TelegramUI/Components/GlassBackgroundComponent/Sources/GlassBackgroundComponent.swift", "kindChanged && style.tint != nil ? .immediate : transition"),
        ("submodules/AorusGramUI/Sources/AorusSettingsShortcuts.swift", "public enum AorusBubbleSettingsRoute"),
        ("submodules/AorusGramUI/Sources/AorusGramController.swift", "AorusBubbleSettingsRoute.make(context)"),
    ]
    for relative, marker in message_settings_checks:
        target = tg / relative
        if not target.is_file() or marker not in target.read_text(encoding="utf-8"):
            err.append(f"MessageSettings: {relative} lacks {marker!r}")

    # Plugin icons: every icon comes through AppBundle's initializer, which asks the resolver
    # Display installs at launch; a replaced icon reaches the theme's cache, the settings icons
    # and the four places that animate an icon; and every icon a slot names is one the
    # catalogue has, or the slot would be accepted and draw nothing.
    icons_core = here.parent / "AorusGram" / "Sources" / "Features" / "Plugins" / "AorusPluginIcons.swift"
    icon_checks = [
        ("submodules/AppBundle/Sources/AppBundle/AppBundle.m", "[resolver resolveBundleImageNamed:bundleImageName original:image]"),
        ("submodules/AppBundle/PublicHeaders/AppBundle/AppBundle.h", "void setAppBundleImageResolver("),
        ("submodules/Display/Source/AorusPluginIconValues.swift", "setAppBundleImageResolver(AorusBundleIconResolver())"),
        ("submodules/TelegramUI/Sources/AppDelegate.swift", "AorusPluginIconValues.install()"),
        ("submodules/TelegramPresentationData/Sources/PresentationsResourceCache.swift", "holder.aorusClearIfIconsChanged(aorusRevision)"),
        ("submodules/TelegramPresentationData/Sources/PresentationData.swift", "!AorusPluginIconValues.isActive"),
        ("submodules/TelegramPresentationData/Sources/Resources/PresentationResourcesSettings.swift", "return aorusSettingsIcon(\"savedMessages\""),
        ("submodules/TelegramUI/Components/TabBarComponent/Sources/TabBarComponent.swift", "aorusTabBarStillImage(animationName: $0)"),
        ("submodules/TelegramUI/Components/ChatTextInputMediaRecordingButton/Sources/ChatTextInputMediaRecordingButton.swift", "AorusPluginIconValues.stillImage(aorusName)"),
        ("submodules/TelegramUI/Components/Chat/ChatTextInputPanelNode/Sources/AccessoryItemIconButton.swift", "AccessoryItemIconButton.aorusStillImage(item: item)"),
        ("submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoHeaderButtonNode.swift", "AorusPluginIconValues.affects(\"Peer Info/ButtonMore\") ? nil : \"anim_profilemore\""),
        ("submodules/AorusGramUI/Sources/Features/Plugins/AorusBundleIconNames.swift", "static let all: [String] = ["),
        # The person's own icon style from Bubble Settings goes in after every plugin's layer,
        # and `none` keeps Telegram's icons over a plugin's style.
        ("submodules/Display/Source/AorusPluginIconValues.swift", 'personLookKey = "aorusgram_icon_look"'),
        ("submodules/Display/Source/AorusPluginIconValues.swift", 'private static let personLayer = "~aorusgram.person"'),
        ("submodules/Display/Source/AorusPluginIconValues.swift", 'style = (spec["look"] as? String) == "none" ? nil : spec'),
        ("submodules/Display/Source/AorusPluginIconValues.swift", "public static func preview(_ image: UIImage, look: String, amount: CGFloat) -> UIImage?"),
        # Pixel icons are drawn as pixel art: strokes along their middle, small dots stamped
        # whole, symmetric icons mirrored, and each smaller colour — a ghost's eyes — read as a
        # shape of its own.
        ("submodules/Display/Source/AorusPluginIconValues.swift", "private static func pixelThin(_ mask: [Bool], width: Int, height: Int) -> [Bool]"),
        ("submodules/Display/Source/AorusPluginIconValues.swift", "for stamp in pixelStamps(mask, weight: weight, grid: grid, enclosedOnly: false, axes: axes)"),
        ("submodules/Display/Source/AorusPluginIconValues.swift", "let detail = pixelShape(mask, weight: weight, grid: grid, axes: axes)"),
        ("submodules/Display/Source/AorusPluginIconValues.swift", "for vertical in [false, true] where vertical ? symmetricY : symmetricX"),
    ]
    # A pixel pane has no highlight: anything drawn on its flat plate read as a grey mark.
    if glass_style.is_file() and "pixelGleam" in glass_style.read_text(encoding="utf-8"):
        err.append("PluginIcons: the pixel pane still draws a gleam")
    if icons_core.is_file() and 'defaultsKey = "aorusgram_icon_look"' not in icons_core.read_text(encoding="utf-8"):
        err.append("PluginIcons: Bubble Settings and the drawing code keep the person's icon style under different keys")
    for relative, marker in icon_checks:
        target = tg / relative
        if not target.is_file() or marker not in target.read_text(encoding="utf-8"):
            err.append(f"PluginIcons: {relative} is missing {marker!r}")
    if settings_resources.is_file() and "    public static let " in settings_resources.read_text(encoding="utf-8"):
        err.append("PluginIcons: a settings icon is still drawn once and kept")
    if icons_core.is_file():
        import re as _re_icons
        catalogue_root = tg / "submodules/TelegramUI/Images.xcassets"
        slot_assets: list[str] = []
        for body in _re_icons.findall(r'Slot\("[^"]+", \[([^\]]*)\]', icons_core.read_text(encoding="utf-8")):
            slot_assets += _re_icons.findall(r'"([^"]+)"', body)
        if len(slot_assets) != len(set(slot_assets)):
            err.append("PluginIcons: an icon belongs to two slots")
        # Registered procedural icons are drawn, not in the catalogue: each must be in the core
        # lists, and a place in the tree has to ask for it by that name, or its slot does
        # nothing.
        core_text = icons_core.read_text(encoding="utf-8")
        own_block = _re_icons.search(r"ownIconNames = \[(.*?)\]", core_text, _re_icons.S)
        own_names = set(_re_icons.findall(r'"([^"]+)"', own_block.group(1))) if own_block else set()
        if not own_names:
            err.append("PluginIcons: the core lists no own icons")
        asked = drawn_own_icon_names(tg)
        for asset in slot_assets:
            if asset in own_names or asset.startswith("AorusGram/"):
                if asset not in own_names:
                    err.append(f"PluginIcons: slot icon {asset} is not one of the core's own icons")
                elif asset not in asked:
                    err.append(f"PluginIcons: nothing draws the own icon {asset} through the icon renderer")
            elif not (catalogue_root / f"{asset}.imageset").is_dir():
                err.append(f"PluginIcons: slot icon {asset} is not in Telegram's catalogue")
    else:
        err.append("PluginIcons: the icon catalogue is missing")

    # A helper the branding writes into Telegram's sources is compiled for the first time half
    # an hour into Bazel. Run 530 died there on `let searchBar` declared twice in one function
    # body, which parses perfectly. Every `aorus` function in the patched tree is read for a
    # name its body declares twice at the same level; the branches of one #if may share one.
    _re_dup = re
    helper_func = _re_dup.compile(r"^( *)(?:(?:public|private|fileprivate|internal|static|final|@\w+)\s+)*func (aorus\w*)\b")
    for swift_file in sorted((tg / "submodules").rglob("*.swift")):
        try:
            lines = swift_file.read_text(encoding="utf-8", errors="replace").split("\n")
        except OSError:
            continue
        if not any("func aorus" in line for line in lines):
            continue
        index = 0
        while index < len(lines):
            match = helper_func.match(lines[index])
            if not match or not lines[index].rstrip().endswith("{"):
                index += 1
                continue
            indent = match.group(1)
            body = indent + "    "
            declaration = _re_dup.compile("^" + body + r"(?:let|var) ([A-Za-z_][A-Za-z0-9_]*)\b")
            seen: dict[str, list[tuple[tuple[int, int], ...]]] = {}
            conditions: list[list[int]] = []
            opened = 0
            cursor = index + 1
            while cursor < len(lines) and lines[cursor] != indent + "}":
                line = lines[cursor]
                stripped = line.strip()
                if line.startswith(body) and not line.startswith(body + " "):
                    if stripped.startswith("#if"):
                        opened += 1
                        conditions.append([opened, 0])
                    elif stripped.startswith(("#else", "#elseif")) and conditions:
                        conditions[-1][1] += 1
                    elif stripped.startswith("#endif") and conditions:
                        conditions.pop()
                found = declaration.match(line)
                if found:
                    name = found.group(1)
                    here_now = tuple((a, b) for a, b in conditions)
                    for other in seen.get(name, []):
                        branches = dict(other)
                        if all(branches.get(a, b) == b for a, b in here_now):
                            relative_path = swift_file.relative_to(tg)
                            err.append(f"Helpers: {relative_path}:{cursor + 1} declares {name} twice in {match.group(2)}")
                            break
                    seen.setdefault(name, []).append(here_now)
                cursor += 1
            index = cursor + 1

    # The accent theme: Classic and Night are drawn in AorusGram's violet, light and dark, and
    # Telegram's own Night Mode switches between them -- System by default, so the app follows
    # the phone. Night must not fall back to Telegram's blue for "no accent", and a build
    # that pinned Night Mode off again would leave the app in one appearance.
    presentation_text = (tg / "submodules/TelegramPresentationData/Sources/PresentationData.swift").read_text(encoding="utf-8")
    for marker, label in (
        ("public func aorusApplyAccentTheme(_ theme: PresentationTheme) -> PresentationTheme {", "the accent theme"),
        ("        aorusCarryOverAppearance(transaction: transaction)\n", "carrying over settings of earlier builds"),
        ("            theme = aorusApplyAccentTheme(theme)\n", "the first frame"),
        ("                            themeValue = aorusApplyAccentTheme(themeValue)\n", "the running theme"),
        ("theme: aorusDefaultAccentTheme, autoNightModeTriggered: false", "the default presentation data"),
    ):
        if presentation_text.count(marker) != 1:
            err.append(f"AccentTheme: PresentationData.swift lost {label}")
    if "effectiveColors = PresentationThemeAccentColor(baseColor: .blue)" in presentation_text:
        err.append("AccentTheme: Night without an accent is still drawn in Telegram's blue")
    # The glass tab bar tints its icons with the tab text colours: on the light side those
    # must be the grey and the accent too, or the unselected icons come out near-black.
    if "            textColor: tabGrey,\n            selectedTextColor: accent\n" not in presentation_text:
        err.append("AccentTheme: the light tab bar leaves its unselected icons in Classic's near-black")
    # "Подробнее" continues a profile's page: its bar takes the page's ink, not the app's.
    theme_text = (tg / "submodules/TelegramPresentationData/Sources/PresentationTheme.swift").read_text(encoding="utf-8")
    if "statusBarStyle: lightPage ? PresentationThemeStatusBarStyle.black : PresentationThemeStatusBarStyle.white," not in theme_text or "navigationBar: self.rootController.navigationBar.withUpdated(buttonColor: ink, primaryTextColor: ink)" not in theme_text:
        err.append("AccentTheme: the details page draws its title in the app theme's colour over its own page")
    # A video sent as a round video message is drawn as one in the draft strip.
    strip_text = (tg / "submodules/TelegramUI/Components/Chat/ChatTextInputPanelNode/Sources/AorusAttachmentDraftStrip.swift").read_text(encoding="utf-8")
    if "self.setRound(item.isRound, animated: reshaped && self.window != nil)" not in strip_text:
        err.append("MediaDrafts: a round video draft is not drawn as a circle in the strip")
    theme_settings_text = (tg / "submodules/TelegramUIPreferences/Sources/PresentationThemeSettings.swift").read_text(encoding="utf-8")
    if "trigger: .explicitNone" in theme_settings_text or theme_settings_text.count("AutomaticThemeSwitchSetting(force: false, trigger: .system, theme: .builtin(.night))") < 2:
        err.append("AccentTheme: Night Mode no longer defaults to System")
    chat_look_rel = (
        "submodules/TelegramPresentationData/Sources/ChatLook.swift"
        if (tg / "submodules/TelegramPresentationData/Sources/ChatLook.swift").is_file()
        else "submodules/TelegramUI/Sources/ChatController.swift"
    )
    for rel, marker in (
        (chat_look_rel, "darkTheme = aorusAccentTheme("),
        (chat_look_rel, "lightTheme = aorusAccentTheme("),
        ("submodules/TelegramUI/Components/Settings/WallpaperGalleryScreen/Sources/WallpaperGalleryItem.swift", "darkTheme = aorusAccentTheme("),
        ("submodules/TelegramUI/Components/Settings/WallpaperGalleryScreen/Sources/WallpaperGalleryItem.swift", "lightTheme = aorusAccentTheme("),
        ("submodules/SettingsUI/Sources/ThemePickerController.swift", "let darkTheme = aorusAccentTheme("),
    ):
        if marker not in (tg / rel).read_text(encoding="utf-8"):
            err.append(f"AccentTheme: the light/dark preview in {Path(rel).name} shows a theme the app never does")
    launch_xib = (tg / "Telegram/Telegram-iOS/Base.lproj/LaunchScreen.xib").read_text(encoding="utf-8")
    if '<color key="backgroundColor" systemColor="systemBackgroundColor"/>' not in launch_xib:
        err.append("AccentTheme: the launch screen does not follow the phone's appearance")
    # The welcome screen: our logo, cut out with no background, in place of Telegram's GL
    # scene -- not over it -- and nothing redrawn sixty times a second behind it.
    intro_text = (tg / "submodules/RMIntro/Sources/platform/ios/RMIntroViewController.m").read_text(encoding="utf-8")
    if "AorusGram: brand logo in the logo slot" not in intro_text or "        _glkView.delegate = nil;\n" not in intro_text:
        err.append("IntroLogo: the welcome screen does not show the AorusGram logo in the logo slot")
    if "        [self setupGL];\n" in intro_text or "@selector(updateAndRender)" in intro_text:
        err.append("IntroLogo: Telegram's GL scene is still set up or rendered behind the logo")

    # BGTask identifier in plist
    bgtask_key = "BGTaskSchedulerPermittedIdentifiers"
    bgtask_val = "com.aorusgram.dmc.sync"
    bgtask_ok = bgtask_key in pl and bgtask_val in pl.get(bgtask_key, [])
    if not bgtask_ok:
        err.append(f"Info.plist: missing {bgtask_key} = [{bgtask_val}] (required for deleted-messages BGTask)")

    xc = (tg / "Telegram" / "Telegram-iOS" / "Config-AppStoreLLC.xcconfig").read_text(encoding="utf-8")
    if "APP_NAME=Aorusgram" not in xc:
        err.append("Config-AppStoreLLC.xcconfig missing APP_NAME=Aorusgram")

    if err:
        print("VERIFY FAILED:", file=sys.stderr)
        for e in err:
            print(" ", e, file=sys.stderr)
            if os.environ.get("GITHUB_ACTIONS"):
                message = e.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
                print("::error title=Branding verification::" + message, flush=True)
        sys.exit(1)
    print("verify_aorus_branding: OK")


if __name__ == "__main__":
    main()
