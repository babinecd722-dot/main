import Foundation
import CryptoKit
import Security

/// AorusGram's settings in a file, and a file back into settings, while the app runs.
///
/// Everything the client keeps of its own goes in: switches and the values behind them, fake
/// gifts, fake Stars and GRAM with their purchase history, fake usernames, quick replies, the
/// anti-spam lists, connection settings and VPN servers, plugins, masks, fonts, profile
/// backgrounds, AI chats, saved deleted messages, the pinboard and the account backup. Telegram's
/// own data does not, and neither does what belongs to this installation alone: the licence, a
/// restore under way, paths and bookmarks into this device, caches that are rebuilt.
///
/// New saves use a password-derived key with a fresh salt and authenticated entries.
/// Older saves can restore ordinary settings. Secret stores and executable plugin files from
/// that format are ignored because the original archive key was shared by all installations.
public enum AorusSettingsArchive {
    public static let fileExtension = "aorusgram"
    /// The type the app declares for its save files (`UTExportedTypeDeclarations`), so a picker
    /// offers them alone and a share sheet hands them on as what they are.
    public static let typeIdentifier = "org.aorusgram.settings"
    public static let minimumPasswordLength = 6

    public enum Kind: Equatable {
        /// Full backup encrypted with a random 256-bit key stored in this device's Keychain.
        /// Zero password to remember on this device (survives reinstalls), unreadable on others.
        case deviceFull
        /// Portable settings & appearance only (no VPN keys, PIN, AI chats, deleted messages,
        /// account backup, or executable plugins). Loads on any device without a password.
        case portableSettings
        /// Full backup encrypted with a user password (PBKDF2-SHA256) for cross-device transfer.
        case passwordFull
        /// Older format 1 save (read-only appearance restore).
        case legacyAppearance
    }

    public struct Summary: Equatable {
        public let url: URL
        public let name: String
        public let date: Date
        public let passwordProtected: Bool
        public let kind: Kind
        public let requiresPasswordEntry: Bool
    }

    public enum Failure: Error, Equatable {
        /// Not an AorusGram settings file, or a damaged one.
        case unreadable
        case passwordRequired
        case invalidPassword
        /// Device-bound full backup created on a different device whose Keychain key is absent here.
        case deviceBound
        /// Written by a newer AorusGram than this one.
        case newerFormat
        /// The folder or a file in it could not be read or written.
        case io
    }

    // MARK: - Saving

    /// Writes the settings as they are now into `directory`, under `name`, and answers the file.
    /// - `portableOnly == true`: portable settings-only archive (`AORSCF1`, no secrets/plugins, no password).
    /// - `password != nil`: full backup with user password (`AORSPW2`, min 6 chars, portable across devices).
    /// - `password == nil && !portableOnly`: full backup with a fresh 256-bit random key stored in
    ///   this device's Keychain (`AORSDV1`, zero password on this device, survives reinstalls).
    /// Call off the main thread; `prepareCapture()` comes first, on the main thread.
    public static func write(name: String, password: String?, portableOnly: Bool = false, into directory: URL) throws -> URL {
        guard AorusLicenseAccess.isAllowed else {
            throw Failure.io
        }
        let targetKind: Kind
        let key: SymmetricKey
        let prefix: Data
        if portableOnly {
            targetKind = .portableSettings
            let salt = try randomBytes(count: saltSize)
            key = portableKey(salt: salt)
            prefix = portableMagic + salt
        } else if let password {
            guard password.count >= minimumPasswordLength else { throw Failure.invalidPassword }
            targetKind = .passwordFull
            let salt = try randomBytes(count: saltSize)
            key = try passwordKey(password, salt: salt)
            prefix = passwordMagic + salt
            cachePasswordKey(key, forSalt: salt)
        } else {
            targetKind = .deviceFull
            let keyId = try randomBytes(count: saltSize)
            let rawKey = try randomBytes(count: 32)
            guard storeDeviceArchiveKey(rawKey, keyId: keyId) else { throw Failure.io }
            key = SymmetricKey(data: rawKey)
            prefix = deviceMagic + keyId
        }

        let fm = FileManager.default
        let temporary = fm.temporaryDirectory.appendingPathComponent("aorus-settings-\(UUID().uuidString).\(fileExtension)")
        defer { try? fm.removeItem(at: temporary) }

        let meta = Meta(format: Meta.currentFormat, name: name, date: Date().timeIntervalSince1970, app: appVersion())
        var pending: [() throws -> AorusBackupArchive.Entry?] = [
            { AorusBackupArchive.Entry(path: Path.meta, body: try JSONEncoder().encode(meta)) },
            { AorusBackupArchive.Entry(path: Path.defaults, body: try plist(ownDefaults(UserDefaults.standard, own: isOwnStandardKey))) },
            { AorusBackupArchive.Entry(path: Path.suite, body: try plist(ownDefaults(UserDefaults(suiteName: suiteName), own: isOwnSuiteKey))) },
            {
                let services = targetKind == .portableSettings ? portableKeychainServices : keychainServices
                return AorusBackupArchive.Entry(path: Path.keychain, body: try plist(try keychainItems(for: services)))
            },
        ]
        if targetKind != .portableSettings {
            pending.append({ AorusUserVPNStore.shared.exportedState().map { AorusBackupArchive.Entry(path: Path.vpn, body: $0) } })
        }
        for file in capturedFiles(includeSensitive: targetKind != .portableSettings) {
            pending.append({
                // A file that went away since the list was made is simply not there; one that
                // is there and cannot be read fails the save, rather than leaving a save that
                // looks complete and is not -- loading it would then delete what it lacks.
                guard FileManager.default.fileExists(atPath: file.url.path) else { return nil }
                return AorusBackupArchive.Entry(path: file.entryPath, body: try Data(contentsOf: file.url, options: .mappedIfSafe))
            })
        }
        var index = 0
        do {
            try AorusBackupArchive.write(to: temporary, key: key, limits: limits, prefix: prefix) {
                while index < pending.count {
                    let make = pending[index]
                    index += 1
                    if let entry = try make() {
                        return entry
                    }
                }
                return nil
            }
        } catch {
            throw Failure.io
        }

        let destination = directory.appendingPathComponent(fileName(for: name))
        var coordinationError: NSError?
        var moveError: Error?
        NSFileCoordinator(filePresenter: nil).coordinate(writingItemAt: destination, options: .forReplacing, error: &coordinationError) { url in
            do {
                if fm.fileExists(atPath: url.path) {
                    _ = try fm.replaceItemAt(url, withItemAt: temporary)
                } else {
                    try fm.moveItem(at: temporary, to: url)
                }
            } catch {
                moveError = error
            }
        }
        if coordinationError != nil || moveError != nil {
            throw Failure.io
        }
        return destination
    }

    /// Re-packages an existing device-bound save into a temporary portable `.aorusgram` copy
    /// ready for the share sheet — either password-free settings-only (`portableOnly == true`)
    /// or password-protected full backup (`password != nil`, min 6 chars). Call off main thread.
    public static func exportCopy(from source: URL, password: String?, portableOnly: Bool) throws -> URL {
        guard AorusLicenseAccess.isAllowed else { throw Failure.io }
        let outKind: Kind
        let outKey: SymmetricKey
        let outPrefix: Data
        if portableOnly {
            outKind = .portableSettings
            let salt = try randomBytes(count: saltSize)
            outKey = portableKey(salt: salt)
            outPrefix = portableMagic + salt
        } else if let password {
            guard password.count >= minimumPasswordLength else { throw Failure.invalidPassword }
            outKind = .passwordFull
            let salt = try randomBytes(count: saltSize)
            outKey = try passwordKey(password, salt: salt)
            outPrefix = passwordMagic + salt
        } else {
            throw Failure.passwordRequired
        }

        var entries: [AorusBackupArchive.Entry] = []
        var failure: Failure?
        var coordinationError: NSError?
        NSFileCoordinator(filePresenter: nil).coordinate(readingItemAt: source, options: [], error: &coordinationError) { readable in
            do {
                guard let header = try readHeader(readable), header.kind == .deviceFull else {
                    throw Failure.unreadable
                }
                guard let rawKey = loadDeviceArchiveKey(keyId: header.token) else {
                    throw Failure.deviceBound
                }
                let inKey = SymmetricKey(data: rawKey)
                try AorusBackupArchive.read(url: readable, key: inKey, limits: limits, prefix: header.prefix) { entry in
                    if outKind == .portableSettings {
                        switch entry.path {
                        case Path.meta, Path.defaults, Path.suite:
                            entries.append(entry)
                        case Path.keychain:
                            if let rows = try PropertyListSerialization.propertyList(from: entry.body, format: nil) as? [[String: Any]] {
                                let safeRows = rows.filter { row in
                                    guard let service = row["service"] as? String else { return false }
                                    return portableKeychainServices.contains(service)
                                }
                                entries.append(AorusBackupArchive.Entry(path: Path.keychain, body: try plist(safeRows)))
                            }
                        case Path.vpn:
                            break
                        default:
                            if let file = FileEntry(entryPath: entry.path),
                               let u = unit(scope: file.scope, relativePath: file.relativePath),
                               !sensitiveUnitPaths.contains(u.path) {
                                entries.append(entry)
                            }
                        }
                    } else {
                        entries.append(entry)
                    }
                }
            } catch let error as Failure {
                failure = error
            } catch {
                failure = .unreadable
            }
        }
        if coordinationError != nil && failure == nil { failure = .io }
        if let failure { throw failure }
        guard !entries.isEmpty else { throw Failure.unreadable }

        let fm = FileManager.default
        let dir = fm.temporaryDirectory.appendingPathComponent("aorus-export-\(UUID().uuidString)", isDirectory: true)
        try fm.createDirectory(at: dir, withIntermediateDirectories: true)
        let target = dir.appendingPathComponent(source.lastPathComponent)
        var index = 0
        do {
            try AorusBackupArchive.write(to: target, key: outKey, limits: limits, prefix: outPrefix) {
                guard index < entries.count else { return nil }
                defer { index += 1 }
                return entries[index]
            }
        } catch {
            try? fm.removeItem(at: dir)
            throw Failure.io
        }
        return target
    }

    /// Before a save reads the stores' files: each one writes everything down. Main thread.
    public static func prepareCapture() {
        NotificationCenter.default.post(name: AorusSettingsLifecycle.willCapture, object: nil)
    }

    // MARK: - The saves in a folder

    /// Lists save files without deriving password keys or reading their contents.
    public static func saves(in directory: URL) -> [Summary] {
        let fm = FileManager.default
        guard let urls = try? fm.contentsOfDirectory(at: directory, includingPropertiesForKeys: [.contentModificationDateKey], options: [.skipsHiddenFiles]) else {
            return []
        }
        return urls.filter { $0.pathExtension.lowercased() == fileExtension }
            .compactMap { try? summary(of: $0) }
            .sorted { $0.date > $1.date }
    }

    public static func summary(of url: URL) throws -> Summary {
        var result: Result<Summary, Error> = .failure(Failure.io)
        var coordinationError: NSError?
        NSFileCoordinator(filePresenter: nil).coordinate(readingItemAt: url, options: [], error: &coordinationError) { readable in
            result = Result {
                let values = try readable.resourceValues(forKeys: [.isRegularFileKey, .fileSizeKey])
                guard values.isRegularFile == true, let size = values.fileSize, size > 0,
                      UInt64(size) <= limits.maxSealedArchiveSize else { throw Failure.unreadable }
                if let header = try readHeader(readable) {
                    let date = try readable.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate ?? .distantPast
                    let name = url.deletingPathExtension().lastPathComponent
                    let isPassword = header.kind == .passwordFull
                    let needsPrompt = isPassword && loadCachedPasswordKey(forSalt: header.token) == nil
                    return Summary(
                        url: url,
                        name: name,
                        date: date,
                        passwordProtected: isPassword,
                        kind: header.kind,
                        requiresPasswordEntry: needsPrompt
                    )
                }
                let meta = try readLegacyMeta(readable)
                guard meta.format == 1 else { throw Failure.newerFormat }
                return Summary(
                    url: url,
                    name: meta.name,
                    date: Date(timeIntervalSince1970: meta.date),
                    passwordProtected: false,
                    kind: .legacyAppearance,
                    requiresPasswordEntry: false
                )
            }
        }
        guard coordinationError == nil else { throw Failure.io }
        return try result.get()
    }

    /// Deletes a save. Off the main thread, with the folder open.
    public static func delete(_ summary: Summary) throws {
        var coordinationError: NSError?
        var removeError: Error?
        NSFileCoordinator(filePresenter: nil).coordinate(writingItemAt: summary.url, options: .forDeleting, error: &coordinationError) { url in
            do {
                try FileManager.default.removeItem(at: url)
            } catch {
                removeError = error
            }
        }
        if coordinationError != nil || removeError != nil {
            throw Failure.io
        }
    }

    // MARK: - Loading

    /// What a load read and checked, ready to be put in force on the main thread.
    public final class Prepared {
        fileprivate let staging: URL
        fileprivate let standard: [String: Any]
        fileprivate let suite: [String: Any]
        fileprivate let keychain: [[String: Any]]
        fileprivate let vpn: Data?
        fileprivate let files: Set<String>
        fileprivate let kind: Kind
        public let name: String

        fileprivate init(staging: URL, standard: [String: Any], suite: [String: Any], keychain: [[String: Any]], vpn: Data?, files: Set<String>, name: String, kind: Kind) {
            self.staging = staging
            self.standard = standard
            self.suite = suite
            self.keychain = keychain
            self.vpn = vpn
            self.files = files
            self.name = name
            self.kind = kind
        }

        deinit {
            try? FileManager.default.removeItem(at: self.staging)
        }
    }

    /// Reads the save at `url` and checks all of it, files included, without changing anything.
    /// Call it off the main thread, then `apply(_:)` on it.
    public static func prepare(from url: URL, password: String? = nil) throws -> Prepared {
        let fm = FileManager.default
        guard let support = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask).first else {
            throw Failure.io
        }
        let staging = support.appendingPathComponent(".aorus-settings-import-\(UUID().uuidString)", isDirectory: true)
        try? fm.removeItem(at: staging)
        guard (try? fm.createDirectory(at: staging, withIntermediateDirectories: true,
                                       attributes: [.protectionKey: FileProtectionType.complete])) != nil else {
            throw Failure.io
        }

        var meta: Meta?
        var standard: [String: Any] = [:]
        var suite: [String: Any] = [:]
        var keychain: [[String: Any]] = []
        var vpn: Data?
        var files = Set<String>()
        var canonicalPaths = Set<String>()
        var detectedKind: Kind = .legacyAppearance
        var failure: Failure?
        var coordinationError: NSError?
        NSFileCoordinator(filePresenter: nil).coordinate(readingItemAt: url, options: [], error: &coordinationError) { readable in
            do {
                let header = try readHeader(readable)
                let prefix: Data? = header?.prefix
                detectedKind = header?.kind ?? .legacyAppearance
                let key: SymmetricKey
                var cacheSaltAfterRead: Data?
                switch detectedKind {
                case .passwordFull:
                    guard let header else { throw Failure.unreadable }
                    if let password {
                        key = try passwordKey(password, salt: header.token)
                        cacheSaltAfterRead = header.token
                    } else if let cached = loadCachedPasswordKey(forSalt: header.token) {
                        key = cached
                    } else {
                        throw Failure.passwordRequired
                    }
                case .deviceFull:
                    guard let header else { throw Failure.unreadable }
                    guard let rawKey = loadDeviceArchiveKey(keyId: header.token) else {
                        throw Failure.deviceBound
                    }
                    key = SymmetricKey(data: rawKey)
                case .portableSettings:
                    guard let header else { throw Failure.unreadable }
                    key = portableKey(salt: header.token)
                case .legacyAppearance:
                    key = legacyKey()
                }
                let isLegacy = detectedKind == .legacyAppearance
                let isPortableOnly = detectedKind == .portableSettings
                try AorusBackupArchive.read(url: readable, key: key, limits: limits, prefix: prefix ?? Data()) { entry in
                    if meta == nil {
                        guard entry.path == Path.meta, let decoded = try? JSONDecoder().decode(Meta.self, from: entry.body) else {
                            throw Failure.unreadable
                        }
                        guard decoded.format <= Meta.currentFormat else { throw Failure.newerFormat }
                        guard decoded.format == (isLegacy ? 1 : Meta.currentFormat) else { throw Failure.unreadable }
                        meta = decoded
                        return
                    }
                    switch entry.path {
                    case Path.defaults:
                        standard = try dictionary(entry.body)
                    case Path.suite:
                        if !isLegacy { suite = try dictionary(entry.body) }
                    case Path.keychain:
                        guard !isLegacy else { return }
                        guard let rows = try PropertyListSerialization.propertyList(from: entry.body, format: nil) as? [[String: Any]] else {
                            throw Failure.unreadable
                        }
                        if isPortableOnly {
                            keychain = rows.filter { row in
                                guard let service = row["service"] as? String else { return false }
                                return portableKeychainServices.contains(service)
                            }
                        } else {
                            keychain = rows
                        }
                    case Path.vpn:
                        if !isLegacy && !isPortableOnly { vpn = entry.body }
                    default:
                        guard !isLegacy else { return }
                        guard let file = FileEntry(entryPath: entry.path) else { throw Failure.unreadable }
                        if isPortableOnly,
                           let u = unit(scope: file.scope, relativePath: file.relativePath),
                           sensitiveUnitPaths.contains(u.path) {
                            return
                        }
                        let canonical = file.entryPath.precomposedStringWithCanonicalMapping.lowercased()
                        guard canonicalPaths.insert(canonical).inserted else { throw Failure.unreadable }
                        guard let body = try safeImportedBody(entry.body, file: file) else { return }
                        let target = staging.appendingPathComponent(file.scope.rawValue, isDirectory: true).appendingPathComponent(file.relativePath)
                        try fm.createDirectory(at: target.deletingLastPathComponent(), withIntermediateDirectories: true)
                        guard fm.createFile(atPath: target.path, contents: body) else { throw Failure.io }
                        files.insert(file.entryPath)
                    }
                }
                if let salt = cacheSaltAfterRead {
                    cachePasswordKey(key, forSalt: salt)
                }
            } catch let error as Failure {
                failure = error
            } catch {
                failure = detectedKind == .passwordFull ? .invalidPassword : .unreadable
            }
        }
        if coordinationError != nil && failure == nil {
            failure = .io
        }
        guard failure == nil, let meta else {
            try? fm.removeItem(at: staging)
            throw failure ?? Failure.unreadable
        }
        let pluginRoots = Set(files.lazy.filter { $0.hasPrefix("file/support/AorusGram/Plugins/") }.map {
            $0.split(separator: "/").prefix(5).joined(separator: "/")
        })
        guard pluginRoots.allSatisfy({ files.contains($0 + "/manifest.json") && files.contains($0 + "/main.js") }) else {
            try? fm.removeItem(at: staging)
            throw Failure.unreadable
        }
        return Prepared(staging: staging, standard: standard, suite: suite, keychain: keychain, vpn: vpn, files: files, name: meta.name, kind: detectedKind)
    }

    /// How a load ended, so the caller can tell the user the truth rather than a guess.
    public enum Outcome: Equatable {
        /// The save is in force.
        case loaded
        /// A step could not be completed and everything was put back: the app is as it was.
        case rolledBack
        /// A step could not be completed and putting it back did not fully succeed either: some
        /// of the save is in place and some is not. The caller tells the user to restart, and a
        /// restart reads whatever is now on disk.
        case incomplete
    }

    /// Puts a prepared save in force. Main thread. The stores let go of their files first and
    /// read everything again after; the core ones are read again here, the interface module
    /// and Telegram's own stores by the caller.
    @discardableResult
    public static func apply(_ prepared: Prepared) -> Outcome {
        guard AorusLicenseAccess.isAllowed else {
            return .rolledBack
        }
        NotificationCenter.default.post(name: AorusSettingsLifecycle.willImport, object: nil)
        if prepared.kind == .legacyAppearance {
            for (key, value) in prepared.standard where isLegacyPreference(key, value: value) {
                UserDefaults.standard.set(value, forKey: key)
            }
            normalizeInterfaceSelection(in: UserDefaults.standard)
            NotificationCenter.default.post(name: AorusSettingsLifecycle.didImport, object: nil)
            return .loaded
        }

        let includeSensitive = prepared.kind != .portableSettings
        let services = includeSensitive ? keychainServices : portableKeychainServices
        var outcome: Outcome = .rolledBack
        switch placeFiles(from: prepared.staging, saved: prepared.files, includeSensitive: includeSensitive) {
        case let .placed(files):
            switch replaceKeychain(with: prepared.keychain, services: services) {
            case let .placed(keychain):
                replaceDefaults(UserDefaults.standard, with: prepared.standard, own: isOwnStandardKey)
                normalizeInterfaceSelection(in: UserDefaults.standard)
                replaceDefaults(UserDefaults(suiteName: suiteName), with: prepared.suite, own: isOwnSuiteKey)
                if includeSensitive {
                    AorusUserVPNStore.shared.importState(prepared.vpn)
                }
                keychain.commit()
                files.commit()
                outcome = .loaded
            case let .failed(keychainRolledBack):
                // The keychain could not go in. Put the files back too; the app is consistent
                // only if both halves were fully restored.
                let filesRolledBack = files.rollBack()
                outcome = (keychainRolledBack && filesRolledBack) ? .rolledBack : .incomplete
            }
        case let .failed(filesRolledBack):
            // Nothing beyond the files was touched, so the app is as it was when the files went
            // back cleanly; otherwise some of them are the save's and some are not.
            outcome = filesRolledBack ? .rolledBack : .incomplete
        }
        AorusPluginStore.shared.settingsDidLoad()
        AorusConnectionPreferences.shared.reloadFromStorage()

        NotificationCenter.default.post(name: AorusSettingsLifecycle.didImport, object: nil)
        return outcome
    }

    /// Ensures imported settings never leave mutually exclusive whole interfaces enabled together.
    /// Priority matches launch resolution: MAX > Old Interface > Interface 2.0.
    private static func normalizeInterfaceSelection(in defaults: UserDefaults) {
        let maxOn = defaults.bool(forKey: "aorusgram_max_interface")
        let oldOn = defaults.bool(forKey: "aorusgram_old_interface")
        if maxOn {
            defaults.set(false, forKey: "aorusgram_old_interface")
            defaults.set(false, forKey: "aorusgram_interface_v2")
        } else if oldOn {
            defaults.set(false, forKey: "aorusgram_interface_v2")
        }
    }

    // MARK: - What belongs to the save

    private static let suiteName = "ng.session.store"

    /// AorusGram keeps its own settings under these prefixes.
    private static let ownPrefixes = ["aorusgram_", "aorusgram.", "aorus_"]

    /// Of this installation alone: the licence and its lock, a restore under way, paths and
    /// bookmarks into this device, caches that are rebuilt, the theme and language the app
    /// records of what it is drawn in, and a message being edited right now.
    private static let deviceKeyPrefixes = [
        "aorusgram_chat_lock_", "aorusgram_lic", "aorusgram_license", "aorusgram_lock_backup", "aorusgram_pending_restore",
        "aorusgram.market.stats", "aorusgram_settings_folder", "aorusgram_reality_",
        // The keychain holds the account backup and what it says of itself; this is a copy.
        "aorusgram_backup_",
        // When people were last seen: what this device observed, not a setting.
        "aorusgram_peer_activity", "aorusgram_peer_last_seen_",
        // When the anti-spam last showed a notice for a sender.
        "aorusgram_antispam_last_toast_", "aorusgram_antispam_toast_clock",
        // When the auto-reply last answered each chat: this device's sends, not a setting.
        "aorus_ar_cooldowns",
    ]
    private static let deviceKeys: Set<String> = [
        "aorusgram_root_path", "aorusgram_login_backup_restore_requested", "aorusgram_local_edit_active_message",
        "aorusgram_appearance_look", "aorusgram_lang_code", "aorusgram_lang", "aorusgram_dmc_last_prune",
        // Device-local MAX onboarding & previous home-screen icon state.
        "aorusgram_max_previous_app_icon", "aorusgram_max_tour_shown",
        // The Telegram accounts signed in here.
        "aorusgram_accounts",
        // The VPN servers travel in the clear in an entry of their own, sealed again for the
        // device that loads them; the latencies are measured again.
        "aorusgram_uservpn_state_v1", "aorusgram_uservpn_latency_v1",
        "aorusgram_uservpn_enabled", "aorusgram_uservpn_calls_enabled",
    ]

    private static func isOwn(_ key: String) -> Bool {
        guard ownPrefixes.contains(where: { key.hasPrefix($0) }) else { return false }
        if deviceKeys.contains(key) { return false }
        return !deviceKeyPrefixes.contains(where: { key.hasPrefix($0) })
    }

    private static func isOwnStandardKey(_ key: String) -> Bool {
        return isOwn(key)
    }

    private static func isLegacyPreference(_ key: String, value: Any) -> Bool {
        guard isOwnStandardKey(key), value is NSNumber || value is String else { return false }
        return ["aorusgram_appearance_", "aorusgram_wallpaper_", "aorusgram_bubble_", "aorusgram_tab_"]
            .contains(where: { key.hasPrefix($0) })
            || ["aorusgram_max_interface", "aorusgram_old_interface", "aorusgram_interface_2"].contains(key)
    }

    /// The suite also holds the connection switches' mirror, which the keychain rewrites.
    private static func isOwnSuiteKey(_ key: String) -> Bool {
        return isOwn(key) && !key.hasPrefix("aorusgram_connection_")
    }

    /// The keychain services AorusGram keeps its settings and local data in. The licence's
    /// service is not one of them.
    private static let keychainServices = [
        "aorusgram.fakegifts", "aorusgram.fakestars", "aorusgram.fakegram", "aorusgram.antispam.state",
        "aorusgram.quickreplies", "AorusGramFont", "AorusGramPremium",
        "com.aorusgram.connection.preferences.v1", "com.aorusgram.secretpin",
        accountBackupService, aiHistoryService,
    ]
    private static let accountBackupService = "aorusgram_account_backup"
    private static let aiHistoryService = "com.aorusgram.ai.history"
    /// Private/secret keychain services excluded from password-free portable settings saves.
    private static let sensitiveKeychainServices: Set<String> = [
        accountBackupService, aiHistoryService, "com.aorusgram.secretpin",
    ]
    private static let portableKeychainServices: [String] = keychainServices.filter {
        !sensitiveKeychainServices.contains($0)
    }

    /// Local archives a save without them leaves where they are: a save from before the account
    /// backup, the AI chats, the saved deleted messages or the pinboard existed must not delete them.
    private static let keptWhenAbsent: Set<String> = [accountBackupService, aiHistoryService]

    // MARK: - Files

    private enum Scope: String {
        case support
        case documents

        var base: URL? {
            switch self {
            case .support:
                return FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            case .documents:
                return FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first
            }
        }
    }

    /// What a load replaces as one: a top-level item of a store's folder, a database with its
    /// journal files, or a single file.
    private struct Unit: Hashable {
        let scope: Scope
        let path: String
        /// Kept when the save has none of it: local archives rather than settings.
        let keptWhenAbsent: Bool
    }

    private struct FileEntry {
        let scope: Scope
        let relativePath: String

        var entryPath: String { "file/\(scope.rawValue)/\(relativePath)" }

        init(scope: Scope, relativePath: String) {
            self.scope = scope
            self.relativePath = relativePath
        }

        /// Refuses anything outside the folders a save may write: an absolute path, `..`, a
        /// scope or a root of its own.
        init?(entryPath: String) {
            let parts = entryPath.split(separator: "/", omittingEmptySubsequences: false).map(String.init)
            guard parts.count >= 3, parts[0] == "file", let scope = Scope(rawValue: parts[1]) else { return nil }
            let relative = Array(parts.dropFirst(2))
            guard !relative.contains(where: { $0.isEmpty || $0 == "." || $0 == ".." }) else { return nil }
            let path = relative.joined(separator: "/")
            guard AorusSettingsArchive.unit(scope: scope, relativePath: path) != nil else { return nil }
            self.scope = scope
            self.relativePath = path
        }
    }

    /// Folders and files of AorusGram's own. Downloaded public banners are a cache.
    private static let roots: [(Scope, String)] = [
        (.support, "AorusGram"), (.support, "AorusAI"), (.support, "AorusPeerNotes"),
        (.support, "AorusWallSeen"), (.documents, "aorus_gif_wallpaper.mp4"),
    ]
    private static func safeImportedBody(_ body: Data, file: FileEntry) throws -> Data? {
        let parts = file.relativePath.split(separator: "/")
        guard file.scope == .support, parts.count >= 2, parts[0] == "AorusGram",
              parts[1].caseInsensitiveCompare("Plugins") == .orderedSame else { return body }
        guard parts[1] == "Plugins", parts.count >= 4,
              AorusPluginStore.normalizedIdentifier(String(parts[2])) == String(parts[2]) else { throw Failure.unreadable }
        if parts[3].caseInsensitiveCompare("permissions.json") == .orderedSame { return nil }
        guard parts[3].caseInsensitiveCompare("manifest.json") == .orderedSame else { return body }
        guard parts.count == 4, parts[3] == "manifest.json", body.count <= 256 * 1024 else { throw Failure.unreadable }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        var manifest = try decoder.decode(AorusPluginManifest.self, from: body)
        guard manifest.id == String(parts[2]) else { throw Failure.unreadable }
        manifest.isEnabled = false
        manifest.autostart = false
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        return try encoder.encode(manifest)
    }

    private static let cacheFolders: Set<String> = ["AorusGram/PublicBanners"]
    private static let keptDatabases: Set<String> = ["AorusGram/deleted_messages.sqlite", "AorusGram/pinboard.sqlite"]
    /// Private data & executable plugins excluded from password-free portable settings saves.
    private static let sensitiveUnitPaths: Set<String> = [
        "AorusGram/Plugins",
        "AorusGram/deleted_messages.sqlite",
        "AorusGram/pinboard.sqlite",
        "AorusAI",
        "AorusPeerNotes",
    ]

    /// The unit a file belongs to, or nil for one no save takes.
    private static func unit(scope: Scope, relativePath: String) -> Unit? {
        let parts = relativePath.split(separator: "/").map(String.init)
        guard let first = parts.first, roots.contains(where: { $0.0 == scope && $0.1 == first }) else { return nil }
        if first == "AorusGram" {
            guard parts.count >= 2 else { return nil }
            var item = parts[1]
            for suffix in ["-wal", "-shm", "-journal"] where item.hasSuffix(".sqlite" + suffix) {
                item.removeLast(suffix.count)
            }
            let path = "AorusGram/" + item
            guard !cacheFolders.contains(path) else { return nil }
            return Unit(scope: scope, path: path, keptWhenAbsent: keptDatabases.contains(path))
        }
        return Unit(scope: scope, path: first, keptWhenAbsent: first == "AorusAI")
    }

    private struct CapturedFile {
        let url: URL
        let entryPath: String
    }

    private static func capturedFiles(includeSensitive: Bool = true) -> [CapturedFile] {
        let fm = FileManager.default
        var result: [CapturedFile] = []
        for (scope, root) in roots {
            guard let base = scope.base else { continue }
            let rootURL = base.appendingPathComponent(root)
            var isDirectory: ObjCBool = false
            guard fm.fileExists(atPath: rootURL.path, isDirectory: &isDirectory) else { continue }
            // Paths relative to the root, as the enumerator gives them: an absolute path can
            // name the same folder through /private and no longer start with the base.
            var relatives: [String] = []
            if isDirectory.boolValue {
                let enumerator = fm.enumerator(atPath: rootURL.path)
                while let sub = enumerator?.nextObject() as? String {
                    relatives.append(root + "/" + sub)
                }
            } else {
                relatives = [root]
            }
            for relative in relatives {
                let url = base.appendingPathComponent(relative)
                var isFolder: ObjCBool = false
                guard fm.fileExists(atPath: url.path, isDirectory: &isFolder), !isFolder.boolValue else { continue }
                guard let u = unit(scope: scope, relativePath: relative) else { continue }
                if !includeSensitive && sensitiveUnitPaths.contains(u.path) { continue }
                result.append(CapturedFile(url: url, entryPath: FileEntry(scope: scope, relativePath: relative).entryPath))
            }
        }
        return result
    }

    /// Files a load put in place, and the ones it took away, kept until the rest of the load has
    /// gone in too: one that stops half way puts every one of them back.
    private final class FilesChange {
        var placed: [(target: URL, backup: URL?)] = []
        var held: [(original: URL, held: URL)] = []
        let holding: URL

        init(holding: URL) {
            self.holding = holding
        }

        /// Every placed file back to what it replaced, and every held file back where it was.
        /// Reports whether all of it succeeded: a caller that is told `false` knows the stores on
        /// disk are a mix of the save's and the app's, not the clean "nothing changed" it would
        /// otherwise claim.
        @discardableResult
        func rollBack() -> Bool {
            let fm = FileManager.default
            var restored = true
            for item in placed.reversed() {
                do {
                    if let backup = item.backup {
                        _ = try fm.replaceItemAt(item.target, withItemAt: backup)
                    } else if fm.fileExists(atPath: item.target.path) {
                        try fm.removeItem(at: item.target)
                    }
                } catch {
                    restored = false
                }
            }
            for item in held.reversed() {
                do {
                    try fm.createDirectory(at: item.original.deletingLastPathComponent(), withIntermediateDirectories: true)
                    try fm.moveItem(at: item.held, to: item.original)
                } catch {
                    restored = false
                }
            }
            // Only once nothing is left in it: a file that could not be moved back stays there.
            if let left = try? fm.contentsOfDirectory(atPath: holding.path), left.isEmpty {
                try? fm.removeItem(at: holding)
            }
            return restored
        }

        func commit() {
            let fm = FileManager.default
            for item in placed {
                if let backup = item.backup { try? fm.removeItem(at: backup) }
            }
            try? fm.removeItem(at: holding)
        }
    }

    /// Whether the files went in, or could not and were put back — and, if so, whether putting
    /// it back fully succeeded.
    private enum FilesResult {
        case placed(FilesChange)
        case failed(rolledBack: Bool)
    }

    /// The saved files in place of the current ones. Each saved file replaces its counterpart
    /// in one step, the one it replaced kept aside; then what the save does not have — a whole
    /// unit the save lacks, or within a unit it has, what is not in it — is moved aside too, not
    /// deleted. On any failure everything is put back and `.failed` carries whether that
    /// succeeded; otherwise `.placed`, to be committed or put back once the rest of the load is
    /// known.
    private static func placeFiles(from staging: URL, saved: Set<String>, includeSensitive: Bool = true) -> FilesResult {
        let fm = FileManager.default
        guard let support = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask).first else { return .failed(rolledBack: true) }
        let change = FilesChange(holding: support.appendingPathComponent(".aorus-settings-held-\(UUID().uuidString)", isDirectory: true))
        let savedEntries = saved.compactMap(FileEntry.init(entryPath:))
        var savedUnits = Set<Unit>()
        for entry in savedEntries {
            if let unit = unit(scope: entry.scope, relativePath: entry.relativePath) {
                savedUnits.insert(unit)
            }
        }
        let current = capturedFiles(includeSensitive: includeSensitive)

        // Disable each restored plugin before placing its source in any existing installation.
        let (manifests, otherEntries) = savedEntries.reduce(into: ([FileEntry](), [FileEntry]())) { result, entry in
            if entry.entryPath.hasPrefix("file/support/AorusGram/Plugins/"), entry.entryPath.hasSuffix("/manifest.json") {
                result.0.append(entry)
            } else {
                result.1.append(entry)
            }
        }
        for entry in manifests + otherEntries {
            guard let base = entry.scope.base else {
                return .failed(rolledBack: change.rollBack())
            }
            let source = staging.appendingPathComponent(entry.scope.rawValue, isDirectory: true).appendingPathComponent(entry.relativePath)
            let target = base.appendingPathComponent(entry.relativePath)
            do {
                try fm.createDirectory(at: target.deletingLastPathComponent(), withIntermediateDirectories: true)
                if fm.fileExists(atPath: target.path) {
                    let backupName = ".aorus-load-backup-" + UUID().uuidString
                    _ = try fm.replaceItemAt(target, withItemAt: source, backupItemName: backupName, options: [.withoutDeletingBackupItem])
                    change.placed.append((target, target.deletingLastPathComponent().appendingPathComponent(backupName)))
                } else {
                    try fm.moveItem(at: source, to: target)
                    change.placed.append((target, nil))
                }
            } catch {
                return .failed(rolledBack: change.rollBack())
            }
        }

        var heldCount = 0
        func hold(_ url: URL) -> Bool {
            guard fm.fileExists(atPath: url.path) else { return true }
            do {
                try fm.createDirectory(at: change.holding, withIntermediateDirectories: true)
                let place = change.holding.appendingPathComponent(String(heldCount))
                heldCount += 1
                try fm.moveItem(at: url, to: place)
                change.held.append((url, place))
                return true
            } catch {
                return false
            }
        }
        let savedPaths = Set(savedEntries.map { $0.entryPath })
        for unit in Set(current.compactMap { file -> Unit? in
            guard let entry = FileEntry(entryPath: file.entryPath) else { return nil }
            return unit(scope: entry.scope, relativePath: entry.relativePath)
        }) where !savedUnits.contains(unit) && !unit.keptWhenAbsent {
            guard let base = unit.scope.base else { continue }
            for url in unitPaths(unit, base: base) where !hold(url) {
                return .failed(rolledBack: change.rollBack())
            }
        }
        for file in current where !savedPaths.contains(file.entryPath) {
            guard let entry = FileEntry(entryPath: file.entryPath),
                  let unit = unit(scope: entry.scope, relativePath: entry.relativePath),
                  savedUnits.contains(unit) else { continue }
            guard hold(file.url) else {
                return .failed(rolledBack: change.rollBack())
            }
        }
        return .placed(change)
    }

    /// Where a unit lives on disk: its file or folder, and a database's journal beside it.
    private static func unitPaths(_ unit: Unit, base: URL) -> [URL] {
        var paths = [unit.path]
        if unit.path.hasSuffix(".sqlite") {
            paths += ["-wal", "-shm", "-journal"].map { unit.path + $0 }
        }
        return paths.map { base.appendingPathComponent($0) }
    }

    // MARK: - Defaults

    private static func ownDefaults(_ defaults: UserDefaults?, own: (String) -> Bool) -> [String: Any] {
        guard let defaults else { return [:] }
        return defaults.dictionaryRepresentation().filter { own($0.key) }
    }

    /// The save's keys of AorusGram's own replace AorusGram's own here; a key of the device, or
    /// one that is not AorusGram's, is never written whatever the file says.
    private static func replaceDefaults(_ defaults: UserDefaults?, with saved: [String: Any], own: (String) -> Bool) {
        guard let defaults else { return }
        for key in defaults.dictionaryRepresentation().keys where own(key) && saved[key] == nil {
            defaults.removeObject(forKey: key)
        }
        for (key, value) in saved where own(key) {
            defaults.set(value, forKey: key)
        }
    }

    // MARK: - Keychain

    private struct SaveIncomplete: Error {}

    /// The items of one service, with their data and protection class. Nil when the keychain
    /// could not be read -- not the same as a service with nothing in it.
    private static func items(in service: String) -> [[String: Any]]? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecMatchLimit as String: kSecMatchLimitAll,
            kSecReturnAttributes as String: true,
        ]
        var found: AnyObject?
        let status = SecItemCopyMatching(query as CFDictionary, &found)
        if status == errSecItemNotFound { return [] }
        guard status == errSecSuccess, let rows = found as? [[String: Any]] else { return nil }
        var result: [[String: Any]] = []
        for row in rows {
            guard let account = row[kSecAttrAccount as String] as? String else { continue }
            let dataQuery: [String: Any] = [
                kSecClass as String: kSecClassGenericPassword,
                kSecAttrService as String: service,
                kSecAttrAccount as String: account,
                kSecReturnData as String: true,
                kSecMatchLimit as String: kSecMatchLimitOne,
            ]
            var value: AnyObject?
            guard SecItemCopyMatching(dataQuery as CFDictionary, &value) == errSecSuccess, let data = value as? Data else {
                return nil
            }
            var item: [String: Any] = ["service": service, "account": account, "data": data]
            if let accessible = row[kSecAttrAccessible as String] as? String {
                item["accessible"] = accessible
            }
            result.append(item)
        }
        return result
    }

    /// Every item of every service the save takes. An item the keychain refuses to give fails
    /// the save instead of being left out of it.
    private static func keychainItems(for services: [String] = keychainServices) throws -> [[String: Any]] {
        var result: [[String: Any]] = []
        for service in services {
            guard let rows = items(in: service) else { throw SaveIncomplete() }
            result += rows
        }
        return result
    }

    /// Keychain items a load wrote or deleted, with what each service held before it, until the
    /// rest of the load has gone in.
    private final class KeychainChange {
        /// Each service the load replaces, with its items as they were.
        var previous: [String: [[String: Any]]] = [:]
        /// Every item the load wrote or deleted, in order.
        var touched: [(service: String, account: String)] = []
        var replacedAccountBackup = false

        /// Every touched item back as it was. False when one could not be.
        @discardableResult
        func rollBack() -> Bool {
            var restored = true
            for item in touched.reversed() {
                if let old = previous[item.service]?.first(where: { $0["account"] as? String == item.account }),
                   let data = old["data"] as? Data {
                    let accessible = old["accessible"] as? String
                        ?? AorusSettingsArchive.importedAccessibility(nil, service: item.service)
                    restored = AorusSettingsArchive.writeItem(service: item.service, account: item.account, data: data, accessible: accessible) && restored
                } else {
                    restored = AorusSettingsArchive.deleteItem(service: item.service, account: item.account) && restored
                }
            }
            return restored
        }

        func commit() {
            if replacedAccountBackup {
                AorusSettingsArchive.discardAccountBackupFile()
            }
        }
    }

    /// Whether the keychain went in, or could not and was put back — and, if so, whether putting
    /// it back fully succeeded.
    private enum KeychainResult {
        case placed(KeychainChange)
        case failed(rolledBack: Bool)
    }

    /// The saved items in place of the current ones. Every service is read before anything is
    /// written, since one that cannot be read cannot be put back; the saved items are written
    /// over their counterparts, and only after all of them are in do the current items the save
    /// lacks go. If any write or delete is refused, every service goes back as it was, and
    /// `.failed` carries whether that fully succeeded; otherwise `.placed`, to be committed or put
    /// back once the rest of the load is known. A service that cannot even be read is a failure
    /// before anything was written, so nothing had to be put back.
    private static func replaceKeychain(with saved: [[String: Any]], services: [String] = keychainServices) -> KeychainResult {
        let allowed = Set(services)
        var byService: [String: [[String: Any]]] = [:]
        for item in saved {
            guard let service = item["service"] as? String, allowed.contains(service),
                  item["account"] is String, item["data"] is Data else { continue }
            byService[service, default: []].append(item)
        }
        let change = KeychainChange()
        var replaced: [String] = []
        for service in services {
            let items = byService[service] ?? []
            if items.isEmpty && keptWhenAbsent.contains(service) {
                continue
            }
            guard let previous = Self.items(in: service) else { return .failed(rolledBack: true) }
            change.previous[service] = previous
            replaced.append(service)
        }
        for service in replaced {
            for item in byService[service] ?? [] {
                guard let account = item["account"] as? String, let data = item["data"] as? Data else { continue }
                guard writeItem(service: service, account: account, data: data, accessible: importedAccessibility(item["accessible"] as? String, service: service)) else {
                    return .failed(rolledBack: change.rollBack())
                }
                change.touched.append((service, account))
            }
        }
        for service in replaced {
            let savedAccounts = Set((byService[service] ?? []).compactMap { $0["account"] as? String })
            for old in change.previous[service] ?? [] {
                guard let account = old["account"] as? String, !savedAccounts.contains(account) else { continue }
                guard deleteItem(service: service, account: account) else {
                    return .failed(rolledBack: change.rollBack())
                }
                change.touched.append((service, account))
            }
            if service == accountBackupService {
                change.replacedAccountBackup = true
            }
        }
        return .placed(change)
    }

    fileprivate static func writeItem(service: String, account: String, data: Data, accessible: String) -> Bool {
        let base: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        let attributes: [String: Any] = [
            kSecValueData as String: data,
            kSecAttrAccessible as String: accessible,
        ]
        let updated = SecItemUpdate(base as CFDictionary, attributes as CFDictionary)
        if updated == errSecSuccess { return true }
        guard updated == errSecItemNotFound else { return false }
        var add = base
        add[kSecValueData as String] = data
        add[kSecAttrAccessible as String] = accessible
        return SecItemAdd(add as CFDictionary, nil) == errSecSuccess
    }

    /// Whether the item is gone: deleted now, or not there to begin with. Any other answer is a
    /// delete that did not happen, and used to be reported as a load that did.
    fileprivate static func deleteItem(service: String, account: String) -> Bool {
        let status = SecItemDelete([
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ] as CFDictionary)
        return status == errSecSuccess || status == errSecItemNotFound
    }

    /// Items that are deliberately allowed to move to a new device with a restore: a pair of
    /// switches, not key material (see `AorusConnectionPreferences`).
    private static let migratableServices: Set<String> = ["com.aorusgram.connection.preferences.v1"]

    /// The protection a loaded item gets is this device's policy for its service, not the
    /// file's: secrets never get a class that lets them travel to another device in a backup.
    /// A stricter class in the save is kept.
    fileprivate static func importedAccessibility(_ value: String?, service: String) -> String {
        let stricter: [CFString] = [kSecAttrAccessibleWhenUnlockedThisDeviceOnly, kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly]
        if let value, stricter.map({ $0 as String }).contains(value) {
            return value
        }
        if migratableServices.contains(service) {
            return kSecAttrAccessibleAfterFirstUnlock as String
        }
        return kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly as String
    }

    /// The account backup's file is a copy of what the keychain holds; with the keychain
    /// replaced, the copy is taken away and written again from it the next time it is needed.
    fileprivate static func discardAccountBackupFile() {
        guard let root = UserDefaults.standard.string(forKey: "aorusgram_root_path") else { return }
        try? FileManager.default.removeItem(at: URL(fileURLWithPath: root).appendingPathComponent("aorus-account-backup.enc"))
    }

    // MARK: - Format

    private enum Path {
        static let meta = "meta"
        static let defaults = "defaults"
        static let suite = "suite"
        static let keychain = "keychain"
        static let vpn = "vpn"
    }

    private struct Meta: Codable {
        static let currentFormat = 2
        let format: Int
        let name: String
        let date: TimeInterval
        let app: String
    }

    private struct StopReading: Error {}

    private static func readLegacyMeta(_ url: URL) throws -> Meta {
        var meta: Meta?
        do {
            try AorusBackupArchive.read(url: url, key: legacyKey(), limits: limits) { entry in
                guard entry.path == Path.meta, let decoded = try? JSONDecoder().decode(Meta.self, from: entry.body) else {
                    throw Failure.unreadable
                }
                meta = decoded
                throw StopReading()
            }
        } catch is StopReading {
        }
        guard let meta else { throw Failure.unreadable }
        return meta
    }

    private static let limits = AorusBackupArchive.Limits(
        maxEntryCount: 200_000,
        maxSealedPathSize: 64 * 1024,
        maxSealedEntrySize: 512 * 1024 * 1024,
        maxSealedArchiveSize: 4 * 1024 * 1024 * 1024,
        maxSealedManifestSize: 64 * 1024 * 1024
    )

    private static func plist(_ value: Any) throws -> Data {
        return try PropertyListSerialization.data(fromPropertyList: value, format: .binary, options: 0)
    }

    private static func dictionary(_ data: Data) throws -> [String: Any] {
        guard let value = try PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any] else {
            throw Failure.unreadable
        }
        return value
    }

    private static func appVersion() -> String {
        return (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String) ?? ""
    }

    /// A save is named by the person; its file is that name with what a file name cannot hold
    /// taken out. Two names that come to the same file are the same save: saving one replaces
    /// the other.
    public static func fileName(for name: String) -> String {
        let forbidden = CharacterSet(charactersIn: "/\\?%*|\"<>:").union(.controlCharacters).union(.newlines)
        let cleaned = name.components(separatedBy: forbidden).joined(separator: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let base = cleaned.isEmpty || cleaned.hasPrefix(".") ? "AorusGram" : String(cleaned.prefix(80))
        return base + "." + fileExtension
    }

    private static let passwordMagic = Data("AORSPW2".utf8)
    private static let deviceMagic = Data("AORSDV1".utf8)
    private static let portableMagic = Data("AORSCF1".utf8)
    private static let saltSize = 16
    private static let deviceKeyService = "com.aorusgram.settings.archivekeys"
    private static let cachedPasswordKeyService = "com.aorusgram.settings.pwcache"

    private struct ArchiveHeader {
        let kind: Kind
        let prefix: Data
        let token: Data
    }

    private static func readHeader(_ url: URL) throws -> ArchiveHeader? {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        let magicSize = passwordMagic.count
        let totalSize = magicSize + saltSize
        let prefix = try handle.read(upToCount: totalSize) ?? Data()
        let kind: Kind
        if prefix.starts(with: passwordMagic) {
            kind = .passwordFull
        } else if prefix.starts(with: deviceMagic) {
            kind = .deviceFull
        } else if prefix.starts(with: portableMagic) {
            kind = .portableSettings
        } else {
            return nil
        }
        guard prefix.count == totalSize else { throw Failure.unreadable }
        return ArchiveHeader(kind: kind, prefix: prefix, token: Data(prefix.suffix(saltSize)))
    }

    private static func randomBytes(count: Int) throws -> Data {
        var bytes = Data(count: count)
        let status = bytes.withUnsafeMutableBytes { buffer in
            SecRandomCopyBytes(kSecRandomDefault, buffer.count, buffer.baseAddress!)
        }
        guard status == errSecSuccess else { throw Failure.io }
        return bytes
    }

    private static func hexAccount(_ data: Data) -> String {
        return data.map { String(format: "%02x", $0) }.joined()
    }

    private static func storeDeviceArchiveKey(_ rawKey: Data, keyId: Data) -> Bool {
        return writeItem(
            service: deviceKeyService,
            account: hexAccount(keyId),
            data: rawKey,
            accessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly as String
        )
    }

    private static func loadDeviceArchiveKey(keyId: Data) -> Data? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: deviceKeyService,
            kSecAttrAccount as String: hexAccount(keyId),
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var value: AnyObject?
        guard SecItemCopyMatching(query as CFDictionary, &value) == errSecSuccess,
              let data = value as? Data,
              data.count == 32 else {
            return nil
        }
        return data
    }

    private static func cachePasswordKey(_ key: SymmetricKey, forSalt salt: Data) {
        let account = hexAccount(Data(SHA256.hash(data: salt)))
        let raw = key.withUnsafeBytes { Data($0) }
        _ = writeItem(
            service: cachedPasswordKeyService,
            account: account,
            data: raw,
            accessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly as String
        )
    }

    private static func loadCachedPasswordKey(forSalt salt: Data) -> SymmetricKey? {
        let account = hexAccount(Data(SHA256.hash(data: salt)))
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: cachedPasswordKeyService,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var value: AnyObject?
        guard SecItemCopyMatching(query as CFDictionary, &value) == errSecSuccess,
              let data = value as? Data,
              data.count == 32 else {
            return nil
        }
        return SymmetricKey(data: data)
    }

    private static func passwordKey(_ password: String, salt: Data) throws -> SymmetricKey {
        var input = Data(password.utf8)
        guard !input.isEmpty, input.count <= 1024, salt.count == saltSize else { throw Failure.invalidPassword }
        defer { input.resetBytes(in: 0..<input.count) }
        var output = AorusCodeCipher.pbkdf2SHA256(password: input, salt: salt, rounds: 600_000, keyLength: 32)
        guard output.count == 32 else { throw Failure.io }
        defer { output.resetBytes(in: 0..<output.count) }
        return SymmetricKey(data: output)
    }

    // Read-only compatibility with old settings presets, and authenticated key derivation for
    // password-free portable settings-only saves (which never carry secrets or executable plugins).
    private static let keyMask: [UInt8] = [0xd4, 0x73, 0x89, 0x09, 0x36, 0x39, 0x8a, 0xff, 0x1b, 0x97, 0x91, 0xd5, 0x52, 0x51, 0x38, 0xf9]
    private static let keyBody: [UInt8] = [
        0x6e, 0xcd, 0x82, 0x35, 0xc0, 0x9c, 0x2d, 0xc7, 0x62, 0x87, 0xe4, 0xdd, 0x1d, 0xa4, 0x8a, 0xaa,
        0x24, 0x94, 0xae, 0x04, 0x16, 0xe3, 0x09, 0xf1, 0xc7, 0x50, 0x0c, 0x5a, 0x4c, 0xe6, 0x86, 0x69,
    ]

    private static func portableKey(salt: Data) -> SymmetricKey {
        let secret = keyBody.enumerated().map { index, byte in byte ^ keyMask[index % keyMask.count] }
        return HKDF<SHA256>.deriveKey(
            inputKeyMaterial: SymmetricKey(data: Data(secret)),
            salt: salt,
            info: Data("AORSBK settings portable v1".utf8),
            outputByteCount: 32
        )
    }

    private static func legacyKey() -> SymmetricKey {
        let secret = keyBody.enumerated().map { index, byte in byte ^ keyMask[index % keyMask.count] }
        return HKDF<SHA256>.deriveKey(
            inputKeyMaterial: SymmetricKey(data: Data(secret)),
            salt: Data("AorusGram settings".utf8),
            info: Data("AORSBK settings v1".utf8),
            outputByteCount: 32
        )
    }
}
