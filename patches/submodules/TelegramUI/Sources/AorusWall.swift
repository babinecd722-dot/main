import Foundation
import UIKit
import SwiftSignalKit
import Postbox
import TelegramCore
import AccountContext
import AppBundle
import ContextUI
import Display
import AorusGram
import AorusGramUI
import UndoUI

private let aorusWallExcludePeerRequested = Notification.Name("aorusgram.wallExcludePeerRequested")

// The tab bar renders a plain image with `tintColor: nil` (only Lottie-backed stock tabs get
// themed), so a template image would fall back to the inherited tint and always look white.
// Bake the colour in instead and hand back an `.alwaysOriginal` image, regenerating it
// whenever the theme changes.
private let aorusHouseTabImageCache: NSCache<NSNumber, UIImage> = {
    let cache = NSCache<NSNumber, UIImage>()
    cache.countLimit = 32
    return cache
}()

private func aorusFilledHouseTabImage(color: UIColor) -> UIImage? {
    var red: CGFloat = 0.0, green: CGFloat = 0.0, blue: CGFloat = 0.0, alpha: CGFloat = 0.0
    color.getRed(&red, green: &green, blue: &blue, alpha: &alpha)
    let key = (UInt32(max(0.0, min(1.0, red)) * 255.0) << 24)
        | (UInt32(max(0.0, min(1.0, green)) * 255.0) << 16)
        | (UInt32(max(0.0, min(1.0, blue)) * 255.0) << 8)
        | UInt32(max(0.0, min(1.0, alpha)) * 255.0)
    if let cached = aorusHouseTabImageCache.object(forKey: NSNumber(value: key)) {
        return cached
    }

    let configuration = UIImage.SymbolConfiguration(pointSize: 25.0, weight: .medium)
    guard let symbol = UIImage(systemName: "house.fill", withConfiguration: configuration)?
        .withTintColor(color, renderingMode: .alwaysOriginal) else {
        return nil
    }

    let format = UIGraphicsImageRendererFormat()
    format.scale = UIScreen.main.scale
    format.opaque = false
    let image = UIGraphicsImageRenderer(size: symbol.size, format: format).image { context in
        symbol.draw(at: .zero)

        // Continue the native doorway through the bottom edge of the filled house.
        let doorwayWidth = symbol.size.width * 0.18
        let doorwayX = (symbol.size.width - doorwayWidth) * 0.5
        let doorwayY = symbol.size.height * 0.82
        context.cgContext.setBlendMode(.clear)
        context.cgContext.fill(CGRect(
            x: doorwayX,
            y: doorwayY,
            width: doorwayWidth,
            height: symbol.size.height - doorwayY
        ))
    }
    let result = image
        .withRenderingMode(.alwaysOriginal)
        .withAlignmentRectInsets(symbol.alignmentRectInsets)
    aorusHouseTabImageCache.setObject(result, forKey: NSNumber(value: key))
    return result
}

/// A post's score for a page: as it ranks, or drawn at random around it for a Refresh.
private func aorusWallPageScore(_ shuffled: Bool, _ message: Message, now: Int32) -> Double {
    let score = aorusWallPostScore(message, now: now)
    return shuffled ? score * Double.random(in: 0.35 ... 1.65) : score
}

/// Ranks a recommended post: engagement, damped by age.
///
/// Reactions weigh far more than views — a view is passive, a reaction is a decision.
/// The logarithm keeps a million-view channel from crowding out everything smaller;
///   what matters is the order of magnitude, not the raw number.
/// Freshness decays on a ~3-day half-life, so a great post from last week can still beat
///   a mediocre one from today, but not by much. This is what keeps the feed "top AND
///   current" rather than either an all-time hall of fame or a plain reverse-chronological
///   dump.
private func aorusWallPostScore(_ message: Message, now: Int32) -> Double {
    var views = 0.0
    var reactions = 0.0
    for attribute in message.attributes {
        if let attribute = attribute as? ViewCountMessageAttribute {
            views = Double(max(0, attribute.count))
        } else if let attribute = attribute as? ReactionsMessageAttribute {
            reactions = attribute.reactions.reduce(0.0) { $0 + Double(max(0, $1.count)) }
        }
    }
    let engagement = views + reactions * 25.0
    let ageDays = max(0.0, Double(now - message.timestamp) / 86400.0)
    let freshness = pow(0.5, ageDays / 3.0)
    return log(1.0 + engagement) * (0.35 + 0.65 * freshness)
}

private func aorusWallMessageWithText(from textSource: Message, on target: Message) -> Message {
    guard target.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
          !textSource.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
        return target
    }
    var attributes = target.attributes.filter { !($0 is TextEntitiesMessageAttribute) }
    for attribute in textSource.attributes where attribute is TextEntitiesMessageAttribute {
        attributes.append(attribute)
    }
    var associatedMedia = target.associatedMedia
    for (key, value) in textSource.associatedMedia where associatedMedia[key] == nil {
        associatedMedia[key] = value
    }
    return Message(
        stableId: target.stableId,
        stableVersion: target.stableVersion,
        id: target.id,
        globallyUniqueId: target.globallyUniqueId,
        groupingKey: target.groupingKey,
        groupInfo: target.groupInfo,
        threadId: target.threadId,
        timestamp: target.timestamp,
        flags: target.flags,
        tags: target.tags,
        globalTags: target.globalTags,
        localTags: target.localTags,
        customTags: target.customTags,
        forwardInfo: target.forwardInfo,
        author: target.author,
        text: textSource.text,
        attributes: attributes,
        media: target.media,
        peers: target.peers,
        associatedMessages: target.associatedMessages,
        associatedMessageIds: target.associatedMessageIds,
        associatedMedia: associatedMedia,
        associatedThreadInfo: target.associatedThreadInfo,
        associatedStories: target.associatedStories
    )
}

public final class AorusWallChatContents: NSObject, ChatCustomContentsProtocol {
    // Computed, not stored: the language can change while the app is running and a stored
    // copy would keep the title in the old language until the next launch.
    public var title: String { AorusL10n.current.wallTitle }
    public let aorusIsWall = true

    private final class Impl {
        let queue: Queue
        let context: AccountContext
        let accountId: Int64

        private(set) var mergedHistoryView: EngineRawMessageHistoryView?
        private var currentMessageIds: [MessageId] = []
        private var currentMessages: [MessageId: Message] = [:]
        /// The published entry array and where each post sits in it.
        ///
        /// A live update touches a handful of posts, but rebuilding the array from
        /// `currentMessageIds` cost one entry construction and one dictionary lookup for every
        /// post in the feed — thousands of them — each time a view counter ticked. Composition
        /// only ever changes in applyMessages, so the array is built there and patched in place
        /// afterwards.
        private var currentEntries: [EngineRawMessageHistoryEntry] = []
        private var currentEntryPositions: [MessageId: Int] = [:]
        /// A batched redraw is already scheduled for content that is not time critical.
        private var hasDeferredContentPublish = false
        private static let deferredContentPublishDelay: Double = 0.3
        private var visibleDurations: [MessageId: Double] = [:]
        private var markedInCurrentView = Set<MessageId>()
        private var lastVisibilityTimestamp: Double?
        private var previousVisibleMessageIds = Set<MessageId>()
        /// Posts of the current feed that have been readable on screen. Being on screen is not
        /// being viewed -- only reading a post marks it seen -- so nothing here is recorded.
        /// Refresh holds these back from the feed it builds, so it opens on posts the reader
        /// has not just had in front of them; they stay unseen and can come back later.
        private var displayedInFeed = Set<MessageId>()
        /// Every post that has been readable on screen since the app started, in any feed. A
        /// Refresh holds all of them back, not only the last screen's: holding back the last
        /// screen alone made two Refreshes trade the same two feeds back and forth.
        private var shownThisSession = Set<MessageId>()
        private var loadDisposable: Disposable?
        private var loadMoreDisposable: Disposable?
        private var recommendationRequestDisposable: Disposable?
        private var recommendedChannelsDisposable: Disposable?
        private let recommendedPreloadDisposable = MetaDisposable()
        private var recommendedPeerIds: [PeerId] = []
        /// The last set Telegram returned for `recommendedChannels(peerId: nil)`, kept apart
        /// from `recommendedPeerIds` so the "did it actually change" check is not defeated by
        /// the sources expansion adds.
        private var globalRecommendedPeerIds: [PeerId] = []
        private var recommendationsEnabled = false
        private var isVisible = false
        private var lastLoadMoreMarkedCount = 0

        // Background top-up. The Wall used to only fetch more once the user had marked posts
        // as seen, so a fast reader could scroll straight into an empty feed. A low-frequency
        // prefetch keeps the buffer full while the tab is open.
        private var prefetchTimer: SwiftSignalKit.Timer?
        private var isPrefetching = false
        /// How many top-ups in a row have come back with nothing the reader can be shown.
        /// Drives the retry spacing only; it never stops the retries.
        private var consecutiveTopUpRetries = 0

        // The Wall serves a hand-assembled snapshot rather than a live history view, so
        // anything that mutates a message afterwards — a reaction being applied, an edit, a
        // view counter — was invisible until the next rebuild. Watching the posts currently
        // on screen keeps their contents live without disturbing the composition of the feed.
        private var messageUpdatesDisposable: Disposable?
        private var observedMessageIds = Set<MessageId>()

        // Running dry is answered by widening the set of SOURCES, never the time window:
        // Telegram exposes "similar channels" per channel, so every channel already in the
        // feed is a seed for more. That keeps posts recent while making the feed effectively
        // bottomless.
        private var expansionDisposable: Disposable?
        private var expansionPreloadDisposable = DisposableSet()
        private var thumbnailPreloads: [MediaResourceId: MetaDisposable] = [:]
        private var expandedSeeds = Set<PeerId>()
        /// Every recommendation source seen during the current settings session. This is kept
        /// separately from the active 512-source window so evicted channels cannot be discovered
        /// again through another seed and consume the window in a loop.
        private var discoveredRecommendationPeerIds = Set<PeerId>()
        private static let maxRecommendedSources = 512
        /// How far a source is from the reader: 1 = Telegram's direct recommendations,
        /// 2 = similar-to-those, 3 = similar-to-similar, and so on. Subscribed channels are
        /// not in here at all — they are collected separately and always rank first.
        private var sourceGeneration: [PeerId: Int] = [:]
        /// Channels the reader has excluded. Held here as well as in the settings store so
        /// that source selection — which runs outside the Postbox transaction — can honour it
        /// without touching UserDefaults on every decision.
        private var excludedPeerIds = Set<Int64>()

        /// Below this many unseen posts still ahead of the reader the feed counts as running
        /// dry and fetches another page; below the second, it also widens its sources.
        private static let prefetchThreshold = 40
        private static let expansionThreshold = 20

        /// Spacing between top-up retries, and how far it is allowed to open up.
        ///
        /// Both retry paths in topUp used to call it again straight from the signal callback.
        /// The guard at the top of topUp cannot stop that: isPrefetching and loadMoreDisposable
        /// are both cleared a few lines earlier, so every retry passed it. Each attempt is a
        /// full Postbox transaction that walks the unread chat lists — root and archive — and
        /// then gathers and scores candidates per channel, so a reader scrolling steadily, which
        /// is exactly what invalidates a page, kept a core busy from one transaction to the next
        /// with nothing in between.
        ///
        /// The retries themselves are unchanged and unlimited: the feed still refills for as
        /// long as it takes, so an endless feed stays endless. Only the spacing is new, and it
        /// widens while retries keep coming up empty so a large or awkward feed cannot pin the
        /// CPU either. A page that succeeds resets it, which is the normal path — a reader who
        /// is not outrunning the loader never reaches any of this.
        private static let topUpRetryDelay = 0.15
        private static let topUpMaxRetryDelay = 1.0

        /// Page shape. The per-channel quotas live in collectPage; these bound the work.
        private static let pageLimit = 50
        private static let candidatesPerChannel = 10
        /// How much of the feed is kept in memory. ChatHistoryListNode diffs the published
        /// entry array with mergeListsStableWithUpdates on the main thread, so this is directly
        /// the cost of every redraw. 600 is still far more than a reader scrolls back through
        /// in one session, and everything above it has been read already.
        private static let maxFeedLength = 600
        private static let hardMaxFeedLength = 800
        /// Posts this close above the viewport are never trimmed, whatever the limits say.
        private static let trimSafetyMargin = 80
        private static let fetchBatchPerChannel = 24
        private static let maxFetchPerChannel = 48

        /// How far below the frontier a page may reach, in seconds. It starts narrow so the
        /// top of the feed is current, and widens when a page comes back empty so the feed
        /// keeps going instead of hitting a wall.
        private static let initialWindowSpan: Int32 = 14 * 24 * 60 * 60
        private static let maxWindowSpan: Int32 = 512 * 24 * 60 * 60
        private var windowSpan: Int32 = Impl.initialWindowSpan

        /// Every post already handed to the feed since the last Refresh. Pages exclude these
        /// by id, so nothing is ever collected — or shown — twice.
        private var placedIds = Set<MessageId>()

        /// How many recommended channels one page may scan, and where the rotating part of
        /// that window currently starts. With up to 512 sources, scanning every one of them on
        /// every page meant six figures of message reads per top-up — and top-ups are frequent.
        /// Nothing is lost by splitting the work: pages exclude by id, so a channel skipped now
        /// is simply collected on a later page.
        private static let subscribedScanBatch = 24
        private static let recommendedScanBatch = 24
        private static let maxExpansionAdditions = 8
        private static let minimumHealthySourceCount = 8
        private var subscribedScanCursor = 0
        private var recommendedScanCursor = 0
        /// Also re-ask Telegram for recommendations periodically, not only when the
        /// setting is toggled.
        private var lastRecommendationRefresh: Double = 0.0
        private static let recommendationRefreshInterval: Double = 15 * 60

        let historyViewStream = ValuePipe<(EngineRawMessageHistoryView, EngineViewUpdateType)>()
        let searchingPromise = ValuePromise<Bool>(true, ignoreRepeated: true)
        var badgeUpdated: (Int) -> Void = { _ in }

        init(queue: Queue, context: AccountContext) {
            self.queue = queue
            self.context = context
            self.accountId = context.account.id.int64
            // Before anything asks for a source: the exclusion list gates which channels may
            // be recommended, preloaded or used as a seed at all.
            self.applyExclusions()
            self.updateRecommendationsIfNeeded()
            self.reload(updateType: .Initial)
        }

        deinit {
            self.loadDisposable?.dispose()
            self.loadMoreDisposable?.dispose()
            self.recommendationRequestDisposable?.dispose()
            self.recommendedChannelsDisposable?.dispose()
            self.recommendedPreloadDisposable.dispose()
            self.prefetchTimer?.invalidate()
            self.messageUpdatesDisposable?.dispose()
            self.expansionDisposable?.dispose()
            self.expansionPreloadDisposable.dispose()
            for preload in self.thumbnailPreloads.values { preload.dispose() }
        }

        private func updateRecommendationsIfNeeded(forceRefresh: Bool = false) {
            let enabled = AorusWallSettingsStore.showRecommended(accountId: self.accountId)
            let now = ProcessInfo.processInfo.systemUptime
            // Re-run not only when the setting flips, but also periodically: Telegram's
            // recommendation set changes over time, and without this the Wall kept serving
            // whatever was fetched at launch.
            let isStale = enabled
                && self.lastRecommendationRefresh > 0.0
                && (now - self.lastRecommendationRefresh) >= Impl.recommendationRefreshInterval
            let settingChanged = enabled != self.recommendationsEnabled
            guard settingChanged || isStale || (forceRefresh && enabled) else {
                return
            }
            self.lastRecommendationRefresh = enabled ? now : 0.0
            self.recommendationsEnabled = enabled
            self.recommendationRequestDisposable?.dispose()
            self.recommendationRequestDisposable = nil
            self.recommendedChannelsDisposable?.dispose()
            self.recommendedChannelsDisposable = nil

            // Only wipe the known set when the user actually flipped the switch. On the
            // periodic re-check we keep it, so the callback below can compare against it and
            // stay silent when Telegram returns the same channels — otherwise every refresh
            // would look like a change and rebuild the feed under the reader.
            if settingChanged {
                self.recommendedPreloadDisposable.set(nil)
                self.recommendedPeerIds = []
                self.globalRecommendedPeerIds = []
                // Expansion state belongs to the previous session of the feature.
                self.expansionDisposable?.dispose()
                self.expansionDisposable = nil
                self.expansionPreloadDisposable.dispose()
                self.expansionPreloadDisposable = DisposableSet()
                self.expandedSeeds.removeAll()
                self.discoveredRecommendationPeerIds.removeAll()
                self.sourceGeneration.removeAll()
            }

            guard enabled else {
                return
            }

            self.recommendationRequestDisposable = self.context.engine.peers
                .requestGlobalRecommendedChannelsIfNeeded()
                .start()
            self.recommendedChannelsDisposable = (
                self.context.engine.peers.recommendedChannels(peerId: nil)
                |> deliverOn(self.queue)
            ).start(next: { [weak self] recommendedChannels in
                guard let self else {
                    return
                }
                let peerIds = Array((recommendedChannels?.channels.map(\.peer.id) ?? [])
                    .filter { !self.isExcluded($0) }
                    .prefix(32))
                // Compare against the previous GLOBAL list, not against the whole source set.
                // `recommendedPeerIds` also holds everything source expansion discovered, so it
                // never equalled these 32 ids once a single expansion had happened — every
                // emission of this signal looked like a change.
                guard peerIds != self.globalRecommendedPeerIds else {
                    return
                }
                self.globalRecommendedPeerIds = peerIds
                // Merge, never replace. Assigning `peerIds` here wiped every channel found by
                // expansion and dropped the feed back to the same 32 global recommendations —
                // which is exactly why the same channels kept coming round.
                var mergedPeerIds = peerIds
                let global = Set(peerIds)
                for peerId in self.recommendedPeerIds where
                    !global.contains(peerId) && mergedPeerIds.count < Impl.maxRecommendedSources {
                    mergedPeerIds.append(peerId)
                }
                self.recommendedPeerIds = mergedPeerIds
                self.discoveredRecommendationPeerIds.formUnion(peerIds)
                // Telegram's own recommendations are the closest sources there are.
                for peerId in peerIds {
                    self.sourceGeneration[peerId] = 1
                }

                // Preload only the closest few. Polling 32 channels at once is a burst of
                // network and database work right as the reader opens the Wall, and it was a
                // large part of why entering it stuttered. The rest are pulled in on demand by
                // source expansion, which releases its subscriptions shortly after.
                let preloadDisposable = DisposableSet()
                for peerId in peerIds.prefix(8) {
                    preloadDisposable.add(self.context.account.viewTracker.polledChannel(peerId: peerId).start())
                    preloadDisposable.add(self.context.account.addAdditionalPreloadHistoryPeerId(peerId: peerId))
                }
                self.recommendedPreloadDisposable.set(preloadDisposable)
                // Rebuilding the feed is only right when there is nothing to disturb. Once the
                // reader has a feed, new sources are added to the frontier instead, so a
                // recommendation refresh can never reshuffle the list under them. The repeats
                // give the preloaded histories time to arrive over the network.
                self.applyNewRecommendationSources()
                for delay in [1.5, 4.0] {
                    self.queue.after(delay) { [weak self] in
                        self?.applyNewRecommendationSources()
                    }
                }
            })
        }

        /// Bring freshly recommended channels into the feed.
        ///
        /// Rebuilding is only right when there is nothing to disturb. Once the reader has a
        /// feed, new sources are added to the frontier instead, so a recommendation refresh can
        /// never reshuffle the list under them.
        private func applyNewRecommendationSources() {
            guard self.recommendationsEnabled else {
                return
            }
            if self.currentMessageIds.isEmpty {
                self.reload(updateType: .Generic)
            } else {
                self.topUp(force: true)
            }
        }

        /// Take the exclusion list out of every part of the Wall at once.
        ///
        /// Filtering excluded channels only when a page is assembled is not enough. An excluded
        /// channel still occupied a slot in the 512-source window and in the rotating scan
        /// window, was still preloaded and polled over the network, and — most visibly — was
        /// still used as a SEED, so its similar channels kept being pulled into the feed. The
        /// reader excluded a channel and got more of the same. It is now removed from source
        /// selection entirely; it stays in `discoveredRecommendationPeerIds` so expansion
        /// cannot rediscover it through some other seed.
        func applyExclusions() {
            let excluded = AorusWallSettingsStore.excludedPeerIds(accountId: self.accountId)
            let removed = AorusWallSettingsStore.removedMessageIds(accountId: self.accountId)
            self.excludedPeerIds = excluded
            self.recommendedPeerIds.removeAll(where: { excluded.contains($0.toInt64()) })
            self.globalRecommendedPeerIds.removeAll(where: { excluded.contains($0.toInt64()) })
            for peerId in Array(self.sourceGeneration.keys) where excluded.contains(peerId.toInt64()) {
                self.sourceGeneration.removeValue(forKey: peerId)
            }
            self.expandedSeeds = self.expandedSeeds.filter { !excluded.contains($0.toInt64()) }

            // Publish the filtered snapshot immediately. Settings changes deliberately never
            // rebuild the feed: stable message ids let the native list animate these rows out
            // while every unrelated post keeps its position.
            let current = self.currentMessageIds.compactMap { self.currentMessages[$0] }
            let filtered = current.filter { !excluded.contains($0.id.peerId.toInt64()) && !removed.contains($0.id) }
            if filtered.count != current.count {
                self.applyMessages(filtered, updateType: .Generic, preserveCurrent: false)
                self.previousVisibleMessageIds = self.previousVisibleMessageIds.filter {
                    !excluded.contains($0.peerId.toInt64()) && !removed.contains($0)
                }
                self.observeVisibleMessages(
                    self.observedMessageIds.filter { !excluded.contains($0.peerId.toInt64()) && !removed.contains($0) }
                )
            }
        }

        private func isExcluded(_ peerId: PeerId) -> Bool {
            return self.excludedPeerIds.contains(peerId.toInt64())
        }

        /// Pull in more recommended CHANNELS, using channels already in the feed as seeds.
        /// Called when a page comes back with nothing new — the alternative (reaching further
        /// back in time) would just make the feed stale.
        private func expandRecommendationSources() {
            guard self.recommendationsEnabled, self.expansionDisposable == nil else {
                return
            }

            // At the cap, evict the most DISTANT sources instead of stopping. They are the
            // least relevant, and dropping them frees room for the chain to keep going — so
            // the feed never reaches a hard stop. Evicted channels stay in `expandedSeeds`,
            // so they are not re-discovered in a loop.
            if self.recommendedPeerIds.count >= Impl.maxRecommendedSources {
                let evictionCount = max(1, Impl.maxRecommendedSources / 8)
                let byDistance = self.recommendedPeerIds.sorted(by: {
                    (self.sourceGeneration[$0] ?? 1) > (self.sourceGeneration[$1] ?? 1)
                })
                let evicted = Set(byDistance.prefix(evictionCount))
                self.recommendedPeerIds.removeAll(where: { evicted.contains($0) })
                for peerId in evicted {
                    self.sourceGeneration.removeValue(forKey: peerId)
                }
            }

            // Seed pool = channels on screen plus every source discovered so far. Once the
            // on-screen ones are used up, the discovered channels become seeds themselves —
            // similar-of-similar, indefinitely, so the feed has no natural end.
            var seedPool = Set(self.currentMessageIds.map(\.peerId))
            seedPool.formUnion(self.recommendedPeerIds)
            // An excluded channel must not father recommendations either.
            seedPool = seedPool.filter { !self.isExcluded($0) }
            // Prefer the closest sources first, so expansion drifts away from the reader's
            // interests as slowly as possible.
            let candidates = seedPool
                .subtracting(self.expandedSeeds)
                .sorted(by: { lhs, rhs in
                    let left = self.sourceGeneration[lhs] ?? 0
                    let right = self.sourceGeneration[rhs] ?? 0
                    return left == right ? lhs < rhs : left < right
                })
            guard !candidates.isEmpty else {
                return
            }
            // Always take the closest unused seed. Used seeds are already excluded above, so
            // a rotating cursor would only defeat the ordering by jumping to a distant one.
            let seed = candidates[0]
            // A subscribed channel is rank 0 in the feed, but channels similar to it are not
            // direct Telegram recommendations. Start expansion at rank 2 for both subscribed
            // seeds and direct recommendation seeds.
            let seedGeneration = max(1, self.sourceGeneration[seed] ?? 1)
            self.expandedSeeds.insert(seed)

            // Kick the fetch, then wait for the cache to actually hold something. These are
            // kept separate on purpose: the request completes with no value, so chaining it
            // onto the value signal would not type-check.
            let _ = self.context.engine.peers.requestRecommendedChannels(peerId: seed).startStandalone()
            self.expansionDisposable = (
                self.context.engine.peers.recommendedChannels(peerId: seed)
                |> filter { ($0?.channels.isEmpty == false) }
                |> take(1)
                |> deliverOn(self.queue)
            ).start(next: { [weak self] recommendedChannels in
                guard let self else {
                    return
                }
                self.expansionDisposable = nil
                let additions = (recommendedChannels?.channels.map(\.peer.id) ?? [])
                    .filter { !self.discoveredRecommendationPeerIds.contains($0) && !self.isExcluded($0) }
                    .prefix(min(
                        Impl.maxExpansionAdditions,
                        max(0, Impl.maxRecommendedSources - self.recommendedPeerIds.count)
                    ))
                guard !additions.isEmpty else {
                    // This seed only suggested channels we already have. Move on to the next
                    // one rather than waiting for the background timer — the reader is sitting
                    // at the end of the feed right now.
                    self.scheduleExpansionRetry()
                    return
                }
                self.recommendedPeerIds.append(contentsOf: additions)
                self.discoveredRecommendationPeerIds.formUnion(additions)
                // Preloading is only needed to pull a channel's recent history INTO the local
                // database; once it lands the posts stay there and are collected from disk.
                // Holding these subscriptions forever would leave hundreds of channels being
                // polled in the background, so they are released shortly after.
                let preload = DisposableSet()
                for peerId in additions {
                    self.sourceGeneration[peerId] = seedGeneration + 1
                    preload.add(self.context.account.viewTracker.polledChannel(peerId: peerId).start())
                    preload.add(self.context.account.addAdditionalPreloadHistoryPeerId(peerId: peerId))
                }
                self.expansionPreloadDisposable.add(preload)
                self.queue.after(60.0) { [weak self, weak preload] in
                    guard let preload else {
                        return
                    }
                    self?.expansionPreloadDisposable.remove(preload)
                    preload.dispose()
                }
                // Their history has to arrive over the network before it can be collected, so
                // re-check twice: once quickly, and once late enough that a slow connection
                // still gets its posts into the feed rather than being written off as a dead
                // seed.
                for delay in [2.0, 8.0] {
                    self.queue.after(delay) { [weak self] in
                        guard let self, self.recommendationsEnabled else {
                            return
                        }
                        self.topUp(force: true)
                    }
                }
            })

            // If this seed simply has no similar channels the signal above never fires, so
            // release the slot and try a different seed.
            self.queue.after(8.0) { [weak self] in
                guard let self, self.expansionDisposable != nil else {
                    return
                }
                self.expansionDisposable?.dispose()
                self.expansionDisposable = nil
                self.scheduleExpansionRetry()
            }
        }

        /// Try the next seed after an expansion produced no new channels. Each attempt consumes
        /// one seed (it is recorded in `expandedSeeds` before the request), so the chain always
        /// terminates once the seed pool is exhausted — it cannot spin.
        private func scheduleExpansionRetry() {
            self.queue.after(3.0) { [weak self] in
                guard let self, self.recommendationsEnabled, self.isVisible else {
                    return
                }
                self.topUp(force: true)
            }
        }

        /// The recommended channels the next page will scan.
        ///
        /// `recommendedPeerIds` is in discovery order, so its head holds the closest sources
        /// (Telegram's direct recommendations) and its tail the similar-of-similar chain. The
        /// head is therefore always scanned — that is what keeps close sources ranked above
        /// distant ones — while the tail is covered by a rotating window, so every source is
        /// reached within a few pages instead of all of them being scanned every time.
        private func nextRecommendedScanWindow() -> [PeerId] {
            let all = self.recommendedPeerIds
            guard all.count > Impl.recommendedScanBatch else {
                return all
            }
            let headCount = Impl.recommendedScanBatch / 2
            let head = Array(all.prefix(headCount))
            let tail = Array(all.dropFirst(headCount))
            guard !tail.isEmpty else {
                return head
            }
            let windowCount = Impl.recommendedScanBatch - headCount
            let start = self.recommendedScanCursor % tail.count
            let rotated = Array(tail[start...]) + Array(tail[..<start])
            self.recommendedScanCursor = (start + windowCount) % tail.count
            return head + Array(rotated.prefix(windowCount))
        }

        /// One page of the feed.
        ///
        /// The array handed to ChatHistoryListNode MUST be sorted ascending by MessageIndex.
        /// That is a hard requirement, not a preference: ChatHistoryEntry is Comparable by
        /// index, and the list diffs with mergeListsStableWithUpdates — an ordered merge over
        /// two sorted lists. Hand it an unsorted array and the diff degenerates into wholesale
        /// removes and inserts: every visible row is torn down and rebuilt (the stutter on
        /// entering and while scrolling), the list re-anchors (the jumps back to the top), and
        /// the reader lands at the start looking at the same channels again.
        ///
        /// So a page may only contain posts OLDER than `frontier` — the oldest post the reader
        /// can currently see. Those merge in below the viewport, where they cannot disturb
        /// anything on screen. `span` is how far below the frontier this page may reach; it
        /// widens when a page comes back empty, which is what keeps the feed going without
        /// dragging ancient posts up to the top.
        /// `shuffled` draws the page instead of taking the best posts as they rank: every post's
        /// score is scaled by a random factor, so the posts a Refresh brings are a different
        /// draw from the unread ones each time, still leaning towards the better ones.
        private func collectPage(frontier: MessageIndex?, span: Int32, shuffled: Bool = false) -> Signal<[Message], NoError> {
            let accountId = self.accountId
            let recommendedPeerIds = self.recommendationsEnabled ? self.nextRecommendedScanWindow() : []
            let sourceGeneration = self.sourceGeneration
            let placed = self.placedIds
            let subscribedScanCursor = self.subscribedScanCursor
            self.subscribedScanCursor = self.subscribedScanCursor &+ Impl.subscribedScanBatch
            var currentSourceCounts: [PeerId: Int] = [:]
            for id in self.currentMessageIds {
                currentSourceCounts[id.peerId, default: 0] += 1
            }
            return self.context.account.postbox.transaction { transaction -> [Message] in
                let excluded = AorusWallSettingsStore.excludedPeerIds(accountId: accountId)
                let seen = AorusWallSettingsStore.seenMessageIds(accountId: accountId)
                let removed = AorusWallSettingsStore.removedMessageIds(accountId: accountId)
                let includeArchived = AorusWallSettingsStore.showArchived(accountId: accountId)

                let channelFilter: (Peer) -> Bool = { peer in
                    guard let channel = peer as? TelegramChannel, case .broadcast = channel.info else {
                        return false
                    }
                    return !excluded.contains(channel.id.toInt64())
                }

                var peerIds = transaction.getUnreadChatListPeerIds(
                    groupId: .root,
                    filterPredicate: nil,
                    additionalFilter: channelFilter,
                    stopOnFirstMatch: false
                )
                if includeArchived {
                    peerIds.append(contentsOf: transaction.getUnreadChatListPeerIds(
                        groupId: Namespaces.PeerGroup.archive,
                        filterPredicate: nil,
                        additionalFilter: channelFilter,
                        stopOnFirstMatch: false
                    ))
                }

                let now = Int32(Date().timeIntervalSince1970)
                let ceiling = frontier?.timestamp ?? now
                let floor: Int32 = span > 0 ? max(0, ceiling &- span) : 0

                // Candidates are collected per channel, so that one busy channel cannot take
                // the whole page. `rank` is the distance of the source from the reader:
                // 0 = subscribed, 1 = Telegram's own recommendations, 2+ = the
                // similar-of-similar chain.
                var buckets: [PeerId: (rank: Int, messages: [(message: Message, score: Double)])] = [:]
                var groupSiblings: [PeerId: [Int64: [Message]]] = [:]
                var uniqueIds = Set<MessageId>()

                func gather(peerId: PeerId, rank: Int, readState: CombinedPeerReadState?) {
                    var collected: [(message: Message, score: Double)] = []
                    var peerGroups: [Int64: [Message]] = [:]
                    var groupCaptions: [Int64: Message] = [:]
                    var fromIndex = MessageIndex.upperBound(
                        peerId: peerId,
                        timestamp: ceiling,
                        namespace: Namespaces.Message.Cloud
                    )
                    var fetchedCount = 0
                    var reachedFloor = false

                    // Fetch from this page's frontier, not from the top of the channel. The old
                    // scanTopMessages path restarted at the newest post on every page, scanned
                    // all 800 rows even after its callback returned false, and could never reach
                    // history older than those 800 rows.
                    while collected.count < Impl.candidatesPerChannel
                        && fetchedCount < Impl.maxFetchPerChannel
                        && !reachedFloor {
                        var batch = transaction.aorusWallMessages(
                            peerId: peerId,
                            namespace: Namespaces.Message.Cloud,
                            before: fromIndex,
                            limit: min(
                                Impl.fetchBatchPerChannel,
                                Impl.maxFetchPerChannel - fetchedCount
                            )
                        )
                        guard !batch.isEmpty else {
                            break
                        }
                        fetchedCount += batch.count

                        // Complete any album split across the batch boundary so a video item at
                        // the tail of `batch` never loses the earlier sibling that holds its text.
                        if let tail = batch.last, let tailGroupKey = tail.groupingKey {
                            let tailSiblings = transaction.aorusWallMessages(
                                peerId: peerId,
                                namespace: Namespaces.Message.Cloud,
                                before: tail.index,
                                limit: 10
                            ).prefix(while: { $0.groupingKey == tailGroupKey })
                            if !tailSiblings.isEmpty {
                                batch.append(contentsOf: tailSiblings)
                                fetchedCount += tailSiblings.count
                            }
                        }

                        for item in batch {
                            if let key = item.groupingKey,
                               !item.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                               groupCaptions[key] == nil {
                                groupCaptions[key] = item
                            }
                        }

                        func adjacentCompanionText(for mediaMessage: Message, at index: Int) -> Message? {
                            let neighbors = [index - 1, index + 1]
                            for neighborIndex in neighbors where batch.indices.contains(neighborIndex) {
                                let candidate = batch[neighborIndex]
                                guard candidate.groupingKey == nil,
                                      candidate.media.isEmpty,
                                      !candidate.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                                      abs(candidate.timestamp - mediaMessage.timestamp) <= 120 else {
                                    continue
                                }
                                let otherNeighbors = [neighborIndex - 1, neighborIndex + 1]
                                let closerToAnotherMedia = otherNeighbors.contains { otherIdx in
                                    guard otherIdx != index, batch.indices.contains(otherIdx) else { return false }
                                    let other = batch[otherIdx]
                                    return other.groupingKey == nil
                                        && !other.media.isEmpty
                                        && other.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                                        && abs(other.timestamp - candidate.timestamp) < abs(mediaMessage.timestamp - candidate.timestamp)
                                }
                                if !closerToAnotherMedia {
                                    return candidate
                                }
                            }
                            return nil
                        }

                        for (idx, rawMessage) in batch.enumerated() {
                            var message = rawMessage
                            if message.timestamp < floor {
                                reachedFloor = true
                                break
                            }
                            if let frontier, !(message.index < frontier) {
                                continue
                            }
                            if let readState, readState.isIncomingMessageIndexRead(message.index) {
                                continue
                            }
                            if removed.contains(message.id) || AorusWallSettingsStore.isSeen(message.id, in: seen) || placed.contains(message.id) {
                                continue
                            }
                            // A standalone text post that sits directly beside a captionless media
                            // post in the same channel is the body of that media post; attach it to
                            // the media rather than letting the media win the channel quota naked.
                            if message.groupingKey == nil,
                               message.media.isEmpty,
                               !message.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                                let belongsToAdjacentMedia = [idx - 1, idx + 1].contains { mediaIdx in
                                    guard batch.indices.contains(mediaIdx) else { return false }
                                    let other = batch[mediaIdx]
                                    return other.groupingKey == nil
                                        && !other.media.isEmpty
                                        && other.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                                        && abs(other.timestamp - message.timestamp) <= 120
                                        && adjacentCompanionText(for: other, at: mediaIdx)?.id == message.id
                                }
                                if belongsToAdjacentMedia {
                                    continue
                                }
                            }
                            guard uniqueIds.insert(message.id).inserted else {
                                continue
                            }
                            if let groupKey = message.groupingKey {
                                let existing = peerGroups[groupKey] ?? []
                                peerGroups[groupKey] = existing + [message]
                                let score = aorusWallPageScore(shuffled,
                                    groupCaptions[groupKey].map { aorusWallMessageWithText(from: $0, on: message) } ?? message,
                                    now: now
                                )
                                if let existingIdx = collected.firstIndex(where: { $0.message.groupingKey == groupKey }) {
                                    if score > collected[existingIdx].score {
                                        collected[existingIdx] = (collected[existingIdx].message, score)
                                    }
                                    continue
                                }
                                collected.append((message, score))
                            } else {
                                if !message.media.isEmpty,
                                   message.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                                   let companion = adjacentCompanionText(for: message, at: idx) {
                                    uniqueIds.insert(companion.id)
                                    message = aorusWallMessageWithText(from: companion, on: message)
                                }
                                collected.append((message, aorusWallPageScore(shuffled, message, now: now)))
                            }
                            if collected.count >= Impl.candidatesPerChannel {
                                break
                            }
                        }

                        guard let last = batch.last, last.index < fromIndex else {
                            break
                        }
                        fromIndex = last.index
                    }
                    for (groupKey, members) in peerGroups {
                        let sortedMembers = members.sorted(by: { $0.index < $1.index })
                        if !sortedMembers.contains(where: { !$0.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }),
                           let captionSource = groupCaptions[groupKey],
                           let first = sortedMembers.first {
                            var updated = sortedMembers
                            updated[0] = aorusWallMessageWithText(from: captionSource, on: first)
                            peerGroups[groupKey] = updated
                        } else {
                            peerGroups[groupKey] = sortedMembers
                        }
                    }
                    if !peerGroups.isEmpty {
                        groupSiblings[peerId] = peerGroups
                    }
                    if !collected.isEmpty {
                        buckets[peerId] = (rank, collected)
                    }
                }

                // A large account can have hundreds of unread channels. Scanning all of them on
                // every eight-second top-up was the main source of heat: each pass performed
                // thousands of Postbox reads even when the reader was standing still. Rotate a
                // bounded window instead; pages de-duplicate by id, so every channel is still
                // reached without repeating the same work continuously.
                let subscribedPeerIds = Array(Set(peerIds)).sorted()
                let subscribedWindow: [PeerId]
                if subscribedPeerIds.count > Impl.subscribedScanBatch {
                    let start = subscribedScanCursor % subscribedPeerIds.count
                    let rotated = Array(subscribedPeerIds[start...]) + Array(subscribedPeerIds[..<start])
                    subscribedWindow = Array(rotated.prefix(Impl.subscribedScanBatch))
                } else {
                    subscribedWindow = subscribedPeerIds
                }
                for peerId in subscribedWindow {
                    guard let readState = transaction.getCombinedPeerReadState(peerId) else {
                        continue
                    }
                    gather(peerId: peerId, rank: 0, readState: readState)
                }
                for peerId in recommendedPeerIds {
                    guard buckets[peerId] == nil,
                          !excluded.contains(peerId.toInt64()),
                          let channel = transaction.getPeer(peerId) as? TelegramChannel,
                          case .broadcast = channel.info else {
                        continue
                    }
                    gather(peerId: peerId, rank: max(1, sourceGeneration[peerId] ?? 1), readState: nil)
                }

                // Each channel contributes only its best few. Selection then happens by source
                // tier: subscribed + Telegram's direct recommendations first, followed by
                // similar channels, then similar-of-similar generation by generation. Sorting
                // only by timestamp before truncating (the previous implementation) allowed
                // newer distant sources to evict every subscribed post from a page.
                var candidatesByRank: [Int: [PeerId: [(message: Message, score: Double)]]] = [:]
                for (peerId, bucket) in buckets {
                    // One post per channel whenever there is breadth to fill the page: with 24
                    // subscribed and 24 recommended sources in each rotating scan, no busy
                    // channel can appear as a solid block, and its older posts stay eligible on
                    // later pages. When few sources are available — recommendations switched
                    // off, or a small account — a hard quota of one would return a five-post
                    // page and make the reader wait through a fetch every screenful, so the
                    // quota opens up exactly as far as the shortage requires.
                    let quota = max(1, min(6, Impl.pageLimit / max(1, buckets.count)))
                    let best = bucket.messages
                        .sorted(by: { $0.score == $1.score ? $0.message.index > $1.message.index : $0.score > $1.score })
                        .prefix(quota)
                    var sources = candidatesByRank[bucket.rank] ?? [:]
                    sources[peerId] = Array(best)
                    candidatesByRank[bucket.rank] = sources
                }

                var page: [Message] = []

                // Interleave channels one post at a time. Sorting a flat candidate array let one
                // prolific source win every page; its quota reset on the next page, producing a
                // feed made almost entirely from that channel. Existing feed counts put sources
                // the reader has seen least first, while the score still orders posts within a
                // channel. If only one source is available it contributes its small quota and the
                // next recommendation generation gets room instead of cloning that source down
                // the entire Wall.
                func appendTier(_ sources: [PeerId: [(message: Message, score: Double)]]) {
                    guard page.count < Impl.pageLimit else {
                        return
                    }
                    let orderedSources = sources.map { (peerId: $0.key, messages: $0.value) }.sorted(by: {
                        let leftCount = currentSourceCounts[$0.peerId, default: 0]
                        let rightCount = currentSourceCounts[$1.peerId, default: 0]
                        if leftCount != rightCount {
                            return leftCount < rightCount
                        }
                        let leftScore = $0.messages.first?.score ?? 0.0
                        let rightScore = $1.messages.first?.score ?? 0.0
                        return leftScore == rightScore ? $0.peerId < $1.peerId : leftScore > rightScore
                    })
                    var offsets: [PeerId: Int] = [:]
                    while page.count < Impl.pageLimit {
                        var appended = false
                        for source in orderedSources {
                            guard page.count < Impl.pageLimit else {
                                break
                            }
                            let offset = offsets[source.peerId, default: 0]
                            guard offset < source.messages.count else {
                                continue
                            }
                            let chosen = source.messages[offset].message
                            if let groupKey = chosen.groupingKey,
                               let siblings = groupSiblings[source.peerId]?[groupKey],
                               !siblings.isEmpty {
                                page.append(contentsOf: siblings)
                            } else {
                                page.append(chosen)
                            }
                            offsets[source.peerId] = offset + 1
                            appended = true
                        }
                        if !appended {
                            break
                        }
                    }
                }

                // Rank 0 and 1 are the user's priority set and compete by post quality. More
                // distant generations are considered only if that set leaves room.
                var prioritySources = candidatesByRank[1] ?? [:]
                for (peerId, messages) in candidatesByRank[0] ?? [:] {
                    prioritySources[peerId] = messages
                }
                appendTier(prioritySources)
                for rank in candidatesByRank.keys.filter({ $0 >= 2 }).sorted() {
                    appendTier(candidatesByRank[rank] ?? [:])
                }

                // The priority decision is complete. Hand the selected entries to Telegram in
                // the strict MessageIndex order required by mergeListsStableWithUpdates.
                page.sort(by: { $0.index < $1.index })
                return page
            }
        }

        private var viewportMessageIds: Set<MessageId> {
            return self.observedMessageIds.union(self.previousVisibleMessageIds)
        }

        /// The oldest post intersecting the viewport. `observedMessageIds` includes partially
        /// visible rows while `previousVisibleMessageIds` is the stricter read-tracking set.
        /// Using both prevents a background page from being inserted between a fully visible
        /// post and the partial row directly below it.
        private var readerFrontier: MessageIndex? {
            var result: MessageIndex?
            for id in self.viewportMessageIds {
                guard let message = self.currentMessages[id] else {
                    continue
                }
                if result == nil || message.index < result! {
                    result = message.index
                }
            }
            // `values.map(\.index).min()` materialised an array of every index in the feed —
            // up to 3000 of them — to compute a single minimum. This walks the same values
            // without allocating.
            return result ?? self.currentMessages.values.min(by: { $0.index < $1.index })?.index
        }

        /// Remove only byte-for-byte identical, non-empty post texts copied across channels.
        ///
        /// No trimming, case folding or punctuation normalization is intentional: even one
        /// different character makes two posts distinct. Captionless media is also left alone.
        /// When several channels publish the same text, the Wall's existing engagement/freshness
        /// score picks the most relevant copy while the original feed order remains unchanged.
        private func removingExactCrossChannelTextDuplicates(
            _ messages: [Message],
            preserving preferredIds: Set<MessageId>
        ) -> [Message] {
            var groups: [Data: [Message]] = [:]
            for message in messages where !message.text.isEmpty {
                groups[Data(message.text.utf8), default: []].append(message)
            }

            let now = Int32(Date().timeIntervalSince1970)
            let onScreen = self.viewportMessageIds
            var duplicateIds = Set<MessageId>()
            for group in groups.values {
                guard group.count > 1, Set(group.map { $0.id.peerId }).count > 1 else {
                    continue
                }
                // A background page must never replace a post that is already part of the
                // reader's stable feed. Exact duplicates are still removed, but the existing
                // copy stays until an explicit Refresh is allowed to rerank from scratch.
                let preferred = group.filter { preferredIds.contains($0.id) }
                let candidates = preferred.isEmpty ? group : preferred
                var winner = candidates[0]
                var winnerScore = aorusWallPostScore(winner, now: now)
                for candidate in candidates.dropFirst() {
                    let candidateScore = aorusWallPostScore(candidate, now: now)
                    if candidateScore > winnerScore
                        || (candidateScore == winnerScore && candidate.timestamp > winner.timestamp) {
                        winner = candidate
                        winnerScore = candidateScore
                    }
                }
                for message in group where message.id != winner.id {
                    // Never take a row away from under the reader. Two posts with identical text
                    // can both already be on screen; dropping one of them here would delete a
                    // visible row mid-scroll. Off-screen copies are still collapsed.
                    guard !onScreen.contains(message.id) else {
                        continue
                    }
                    duplicateIds.insert(message.id)
                }
            }
            guard !duplicateIds.isEmpty else {
                return messages
            }
            return messages.filter { !duplicateIds.contains($0.id) }
        }

        private func applyMessages(_ messages: [Message], updateType: EngineViewUpdateType, preserveCurrent: Bool) {
            // Everything this page delivered counts as placed, so pagination never offers it
            // again even if it is trimmed later.
            let pageIds = messages.map(\.id)
            self.placedIds.formUnion(pageIds)
            AorusWallSettingsStore.noteDisplayedMessages(pageIds, accountId: self.accountId)

            // An initial page can also contain overlapping sources. Collapse by id before
            // building entries and their position index. The latest copy carries edits.
            var merged = preserveCurrent ? self.currentMessages : [:]
            for message in messages {
                merged[message.id] = message
            }
            var messages = Array(merged.values)
            messages.sort(by: { $0.index < $1.index })

            let removed = AorusWallSettingsStore.removedMessageIds(accountId: self.accountId)
            messages.removeAll(where: { removed.contains($0.id) })
            messages = self.removingExactCrossChannelTextDuplicates(
                messages,
                preserving: preserveCurrent ? Set(self.currentMessageIds) : []
            )

            if messages.count > Impl.maxFeedLength {
                if self.isVisible, let frontier = self.readerFrontier {
                    var removeIds = Set<MessageId>()
                    var excess = messages.count - Impl.maxFeedLength

                    // Nothing within this many posts of the viewport may be removed. Lowering
                    // the feed limit makes trimming a routine event during a long scroll rather
                    // than a rare one, and ListView keeps instantiated nodes for a window around
                    // the visible rows: deleting inside that window is what shifts content under
                    // the reader. Far above it, a deletion is only an index change.
                    var aorusDistanceAboveReader = 0
                    var aorusProtectedIds = Set<MessageId>()
                    for message in messages.reversed() {
                        guard message.index > frontier else {
                            continue
                        }
                        aorusDistanceAboveReader += 1
                        guard aorusDistanceAboveReader <= Impl.trimSafetyMargin else {
                            break
                        }
                        aorusProtectedIds.insert(message.id)
                    }

                    // First prune only posts that are fully read, above the viewport and no
                    // longer visible. Stable ids let Telegram preserve the current anchor.
                    for message in messages.reversed() where excess > 0 {
                        guard message.index > frontier,
                              !aorusProtectedIds.contains(message.id),
                              !self.viewportMessageIds.contains(message.id),
                              self.markedInCurrentView.contains(message.id) else {
                            continue
                        }
                        removeIds.insert(message.id)
                        excess -= 1
                    }

                    // A reader can fling faster than the seen timer. Keep a generous emergency
                    // margin, but never let one uninterrupted session grow without bound.
                    if messages.count - removeIds.count > Impl.hardMaxFeedLength {
                        var hardExcess = messages.count - removeIds.count - Impl.hardMaxFeedLength
                        for message in messages.reversed() where hardExcess > 0 {
                            guard message.index > frontier,
                                  !aorusProtectedIds.contains(message.id),
                                  !self.viewportMessageIds.contains(message.id),
                                  !removeIds.contains(message.id) else {
                                continue
                            }
                            removeIds.insert(message.id)
                            hardExcess -= 1
                        }
                    }
                    if !removeIds.isEmpty {
                        messages.removeAll(where: { removeIds.contains($0.id) })
                    }
                } else {
                    // Off-screen there is no viewport anchor to preserve.
                    messages.removeLast(messages.count - Impl.maxFeedLength)
                }
            }

            var positions: [MessageId: Int] = [:]
            positions.reserveCapacity(messages.count)
            merged.removeAll(keepingCapacity: true)
            let entries = messages.enumerated().map { index, message in
                positions[message.id] = index
                merged[message.id] = message
                return EngineRawMessageHistoryEntry(
                    message: message,
                    isRead: false,
                    location: nil,
                    monthLocation: nil,
                    attributes: EngineRawMutableMessageHistoryEntryAttributes(authorIsContact: false)
                )
            }
            let view = EngineRawMessageHistoryView(
                tag: nil,
                namespaces: .just(Set([Namespaces.Message.Cloud])),
                entries: entries,
                holeEarlier: false,
                holeLater: false,
                isLoading: false
            )
            self.currentMessageIds = messages.map(\.id)
            AorusWallChatContents.aorusSetActiveFeedIds(Set(self.currentMessageIds), accountId: self.accountId)
            self.currentMessages = merged
            self.currentEntries = entries
            self.currentEntryPositions = positions
            self.visibleDurations = self.visibleDurations.filter { self.currentMessages[$0.key] != nil }
            self.markedInCurrentView = self.markedInCurrentView.intersection(self.currentMessages.keys)
            self.mergedHistoryView = view
            self.preloadInitialVideoThumbnails(messages)
            self.historyViewStream.putNext((view, updateType))
            self.searchingPromise.set(false)
            self.publishCurrentBadge()
        }

        private func preloadInitialVideoThumbnails(_ messages: [Message]) {
            let mediaBox = self.context.account.postbox.mediaBox
            // Keep only the current window. An append must not start another fetch
            // for each unchanged preview or retain the entire session's disposables.
            typealias Target = (peer: PeerId, type: MediaResourceUserContentType, reference: MediaResourceReference)
            var targets: [MediaResourceId: Target] = [:]
            // History is stored oldest first, but the Wall opens at its newest end.
            let anchor = self.viewportMessageIds.compactMap { self.currentEntryPositions[$0] }.min()
            let end = anchor.map { $0 + 1 } ?? messages.count
            window: for message in messages.prefix(end).reversed().prefix(24) {
                for media in message.media {
                    guard targets.count < 12 else { break window }
                    guard let file = media as? TelegramMediaFile, file.isVideo else { continue }
                    let ref: MediaResourceReference
                    let type: MediaResourceUserContentType
                    if let cover = file.videoCover, let rep = cover.representations.last {
                        ref = ImageMediaReference.message(message: MessageReference(message), media: cover).resourceReference(rep.resource)
                        type = .image
                    } else if let rep = file.previewRepresentations.last {
                        ref = FileMediaReference.message(message: MessageReference(message), media: file).resourceReference(rep.resource)
                        type = .video
                    } else {
                        continue
                    }
                    let id = ref.resource.id
                    if targets[id] == nil { targets[id] = (message.id.peerId, type, ref) }
                }
            }
            for (id, preload) in self.thumbnailPreloads where targets[id] == nil {
                self.thumbnailPreloads.removeValue(forKey: id)
                preload.dispose()
            }
            for (id, target) in targets where self.thumbnailPreloads[id] == nil {
                let preload = MetaDisposable()
                self.thumbnailPreloads[id] = preload
                preload.set(fetchedMediaResource(
                    mediaBox: mediaBox,
                    userLocation: .peer(target.peer),
                    userContentType: target.type,
                    reference: target.reference
                ).start(error: { [weak self, weak preload] _ in
                    // Allow a retry on the next page, without removing a newer request.
                    self?.queue.async { [weak self, weak preload] in
                        guard let self, let preload, self.thumbnailPreloads[id] === preload else { return }
                        self.thumbnailPreloads.removeValue(forKey: id)
                    }
                }))
            }
        }

        /// Watch the posts the reader can actually see, so reactions, edits and view
        /// counters appear the moment they land in the database.
        ///
        /// Scoped to the visible set on purpose. A `.messages` view is recomputed on every
        /// database transaction, so subscribing to the whole feed meant recomputing a view
        /// over hundreds of messages continuously — a large part of the stutter in the Wall.
        private func observeVisibleMessages(_ ids: Set<MessageId>) {
            guard ids != self.observedMessageIds else {
                return
            }
            self.observedMessageIds = ids
            self.messageUpdatesDisposable?.dispose()
            self.messageUpdatesDisposable = nil
            guard !ids.isEmpty else {
                return
            }
            let key: PostboxViewKey = .messages(ids)
            self.messageUpdatesDisposable = (self.context.account.postbox.combinedView(keys: [key])
            |> deliverOn(self.queue)).start(next: { [weak self] views in
                guard let self, let view = views.views[key] as? MessagesView else {
                    return
                }
                self.applyMessageUpdates(view.messages)
            })
        }

        /// Republish the feed with refreshed message contents, keeping its composition intact
        /// (posts must not appear or disappear here — only their contents change).
        private func applyMessageUpdates(_ updated: [MessageId: Message]) {
            var didChange = false
            var didChangeUrgently = false
            for (id, message) in updated {
                guard let existing = self.currentMessages[id] else {
                    continue
                }
                let existingReactions = existing.effectiveReactions(
                    isTags: existing.areReactionsTags(accountPeerId: self.context.account.peerId)
                )
                let updatedReactions = message.effectiveReactions(
                    isTags: message.areReactionsTags(accountPeerId: self.context.account.peerId)
                )
                let existingPoll = existing.media.first(where: { $0 is TelegramMediaPoll })
                let updatedPoll = message.media.first(where: { $0 is TelegramMediaPoll })
                let pollDidChange: Bool
                if let existingPoll, let updatedPoll {
                    pollDidChange = !existingPoll.isEqual(to: updatedPoll)
                } else {
                    pollDidChange = (existingPoll == nil) != (updatedPoll == nil)
                }
                // Telegram writes PendingReactionsMessageAttribute before the request reaches
                // the server. Compare that effective state explicitly: stableVersion alone
                // can miss the optimistic update, leaving the tap invisible until Refresh.
                // Poll votes update TelegramMediaPoll in Postbox without necessarily bumping
                // the message stableVersion, so compare the native media object as well.
                // A reaction or a poll vote is the reader's own action and must land at once.
                // A bare stableVersion bump is almost always a view counter ticking on a channel
                // post; those arrive constantly and each one republished the whole feed, which
                // ChatHistoryListNode then diffed on the main thread. They are batched instead.
                let aorusIsUrgent = existingReactions != updatedReactions || pollDidChange
                if existing.stableVersion != message.stableVersion || aorusIsUrgent {
                    // The feed lends a captionless photo or video the text of its post: the
                    // caption of its album, or the text sent beside it. Postbox's copy has none
                    // of that, so taking it as it comes left the media bare the moment its view
                    // counter ticked -- on the first screen, where posts are watched first.
                    let message = aorusWallMessageWithText(from: existing, on: message)
                    self.currentMessages[id] = message
                    if let position = self.currentEntryPositions[id], position < self.currentEntries.count {
                        self.currentEntries[position] = EngineRawMessageHistoryEntry(
                            message: message,
                            isRead: false,
                            location: nil,
                            monthLocation: nil,
                            attributes: EngineRawMutableMessageHistoryEntryAttributes(authorIsContact: false)
                        )
                    }
                    didChange = true
                    if aorusIsUrgent {
                        didChangeUrgently = true
                    }
                }
            }
            guard didChange else {
                return
            }
            if didChangeUrgently {
                self.hasDeferredContentPublish = false
                self.publishCurrentEntries()
                return
            }
            // Entries are already patched, so a batched publish shows every counter that ticked
            // in the meantime — nothing is dropped, only the redraws are merged.
            guard !self.hasDeferredContentPublish else {
                return
            }
            self.hasDeferredContentPublish = true
            self.queue.after(Impl.deferredContentPublishDelay) { [weak self] in
                guard let self, self.hasDeferredContentPublish else {
                    return
                }
                self.hasDeferredContentPublish = false
                self.publishCurrentEntries()
            }
        }

        private func publishCurrentEntries() {
            let view = EngineRawMessageHistoryView(
                tag: nil,
                namespaces: .just(Set([Namespaces.Message.Cloud])),
                entries: self.currentEntries,
                holeEarlier: false,
                holeLater: false,
                isLoading: false
            )
            self.mergedHistoryView = view
            self.historyViewStream.putNext((view, .Generic))
        }

        /// Rebuild the feed from nothing. This is the only operation that may reorder what
        /// is on screen, so it is reserved for opening the Wall and for the Refresh button —
        /// the one place the reader asks for a fresh start. Everything else extends the feed
        /// downwards instead, which cannot disturb the viewport.
        func reload(updateType: EngineViewUpdateType, expandIfEmpty: Bool = false, holdBack: Set<MessageId> = Set(), shuffled: Bool = false, rebuilt: (() -> Void)? = nil) {
            self.updateRecommendationsIfNeeded()
            self.loadDisposable?.dispose()
            self.loadMoreDisposable?.dispose()
            self.loadMoreDisposable = nil
            self.isPrefetching = false
            self.consecutiveTopUpRetries = 0
            self.lastLoadMoreMarkedCount = 0
            // Posts held back count as already placed in this feed, so no page offers them.
            self.placedIds = holdBack
            // A drawn page also starts its scan of the channels at a random place, so the
            // channels that make up the first page differ from one Refresh to the next.
            self.subscribedScanCursor = shuffled ? Int.random(in: 0 ..< 4096) : 0
            self.recommendedScanCursor = shuffled ? Int.random(in: 0 ..< 4096) : 0
            self.windowSpan = Impl.initialWindowSpan
            self.searchingPromise.set(true)
            self.loadDisposable = (self.collectPage(frontier: nil, span: self.windowSpan, shuffled: shuffled)
            |> deliverOn(self.queue)).start(next: { [weak self] messages in
                guard let self else {
                    return
                }
                let messages = self.beginRebuiltFeed(messages)
                if messages.isEmpty && !holdBack.isEmpty {
                    // Nothing else to show: what was held back is the feed after all, drawn
                    // again, rather than an empty Wall.
                    self.loadDisposable = nil
                    self.reload(updateType: updateType, expandIfEmpty: expandIfEmpty, shuffled: shuffled, rebuilt: rebuilt)
                    return
                }
                self.applyMessages(messages, updateType: updateType, preserveCurrent: false)
                if self.recommendationsEnabled
                    && Set(messages.map(\.id.peerId)).count < Impl.minimumHealthySourceCount {
                    self.expandRecommendationSources()
                }
                if expandIfEmpty && messages.isEmpty {
                    // Nothing left anywhere: bring in more channels rather than leaving the
                    // reader on an empty screen.
                    self.expandRecommendationSources()
                }
                self.loadDisposable?.dispose()
                self.loadDisposable = nil
                rebuilt?()
            })
        }

        /// The feed is about to be rebuilt from `messages`. The reader keeps reading the old one
        /// while the page is collected, and a post they finish meanwhile is left out of the new
        /// one. Tracking then starts over for the new feed.
        private func beginRebuiltFeed(_ messages: [Message]) -> [Message] {
            let messages = messages.filter { !self.markedInCurrentView.contains($0.id) }
            self.displayedInFeed.removeAll()
            self.previousVisibleMessageIds.removeAll()
            self.lastVisibilityTimestamp = nil
            return messages
        }

        func loadMore() {
            // Reaching the end of the feed is itself a reason to fetch — gating this on
            // "has the user marked something new as seen" made the Wall run empty for anyone
            // scrolling faster than the view-tracking timer.
            self.topUp(force: true)
        }

        /// Both gates only compare against thresholds. Stop once neither can pass.
        private func remainingBelow(_ frontier: MessageIndex?) -> Int {
            guard let frontier else {
                return 0
            }
            let threshold = max(Impl.prefetchThreshold, Impl.expansionThreshold)
            var count = 0
            for (id, message) in self.currentMessages {
                if message.index < frontier && !self.markedInCurrentView.contains(id) {
                    count += 1
                    if count > threshold { break }
                }
            }
            return count
        }

        /// Extend the feed downwards, below everything the reader can see.
        ///
        /// `force` bypasses the buffer check and is used when the reader has actually reached
        /// the bottom.
        private func topUp(force: Bool) {
            guard self.loadDisposable == nil, self.loadMoreDisposable == nil, !self.isPrefetching else {
                return
            }
            // One frontier, one backlog count. Both of these walk the whole feed, and the two
            // gates below used to derive them independently — three full passes per top-up,
            // every eight seconds.
            let frontier = self.readerFrontier
            let remaining = self.remainingBelow(frontier)
            if !force {
                guard remaining <= Impl.prefetchThreshold else {
                    return
                }
            }
            // Widen the SOURCES while the reader still has road ahead of them. Waiting for an
            // empty page — which is what this used to do — is far too late: by then the reader
            // is deep in time, and a channel discovered at that point only has recent posts,
            // all of them NEWER than where they are, so not one of them can be shown. Adding
            // sources early is what actually keeps the feed going.
            if remaining <= Impl.expansionThreshold {
                self.expandRecommendationSources()
            }
            guard let requestedFrontier = frontier else {
                return
            }
            self.isPrefetching = true
            let span = self.windowSpan
            self.loadMoreDisposable = (self.collectPage(frontier: requestedFrontier, span: span)
            |> deliverOn(self.queue)).start(next: { [weak self] messages in
                guard let self else {
                    return
                }
                self.isPrefetching = false
                self.loadMoreDisposable?.dispose()
                self.loadMoreDisposable = nil
                var appendableMessages = messages
                if let appendFrontier = self.readerFrontier {
                    // The reader may have scrolled while Postbox assembled this page. Recheck
                    // against the CURRENT viewport before publishing, otherwise a valid result
                    // for the old position can materialize directly under their finger.
                    appendableMessages.removeAll(where: { !($0.index < appendFrontier) })
                }
                if appendableMessages.count != messages.count {
                    let appendableIds = Set(appendableMessages.map(\.id))
                    self.placedIds.formUnion(
                        messages.lazy.map(\.id).filter { !appendableIds.contains($0) }
                    )
                }
                if !appendableMessages.isEmpty {
                    // MUST NOT be .FillHole. ChatHistoryListNode discards such an update
                    // outright — `if case .Generic(.FillHole) = type { applyHole(); return }` —
                    // so the page would be collected and never rendered.
                    self.consecutiveTopUpRetries = 0
                    self.applyMessages(appendableMessages, updateType: .Generic, preserveCurrent: true)
                    if self.recommendationsEnabled
                        && Set(appendableMessages.map(\.id.peerId)).count < Impl.minimumHealthySourceCount {
                        self.expandRecommendationSources()
                    }
                    return
                }
                if !messages.isEmpty {
                    // The whole page fell behind the reader while it was loading. Those ids are
                    // intentionally retired for this session above; ask again from the current
                    // frontier instead of inserting them above or inside the viewport.
                    self.scheduleTopUpRetry()
                    return
                }
                // Nothing in this window. Reach further back before giving up: a wider window
                // keeps the feed going, and because the ranking runs inside each window the
                // posts it surfaces are still the best of wherever the reader has got to.
                if span == 0 {
                    // Already unlimited — the sources themselves are exhausted.
                    self.expandRecommendationSources()
                    return
                }
                let widened = span &* 4
                self.windowSpan = widened >= Impl.maxWindowSpan ? 0 : widened
                self.scheduleTopUpRetry()
            })
        }

        /// Ask for another page from the queue instead of from inside the callback that just
        /// finished. Same request, same conditions, same lack of any limit on how many times
        /// it may happen — only spaced out, and spaced out further the longer a run of empty
        /// results goes on. Success resets the spacing, so the ordinary case is untouched.
        private func scheduleTopUpRetry() {
            self.consecutiveTopUpRetries += 1
            let delay = min(
                Impl.topUpMaxRetryDelay,
                Impl.topUpRetryDelay * Double(self.consecutiveTopUpRetries)
            )
            self.queue.after(delay) { [weak self] in
                guard let self else {
                    return
                }
                self.topUp(force: true)
            }
        }

        private func startPrefetchTimer() {
            guard self.prefetchTimer == nil else {
                return
            }
            let timer = SwiftSignalKit.Timer(timeout: 8.0, repeat: true, completion: { [weak self] in
                guard let self, self.isVisible else {
                    return
                }
                self.updateRecommendationsIfNeeded()
                self.topUp(force: false)
            }, queue: self.queue)
            self.prefetchTimer = timer
            timer.start()
        }

        private func stopPrefetchTimer() {
            self.prefetchTimer?.invalidate()
            self.prefetchTimer = nil
        }

        private func requiredViewingDuration(for message: Message) -> Double {
            let text = message.text.trimmingCharacters(in: .whitespacesAndNewlines)
            let tokenCount = text.split(whereSeparator: { $0.isWhitespace }).count
            let characterWordEstimate = Int(ceil(Double(text.count) / 6.0))
            let effectiveWords = max(tokenCount, characterWordEstimate)
            // ~220 words/min reading speed, plus a fixed cost for orienting on the post.
            // The floors matter more than the slope: they are what stops a post that merely
            // swept past during a fast scroll from counting as read.
            var duration = 1.0 + Double(effectiveWords) / 3.7
            if !message.media.isEmpty {
                duration = max(duration + 0.9, 2.8)
            } else {
                duration = max(duration, 1.8)
            }
            return min(duration, 30.0)
        }

        func setVisible(_ value: Bool) {
            self.isVisible = value
            self.lastVisibilityTimestamp = nil
            self.previousVisibleMessageIds.removeAll()
            if value {
                self.startPrefetchTimer()
                // Top up right away too, so opening the Wall on a nearly-empty feed does not
                // wait a full timer period.
                self.topUp(force: false)
            } else {
                self.stopPrefetchTimer()
                self.observeVisibleMessages([])
            }
            // Leaving the tab used to rebuild the feed to drop finished posts. That put the
            // reader back at the top every time they came back, and it is not what was asked
            // for: finished posts go only when Refresh is pressed.
            self.publishCurrentBadge()
        }

        func updateVisibleMessageIds(_ readableIds: Set<MessageId>, liveIds: Set<MessageId>, timestamp: Double) {
            guard self.isVisible else {
                self.lastVisibilityTimestamp = nil
                self.previousVisibleMessageIds.removeAll()
                return
            }
            // Every on-screen post is live, including a partially visible one whose reaction
            // row can already be tapped. Read tracking remains stricter and uses readableIds.
            self.observeVisibleMessages(liveIds)
            for id in readableIds where self.currentMessages[id] != nil && !self.markedInCurrentView.contains(id) {
                self.displayedInFeed.insert(id)
                self.shownThisSession.insert(id)
            }
            guard let previousTimestamp = self.lastVisibilityTimestamp else {
                self.lastVisibilityTimestamp = timestamp
                self.previousVisibleMessageIds = readableIds
                return
            }
            self.lastVisibilityTimestamp = timestamp
            let elapsed = min(max(timestamp - previousTimestamp, 0.0), 0.4)
            let continuouslyVisibleIds = readableIds.intersection(self.previousVisibleMessageIds)
            self.previousVisibleMessageIds = readableIds
            guard elapsed > 0.0 else {
                return
            }

            var completedIds: [MessageId] = []
            for id in continuouslyVisibleIds {
                guard !self.markedInCurrentView.contains(id), let message = self.currentMessages[id] else {
                    continue
                }
                let duration = (self.visibleDurations[id] ?? 0.0) + elapsed
                self.visibleDurations[id] = duration
                if duration >= self.requiredViewingDuration(for: message) {
                    completedIds.append(id)
                }
            }
            self.recordSeen(completedIds)
        }

        /// Every post of the feed that carries media, in feed order from the oldest up.
        func galleryMessages() -> [Message] {
            return self.currentMessageIds.compactMap { id -> Message? in
                guard let message = self.currentMessages[id], !message.media.isEmpty else {
                    return nil
                }
                return message
            }
        }

        /// A post is seen once it has been read: on screen for as long as reading it takes.
        private func recordSeen(_ ids: [MessageId]) {
            guard !ids.isEmpty else {
                return
            }
            for id in ids where self.currentMessages[id] != nil {
                self.markedInCurrentView.insert(id)
            }
            // A read post is seen, which keeps it out of every feed; there is nothing left to
            // hold back.
            self.shownThisSession.subtract(ids)
            AorusWallSettingsStore.markSeen(ids, accountId: self.accountId)
            self.publishCurrentBadge()
        }

        /// What Refresh keeps out of the feed it builds: everything on screen since the app
        /// started, and the whole feed being replaced, shown or not. None of it is seen -- it
        /// can come back later -- it is only not what the new feed is made of.
        func refreshHoldBack() -> Set<MessageId> {
            return self.shownThisSession.union(self.currentMessageIds).subtracting(self.markedInCurrentView)
        }

        /// Refresh is the single point where finished posts are cleared out. The new feed is a
        /// fresh draw from what the reader has not read -- new posts and those not read yet --
        /// leaving out what was on screen and what the old feed held.
        func refresh(rebuilt: @escaping () -> Void) {
            self.reload(updateType: .Generic, expandIfEmpty: true, holdBack: self.refreshHoldBack(), shuffled: true, rebuilt: rebuilt)
        }

        func markAllRead(rebuilt: @escaping () -> Void) {
            // Record only this feed. This must not send read receipts to Telegram or affect
            // the account's normal chat unread counters.
            self.recordSeen(self.currentMessageIds)
            self.refresh(rebuilt: rebuilt)
        }

        /// Apply settings without rebuilding the current snapshot. Exclusions animate out
        /// immediately; newly enabled sources are collected below the live viewport. The
        /// explicit Refresh button remains the sole operation allowed to rerank the top.
        func settingsDidChange() {
            self.applyExclusions()
            self.updateRecommendationsIfNeeded(forceRefresh: true)
            if self.currentMessageIds.isEmpty {
                self.reload(updateType: .Generic, expandIfEmpty: true)
            } else {
                self.topUp(force: true)
            }
            self.recountBadge()
        }

        func applicationDidBecomeActive() {
            self.lastVisibilityTimestamp = nil
            if self.isVisible {
                // Extend, never rebuild: coming back to the app must not reorder what the
                // reader was looking at. Refresh is the only thing that starts over.
                self.topUp(force: true)
            } else {
                self.recountBadge()
            }
        }

        /// The tab badge describes the exact Wall snapshot the user will open. Keeping one
        /// source of truth avoids the previous jump between a Postbox unread estimate and the
        /// actual feed (which also contains recommendations and Wall-specific seen state).
        func recountBadge() {
            self.publishCurrentBadge()
        }

        private func publishBadge(_ count: Int) {
            Queue.mainQueue().async { [weak self] in
                self?.badgeUpdated(count)
            }
        }

        private func publishCurrentBadge() {
            self.publishBadge(min(999, max(0, self.currentMessageIds.count - self.markedInCurrentView.count)))
        }
    }

    public var kind: ChatCustomContentsKind = .hashTagSearch(publicPosts: true)

    public var historyView: Signal<(EngineRawMessageHistoryView, EngineViewUpdateType), NoError> {
        return self.impl.signalWith { impl, subscriber in
            if let mergedHistoryView = impl.mergedHistoryView {
                subscriber.putNext((mergedHistoryView, .Initial))
            }
            return impl.historyViewStream.signal().start(next: subscriber.putNext)
        }
    }

    public var searching: Signal<Bool, NoError> {
        return self.impl.signalWith { impl, subscriber in
            return impl.searchingPromise.get().start(next: subscriber.putNext)
        }
    }

    public var messageLimit: Int? {
        return nil
    }

    public var hashtagSearchResultsUpdate: ((SearchMessagesResult, SearchMessagesState)) -> Void = { _ in }
    public var openSettings: (() -> Void)?
    /// The Wall's own tab keeps Refresh in the left corner. Opened above another screen,
    /// that corner is Back or Close, and Refresh sits beside the settings gear.
    public var refreshInLeftCorner = true
    public var badgeUpdated: ((Int) -> Void)? {
        didSet {
            if let badgeUpdated {
                badgeUpdated(self.latestBadge)
            }
        }
    }

    private let impl: QueueLocalObject<Impl>
    private var latestBadge: Int = 0
    private var visibilityTimer: Foundation.Timer?
    private var visibleMessagesProvider: (() -> (live: Set<MessageId>, readable: Set<MessageId>))?
    private var navigationSearchingDisposable: Disposable?
    private weak var navigationController: ViewController?
    private var observers: [NSObjectProtocol] = []

    public init(context: AccountContext) {
        let queue = Queue()
        self.impl = QueueLocalObject(queue: queue, generate: {
            return Impl(queue: queue, context: context)
        })
        super.init()

        self.impl.with { [weak self] impl in
            impl.badgeUpdated = { [weak self] count in
                guard let self else {
                    return
                }
                self.latestBadge = count
                self.badgeUpdated?(count)
            }
            impl.recountBadge()
        }

        self.observers.append(NotificationCenter.default.addObserver(
            forName: AorusWallSettingsStore.postsDidChange,
            object: nil,
            queue: .main
        ) { [weak self] notification in
            guard let changedAccountId = notification.object as? NSNumber,
                  changedAccountId.int64Value == context.account.id.int64 else {
                return
            }
            self?.impl.with { impl in
                impl.applyExclusions()
                impl.recountBadge()
            }
        })
        self.observers.append(NotificationCenter.default.addObserver(
            forName: AorusWallSettingsStore.didChange,
            object: nil,
            queue: .main
        ) { [weak self] notification in
            if let changedAccountId = notification.object as? NSNumber,
               changedAccountId.int64Value != context.account.id.int64 {
                return
            }
            self?.settingsDidChange()
        })
        self.observers.append(NotificationCenter.default.addObserver(
            forName: aorusWallExcludePeerRequested,
            object: nil,
            queue: .main
        ) { [weak self] notification in
            guard let self else {
                return
            }
            guard let accountId = (notification.userInfo?["accountId"] as? NSNumber)?.int64Value,
                  accountId == context.account.id.int64,
                  let peerId = (notification.userInfo?["peerId"] as? NSNumber)?.int64Value else {
                return
            }
            AorusWallSettingsStore.addExcludedPeer(peerId, accountId: accountId)

            let presentationData = context.sharedContext.currentPresentationData.with { $0 }
            // The screen's own language, not the global one: it keeps presentationData in
            // use and follows whatever this controller is rendering with.
            let aorusLang = AorusLang.resolve(presentationData.strings.baseLanguageCode)
            let peerTitle = (notification.userInfo?["peerTitle"] as? String)?
                .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            let text: String
            if peerTitle.isEmpty {
                text = aorusL("Канал добавлен в исключения", "Channel added to exclusions", aorusLang)
            } else {
                text = aorusL("Канал «%@» добавлен в исключения", "Channel “%@” added to exclusions", aorusLang)
                    .replacingOccurrences(of: "%@", with: peerTitle)
            }
            self.navigationController?.present(
                UndoOverlayController(
                    presentationData: presentationData,
                    content: .succeed(text: text, timeout: nil, customUndoText: nil),
                    // Presented in .window(.root), whose insets are the safe area only — the tab
                    // bar is a child of the tab controller, not a window inset. elevatedLayout
                    // adds exactly the 49pt tab-bar height, so the toast lands just above it.
                    // With false it sat underneath the tab bar; with .current as the container
                    // it would double-count, because that layout already includes the tab bar.
                    elevatedLayout: true,
                    position: .bottom,
                    animateInAsReplacement: true,
                    action: { _ in false }
                ),
                in: .window(.root)
            )
        })
        self.observers.append(NotificationCenter.default.addObserver(
            forName: UIApplication.didBecomeActiveNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            self?.applicationDidBecomeActive()
        })

    }

    deinit {
        // A Wall that is torn down without a setVisible(false) must only remove itself. Clearing
        // a process-wide Bool here used to make cleanup run underneath another visible account.
        AorusWallChatContents.aorusUpdateVisibility(self, isVisible: false)
        self.visibilityTimer?.invalidate()
        self.navigationSearchingDisposable?.dispose()
        for observer in self.observers {
            NotificationCenter.default.removeObserver(observer)
        }
    }

    public func enqueueMessages(messages: [EnqueueMessage]) {
    }

    public func deleteMessages(ids: [EngineMessage.Id]) {
        self.impl.with { impl in
            AorusWallSettingsStore.removePosts(ids, accountId: impl.accountId)
            impl.applyExclusions()
            impl.recountBadge()
        }
    }

    public func editMessage(id: EngineMessage.Id, text: String, media: RequestEditMessageMedia, entities: TextEntitiesMessageAttribute?, webpagePreviewAttribute: WebpagePreviewMessageAttribute?, disableUrlPreview: Bool) {
    }

    public func quickReplyUpdateShortcut(value: String) {
    }

    public func businessLinkUpdate(message: String, entities: [MessageTextEntity], title: String?) {
    }

    public func loadMore() {
        self.impl.with { impl in
            impl.loadMore()
        }
    }

    public func hashtagSearchUpdate(query: String) {
    }

    /// Whether a Wall is on screen right now. Set here, on the main thread, so the cache
    /// sweep can read it without a hop onto the feed's private queue — it must not clear the
    /// media of posts the reader is looking at.
    private static let aorusVisibilityLock = NSLock()
    private static var aorusVisibleInstances = Set<ObjectIdentifier>()
    private static var aorusActiveFeedIdsByAccount: [Int64: Set<MessageId>] = [:]

    fileprivate static func aorusSetActiveFeedIds(_ ids: Set<MessageId>, accountId: Int64) {
        self.aorusVisibilityLock.lock()
        self.aorusActiveFeedIdsByAccount[accountId] = ids
        self.aorusVisibilityLock.unlock()
    }

    fileprivate static func aorusActiveFeedIds(accountId: Int64) -> Set<MessageId> {
        self.aorusVisibilityLock.lock()
        defer { self.aorusVisibilityLock.unlock() }
        return self.aorusActiveFeedIdsByAccount[accountId] ?? []
    }

    fileprivate static var aorusIsAnyWallVisible: Bool {
        self.aorusVisibilityLock.lock()
        defer { self.aorusVisibilityLock.unlock() }
        return !self.aorusVisibleInstances.isEmpty
    }

    private static func aorusUpdateVisibility(_ contents: AorusWallChatContents, isVisible: Bool) {
        let identifier = ObjectIdentifier(contents)
        self.aorusVisibilityLock.lock()
        if isVisible {
            self.aorusVisibleInstances.insert(identifier)
        } else {
            self.aorusVisibleInstances.remove(identifier)
        }
        self.aorusVisibilityLock.unlock()
    }

    public func setVisible(
        _ value: Bool,
        visibleMessages: (() -> (live: Set<MessageId>, readable: Set<MessageId>))? = nil
    ) {
        AorusWallChatContents.aorusUpdateVisibility(self, isVisible: value)
        self.visibilityTimer?.invalidate()
        self.visibilityTimer = nil
        self.visibleMessagesProvider = value ? visibleMessages : nil
        if value, visibleMessages != nil {
            let timer = Foundation.Timer(timeInterval: 0.25, repeats: true) { [weak self] _ in
                guard UIApplication.shared.applicationState == .active,
                      let self, let visibleMessagesProvider = self.visibleMessagesProvider else {
                    return
                }
                let ids = visibleMessagesProvider()
                let timestamp = ProcessInfo.processInfo.systemUptime
                self.impl.with { impl in
                    impl.updateVisibleMessageIds(ids.readable, liveIds: ids.live, timestamp: timestamp)
                }
            }
            self.visibilityTimer = timer
            RunLoop.main.add(timer, forMode: .common)
            timer.fire()
        }
        self.impl.with { impl in
            impl.setVisible(value)
        }
    }

    fileprivate func makeRefreshItem() -> UIBarButtonItem {
        return UIBarButtonItem(
            title: AorusL10n.current.wallRefresh,
            style: .plain,
            target: self,
            action: #selector(AorusWallChatContents.refreshWall)
        )
    }

    fileprivate func makeSettingsItem() -> UIBarButtonItem {
        return UIBarButtonItem(
            image: UIImage(systemName: "gearshape")?.withRenderingMode(.alwaysTemplate),
            style: .plain,
            target: self,
            action: #selector(AorusWallChatContents.openWallSettings)
        )
    }

    @objc public func refreshWall() {
        self.rebuildWall(markAllRead: false)
    }

    private func rebuildWall(markAllRead: Bool) {
        guard AorusLicenseAccess.isAllowed else { return }
        self.scrollFeedToTop()
        self.impl.with { [weak self] impl in
            guard AorusLicenseAccess.isAllowed else { return }
            let rebuilt = { [weak self] in
                Queue.mainQueue().async {
                    self?.scrollFeedToTop()
                }
            }
            if markAllRead {
                impl.markAllRead(rebuilt: rebuilt)
            } else {
                impl.refresh(rebuilt: rebuilt)
            }
        }
    }

    func presentTabMenu(context: AccountContext, sourceView: ContextExtractedContentContainingView, gesture: ContextGesture) {
        guard AorusLicenseAccess.isAllowed else {
            gesture.cancel()
            return
        }
        let presentationData = context.sharedContext.currentPresentationData.with { $0 }
        let language = AorusLang.resolve(presentationData.strings.baseLanguageCode)
        func action(_ title: String, icon: String, markAllRead: Bool) -> ContextMenuItem {
            return .action(ContextMenuActionItem(text: title, icon: { theme in
                generateTintedImage(image: UIImage(bundleImageName: "Chat/Context Menu/" + icon), color: theme.contextMenu.primaryColor)
            }, action: { [weak self] _, dismiss in
                dismiss(.dismissWithoutContent)
                self?.rebuildWall(markAllRead: markAllRead)
            }))
        }
        let items = [
            action(aorusL("Обновить стену", "Refresh Wall", language), icon: "Reload", markAllRead: false),
            action(aorusL("Прочитать всё", "Mark All as Read", language), icon: "ReadAll", markAllRead: true)
        ]
        let source = AorusWallTabMenuSource(sourceView: sourceView)
        let controller = makeContextController(context: context, presentationData: presentationData, source: .reference(source), items: .single(ContextController.Items(content: .list(items))), recognizer: nil, gesture: gesture)
        context.sharedContext.mainWindow?.presentInGlobalOverlay(controller)
    }

    /// What the gallery pages through when media is opened in the Wall: the media of the whole
    /// feed, in the order it stands. Telegram opens media from custom contents as a lone
    /// message, which left the gallery unable to swipe even to the next photo of an album.
    /// The gallery lays this list out newest first, so a swipe to the next item goes to the
    /// post below, as scrolling the Wall does.
    public func gallerySource(opening message: Message) -> GalleryControllerItemSource {
        let messages: Signal<([Message], Int32, Bool), NoError> = self.impl.signalWith { impl, subscriber in
            var feed = impl.galleryMessages()
            if !feed.contains(where: { $0.id == message.id }) {
                // Opened from a post the feed has let go of meanwhile: it is still the one shown.
                feed.append(message)
                feed.sort(by: { $0.index < $1.index })
            }
            subscriber.putNext((feed, Int32(feed.count), false))
            subscriber.putCompletion()
            return EmptyDisposable
        }
        return .custom(messages: messages, messageId: message.id, loadMore: nil)
    }

    /// The Wall's list runs top to bottom, so the newest post at its top is the end of its
    /// history; Telegram leaves the list where it is when it is already there.
    fileprivate func scrollFeedToTop() {
        guard let controller = self.navigationController as? ChatControllerImpl, controller.isNodeLoaded else {
            return
        }
        controller.chatDisplayNode.historyNode.scrollToEndOfHistory()
    }

    @objc public func openWallSettings() {
        self.openSettings?()
    }

    public func bindNavigation(controller: ViewController, context: AccountContext) {
        self.navigationController = controller
        self.navigationSearchingDisposable?.dispose()
        self.navigationSearchingDisposable = (combineLatest(
            self.searching,
            context.sharedContext.presentationData
        )
        |> deliverOnMainQueue).start(next: { [weak self, weak controller] value in
            guard let self, let controller else { return }
            let (searching, presentationData) = value

            // Both buttons must stay put. Previously the settings gear was *replaced* by a
            // spinner while loading — and since the Wall starts out loading, entering it
            // showed no gear at all until a refresh finished. Keep the gear permanently and
            // convey loading through the refresh button instead.
            let refreshItem: UIBarButtonItem?
            if self.refreshInLeftCorner {
                if controller.navigationItem.leftBarButtonItem == nil {
                    controller.navigationItem.leftBarButtonItem = self.makeRefreshItem()
                }
                let leftItem = controller.navigationItem.leftBarButtonItem
                refreshItem = leftItem?.action == #selector(AorusWallChatContents.refreshWall) ? leftItem : nil
                if controller.navigationItem.rightBarButtonItem == nil {
                    controller.navigationItem.rightBarButtonItem = self.makeSettingsItem()
                }
            } else {
                let current = controller.navigationItem.rightBarButtonItems ?? []
                var items = current
                if !items.contains(where: { $0.action == #selector(AorusWallChatContents.openWallSettings) }) {
                    items.insert(self.makeSettingsItem(), at: 0)
                }
                if !items.contains(where: { $0.action == #selector(AorusWallChatContents.refreshWall) }) {
                    items.append(self.makeRefreshItem())
                }
                if items.count != current.count {
                    controller.navigationItem.rightBarButtonItems = items
                }
                refreshItem = items.first(where: { $0.action == #selector(AorusWallChatContents.refreshWall) })
            }
            let aorusL10n = AorusL10n(presentationData.strings.baseLanguageCode)
            if let refreshItem {
                if refreshItem.isEnabled != !searching {
                    refreshItem.isEnabled = !searching
                }
                if refreshItem.title != aorusL10n.wallRefresh {
                    refreshItem.title = aorusL10n.wallRefresh
                }
            }
            if controller.tabBarItem.title != aorusL10n.wallTitle {
                controller.tabBarItem.title = aorusL10n.wallTitle
            }

            // The tab bar draws plain images untinted, so recolour the house on theme changes.
            // A plugin's icons reach it the way they reach Telegram's tabs: replaced or styled.
            let tabBarTheme = presentationData.theme.rootController.tabBar
            let image = AorusPluginIconValues.own(aorusFilledHouseTabImage(color: tabBarTheme.iconColor), named: "AorusGram/Tabs/Wall")
            let selectedImage = AorusPluginIconValues.own(aorusFilledHouseTabImage(color: tabBarTheme.selectedIconColor), named: "AorusGram/Tabs/Wall")
            if controller.tabBarItem.image !== image {
                controller.tabBarItem.image = image
            }
            if controller.tabBarItem.selectedImage !== selectedImage {
                controller.tabBarItem.selectedImage = selectedImage
            }
            let wallAnimationName: String? = (presentationData.reduceMotion || AorusPluginIconValues.affects("AorusGram/Tabs/Wall")) ? nil : "TabWall"
            if controller.tabBarItem.animationName != wallAnimationName {
                controller.tabBarItem.animationName = wallAnimationName
            }
        })
    }

    private func settingsDidChange() {
        self.impl.with { impl in
            impl.settingsDidChange()
        }
    }

    private func recountBadge() {
        self.impl.with { impl in
            impl.recountBadge()
        }
    }

    private func applicationDidBecomeActive() {
        self.impl.with { impl in
            impl.applicationDidBecomeActive()
        }
    }
}

/// Reclaim the media the Wall pulled in.
///
/// Wired into the existing Settings → Performance → "Auto-Clean Cache" sweep rather than given
/// a switch of its own: it is the same promise, and one control that means "reclaim space" is
/// easier to trust than two that overlap.
///
/// Clears by MESSAGE, not by channel. An endless feed shows posts from channels the reader is
/// subscribed to as well as recommended ones, and clearing a channel wholesale would wipe the
/// cache of one they actually read. Clearing the exact posts the Wall displayed frees what the
/// feed pulled in — from both kinds of channel — and leaves the rest of every channel alone.
///
/// One consequence, from reading _internal_clearStorage rather than assuming: it resolves the
/// resources of the messages it is given and removes them outright. A post the Wall showed from
/// a channel you follow will therefore re-download if you later scroll to it in that channel.
/// It is the same post, so that is unavoidable — and the cost is a re-download, not lost data.
private func aorusInstallWallCacheCleanup(context: AccountContext) {
    let accountId = context.account.id.int64
    AorusCacheManager.shared.registerWallMediaCleanup(accountId: context.account.id.int64) { [weak context] in
        guard let context else {
            return
        }
        // Not while a Wall is on screen. Every recorded post is fair game, including the ones
        // in the current feed, so sweeping now would delete the media of posts the reader is
        // looking at and blank them out under them. The next tick catches up.
        guard !AorusWallChatContents.aorusIsAnyWallVisible else {
            return
        }
        let activeIds = AorusWallChatContents.aorusActiveFeedIds(accountId: accountId)
        DispatchQueue.global(qos: .utility).async { [weak context] in
            guard let context else {
                return
            }
            let recorded = AorusWallSettingsStore.displayedMessageIds(accountId: accountId, excluding: activeIds, limit: 500)
            guard !recorded.isEmpty else { return }
            let _ = (context.account.postbox.transaction { transaction -> [Message] in
                var result: [Message] = []
                result.reserveCapacity(recorded.count)
                for id in recorded {
                    if let message = transaction.getMessage(id) {
                        result.append(message)
                    }
                }
                return result
            }
            |> deliverOnMainQueue).start(next: { messages in
                // The Postbox lookup above is asynchronous. The Wall may have become visible after
                // the first guard, so check again before retiring ids or starting media deletion.
                guard !AorusWallChatContents.aorusIsAnyWallVisible else {
                    return
                }
                // A new page can become active while the Postbox lookup is running.
                let activeNow = AorusWallChatContents.aorusActiveFeedIds(accountId: accountId)
                let retired = recorded.filter { !activeNow.contains($0) }
                guard !retired.isEmpty else { return }
                DispatchQueue.global(qos: .utility).async {
                    AorusWallSettingsStore.removeDisplayedMessages(retired, accountId: accountId)
                }
                let inactive = messages.filter { !activeNow.contains($0.id) }
                guard !inactive.isEmpty else { return }
                // Resolves and removes resources on a background queue of its own; nothing waits.
                let _ = context.engine.resources.clearStorage(
                    messages: inactive.map { EngineMessage($0) }
                ).startStandalone()
            })
        }
    }
}

private final class AorusWallTabMenuSource: ContextReferenceContentSource {
    let keepInPlace = true
    let actionsHorizontalAlignment: ContextActionsHorizontalAlignment = .center
    private let sourceView: ContextExtractedContentContainingView

    init(sourceView: ContextExtractedContentContainingView) {
        self.sourceView = sourceView
    }

    func transitionInfo() -> ContextControllerReferenceViewInfo? {
        return ContextControllerReferenceViewInfo(referenceView: self.sourceView.contentView, contentAreaInScreenSpace: mainWindowScreenBounds, actionsPosition: .top)
    }
}

public func makeAorusWallController(context: AccountContext, isTabRoot: Bool = true) -> ViewController {
    aorusInstallWallCacheCleanup(context: context)
    let contents = AorusWallChatContents(context: context)
    contents.refreshInLeftCorner = isTabRoot
    let controller = context.sharedContext.makeChatController(
        context: context,
        chatLocation: .customChatContents,
        subject: .customChatContents(contents: contents),
        botStart: nil,
        mode: .standard(.default),
        params: nil
    )

    // Seed both buttons immediately so they are present on the very first frame;
    // bindNavigation keeps them in place afterwards.
    if isTabRoot {
        controller.navigationItem.leftBarButtonItem = contents.makeRefreshItem()
        controller.navigationItem.rightBarButtonItem = contents.makeSettingsItem()
    } else {
        controller.navigationItem.rightBarButtonItems = [contents.makeSettingsItem(), contents.makeRefreshItem()]
    }
    contents.bindNavigation(controller: controller, context: context)
    // A chat moves a few screens back in its history when its tab is tapped again; the Wall
    // runs top to bottom, where that took it down instead. A tap takes the feed to its top.
    controller.scrollToTop = { [weak contents] in
        contents?.scrollFeedToTop()
    }

    contents.openSettings = { [weak controller] in
        guard let navigationController = controller?.navigationController as? NavigationController else {
            return
        }
        navigationController.pushViewController(aorusWallSettingsController(context: context))
    }
    contents.badgeUpdated = { [weak controller] count in
        controller?.tabBarItem.badgeValue = count == 0 ? nil : "\(count)"
    }

    controller.tabBarItem.title = AorusL10n.current.wallTitle
    if isTabRoot {
        controller.tabBarItemContextActionType = .always
    }
    let presentationData = context.sharedContext.currentPresentationData.with { $0 }
    let tabBarTheme = presentationData.theme.rootController.tabBar
    controller.tabBarItem.image = AorusPluginIconValues.own(aorusFilledHouseTabImage(color: tabBarTheme.iconColor), named: "AorusGram/Tabs/Wall")
    controller.tabBarItem.selectedImage = AorusPluginIconValues.own(aorusFilledHouseTabImage(color: tabBarTheme.selectedIconColor), named: "AorusGram/Tabs/Wall")
    controller.tabBarItem.animationName = (presentationData.reduceMotion || AorusPluginIconValues.affects("AorusGram/Tabs/Wall")) ? nil : "TabWall"
    return controller
}
