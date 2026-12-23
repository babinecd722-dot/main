import Foundation
import CryptoKit

/// Compiled separately into the extension and TelegramUI. No shared storage or account access.
struct AorusSharePacket {
    enum Failure: Error { case invalid, expired, unsupported }
    enum Kind: String, Codable { case file, photo, video, text }
    struct PhotoSize: Codable, Equatable {
        let width: Int
        let height: Int
    }
    struct Item {
        let name: String
        let kind: Kind
        let data: Data
        var preparedPhoto: PhotoSize? = nil
    }

    private struct Header: Codable {
        let name: String
        let kind: Kind
        let size: Int
        let preparedPhoto: PhotoSize?
    }

    private static let prefix = "aorusgram://handoff/v1#"
    private static let chunk = 512 * 1024
    private let secret: Data
    let expires: Date
    private var key: SymmetricKey { SymmetricKey(data: secret) }
    private static func hex(_ bytes: Data) -> String {
        return bytes.map { String(format: "%02x", $0) }.joined()
    }

    // The random type lets the app check for this specific transfer before requesting a paste.
    var pasteboardType: String {
        return "com.aorusgram.transfer." + Self.hex(Data(SHA256.hash(data: secret).prefix(16)))
    }

    var url: URL {
        return URL(string: Self.prefix + String(Int(expires.timeIntervalSince1970)) + "." + Self.hex(secret))!
    }

    init(now: Date = Date()) {
        secret = SymmetricKey(size: .bits256).withUnsafeBytes { Data($0) }
        expires = Date(timeIntervalSince1970: floor(now.timeIntervalSince1970) + 180)
    }

    init?(url: URL, now: Date = Date()) {
        let raw = url.absoluteString
        guard raw.hasPrefix(Self.prefix), raw.utf8.count < 128 else { return nil }
        let parts = raw.dropFirst(Self.prefix.count).split(separator: ".", omittingEmptySubsequences: false)
        guard parts.count == 2, let seconds = Int(parts[0]), parts[1].utf8.count == 64 else { return nil }
        let deadline = Date(timeIntervalSince1970: Double(seconds))
        guard deadline > now, deadline.timeIntervalSince(now) <= 180 else { return nil }
        var data = Data()
        var hex = parts[1]
        while !hex.isEmpty {
            guard let byte = UInt8(hex.prefix(2), radix: 16) else { return nil }
            data.append(byte)
            hex = hex.dropFirst(2)
        }
        secret = data
        expires = deadline
        guard data.count == 32, self.url.absoluteString == raw else { return nil }
    }

    private func aad(_ ordinal: Int) -> Data {
        return Data("Aorusgram-v1/\(Int(expires.timeIntervalSince1970))/\(ordinal)".utf8)
    }

    // Avoid file creation for typical screenshots, photos and text. Keep the RAM
    // budget per transfer, not per attachment, so a large album remains file-backed.
    private static func collect(inMemory: Bool, _ write: (_ append: (Data) throws -> Void) throws -> Void) throws -> Data {
        if inMemory {
            var data = Data()
            try write { data.append($0) }
            return data
        }
        let path = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        var options: Data.WritingOptions = .withoutOverwriting
        #if os(iOS)
        options.insert(.completeFileProtection)
        #endif
        try Data().write(to: path, options: options)
        defer { try? FileManager.default.removeItem(at: path) }
        let handle = try FileHandle(forWritingTo: path)
        defer { try? handle.close() }
        try write { try handle.write(contentsOf: $0) }
        return try Data(contentsOf: path, options: .alwaysMapped)
    }

    func encode(_ items: [Item], progress: Progress? = nil, report: (Int) -> Void = { _ in }) throws -> Data {
        guard !items.isEmpty else { throw Failure.invalid }
        let headers = items.map { Header(name: $0.name, kind: $0.kind, size: $0.data.count, preparedPhoto: $0.preparedPhoto) }
        let manifest = try JSONEncoder().encode(headers)
        guard manifest.count <= Self.chunk else { throw Failure.invalid }
        let key = self.key
        let payloadSize = headers.reduce(0) { $0 + $1.size }
        let size = payloadSize + manifest.count
        progress?.totalUnitCount = Int64(payloadSize)
        let started = ProcessInfo.processInfo.systemUptime
        var lastUpdate = started
        var lastPercent = -1
        var completed = 0
        return try Self.collect(inMemory: size <= Self.chunk) { append in
            var ordinal = 0
            func record(_ bytes: Data) throws {
                guard let sealed = try AES.GCM.seal(bytes, using: key, authenticating: aad(ordinal)).combined else {
                    throw Failure.invalid
                }
                var length = UInt32(sealed.count).bigEndian
                try withUnsafeBytes(of: &length) { try append(Data($0)) }
                try append(sealed)
                ordinal += 1
            }
            try record(manifest)
            for item in items {
                for start in stride(from: item.data.startIndex, to: item.data.endIndex, by: Self.chunk) {
                    if progress?.isCancelled == true { throw CocoaError(.userCancelled) }
                    let end = min(start + Self.chunk, item.data.endIndex)
                    try autoreleasepool {
                        try record(item.data[start ..< end])
                    }
                    completed += end - start
                    if let progress {
                        progress.completedUnitCount = Int64(completed)
                        // Keep instant shares quiet. This measures local work only.
                        let now = ProcessInfo.processInfo.systemUptime
                        if now - started >= 0.2 && now - lastUpdate >= 0.05 {
                            let percent = Int(progress.fractionCompleted * 100)
                            if percent != lastPercent {
                                lastUpdate = now
                                lastPercent = percent
                                report(percent)
                            }
                        }
                    }
                }
            }
        }
    }

    func decode(_ bytes: Data, now: Date = Date(), progress: Progress? = nil) throws -> [Item] {
        guard now < expires else { throw Failure.expired }
        var cursor = bytes.startIndex
        var ordinal = 0
        let key = self.key
        func record() throws -> Data {
            if progress?.isCancelled == true { throw CocoaError(.userCancelled) }
            guard bytes.endIndex - cursor >= 4 else { throw Failure.invalid }
            let count = bytes[cursor ..< cursor + 4].reduce(0) { ($0 << 8) | Int($1) }
            cursor += 4
            guard (28 ... Self.chunk + 28).contains(count), count <= bytes.endIndex - cursor else { throw Failure.invalid }
            let box = try AES.GCM.SealedBox(combined: bytes[cursor ..< cursor + count])
            let data = try AES.GCM.open(box, using: key, authenticating: aad(ordinal))
            cursor += count
            ordinal += 1
            return data
        }
        let headers = try JSONDecoder().decode([Header].self, from: record())
        guard !headers.isEmpty else { throw Failure.invalid }
        var result: [Item] = []
        result.reserveCapacity(headers.count)
        // Bound the whole batch, while avoiding files for captions and small attachments.
        var memoryRemaining = Self.chunk
        for header in headers {
            if progress?.isCancelled == true { throw CocoaError(.userCancelled) }
            guard header.size >= 0, header.size <= bytes.endIndex - cursor,
                  !header.name.isEmpty, header.name != ".", header.name != "..",
                  !header.name.contains("/"), !header.name.contains("\\"),
                  header.name.rangeOfCharacter(from: .controlCharacters) == nil else { throw Failure.invalid }
            if let size = header.preparedPhoto {
                guard header.kind == .photo, header.size > 0, (1...1280).contains(size.width),
                      (1...1280).contains(size.height) else { throw Failure.invalid }
            }
            let data: Data
            if header.size <= memoryRemaining {
                data = header.size == 0 ? Data() : try record()
                guard data.count == header.size else { throw Failure.invalid }
                memoryRemaining -= data.count
            } else {
                data = try Self.collect(inMemory: false) { append in
                    var remaining = header.size
                    while remaining > 0 {
                        try autoreleasepool {
                            let chunk = try record()
                            guard chunk.count == min(remaining, Self.chunk) else { throw Failure.invalid }
                            try append(chunk)
                            remaining -= chunk.count
                        }
                    }
                }
            }
            result.append(Item(name: header.name, kind: header.kind, data: data, preparedPhoto: header.preparedPhoto))
        }
        guard cursor == bytes.endIndex else { throw Failure.invalid }
        return result
    }
}
