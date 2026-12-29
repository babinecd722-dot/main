"""Integration points shared with Telegram's 13.0 network and build system."""
from pathlib import Path
import re


def replace(text, anchor, replacement, label):
    if replacement in text:
        return text
    if text.count(anchor) != 1:
        raise RuntimeError(f"Telegram13: {label} is missing or ambiguous")
    return text.replace(anchor, replacement, 1)


def install_native_enqueue_hook(text: str, wrapper: str) -> str:
    from swift_protocol_conformance_check import matching_brace, strip_comments
    header = "public func enqueueMessages(account: Account, peerId: PeerId, messages: [EnqueueMessage]) -> Signal<[MessageId?], NoError> {"
    native_header = header.replace("public func enqueueMessages", "private func aorusEnqueueNativeMessages")
    if text.count(header) != 1 or text.count("public func enqueueWelcomeMessages(") != 1:
        raise RuntimeError("Telegram13: native regular and welcome send entry points must exist once")
    start = text.index(header)
    opening = text.index("{", start)
    end = matching_brace(strip_comments(text), opening)
    if end >= len(text):
        raise RuntimeError("Telegram13: enqueue function has no closing boundary")
    if native_header not in text:
        original = text[start:end]
        if "var ephemeralMessageIds: [MessageId]" not in original:
            raise RuntimeError("Telegram13: original ephemeral send flow is missing")
        native = original.replace(header, native_header, 1) + "\n\n"
    else:
        if text.count(native_header) != 1:
            raise RuntimeError("Telegram13: native send helper is ambiguous")
        native = ""
    return text[:start] + native + wrapper.rstrip() + text[end:]


def patch_native_proxy_updates(tg: Path, proxy_expression: str) -> None:
    network = tg / "submodules/TelegramCore/Sources/Network/Network.swift"
    text = network.read_text()
    anchor = "    func updateProxySettings(_ activeServer: ProxyServerSettings?) {\n"
    # Telegram applies its proxy from the shared-data queue and the local endpoint is refreshed
    # from the main thread. One lock over both: the refresh reads the native choice and applies
    # it in one step, so it cannot re-apply a choice the native path has just replaced, and the
    # two never write the context's connection factory at the same time.
    replacement = (
        "    private let aorusNativeProxyServer = Atomic<ProxyServerSettings?>(value: nil)\n"
        "    private let aorusProxyLock = NSRecursiveLock()\n"
        "    func refreshAorusProxySettings() {\n"
        "        self.queue.async { [weak self] in\n"
        "            guard let self else { return }\n"
        "            self.aorusProxyLock.lock()\n"
        "            defer { self.aorusProxyLock.unlock() }\n"
        "            self.updateProxySettings(self.aorusNativeProxyServer.with { $0 })\n"
        "        }\n"
        "    }\n\n" + anchor
        + "        self.aorusProxyLock.lock()\n"
        + "        defer { self.aorusProxyLock.unlock() }\n"
        + "        let _ = self.aorusNativeProxyServer.swap(activeServer)\n"
        + "        let activeServer = " + proxy_expression
        + ".map { ProxyServerSettings(host: $0.ip, port: Int32($0.port), connection: .socks5(username: $0.username, password: $0.password)) } ?? activeServer\n"
    )
    text = replace(text, anchor, replacement, "native proxy selection")
    # The transport chosen while the network is set up follows the same rule, so a WEB proxy
    # the user saved is not used for the moments before the first settings update when the
    # local endpoint is required; and the user's own choice is known from the start, so a
    # refresh arriving before that update cannot drop it.
    anchor = "            let initialActiveServer = proxySettings?.effectiveActiveServer\n"
    text = replace(
        text,
        anchor,
        "            let initialActiveServer = aorusInitialSystemProxy"
        + ".map { ProxyServerSettings(host: $0.ip, port: Int32($0.port), connection: .socks5(username: $0.username, password: $0.password)) } ?? proxySettings?.effectiveActiveServer\n",
        "initial native proxy selection",
    )
    start = text.find("            let network = Network(queue: queue, datacenterId: datacenterId,")
    if start < 0 or text.count("            let network = Network(queue: queue, datacenterId: datacenterId,") != 1:
        raise RuntimeError("Telegram13: native network construction is missing or ambiguous")
    end = text.index("\n", start) + 1
    seed = "            network.aorusSeedNativeProxyServer(proxySettings?.effectiveActiveServer)\n"
    seed += "            network.refreshAorusProxySettings()\n"
    if not text[end:].startswith(seed):
        text = text[:end] + seed + text[end:]
    text = replace(
        text,
        "    func refreshAorusProxySettings() {\n",
        "    func aorusSeedNativeProxyServer(_ server: ProxyServerSettings?) {\n"
        "        let _ = self.aorusNativeProxyServer.swap(server)\n"
        "    }\n"
        "    func refreshAorusProxySettings() {\n",
        "native proxy seed",
    )
    anchor = "    private let webProxyCarrierDemandDisposable = MetaDisposable()\n"
    text = replace(
        text,
        anchor,
        anchor + "    private var aorusProxyObserver: NSObjectProtocol?\n",
        "network proxy observer property",
    )
    anchor = (
        "        self.webProxyCarrierDemandDisposable.set(webProxyCarrierDemand.start(next: { wanted in\n"
        "            WebProxyTransport.shared.setCarrierDemand(leaseToken, wanted: wanted && !leaseIsAppExtension)\n"
        "        }))\n"
    )
    text = replace(
        text,
        anchor,
        anchor
        + "        // AorusGram: every Network instance (main, unauthorized, supplementary/media) observes\n"
        + "        // ATunnel endpoint updates directly and reconciles immediately so no cold-start race\n"
        + "        // can leave any MTProto session on a direct IP.\n"
        + "        self.aorusProxyObserver = NotificationCenter.default.addObserver(forName: NSNotification.Name(\"aorusgram_proxy_config_updated\"), object: nil, queue: nil) { [weak self] _ in\n"
        + "            self?.refreshAorusProxySettings()\n"
        + "        }\n",
        "network proxy observer registration",
    )
    anchor = "        self.webProxyCarrierDemandDisposable.dispose()\n"
    text = replace(
        text,
        anchor,
        anchor + "        if let aorusProxyObserver = self.aorusProxyObserver {\n            NotificationCenter.default.removeObserver(aorusProxyObserver)\n        }\n",
        "network proxy observer cleanup",
    )
    network.write_text(text)

    account = tg / "submodules/TelegramCore/Sources/Account/Account.swift"
    text = account.read_text()
    anchor = "        |> distinctUntilChanged).start(next: { activeServer in\n            network.updateProxySettings(activeServer)\n        }))\n"
    replacement = anchor + '''        // AorusGram: hot-apply the local endpoint through the native 13.0 network.
        let aorusProxyObserver = NotificationCenter.default.addObserver(forName: NSNotification.Name("aorusgram_proxy_config_updated"), object: nil, queue: nil) { [weak network] _ in
            network?.refreshAorusProxySettings()
        }
        network.refreshAorusProxySettings()
        self.managedOperationsDisposable.add(ActionDisposable {
            NotificationCenter.default.removeObserver(aorusProxyObserver)
        })
        self.managedOperationsDisposable.add(network.connectionStatus.start(next: { status in
            let aorusConnectionState: String
            switch status {
            case .waitingForNetwork: aorusConnectionState = "waiting_for_network"
            case let .connecting(_, aorusProxyHasIssues):
                aorusConnectionState = aorusProxyHasIssues ? "proxy_issue" : "connecting"
            case .updating: aorusConnectionState = "updating"
            case .online: aorusConnectionState = "online"
            }
            let defaults = UserDefaults.standard
            let now = Date().timeIntervalSince1970
            let previous = defaults.dictionary(forKey: "aorusgram_vless_connection_state")
            let sameProcess = (previous?["pid"] as? NSNumber)?.int32Value == ProcessInfo.processInfo.processIdentifier
            let aorusStateSince = sameProcess && (previous?["state"] as? String) == aorusConnectionState
                ? ((previous?["since"] as? NSNumber)?.doubleValue ?? now) : now
            defaults.set(["pid": Int(ProcessInfo.processInfo.processIdentifier), "state": aorusConnectionState, "since": aorusStateSince, "updatedAt": now], forKey: "aorusgram_vless_connection_state")
        }))
'''
    text = replace(text, anchor, replacement, "account endpoint observer")
    account.write_text(text)

    rust_session = tg / "submodules/MTProtoRustEngine/Sources/MTProtoRustEngine/RustNetworkSession.swift"
    if rust_session.is_file():
        rtext = rust_session.read_text()
        rust_anchor = (
            "        let arena = RustEngineArena()\n"
            "        var environment = RustNetworkSession.makeEnvironment(apiEnvironment, layer: RustNetworkSession.currentLayer(self.context), arena: arena)\n"
            "        var noopData: NSData?\n"
            "        let _ = self.context.serialization.requestNoop(&noopData)\n"
            "        var noop = MTProtoEngineFFI.MTRequest()\n"
            "        noop.id = self.runtime.nextRequestId()\n"
            "        noop.body = arena.bytes(noopData.flatMap { Data(referencing: $0) })\n"
            "        noop.flags = rustEngineNoopFlags(withoutUpdates: !self.isMain || apiEnvironment.disableUpdates)\n"
            "        noop.expected_response_size = 0\n"
            "        noop.invoke_after = 0\n"
            "        withExtendedLifetime(arena) {\n"
            "            mt_session_update_environment(engine, self.handle, &environment, &noop)\n"
            "        }\n"
            "\n"
            "        let proxyChanged = !RustNetworkSession.isSameProxy(previous.socksProxySettings, apiEnvironment.socksProxySettings)\n"
            "        if proxyChanged {\n"
            "            let unsupported = (apiEnvironment.socksProxySettings?.webProxy ?? false) && !self.runtime.carriesWebProxy\n"
            "            rustEngineImportantLog(\"\\(self.logPrefix) proxy changed\\(unsupported ? \" to a WEB proxy, which this engine cannot carry: staying disconnected\" : \"\")\")\n"
            "            if unsupported {\n"
            "                self.holdForUnsupportedProxy = true\n"
            "                self.applyPaused()\n"
            "            }\n"
            "            let proxyArena = RustEngineArena()\n"
            "            var proxy = RustNetworkSession.makeProxy(apiEnvironment.socksProxySettings, arena: proxyArena)\n"
            "            withExtendedLifetime(proxyArena) {\n"
            "                mt_session_set_proxy(engine, self.handle, &proxy)\n"
            "            }\n"
            "            self.refreshSchemes()\n"
            "            if !unsupported {\n"
            "                self.holdForUnsupportedProxy = false\n"
            "                self.applyPaused()\n"
            "            }\n"
            "            self.reportConnectionState()\n"
            "        } else if previous.langPackCode != apiEnvironment.langPackCode {\n"
            "            self.resetConnection()\n"
            "        }\n"
        )
        rust_replacement = (
            "        // AorusGram: switch the Rust engine proxy FIRST (closing any direct socket)\n"
            "        // before sending the updated environment + initConnection(noop), so Telegram\n"
            "        // always receives initConnection strictly over the ATunnel exit IP and updates\n"
            "        // Active Sessions immediately.\n"
            "        let proxyChanged = !RustNetworkSession.isSameProxy(previous.socksProxySettings, apiEnvironment.socksProxySettings)\n"
            "        if proxyChanged {\n"
            "            let unsupported = (apiEnvironment.socksProxySettings?.webProxy ?? false) && !self.runtime.carriesWebProxy\n"
            "            rustEngineImportantLog(\"\\(self.logPrefix) proxy changed\\(unsupported ? \" to a WEB proxy, which this engine cannot carry: staying disconnected\" : \"\")\")\n"
            "            if unsupported {\n"
            "                self.holdForUnsupportedProxy = true\n"
            "                self.applyPaused()\n"
            "            }\n"
            "            let proxyArena = RustEngineArena()\n"
            "            var proxy = RustNetworkSession.makeProxy(apiEnvironment.socksProxySettings, arena: proxyArena)\n"
            "            withExtendedLifetime(proxyArena) {\n"
            "                mt_session_set_proxy(engine, self.handle, &proxy)\n"
            "            }\n"
            "            self.refreshSchemes()\n"
            "            if !unsupported {\n"
            "                self.holdForUnsupportedProxy = false\n"
            "                self.applyPaused()\n"
            "                self.invalidateInitialization()\n"
            "            }\n"
            "        }\n"
            "\n"
            "        let arena = RustEngineArena()\n"
            "        var environment = RustNetworkSession.makeEnvironment(apiEnvironment, layer: RustNetworkSession.currentLayer(self.context), arena: arena)\n"
            "        var noopData: NSData?\n"
            "        let _ = self.context.serialization.requestNoop(&noopData)\n"
            "        var noop = MTProtoEngineFFI.MTRequest()\n"
            "        noop.id = self.runtime.nextRequestId()\n"
            "        noop.body = arena.bytes(noopData.flatMap { Data(referencing: $0) })\n"
            "        noop.flags = rustEngineNoopFlags(withoutUpdates: !self.isMain || apiEnvironment.disableUpdates)\n"
            "        noop.expected_response_size = 0\n"
            "        noop.invoke_after = 0\n"
            "        withExtendedLifetime(arena) {\n"
            "            mt_session_update_environment(engine, self.handle, &environment, &noop)\n"
            "        }\n"
            "\n"
            "        if proxyChanged {\n"
            "            self.reportConnectionState()\n"
            "        } else if previous.langPackCode != apiEnvironment.langPackCode {\n"
            "            self.resetConnection()\n"
            "        }\n"
        )
        rtext = replace(rtext, rust_anchor, rust_replacement, "rust session proxy-before-init order")
        rust_session.write_text(rtext)

    mtproto = tg / "submodules/MtProtoKit/Sources/MTProto.m"
    if mtproto.is_file():
        mtext = mtproto.read_text()
        mt_anchor = (
            "        bool resetConnection = false;\n"
            "        \n"
            "        if ((_apiEnvironment.socksProxySettings != nil) != (previousSocksProxySettings != nil) || (previousSocksProxySettings != nil && ![_apiEnvironment.socksProxySettings isEqual:previousSocksProxySettings])) {\n"
            "            resetConnection = true;\n"
            "        }\n"
            "        \n"
            "        if (![_apiEnvironment.langPackCode isEqualToString:previousLangPackCode]) {\n"
            "            resetConnection = true;\n"
            "        }\n"
            "        \n"
            "        for (id<MTMessageService> service in _messageServices) {\n"
            "            if ([service respondsToSelector:@selector(mtProtoApiEnvironmentUpdated:apiEnvironment:)]) {\n"
            "                [service mtProtoApiEnvironmentUpdated:self apiEnvironment:apiEnvironment];\n"
            "            }\n"
            "        }\n"
            "        \n"
            "        if (resetConnection) {\n"
            "            [self resetTransport];\n"
            "            [self requestTransportTransaction];\n"
            "        }\n"
        )
        mt_replacement = (
            "        bool resetConnection = false;\n"
            "        bool aorusProxyChanged = false;\n"
            "        \n"
            "        if ((_apiEnvironment.socksProxySettings != nil) != (previousSocksProxySettings != nil) || (previousSocksProxySettings != nil && ![_apiEnvironment.socksProxySettings isEqual:previousSocksProxySettings])) {\n"
            "            resetConnection = true;\n"
            "            aorusProxyChanged = true;\n"
            "        }\n"
            "        \n"
            "        if (![_apiEnvironment.langPackCode isEqualToString:previousLangPackCode]) {\n"
            "            resetConnection = true;\n"
            "        }\n"
            "        \n"
            "        for (id<MTMessageService> service in _messageServices) {\n"
            "            if ([service respondsToSelector:@selector(mtProtoApiEnvironmentUpdated:apiEnvironment:)]) {\n"
            "                [service mtProtoApiEnvironmentUpdated:self apiEnvironment:apiEnvironment];\n"
            "            }\n"
            "        }\n"
            "        \n"
            "        if (aorusProxyChanged) {\n"
            "            [self resetSessionInfo:false];\n"
            "        } else if (resetConnection) {\n"
            "            [self resetTransport];\n"
            "            [self requestTransportTransaction];\n"
            "        }\n"
        )
        mtext = replace(mtext, mt_anchor, mt_replacement, "mtproto proxy session reset")
        mtproto.write_text(mtext)


def patch_camera_selection(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Components/VideoMessageCameraScreen/Sources/VideoMessageCameraScreen.swift"
    text = path.read_text()
    # 13.1.1 chooses among the round-video camera modes; the old interface and an active mask
    # keep the legacy camera, as they did when the choice was modern or legacy.
    text = replace(text, "            switch useModernVideoMessagePipeline ? experimentalSettings.videoMessageCameraMode : .legacy {",
                   "            switch useModernVideoMessagePipeline && !AorusOldInterface.isEnabled && !AorusVideoMaskProcessor.isMaskingActive ? experimentalSettings.videoMessageCameraMode : .legacy {",
                   "camera implementation selection")
    if "import AorusGram\n" not in text:
        text = replace(text, "import Display\n", "import Display\nimport AorusGram\n", "camera core import")
    path.write_text(text)
    build = path.parent.parent / "BUILD"
    text = build.read_text()
    dependency = '        "//submodules/AorusGram:AorusGram",\n'
    if dependency not in text:
        # Telegram 13.2 adds test targets with deps of their own: the dependency goes into the
        # library's, the first target in the file.
        library = text.index('    name = "VideoMessageCameraScreen",\n')
        deps = text.index("    deps = [\n", library)
        text = text[:deps] + "    deps = [\n" + dependency + text[deps + len("    deps = [\n"):]
        build.write_text(text)


def patch_bazel9_imports(tg: Path) -> None:
    for path in tg.rglob("BUILD"):
        # macOS globbing can also match OpenH264's build directory.
        # Only Bazel's uppercase package files contain Starlark rules.
        if path.name != "BUILD" or not path.is_file():
            continue
        text = path.read_text()
        additions = []
        for rule in ("objc_library", "objc_import", "cc_library", "cc_import", "cc_binary", "cc_test"):
            if re.search(r"^" + rule + r"\(", text, re.MULTILINE) and not re.search(r'load\([^\n]*"' + rule + r'"', text):
                # Multiline loads list each imported symbol on its own line.
                if re.search(r'^\s*"' + rule + r'",?\s*$', text, re.MULTILINE):
                    continue
                additions.append(f'load("@rules_cc//cc:{rule}.bzl", "{rule}")\n')
        if additions:
            path.write_text("".join(additions) + text)


def patch_classic_lottie(tg: Path) -> None:
    # Keep the verified 12.0 snapshots intact; adapt their renderer API on install.
    if not (tg / "submodules/LottieSettings").is_dir():
        # Telegram 13.2 removed rlottie and the settings that chose it: tlottie draws every
        # animation and the snapshots' own constructors are the native ones again.
        print("Telegram13: one Lottie renderer; classic animations keep their 12.0 constructors")
        return
    for relative in (
        "submodules/QrCodeUI/Sources/AorusClassicQrCodeScreen.swift",
        "submodules/TelegramUI/Components/ChatThemeScreen/Sources/AorusClassicChatThemeNodes.swift",
    ):
        path = tg / relative
        text = path.read_text()
        text = replace(text, "DefaultAnimatedStickerNodeImpl()",
                       "DefaultAnimatedStickerNodeImpl(lottieSettings: .init(backend: .rlottie))",
                       relative + " classic animation renderer")
        if "import LottieSettings\n" not in text:
            text = replace(text, "import AnimatedStickerNode\n", "import AnimatedStickerNode\nimport LottieSettings\n", relative + " renderer import")
        path.write_text(text)
        build = path.parent.parent / "BUILD"
        # Component packages place their BUILD beside Sources, like QrCodeUI.
        source = build.read_text()
        dependency = '        "//submodules/LottieSettings:LottieSettings",\n'
        if dependency not in source:
            source = replace(source, "    deps = [\n", "    deps = [\n" + dependency, relative + " renderer dependency")
            build.write_text(source)

    path = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/AorusClassicPeerInfoNavigation.swift"
    text = path.read_text()
    text = replace(text, "super.init(size: CGSize(width: 30.0, height: 30.0))",
                   "super.init(size: CGSize(width: 30.0, height: 30.0), lottieSettings: .init(backend: .rlottie))",
                   "classic profile animation renderer")
    if "import LottieSettings\n" not in text:
        text = replace(text, "import ManagedAnimationNode\n", "import ManagedAnimationNode\nimport LottieSettings\n",
                       "classic profile renderer import")
    path.write_text(text)
    build = path.parent.parent / "BUILD"
    text = build.read_text()
    dependency = '        "//submodules/LottieSettings:LottieSettings",\n'
    if dependency not in text:
        text = replace(text, "    deps = [\n", "    deps = [\n" + dependency, "classic profile renderer dependency")
        build.write_text(text)


def patch_classic_list_item(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Components/ChatThemeScreen/Sources/AorusClassicChatThemeNodes.swift"
    text = path.read_text()
    # Both protocol methods share this parameter pair in the pinned snapshot.
    old = "previousItem: ListViewItem?, nextItem: ListViewItem?"
    new = "neighbors: ListViewItemNeighbors"
    if old in text:
        if text.count(old) != 2:
            raise RuntimeError("Telegram13: classic theme list parameters are ambiguous")
        text = text.replace(old, new)
    elif text.count(new) != 2:
        raise RuntimeError("Telegram13: classic theme list parameters are missing")
    text = replace(text, "private class AorusClassicThemeSettingsThemeIconItem: ListViewItem {\n",
                   "private class AorusClassicThemeSettingsThemeIconItem: ListViewItem {\n    var neighborDescriptor: AnyEquatable { return .noNeighborInfluence }\n",
                   "classic theme neighbor descriptor")
    path.write_text(text)


def patch_telegram135_classic_screens(tg: Path) -> None:
    """Keep the chat list and Settings on their AorusGram integration paths."""
    from swift_protocol_conformance_check import matching_brace, strip_comments

    path = tg / "submodules/TelegramUI/Sources/SharedAccountContext.swift"
    original = path.read_text(encoding="utf-8")
    text = original
    routes = (
        (
            "    func latchChatListV2(appConfiguration: AppConfiguration, accountId: AccountRecordId) -> Bool {",
            "        // AorusGram: keep the classic chat list for Chat Lock, interface styles and Wall.\n"
            "        return self.chatListV2Latch.decide { false }\n"
            "    }",
        ),
        (
            "    func latchSettingsV2(appConfiguration: AppConfiguration, accountId: AccountRecordId) -> Bool {",
            "        // AorusGram: keep classic Settings for the AorusGram entry and themes.\n"
            "        return self.settingsV2Latch.decide { false }\n"
            "    }",
        ),
    )
    for header, body in routes:
        if text.count(header) != 1:
            raise RuntimeError(f"Telegram13.5: classic route is missing or ambiguous: {header.strip()}")
        opening = text.index(header) + len(header) - 1
        end = matching_brace(strip_comments(text), opening)
        if not text[opening:end].endswith("\n" + body.rsplit("\n", 1)[-1]):
            raise RuntimeError(f"Telegram13.5: classic route has no closing boundary: {header.strip()}")
        text = text[:opening + 1] + "\n" + body + text[end:]

    if text != original:
        path.write_text(text, encoding="utf-8")
        print("Telegram13.5: installed classic ChatList and Settings routes")


def patch_profile_v2_native_appearance(tg: Path) -> None:
    """Give Telegram's experimental ProfileScreen its own navigation and glass policy."""
    subs = tg / "submodules"
    components = subs / "TelegramUI/Components"
    profile = components / "PeerInfo/ProfileScreen/Sources"

    def apply(path: Path, *edits: tuple[str, str, str]) -> None:
        original = path.read_text(encoding="utf-8")
        text = original
        for anchor, replacement, label in edits:
            text = replace(text, anchor, replacement, label)
        if text != original:
            path.write_text(text, encoding="utf-8")

    component = subs / "Components/ViewControllerComponent/Sources/ViewControllerComponent.swift"
    apply(component, (
        "        updatedPresentationData: (initial: PresentationData, signal: Signal<PresentationData, NoError>)? = nil,\n"
        "        baseNavigationColors: BaseNavigationColors = .plain,\n    ) where",
        "        updatedPresentationData: (initial: PresentationData, signal: Signal<PresentationData, NoError>)? = nil,\n"
        "        baseNavigationColors: BaseNavigationColors = .plain,\n"
        "        aorusUsesNativeNavigationBar: Bool = false\n    ) where", "component navigation opt-in",
    ), (
        "        updatedPresentationData: (initial: PresentationData, signal: Signal<PresentationData, NoError>),\n"
        "        baseNavigationColors: BaseNavigationColors = .plain\n    ) where",
        "        updatedPresentationData: (initial: PresentationData, signal: Signal<PresentationData, NoError>),\n"
        "        baseNavigationColors: BaseNavigationColors = .plain,\n"
        "        aorusUsesNativeNavigationBar: Bool = false\n    ) where", "component navigation opt-in with supplied presentation data",
    ))
    text = component.read_text(encoding="utf-8")
    original = text
    cases = (
        ("        ", "self", "aorusUsesNativeNavigationBar", 2),
        ("                ", "strongSelf", "strongSelf.aorusUsesNativeNavigationBar", 1),
    )
    for indent, subject, appearance, count in cases:
        transparent = "navigationBarPresentationData = NavigationBarPresentationData(presentationData: presentationData, hideBackground: true, hideBadge: false"
        standard = ("navigationBarPresentationData = NavigationBarPresentationData(presentationData: presentationData, hideBackground: false, hideBadge: false, "
                    f"edgeEffectColor: {subject}.baseNavigationColors == .blocks ? {subject}.presentationData.theme.list.itemBlocksBackgroundColor : nil")
        separator = f"\n{indent}case .default:\n{indent}    "
        anchor = transparent + ")" + separator + standard + ")"
        suffix = f", aorusUsesNativeAppearance: {appearance})"
        replacement = transparent + suffix + separator + standard + suffix
        if text.count(anchor) == count:
            text = text.replace(anchor, replacement)
        elif text.count(replacement) != count:
            raise RuntimeError(f"Telegram13.5: native component bar theme changed ({subject})")
    if text != original:
        component.write_text(text, encoding="utf-8")

    apply(components / "NavigationBarNode/Sources/NavigationBarNode.swift", (
        "    private var aorusNavigationIconObserver: NSObjectProtocol?\n",
        "    private var aorusNavigationIconObserver: NSObjectProtocol?\n    private let aorusUsesNativeAppearance: Bool\n",
        "retain native navigation through theme updates",
    ), (
        "        self.presentationData = presentationData\n\n        self.clippingNode",
        "        self.presentationData = presentationData\n"
        "        self.aorusUsesNativeAppearance = presentationData.aorusUsesNativeAppearance\n\n        self.clippingNode",
        "configure the navigation bar before layout",
    ), (
        "        self.glassContainer = GlassBackgroundContainerView()\n",
        "        self.glassContainer = GlassBackgroundContainerView(aorusUsesNativeAppearance: presentationData.aorusUsesNativeAppearance)\n",
        "native glass for the navigation row",
    ), (
        "            container = GlassBackgroundContainerView()\n",
        "            container = GlassBackgroundContainerView(aorusUsesNativeAppearance: self.aorusUsesNativeAppearance)\n",
        "native glass for side column navigation",
    ), (
        "                openSideColumnOverflow: { sourceView, items in\n",
        "                aorusUsesNativeAppearance: self.aorusUsesNativeAppearance,\n"
        "                openSideColumnOverflow: { sourceView, items in\n", "native navigation capsules",
    ))
    nav = components / "NavigationBarComponent/Sources"
    path = nav / "NavigationBarComponent.swift"
    apply(path, (
        "    public let hidesSideColumnButtons: Bool\n",
        "    public let hidesSideColumnButtons: Bool\n    public let aorusUsesNativeAppearance: Bool\n", "navigation row appearance",
    ), (
        "        openSideColumnOverflow: ((UIView, [OverflowItem]) -> Void)? = nil\n",
        "        aorusUsesNativeAppearance: Bool = false,\n"
        "        openSideColumnOverflow: ((UIView, [OverflowItem]) -> Void)? = nil\n", "navigation row initializer",
    ), (
        "        self.openSideColumnOverflow = openSideColumnOverflow\n",
        "        self.openSideColumnOverflow = openSideColumnOverflow\n        self.aorusUsesNativeAppearance = aorusUsesNativeAppearance\n",
        "store the native row appearance",
    ), (
        "        if lhs.theme !== rhs.theme {\n",
        "        if lhs.theme !== rhs.theme || lhs.aorusUsesNativeAppearance != rhs.aorusUsesNativeAppearance {\n",
        "compare the navigation row appearance",
    ), (
        "        private var component: NavigationBarComponent?\n",
        "        private var component: NavigationBarComponent?\n"
        "        var aorusUsesNativeAppearance: Bool { self.component?.aorusUsesNativeAppearance ?? false }\n",
        "native appearance during navigation capsule animations",
    ))
    text = path.read_text(encoding="utf-8")
    old = "GlassContextExtractableContainer()"
    new = "GlassContextExtractableContainer(frame: .zero, aorusUsesNativeAppearance: component.aorusUsesNativeAppearance)"
    if text.count(old) == 6:
        path.write_text(text.replace(old, new), encoding="utf-8")
    elif text.count(new) != 6:
        raise RuntimeError("Telegram13.5: native navigation capsule constructors changed")
    apply(nav / "NavigationBarInPlaceAnimation.swift", (
        "            mergeContainer = GlassBackgroundContainerView()\n",
        "            mergeContainer = GlassBackgroundContainerView(aorusUsesNativeAppearance: self.aorusUsesNativeAppearance)\n",
        "native in-place navigation fade",
    ), (
        "            mergeContainer = alone ? GlassBackgroundContainerView() : GlassBackgroundContainerView(spacing: NavigationBarGlassSettings.platterSmoothness)\n",
        "            mergeContainer = alone\n"
        "                ? GlassBackgroundContainerView(aorusUsesNativeAppearance: self.aorusUsesNativeAppearance)\n"
        "                : GlassBackgroundContainerView(spacing: NavigationBarGlassSettings.platterSmoothness, aorusUsesNativeAppearance: self.aorusUsesNativeAppearance)\n",
        "native in-place navigation merge",
    ))
    apply(components / "GlassBackgroundComponent/Sources/GlassBackgroundComponent.swift", (
        "    override public init(frame: CGRect) {\n        self.extractableContentView = UIView()\n        self.glassView = GlassBackgroundView()\n",
        "    override public convenience init(frame: CGRect) {\n        self.init(frame: frame, aorusUsesNativeAppearance: false)\n    }\n\n"
        "    public init(frame: CGRect, aorusUsesNativeAppearance: Bool) {\n"
        "        self.extractableContentView = UIView()\n"
        "        self.glassView = GlassBackgroundView(frame: .zero, aorusUsesNativeAppearance: aorusUsesNativeAppearance)\n",
        "native appearance for extractable glass",
    ), (
        "if tintColor.kind == .panel || tintColor.kind == .clear, let aorusTint = AorusGlassStyle.current(dark: isDark).tint,",
        "if !self.aorusUsesNativeAppearance, tintColor.kind == .panel || tintColor.kind == .clear, let aorusTint = AorusGlassStyle.current(dark: isDark).tint,",
        "native glass retains its own tint",
    ))

    apply(components / "PeerInfo/PeerInfoPaneNode/Sources/PeerInfoNavigationButtons.swift", (
        "public func peerInfoNavigationBarTheme(glass: PeerInfoNavigationGlass, base: NavigationBarTheme) -> NavigationBarTheme {",
        "public func peerInfoNavigationBarTheme(glass: PeerInfoNavigationGlass, base: NavigationBarTheme, aorusUsesNativeAppearance: Bool = false) -> NavigationBarTheme {",
        "scope Interface 2.0 navigation tint to its own profiles",
    ), (
        "    let aorusPlainNavGlass = AorusInterfaceV2Run.isEnabled\n",
        "    let aorusPlainNavGlass = !aorusUsesNativeAppearance && AorusInterfaceV2Run.isEnabled\n",
        "Profile V2 keeps native navigation tint",
    ))
    apply(profile / "ProfileScreen.swift", (
        "            updatedPresentationData: (initial: initialPresentationData, signal: sharedPresentationData.get())\n",
        "            updatedPresentationData: (initial: initialPresentationData, signal: sharedPresentationData.get()),\n"
        "            aorusUsesNativeNavigationBar: true\n", "experimental profile uses Telegram's navigation bar",
    ), (
        "base: NavigationBarPresentationData(presentationData: self.presentationData), duration:",
        "base: NavigationBarPresentationData(presentationData: self.presentationData, aorusUsesNativeAppearance: true), duration:",
        "native Profile V2 theme during glass transitions",
    ), (
        "let base = NavigationBarPresentationData(presentationData: self.presentationData)\n",
        "let base = NavigationBarPresentationData(presentationData: self.presentationData, aorusUsesNativeAppearance: true)\n",
        "native Profile V2 theme when layout updates",
    ), *(
        (f"peerInfoNavigationBarTheme(glass: {kind}, base: base.theme)",
         f"peerInfoNavigationBarTheme(glass: {kind}, base: base.theme, aorusUsesNativeAppearance: true)",
         f"native profile bar tint ({kind})") for kind in ("glass", "from", "target")
    ))
    for name in ("ProfileActionButtonsView", "ProfileHeaderPillView", "ProfileMusicIslandView", "ProfileWidgetPage"):
        apply(profile / f"{name}.swift", (
            "GlassBackgroundContainerView()", "GlassBackgroundContainerView(aorusUsesNativeAppearance: true)", f"native Profile V2 glass container ({name})",
        ), (
            "GlassBackgroundView()", "GlassBackgroundView(frame: .zero, aorusUsesNativeAppearance: true)", f"native Profile V2 glass ({name})",
        ))


def patch_news_feed_tabs(tg: Path) -> None:
    application = tg / "submodules/TelegramUI/Sources/ApplicationContext.swift"
    original_context = application.read_text(encoding="utf-8")
    context = replace(
        original_context,
        "        // `context.isPremium` is the stored account peer's from the context's creation (`AccountInitialData.premium`), so\n"
        "        // under `news_feed = premium` a Premium account's tab bar is built with News, not given it once the peer is read.\n"
        "        self.showNewsTab = isNewsFeedEnabled(appConfiguration: context.currentAppConfiguration.with { $0 }, isPremium: context.isPremium)\n",
        "        // Wait for the account's actual peer flags before using the Premium News API.\n"
        "        self.showNewsTab = isNewsFeedEnabled(appConfiguration: context.currentAppConfiguration.with { $0 }, isPremium: false)\n",
        "initial News eligibility",
    )
    context = replace(
        context,
        "        |> map { peer -> Bool in\n            return peer?.isPremium ?? false\n        }\n",
        "        |> map { peer -> Bool in\n"
        "            guard case let .user(user)? = peer else { return false }\n"
        "            return user.flags.contains(.isPremium)\n"
        "        }\n",
        "server-backed News eligibility",
    )
    if context != original_context:
        application.write_text(context, encoding="utf-8")

    root = tg / "submodules/TelegramUI/Sources/TelegramRootController.swift"
    source = root.read_text(encoding="utf-8")
    if "private func aorusNativeNewsTab(" in source:
        return

    helper = """    private func aorusNativeNewsTab(enabled: Bool) -> NewsScreen? {
        guard enabled else {
            self.newsController = nil
            return nil
        }
        if self.newsController == nil {
            let controller = NewsScreen(context: self.context)
            controller.tabBarItem.aorusTabIdentifier = "news"
            self.newsController = controller
        }
        return self.newsController
    }

"""
    add = "    public func addRootControllers(showCallsTab: Bool, showNewsTab: Bool) {\n"
    source = replace(source, add, helper + add, "News tab factory")
    for old in (
        "        // Created even when hidden, like the calls tab: `updateRootControllers` shows and hides it.\n"
        "        let newsController = NewsScreen(context: self.context)\n",
        "            if showNewsTab {\n                controllers.append(newsController)\n            }\n",
        "            if showNewsTab, let newsController = self.newsController {\n                controllers.append(newsController)\n            }\n",
        "        self.newsController = newsController\n",
        '        newsController.tabBarItem.aorusTabIdentifier = "news"\n',
    ):
        if source.count(old) != 1:
            raise RuntimeError(f"Telegram13.5: unexpected News tab anchor {old.strip()}")
        source = source.replace(old, "", 1)
    if source.count("if !showNewsTab {") != 2:
        raise RuntimeError("Telegram13.5: News and Contacts tab anchors changed")
    source = source.replace("if !showNewsTab {", "if !aorusNewsEnabled {")

    controller_list = "        var controllers: [ViewController] = []\n"
    if source.count(controller_list) != 2:
        raise RuntimeError("Telegram13.5: unexpected number of root tab lists")
    source = source.replace(
        controller_list,
        '        let aorusNewsRequested = UserDefaults.standard.bool(forKey: "aorusgram_news_feed_enabled")\n'
        '        let aorusNewsEnabled = aorusNewsRequested && showNewsTab\n'
        '        AorusGramManager.shared.setNewsFeedAvailable(showNewsTab, accountId: self.context.account.id.int64)\n'
        + controller_list,
    )
    wall_line = re.compile(r"^        let aorusWallEnabled = (.+)$", re.MULTILINE)
    source, count = wall_line.subn(
        """        if let news = self.aorusNativeNewsTab(enabled: aorusNewsEnabled) {
            controllers.append(news)
        }
        let aorusWallEnabled = !aorusNewsEnabled && (aorusNewsRequested || ((UserDefaults.standard.object(forKey: "aorusgram_wall_enabled") as? Bool) ?? true))""",
        source,
    )
    if count != 2:
        raise RuntimeError("Telegram13.5: Wall tab anchors changed")
    root.write_text(source, encoding="utf-8")

