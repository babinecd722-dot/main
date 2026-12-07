import Foundation
#if canImport(AorusSecCore)
import AorusSecCore
#endif

/// Swift facade over the native C/ARM64 `AorusSecCore` module.
///
/// Every call is guarded by `#if canImport(AorusSecCore)` so standalone host
/// `swiftc` unit tests keep compiling without Bazel, while release iOS builds
/// execute directly against the hidden-visibility C/ARM64 implementation.
enum AorusSecRuntime {
    @inline(__always)
    static func decodeBytes(_ encoded: [UInt8], nonce: UInt64) -> [UInt8] {
        guard !encoded.isEmpty else { return [] }
        #if canImport(AorusSecCore)
        var out = [UInt8](repeating: 0, count: encoded.count)
        encoded.withUnsafeBufferPointer { src in
            out.withUnsafeMutableBufferPointer { dst in
                if let sp = src.baseAddress, let dp = dst.baseAddress {
                    aorus_sec_decode_blob(sp, encoded.count, nonce, dp)
                }
            }
        }
        return out
        #else
        return encoded
        #endif
    }

    @inline(__always)
    static func decodeString(_ encoded: [UInt8], nonce: UInt64) -> String {
        var bytes = decodeBytes(encoded, nonce: nonce)
        defer { zero(&bytes) }
        return String(decoding: bytes, as: UTF8.self)
    }

    @inline(__always)
    static func zero(_ bytes: inout [UInt8]) {
        guard !bytes.isEmpty else { return }
        bytes.withUnsafeMutableBytes { raw in
            guard let base = raw.baseAddress else { return }
            #if canImport(AorusSecCore)
            aorus_sec_zero(base, raw.count)
            #else
            raw.initializeMemory(as: UInt8.self, repeating: 0)
            #endif
        }
    }

    @inline(__always)
    static func zero(_ data: inout Data) {
        guard !data.isEmpty else { return }
        data.withUnsafeMutableBytes { raw in
            guard let base = raw.baseAddress else { return }
            #if canImport(AorusSecCore)
            aorus_sec_zero(base, raw.count)
            #else
            raw.initializeMemory(as: UInt8.self, repeating: 0)
            #endif
        }
    }

    @inline(__always)
    static func checkCapability(slot: UInt32, callerOK: Bool) -> Bool {
        #if canImport(AorusSecCore)
        let challenge = UInt64.random(in: 1 ... UInt64.max)
        let ok: UInt32 = callerOK ? 1 : 0
        let token: UInt64
        switch slot & 3 {
        case 0: token = aorus_sec_cap_k0(challenge, slot, ok)
        case 1: token = aorus_sec_cap_k1(challenge, slot, ok)
        case 2: token = aorus_sec_cap_k2(challenge, slot, ok)
        default: token = aorus_sec_cap_k3(challenge, slot, ok)
        }
        return aorus_sec_verify_cap(challenge, slot, token) != 0
        #else
        return callerOK
        #endif
    }
}
