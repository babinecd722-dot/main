import Foundation
import Security
import AorusBadge

// Persistent license cache.
//
// The authoritative snapshot is Secure-Enclave wrapped and lives in a this-device-only
// Keychain item. A light, non-sensitive mirror is kept in UserDefaults for fast UI
// reads. The SERVER is the source of truth; this cache exists for UX and a bounded offline grace based on
// server_now / active_until — never raw local time alone.
final class LicenseStore {
    static let shared = LicenseStore()
    private init() {}

    private let lock = NSLock()
    /// Keychain writes, one at a time and in order. Each writes the snapshot as it stands
    /// when its turn comes, so an older write can never land after a newer one, and the
    /// state lock is never held across a Secure Enclave or keychain call -- every feature
    /// check reads that lock.
    private let persistQueue = DispatchQueue(label: "com.aorusgram.license.persist")
    private let kcService = "com.aorusgram.license"
    // One licence covers the whole client, every account signed in to it: there is one
    // snapshot, and switching accounts keeps it.
    private let kcAccount = "cache_v1"
    private let udTelegramKey = "aorusgram_lic_tg_uid"   // non-sensitive UI/id mirror

    struct Snapshot: Codable {
        var statusRaw: String
        var plan: String?
        var activeUntil: Int64?
        var serverNow: Int64?
        var daysLeft: Int?
        var lastCheckWall: Double      // Date().timeIntervalSince1970 at the check
        var telegramUserId: Int64?
        // Tamper / theft protection (optional → old blobs decode and are re-signed).
        var deviceHash: String?        // device this cache belongs to
        var sig: String?               // HMAC over the fields above (key = license key)
        // Time known to have passed since the check, whatever the clock says. Optional,
        // and signed only when present, so blobs written before it still verify.
        var elapsedFloor: LicenseElapsedFloor?
    }

    private var snapshotValue: Snapshot?
    /// The last load could not read the keychain, so nothing is known yet -- which is not
    /// the same as knowing there is no licence. Loaded again once the device is unlocked.
    private var loadDeferred = false
    /// The in-memory verdict has not reached the keychain yet; written again at the next
    /// chance. A successful activation must not be lost to one refused keychain write.
    private var persistPending = false

    var snapshot: Snapshot? {
        lock.lock()
        defer { lock.unlock() }
        return snapshotValue
    }

    /// Whether the stored verdict could not be read yet (the device is still locked).
    var isLoadDeferred: Bool {
        lock.lock()
        defer { lock.unlock() }
        return loadDeferred
    }

    func load() {
        // Integrity + device binding: a tampered blob, or one lifted from another device, is
        // ignored. That only forces a fresh online check; the server verdict restores access.
        // With the device identity itself unreadable nothing can be judged, so nothing is,
        // and the verdict is read again once the device is unlocked.
        guard DeviceFingerprint.isIdentityAvailable else {
            lock.lock()
            snapshotValue = nil
            loadDeferred = true
            lock.unlock()
            return
        }
        switch readVerified() {
        case let .found(snapshot, needsMigration):
            lock.lock()
            snapshotValue = snapshot
            loadDeferred = false
            lock.unlock()
            if needsMigration {
                persistLatest()
            }
        case .absent:
            lock.lock()
            snapshotValue = nil
            loadDeferred = false
            lock.unlock()
        case .unavailable:
            lock.lock()
            snapshotValue = nil
            loadDeferred = true
            lock.unlock()
        }
    }

    /// Loads again what could not be read before, and writes what could not be written.
    /// Called when the device's protected data becomes available and on returning to the app.
    /// Returns true when a verdict that was unknown has just been read.
    @discardableResult
    func recoverAfterUnlock() -> Bool {
        lock.lock()
        let deferred = loadDeferred
        let pending = persistPending
        lock.unlock()
        if deferred {
            load()
            return !isLoadDeferred
        }
        if pending {
            persistQueue.async { [weak self] in
                guard let self else { return }
                self.lock.lock()
                let stillPending = self.persistPending
                self.lock.unlock()
                if stillPending {
                    self.persistLatestOnQueue()
                }
            }
        }
        return false
    }

    /// Whether a response is a verdict worth remembering.
    ///
    /// Two shapes used to overwrite a perfectly good snapshot and cost the user the offline
    /// grace they had paid for:
    ///
    ///   * `.networkError` — which is what an unknown or missing `status` parses to. A 2xx
    ///     body the client could not read is a protocol failure, not the server saying the
    ///     licence has gone; it must leave the last real verdict alone.
    ///   * an ACTIVE status carrying no usable dates. `effectiveOfflineStatus()` needs
    ///     `active_until` and `server_now` to decide anything, so a dateless "paid_active"
    ///     reads as expired the moment it is stored — and it had just replaced a snapshot
    ///     that did not.
    ///
    /// Both are refused here, once, rather than in each of the five callers.
    static func isStorableVerdict(_ response: LicenseResponse) -> Bool {
        if response.status == .networkError { return false }
        guard response.status.allowsAppAccess else { return true }
        guard let until = response.activeUntil, let now = response.serverNow else { return false }
        return until > now
    }

    /// Stores a verdict. Returns whether it reached the keychain; when it did not, the verdict
    /// still holds for this launch and is written again at the next chance.
    @discardableResult
    func save(response: LicenseResponse, telegramUserId: Int64?) -> Bool {
        guard Self.isStorableVerdict(response) else { return false }
        lock.lock()
        let snap = Snapshot(
            statusRaw: response.status.rawValue,
            plan: response.plan,
            activeUntil: response.activeUntil,
            serverNow: response.serverNow,
            daysLeft: response.daysLeft,
            lastCheckWall: Date().timeIntervalSince1970,
            telegramUserId: telegramUserId ?? snapshotValue?.telegramUserId,
            elapsedFloor: .start(uptime: LicenseElapsedFloor.currentUptime())
        )
        snapshotValue = snap
        loadDeferred = false
        lock.unlock()
        let persisted = persistLatest()

        // UI mirror — non-sensitive only.
        let ud = UserDefaults.standard
        ud.set(snap.statusRaw, forKey: "aorusgram_lic_status")
        ud.set(snap.daysLeft ?? -1, forKey: "aorusgram_lic_days_left")

        if let peerId = telegramUserId ?? snap.telegramUserId, peerId != 0 {
            AorusBadge.replaceServerBadges(
                forPeerRawId: peerId,
                badges: response.badges.map { ($0.id.rawValue, $0.until) },
                serverNow: response.serverNow
            )
        }
        if response.status.allowsAppAccess {
            BadgeSnapshotService.shared.licenseDidBecomeActive()
        } else {
            BadgeSnapshotService.shared.licenseDidBecomeInactive()
            AorusBadge.clearServerBadgeSnapshot()
        }
        return persisted
    }

    func clear() {
        lock.lock()
        let clearedPeerId = snapshotValue?.telegramUserId
        snapshotValue = nil
        persistPending = false
        lock.unlock()
        persistQueue.sync {
            let base: [String: Any] = [
                kSecClass as String:       kSecClassGenericPassword,
                kSecAttrService as String: kcService,
                kSecAttrAccount as String: kcAccount,
            ]
            SecItemDelete(base as CFDictionary)
        }
        let ud = UserDefaults.standard
        ud.removeObject(forKey: "aorusgram_lic_status")
        ud.removeObject(forKey: "aorusgram_lic_days_left")
        if let clearedPeerId, clearedPeerId != 0 {
            AorusBadge.replaceServerBadges(
                forPeerRawId: clearedPeerId, badges: [], serverNow: nil
            )
        }
        BadgeSnapshotService.shared.licenseDidBecomeInactive()
        AorusBadge.clearServerBadgeSnapshot()
    }

    // Prefer the id captured with the last license snapshot; fall back to the
    // standalone mirror set right after Telegram login (before any license check).
    var telegramUserId: Int64? {
        if let id = snapshot?.telegramUserId, id != 0 { return id }
        let v = UserDefaults.standard.object(forKey: udTelegramKey) as? NSNumber
        return v.map { $0.int64Value }
    }
    var daysLeft: Int? { snapshot?.daysLeft }

    // Persist the Telegram account id independently of the license snapshot, so the
    // first /license/check, /bootstrap and /activate after login carry the real id. The
    // licence is the client's, so the snapshot stays as it is and only records the account.
    func setTelegramUserId(_ id: Int64) {
        guard id != 0 else { return }
        UserDefaults.standard.set(NSNumber(value: id), forKey: udTelegramKey)
        lock.lock()
        guard var snap = snapshotValue, snap.telegramUserId != id else {
            lock.unlock()
            return
        }
        snap.telegramUserId = id
        snapshotValue = snap
        lock.unlock()
        persistLatest()
    }

    // Estimated current server time = server anchor + elapsed wall clock since the
    // last check. If the clock moved backwards we do NOT extend validity.
    private func estimatedServerNow(_ snap: Snapshot) -> Int64? {
        guard let serverNow = snap.serverNow else { return nil }
        let elapsed = Date().timeIntervalSince1970 - snap.lastCheckWall
        // A wall-clock rollback is not elapsed time. Returning the old anchor here
        // froze the licence at the last successful check and could extend offline
        // access indefinitely. Fail closed and require a fresh signed verdict.
        guard elapsed >= 0, elapsed < Double(Int64.max) else { return nil }
        // A clock set back to somewhere after the check passes the guard above, and
        // with the licence server blocked it kept a trial going for ever. The uptime
        // floor knows better: never count less than has really passed.
        let counted = LicenseElapsedFloor.counted(wallElapsed: elapsed, floor: snap.elapsedFloor)
        guard counted < Double(Int64.max) else { return nil }
        let estimate = serverNow.addingReportingOverflow(Int64(counted))
        return estimate.overflow ? nil : estimate.partialValue
    }

    /// The snapshot with its elapsed floor brought up to now, for reading. Call with the
    /// lock held. Nothing is written: this runs on every feature check. Within one boot the
    /// stored mark gives the same answer however late it is read.
    private func snapshotWithCurrentFloorLocked() -> Snapshot? {
        guard var snap = snapshotValue, let floor = snap.elapsedFloor else { return snapshotValue }
        snap.elapsedFloor = floor.advanced(to: LicenseElapsedFloor.currentUptime())
        return snap
    }

    /// Writes the floor as it stands, so a restart loses only what passed after this. Called
    /// as the app goes to the background and comes back, not from the checks themselves.
    func recordElapsedFloor() {
        lock.lock()
        guard let current = snapshotWithCurrentFloorLocked(), current.elapsedFloor != snapshotValue?.elapsedFloor else {
            lock.unlock()
            return
        }
        snapshotValue = current
        lock.unlock()
        // Off the caller's thread: this runs as the app goes to the background and returns.
        persistQueue.async { [weak self] in self?.persistLatestOnQueue() }
    }

    /// How long the stored licence still has, in seconds, or nil when there is no active
    /// one to count down — no snapshot, no dates, an unusable clock, or already expired.
    ///
    /// Used to arm a timer for the exact moment access ends. Derived from the same
    /// server-anchored estimate `effectiveOfflineStatus()` uses, so the two can never
    /// disagree about when that moment is.
    func secondsUntilOfflineExpiry() -> TimeInterval? {
        lock.lock()
        defer { lock.unlock() }
        guard let snap = snapshotWithCurrentFloorLocked() else { return nil }
        switch LicenseStatus.parse(snap.statusRaw) {
        case .trialActive, .paidActive:
            break
        default:
            return nil
        }
        guard let until = snap.activeUntil, let now = estimatedServerNow(snap), until > now else {
            return nil
        }
        return TimeInterval(until - now)
    }

    // Offline effective status: an active cache is trusted only while active_until
    // has not passed (server-anchored estimate); otherwise it is treated expired.
    func effectiveOfflineStatus() -> LicenseStatus {
        lock.lock()
        let current = snapshotWithCurrentFloorLocked()
        lock.unlock()
        guard let snap = current else { return .notStarted }
        let cached = LicenseStatus.parse(snap.statusRaw)
        switch cached {
        case .trialActive, .paidActive:
            guard let until = snap.activeUntil, let now = estimatedServerNow(snap) else {
                return .expired
            }
            return now < until ? cached : .expired
        default:
            return cached
        }
    }

    func needsRecheck(interval: TimeInterval) -> Bool {
        guard let last = snapshot?.lastCheckWall else { return true }
        let elapsed = Date().timeIntervalSince1970 - last
        return elapsed < 0 || elapsed > interval
    }

    // MARK: - Integrity

    // Canonical, deterministic representation of the signed fields (excludes `sig`).
    private func canonicalString(_ s: Snapshot) -> String {
        var parts: [String] = []
        parts.append(s.statusRaw)
        parts.append(s.plan ?? "")
        parts.append(s.activeUntil.map { String($0) } ?? "")
        parts.append(s.serverNow.map { String($0) } ?? "")
        parts.append(s.daysLeft.map { String($0) } ?? "")
        parts.append(String(format: "%.0f", s.lastCheckWall))
        parts.append(s.telegramUserId.map { String($0) } ?? "")
        parts.append(s.deviceHash ?? "")
        if let floor = s.elapsedFloor {
            parts.append(String(format: "%.3f,%.3f", floor.seconds, floor.uptimeMark))
        }
        return parts.joined(separator: "|")
    }

    // HMAC-SHA256 with the embedded license key. Never logged.
    private func sign(_ s: Snapshot) -> String? {
        return LicenseKeyProvider.withLicenseHmacKey { key in
            LicenseCrypto.hmacSHA256Hex(message: Data(canonicalString(s).utf8), keyBytes: key)
        }
    }

    // MARK: - Persistence

    /// Writes the snapshot as it stands now. Returns whether it reached the keychain.
    @discardableResult
    private func persistLatest() -> Bool {
        return persistQueue.sync { persistLatestOnQueue() }
    }

    @discardableResult
    private func persistLatestOnQueue() -> Bool {
        lock.lock()
        let snap = snapshotValue
        lock.unlock()
        guard let snap else { return true }
        // Never under a stand-in identity: the blob would be bound to a device that is not
        // this one and refused on the next read.
        let written = DeviceFingerprint.isIdentityAvailable && writeKeychain(snap)
        lock.lock()
        // Pending only if what failed is still what is in memory; a newer write has its own turn.
        if snapshotValue?.lastCheckWall == snap.lastCheckWall {
            persistPending = !written
        }
        lock.unlock()
        return written
    }

    // MARK: - Keychain (JSON blob)

    private func writeKeychain(_ snap: Snapshot) -> Bool {
        var s = snap
        s.deviceHash = DeviceFingerprint.deviceHash()
        guard let signature = sign(s) else { return false }
        s.sig = signature
        guard let data = try? JSONEncoder().encode(s) else { return false }
        // The self-describing envelope, for the same reason the VPN store uses it: `bind`
        // returns plaintext when no Secure Enclave key can be had and the reader cannot
        // tell, so a cache written before the device's first unlock became unreadable for
        // good — and an unreadable licence cache is a user losing their offline grace.
        let protectedData = AorusSeKeyBinder.protect(data)
        let base: [String: Any] = [
            kSecClass as String:       kSecClassGenericPassword,
            kSecAttrService as String: kcService,
            kSecAttrAccount as String: kcAccount,
        ]
        // Update in place, and only fall back to adding when there is genuinely nothing
        // there. The old order was delete-then-add with the result thrown away: when the
        // delete succeeded and the add did not, the licence cache was simply gone — and
        // `save` had already returned as if it had been written, so the interface reported
        // a successful activation while the next offline launch had nothing to read.
        let attributes: [String: Any] = [
            kSecValueData as String: protectedData,
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]
        let updated = SecItemUpdate(base as CFDictionary, attributes as CFDictionary)
        if updated == errSecSuccess { return true }
        guard updated == errSecItemNotFound else {
            // Something else went wrong. Whatever is stored is still the last thing that
            // was successfully written, which is better than nothing at all; the caller
            // keeps the write pending and tries again.
            return false
        }
        var add = base
        add[kSecValueData as String] = protectedData
        add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        return SecItemAdd(add as CFDictionary, nil) == errSecSuccess
    }

    private enum StoredVerdict {
        case found(Snapshot, needsMigration: Bool)
        /// Nothing usable is stored: no item, or one that is not this device's or was altered.
        case absent
        /// The keychain could not answer (the device has not been unlocked since it booted).
        case unavailable
    }

    private func readVerified() -> StoredVerdict {
        switch readKeychain() {
        case .unavailable:
            return .unavailable
        case .absent:
            return .absent
        case let .found(s, needsMigration):
            guard let expected = sign(s),
                  let signature = s.sig,
                  signature == expected,
                  s.deviceHash == DeviceFingerprint.deviceHash() else { return .absent }
            return .found(s, needsMigration: needsMigration)
        }
    }

    private func readKeychain() -> StoredVerdict {
        let query: [String: Any] = [
            kSecClass as String:       kSecClassGenericPassword,
            kSecAttrService as String: kcService,
            kSecAttrAccount as String: kcAccount,
            kSecReturnData as String:  true,
            kSecMatchLimit as String:  kSecMatchLimitOne,
        ]
        var result: AnyObject?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        if status == errSecItemNotFound { return .absent }
        guard status == errSecSuccess, let data = result as? Data else { return .unavailable }

        // The current format says how it was protected, so no guessing is involved.
        if let opened = AorusSeKeyBinder.open(data),
           let snapshot = try? JSONDecoder().decode(Snapshot.self, from: opened) {
            return .found(snapshot, needsMigration: false)
        }

        // Written by a build that wrapped with `bind`: ciphertext, or the plaintext its
        // fallback produced. Both are read here and rewritten in the current format.
        if let unbound = AorusSeKeyBinder.unbind(data),
           let snapshot = try? JSONDecoder().decode(Snapshot.self, from: unbound) {
            return .found(snapshot, needsMigration: true)
        }

        // Older still: no wrapping at all. Accepting it is safe because the snapshot
        // carries its own signature over the device hash — a blob that was tampered with
        // fails that check whatever wrapper it arrived in.
        if let snapshot = try? JSONDecoder().decode(Snapshot.self, from: data) {
            return .found(snapshot, needsMigration: true)
        }
        return .absent
    }
}
