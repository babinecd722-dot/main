"""Route sideload shares through the host app and its native Telegram picker."""
from pathlib import Path
import re


# Bazel chooses the most specific matching config_setting. The unsigned build
# supplies its own Share profile, unlike upstream's generic no-profiles mode.
SHARE_CONFIG = '''bool_flag(
    name = "aorusShareOnly",
    build_setting_default = False,
    visibility = ["//visibility:public"],
)

config_setting(
    name = "aorusShareOnlySetting",
    flag_values = {
        ":aorusShareOnly": "True",
        ":disableProvisioningProfiles": "True",
    },
)

'''


def patch_build(source: str) -> str:
    flag = 'bool_flag(\n    name = "disableExtensions",'
    extensions = '    extensions = select({\n        ":disableExtensionsSetting": [],'
    profile = '        "//conditions:default": "@build_configuration//provisioning:Share.mobileprovision",'
    for anchor, replacement in (
        (flag, SHARE_CONFIG + flag),
        (extensions, extensions + '\n        ":aorusShareOnlySetting": [":ShareExtension"],'),
        (profile, profile.replace("//conditions:default", ":aorusShareOnlySetting") + "\n" + profile),
    ):
        if source.count(anchor) != 1:
            raise RuntimeError(f"Telegram/BUILD share target changed near {anchor}")
        if replacement not in source:
            source = source.replace(anchor, replacement)
    # Only the host accesses accounts. Leave its original container choice alone
    # so upgrading this build never moves existing Telegram data.
    start = source.index('swift_library(\n    name = "ShareExtensionLib",')
    end = source.index("plist_fragment(", source.index('ios_extension(\n    name = "ShareExtension",', start))
    target = source[start:end]
    if 'name = "ShareExtensionEntitlements"' in target:
        deps = target.index("    deps = [")
        extension = target.index('ios_extension(\n    name = "ShareExtension",')
        target = target[:deps] + ")\n\n" + target[extension:]
        target = target.replace('    entitlements = ":ShareExtensionEntitlements.entitlements",\n', "")
        target = target.replace('    frameworks = [\n        ":TelegramUIFramework"\n    ],\n', "")
    if any(token in target for token in ("entitlements =", "application-groups", "TelegramUIFramework",
                                          "//submodules/PasscodeCore", "ShareExtensionContext")):
        raise RuntimeError("Share target must be independent from the account container")
    return source[:start] + target + source[end:]


FILES = Path(__file__).resolve().parents[1] / "patches/share"


def patch_controller(source: str) -> str:
    if '@objc(ShareRootController)' not in source:
        raise RuntimeError("Telegram Share principal class changed")
    return (FILES / "ShareRootController.swift").read_text(encoding="utf-8")


def patch_context(source: str) -> str:
    for anchor, extra in (
        ("    private var scheduledOpenExternalUrl: URL?",
         "    private let aorusShareHandoff = AorusShareHandoff()"),
        ("    func openUrl(_ url: URL, external: Bool = false) {",
         "        if aorusShareHandoff.handle(url, in: self) { return }"),
    ):
        if source.count(anchor) != 1:
            raise RuntimeError(f"Telegram URL routing changed near {anchor}")
        if extra not in source:
            source = source.replace(anchor, anchor + "\n" + extra)
    return source


SHARE_SCREEN = "submodules/TelegramUI/Components/ShareScreen/Sources/ShareScreen.swift"
SHARE_BODY = "submodules/TelegramUI/Components/ShareScreen/Sources/ShareScreenExtension.swift"
SHARE_COORDINATOR = "submodules/TelegramUI/Components/ShareScreen/Sources/ShareScreenSendCoordinator.swift"


def patch_share_coordinator(source: str) -> str:
    # The URL handoff always emits .done after sentShareItems succeeds. An
    # upstream completion with no result must never look like a successful send.
    old = "                if !didComplete { self?.externalStatusUpdated?(.done) }"
    new = """                if !didComplete, let self, let peer = peers.first {
                    self.fail(self.context.sharedContext.currentPresentationData.with { $0.strings.Login_UnknownError }, peer: peer)
                }"""
    if source.count(new) == 1:
        return source
    if source.count(old) != 1:
        raise RuntimeError("Telegram external share completion changed")
    return source.replace(old, new)


def patch_share_body(source: str) -> str:
    # A short recent-chats list must still fill the frame used by the status view.
    old = "size = CGSize(width: availableSize.width, height: contentSize.height)"
    new = "size = CGSize(width: availableSize.width, height: max(contentSize.height, component.loadingHeight))"
    if source.count(new) == 1:
        return source
    if source.count(old) != 1:
        raise RuntimeError("Telegram ShareScreen body layout changed")
    return source.replace(old, new)


def patch_share_screen(source: str) -> str:
    """Keep Telegram's in-app sheet lifecycle, including swipe dismissal.

    The URL handoff uses .fromExternal inside the app. Telegram normally
    receives those uploads in an embedded sheet owned by the iOS extension.
    The embedded sheet delegates dismissal to iOS, so pretending to be an
    extension here would leave the main window covered after completion.
    """
    edits = (
        ("    fileprivate var loadingNode: ASDisplayNode?",
         """    fileprivate var loadingNode: ASDisplayNode?
    fileprivate var isHostedExternalShare: Bool {
        guard self.externalConfiguration == nil, case .fromExternal = self.subject else { return false }
        return true
    }"""),
        ("            let height = isEmbedded ? availableSize.height : max(0.0, availableSize.height - environment.statusBarHeight - 10.0)",
         """            let hostedShare = (controller() as? ShareScreen)?.isHostedExternalShare == true
            let centeredSize: CGSize? = environment.presentsFloatingPanels ? CGSize(width: min(414.0, availableSize.width - 20.0), height: min(670.0, availableSize.height - 88.0)) : nil
            let height = isEmbedded ? availableSize.height : max(0.0, availableSize.height - environment.statusBarHeight - 10.0)
            // Keep the extension's viewport through selection, upload and confirmation.
            // Keep the host's own top safe area, dimming, swipe and dismissal.
            let hostedHeight = centeredSize?.height ?? height"""),
        ("            let sheetDefaultHeight: CGFloat = loadingNode == nil ? min(540.0, height) : (loadingNode is ShareProlongedLoadingContainerNode ? 420.0 : 260.0)",
         """            let sheetDefaultHeight: CGFloat = hostedShare ? hostedHeight : (loadingNode == nil ? min(540.0, height) : (loadingNode is ShareProlongedLoadingContainerNode ? 420.0 : 260.0))"""),
        ("                slidesOutBottomItem: isEmbedded,", "                slidesOutBottomItem: isEmbedded || hostedShare,"),
        ("ShareScreenContentComponent(model: model, height: height,",
         "ShareScreenContentComponent(model: model, height: hostedShare ? hostedHeight : height,"),
        ("loadingHeight: isEmbedded ? height : sheetDefaultHeight",
         "loadingHeight: hostedShare ? hostedHeight : (loadingNode == nil ? 0.0 : (isEmbedded ? height : sheetDefaultHeight))"),
        ("                bottomEdgeEffectColor: isEmbedded && selected.isEmpty && copyTitle == nil ? .clear : nil,",
         "                bottomEdgeEffectColor: (isEmbedded || hostedShare) && selected.isEmpty && copyTitle == nil ? .clear : nil,"),
        ("                centeredSize: environment.presentsFloatingPanels ? CGSize(width: min(414.0, availableSize.width - 20.0), height: min(670.0, availableSize.height - 88.0)) : nil,",
         "                centeredSize: centeredSize,"),
        ("            if !self.sender.isSending { self.loadingNode = nil }",
         """            if !self.sender.isSending {
                self.loadingNode = nil
            } else if self.externalConfiguration == nil, self.loadingNode == nil, case .fromExternal = self.subject {
                // Give feedback while Telegram checks peer restrictions and paid messages.
                self.updateExternalStatus(.preparing(false))
                return
            }"""),
        ("        guard let configuration = self.externalConfiguration, !self.uploadCompleted else { return }",
         """        guard !self.isClosing, !self.uploadCompleted else { return }
        if case let .progress(value) = status, let node = self.loadingNode as? ShareProlongedLoadingContainerNode {
            // The native node animates updates itself. Do not relayout the entire picker per packet.
            node.state = .progress(value)
            return
        }"""),
        ("            self.loadingNode = ShareProlongedLoadingContainerNode(theme: data.theme, strings: data.strings, forceNativeAppearance: true, environment: configuration.environment, displaysProgress: displaysProgress)",
         """            let environment: ShareControllerEnvironment = self.externalConfiguration?.environment ?? ShareControllerAppEnvironment(sharedContext: self.context.sharedContext)
            self.loadingNode = ShareProlongedLoadingContainerNode(theme: data.theme, strings: data.strings, forceNativeAppearance: true, environment: environment, displaysProgress: displaysProgress)"""),
        ("        if self.loadingNode == nil { self.caption = self.captureCaption?() ?? self.caption }",
         """        if case let .preparing(long) = status, let node = self.loadingNode as? ShareProlongedLoadingContainerNode {
            // The coordinator also announces preparation after checking send permissions.
            if long && !node.displaysProgress { node.setDisplaysProgress(true, animated: true) }
            return
        }
        if self.loadingNode == nil { self.caption = self.captureCaption?() ?? self.caption }"""),
        ("        self.updateComponent(component: AnyComponent(ShareScreenComponent(model: self.model, sender: self.sender, externalShare: self.externalConfiguration == nil, initialCaption: self.caption, hasStory: self.shareStory != nil, animateOut: self.animateOut)), transition: .immediate)",
         "        self.updateComponent(component: AnyComponent(ShareScreenComponent(model: self.model, sender: self.sender, externalShare: self.externalConfiguration == nil && !self.isHostedExternalShare, initialCaption: self.caption, hasStory: self.shareStory != nil, animateOut: self.animateOut)), transition: .immediate)"),
    )
    for old, new in edits:
        if source.count(new) == 1:
            continue
        if source.count(old) != 1:
            raise RuntimeError(f"Telegram ShareScreen changed near {old.strip()}")
        source = source.replace(old, new, 1)
    return source


# The generic provider gives us UTI identifiers, not MIME strings. Keep names
# supplied by Files or third-party providers, including unknown extensions.
DATA_PROVIDER = '''            NSString *identifier = UTTypeData.identifier;
            UTType *fileType = UTTypeData;
            for (NSString *candidate in provider.registeredTypeIdentifiers) {
                UTType *type = [UTType typeWithIdentifier:candidate];
                if ([type conformsToType:UTTypeData] && ![type isEqual:UTTypeData]) {
                    identifier = candidate;
                    fileType = type;
                    break;
                }
            }
            NSString *name = provider.suggestedName.lastPathComponent;
            if (name.length == 0 || [name isEqualToString:@"."] || [name isEqualToString:@".."] || [name isEqualToString:@"/"])
                name = @"file";
            if (name.pathExtension.length == 0 && fileType.preferredFilenameExtension.length != 0)
                name = [name stringByAppendingPathExtension:fileType.preferredFilenameExtension];
            NSString *mimeType = [TGMimeTypeMap mimeTypeForExtension:name.pathExtension.lowercaseString] ?: fileType.preferredMIMEType ?: @"application/octet-stream";
            dataSignal = [[MTSignal alloc] initWithGenerator:^id<MTDisposable>(MTSubscriber *subscriber)
            {
                NSProgress *progress = [provider loadDataRepresentationForTypeIdentifier:identifier completionHandler:^(NSData *data, NSError *error)
                {
                    if (error != nil || data == nil) {
                        [subscriber putError:error];
                        return;
                    }
                    [subscriber putNext:@{@"data": data, @"fileName": name, @"mimeType": mimeType, @"treatAsFile": @YES}];
                    [subscriber putCompletion];
                }];
                return [[MTBlockDisposable alloc] initWithBlock:^{
                    [progress cancel];
                }];
            }];
'''


FILE_READ = '''                if (![url isFileURL])
                    return [MTSignal fail:nil];
                BOOL scoped = [url startAccessingSecurityScopedResource];
                NSData *data = [[NSData alloc] initWithContentsOfURL:url options:NSDataReadingMappedIfSafe error:nil];
                if (scoped)
                    [url stopAccessingSecurityScopedResource];
'''


# The extension has a small memory budget. Release each thumbnail and encode
# straight to memory instead of leaving a copy of every screenshot in tmp.
IMAGE_JPEG = '''                            NSMutableData *resultData = [NSMutableData data];
                            CGImageDestinationRef destination = CGImageDestinationCreateWithData((__bridge CFMutableDataRef)resultData, (__bridge CFStringRef)UTTypeJPEG.identifier, 1, NULL);
                            if (destination == NULL) {
                                CGImageRelease(image);
                                [subscriber putError:nil];
                                return;
                            }
                            CGSize dimensions = CGSizeMake(CGImageGetWidth(image), CGImageGetHeight(image));
                            NSDictionary *properties = @{ (__bridge NSString *)kCGImageDestinationLossyCompressionQuality: @(0.52) };
                            CGImageDestinationAddImage(destination, image, (__bridge CFDictionaryRef)properties);
                            CGImageRelease(image);
                            BOOL encoded = CGImageDestinationFinalize(destination);
                            CFRelease(destination);
                            if (encoded) {
                                [subscriber putNext:@{@"scaledImageData": resultData, @"scaledImageDimensions": [NSValue valueWithCGSize:dimensions]}];
                                [subscriber putCompletion];
                            } else {
                                [subscriber putError:nil];
                            }
'''


def patch_provider(source: str) -> str:
    if all(part in source for part in (DATA_PROVIDER, FILE_READ, IMAGE_JPEG)):
        return source
    start = source.index("                NSData *data = [[NSData alloc] initWithContentsOfURL:url")
    end = source.index("                if (data == nil)", start)
    source = source[:start] + FILE_READ + source[end:]
    start = source.index("            dataSignal = [[self signalForDataItemProvider:provider] map:")
    end = source.index('        }\n        else if ([provider hasItemConformingToTypeIdentifier:@"com.apple.pkpass"])', start)
    source = source[:start] + DATA_PROVIDER + source[end:]
    start = source.index("                            NSString *tempPath = [NSTemporaryDirectory()")
    end = source.index("                        }\n                    } else {", start)
    source = source[:start] + IMAGE_JPEG + source[end:]
    source = source.replace("if (error != nil && ![(NSObject *)item", "if (![(NSObject *)item", 1)
    source, count = re.subn(
        r"(completionHandler:\^\(NSData \*data, NSError \*error\)\s*\{\s*)if \(error != nil\)",
        r"\1if (error != nil || data == nil)", source,
    )
    if count < 3:
        raise RuntimeError("Telegram data provider callbacks changed")
    src = "CGImageSourceRef src = CGImageSourceCreateWithURL((__bridge CFURLRef) url, NULL);"
    return source.replace(src, src + '''
                            if (src == NULL) {
                                [subscriber putError:nil];
                                return;
                            }''', 1)


def patch_video_loading(source: str) -> str:
    # One AVAsset is emitted per request. Without completion the outer upload
    # signal and the temporary video can survive until the picker is destroyed.
    anchor = '                avAsset.loadValuesAsynchronously(forKeys: ["tracks", "duration", "playable"]) {\n                    subscriber.putNext(avAsset)\n'
    if source.count(anchor) != 1:
        raise RuntimeError("Telegram video key loading callback changed")
    complete = anchor + "                    subscriber.putCompletion()\n"
    return source if complete in source else source.replace(anchor, complete, 1)


def patch_share_extension(tg: Path) -> None:
    for relative, patch in (
        ("Telegram/BUILD", patch_build),
        (SHARE_SCREEN, patch_share_screen),
        (SHARE_BODY, patch_share_body),
        (SHARE_COORDINATOR, patch_share_coordinator),
        ("submodules/TelegramUI/Sources/ApplicationContext.swift", patch_context),
        ("Telegram/Share/ShareRootController.swift", patch_controller),
        ("submodules/ShareItems/Impl/Sources/TGItemProviderSignals.m", patch_provider),
        ("submodules/ShareItems/Sources/ShareItems.swift", patch_video_loading),
    ):
        path = tg / relative
        source = path.read_text(encoding="utf-8")
        result = patch(source)
        if result != source:
            path.write_text(result, encoding="utf-8")
    for folder, filename in (
        ("Telegram/Share", "AorusSharePacket.swift"),
        ("Telegram/Share", "AorusSharePhoto.swift"),
        ("submodules/TelegramUI/Sources", "AorusSharePacket.swift"),
        ("submodules/TelegramUI/Sources", "AorusShareHandoff.swift"),
    ):
        (tg / folder / filename).write_bytes((FILES / filename).read_bytes())
    print("Enabled URL handoff to Telegram sharing without a shared account container")
