"""Native Fake Stars paid-message flow and Telegram 13.5 Local Premium / Stars fixes.

1. PendingMessageManager.swift: when Fake Stars is enabled and a message (single or
   grouped/album/forward) carries PaidStarsMessageAttribute, debit AorusFakeStarsStore
   atomically, mark the Postbox message(s) delivered with native checkmarks and delivery
   events, and record a native `.isPaidMessage` transaction receipt — or fail with
   BALANCE_TOO_LOW when Fake Stars are genuinely insufficient so the native top-up sheet
   appears.
2. ChatControllerPaidMessage.swift: use `>=` on the dismissed-warning check, consult
   AorusFakeStarsStore.amount if StarsContext.currentState is still loading, and apply
   `take(1)` on `starsContext.onUpdate` after local top-up so the dual local+server
   emission never sends duplicate messages.
3. StarsPurchaseScreen.swift: clamp `Int32(clamping: requiredStars)` to avoid traps with
   large balances/fees.
4. Stars.swift: keep StarsTransactionsContextImpl live-synced with AorusFakeStarsStore
   changes (new paid-message/conversion rows and immediate clear on toggle OFF).
5. LocalMessageTranscription.swift: restore Telegram 13.5's free on-device voice &
   round-video transcription when Local Premium is enabled on a non-server-Premium account.
6. SharedAccountContext.swift: register own account and apply AorusGramPremium.isEnabled
   before AccountInitialData.premium is computed so Premium limits apply on cold start.
7. ChatControllerLoadDisplayNode.swift: suppress the "Slow Download? Get Premium" upsell
   banner when `self.context.isPremium` is true.
"""
from pathlib import Path


def _edit(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"PaidMessages/13.5: {label}: expected 1 anchor, found {count}")
    return text.replace(old, new, 1)


def patch_paid_messages(tg: Path) -> None:
    pmm = tg / "submodules/TelegramCore/Sources/State/PendingMessageManager.swift"
    text = pmm.read_text(encoding="utf-8")
    if "aorusCompleteLocalPaidMessages" not in text:
        # 1a) Group / album / multi-forward paid messages
        group_anchor = (
            "                    } else if let attribute = attribute as? SuggestedPostMessageAttribute {\n"
            "                        suggestedPost = attribute.apiSuggestedPost(fixMinTime: Int32(Date().timeIntervalSince1970 + 10))\n"
            "                    }\n"
            "                }\n"
            "                                \n"
            "                let sendMessageRequest: Signal<Api.Updates, MTRpcError>\n"
        )
        group_inject = (
            "                    } else if let attribute = attribute as? SuggestedPostMessageAttribute {\n"
            "                        suggestedPost = attribute.apiSuggestedPost(fixMinTime: Int32(Date().timeIntervalSince1970 + 10))\n"
            "                    }\n"
            "                }\n"
            "                if let allowPaidStars, allowPaidStars > 0, AorusFakeStarsStore.isEnabled {\n"
            "                    let aorusIds = messages.map { $0.0.id }\n"
            "                    if !AorusFakeStarsStore.spend(allowPaidStars) {\n"
            "                        queue.async {\n"
            "                            self?.notifyMessageFailure(ids: aorusIds, code: \"BALANCE_TOO_LOW\")\n"
            "                        }\n"
            "                        return failMessages(postbox: postbox, ids: aorusIds, errorCode: \"BALANCE_TOO_LOW\")\n"
            "                    }\n"
            "                    AorusFakeStarsStore.recordPaidMessage(accountPeerId: accountPeerId, peerId: peerId, amount: allowPaidStars, count: Int32(clamping: aorusIds.count), messageId: aorusIds.first)\n"
            "                    return self?.aorusCompleteLocalPaidMessages(postbox: postbox, peerId: peerId, messageIds: aorusIds) ?? .complete()\n"
            "                }\n"
            "                                \n"
            "                let sendMessageRequest: Signal<Api.Updates, MTRpcError>\n"
        )
        text = _edit(text, group_anchor, group_inject, "PendingMessageManager group paid messages")

        # 1b) Single paid message (text, media, voice, video note, sticker, GIF, forward, inline bot)
        single_anchor = (
            "                    } else if let attribute = attribute as? RichTextMessageAttribute {\n"
            "                        apiRichMessage = attribute.apiInputRichMessage(users: apiInputRichMessageUsers(attribute.instantPage, peer: { message.peers[$0] }))\n"
            "                        flags |= Int32(1 << 23)\n"
            "                    }\n"
            "                }\n"
        )
        single_inject = single_anchor + (
            "                if let allowPaidStars, allowPaidStars > 0, AorusFakeStarsStore.isEnabled {\n"
            "                    if !AorusFakeStarsStore.spend(allowPaidStars) {\n"
            "                        queue.async {\n"
            "                            self?.notifyMessageFailure(ids: [messageId], code: \"BALANCE_TOO_LOW\")\n"
            "                        }\n"
            "                        return failMessages(postbox: postbox, ids: [messageId], errorCode: \"BALANCE_TOO_LOW\")\n"
            "                    }\n"
            "                    AorusFakeStarsStore.recordPaidMessage(accountPeerId: accountPeerId, peerId: messageId.peerId, amount: allowPaidStars, count: 1, messageId: messageId)\n"
            "                    return self?.aorusCompleteLocalPaidMessages(postbox: postbox, peerId: messageId.peerId, messageIds: [messageId]) ?? .complete()\n"
            "                }\n"
        )
        text = _edit(text, single_anchor, single_inject, "PendingMessageManager single paid message")

        # 1c) Local delivery helper clearing .Unsent/.Sending/.Failed and firing native delivery subscribers
        helper_anchor = "    private func applyAcknowledgedMessage(postbox: Postbox, message: Message) -> Signal<Void, NoError> {\n"
        helper_code = (
            "    private func aorusCompleteLocalPaidMessages(postbox: Postbox, peerId: PeerId, messageIds: [MessageId]) -> Signal<Void, NoError> {\n"
            "        let queue = self.queue\n"
            "        return postbox.transaction { transaction -> [PeerPendingMessageDelivered] in\n"
            "            AorusFakeGiftsStore.includeInChatList(transaction: transaction, peerId: peerId)\n"
            "            var delivered: [PeerPendingMessageDelivered] = []\n"
            "            for id in messageIds {\n"
            "                var isSilent = false\n"
            "                transaction.updateMessage(id, update: { currentMessage in\n"
            "                    var attributes = currentMessage.attributes\n"
            "                    for i in 0 ..< attributes.count {\n"
            "                        if let attr = attributes[i] as? OutgoingMessageInfoAttribute {\n"
            "                            attributes[i] = attr.withUpdatedAcknowledged(true)\n"
            "                        } else if let attr = attributes[i] as? PaidStarsMessageAttribute {\n"
            "                            attributes[i] = PaidStarsMessageAttribute(stars: attr.stars, postponeSending: false)\n"
            "                        } else if let attr = attributes[i] as? NotificationInfoMessageAttribute {\n"
            "                            if attr.flags.contains(.muted) {\n"
            "                                isSilent = true\n"
            "                            }\n"
            "                        }\n"
            "                    }\n"
            "                    var updatedFlags = StoreMessageFlags(currentMessage.flags)\n"
            "                    updatedFlags.remove(.Unsent)\n"
            "                    updatedFlags.remove(.Sending)\n"
            "                    updatedFlags.remove(.Failed)\n"
            "                    var storeForwardInfo: StoreMessageForwardInfo?\n"
            "                    if let forwardInfo = currentMessage.forwardInfo {\n"
            "                        storeForwardInfo = StoreMessageForwardInfo(authorId: forwardInfo.author?.id, sourceId: forwardInfo.source?.id, sourceMessageId: forwardInfo.sourceMessageId, date: forwardInfo.date, authorSignature: forwardInfo.authorSignature, psaType: forwardInfo.psaType, flags: forwardInfo.flags)\n"
            "                    }\n"
            "                    return .update(StoreMessage(id: currentMessage.id, customStableId: nil, globallyUniqueId: currentMessage.globallyUniqueId, groupingKey: currentMessage.groupingKey, threadId: currentMessage.threadId, timestamp: currentMessage.timestamp, flags: updatedFlags, tags: currentMessage.tags, globalTags: currentMessage.globalTags, localTags: currentMessage.localTags, forwardInfo: storeForwardInfo, authorId: currentMessage.author?.id, text: currentMessage.text, attributes: attributes, media: currentMessage.media))\n"
            "                })\n"
            "                delivered.append(PeerPendingMessageDelivered(id: id, isSilent: isSilent, isPendingProcessing: false))\n"
            "            }\n"
            "            return delivered\n"
            "        }\n"
            "        |> mapToSignal { [weak self] delivered -> Signal<Void, NoError> in\n"
            "            if !delivered.isEmpty {\n"
            "                queue.async {\n"
            "                    if let strongSelf = self, let context = strongSelf.peerSummaryContexts[peerId] {\n"
            "                        for subscriber in context.messageDeliveredSubscribers.copyItems() {\n"
            "                            subscriber(delivered)\n"
            "                        }\n"
            "                    }\n"
            "                }\n"
            "            }\n"
            "            return .complete()\n"
            "        }\n"
            "    }\n"
            "\n"
        )
        text = _edit(text, helper_anchor, helper_code + helper_anchor, "PendingMessageManager local paid delivery helper")
        pmm.write_text(text, encoding="utf-8")
        print("PaidMessages: patched PendingMessageManager (single + group Fake Stars send & receipts)")

    paid_ui = tg / "submodules/TelegramUI/Sources/Chat/ChatControllerPaidMessage.swift"
    text = paid_ui.read_text(encoding="utf-8")
    if "aorusPaidStarsBalance" not in text:
        old_dismiss = (
            "                if !alwaysAsk, let dismissedAmount, dismissedAmount == sendPaidMessageStars.value, let currentState = starsContext.currentState, currentState.balance.value > totalAmount {\n"
        )
        new_dismiss = (
            "                let aorusPaidStarsBalance = AorusFakeStarsStore.isEnabled ? AorusFakeStarsStore.amount : starsContext.currentState?.balance.value\n"
            "                if !alwaysAsk, let dismissedAmount, dismissedAmount == sendPaidMessageStars.value, let currentBalance = aorusPaidStarsBalance, currentBalance >= totalAmount {\n"
        )
        text = _edit(text, old_dismiss, new_dismiss, "ChatControllerPaidMessage dismissed-warning balance check")

        old_low = (
            "                            if let currentState = starsContext.currentState, currentState.balance.value < totalAmount {\n"
        )
        new_low = (
            "                            let aorusConfirmBalance = AorusFakeStarsStore.isEnabled ? AorusFakeStarsStore.amount : starsContext.currentState?.balance.value\n"
            "                            if let currentBalance = aorusConfirmBalance, currentBalance < totalAmount {\n"
        )
        text = _edit(text, old_low, new_low, "ChatControllerPaidMessage confirmation balance check")

        old_update = (
            "                                        let _ = (starsContext.onUpdate\n"
            "                                        |> deliverOnMainQueue).start(next: {\n"
            "                                            completion(false)\n"
            "                                        })\n"
        )
        new_update = (
            "                                        let _ = (starsContext.onUpdate\n"
            "                                        |> take(1)\n"
            "                                        |> deliverOnMainQueue).start(next: {\n"
            "                                            completion(false)\n"
            "                                        })\n"
        )
        text = _edit(text, old_update, new_update, "ChatControllerPaidMessage single completion after top-up")
        paid_ui.write_text(text, encoding="utf-8")
        print("PaidMessages: patched ChatControllerPaidMessage (live Fake Stars balance + take(1))")


def patch_stars_purchase_clamp(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Components/Stars/StarsPurchaseScreen/Sources/StarsPurchaseScreen.swift"
    text = path.read_text(encoding="utf-8")
    old = "                titleText = strings.Stars_Purchase_StarsNeeded(Int32(requiredStars))\n"
    new = "                titleText = strings.Stars_Purchase_StarsNeeded(Int32(clamping: requiredStars))\n"
    if new not in text:
        text = _edit(text, old, new, "StarsPurchaseScreen Int32 clamping")
        path.write_text(text, encoding="utf-8")
        print("PaidMessages: patched StarsPurchaseScreen (clamped requiredStars)")


def patch_stars_transactions_observer(tg: Path) -> None:
    path = tg / "submodules/TelegramCore/Sources/TelegramEngine/Payments/Stars.swift"
    text = path.read_text(encoding="utf-8")
    marker = "// AorusGram: live StarsTransactionsContextImpl sync"
    if marker not in text:
        prop_anchor = (
            "private final class StarsTransactionsContextImpl {\n"
            "    private let account: Account\n"
        )
        prop_new = (
            "private final class StarsTransactionsContextImpl {\n"
            "    private let account: Account\n"
            "    private var aorusFakeStarsObserver: NSObjectProtocol?\n"
        )
        text = _edit(text, prop_anchor, prop_new, "StarsTransactionsContextImpl observer property")

        init_anchor = (
            "                }\n"
            "            })\n"
            "        }\n"
            "    }\n"
            "    \n"
            "    deinit {\n"
            "        assert(Queue.mainQueue().isCurrent())\n"
            "        self.disposable.dispose()\n"
            "        self.stateDisposable?.dispose()\n"
            "    }\n"
        )
        init_new = (
            "                }\n"
            "            })\n"
            "        }\n"
            "        " + marker + "\n"
            "        self.aorusFakeStarsObserver = NotificationCenter.default.addObserver(forName: AorusFakeStarsStore.changedNotification, object: nil, queue: .main) { [weak self] _ in\n"
            "            guard let self, !self.ton, self.peerId == self.account.peerId else { return }\n"
            "            if !AorusFakeStarsStore.isEnabled {\n"
            "                self._state = StarsTransactionsContext.State(transactions: [], canLoadMore: true, isLoading: false)\n"
            "                self._statePromise.set(.single(self._state))\n"
            "            }\n"
            "            self.loadMore(reload: true)\n"
            "        }\n"
            "    }\n"
            "    \n"
            "    deinit {\n"
            "        assert(Queue.mainQueue().isCurrent())\n"
            "        self.disposable.dispose()\n"
            "        self.stateDisposable?.dispose()\n"
            "        if let aorusFakeStarsObserver = self.aorusFakeStarsObserver {\n"
            "            NotificationCenter.default.removeObserver(aorusFakeStarsObserver)\n"
            "        }\n"
            "    }\n"
        )
        text = _edit(text, init_anchor, init_new, "StarsTransactionsContextImpl observer init/deinit")
        path.write_text(text, encoding="utf-8")
        print("PaidMessages: patched StarsTransactionsContextImpl (live Fake Stars history sync)")


def patch_local_transcription_135(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Components/Chat/ChatMessageLocalTranscription/Sources/LocalMessageTranscription.swift"
    text = path.read_text(encoding="utf-8")
    marker = "// AorusGram: keep 13.5 free on-device transcription under Local Premium"
    if marker not in text:
        old1 = "            setting: ChatInputDictationModels.speechSettings.transcribesLocally(isPremium: context.isPremium),\n"
        new1 = (
            "            " + marker + "\n"
            "            setting: ChatInputDictationModels.speechSettings.transcribesLocally(isPremium: context.isPremium && (!AorusGramPremium.isEnabled || AorusGramPremium.hasServerPremium(context.account.peerId.id._internalGetInt64Value()))),\n"
        )
        text = _edit(text, old1, new1, "LocalMessageTranscription.isEnabled")

        old2 = "        let switchSaysDevice = ChatInputDictationModels.speechSettings.transcribesLocally(isPremium: context.isPremium) || message.id.peerId.namespace == Namespaces.Peer.SecretChat\n"
        new2 = (
            "        let aorusTransPremium = context.isPremium && (!AorusGramPremium.isEnabled || AorusGramPremium.hasServerPremium(context.account.peerId.id._internalGetInt64Value()))\n"
            "        let switchSaysDevice = ChatInputDictationModels.speechSettings.transcribesLocally(isPremium: aorusTransPremium) || message.id.peerId.namespace == Namespaces.Peer.SecretChat\n"
        )
        text = _edit(text, old2, new2, "LocalMessageTranscription.makesAnew")
        path.write_text(text, encoding="utf-8")
        print("Premium: patched LocalMessageTranscription (keep 13.5 on-device voice & round-video transcription)")


def patch_shared_account_initial_premium(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Sources/SharedAccountContext.swift"
    text = path.read_text(encoding="utf-8")
    marker = "// AorusGram: register own account before AccountInitialData.premium"
    if marker not in text:
        old = (
            "                                    let (accountPeer, userLimits, premiumUserLimits) = premiumData\n"
            "                                    let isPremium = accountPeer?.isPremium ?? false\n"
        )
        new = (
            "                                    let (accountPeer, userLimits, premiumUserLimits) = premiumData\n"
            "                                    " + marker + "\n"
            "                                    AorusGramPremium.registerCurrentAccount(account.peerId.id._internalGetInt64Value())\n"
            "                                    let isPremium = AorusGramPremium.isEnabled || (accountPeer?.isPremium ?? false)\n"
        )
        text = _edit(text, old, new, "SharedAccountContext initial premium")
        path.write_text(text, encoding="utf-8")
        print("Premium: patched SharedAccountContext (cold-start AccountInitialData.premium)")


def patch_speed_limit_upsell(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Sources/Chat/ChatControllerLoadDisplayNode.swift"
    text = path.read_text(encoding="utf-8")
    marker = "// AorusGram: suppress slow-download Premium upsell when Local Premium is active"
    if marker not in text:
        old = (
            "        self.networkSpeedEventsDisposable = (self.context.account.network.networkSpeedLimitedEvents\n"
            "        |> deliverOnMainQueue).start(next: { [weak self] event in\n"
            "            guard let self else {\n"
            "                return\n"
            "            }\n"
        )
        new = (
            "        self.networkSpeedEventsDisposable = (self.context.account.network.networkSpeedLimitedEvents\n"
            "        |> deliverOnMainQueue).start(next: { [weak self] event in\n"
            "            guard let self, !self.context.isPremium else {\n"
            "                " + marker + "\n"
            "                return\n"
            "            }\n"
        )
        text = _edit(text, old, new, "ChatControllerLoadDisplayNode speed-limit upsell")
        path.write_text(text, encoding="utf-8")
        print("Premium: patched ChatControllerLoadDisplayNode (suppress speed-limit Premium banner)")


def patch(tg: Path) -> None:
    patch_paid_messages(tg)
    patch_stars_purchase_clamp(tg)
    patch_stars_transactions_observer(tg)
    patch_local_transcription_135(tg)
    patch_shared_account_initial_premium(tg)
    patch_speed_limit_upsell(tg)
