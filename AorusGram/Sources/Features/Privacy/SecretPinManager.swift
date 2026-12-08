import Foundation
import CryptoKit
import Security

// Dual-PIN system: real PIN shows the normal account, decoy PIN shows a
// preset "empty" profile. PINs are stored as salted SHA-256 digests in the device
// Keychain (kSecClassGenericPassword), with transparent migration of legacy plaintext
// entries and persistent exponential lockout on repeated failed attempts.
final class SecretPinManager {
    static let shared = SecretPinManager()
    private init() {}

    private let service = "com.aorusgram.secretpin"
    private let hashPrefix = "v2:"
    private let lockoutAccount = "lockout_state"
    private let lock = NSLock()

    enum PinResult {
        case realAccount
        case decoyAccount
        case incorrect
    }

    // MARK: - Load / configure

    func load() {
        // nothing to restore — Keychain is persistent across launches
    }

    var isConfigured: Bool {
        return readRaw(account: "real") != nil
    }

    // MARK: - Store / clear

    func setRealPin(_ pin: String) throws {
        lock.lock()
        defer { lock.unlock() }
        try writeHashedPin(pin, account: "real")
        resetLockoutState()
    }

    func setDecoyPin(_ pin: String) throws {
        lock.lock()
        defer { lock.unlock() }
        try writeHashedPin(pin, account: "decoy")
    }

    func clearPins() {
        lock.lock()
        deleteEntry(account: "real")
        deleteEntry(account: "decoy")
        resetLockoutState()
        lock.unlock()
        AorusGramConfig.setEnabled(.secretPin, false)
    }

    // MARK: - Evaluate

    func evaluate(pin: String) -> PinResult {
        lock.lock()
        defer { lock.unlock() }

        let now = Date().timeIntervalSince1970
        let state = readLockoutState()
        if state.lockedUntil > now {
            return .incorrect
        }

        guard let realStored = readRaw(account: "real") else { return .incorrect }
        let realMatch = verifyAndMigrate(pin: pin, stored: realStored, account: "real")
        let decoyStored = readRaw(account: "decoy")
        let decoyMatch = decoyStored.map { verifyAndMigrate(pin: pin, stored: $0, account: "decoy") } ?? false

        if realMatch {
            resetLockoutState()
            return .realAccount
        }
        if decoyMatch {
            resetLockoutState()
            return .decoyAccount
        }

        let failures = min(state.failures + 1, 9)
        let penalty: TimeInterval
        switch failures {
        case 0...4: penalty = 0
        case 5: penalty = 30
        case 6: penalty = 60
        case 7: penalty = 120
        case 8: penalty = 300
        default: penalty = 900
        }
        writeLockoutState(failures: failures, lockedUntil: penalty > 0 ? now + penalty : 0)
        return .incorrect
    }

    // MARK: - Salted SHA-256 helpers

    private func writeHashedPin(_ pin: String, account: String) throws {
        var saltBytes = [UInt8](repeating: 0, count: 16)
        let status = SecRandomCopyBytes(kSecRandomDefault, saltBytes.count, &saltBytes)
        guard status == errSecSuccess else {
            throw SecretPinError.keychainWrite(status)
        }
        let salt = Data(saltBytes)
        let digest = deriveDigest(pin: pin, salt: salt, account: account)
        let encoded = "\(hashPrefix)\(hexString(salt)):\(hexString(digest))"
        try writeRaw(encoded, account: account)
    }

    private func verifyAndMigrate(pin: String, stored: String, account: String) -> Bool {
        if stored.hasPrefix(hashPrefix) {
            let body = stored.dropFirst(hashPrefix.count)
            let parts = body.split(separator: ":", maxSplits: 1)
            guard parts.count == 2,
                  let salt = dataFromHex(String(parts[0])),
                  let expected = dataFromHex(String(parts[1])),
                  salt.count == 16, expected.count == 32 else {
                return false
            }
            let actual = deriveDigest(pin: pin, salt: salt, account: account)
            return constantTimeEqual(actual, expected)
        }

        // Legacy plaintext entry — compare constant-time and transparently migrate on match.
        let matched = constantTimeEqual(Data(pin.utf8), Data(stored.utf8))
        if matched {
            try? writeHashedPin(pin, account: account)
        }
        return matched
    }

    private func deriveDigest(pin: String, salt: Data, account: String) -> Data {
        var material = Data()
        material.append(Data("aorus-secretpin-v2:".utf8))
        material.append(Data(account.utf8))
        material.append(0x00)
        material.append(salt)
        material.append(0x00)
        material.append(Data(pin.utf8))
        var hash = Data(SHA256.hash(data: material))
        // 4096 stretched SHA-256 rounds to deter offline brute-force of short PINs.
        for _ in 0..<4096 {
            var round = Data()
            round.append(hash)
            round.append(salt)
            hash = Data(SHA256.hash(data: round))
        }
        return hash
    }

    private func constantTimeEqual(_ lhs: Data, _ rhs: Data) -> Bool {
        guard lhs.count == rhs.count else { return false }
        var diff: UInt8 = 0
        for (a, b) in zip(lhs, rhs) {
            diff |= a ^ b
        }
        return diff == 0
    }

    private func hexString(_ data: Data) -> String {
        data.map { String(format: "%02x", $0) }.joined()
    }

    private func dataFromHex(_ hex: String) -> Data? {
        guard hex.count % 2 == 0 else { return nil }
        var out = Data(capacity: hex.count / 2)
        var idx = hex.startIndex
        while idx < hex.endIndex {
            let next = hex.index(idx, offsetBy: 2)
            guard let byte = UInt8(hex[idx..<next], radix: 16) else { return nil }
            out.append(byte)
            idx = next
        }
        return out
    }

    // MARK: - Lockout persistence

    private func readLockoutState() -> (failures: Int, lockedUntil: TimeInterval) {
        guard let raw = readRaw(account: lockoutAccount) else { return (0, 0) }
        let parts = raw.split(separator: ":")
        guard parts.count == 2,
              let failures = Int(parts[0]), failures >= 0,
              let lockedUntil = TimeInterval(parts[1]), lockedUntil.isFinite else {
            return (0, 0)
        }
        return (min(failures, 9), lockedUntil)
    }

    private func writeLockoutState(failures: Int, lockedUntil: TimeInterval) {
        try? writeRaw("\(failures):\(Int64(lockedUntil))", account: lockoutAccount)
    }

    private func resetLockoutState() {
        deleteEntry(account: lockoutAccount)
    }

    // MARK: - Keychain helpers

    private func writeRaw(_ value: String, account: String) throws {
        let query: [String: Any] = [
            kSecClass as String:       kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        let attributes: [String: Any] = [
            kSecValueData as String: Data(value.utf8),
            kSecAttrAccessible as String: kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly,
        ]
        let update = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
        if update == errSecSuccess { return }
        guard update == errSecItemNotFound else { throw SecretPinError.keychainWrite(update) }
        let status = SecItemAdd(query.merging(attributes) { _, rhs in rhs } as CFDictionary, nil)
        if status != errSecSuccess {
            throw SecretPinError.keychainWrite(status)
        }
    }

    private func readRaw(account: String) -> String? {
        let query: [String: Any] = [
            kSecClass as String:       kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecReturnData as String:  true,
            kSecMatchLimit as String:  kSecMatchLimitOne,
        ]
        var result: AnyObject?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        guard status == errSecSuccess, let data = result as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    private func deleteEntry(account: String) {
        let query: [String: Any] = [
            kSecClass as String:       kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        SecItemDelete(query as CFDictionary)
    }
}

enum SecretPinError: LocalizedError {
    case keychainWrite(OSStatus)

    var errorDescription: String? {
        switch self {
        case .keychainWrite(let status):
            return "Keychain error: \(status)"
        }
    }
}
