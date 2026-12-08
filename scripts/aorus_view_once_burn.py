"""Native flame burn button for all incoming view-once media (photo, video, round video, voice).

AorusGram keeps incoming view-once media unconsumed so the user can view or listen freely.
This module adds a native Telegram side button (ChatMessageShareButton, matching the quick
translate / transcribe side buttons) with Telegram's native flame icon ("Chat/Links/Flame")
exclusively on INCOMING non-expired view-once messages (photo, video, voice, round video):

  - Bubble messages (photo, video, voice, replied round video) via ChatMessageBubbleItemNode
  - Standalone round videos (кружки) via ChatMessageInstantVideoItemNode

Tapping the flame button:
  1. Stops active playback if the voice or round video is playing.
  2. Captures a content snapshot (adding makeContentSnapshot() on ChatMessageInstantVideoItemNode
     so round videos disintegrate identically to bubbles) and plays Telegram's native Metal
     DustEffectLayer burn/disintegration animation with medium haptic feedback.
  3. Calls TelegramEngine.Messages.aorusBurnViewOnceMessage(messageId:), which explicitly
     bypasses both one-time voice hold and Ghost Mode's conceal_listened gate so the server
     always receives messages.readMessageContents (marking it viewed/listened for the sender)
     and clears the media. The local history omits explicitly burned cloud messages even when
     Telegram subsequently reloads their expired records.
"""
from pathlib import Path


MARK = "// AorusGram: view-once burn button"


def _edit(text: str, old: str, new: str, label: str, count: int = 1) -> str:
    found = text.count(old)
    if found != count:
        raise RuntimeError(f"ViewOnceBurn: {label} anchor found {found} times (expected {count})")
    return text.replace(old, new)


def _patch_telegram_core(tg: Path) -> None:
    # 1. MarkMessageContentAsConsumedInteractively.swift — explicit burn + bypass registry
    consume_path = tg / "submodules/TelegramCore/Sources/TelegramEngine/Messages/MarkMessageContentAsConsumedInteractively.swift"
    t = consume_path.read_text(encoding="utf-8")
    if "func _internal_aorusBurnViewOnceMessage" not in t:
        helper = (
            f"{MARK}\n"
            "public enum AorusBurnedViewOnceHistory {\n"
            "    private static let lock = NSLock()\n"
            "    private final class CachedMessages {\n"
            "        let keys: Set<String>\n"
            "        init(_ keys: Set<String>) { self.keys = keys }\n"
            "    }\n"
            "    private static let cached: NSCache<NSString, CachedMessages> = {\n"
            "        let cache = NSCache<NSString, CachedMessages>()\n"
            "        cache.countLimit = 128\n"
            "        cache.totalCostLimit = 32_000\n"
            "        return cache\n"
            "    }()\n"
            "    private static let maxMessagesPerPeer = 2000\n"
            "    private static let maxTrackedPeers = 500\n"
            "    private static let storagePrefix = \"aorusgram.viewOnceBurned.\"\n"
            "    private static let peerIndexKey = storagePrefix + \"peerIndex\"\n"
            "\n"
            "    private static func storageKey(accountPeerId: PeerId, peerId: PeerId) -> String {\n"
            "        return storagePrefix + \"\\(accountPeerId.toInt64()).\\(peerId.toInt64())\"\n"
            "    }\n"
            "\n"
            "    private static func isMessageStorageKey(_ key: String) -> Bool {\n"
            "        guard key.hasPrefix(storagePrefix) else { return false }\n"
            "        let parts = key.dropFirst(storagePrefix.count).split(separator: \".\", omittingEmptySubsequences: false)\n"
            "        return parts.count == 2 && parts.allSatisfy { Int64($0) != nil }\n"
            "    }\n"
            "\n"
            "    public static func messageKey(_ id: MessageId) -> String {\n"
            "        return \"\\(id.namespace).\\(id.id)\"\n"
            "    }\n"
            "\n"
            "    public static func hiddenMessages(accountPeerId: PeerId, peerId: PeerId) -> Set<String> {\n"
            "        let key = storageKey(accountPeerId: accountPeerId, peerId: peerId)\n"
            "        lock.lock()\n"
            "        defer { lock.unlock() }\n"
            "        if let result = cached.object(forKey: key as NSString) { return result.keys }\n"
            "        let messages = Set(UserDefaults.standard.stringArray(forKey: key) ?? [])\n"
            "        cached.setObject(CachedMessages(messages), forKey: key as NSString, cost: messages.count)\n"
            "        return messages\n"
            "    }\n"
            "\n"
            "    fileprivate static func record(accountPeerId: PeerId, id: MessageId) {\n"
            "        let key = storageKey(accountPeerId: accountPeerId, peerId: id.peerId)\n"
            "        let msgKey = messageKey(id)\n"
            "        lock.lock()\n"
            "        defer { lock.unlock() }\n"
            "        var ordered = UserDefaults.standard.stringArray(forKey: key) ?? []\n"
            "        var messages = cached.object(forKey: key as NSString)?.keys ?? Set(ordered)\n"
            "        if messages.insert(msgKey).inserted {\n"
            "            ordered.append(msgKey)\n"
            "            if ordered.count > maxMessagesPerPeer {\n"
            "                let overflow = ordered.count - maxMessagesPerPeer\n"
            "                ordered.removeFirst(overflow)\n"
            "                messages = Set(ordered)\n"
            "            }\n"
            "            cached.setObject(CachedMessages(messages), forKey: key as NSString, cost: messages.count)\n"
            "            UserDefaults.standard.set(ordered, forKey: key)\n"
            "            var seen = Set<String>()\n"
            "            var peers = (UserDefaults.standard.stringArray(forKey: peerIndexKey) ?? []).filter {\n"
            "                $0 != key && isMessageStorageKey($0) && seen.insert($0).inserted\n"
            "            }\n"
            "            peers.append(key)\n"
            "            if peers.count > maxTrackedPeers {\n"
            "                let overflow = peers.count - maxTrackedPeers\n"
            "                for stalePeerKey in peers.prefix(overflow) {\n"
            "                    cached.removeObject(forKey: stalePeerKey as NSString)\n"
            "                    UserDefaults.standard.removeObject(forKey: stalePeerKey)\n"
            "                }\n"
            "                peers.removeFirst(overflow)\n"
            "            }\n"
            "            UserDefaults.standard.set(peers, forKey: peerIndexKey)\n"
            "        }\n"
            "    }\n"
            "}\n"
            "\n"
            "func _internal_aorusBurnViewOnceMessage(postbox: Postbox, accountPeerId: PeerId, messageId: MessageId) -> Signal<Void, NoError> {\n"
            "    return postbox.transaction { transaction -> Void in\n"
            "        guard let message = transaction.getMessage(messageId), message.flags.contains(.Incoming),\n"
            "              message.minAutoremoveOrClearTimeout == viewOnceTimeout else {\n"
            "            return\n"
            "        }\n"
            "        guard !message.media.contains(where: { $0 is TelegramMediaExpiredContent }) else {\n"
            "            return\n"
            "        }\n"
            "        var updatedAttributes = message.attributes\n"
            "        var updatedMedia = message.media\n"
            "        let timestamp = Int32(CFAbsoluteTimeGetCurrent() + NSTimeIntervalSince1970)\n"
            "\n"
            "        for i in 0 ..< updatedAttributes.count {\n"
            "            if let attribute = updatedAttributes[i] as? ConsumableContentMessageAttribute, !attribute.consumed {\n"
            "                updatedAttributes[i] = ConsumableContentMessageAttribute(consumed: true)\n"
            "            } else if let attribute = updatedAttributes[i] as? AutoremoveTimeoutMessageAttribute, attribute.countdownBeginTime == nil || attribute.countdownBeginTime == 0 {\n"
            "                updatedAttributes[i] = AutoremoveTimeoutMessageAttribute(timeout: attribute.timeout, countdownBeginTime: timestamp)\n"
            "            } else if let attribute = updatedAttributes[i] as? AutoclearTimeoutMessageAttribute, attribute.countdownBeginTime == nil || attribute.countdownBeginTime == 0 {\n"
            "                updatedAttributes[i] = AutoclearTimeoutMessageAttribute(timeout: attribute.timeout, countdownBeginTime: timestamp)\n"
            "            }\n"
            "        }\n"
            "\n"
            "        if message.id.peerId.namespace == Namespaces.Peer.SecretChat {\n"
            "            if let state = transaction.getPeerChatState(message.id.peerId) as? SecretChatState {\n"
            "                var layer: SecretChatLayer?\n"
            "                switch state.embeddedState {\n"
            "                    case .terminated, .handshake:\n"
            "                        break\n"
            "                    case .basicLayer:\n"
            "                        layer = .layer8\n"
            "                    case let .sequenceBasedLayer(sequenceState):\n"
            "                        layer = sequenceState.layerNegotiationState.activeLayer.secretChatLayer\n"
            "                }\n"
            "                if let layer = layer, let globallyUniqueId = message.globallyUniqueId {\n"
            "                    let updatedState = addSecretChatOutgoingOperation(transaction: transaction, peerId: message.id.peerId, operation: .readMessagesContent(layer: layer, actionGloballyUniqueId: Int64.random(in: Int64.min ... Int64.max), globallyUniqueIds: [globallyUniqueId]), state: state)\n"
            "                    if updatedState != state {\n"
            "                        transaction.setPeerChatState(message.id.peerId, state: updatedState)\n"
            "                    }\n"
            "                }\n"
            "            }\n"
            "            _internal_deleteMessages(transaction: transaction, mediaBox: postbox.mediaBox, ids: [message.id])\n"
            "            return\n"
            "        }\n"
            "\n"
            "        addSynchronizeConsumeMessageContentsOperation(transaction: transaction, messageIds: [message.id], aorusExplicitBurn: true)\n"
            "        AorusBurnedViewOnceHistory.record(accountPeerId: accountPeerId, id: message.id)\n"
            "        var resourceIds: [MediaResourceId] = []\n"
            "        addMessageMediaResourceIdsToRemove(message: message, resourceIds: &resourceIds)\n"
            "        if !resourceIds.isEmpty {\n"
            "            let _ = postbox.mediaBox.removeCachedResources(Array(Set(resourceIds)), force: true).startStandalone()\n"
            "        }\n"
            "        for i in 0 ..< updatedMedia.count {\n"
            "            if updatedMedia[i] is TelegramMediaImage {\n"
            "                updatedMedia[i] = TelegramMediaExpiredContent(data: .image)\n"
            "            } else if let file = updatedMedia[i] as? TelegramMediaFile {\n"
            "                if file.isInstantVideo {\n"
            "                    updatedMedia[i] = TelegramMediaExpiredContent(data: .videoMessage)\n"
            "                } else if file.isVoice {\n"
            "                    updatedMedia[i] = TelegramMediaExpiredContent(data: .voiceMessage)\n"
            "                } else {\n"
            "                    updatedMedia[i] = TelegramMediaExpiredContent(data: .file)\n"
            "                }\n"
            "            }\n"
            "        }\n"
            "        transaction.updateMessage(message.id, update: { currentMessage in\n"
            "            var storeForwardInfo: StoreMessageForwardInfo?\n"
            "            if let forwardInfo = currentMessage.forwardInfo {\n"
            "                storeForwardInfo = StoreMessageForwardInfo(authorId: forwardInfo.author?.id, sourceId: forwardInfo.source?.id, sourceMessageId: forwardInfo.sourceMessageId, date: forwardInfo.date, authorSignature: forwardInfo.authorSignature, psaType: forwardInfo.psaType, flags: forwardInfo.flags)\n"
            "            }\n"
            "            return .update(StoreMessage(id: currentMessage.id, customStableId: nil, globallyUniqueId: currentMessage.globallyUniqueId, groupingKey: currentMessage.groupingKey, threadId: currentMessage.threadId, timestamp: currentMessage.timestamp, flags: StoreMessageFlags(currentMessage.flags), tags: currentMessage.tags, globalTags: currentMessage.globalTags, localTags: currentMessage.localTags, forwardInfo: storeForwardInfo, authorId: currentMessage.author?.id, text: currentMessage.text, attributes: updatedAttributes, media: updatedMedia))\n"
            "        })\n"
            "    }\n"
            "}\n"
            "\n"
        )
        t = _edit(
            t,
            "func _internal_markMessageContentAsConsumedInteractively(postbox: Postbox, messageId: MessageId) -> Signal<Void, NoError> {\n",
            helper + "func _internal_markMessageContentAsConsumedInteractively(postbox: Postbox, messageId: MessageId) -> Signal<Void, NoError> {\n",
            "MarkMessageContentAsConsumedInteractively helper",
        )
        consume_path.write_text(t, encoding="utf-8")

    # 2. TelegramEngineMessages.swift — expose aorusBurnViewOnceMessage
    engine_path = tg / "submodules/TelegramCore/Sources/TelegramEngine/Messages/TelegramEngineMessages.swift"
    t = engine_path.read_text(encoding="utf-8")
    if "func aorusBurnViewOnceMessage(" not in t:
        t = _edit(
            t,
            "        public func markMessageContentAsConsumedInteractively(messageId: MessageId) -> Signal<Void, NoError> {\n",
            "        public func aorusBurnViewOnceMessage(messageId: MessageId) -> Signal<Void, NoError> {\n"
            "            return _internal_aorusBurnViewOnceMessage(postbox: self.account.postbox, accountPeerId: self.account.peerId, messageId: messageId)\n"
            "        }\n\n"
            "        public func markMessageContentAsConsumedInteractively(messageId: MessageId) -> Signal<Void, NoError> {\n",
            "TelegramEngineMessages aorusBurnViewOnceMessage",
        )
        engine_path.write_text(t, encoding="utf-8")

    # 3. Keep explicit burns with the account's own Postbox operation, including across restart.
    model_path = tg / "submodules/TelegramCore/Sources/SyncCore/SyncCore_SynchronizeConsumeMessageContentsOperation.swift"
    t = model_path.read_text(encoding="utf-8")
    if "aorusExplicitBurnIds" not in t:
        t = _edit(
            t,
            "    public let messageIds: [MessageId]\n",
            "    public let messageIds: [MessageId]\n"
            "    public let aorusExplicitBurnIds: [MessageId]\n",
            "consume operation fields",
        )
        t = _edit(
            t,
            "    public init(messageIds: [MessageId]) {\n"
            "        self.messageIds = messageIds\n",
            "    public init(messageIds: [MessageId], aorusExplicitBurnIds: [MessageId] = []) {\n"
            "        self.messageIds = messageIds\n"
            "        self.aorusExplicitBurnIds = aorusExplicitBurnIds\n",
            "consume operation initializer",
        )
        t = _edit(
            t,
            '        self.messageIds = MessageId.decodeArrayFromBuffer(decoder.decodeBytesForKeyNoCopy("i")!)\n',
            '        self.messageIds = decoder.decodeBytesForKeyNoCopy("i").map(MessageId.decodeArrayFromBuffer) ?? []\n'
            '        self.aorusExplicitBurnIds = decoder.decodeBytesForKeyNoCopy("agBurn").map(MessageId.decodeArrayFromBuffer) ?? []\n',
            "consume operation decoding",
        )
        t = _edit(
            t,
            '        encoder.encodeBytes(buffer, forKey: "i")\n',
            '        encoder.encodeBytes(buffer, forKey: "i")\n'
            "        if !self.aorusExplicitBurnIds.isEmpty {\n"
            "            let burns = WriteBuffer()\n"
            "            MessageId.encodeArrayToBuffer(self.aorusExplicitBurnIds, buffer: burns)\n"
            '            encoder.encodeBytes(burns, forKey: "agBurn")\n'
            "        }\n",
            "consume operation encoding",
        )
        model_path.write_text(t, encoding="utf-8")

    enqueue_path = tg / "submodules/TelegramCore/Sources/State/SynchronizeConsumeMessageContentsOperation.swift"
    t = enqueue_path.read_text(encoding="utf-8")
    if "aorusExplicitBurn:" not in t:
        t = _edit(
            t,
            "func addSynchronizeConsumeMessageContentsOperation(transaction: Transaction, messageIds: [MessageId]) {",
            "func addSynchronizeConsumeMessageContentsOperation(transaction: Transaction, messageIds: [MessageId], aorusExplicitBurn: Bool = false) {",
            "enqueue consume operation",
        )
        t = _edit(
            t,
            "SynchronizeConsumeMessageContentsOperation(messageIds: messageIds)",
            "SynchronizeConsumeMessageContentsOperation(messageIds: messageIds, aorusExplicitBurnIds: aorusExplicitBurn ? messageIds : [])",
            "save burn metadata in peer operation",
        )
        enqueue_path.write_text(t, encoding="utf-8")

    # 4. Legacy and lean synchronization apply the same consent check.
    sync_path = tg / "submodules/TelegramCore/Sources/State/ManagedSynchronizeConsumeMessageContentsOperations.swift"
    t = sync_path.read_text(encoding="utf-8")
    if "aorusExplicitBurnIds" not in t:
        t = _edit(
            t,
            "            var messageIds: [MessageId] = []\n",
            "            var messageIds: [MessageId] = []\n"
            "            var aorusExplicitBurnIds = Set<MessageId>()\n",
            "lean operation burn ids",
        )
        t = _edit(
            t,
            "                if let operation = entry.contents as? SynchronizeConsumeMessageContentsOperation {\n"
            "                    for id in operation.messageIds where !seen.contains(id) {\n",
            "                if let operation = entry.contents as? SynchronizeConsumeMessageContentsOperation {\n"
            "                    let operationBurns = Set(operation.aorusExplicitBurnIds)\n"
            "                    aorusExplicitBurnIds.formUnion(operation.messageIds.filter { operationBurns.contains($0) })\n"
            "                    for id in operation.messageIds where !seen.contains(id) {\n",
            "lean operation burn merge",
        )
        t = _edit(
            t,
            "operation: SynchronizeConsumeMessageContentsOperation(messageIds: messageIds), once: attempt",
            "operation: SynchronizeConsumeMessageContentsOperation(messageIds: messageIds, aorusExplicitBurnIds: Array(aorusExplicitBurnIds)), once: attempt",
            "serialize merged lean operation",
        )
        t = _edit(
            t,
            "    if aorusGhostActive {\n"
            "        return .complete()\n"
            "    }\n",
            "    let explicitBurns = Set(operation.aorusExplicitBurnIds)\n"
            "    let aorusEffectiveMessageIds = operation.messageIds.filter { $0.peerId == peerId && (!aorusGhostActive || explicitBurns.contains($0)) }\n"
            "    if aorusEffectiveMessageIds.isEmpty {\n"
            "        return .complete()\n"
            "    }\n",
            "GhostMode burn bypass",
        )
        t = _edit(
            t,
            "Api.functions.messages.readMessageContents(id: operation.messageIds.map { $0.id })",
            "Api.functions.messages.readMessageContents(id: aorusEffectiveMessageIds.map { $0.id })",
            "readMessageContents effective ids",
        )
        t = _edit(
            t,
            "Api.functions.channels.readMessageContents(channel: inputChannel, id: operation.messageIds.map { $0.id })",
            "Api.functions.channels.readMessageContents(channel: inputChannel, id: aorusEffectiveMessageIds.map { $0.id })",
            "channels.readMessageContents effective ids",
        )
        sync_path.write_text(t, encoding="utf-8")


def _patch_share_button_flame(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Components/Chat/ChatMessageShareButton/Sources/ChatMessageShareButton.swift"
    t = path.read_text(encoding="utf-8")
    if "aorusIsBurnViewOnce" in t:
        return
    t = _edit(
        t,
        "aorusIsTranslate: Bool = false, aorusIsTranscribe: Bool = false, aorusForceShare: Bool = false) -> CGSize {",
        "aorusIsTranslate: Bool = false, aorusIsTranscribe: Bool = false, aorusForceShare: Bool = false, aorusIsBurnViewOnce: Bool = false) -> CGSize {",
        "ChatMessageShareButton signature",
    )
    t = _edit(
        t,
        "            if aorusIsTranslate {\n",
        "            if aorusIsBurnViewOnce {\n"
        "                updatedIconImage = generateTintedImage(image: UIImage(bundleImageName: \"Chat/Links/Flame\"), color: bubbleVariableColor(variableColor: presentationData.theme.theme.chat.message.shareButtonForegroundColor, wallpaper: presentationData.theme.wallpaper))\n"
        "            } else if aorusIsTranslate {\n",
        "ChatMessageShareButton flame icon",
    )
    t = _edit(
        t,
        "            if isSummarize || message.adAttribute != nil {\n"
        "                topLabel = nil\n",
        "            if aorusIsBurnViewOnce {\n"
        "                topLabel = presentationData.strings.Chat_PlayOnceMesasgeCloseAndDelete\n"
        "            } else if isSummarize || message.adAttribute != nil {\n"
        "                topLabel = nil\n",
        "ChatMessageShareButton flame accessibilityLabel",
    )
    path.write_text(t, encoding="utf-8")


def _patch_interaction_and_history(tg: Path) -> None:
    entries_path = tg / "submodules/TelegramUI/Sources/ChatHistoryEntriesForView.swift"
    t = entries_path.read_text(encoding="utf-8")
    if "aorusBurnedByPeer" not in t:
        anchor = "    loop: for entry in view.entries {\n        var message = entry.message.withAppliedEphemeralReplacementMessage()\n"
        t = _edit(
            t, anchor,
            "    var aorusBurnedByPeer: [PeerId: Set<String>] = [:]\n"
            + anchor
            + "        if message.minAutoremoveOrClearTimeout == viewOnceTimeout || message.media.contains(where: { $0 is TelegramMediaExpiredContent }) {\n"
            "            let peerId = message.id.peerId\n"
            "            let burned = aorusBurnedByPeer[peerId] ?? AorusBurnedViewOnceHistory.hiddenMessages(accountPeerId: context.account.peerId, peerId: peerId)\n"
            "            aorusBurnedByPeer[peerId] = burned\n"
            "            if burned.contains(AorusBurnedViewOnceHistory.messageKey(message.id)) { continue loop }\n"
            "        }\n",
            "omit explicitly burned records from chat history",
        )
        entries_path.write_text(t, encoding="utf-8")

    # 1. ChatControllerInteraction
    inter_path = tg / "submodules/TelegramUI/Components/ChatControllerInteraction/Sources/ChatControllerInteraction.swift"
    t = inter_path.read_text(encoding="utf-8")
    if "aorusBurnViewOnceMessage" not in t:
        t = _edit(
            t,
            "    public var feedMentionTapped: ((EngineMessage.Id) -> Void)?\n",
            "    public var feedMentionTapped: ((EngineMessage.Id) -> Void)?\n"
            "    public var aorusBurnViewOnceMessage: ((EngineMessage.Id) -> Void)?\n",
            "ChatControllerInteraction callback",
        )
        inter_path.write_text(t, encoding="utf-8")

    # 2. ChatController.swift wiring
    chat_path = tg / "submodules/TelegramUI/Sources/ChatController.swift"
    t = chat_path.read_text(encoding="utf-8")
    if "controllerInteraction.aorusBurnViewOnceMessage" not in t:
        t = _edit(
            t,
            "        controllerInteraction.feedMentionTapped = { [weak self] messageId in\n"
            "            self?.chatDisplayNode.historyNode.beginFeedVisitAction(.openLink(.inApp), messageId: messageId)\n"
            "        }\n",
            "        controllerInteraction.feedMentionTapped = { [weak self] messageId in\n"
            "            self?.chatDisplayNode.historyNode.beginFeedVisitAction(.openLink(.inApp), messageId: messageId)\n"
            "        }\n"
            "        controllerInteraction.aorusBurnViewOnceMessage = { [weak self] messageId in\n"
            "            self?.chatDisplayNode.historyNode.aorusBurnViewOnceMessage(id: messageId)\n"
            "        }\n",
            "ChatController interaction wiring",
        )
        chat_path.write_text(t, encoding="utf-8")

    # 3. ChatHistoryListNode.swift — native DustEffectLayer burn + engine consume
    hist_path = tg / "submodules/TelegramUI/Sources/ChatHistoryListNode.swift"
    t = hist_path.read_text(encoding="utf-8")
    if "func aorusBurnViewOnceMessage(id:" not in t:
        burn_method = (
            f"    {MARK}\n"
            "    private var aorusBurnsInFlight = Set<EngineMessage.Id>()\n"
            "\n"
            "    public func aorusBurnViewOnceMessage(id: EngineMessage.Id) {\n"
            "        guard self.aorusBurnsInFlight.insert(id).inserted else { return }\n"
            "        var targetNode: ChatMessageItemView?\n"
            "        self.forEachItemNode { itemNode in\n"
            "            guard targetNode == nil, let messageNode = itemNode as? ChatMessageItemView, let item = messageNode.item else {\n"
            "                return\n"
            "            }\n"
            "            if item.content.contains(where: { $0.0.id == id }) {\n"
            "                targetNode = messageNode\n"
            "            }\n"
            "        }\n"
            "        if self.feedback == nil {\n"
            "            self.feedback = HapticFeedback()\n"
            "        }\n"
            "        self.feedback?.impact(.medium)\n"
            "        if self.allowDustEffect, let itemNode = targetNode, itemNode.bounds.height <= 1800.0, let (image, subFrame) = itemNode.makeContentSnapshot() {\n"
            "            if self.dustEffectLayer == nil {\n"
            "                let dustEffectLayer = DustEffectLayer()\n"
            "                dustEffectLayer.position = self.bounds.center\n"
            "                dustEffectLayer.bounds = CGRect(origin: CGPoint(), size: self.bounds.size)\n"
            "                self.dustEffectLayer = dustEffectLayer\n"
            "                dustEffectLayer.zPosition = 10.0\n"
            "                if self.rotated {\n"
            "                    dustEffectLayer.transform = CATransform3DMakeRotation(CGFloat(Double.pi), 0.0, 0.0, 1.0)\n"
            "                }\n"
            "                self.layer.addSublayer(dustEffectLayer)\n"
            "                dustEffectLayer.becameEmpty = { [weak self] in\n"
            "                    guard let self else {\n"
            "                        return\n"
            "                    }\n"
            "                    self.dustEffectLayer?.removeFromSuperlayer()\n"
            "                    self.dustEffectLayer = nil\n"
            "                }\n"
            "            }\n"
            "            if let dustEffectLayer = self.dustEffectLayer {\n"
            "                let itemFrame = itemNode.layer.convert(subFrame, to: dustEffectLayer)\n"
            "                dustEffectLayer.addItem(frame: itemFrame, image: image)\n"
            "            }\n"
            "        }\n"
            "        let _ = (self.context.engine.messages.aorusBurnViewOnceMessage(messageId: id)\n"
            "        |> deliverOnMainQueue).startStandalone(completed: { [weak self] in\n"
            "            self?.aorusBurnsInFlight.remove(id)\n"
            "        })\n"
            "    }\n\n"
        )
        t = _edit(
            t,
            "    @discardableResult\n"
            "    func beginFeedVisitAction(",
            burn_method
            + "    @discardableResult\n"
            "    func beginFeedVisitAction(",
            "ChatHistoryListNode aorusBurnViewOnceMessage",
        )
        hist_path.write_text(t, encoding="utf-8")

    if "aorusSnapshotNodes" not in t:
        t = _edit(
            t,
            "            var foundItemNodes: [ChatMessageItemView] = []\n",
            "            var foundItemNodes: [ChatMessageItemView] = []\n"
            "            var aorusSnapshotNodes = Set<ObjectIdentifier>()\n",
            "deduplicate album snapshots",
        )
        t = _edit(
            t,
            "                            foundItemNodes.append(itemNode)\n",
            "                            if aorusSnapshotNodes.insert(ObjectIdentifier(itemNode)).inserted {\n"
            "                                foundItemNodes.append(itemNode)\n"
            "                            }\n",
            "capture the visible album only once",
        )
        hist_path.write_text(t, encoding="utf-8")


def _patch_deleted_snapshot(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Components/Chat/ChatMessageBubbleItemNode/Sources/ChatMessageBubbleItemNode.swift"
    t = path.read_text(encoding="utf-8")
    marker = "        let aorusSnapshotOpacity = self.mainContextSourceNode.contentNode.alpha\n"
    if marker in t:
        return
    start = t.index("    override public func makeContentSnapshot() -> (UIImage, CGRect)? {")
    end = t.index("    /// Draws the wallpaper backdrop", start)
    snapshot = t[start:end]
    snapshot = _edit(
        snapshot,
        "        UIGraphicsBeginImageContextWithOptions(self.backgroundNode.view.bounds.size, false, 0.0)\n"
        "        let context = UIGraphicsGetCurrentContext()!\n",
        "        let size = self.backgroundNode.view.bounds.size\n"
        "        guard size.width > 0, size.height > 0 else { return nil }\n"
        "        UIGraphicsBeginImageContextWithOptions(size, false, 0.0)\n"
        "        defer { UIGraphicsEndImageContext() }\n"
        "        guard let context = UIGraphicsGetCurrentContext() else { return nil }\n"
        + marker
        + "        // Compose the backdrop, bubble and content before applying the live row's group opacity.\n"
        "        if aorusSnapshotOpacity < 1.0 {\n"
        "            context.setAlpha(aorusSnapshotOpacity)\n"
        "            context.beginTransparencyLayer(auxiliaryInfo: nil)\n"
        "        }\n",
        "preserve the deleted bubble's grouped alpha in the dust texture",
    )
    snapshot = _edit(
        snapshot,
        "        let image = UIGraphicsGetImageFromCurrentImageContext()\n"
        "        UIGraphicsEndImageContext()\n",
        "        if aorusSnapshotOpacity < 1.0 { context.endTransparencyLayer() }\n"
        "        let image = UIGraphicsGetImageFromCurrentImageContext()\n",
        "complete the transparency group before capturing",
    )
    path.write_text(t[:start] + snapshot + t[end:], encoding="utf-8")


def _patch_bubble_node(tg: Path, licensed_once: str, license_lock_key: str) -> None:
    path = tg / "submodules/TelegramUI/Components/Chat/ChatMessageBubbleItemNode/Sources/ChatMessageBubbleItemNode.swift"
    t = path.read_text(encoding="utf-8")
    if "aorusBurnButtonNode" in t:
        return

    # 1. Property
    t = _edit(
        t,
        "    private var aorusTranslate2ButtonNode: ChatMessageShareButton?\n",
        "    private var aorusTranslate2ButtonNode: ChatMessageShareButton?\n"
        "    private var aorusBurnButtonNode: ChatMessageShareButton?\n",
        "bubble property",
    )

    # 2. Register in deleted-buttons dim tracking
    t = _edit(
        t,
        "let aorusSideButtonsBefore = Set([strongSelf.summarizeButtonNode, strongSelf.aorusTranslateButtonNode, strongSelf.aorusTranslate2ButtonNode, strongSelf.aorusWallShareButtonNode, strongSelf.shareButtonNode].compactMap",
        "let aorusSideButtonsBefore = Set([strongSelf.summarizeButtonNode, strongSelf.aorusTranslateButtonNode, strongSelf.aorusTranslate2ButtonNode, strongSelf.aorusBurnButtonNode, strongSelf.aorusWallShareButtonNode, strongSelf.shareButtonNode].compactMap",
        "bubble deleted tracking before",
    )
    t = _edit(
        t,
        "for aorusSideButton in [strongSelf.summarizeButtonNode, strongSelf.aorusTranslateButtonNode, strongSelf.aorusTranslate2ButtonNode, strongSelf.aorusWallShareButtonNode, strongSelf.shareButtonNode].compactMap({ $0 })",
        "for aorusSideButton in [strongSelf.summarizeButtonNode, strongSelf.aorusTranslateButtonNode, strongSelf.aorusTranslate2ButtonNode, strongSelf.aorusBurnButtonNode, strongSelf.aorusWallShareButtonNode, strongSelf.shareButtonNode].compactMap({ $0 })",
        "bubble deleted tracking after",
    )

    # 3. Instantiation / removal (ONLY on incoming non-expired view-once media, never outgoing, never preview)
    audio_or_round_expr = (
        f"(!UserDefaults.standard.bool(forKey: \"{license_lock_key}\") && !UserDefaults.standard.bool(forKey: \"aorusgram_one_time_voice_burn\"))"
    )
    inst_anchor = "        if aorusAllowQuickButtons && aorusNeedsSubTranslate {\n"
    burn_inst = (
        f"        {MARK}: incoming view-once photo, video, voice, or bubbled round video\n"
        "        let aorusIsViewOnceAudioOrRound = item.message.media.contains(where: { ($0 as? TelegramMediaFile).map { $0.isVoice || $0.isInstantVideo } ?? false })\n"
        "        let aorusNeedsBurnButton = incoming && !item.presentationData.isPreview && !item.message.flags.contains(.Sending) && item.message.minAutoremoveOrClearTimeout == viewOnceTimeout && !item.message.media.contains(where: { $0 is TelegramMediaExpiredContent }) && (aorusIsViewOnceAudioOrRound ? "
        + audio_or_round_expr
        + " : "
        + licensed_once
        + ")\n"
        "        if aorusAllowQuickButtons && aorusNeedsBurnButton {\n"
        "            if strongSelf.aorusBurnButtonNode == nil {\n"
        "                let aorusBurnButtonNode = ChatMessageShareButton()\n"
        "                strongSelf.aorusBurnButtonNode = aorusBurnButtonNode\n"
        "                strongSelf.insertSubnode(aorusBurnButtonNode, belowSubnode: strongSelf.messageAccessibilityArea)\n"
        "                aorusBurnButtonNode.pressed = { [weak strongSelf] in\n"
        "                    strongSelf?.aorusBurnViewOnce()\n"
        "                }\n"
        "                if animation.isAnimated {\n"
        "                    aorusBurnButtonNode.layer.animateAlpha(from: 0.0, to: 1.0, duration: 0.2)\n"
        "                    aorusBurnButtonNode.layer.animateScale(from: 0.1, to: 1.0, duration: 0.2)\n"
        "                }\n"
        "            }\n"
        "        } else if let aorusBurnButtonNode = strongSelf.aorusBurnButtonNode {\n"
        "            strongSelf.aorusBurnButtonNode = nil\n"
        "            if animation.isAnimated {\n"
        "                aorusBurnButtonNode.layer.animateAlpha(from: 1.0, to: 0.0, duration: 0.2, removeOnCompletion: false)\n"
        "                aorusBurnButtonNode.layer.animateScale(from: 1.0, to: 0.1, duration: 0.2, removeOnCompletion: false, completion: { [weak aorusBurnButtonNode] _ in\n"
        "                    aorusBurnButtonNode?.removeFromSupernode()\n"
        "                })\n"
        "            } else {\n"
        "                aorusBurnButtonNode.removeFromSupernode()\n"
        "            }\n"
        "        }\n"
    )
    t = _edit(t, inst_anchor, burn_inst + inst_anchor, "bubble burn instantiation")

    # 4. Layout in both immediate and animated blocks (stacked cleanly above lower side buttons)
    summ_anchor = (
        "            if let summarizeButtonNode = strongSelf.summarizeButtonNode {\n"
        "                let buttonSize = summarizeButtonNode.update(presentationData: item.presentationData, controllerInteraction: item.controllerInteraction, chatLocation: item.chatLocation, subject: item.associatedData.subject, message: EngineMessage(item.message), accountPeerId: item.context.account.peerId, disableComments: disablesComments, isSummarize: true)\n"
    )
    burn_frame = (
        "            if let aorusBurnButtonNode = strongSelf.aorusBurnButtonNode {\n"
        "                let buttonSize = aorusBurnButtonNode.update(presentationData: item.presentationData, controllerInteraction: item.controllerInteraction, chatLocation: item.chatLocation, subject: item.associatedData.subject, message: EngineMessage(item.message), accountPeerId: item.context.account.peerId, disableComments: true, aorusIsBurnViewOnce: true)\n"
        "                var buttonFrame = CGRect(origin: CGPoint(x: !incoming ? backgroundFrame.minX - buttonSize.width - 8.0 : backgroundFrame.maxX + 8.0, y: backgroundFrame.maxY - buttonSize.width - 1.0), size: buttonSize)\n"
        "                if needsShareButton {\n"
        "                    buttonFrame.origin.y -= (buttonSize.height + 6.0)\n"
        "                }\n"
        "                if strongSelf.aorusTranslateButtonNode != nil {\n"
        "                    buttonFrame.origin.y -= (buttonSize.height + 6.0)\n"
        "                }\n"
        "                if strongSelf.aorusTranslate2ButtonNode != nil {\n"
        "                    buttonFrame.origin.y -= (buttonSize.height + 6.0)\n"
        "                }\n"
        "                if let shareButtonOffset = shareButtonOffset {\n"
        "                    if incoming {\n"
        "                        buttonFrame.origin.x = shareButtonOffset.x\n"
        "                    }\n"
        "                    buttonFrame.origin.y = buttonFrame.origin.y + shareButtonOffset.y - (buttonSize.height - 30.0)\n"
        "                } else if !disablesComments {\n"
        "                    buttonFrame.origin.y = buttonFrame.origin.y - (buttonSize.height - 30.0)\n"
        "                }\n"
        "                if isSidePanelOpen {\n"
        "                    buttonFrame.origin.x -= buttonFrame.width * 0.5\n"
        "                    buttonFrame.origin.y += buttonFrame.height * 0.5\n"
        "                }\n"
        "                animation.animator.updatePosition(layer: aorusBurnButtonNode.layer, position: buttonFrame.center, completion: nil)\n"
        "                animation.animator.updateBounds(layer: aorusBurnButtonNode.layer, bounds: CGRect(origin: CGPoint(), size: buttonFrame.size), completion: nil)\n"
        "                animation.animator.updateAlpha(layer: aorusBurnButtonNode.layer, alpha: (isCurrentlyPlayingMedia || isSidePanelOpen) ? 0.0 : aorusSideButtonAlpha, completion: nil)\n"
        "                animation.animator.updateScale(layer: aorusBurnButtonNode.layer, scale: (isCurrentlyPlayingMedia || isSidePanelOpen) ? 0.001 : 1.0, completion: nil)\n"
        "            }\n"
    )
    n_summ = t.count(summ_anchor)
    if n_summ < 1:
        raise RuntimeError("ViewOnceBurn: bubble summarize frame anchor not found")
    t = t.replace(summ_anchor, burn_frame + summ_anchor)

    # 5. Hit testing (recognizer + view hitTest) + updateAbsoluteRect
    t = _edit(
        t,
        "                if let aorusTranslate2ButtonNode = strongSelf.aorusTranslate2ButtonNode, aorusTranslate2ButtonNode.frame.contains(point) {\n"
        "                    return .fail\n"
        "                }\n",
        "                if let aorusTranslate2ButtonNode = strongSelf.aorusTranslate2ButtonNode, aorusTranslate2ButtonNode.frame.contains(point) {\n"
        "                    return .fail\n"
        "                }\n"
        "                if let aorusBurnButtonNode = strongSelf.aorusBurnButtonNode, aorusBurnButtonNode.frame.contains(point) {\n"
        "                    return .fail\n"
        "                }\n",
        "bubble recognizer hittest",
    )
    t = _edit(
        t,
        "        if let aorusTranslate2ButtonNode = self.aorusTranslate2ButtonNode, aorusTranslate2ButtonNode.frame.contains(point) {\n"
        "            return aorusTranslate2ButtonNode.view.hitTest(self.view.convert(point, to: aorusTranslate2ButtonNode.view), with: event)\n"
        "        }\n",
        "        if let aorusTranslate2ButtonNode = self.aorusTranslate2ButtonNode, aorusTranslate2ButtonNode.frame.contains(point) {\n"
        "            return aorusTranslate2ButtonNode.view.hitTest(self.view.convert(point, to: aorusTranslate2ButtonNode.view), with: event)\n"
        "        }\n"
        "        if let aorusBurnButtonNode = self.aorusBurnButtonNode, aorusBurnButtonNode.frame.contains(point) {\n"
        "            return aorusBurnButtonNode.view.hitTest(self.view.convert(point, to: aorusBurnButtonNode.view), with: event)\n"
        "        }\n",
        "bubble view hittest",
    )
    t = _edit(
        t,
        "        if let aorusTranslate2ButtonNode = self.aorusTranslate2ButtonNode {\n"
        "            var aorusTranslate2ButtonNodeFrame = aorusTranslate2ButtonNode.frame\n"
        "            aorusTranslate2ButtonNodeFrame.origin.x += rect.minX\n"
        "            aorusTranslate2ButtonNodeFrame.origin.y += rect.minY\n\n"
        "            aorusTranslate2ButtonNode.updateAbsoluteRect(aorusTranslate2ButtonNodeFrame, within: containerSize)\n"
        "        }\n",
        "        if let aorusTranslate2ButtonNode = self.aorusTranslate2ButtonNode {\n"
        "            var aorusTranslate2ButtonNodeFrame = aorusTranslate2ButtonNode.frame\n"
        "            aorusTranslate2ButtonNodeFrame.origin.x += rect.minX\n"
        "            aorusTranslate2ButtonNodeFrame.origin.y += rect.minY\n\n"
        "            aorusTranslate2ButtonNode.updateAbsoluteRect(aorusTranslate2ButtonNodeFrame, within: containerSize)\n"
        "        }\n"
        "        if let aorusBurnButtonNode = self.aorusBurnButtonNode {\n"
        "            var aorusBurnButtonNodeFrame = aorusBurnButtonNode.frame\n"
        "            aorusBurnButtonNodeFrame.origin.x += rect.minX\n"
        "            aorusBurnButtonNodeFrame.origin.y += rect.minY\n\n"
        "            aorusBurnButtonNode.updateAbsoluteRect(aorusBurnButtonNodeFrame, within: containerSize)\n"
        "        }\n",
        "bubble absoluteRect",
    )

    # 6. Action method
    t = _edit(
        t,
        "    private func toggleSummarization() {\n",
        "    private func aorusBurnViewOnce() {\n"
        "        guard let item = self.item, item.message.effectivelyIncoming(item.context.account.peerId) else { return }\n"
        "        if item.associatedData.currentlyPlayingMessageId == item.message.index {\n"
        "            item.context.sharedContext.mediaManager.setPlaylist(nil, type: .voice, control: .playback(.pause))\n"
        "        }\n"
        "        item.controllerInteraction.aorusBurnViewOnceMessage?(item.message.id)\n"
        "    }\n\n"
        "    private func toggleSummarization() {\n",
        "bubble burn method",
    )

    path.write_text(t, encoding="utf-8")


def _patch_instant_video_node(tg: Path, license_lock_key: str) -> None:
    path = tg / "submodules/TelegramUI/Components/Chat/ChatMessageInstantVideoItemNode/Sources/ChatMessageInstantVideoItemNode.swift"
    t = path.read_text(encoding="utf-8")
    if "aorusBurnButtonNode" in t:
        return

    # 1. Property
    t = _edit(
        t,
        "    public var shareButtonNode: ChatMessageShareButton?\n",
        "    public var shareButtonNode: ChatMessageShareButton?\n"
        "    public var aorusBurnButtonNode: ChatMessageShareButton?\n",
        "instant video property",
    )

    # 2. Tap recognizer hit test
    t = _edit(
        t,
        "                if let shareButtonNode = strongSelf.shareButtonNode, shareButtonNode.frame.contains(point) {\n"
        "                    return .fail\n",
        "                if let shareButtonNode = strongSelf.shareButtonNode, shareButtonNode.frame.contains(point) {\n"
        "                    return .fail\n"
        "                } else if let aorusBurnButtonNode = strongSelf.aorusBurnButtonNode, aorusBurnButtonNode.frame.contains(point) {\n"
        "                    return .fail\n",
        "instant video tap recognizer",
    )

    # 3. Capture current burn button node in asyncLayout
    t = _edit(
        t,
        "        let currentShareButtonNode = self.shareButtonNode\n",
        "        let currentShareButtonNode = self.shareButtonNode\n"
        "        let currentAorusBurnButtonNode = self.aorusBurnButtonNode\n",
        "instant video currentBurnButtonNode",
    )

    # 4. Prepare updatedAorusBurnButtonNode (ONLY incoming non-expired view-once round video)
    audio_or_round_expr = (
        f"(!UserDefaults.standard.bool(forKey: \"{license_lock_key}\") && !UserDefaults.standard.bool(forKey: \"aorusgram_one_time_voice_burn\"))"
    )
    t = _edit(
        t,
        "            var updatedShareButtonNode: ChatMessageShareButton?\n"
        "            if needsShareButton {\n"
        "                if currentShareButtonNode != nil {\n"
        "                    updatedShareButtonNode = currentShareButtonNode\n"
        "                } else {\n"
        "                    let buttonNode = ChatMessageShareButton()\n"
        "                    updatedShareButtonNode = buttonNode\n"
        "                }\n"
        "            }\n",
        "            var updatedShareButtonNode: ChatMessageShareButton?\n"
        "            if needsShareButton {\n"
        "                if currentShareButtonNode != nil {\n"
        "                    updatedShareButtonNode = currentShareButtonNode\n"
        "                } else {\n"
        "                    let buttonNode = ChatMessageShareButton()\n"
        "                    updatedShareButtonNode = buttonNode\n"
        "                }\n"
        "            }\n"
        f"            {MARK}\n"
        "            let aorusNeedsBurnButton = incoming && !item.presentationData.isPreview && !item.message.flags.contains(.Sending) && item.message.minAutoremoveOrClearTimeout == viewOnceTimeout && !item.message.media.contains(where: { $0 is TelegramMediaExpiredContent }) && "
        + audio_or_round_expr
        + "\n"
        "            var updatedAorusBurnButtonNode: ChatMessageShareButton?\n"
        "            if aorusNeedsBurnButton {\n"
        "                if currentAorusBurnButtonNode != nil {\n"
        "                    updatedAorusBurnButtonNode = currentAorusBurnButtonNode\n"
        "                } else {\n"
        "                    updatedAorusBurnButtonNode = ChatMessageShareButton()\n"
        "                }\n"
        "            }\n",
        "instant video updatedAorusBurnButtonNode",
    )

    # 5. Apply layout in finishAsyncLayout
    t = _edit(
        t,
        "                        } else if let shareButtonNode = strongSelf.shareButtonNode {\n"
        "                            shareButtonNode.removeFromSupernode()\n"
        "                            strongSelf.shareButtonNode = nil\n"
        "                        }\n",
        "                        } else if let shareButtonNode = strongSelf.shareButtonNode {\n"
        "                            shareButtonNode.removeFromSupernode()\n"
        "                            strongSelf.shareButtonNode = nil\n"
        "                        }\n"
        "                        if let updatedAorusBurnButtonNode = updatedAorusBurnButtonNode {\n"
        "                            if updatedAorusBurnButtonNode !== strongSelf.aorusBurnButtonNode {\n"
        "                                if let aorusBurnButtonNode = strongSelf.aorusBurnButtonNode {\n"
        "                                    aorusBurnButtonNode.removeFromSupernode()\n"
        "                                }\n"
        "                                strongSelf.aorusBurnButtonNode = updatedAorusBurnButtonNode\n"
        "                                strongSelf.addSubnode(updatedAorusBurnButtonNode)\n"
        "                                updatedAorusBurnButtonNode.pressed = { [weak strongSelf] in\n"
        "                                    strongSelf?.aorusBurnViewOnce()\n"
        "                                }\n"
        "                            }\n"
        "                            let buttonSize = updatedAorusBurnButtonNode.update(presentationData: item.presentationData, controllerInteraction: item.controllerInteraction, chatLocation: item.chatLocation, subject: item.associatedData.subject, message: EngineMessage(item.message), accountPeerId: item.context.account.peerId, disableComments: true, aorusIsBurnViewOnce: true)\n"
        "                            updatedAorusBurnButtonNode.alpha = item.message.text.hasSuffix(\"\\u{2063}\\u{2064}\") ? 0.5 : 1.0\n"
        "                            var burnY = videoFrame.maxY - 24.0 - buttonSize.height\n"
        "                            if let shareButtonNode = strongSelf.shareButtonNode {\n"
        "                                burnY = shareButtonNode.frame.minY - 6.0 - buttonSize.height\n"
        "                            }\n"
        "                            updatedAorusBurnButtonNode.frame = CGRect(origin: CGPoint(x: min(params.width - buttonSize.width - 8.0, videoFrame.maxX - 7.0), y: burnY), size: buttonSize)\n"
        "                        } else if let aorusBurnButtonNode = strongSelf.aorusBurnButtonNode {\n"
        "                            aorusBurnButtonNode.removeFromSupernode()\n"
        "                            strongSelf.aorusBurnButtonNode = nil\n"
        "                        }\n",
        "instant video burn layout",
    )

    # 6. View hitTest
    t = _edit(
        t,
        "        if let shareButtonNode = self.shareButtonNode, shareButtonNode.frame.contains(point) {\n"
        "            return shareButtonNode.view.hitTest(self.view.convert(point, to: shareButtonNode.view), with: event)\n"
        "        }\n",
        "        if let shareButtonNode = self.shareButtonNode, shareButtonNode.frame.contains(point) {\n"
        "            return shareButtonNode.view.hitTest(self.view.convert(point, to: shareButtonNode.view), with: event)\n"
        "        }\n"
        "        if let aorusBurnButtonNode = self.aorusBurnButtonNode, aorusBurnButtonNode.frame.contains(point) {\n"
        "            return aorusBurnButtonNode.view.hitTest(self.view.convert(point, to: aorusBurnButtonNode.view), with: event)\n"
        "        }\n",
        "instant video hitTest",
    )

    # 7. makeContentSnapshot + aorusBurnViewOnce (inserted before getMessageContextSourceNode)
    t = _edit(
        t,
        "    override public func getMessageContextSourceNode(stableId: UInt32?) -> ContextExtractedContentContainingNode? {\n",
        "    override public func makeContentSnapshot() -> (UIImage, CGRect)? {\n"
        "        let targetFrame = self.interactiveVideoNode.frame\n"
        "        guard targetFrame.width > 0.0, targetFrame.height > 0.0 else {\n"
        "            return nil\n"
        "        }\n"
        "        UIGraphicsBeginImageContextWithOptions(targetFrame.size, false, 0.0)\n"
        "        guard let context = UIGraphicsGetCurrentContext() else {\n"
        "            return nil\n"
        "        }\n"
        "        context.translateBy(x: -targetFrame.minX, y: -targetFrame.minY)\n"
        "        self.contextSourceNode.contentNode.view.drawHierarchy(in: self.contextSourceNode.contentNode.bounds, afterScreenUpdates: false)\n"
        "        let image = UIGraphicsGetImageFromCurrentImageContext()\n"
        "        UIGraphicsEndImageContext()\n"
        "        guard let image else {\n"
        "            return nil\n"
        "        }\n"
        "        return (image, targetFrame)\n"
        "    }\n\n"
        "    private func aorusBurnViewOnce() {\n"
        "        guard let item = self.item, item.message.effectivelyIncoming(item.context.account.peerId) else { return }\n"
        "        if item.associatedData.currentlyPlayingMessageId == item.message.index {\n"
        "            item.context.sharedContext.mediaManager.setPlaylist(nil, type: .voice, control: .playback(.pause))\n"
        "        }\n"
        "        item.controllerInteraction.aorusBurnViewOnceMessage?(item.message.id)\n"
        "    }\n\n"
        "    override public func getMessageContextSourceNode(stableId: UInt32?) -> ContextExtractedContentContainingNode? {\n",
        "instant video makeContentSnapshot and burn method",
    )

    # 8. animateFrameTransition
    t = _edit(
        t,
        "        if let shareButtonNode = self.shareButtonNode {\n"
        "            let buttonSize = shareButtonNode.frame.size\n"
        "            shareButtonNode.frame = CGRect(origin: CGPoint(x: min(params.width - buttonSize.width - 8.0, videoFrame.maxX - 7.0), y: videoFrame.maxY - 24.0 - buttonSize.height), size: buttonSize)\n"
        "        }\n",
        "        if let shareButtonNode = self.shareButtonNode {\n"
        "            let buttonSize = shareButtonNode.frame.size\n"
        "            shareButtonNode.frame = CGRect(origin: CGPoint(x: min(params.width - buttonSize.width - 8.0, videoFrame.maxX - 7.0), y: videoFrame.maxY - 24.0 - buttonSize.height), size: buttonSize)\n"
        "        }\n"
        "        if let aorusBurnButtonNode = self.aorusBurnButtonNode {\n"
        "            let buttonSize = aorusBurnButtonNode.frame.size\n"
        "            var burnY = videoFrame.maxY - 24.0 - buttonSize.height\n"
        "            if let shareButtonNode = self.shareButtonNode {\n"
        "                burnY = shareButtonNode.frame.minY - 6.0 - buttonSize.height\n"
        "            }\n"
        "            aorusBurnButtonNode.frame = CGRect(origin: CGPoint(x: min(params.width - buttonSize.width - 8.0, videoFrame.maxX - 7.0), y: burnY), size: buttonSize)\n"
        "        }\n",
        "instant video animateFrameTransition",
    )

    # 9. updateAbsoluteRect
    t = _edit(
        t,
        "        if let shareButtonNode = self.shareButtonNode {\n"
        "            var shareButtonNodeFrame = shareButtonNode.frame\n"
        "            shareButtonNodeFrame.origin.x += rect.minX\n"
        "            shareButtonNodeFrame.origin.y += rect.minY\n"
        "            \n"
        "            shareButtonNode.updateAbsoluteRect(shareButtonNodeFrame, within: containerSize)\n"
        "        }\n",
        "        if let shareButtonNode = self.shareButtonNode {\n"
        "            var shareButtonNodeFrame = shareButtonNode.frame\n"
        "            shareButtonNodeFrame.origin.x += rect.minX\n"
        "            shareButtonNodeFrame.origin.y += rect.minY\n"
        "            \n"
        "            shareButtonNode.updateAbsoluteRect(shareButtonNodeFrame, within: containerSize)\n"
        "        }\n"
        "        if let aorusBurnButtonNode = self.aorusBurnButtonNode {\n"
        "            var aorusBurnButtonNodeFrame = aorusBurnButtonNode.frame\n"
        "            aorusBurnButtonNodeFrame.origin.x += rect.minX\n"
        "            aorusBurnButtonNodeFrame.origin.y += rect.minY\n"
        "            \n"
        "            aorusBurnButtonNode.updateAbsoluteRect(aorusBurnButtonNodeFrame, within: containerSize)\n"
        "        }\n",
        "instant video updateAbsoluteRect",
    )

    path.write_text(t, encoding="utf-8")


def patch_view_once_burn(tg: Path, licensed_once: str, license_lock_key: str) -> None:
    _patch_telegram_core(tg)
    _patch_share_button_flame(tg)
    _patch_interaction_and_history(tg)
    _patch_bubble_node(tg, licensed_once, license_lock_key)
    _patch_deleted_snapshot(tg)
    _patch_instant_video_node(tg, license_lock_key)
    print("ViewOnceBurn: native flame burn button + DustEffectLayer disintegration added for all incoming view-once media")
