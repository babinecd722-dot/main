"""Run persisted gift metadata through installed code and native Codable contracts."""
from pathlib import Path
import subprocess
import tempfile
from telegram13_list_check import block
from telegram13_check import balanced


def gift_source(tg):
    store = (tg / 'submodules/TelegramCore/Sources/AorusFakeGiftsStore.swift').read_text()
    native = (tg / 'submodules/TelegramCore/Sources/SyncCore/SyncCore_TextEntitiesMessageAttribute.swift').read_text()
    entities = block(native, 'public enum MessageTextEntityType:') + '\n' + block(native, 'public struct MessageTextEntity:')
    entities = entities.replace('PostboxCoding, ', '')
    for marker in ('public init(decoder: PostboxDecoder)', 'public func encode(_ encoder: PostboxEncoder)'):
        entities = entities.replace(block(entities, marker), '')
    profiles = (tg / 'submodules/TelegramCore/Sources/TelegramEngine/Payments/StarGifts.swift').read_text()
    reference = block(profiles, 'public enum StarGiftReference:')
    filters = block(profiles, 'public struct Filters: OptionSet')
    profiles = block(profiles, 'public struct State: Equatable')
    start = profiles.index('            public let gift: TelegramCore.StarGift')
    end = profiles.index('            public enum DecodingError', start)
    profile = block(profiles, 'enum CodingKeys:') + profiles[start:end]
    profile += block(profiles, 'public init (') + block(profiles, 'public init(from decoder: Decoder)')
    profile += '\n'.join(block(profiles, marker) for marker in (
        'public func withGift(', 'public func withPinnedToTop(', 'public func withSavedToProfile('))
    methods = '\n'.join(block(store, marker) for marker in (
        'public static func key(for gift:', 'private static func dataWithOwner(', 'public static func unlisted(',
        'public static func addPurchasedGift(', 'public static func wrapper(for stored:',
        'public static func hasLocalCollectible(', 'public static func updatePinnedReferences(',
        'private static func profileOrderReference(', 'private static func referencePositions(',
        'public static func localProfileReferences(', 'public static var hasPinnedProfileGifts:',
        'public static func mergeProfileGifts(', 'private static func mergeOrderedGifts(',
        'public static func updateCollectionOrder(', 'public static func stored(reference:',
        'public static func displayedWalletOwner(',
        'public static func setProfileVisibility(reference:', 'public static func removeFromCollection(reference:'))
    grid = (tg / 'submodules/TelegramUI/Components/PeerInfo/PeerInfoVisualMediaPaneNode/Sources/GiftsListView.swift').read_text()
    reorder = '\n'.join(block(grid, marker) for marker in (
        'private func aorusGiftMatchesFilter(', 'private func aorusApplyGiftDraft(',
        'private func aorusGiftReorderReferences(', 'private func aorusMoveGiftReference('))
    purchase = block(store, 'public static func recordLocalGiftMessage(')
    call = balanced(purchase, purchase.index('addPurchasedGift('))
    return STUBS + reference + entities + '''
public enum ProfileGiftsContext {
''' + filters + '''
public enum State { public struct StarGift: Decodable {
''' + profile + '''
}}}
''' + block(store, 'public struct AorusStoredGift:') + '''
public enum AorusFakeStarsStore { static let isEnabled = true }
public enum AorusFakeGiftsStore {
    private static let storeLock = NSRecursiveLock()
    static var values: [AorusStoredGift] = []
    public static var isEnabled = true
    static func all() -> [AorusStoredGift] { return values }
    static func persist(_ value: [AorusStoredGift]) { values = value }
    static func setEnabled(_ value: Bool) { isEnabled = value }
    static func upgradePrice(_ value: StarGift) -> Int64? { nil }
''' + methods + '''
    static func purchase(gift: StarGift, accountPeerId: PeerId, recipientPeerId: PeerId, text: String, entities: [MessageTextEntity], hideName: Bool) -> Int64? {
        let timestamp: Int32 = 1234
        return ''' + call + '''
    }
}
''' + reorder + TESTS


STUBS = r'''
import Foundation
public struct PeerId: Hashable, Codable {
    let value: Int64
    init(_ value: Int64) { self.value = value }
    public func toInt64() -> Int64 { value }
    enum CodingKeys: String, CodingKey { case value = "iv" }
}
public struct EnginePeer { public typealias Id = PeerId; let id: Id }
public struct EngineMessage { public struct Id: Hashable, Codable { let id: Int32 } }
public struct StickerPackReference: Codable, Equatable { let id: Int64 }
public struct StringCodingKey: CodingKey, ExpressibleByStringLiteral {
    public let stringValue: String
    public var intValue: Int? { nil }
    public init?(stringValue: String) { self.stringValue = stringValue }
    public init?(intValue: Int) { return nil }
    public init(stringLiteral value: String) { stringValue = value }
}
public enum GiftModel: Codable {
    public struct Gift: Codable {
        let id: Int64
        let convertStars: Int64
        var availability: Int?
        var upgradeStars: Int64?
    }
    public struct UniqueGift: Codable {
        struct Flags: OptionSet, Codable {
            let rawValue: Int
            static let isOnchainSale = Flags(rawValue: 1 << 0)
            static let isMySale = Flags(rawValue: 1 << 1)
            static let isFixedSale = Flags(rawValue: 1 << 2)
            static let other = Flags(rawValue: 1 << 3)
        }
        struct Attribute: Codable, Equatable {
            var type: Int = 3
            var recipientPeerId: Int64 = 5
            var sendPeerId: Int64? = 4
            var date: Int32 = 99
            var text: String? = "Original"
            var entities: [MessageTextEntity]? = [MessageTextEntity(range: 0..<8, type: .Bold)]
        }
        let id: Int64
        let slug: String
        var ownerPeerId: Int64
        var title = "Gift"
        var number: Int = 1
        var attributes = [Attribute()]
        var resellAmounts: [Int64]?
        var resellForTonOnly = false
        var flags: Flags = []
        var hostPeerId: Int64?
        var peerColor: Int?
        var isListedOnchain: Bool { flags.contains(.isOnchainSale) }
        func withResellAmounts(_ value: [Int64]?) -> UniqueGift { var copy = self; copy.resellAmounts = value; return copy }
        func withResellForTonOnly(_ value: Bool) -> UniqueGift { var copy = self; copy.resellForTonOnly = value; return copy }
        func withFlags(_ value: Flags) -> UniqueGift { var copy = self; copy.flags = value; return copy }
        func withHostPeerId(_ value: Int64?) -> UniqueGift { var copy = self; copy.hostPeerId = value; return copy }
    }
    case generic(Gift), unique(UniqueGift)
    enum CodingKeys: String, CodingKey { case type, value }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        if try c.decode(Int.self, forKey: .type) == 0 { self = .generic(try c.decode(Gift.self, forKey: .value)) }
        else { self = .unique(try c.decode(UniqueGift.self, forKey: .value)) }
    }
    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        switch self {
        case let .generic(gift): try c.encode(0, forKey: .type); try c.encode(gift, forKey: .value)
        case let .unique(gift): try c.encode(1, forKey: .type); try c.encode(gift, forKey: .value)
        }
    }
}
public typealias StarGift = GiftModel
public enum TelegramCore { public typealias StarGift = GiftModel }
'''

TESTS = r'''
var checks = 0
func expect(_ value: Bool, _ label: String) { checks += 1; if !value { fatalError(label) } }
let encoder = JSONEncoder(), decoder = JSONDecoder()
let sender = PeerId(1)
let comments = ["", "Hello", "🎁 Hello"]
let generic = StarGift.generic(StarGift.Gift(id: 10, convertStars: 85))
let unique = StarGift.unique(StarGift.UniqueGift(id: 11, slug: "gift-11", ownerPeerId: 5))
for gift in [generic, unique] { for recipient in [sender, PeerId(2)] { for hidden in [false, true] { for text in comments {
    let entities: [MessageTextEntity] = text.isEmpty ? [] : (text.hasPrefix("🎁") ? [MessageTextEntity(range: 0..<2, type: .CustomEmoji(stickerPack: nil, fileId: 42)), MessageTextEntity(range: 3..<8, type: .Bold)] : [MessageTextEntity(range: 0..<5, type: .TextUrl(url: "https://example.com"))])
    let id = AorusFakeGiftsStore.purchase(gift: gift, accountPeerId: sender, recipientPeerId: recipient, text: text, entities: entities, hideName: hidden)!
    let value = AorusFakeGiftsStore.values.first { $0.instanceId == id }!
    expect(value.comment == text && value.commentEntities == entities, "native purchase persists text and its UTF16 entities")
    expect(value.senderPeerId == (hidden ? 0 : sender.toInt64()), "collectible and ordinary purchases retain sender visibility")
    expect(value.ownerPeerId == (recipient == sender ? 0 : recipient.toInt64()) && value.referencePeerId == recipient.toInt64(), "purchase retains own/foreign profile namespace")
    let restored = try decoder.decode(AorusStoredGift.self, from: encoder.encode(value))
    expect(restored == value, "persisted metadata survives a complete encode/decode")
    let wrapper = AorusFakeGiftsStore.wrapper(for: restored, senderPeer: EnginePeer(id: sender))!
    expect(wrapper.text == (text.isEmpty ? nil : text) && wrapper.entities == (entities.isEmpty ? nil : entities), "native profile decoder receives the same rich comment as the card")
    expect(wrapper.nameHidden == hidden && wrapper.fromPeer?.id == (hidden ? nil : sender), "native profile visibility and peer resolution match the purchase")
    if case let .unique(original) = gift, case let .unique(rendered) = wrapper.gift {
        expect(rendered.attributes == original.attributes, "purchase caption never rewrites immutable collectible provenance")
        expect(rendered.ownerPeerId == recipient.toInt64(), "ownership follows the local purchase")
    }
    var edited = restored
    edited.comment = text
    edited.date += 1
    expect(edited.commentEntities == entities, "same text and date edits preserve formatting")
    edited.comment = "Replacement"
    expect(edited.commentEntities.isEmpty, "replacement text cannot inherit stale UTF16 offsets")
    var json = try JSONSerialization.jsonObject(with: encoder.encode(value)) as! [String: Any]
    json.removeValue(forKey: "commentEntities")
    let legacy = try decoder.decode(AorusStoredGift.self, from: JSONSerialization.data(withJSONObject: json))
    expect(legacy.comment == text && legacy.commentEntities.isEmpty && legacy.instanceId == id, "legacy stored gifts migrate without changing identity or content")
} } } }
// A collectible bought from resale comes with the seller's listing; it changes hands off sale, and
// only its owner is offered the transfer.
let listedGift = StarGift.UniqueGift(id: 12, slug: "gift-12", ownerPeerId: 9, resellAmounts: [100], resellForTonOnly: true, flags: [.isOnchainSale, .isFixedSale, .isMySale, .other], hostPeerId: 9)
let listed = StarGift.unique(listedGift)
for recipient in [sender, PeerId(2)] {
    expect(!AorusFakeGiftsStore.hasLocalCollectible(listedGift, accountPeerId: sender, ownerPeerId: recipient), "a different simulated owner's gift does not block checkout")
    let id = AorusFakeGiftsStore.purchase(gift: listed, accountPeerId: sender, recipientPeerId: recipient, text: "", entities: [], hideName: false)!
    expect(AorusFakeGiftsStore.hasLocalCollectible(listedGift, accountPeerId: sender, ownerPeerId: recipient), "the same simulated owner cannot be charged again")
    let value = AorusFakeGiftsStore.values.first { $0.instanceId == id }!
    if case let .unique(stored) = try decoder.decode(StarGift.self, from: value.giftData) {
        expect(stored.resellAmounts == nil && !stored.resellForTonOnly, "a collectible bought from resale is stored off sale")
        expect(stored.flags == [.other] && stored.hostPeerId == nil, "a local receipt detaches the real listing and host")
    } else {
        expect(false, "a collectible is stored as a collectible")
    }
    let wrapper = AorusFakeGiftsStore.wrapper(for: value)!
    if case let .unique(rendered) = wrapper.gift {
        expect(rendered.resellAmounts == nil, "a local collectible is not on sale on any profile")
    }
    expect((wrapper.transferStars != nil) == (recipient == sender), "only the owner is offered the transfer")
}
let styled = [MessageTextEntity(range: 0..<5, type: .Spoiler)]
var manual = AorusStoredGift(giftData: try encoder.encode(unique), senderPeerId: 1, date: 1234, comment: "Hello", commentEntities: styled, showInProfile: true)
let wrappedManual = AorusFakeGiftsStore.wrapper(for: manual)!
if case let .unique(gift) = wrappedManual.gift {
    expect(gift.attributes.last?.text == "Hello" && gift.attributes.last?.entities == styled, "manual original details retain native text entities")
}
manual.comment = ""
expect(manual.commentEntities.isEmpty && AorusFakeGiftsStore.wrapper(for: manual)?.entities == nil, "cleared comment removes formatting from native profile")
let empty = AorusStoredGift(giftData: try encoder.encode(generic), senderPeerId: 1, date: 1, comment: "", commentEntities: styled, showInProfile: true)
expect(empty.commentEntities.isEmpty, "empty comments never persist invalid formatting")

typealias ProfileGift = ProfileGiftsContext.State.StarGift
func stored(_ gift: StarGift, id: Int64, peer: Int64 = 1, owner: Int64 = 0, pinned: Bool = false) throws -> AorusStoredGift {
    return AorusStoredGift(giftData: try encoder.encode(gift), instanceId: id, referencePeerId: peer, ownerPeerId: owner, senderPeerId: 1, date: Int32(id), comment: "", showInProfile: true, pinnedToTop: pinned, collectionIds: [7, 8])
}
func wrapped(_ stored: AorusStoredGift) -> ProfileGift { AorusFakeGiftsStore.wrapper(for: stored)! }
func references(_ gifts: [ProfileGift]) -> [StarGiftReference] { gifts.compactMap { $0.reference } }
let localOne = try stored(unique, id: 91, pinned: true)
let localTwo = try stored(listed, id: 92, pinned: true)
let foreign = try stored(unique, id: 93, owner: 3)
let legacy = try stored(generic, id: 94, peer: 0)
let duplicatePurchase = try stored(generic, id: 95)
let localOneRef = wrapped(localOne).reference!, localTwoRef = wrapped(localTwo).reference!
let legacyRef = wrapped(legacy).reference!, duplicateRef = wrapped(duplicatePurchase).reference!
expect(legacyRef != duplicateRef, "identical regular gifts, including legacy gifts, have distinct reorder references")
let serverOne = try wrapped(stored(generic, id: 101, pinned: true))
let serverTwo = try wrapped(stored(generic, id: 102, pinned: true))
let serverOneRef = serverOne.reference!, serverTwoRef = serverTwo.reference!
let server = [serverOne, serverTwo]
let localRecords = [localOne, localTwo, legacy, duplicatePurchase, foreign]
let Store = AorusFakeGiftsStore.self
let friendly = "EQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAM9c"
let raw = "0:" + String(repeating: "ab", count: 32)
let normalize = AorusStoredGift.normalizedWalletOwner
for address in [friendly, "UQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAJKZ", raw, "-1:" + raw.dropFirst(2), "wallet-1.ton"] {
    expect(normalize(address) == address, "valid wallet format")
}
expect(normalize("  Gift.ONE.TON  ") == "gift.one.ton", "trim and canonicalize TON DNS")
for invalid in ["", ".ton", "one..ton", "one.ton.", "a b.ton", "-a.ton", "b-.ton", "a.ton.com", "https://a.ton",
                "example.тоn", String(repeating: "x", count: 64) + ".ton", String(raw.dropLast()), raw + "0",
                "0:" + String(repeating: "x", count: 64), String(friendly.dropLast()) + "A"] {
    expect(normalize(invalid) == nil, "invalid wallet rejected")
}
let oldGift = try JSONDecoder().decode(AorusStoredGift.self, from: JSONEncoder().encode(localOne))
expect(oldGift.walletOwner == nil, "legacy gift does not override its owner")
var decorated = localOne
decorated.walletOwner = friendly
let restored = try JSONDecoder().decode(AorusStoredGift.self, from: JSONEncoder().encode(decorated))
expect(restored == decorated && restored.giftData == localOne.giftData, "local wallet preserves native ownership and metadata")
var regular = duplicatePurchase
regular.walletOwner = "gift.ton"
Store.values = [restored, regular, legacy]
let displayOwner = Store.displayedWalletOwner
expect(displayOwner(unique, localOneRef, sender) == friendly, "collectible wallet")
expect(displayOwner(generic, duplicateRef, sender) == "gift.ton", "regular wallet")
expect(displayOwner(generic, legacyRef, sender) == nil, "identical gift has no wallet")
expect(displayOwner(generic, .peer(peerId: PeerId(2), id: regular.instanceId), sender) == nil, "reference peer must match")
expect(displayOwner(unique, nil, sender) == nil && displayOwner(unique, localOneRef, PeerId(2)) == nil, "no wallet on unrelated account or missing reference")
expect(displayOwner(listed, localOneRef, sender) == nil && displayOwner(generic, serverOneRef, sender) == nil, "unrelated gift untouched")
Store.isEnabled = false
expect(displayOwner(unique, localOneRef, sender) == nil, "disabled feature")
Store.isEnabled = true
Store.values[0].convertedLocally = true
expect(displayOwner(unique, localOneRef, sender) == nil, "converted collectible")
for draft in ["", "damaged", nil] {
    decorated.walletOwner = draft
    Store.values = [try JSONDecoder().decode(AorusStoredGift.self, from: JSONEncoder().encode(decorated))]
    expect(displayOwner(unique, localOneRef, sender) == nil, "empty, malformed or disabled owner falls back to native row")
}
Store.values = localRecords
expect(Store.hasPinnedProfileGifts, "local-only pins enable the native reorder menu")
let baseline = Store.mergeProfileGifts(local: [wrapped(localOne), wrapped(localTwo), wrapped(legacy)], server: server)
expect(references(baseline) == [localOneRef, localTwoRef, serverOneRef, serverTwoRef, legacyRef], "legacy pins precede all unpinned gifts")
let moved = aorusMoveGiftReference(localOneRef, toward: serverTwoRef, in: references(baseline), lastMovableIndex: 3)!
let preview = aorusApplyGiftDraft(baseline, references: moved, newlyPinned: [], pinsFirst: true)
expect(references(preview) == [localTwoRef, serverOneRef, serverTwoRef, localOneRef, legacyRef], "local pin moves smoothly across real pins")
expect(aorusMoveGiftReference(legacyRef, toward: serverTwoRef, in: references(baseline), lastMovableIndex: 3) == nil, "drag cannot move an unpinned item into the pinned row")
let capped = aorusMoveGiftReference(localOneRef, toward: legacyRef, in: references(baseline), lastMovableIndex: 3)
expect(capped == moved, "dropping past the pin boundary lands at the last pinned position")
let draft = aorusApplyGiftDraft(baseline, references: [serverTwoRef, localOneRef, localTwoRef, serverOneRef, legacyRef], newlyPinned: [legacyRef], pinsFirst: true)
expect(draft.last?.pinnedToTop == true && draft.last?.savedToProfile == true, "tap to pin is reflected in the same draft as dragging")
let desired = aorusGiftReorderReferences(preview, isCollection: false, maxPinnedCount: 6)
Store.updatePinnedReferences(desired, maxCount: 6)
Store.values = try decoder.decode([AorusStoredGift].self, from: encoder.encode(Store.values))
let restoredPins = Store.values.filter { $0.ownerPeerId == 0 && $0.pinnedToTop }.map(wrapped)
expect(references(Store.mergeProfileGifts(local: restoredPins, server: server)) == desired, "interleaved pin order survives storage and re-entry")
expect(desired.filter { !Store.localProfileReferences().contains($0) } == [serverOneRef, serverTwoRef], "local moves leave the server sequence untouched")
expect(Store.values.last == foreign, "pin changes leave another user's gift untouched")
let savedPins = Store.values
Store.setEnabled(false)
Store.updatePinnedReferences([serverTwoRef, serverOneRef], maxCount: 6)
expect(!Store.hasPinnedProfileGifts && Store.values == savedPins, "editing real pins with the local feature off preserves local pins")
Store.setEnabled(true)
Store.updatePinnedReferences([localOneRef, serverOneRef, localTwoRef], maxCount: 2)
expect(Store.values.first { $0.instanceId == localTwo.instanceId }?.pinnedToTop == false, "mixed order honors the shared Telegram pin limit")
expect(Store.setProfileVisibility(reference: localOneRef, false), "an ordered pin can be hidden")
expect(!Store.hasPinnedProfileGifts && Store.values.first?.displayPositions["pins"] == nil, "hiding an ordered gift clears its pin and slot")

Store.values = localRecords
let collectionOrder = [serverTwoRef, legacyRef, localTwoRef, serverOneRef, duplicateRef, localOneRef]
Store.updateCollectionOrder(collectionId: 7, references: collectionOrder)
Store.values = try decoder.decode([AorusStoredGift].self, from: encoder.encode(Store.values))
let collectionLocal = Store.values.filter { $0.ownerPeerId == 0 }.map(wrapped)
let cachedServer = [serverTwo, wrapped(legacy), serverOne]
expect(references(Store.mergeProfileGifts(local: collectionLocal, server: cachedServer, collectionId: 7)) == collectionOrder, "mixed collection order survives storage and deduplicates the local cache")
expect(references(Store.mergeProfileGifts(local: collectionLocal, server: [serverTwo, serverOne], collectionId: 8)) == references(collectionLocal) + [serverTwoRef, serverOneRef], "collection orders are independent")
let localOnly = aorusApplyGiftDraft(collectionLocal, references: [localTwoRef, duplicateRef, localOneRef, legacyRef], newlyPinned: [], pinsFirst: false)
Store.updateCollectionOrder(collectionId: 7, references: references(localOnly))
expect(references(Store.mergeProfileGifts(local: collectionLocal, server: [], collectionId: 7)) == references(localOnly), "local-only collections persist every drag")
Store.removeFromCollection(reference: legacyRef, collectionId: 7)
expect(Store.values.first { $0.instanceId == legacy.instanceId }?.displayPositions["7"] == nil, "removed membership clears only its collection slot")
expect(aorusGiftMatchesFilter(wrapped(localOne), filter: [.unique, .displayed]), "collectible filtering includes visible local gifts")
expect(!aorusGiftMatchesFilter(wrapped(localOne), filter: [.unlimited, .displayed]), "collectible filtering excludes local gifts from ordinary results")
expect(aorusGiftMatchesFilter(wrapped(legacy), filter: [.unlimited, .displayed]), "regular local gifts use the same filters")
expect(!aorusGiftMatchesFilter(wrapped(legacy).withSavedToProfile(false), filter: [.unlimited, .displayed]), "hidden local gifts respect visibility filters")
print("Telegram 13 persisted gift metadata passed: \(checks) assertions")
'''


def check_gift_metadata(tg, swiftc):
    with tempfile.TemporaryDirectory(prefix='aorus-gift-metadata-') as directory:
        work = Path(directory)
        source = work / 'Gifts.swift'
        source.write_text(gift_source(tg))
        subprocess.run([swiftc, '-warnings-as-errors', '-module-cache-path', str(work / 'cache'), str(source), '-o', str(work / 'gifts')], check=True)
        subprocess.run([str(work / 'gifts')], check=True)
        check_collection_editing(tg, swiftc, work)


def check_collection_editing(tg, swiftc, work):
    pane = (tg / 'submodules/TelegramUI/Components/PeerInfo/PeerInfoVisualMediaPaneNode/Sources/PeerInfoGiftsPaneNode.swift').read_text()
    engine = (tg / 'submodules/TelegramCore/Sources/TelegramEngine/Payments/StarGiftsCollections.swift').read_text()
    switch_collection = block(pane, 'func setCurrentCollection(collection:')
    if 'guard !self.isReordering, self.currentCollection != collection' not in switch_collection:
        raise RuntimeError('Switching collections must not replace the gift grid during editing')
    deletion = block(engine, 'public func deleteCollection(')
    if deletion.index('guard let self, didDelete') > deletion.index('AorusFakeGiftsStore.purgeCollection'):
        raise RuntimeError('Local collection membership must survive a failed deletion')
    replacement = block(pane, 'private func displayUnpinScreen(')
    if 'let currentGifts = self.profileGifts.currentState?.gifts' not in replacement:
        raise RuntimeError('Pin replacement must use the current gift state when confirming')
    methods = '\n'.join(block(pane, marker) for marker in (
        'public func updateIsReordering(', 'private func aorusSubmitCollectionOrder()',
    ))
    ordering = block(pane, 'private func aorusOrderedGiftCollections(')
    source = work / 'CollectionOrder.swift'
    source.write_text(r'''
struct StarGiftCollection { let id: Int32 }
enum Transition { case easeInOut(duration: Double) }
final class GiftsListView {
    func updateIsReordering(isReordering: Bool, animated: Bool) {}
}
final class CollectionsContext {
    struct Signal {
        let onStart: (@escaping (Bool) -> Void) -> Void
        func startStandalone(next: @escaping (Bool) -> Void) { onStart(next) }
    }
    var requests: [[Int32]] = []
    var pending: [(Bool) -> Void] = []
    func reorderCollections(order: [Int32]) -> Signal {
        Signal { callback in
            self.requests.append(order)
            self.pending.append(callback)
        }
    }
}
final class Pane {
    var isReordering = false
    var collections: [StarGiftCollection]? = nil
    var reorderedCollectionIds: [Int32]?
    var aorusStartingCollectionOrder: [Int32]?
    var aorusPendingCollectionOrder: [Int32]?
    var aorusCollectionOrderInFlight = false
    let giftsListView = GiftsListView()
    let profileGiftsCollections = CollectionsContext()
    func updateScrolling(transition: Transition) {}
''' + methods + '\n}\n' + ordering + r'''

let pane = Pane()
let context = pane.profileGiftsCollections
pane.collections = [1, 2, 3].map(StarGiftCollection.init)
pane.updateIsReordering(isReordering: true, animated: false)
pane.updateIsReordering(isReordering: false, animated: false)
precondition(context.requests.isEmpty, "opening and closing reordering does not save collections")
pane.updateIsReordering(isReordering: true, animated: false)
pane.reorderedCollectionIds = [2, 1, 3]
pane.collections = [1, 2, 4].map(StarGiftCollection.init)
pane.updateIsReordering(isReordering: false, animated: false)
precondition(context.requests == [[2, 1, 4]], "new and deleted collections are reconciled on save")
pane.updateIsReordering(isReordering: true, animated: false)
precondition(pane.reorderedCollectionIds == [2, 1, 4], "editing again begins from the visible pending order")
pane.reorderedCollectionIds = [4, 2, 1]
pane.updateIsReordering(isReordering: false, animated: false)
precondition(context.requests.count == 1, "a newer edit waits for the current request")
pane.updateIsReordering(isReordering: true, animated: false)
pane.reorderedCollectionIds = [1, 4, 2]
pane.collections = [2, 1, 4].map(StarGiftCollection.init)
context.pending.removeFirst()(true)
precondition(pane.reorderedCollectionIds == [1, 4, 2], "completion of an old save never erases a live draft")
precondition(context.requests == [[2, 1, 4], [4, 2, 1]])
context.pending.removeFirst()(false)
precondition(pane.reorderedCollectionIds == [1, 4, 2] && pane.aorusPendingCollectionOrder == nil)
pane.updateIsReordering(isReordering: false, animated: false)
precondition(context.requests.last == [1, 4, 2], "a failed save leaves the newer editor usable")
print("Gift collection edits passed: no-op, membership reconciliation, ordered saves and surviving drafts")
''')
    binary = work / 'collection-order'
    subprocess.run([swiftc, '-warnings-as-errors', '-module-cache-path', str(work / 'cache'), str(source), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
