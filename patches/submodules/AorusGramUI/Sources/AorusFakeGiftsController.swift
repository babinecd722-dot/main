import Foundation
import UIKit
import Display
import SwiftSignalKit
import TelegramCore
import TelegramPresentationData
import ItemListUI
import PresentationDataUtils
import AccountContext

// MARK: - Fake gifts manager screen
//
// Lists the local-only gifts the user pinned to their own profile (stored in
// TelegramCore's AorusFakeGiftsStore). Nothing here is sent to the server. Gifts are
// added from another user's gift detail "..." menu ("Добавить в профиль"); tapping a
// gift opens its management screen (sender / date / comment / visibility / remove).

private func aorusGiftTitleAndNumber(_ gift: StarGift, isRu: Bool) -> (String, Int32?) {
    switch gift {
    case let .unique(uniqueGift):
        return (uniqueGift.title, uniqueGift.number)
    case let .generic(genericGift):
        if let title = genericGift.title?.trimmingCharacters(in: .whitespacesAndNewlines), !title.isEmpty, title.caseInsensitiveCompare("gift") != .orderedSame {
            return (title, nil)
        }
        // Older regular gifts do not have a title in Telegram's StarGift model.
        // They also have no user-facing number, so keep the native localized fallback.
        return (aorusL("Подарок", "Gift"), nil)
    }
}

private enum FakeGiftsSection: Int32 {
    case toggle
    case showAll
    case list
}

private struct FakeGiftsState: Equatable {
    var enabled: Bool
    var showsAllGifts: Bool
    var revision: Int
}

private final class FakeGiftsArguments {
    let setEnabled: (Bool) -> Void
    let setShowsAllGifts: (Bool) -> Void
    let openGift: (AorusStoredGift) -> Void

    init(setEnabled: @escaping (Bool) -> Void, setShowsAllGifts: @escaping (Bool) -> Void, openGift: @escaping (AorusStoredGift) -> Void) {
        self.setEnabled = setEnabled
        self.setShowsAllGifts = setShowsAllGifts
        self.openGift = openGift
    }
}

private enum FakeGiftsEntry: ItemListNodeEntry {
    case enable(PresentationTheme, String, Bool)
    case enableInfo(PresentationTheme, String)
    case showAll(PresentationTheme, String, Bool)
    case showAllInfo(PresentationTheme, String)
    case listHeader(PresentationTheme, String)
    case empty(PresentationTheme, String)
    case gift(PresentationTheme, Int32, AorusStoredGift, String, String)

    var section: ItemListSectionId {
        switch self {
        case .enable, .enableInfo:
            return FakeGiftsSection.toggle.rawValue
        case .showAll, .showAllInfo:
            return FakeGiftsSection.showAll.rawValue
        case .listHeader, .empty, .gift:
            return FakeGiftsSection.list.rawValue
        }
    }

    var stableId: String {
        switch self {
        case .enable:      return "0"
        case .enableInfo:  return "1"
        case .showAll:     return "2"
        case .showAllInfo: return "3"
        case .listHeader:  return "4"
        case .empty:       return "5"
        case let .gift(_, _, stored, _, _): return "g_\(stored.instanceId)"
        }
    }

    private var sortOrder: Int32 {
        switch self {
        case .enable:      return 0
        case .enableInfo:  return 1
        case .showAll:     return 2
        case .showAllInfo: return 3
        case .listHeader:  return 4
        case .empty:       return 5
        case let .gift(_, index, _, _, _): return 100 + index
        }
    }

    static func < (lhs: FakeGiftsEntry, rhs: FakeGiftsEntry) -> Bool {
        return lhs.sortOrder < rhs.sortOrder
    }

    static func == (lhs: FakeGiftsEntry, rhs: FakeGiftsEntry) -> Bool {
        switch lhs {
        case let .enable(lt, ls, lv):
            if case let .enable(rt, rs, rv) = rhs { return lt === rt && ls == rs && lv == rv }
        case let .enableInfo(lt, ls):
            if case let .enableInfo(rt, rs) = rhs { return lt === rt && ls == rs }
        case let .showAll(lt, ls, lv):
            if case let .showAll(rt, rs, rv) = rhs { return lt === rt && ls == rs && lv == rv }
        case let .showAllInfo(lt, ls):
            if case let .showAllInfo(rt, rs) = rhs { return lt === rt && ls == rs }
        case let .listHeader(lt, ls):
            if case let .listHeader(rt, rs) = rhs { return lt === rt && ls == rs }
        case let .empty(lt, ls):
            if case let .empty(rt, rs) = rhs { return lt === rt && ls == rs }
        case let .gift(lt, li, lg, ltitle, llabel):
            if case let .gift(rt, ri, rg, rtitle, rlabel) = rhs { return lt === rt && li == ri && lg == rg && ltitle == rtitle && llabel == rlabel }
        }
        return false
    }

    func item(presentationData: ItemListPresentationData, arguments: Any) -> ListViewItem {
        let args = arguments as! FakeGiftsArguments
        switch self {
        case let .enable(_, title, value):
            return ItemListSwitchItem(presentationData: presentationData, systemStyle: .glass, title: title, value: value, sectionId: section, style: .blocks, updated: { args.setEnabled($0) })
        case let .enableInfo(_, text):
            return ItemListTextItem(presentationData: presentationData, text: .plain(text), sectionId: section)
        case let .showAll(_, title, value):
            return ItemListSwitchItem(presentationData: presentationData, systemStyle: .glass, title: title, value: value, sectionId: section, style: .blocks, updated: { args.setShowsAllGifts($0) })
        case let .showAllInfo(_, text):
            return ItemListTextItem(presentationData: presentationData, text: .plain(text), sectionId: section)
        case let .listHeader(_, text):
            return ItemListSectionHeaderItem(presentationData: presentationData, text: text, sectionId: section)
        case let .empty(_, text):
            return ItemListTextItem(presentationData: presentationData, text: .plain(text), sectionId: section)
        case let .gift(_, _, stored, title, label):
            return ItemListDisclosureItem(presentationData: presentationData, systemStyle: .glass, title: title, label: label, sectionId: section, style: .blocks, action: { args.openGift(stored) })
        }
    }
}

// Holds the store-change observer so its lifetime is bound to the controller: when the
// controller (and the signal pipeline that retains this holder) is released, deinit
// removes the observer. No retain cycle — NotificationCenter owns the block, the block
// only touches the refresh closure, and the holder is what ties it to the screen.
private final class FakeGiftsObserverHolder {
    var token: NSObjectProtocol?
    deinit {
        if let token = self.token {
            NotificationCenter.default.removeObserver(token)
        }
    }
}

private func fakeGiftsEntries(state: FakeGiftsState, theme: PresentationTheme) -> [FakeGiftsEntry] {
    let isRu = AorusLang.current == .ru
    var entries: [FakeGiftsEntry] = []

    entries.append(.enable(theme, aorusL("Включить фейковые подарки", "Enable fake gifts"), state.enabled))
    entries.append(.enableInfo(theme, aorusL("Эти подарки видны только вам, локально. Ничего не отправляется на сервер.", "These gifts are visible only to you, locally. Nothing is sent to the server.")))

    // Its own switch, apart from the one above: the whole catalogue on sale, bought with fake
    // Stars. Off, the marketplace is Telegram's own.
    entries.append(.showAll(theme, aorusL("Показывать все подарки", "Show all gifts"), state.showsAllGifts))
    entries.append(.showAllInfo(theme, aorusL("Показывает все подарки в маркетплейсе подарков, даже распроданные и снятые с продажи, и позволяет купить их за фейковые звёзды.", "Shows every gift in the gift marketplace, even sold-out and retired ones, and lets you buy them with fake Stars.")))

    entries.append(.listHeader(theme, aorusL("ДОБАВЛЕННЫЕ ПОДАРКИ", "ADDED GIFTS")))
    let gifts = AorusFakeGiftsStore.ownProfileGifts()
    if gifts.isEmpty {
        entries.append(.empty(theme, aorusL("Нет локальных подарков. Откройте подарок другого пользователя и нажмите «Добавить в профиль».", "No local gifts. Open another user's gift and tap \"Add to Profile\".")))
    } else {
        for (i, stored) in gifts.enumerated() {
            let title: String
            let label: String
            if let gift = stored.gift {
                let (t, number) = aorusGiftTitleAndNumber(gift, isRu: isRu)
                title = t
                label = number.flatMap { "#\($0)" } ?? ""
            } else {
                title = aorusL("Подарок", "Gift")
                label = ""
            }
            entries.append(.gift(theme, Int32(i), stored, title, label))
        }
    }

    return entries
}

public func aorusFakeGiftsController(context: AccountContext) -> ViewController {
    let initialState = FakeGiftsState(enabled: AorusFakeGiftsStore.isEnabled, showsAllGifts: AorusFakeGiftsStore.showsAllGifts, revision: 0)
    let statePromise = ValuePromise(initialState, ignoreRepeated: true)
    let stateValue = Atomic(value: initialState)
    let updateState: ((FakeGiftsState) -> FakeGiftsState) -> Void = { f in
        statePromise.set(stateValue.modify { f($0) })
    }

    let refresh: () -> Void = {
        updateState { current in
            var next = current
            next.revision += 1
            next.enabled = AorusFakeGiftsStore.isEnabled
            next.showsAllGifts = AorusFakeGiftsStore.showsAllGifts
            return next
        }
    }

    // Rebuild the list whenever the store changes (e.g. a gift is transferred away from
    // the profile, sold, or its visibility toggled), so this screen always mirrors the
    // store live — not only on the next time it is opened.
    let observerHolder = FakeGiftsObserverHolder()
    observerHolder.token = NotificationCenter.default.addObserver(forName: AorusFakeGiftsStore.changedNotification, object: nil, queue: .main) { _ in
        refresh()
    }

    weak var weakController: ItemListController?

    let arguments = FakeGiftsArguments(
        setEnabled: { value in
            AorusFakeGiftsStore.setEnabled(value)
            updateState { current in
                var next = current
                next.enabled = value
                return next
            }
        },
        setShowsAllGifts: { value in
            AorusFakeGiftsStore.setShowsAllGifts(value)
            updateState { current in
                var next = current
                next.showsAllGifts = value
                return next
            }
        },
        openGift: { stored in
            guard let controller = weakController,
                  let navigationController = controller.navigationController as? NavigationController else {
                return
            }
            navigationController.pushViewController(aorusFakeGiftManageController(context: context, stored: stored, onChanged: {
                refresh()
            }))
        }
    )

    // The theme the app is in, as it changes: the list is drawn again the moment it does.
    let signal = combineLatest(statePromise.get(), aorusSettingsPresentationData(context))
        |> deliverOnMainQueue
        |> map { state, presentationData -> (ItemListControllerState, (ItemListNodeState, Any)) in
            // Keep the store observer alive for as long as the screen's signal lives.
            let _ = observerHolder
            let entries = fakeGiftsEntries(state: state, theme: presentationData.theme)
            let controllerState = ItemListControllerState(
                presentationData: ItemListPresentationData(presentationData),
                title: .text(aorusL("Фейковые подарки", "Fake Gifts")),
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

    let controller = ItemListController(context: context, state: signal)
    weakController = controller
    return controller
}
