"""Coordinate MAX peer search results with Telegram's native list transactions."""

from pathlib import Path

from aorus_old_interface import _edit


def _chat_search(source: str) -> str:
    source = _edit(source, "    public var animated: Bool\n",
                   "    public var animated: Bool\n"
                   "    var aorusMaxPeerSearchHasEntries: Bool?\n"
                   "    var aorusAnimatesPeerInsertions = false\n"
                   "    var aorusRevealsPeerResults = false\n", "MAX peer search transition metadata")
    source = _edit(source, "let currentRemotePeers = Atomic<([FoundPeer], [FoundPeer], [AdPeer])?>(value: nil)",
                   "let currentRemotePeers = Atomic<(query: String?, peers: ([FoundPeer], [FoundPeer], [AdPeer]))?>(value: nil)", "query-scoped remote peers")
    source = _edit(source, """            let currentRemotePeersValue: ([FoundPeer], [FoundPeer], [AdPeer]) = currentRemotePeers.with { $0 } ?? ([], [], [])
""", """            let currentRemotePeersValue: ([FoundPeer], [FoundPeer], [AdPeer]) = currentRemotePeers.with { cached in
                guard let cached, !AorusMaxInterface.isEnabled || cached.query == query else { return ([], [], []) }
                return cached.peers
            }
""", "MAX never reuses another query's peers")
    source = _edit(source, "                let _ = currentRemotePeers.swap((foundRemotePeers.0, foundRemotePeers.1, foundRemotePeers.2))\n",
                   "                if !foundRemotePeers.3 {\n"
                   "                    let _ = currentRemotePeers.swap((query, (foundRemotePeers.0, foundRemotePeers.1, foundRemotePeers.2)))\n"
                   "                }\n", "store only resolved remote peers")
    source = _edit(source, "                strongSelf._isSearching.set(isSearching)\n",
                   "                let aorusMaxPeerSearch = AorusMaxInterface.isEnabled && strongSelf.key == .chats\n"
                   "                if !aorusMaxPeerSearch || isSearching {\n"
                   "                    strongSelf._isSearching.set(isSearching)\n"
                   "                }\n", "keep the MAX loading indicator until the list commits")
    source = _edit(source, "                strongSelf.currentEntries = newEntries\n",
                   """                if aorusMaxPeerSearch {
                    transition.aorusMaxPeerSearchHasEntries = !newEntries.isEmpty
                    if let currentQuery, !currentQuery.isEmpty, !UIAccessibility.isReduceMotionEnabled {
                        let insertsPeer = transition.insertions.contains { entry in
                            guard newEntries.indices.contains(entry.index) else { return false }
                            switch newEntries[entry.index] {
                            case .localPeer, .globalPeer:
                                return true
                            default:
                                return false
                            }
                        }
                        if insertsPeer {
                            transition.aorusRevealsPeerResults = firstTime || previousEntries?.isEmpty == true
                            transition.aorusAnimatesPeerInsertions = !transition.aorusRevealsPeerResults
                        }
                    }
                }
                strongSelf.currentEntries = newEntries
""", "animate the first peer results and later peer insertions")
    source = _edit(source, """            } else if transition.animated {
                options.insert(.AnimateInsertion)
            }

            if self.key == .downloads {
""", """            } else if transition.animated {
                options.insert(.AnimateInsertion)
            }
            if transition.aorusAnimatesPeerInsertions {
                options.insert(.AnimateInsertion)
            }

            if self.key == .downloads {
""", "keep the existing list transaction options")
    source = _edit(source, """                    var displayPlaceholder = transition.isLoading && (![.chats, .topics, .channels, .apps].contains(strongSelf.key) || (strongSelf.currentEntries?.isEmpty ?? true))
""", """                    let aorusCurrentPeerTransition = transition.aorusMaxPeerSearchHasEntries != nil && transition.query == strongSelf.searchQueryValue
                    if aorusCurrentPeerTransition {
                        strongSelf._isSearching.set(transition.isLoading)
                        if transition.aorusRevealsPeerResults, let listNode = strongSelf.listNode, !listNode.isHidden {
                            listNode.layer.animateAlpha(from: 0.0, to: 1.0, duration: 0.22)
                        }
                    }
                    let hasEntries = transition.aorusMaxPeerSearchHasEntries ?? !(strongSelf.currentEntries?.isEmpty ?? true)
                    var displayPlaceholder = transition.isLoading && (![.chats, .topics, .channels, .apps].contains(strongSelf.key) || !hasEntries)
""", "reveal the completed list with its own loading state")
    return _edit(source, """                    if strongSelf.shimmerNode.alpha != targetAlpha {
                        let transition: ContainedViewLayoutTransition = (displayPlaceholder || isFirstTime) ? .immediate : .animated(duration: 0.2, curve: .linear)
                        transition.updateAlpha(node: strongSelf.shimmerNode, alpha: targetAlpha, delay: 0.1)
""", """                    if strongSelf.shimmerNode.alpha != targetAlpha,
                       transition.aorusMaxPeerSearchHasEntries == nil || aorusCurrentPeerTransition {
                        let immediate = displayPlaceholder || isFirstTime || (aorusCurrentPeerTransition && UIAccessibility.isReduceMotionEnabled)
                        let layoutTransition: ContainedViewLayoutTransition = immediate ? .immediate : .animated(duration: 0.2, curve: .linear)
                        layoutTransition.updateAlpha(node: strongSelf.shimmerNode, alpha: targetAlpha, delay: transition.aorusRevealsPeerResults ? 0.0 : 0.1)
""", "start revealing peers as the placeholder fades")


def _contacts_search(source: str) -> str:
    source = _edit(source, "    let emptyResults: Bool\n", "    let emptyResults: Bool\n"
                   "    var aorusRemoteSearchPending: Bool?\n"
                   "    var aorusRevealsPeerResults = false\n"
                   "    var aorusAnimatesPeerInsertions = false\n", "MAX contact search transitions")
    source = _edit(source, "let previousFoundRemoteContacts = Atomic<([FoundPeer], [FoundPeer])?>(value: nil)",
                   "let previousFoundRemoteContacts = Atomic<(query: String, peers: ([FoundPeer], [FoundPeer]))?>(value: nil)", "tag cached contacts with their query")
    source = _edit(source, "foundRemoteContacts = .single(previousFoundRemoteContacts.with({ $0 }))",
                   """foundRemoteContacts = .single(previousFoundRemoteContacts.with { cached in
                        guard let cached, !AorusMaxInterface.isEnabled || cached.query == query else { return nil }
                        return cached.peers
                    })""", "MAX does not show contacts from a different query")
    source = _edit(source, """                    |> then(
                        context.engine.contacts.searchRemotePeers(query: query)
                        |> map { ($0.0, $0.1) }
                        |> delay(0.2, queue: Queue.concurrentDefaultQueue())
                    )
""", """                    |> then(remoteContacts)
""", "apply any result delay once")
    source = _edit(source, "                if categories.contains(.global) {\n                    foundRemoteContacts =",
                   """                if categories.contains(.global) {
                    let remote: Signal<([FoundPeer], [FoundPeer])?, NoError> = context.engine.contacts.searchRemotePeers(query: query)
                    |> map { ($0.0, $0.1) }
                    let remoteContacts = AorusMaxInterface.isEnabled ? remote : (remote |> delay(0.2, queue: Queue.concurrentDefaultQueue()))
                    foundRemoteContacts =""", "remove artificial waiting in MAX contacts search")
    source = _edit(source, """                return combineLatest(foundPeers.get(), peerRequiresPremiumForMessaging, foundDeviceContacts, themeAndStringsPromise.get())
                |> delay(0.1, queue: Queue.concurrentDefaultQueue())
""", """                let matches = combineLatest(foundPeers.get(), peerRequiresPremiumForMessaging, foundDeviceContacts, themeAndStringsPromise.get())
                return (AorusMaxInterface.isEnabled ? matches : (matches |> delay(0.1, queue: Queue.concurrentDefaultQueue())))
""", "commit MAX contacts matches as soon as they arrive")
    source = _edit(source, "                    let _ = previousFoundRemoteContacts.swap(remotePeers)\n",
                   "                    if let remotePeers {\n"
                   "                        let _ = previousFoundRemoteContacts.swap((query, remotePeers))\n"
                   "                    }\n", "cache only completed contacts requests")
    source = _edit(source, "    private let searchQuery = Promise<String?>()\n",
                   "    private let searchQuery = Promise<String?>()\n"
                   "    private var aorusCurrentSearchQuery = \"\"\n"
                   "    private let aorusContactSearchActivity = ValuePromise<Bool>(false, ignoreRepeated: true)\n"
                   "    public override var isSearching: Signal<Bool, NoError> { self.aorusContactSearchActivity.get() }\n",
                   "remember the current contacts query and expose its loader")
    source = _edit(source, "    override public func searchTextUpdated(text: String) {\n",
                   "    override public func searchTextUpdated(text: String) {\n"
                   "        self.aorusCurrentSearchQuery = text\n", "track input before composing contacts results")
    source = _edit(source, "query -> Signal<([ContactListSearchEntry]?, String), NoError> in",
                   "query -> Signal<([ContactListSearchEntry]?, String, Bool), NoError> in", "retain contacts loading alongside results")
    source = _edit(source, "themeAndStrings -> ([ContactListSearchEntry], String) in",
                   "themeAndStrings -> ([ContactListSearchEntry], String, Bool) in", "carry the server lookup state")
    source = _edit(source, "                    return (entries, query)\n",
                   "                    return (entries, query, remotePeers == nil)\n", "identify still loading global contacts")
    source = _edit(source, '                return .single((nil, ""))\n',
                   '                return .single((nil, "", false))\n', "clearing contact search also clears pending activity")
    source = _edit(source, "start(next: { [weak self] items, query in\n",
                   "start(next: { [weak self] items, query, remotePending in\n", "receive contacts loading state")
    source = _edit(source, "emptyResults: items?.isEmpty ?? false, query: query",
                   "emptyResults: (items?.isEmpty ?? false) && !(AorusMaxInterface.isEnabled && remotePending), query: query",
                   "do not flash the empty state before global contacts are ready")
    source = _edit(source, "        let previousSearchItems = Atomic<[ContactListSearchEntry]>(value: [])\n",
                   "        let previousSearchItems = Atomic<[ContactListSearchEntry]>(value: [])\n"
                   "        let previousSearchQuery = Atomic<String>(value: \"\")\n", "track the contacts query for the result reveal")
    source = _edit(source, "                let transition = contactListSearchContainerPreparedRecentTransition(",
                   "                let previousQuery = previousSearchQuery.swap(query)\n"
                   "                var transition = contactListSearchContainerPreparedRecentTransition(", "keep the contacts result transition mutable")
    source = _edit(source, "                strongSelf.enqueueTransition(transition)\n",
                   """                if AorusMaxInterface.isEnabled {
                    transition.aorusRemoteSearchPending = remotePending
                    if remotePending && query == strongSelf.aorusCurrentSearchQuery {
                        strongSelf.aorusContactSearchActivity.set(true)
                    }
                }
                if AorusMaxInterface.isEnabled, !query.isEmpty, !UIAccessibility.isReduceMotionEnabled, !transition.insertions.isEmpty {
                    transition.aorusRevealsPeerResults = previousQuery != query || previousItems.isEmpty
                    transition.aorusAnimatesPeerInsertions = !transition.aorusRevealsPeerResults
                }
                strongSelf.enqueueTransition(transition)
""", "animate new visible contact rows")
    source = _edit(source, "            options.insert(.PreferSynchronousResourceLoading)\n",
                   "            options.insert(.PreferSynchronousResourceLoading)\n"
                   "            if transition.aorusAnimatesPeerInsertions { options.insert(.AnimateInsertion) }\n", "animate contacts arriving after local matches")
    return _edit(source, "                strongSelf.dimNode.isHidden = isSearching\n",
                 "                strongSelf.dimNode.isHidden = isSearching\n"
                 "                if query == strongSelf.aorusCurrentSearchQuery {\n"
                 "                    if let pending = transition.aorusRemoteSearchPending { strongSelf.aorusContactSearchActivity.set(pending) }\n"
                 "                    if transition.aorusRevealsPeerResults {\n"
                 "                        strongSelf.listNode.layer.animateAlpha(from: 0.0, to: 1.0, duration: 0.22)\n"
                 "                    }\n"
                 "                }\n",
                 "fade in the committed contacts list")


def patch_max_peer_search(root: Path) -> None:
    chat = root / "submodules/ChatListUI/Sources/ChatListSearchListPaneNode.swift"
    contacts = root / "submodules/ContactListUI/Sources/ContactsSearchContainerNode.swift"
    for path, transform, marker in (
        (chat, _chat_search, "aorusMaxPeerSearchHasEntries"),
        (contacts, _contacts_search, "aorusRevealsPeerResults"),
    ):
        source = path.read_text(encoding="utf-8")
        if marker not in source:
            path.write_text(transform(source), encoding="utf-8")
