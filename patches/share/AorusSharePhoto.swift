import Foundation
import ImageIO
import UniformTypeIdentifiers

/// Produce the same scaled JPEG accepted by Telegram's ShareItems. ImageIO
/// reads a thumbnail without first allocating a full-resolution UIKit image.
enum AorusSharePhoto {
    static func prepare(_ item: AorusSharePacket.Item) -> AorusSharePacket.Item {
        guard item.kind == .photo, item.preparedPhoto == nil else { return item }
        return autoreleasepool {
            guard let source = CGImageSourceCreateWithData(item.data as CFData,
                        [kCGImageSourceShouldCache: false] as CFDictionary),
                  CGImageSourceGetCount(source) == 1,
                  let identifier = CGImageSourceGetType(source) as String?,
                  identifier != UTType.gif.identifier else { return item }
            let options: [CFString: Any] = [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceThumbnailMaxPixelSize: 1280,
                kCGImageSourceShouldCacheImmediately: true
            ]
            guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else {
                return item
            }
            let output = NSMutableData()
            guard let destination = CGImageDestinationCreateWithData(output, UTType.jpeg.identifier as CFString, 1, nil) else {
                return item
            }
            CGImageDestinationAddImage(destination, image,
                [kCGImageDestinationLossyCompressionQuality: 0.54] as CFDictionary)
            guard CGImageDestinationFinalize(destination) else { return item }
            return AorusSharePacket.Item(name: item.name, kind: .photo, data: output as Data,
                preparedPhoto: .init(width: image.width, height: image.height))
        }
    }
}
