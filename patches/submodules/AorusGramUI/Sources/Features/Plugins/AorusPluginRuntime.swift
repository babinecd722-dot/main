import Foundation
import UIKit
import Postbox
import TelegramCore
import AccountContext
import SwiftSignalKit
import Display
import TelegramPresentationData
import TelegramUIPreferences
import TextFormat
import ContextUI
import UndoUI
import QuickLook
import UniformTypeIdentifiers
import UserNotifications
import AorusGram

/// The entitlement verdict for the plugin runtime, read once and re-read only when it can
/// have changed.
///
/// `AorusPluginEntitlement.isAllowed` walks the licence stack: two UserDefaults reads, the
/// session counter and a signed offline snapshot. That is the right check, and it was being
/// made on *every* call a plugin makes across the boundary — every `console.log`, every
/// storage write, every timer tick. It is a disk-backed read in the hot path of a scripting
/// runtime, and the answer cannot change between two lines of the same script.
///
/// So it is answered from a cache with a short life. A lapse is noticed within a second,
/// which is the same guarantee the rest of the app gives, and nothing pays for it per call.
enum AorusPluginEntitlement {
    private static let lock = NSLock()
    private static var cached: Bool = false
    private static var checkedAt: Date = .distantPast

    static var isAllowed: Bool {
        lock.lock()
        let now = Date()
        if now.timeIntervalSince(checkedAt) < 1.0 {
            let value = cached
            lock.unlock()
            return value
        }
        lock.unlock()
        let value = AorusLicenseAccess.isAllowed
        lock.lock()
        cached = value
        checkedAt = now
        lock.unlock()
        return value
    }

    /// Forget the cached answer. Called when the app comes back to the foreground and when
    /// the licence state is published, so a change is seen at once rather than within the
    /// window above.
    static func invalidate() {
        lock.lock()
        checkedAt = .distantPast
        lock.unlock()
    }
}

/// One row a plugin asked for in somebody's profile, in terms the profile screen can read
/// without depending on the plugin model.
public struct AorusPluginProfileRow {
    public let pluginId: String
    public let buttonId: String
    public let title: String
    public let destructive: Bool

    public init(pluginId: String, buttonId: String, title: String, destructive: Bool) {
        self.pluginId = pluginId
        self.buttonId = buttonId
        self.title = title
        self.destructive = destructive
    }
}

public final class AorusPluginRuntimeManager {
    public static let shared = AorusPluginRuntimeManager()

    private let lock = NSLock()
    private var context: AccountContext?
    private var host: AorusPluginTelegramHost?
    private var sandboxes: [String: AorusPluginSandbox] = [:]
    private var schemas: [String: [AorusPluginSettingField]] = [:]
    private var pages: [String: [AorusPluginUIPage]] = [:]
    private var settingsShortcuts: [String: [AorusPluginSettingsShortcut]] = [:]
    private var contextActions: [String: [AorusPluginContextAction]] = [:]
    private var overlays: [String: [AorusPluginOverlay]] = [:]
    private var nativeButtons: [String: [AorusPluginNativeButton]] = [:]
    private var stringOverrides: [String: [String: String]] = [:]
    /// The look each plugin describes, by plugin. Started from what was kept at the last
    /// launch, so the look is in place before any plugin has started again.
    private var appearanceLayers: [String: [String: Any]] = AorusPluginAppearance.storedLayers()
    /// The icons each plugin draws, by plugin, kept across launches the same way as the look.
    private var iconLayers: [String: [String: Any]] = AorusPluginIcons.storedLayers()
    private var tabs: [String: [AorusPluginTab]] = [:]
    /// Badges plugins set on their tabs, by `pluginId + "\u{1}" + tabId`.
    private var tabBadges: [String: String] = [:]
    /// The tabs the bar was last told about, so it is rebuilt only when they change.
    private var publishedTabKeys: [String] = []
    /// Plugins whose code failed to start, and on which code, so the check made every time the
    /// app comes to the front does not run a broken script again and again. A new version, or a
    /// start someone asked for, tries again.
    ///
    /// A syntax error is the code's own and stays until one of those. Anything else may have
    /// been the moment — a service not up yet, a keychain still locked — and is tried again on
    /// the app's returns, each time a while later than the last, and at once after the device
    /// unlocks. Taking every failure as final left a plugin switched on and never running until
    /// somebody opened it and pressed Run.
    private struct FailedStart {
        let digest: String
        let message: String
        let isFinal: Bool
        let attempts: Int
        var retryAt: TimeInterval
    }
    private var failedStarts: [String: FailedStart] = [:]
    private static let startRetryDelays: [TimeInterval] = [30.0, 120.0, 600.0, 3600.0]
    private var observers: [NSObjectProtocol] = []
    private let reloadQueue = DispatchQueue(label: "aorusgram.pluginReload", qos: .utility)
    // Requests and application of their snapshots belong to main; disk reads do not.
    private var reloadSequence = 0

    private struct PreparedAutostart {
        let record: AorusPluginRecord
        let permissions: Set<AorusPluginPermission>
        let digest: String
        let approved: Bool
        let readable: Bool
    }

    private init() {}

    /// The account on screen, whenever its interface is built: at launch and after every
    /// change of account.
    ///
    /// Plugins run once, not once per account. A change of account used to stop every plugin
    /// and start it again, which threw away what each was in the middle of — its timers and
    /// sockets, an AI turn, what it kept in memory, a screen it had open — ran every start
    /// handler a second time, and settled the promise of a plugin's own `accounts.switchTo`
    /// in a run that was already gone. Now the plugins keep running, what they do from then
    /// on is done on the new account, and each hears `accountChanged`.
    public func configure(context: AccountContext) {
        lock.lock()
        if self.context === context {
            lock.unlock()
            return
        }
        self.context = context
        let existingHost = self.host
        if existingHost == nil {
            self.host = AorusPluginTelegramHost(context: context, manager: self)
        }
        lock.unlock()
        if let existingHost {
            existingHost.rebind(context: context)
            // The old account's chat went with its interface; it closes before the new account
            // is announced, so a plugin never sees a chat open across the change.
            let accountId = String(context.account.id.int64)
            let announce = { [weak self] in
                AorusPluginChatBridge.shared.withdrawForAccountChange()
                self?.dispatch(event: "accountChanged", payload: ["accountId": accountId])
            }
            if Thread.isMainThread { announce() } else { DispatchQueue.main.async(execute: announce) }
            // The new account's screens are built from what the plugins published.
            publishIntegrationsChanged()
            reloadAutostart(startingMissingOnly: true)
            return
        }
        publishIntegrationsChanged()
        installObservers()
        reloadAutostart()
    }

    /// Stops a run of a plugin that a new run replaces. Its stop handler still runs, but what
    /// it stops is only what it drew itself, and once it is gone whatever it drew that the new
    /// run has not drawn again goes too — snow the new run asked for stays on the screen.
    private static func retire(_ sandbox: AorusPluginSandbox) {
        let pluginId = sandbox.manifest.id
        let runId = sandbox.runId
        sandbox.stop {
            AorusPluginEffectsRenderer.shared.stopAll(pluginId: pluginId, owner: runId)
        }
    }

    /// Makes what runs match what is switched on.
    ///
    /// `startingMissingOnly` is the check made each time the app comes to the front: plugins
    /// already running are left exactly as they are, and a plugin whose code failed to start
    /// is not started again until its code changes.
    public func reloadAutostart(startingMissingOnly: Bool = false) {
        guard Thread.isMainThread else {
            DispatchQueue.main.async { [weak self] in self?.reloadAutostart(startingMissingOnly: startingMissingOnly) }
            return
        }
        guard let host = currentHost() else { return }
        guard AorusPluginEntitlement.isAllowed else {
            reloadSequence += 1
            stopAll()
            return
        }
        guard UIApplication.shared.isProtectedDataAvailable else { return }
        reloadSequence += 1
        let sequence = reloadSequence
        lock.lock()
        let trackedIds = Set(sandboxes.keys).union(appearanceLayers.keys).union(iconLayers.keys)
        lock.unlock()
        reloadQueue.async { [weak self] in
            let store = AorusPluginStore.shared
            let generation = store.generation
            let prepared = store.list().compactMap { store.load(id: $0.id) }.map { record -> PreparedAutostart in
                let state = store.permissionState(for: record.manifest.id)
                let digest = AorusPluginStore.sourceDigest(record.source)
                let approved = state.sourceDigest == digest && AorusPluginPermission.requestedBySource(record.source).isSubset(of: state.granted)
                return PreparedAutostart(record: record, permissions: state.granted, digest: digest, approved: approved, readable: approved || store.isReadable(id: record.manifest.id))
            }
            let presentIds = Set(trackedIds.filter { store.contains(id: $0) })
            DispatchQueue.main.async { [weak self] in
                guard let self, sequence == self.reloadSequence else { return }
                guard generation == store.generation else {
                    self.reloadAutostart(startingMissingOnly: startingMissingOnly)
                    return
                }
                guard self.currentHost() === host, UIApplication.shared.isProtectedDataAvailable else { return }
                guard AorusPluginEntitlement.isAllowed else { self.stopAll(); return }
                self.applyAutostart(prepared, presentIds: presentIds, host: host, startingMissingOnly: startingMissingOnly)
            }
        }
    }

    private func applyAutostart(_ prepared: [PreparedAutostart], presentIds: Set<String>, host: AorusPluginTelegramHost, startingMissingOnly: Bool) {
        let store = AorusPluginStore.shared
        let records = prepared.map { $0.record }
        // Enabled is running. Every enabled plugin is started when the account runtime appears
        // — at launch, after the system closed the app in the background, after a change of
        // account — and again whenever the app comes to the front, because the switch in the
        // list says it is on, and a plugin that said on and was not running is how snow
        // disappeared. The old "Run at Launch" flag no longer holds a plugin back.
        let desired = records.filter { $0.manifest.isEnabled }
        let enabledIds = Set(desired.map { $0.manifest.id })
        let listedIds = Set(records.map { $0.manifest.id })

        // A look kept from the last launch stays only for a plugin that is still on and may still
        // change the look. One whose files could not be read just now keeps it, like its run.
        let lookIds = Set(prepared.filter { $0.record.manifest.isEnabled && $0.permissions.contains(.appCustomization) }.map { $0.record.manifest.id })
        lock.lock()
        let keptLooks = appearanceLayers.filter { id, _ in
            lookIds.contains(id) || (!listedIds.contains(id) && presentIds.contains(id))
        }
        let prunedLooks = keptLooks.count != appearanceLayers.count
        appearanceLayers = keptLooks
        let keptIcons = iconLayers.filter { id, _ in
            lookIds.contains(id) || (!listedIds.contains(id) && presentIds.contains(id))
        }
        let prunedIcons = keptIcons.count != iconLayers.count
        iconLayers = keptIcons
        lock.unlock()
        if prunedLooks { publishAppearance() }
        if prunedIcons { publishIcons() }

        // Stale is a plugin whose manifest was read and says off, or one that is gone. One whose
        // manifest could not be read just now goes on running: a read that failed is not
        // somebody switching the plugin off.
        lock.lock()
        let runningIds = Array(sandboxes.keys)
        lock.unlock()
        let staleIds = runningIds.filter { id in
            !enabledIds.contains(id) && (listedIds.contains(id) || !presentIds.contains(id))
        }
        lock.lock()
        let stale = staleIds.compactMap { sandboxes.removeValue(forKey: $0) }
        lock.unlock()
        releaseResources(of: stale.map { $0.manifest.id })
        stale.forEach { $0.stop() }

        for item in prepared where item.record.manifest.isEnabled {
            let record = item.record
            let id = record.manifest.id
            lock.lock()
            let exists = sandboxes[id] != nil
            let failed = failedStarts[id]
            lock.unlock()
            if startingMissingOnly && exists { continue }
            let digest = item.digest
            guard item.approved else {
                // Switched off only when the code and its grants were both read and do not
                // agree. Files that could not be read — the phone just restarted and not yet
                // unlocked, an I/O error — are tried again the next time, never taken as a
                // reason to turn the plugin off.
                guard item.readable else { continue }
                var manifest = record.manifest
                manifest.isEnabled = false
                try? store.updateManifest(manifest)
                continue
            }
            if exists { continue }
            if startingMissingOnly, let failed, failed.digest == digest,
               failed.isFinal || Date.timeIntervalSinceReferenceDate < failed.retryAt {
                continue
            }
            start(record: record, host: host, permissions: item.permissions)
        }
    }

    public func start(id: String, completion: ((AorusPluginRunError?) -> Void)? = nil) {
        guard let host = currentHost(), let record = AorusPluginStore.shared.load(id: id), record.manifest.isEnabled else {
            completion?(.notRunning)
            return
        }
        let state = AorusPluginStore.shared.permissionState(for: id)
        let digest = AorusPluginStore.sourceDigest(record.source)
        let requested = AorusPluginPermission.requestedBySource(record.source)
        guard state.sourceDigest == digest, requested.isSubset(of: state.granted) else {
            completion?(.runtime(message: "Plugin permissions must be reviewed", line: nil))
            return
        }
        start(record: record, host: host, permissions: state.granted, completion: completion)
    }

    public func stop(id: String, completion: (() -> Void)? = nil) {
        lock.lock()
        let sandbox = sandboxes.removeValue(forKey: id)
        lock.unlock()
        releaseResources(of: [id])
        sandbox?.stop(completion: completion)
        if sandbox == nil { completion?() }
    }

    /// Everything a plugin put into the app, taken back out.
    ///
    /// One path for every way a plugin stops — switched off, disabled by a reload, locked out
    /// by a lapsed licence — because each of the three used to forget a different part. The
    /// licence path left the words a plugin had replaced in Telegram's own interface, its
    /// buttons over the chat, its hooks and its sockets; the reload path left the hooks, the
    /// sockets, the header badge and the overlays drawn until something else republished.
    /// Anything a plugin leaves behind is something nothing still running can explain or
    /// remove.
    private func releaseResources(of ids: [String]) {
        guard !ids.isEmpty else { return }
        lock.lock()
        for id in ids {
            pages[id] = nil
            settingsShortcuts[id] = nil
            contextActions[id] = nil
            overlays[id] = nil
            nativeButtons[id] = nil
            stringOverrides[id] = nil
            appearanceLayers[id] = nil
            iconLayers[id] = nil
            tabs[id] = nil
            tabBadges = tabBadges.filter { key, _ in key.components(separatedBy: "\u{1}").first != id }
        }
        lock.unlock()
        publishTabsIfChanged()
        publishAppearance()
        publishIcons()
        for id in ids {
            AorusPluginHookBroker.shared.removePlugin(id)
            // A socket that outlived its plugin is a connection nobody can see.
            AorusPluginNetworkBroker.shared.closeAll(pluginId: id)
            AorusPluginChatBridge.clearHeaderBadge(pluginId: id)
            AorusPluginEffectsRenderer.shared.stopAll(pluginId: id)
            currentHost()?.clearPluginState(id)
        }
        publishIntegrationsChanged()
        publishOverlaysChanged()
        publishStringOverrides()
    }

    public func restart(id: String, completion: ((AorusPluginRunError?) -> Void)? = nil) {
        stop(id: id) { [weak self] in self?.start(id: id, completion: completion) }
    }

    public func sandbox(id: String) -> AorusPluginSandbox? {
        lock.lock(); defer { lock.unlock() }
        return sandboxes[id]
    }

    /// Why the plugin's last start failed, while it has not started since.
    public func startFailure(id: String) -> String? {
        lock.lock(); defer { lock.unlock() }
        return failedStarts[id]?.message
    }

    private func retryFailedStartsNow() {
        lock.lock()
        let now = Date.timeIntervalSinceReferenceDate
        for (id, failed) in failedStarts where !failed.isFinal {
            failedStarts[id]?.retryAt = now
        }
        lock.unlock()
    }

    public func settingsSchema(id: String) -> [AorusPluginSettingField] {
        lock.lock()
        let cached = schemas[id]
        lock.unlock()
        if let cached { return cached }
        guard let record = AorusPluginStore.shared.load(id: id) else { return [] }
        return AorusPluginStore.shared.schema(for: id, source: record.source)
    }

    /// A command's immediate answer as the messages it goes out as: one, unless it is longer
    /// than Telegram takes in one.
    public static func messagePieces(_ text: String) -> [String] {
        return AorusPluginTextEntity.split(text, entities: []).map { $0.text }
    }

    /// `threadId` and `replyTo` are where the typed message was going, for a command that
    /// answers later to answer there.
    ///
    /// `deadline` is shared by every message of one send: a batch of messages waits on plugins
    /// a tenth of a second in all, not a tenth of a second each. Without one, this message has
    /// its own tenth.
    public func processOutgoing(text: String, peerId: Int64, accountId: Int64, threadId: Int64? = nil, replyTo: EngineMessageReplySubject? = nil, deadline sharedDeadline: Date? = nil) -> AorusPluginOutgoingVerdict {
        guard AorusPluginEntitlement.isAllowed else { return .passThrough }
        let outgoing = AorusPluginOutgoingContext(
            peerId: peerId,
            accountId: accountId,
            threadId: threadId,
            replyTo: replyTo.map { AorusPluginOutgoingContext.ReplyTarget(peerId: $0.messageId.peerId.toInt64(), namespace: $0.messageId.namespace, messageId: $0.messageId.id) }
        )
        lock.lock()
        let active = Array(sandboxes.values)
        lock.unlock()
        var replacement = text
        let deadline = sharedDeadline ?? Date().addingTimeInterval(0.1)
        // Only a plugin this text means something to is asked: one with a `send` handler, or
        // one whose command it is. Every other message goes out without waiting on anyone.
        for sandbox in active where sandbox.wantsOutgoing(replacement) {
            let remaining = deadline.timeIntervalSinceNow
            // Once the budget is spent a `send` handler is skipped, as it always was. A command
            // is still handed to its plugin, which answers when it can: skipping it would post
            // the command itself in the chat.
            guard remaining > 0 || sandbox.isCommand(replacement) else { continue }
            let result = sandbox.processOutgoing(text: replacement, context: outgoing, timeout: max(0, remaining))
            if result.consumed { return result }
            if let value = result.replacement { replacement = value }
        }
        return replacement == text ? .passThrough : AorusPluginOutgoingVerdict(replacement: replacement)
    }

    public func page(pluginId: String, pageId: String) -> AorusPluginUIPage? {
        lock.lock(); defer { lock.unlock() }
        return pages[pluginId]?.first(where: { $0.id == pageId })
    }

    public func pluginSettingsShortcuts() -> [(pluginId: String, shortcut: AorusPluginSettingsShortcut)] {
        lock.lock(); defer { lock.unlock() }
        return settingsShortcuts.keys.sorted().flatMap { pluginId in
            (settingsShortcuts[pluginId] ?? []).map { (pluginId, $0) }
        }
    }

    public func pluginContextActions() -> [(pluginId: String, action: AorusPluginContextAction)] {
        lock.lock(); defer { lock.unlock() }
        return Array(contextActions.keys.sorted().flatMap { pluginId in
            (contextActions[pluginId] ?? []).map { (pluginId, $0) }
        }.prefix(4))
    }

    public func performSettingsShortcut(pluginId: String, id: String) {
        lock.lock()
        let shortcut = settingsShortcuts[pluginId]?.first(where: { $0.id == id })
        let host = self.host
        lock.unlock()
        guard let shortcut, let host else { return }
        // A tap that does nothing is the worst answer this can give. Whatever the shortcut
        // turns out to be, the person finds out what happened.
        let report: (Result<Void, Error>) -> Void = { result in
            guard case let .failure(error) = result else { return }
            DispatchQueue.main.async { host.presentNotice(AorusPluginRuntimeManager.describe(error)) }
        }
        if let pageId = shortcut.pageId {
            host.pluginOpenPage(pluginId, pageId: pageId, style: "push", completion: report)
        } else if let url = shortcut.url {
            host.pluginOpenURL(pluginId, url: url, completion: report)
        }
    }

    static func describe(_ error: Error) -> String {
        if let error = error as? AorusPluginRequestError { return error.message }
        return (error as NSError).localizedDescription
    }

    public func openURL(pluginId: String, url: String, completion: ((Error?) -> Void)? = nil) {
        guard isPermissionGranted(.inAppBrowser, pluginId: pluginId) else {
            completion?(AorusPluginRequestError("In-app browser permission is not granted"))
            return
        }
        lock.lock(); let host = self.host; lock.unlock()
        guard let host else { completion?(AorusPluginRequestError("Plugin runtime is unavailable")); return }
        host.pluginOpenURL(pluginId, url: url) { result in
            switch result {
            case .success: completion?(nil)
            case let .failure(error): completion?(error)
            }
        }
    }

    /// Every tap on something a plugin put on screen goes through one of these two, and
    /// both write a line to the plugin's log. A button that does nothing is the hardest
    /// thing to debug from the outside, and the log is where the answer belongs: either the
    /// event was delivered and the plugin ignored it, or the plugin was not running to
    /// receive it.
    public func dispatchUIAction(pluginId: String, pageId: String, rowId: String, value: AorusPluginJSONValue?) {
        lock.lock(); let sandbox = sandboxes[pluginId]; lock.unlock()
        var payload: [String: Any] = ["pageId": pageId, "rowId": rowId]
        if let value { payload["value"] = value.anyValue }
        guard let sandbox else { return }
        sandbox.note(.debug, "uiAction \(pageId)/\(rowId)")
        sandbox.dispatch(event: "uiAction", payload: payload)
    }

    public func dispatchContextAction(pluginId: String, actionId: String, payload: [String: Any]) {
        lock.lock(); let sandbox = sandboxes[pluginId]; lock.unlock()
        var value = payload
        value["actionId"] = actionId
        guard let sandbox else { return }
        sandbox.note(.debug, "contextAction \(actionId)")
        sandbox.dispatch(event: "contextAction", payload: value)
    }

    fileprivate func setSchema(_ fields: [AorusPluginSettingField], id: String) {
        let fields = Array(fields.prefix(64))
        lock.lock(); schemas[id] = fields; lock.unlock()
        if let record = AorusPluginStore.shared.load(id: id) {
            try? AorusPluginStore.shared.setSchema(fields, sourceDigest: AorusPluginStore.sourceDigest(record.source), for: id)
        }
        DispatchQueue.main.async {
            NotificationCenter.default.post(name: Notification.Name("aorusgram.plugins.schemaChanged"), object: id)
        }
    }

    fileprivate func publishSettingsChanged(_ id: String) {
        DispatchQueue.main.async {
            NotificationCenter.default.post(name: Notification.Name("aorusgram.plugins.settingsChanged"), object: id)
        }
    }

    // MARK: Tabs

    /// The plugin tabs the bottom bar shows, in a stable order and never more than it has
    /// room for. A tab for a screen appears once the plugin has defined that screen.
    public func pluginTabs() -> [(pluginId: String, tab: AorusPluginTab)] {
        lock.lock(); defer { lock.unlock() }
        var result: [(pluginId: String, tab: AorusPluginTab)] = []
        for pluginId in tabs.keys.sorted() {
            for tab in tabs[pluginId] ?? [] {
                if let pageId = tab.pageId, !(pages[pluginId] ?? []).contains(where: { $0.id == pageId }) { continue }
                result.append((pluginId, tab))
            }
        }
        return Array(result.prefix(AorusPluginTab.maximumTotal))
    }

    public func pluginTabBadge(pluginId: String, tabId: String) -> String? {
        lock.lock(); defer { lock.unlock() }
        return tabBadges[pluginId + "\u{1}" + tabId]
    }

    fileprivate func setTabs(_ value: [AorusPluginTab], id: String) {
        lock.lock()
        tabs[id] = value
        let ids = Set(value.map { $0.id })
        tabBadges = tabBadges.filter { key, _ in
            let parts = key.components(separatedBy: "\u{1}")
            return parts.first != id || ids.contains(parts.last ?? "")
        }
        lock.unlock()
        publishTabsIfChanged()
    }

    fileprivate func setTabBadge(_ badge: String?, pluginId: String, tabId: String) {
        lock.lock()
        tabBadges[pluginId + "\u{1}" + tabId] = badge
        lock.unlock()
        DispatchQueue.main.async {
            NotificationCenter.default.post(name: AorusPluginTabs.badgeChangedNotification, object: nil)
        }
    }

    /// Tells the root controller to rebuild the bar, but only when which tabs there are, or
    /// where they lead, has changed: a rebuild resets the bar, and a plugin republishing the
    /// same tabs must not cost that.
    private func publishTabsIfChanged() {
        let keys = pluginTabs().map { item in
            [item.pluginId, item.tab.id, item.tab.title, item.tab.icon ?? "", item.tab.url ?? "", item.tab.pageId ?? "", item.tab.screen ?? ""].joined(separator: "\u{1}")
        }
        lock.lock()
        let changed = keys != publishedTabKeys
        publishedTabKeys = keys
        lock.unlock()
        guard changed else { return }
        DispatchQueue.main.async {
            NotificationCenter.default.post(name: AorusPluginTabs.changedNotification, object: nil)
        }
    }

    fileprivate func setPages(_ value: [AorusPluginUIPage], id: String) {
        lock.lock(); pages[id] = value; lock.unlock()
        publishIntegrationsChanged()
        publishTabsIfChanged()
    }

    fileprivate func setSettingsShortcuts(_ value: [AorusPluginSettingsShortcut], id: String) {
        lock.lock(); settingsShortcuts[id] = value; lock.unlock()
        publishIntegrationsChanged()
    }

    fileprivate func setContextActions(_ value: [AorusPluginContextAction], id: String) {
        lock.lock(); contextActions[id] = value; lock.unlock()
        publishIntegrationsChanged()
    }

    fileprivate func setOverlays(_ value: [AorusPluginOverlay], id: String) {
        lock.lock(); overlays[id] = value; lock.unlock()
        publishOverlaysChanged()
    }

    fileprivate func setNativeButtons(_ value: [AorusPluginNativeButton], id: String) {
        lock.lock(); nativeButtons[id] = value; lock.unlock()
        publishIntegrationsChanged()
    }

    fileprivate func setStringOverrides(_ value: [String: String], id: String) {
        lock.lock(); stringOverrides[id] = value.isEmpty ? nil : value; lock.unlock()
        publishStringOverrides()
    }

    fileprivate func setAppearance(_ values: [String: Any], id: String) {
        lock.lock(); appearanceLayers[id] = values.isEmpty ? nil : values; lock.unlock()
        publishAppearance()
    }

    /// Every plugin's look merged into the table the theme is built from. Two plugins that set
    /// the same key are resolved by plugin id, like the words they replace; the table is only
    /// rewritten, and the app only redraws, when it actually changed.
    private func publishAppearance() {
        lock.lock()
        let layers = appearanceLayers
        lock.unlock()
        AorusPluginAppearance.publish(layers: layers)
    }

    fileprivate func setIcons(_ layer: [String: Any], id: String) {
        lock.lock(); iconLayers[id] = layer.isEmpty ? nil : layer; lock.unlock()
        publishIcons()
    }

    /// Every plugin's icons, kept as layers: the drawing code merges them by plugin id, and
    /// they are only rewritten, and the app only redraws, when they actually changed.
    private func publishIcons() {
        lock.lock()
        let layers = iconLayers
        lock.unlock()
        AorusPluginIcons.publish(layers: layers)
    }

    /// Every override every running plugin has asked for, merged into the one table the
    /// string lookup reads.
    ///
    /// Two plugins that claim the same key are resolved by plugin id rather than by who
    /// asked last: last-one-wins would make the word in somebody's interface depend on
    /// which plugin happened to start first, which is not a rule anybody can reason about.
    /// The whole table is republished on every change, so removing an override is
    /// publishing the rest.
    private func publishStringOverrides() {
        lock.lock()
        var merged: [String: String] = [:]
        for pluginId in stringOverrides.keys.sorted() {
            for (key, value) in stringOverrides[pluginId] ?? [:] { merged[key] = value }
        }
        lock.unlock()
        AorusStringOverrides.publish(merged)
    }

    /// One plugin's message, handed to the others.
    ///
    /// The sender never receives its own message: a plugin already knows what it emitted,
    /// and delivering it back turns every `emit` inside a handler into a loop. Delivery is
    /// gated on the receiver's own grant as well as the sender's, so a plugin that was
    /// never asked about plugin messaging is not in the conversation.
    /// Every plugin that hooked this site, asked at once and given a deadline.
    ///
    /// One slow plugin must not hold up somebody\'s tap for the others, and a broken one
    /// must not hold it up at all — which is what the deadline is for. The completion runs
    /// once, on the main queue, whichever way it got there.
    func askHooks(pluginIds: [String], mode: String, payload: [String: Any], completion: @escaping ([[String: Any]]) -> Void) {
        lock.lock()
        let targets = pluginIds.compactMap { sandboxes[$0] }
        lock.unlock()
        let allowed = targets.filter { sandbox in
            let needed: AorusPluginPermission = mode == "replace" ? .appInternalsWrite : .appInternals
            return isPermissionGranted(needed, pluginId: sandbox.manifest.id)
        }
        guard !allowed.isEmpty else {
            DispatchQueue.main.async { completion([]) }
            return
        }
        let state = NSLock()
        var answers: [[String: Any]] = []
        var remaining = allowed.count
        var settled = false
        func finish() {
            state.lock()
            if settled { state.unlock(); return }
            settled = true
            let collected = answers
            state.unlock()
            if Thread.isMainThread { completion(collected) } else { DispatchQueue.main.async { completion(collected) } }
        }
        for sandbox in allowed {
            sandbox.evaluateHook(mode: mode, payload: payload) { answer in
                state.lock()
                if let answer { answers.append(answer) }
                remaining -= 1
                let done = remaining == 0
                state.unlock()
                if done { finish() }
            }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + AorusPluginRuntimeManager.hookDeadline) { finish() }
    }

    /// Long enough for a plugin to answer, short enough that nobody sees it.
    static let hookDeadline: Double = 0.15

    fileprivate func deliverPluginMessage(from pluginId: String, topic: String, json: String) {
        lock.lock()
        let recipients = sandboxes.filter { $0.key != pluginId }.map { $0.value }
        lock.unlock()
        guard !recipients.isEmpty else { return }
        let decoded = (try? JSONSerialization.jsonObject(with: Data(json.utf8), options: [.fragmentsAllowed]))
        var payload: [String: Any] = ["topic": topic, "from": pluginId]
        if let decoded, !(decoded is NSNull) { payload["payload"] = decoded }
        for sandbox in recipients {
            guard isPermissionGranted(.pluginMessaging, pluginId: sandbox.manifest.id) else { continue }
            sandbox.dispatch(event: "pluginMessage", payload: payload)
        }
    }

    /// Every button every running plugin has put into one of Telegram's own containers,
    /// in the order they asked for and then by plugin, so the row does not reshuffle
    /// itself between renders.
    public func pluginNativeButtons(_ place: AorusPluginNativeButton.Place) -> [(pluginId: String, button: AorusPluginNativeButton)] {
        lock.lock(); defer { lock.unlock() }
        return nativeButtons.keys.sorted().flatMap { pluginId in
            (nativeButtons[pluginId] ?? []).filter { $0.place == place }.map { (pluginId, $0) }
        }.sorted { $0.button.order < $1.button.order }
    }

    /// The rows running plugins have put in somebody's profile, grouped by the heading they
    /// asked for.
    ///
    /// Answered as plain values rather than as the model type, because the profile screen is
    /// its own Bazel module and depends on AorusGramUI but not on AorusGram — handing it a
    /// `AorusPluginNativeButton` would mean a new dependency edge for a struct with four
    /// fields in it.
    ///
    /// Rows with no heading come first, then the headings in the order a plugin's rows first
    /// mention them, so a section does not move because a plugin somewhere else started.
    public func pluginProfileSections() -> [(title: String?, rows: [AorusPluginProfileRow])] {
        let buttons = pluginNativeButtons(.profileAction)
        var order: [String] = []
        var grouped: [String: [AorusPluginProfileRow]] = [:]
        for item in buttons {
            let key = item.button.section ?? ""
            if grouped[key] == nil {
                grouped[key] = []
                order.append(key)
            }
            grouped[key]?.append(AorusPluginProfileRow(
                pluginId: item.pluginId,
                buttonId: item.button.id,
                title: item.button.title,
                destructive: item.button.destructive
            ))
        }
        return order.sorted { left, right in
            if left.isEmpty != right.isEmpty { return left.isEmpty }
            return false
        }.map { key in (title: key.isEmpty ? nil : key, rows: grouped[key] ?? []) }
    }

    /// A frame from a socket this plugin opened, or the socket closing.
    ///
    /// Delivered only to the plugin that opened it: a socket is a conversation with somebody
    /// else's backend, and nothing about it belongs to any other plugin.
    public func dispatchSocketEvent(pluginId: String, payload: [String: Any]) {
        lock.lock(); let sandbox = sandboxes[pluginId]; lock.unlock()
        sandbox?.dispatch(event: "socketMessage", payload: payload)
    }

    public func dispatchNativeButtonAction(pluginId: String, buttonId: String, payload: [String: Any] = [:]) {
        lock.lock(); let sandbox = sandboxes[pluginId]; lock.unlock()
        guard let sandbox else { return }
        var value = payload
        value["id"] = buttonId
        sandbox.note(.debug, "nativeButtonAction \(buttonId)")
        sandbox.dispatch(event: "nativeButtonAction", payload: value)
    }

    /// Everything every running plugin has drawn over the chat, in a stable order so the
    /// view that renders it can tell an addition from a reshuffle.
    public func pluginOverlays() -> [(pluginId: String, overlay: AorusPluginOverlay)] {
        lock.lock(); defer { lock.unlock() }
        return overlays.keys.sorted().flatMap { pluginId in
            (overlays[pluginId] ?? []).map { (pluginId, $0) }
        }
    }

    /// A tap on one of them. Like the other two dispatchers this writes a line to the
    /// plugin's own log, so a button that does nothing can say which it was.
    public func dispatchOverlayAction(pluginId: String, overlayId: String, payload: [String: Any]) {
        lock.lock(); let sandbox = sandboxes[pluginId]; lock.unlock()
        guard let sandbox else { return }
        var value = payload
        value["id"] = overlayId
        sandbox.note(.debug, "overlayAction \(overlayId)")
        sandbox.dispatch(event: "overlayAction", payload: value)
    }

    private func publishOverlaysChanged() {
        DispatchQueue.main.async {
            NotificationCenter.default.post(name: AorusPluginChatBridge.overlaysChangedNotification, object: nil)
        }
    }

    private func publishIntegrationsChanged() {
        DispatchQueue.main.async {
            NotificationCenter.default.post(name: Notification.Name("aorusgram.plugins.integrationsChanged"), object: nil)
        }
    }

    private func currentHost() -> AorusPluginTelegramHost? {
        lock.lock(); defer { lock.unlock() }
        return host
    }

    /// The account on screen, read under the lock: the message observers run on whatever
    /// thread posted, while a change of account replaces it on the main thread.
    private func currentContext() -> AccountContext? {
        lock.lock(); defer { lock.unlock() }
        return context
    }

    /// What a plugin may do, as the store said at one generation of it.
    private struct GrantSnapshot {
        let generation: Int
        let enabled: Bool
        let granted: Set<AorusPluginPermission>
    }
    private let grantLock = NSLock()
    private var grantSnapshots: [String: GrantSnapshot] = [:]

    /// Asked on every call a plugin makes into the app. Reading the manifest, the whole
    /// source, its digest and the grants from disk each time was the cost of a toast; the
    /// answer is now read once per change to the store and kept until the store's generation
    /// moves, which it does before a change is announced.
    fileprivate func isPermissionGranted(_ permission: AorusPluginPermission, pluginId: String) -> Bool {
        guard AorusPluginEntitlement.isAllowed else { return false }
        let store = AorusPluginStore.shared
        // Read before the files, so what is kept can only ever be older than its label.
        let generation = store.generation
        grantLock.lock()
        let cached = grantSnapshots[pluginId]
        grantLock.unlock()
        if let cached, cached.generation == generation {
            return cached.enabled && cached.granted.contains(permission)
        }
        // A read that failed is not kept: the next call reads again.
        guard let record = store.load(id: pluginId) else { return false }
        let state = store.permissionState(for: pluginId)
        let granted = state.sourceDigest == AorusPluginStore.sourceDigest(record.source) ? state.granted : []
        let snapshot = GrantSnapshot(generation: generation, enabled: record.manifest.isEnabled, granted: granted)
        grantLock.lock()
        grantSnapshots[pluginId] = snapshot
        grantLock.unlock()
        return snapshot.enabled && snapshot.granted.contains(permission)
    }

    private func stopAll() {
        lock.lock()
        let active = Array(sandboxes.values)
        sandboxes.removeAll()
        schemas.removeAll()
        failedStarts.removeAll()
        lock.unlock()
        releaseResources(of: active.map { $0.manifest.id })
        active.forEach { $0.stop() }
        // A look kept for a plugin that never got to start goes too: with every plugin stopped,
        // none of them is there to answer for it.
        lock.lock()
        let hadLooks = !appearanceLayers.isEmpty
        appearanceLayers.removeAll()
        let hadIcons = !iconLayers.isEmpty
        iconLayers.removeAll()
        lock.unlock()
        if hadLooks { publishAppearance() }
        if hadIcons { publishIcons() }
    }

    private func start(record: AorusPluginRecord, host: AorusPluginTelegramHost, permissions: Set<AorusPluginPermission>, completion: ((AorusPluginRunError?) -> Void)? = nil) {
        // Every path that runs a plugin comes through here, so the entitlement is checked
        // once, at the moment a script would start executing. The settings screen already
        // routes a locked licence to the subscription flow; this covers autostart, which
        // runs before anyone opens a screen at all.
        // The one place a plugin can start. A refusal here used to be silent — the switch
        // stayed on, the card said nothing, and every command the plugin registered simply
        // never existed. It names itself now, and the card shows it.
        guard AorusPluginEntitlement.isAllowed else {
            completion?(.runtime(message: "AorusGram subscription is not active, so plugins do not run", line: nil))
            return
        }
        // Code that no longer describes a look has none: the look kept from its last run goes.
        // Code that does keeps it until the run publishes its own, so a launch does not flash
        // the plain theme between the kept look and the same look published again.
        if !record.source.contains("aorus.appearance") {
            lock.lock()
            let hadLook = appearanceLayers.removeValue(forKey: record.manifest.id) != nil
            lock.unlock()
            if hadLook { publishAppearance() }
        }
        if !record.source.contains("aorus.icons") {
            lock.lock()
            let hadIcons = iconLayers.removeValue(forKey: record.manifest.id) != nil
            lock.unlock()
            if hadIcons { publishIcons() }
        }
        let sandbox = AorusPluginSandbox(
            manifest: record.manifest,
            source: record.source,
            host: host,
            permissions: permissions,
            storage: AorusPluginStore.shared.storage(for: record.manifest.id),
            settings: AorusPluginStore.shared.settings(for: record.manifest.id),
            settingsSchema: settingsSchema(id: record.manifest.id),
            filesDirectory: AorusPluginStore.shared.filesDirectory(for: record.manifest.id)
        )
        let digest = AorusPluginStore.sourceDigest(record.source)
        let runId = sandbox.runId
        lock.lock()
        let previous = sandboxes.updateValue(sandbox, forKey: record.manifest.id)
        pages[record.manifest.id] = nil
        settingsShortcuts[record.manifest.id] = nil
        contextActions[record.manifest.id] = nil
        lock.unlock()
        publishIntegrationsChanged()
        if let previous { AorusPluginRuntimeManager.retire(previous) }
        sandbox.start { [weak self, weak sandbox] error in
            self?.lock.lock()
            if let error {
                let previous = self?.failedStarts[record.manifest.id]
                let attempts = previous?.digest == digest ? (previous?.attempts ?? 0) + 1 : 1
                let delays = AorusPluginRuntimeManager.startRetryDelays
                var isFinal = false
                if case .syntax = error { isFinal = true }
                self?.failedStarts[record.manifest.id] = FailedStart(
                    digest: digest,
                    message: error.message,
                    isFinal: isFinal,
                    attempts: attempts,
                    retryAt: Date.timeIntervalSinceReferenceDate + delays[min(attempts, delays.count) - 1]
                )
                if self?.sandboxes[record.manifest.id] === sandbox { self?.sandboxes[record.manifest.id] = nil }
                self?.pages[record.manifest.id] = nil
                self?.settingsShortcuts[record.manifest.id] = nil
                self?.contextActions[record.manifest.id] = nil
            } else {
                self?.failedStarts[record.manifest.id] = nil
            }
            self?.lock.unlock()
            if error != nil {
                self?.publishIntegrationsChanged()
                // A run that failed takes what it managed to draw with it.
                AorusPluginEffectsRenderer.shared.stopAll(pluginId: record.manifest.id, owner: runId)
            }
            completion?(error)
        }
    }

    private var foregroundReloadScheduled = false

    /// The two notifications usually arrive together, and the first frames after a return
    /// belong to the screen: one reload, a moment later, reads the plugins from disk once.
    private func scheduleForegroundReload() {
        guard !foregroundReloadScheduled else { return }
        foregroundReloadScheduled = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { [weak self] in
            guard let self else { return }
            self.foregroundReloadScheduled = false
            self.reloadAutostart(startingMissingOnly: true)
        }
    }

    private func installObservers() {
        observers.forEach(NotificationCenter.default.removeObserver)
        observers.removeAll()
        let center = NotificationCenter.default
        observers.append(center.addObserver(forName: AorusPluginStore.changedNotification, object: nil, queue: nil) { [weak self] _ in
            self?.reloadAutostart()
        })
        // On the main queue on purpose: the licence notification is posted from wherever
        // the gate happens to be, including during launch, and this handler starts and
        // stops plugins.
        observers.append(center.addObserver(forName: NSNotification.Name("aorusgram.licenseLockChanged"), object: nil, queue: .main) { [weak self] _ in
            AorusPluginEntitlement.invalidate()
            self?.reloadAutostart()
        })
        observers.append(center.addObserver(forName: UIApplication.willEnterForegroundNotification, object: nil, queue: .main) { _ in
            AorusPluginEntitlement.invalidate()
        })
        // Enabled is running, and the moment the app is in front is when that is made true
        // again. A launch in the background — a push, a tap on a notification, a refresh — can
        // meet a licence or a keychain that is not ready yet, and whatever could not start
        // then starts now; what is already running is not touched.
        for name in [UIApplication.didBecomeActiveNotification, UIApplication.protectedDataDidBecomeAvailableNotification] {
            observers.append(center.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                AorusPluginEntitlement.invalidate()
                if name == UIApplication.protectedDataDidBecomeAvailableNotification {
                    // What a locked device kept from starting may start now, without its wait.
                    self?.retryFailedStartsNow()
                }
                self?.scheduleForegroundReload()
            })
        }
        observers.append(center.addObserver(forName: NSNotification.Name("aorusgram.didReceiveMessage"), object: nil, queue: nil) { [weak self] note in
            guard let self, let info = note.userInfo, let context = self.currentContext(),
                  let eventAccountPath = info["accountPath"] as? String,
                  eventAccountPath == context.account.postbox.mediaBox.basePath else { return }
            var payload: [String: Any] = [:]
            for key in ["peerId", "senderId", "msgId", "msgNs", "text", "date", "peerKind"] {
                if let value = info[key] as? NSNumber, key == "peerId" || key == "senderId" {
                    payload[key] = String(value.int64Value)
                } else if let value = info[key] {
                    payload[key] = value
                }
            }
            payload["accountId"] = String(context.account.id.int64)
            self.dispatch(event: "message", payload: payload)
        })
        observers.append(center.addObserver(forName: NSNotification.Name("aorusgram.willDeleteMessage"), object: nil, queue: nil) { [weak self] note in
            guard let self, let info = note.userInfo, let context = self.currentContext(),
                  let eventAccountPath = info["accountPath"] as? String,
                  eventAccountPath == context.account.postbox.mediaBox.basePath,
                  let peerId = info["peerId"] as? NSNumber,
                  let msgId = info["msgId"] as? NSNumber,
                  let msgNs = info["msgNs"] as? NSNumber else { return }
            self.dispatch(event: "messageDeleted", payload: [
                "accountId": String(context.account.id.int64),
                "peerId": String(peerId.int64Value),
                "msgId": msgId,
                "msgNs": msgNs,
            ])
        })
        observers.append(center.addObserver(forName: NSNotification.Name("aorusgram.willEditMessage"), object: nil, queue: nil) { [weak self] note in
            guard let self, let info = note.userInfo, let context = self.currentContext(),
                  let eventAccountPath = info["accountPath"] as? String,
                  eventAccountPath == context.account.postbox.mediaBox.basePath,
                  let peerId = info["peerId"] as? NSNumber,
                  let msgId = info["msgId"] as? NSNumber,
                  let msgNs = info["msgNs"] as? NSNumber else { return }
            var payload: [String: Any] = [
                "accountId": String(context.account.id.int64),
                "peerId": String(peerId.int64Value),
                "msgId": msgId,
                "msgNs": msgNs,
            ]
            if let original = info["originalText"] as? String { payload["originalText"] = String(original.prefix(32_768)) }
            if let updated = info["newText"] as? String { payload["text"] = String(updated.prefix(32_768)) }
            if let date = info["date"] as? NSNumber { payload["date"] = date }
            self.dispatch(event: "messageEdited", payload: payload)
        })
        observers.append(center.addObserver(forName: UIApplication.willEnterForegroundNotification, object: nil, queue: nil) { [weak self] _ in
            self?.dispatch(event: "foreground", payload: [:])
        })
        observers.append(center.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: nil) { [weak self] _ in
            self?.dispatch(event: "background", payload: [:])
        })
        observers.append(center.addObserver(forName: .aorusSettingsChanged, object: nil, queue: nil) { [weak self] _ in
            self?.dispatch(event: "appSettingsChanged", payload: [:])
        })
        observers.append(center.addObserver(forName: AorusConnectionPreferences.didChangeNotification, object: nil, queue: nil) { [weak self] _ in
            self?.dispatch(event: "connectionChanged", payload: [:])
        })
        // The chat on screen. These three are posted from the chat controller itself, on the
        // main thread, and carry only what `aorus.chat.current()` would have returned.
        observers.append(center.addObserver(forName: AorusPluginChatBridge.openedNotification, object: nil, queue: .main) { [weak self] note in
            self?.dispatch(event: "chatOpened", payload: note.userInfo as? [String: Any] ?? [:])
        })
        observers.append(center.addObserver(forName: AorusPluginChatBridge.closedNotification, object: nil, queue: .main) { [weak self] note in
            self?.dispatch(event: "chatClosed", payload: note.userInfo as? [String: Any] ?? [:])
        })
        observers.append(center.addObserver(forName: AorusPluginChatBridge.overlayTappedNotification, object: nil, queue: .main) { [weak self] note in
            guard let info = note.userInfo,
                  let pluginId = info["pluginId"] as? String,
                  let overlayId = info["overlayId"] as? String else { return }
            var payload: [String: Any] = [:]
            if let peerId = info["peerId"] as? String { payload["peerId"] = peerId }
            self?.dispatchOverlayAction(pluginId: pluginId, overlayId: overlayId, payload: payload)
        })
        observers.append(center.addObserver(forName: AorusPluginChatBridge.inputChangedNotification, object: nil, queue: .main) { [weak self] note in
            guard let info = note.userInfo, let text = info["text"] as? String else { return }
            var payload: [String: Any] = [
                "text": String(text.prefix(32_768)),
                "source": (info["source"] as? String) ?? "user",
            ]
            if let peerId = info["peerId"] as? String { payload["peerId"] = peerId }
            self?.dispatch(event: "inputChanged", payload: payload)
        })
    }

    private func dispatch(event: String, payload: [String: Any]) {
        lock.lock(); let active = Array(sandboxes.values); lock.unlock()
        active.forEach { $0.dispatch(event: event, payload: payload) }
    }
}

/// One AorusAI turn a plugin asked for, across as many rounds as the agent needs.
///
/// A turn is not one stream. The backend ends the stream on `awaiting_tool` and
/// `awaiting_permission`, and the next round is a fresh request carrying
/// `aorus_tool_results` — which is why this is an object and not a pile of locals inside
/// one call. It used to be the latter, so a turn that stopped to ask a question had nowhere
/// to be answered, and the plugin was handed an error telling somebody to go and continue
/// the conversation in a different screen.
final class AorusPluginAITurn {
    private unowned let host: AorusPluginTelegramHost
    let pluginId: String
    private let messages: [AorusAIAgentPayload.Message]
    let threadId: String
    private let onEvent: ([String: Any]) -> Void
    private let completion: (Result<[String: Any], Error>) -> Void

    private let lock = NSLock()
    private var toolResults: [AorusAIToolResult] = []
    private var text = ""
    private var artifacts: [AorusAIArtifact] = []
    private var finished = false
    private var settled = false
    private var settlementCallbacks: [() -> Void] = []
    private var rounds = 0
    private var roundClosed = false
    private var needsContinuation = false
    /// What the agent is waiting to be told, or nothing if it is not waiting.
    private var pending: (requestId: String, tool: String, username: String?, limit: Int?)?

    /// A turn that keeps asking is a turn that never ends. The full chat stops at the same
    /// number for the same reason.
    private static let maximumRounds = 6

    // fileprivate because the host is: an internal initializer cannot take a private type,
    // and the only place a turn is made is the host itself, in this file.
    fileprivate init(
        host: AorusPluginTelegramHost,
        pluginId: String,
        messages: [AorusAIAgentPayload.Message],
        threadId: String,
        onEvent: @escaping ([String: Any]) -> Void,
        completion: @escaping (Result<[String: Any], Error>) -> Void
    ) {
        self.host = host
        self.pluginId = pluginId
        self.messages = messages
        self.threadId = threadId
        self.onEvent = onEvent
        self.completion = completion
    }

    var pendingRequestId: String? {
        lock.lock(); defer { lock.unlock() }
        return pending?.requestId
    }

    func finish(_ result: Result<[String: Any], Error>, onSettled: (() -> Void)? = nil) {
        lock.lock()
        if let onSettled, !settled { settlementCallbacks.append(onSettled) }
        guard !finished else {
            let alreadySettled = settled
            lock.unlock()
            if alreadySettled { onSettled?() }
            return
        }
        finished = true
        lock.unlock()
        host.finishAITurn(self, result: result) { [self] result in
            lock.lock()
            settled = true
            let callbacks = settlementCallbacks
            settlementCallbacks = []
            lock.unlock()
            completion(result)
            callbacks.forEach { $0() }
        }
    }

    private func succeed() {
        lock.lock()
        let finalText = text
        let finalArtifacts = artifacts
        lock.unlock()
        host.rememberArtifacts(finalArtifacts, pluginId: pluginId)
        finish(.success([
            "text": finalText,
            "artifacts": finalArtifacts.map {
                ["id": $0.artifactId, "filename": $0.filename, "mime": $0.mime, "size": $0.size, "format": $0.format]
            },
        ]))
    }

    /// The plugin's answer, turned into the one thing the backend reads.
    ///
    /// `allow` and `deny` differ only in the `denied` flag: the agent is told it was refused
    /// rather than left waiting, which is what lets it answer around the refusal instead of
    /// stopping. `resolve` carries a result the plugin produced itself.
    @discardableResult
    func answer(requestId: String, action: String, options: [String: Any]) -> Bool {
        lock.lock()
        guard let pending, pending.requestId == requestId, !finished else { lock.unlock(); return false }
        self.pending = nil
        let arguments = AorusAIToolResult.Arguments(
            username: (options["username"] as? String) ?? pending.username,
            limit: (options["limit"] as? NSNumber)?.intValue ?? pending.limit,
            fromDate: (options["from"] as? NSNumber)?.int64Value,
            toDate: (options["to"] as? NSNumber)?.int64Value
        )
        let denied = action == "deny"
        var value: AorusAIJSONValue?
        if let result = options["result"], !denied {
            value = AorusAIJSONValue(any: result, depth: 0)
        }
        toolResults.append(AorusAIToolResult(
            tool: pending.tool,
            requestId: pending.requestId,
            ok: !denied,
            denied: denied,
            arguments: arguments,
            result: value
        ))
        let canContinue = roundClosed
        if canContinue { roundClosed = false }
        lock.unlock()
        if canContinue { dispatch() }
        return true
    }

    /// One round: the same conversation, plus everything the plugin has answered so far.
    func dispatch() {
        lock.lock()
        guard !finished else { lock.unlock(); return }
        rounds += 1
        guard rounds <= Self.maximumRounds else {
            lock.unlock()
            finish(.failure(AorusPluginRequestError("AorusAI asked for too many rounds")))
            return
        }
        let round = rounds
        roundClosed = false
        needsContinuation = false
        let payload = AorusAIAgentPayload(messages: messages, toolResults: toolResults, threadId: threadId)
        lock.unlock()

        let handle = AorusAIClient.shared.start(payload: payload, event: { [weak self] event, _ in
            self?.receive(event, round: round)
        }, completion: { [weak self] result in
            guard let self, self.isCurrentRound(round) else { return }
            switch result {
            case .success:
                self.lock.lock()
                guard !self.finished && self.rounds == round else { self.lock.unlock(); return }
                self.roundClosed = true
                let waiting = self.needsContinuation
                let answered = self.pending == nil
                if waiting && answered { self.roundClosed = false }
                self.lock.unlock()
                if waiting {
                    if answered { self.dispatch() }
                } else {
                    self.succeed()
                }
            case let .failure(error):
                if case let .turnInProgress(turnId, _) = error { self.host.noteAITurnId(turnId, turn: self) }
                self.finish(.failure(error))
            }
        })
        guard let handle else {
            finish(.failure(AorusPluginRequestError("AorusAI is unavailable")))
            return
        }
        host.adoptAIStream(handle, turn: self, round: round)
    }

    fileprivate func isCurrentRound(_ round: Int) -> Bool {
        lock.lock(); defer { lock.unlock() }
        return !finished && rounds == round
    }

    private func receive(_ event: AorusAIEvent, round: Int) {
        guard isCurrentRound(round) else { return }
        switch event {
        case let .agentStarted(turnId, _):
            host.noteAITurnId(turnId, turn: self)
            onEvent(["type": "agent.start"])
        case let .responseDelta(delta):
            onEvent(["type": "response.delta", "text": delta])
            lock.lock()
            let room = max(0, AorusAIRequestLimits.responseCharacters - text.count)
            if room > 0 { text.append(room >= delta.count ? delta : String(delta.prefix(room))) }
            lock.unlock()
        case let .completion(value, ready):
            lock.lock()
            if let value, !value.isEmpty { text = String(value.prefix(AorusAIRequestLimits.responseCharacters)) }
            for artifact in ready where !artifacts.contains(where: { $0.artifactId == artifact.artifactId }) {
                if artifacts.count < AorusAIRequestLimits.responseArtifactCount { artifacts.append(artifact) }
            }
            lock.unlock()
        case let .artifactReady(artifact):
            onEvent(["type": "artifact.ready", "filename": artifact.filename, "format": artifact.format, "size": artifact.size, "id": artifact.artifactId])
            lock.lock()
            if artifacts.count < AorusAIRequestLimits.responseArtifactCount,
               !artifacts.contains(where: { $0.artifactId == artifact.artifactId }) { artifacts.append(artifact) }
            lock.unlock()
        case let .status(label, progress):
            var value: [String: Any] = [
                "type": "status",
                "label": aorusAITimelineText(key: label.key, params: label.params, fallback: label.text),
            ]
            if let key = label.key { value["key"] = key }
            if let progress { value["progress"] = progress }
            onEvent(value)
        case let .buildPhase(phase, label, attempt):
            onEvent(["type": "build.phase", "phase": phase, "label": label, "attempt": attempt])
        case let .reasoningSummary(summary):
            onEvent([
                "type": "reasoning.summary",
                "summary": aorusAITimelineText(key: summary.key, params: summary.params, fallback: summary.text),
            ])
        case .responseStarted:
            onEvent(["type": "response.start"])
        case .responseDone:
            onEvent(["type": "response.done"])
        case let .toolRequest(request):
            lock.lock()
            needsContinuation = true
            pending = (request.requestId, request.tool, request.username, request.limit)
            lock.unlock()
            var value: [String: Any] = [
                "type": "ai.tool",
                "requestId": request.requestId,
                "tool": request.tool,
                "needsApproval": NSNumber(value: request.requiresUserApproval),
            ]
            if let label = request.label { value["label"] = label }
            if let username = request.username { value["username"] = username }
            if let limit = request.limit { value["limit"] = NSNumber(value: limit) }
            onEvent(value)
        case let .permissionRequest(request):
            lock.lock()
            needsContinuation = true
            pending = (request.requestId, request.tool, request.username, nil)
            lock.unlock()
            var value: [String: Any] = [
                "type": "ai.permission",
                "requestId": request.requestId,
                "tool": request.tool,
                "allowCancel": NSNumber(value: request.allowCancel),
                // The localized sentence, built the way the chat builds it, so a plugin
                // drawing its own prompt shows the words somebody would have read anyway.
                "title": aorusAITimelineText(key: request.titleKey, params: request.params, fallback: request.title ?? ""),
                "text": aorusAITimelineText(key: request.textKey, params: request.params, fallback: request.text ?? ""),
                "options": request.options.map { option -> [String: Any] in
                    var item: [String: Any] = ["id": option.id, "label": option.label]
                    if let limit = option.limit { item["limit"] = NSNumber(value: limit) }
                    if let mode = option.mode { item["mode"] = mode }
                    return item
                },
            ]
            if let username = request.username { value["username"] = username }
            onEvent(value)
        case let .done(ok, state):
            lock.lock()
            let waiting = needsContinuation
            lock.unlock()
            var value: [String: Any] = ["type": "done", "ok": ok, "waiting": ok && waiting]
            if let state { value["state"] = state }
            onEvent(value)
            if ok && waiting { return }
            if ok && (state == AorusAIAgentState.awaitingTool || state == AorusAIAgentState.awaitingPermission) {
                finish(.failure(AorusPluginRequestError("AorusAI ended without a request to answer")))
                return
            }
            if ok {
                succeed()
            } else {
                finish(.failure(AorusPluginRequestError("AorusAI could not complete the request")))
            }
        case let .quota(quota):
            finish(.failure(AorusAIClientError.quota(quota)))
        default:
            break
        }
    }
}

private final class AorusPluginTelegramHost: AorusPluginHostServices {
    private let contextLock = NSLock()
    private var currentContext: AccountContext
    /// The account the plugins act on: the one on screen. It changes with the account, under
    /// plugins that keep running across the change.
    private var context: AccountContext {
        contextLock.lock()
        defer { contextLock.unlock() }
        return currentContext
    }
    private weak var manager: AorusPluginRuntimeManager?
    private let aiLock = NSLock()
    /// Held while the document picker is on screen: UIKit keeps only a weak delegate.
    fileprivate var filePicker: AorusPluginFilePickerDelegate?
    private var aiStreams: [String: AorusAIStreamHandle] = [:]
    private var aiArtifacts: [String: [String: AorusAIArtifact]] = [:]
    private var aiTurnIds: [String: String] = [:]
    /// The exact live turn, retained from reservation through server acknowledgement.
    private var aiPending: [String: AorusPluginAITurn] = [:]

    init(context: AccountContext, manager: AorusPluginRuntimeManager) {
        self.currentContext = context
        self.manager = manager
        AorusPluginMTProto.shared.bind(accountId: context.account.id.int64)
    }

    /// `accounts.switchTo` calls waiting for their account to be the one on screen, by token.
    private struct PendingSwitch {
        let accountId: AccountRecordId
        let completion: (Result<Void, Error>) -> Void
    }
    private var pendingSwitches: [String: PendingSwitch] = [:]

    /// The account on screen changed; what the plugins do from now on is done on the new one.
    func rebind(context: AccountContext) {
        contextLock.lock()
        let accountChanged = currentContext.account.id != context.account.id
        currentContext = context
        let arrived = pendingSwitches.filter { $0.value.accountId == context.account.id }
        arrived.keys.forEach { pendingSwitches[$0] = nil }
        contextLock.unlock()
        if accountChanged { clearAIStateForAccountChange() }
        AorusPluginMTProto.shared.bind(accountId: context.account.id.int64)
        arrived.values.forEach { $0.completion(.success(())) }
    }

    var pluginExecutionAllowed: Bool { AorusPluginEntitlement.isAllowed }

    private func clearAIStateForAccountChange() {
        aiLock.lock()
        let ids = Set(aiPending.keys).union(aiArtifacts.keys)
        aiLock.unlock()
        ids.forEach { clearPluginState($0) }
    }

    func clearPluginState(_ pluginId: String) {
        AorusPluginMTProto.shared.cancelAll(pluginId: pluginId)
        aiLock.lock()
        let stream = aiStreams.removeValue(forKey: pluginId)
        let turnId = aiTurnIds.removeValue(forKey: pluginId)
        let turn = aiPending.removeValue(forKey: pluginId)
        aiArtifacts[pluginId] = nil
        aiLock.unlock()
        stream?.cancelTransport()
        turn?.finish(.failure(AorusAIClientError.cancelled))
        if let turnId {
            AorusAIClient.shared.cancelTurn(turnId) { _ in
                if let turn { AorusAIClient.shared.ackTurn(threadId: turn.threadId, turnId: turnId) { _ in } }
            }
        }
    }

    func pluginLog(_ pluginId: String, level: AorusPluginLogEntry.Level, text: String) {}

    func pluginStorageChanged(_ pluginId: String, values: [String: AorusPluginJSONValue]) {
        guard pluginExecutionAllowed else { return }
        try? AorusPluginStore.shared.setStorage(values, for: pluginId)
    }

    func pluginSettingsSchemaChanged(_ pluginId: String, fields: [AorusPluginSettingField]) {
        guard pluginExecutionAllowed else { return }
        manager?.setSchema(Array(fields.prefix(64)), id: pluginId)
    }

    func pluginSettingsChanged(_ pluginId: String, values: [String: AorusPluginJSONValue]) {
        guard pluginExecutionAllowed else { return }
        try? AorusPluginStore.shared.setSettings(values, for: pluginId)
        manager?.publishSettingsChanged(pluginId)
    }

    func pluginPagesChanged(_ pluginId: String, pages: [AorusPluginUIPage]) {
        guard manager?.isPermissionGranted(.customUI, pluginId: pluginId) == true else { return }
        let containsLink = pages.contains { page in
            page.sections.contains { section in section.rows.contains { $0.kind == .link } }
        }
        if containsLink, manager?.isPermissionGranted(.inAppBrowser, pluginId: pluginId) != true { return }
        manager?.setPages(pages, id: pluginId)
    }

    func pluginSettingsShortcutsChanged(_ pluginId: String, shortcuts: [AorusPluginSettingsShortcut]) {
        guard manager?.isPermissionGranted(.settingsIntegration, pluginId: pluginId) == true else { return }
        if shortcuts.contains(where: { $0.url != nil }), manager?.isPermissionGranted(.inAppBrowser, pluginId: pluginId) != true { return }
        manager?.setSettingsShortcuts(shortcuts, id: pluginId)
    }

    func pluginContextActionsChanged(_ pluginId: String, actions: [AorusPluginContextAction]) {
        guard manager?.isPermissionGranted(.contextMenu, pluginId: pluginId) == true else { return }
        manager?.setContextActions(actions, id: pluginId)
    }

    func pluginOverlaysChanged(_ pluginId: String, overlays: [AorusPluginOverlay]) {
        guard manager?.isPermissionGranted(.customUI, pluginId: pluginId) == true else { return }
        manager?.setOverlays(overlays, id: pluginId)
    }

    func pluginOpenPage(_ pluginId: String, pageId: String, style: String, completion: @escaping (Result<Void, Error>) -> Void) {
        guard manager?.isPermissionGranted(.customUI, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Custom UI permission is not granted")))
            return
        }
        DispatchQueue.main.async {
            guard let page = self.manager?.page(pluginId: pluginId, pageId: pageId) else {
                completion(.failure(AorusPluginRequestError("Plugin page is not available")))
                return
            }
            let controller = AorusPluginPageController(context: self.context, pluginId: pluginId, page: page)
            // All three styles go onto Telegram's own navigation stack. A Display
            // `ViewController` is laid out by `containerLayoutUpdated`, which only Telegram's
            // containers call — inside a plain `UINavigationController` presented by UIKit it
            // is never called at all and the page comes up blank. `navigationPresentation`
            // is what makes the same stack render a controller as a card or full screen.
            guard let navigation = self.topNavigationController() else {
                completion(.failure(AorusPluginRequestError("Navigation is unavailable")))
                return
            }
            switch style {
            case "sheet":
                controller.navigationPresentation = .modal
                controller.installModalCloseButton()
            case "fullScreen":
                controller.navigationPresentation = .flatModal
                controller.installModalCloseButton()
            default:
                break
            }
            navigation.pushViewController(controller)
            completion(.success(()))
        }
    }

    func pluginOpenURL(_ pluginId: String, url: String, completion: @escaping (Result<Void, Error>) -> Void) {
        if let screen = AorusPluginScreen.fromLink(url) {
            pluginOpenScreen(pluginId, screen: screen, style: "push", completion: completion)
            return
        }
        guard manager?.isPermissionGranted(.inAppBrowser, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("In-app browser permission is not granted")))
            return
        }
        guard let parsed = URL(string: url), let scheme = parsed.scheme?.lowercased(),
              let host = parsed.host, (scheme == "http" || scheme == "https"),
              !AorusPluginSandbox.isBlocked(host: host) else {
            completion(.failure(AorusPluginRequestError("URL is not available to plugins")))
            return
        }
        // No DNS pre-check here, on purpose. It exists to stop a plugin reaching something
        // on the local network *and reading the answer*, which is what `http.fetch` does.
        // Opening a page hands it to the person; nothing comes back to the plugin. What the
        // check did do was block on `getaddrinfo` before a link someone had just tapped — on
        // a device whose traffic goes through this app's own tunnel, which is exactly when it
        // fails. A guard that protects nothing and stops the button from working is not a
        // guard. The scheme and the blocklist above still refuse tg://, file://, loopback,
        // private ranges and the control plane, and the page itself goes on refusing them
        // for every navigation after the first.
        DispatchQueue.main.async { [self] in
            guard self.pluginExecutionAllowed,
                  let navigation = self.topNavigationController() else {
                completion(.failure(AorusPluginRequestError("Navigation is unavailable")))
                return
            }
            let presentationData = self.context.sharedContext.currentPresentationData.with { $0 }
            let openInTelegram: (URL) -> Void = { [weak self, weak navigation] link in
                guard let self, let navigation else { return }
                let presentationData = self.context.sharedContext.currentPresentationData.with { $0 }
                self.context.sharedContext.openExternalUrl(
                    context: self.context,
                    urlContext: .generic,
                    url: link.absoluteString,
                    forceExternal: false,
                    presentationData: presentationData,
                    navigationController: navigation,
                    dismissInput: {}
                )
            }
            // A Telegram link is a chat, a channel or a bot, not a page, and goes where
            // Telegram sends it. Everything else opens as a page of the app: Telegram's own
            // resolver would hand it to Safari whenever the person's link setting says so,
            // and a plugin's page is part of the plugin, not a link out of the app.
            if AorusPluginWebPageController.isTelegramLink(parsed) {
                openInTelegram(parsed)
            } else {
                let page = AorusPluginWebPageController(presentationData: presentationData, url: parsed, openTelegramLink: openInTelegram)
                navigation.pushViewController(page)
            }
            completion(.success(()))
        }
    }

    func pluginOpenTelegramLink(_ pluginId: String, url: String, completion: @escaping (Result<Void, Error>) -> Void) {
        guard manager?.isPermissionGranted(.openChats, pluginId: pluginId) == true,
              let parsed = URL(string: url), let scheme = parsed.scheme?.lowercased() else {
            completion(.failure(AorusPluginRequestError("Telegram link is not available")))
            return
        }
        let allowed: Bool
        if scheme == "tg" {
            allowed = parsed.host != nil
        } else if scheme == "https", let host = parsed.host?.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: ".")) {
            allowed = host == "t.me" || host == "telegram.me" || host == "telegram.dog"
        } else {
            allowed = false
        }
        guard allowed else {
            completion(.failure(AorusPluginRequestError("Only Telegram links are allowed")))
            return
        }
        DispatchQueue.main.async {
            guard self.pluginExecutionAllowed,
                  let navigation = self.topNavigationController() else {
                completion(.failure(AorusPluginRequestError("Navigation is unavailable")))
                return
            }
            let presentationData = self.context.sharedContext.currentPresentationData.with { $0 }
            self.context.sharedContext.openExternalUrl(
                context: self.context,
                urlContext: .generic,
                url: parsed.absoluteString,
                forceExternal: false,
                presentationData: presentationData,
                navigationController: navigation,
                dismissInput: {}
            )
            completion(.success(()))
        }
    }

    func pluginAIAsk(_ pluginId: String, prompt: String, history: [[String: String]], threadId: String?, event onEvent: @escaping ([String: Any]) -> Void, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.artificialIntelligence, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("AorusAI is unavailable")))
            return
        }
        var messages = history.compactMap { item -> AorusAIAgentPayload.Message? in
            guard let role = item["role"], let content = item["content"], ["user", "assistant"].contains(role) else { return nil }
            return AorusAIAgentPayload.Message(role: role, content: content)
        }
        messages.append(AorusAIAgentPayload.Message(role: "user", content: prompt))
        let turn = AorusPluginAITurn(
            host: self,
            pluginId: pluginId,
            messages: messages,
            threadId: threadId ?? UUID().uuidString,
            onEvent: onEvent,
            completion: completion
        )
        aiLock.lock()
        guard aiPending[pluginId] == nil else {
            aiLock.unlock()
            completion(.failure(AorusPluginRequestError("This plugin already has an AorusAI request in progress")))
            return
        }
        aiPending[pluginId] = turn
        aiLock.unlock()
        turn.dispatch()
    }

    /// The agent asked something and the plugin has answered.
    ///
    /// One call for all three answers, because they are the same thing to the backend: a
    /// `aorus_tool_results` entry saying what happened, and another round of the turn.
    func pluginAIAnswer(_ pluginId: String, requestId: String, action: String, options: [String: Any], completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.artificialIntelligence, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("AorusAI is unavailable")))
            return
        }
        aiLock.lock()
        let turn = aiPending[pluginId]
        aiLock.unlock()
        guard let turn, turn.answer(requestId: requestId, action: action, options: options) else {
            completion(.failure(AorusPluginRequestError("There is no AorusAI request waiting for an answer")))
            return
        }
        completion(.success(["ok": NSNumber(value: true)]))
    }

    func pluginAICancel(_ pluginId: String, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.artificialIntelligence, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("AorusAI is unavailable")))
            return
        }
        aiLock.lock(); let turn = aiPending[pluginId]; aiLock.unlock()
        guard let turn else { completion(.success(["cancelled": NSNumber(value: false)])); return }
        turn.finish(.failure(AorusAIClientError.cancelled), onSettled: {
            completion(.success(["cancelled": NSNumber(value: true)]))
        })
    }

    func pluginAIOpenArtifact(_ pluginId: String, artifactId: String, completion: @escaping (Result<Void, Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.artificialIntelligence, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("AorusAI is unavailable")))
            return
        }
        aiLock.lock(); let artifact = aiArtifacts[pluginId]?[artifactId]; aiLock.unlock()
        guard let artifact else {
            completion(.failure(AorusPluginRequestError("Artifact is not available to this plugin")))
            return
        }
        _ = AorusAIClient.shared.downloadArtifact(artifact) { result in
            switch result {
            case let .success(url):
                DispatchQueue.main.async {
                    guard let presenter = self.topController() else {
                        completion(.failure(AorusPluginRequestError("Preview is unavailable")))
                        return
                    }
                    let preview = AorusPluginArtifactPreviewController(url: url)
                    presenter.present(preview, animated: true)
                    completion(.success(()))
                }
            case let .failure(error):
                completion(.failure(error))
            }
        }
    }

    func pluginAppFeatures(_ pluginId: String, completion: @escaping (Result<[[String: Any]], Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.appCustomization, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("App customization is unavailable")))
            return
        }
        DispatchQueue.main.async {
            guard AorusPluginEntitlement.isAllowed else {
                completion(.failure(AorusPluginRequestError("App customization is unavailable")))
                return
            }
            completion(.success(AorusPluginFeatureBroker.snapshot()))
        }
    }

    func pluginSetAppFeature(_ pluginId: String, featureId: String, value: Any, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.appCustomization, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("App customization is unavailable")))
            return
        }
        DispatchQueue.main.async {
            guard AorusPluginEntitlement.isAllowed else {
                completion(.failure(AorusPluginRequestError("App customization is unavailable")))
                return
            }
            completion(AorusPluginFeatureBroker.set(featureId, value: value))
        }
    }

    func pluginProxyStatus(_ pluginId: String, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.connectionControl, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Connection control is unavailable")))
            return
        }
        completion(.success(AorusPluginProxyBroker.snapshot()))
    }

    func pluginSetProxyPreference(_ pluginId: String, key: String, value: Bool, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.connectionControl, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Connection control is unavailable")))
            return
        }
        switch key {
        case "enabled":
            AorusConnectionPreferences.shared.setBypassEnabled(value)
        case "stableCalls":
            AorusConnectionPreferences.shared.setStableCallsEnabled(value)
        default:
            completion(.failure(AorusPluginRequestError("Unsupported proxy preference")))
            return
        }
        completion(.success(AorusPluginProxyBroker.snapshot()))
    }

    func pluginRefreshProxy(_ pluginId: String, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.connectionControl, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Connection control is unavailable")))
            return
        }
        AorusProxyManager.shared.refresh(force: true) { _ in
            guard AorusPluginEntitlement.isAllowed else {
                completion(.failure(AorusPluginRequestError("Connection control is unavailable")))
                return
            }
            completion(.success(AorusPluginProxyBroker.snapshot()))
        }
    }

    func pluginTelegramProxyStatus(_ pluginId: String, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.telegramProxy, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Telegram proxy permission is not granted")))
            return
        }
        readTelegramProxySettings { settings in
            completion(.success(self.telegramProxySnapshot(settings)))
        }
    }

    func pluginSetTelegramProxyEnabled(_ pluginId: String, enabled: Bool, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guardTelegramProxyMutation(pluginId, completion: completion) { settings in
            guard !enabled || settings.activeServer != nil else {
                return .failure(AorusPluginRequestError("Select a Telegram proxy before enabling it"))
            }
            var updated = settings
            updated.enabled = enabled
            return .success(updated)
        }
    }

    func pluginSetTelegramProxyUseForCalls(_ pluginId: String, enabled: Bool, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guardTelegramProxyMutation(pluginId, completion: completion) { settings in
            var updated = settings
            updated.useForCalls = enabled
            return .success(updated)
        }
    }

    func pluginAddTelegramProxy(_ pluginId: String, type: String, host: String, port: Int32, username: String?, password: String?, secret: String?, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        var normalizedHost = host.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !normalizedHost.isEmpty, normalizedHost.count <= (type == "web" ? 2_048 : 253), port > 0 else {
            completion(.failure(AorusPluginRequestError("Invalid Telegram proxy address")))
            return
        }
        let connection: ProxyServerConnection
        switch type {
        case "socks5":
            guard (username?.count ?? 0) <= 256, (password?.count ?? 0) <= 256 else {
                completion(.failure(AorusPluginRequestError("Telegram proxy credentials are too long")))
                return
            }
            connection = .socks5(username: username?.isEmpty == true ? nil : username, password: password?.isEmpty == true ? nil : password)
        case "mtp":
            guard let value = secret, let decoded = decodeTelegramProxySecret(value) else {
                completion(.failure(AorusPluginRequestError("MTProto proxy secret must be valid hex or base64")))
                return
            }
            connection = .mtp(secret: decoded)
        case "web":
            guard let value = secret, let server = makeWebProxySettings(address: normalizedHost, secret: value) else {
                completion(.failure(AorusPluginRequestError("Invalid WEB proxy address or secret")))
                return
            }
            normalizedHost = server.host
            connection = server.connection
        default:
            completion(.failure(AorusPluginRequestError("Unsupported Telegram proxy type")))
            return
        }
        let server = ProxyServerSettings(host: normalizedHost, port: port, connection: connection)
        guardTelegramProxyMutation(pluginId, completion: completion) { settings in
            var updated = settings
            if let existing = updated.servers.firstIndex(of: server) {
                updated.activeServer = updated.servers[existing]
            } else {
                guard updated.servers.count < 64 else {
                    return .failure(AorusPluginRequestError("Telegram proxy limit reached"))
                }
                updated.servers.append(server)
                updated.activeServer = server
            }
            return .success(updated)
        }
    }

    func pluginRemoveTelegramProxy(_ pluginId: String, index: Int, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guardTelegramProxyMutation(pluginId, completion: completion) { settings in
            guard settings.servers.indices.contains(index) else {
                return .failure(AorusPluginRequestError("Telegram proxy is not available"))
            }
            var updated = settings
            let removed = updated.servers.remove(at: index)
            if updated.activeServer == removed {
                updated.activeServer = nil
                updated.enabled = false
            }
            return .success(updated)
        }
    }

    func pluginSelectTelegramProxy(_ pluginId: String, index: Int?, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guardTelegramProxyMutation(pluginId, completion: completion) { settings in
            var updated = settings
            if let index {
                guard settings.servers.indices.contains(index) else {
                    return .failure(AorusPluginRequestError("Telegram proxy is not available"))
                }
                updated.activeServer = settings.servers[index]
            } else {
                updated.activeServer = nil
                updated.enabled = false
            }
            return .success(updated)
        }
    }

    private func guardTelegramProxyMutation(_ pluginId: String, completion: @escaping (Result<[String: Any], Error>) -> Void, update: @escaping (ProxySettings) -> Result<ProxySettings, Error>) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.telegramProxy, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Telegram proxy permission is not granted")))
            return
        }
        readTelegramProxySettings { current in
            guard AorusPluginEntitlement.isAllowed,
                  self.manager?.isPermissionGranted(.telegramProxy, pluginId: pluginId) == true else {
                completion(.failure(AorusPluginRequestError("Telegram proxy permission is not granted")))
                return
            }
            switch update(current) {
            case let .failure(error):
                completion(.failure(error))
            case let .success(updated):
                let _ = (updateProxySettingsInteractively(accountManager: self.context.sharedContext.accountManager, { _ in updated }) |> take(1)).start(next: { _ in
                    completion(.success(self.telegramProxySnapshot(updated)))
                })
            }
        }
    }

    private func readTelegramProxySettings(_ completion: @escaping (ProxySettings) -> Void) {
        let _ = (context.sharedContext.accountManager.sharedData(keys: [SharedDataKeys.proxySettings]) |> take(1)).start(next: { data in
            completion(data.entries[SharedDataKeys.proxySettings]?.get(ProxySettings.self) ?? .defaultSettings)
        })
    }

    private func telegramProxySnapshot(_ settings: ProxySettings) -> [String: Any] {
        let servers: [[String: Any]] = settings.servers.enumerated().map { index, server in
            let type: String
            let hasCredentials: Bool
            switch server.connection {
            case let .socks5(username, password):
                type = "socks5"
                hasCredentials = !(username ?? "").isEmpty || !(password ?? "").isEmpty
            case .mtp:
                type = "mtp"
                hasCredentials = true
            case .web:
                type = "web"
                hasCredentials = true
            }
            return [
                "index": NSNumber(value: index),
                "host": server.webProxyAddress ?? server.host,
                "port": NSNumber(value: server.port),
                "type": type,
                "active": NSNumber(value: server == settings.activeServer),
                "hasCredentials": NSNumber(value: hasCredentials),
            ]
        }
        return [
            "enabled": NSNumber(value: settings.enabled),
            "useForCalls": NSNumber(value: settings.useForCalls),
            "servers": servers,
        ]
    }

    private func decodeTelegramProxySecret(_ value: String) -> Data? {
        let compact = value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !compact.isEmpty, compact.count <= 1_024 else { return nil }
        if compact.count.isMultiple(of: 2), compact.allSatisfy({ $0.isHexDigit }) {
            var result = Data()
            result.reserveCapacity(compact.count / 2)
            var index = compact.startIndex
            while index < compact.endIndex {
                let next = compact.index(index, offsetBy: 2)
                guard let byte = UInt8(compact[index..<next], radix: 16) else { return nil }
                result.append(byte)
                index = next
            }
            return (16...512).contains(result.count) ? result : nil
        }
        guard let result = Data(base64Encoded: compact), (16...512).contains(result.count) else { return nil }
        return result
    }

    fileprivate func rememberArtifacts(_ artifacts: [AorusAIArtifact], pluginId: String) {
        aiLock.lock()
        var known = aiArtifacts[pluginId] ?? [:]
        for artifact in artifacts.prefix(AorusAIRequestLimits.responseArtifactCount) {
            known[artifact.artifactId] = artifact
        }
        aiArtifacts[pluginId] = known
        aiLock.unlock()
    }

    // MARK: - What a turn needs from the host

    /// The stream for this round. A turn that was cancelled while the round was starting is
    /// not adopted: it is ended, and the stream with it.
    fileprivate func adoptAIStream(_ handle: AorusAIStreamHandle, turn: AorusPluginAITurn, round: Int) {
        guard turn.isCurrentRound(round) else { handle.cancelTransport(); return }
        aiLock.lock()
        let live = aiPending[turn.pluginId] === turn
        if live {
            aiStreams[turn.pluginId] = handle
        }
        aiLock.unlock()
        if !live {
            handle.cancelTransport()
            turn.finish(.failure(AorusPluginRequestError("The AorusAI request was cancelled")))
        }
    }

    fileprivate func noteAITurnId(_ turnId: String, turn: AorusPluginAITurn) {
        aiLock.lock()
        let active = aiPending[turn.pluginId] === turn
        if active { aiTurnIds[turn.pluginId] = turnId }
        aiLock.unlock()
        if !active { AorusAIClient.shared.cancelTurn(turnId) { _ in } }
    }

    fileprivate func finishAITurn(_ turn: AorusPluginAITurn, result: Result<[String: Any], Error>, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        aiLock.lock()
        let active = aiPending[turn.pluginId] === turn
        let stream = active ? aiStreams.removeValue(forKey: turn.pluginId) : nil
        let turnId = active ? aiTurnIds.removeValue(forKey: turn.pluginId) : nil
        aiLock.unlock()
        stream?.cancelTransport()
        let complete = { [weak self] in
            if let self {
                self.aiLock.lock()
                if self.aiPending[turn.pluginId] === turn { self.aiPending[turn.pluginId] = nil }
                self.aiLock.unlock()
            }
            completion(result)
        }
        guard let turnId else { complete(); return }
        switch result {
        case .success:
            // The next ask must be sent after ack: the server retains a terminal turn
            // until its consumer confirms it. Only the server-issued id is acknowledged.
            AorusAIClient.shared.ackTurn(threadId: turn.threadId, turnId: turnId) { _ in complete() }
        case .failure:
            AorusAIClient.shared.cancelTurn(turnId) { _ in
                AorusAIClient.shared.ackTurn(threadId: turn.threadId, turnId: turnId) { _ in complete() }
            }
        }
    }

    func pluginSendMessage(_ pluginId: String, peerId: Int64?, toSelf: Bool, accountId: Int64?, text: String, entities: [AorusPluginTextEntity], options: AorusPluginSendOptions, completion: @escaping (Result<Void, Error>) -> Void) {
        guard manager?.isPermissionGranted(.sendMessages, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Send messages permission is not granted")))
            return
        }
        // One account for the check, "me" and the send, even if the account changes meanwhile.
        let context = self.context
        if let accountId, accountId != context.account.id.int64 {
            completion(.failure(AorusPluginRequestError("A plugin sends only from the account on screen, and accountId names another one")))
            return
        }
        let target: PeerId
        if toSelf {
            target = context.account.peerId
        } else if let peerId {
            target = PeerId(peerId)
        } else {
            completion(.failure(AorusPluginRequestError("peerId is required")))
            return
        }
        // `replyTo` used to be read and then dropped here, so every reply a plugin sent
        // arrived as a plain message. A reply is to a message in the chat being written to.
        let replySubject = options.replyTo.map {
            EngineMessageReplySubject(messageId: MessageId(peerId: target, namespace: Namespaces.Message.Cloud, id: $0), quote: nil, innerSubject: nil)
        }
        // A text longer than Telegram takes goes out as consecutive messages, the first one
        // answering what the whole text answers.
        let messages: [EnqueueMessage] = AorusPluginTextEntity.split(text, entities: entities).enumerated().map { (index, piece) -> EnqueueMessage in
            var attributes: [MessageAttribute] = []
            let converted = aorusPluginMessageEntities(piece.entities)
            if !converted.isEmpty {
                attributes.append(TextEntitiesMessageAttribute(entities: converted))
            }
            // The same attributes Telegram's own composer attaches for a silent and for a
            // scheduled send, in the same order (TelegramEngineMessages.enqueueOutgoingMessage).
            if options.silent {
                attributes.append(NotificationInfoMessageAttribute(flags: .muted))
            }
            if let scheduleAt = options.scheduleAt {
                attributes.append(OutgoingScheduleInfoMessageAttribute(scheduleTime: scheduleAt, repeatPeriod: nil))
            }
            return .message(text: piece.text, attributes: attributes, inlineStickers: [:], mediaReference: nil, threadId: options.threadId, replyToMessageId: index == 0 ? replySubject : nil, replyToStoryId: nil, localGroupingKey: nil, correlationId: nil, bubbleUpEmojiOrStickersets: [])
        }
        let signal = enqueueMessages(account: context.account, peerId: target, messages: messages)
        let _ = signal.start(completed: { completion(.success(())) })
    }

    func pluginSendCommandResult(_ pluginId: String, context outgoing: AorusPluginOutgoingContext, text: String, completion: @escaping (Result<Void, Error>) -> Void) {
        guard manager?.isPermissionGranted(.outgoingMessages, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Outgoing messages permission is not granted")))
            return
        }
        let replySubject = outgoing.replyTo.map {
            EngineMessageReplySubject(messageId: MessageId(peerId: PeerId($0.peerId), namespace: $0.namespace, id: $0.messageId), quote: nil, innerSubject: nil)
        }
        // As many messages as the text needs, each with the links, mentions and hashtags the
        // composer would find in it, as in an answer a command gives at once.
        let messages: [EnqueueMessage] = AorusPluginTextEntity.split(text, entities: []).enumerated().map { (index, piece) -> EnqueueMessage in
            var attributes: [MessageAttribute] = []
            let entities = generateTextEntities(piece.text, enabledTypes: .all)
            if !entities.isEmpty {
                attributes.append(TextEntitiesMessageAttribute(entities: entities))
            }
            return .message(text: piece.text, attributes: attributes, inlineStickers: [:], mediaReference: nil, threadId: outgoing.threadId, replyToMessageId: index == 0 ? replySubject : nil, replyToStoryId: nil, localGroupingKey: nil, correlationId: nil, bubbleUpEmojiOrStickersets: [])
        }
        // From the account the command was typed on: an answer that arrives after the person
        // switched accounts still belongs to that chat, not to the account now on screen.
        let current = context
        let send: (Account) -> Void = { account in
            let signal = enqueueMessages(account: account, peerId: PeerId(outgoing.peerId), messages: messages)
            let _ = signal.start(completed: { completion(.success(())) })
        }
        if outgoing.accountId == current.account.id.int64 {
            send(current.account)
            return
        }
        let _ = (current.sharedContext.activeAccountContexts |> take(1) |> deliverOnMainQueue).start(next: { value in
            guard let account = value.accounts.first(where: { $0.1.account.id.int64 == outgoing.accountId })?.1.account else {
                completion(.failure(AorusPluginRequestError("The account the command was typed on is no longer signed in")))
                return
            }
            send(account)
        })
    }

    func pluginEditMessage(_ pluginId: String, peerId: Int64, namespace: Int32, messageId: Int32, text: String, entities: [AorusPluginTextEntity], completion: @escaping (Result<Void, Error>) -> Void) {
        let converted = aorusPluginMessageEntities(entities)
        withPluginMessage(pluginId, peerId: peerId, namespace: namespace, messageId: messageId, completion: completion) { id, context in
            let signal = context.engine.messages.requestEditMessage(
                messageId: id,
                text: text,
                media: .keep,
                // The same entities `messages.send` carries, built the same way. They were
                // dropped here, so a plugin editing a message turned every link and every
                // bold run in it into plain text.
                entities: converted.isEmpty ? nil : TextEntitiesMessageAttribute(entities: converted),
                richText: nil,
                inlineStickers: [:],
                webpagePreviewAttribute: nil,
                disableUrlPreview: false,
                scheduleInfoAttribute: nil
            )
            let _ = signal.start(next: { result in
                if case .done = result { completion(.success(())) }
            }, error: { _ in
                completion(.failure(AorusPluginRequestError("Telegram rejected the message edit")))
            })
        }
    }

    func pluginDeleteMessage(_ pluginId: String, peerId: Int64, namespace: Int32, messageId: Int32, forEveryone: Bool, completion: @escaping (Result<Void, Error>) -> Void) {
        withPluginMessage(pluginId, peerId: peerId, namespace: namespace, messageId: messageId, completion: completion) { id, context in
            let signal = context.engine.messages.deleteMessagesInteractively(
                messageIds: [id],
                type: forEveryone ? .forEveryone : .forLocalPeer
            )
            let _ = signal.start(completed: { completion(.success(())) })
        }
    }

    func pluginForwardMessage(_ pluginId: String, peerId: Int64, namespace: Int32, messageId: Int32, toPeerId: Int64, completion: @escaping (Result<Void, Error>) -> Void) {
        withPluginMessage(pluginId, peerId: peerId, namespace: namespace, messageId: messageId, completion: completion) { id, context in
            let signal = enqueueMessages(account: context.account, peerId: PeerId(toPeerId), messages: [
                .forward(source: id, threadId: nil, grouping: .none, attributes: [], correlationId: nil)
            ])
            let _ = signal.start(completed: { completion(.success(())) })
        }
    }

    func pluginReactToMessage(_ pluginId: String, peerId: Int64, namespace: Int32, messageId: Int32, reaction: String?, completion: @escaping (Result<Void, Error>) -> Void) {
        withPluginMessage(pluginId, peerId: peerId, namespace: namespace, messageId: messageId, completion: completion) { id, context in
            context.engine.messages.setMessageReactions(ids: [id], reactions: reaction.map { [.builtin($0)] } ?? [])
            completion(.success(()))
        }
    }

    private func withPluginMessage(_ pluginId: String, peerId: Int64, namespace: Int32, messageId: Int32, completion: @escaping (Result<Void, Error>) -> Void, action: @escaping (MessageId, AccountContext) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.manageMessages, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Manage messages permission is not granted")))
            return
        }
        let id = MessageId(peerId: PeerId(peerId), namespace: namespace, id: messageId)
        // Checked and acted on in one account. A change of account between the two would
        // otherwise apply the identifiers to the same numbers in another account's chat.
        let context = self.context
        let _ = (context.account.postbox.transaction { transaction in transaction.getMessage(id) != nil } |> take(1)).start(next: { exists in
            guard exists, AorusPluginEntitlement.isAllowed,
                  self.manager?.isPermissionGranted(.manageMessages, pluginId: pluginId) == true else {
                completion(.failure(AorusPluginRequestError(exists ? "Manage messages permission is not granted" : "Message is not available")))
                return
            }
            action(id, context)
        })
    }

    // MARK: - Attachments, moderation and files the person chooses

    /// The message behind a reference, or nil. Everything in this section starts here, so
    /// there is one place that decides a plugin is talking about a message that exists.
    private func pluginMessage(peerId: Int64, namespace: Int32, messageId: Int32, completion: @escaping (Message?) -> Void) {
        let id = MessageId(peerId: PeerId(peerId), namespace: namespace, id: messageId)
        let _ = (context.account.postbox.transaction { transaction -> Message? in
            return transaction.getMessage(id)
        } |> take(1)).start(next: completion)
    }

    func pluginMedia(_ pluginId: String, action: String, peerId: Int64, namespace: Int32, messageId: Int32, directory: URL?, completion: @escaping (Result<[String: Any]?, Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.messageHistory, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Message history permission is not granted")))
            return
        }
        let mediaBox = context.account.postbox.mediaBox
        pluginMessage(peerId: peerId, namespace: namespace, messageId: messageId) { message in
            guard let message, let media = message.media.first else {
                completion(.success(nil))
                return
            }
            guard let described = AorusPluginMediaDescription(media: media, mediaBox: mediaBox) else {
                completion(.success(nil))
                return
            }
            switch action {
            case "info":
                completion(.success(described.payload))
            case "download":
                // Copied into the plugin's own directory rather than handing out Telegram's
                // cache path. A path into the media box is a path a plugin could still be
                // reading after the cache has decided to drop the file.
                guard let directory else {
                    completion(.failure(AorusPluginRequestError("This plugin has no file storage")))
                    return
                }
                guard let source = described.path else {
                    completion(.failure(AorusPluginRequestError("This attachment has not been downloaded yet")))
                    return
                }
                let files = AorusPluginFiles(directory: directory)
                let name = AorusPluginFiles.normalizedPath((described.suggestedName as NSString).lastPathComponent) ?? "attachment.bin"
                do {
                    let data = try Data(contentsOf: URL(fileURLWithPath: source))
                    guard data.count <= AorusPluginFiles.maximumFileBytes else {
                        completion(.failure(AorusPluginRequestError(AorusPluginFiles.FileError.tooLarge.message)))
                        return
                    }
                    try files.write(name, text: data.base64EncodedString())
                    var payload = described.payload
                    payload["name"] = name
                    payload["encoding"] = "base64"
                    completion(.success(payload))
                } catch let error as AorusPluginFiles.FileError {
                    completion(.failure(AorusPluginRequestError(error.message)))
                } catch {
                    completion(.failure(AorusPluginRequestError((error as NSError).localizedDescription)))
                }
            case "save", "saveToFiles", "share":
                guard let source = described.path else {
                    completion(.failure(AorusPluginRequestError("This attachment has not been downloaded yet")))
                    return
                }
                DispatchQueue.main.async {
                    if action == "save", described.isImage, let image = UIImage(contentsOfFile: source) {
                        UIImageWriteToSavedPhotosAlbum(image, nil, nil, nil)
                        completion(.success(["saved": NSNumber(value: true)]))
                        return
                    }
                    // A copy with the message's own name, because the share sheet shows the
                    // file name and the media box stores everything under a hash. The name is
                    // whatever the sender typed, so only its last component is used, in a
                    // folder of its own: "../Library/…" was a path out of the temporary
                    // directory, and the copy removed whatever was there first.
                    let folder = FileManager.default.temporaryDirectory
                        .appendingPathComponent("aorus-plugin-share", isDirectory: true)
                        .appendingPathComponent(UUID().uuidString, isDirectory: true)
                    let temporary = folder.appendingPathComponent(AorusPluginMediaDescription.safeFileName(described.suggestedName))
                    do {
                        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
                        try FileManager.default.copyItem(at: URL(fileURLWithPath: source), to: temporary)
                    } catch {
                        completion(.failure(AorusPluginRequestError((error as NSError).localizedDescription)))
                        return
                    }
                    self.presentShare(items: [temporary]) { result in
                        completion(result.map { _ in ["requested": NSNumber(value: true)] })
                    }
                }
            default:
                completion(.success(nil))
            }
        }
    }

    func pluginModerate(_ pluginId: String, action: String, chatPeerId: Int64, userPeerId: Int64, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.manageMessages, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Manage messages permission is not granted")))
            return
        }
        let chat = PeerId(chatPeerId)
        let member = PeerId(userPeerId)
        let engine = context.engine
        // Telegram's own rights decide. Without them the request comes back refused, and
        // that is an answer to the question rather than an error in the plugin. The signals
        // below finish after their answer too, so the first of the two is the one given.
        let refused: [String: Any] = ["ok": NSNumber(value: false)]
        let answered = Atomic<Bool>(value: false)
        let respond: (Result<[String: Any], Error>) -> Void = { result in
            if !answered.swap(true) { completion(result) }
        }
        switch action {
        case "kick":
            let _ = (engine.peers.removePeerMember(peerId: chat, memberId: member) |> take(1)).start(error: { _ in
                respond(.success(refused))
            }, completed: {
                respond(.success(["ok": NSNumber(value: true)]))
            })
        case "ban":
            let _ = (engine.peers.updateChannelMemberBannedRights(
                peerId: chat,
                memberId: member,
                rights: TelegramChatBannedRights(flags: [.banReadMessages], untilDate: Int32.max)
            ) |> take(1)).start(next: { _, _, _ in
                respond(.success(["ok": NSNumber(value: true)]))
            }, completed: {
                respond(.success(refused))
            })
        case "restrict":
            let _ = (engine.peers.updateChannelMemberBannedRights(
                peerId: chat,
                memberId: member,
                rights: TelegramChatBannedRights(
                    flags: [.banSendText, .banSendMedia, .banSendStickers, .banSendGifs, .banEmbedLinks],
                    untilDate: Int32.max
                )
            ) |> take(1)).start(next: { _, _, _ in
                respond(.success(["ok": NSNumber(value: true)]))
            }, completed: {
                respond(.success(refused))
            })
        case "unban":
            let _ = (engine.peers.updateChannelMemberBannedRights(
                peerId: chat, memberId: member, rights: nil
            ) |> take(1)).start(next: { _, _, _ in
                respond(.success(["ok": NSNumber(value: true)]))
            }, completed: {
                respond(.success(refused))
            })
        default:
            respond(.success(refused))
        }
    }

    func pluginPickFile(_ pluginId: String, directory: URL?, completion: @escaping (Result<[String: Any]?, Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.dialogs, pluginId: pluginId) == true,
              let directory else {
            completion(.failure(AorusPluginRequestError("Dialogs permission is not granted")))
            return
        }
        DispatchQueue.main.async { [self] in
            guard let presenter = self.topController() else {
                completion(.failure(AorusPluginRequestError("Navigation is unavailable")))
                return
            }
            // The person picks, and the app copies the file into the plugin's own directory.
            // A plugin never reaches into anybody's documents: it is handed one file, by
            // name, the same as one it wrote itself.
            guard self.filePicker == nil else { completion(.failure(AorusPluginRequestError("A file picker is already open"))); return }
            guard presenter.presentedViewController == nil, !presenter.isBeingDismissed, !presenter.isBeingPresented else {
                completion(.failure(AorusPluginRequestError("Another screen is opening or closing; try again")))
                return
            }
            let delegate = AorusPluginFilePickerDelegate(directory: directory) { [weak self] result in
                self?.filePicker = nil
                completion(result)
            }
            self.filePicker = delegate
            let picker = UIDocumentPickerViewController(forOpeningContentTypes: [.data], asCopy: true)
            picker.delegate = delegate
            picker.allowsMultipleSelection = false
            presenter.present(picker, animated: true)
            // UIKit drops a presentation it cannot start without telling the delegate. Such a
            // picker must answer now, or every later pick is refused as already open.
            if picker.presentingViewController == nil {
                delegate.abandon(AorusPluginRequestError("The file picker could not be shown"))
            }
        }
    }

    func pluginNativeButtonsChanged(_ pluginId: String, buttons: [AorusPluginNativeButton]) {
        guard manager?.isPermissionGranted(.customUI, pluginId: pluginId) == true else { return }
        manager?.setNativeButtons(buttons, id: pluginId)
    }

    func pluginTabsChanged(_ pluginId: String, tabs: [AorusPluginTab]) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.appCustomization, pluginId: pluginId) == true else { return }
        if tabs.contains(where: { $0.url != nil }), manager?.isPermissionGranted(.inAppBrowser, pluginId: pluginId) != true { return }
        if tabs.contains(where: { $0.pageId != nil }), manager?.isPermissionGranted(.customUI, pluginId: pluginId) != true { return }
        manager?.setTabs(tabs, id: pluginId)
    }

    func pluginTabBadge(_ pluginId: String, tabId: String, badge: String?) {
        guard manager?.isPermissionGranted(.appCustomization, pluginId: pluginId) == true else { return }
        manager?.setTabBadge(badge, pluginId: pluginId, tabId: tabId)
    }

    func pluginStringOverridesChanged(_ pluginId: String, overrides: [String: String]) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.appCustomization, pluginId: pluginId) == true else { return }
        manager?.setStringOverrides(overrides, id: pluginId)
    }

    func pluginAppearanceChanged(_ pluginId: String, values: [String: Any]) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.appCustomization, pluginId: pluginId) == true else { return }
        manager?.setAppearance(values, id: pluginId)
    }

    func pluginIconsChanged(_ pluginId: String, layer: [String: Any]) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.appCustomization, pluginId: pluginId) == true else { return }
        manager?.setIcons(layer, id: pluginId)
    }

    /// Every icon in Telegram's asset catalogue, listed when the app was built.
    var pluginIconNames: [String] { AorusBundleIconNames.all }

    /// A notification, from a plugin, to somebody who is not looking at the screen.
    ///
    /// Everything here is namespaced by plugin. The identifier a plugin chooses is prefixed
    /// before it reaches the notification centre, so one plugin can neither cancel another
    /// plugin's notification nor Telegram's own, and `pending` and `clear` see only the ones
    /// this plugin posted. The title carries the plugin's name whether the plugin asked for
    /// it or not: a notification nobody can attribute is one nobody can turn off.
    ///
    /// Authorization is requested at the point of posting rather than at install. A plugin
    /// somebody installed and has not used yet is not a reason to ask about notifications,
    /// and a refusal is an answer — `{ ok: false }` — rather than an error, because "you
    /// said no to notifications" is not a bug in the plugin.
    func pluginNotify(_ pluginId: String, action: String, notificationId: String, title: String, body: String, after: Double, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.notifications, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Notifications permission is not granted")))
            return
        }
        let prefix = "aorusgram.plugin.\(pluginId)."
        let center = UNUserNotificationCenter.current()
        switch action {
        case "post":
            let identifier = prefix + (notificationId.isEmpty ? UUID().uuidString : String(notificationId.prefix(64)))
            let content = UNMutableNotificationContent()
            content.title = title.isEmpty ? (pluginName(pluginId) ?? "AorusGram") : title
            content.body = body
            // The plugin's name where a notification puts the thread it belongs to, so a
            // person looking at a pile of them can see which plugin is talking.
            if let name = pluginName(pluginId) { content.subtitle = name }
            content.sound = .default
            // Zero is not a valid interval for a trigger, and "now" is what a plugin means
            // by it, so it becomes the smallest interval the API accepts.
            let interval = max(1.0, min(after, 86400.0))
            let request = UNNotificationRequest(
                identifier: identifier,
                content: content,
                trigger: UNTimeIntervalNotificationTrigger(timeInterval: interval, repeats: false)
            )
            center.requestAuthorization(options: [.alert, .sound]) { granted, _ in
                guard granted else {
                    DispatchQueue.main.async { completion(.success(["ok": NSNumber(value: false), "reason": "denied"])) }
                    return
                }
                center.add(request) { error in
                    DispatchQueue.main.async {
                        if let error {
                            completion(.success(["ok": NSNumber(value: false), "reason": error.localizedDescription]))
                        } else {
                            completion(.success(["ok": NSNumber(value: true), "id": String(identifier.dropFirst(prefix.count))]))
                        }
                    }
                }
            }
        case "cancel":
            guard !notificationId.isEmpty else {
                completion(.failure(AorusPluginRequestError("id is required")))
                return
            }
            let identifier = prefix + String(notificationId.prefix(64))
            center.removePendingNotificationRequests(withIdentifiers: [identifier])
            center.removeDeliveredNotifications(withIdentifiers: [identifier])
            completion(.success(["ok": NSNumber(value: true)]))
        case "clear":
            center.getPendingNotificationRequests { requests in
                let mine = requests.map { $0.identifier }.filter { $0.hasPrefix(prefix) }
                center.removePendingNotificationRequests(withIdentifiers: mine)
                center.removeDeliveredNotifications(withIdentifiers: mine)
                DispatchQueue.main.async { completion(.success(["ok": NSNumber(value: true), "count": NSNumber(value: mine.count)])) }
            }
        default:
            center.getPendingNotificationRequests { requests in
                let mine = requests.filter { $0.identifier.hasPrefix(prefix) }.prefix(64).map { request -> [String: Any] in
                    var item: [String: Any] = ["id": String(request.identifier.dropFirst(prefix.count))]
                    item["title"] = request.content.title
                    item["body"] = request.content.body
                    if let trigger = request.trigger as? UNTimeIntervalNotificationTrigger,
                       let next = trigger.nextTriggerDate() {
                        item["due"] = NSNumber(value: next.timeIntervalSince1970 * 1000.0)
                    }
                    return item
                }
                DispatchQueue.main.async { completion(.success(["notifications": Array(mine)])) }
            }
        }
    }

    /// Hooks, the view tree and the Objective-C runtime, all of which are about views and
    /// about what happens when somebody taps something — so all of it runs on the main
    /// thread. The plugin asked asynchronously and is answered asynchronously; nothing here
    /// makes anybody wait.
    func pluginNetworkCall(_ pluginId: String, action: String, payload: [String: Any], directory: URL?, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.network, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Network permission is not granted")))
            return
        }
        AorusPluginNetworkBroker.shared.perform(
            pluginId: pluginId,
            action: action,
            payload: payload,
            directory: directory,
            completion: completion
        )
    }

    private func performFiles(_ pluginId: String, action: String, payload: [String: Any], completion: @escaping (Result<[String: Any], Error>) -> Void) {
        let permission: AorusPluginPermission = action == "files.share" ? .dialogs : action == "files.send" ? .sendMessages : .appCustomization
        guard AorusPluginEntitlement.isAllowed, manager?.isPermissionGranted(permission, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Permission is not granted"))); return
        }
        let context = self.context
        guard let directory = AorusPluginStore.shared.filesDirectory(for: pluginId) else {
            completion(.failure(AorusPluginRequestError("This plugin has no file storage"))); return
        }
        let files = AorusPluginFiles(directory: directory)
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                if action == "files.exportPlugin" {
                    let targetId = payload["pluginId"] as? String ?? pluginId
                    guard let name = payload["name"] as? String, let data = AorusPluginStore.shared.export(id: targetId) else { throw AorusPluginRequestError("No such plugin or destination") }
                    try files.writeData(name, data: data)
                    completion(.success(try files.info(name) ?? [:])); return
                }
                if action == "files.installPlugin" {
                    guard let name = payload["name"] as? String, let data = files.readData(name), data.count <= AorusPluginStore.importLimitBytes else { throw AorusPluginRequestError("No such plugin file or file exceeds the import limit") }
                    let manifest = try AorusPluginStore.shared.importPlugin(data: data, fallbackName: (name as NSString).lastPathComponent)
                    completion(.success(["pluginId": manifest.id, "name": manifest.name, "enabled": NSNumber(value: false)])); return
                }
                guard let names = payload["names"] as? [String], !names.isEmpty, names.count <= 10, Set(names).count == names.count else { throw AorusPluginRequestError("Choose 1 to 10 files") }
                let sharing = action == "files.share"
                // A send is checked before anything is copied: a wrong chat or option must not
                // cost ten file copies.
                let target: PeerId?
                let sendOptions: AorusPluginFileSendOptions?
                if sharing {
                    target = nil
                    sendOptions = nil
                } else {
                    if payload["toSelf"] as? Bool == true { target = context.account.peerId }
                    else if let value = payload["peerId"] as? String, let id = Int64(value) { target = PeerId(id) }
                    else { throw AorusPluginRequestError("peerId is required") }
                    sendOptions = try AorusPluginFileSendOptions(payload["options"] as? [String: Any] ?? [:])
                }
                // Files are copied on disk, never read into memory: ten files at the 32 MB
                // limit would otherwise be held at once. The copies are what the share menu
                // and the upload see, so a later write by the plugin changes neither.
                let shareDirectory = FileManager.default.temporaryDirectory.appendingPathComponent("aorus-plugin-share").appendingPathComponent(UUID().uuidString)
                var staged: [(name: String, url: URL, size: Int)] = []
                do {
                    for (index, name) in names.enumerated() {
                        let fileName = (name as NSString).lastPathComponent
                        let url: URL
                        if sharing {
                            // The share menu shows the file's own name, so each copy gets a folder.
                            let folder = shareDirectory.appendingPathComponent(String(index))
                            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
                            url = folder.appendingPathComponent(fileName)
                        } else {
                            // The media box moves this file into its own store; nothing is left behind.
                            url = FileManager.default.temporaryDirectory.appendingPathComponent("aorus-plugin-send-" + UUID().uuidString)
                        }
                        let size = try files.copyFile(name, to: url)
                        staged.append((fileName, url, size))
                    }
                } catch {
                    if sharing { try? FileManager.default.removeItem(at: shareDirectory) }
                    else { for entry in staged { try? FileManager.default.removeItem(at: entry.url) } }
                    throw error
                }
                let stagedFiles = staged
                let discardStaged: () -> Void = {
                    if sharing { try? FileManager.default.removeItem(at: shareDirectory) }
                    else { for entry in stagedFiles { try? FileManager.default.removeItem(at: entry.url) } }
                }
                DispatchQueue.main.async {
                    guard self.context.account.id == context.account.id, AorusPluginEntitlement.isAllowed,
                          self.manager?.isPermissionGranted(permission, pluginId: pluginId) == true else {
                        discardStaged()
                        completion(.failure(AorusPluginRequestError("Account or plugin permission changed"))); return
                    }
                    if sharing {
                        self.presentShare(items: stagedFiles.map { $0.url }, cleanup: { try? FileManager.default.removeItem(at: shareDirectory) }) { result in
                            completion(result.map { ["presented": NSNumber(value: true)] })
                        }
                        return
                    }
                    guard let target, let options = sendOptions else {
                        discardStaged()
                        completion(.failure(AorusPluginRequestError("peerId is required"))); return
                    }
                    var attributes: [MessageAttribute] = []
                    if options.silent { attributes.append(NotificationInfoMessageAttribute(flags: .muted)) }
                    if let timestamp = options.scheduleAt { attributes.append(OutgoingScheduleInfoMessageAttribute(scheduleTime: timestamp, repeatPeriod: nil)) }
                    let reply = options.replyTo.map { EngineMessageReplySubject(messageId: MessageId(peerId: target, namespace: Namespaces.Message.Cloud, id: $0), quote: nil, innerSubject: nil) }
                    let messages: [EnqueueMessage] = stagedFiles.enumerated().map { index, entry in
                        let id = Int64.random(in: Int64.min...Int64.max)
                        let resource = LocalFileMediaResource(fileId: id, size: Int64(entry.size))
                        // The move runs on the media box's queue, ahead of the upload that reads it.
                        context.account.postbox.mediaBox.moveResourceData(resource.id, fromTempPath: entry.url.path)
                        var mime = "application/octet-stream"
                        mime = UTType(filenameExtension: (entry.name as NSString).pathExtension)?.preferredMIMEType ?? mime
                        let file = TelegramMediaFile(fileId: MediaId(namespace: Namespaces.Media.LocalFile, id: id), partialReference: nil,
                            resource: resource, previewRepresentations: [], videoThumbnails: [], immediateThumbnailData: nil,
                            mimeType: mime, size: Int64(entry.size), attributes: [.FileName(fileName: entry.name)], alternativeRepresentations: [])
                        return .message(text: index == 0 ? options.caption : "", attributes: attributes, inlineStickers: [:], mediaReference: .standalone(media: file),
                            threadId: options.threadId, replyToMessageId: index == 0 ? reply : nil, replyToStoryId: nil, localGroupingKey: nil,
                            correlationId: nil, bubbleUpEmojiOrStickersets: [])
                    }
                    let _ = enqueueMessages(account: context.account, peerId: target, messages: messages).start(next: { ids in
                        completion(.success(["queued": NSNumber(value: true), "messageIds": ids.compactMap { $0 }.map { ["id": NSNumber(value: $0.id), "namespace": NSNumber(value: $0.namespace), "peerId": String($0.peerId.toInt64())] }]))
                    })
                }
            } catch { completion(.failure(error)) }
        }
    }

    func pluginRuntimeCall(_ pluginId: String, action: String, payload: [String: Any], completion: @escaping (Result<[String: Any], Error>) -> Void) {
        if action.hasPrefix("files.") {
            performFiles(pluginId, action: action, payload: payload, completion: completion)
            return
        }
        if action.hasPrefix("mtproto.") {
            guard AorusPluginEntitlement.isAllowed,
                  manager?.isPermissionGranted(.mtproto, pluginId: pluginId) == true else {
                completion(.failure(AorusPluginRequestError("MTProto permission is not granted")))
                return
            }
            AorusPluginMTProto.shared.perform(pluginId: pluginId, context: context, action: action, payload: payload, completion: completion)
            return
        }
        let writes = action == "tree.mutate" || action.hasPrefix("objc.")
            || (action == "hook.define" && (payload["mode"] as? String) == "replace")
        let required: AorusPluginPermission = writes ? .appInternalsWrite : .appInternals
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(required, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Permission is not granted")))
            return
        }
        DispatchQueue.main.async {
            switch action {
            case "tree.query":
                completion(.success(["nodes": AorusPluginViewTree.query(selector: payload["selector"] as? String ?? "")]))
            case "tree.mutate":
                let count = AorusPluginViewTree.mutate(
                    selector: payload["selector"] as? String ?? "",
                    patch: (payload["patch"] as? [String: Any]) ?? [:]
                )
                completion(.success(["count": NSNumber(value: count)]))
            case "hook.define":
                AorusPluginHookBroker.shared.define(
                    pluginId: pluginId,
                    site: payload["site"] as? String ?? "",
                    mode: payload["mode"] as? String ?? "before",
                    enabled: (payload["enabled"] as? NSNumber)?.boolValue ?? true
                )
                completion(.success(["sites": AorusPluginPrelude.hookSites]))
            default:
                completion(AorusPluginObjCBridge.perform(action: action, payload: payload))
            }
        }
    }

    func pluginBroadcast(_ pluginId: String, topic: String, json: String) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.pluginMessaging, pluginId: pluginId) == true else { return }
        manager?.deliverPluginMessage(from: pluginId, topic: topic, json: json)
    }

    /// Whether the client is allowed to move itself off the endpoint it is on.
    ///
    /// With it off the watchdog still rebuilds a route that has stopped carrying Telegram —
    /// a client that gives up on reconnecting is not a setting anybody wants — but it stays
    /// on the server it was given instead of ranking the others and switching.
    func pluginSetAutoSwitch(_ pluginId: String, enabled: Bool, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.connectionControl, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Connection control is unavailable")))
            return
        }
        AorusConnectionPreferences.shared.setAutoSwitchEnabled(enabled)
        completion(.success(AorusPluginProxyBroker.snapshot()))
    }

    func pluginSetHeaderBadge(_ pluginId: String, text: String?, color: String?) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.customUI, pluginId: pluginId) == true else { return }
        guard let text else {
            AorusPluginChatBridge.clearHeaderBadge(pluginId: pluginId)
            return
        }
        AorusPluginChatBridge.setHeaderBadge(AorusPluginChatBridge.HeaderBadge(pluginId: pluginId, text: text, color: color))
    }

    func pluginShareFile(_ pluginId: String, path: URL, completion: @escaping (Result<Void, Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.dialogs, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Dialogs permission is not granted")))
            return
        }
        DispatchQueue.main.async {
            self.presentShare(items: [path], completion: completion)
        }
    }

    // MARK: - People, navigation and the app itself

    func pluginUser(_ pluginId: String, peerId: Int64?, username: String?, completion: @escaping (Result<[String: Any]?, Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.chatMetadata, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Chat metadata permission is not granted")))
            return
        }
        if let username, !username.isEmpty {
            pluginResolveChat(pluginId, username: username, completion: completion)
            return
        }
        guard let peerId else {
            completion(.failure(AorusPluginRequestError("peerId or username is required")))
            return
        }
        let _ = (context.engine.data.get(TelegramEngine.EngineData.Item.Peer.Peer(id: PeerId(peerId))) |> take(1)).start(next: { peer in
            completion(.success(peer.map(self.pluginPeerDictionary)))
        })
    }

    func pluginSearchUsers(_ pluginId: String, query: String, limit: Int, completion: @escaping (Result<[[String: Any]], Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.chatMetadata, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Chat metadata permission is not granted")))
            return
        }
        // Local only. A plugin searching the whole directory is a different capability from
        // looking up a name it was given, and the people already in someone's list is what a
        // plugin actually needs to act on them.
        let bounded = min(50, max(1, limit))
        let _ = (context.account.postbox.searchPeers(query: query.lowercased()) |> take(1)).start(next: { results in
            let peers = results.compactMap { $0.peer }.prefix(bounded)
            completion(.success(peers.map { self.pluginPeerDictionary(EnginePeer($0)) }))
        })
    }

    func pluginPickUser(_ pluginId: String, title: String?, completion: @escaping (Result<[String: Any]?, Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.dialogs, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Dialogs permission is not granted")))
            return
        }
        DispatchQueue.main.async {
            guard let navigation = self.topNavigationController() else {
                completion(.failure(AorusPluginRequestError("Navigation is unavailable")))
                return
            }
            let answered = Atomic<Bool>(value: false)
            let answer: ([String: Any]?) -> Void = { value in
                if !answered.swap(true) { completion(.success(value)) }
            }
            // Telegram's own picker. A plugin never sees the list — only the one person
            // somebody chose out of it, and nothing at all if they backed out.
            let controller = self.context.sharedContext.makeContactSelectionController(
                ContactSelectionControllerParams(
                    context: self.context,
                    autoDismiss: false,
                    title: { strings in return title ?? strings.Contacts_Title }
                )
            )
            let _ = (controller.result
            |> take(1)
            |> deliverOnMainQueue).start(next: { [weak controller] result in
                controller?.dismiss()
                guard let (peers, _, _, _, _, _) = result, let first = peers.first,
                      case let .peer(peer, _, _) = first else {
                    answer(nil)
                    return
                }
                answer(self.pluginPeerDictionary(peer))
            })
            navigation.pushViewController(controller)
        }
    }

    func pluginOpenProfile(_ pluginId: String, peerId: Int64, completion: @escaping (Result<Void, Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.openChats, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Open chats permission is not granted")))
            return
        }
        let _ = (context.engine.data.get(TelegramEngine.EngineData.Item.Peer.Peer(id: PeerId(peerId)))
        |> take(1)
        |> deliverOnMainQueue).start(next: { peer in
            guard let peer else {
                completion(.failure(AorusPluginRequestError("Chat is not available")))
                return
            }
            Task { @MainActor in
                guard let navigation = self.topNavigationController(),
                      let controller = await self.context.sharedContext.makePeerInfoController(
                        context: self.context, updatedPresentationData: nil, peer: peer,
                        mode: .generic, avatarInitiallyExpanded: false, fromChat: false, requestsContext: nil
                      ) else {
                    completion(.failure(AorusPluginRequestError("Navigation is unavailable")))
                    return
                }
                navigation.pushViewController(controller)
                completion(.success(()))
            }
        })
    }

    func pluginOpenAppSettings(_ pluginId: String, section: String?, completion: @escaping (Result<Void, Error>) -> Void) {
        guard let screen = AorusPluginScreen.settingsSection(section) else {
            completion(.failure(AorusPluginRequestError("Unknown settings section")))
            return
        }
        pluginOpenScreen(pluginId, screen: screen, style: "push", completion: completion)
    }

    func pluginOpenScreen(_ pluginId: String, screen: AorusPluginScreen, style: String, completion: @escaping (Result<Void, Error>) -> Void) {
        guard ["push", "sheet", "fullScreen"].contains(style) else {
            completion(.failure(AorusPluginRequestError("Unsupported screen presentation style")))
            return
        }
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.appCustomization, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("App customization permission is not granted")))
            return
        }
        DispatchQueue.main.async {
            guard self.pluginExecutionAllowed,
                  self.manager?.isPermissionGranted(.appCustomization, pluginId: pluginId) == true,
                  let navigation = self.topNavigationController() else {
                completion(.failure(AorusPluginRequestError("Navigation is unavailable")))
                return
            }
            guard let controller = AorusPluginScreenRoutes.make(context: self.context, pluginId: pluginId, screen: screen, isTabRoot: false) else {
                completion(.failure(AorusPluginRequestError("Screen is unavailable: " + screen.rawValue)))
                return
            }
            switch style {
            case "push": break
            case "sheet": controller.navigationPresentation = .modal
            case "fullScreen": controller.navigationPresentation = .flatModal
            default:
                completion(.failure(AorusPluginRequestError("Unsupported screen presentation style")))
                return
            }
            navigation.pushViewController(controller)
            completion(.success(()))
        }
    }

    func pluginDeleteLocalMessage(_ pluginId: String, peerId: Int64, namespace: Int32, messageId: Int32, completion: @escaping (Result<Void, Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.manageMessages, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Manage messages permission is not granted")))
            return
        }
        let id = MessageId(peerId: PeerId(peerId), namespace: namespace, id: messageId)
        let _ = context.engine.messages.deleteMessagesInteractively(messageIds: [id], type: .forLocalPeer).start()
        completion(.success(()))
    }

    func pluginSetAccentColor(_ pluginId: String, hex: String?, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.appCustomization, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("App customization permission is not granted")))
            return
        }
        let value = hex.flatMap { UInt32($0, radix: 16) }
        // The accent is stored per theme, which is why this reads the current theme rather
        // than writing one global colour: switching between day and night keeps each one's
        // accent, and a plugin setting it should behave the same way the settings screen does.
        // Removing the entry is what "reset" means — the theme goes back to its own accent
        // rather than to a colour this code would have to choose.
        let _ = updatePresentationThemeSettingsInteractively(accountManager: context.sharedContext.accountManager) { current in
            var accents = current.themeSpecificAccentColors
            let index = current.theme.index
            if let value {
                accents[index] = PresentationThemeAccentColor(index: -1, baseColor: .custom, accentColor: value)
            } else {
                accents.removeValue(forKey: index)
            }
            return current.withUpdatedThemeSpecificAccentColors(accents)
        }.start()
        completion(.success(["accent": hex ?? ""]))
    }

    var pluginAppState: [String: Any] {
        return [
            "foreground": NSNumber(value: UIApplication.shared.applicationState == .active),
            "locked": NSNumber(value: !AorusPluginEntitlement.isAllowed),
            "language": pluginInterfaceLanguage,
        ]
    }

    func pluginResolveChat(_ pluginId: String, username: String, completion: @escaping (Result<[String: Any]?, Error>) -> Void) {
        guard manager?.isPermissionGranted(.chatMetadata, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Chat metadata permission is not granted")))
            return
        }
        let clean = username.trimmingCharacters(in: CharacterSet(charactersIn: "@ \n\t"))
        guard !clean.isEmpty, clean.count <= 64 else { completion(.failure(AorusPluginRequestError("Invalid username"))); return }
        // resolvePeerByName emits .progress before it emits an answer, so taking the first
        // value would report "not found" for every name that is not already cached. The
        // progress values are dropped, and the flag makes the promise settle exactly once
        // whether the signal ends with an answer or with nothing at all.
        let answered = Atomic<Bool>(value: false)
        let answer: ([String: Any]?) -> Void = { value in
            if !answered.swap(true) {
                completion(.success(value))
            }
        }
        let _ = (context.engine.peers.resolvePeerByName(name: clean, referrer: nil)
        |> mapToSignal { result -> Signal<EnginePeer?, NoError> in
            guard case let .result(peer) = result else { return .complete() }
            return .single(peer)
        }
        |> take(1)).start(next: { peer in
            answer(peer.map(self.pluginPeerDictionary))
        }, completed: {
            answer(nil)
        })
    }

    func pluginChatInfo(_ pluginId: String, peerId: Int64?, toSelf: Bool, completion: @escaping (Result<[String: Any]?, Error>) -> Void) {
        guard manager?.isPermissionGranted(.chatMetadata, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Chat metadata permission is not granted")))
            return
        }
        let id: PeerId?
        if toSelf { id = context.account.peerId } else if let peerId { id = PeerId(peerId) } else { id = nil }
        guard let id else { completion(.failure(AorusPluginRequestError("peerId is required"))); return }
        let _ = (context.engine.data.get(TelegramEngine.EngineData.Item.Peer.Peer(id: id)) |> take(1)).start(next: { peer in
            completion(.success(peer.map(self.pluginPeerDictionary)))
        })
    }

    func pluginChatHistory(_ pluginId: String, peerId: Int64?, toSelf: Bool, limit: Int, completion: @escaping (Result<[[String: Any]], Error>) -> Void) {
        guard manager?.isPermissionGranted(.messageHistory, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Message history permission is not granted")))
            return
        }
        let id: PeerId?
        if toSelf { id = context.account.peerId } else if let peerId { id = PeerId(peerId) } else { id = nil }
        guard let id else {
            completion(.failure(AorusPluginRequestError("peerId is required")))
            return
        }
        let requested = min(100, max(1, limit))
        let signal = context.account.postbox.transaction { transaction -> [[String: Any]] in
            var result: [[String: Any]] = []
            var remainingCharacters = 128_000
            transaction.scanTopMessages(peerId: id, namespace: Namespaces.Message.Cloud, limit: requested) { message in
                guard result.count < requested, remainingCharacters > 0 else { return false }
                let text = String(message.text.prefix(min(32_768, remainingCharacters)))
                remainingCharacters -= text.count
                var item: [String: Any] = [
                    "id": NSNumber(value: message.id.id),
                    "namespace": NSNumber(value: message.id.namespace),
                    "peerId": String(message.id.peerId.toInt64()),
                    "text": text,
                    "date": NSNumber(value: message.timestamp),
                    "incoming": NSNumber(value: message.flags.contains(.Incoming)),
                    "hasMedia": NSNumber(value: !message.media.isEmpty),
                ]
                if let authorId = message.author?.id.toInt64() {
                    item["senderId"] = String(authorId)
                }
                result.append(item)
                return true
            }
            return Array(result.reversed())
        }
        let _ = signal.start(next: { messages in
            completion(.success(messages))
        })
    }

    func pluginOpenChat(_ pluginId: String, peerId: Int64?, toSelf: Bool, completion: @escaping (Result<Void, Error>) -> Void) {
        guard manager?.isPermissionGranted(.openChats, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Open chats permission is not granted")))
            return
        }
        let id: PeerId?
        if toSelf { id = context.account.peerId } else if let peerId { id = PeerId(peerId) } else { id = nil }
        guard let id else { completion(.failure(AorusPluginRequestError("peerId is required"))); return }
        // `NavigateToChatControllerParams.Location` is not `ChatLocation`: its `.peer` case
        // carries the peer itself, not an id. So the chat is loaded first, and a plugin
        // naming something this account cannot see is told so instead of opening nothing.
        let _ = (context.engine.data.get(TelegramEngine.EngineData.Item.Peer.Peer(id: id))
        |> take(1)
        |> deliverOnMainQueue).start(next: { [weak self] peer in
            guard let self else {
                completion(.failure(AorusPluginRequestError("Navigation is unavailable")))
                return
            }
            guard let peer else {
                completion(.failure(AorusPluginRequestError("Chat is not available")))
                return
            }
            guard let navigation = self.topNavigationController() else {
                completion(.failure(AorusPluginRequestError("Navigation is unavailable")))
                return
            }
            self.context.sharedContext.navigateToChatController(NavigateToChatControllerParams(navigationController: navigation, context: self.context, chatLocation: .peer(peer)))
            completion(.success(()))
        })
    }

    // MARK: - The open chat
    //
    // Every call here goes through `AorusPluginChatBridge`, which holds the chat that is on
    // screen and nothing else. The bridge is main-thread-only because a chat controller is,
    // and a plugin calls from its own serial queue, so each one hops.

    /// Runs `body` against the open chat on the main thread, or fails with the one sentence
    /// that says there is none. The permission is checked before the hop, so a plugin that
    /// was not granted anything never reaches the chat at all.
    private func withOpenChat<T>(
        _ pluginId: String,
        permission: AorusPluginPermission,
        denied: String,
        completion: @escaping (Result<T, Error>) -> Void,
        _ body: @escaping (AorusPluginChatHost) -> T
    ) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(permission, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError(denied)))
            return
        }
        let run = {
            guard let host = AorusPluginChatBridge.shared.current else {
                completion(.failure(AorusPluginRequestError(AorusPluginSandbox.noChatOpen)))
                return
            }
            completion(.success(body(host)))
        }
        if Thread.isMainThread { run() } else { DispatchQueue.main.async(execute: run) }
    }

    func pluginCurrentChat(_ pluginId: String, completion: @escaping (Result<[String: Any]?, Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.chatMetadata, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Chat metadata permission is not granted")))
            return
        }
        // The one call that answers when no chat is open: `null` is the fact a plugin asks
        // for, and turning it into an error would make "is a chat open?" unanswerable.
        let run = {
            guard let host = AorusPluginChatBridge.shared.current else {
                completion(.success(nil))
                return
            }
            completion(.success(AorusPluginChatBridge.describe(host)))
        }
        if Thread.isMainThread { run() } else { DispatchQueue.main.async(execute: run) }
    }

    func pluginCurrentChatDraft(_ pluginId: String, completion: @escaping (Result<String, Error>) -> Void) {
        withOpenChat(pluginId, permission: .composer, denied: "Composer permission is not granted", completion: completion) { host in
            String(host.aorusPluginDraftText().prefix(32_768))
        }
    }

    func pluginSetCurrentChatDraft(_ pluginId: String, text: String, mode: String, completion: @escaping (Result<Void, Error>) -> Void) {
        withOpenChat(pluginId, permission: .composer, denied: "Composer permission is not granted", completion: completion) { host in
            switch mode {
            case "insert": host.aorusPluginInsertText(text)
            case "clear": host.aorusPluginClearInput()
            default: host.aorusPluginSetDraftText(text)
            }
        }
    }

    func pluginCurrentChatMessages(_ pluginId: String, limit: Int, completion: @escaping (Result<[[String: Any]], Error>) -> Void) {
        withOpenChat(pluginId, permission: .chatMetadata, denied: "Chat metadata permission is not granted", completion: completion) { host in
            host.aorusPluginVisibleMessages(limit: min(100, max(1, limit)))
        }
    }

    func pluginCurrentChatTyping(_ pluginId: String, enabled: Bool, completion: @escaping (Result<Void, Error>) -> Void) {
        withOpenChat(pluginId, permission: .composer, denied: "Composer permission is not granted", completion: completion) { host in
            host.aorusPluginSetTyping(enabled)
        }
    }

    func pluginCurrentChatMarkRead(_ pluginId: String, completion: @escaping (Result<Void, Error>) -> Void) {
        withOpenChat(pluginId, permission: .composer, denied: "Composer permission is not granted", completion: completion) { host in
            host.aorusPluginMarkRead()
        }
    }

    func pluginCurrentChatScrollTo(_ pluginId: String, messageId: Int32, completion: @escaping (Result<Void, Error>) -> Void) {
        withOpenChat(pluginId, permission: .composer, denied: "Composer permission is not granted", completion: completion) { host in
            host.aorusPluginScrollToMessage(messageId)
        }
    }

    /// Opens the app's own editor on a message in the chat that is on screen.
    ///
    /// Only the open chat, because that is where the composer is. Editing a message in a
    /// chat nobody is looking at is `messages.edit`, which writes it; this hands the person
    /// the pencil, and there is no pencil in a chat that is not open.
    func pluginBeginEditMessage(_ pluginId: String, peerId: Int64, namespace: Int32, messageId: Int32, completion: @escaping (Result<Void, Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.composer, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Composer permission is not granted")))
            return
        }
        DispatchQueue.main.async {
            guard let host = AorusPluginChatBridge.shared.current else {
                completion(.failure(AorusPluginRequestError(AorusPluginSandbox.noChatOpen)))
                return
            }
            guard host.aorusPluginPeerId == peerId else {
                completion(.failure(AorusPluginRequestError("That message is not in the open chat")))
                return
            }
            guard host.aorusPluginBeginEditMessage(messageId) else {
                completion(.failure(AorusPluginRequestError("The editor could not be opened")))
                return
            }
            completion(.success(()))
        }
    }

    func pluginCurrentAccount(_ pluginId: String, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guard manager?.isPermissionGranted(.accountProfile, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Account profile permission is not granted")))
            return
        }
        // The id and the title of one account, even if the account changes while it is read.
        let context = self.context
        let _ = (context.engine.data.get(TelegramEngine.EngineData.Item.Peer.Peer(id: context.account.peerId)) |> take(1)).start(next: { peer in
            completion(.success([
                "id": String(context.account.peerId.toInt64()),
                // The account itself, as `accountChanged`, incoming messages and `accounts.list` name it.
                "accountId": String(context.account.id.int64),
                "title": peer?.compactDisplayTitle ?? "",
            ]))
        })
    }

    func pluginAccounts(_ pluginId: String, completion: @escaping (Result<[[String: Any]], Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.accountSwitching, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Account switching permission is not granted")))
            return
        }
        let currentId = context.account.id
        let _ = (context.sharedContext.activeAccountsWithInfo |> take(1)).start(next: { value in
            let accounts: [[String: Any]] = value.accounts.map { item in
                var result: [String: Any] = [
                    "id": String(item.account.id.int64),
                    "peerId": String(item.peer.id.toInt64()),
                    "title": item.peer.compactDisplayTitle,
                    "current": NSNumber(value: item.account.id == currentId),
                ]
                if let username = item.peer.addressName, !username.isEmpty {
                    result["username"] = username
                }
                return result
            }
            completion(.success(accounts))
        })
    }

    func pluginSwitchAccount(_ pluginId: String, accountId: Int64, completion: @escaping (Result<Void, Error>) -> Void) {
        guard AorusPluginEntitlement.isAllowed,
              manager?.isPermissionGranted(.accountSwitching, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Account switching permission is not granted")))
            return
        }
        let _ = (context.sharedContext.activeAccountsWithInfo |> take(1) |> deliverOnMainQueue).start(next: { [weak self] value in
            guard let self, AorusPluginEntitlement.isAllowed,
                  self.manager?.isPermissionGranted(.accountSwitching, pluginId: pluginId) == true else {
                completion(.failure(AorusPluginRequestError("Account switching permission is not granted")))
                return
            }
            guard let account = value.accounts.first(where: { $0.account.id.int64 == accountId }) else {
                completion(.failure(AorusPluginRequestError("Account is not available")))
                return
            }
            let current = self.context
            let alreadyOn = account.account.id == current.account.id
            if alreadyOn {
                completion(.success(()))
                return
            }
            // Settled once the account is the one on screen, not when the switch is asked for:
            // a plugin that goes on with `await aorus.account.current()` must find the new one.
            let token = UUID().uuidString
            self.contextLock.lock()
            self.pendingSwitches[token] = PendingSwitch(accountId: account.account.id, completion: completion)
            self.contextLock.unlock()
            current.sharedContext.switchToAccount(id: account.account.id, fromSettingsController: nil, withChatListController: nil)
            DispatchQueue.main.asyncAfter(deadline: .now() + 15.0) { [weak self] in
                guard let self else { return }
                self.contextLock.lock()
                let expired = self.pendingSwitches.removeValue(forKey: token)
                self.contextLock.unlock()
                expired?.completion(.failure(AorusPluginRequestError("The account did not open")))
            }
        })
    }

    func pluginShowToast(_ pluginId: String, text: String, duration: Double?) {
        guard manager?.isPermissionGranted(.dialogs, pluginId: pluginId) == true else { return }
        DispatchQueue.main.async {
            self.presentNotice(text, title: self.pluginName(pluginId), duration: duration)
        }
    }

    /// The name on the plugin's card, so a message says which plugin is talking. Falls back
    /// to nothing rather than to an identifier nobody recognises.
    private func pluginName(_ pluginId: String) -> String? {
        guard let manifest = AorusPluginStore.shared.manifest(id: pluginId) else { return nil }
        let name = manifest.name.trimmingCharacters(in: .whitespacesAndNewlines)
        return name.isEmpty ? nil : name
    }

    /// Telegram's own notice, not one of ours.
    ///
    /// This used to be a hand-built blur view with a label in it, floating at the bottom of
    /// whatever happened to be on screen. It looked like nothing else in the app, it did not
    /// know about the keyboard or the tab bar, and a second one replaced the first mid-
    /// animation. `UndoOverlayController` is what every other notice in Telegram is, so a
    /// plugin's message now arrives the same way a "Message deleted" or a "Link copied"
    /// does, with the same placement, the same dismissal and the same swipe.
    func presentNotice(_ text: String, title: String? = nil, duration: Double? = nil) {
        guard !text.isEmpty, let window = self.context.sharedContext.mainWindow else { return }
        let presentationData = self.context.sharedContext.currentPresentationData.with { $0 }
        let controller = UndoOverlayController(
            presentationData: presentationData,
            content: .info(
                title: title,
                text: String(text.prefix(2_000)),
                timeout: min(8.0, max(1.5, duration ?? 3.0)),
                customUndoText: nil
            ),
            elevatedLayout: false,
            position: .bottom,
            action: { _ in return true }
        )
        window.present(controller, on: .root)
    }

    func pluginAlert(_ pluginId: String, title: String, text: String?, completion: @escaping () -> Void) {
        guard manager?.isPermissionGranted(.dialogs, pluginId: pluginId) == true else { completion(); return }
        DispatchQueue.main.async { self.presentAlert(title: title, text: text, actions: [("OK", .default, completion)]) }
    }

    func pluginConfirm(_ pluginId: String, title: String, text: String?, ok: String?, cancel: String?, completion: @escaping (Bool) -> Void) {
        guard manager?.isPermissionGranted(.dialogs, pluginId: pluginId) == true else { completion(false); return }
        DispatchQueue.main.async {
            self.presentAlert(title: title, text: text, actions: [
                (cancel ?? "Cancel", .cancel, { completion(false) }),
                (ok ?? "OK", .default, { completion(true) })
            ])
        }
    }

    func pluginPrompt(_ pluginId: String, title: String, text: String?, placeholder: String?, defaultValue: String?, ok: String?, cancel: String?, completion: @escaping (String?) -> Void) {
        guard manager?.isPermissionGranted(.dialogs, pluginId: pluginId) == true else { completion(nil); return }
        DispatchQueue.main.async {
            guard let presenter = self.topController() else { completion(nil); return }
            let alert = UIAlertController(title: title, message: text, preferredStyle: .alert)
            alert.addTextField { field in field.placeholder = placeholder; field.text = defaultValue }
            alert.addAction(UIAlertAction(title: cancel ?? "Cancel", style: .cancel) { _ in completion(nil) })
            alert.addAction(UIAlertAction(title: ok ?? "OK", style: .default) { _ in completion(alert.textFields?.first?.text) })
            presenter.present(alert, animated: true)
        }
    }

    func pluginShare(_ pluginId: String, text: String?, url: String?, completion: @escaping (Result<Void, Error>) -> Void) {
        guard manager?.isPermissionGranted(.dialogs, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Dialogs permission is not granted")))
            return
        }
        var items: [Any] = []
        if let text, !text.isEmpty { items.append(text) }
        if let url, !url.isEmpty {
            guard let parsed = URL(string: url), let scheme = parsed.scheme?.lowercased(),
                  let host = parsed.host, (scheme == "http" || scheme == "https"),
                  !AorusPluginSandbox.isBlocked(host: host) else {
                completion(.failure(AorusPluginRequestError("URL is not available to plugins")))
                return
            }
            // Same reasoning as opening a link: the share sheet hands the URL to another
            // app and to the person, and returns nothing to the plugin.
            presentShare(items: items + [parsed], completion: completion)
            return
        }
        guard !items.isEmpty else {
            completion(.failure(AorusPluginRequestError("Nothing to share")))
            return
        }
        presentShare(items: items, completion: completion)
    }

    private func presentShare(items: [Any], cleanup: (() -> Void)? = nil, completion: @escaping (Result<Void, Error>) -> Void) {
        DispatchQueue.main.async {
            guard self.pluginExecutionAllowed else {
                cleanup?()
                completion(.failure(AorusPluginRequestError("Plugin execution is unavailable")))
                return
            }
            guard let presenter = self.topController() else {
                cleanup?()
                completion(.failure(AorusPluginRequestError("Share sheet is unavailable")))
                return
            }
            guard !(presenter is UIActivityViewController), presenter.presentedViewController == nil else {
                cleanup?()
                completion(.failure(AorusPluginRequestError("A share menu is already open")))
                return
            }
            let controller = UIActivityViewController(activityItems: items, applicationActivities: nil)
            controller.completionWithItemsHandler = { _, _, _, _ in cleanup?() }
            if let popover = controller.popoverPresentationController {
                popover.sourceView = presenter.view
                popover.sourceRect = CGRect(x: presenter.view.bounds.midX, y: presenter.view.bounds.maxY - 1, width: 1, height: 1)
            }
            presenter.present(controller, animated: true)
            completion(.success(()))
        }
    }

    func pluginHaptic(_ pluginId: String, kind: String) {
        guard pluginExecutionAllowed else { return }
        // Every generator iOS has, by the name a plugin would use. This used to know `heavy`
        // and play a light tap for everything else, `success` and `error` included.
        AorusPluginHaptics.play(kind)
    }

    func pluginEffect(_ pluginId: String, request: AorusPluginEffectRequest, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        guard pluginExecutionAllowed, manager?.isPermissionGranted(.screenEffects, pluginId: pluginId) == true else {
            completion(.failure(AorusPluginRequestError("Screen effects permission is not granted")))
            return
        }
        AorusPluginEffectsRenderer.shared.perform(request, pluginId: pluginId, completion: completion)
    }

    func pluginClipboardRead(_ pluginId: String, completion: @escaping (String?) -> Void) {
        guard manager?.isPermissionGranted(.clipboardRead, pluginId: pluginId) == true else { completion(nil); return }
        DispatchQueue.main.async { completion(UIPasteboard.general.string) }
    }

    func pluginClipboardWrite(_ pluginId: String, text: String) {
        guard manager?.isPermissionGranted(.clipboardWrite, pluginId: pluginId) == true else { return }
        DispatchQueue.main.async { UIPasteboard.general.string = text }
    }

    func pluginTheme(_ pluginId: String, completion: @escaping (Result<[String: Any], Error>) -> Void) {
        let presentationData = context.sharedContext.currentPresentationData.with { $0 }
        let theme = presentationData.theme
        let name: String
        switch theme.name {
        case let .builtin(builtin):
            switch builtin {
            case .dayClassic: name = "dayClassic"
            case .day: name = "day"
            case .night: name = "night"
            case .nightAccent: name = "nightAccent"
            }
        case let .custom(title):
            name = title
        }
        completion(.success([
            "isDark": NSNumber(value: theme.overallDarkAppearance),
            "name": name,
            "accent": AorusPluginTelegramHost.hex(theme.list.itemAccentColor),
            "background": AorusPluginTelegramHost.hex(theme.list.plainBackgroundColor),
            "groupedBackground": AorusPluginTelegramHost.hex(theme.list.blocksBackgroundColor),
            "text": AorusPluginTelegramHost.hex(theme.list.itemPrimaryTextColor),
            "secondaryText": AorusPluginTelegramHost.hex(theme.list.itemSecondaryTextColor),
            "destructive": AorusPluginTelegramHost.hex(theme.list.itemDestructiveColor),
        ]))
    }

    /// "RRGGBB", the same six digits a plugin's own accent is written as, so a colour read
    /// from the theme can be handed straight back to anything that takes one.
    private static func hex(_ color: UIColor) -> String {
        var red: CGFloat = 0, green: CGFloat = 0, blue: CGFloat = 0, alpha: CGFloat = 0
        guard color.getRed(&red, green: &green, blue: &blue, alpha: &alpha) else { return AorusPluginAccent.fallback }
        let channel: (CGFloat) -> Int = { Int((min(1.0, max(0.0, $0)) * 255.0).rounded()) }
        return String(format: "%02X%02X%02X", channel(red), channel(green), channel(blue))
    }

    var pluginDeviceInfo: [String: Any] {
        return [
            "language": pluginInterfaceLanguage,
            "systemVersion": UIDevice.current.systemVersion,
            "appVersion": Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "",
            "isDark": context.sharedContext.currentPresentationData.with { $0 }.theme.overallDarkAppearance
        ]
    }

    var pluginInterfaceLanguage: String {
        return context.sharedContext.currentPresentationData.with { $0 }.strings.baseLanguageCode
    }

    private func pluginPeerDictionary(_ peer: EnginePeer) -> [String: Any] {
        let kind: String
        if case let .channel(channel) = peer {
            if case .broadcast = channel.info { kind = "channel" } else { kind = "group" }
        } else if peer.id.namespace == Namespaces.Peer.CloudGroup {
            kind = "group"
        } else if peer.id.namespace == Namespaces.Peer.SecretChat {
            kind = "secretChat"
        } else {
            kind = "user"
        }
        var result: [String: Any] = [
            "id": String(peer.id.toInt64()),
            "title": peer.compactDisplayTitle,
            "kind": kind,
            "verified": peer.isVerified,
            "premium": peer.isPremium,
            "scam": peer.isScam
        ]
        if let username = peer.addressName { result["username"] = username }
        return result
    }

    /// Telegram's navigation controller, from a place that holds no controller.
    ///
    /// Not `topController()?.navigationController`. Telegram's `NavigationController` keeps
    /// its own stack and does not put the controllers in it into UIKit's parent chain, so
    /// that property answers nil for a controller that is very much inside a navigation
    /// stack — which is why a plugin's settings row said "Navigation is unavailable" from
    /// the one screen a plugin's settings row is on. This is the lookup Telegram itself uses
    /// from callers that hold nothing.
    ///
    /// A modal stack presented over the main one wins, because that is where the person is.
    private func topNavigationController() -> NavigationController? {
        guard let root = self.context.sharedContext.mainWindow?.viewController as? NavigationController else {
            return self.topController()?.navigationController as? NavigationController
        }
        var result = root
        var presented: UIViewController? = root.presentedViewController
        while let current = presented {
            if let deeper = current as? NavigationController { result = deeper }
            presented = current.presentedViewController
        }
        return result
    }

    private func topController() -> UIViewController? {
        // Every scene's windows, not the deprecated flat list: the key one is in one of them.
        let windows = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.flatMap { $0.windows }
        var controller = windows.first(where: { $0.isKeyWindow })?.rootViewController
        while let current = controller {
            if let presented = current.presentedViewController { controller = presented; continue }
            if let navigation = current as? UINavigationController, let top = navigation.topViewController { controller = top; continue }
            if let tabs = current as? UITabBarController, let selected = tabs.selectedViewController { controller = selected; continue }
            break
        }
        return controller
    }

    private func presentAlert(title: String?, text: String?, actions: [(String, UIAlertAction.Style, () -> Void)]) {
        guard let presenter = topController() else { actions.last?.2(); return }
        let alert = UIAlertController(title: title, message: text, preferredStyle: .alert)
        for action in actions { alert.addAction(UIAlertAction(title: action.0, style: action.1) { _ in action.2() }) }
        presenter.present(alert, animated: true)
    }
}

private enum AorusPluginFeatureBroker {
    private struct Definition {
        let id: String
        let category: String
        let type: String
        let minimum: Int?
        let maximum: Int?
        let options: [String]?

        init(_ id: String, _ category: String, _ type: String = "toggle", minimum: Int? = nil, maximum: Int? = nil, options: [String]? = nil) {
            self.id = id
            self.category = category
            self.type = type
            self.minimum = minimum
            self.maximum = maximum
            self.options = options
        }
    }

    private static let definitions: [Definition] = [
        Definition("ghostMode", "privacy"), Definition("ghostChatButton", "privacy"),
        Definition("ghostHideOnline", "privacy"), Definition("alwaysOnline", "privacy"), Definition("blockReadReceipts", "privacy"),
        Definition("hideTyping", "privacy"), Definition("ghostHideStories", "privacy"),
        Definition("ghostHideListened", "privacy"), Definition("antiScreenshot", "privacy"),
        Definition("saveDeletedMessages", "messages"), Definition("saveEditedMessages", "messages"),
        Definition("antiSpamEnabled", "messages"), Definition("translator", "messages"),
        Definition("shareButton", "messages"), Definition("autoReply", "messages"),
        Definition("editLocally", "messages"), Definition("userMessagesInGroup", "messages"),
        Definition("messageSeconds", "messages"), Definition("doubleTapCopy", "messages"),
        Definition("tripleTapDelete", "messages"), Definition("wallEnabled", "messages"),
        Definition("maxMediaQuality", "media"), Definition("downloadAccel", "media"),
        Definition("voiceTranscription", "media"), Definition("videoMessagesRearCamera", "media"),
        Definition("deviceMicrophone", "media"), Definition("voiceTwinEnabled", "media"),
        Definition("voiceTwinPreset", "media", "select", options: ["anonymous", "male", "female", "robot", "child"]),
        Definition("videoMasksEnabled", "media"),
        Definition("videoMaskPreset", "media", "select", options: ["skull", "cyber", "oni", "phantom", "chrome", "aurora", "neonCat", "blur"]),
        Definition("callRecording", "calls"),
        Definition("glassUI", "interface"), Definition("amoledMode", "interface"),
        Definition("profileReportButton", "interface"), Definition("squareAvatars", "interface"),
        Definition("hideCallsTab", "tabs"),
        Definition("hideSearchButton", "tabs"), Definition("hideTabTitles", "tabs"),
        Definition("compactTabBar", "tabs"),
        Definition("streaks", "features"), Definition("siriShortcuts", "features"),
        Definition("cacheAutoClean", "storage"), Definition("cacheCleanInterval", "storage", "number", minimum: 1, maximum: 720),
        Definition("performanceStatsEnabled", "performance"), Definition("performanceShowUptime", "performance"),
        Definition("performanceShowRAM", "performance"), Definition("performanceShowCPU", "performance"),
        Definition("performanceShowFPS", "performance"), Definition("performanceShowBattery", "performance"),
        Definition("performanceShowNetwork", "performance"), Definition("performanceShowDisk", "performance"),
        Definition("performanceShowThermal", "performance"), Definition("performanceShowGraph", "performance"),
        Definition("ramAutoClean", "performance"), Definition("ramCleanInterval", "performance", "number", minimum: 10, maximum: 3600),
        Definition("backgroundNotifications", "performance"),
    ]

    static func snapshot() -> [[String: Any]] {
        let manager = AorusGramManager.shared
        return definitions.compactMap { definition in
            guard let value = value(for: definition.id, manager: manager) else { return nil }
            var result: [String: Any] = [
                "id": definition.id,
                "category": definition.category,
                "type": definition.type,
                "value": value,
                "requiresRestart": false,
            ]
            if let minimum = definition.minimum { result["min"] = minimum }
            if let maximum = definition.maximum { result["max"] = maximum }
            if definition.id == "videoMaskPreset" {
                let custom = AorusCustomMaskStore.records(isRussian: false).map(\.presetKey)
                result["options"] = (definition.options ?? []) + custom
            } else if let options = definition.options {
                result["options"] = options
            }
            return result
        }
    }

    static func set(_ id: String, value: Any) -> Result<[String: Any], Error> {
        guard definitions.contains(where: { $0.id == id }) else {
            return .failure(AorusPluginRequestError("Unknown app feature"))
        }
        let manager = AorusGramManager.shared
        let bool = strictBool(value)
        switch id {
        case "ghostMode": guard let bool else { return typeError() }; manager.ghostMode = bool
        case "ghostChatButton": guard let bool else { return typeError() }; manager.ghostChatButton = bool
        case "ghostHideOnline": guard let bool else { return typeError() }; manager.ghostHideOnline = bool; if bool && manager.ghostMode { manager.alwaysOnline = false }
        case "alwaysOnline": guard let bool else { return typeError() }; manager.alwaysOnline = bool; if bool && manager.ghostMode { manager.ghostHideOnline = false }
        case "blockReadReceipts": guard let bool else { return typeError() }; manager.blockReadReceipts = bool
        case "hideTyping": guard let bool else { return typeError() }; manager.hideTyping = bool
        case "ghostHideStories": guard let bool else { return typeError() }; manager.ghostHideStories = bool
        case "ghostHideListened": guard let bool else { return typeError() }; manager.ghostHideListened = bool
        case "antiScreenshot": guard let bool else { return typeError() }; manager.antiScreenshot = bool
        case "saveDeletedMessages": guard let bool else { return typeError() }; manager.saveDeletedMessages = bool
        case "saveEditedMessages": guard let bool else { return typeError() }; manager.saveEditedMessages = bool
        case "antiSpamEnabled": guard let bool else { return typeError() }; manager.antiSpamEnabled = bool
        case "translator": guard let bool else { return typeError() }; manager.translator = bool
        case "shareButton": guard let bool else { return typeError() }; manager.shareButton = bool
        case "autoReply": guard let bool else { return typeError() }; manager.autoReply = bool
        case "editLocally": guard let bool else { return typeError() }; manager.editLocally = bool
        case "userMessagesInGroup": guard let bool else { return typeError() }; manager.userMessagesInGroup = bool
        case "messageSeconds": guard let bool else { return typeError() }; manager.messageSeconds = bool
        case "doubleTapCopy": guard let bool else { return typeError() }; manager.doubleTapCopy = bool
        case "tripleTapDelete": guard let bool else { return typeError() }; manager.tripleTapDelete = bool
        case "wallEnabled": guard let bool else { return typeError() }; manager.wallEnabled = bool
        case "maxMediaQuality": guard let bool else { return typeError() }; manager.maxMediaQuality = bool
        case "downloadAccel": guard let bool else { return typeError() }; manager.downloadAccel = bool
        case "voiceTranscription": guard let bool else { return typeError() }; manager.voiceTranscription = bool
        case "videoMessagesRearCamera": guard let bool else { return typeError() }; manager.videoMessagesRearCamera = bool
        case "deviceMicrophone": guard let bool else { return typeError() }; manager.deviceMicrophone = bool
        case "voiceTwinEnabled": guard let bool else { return typeError() }; manager.voiceTwinEnabled = bool
        case "videoMasksEnabled": guard let bool else { return typeError() }; manager.videoMasksEnabled = bool
        case "callRecording": guard let bool else { return typeError() }; manager.callRecording = bool
        case "glassUI": guard let bool else { return typeError() }; manager.glassUI = bool
        case "amoledMode": guard let bool else { return typeError() }; manager.amoledMode = bool
        case "profileReportButton": guard let bool else { return typeError() }; manager.profileReportButton = bool
        case "squareAvatars": guard let bool else { return typeError() }; manager.squareAvatars = bool
        case "hideCallsTab": guard let bool else { return typeError() }; manager.hideCallsTab = bool
        case "hideSearchButton": guard let bool else { return typeError() }; manager.hideSearchButton = bool
        case "hideTabTitles": guard let bool else { return typeError() }; manager.hideTabTitles = bool
        case "compactTabBar": guard let bool else { return typeError() }; manager.compactTabBar = bool
        case "streaks": guard let bool else { return typeError() }; manager.streaks = bool
        case "siriShortcuts": guard let bool else { return typeError() }; manager.siriShortcuts = bool
        case "cacheAutoClean": guard let bool else { return typeError() }; manager.cacheAutoClean = bool
        case "performanceStatsEnabled": guard let bool else { return typeError() }; manager.performanceStatsEnabled = bool
        case "performanceShowUptime": guard let bool else { return typeError() }; manager.performanceShowUptime = bool
        case "performanceShowRAM": guard let bool else { return typeError() }; manager.performanceShowRAM = bool
        case "performanceShowCPU": guard let bool else { return typeError() }; manager.performanceShowCPU = bool
        case "performanceShowFPS": guard let bool else { return typeError() }; manager.performanceShowFPS = bool
        case "performanceShowBattery": guard let bool else { return typeError() }; manager.performanceShowBattery = bool
        case "performanceShowNetwork": guard let bool else { return typeError() }; manager.performanceShowNetwork = bool
        case "performanceShowDisk": guard let bool else { return typeError() }; manager.performanceShowDisk = bool
        case "performanceShowThermal": guard let bool else { return typeError() }; manager.performanceShowThermal = bool
        case "performanceShowGraph": guard let bool else { return typeError() }; manager.performanceShowGraph = bool
        case "ramAutoClean": guard let bool else { return typeError() }; manager.ramAutoClean = bool
        case "backgroundNotifications": guard let bool else { return typeError() }; manager.backgroundNotifications = bool
        case "cacheCleanInterval":
            guard let number = strictInt(value), (1...720).contains(number) else { return typeError() }
            manager.cacheCleanInterval = number
        case "ramCleanInterval":
            guard let number = strictInt(value), (10...3600).contains(number) else { return typeError() }
            manager.ramCleanInterval = number
        case "voiceTwinPreset":
            guard let text = value as? String, ["anonymous", "male", "female", "robot", "child"].contains(text) else { return typeError() }
            manager.voiceTwinPreset = text
        case "videoMaskPreset":
            let allowed = ["skull", "cyber", "oni", "phantom", "chrome", "aurora", "neonCat", "blur"] + AorusCustomMaskStore.records(isRussian: false).map(\.presetKey)
            guard let text = value as? String, allowed.contains(text) else { return typeError() }
            manager.videoMaskPreset = text
        default:
            return .failure(AorusPluginRequestError("Unknown app feature"))
        }
        if id == "wallEnabled", let enabled = self.value(for: id, manager: manager) as? Bool {
            NotificationCenter.default.post(
                name: Notification.Name("aorusgram_wall_visibility_changed"),
                object: NSNumber(value: enabled)
            )
        }
        guard let result = snapshot().first(where: { ($0["id"] as? String) == id }) else {
            return .failure(AorusPluginRequestError("App feature is unavailable"))
        }
        return .success(result)
    }

    private static func value(for id: String, manager: AorusGramManager) -> Any? {
        switch id {
        case "ghostMode": return manager.ghostMode
        case "ghostChatButton": return manager.ghostChatButton
        case "ghostHideOnline": return manager.ghostHideOnline
        case "alwaysOnline": return manager.alwaysOnline
        case "blockReadReceipts": return manager.blockReadReceipts
        case "hideTyping": return manager.hideTyping
        case "ghostHideStories": return manager.ghostHideStories
        case "ghostHideListened": return manager.ghostHideListened
        case "antiScreenshot": return manager.antiScreenshot
        case "saveDeletedMessages": return manager.saveDeletedMessages
        case "saveEditedMessages": return manager.saveEditedMessages
        case "antiSpamEnabled": return manager.antiSpamEnabled
        case "translator": return manager.translator
        case "shareButton": return manager.shareButton
        case "autoReply": return manager.autoReply
        case "editLocally": return manager.editLocally
        case "userMessagesInGroup": return manager.userMessagesInGroup
        case "messageSeconds": return manager.messageSeconds
        case "doubleTapCopy": return manager.doubleTapCopy
        case "tripleTapDelete": return manager.tripleTapDelete
        case "wallEnabled": return manager.wallEnabled
        case "maxMediaQuality": return manager.maxMediaQuality
        case "downloadAccel": return manager.downloadAccel
        case "voiceTranscription": return manager.voiceTranscription
        case "videoMessagesRearCamera": return manager.videoMessagesRearCamera
        case "deviceMicrophone": return manager.deviceMicrophone
        case "voiceTwinEnabled": return manager.voiceTwinEnabled
        case "voiceTwinPreset": return manager.voiceTwinPreset
        case "videoMasksEnabled": return manager.videoMasksEnabled
        case "videoMaskPreset": return manager.videoMaskPreset
        case "callRecording": return manager.callRecording
        case "glassUI": return manager.glassUI
        case "amoledMode": return manager.amoledMode
        case "profileReportButton": return manager.profileReportButton
        case "squareAvatars": return manager.squareAvatars
        case "hideCallsTab": return manager.hideCallsTab
        case "hideSearchButton": return manager.hideSearchButton
        case "hideTabTitles": return manager.hideTabTitles
        case "compactTabBar": return manager.compactTabBar
        case "streaks": return manager.streaks
        case "siriShortcuts": return manager.siriShortcuts
        case "cacheAutoClean": return manager.cacheAutoClean
        case "cacheCleanInterval": return manager.cacheCleanInterval
        case "performanceStatsEnabled": return manager.performanceStatsEnabled
        case "performanceShowUptime": return manager.performanceShowUptime
        case "performanceShowRAM": return manager.performanceShowRAM
        case "performanceShowCPU": return manager.performanceShowCPU
        case "performanceShowFPS": return manager.performanceShowFPS
        case "performanceShowBattery": return manager.performanceShowBattery
        case "performanceShowNetwork": return manager.performanceShowNetwork
        case "performanceShowDisk": return manager.performanceShowDisk
        case "performanceShowThermal": return manager.performanceShowThermal
        case "performanceShowGraph": return manager.performanceShowGraph
        case "ramAutoClean": return manager.ramAutoClean
        case "backgroundNotifications": return manager.backgroundNotifications
        case "ramCleanInterval": return manager.ramCleanInterval
        default: return nil
        }
    }

    private static func strictBool(_ value: Any) -> Bool? {
        guard let number = value as? NSNumber, CFGetTypeID(number) == CFBooleanGetTypeID() else { return nil }
        return number.boolValue
    }

    private static func strictInt(_ value: Any) -> Int? {
        guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID() else { return nil }
        let double = number.doubleValue
        guard double.isFinite, double.rounded(.towardZero) == double,
              double >= Double(Int.min), double <= Double(Int.max) else { return nil }
        return Int(double)
    }

    private static func typeError() -> Result<[String: Any], Error> {
        return .failure(AorusPluginRequestError("Invalid value for app feature"))
    }
}

private enum AorusPluginProxyBroker {
    static func snapshot() -> [String: Any] {
        let preferences = AorusConnectionPreferences.shared
        var result: [String: Any] = [
            "enabled": preferences.bypassEnabled,
            "stableCalls": preferences.stableCallsEnabled,
            "autoSwitch": preferences.autoSwitchEnabled,
            "connected": false,
            "servers": [],
        ]
        guard let text = UserDefaults.standard.string(forKey: "aorusgram_atunnel_status"),
              let data = text.data(using: .utf8),
              let object = try? JSONSerialization.jsonObject(with: data),
              let raw = object as? [String: Any] else { return result }
        if let connected = raw["callTunnel"] as? NSNumber,
           CFGetTypeID(connected) == CFBooleanGetTypeID() {
            result["connected"] = connected.boolValue
        }
        if let updatedAt = raw["updatedAt"] as? NSNumber { result["updatedAt"] = updatedAt }
        if let servers = raw["servers"] as? [[String: Any]] {
            result["servers"] = servers.prefix(32).map { server -> [String: Any] in
                var safe: [String: Any] = [:]
                for key in ["id", "country", "region", "routeType", "via", "available", "active", "latencyMs", "jitterMs", "lossCount", "measuredAt"] {
                    if let value = server[key] { safe[key] = value }
                }
                return safe
            }
        }
        return result
    }
}

/// The selected message is provided only when the native menu represents one message.
/// Formatting a plugin described, in Telegram's own terms.
///
/// The offsets arrive in UTF-16 code units, already checked against the text, which is what
/// `MessageTextEntity` counts in too — so the ranges carry over directly. A custom emoji
/// with no sticker pack reference is exactly what Telegram builds for an emoji sent by id.
private func aorusPluginMessageEntities(_ entities: [AorusPluginTextEntity]) -> [MessageTextEntity] {
    return entities.compactMap { entity in
        let range = entity.offset ..< (entity.offset + entity.length)
        switch entity.kind {
        case .bold:
            return MessageTextEntity(range: range, type: .Bold)
        case .italic:
            return MessageTextEntity(range: range, type: .Italic)
        case .underline:
            return MessageTextEntity(range: range, type: .Underline)
        case .strikethrough:
            return MessageTextEntity(range: range, type: .Strikethrough)
        case .spoiler:
            return MessageTextEntity(range: range, type: .Spoiler)
        case .code:
            return MessageTextEntity(range: range, type: .Code)
        case .pre:
            return MessageTextEntity(range: range, type: .Pre(language: entity.language))
        case .blockquote:
            return MessageTextEntity(range: range, type: .BlockQuote(isCollapsed: entity.collapsed))
        case .textLink:
            guard let url = entity.url else { return nil }
            return MessageTextEntity(range: range, type: .TextUrl(url: url))
        case .customEmoji:
            guard let fileId = entity.customEmojiId else { return nil }
            return MessageTextEntity(range: range, type: .CustomEmoji(stickerPack: nil, fileId: fileId))
        }
    }
}

/// What a message has attached, as a plugin sees it.
///
/// Photos and files are two different Telegram types with nothing in common at the call
/// site, so the differences are resolved once here and everything downstream reads the same
/// three things: what it is, where it is on disk if it has been downloaded, and what to call
/// it when it leaves the app.
struct AorusPluginMediaDescription {
    /// A file name somebody else chose, made safe to put in a folder: its last component,
    /// without the dots and slashes that would make it a path.
    static func safeFileName(_ name: String) -> String {
        let last = (name as NSString).lastPathComponent
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: ":", with: "_")
            .trimmingCharacters(in: CharacterSet(charactersIn: ". ").union(.whitespacesAndNewlines))
        return last.isEmpty ? "attachment" : String(last.prefix(128))
    }

    let kind: String
    let payload: [String: Any]
    let path: String?
    let suggestedName: String
    let isImage: Bool

    init?(media: Media, mediaBox: MediaBox) {
        if let image = media as? TelegramMediaImage {
            let representation = image.representations.max(by: { $0.dimensions.width < $1.dimensions.width })
            var value: [String: Any] = ["kind": "photo", "mimeType": "image/jpeg"]
            if let representation {
                value["dimensions"] = [
                    "w": NSNumber(value: representation.dimensions.width),
                    "h": NSNumber(value: representation.dimensions.height),
                ]
            }
            let resolved = representation.flatMap { mediaBox.completedResourcePath($0.resource) }
            if let resolved, let size = try? FileManager.default.attributesOfItem(atPath: resolved)[.size] as? NSNumber {
                value["sizeBytes"] = size
            }
            value["downloaded"] = NSNumber(value: resolved != nil)
            self.kind = "photo"
            self.payload = value
            self.path = resolved
            self.suggestedName = "photo.jpg"
            self.isImage = true
            return
        }
        guard let file = media as? TelegramMediaFile else { return nil }
        var kind = "file"
        if file.isVideo { kind = "video" } else if file.isVoice { kind = "voice" }
        else if file.isMusic { kind = "audio" } else if file.isSticker { kind = "sticker" }
        else if file.isAnimated { kind = "animation" }
        var value: [String: Any] = ["kind": kind, "mimeType": file.mimeType]
        if let size = file.size { value["sizeBytes"] = NSNumber(value: size) }
        for attribute in file.attributes {
            if case let .Video(duration, dimensions, _, _, _, _) = attribute {
                value["duration"] = NSNumber(value: duration)
                value["dimensions"] = ["w": NSNumber(value: dimensions.width), "h": NSNumber(value: dimensions.height)]
            }
            if case let .Audio(_, duration, _, _, _) = attribute {
                value["duration"] = NSNumber(value: duration)
            }
        }
        let resolved = mediaBox.completedResourcePath(file.resource)
        value["downloaded"] = NSNumber(value: resolved != nil)
        if let name = file.fileName, !name.isEmpty { value["name"] = name }
        self.kind = kind
        self.payload = value
        self.path = resolved
        self.suggestedName = file.fileName.flatMap { $0.isEmpty ? nil : $0 } ?? "attachment.\(kind)"
        self.isImage = false
    }
}

/// Answers the document picker once, whichever way it closes. UIKit keeps only a weak
/// delegate, so the runtime holds this for as long as the picker is on screen.
final class AorusPluginFilePickerDelegate: NSObject, UIDocumentPickerDelegate {
    private let directory: URL
    private var answer: ((Result<[String: Any]?, Error>) -> Void)?

    init(directory: URL, answer: @escaping (Result<[String: Any]?, Error>) -> Void) {
        self.directory = directory
        self.answer = answer
        super.init()
    }

    private func finish(_ value: Result<[String: Any]?, Error>) {
        let answer = self.answer
        self.answer = nil
        answer?(value)
    }

    func documentPicker(_ controller: UIDocumentPickerViewController, didPickDocumentsAt urls: [URL]) {
        guard let source = urls.first else { finish(.success(nil)); return }
        let accessed = source.startAccessingSecurityScopedResource()
        DispatchQueue.global(qos: .userInitiated).async {
            // Keep the picker alive while its local copy is being read.
            defer { if accessed { source.stopAccessingSecurityScopedResource() }; withExtendedLifetime(controller) {} }
            let result: Result<[String: Any]?, Error>
            do {
                let handle = try FileHandle(forReadingFrom: source)
                defer { handle.closeFile() }
                let data = try handle.read(upToCount: AorusPluginFiles.maximumFileBytes + 1) ?? Data()
                guard data.count <= AorusPluginFiles.maximumFileBytes else { throw AorusPluginFiles.FileError.tooLarge }
                result = .success(try AorusPluginFiles(directory: self.directory).importData(data, suggestedName: source.lastPathComponent))
            } catch { result = .failure(error) }
            DispatchQueue.main.async { self.finish(result) }
        }
    }

    func documentPickerWasCancelled(_ controller: UIDocumentPickerViewController) {
        finish(.success(nil))
    }

    /// The picker never reached the screen; the request ends here and later callbacks are ignored.
    func abandon(_ error: Error) {
        finish(.failure(error))
    }
}

/// A shortcut a plugin registered, ready to be drawn as a row in Telegram's own settings
/// list. The row is built by the settings screen, which lives in another module and cannot
/// see anything of ours, so everything it needs — including the rendered icon — comes
/// across as plain data and one closure.
public struct AorusPluginSettingsEntry {
    public let title: String
    public let subtitle: String
    public let image: UIImage?
    public let open: () -> Void
}

/// The shortcuts that belong in Telegram's own settings list, in a stable order.
///
/// Only those placed there. A shortcut placed in a section of the AorusGram screen —
/// `interface`, `privacy` and the rest — is drawn in that section and nowhere else; handing
/// every shortcut across here was what drew each one twice, once in each screen.
public func aorusPluginSettingsEntries() -> [AorusPluginSettingsEntry] {
    return AorusPluginRuntimeManager.shared.pluginSettingsShortcuts().filter { $0.shortcut.isInTelegramSettings }.map { item in
        let manifest = AorusPluginStore.shared.manifest(id: item.pluginId)
        let accent = aorusPluginEntryColor(item.shortcut.color ?? manifest?.accent ?? AorusPluginAccent.fallback)
        let symbol = item.shortcut.icon ?? manifest?.icon ?? AorusPluginIcon.fallback
        // The site's own icon when the shortcut asked for it and it has arrived; the glyph
        // until then. The store posts `integrationsChanged` when it lands, and the settings
        // list redraws.
        var image = aorusPluginSettingsRowIcon(symbol, color: accent)
        if item.shortcut.siteIcon, let value = item.shortcut.url, let url = URL(string: value),
           let siteIcon = AorusPluginSiteIcons.shared.icon(for: url) {
            image = aorusPluginSettingsRowTile(siteIcon)
        }
        return AorusPluginSettingsEntry(
            title: item.shortcut.title,
            subtitle: item.shortcut.subtitle ?? "",
            image: image,
            open: {
                AorusPluginRuntimeManager.shared.performSettingsShortcut(pluginId: item.pluginId, id: item.shortcut.id)
            }
        )
    }
}

/// The 30pt rounded tile Telegram draws next to every settings row, with the plugin's own
/// glyph and colour, and the corner Telegram's own tiles have — the one a plugin gave them,
/// when one did. The glyph is drawn on its own first, so that icons a plugin replaced or
/// styled reach it the way they reach Telegram's settings icons, and laid on the tile after.
/// Kept by what it was drawn from: the settings list asks on every layout.
private func aorusPluginSettingsRowIcon(_ symbol: String, color: UIColor) -> UIImage? {
    let radius = aorusPluginSettingsTileRadius()
    let key = "symbol|\(symbol)|\(color.argb)|\(radius)|\(AorusPluginIconValues.revision)"
    if let cached = aorusPluginRowIcons.image(for: key) {
        return cached
    }
    let side = CGSize(width: 30.0, height: 30.0)
    let configuration = UIImage.SymbolConfiguration(pointSize: 17.0, weight: .medium)
    // A glyph newer than this iOS is drawn as the fallback rather than as an empty tile.
    let symbolImage = UIImage(systemName: AorusPluginIcon.normalized(symbol), withConfiguration: configuration)
        ?? UIImage(systemName: AorusPluginIcon.fallback, withConfiguration: configuration)
    let format = UIGraphicsImageRendererFormat.default()
    format.opaque = false
    var glyph: UIImage?
    if let symbolImage {
        let raster = UIGraphicsImageRenderer(size: symbolImage.size, format: format).image { _ in
            symbolImage.withTintColor(.white, renderingMode: .alwaysOriginal).draw(in: CGRect(origin: .zero, size: symbolImage.size))
        }
        glyph = AorusPluginIconValues.own(raster, named: "AorusGram/Settings/Plugins")
    }
    let tile = UIGraphicsImageRenderer(size: side, format: format).image { context in
        UIBezierPath(roundedRect: CGRect(origin: .zero, size: side), cornerRadius: radius).addClip()
        context.cgContext.setFillColor(color.cgColor)
        context.cgContext.fill(CGRect(origin: .zero, size: side))
        guard let glyph else { return }
        let size = glyph.size
        let origin = CGPoint(x: (side.width - size.width) / 2.0, y: (side.height - size.height) / 2.0)
        glyph.draw(in: CGRect(origin: origin, size: size))
    }
    aorusPluginRowIcons.store(tile, for: key)
    return tile
}

/// A site's icon as the same 30pt tile, rounded the same way. A site's icon has colours of its
/// own, so of the styles only the pixel reaches it.
private func aorusPluginSettingsRowTile(_ image: UIImage) -> UIImage? {
    let radius = aorusPluginSettingsTileRadius()
    let key = "site|\(ObjectIdentifier(image).hashValue)|\(radius)|\(AorusPluginIconValues.revision)"
    if let cached = aorusPluginRowIcons.image(for: key) {
        return cached
    }
    let side = CGSize(width: 30.0, height: 30.0)
    let format = UIGraphicsImageRendererFormat.default()
    format.opaque = false
    let tile = UIGraphicsImageRenderer(size: side, format: format).image { _ in
        UIBezierPath(roundedRect: CGRect(origin: .zero, size: side), cornerRadius: radius).addClip()
        image.draw(in: CGRect(origin: .zero, size: side))
    }
    let result = AorusPluginIconValues.own(tile, named: "AorusGram/Settings/Plugins") ?? tile
    aorusPluginRowIcons.store(result, for: key)
    return result
}

/// The corner of Telegram's settings tiles: its own, or the one a plugin's look gave them.
private func aorusPluginSettingsTileRadius() -> CGFloat {
    let values = AorusPluginAppearanceValues.current()
    guard !values.isEmpty, let radius = AorusPluginAppearanceValues.number("settings.iconRadius", in: values) else {
        return 8.0
    }
    return min(15.0, max(0.0, radius))
}

/// The settings rows' tiles, by what they were drawn from. Small, and emptied rather than
/// trimmed: every key names the icons' revision, so an old one is never asked for again.
private final class AorusPluginRowIconCache {
    private let lock = NSLock()
    private var images: [String: UIImage] = [:]

    func image(for key: String) -> UIImage? {
        lock.lock()
        defer { lock.unlock() }
        return images[key]
    }

    func store(_ image: UIImage, for key: String) {
        lock.lock()
        defer { lock.unlock() }
        if images.count >= 64 {
            images.removeAll()
        }
        images[key] = image
    }
}

private let aorusPluginRowIcons = AorusPluginRowIconCache()

private func aorusPluginEntryColor(_ hex: String) -> UIColor {
    guard let value = UInt32(AorusPluginAccent.normalized(hex), radix: 16) else { return .systemPurple }
    return UIColor(
        red: CGFloat((value >> 16) & 0xff) / 255.0,
        green: CGFloat((value >> 8) & 0xff) / 255.0,
        blue: CGFloat(value & 0xff) / 255.0,
        alpha: 1.0
    )
}

public func aorusPluginMessageContextMenuItems(message: EngineRawMessage?) -> [ContextMenuItem] {
    var payload: [String: Any] = ["source": "message"]
    if let message {
        payload["peerId"] = String(message.id.peerId.toInt64())
        payload["namespace"] = message.id.namespace
        payload["messageId"] = message.id.id
        payload["text"] = message.text
    }
    return AorusPluginRuntimeManager.shared.pluginContextActions().map { entry in
        .action(ContextMenuActionItem(text: entry.action.title, icon: { theme in
            aorusPluginMenuIcon(entry.action.icon ?? AorusPluginIcon.fallback, color: theme.contextMenu.primaryColor)
        }, action: { _, complete in
            AorusPluginRuntimeManager.shared.dispatchContextAction(pluginId: entry.pluginId, actionId: entry.action.id, payload: payload)
            complete(.default)
        }))
    }
}

/// An SF Symbol, tinted, as a bitmap the context menu can draw.
///
/// A symbol image carries no `cgImage` — it is drawn from a vector description — so the two
/// obvious approaches both fail here. `withTintColor` keeps the colour as an attribute that
/// only `UIImageView` applies, and the context menu draws the image itself, so the glyph
/// came out black. Telegram's own `generateTintedImage` masks with `image.cgImage!`, which
/// for a symbol is nil and would trap. The symbol is rasterised first, which gives it a
/// `cgImage`, and that raster is then tinted the same way every other item in the menu is.
private func aorusPluginMenuIcon(_ name: String, color: UIColor) -> UIImage? {
    let configuration = UIImage.SymbolConfiguration(pointSize: 22.0, weight: .regular)
    guard let symbol = UIImage(systemName: AorusPluginIcon.normalized(name), withConfiguration: configuration)
            ?? UIImage(systemName: AorusPluginIcon.fallback, withConfiguration: configuration) else {
        return nil
    }
    let size = CGSize(width: max(1.0, symbol.size.width), height: max(1.0, symbol.size.height))
    let format = UIGraphicsImageRendererFormat.default()
    format.opaque = false
    let raster = UIGraphicsImageRenderer(size: size, format: format).image { _ in
        symbol.withRenderingMode(.alwaysTemplate).draw(in: CGRect(origin: .zero, size: size))
    }
    // Replaced or styled like Telegram's own menu icons, when a plugin changes the icons.
    return generateTintedImage(image: AorusPluginIconValues.own(raster, named: "AorusGram/Menu/Plugins") ?? raster, color: color)
}

private final class AorusPluginArtifactPreviewController: QLPreviewController, QLPreviewControllerDataSource {
    private let fileURL: URL

    init(url: URL) {
        self.fileURL = url
        super.init(nibName: nil, bundle: nil)
        self.dataSource = self
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }
    func numberOfPreviewItems(in controller: QLPreviewController) -> Int { 1 }
    func previewController(_ controller: QLPreviewController, previewItemAt index: Int) -> QLPreviewItem { fileURL as NSURL }
}
