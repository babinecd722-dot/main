import Foundation
import UIKit
import Display
import AorusGram

// MARK: - Central Config

public final class AorusGramManager {
    public static let shared = AorusGramManager()
    private init() {
        load()
        // After a settings load, every switch it carried: the flat keys and what this manager
        // drives live (Anti-Screenshot) follow at once, and the screens hear of it.
        NotificationCenter.default.addObserver(
            forName: AorusSettingsLifecycle.didImport, object: nil, queue: .main
        ) { [weak self] _ in
            // A save without the table is one from before any switch was touched: the defaults.
            if UserDefaults.standard.dictionary(forKey: "aorusgram_settings_v1") == nil {
                UserDefaults.standard.set([String: Any](), forKey: "aorusgram_settings_v1")
            }
            self?.load()
            self?.save()
        }
        // Ghost Mode switched from outside these settings: the Siri shortcut goes through the
        // core module's GhostModeManager, which writes only the flat key. The next save of any
        // switch here wrote the old value back over it, and this page kept showing it.
        NotificationCenter.default.addObserver(
            forName: NSNotification.Name("aorusgram_ghost_mode_changed"), object: nil, queue: .main
        ) { [weak self] note in
            guard let self, !self.licenseLocked, let value = note.object as? Bool, value != self.ghostMode else { return }
            self.ghostMode = value
        }
        // License kill-switch (in-memory side effects). LicenseGate already forces every
        // flat aorusgram_* flag OFF / restores them on the lock flag; here we only handle
        // state that a raw key write can't revert: Anti-Screenshot is applied by a live
        // manager, so it must be explicitly disabled while locked and re-applied on unlock.
        NotificationCenter.default.addObserver(
            forName: NSNotification.Name("aorusgram.licenseLockChanged"), object: nil, queue: .main
        ) { [weak self] note in
            let locked = (note.userInfo?["locked"] as? Bool) ?? false
            if locked {
                AorusGram.AntiScreenshotManager.shared.disable()
                self?.mirrorFlatKeys()
            } else {
                self?.save()   // flags restored by LicenseGate → re-apply real in-memory state
            }
        }
    }

    public let version = "1.0.0"
    public let channelURL = "https://t.me/aorusgram"
    public let channelUsername = "aorusgram"

    // MARK: - Feature flags

    public var ghostMode: Bool        = false { didSet { save() } }
    // The ghost beside a chat's avatar, which turns Ghost Mode off for that chat alone. Only
    // offered while Ghost Mode is on. Off, every chat follows Ghost Mode and the chats turned
    // off from the button are kept, so turning it back on finds them as they were left.
    public var ghostChatButton: Bool  = true  { didSet { save() } }
    // What Ghost Mode hides, each on its own (docs/ghost-mode.md). All of it by default, as
    // Ghost Mode always did; listening to voice and video messages is new and hidden too.
    public var ghostHideOnline: Bool   = true  { didSet { save() } }
    // Always Online: the account keeps broadcasting "online" in front and in the background,
    // where the app keeps itself running for it (TelegramUI/AorusBackgroundPresence.swift). It
    // cannot be on with Ghost Mode's "Online Status", which does the opposite, so the two
    // settings turn each other off; the native presence manager reads the flat key
    // `aorusgram_always_online`.
    public var alwaysOnline: Bool      = false { didSet { save() } }
    public var blockReadReceipts: Bool = true  { didSet { save() } }
    public var hideTyping: Bool        = true  { didSet { save() } }
    public var ghostHideStories: Bool  = true  { didSet { save() } }
    public var ghostHideListened: Bool = true  { didSet { save() } }
    public var saveDeletedMessages: Bool = true { didSet { save() } }
    public var saveEditedMessages: Bool = true { didSet { save() } }
    public var maxMediaQuality: Bool   = true  { didSet { save() } }
    public var antiSpamEnabled: Bool   = true  { didSet { save() } }
    public var downloadAccel: Bool     = true  { didSet { save() } }
    public var glassUI: Bool           = true  { didSet { save() } }
    public var amoledMode: Bool        = false { didSet { save() } }
    public var profileReportButton: Bool = false { didSet { save() } }
    public var hideCallsTab: Bool      = false { didSet { save() } }
    public var hideSearchButton: Bool  = false { didSet { save() } }
    public var hideTabTitles: Bool     = false { didSet { save() } }
    public var compactTabBar: Bool     = false { didSet { save() } }
    private enum ChannelTab { case wall, news, hidden }
    private var channelTab: ChannelTab = .wall
    private var accountsWithNewsFeed = Set<Int64>()

    public func setNewsFeedAvailable(_ available: Bool, accountId: Int64) {
        guard available != isNewsFeedAvailable(accountId: accountId) else { return }
        if available {
            accountsWithNewsFeed.insert(accountId)
        } else {
            accountsWithNewsFeed.remove(accountId)
        }
        NotificationCenter.default.post(name: .aorusSettingsChanged, object: nil)
    }

    func isNewsFeedAvailable(accountId: Int64) -> Bool {
        return accountsWithNewsFeed.contains(accountId)
    }

    public var wallEnabled: Bool {
        get { channelTab == .wall }
        set {
            if newValue { setChannelTab(.wall) }
            else if wallEnabled { setChannelTab(.hidden) }
        }
    }

    public var newsFeedEnabled: Bool {
        get { channelTab == .news }
        set {
            if newValue { setChannelTab(.news) }
            else if newsFeedEnabled { setChannelTab(.hidden) }
        }
    }

    private func setChannelTab(_ tab: ChannelTab) {
        guard channelTab != tab else { return }
        channelTab = tab
        save()
    }
    public var voiceTranscription: Bool = false { didSet { save() } }
    public var translator: Bool        = false { didSet { save() } }
    // Native share button on posts — decoupled from the translator; on by default (stock).
    public var shareButton: Bool       = true  { didSet { save() } }
    public var videoMessagesRearCamera: Bool = true { didSet { save() } }
    public var deviceMicrophone: Bool = false { didSet { save() } }
    public var antiScreenshot: Bool    = false { didSet { save() } }
    public var callRecording: Bool     = false { didSet { save() } }
    public var streaks: Bool           = false { didSet { save() } }
    public var siriShortcuts: Bool     = false { didSet { save() } }
    public var squareAvatars: Bool     = false { didSet { save() } }
    public var autoReply: Bool         = false { didSet { save() } }

    // Local editing — context-menu action to edit any message in the local DB only.
    public var editLocally: Bool       = false { didSet { save() } }

    // "User's messages" — context-menu action (groups only) to open a chat-like
    // screen with all of one user's messages in that group.
    public var userMessagesInGroup: Bool = false { didSet { save() } }
    public var messageSeconds: Bool       = false { didSet { save() } }

    // Message tap gestures (opt-in, off by default).
    public var doubleTapCopy: Bool     = false { didSet { save() } }
    public var tripleTapDelete: Bool   = false { didSet { save() } }

    // Cache auto-cleaning (Performance section). On the chosen interval (in
    // hours) it wipes the deleted-messages cache and URL/media caches.
    public var cacheAutoClean: Bool    = false { didSet { save() } }
    public var cacheCleanInterval: Int = 24    { didSet { save() } }   // hours

    // Performance HUD (Performance section). The main switch is opt-in, while
    // individual metrics default on so the first enable shows a useful dashboard.
    public var performanceStatsEnabled: Bool = false { didSet { save() } }
    public var performanceShowUptime: Bool   = true  { didSet { save() } }
    public var performanceShowRAM: Bool      = true  { didSet { save() } }
    public var performanceShowCPU: Bool      = true  { didSet { save() } }
    public var performanceShowFPS: Bool      = true  { didSet { save() } }
    public var performanceShowBattery: Bool  = true  { didSet { save() } }
    public var performanceShowNetwork: Bool  = true  { didSet { save() } }
    public var performanceShowDisk: Bool     = true  { didSet { save() } }
    public var performanceShowThermal: Bool  = true  { didSet { save() } }
    public var performanceShowGraph: Bool    = true  { didSet { save() } }
    public var ramAutoClean: Bool            = false { didSet { save() } }
    public var ramCleanInterval: Int         = 60    { didSet { save() } }   // seconds
    // Background Notifications: the app stays connected once it is in the background and
    // shows each message itself (TelegramUI/AorusBackgroundPresence.swift reads the flat key
    // `aorusgram_background_notifications`). Opt-in: it keeps the app running.
    public var backgroundNotifications: Bool = false { didSet { save() } }

    // Voice Twin — pitch/character transform applied to OUTGOING voice messages.
    // preset ∈ {"anonymous","male","female","robot","child"}; "high" is accepted as legacy child.
    public var voiceTwinEnabled: Bool  = false        { didSet { save() } }
    public var voiceTwinPreset: String = "anonymous"  { didSet { save() } }

    // Video masks — rendered locally into outgoing call and round-video frames.
    // These two live ONLY in UserDefaults, unlike every other setting here.
    //
    // The mask strip inside a call writes them from a leaf module that cannot reach this
    // class. A second copy in the manager's dictionary would go stale the moment the user
    // picked a mask mid-call, and the next unrelated setting change would call save() and
    // write that stale copy straight back over their choice.
    public var videoMasksEnabled: Bool {
        get { !licenseLocked && UserDefaults.standard.bool(forKey: "aorusgram_video_masks_enabled") }
        set { UserDefaults.standard.set(newValue, forKey: "aorusgram_video_masks_enabled") }
    }
    public var videoMaskPreset: String {
        get { UserDefaults.standard.string(forKey: "aorusgram_video_mask_preset") ?? "skull" }
        set { UserDefaults.standard.set(newValue, forKey: "aorusgram_video_mask_preset") }
    }

    private let key = "aorusgram_settings_v1"
    private var licenseLocked: Bool {
        return !AorusLicenseAccess.isAllowed
    }

    private func effective(_ value: Bool) -> Bool {
        licenseLocked ? false : value
    }

    private func mirrorFlatKeys() {
        let ud = UserDefaults.standard
        ud.set(effective(ghostMode),           forKey: "aorusgram_ghost_mode")
        ud.set(ghostChatButton,                forKey: "aorusgram_ghost_chat_button")
        // Read by the guards in TelegramCore, next to the master key above (aorus_branding.py).
        ud.set(ghostHideOnline,                forKey: "aorusgram_ghost_conceal_online")
        // A feature of its own, so it follows the licence like the other features do.
        ud.set(effective(alwaysOnline),        forKey: "aorusgram_always_online")
        ud.set(effective(backgroundNotifications), forKey: "aorusgram_background_notifications")
        ud.set(blockReadReceipts,              forKey: "aorusgram_ghost_conceal_read")
        ud.set(hideTyping,                     forKey: "aorusgram_ghost_conceal_typing")
        ud.set(ghostHideStories,               forKey: "aorusgram_ghost_conceal_stories")
        ud.set(ghostHideListened,              forKey: "aorusgram_ghost_conceal_listened")
        ud.set(effective(saveDeletedMessages), forKey: "aorusgram_feature_deleted_messages")
        ud.set(effective(saveEditedMessages),  forKey: "aorusgram_feature_edited_messages")
        ud.set(effective(antiScreenshot),      forKey: "aorusgram_feature_anti_screenshot")
        ud.set(effective(callRecording),       forKey: "aorusgram_feature_call_recording")
        ud.set(effective(voiceTranscription),  forKey: "aorusgram_feature_voice_transcription")
        ud.set(effective(translator),          forKey: "aorusgram_feature_translator")
        ud.set(effective(shareButton),         forKey: "aorusgram_share_button")
        ud.set(effective(videoMessagesRearCamera), forKey: "aorusgram_video_messages_rear_camera")
        ud.set(effective(deviceMicrophone),  forKey: "aorusgram_device_microphone")
        ud.set(effective(autoReply),           forKey: "aorusgram_feature_auto_reply")
        ud.set(effective(maxMediaQuality),     forKey: "aorusgram_feature_max_media_quality")
        ud.set(effective(antiSpamEnabled),     forKey: "aorusgram_feature_anti_spam")
        ud.set(effective(downloadAccel),       forKey: "aorusgram_feature_download_accel")
        let glassChanged = (ud.object(forKey: "aorusgram_feature_glass_ui") as? Bool ?? true) != glassUI
        ud.set(glassUI,                        forKey: "aorusgram_feature_glass_ui")
        if glassChanged {
            NotificationCenter.default.post(name: AorusPluginAppearanceValues.glassDidChangeNotification, object: nil)
        }
        ud.set(effective(amoledMode),          forKey: "aorusgram_amoled")
        ud.set(effective(profileReportButton), forKey: "aorusgram_profile_report_button")
        ud.set(effective(hideCallsTab),        forKey: "aorusgram_hide_calls_tab")
        ud.set(effective(hideSearchButton),    forKey: "aorusgram_hide_search_button")
        ud.set(effective(hideTabTitles),       forKey: "aorusgram_hide_tab_titles")
        ud.set(effective(compactTabBar),        forKey: "aorusgram_compact_tab_bar")
        let wall = effective(wallEnabled)
        let news = effective(newsFeedEnabled)
        let channelTabChanged = (ud.object(forKey: "aorusgram_wall_enabled") as? Bool ?? true) != wall
            || ud.bool(forKey: "aorusgram_news_feed_enabled") != news
        ud.set(wall, forKey: "aorusgram_wall_enabled")
        ud.set(news, forKey: "aorusgram_news_feed_enabled")
        if channelTabChanged {
            NotificationCenter.default.post(name: Notification.Name("aorusgram_wall_visibility_changed"), object: nil)
        }
        ud.set(effective(streaks),             forKey: "aorusgram_feature_streaks")
        ud.set(effective(siriShortcuts),       forKey: "aorusgram_feature_siri_shortcuts")
        // MAX draws its avatars round, whatever was chosen for the other interfaces.
        ud.set(effective(squareAvatars) && !AorusMaxInterface.isEnabled, forKey: "aorusgram_square_avatars")
        ud.set(effective(editLocally),         forKey: "aorusgram_feature_edit_locally")
        ud.set(effective(userMessagesInGroup), forKey: "aorusgram_feature_user_messages")
        ud.set(effective(messageSeconds),      forKey: "aorusgram_feature_message_seconds")
        ud.set(effective(doubleTapCopy),       forKey: "aorusgram_feature_double_copy")
        ud.set(effective(tripleTapDelete),     forKey: "aorusgram_feature_triple_delete")
        ud.set(effective(voiceTwinEnabled),    forKey: "aorusgram_voice_twin_enabled")
        ud.set(voiceTwinPreset,                forKey: "aorusgram_voice_twin_preset")
    }

    /// Set while `load()` reads the table back. Every switch it assigns has a `didSet` that
    /// saves, and a save writes the whole table, the flat keys, Anti-Screenshot and tells every
    /// screen and plugin that a setting changed: fifty of those for one read, at launch and at
    /// every settings load. While it is set a save does nothing; whoever loads saves once after.
    private var isLoading = false

    private func load() {
        // Always mirror current values to the flat keys read by source patches —
        // this also catches fresh installs where the dictionary doesn't exist yet
        // (defaults apply, then save() is called once).
        isLoading = true
        defer {
            isLoading = false
            mirrorFlatKeys()
        }
        guard let d = UserDefaults.standard.dictionary(forKey: key) else { return }
        ghostMode           = d["ghostMode"]           as? Bool ?? false
        ghostChatButton     = d["ghostChatButton"]     as? Bool ?? true
        ghostHideOnline     = d["ghostHideOnline"]     as? Bool ?? true
        alwaysOnline        = d["alwaysOnline"]        as? Bool ?? false
        blockReadReceipts   = d["blockReadReceipts"]   as? Bool ?? true
        hideTyping          = d["hideTyping"]          as? Bool ?? true
        ghostHideStories    = d["ghostHideStories"]    as? Bool ?? true
        ghostHideListened   = d["ghostHideListened"]   as? Bool ?? true
        saveDeletedMessages = d["saveDeletedMessages"] as? Bool ?? true
        saveEditedMessages  = d["saveEditedMessages"]  as? Bool ?? true
        maxMediaQuality     = d["maxMediaQuality"]     as? Bool ?? true
        antiSpamEnabled     = d["antiSpamEnabled"]     as? Bool ?? true
        downloadAccel       = d["downloadAccel"]       as? Bool ?? true
        glassUI             = d["glassUI"]             as? Bool ?? true
        amoledMode          = d["amoledMode"]          as? Bool ?? false
        profileReportButton = d["profileReportButton"] as? Bool ?? false
        hideCallsTab        = d["hideCallsTab"]        as? Bool ?? false
        hideSearchButton    = d["hideSearchButton"]    as? Bool ?? false
        hideTabTitles       = d["hideTabTitles"]       as? Bool ?? false
        compactTabBar       = d["compactTabBar"]       as? Bool ?? false
        if d["newsFeedEnabled"] as? Bool == true {
            channelTab = .news
        } else {
            channelTab = (d["wallEnabled"] as? Bool ?? true) ? .wall : .hidden
        }
        voiceTranscription  = d["voiceTranscription"]  as? Bool ?? false
        translator          = d["translator"]          as? Bool ?? false
        shareButton         = d["shareButton"]         as? Bool ?? true
        videoMessagesRearCamera = d["videoMessagesRearCamera"] as? Bool ?? true
        deviceMicrophone    = d["deviceMicrophone"]    as? Bool ?? false
        antiScreenshot      = d["antiScreenshot"]      as? Bool ?? false
        callRecording       = d["callRecording"]       as? Bool ?? false
        streaks             = d["streaks"]             as? Bool ?? false
        siriShortcuts       = d["siriShortcuts"]       as? Bool ?? false
        squareAvatars       = d["squareAvatars"]       as? Bool ?? false
        autoReply           = d["autoReply"]           as? Bool ?? false
        editLocally         = d["editLocally"]         as? Bool ?? false
        userMessagesInGroup = d["userMessagesInGroup"] as? Bool ?? false
        messageSeconds      = d["messageSeconds"]      as? Bool ?? false
        doubleTapCopy       = d["doubleTapCopy"]       as? Bool ?? false
        tripleTapDelete     = d["tripleTapDelete"]     as? Bool ?? false
        cacheAutoClean      = d["cacheAutoClean"]      as? Bool ?? false
        // Bounded on the way in: a stored value out of range (a corrupt defaults file, a value
        // from a build with a different slider) must never reach the hours×3600 that schedules the
        // timer, where a large Int traps. 1 hour to a year is the slider's own range.
        cacheCleanInterval  = min(8760, max(1, d["cacheCleanInterval"] as? Int ?? 24))
        performanceStatsEnabled = d["performanceStatsEnabled"] as? Bool ?? false
        performanceShowUptime   = d["performanceShowUptime"]   as? Bool ?? true
        performanceShowRAM      = d["performanceShowRAM"]      as? Bool ?? true
        performanceShowCPU      = d["performanceShowCPU"]      as? Bool ?? true
        performanceShowFPS      = d["performanceShowFPS"]      as? Bool ?? true
        performanceShowBattery  = d["performanceShowBattery"]  as? Bool ?? true
        performanceShowNetwork  = d["performanceShowNetwork"]  as? Bool ?? true
        performanceShowDisk     = d["performanceShowDisk"]     as? Bool ?? true
        performanceShowThermal  = d["performanceShowThermal"]  as? Bool ?? true
        performanceShowGraph    = d["performanceShowGraph"]    as? Bool ?? true
        ramAutoClean            = d["ramAutoClean"]            as? Bool ?? false
        // Bounded like the cache interval: 30 seconds to a day, so a stored value out of range
        // cannot schedule nonsense.
        ramCleanInterval        = min(86_400, max(30, d["ramCleanInterval"] as? Int ?? 60))
        backgroundNotifications = d["backgroundNotifications"] as? Bool ?? false
        voiceTwinEnabled    = d["voiceTwinEnabled"]    as? Bool   ?? false
        voiceTwinPreset     = d["voiceTwinPreset"]     as? String ?? "anonymous"
        // Preset names that shipped in older builds, migrated in place. The value now lives
        // in UserDefaults, so this rewrites it there rather than in the dictionary.
        switch videoMaskPreset {
        case "demon": videoMaskPreset = "oni"
        case "incognito": videoMaskPreset = "cyber"
        case "halo": videoMaskPreset = "aurora"
        default: break
        }
    }

    private func save() {
        guard !isLoading else { return }
        UserDefaults.standard.set([
            "ghostMode":           ghostMode,
            "ghostChatButton":     ghostChatButton,
            "ghostHideOnline":     ghostHideOnline,
            "alwaysOnline":        alwaysOnline,
            "blockReadReceipts":   blockReadReceipts,
            "hideTyping":          hideTyping,
            "ghostHideStories":    ghostHideStories,
            "ghostHideListened":   ghostHideListened,
            "saveDeletedMessages": saveDeletedMessages,
            "saveEditedMessages":  saveEditedMessages,
            "maxMediaQuality":     maxMediaQuality,
            "antiSpamEnabled":     antiSpamEnabled,
            "downloadAccel":       downloadAccel,
            "glassUI":             glassUI,
            "amoledMode":          amoledMode,
            "profileReportButton": profileReportButton,
            "hideCallsTab":        hideCallsTab,
            "hideSearchButton":    hideSearchButton,
            "hideTabTitles":       hideTabTitles,
            "compactTabBar":       compactTabBar,
            "wallEnabled":         wallEnabled,
            "newsFeedEnabled":     newsFeedEnabled,
            "voiceTranscription":  voiceTranscription,
            "translator":          translator,
            "shareButton":         shareButton,
            "videoMessagesRearCamera": videoMessagesRearCamera,
            "deviceMicrophone":    deviceMicrophone,
            "antiScreenshot":      antiScreenshot,
            "callRecording":       callRecording,
            "streaks":             streaks,
            "siriShortcuts":       siriShortcuts,
            "squareAvatars":       squareAvatars,
            "autoReply":           autoReply,
            "editLocally":         editLocally,
            "userMessagesInGroup": userMessagesInGroup,
            "messageSeconds":      messageSeconds,
            "doubleTapCopy":       doubleTapCopy,
            "tripleTapDelete":     tripleTapDelete,
            "cacheAutoClean":      cacheAutoClean,
            "cacheCleanInterval":  cacheCleanInterval,
            "performanceStatsEnabled": performanceStatsEnabled,
            "performanceShowUptime":   performanceShowUptime,
            "performanceShowRAM":      performanceShowRAM,
            "performanceShowCPU":      performanceShowCPU,
            "performanceShowFPS":      performanceShowFPS,
            "performanceShowBattery":  performanceShowBattery,
            "performanceShowNetwork":  performanceShowNetwork,
            "performanceShowDisk":     performanceShowDisk,
            "performanceShowThermal":  performanceShowThermal,
            "performanceShowGraph":    performanceShowGraph,
            "ramAutoClean":            ramAutoClean,
            "ramCleanInterval":        ramCleanInterval,
            "backgroundNotifications": backgroundNotifications,
            "voiceTwinEnabled":    voiceTwinEnabled,
            "voiceTwinPreset":     voiceTwinPreset,
        ], forKey: key)

        mirrorFlatKeys()

        // Never turn Anti-Screenshot on while the subscription is locked.
        if antiScreenshot && !licenseLocked {
            AorusGram.AntiScreenshotManager.shared.enable()
        } else {
            AorusGram.AntiScreenshotManager.shared.disable()
        }

        NotificationCenter.default.post(name: .aorusSettingsChanged, object: nil)
    }

    // MARK: - Ghost Mode

    public func shouldSendOnlinePresence() -> Bool  { licenseLocked ? true : (!ghostMode || !ghostHideOnline) }
    public func shouldSendReadReceipt() -> Bool     { licenseLocked ? true : (!ghostMode || !blockReadReceipts) }
    public func shouldSendTypingIndicator() -> Bool { licenseLocked ? true : (!ghostMode || !hideTyping) }

    // MARK: - Bootstrap (call from AppDelegate/AppLock)

    public func bootstrap() {
        if effective(siriShortcuts)  { donateSiriShortcuts() }
    }

    private func donateSiriShortcuts() {
        let activity = NSUserActivity(activityType: "com.aorusgram.ToggleGhostMode")
        activity.title = "Включить режим призрака"
        activity.isEligibleForPrediction = true
        // suggestedInvocationPhrase requires Intents framework — skip to avoid dep
        activity.becomeCurrent()
    }
}

public extension Notification.Name {
    static let aorusSettingsChanged = Notification.Name("aorusgram_settings_changed")
}
