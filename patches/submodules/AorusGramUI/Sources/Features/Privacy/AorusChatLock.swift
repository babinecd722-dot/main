import Darwin
import Foundation
import UIKit
import LocalAuthentication
import AorusGram

// AorusGram: account-scoped Chat Protection.
//
// Persistent state is separated by Telegram account id. Unlock timestamps remain memory-only,
// so terminating the app always restores protection.
public final class AorusChatLock {
    public static let shared = AorusChatLock()

    private static let legacyEnabledKey = "aorusgram_chat_lock_enabled"
    private static let legacyPeersKey = "aorusgram_chat_lock_peers"
    private static let migrationKey = "aorusgram_chat_lock_account_scope_migrated"

    public static let changedNotification = Notification.Name("aorusgram_chat_lock_changed")
    public static let gracePeriod: TimeInterval = 10 * 60

    private static var lastUnlock: [Int64: TimeInterval] = [:]
    private static var promptingAccounts = Set<Int64>()
    private static var cachedEnabled: [Int64: Bool] = [:]
    private static var cachedIds: [Int64: Set<Int64>] = [:]
    private static var expiryGeneration: [Int64: Int] = [:]
    private static let stateLock = NSRecursiveLock()
    private static let secondsPerTick: Double = {
        var timebase = mach_timebase_info_data_t()
        mach_timebase_info(&timebase)
        return Double(timebase.numer) / Double(timebase.denom) / 1_000_000_000
    }()

    private init() {}

    /// After a settings load the locked chats are read again, from what it stored.
    private static let settingsLoadObserver: Void = {
        AorusSettingsLifecycle.observe(AorusSettingsLifecycle.didImport) {
            AorusChatLock.withStateLock {
                AorusChatLock.cachedEnabled = [:]
                AorusChatLock.cachedIds = [:]
            }
            NotificationCenter.default.post(name: AorusChatLock.changedNotification, object: nil)
        }
    }()

    private static func withStateLock<T>(_ body: () -> T) -> T {
        _ = settingsLoadObserver
        stateLock.lock()
        defer { stateLock.unlock() }
        return body()
    }

    private static func enabledKey(accountId: Int64) -> String {
        return "\(legacyEnabledKey)_\(accountId)"
    }

    private static func peersKey(accountId: Int64) -> String {
        return "\(legacyPeersKey)_\(accountId)"
    }

    /// Move pre-account-scoping state to the first account that opens it. Removing the legacy
    /// keys prevents the same protected-peer list from leaking into every other account.
    private static func migrateLegacyIfNeeded(accountId: Int64) {
        let defaults = UserDefaults.standard
        guard !defaults.bool(forKey: migrationKey) else { return }

        let scopedEnabledKey = enabledKey(accountId: accountId)
        let scopedPeersKey = peersKey(accountId: accountId)
        if defaults.object(forKey: scopedEnabledKey) == nil,
           let enabled = defaults.object(forKey: legacyEnabledKey) as? Bool {
            defaults.set(enabled, forKey: scopedEnabledKey)
        }
        if defaults.object(forKey: scopedPeersKey) == nil,
           let peers = defaults.array(forKey: legacyPeersKey) {
            defaults.set(peers, forKey: scopedPeersKey)
        }
        defaults.removeObject(forKey: legacyEnabledKey)
        defaults.removeObject(forKey: legacyPeersKey)
        defaults.set(true, forKey: migrationKey)
        defaults.synchronize()
    }

    // MARK: - State

    public static func isEnabled(accountId: Int64) -> Bool {
        return withStateLock {
            migrateLegacyIfNeeded(accountId: accountId)
            if let cached = cachedEnabled[accountId] {
                return cached
            }
            let value = UserDefaults.standard.bool(forKey: enabledKey(accountId: accountId))
            cachedEnabled[accountId] = value
            return value
        }
    }

    public static func setEnabled(_ value: Bool, accountId: Int64) {
        guard !value || AorusLicenseAccess.isAllowed else { return }
        withStateLock {
            guard !settingsRequireAuth(accountId: accountId) else { return }
            migrateLegacyIfNeeded(accountId: accountId)
            UserDefaults.standard.set(value, forKey: enabledKey(accountId: accountId))
            UserDefaults.standard.synchronize()
            cachedEnabled[accountId] = value
            if value {
                markUnlocked(accountId: accountId)
            } else {
                resetGracePeriod(accountId: accountId)
            }
            notifyChanged(accountId: accountId)
        }
    }

    public static func lockedPeerIds(accountId: Int64) -> [Int64] {
        return withStateLock {
            migrateLegacyIfNeeded(accountId: accountId)
            guard let raw = UserDefaults.standard.array(forKey: peersKey(accountId: accountId)) as? [NSNumber] else {
                return []
            }
            return raw.map(\.int64Value)
        }
    }

    private static func setLockedPeerIds(_ ids: [Int64], accountId: Int64) {
        UserDefaults.standard.set(ids.map { NSNumber(value: $0) }, forKey: peersKey(accountId: accountId))
        UserDefaults.standard.synchronize()
        cachedIds[accountId] = Set(ids)
    }

    private static func lockedIdSet(accountId: Int64) -> Set<Int64> {
        return withStateLock {
            if let cached = cachedIds[accountId] {
                return cached
            }
            let set = Set(lockedPeerIds(accountId: accountId))
            cachedIds[accountId] = set
            return set
        }
    }

    public static func add(accountId: Int64, peerId: Int64) {
        guard AorusLicenseAccess.isAllowed else { return }
        withStateLock {
            guard !settingsRequireAuth(accountId: accountId) else { return }
            var ids = lockedPeerIds(accountId: accountId)
            guard !ids.contains(peerId) else { return }
            ids.append(peerId)
            setLockedPeerIds(ids, accountId: accountId)
            resetGracePeriod(accountId: accountId)
            notifyChanged(accountId: accountId)
        }
    }

    public static func remove(accountId: Int64, peerId: Int64) {
        withStateLock {
            guard !settingsRequireAuth(accountId: accountId) else { return }
            var ids = lockedPeerIds(accountId: accountId)
            ids.removeAll { $0 == peerId }
            setLockedPeerIds(ids, accountId: accountId)
            notifyChanged(accountId: accountId)
        }
    }

    public static func isProtected(accountId: Int64, peerId: Int64) -> Bool {
        return withStateLock {
            guard isEnabled(accountId: accountId) else { return false }
            return lockedIdSet(accountId: accountId).contains(peerId)
        }
    }

    // MARK: - Grace period

    private static func now() -> TimeInterval {
        return Double(mach_continuous_time()) * secondsPerTick
    }

    public static func isWithinGracePeriod(accountId: Int64) -> Bool {
        return withStateLock {
            now() - (lastUnlock[accountId] ?? -.greatestFiniteMagnitude) < gracePeriod
        }
    }

    public static func markUnlocked(accountId: Int64) {
        withStateLock {
            lastUnlock[accountId] = now()
            scheduleExpiryNotification(accountId: accountId)
            notifyChanged(accountId: accountId)
        }
    }

    private static func scheduleExpiryNotification(accountId: Int64) {
        let generation = withStateLock { () -> Int in
            let value = (expiryGeneration[accountId] ?? 0) &+ 1
            expiryGeneration[accountId] = value
            return value
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + gracePeriod + 0.5) {
            let isCurrent = withStateLock {
                expiryGeneration[accountId] == generation
            }
            guard isCurrent else { return }
            guard !isWithinGracePeriod(accountId: accountId) else { return }
            notifyChanged(accountId: accountId)
        }
    }

    private static func notifyChanged(accountId: Int64) {
        DispatchQueue.main.async {
            NotificationCenter.default.post(name: changedNotification, object: NSNumber(value: accountId))
        }
    }

    public static func resetGracePeriod(accountId: Int64) {
        withStateLock {
            lastUnlock[accountId] = -.greatestFiniteMagnitude
            expiryGeneration[accountId] = (expiryGeneration[accountId] ?? 0) &+ 1
        }
    }

    public static func requiresAuth(accountId: Int64, peerId: Int64) -> Bool {
        return withStateLock {
            guard isProtected(accountId: accountId, peerId: peerId) else { return false }
            return !isWithinGracePeriod(accountId: accountId)
        }
    }

    public static func settingsRequireAuth(accountId: Int64) -> Bool {
        return withStateLock {
            guard isEnabled(accountId: accountId) else { return false }
            return !isWithinGracePeriod(accountId: accountId)
        }
    }

    // MARK: - Authentication

    public static func isBiometryAvailable() -> Bool {
        let context = LAContext()
        var error: NSError?
        return context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &error)
    }

    public static func authenticate(
        accountId: Int64,
        reason: String,
        completion: @escaping (Bool) -> Void
    ) {
        if isWithinGracePeriod(accountId: accountId) {
            DispatchQueue.main.async { completion(true) }
            return
        }
        let isAlreadyPrompting = withStateLock {
            promptingAccounts.contains(accountId)
        }
        if isAlreadyPrompting {
            DispatchQueue.main.async { completion(false) }
            return
        }

        let context = LAContext()
        context.localizedFallbackTitle = ""
        var error: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &error) else {
            // A protection feature must never silently open protected data when the device
            // cannot authenticate its owner.
            DispatchQueue.main.async { completion(false) }
            return
        }

        let didBeginPrompt = withStateLock { () -> Bool in
            guard !promptingAccounts.contains(accountId) else { return false }
            promptingAccounts.insert(accountId)
            return true
        }
        guard didBeginPrompt else {
            DispatchQueue.main.async { completion(false) }
            return
        }
        context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason) { success, _ in
            DispatchQueue.main.async {
                _ = withStateLock {
                    promptingAccounts.remove(accountId)
                }
                if success {
                    markUnlocked(accountId: accountId)
                }
                completion(success)
            }
        }
    }
}

// MARK: - Unbypassable opaque lock curtain for protected chats and forum topic lists

public final class AorusChatLockShieldView: UIView {
    public var onUnlock: (() -> Void)?
    public var onBack: (() -> Void)?

    private let stackView = UIStackView()
    private let badgeView = UIView()
    private let iconView = UIImageView()
    private let titleLabel = UILabel()
    private let subtitleLabel = UILabel()
    private let unlockButton = UIButton(type: .system)
    private let cancelButton = UIButton(type: .system)

    public init(isPreview: Bool = false) {
        super.init(frame: .zero)
        self.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        self.isUserInteractionEnabled = true
        self.accessibilityViewIsModal = true

        self.stackView.axis = .vertical
        self.stackView.alignment = .center
        self.stackView.spacing = 12.0
        self.stackView.translatesAutoresizingMaskIntoConstraints = false
        self.addSubview(self.stackView)

        self.badgeView.translatesAutoresizingMaskIntoConstraints = false
        self.badgeView.layer.cornerRadius = 36.0
        self.badgeView.clipsToBounds = true

        let symbolConfig = UIImage.SymbolConfiguration(pointSize: 30.0, weight: .semibold)
        self.iconView.image = UIImage(systemName: "lock.fill", withConfiguration: symbolConfig)
        self.iconView.contentMode = .center
        self.iconView.translatesAutoresizingMaskIntoConstraints = false
        self.badgeView.addSubview(self.iconView)

        self.titleLabel.font = UIFont.systemFont(ofSize: 20.0, weight: .semibold)
        self.titleLabel.textAlignment = .center
        self.titleLabel.numberOfLines = 0
        self.titleLabel.text = aorusL("Защита чатов", "Chat Protection")

        self.subtitleLabel.font = UIFont.systemFont(ofSize: 15.0, weight: .regular)
        self.subtitleLabel.textAlignment = .center
        self.subtitleLabel.numberOfLines = 0
        self.subtitleLabel.text = aorusL("Разблокируйте, чтобы открыть чат", "Unlock to open this chat")

        self.unlockButton.titleLabel?.font = UIFont.systemFont(ofSize: 16.0, weight: .semibold)
        self.unlockButton.setTitle(aorusL("Открыть", "Open"), for: .normal)
        self.unlockButton.layer.cornerRadius = 12.0
        self.unlockButton.contentEdgeInsets = UIEdgeInsets(top: 12.0, left: 28.0, bottom: 12.0, right: 28.0)
        self.unlockButton.addTarget(self, action: #selector(self.unlockTapped), for: .touchUpInside)

        self.cancelButton.titleLabel?.font = UIFont.systemFont(ofSize: 15.0, weight: .regular)
        self.cancelButton.setTitle(aorusL("Отмена", "Cancel"), for: .normal)
        self.cancelButton.contentEdgeInsets = UIEdgeInsets(top: 8.0, left: 20.0, bottom: 8.0, right: 20.0)
        self.cancelButton.addTarget(self, action: #selector(self.cancelTapped), for: .touchUpInside)

        self.stackView.addArrangedSubview(self.badgeView)
        self.stackView.setCustomSpacing(18.0, after: self.badgeView)
        self.stackView.addArrangedSubview(self.titleLabel)
        self.stackView.setCustomSpacing(6.0, after: self.titleLabel)
        self.stackView.addArrangedSubview(self.subtitleLabel)
        if !isPreview {
            self.stackView.setCustomSpacing(24.0, after: self.subtitleLabel)
            self.stackView.addArrangedSubview(self.unlockButton)
            self.stackView.setCustomSpacing(8.0, after: self.unlockButton)
            self.stackView.addArrangedSubview(self.cancelButton)
        }

        NSLayoutConstraint.activate([
            self.stackView.centerXAnchor.constraint(equalTo: self.centerXAnchor),
            self.stackView.centerYAnchor.constraint(equalTo: self.centerYAnchor),
            self.stackView.leadingAnchor.constraint(greaterThanOrEqualTo: self.leadingAnchor, constant: 32.0),
            self.stackView.trailingAnchor.constraint(lessThanOrEqualTo: self.trailingAnchor, constant: -32.0),
            self.badgeView.widthAnchor.constraint(equalToConstant: 72.0),
            self.badgeView.heightAnchor.constraint(equalToConstant: 72.0),
            self.iconView.centerXAnchor.constraint(equalTo: self.badgeView.centerXAnchor),
            self.iconView.centerYAnchor.constraint(equalTo: self.badgeView.centerYAnchor),
        ])

        self.applyColors(
            background: .systemBackground,
            primaryText: .label,
            secondaryText: .secondaryLabel,
            accent: .systemBlue
        )
    }

    required public init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    public func applyColors(background: UIColor, primaryText: UIColor, secondaryText: UIColor, accent: UIColor) {
        self.backgroundColor = background.withAlphaComponent(1.0)
        self.badgeView.backgroundColor = accent.withAlphaComponent(0.14)
        self.iconView.tintColor = accent
        self.titleLabel.textColor = primaryText
        self.subtitleLabel.textColor = secondaryText
        self.unlockButton.backgroundColor = accent
        self.unlockButton.setTitleColor(.white, for: .normal)
        self.cancelButton.setTitleColor(secondaryText, for: .normal)
    }

    @objc private func unlockTapped() {
        self.onUnlock?()
    }

    @objc private func cancelTapped() {
        self.onBack?()
    }
}

// MARK: - Bridges for patched stock sources

public func aorusChatLockIsProtected(_ accountId: Int64, _ peerId: Int64) -> Bool {
    return AorusChatLock.isProtected(accountId: accountId, peerId: peerId)
}

public func aorusChatLockRequiresAuth(_ accountId: Int64, _ peerId: Int64) -> Bool {
    return AorusChatLock.requiresAuth(accountId: accountId, peerId: peerId)
}

public func aorusChatLockHiddenMessageText(_ languageCode: String) -> String {
    return aorusL("Сообщение скрыто", "Message hidden", AorusLang.resolve(languageCode))
}

public func aorusChatLockAuthenticate(_ accountId: Int64, _ completion: @escaping (Bool) -> Void) {
    // Follows the language selected in Telegram; the device language is only used
    // before Telegram has one at all.
    AorusChatLock.authenticate(
        accountId: accountId,
        reason: aorusL("Разблокируйте, чтобы открыть чат", "Unlock to open this chat"),
        completion: completion
    )
}
