import Foundation
import Security

final class AorusSessionCounter {
    static let shared = AorusSessionCounter()
    private static let threshold = 3
    private static let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "com.aorusgram.63bf8b51",
        kSecAttrAccount as String: "v2"
    ]

    private let lock = NSLock()
    private var persistedCount: Int?
    private var recordedCurrentLaunch = false
    private var pendingEvidence = false

    private init() {
        readAndPersist()
    }

    func increment() {
        lock.lock()
        defer { lock.unlock() }
        // Several probes can report the same event. The persistent count measures
        // affected launches, while the current process is denied immediately.
        if !recordedCurrentLaunch {
            recordedCurrentLaunch = true
            pendingEvidence = true
        }
        guard pendingEvidence else { return }
        readAndPersist()
    }

    func protectedDataDidBecomeAvailable() {
        lock.lock()
        defer { lock.unlock() }
        readAndPersist()
    }

    var isTripped: Bool {
        lock.lock()
        defer { lock.unlock() }
        return (persistedCount ?? 0) + (pendingEvidence ? 1 : 0) >= Self.threshold
    }

    private func readAndPersist() {
        if persistedCount == nil {
            var query = Self.query
            query[kSecReturnData as String] = true
            query[kSecMatchLimit as String] = kSecMatchLimitOne
            var value: CFTypeRef?
            switch SecItemCopyMatching(query as CFDictionary, &value) {
            case errSecSuccess:
                if let data = value as? Data, data.count == 1, let byte = data.first {
                    persistedCount = min(Self.threshold, Int(byte))
                }
            case errSecItemNotFound:
                persistedCount = 0
            default:
                break
            }
        }
        guard let persistedCount, pendingEvidence else { return }
        let count = min(Self.threshold, persistedCount + 1)
        let update = [kSecValueData as String: Data([UInt8(count)])]
        var status = SecItemUpdate(Self.query as CFDictionary, update as CFDictionary)
        if status == errSecItemNotFound {
            var item = Self.query
            item[kSecValueData as String] = update[kSecValueData as String]
            item[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
            status = SecItemAdd(item as CFDictionary, nil)
            if status == errSecDuplicateItem {
                // A concurrent reader created it. Load that value before folding pending hits in.
                self.persistedCount = nil
            }
        }
        if status == errSecSuccess {
            self.persistedCount = count
            pendingEvidence = false
        }
    }

    static func removeLegacyEvidence() {
        let defaults = UserDefaults.standard
        // The old bundle identifier check reported legitimate re-signing as tampering.
        // These unsigned values cannot be migrated into the protected counter.
        for key in ["d4b9e2f1-8c3a-4d7f-b2e5-1a9c6f4b8e2d", "c0a8b1e2-6f4d-4a9c-b3e7-1d520f8a6b34", "e7b3f014-2a8d-4c61-9f05-3b6a1e8d4c02", "5e1d7c3a-9b24-4f86-a0d3-7c2e8b1f6a49"] {
            defaults.removeObject(forKey: key)
        }
        // Clear v1 Keychain evidence written by pre-fix GOT/LiveContainer false positives.
        let legacyKeychain: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "com.aorusgram.63bf8b51",
            kSecAttrAccount as String: "v1"
        ]
        _ = SecItemDelete(legacyKeychain as CFDictionary)
    }
}
