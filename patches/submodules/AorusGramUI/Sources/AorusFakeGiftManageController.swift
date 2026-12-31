import Foundation
import UIKit
import Display
import SwiftSignalKit
import TelegramCore
import TelegramPresentationData
import ItemListUI
import PresentationDataUtils
import AccountContext
import ItemListDatePickerItem

// MARK: - Fake gift management screen
//
// Edits one local fake gift: its displayed sender, received date, wallet, comment and whether
// it is shown on the profile — plus a Remove action. Everything is local; edits update
// the AorusFakeGiftsStore entry in place (the original gift media is preserved).

private enum ManageSection: Int32 {
    case sender
    case date
    case wallet
    case comment
    case visibility
    case delete
}

private struct ManageState: Equatable {
    var senderPeerId: Int64
    var senderName: String
    var date: Int32
    var wallet: String?
    var comment: String
    var showInProfile: Bool
    var displayingDateSelection: Bool
    var displayingTimeSelection: Bool
}

private final class ManageArguments {
    let pickSender: () -> Void
    let makeAnonymous: () -> Void
    let toggleDateSelection: () -> Void
    let toggleTimeSelection: () -> Void
    let setDate: (Int32) -> Void
    let toggleWallet: (Bool) -> Void
    let setWallet: (String) -> Void
    let finishWallet: () -> Void
    let setComment: (String) -> Void
    let setShowInProfile: (Bool) -> Void
    let delete: () -> Void

    init(pickSender: @escaping () -> Void, makeAnonymous: @escaping () -> Void, toggleDateSelection: @escaping () -> Void, toggleTimeSelection: @escaping () -> Void, setDate: @escaping (Int32) -> Void, toggleWallet: @escaping (Bool) -> Void, setWallet: @escaping (String) -> Void, finishWallet: @escaping () -> Void, setComment: @escaping (String) -> Void, setShowInProfile: @escaping (Bool) -> Void, delete: @escaping () -> Void) {
        self.pickSender = pickSender
        self.makeAnonymous = makeAnonymous
        self.toggleDateSelection = toggleDateSelection
        self.toggleTimeSelection = toggleTimeSelection
        self.setDate = setDate
        self.toggleWallet = toggleWallet
        self.setWallet = setWallet
        self.finishWallet = finishWallet
        self.setComment = setComment
        self.setShowInProfile = setShowInProfile
        self.delete = delete
    }
}

private enum ManageEntry: ItemListNodeEntry {
    case senderHeader(PresentationTheme, String)
    case sender(PresentationTheme, String, String)
    case makeAnonymous(PresentationTheme, String, Bool)
    case dateHeader(PresentationTheme, String)
    case date(PresentationTheme, String, Int32, Bool, Bool)
    case walletSwitch(PresentationTheme, String, Bool)
    case walletInput(PresentationTheme, String)
    case walletError(PresentationTheme)
    case commentHeader(PresentationTheme, String)
    case comment(PresentationTheme, String, String)
    case visibility(PresentationTheme, String, Bool)
    case delete(PresentationTheme, String)

    var section: ItemListSectionId {
        switch self {
        case .senderHeader, .sender, .makeAnonymous:
            return ManageSection.sender.rawValue
        case .dateHeader, .date:
            return ManageSection.date.rawValue
        case .walletSwitch, .walletInput, .walletError:
            return ManageSection.wallet.rawValue
        case .commentHeader, .comment:
            return ManageSection.comment.rawValue
        case .visibility:
            return ManageSection.visibility.rawValue
        case .delete:
            return ManageSection.delete.rawValue
        }
    }

    var stableId: Int32 {
        switch self {
        case .senderHeader:      return 0
        case .sender:            return 1
        case .makeAnonymous:     return 2
        case .dateHeader:        return 10
        case .date:              return 11
        case .walletSwitch:      return 12
        case .walletInput:       return 13
        case .walletError:       return 14
        case .commentHeader:     return 20
        case .comment:           return 21
        case .visibility:        return 100000
        case .delete:            return 100100
        }
    }

    static func < (lhs: ManageEntry, rhs: ManageEntry) -> Bool {
        return lhs.stableId < rhs.stableId
    }

    static func == (lhs: ManageEntry, rhs: ManageEntry) -> Bool {
        switch lhs {
        case let .senderHeader(lt, ls):
            if case let .senderHeader(rt, rs) = rhs { return lt === rt && ls == rs }
        case let .sender(lt, ls, lv):
            if case let .sender(rt, rs, rv) = rhs { return lt === rt && ls == rs && lv == rv }
        case let .makeAnonymous(lt, ls, lv):
            if case let .makeAnonymous(rt, rs, rv) = rhs { return lt === rt && ls == rs && lv == rv }
        case let .dateHeader(lt, ls):
            if case let .dateHeader(rt, rs) = rhs { return lt === rt && ls == rs }
        case let .date(lt, ls, ld, ldd, ldt):
            if case let .date(rt, rs, rd, rdd, rdt) = rhs { return lt === rt && ls == rs && ld == rd && ldd == rdd && ldt == rdt }
        case let .walletSwitch(lt, ls, lv):
            if case let .walletSwitch(rt, rs, rv) = rhs { return lt === rt && ls == rs && lv == rv }
        case let .walletInput(lt, lv):
            if case let .walletInput(rt, rv) = rhs { return lt === rt && lv == rv }
        case let .walletError(lt):
            if case let .walletError(rt) = rhs { return lt === rt }
        case let .commentHeader(lt, ls):
            if case let .commentHeader(rt, rs) = rhs { return lt === rt && ls == rs }
        case let .comment(lt, ls, lv):
            if case let .comment(rt, rs, rv) = rhs { return lt === rt && ls == rs && lv == rv }
        case let .visibility(lt, ls, lv):
            if case let .visibility(rt, rs, rv) = rhs { return lt === rt && ls == rs && lv == rv }
        case let .delete(lt, ls):
            if case let .delete(rt, rs) = rhs { return lt === rt && ls == rs }
        }
        return false
    }

    func item(presentationData: ItemListPresentationData, arguments: Any) -> ListViewItem {
        let args = arguments as! ManageArguments
        switch self {
        case let .senderHeader(_, text):
            return ItemListSectionHeaderItem(presentationData: presentationData, text: text, sectionId: section)
        case let .sender(_, title, value):
            return ItemListDisclosureItem(presentationData: presentationData, systemStyle: .glass, title: title, label: value, sectionId: section, style: .blocks, action: { args.pickSender() })
        case let .makeAnonymous(_, title, enabled):
            return ItemListActionItem(presentationData: presentationData, systemStyle: .glass, title: title, kind: enabled ? .generic : .disabled, alignment: .natural, sectionId: section, style: .blocks, action: { if enabled { args.makeAnonymous() } })
        case let .dateHeader(_, text):
            return ItemListSectionHeaderItem(presentationData: presentationData, text: text, sectionId: section)
        case let .date(_, title, date, displayingDate, displayingTime):
            return ItemListDatePickerItem(presentationData: presentationData, systemStyle: .glass, dateTimeFormat: presentationData.dateTimeFormat, date: date, title: title, displayingDateSelection: displayingDate, displayingTimeSelection: displayingTime, sectionId: section, style: .blocks, toggleDateSelection: { args.toggleDateSelection() }, toggleTimeSelection: { args.toggleTimeSelection() }, updated: { value in args.setDate(value) })
        case let .walletSwitch(_, title, enabled):
            return ItemListSwitchItem(presentationData: presentationData, systemStyle: .glass, title: title, value: enabled, sectionId: section, style: .blocks, updated: args.toggleWallet)
        case let .walletInput(_, value):
            return ItemListSingleLineInputItem(
                presentationData: presentationData, systemStyle: .glass, title: NSAttributedString(string: ""),
                text: value, placeholder: presentationData.strings.Wallet_Recipient_Placeholder,
                type: .regular(capitalization: false, autocorrection: false), returnKeyType: .done,
                clearType: .onFocus, maxLength: 253, sectionId: section, textUpdated: args.setWallet,
                action: args.finishWallet
            )
        case .walletError:
            return ItemListTextItem(presentationData: presentationData, text: .plain(presentationData.strings.Wallet_Recipient_InvalidAddressText), sectionId: section)
        case let .commentHeader(_, text):
            return ItemListSectionHeaderItem(presentationData: presentationData, text: text, sectionId: section)
        case let .comment(_, placeholder, value):
            return ItemListSingleLineInputItem(presentationData: presentationData, systemStyle: .glass, title: NSAttributedString(string: ""), text: value, placeholder: placeholder, sectionId: section, textUpdated: { text in args.setComment(text) }, action: {})
        case let .visibility(_, title, value):
            return ItemListSwitchItem(presentationData: presentationData, systemStyle: .glass, title: title, value: value, sectionId: section, style: .blocks, updated: { args.setShowInProfile($0) })
        case let .delete(_, title):
            return ItemListActionItem(presentationData: presentationData, systemStyle: .glass, title: title, kind: .destructive, alignment: .natural, sectionId: section, style: .blocks, action: { args.delete() })
        }
    }
}

private func manageEntries(state: ManageState, theme: PresentationTheme) -> [ManageEntry] {
    var entries: [ManageEntry] = []

    entries.append(.senderHeader(theme, aorusL("ОТПРАВИТЕЛЬ", "SENDER")))
    let senderValue = state.senderPeerId == 0
        ? (aorusL("Аноним", "Anonymous"))
        : (state.senderName.isEmpty ? (aorusL("Пользователь", "User")) : state.senderName)
    entries.append(.sender(theme, aorusL("Отправитель", "Sender"), senderValue))
    entries.append(.makeAnonymous(theme, aorusL("Сделать анонимным", "Make anonymous"), state.senderPeerId != 0))

    entries.append(.dateHeader(theme, aorusL("ДАТА ПОЛУЧЕНИЯ", "DATE RECEIVED")))
    entries.append(.date(theme, aorusL("Дата и время", "Date & time"), state.date, state.displayingDateSelection, state.displayingTimeSelection))

    entries.append(.walletSwitch(theme, aorusL("Владелец в блокчейне", "Blockchain owner"), state.wallet != nil))
    if let wallet = state.wallet {
        entries.append(.walletInput(theme, wallet))
        if !wallet.isEmpty && AorusStoredGift.normalizedWalletOwner(wallet) == nil {
            entries.append(.walletError(theme))
        }
    }

    entries.append(.commentHeader(theme, aorusL("ОПИСАНИЕ", "DESCRIPTION")))
    entries.append(.comment(theme, aorusL("Комментарий", "Comment"), state.comment))

    entries.append(.visibility(theme, aorusL("Показывать в профиле", "Show on profile"), state.showInProfile))

    entries.append(.delete(theme, aorusL("Удалить подарок", "Remove gift")))

    return entries
}

public func aorusFakeGiftManageController(context: AccountContext, stored: AorusStoredGift, onChanged: @escaping () -> Void) -> ViewController {
    let giftInstanceId = stored.instanceId

    var initialDate = stored.date
    if initialDate <= 0 {
        initialDate = Int32(Date().timeIntervalSince1970)
    }
    let initialState = ManageState(senderPeerId: stored.senderPeerId, senderName: "", date: initialDate, wallet: stored.walletOwner, comment: stored.comment, showInProfile: stored.showInProfile, displayingDateSelection: false, displayingTimeSelection: false)
    let statePromise = ValuePromise(initialState, ignoreRepeated: true)
    let stateValue = Atomic(value: initialState)
    let updateState: ((ManageState) -> ManageState) -> Void = { f in
        statePromise.set(stateValue.modify { f($0) })
    }

    weak var weakController: ItemListController?
    let nameDisposable = MetaDisposable()
    let actionsDisposable = DisposableSet()
    actionsDisposable.add(nameDisposable)

    // Persist edits while preserving the gift's pin / worn / pin-order / resale / media
    // state, which this screen does not edit (rebuilding the whole struct from scratch
    // would reset them).
    var pendingEditWork: DispatchWorkItem?
    var editsDirty = false

    let persist: () -> Void = {
        pendingEditWork?.cancel()
        pendingEditWork = nil
        editsDirty = false
        let current = stateValue.with { $0 }
        // Start from the freshest stored copy so collection membership changed natively
        // (from the profile's collection tabs) while this screen is open is preserved —
        // never revive a gift removed or transferred while editing.
        guard var updated = AorusFakeGiftsStore.ownProfileGifts().first(where: { $0.instanceId == giftInstanceId }) else { return }
        if let draft = current.wallet {
            // Keep the last valid value during incomplete edits, including on back.
            if draft.isEmpty {
                updated.walletOwner = ""
            } else if let wallet = AorusStoredGift.normalizedWalletOwner(draft) {
                updated.walletOwner = wallet
            }
        } else {
            updated.walletOwner = nil
        }
        updated.senderPeerId = current.senderPeerId
        updated.date = current.date
        updated.comment = current.comment
        updated.showInProfile = current.showInProfile
        AorusFakeGiftsStore.update(updated)
        onChanged()
    }

    let schedulePersist: () -> Void = {
        editsDirty = true
        pendingEditWork?.cancel()
        let work = DispatchWorkItem {
            persist()
        }
        pendingEditWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35, execute: work)
    }

    let resolveName: (Int64) -> Void = { peerId in
        if peerId == 0 { return }
        nameDisposable.set((context.engine.data.get(TelegramEngine.EngineData.Item.Peer.Peer(id: EnginePeer.Id(peerId)))
        |> deliverOnMainQueue).start(next: { peer in
            if let peer = peer {
                updateState { current in
                    var next = current
                    next.senderName = peer.compactDisplayTitle
                    return next
                }
            }
        }))
    }
    resolveName(stored.senderPeerId)

    let arguments = ManageArguments(
        pickSender: {
            let selectionController = context.sharedContext.makeContactSelectionController(ContactSelectionControllerParams(
                context: context,
                autoDismiss: false,
                title: { strings in return strings.Contacts_Title }
            ))
            actionsDisposable.add((selectionController.result
            |> deliverOnMainQueue).start(next: { [weak selectionController] result in
                selectionController?.dismiss()
                if let (peers, _, _, _, _, _) = result, let first = peers.first, case let .peer(peer, _, _) = first {
                    let peerId = peer.id.toInt64()
                    let peerName = peer.compactDisplayTitle
                    updateState { current in
                        var next = current
                        next.senderPeerId = peerId
                        next.senderName = peerName
                        return next
                    }
                    persist()
                }
            }))
            weakController?.push(selectionController)
        },
        makeAnonymous: {
            updateState { current in
                var next = current
                next.senderPeerId = 0
                next.senderName = ""
                return next
            }
            persist()
        },
        toggleDateSelection: {
            updateState { current in
                var next = current
                next.displayingDateSelection = !current.displayingDateSelection
                if next.displayingDateSelection {
                    next.displayingTimeSelection = false
                }
                return next
            }
        },
        toggleTimeSelection: {
            updateState { current in
                var next = current
                next.displayingTimeSelection = !current.displayingTimeSelection
                if next.displayingTimeSelection {
                    next.displayingDateSelection = false
                }
                return next
            }
        },
        setDate: { value in
            updateState { current in
                var next = current
                next.date = value
                return next
            }
            persist()
        },
        toggleWallet: { enabled in
            weakController?.view.endEditing(true)
            updateState { current in
                var next = current
                next.wallet = enabled ? (current.wallet ?? "") : nil
                return next
            }
            persist()
        },
        setWallet: { value in
            guard stateValue.with({ $0.wallet != nil }) else { return }
            updateState { current in
                var next = current
                next.wallet = value
                return next
            }
            if value.isEmpty || AorusStoredGift.normalizedWalletOwner(value) != nil {
                schedulePersist()
            }
        },
        finishWallet: {
            updateState { current in
                var next = current
                if let draft = current.wallet, let normalized = AorusStoredGift.normalizedWalletOwner(draft) {
                    next.wallet = normalized
                }
                return next
            }
            if editsDirty { persist() }
            weakController?.view.endEditing(true)
        },
        setComment: { value in
            updateState { current in
                var next = current
                next.comment = value
                return next
            }
            schedulePersist()
        },
        setShowInProfile: { value in
            updateState { current in
                var next = current
                next.showInProfile = value
                return next
            }
            persist()
        },
        delete: {
            pendingEditWork?.cancel()
            pendingEditWork = nil
            editsDirty = false
            AorusFakeGiftsStore.remove(instanceId: giftInstanceId)
            onChanged()
            if let navigationController = weakController?.navigationController as? NavigationController {
                _ = navigationController.popViewController(animated: true)
            } else {
                weakController?.dismiss()
            }
        }
    )

    // The theme the app is in, as it changes: the list is drawn again the moment it does.
    let signal = combineLatest(statePromise.get(), aorusSettingsPresentationData(context))
        |> deliverOnMainQueue
        |> map { state, presentationData -> (ItemListControllerState, (ItemListNodeState, Any)) in
            let entries = manageEntries(state: state, theme: presentationData.theme)
            let controllerState = ItemListControllerState(
                presentationData: ItemListPresentationData(presentationData),
                title: .text(aorusL("Подарок", "Gift")),
                leftNavigationButton: nil,
                rightNavigationButton: nil,
                backNavigationButton: ItemListBackButton(title: presentationData.strings.Common_Back)
            )
            let listState = ItemListNodeState(
                presentationData: ItemListPresentationData(presentationData),
                entries: entries,
                style: .blocks
            )
            return (controllerState, (listState, arguments))
        }
        |> afterDisposed {
            if editsDirty {
                DispatchQueue.main.async {
                    if editsDirty {
                        persist()
                    }
                }
            }
            actionsDisposable.dispose()
        }

    let controller = ItemListController(context: context, state: signal)
    weakController = controller
    return controller
}
