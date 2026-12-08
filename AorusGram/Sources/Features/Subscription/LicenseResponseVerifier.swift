import Foundation
import CryptoKit

// Verifies that a license API response really came from OUR server and was not
// produced by a fake server or a man-in-the-middle. The server signs every
// response with an Ed25519 PRIVATE key; the client holds only the matching
// PUBLIC key (whose leak is harmless — you cannot forge a signature with it).
//
// The signed message binds:
//   - the client's request nonce  → a captured "paid_active" cannot be replayed
//     against a different request / device; the nonce is fresh for every request, so a
//     response bearing it was made after the request was sent,
//   - a server timestamp          → the server's own clock, which a verified response
//     lends to LicenseClock.
//
// The timestamp is not compared with the device clock. That check added no freshness the
// nonce does not already prove, and it turned a phone whose clock was a few minutes off
// into one that could not confirm a paid licence at all.
//
// ROLLOUT SAFETY (this is critical): with no public key provisioned
// (SubscriptionConfig.responseSigningPublicKeyHex == "") verification is INERT —
// it returns `.unsigned` and the caller keeps the current behavior, so nothing
// breaks before the server starts signing. Once the key is baked in and the
// server signs every response, forged / unsigned responses are rejected.
//
// SECURITY: never log the body, the signature, or the key material.
enum LicenseResponseVerifier {
    enum Verdict { case ok(LicenseResponseProof), unsigned, invalid }

    // Header names — keep verbatim in sync with the server.
    private static let hSign = "X-Aorus-Resp-Sign"   // hex Ed25519 signature (64 bytes → 128 hex)
    private static let hTs   = "X-Aorus-Resp-Ts"     // unix seconds (string)

    /// `bodyData`     — the exact response bytes received.
    /// `headers`      — HTTPURLResponse.allHeaderFields (case-insensitive lookup).
    /// `requestNonce` — the nonce the client sent in X-Aorus-Nonce for THIS request.
    static func verify(bodyData: Data,
                       headers: [AnyHashable: Any],
                       requestNonce: String) -> Verdict {
        let pubHex = SubscriptionConfig.responseSigningPublicKeyHex
        guard !pubHex.isEmpty else { return .unsigned }   // not provisioned yet

        let signatureHeader = header(headers, hSign)
        let timestampHeader = header(headers, hTs)
        if signatureHeader == nil && timestampHeader == nil { return .unsigned }
        guard let signature = signatureHeader, let timestamp = timestampHeader else { return .invalid }
        let proof = LicenseResponseProof(body: bodyData, timestamp: timestamp, signature: signature, requestNonce: requestNonce)
        guard isValid(proof), let serverTime = TimeInterval(timestamp) else { return .invalid }
        LicenseClock.observe(serverTime: serverTime)
        return .ok(proof)
    }

    /// Verifies persisted data without changing the clock used for online requests.
    static func isValid(_ proof: LicenseResponseProof) -> Bool {
        guard proof.signature.utf8.count == 128, proof.requestNonce.utf8.count == 32,
              proof.timestamp.count <= 16, let ts = Int64(proof.timestamp),
              ts > 0, ts < 32_503_680_000, proof.body.count <= 2 * 1024 * 1024,
              let key = try? Curve25519.Signing.PublicKey(
                rawRepresentation: LicenseCrypto.hexDecode(SubscriptionConfig.responseSigningPublicKeyHex)
              ) else { return false }
        let hash = LicenseCrypto.sha256Hex(proof.body)
        let message = Data((proof.timestamp + "\n" + proof.requestNonce + "\n" + hash).utf8)
        return key.isValidSignature(LicenseCrypto.hexDecode(proof.signature), for: message)
    }

    // HTTP header names are case-insensitive; allHeaderFields preserves server casing.
    private static func header(_ headers: [AnyHashable: Any], _ name: String) -> String? {
        if let v = headers[name] as? String { return v }
        for (k, val) in headers {
            if let ks = k as? String, ks.caseInsensitiveCompare(name) == .orderedSame {
                return val as? String
            }
        }
        return nil
    }
}

/// The server's clock, as last seen. Requests are stamped with it, so a device whose clock
/// is wrong still has its requests accepted once one verified answer has told it the time.
/// The transport's `Date` may supply a timestamp for a single retry.
enum LicenseClock {
    private static let lock = NSLock()
    private static var offset: TimeInterval = 0

    static func now() -> TimeInterval {
        lock.lock()
        defer { lock.unlock() }
        return Date().timeIntervalSince1970 + offset
    }

    /// Takes a server time in. Returns whether the device clock was off by more than the
    /// tolerated skew, which is when a refused request is worth sending once more.
    @discardableResult
    static func observe(serverTime: TimeInterval) -> Bool {
        guard serverTime.isFinite, serverTime > 0, serverTime < 32_503_680_000 else { return false }
        let measured = serverTime - Date().timeIntervalSince1970
        lock.lock()
        defer { lock.unlock() }
        let wasOff = abs(measured - offset) > SubscriptionConfig.responseMaxSkew
        // Small differences are network latency, not a wrong clock.
        offset = abs(measured) > SubscriptionConfig.responseMaxSkew ? measured : 0
        return wasOff
    }
}
