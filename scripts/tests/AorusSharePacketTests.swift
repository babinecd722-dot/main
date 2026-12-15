import Foundation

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
        let encoded = try sender.encode(items)
        let url = sender.url
        precondition(url.absoluteString.count < 128 && !url.absoluteString.contains("unknown"))
        guard let reader = AorusSharePacket(url: url, now: now) else { fatalError("invalid ticket") }
        precondition(reader.pasteboardType == sender.pasteboardType)
        let decoded = try reader.decode(encoded, now: now)
        precondition(decoded.count == items.count)
        for (index, value) in decoded.enumerated() {
            precondition(value.data == items[index].data && value.name == items[index].name && value.kind == items[index].kind)
        }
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
