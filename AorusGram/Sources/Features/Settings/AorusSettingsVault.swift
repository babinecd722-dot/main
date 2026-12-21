import Foundation
import CryptoKit
import Security

/// Saves are files in Documents. Older copies in Keychain are moved back to the folder once.
public enum AorusSettingsVault {
    /// The folder's name, in Documents. Not one of the folders a save carries.
    public static let folderName = "AorusGram Settings"

    private static let service = "aorusgram.settings.saves"
    private static let chunkSize = 1 << 20
    private static let maximumSaveSize = 48 << 20
    private static let queue = DispatchQueue(label: "com.aorusgram.settings.vault", qos: .utility)

    /// What the keychain says of one save it keeps.
    private struct Header: Codable {
        static let currentVersion = 1
        let version: Int
        let size: Int
        let chunks: Int
        let digest: String
        let date: TimeInterval
    }

    // MARK: - The folder

    /// The folder, made if it is not there. Any thread.
    public static func directory() throws -> URL {
        let fm = FileManager.default
        guard let documents = fm.urls(for: .documentDirectory, in: .userDomainMask).first else {
            throw AorusSettingsArchive.Failure.io
        }
        let directory = documents.appendingPathComponent(folderName, isDirectory: true)
        var isDirectory: ObjCBool = false
        if fm.fileExists(atPath: directory.path, isDirectory: &isDirectory) {
            guard isDirectory.boolValue else { throw AorusSettingsArchive.Failure.io }
        } else {
            do {
                try fm.createDirectory(at: directory, withIntermediateDirectories: true)
            } catch {
                throw AorusSettingsArchive.Failure.io
            }
        }
        return directory
    }

    /// The saves in the folder, the newest first, with the ones only the keychain still has
    /// written back first. Off the main thread.
    public static func saves() throws -> [AorusSettingsArchive.Summary] {
        let directory = try directory()
        queue.sync {
            adoptLegacyFolder(into: directory)
            restoreMissing(into: directory)
        }
        return AorusSettingsArchive.saves(in: directory)
    }

    /// Writes a save (device-Keychain full backup when `password == nil && !portableOnly`,
    /// portable settings-only when `portableOnly`, or password-protected full backup when
    /// `password != nil`). Call off the main thread.
    @discardableResult
    public static func save(name: String, password: String?, portableOnly: Bool = false) throws -> URL {
        try AorusSettingsArchive.write(name: name, password: password, portableOnly: portableOnly, into: directory())
    }

    /// Copies an archive into the folder. Password-protected saves are authenticated when loaded.
    public static func importSave(from source: URL) throws -> AorusSettingsArchive.Summary {
        let info = try AorusSettingsArchive.summary(of: source)
        let directory = try directory()
        return try queue.sync {
            let fm = FileManager.default
            for existing in AorusSettingsArchive.saves(in: directory)
                where fm.contentsEqual(atPath: existing.url.path, andPath: source.path) {
                return existing
            }
            let fileName = AorusSettingsArchive.fileName(for: info.name)
            let base = (fileName as NSString).deletingPathExtension
            var target = directory.appendingPathComponent(fileName)
            var number = 2
            while fm.fileExists(atPath: target.path) {
                target = directory.appendingPathComponent("\(base) (\(number)).\(AorusSettingsArchive.fileExtension)")
                number += 1
            }
            let temporary = directory.appendingPathComponent(".import-" + UUID().uuidString)
            defer { try? fm.removeItem(at: temporary) }
            var coordinationError: NSError?
            var copied = false
            NSFileCoordinator(filePresenter: nil).coordinate(readingItemAt: source, options: [], error: &coordinationError) { readable in
                do {
                    try fm.copyItem(at: readable, to: temporary)
                    try fm.moveItem(at: temporary, to: target)
                    copied = true
                } catch {}
            }
            guard coordinationError == nil, copied else { throw AorusSettingsArchive.Failure.io }
            return try AorusSettingsArchive.summary(of: target)
        }
    }

    /// Deletes a save and its copy. Off the main thread.
    public static func delete(_ summary: AorusSettingsArchive.Summary) throws {
        try AorusSettingsArchive.delete(summary)
        queue.sync {
            forget(fileName: summary.url.lastPathComponent)
        }
    }

    // MARK: - The copy in the keychain

    /// Writes back the saves the folder has lost and the keychain still has.
    private static func restoreMissing(into directory: URL) {
        let fm = FileManager.default
        for (fileName, header) in headers() where isSaveFileName(fileName) {
            let target = directory.appendingPathComponent(fileName)
            if fm.fileExists(atPath: target.path) {
                continue
            }
            guard let data = assemble(fileName: fileName, header: header) else {
                // A copy that no longer reads whole is of no use to anyone.
                forget(fileName: fileName)
                continue
            }
            if (try? data.write(to: target, options: .atomic)) != nil {
                forget(fileName: fileName)
            }
        }
    }

    /// A name the archive gives a save: one path component, ending in the saves' extension.
    private static func isSaveFileName(_ name: String) -> Bool {
        return !name.isEmpty && !name.hasPrefix(".") && !name.contains("/")
            && (name as NSString).pathExtension.lowercased() == AorusSettingsArchive.fileExtension
    }

    // MARK: - A folder chosen before

    // The first release asked where the saves should go and kept a bookmark to that folder. Its
    // saves are brought into the client's own folder once, then the bookmark is dropped.
    private static let legacyBookmarkKey = "aorusgram_settings_folder_bookmark"
    private static let legacyChildKey = "aorusgram_settings_folder_child"

    private static func adoptLegacyFolder(into directory: URL) {
        let defaults = UserDefaults.standard
        guard let bookmark = defaults.data(forKey: legacyBookmarkKey) else { return }
        defer {
            defaults.removeObject(forKey: legacyBookmarkKey)
            defaults.removeObject(forKey: legacyChildKey)
        }
        var isStale = false
        guard let root = try? URL(resolvingBookmarkData: bookmark, options: [], relativeTo: nil, bookmarkDataIsStale: &isStale) else { return }
        let accessing = root.startAccessingSecurityScopedResource()
        defer {
            if accessing {
                root.stopAccessingSecurityScopedResource()
            }
        }
        let source = defaults.bool(forKey: legacyChildKey) ? root.appendingPathComponent(folderName, isDirectory: true) : root
        let fm = FileManager.default
        guard let urls = try? fm.contentsOfDirectory(at: source, includingPropertiesForKeys: nil, options: [.skipsHiddenFiles]) else { return }
        for url in urls where isSaveFileName(url.lastPathComponent) {
            let target = directory.appendingPathComponent(url.lastPathComponent)
            guard !fm.fileExists(atPath: target.path) else { continue }
            var coordinationError: NSError?
            var data: Data?
            NSFileCoordinator(filePresenter: nil).coordinate(readingItemAt: url, options: [], error: &coordinationError) { readable in
                data = try? Data(contentsOf: readable)
            }
            guard let data, (try? data.write(to: target, options: .atomic)) != nil else { continue }
        }
    }

    private static func assemble(fileName: String, header: Header) -> Data? {
        guard header.version == Header.currentVersion, header.size > 0, header.size <= maximumSaveSize,
              header.chunks == (header.size + chunkSize - 1) / chunkSize else { return nil }
        var data = Data()
        data.reserveCapacity(header.size)
        for index in 0 ..< header.chunks {
            guard let chunk = read(account: chunkAccount(fileName, index)),
                  chunk.count == min(chunkSize, header.size - data.count) else { return nil }
            data.append(chunk)
        }
        guard data.count == header.size, digest(data) == header.digest else { return nil }
        return data
    }

    private static func forget(fileName: String) {
        let header = headerAccount(fileName)
        let prefix = chunkAccount(fileName, 0).dropLast()
        for account in accounts() where account == header || account.hasPrefix(prefix) {
            SecItemDelete([
                kSecClass as String: kSecClassGenericPassword,
                kSecAttrService as String: service,
                kSecAttrAccount as String: account,
            ] as CFDictionary)
        }
    }

    /// Every save the keychain keeps, by its file name.
    private static func headers() -> [(String, Header)] {
        var result: [(String, Header)] = []
        for account in accounts() where account.hasPrefix("header/") {
            guard let data = read(account: account), let header = try? JSONDecoder().decode(Header.self, from: data) else { continue }
            result.append((String(account.dropFirst("header/".count)), header))
        }
        return result
    }

    private static func headerAccount(_ fileName: String) -> String {
        return "header/" + fileName
    }

    private static func chunkAccount(_ fileName: String, _ index: Int) -> String {
        return "chunk/" + fileName + "/" + String(index)
    }

    private static func accounts() -> [String] {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecMatchLimit as String: kSecMatchLimitAll,
            kSecReturnAttributes as String: true,
        ]
        var found: AnyObject?
        guard SecItemCopyMatching(query as CFDictionary, &found) == errSecSuccess, let rows = found as? [[String: Any]] else {
            return []
        }
        return rows.compactMap { $0[kSecAttrAccount as String] as? String }
    }

    private static func read(account: String) -> Data? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var value: AnyObject?
        guard SecItemCopyMatching(query as CFDictionary, &value) == errSecSuccess else { return nil }
        return value as? Data
    }

    private static func digest(_ data: Data) -> String {
        return SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }
}
