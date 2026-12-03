"""Hardening pass for Chat Protection (AorusChatLock) — closes all direct-entry and preview bypasses.

In addition to `patch_chat_lock` (which gates `navigateToChatControllerImpl`, chat-list previews,
row previews, drafts, search, and inline forums), Telegram has several code paths that construct
and push `ChatControllerImpl` or `.forum` `ChatListController` directly, bypassing navigation:

  1. Forwarding a message into a locked chat (`ChatControllerForwardMessages.swift`)
  2. Opening a chat from New Message / Contacts (`ComposeController.swift`)
  3. Opening a peer / forum / bot / compose target from inside another chat (`ChatControllerOpenPeer.swift`)
  4. Opening a resolved deep link (`OpenResolvedUrl.swift`)
  5. Replying/quoting into another chat (`ChatMessageActionOptions.swift`)
  6. In-app notification banner preview + pull-down overlay chat (`ApplicationContext.swift`)
  7. Defense-in-depth opaque lock curtain (`AorusChatLockShieldView`) inside `ChatControllerImpl`
     and `.forum` `ChatListController`, enforced on load, layout, appear, foreground resume,
     previewing mode, and live `AorusChatLock.changedNotification` (so grace-period expiry or
     any indirect `makeChatController` route can never reveal a pixel or mark history read).
"""
from pathlib import Path


MARK = "// AorusGram: Chat Lock hardening"


def _edit(text: str, old: str, new: str, label: str, count: int = 1) -> str:
    found = text.count(old)
    if found != count:
        raise RuntimeError(f"ChatLockHardening: {label} anchor found {found} times (expected {count})")
    return text.replace(old, new)


def _ensure_import(text: str, module: str = "AorusGramUI") -> str:
    line = f"import {module}\n"
    if line in text:
        return text
    if "import AccountContext\n" in text:
        return text.replace("import AccountContext\n", "import AccountContext\n" + line, 1)
    if "import Foundation\n" in text:
        return text.replace("import Foundation\n", "import Foundation\n" + line, 1)
    return line + text


def _patch_forward_messages(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Sources/ChatControllerForwardMessages.swift"
    t = path.read_text(encoding="utf-8")
    if MARK in t:
        return
    t = _ensure_import(t)
    old = (
        "            controller.peerSelected = { [weak self, weak controller] peer, threadId in\n"
        "                guard let strongSelf = self, let strongController = controller else {\n"
        "                    return\n"
        "                }\n"
        "                let peerId = peer.id\n"
    )
    new = (
        old
        + f"                {MARK} — never enter or forward into a protected chat without auth\n"
        "                if aorusChatLockRequiresAuth(strongSelf.context.account.id.int64, peerId.toInt64()) {\n"
        "                    aorusChatLockAuthenticate(strongSelf.context.account.id.int64) { [weak strongController] success in\n"
        "                        if success {\n"
        "                            strongController?.peerSelected?(peer, threadId)\n"
        "                        }\n"
        "                    }\n"
        "                    return\n"
        "                }\n"
    )
    t = _edit(t, old, new, "ChatControllerForwardMessages peerSelected")
    path.write_text(t, encoding="utf-8")


def _patch_compose_controller(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Sources/ComposeController.swift"
    t = path.read_text(encoding="utf-8")
    if MARK in t:
        return
    t = _ensure_import(t)
    old = (
        "    private func openPeer(peerId: EnginePeer.Id) {\n"
        "        (self.navigationController as? NavigationController)?.replaceTopController(ChatControllerImpl(context: self.context, chatLocation: .peer(id: peerId)), animated: true)\n"
        "    }\n"
    )
    new = (
        "    private func openPeer(peerId: EnginePeer.Id) {\n"
        f"        {MARK}\n"
        "        if aorusChatLockRequiresAuth(self.context.account.id.int64, peerId.toInt64()) {\n"
        "            aorusChatLockAuthenticate(self.context.account.id.int64) { [weak self] success in\n"
        "                if success {\n"
        "                    self?.openPeer(peerId: peerId)\n"
        "                }\n"
        "            }\n"
        "            return\n"
        "        }\n"
        "        (self.navigationController as? NavigationController)?.replaceTopController(ChatControllerImpl(context: self.context, chatLocation: .peer(id: peerId)), animated: true)\n"
        "    }\n"
    )
    t = _edit(t, old, new, "ComposeController openPeer")
    path.write_text(t, encoding="utf-8")


def _patch_chat_open_peer(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Sources/Chat/ChatControllerOpenPeer.swift"
    t = path.read_text(encoding="utf-8")
    if MARK in t:
        return
    t = _ensure_import(t)

    # 1. Direct push to forum or peer chat
    old1 = (
        "                                        } else {\n"
        "                                            if case let .channel(channel) = peer, channel.isForumOrMonoForum {\n"
        "                                                self.effectiveNavigationController?.pushViewController(self.context.sharedContext.makeChatListController(context: self.context, location: .forum(peerId: channel.id), controlsHistoryPreload: false, hideNetworkActivityStatus: false, previewing: false, enableDebugActions: false, isSideList: false))\n"
        "                                            } else {\n"
        "                                                self.effectiveNavigationController?.pushViewController(ChatControllerImpl(context: self.context, chatLocation: .peer(id: peer.id), subject: subject))\n"
        "                                            }\n"
        "                                        }\n"
    )
    new1 = (
        "                                        } else {\n"
        f"                                            {MARK}\n"
        "                                            let aorusOpenDirectPeer: () -> Void = { [weak self] in\n"
        "                                                guard let self else { return }\n"
        "                                                if case let .channel(channel) = peer, channel.isForumOrMonoForum {\n"
        "                                                    self.effectiveNavigationController?.pushViewController(self.context.sharedContext.makeChatListController(context: self.context, location: .forum(peerId: channel.id), controlsHistoryPreload: false, hideNetworkActivityStatus: false, previewing: false, enableDebugActions: false, isSideList: false))\n"
        "                                                } else {\n"
        "                                                    self.effectiveNavigationController?.pushViewController(ChatControllerImpl(context: self.context, chatLocation: .peer(id: peer.id), subject: subject))\n"
        "                                                }\n"
        "                                            }\n"
        "                                            if aorusChatLockRequiresAuth(self.context.account.id.int64, peer.id.toInt64()) {\n"
        "                                                aorusChatLockAuthenticate(self.context.account.id.int64) { success in\n"
        "                                                    if success { aorusOpenDirectPeer() }\n"
        "                                                }\n"
        "                                            } else {\n"
        "                                                aorusOpenDirectPeer()\n"
        "                                            }\n"
        "                                        }\n"
    )
    t = _edit(t, old1, new1, "ChatControllerOpenPeer direct push")

    # 2. Bot start payload direct push
    old2 = (
        "                            case let .withBotStartPayload(botStart):\n"
        "                                self.effectiveNavigationController?.pushViewController(ChatControllerImpl(context: self.context, chatLocation: .peer(id: peer.id), botStart: botStart))\n"
    )
    new2 = (
        "                            case let .withBotStartPayload(botStart):\n"
        "                                let aorusPushBot: () -> Void = { [weak self] in\n"
        "                                    guard let self else { return }\n"
        "                                    self.effectiveNavigationController?.pushViewController(ChatControllerImpl(context: self.context, chatLocation: .peer(id: peer.id), botStart: botStart))\n"
        "                                }\n"
        "                                if aorusChatLockRequiresAuth(self.context.account.id.int64, peer.id.toInt64()) {\n"
        "                                    aorusChatLockAuthenticate(self.context.account.id.int64) { success in\n"
        "                                        if success { aorusPushBot() }\n"
        "                                    }\n"
        "                                } else {\n"
        "                                    aorusPushBot()\n"
        "                                }\n"
    )
    t = _edit(t, old2, new2, "ChatControllerOpenPeer bot start")

    # 3. Peer selection composer target
    old3 = (
        "                                controller.peerSelected = { [weak self, weak controller] peer, threadId in\n"
        "                                    let peerId = peer.id\n"
        "                                    \n"
        "                                    if let strongSelf = self, let strongController = controller {\n"
    )
    new3 = (
        old3
        + "                                        if aorusChatLockRequiresAuth(strongSelf.context.account.id.int64, peerId.toInt64()) {\n"
        "                                            aorusChatLockAuthenticate(strongSelf.context.account.id.int64) { [weak strongController] success in\n"
        "                                                if success {\n"
        "                                                    strongController?.peerSelected?(peer, threadId)\n"
        "                                                }\n"
        "                                            }\n"
        "                                            return\n"
        "                                        }\n"
    )
    t = _edit(t, old3, new3, "ChatControllerOpenPeer peerSelected")
    path.write_text(t, encoding="utf-8")


def _patch_open_resolved_url(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Sources/OpenResolvedUrl.swift"
    t = path.read_text(encoding="utf-8")
    if MARK in t:
        return
    t = _ensure_import(t)
    old = (
        "                let updateControllers = { [weak navigationController] in\n"
        "                    guard let navigationController else {\n"
        "                        return\n"
        "                    }\n"
        "                    let chatController: Signal<ChatController, NoError>\n"
        "                    if let threadId {\n"
        "                        chatController = chatControllerForForumThreadImpl(context: context, peerId: peerId, threadId: threadId, initialTextInputState: textInputState)\n"
        "                    } else {\n"
        "                        chatController = .single(ChatControllerImpl(context: context, chatLocation: .peer(id: peerId), initialTextInputState: textInputState))\n"
        "                    }\n"
    )
    new = (
        "                let updateControllers = { [weak navigationController] in\n"
        f"                    {MARK}\n"
        "                    let aorusProceedResolved: () -> Void = {\n"
        "                        guard let navigationController else {\n"
        "                            return\n"
        "                        }\n"
        "                        let chatController: Signal<ChatController, NoError>\n"
        "                        if let threadId {\n"
        "                            chatController = chatControllerForForumThreadImpl(context: context, peerId: peerId, threadId: threadId, initialTextInputState: textInputState)\n"
        "                        } else {\n"
        "                            chatController = .single(ChatControllerImpl(context: context, chatLocation: .peer(id: peerId), initialTextInputState: textInputState))\n"
        "                        }\n"
    )
    # Instead of restructuring the whole closure body, gate right at the entry to updateControllers by re-calling a local function
    old_clean = (
        "                let updateControllers = { [weak navigationController] in\n"
        "                    guard let navigationController else {\n"
        "                        return\n"
        "                    }\n"
        "                    let chatController: Signal<ChatController, NoError>\n"
    )
    new_clean = (
        f"                {MARK}\n"
        "                var aorusRunUpdateControllers: (() -> Void)?\n"
        "                let updateControllers = {\n"
        "                    if aorusChatLockRequiresAuth(context.account.id.int64, peerId.toInt64()) {\n"
        "                        aorusChatLockAuthenticate(context.account.id.int64) { success in\n"
        "                            if success {\n"
        "                                aorusRunUpdateControllers?()\n"
        "                            }\n"
        "                        }\n"
        "                        return\n"
        "                    }\n"
        "                    aorusRunUpdateControllers?()\n"
        "                }\n"
        "                aorusRunUpdateControllers = { [weak navigationController] in\n"
        "                    guard let navigationController else {\n"
        "                        return\n"
        "                    }\n"
        "                    let chatController: Signal<ChatController, NoError>\n"
    )
    t = _edit(t, old_clean, new_clean, "OpenResolvedUrl updateControllers")
    path.write_text(t, encoding="utf-8")


def _patch_action_options(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Sources/Chat/ChatMessageActionOptions.swift"
    t = path.read_text(encoding="utf-8")
    if MARK in t:
        return
    t = _ensure_import(t)
    old = (
        "        if let threadId = threadId {\n"
        "            let _ = (selfController.context.sharedContext.chatControllerForForumThread(context: selfController.context, peerId: peerId, threadId: threadId)\n"
        "            |> deliverOnMainQueue).startStandalone(next: { chatController in\n"
        "                proceed(chatController)\n"
        "            })\n"
        "        } else {\n"
        "            let chatController = ChatControllerImpl(context: selfController.context, chatLocation: .peer(id: peerId))\n"
        "            chatController.activateInput(type: .text)\n"
        "            proceed(chatController)\n"
        "        }\n"
    )
    new = (
        f"        {MARK}\n"
        "        let aorusProceedActionTarget: () -> Void = {\n"
        "            if let threadId = threadId {\n"
        "                let _ = (selfController.context.sharedContext.chatControllerForForumThread(context: selfController.context, peerId: peerId, threadId: threadId)\n"
        "                |> deliverOnMainQueue).startStandalone(next: { chatController in\n"
        "                    proceed(chatController)\n"
        "                })\n"
        "            } else {\n"
        "                let chatController = ChatControllerImpl(context: selfController.context, chatLocation: .peer(id: peerId))\n"
        "                chatController.activateInput(type: .text)\n"
        "                proceed(chatController)\n"
        "            }\n"
        "        }\n"
        "        if aorusChatLockRequiresAuth(selfController.context.account.id.int64, peerId.toInt64()) {\n"
        "            aorusChatLockAuthenticate(selfController.context.account.id.int64) { success in\n"
        "                if success { aorusProceedActionTarget() }\n"
        "            }\n"
        "        } else {\n"
        "            aorusProceedActionTarget()\n"
        "        }\n"
    )
    t = _edit(t, old, new, "ChatMessageActionOptions target chat")
    path.write_text(t, encoding="utf-8")


def _patch_application_context(tg: Path) -> None:
    item = tg / "submodules/TelegramUI/Components/Chat/ChatMessageNotificationItem/Sources/ChatMessageNotificationItem.swift"
    item_source = item.read_text(encoding="utf-8")
    # Match the stored callback's type so protected overlays can wait for authentication
    # before taking the banner's contents for the transition.
    old_type = "expandAction: @escaping (() -> (ASDisplayNode?, () -> Void)) -> Void"
    new_type = "expandAction: @escaping (@escaping () -> (ASDisplayNode?, () -> Void)) -> Void"
    if new_type not in item_source:
        item.write_text(
            _edit(item_source, old_type, new_type, "ChatMessageNotificationItem expand callback"),
            encoding="utf-8",
        )

    path = tg / "submodules/TelegramUI/Sources/ApplicationContext.swift"
    t = path.read_text(encoding="utf-8")
    if MARK in t:
        return
    t = _ensure_import(t)

    # 1. Suppress in-app notification banner previews (and their pull-down overlay bypass) for locked chats
    old1 = "                            if inAppNotificationSettings.displayPreviews {\n"
    new1 = (
        f"                            {MARK} — never leak locked chat previews or overlay reply via in-app banner\n"
        "                            if inAppNotificationSettings.displayPreviews && !aorusChatLockRequiresAuth(strongSelf.context.account.id.int64, firstMessage.id.peerId.toInt64()) {\n"
    )
    t = _edit(t, old1, new1, "ApplicationContext in-app preview")

    # 2. Gate notification expandAction overlay chat as well (in case banner was queued just before lock)
    old2 = (
        "                                }, expandAction: { expandData in\n"
        "                                    if let strongSelf = self {\n"
        "                                        let chatController = ChatControllerImpl(context: strongSelf.context, chatLocation: chatLocation.asChatLocation, mode: .overlay(strongSelf.rootController))\n"
        "                                        chatController.presentationArguments = ChatControllerOverlayPresentationData(expandData: expandData())\n"
        "                                        (strongSelf.rootController.viewControllers.last as? ViewController)?.present(chatController, in: .window(.root), with: ChatControllerOverlayPresentationData(expandData: expandData()))\n"
        "                                    }\n"
        "                                }))\n"
    )
    new2 = (
        "                                }, expandAction: { expandData in\n"
        "                                    if let strongSelf = self {\n"
        "                                        let aorusExpandOverlay: () -> Void = {\n"
        "                                            let chatController = ChatControllerImpl(context: strongSelf.context, chatLocation: chatLocation.asChatLocation, mode: .overlay(strongSelf.rootController))\n"
        "                                            let presentationArguments = ChatControllerOverlayPresentationData(expandData: expandData())\n"
        "                                            chatController.presentationArguments = presentationArguments\n"
        "                                            (strongSelf.rootController.viewControllers.last as? ViewController)?.present(chatController, in: .window(.root), with: presentationArguments)\n"
        "                                        }\n"
        "                                        if aorusChatLockRequiresAuth(strongSelf.context.account.id.int64, chatLocation.peerId.toInt64()) {\n"
        "                                            aorusChatLockAuthenticate(strongSelf.context.account.id.int64) { success in\n"
        "                                                if success { aorusExpandOverlay() }\n"
        "                                            }\n"
        "                                        } else {\n"
        "                                            aorusExpandOverlay()\n"
        "                                        }\n"
        "                                    }\n"
        "                                }))\n"
    )
    t = _edit(t, old2, new2, "ApplicationContext expandAction")
    path.write_text(t, encoding="utf-8")


def _patch_chat_controller_shield(tg: Path) -> None:
    chat_path = tg / "submodules/TelegramUI/Sources/ChatController.swift"
    t = chat_path.read_text(encoding="utf-8")
    if "aorusLockShieldView" not in t:
        t = _ensure_import(t)

        # 1. Stored properties
        t = _edit(
            t,
            "    private var isAppeared = false\n",
            "    private var isAppeared = false\n"
            f"    {MARK}\n"
            "    private var aorusLockShieldView: AorusChatLockShieldView?\n"
            "    private var aorusLockDidAutoPrompt = false\n"
            "    private var aorusLockObservers: [NSObjectProtocol] = []\n",
            "ChatController shield properties",
        )

        # 2. Remove observers in deinit
        t = _edit(
            t,
            "        self.historyStateDisposable?.dispose()\n",
            "        self.historyStateDisposable?.dispose()\n"
            "        for observer in self.aorusLockObservers {\n"
            "            NotificationCenter.default.removeObserver(observer)\n"
            "        }\n"
            "        self.aorusLockObservers.removeAll()\n",
            "ChatController deinit observers",
        )

        # 3. viewWillAppear — enforce shield before chat paints
        t = _edit(
            t,
            "    override public func viewWillAppear(_ animated: Bool) {\n"
            "        super.viewWillAppear(animated)\n",
            "    override public func viewWillAppear(_ animated: Bool) {\n"
            "        super.viewWillAppear(animated)\n"
            "        self.aorusInstallChatLockObserversIfNeeded()\n"
            "        self.aorusUpdateChatLockShield(promptIfNeeded: false)\n",
            "ChatController viewWillAppear shield",
        )

        # 4. viewDidAppear — hold history reads while locked & auto-prompt once
        t = _edit(
            t,
            "        self.chatDisplayNode.historyNode.experimentalSnapScrollToItem = false\n"
            "        self.chatDisplayNode.historyNode.canReadHistory.set(self.computedCanReadHistoryPromise.get())\n",
            "        self.chatDisplayNode.historyNode.experimentalSnapScrollToItem = false\n"
            "        if self.aorusIsCurrentlyChatLocked() {\n"
            "            self.chatDisplayNode.historyNode.canReadHistory.set(.single(false))\n"
            "        } else {\n"
            "            self.chatDisplayNode.historyNode.canReadHistory.set(self.computedCanReadHistoryPromise.get())\n"
            "        }\n"
            "        self.aorusUpdateChatLockShield(promptIfNeeded: true)\n",
            "ChatController viewDidAppear shield",
        )
        t = _edit(
            t,
            "            if self.isAppeared {\n"
            "                self.chatDisplayNode.historyNode.canReadHistory.set(self.computedCanReadHistoryPromise.get())\n"
            "            }\n",
            "            if self.isAppeared {\n"
            "                if self.aorusIsCurrentlyChatLocked() {\n"
            "                    self.chatDisplayNode.historyNode.canReadHistory.set(.single(false))\n"
            "                } else {\n"
            "                    self.chatDisplayNode.historyNode.canReadHistory.set(self.computedCanReadHistoryPromise.get())\n"
            "                }\n"
            "            }\n",
            "ChatController cover-dismiss canReadHistory guard",
        )

        # 5. viewWillDisappear — allow next appearance to auto-prompt if still locked
        t = _edit(
            t,
            "    override public func viewWillDisappear(_ animated: Bool) {\n"
            "        super.viewWillDisappear(animated)\n",
            "    override public func viewWillDisappear(_ animated: Bool) {\n"
            "        super.viewWillDisappear(animated)\n"
            "        self.aorusLockDidAutoPrompt = false\n",
            "ChatController viewWillDisappear",
        )

        # 6. chatContainerLayoutUpdated — keep shield covering full bounds (including 3D Touch previewing mode)
        t = _edit(
            t,
            "    private func chatContainerLayoutUpdated(_ layout: ContainerViewLayout, transition: ContainedViewLayoutTransition) {\n"
            "        self.suspendNavigationBarLayout = true\n"
            "        super.containerLayoutUpdated(layout, transition: transition)\n",
            "    private func chatContainerLayoutUpdated(_ layout: ContainerViewLayout, transition: ContainedViewLayoutTransition) {\n"
            "        self.suspendNavigationBarLayout = true\n"
            "        super.containerLayoutUpdated(layout, transition: transition)\n"
            "        self.aorusUpdateChatLockShield(promptIfNeeded: false)\n"
            "        if let aorusShield = self.aorusLockShieldView {\n"
            "            aorusShield.frame = CGRect(origin: .zero, size: layout.size)\n"
            "            self.view.bringSubviewToFront(aorusShield)\n"
            "        }\n",
            "ChatController containerLayoutUpdated shield",
        )

        # 7. Shield methods on ChatControllerImpl (inserted right before `override public func containerLayoutUpdated`)
        shield_methods = (
            f"    {MARK}\n"
            "    private func aorusIsCurrentlyChatLocked() -> Bool {\n"
            "        guard let peerId = self.chatLocation.peerId else { return false }\n"
            "        return aorusChatLockRequiresAuth(self.context.account.id.int64, peerId.toInt64())\n"
            "    }\n\n"
            "    func aorusInstallChatLockObserversIfNeeded() {\n"
            "        guard self.aorusLockObservers.isEmpty else { return }\n"
            "        let lockObserver = NotificationCenter.default.addObserver(forName: AorusChatLock.changedNotification, object: nil, queue: OperationQueue.main) { [weak self] _ in\n"
            "            self?.aorusUpdateChatLockShield(promptIfNeeded: false)\n"
            "        }\n"
            "        let fgObserver = NotificationCenter.default.addObserver(forName: UIApplication.willEnterForegroundNotification, object: nil, queue: OperationQueue.main) { [weak self] _ in\n"
            "            guard let self else { return }\n"
            "            self.aorusLockDidAutoPrompt = false\n"
            "            self.aorusUpdateChatLockShield(promptIfNeeded: self.isAppeared)\n"
            "        }\n"
            "        self.aorusLockObservers = [lockObserver, fgObserver]\n"
            "    }\n\n"
            "    func aorusUpdateChatLockShield(promptIfNeeded: Bool) {\n"
            "        guard self.isNodeLoaded else { return }\n"
            "        let locked = self.aorusIsCurrentlyChatLocked()\n"
            "        if locked {\n"
            "            let theme = self.presentationInterfaceState.theme\n"
            "            let shield: AorusChatLockShieldView\n"
            "            if let existing = self.aorusLockShieldView {\n"
            "                shield = existing\n"
            "            } else {\n"
            "                shield = AorusChatLockShieldView(isPreview: self.isPreviewingMode)\n"
            "                shield.onUnlock = { [weak self] in\n"
            "                    guard let self else { return }\n"
            "                    aorusChatLockAuthenticate(self.context.account.id.int64) { [weak self] success in\n"
            "                        if success {\n"
            "                            self?.aorusUpdateChatLockShield(promptIfNeeded: false)\n"
            "                        }\n"
            "                    }\n"
            "                }\n"
            "                shield.onBack = { [weak self] in\n"
            "                    guard let self else { return }\n"
            "                    if let nav = self.effectiveNavigationController, nav.viewControllers.count > 1 {\n"
            "                        let _ = nav.popViewController(animated: true)\n"
            "                    } else {\n"
            "                        self.dismiss()\n"
            "                    }\n"
            "                }\n"
            "                self.aorusLockShieldView = shield\n"
            "                self.view.addSubview(shield)\n"
            "            }\n"
            "            shield.applyColors(\n"
            "                background: theme.list.plainBackgroundColor,\n"
            "                primaryText: theme.list.itemPrimaryTextColor,\n"
            "                secondaryText: theme.list.itemSecondaryTextColor,\n"
            "                accent: theme.list.itemAccentColor\n"
            "            )\n"
            "            shield.frame = self.view.bounds\n"
            "            shield.alpha = 1.0\n"
            "            self.view.bringSubviewToFront(shield)\n"
            "            self.chatDisplayNode.dismissInput()\n"
            "            self.chatDisplayNode.historyNode.canReadHistory.set(.single(false))\n"
            "            if promptIfNeeded && !self.aorusLockDidAutoPrompt && !self.isPreviewingMode {\n"
            "                self.aorusLockDidAutoPrompt = true\n"
            "                aorusChatLockAuthenticate(self.context.account.id.int64) { [weak self] success in\n"
            "                    if success {\n"
            "                        self?.aorusUpdateChatLockShield(promptIfNeeded: false)\n"
            "                    }\n"
            "                }\n"
            "            }\n"
            "        } else {\n"
            "            self.aorusLockDidAutoPrompt = false\n"
            "            if let shield = self.aorusLockShieldView {\n"
            "                self.aorusLockShieldView = nil\n"
            "                if self.isAppeared {\n"
            "                    UIView.animate(withDuration: 0.18, animations: {\n"
            "                        shield.alpha = 0.0\n"
            "                    }, completion: { _ in\n"
            "                        shield.removeFromSuperview()\n"
            "                    })\n"
            "                } else {\n"
            "                    shield.removeFromSuperview()\n"
            "                }\n"
            "            }\n"
            "            if self.isAppeared {\n"
            "                self.chatDisplayNode.historyNode.canReadHistory.set(self.computedCanReadHistoryPromise.get())\n"
            "            }\n"
            "        }\n"
            "    }\n\n"
        )
        t = _edit(
            t,
            "    override public func containerLayoutUpdated(_ layout: ContainerViewLayout, transition: ContainedViewLayoutTransition) {\n",
            shield_methods + "    override public func containerLayoutUpdated(_ layout: ContainerViewLayout, transition: ContainedViewLayoutTransition) {\n",
            "ChatController shield helper methods",
        )
        chat_path.write_text(t, encoding="utf-8")

    # Install shield immediately on displayNodeDidLoad so frame 0 is covered even before viewWillAppear
    load_path = tg / "submodules/TelegramUI/Sources/Chat/ChatControllerLoadDisplayNode.swift"
    lt = load_path.read_text(encoding="utf-8")
    if "aorusInstallChatLockObserversIfNeeded" not in lt:
        lt = _edit(
            lt,
            "        self.displayNodeDidLoad()\n    }\n    \n    func setupChatHistoryNode(historyNode: ChatHistoryListNodeImpl) {",
            "        self.displayNodeDidLoad()\n"
            "        self.aorusInstallChatLockObserversIfNeeded()\n"
            "        self.aorusUpdateChatLockShield(promptIfNeeded: false)\n"
            "    }\n    \n    func setupChatHistoryNode(historyNode: ChatHistoryListNodeImpl) {",
            "ChatControllerLoadDisplayNode displayNodeDidLoad shield",
        )
        load_path.write_text(lt, encoding="utf-8")


def _patch_chat_list_forum_shield(tg: Path) -> None:
    cl_path = tg / "submodules/ChatListUI/Sources/ChatListController.swift"
    t = cl_path.read_text(encoding="utf-8")
    if "aorusForumLockShieldView" in t:
        return
    t = _ensure_import(t)

    # 1. Properties
    t = _edit(
        t,
        "    private var isOnScreenForListViews = false\n",
        "    private var isOnScreenForListViews = false\n"
        f"    {MARK}\n"
        "    private var aorusForumLockShieldView: AorusChatLockShieldView?\n"
        "    private var aorusForumLockDidAutoPrompt = false\n",
        "ChatListController forum shield properties",
    )

    # 2. Auto-collapse inline locked forum & refresh standalone forum shield on protection changes
    t = _edit(
        t,
        "            if let aorusInline = self.chatListDisplayNode.inlineStackContainerNode {\n"
        "                aorusRefresh(aorusInline)\n"
        "            }\n",
        "            if let aorusInline = self.chatListDisplayNode.inlineStackContainerNode {\n"
        "                if case let .forum(aorusForumPeerId) = aorusInline.location, aorusChatLockRequiresAuth(self.context.account.id.int64, aorusForumPeerId.toInt64()) {\n"
        "                    self.setInlineChatList(location: nil)\n"
        "                } else {\n"
        "                    aorusRefresh(aorusInline)\n"
        "                }\n"
        "            }\n"
        "            self.aorusUpdateForumLockShield(promptIfNeeded: false)\n",
        "ChatListController inline forum collapse on lock",
    )

    # 3. Also refresh on willEnterForegroundNotification inside loadDisplayNode
    t = _edit(
        t,
        "        self.actionDisposables.add(ActionDisposable {\n"
        "            NotificationCenter.default.removeObserver(aorusProtectionObserver)\n"
        "        })\n",
        "        let aorusForumFgObserver = NotificationCenter.default.addObserver(forName: UIApplication.willEnterForegroundNotification, object: nil, queue: OperationQueue.main) { [weak self] _ in\n"
        "            guard let self else { return }\n"
        "            self.aorusForumLockDidAutoPrompt = false\n"
        "            if let aorusInline = self.chatListDisplayNode.inlineStackContainerNode, case let .forum(aorusForumPeerId) = aorusInline.location, aorusChatLockRequiresAuth(self.context.account.id.int64, aorusForumPeerId.toInt64()) {\n"
        "                self.setInlineChatList(location: nil)\n"
        "            }\n"
        "            self.aorusUpdateForumLockShield(promptIfNeeded: true)\n"
        "        }\n"
        "        self.actionDisposables.add(ActionDisposable {\n"
        "            NotificationCenter.default.removeObserver(aorusProtectionObserver)\n"
        "            NotificationCenter.default.removeObserver(aorusForumFgObserver)\n"
        "        })\n",
        "ChatListController foreground lock observer",
    )

    # 4. viewDidAppear + containerLayoutUpdated + shield method
    t = _edit(
        t,
        "    override public func viewDidAppear(_ animated: Bool) {\n"
        "        super.viewDidAppear(animated)\n",
        "    override public func viewDidAppear(_ animated: Bool) {\n"
        "        super.viewDidAppear(animated)\n"
        "        self.aorusUpdateForumLockShield(promptIfNeeded: true)\n",
        "ChatListController viewDidAppear forum shield",
    )
    t = _edit(
        t,
        "    override public func containerLayoutUpdated(_ layout: ContainerViewLayout, transition: ContainedViewLayoutTransition) {\n"
        "        super.containerLayoutUpdated(layout, transition: transition)\n",
        "    private func aorusUpdateForumLockShield(promptIfNeeded: Bool) {\n"
        "        guard self.isNodeLoaded, case let .forum(peerId) = self.location else { return }\n"
        "        let locked = aorusChatLockRequiresAuth(self.context.account.id.int64, peerId.toInt64())\n"
        "        if locked {\n"
        "            let theme = self.presentationData.theme\n"
        "            let shield: AorusChatLockShieldView\n"
        "            if let existing = self.aorusForumLockShieldView {\n"
        "                shield = existing\n"
        "            } else {\n"
        "                shield = AorusChatLockShieldView(isPreview: self.previewing)\n"
        "                shield.onUnlock = { [weak self] in\n"
        "                    guard let self else { return }\n"
        "                    aorusChatLockAuthenticate(self.context.account.id.int64) { [weak self] success in\n"
        "                        if success { self?.aorusUpdateForumLockShield(promptIfNeeded: false) }\n"
        "                    }\n"
        "                }\n"
        "                shield.onBack = { [weak self] in\n"
        "                    guard let self else { return }\n"
        "                    if let nav = self.navigationController as? NavigationController, nav.viewControllers.count > 1 {\n"
        "                        let _ = nav.popViewController(animated: true)\n"
        "                    } else {\n"
        "                        self.dismiss()\n"
        "                    }\n"
        "                }\n"
        "                self.aorusForumLockShieldView = shield\n"
        "                self.view.addSubview(shield)\n"
        "            }\n"
        "            shield.applyColors(\n"
        "                background: theme.list.plainBackgroundColor,\n"
        "                primaryText: theme.list.itemPrimaryTextColor,\n"
        "                secondaryText: theme.list.itemSecondaryTextColor,\n"
        "                accent: theme.list.itemAccentColor\n"
        "            )\n"
        "            shield.frame = self.view.bounds\n"
        "            shield.alpha = 1.0\n"
        "            self.view.bringSubviewToFront(shield)\n"
        "            if promptIfNeeded && !self.aorusForumLockDidAutoPrompt && !self.previewing {\n"
        "                self.aorusForumLockDidAutoPrompt = true\n"
        "                aorusChatLockAuthenticate(self.context.account.id.int64) { [weak self] success in\n"
        "                    if success { self?.aorusUpdateForumLockShield(promptIfNeeded: false) }\n"
        "                }\n"
        "            }\n"
        "        } else {\n"
        "            self.aorusForumLockDidAutoPrompt = false\n"
        "            if let shield = self.aorusForumLockShieldView {\n"
        "                self.aorusForumLockShieldView = nil\n"
        "                shield.removeFromSuperview()\n"
        "            }\n"
        "        }\n"
        "    }\n\n"
        "    override public func containerLayoutUpdated(_ layout: ContainerViewLayout, transition: ContainedViewLayoutTransition) {\n"
        "        super.containerLayoutUpdated(layout, transition: transition)\n"
        "        self.aorusUpdateForumLockShield(promptIfNeeded: false)\n"
        "        if let shield = self.aorusForumLockShieldView {\n"
        "            shield.frame = CGRect(origin: .zero, size: layout.size)\n"
        "            self.view.bringSubviewToFront(shield)\n"
        "        }\n",
        "ChatListController containerLayoutUpdated forum shield",
    )
    cl_path.write_text(t, encoding="utf-8")


def patch_chat_lock_hardening(tg: Path) -> None:
    _patch_forward_messages(tg)
    _patch_compose_controller(tg)
    _patch_chat_open_peer(tg)
    _patch_open_resolved_url(tg)
    _patch_action_options(tg)
    _patch_application_context(tg)
    _patch_chat_controller_shield(tg)
    _patch_chat_list_forum_shield(tg)
    print("ChatLockHardening: gated forward/compose/openPeer/deepLink/actionOptions/banners + installed unbypassable lock shield")
