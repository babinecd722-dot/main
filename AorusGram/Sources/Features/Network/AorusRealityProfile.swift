import Foundation
import CryptoKit
import Security

struct AorusRealityCredential: Decodable, Equatable {
    let uuid: String
    let flow: String

    enum CodingKeys: String, CodingKey {
        case uuid, flow
    }

    init(uuid: String, flow: String) {
        self.uuid = uuid.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        self.flow = flow.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let rawUUID = try container.decode(String.self, forKey: .uuid)
        let rawFlow = try container.decodeIfPresent(String.self, forKey: .flow) ?? ""
        self.init(uuid: rawUUID, flow: rawFlow)
    }

    var isValid: Bool {
        guard let value = UUID(uuidString: uuid),
              value.uuidString.lowercased() == uuid else {
            return false
        }
        return flow.isEmpty || flow == "xtls-rprx-vision" || flow == "xtls-rprx-vision-udp443"
    }
}

/// uTLS ClientHello shapes Xray can imitate. Kept as a list rather than a single pinned
/// value so the masquerade can be changed from the signed profile when a censor starts
/// recognising one of them — the alternative is shipping a new build for every such move.
private let aorusAllowedFingerprints: Set<String> = [
    "chrome", "firefox", "safari", "ios", "android", "edge", "360", "qq", "random", "randomized"
]

private let aorusAllowedRealityNetworks: Set<String> = [
    "tcp", "raw", "xhttp", "grpc", "ws", "h2", "httpupgrade"
]

private struct AorusLossyRealityEndpoint: Decodable {
    let endpoint: AorusRealityEndpoint?

    init(from decoder: Decoder) {
        self.endpoint = try? AorusRealityEndpoint(from: decoder)
    }
}

struct AorusRealityEndpoint: Decodable, Equatable {
    let address: String
    let port: Int
    let region: String?
    let serverName: String
    let publicKey: String
    let shortId: String
    let spiderX: String
    let fingerprint: String
    let priority: Int
    /// Stable identity from the control plane (`de_direct`, `fi_via_moscow`, …). The UI keys
    /// its card off this rather than off priority or address, both of which move.
    let id: String?
    let country: String?
    let routeType: String?
    let via: String?
    /// Optional transport network (`tcp`, `raw`, `xhttp`, `grpc`). Defaults to `tcp`.
    let network: String?

    enum CodingKeys: String, CodingKey {
        case address, port, region, priority, fingerprint, id, country, via, network
        case serverName = "server_name"
        case publicKey = "public_key"
        case shortId = "short_id"
        case spiderX = "spider_x"
        case routeType = "route_type"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let rawAddress = try container.decode(String.self, forKey: .address)
            .trimmingCharacters(in: .whitespacesAndNewlines)
        // Strip optional IPv6 brackets `[::1]` so Xray and NWEndpoint receive a bare host.
        if rawAddress.hasPrefix("["), rawAddress.hasSuffix("]"), rawAddress.count > 2 {
            self.address = String(rawAddress.dropFirst().dropLast())
        } else {
            self.address = rawAddress
        }
        if let intPort = try? container.decode(Int.self, forKey: .port) {
            self.port = intPort
        } else if let stringPort = try? container.decode(String.self, forKey: .port),
                  let parsed = Int(stringPort.trimmingCharacters(in: .whitespacesAndNewlines)) {
            self.port = parsed
        } else {
            self.port = 0
        }
        let rawRegion = try container.decodeIfPresent(String.self, forKey: .region)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        self.region = (rawRegion?.isEmpty == false) ? rawRegion : nil

        self.serverName = Self.normalizeServerName(
            try container.decode(String.self, forKey: .serverName)
        )

        // Repair standard base64 (+, /, =) into Xray's unpadded base64url form.
        let rawKey = try container.decode(String.self, forKey: .publicKey)
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
        self.publicKey = rawKey

        let rawShortId: String
        if let stringShortId = try? container.decodeIfPresent(String.self, forKey: .shortId) {
            rawShortId = stringShortId
        } else if let intShortId = try? container.decodeIfPresent(Int64.self, forKey: .shortId) {
            rawShortId = String(intShortId)
        } else {
            rawShortId = ""
        }
        self.shortId = rawShortId.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()

        let rawSpiderX = (try container.decodeIfPresent(String.self, forKey: .spiderX) ?? "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if rawSpiderX.isEmpty {
            self.spiderX = "/"
        } else if rawSpiderX.hasPrefix("/") {
            self.spiderX = rawSpiderX
        } else {
            self.spiderX = "/" + rawSpiderX
        }

        let rawFingerprint = (try container.decodeIfPresent(String.self, forKey: .fingerprint) ?? "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .lowercased()
        self.fingerprint = Self.normalizeFingerprint(rawFingerprint)

        if let intPriority = try? container.decodeIfPresent(Int.self, forKey: .priority) {
            self.priority = intPriority
        } else if let stringPriority = try? container.decodeIfPresent(String.self, forKey: .priority),
                  let parsed = Int(stringPriority.trimmingCharacters(in: .whitespacesAndNewlines)) {
            self.priority = parsed
        } else {
            self.priority = 1
        }

        let rawId = try container.decodeIfPresent(String.self, forKey: .id)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        self.id = (rawId?.isEmpty == false) ? rawId : nil

        let rawCountry = try container.decodeIfPresent(String.self, forKey: .country)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        self.country = (rawCountry?.isEmpty == false) ? rawCountry : nil

        let rawRouteType = try container.decodeIfPresent(String.self, forKey: .routeType)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        self.routeType = (rawRouteType?.isEmpty == false) ? rawRouteType : nil

        let rawVia = try container.decodeIfPresent(String.self, forKey: .via)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        self.via = (rawVia?.isEmpty == false) ? rawVia : nil

        let rawNetwork = try container.decodeIfPresent(String.self, forKey: .network)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .lowercased()
        self.network = (rawNetwork?.isEmpty == false) ? rawNetwork : nil
    }

    private static func normalizeServerName(_ raw: String) -> String {
        var value = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if let schemeRange = value.range(of: "://") {
            value = String(value[schemeRange.upperBound...])
        }
        if let slashIndex = value.firstIndex(of: "/") {
            value = String(value[..<slashIndex])
        }
        if let colonIndex = value.firstIndex(of: ":") {
            value = String(value[..<colonIndex])
        }
        while value.hasSuffix(".") {
            value.removeLast()
        }
        return value
    }

    private static func normalizeFingerprint(_ raw: String) -> String {
        guard !raw.isEmpty else { return "chrome" }
        if aorusAllowedFingerprints.contains(raw) { return raw }
        for known in ["firefox", "chrome", "safari", "ios", "android", "edge", "randomized", "random", "360", "qq"] {
            if raw.hasPrefix(known) { return known }
        }
        return raw
    }

    /// Transport network passed to Xray (`raw` is mapped to `tcp` for maximum core compatibility).
    var effectiveNetwork: String {
        guard let network else { return "tcp" }
        return network == "raw" ? "tcp" : network
    }

    /// Human-readable reason this endpoint was dropped, or nil when it is usable.
    ///
    /// Returned instead of a bare Bool so a rejected endpoint can say why in the diagnostic
    /// log. Silently dropping one and leaving an empty server list was the previous
    /// behaviour, and it made a server-side typo indistinguishable from an outage.
    var invalidReason: String? {
        let normalizedAddress = address.lowercased()
        if address.isEmpty || address.count > 255 { return "address_length" }
        guard normalizedAddress != "0.0.0.0",
              normalizedAddress != "::",
              normalizedAddress != "::0" else {
            return "address_unspecified"
        }
        if aorusIsLoopbackProxyHost(normalizedAddress) { return "address_loopback" }
        if !(1 ... 65_535).contains(port) { return "port_range" }
        if !(0 ... 1000).contains(priority) { return "priority_range" }
        if !(40 ... 64).contains(publicKey.count) || !publicKey.utf8.allSatisfy(Self.isBase64URLByte) { return "public_key" }
        if shortId.count > 16 || !shortId.count.isMultiple(of: 2) { return "short_id_length" }
        if !shortId.allSatisfy({ $0.isASCII && $0.isHexDigit }) { return "short_id_charset" }
        if !Self.isValidHostname(serverName) { return "server_name" }
        if !spiderX.hasPrefix("/") || spiderX.count > 128 || spiderX.unicodeScalars.contains(where: { $0.value < 0x20 || $0.value == 0x7f }) {
            return "spider_x"
        }
        if !aorusAllowedFingerprints.contains(fingerprint) { return "fingerprint" }
        if let network, !aorusAllowedRealityNetworks.contains(network) { return "network" }
        // `region` is a display label only and never enters Xray config; allow localized names
        // (such as "Германия") while blocking control characters and unbounded strings.
        if let region, region.count > 64 || region.unicodeScalars.contains(where: { $0.value < 0x20 || $0.value == 0x7f }) {
            return "region_charset"
        }
        // Accepts both an IPv4/IPv6 literal and a DNS hostname: the control plane issues
        // hostnames so the dial target can move without a client release, and NAT64 networks
        // need a name to synthesise from.
        if !address.utf8.allSatisfy({ byte in
            (byte >= 0x30 && byte <= 0x39) || (byte >= 0x41 && byte <= 0x5a) ||
            (byte >= 0x61 && byte <= 0x7a) || byte == 0x2d || byte == 0x2e || byte == 0x3a
        }) { return "address_charset" }
        return nil
    }

    var isValid: Bool { return invalidReason == nil }

    /// Identity used by the UI and by failover bookkeeping. Falls back to address:port for
    /// profiles issued before the control plane carried an id.
    var stableId: String {
        if let id, !id.isEmpty { return id }
        return "\(address):\(port)"
    }

    /// Deduplication key covering every wire-level parameter so two distinct routes on the same
    /// host:port (e.g. different SNI or fingerprint) can coexist while exact duplicates collapse.
    var wireKey: String {
        return "\(address.lowercased()):\(port)|\(serverName)|\(publicKey)|\(shortId)|\(fingerprint)|\(effectiveNetwork)"
    }

    private static func isBase64URLByte(_ byte: UInt8) -> Bool {
        (byte >= 0x30 && byte <= 0x39) ||
        (byte >= 0x41 && byte <= 0x5a) ||
        (byte >= 0x61 && byte <= 0x7a) ||
        byte == 0x2d || byte == 0x5f
    }

    private static func isValidHostname(_ value: String) -> Bool {
        guard !value.isEmpty, value.count <= 253 else { return false }
        let labels = value.split(separator: ".", omittingEmptySubsequences: false)
        guard labels.count >= 2 else { return false }
        return labels.allSatisfy { label in
            guard !label.isEmpty, label.count <= 63,
                  label.first != "-", label.last != "-" else {
                return false
            }
            return label.utf8.allSatisfy {
                ($0 >= 0x30 && $0 <= 0x39) ||
                ($0 >= 0x41 && $0 <= 0x5a) ||
                ($0 >= 0x61 && $0 <= 0x7a) || $0 == 0x2d
            }
        }
    }
}

struct AorusRealityProfile: Decodable, Equatable {
    let schema: Int
    let deviceHash: String
    let issuedAt: Int64
    let expiresAt: Int64
    let activeUntil: Int64
    let credential: AorusRealityCredential
    let endpoints: [AorusRealityEndpoint]

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.schema = try container.decode(Int.self, forKey: .schema)
        self.deviceHash = try container.decode(String.self, forKey: .deviceHash)
        self.issuedAt = try container.decode(Int64.self, forKey: .issuedAt)
        self.expiresAt = try container.decode(Int64.self, forKey: .expiresAt)
        self.activeUntil = try container.decode(Int64.self, forKey: .activeUntil)
        self.credential = try container.decode(AorusRealityCredential.self, forKey: .credential)
        let rawEndpoints = try container.decode([AorusLossyRealityEndpoint].self, forKey: .endpoints)
        self.endpoints = rawEndpoints.compactMap(\.endpoint)
    }

    /// The endpoints that survived validation, deduplicated by wire configuration in control-plane order.
    var validEndpoints: [AorusRealityEndpoint] {
        var seen = Set<String>()
        var result: [AorusRealityEndpoint] = []
        for endpoint in endpoints where endpoint.isValid {
            if seen.insert(endpoint.wireKey).inserted {
                result.append(endpoint)
            }
        }
        return result
    }

    /// Why each rejected endpoint was rejected, for the diagnostic log.
    var rejectedEndpoints: [(id: String, reason: String)] {
        return endpoints.compactMap { endpoint in
            guard let reason = endpoint.invalidReason else { return nil }
            return (endpoint.stableId, reason)
        }
    }

    enum CodingKeys: String, CodingKey {
        case schema, credential, endpoints
        case deviceHash = "device_hash"
        case issuedAt = "issued_at"
        case expiresAt = "expires_at"
        case activeUntil = "active_until"
    }

    func validationFailureReason(
        for expectedDeviceHash: String,
        now: Int64 = Int64(Date().timeIntervalSince1970)
    ) -> String? {
        if schema != 1 { return "profile_schema_\(schema)" }
        let normalizedExpected = expectedDeviceHash.lowercased()
        let normalizedDevice = deviceHash.lowercased()
        if normalizedDevice != normalizedExpected || normalizedDevice.count != 64 || !normalizedDevice.allSatisfy({ $0.isASCII && $0.isHexDigit }) {
            return "device_hash_mismatch"
        }
        if issuedAt > now + 300 { return "issued_in_future" }
        if expiresAt <= now { return "profile_expired" }
        if activeUntil < expiresAt { return "active_until_before_expiry" }
        if !credential.isValid { return "credential_invalid" }
        if !(1 ... 32).contains(endpoints.count) { return "endpoints_count_\(endpoints.count)" }
        if validEndpoints.isEmpty {
            if let firstRejected = rejectedEndpoints.first {
                return "endpoint_\(firstRejected.reason)"
            }
            return "no_valid_endpoints"
        }
        return nil
    }

    func isValid(for expectedDeviceHash: String, now: Int64 = Int64(Date().timeIntervalSince1970)) -> Bool {
        return validationFailureReason(for: expectedDeviceHash, now: now) == nil
    }
}

struct AorusRealityEnvelope: Decodable {
    let payload: String
    let timestamp: String
    let signature: String
    let requestNonce: String
}

enum AorusRealityEnvelopeVerifier {
    enum DecodeResult {
        case success(AorusRealityProfile)
        case failure(String)
    }

    // requestNonce is the Worker's nonce for its signed request to License API.
    // The client request nonce is independently verified inside the P-256 device
    // proof before License API issues this device-bound payload.
    static func decode(
        _ envelope: AorusRealityEnvelope,
        expectedDeviceHash: String
    ) -> AorusRealityProfile? {
        switch decodeResult(envelope, expectedDeviceHash: expectedDeviceHash) {
        case let .success(profile):
            return profile
        case .failure:
            return nil
        }
    }

    static func decodeResult(
        _ envelope: AorusRealityEnvelope,
        expectedDeviceHash: String
    ) -> DecodeResult {
        guard envelope.timestamp.utf8.count <= 16,
              let timestamp = Int64(envelope.timestamp), timestamp > 0 else {
            return .failure("envelope_timestamp_invalid")
        }
        guard abs(Date().timeIntervalSince1970 - Double(timestamp)) <= 300 else {
            return .failure("envelope_timestamp_skew")
        }
        guard envelope.requestNonce.count == 32,
              envelope.requestNonce == envelope.requestNonce.lowercased(),
              envelope.requestNonce.allSatisfy({ $0.isASCII && $0.isHexDigit }) else {
            return .failure("envelope_nonce_invalid")
        }
        guard envelope.payload.utf8.count <= 87_384,
              let payload = Data(aorusBase64URL: envelope.payload),
              payload.count <= 65_536 else {
            return .failure("envelope_payload_invalid")
        }
        guard envelope.signature.utf8.count == 128,
              let signature = Data(aorusHex: envelope.signature), signature.count == 64 else {
            return .failure("envelope_signature_format")
        }
        guard let keyData = Data(aorusHex: SubscriptionConfig.responseSigningPublicKeyHex), keyData.count == 32,
              let key = try? Curve25519.Signing.PublicKey(rawRepresentation: keyData) else {
            return .failure("envelope_key_invalid")
        }

        let digest = SHA256.hash(data: payload).map { String(format: "%02x", $0) }.joined()
        let message = Data("\(envelope.timestamp)\n\(envelope.requestNonce)\n\(digest)".utf8)
        guard key.isValidSignature(signature, for: message) else {
            return .failure("envelope_signature_invalid")
        }
        guard let profile = try? JSONDecoder().decode(AorusRealityProfile.self, from: payload) else {
            return .failure("profile_json_decode_failed")
        }
        if let reason = profile.validationFailureReason(for: expectedDeviceHash) {
            return .failure(reason)
        }
        return .success(profile)
    }
}

enum AorusRealityDeviceIdentity {
    struct Proof {
        let publicKey: String
        let signature: String
    }

    private static let tag = Data("com.aorusgram.reality.device-key.v1".utf8)
    private static let lock = NSLock()

    static func proof(timestamp: String, nonce: String, deviceHash: String) -> Proof? {
        guard timestamp.allSatisfy({ $0.isNumber }),
              nonce.count == 32, nonce.allSatisfy({ $0.isHexDigit }),
              deviceHash.count == 64, deviceHash.allSatisfy({ $0.isHexDigit }) else {
            return nil
        }
        lock.lock()
        defer { lock.unlock() }
        guard let privateKey = loadOrCreateKey(),
              let publicKey = SecKeyCopyPublicKey(privateKey),
              let publicData = SecKeyCopyExternalRepresentation(publicKey, nil) as Data?,
              publicData.count == 65, publicData.first == 0x04 else {
            return nil
        }
        let message = Data("aorus-reality-profile-v1\n\(timestamp)\n\(nonce)\n\(deviceHash)".utf8)
        guard SecKeyIsAlgorithmSupported(privateKey, .sign, .ecdsaSignatureMessageX962SHA256),
              let signature = SecKeyCreateSignature(
                privateKey,
                .ecdsaSignatureMessageX962SHA256,
                message as CFData,
                nil
              ) as Data? else {
            return nil
        }
        return Proof(publicKey: publicData.aorusBase64URL, signature: signature.aorusBase64URL)
    }

    private static func loadOrCreateKey() -> SecKey? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassKey,
            kSecAttrApplicationTag as String: tag,
            kSecAttrKeyType as String: kSecAttrKeyTypeECSECPrimeRandom,
            kSecReturnRef as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne
        ]
        var item: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &item)
        if status == errSecItemNotFound { return createKey() }
        guard status == errSecSuccess else { return nil }
        // Checked by type id, not by `as?`: Swift rejects a conditional downcast to a
        // CoreFoundation type outright. Every other way this lookup can fail returns nil,
        // and a keychain that answered with something other than a key should not be the
        // one path that crashes.
        guard let item, CFGetTypeID(item) == SecKeyGetTypeID() else { return nil }
        return (item as! SecKey)
    }

    private static func createKey() -> SecKey? {
        #if !targetEnvironment(simulator)
        if let access = SecAccessControlCreateWithFlags(
            kCFAllocatorDefault,
            kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
            .privateKeyUsage,
            nil
        ) {
            let seAttrs: [String: Any] = [
                kSecAttrKeyType as String: kSecAttrKeyTypeECSECPrimeRandom,
                kSecAttrKeySizeInBits as String: 256,
                kSecAttrTokenID as String: kSecAttrTokenIDSecureEnclave,
                kSecPrivateKeyAttrs as String: [
                    kSecAttrIsPermanent as String: true,
                    kSecAttrApplicationTag as String: tag,
                    kSecAttrAccessControl as String: access
                ]
            ]
            if let seKey = SecKeyCreateRandomKey(seAttrs as CFDictionary, nil) {
                return seKey
            }
        }
        #endif
        let privateAttributes: [String: Any] = [
            kSecAttrIsPermanent as String: true,
            kSecAttrApplicationTag as String: tag,
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        ]
        let base: [String: Any] = [
            kSecAttrKeyType as String: kSecAttrKeyTypeECSECPrimeRandom,
            kSecAttrKeySizeInBits as String: 256,
            kSecPrivateKeyAttrs as String: privateAttributes
        ]
        return SecKeyCreateRandomKey(base as CFDictionary, nil)
    }
}

private extension Data {
    init?(aorusHex value: String) {
        guard value.count.isMultiple(of: 2) else { return nil }
        var result = Data(capacity: value.count / 2)
        var index = value.startIndex
        while index < value.endIndex {
            guard let next = value.index(index, offsetBy: 2, limitedBy: value.endIndex),
                  let byte = UInt8(value[index ..< next], radix: 16) else { return nil }
            result.append(byte)
            index = next
        }
        self = result
    }

    init?(aorusBase64URL value: String) {
        guard !value.isEmpty,
              value.utf8.allSatisfy({
                ($0 >= 0x30 && $0 <= 0x39) || ($0 >= 0x41 && $0 <= 0x5a) ||
                ($0 >= 0x61 && $0 <= 0x7a) || $0 == 0x2d || $0 == 0x5f
              }) else { return nil }
        var base64 = value.replacingOccurrences(of: "-", with: "+")
            .replacingOccurrences(of: "_", with: "/")
        base64 += String(repeating: "=", count: (4 - base64.count % 4) % 4)
        guard let decoded = Data(base64Encoded: base64) else { return nil }
        self = decoded
    }

    var aorusBase64URL: String {
        base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }
}
