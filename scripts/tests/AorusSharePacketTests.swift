import Foundation
#if canImport(ImageIO)
import ImageIO
#endif

@main
struct AorusSharePacketTests {
    static func main() throws {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let sender = AorusSharePacket(now: now)
        let items: [AorusSharePacket.Item] = [
            .init(name: "Снимок.PNG", kind: .photo, data: Data([137, 80, 78, 71])),
            .init(name: "архив.unknown", kind: .file, data: Data(repeating: 0x5A, count: 1_100_021)),
            .init(name: "empty", kind: .file, data: Data()),
            .init(name: "text.txt", kind: .text, data: Data("Пример ссылки".utf8))
        ]
        let job = Progress(totalUnitCount: 0)
        let encoded = try sender.encode(items, progress: job)
        precondition(job.totalUnitCount == Int64(items.reduce(0) { $0 + $1.data.count }))
        precondition(job.completedUnitCount == job.totalUnitCount)
        let cancelled = Progress(totalUnitCount: 0)
        cancelled.cancel()
        do {
            _ = try sender.encode(items, progress: cancelled)
            fatalError("cancelled packet was encoded")
        } catch let error as CocoaError where error.code == .userCancelled {
            precondition(cancelled.completedUnitCount == 0)
        }
        let url = sender.url
        precondition(url.absoluteString.count < 128 && !url.absoluteString.contains("unknown"))
        guard let reader = AorusSharePacket(url: url, now: now) else { fatalError("invalid ticket") }
        precondition(reader.pasteboardType == sender.pasteboardType)
        do {
            _ = try reader.decode(encoded, now: now, progress: cancelled)
            fatalError("cancelled incoming packet was processed")
        } catch let error as CocoaError where error.code == .userCancelled {}
        let decoded = try reader.decode(encoded, now: now)
        precondition(decoded.count == items.count)
        for (index, value) in decoded.enumerated() {
            precondition(value.data == items[index].data && value.name == items[index].name && value.kind == items[index].kind)
        }
        let thumbnail = AorusSharePacket.Item(name: "screenshot.png", kind: .photo, data: Data([1, 2, 3]),
                                              preparedPhoto: .init(width: 600, height: 1280))
        let small = try reader.decode(sender.encode([thumbnail]), now: now)
        precondition(small[0].preparedPhoto == thumbnail.preparedPhoto && small[0].data == thumbnail.data)
        var invalidPhoto = thumbnail
        invalidPhoto.preparedPhoto = .init(width: 0, height: 1281)
        let malformed = try sender.encode([invalidPhoto])
        precondition((try? reader.decode(malformed, now: now)) == nil)
        for length in [0, 524_287, 524_288, 524_289] {
            let payload = Data(repeating: 0x76, count: length + 5).dropFirst(5)
            let packed = try sender.encode([.init(name: "data", kind: .file, data: payload)])
            let unpacked = try reader.decode(packed, now: now)
            precondition(unpacked[0].data == payload)
        }
        #if canImport(ImageIO)
        let png = try Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))
        let photo = AorusSharePhoto.prepare(.init(name: "photo.png", kind: .photo, data: png))
        guard let size = photo.preparedPhoto else { fatalError("missing scaled photo") }
        precondition(size.width == 120 && size.height == 120 && photo.data.starts(with: [0xff, 0xd8]))
        let prepared = try reader.decode(sender.encode([photo]), now: now)
        precondition(prepared[0].data == photo.data && prepared[0].preparedPhoto == size)
        precondition(AorusSharePhoto.prepare(.init(name: "file.png", kind: .file, data: png)).data == png)
        #endif
        let expired = now.addingTimeInterval(181)
        precondition(AorusSharePacket(url: url, now: expired) == nil)
        precondition((try? reader.decode(encoded, now: expired)) == nil)
        precondition(AorusSharePacket(url: URL(string: "tg://handoff/v1#bad")!, now: now) == nil)
        precondition(AorusSharePacket(url: url.appendingPathComponent("more"), now: now) == nil)
        precondition((try? AorusSharePacket(now: now).decode(encoded, now: now)) == nil)
        var damaged = Data(encoded)
        damaged[damaged.count / 2] ^= 1
        for bad in [damaged, Data(encoded.dropLast()), encoded + Data([1]), Data([0xff, 0xff, 0xff, 0xff])] {
            precondition((try? reader.decode(bad, now: now)) == nil)
        }
        let invalid = try sender.encode([.init(name: "../outside", kind: .file, data: Data())])
        precondition((try? reader.decode(invalid, now: now)) == nil)
        print("AorusSharePacket round trip, expiry, wrong key, corruption and path checks passed")
    }
}
