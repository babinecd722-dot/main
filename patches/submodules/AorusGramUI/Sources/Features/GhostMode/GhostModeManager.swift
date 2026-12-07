import Foundation
import ObjectiveC
import AorusGram

private func aorusLicenseLocked() -> Bool {
    !AorusLicenseAccess.isAllowed
}

// Ghost Mode: blocks outgoing online presence, read receipts, and typing indicators.
// Works via two complementary layers:
//   1. MTRequestMessageService ObjC swizzle — intercepts serialised MTProto requests
//      BEFORE they leave the process and drops ghost-mode-irrelevant ones.
//   2. UserDefaults flag "aorusgram_ghost_mode" — read by branding.py-injected guards
//      inside AccountStateManager / AccountPresenceManager source patches.
final class GhostModeManager {
    static let shared = GhostModeManager()
    private init() {
        // After a settings load, the Ghost Mode it carried.
        AorusSettingsLifecycle.observe(AorusSettingsLifecycle.didImport) { [weak self] in
            self?.load()
        }
    }

    private(set) var isEnabled: Bool = false {
        didSet {
            let effective = aorusLicenseLocked() ? false : isEnabled
            UserDefaults.standard.set(effective, forKey: "aorusgram_ghost_mode")
            NotificationCenter.default.post(name: .ghostModeChanged, object: effective)
        }
    }

    private(set) var hideLastSeen: Bool = true
    private(set) var blockReadReceipts: Bool = true
    private(set) var hidePeekStatus: Bool = true

    func load() {
        isEnabled = aorusLicenseLocked() ? false : UserDefaults.standard.bool(forKey: "aorusgram_ghost_mode")
    }

    func toggle() { setEnabled(!UserDefaults.standard.bool(forKey: "aorusgram_ghost_mode")) }

    func setEnabled(_ value: Bool) { isEnabled = aorusLicenseLocked() ? false : value }

    func configure(hideLastSeen: Bool, blockReadReceipts: Bool, hidePeekStatus: Bool) {
        self.hideLastSeen = hideLastSeen
        self.blockReadReceipts = blockReadReceipts
        self.hidePeekStatus = hidePeekStatus
        UserDefaults.standard.set(hideLastSeen,     forKey: "aorusgram_ghost_hide_last_seen")
        UserDefaults.standard.set(blockReadReceipts, forKey: "aorusgram_ghost_block_read")
        UserDefaults.standard.set(hidePeekStatus,   forKey: "aorusgram_ghost_hide_typing")
    }

    func shouldSendOnlinePresence() -> Bool  { aorusLicenseLocked() ? true : !isEnabled }
    func shouldSendReadReceipt(peerId: Int64) -> Bool {
        guard !aorusLicenseLocked() else { return true }
        guard isEnabled else { return true }
        return !(UserDefaults.standard.object(forKey: "aorusgram_ghost_block_read") as? Bool ?? true)
    }
    func shouldSendTypingIndicator() -> Bool {
        guard !aorusLicenseLocked() else { return true }
        guard isEnabled else { return true }
        return !(UserDefaults.standard.object(forKey: "aorusgram_ghost_hide_typing") as? Bool ?? true)
    }
}

extension Notification.Name {
    static let ghostModeChanged = Notification.Name("aorusgram_ghost_mode_changed")
}
