"""Keep Telegram's native share target and account picker in the sideload IPA."""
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
    for start, end in (("app_groups_fragment =", 'name = "TelegramEntitlements"'),
                       ('name = "ShareExtensionEntitlements"', 'name = "ShareExtension"')):
        section = source[source.index(start):source.index(end)]
        if ("<key>com.apple.security.application-groups</key>" not in section
                or "<string>group.{telegram_bundle_id}</string>" not in section):
            raise RuntimeError(f"Missing shared App Group in {start}")
    return source


# A sideload signer can rewrite both identifiers. Use the same identifier as
# AppDelegate, even when the extension has more than one suffix component.
SHARE_SETUP = r'''            let hostURL = Bundle.main.bundleURL.deletingLastPathComponent().deletingLastPathComponent()
            let shareID = Bundle.main.bundleIdentifier ?? ""
            let hostID = hostURL.pathExtension == "app" ? Bundle(url: hostURL)?.bundleIdentifier : nil
            let fallbackID = shareID.hasSuffix(".Share") ? String(shareID.dropLast(".Share".count)) : nil
            guard let baseAppBundleId = hostID ?? fallbackID, !baseAppBundleId.isEmpty else {
                self.showSharingUnavailable()
                return
            }
            let appGroupName = "group.\(baseAppBundleId)"
            guard let appGroupUrl = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: appGroupName) else {
                self.showSharingUnavailable()
                return
            }
            do {
                try PasscodeEnvironment.shared.configure(PasscodeConfiguration(appGroupIdentifier: appGroupName, processRole: .appExtension))
            } catch {
                self.showSharingUnavailable()
                return
            }
            let buildConfig = BuildConfig(baseAppBundleId: baseAppBundleId)
            let languagesCategory = "ios"
'''


SHARE_ERROR = '''    private func showSharingUnavailable() {
        let russian = Locale.preferredLanguages.first?.hasPrefix("ru") == true
        self.view.backgroundColor = .systemBackground
        let message = UILabel()
        message.numberOfLines = 0
        message.textAlignment = .center
        message.font = .preferredFont(forTextStyle: .body)
        message.adjustsFontForContentSizeCategory = true
        message.text = russian
            ? "Нет доступа к аккаунту Aorusgram. Проверьте, что при подписании приложения и расширения «Поделиться» указана одна и та же группа App Groups."
            : "Cannot access your Aorusgram account. Check that the app and Share extension are signed with the same App Group."
        let close = UIButton(type: .system)
        close.setTitle(russian ? "Закрыть" : "Close", for: .normal)
        close.addTarget(self, action: #selector(closeSharing), for: .touchUpInside)
        let stack = UIStackView(arrangedSubviews: [message, close])
        stack.axis = .vertical
        stack.spacing = 16
        stack.translatesAutoresizingMaskIntoConstraints = false
        self.view.addSubview(stack)
        let margins = self.view.layoutMarginsGuide
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: margins.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: margins.trailingAnchor),
            stack.centerYAnchor.constraint(equalTo: margins.centerYAnchor)
        ])
    }

    @objc private func closeSharing() {
        self.extensionContext?.cancelRequest(withError: CocoaError(.userCancelled))
    }

'''


def patch_controller(source: str) -> str:
    if SHARE_SETUP in source and SHARE_ERROR in source:
        return source
    start = source.index("            let appBundleIdentifier = Bundle.main.bundleIdentifier!")
    end = source.index("            let rootPath = appGroupUrl.path", start)
    source = source[:start] + SHARE_SETUP + source[end:]
    return source.replace("    override func loadView()", SHARE_ERROR + "    override func loadView()", 1)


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


def patch_share_extension(tg: Path) -> None:
    for relative, patch in (
        ("Telegram/BUILD", patch_build),
        ("Telegram/Share/ShareRootController.swift", patch_controller),
        ("submodules/ShareItems/Impl/Sources/TGItemProviderSignals.m", patch_provider),
    ):
        path = tg / relative
        source = path.read_text(encoding="utf-8")
        result = patch(source)
        if result != source:
            path.write_text(result, encoding="utf-8")
    print("Enabled native Telegram sharing for sideload builds with aorusShareOnly")
