"""Install the local GRAM ledger and adapt Telegram's native TON surfaces."""
from pathlib import Path


def replace(text: str, old: str, new: str, label: str) -> str:
    if text.count(old) != 1:
        raise RuntimeError(f"FakeGram: {label}: expected one anchor, found {text.count(old)}")
    return text.replace(old, new, 1)


def patch(tg: Path) -> None:
    root = Path(__file__).resolve().parent.parent
    core = tg / "submodules/TelegramCore/Sources"
    for name in ("AorusLocalGramAmount.swift", "AorusFakeGramStore.swift"):
        (core / name).write_bytes((root / "patches/submodules/TelegramCore/Sources" / name).read_bytes())

    path = tg / "submodules/TelegramUI/Sources/AccountContext.swift"
    text = path.read_text()
    if "self.account.stateManager.tonContext = self.tonContext" not in text:
        text = replace(text, "self.account.stateManager.tonContext = self.starsContext", "self.account.stateManager.tonContext = self.tonContext", "13.1.1 TON context wiring")
        path.write_text(text)

    path = core / "TelegramEngine/Payments/Stars.swift"
    text = path.read_text()
    if "// AorusGram: local GRAM state" not in text:
        anchor = "private func _internal_requestStarsState(account: Account, peerId: EnginePeer.Id, ton: Bool, mode: StarsTransactionsContext.Mode, subscriptionId: String?, offset: String?, limit: Int32) -> Signal<InternalStarsStatus, RequestStarsStateError> {\n"
        text = replace(text, anchor, anchor + '''    // AorusGram: local GRAM state, including history, works without Fragment or a network response.
    if ton, peerId == account.peerId, AorusFakeGramStore.isEnabled {
        return account.postbox.transaction { transaction -> InternalStarsStatus in
            let rows = offset == nil || offset?.isEmpty == true ? AorusFakeGramStore.nativeTransactions(accountPeerId: account.peerId, mode: mode, transaction: transaction) : []
            return InternalStarsStatus(balance: StarsAmount(value: AorusFakeGramStore.amount, nanos: 0), subscriptionsMissingBalance: nil, subscriptions: [], nextSubscriptionsOffset: nil, transactions: rows, nextTransactionsOffset: nil)
        } |> castError(RequestStarsStateError.self)
    }
''', "local state")
        text = replace(text, "    private var aorusFakeStarsObserver: NSObjectProtocol?\n", "    private var aorusFakeStarsObserver: NSObjectProtocol?\n    private var aorusFakeGramObserver: NSObjectProtocol?\n", "observer property")
        text = replace(text, "        self.aorusFakeStarsObserver = NotificationCenter.default.addObserver", '''        self.aorusFakeGramObserver = NotificationCenter.default.addObserver(forName: AorusFakeGramStore.changedNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self, self.ton else { return }
            if !AorusFakeGramStore.isEnabled, let state = self._state {
                self.updateState(StarsContext.State(flags: [], balance: .zero, subscriptions: state.subscriptions, canLoadMoreSubscriptions: state.canLoadMoreSubscriptions, transactions: [], canLoadMoreTransactions: false, isLoading: true))
            }
            self.load(force: true)
        }
        self.aorusFakeStarsObserver = NotificationCenter.default.addObserver''', "observer")
        text = replace(text, "        if let aorusFakeStarsObserver = self.aorusFakeStarsObserver {", '''        if let aorusFakeGramObserver = self.aorusFakeGramObserver {
            NotificationCenter.default.removeObserver(aorusFakeGramObserver)
        }
        if let aorusFakeStarsObserver = self.aorusFakeStarsObserver {''', "observer cleanup")
        text = replace(text, "        var state = state\n        if !self.ton, AorusFakeStarsStore.isEnabled {", "        var state = state\n        if self.ton, AorusFakeGramStore.isEnabled {\n            state.balance = StarsAmount(value: AorusFakeGramStore.amount, nanos: 0)\n        }\n        if !self.ton, AorusFakeStarsStore.isEnabled {", "live balance")
        path.write_text(text)

    path = core / "Statistics/StarsRevenueStatistics.swift"
    text = path.read_text()
    if "aorusFakeGramObserver" not in text:
        text = replace(text, "    private var aorusFakeStarsObserver: NSObjectProtocol?\n", "    private var aorusFakeStarsObserver: NSObjectProtocol?\n    private var aorusFakeGramObserver: NSObjectProtocol?\n", "statistics observer")
        text = replace(text, "        self.aorusFakeStarsObserver = NotificationCenter.default.addObserver", '''        self.aorusFakeGramObserver = NotificationCenter.default.addObserver(forName: AorusFakeGramStore.changedNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self else { return }
            self._state = StarsRevenueStatsContextState(stats: self.aorusDisplayedStats(self.aorusServerStats))
        }
        self.aorusFakeStarsObserver = NotificationCenter.default.addObserver''', "statistics updates")
        text = replace(text, "        guard !self.ton, self.peerId == self.account.peerId, AorusFakeStarsStore.isEnabled else {", '''        if self.ton, self.peerId == self.account.peerId, AorusFakeGramStore.isEnabled {
            return AorusFakeGramStore.statisticsStats(serverStats: stats, accountPeerId: self.account.peerId)
        }
        guard !self.ton, self.peerId == self.account.peerId, AorusFakeStarsStore.isEnabled else {''', "statistics adapter")
        text = replace(text, "        if let aorusFakeStarsObserver = self.aorusFakeStarsObserver {", '''        if let aorusFakeGramObserver = self.aorusFakeGramObserver {
            NotificationCenter.default.removeObserver(aorusFakeGramObserver)
        }
        if let aorusFakeStarsObserver = self.aorusFakeStarsObserver {''', "statistics cleanup")
        path.write_text(text)

    # The wallet can also open earnings, so enforce the local-only boundary in the shared
    # withdrawal entry point, not just in the personal earnings screen's button.
    text = path.read_text()
    withdrawal = "func _internal_requestStarsRevenueWithdrawalUrl(account: Account, ton: Bool, peerId: PeerId, amount: Int64?, password: String) -> Signal<String, RequestStarsRevenueWithdrawalError> {\n"
    if "// AorusGram: refuse real withdrawal of local GRAM" not in text:
        text = replace(text, withdrawal, withdrawal + '''    // AorusGram: refuse real withdrawal of local GRAM from every caller, including Wallet.
    if ton, peerId == account.peerId, AorusFakeGramStore.isEnabled { return .fail(.generic) }
''', "core withdrawal boundary")
        path.write_text(text)

    peer = tg / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources"
    path = peer / "PeerInfoSettingsItems.swift"
    text = path.read_text()
    if "// AorusGram: GRAM earnings" not in text:
        text = replace(text, "    if let tonState = data.tonState {\n        if abs(tonState.balance.value) > 0 {", '''    // AorusGram: GRAM earnings remains available at a zero local balance, so it can be refilled.
    if let tonState = data.tonState {
        if AorusFakeGramStore.isEnabled || abs(tonState.balance.value) > 0 {''', "native earnings entry")
        path.write_text(text)

    patch_gift_checkout(tg)

    path = tg / "submodules/TelegramUI/Components/Stars/StarsTransactionsScreen/Sources/StarsTransactionsScreen.swift"
    text = path.read_text()
    if "// AorusGram: local GRAM cannot be withdrawn" not in text:
        text = replace(text, "            let tonWithdrawAvailable = ", "            let tonWithdrawAvailable = !AorusFakeGramStore.isEnabled && ", "withdraw button")
        anchor = "        withdrawImpl = { [weak self] in\n            guard let self else {\n                return\n            }\n"
        text = replace(text, anchor, anchor + '''            // AorusGram: local GRAM cannot be withdrawn or sent to Fragment.
            guard !self.starsContext.ton || !AorusFakeGramStore.isEnabled else { return }
''', "withdraw action")
        path.write_text(text)
    print("FakeGram: native earnings, balances, receipts and local gift checkout installed")


def patch_gift_checkout(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Components/Gifts/GiftViewScreen/Sources/GiftViewBuyGift.swift"
    text = path.read_text()
    if "let aorusUseLocalGram = AorusFakeGramStore.isEnabled" not in text:
        # Freeze the payment source before showing confirmation. A later toggle must not
        # turn a local purchase into a real payment (or the reverse).
        text = replace(text, "    if uniqueGift.flags.contains(.isOnchainSale) {", '''    let aorusUseLocalGram = AorusFakeGramStore.isEnabled
    let aorusListedGramPrice = uniqueGift.resellAmounts?.first(where: { $0.currency == .ton })?.amount.value
    let aorusOnchainSale = uniqueGift.flags.contains(.isOnchainSale)
    if aorusOnchainSale, !aorusUseLocalGram {''', "select local or on-chain checkout")
        anchor = "    let action: (CurrencyAmount.Currency, GiftMessageScreen.Result, @escaping () -> Void) -> Void = { currency, message, beforeCompletion in"
        text = replace(text, anchor, '''    // AorusGram: local-only GRAM purchase shared by native TON, on-chain listings and Stars quotes.
    let aorusBuyLocalGram: (Int64?, GiftMessageScreen.Result, () -> Void) -> Void = { price, message, beforeCompletion in
        let alreadyOwned = AorusFakeGiftsStore.hasLocalCollectible(uniqueGift, accountPeerId: context.account.peerId, ownerPeerId: recipientPeerId)
        let purchased: Bool
        if let price, price > 0, !alreadyOwned {
            purchased = AorusFakeGramStore.purchase(accountPeerId: context.account.peerId, recipientPeerId: recipientPeerId, price: price, gift: .unique(uniqueGift), text: message.text ?? "")
            if purchased {
                AorusFakeGiftsStore.recordLocalGiftMessage(account: context.account, recipientPeerId: recipientPeerId, gift: .unique(uniqueGift), stars: price, text: message.text ?? "", entities: message.entities ?? [], hideName: message.hideName, currency: .ton)
            }
        } else {
            purchased = false
        }
        beforeCompletion()
        updateProgress(false)
        if purchased {
            completion()
        } else if let controller = getController() {
            HapticFeedback().error()
            let errorText: String
            let available = AorusFakeGramStore.amount
            if let price, !alreadyOwned, AorusFakeGramStore.isEnabled, price > available {
                let amountText = formatTonAmountText(price - available, dateTimeFormat: presentationData.dateTimeFormat)
                errorText = presentationData.strings.BalanceNeeded_FragmentTitle(amountText).string
            } else {
                errorText = presentationData.strings.Gift_Buy_ErrorUnknown
            }
            controller.present(textAlertController(context: context, title: nil, text: errorText, actions: [TextAlertAction(type: .defaultAction, title: presentationData.strings.Common_OK, action: {})]), in: .window(.root))
        }
    }
''' + anchor + '''
        if aorusUseLocalGram, currency == .ton || aorusOnchainSale {
            let acceptedGramPrice = acceptedPrice.flatMap { $0.currency == .ton ? $0.amount.value : nil }
            aorusBuyLocalGram(acceptedGramPrice ?? aorusListedGramPrice, message, beforeCompletion)
            return
        }''', "native GRAM checkout")
        text = replace(text, "action(acceptedPrice?.currency ?? .stars,", "action(acceptedPrice?.currency ?? (aorusUseLocalGram && (uniqueGift.resellForTonOnly || aorusOnchainSale) ? .ton : .stars),", "choose TON for TON-only retry")
        text = replace(text, "if canPayStarsResaleWithWalletGrams(context: context, gift: uniqueGift, recipientPeerId: recipientPeerId) {", "if !aorusUseLocalGram, canPayStarsResaleWithWalletGrams(context: context, gift: uniqueGift, recipientPeerId: recipientPeerId) {", "keep local mode out of the real wallet fallback")
        text = replace(text, "let paysGramsFromWallet = canPayStarsResaleWithWalletGrams(context: context, gift: uniqueGift, recipientPeerId: recipientPeerId)", '''let paysGramsFromWallet = (!aorusUseLocalGram || aorusListedGramPrice == nil)
                    && canPayStarsResaleWithWalletGrams(context: context, gift: uniqueGift, recipientPeerId: recipientPeerId, requiresWallet: !aorusUseLocalGram)''', "quote local conversion only when there is no listed TON price")
        text = replace(text, "                    if currency == .ton && paysGramsFromWallet {", '''                    if aorusUseLocalGram, currency == .ton, paysGramsFromWallet {
                        let quotedPrice = walletQuote.with { $0 }
                        aorusBuyLocalGram(quotedPrice.flatMap { $0 > 0 ? $0 : nil } ?? aorusListedGramPrice, message, {})
                    } else if currency == .ton && paysGramsFromWallet {''', "use the displayed quote without wallet payment")
        text = replace(text, "tonBalance: paysGramsFromWallet ? giftGramsBalance(context: context) : nil,", "tonBalance: aorusUseLocalGram ? .single(AorusFakeGramStore.amount) : (paysGramsFromWallet ? giftGramsBalance(context: context) : nil),", "local balance in confirmation")
        text = replace(text, "                    autoDismissOnCommit: false,", "                    aorusUsesLocalGram: aorusUseLocalGram,\n                    autoDismissOnCommit: false,", "identify the local source in confirmation")
        text = replace(text, "                let alertController = giftPurchaseAlertController(", "                var didCommit = false\n                let alertController = giftPurchaseAlertController(", "track confirmation submission")
        text = replace(text, "                    commit: { currency in\n                        dismissImpl?()", '''                    commit: { currency in
                        guard !didCommit else { return }
                        didCommit = true
                        dismissImpl?()''', "single confirmation submission")
        # The ordinary invoice should still clear its progress when its screen disappears.
        text = replace(text, '''            |> deliverOnMainQueue).start(error: { error in
                guard let controller = getController() else {
                    return
                }
                beforeCompletion()
                updateProgress(false)''', '''            |> deliverOnMainQueue).start(error: { error in
                beforeCompletion()
                updateProgress(false)
                guard let controller = getController() else {
                    return
                }''', "clear checkout progress even if the controller closes")
        path.write_text(text)

    path = tg / "submodules/TelegramUI/Components/Gifts/GiftViewScreen/Sources/GiftViewStarsResaleTonPayment.swift"
    text = path.read_text()
    if "requiresWallet: Bool = true" not in text:
        text = replace(text, "func canPayStarsResaleWithWalletGrams(context: AccountContext, gift: StarGift.UniqueGift, recipientPeerId: EnginePeer.Id) -> Bool {", "func canPayStarsResaleWithWalletGrams(context: AccountContext, gift: StarGift.UniqueGift, recipientPeerId: EnginePeer.Id, requiresWallet: Bool = true) -> Bool {", "wallet requirement for real conversions")
        text = replace(text, "    guard let walletContext = context.walletContext, case .wallet = walletContext.stateValue.phase else {", "    guard requiresWallet else { return true }\n    guard let walletContext = context.walletContext, case .wallet = walletContext.stateValue.phase else {", "allow read-only quotes without a wallet for local checkout")
        text = replace(text, '''        |> `catch` { _ -> Signal<Int64?, NoError> in
            return .single(0)
        }
    )
}''', '''        |> `catch` { _ -> Signal<Int64?, NoError> in
            return .single(0)
        }
        |> timeout(10.0, queue: Queue.mainQueue(), alternate: .single(0))
    )
}''', "resolve a stuck quote with the native unavailable state")
        path.write_text(text)

    path = tg / "submodules/TelegramUI/Components/Gifts/GiftViewScreen/Sources/GiftPurchaseAlertController.swift"
    text = path.read_text()
    if "aorusUsesLocalGram: Bool" not in text:
        text = replace(text, "    autoDismissOnCommit: Bool = true,", "    aorusUsesLocalGram: Bool = false,\n    autoDismissOnCommit: Bool = true,", "support local on-chain confirmation")
        text = replace(text, "    if gift.resellForTonOnly {\n        currencyPromise.set(.ton)", "    let isTonOnly = gift.resellForTonOnly || (aorusUsesLocalGram && gift.flags.contains(.isOnchainSale))\n    if isTonOnly {\n        currencyPromise.set(.ton)", "honor TON-only local listings")
        text = replace(text, "        if gift.resellForTonOnly {", "        if isTonOnly {", "display the native TON-only information")
        text = replace(text, "                buyString = strings.Channel_NotificationLoading", "                buyString = isLoadingQuote ? strings.Channel_NotificationLoading : strings.Common_OK", "stop presenting unavailable quotes as loading")
        text = replace(text, "        tonBalance: tonBalance\n", "        tonBalance: tonBalance,\n        aorusUsesLocalGram: aorusUsesLocalGram\n", "send the local source to the balance overlay")
        path.write_text(text)

    path = tg / "submodules/TelegramUI/Components/Chat/ChatMessagePaymentAlertController/Sources/ChatMessagePaymentAlertController.swift"
    text = path.read_text()
    if "private let aorusUsesLocalGram" not in text:
        text = replace(text, "    private let tonBalance: Signal<Int64, NoError>?\n", "    private let tonBalance: Signal<Int64, NoError>?\n    private let aorusUsesLocalGram: Bool\n", "track which TON balance the alert displays")
        text = replace(text, "        tonBalance: Signal<Int64, NoError>? = nil\n", "        tonBalance: Signal<Int64, NoError>? = nil,\n        aorusUsesLocalGram: Bool = false\n", "preserve the native alert default")
        text = replace(text, "        self.tonBalance = tonBalance\n", "        self.tonBalance = tonBalance\n        self.aorusUsesLocalGram = aorusUsesLocalGram\n", "remember the checkout source")
        text = replace(text, "                            case .ton:\n                                var fragmentUrl", '''                            case .ton:
                                if self.aorusUsesLocalGram {
                                    guard let tonContext = context.tonContext else { return }
                                    navigationController.pushViewController(context.sharedContext.makeStarsTransactionsScreen(context: context, starsContext: tonContext))
                                    self.dismiss(completion: nil)
                                    return
                                }
                                var fragmentUrl''', "open local GRAM history from the confirmation instead of Fragment")
        path.write_text(text)

    # A local receipt needs no server payment form or Fragment link. Keep the gate for real payments.
    path = tg / "submodules/TelegramUI/Components/Gifts/GiftViewScreen/Sources/GiftViewScreen.swift"
    text = path.read_text()
    if "let aorusLocalGramPurchase" not in text:
        text = replace(text, "            if let resellTooEarlyTimestamp = self.resellTooEarlyTimestamp {", '''            let aorusLocalGramPurchase = AorusFakeGramStore.isEnabled && (uniqueGift.flags.contains(.isOnchainSale) || acceptedPrice?.currency == .ton || (acceptedPrice == nil && uniqueGift.resellAmounts?.contains(where: { $0.currency == .ton }) == true))
            if let resellTooEarlyTimestamp = self.resellTooEarlyTimestamp, !aorusLocalGramPurchase {''', "local gift form cooldown")
        buy_form_13_5 = "            guard self.buyForm != nil || uniqueGift.flags.contains(.isOnchainSale) else {"
        text = replace(text, buy_form_13_5, "            guard self.buyForm != nil || uniqueGift.flags.contains(.isOnchainSale) || aorusLocalGramPurchase || (AorusFakeStarsStore.isEnabled && !uniqueGift.resellForTonOnly) else {", "local gift form gate")
        text = replace(text, "                    if uniqueGift.flags.contains(.isOnchainSale) {", "                    if uniqueGift.flags.contains(.isOnchainSale), !aorusLocalGramPurchase {", "local on-chain listing uses native delivered receipt")
        text = replace(text, "let walletBalance: Signal<Int64, NoError>? = isOnchainSale ? giftGramsBalance(context: context) : nil", "let aorusLocalGram = self.balanceCurrency == .ton && AorusFakeGramStore.isEnabled\n            let walletBalance: Signal<Int64, NoError>? = aorusLocalGram ? .single(AorusFakeGramStore.amount) : (isOnchainSale ? giftGramsBalance(context: context) : nil)", "local balance in gift screen")
        text = replace(text, "                            if isOnchainSale {", '''                            if aorusLocalGram {
                                guard let tonContext = context.tonContext else { return }
                                navigationController.pushViewController(context.sharedContext.makeStarsTransactionsScreen(context: context, starsContext: tonContext))
                                self.dismissAnimated()
                                return
                            }
                            if isOnchainSale {''', "open local GRAM history from the gift screen instead of the real wallet")
        path.write_text(text)

    path = tg / "submodules/TelegramUI/Components/Gifts/GiftStoreScreen/Sources/GiftStoreScreen.swift"
    text = path.read_text()
    if "let aorusUseLocalGram = AorusFakeGramStore.isEnabled" not in text:
        text = replace(text, "                                            buyStarGiftImpl(", "                                            let aorusUseLocalGram = AorusFakeGramStore.isEnabled\n                                            buyStarGiftImpl(", "capture the market checkout source")
        text = replace(text, "                                                        if uniqueGift.flags.contains(.isOnchainSale) {", "                                                        if uniqueGift.flags.contains(.isOnchainSale), !aorusUseLocalGram {", "keep real listings after local purchase")
        path.write_text(text)
