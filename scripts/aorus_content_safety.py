"""Install defensive checks at Telegram's profile and media rendering boundaries."""

from pathlib import Path
import re


_PROFILE = "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/"
_STICKER = "submodules/AnimatedStickerNode/Sources/"
_MARK = "AORUS_CONTENT_SAFETY"


def _edit(text: str, old: str, new: str, count: int = 1) -> str:
    if text.count(old) != count:
        raise RuntimeError(f"Content safety: expected {count} occurrence(s) of {old[:110]!r}, got {text.count(old)}")
    return text.replace(old, new)


def _install(root: Path, relative: str, transform) -> None:
    path = root / relative
    source = path.read_text(encoding="utf-8")
    if _MARK in source:
        return
    updated = transform(source)
    if _MARK not in updated:
        raise RuntimeError(f"Content safety marker missing in {relative}")
    path.write_text(updated, encoding="utf-8")


_PROFILE_TEXT = r'''
// AORUS_CONTENT_SAFETY: bound shaping work without altering stored names or biography offsets.
func aorusProfileDisplayText(_ value: String, multiline: Bool = false) -> String {
    let limit = multiline ? 4096 : 512
    var filtered = String.UnicodeScalarView()
    for scalar in value.unicodeScalars.prefix(limit * 4) {
        switch scalar.value {
        case 0x09, 0x0A, 0x0D, 0x2028, 0x2029:
            if multiline {
                filtered.append(scalar)
            } else {
                filtered.append(" ")
            }
        case 0x2800:
            filtered.append(" ")
        case 0x200C, 0x200D, 0x180B...0x180D, 0x180F, 0xFE00...0xFE0F, 0xE0020...0xE007F, 0xE0100...0xE01EF:
            filtered.append(scalar)
        default:
            let properties = scalar.properties
            if properties.generalCategory != .control && properties.generalCategory != .format &&
                !properties.isDefaultIgnorableCodePoint && !properties.isNoncharacterCodePoint {
                filtered.append(scalar)
            } else if multiline {
                // Do not join separated URL or mention tokens when the biography is parsed.
                filtered.append(" ")
            }
        }
    }

    var result = ""
    var remaining = limit
    for character in String(filtered) {
        let scalars = character.unicodeScalars
        let hasBase = scalars.contains { scalar in
            if scalar.properties.isDefaultIgnorableCodePoint { return false }
            switch scalar.properties.generalCategory {
            case .nonspacingMark, .spacingMark, .enclosingMark:
                return false
            default:
                return true
            }
        }
        if !hasBase { continue }
        // Keep ordinary composed letters, flags and emoji sequences together.
        if scalars.count > 48 {
            if multiline, remaining > 0 {
                result.append(" ")
                remaining -= 1
            }
            continue
        }
        let length = character.utf16.count
        if length > remaining {
            if multiline {
                guard let boundary = result.lastIndex(where: \.isWhitespace) else { return "" }
                result = String(result[..<boundary])
            }
            break
        }
        result.append(character)
        remaining -= length
    }
    if result.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
        return ""
    }
    return result
}
// End AORUS_CONTENT_SAFETY profile display text.
'''


def _profile_header(source: str) -> str:
    start = r'''            title = title.replacingOccurrences(of: "\u{1160}", with: "").replacingOccurrences(of: "\u{3164}", with: "")'''
    prefix, anchor, rest = source.partition(start)
    if not anchor:
        raise RuntimeError("Content safety: missing native profile title cleanup")
    title_fallback, anchor, suffix = rest.partition("            titleStringText = title\n")
    if not anchor:
        raise RuntimeError("Content safety: missing native profile title assignment")
    phone = re.search(r"title = formatPhoneNumber\(context: self\.context, number: (.*)\)", title_fallback)
    if phone is None:
        raise RuntimeError("Content safety: missing profile title phone fallback")
    normalized_title = r'''            title = aorusProfileDisplayText(title)
            if title.isEmpty, case let .user(user) = peer, let phone = user.phone {
                let displayPhone = aorusProfileDisplayText(PHONE_SOURCE)
                if !displayPhone.isEmpty {
                    title = aorusProfileDisplayText(formatPhoneNumber(context: self.context, number: displayPhone))
                }
            }
            if title.isEmpty, let addressName = peer.addressName {
                let displayAddress = aorusProfileDisplayText(addressName)
                if !displayAddress.isEmpty {
                    title = "@\(displayAddress)"
                }
            }
            if title.isEmpty {
                title = "_"
            }

'''
    source = prefix + normalized_title.replace("PHONE_SOURCE", phone[1]) + anchor + suffix
    source = _edit(source, "                    statusText = peer.debugDisplayTitle\n", "                    statusText = aorusProfileDisplayText(peer.debugDisplayTitle)\n")
    source, count = re.subn(r"(?m)^( +var subtitle = formatPhoneNumber\(context: self\.context, number: )(.*)\)$",
                            r"\1aorusProfileDisplayText(\2))", source)
    if count != 1:
        raise RuntimeError(f"Content safety: expected one profile phone subtitle, got {count}")
    source = _edit(source, '                    subtitle = "\\(subtitle) • @\\(mainUsername)"\n',
                   '                    let displayUsername = aorusProfileDisplayText(mainUsername)\n'
                   '                    if !displayUsername.isEmpty {\n'
                   '                        subtitle = "\\(subtitle) • @\\(displayUsername)"\n'
                   '                    }\n')
    return source + "\n" + _PROFILE_TEXT


def _profile_items(source: str) -> str:
    source = _edit(source, """            var hasAbout = false
            if let about = cachedData.about, !about.isEmpty {
                hasAbout = true
            }
""", """            // AORUS_CONTENT_SAFETY: detect markup after filtering the displayed biography.
            let displayAbout = aorusProfileDisplayText(cachedData.about ?? "", multiline: true)
            let hasAbout = !displayAbout.isEmpty
""")
    source = _edit(source, "                    if let about = cachedData.about, !about.isEmpty {\n",
                   "                    if hasAbout {\n")
    source = _edit(source, 'text: cachedData.about ?? "", textColor: .primary, textBehavior:',
                   'text: displayAbout, textColor: .primary, textBehavior:')
    return _edit(source, "} else if let about = cachedData.about, !about.isEmpty {",
                 "} else if let about = cachedData.about.map({ aorusProfileDisplayText($0, multiline: true) }), !about.isEmpty {", count=2)


def _profile_bio(source: str) -> str:
    return _edit(source, "            guard let bioText, !bioText.isEmpty else {\n",
                 "            // AORUS_CONTENT_SAFETY: copying and translating use the same text as the profile.\n"
                 "            let displayBio = bioText.map { aorusProfileDisplayText($0, multiline: true) }\n"
                 "            guard let bioText = displayBio, !bioText.isEmpty else {\n")


def _entity_decoder(source: str) -> str:
    source = _edit(source, '        self.range = Int(decoder.decodeInt32ForKey("start", orElse: 0)) ..< Int(decoder.decodeInt32ForKey("end", orElse: 0))\n',
                   '''        // AORUS_CONTENT_SAFETY: a damaged cache must not trap when constructing the range.
        let start = decoder.decodeInt32ForKey("start", orElse: 0)
        let end = decoder.decodeInt32ForKey("end", orElse: 0)
        self.range = start >= 0 && end > start ? Int(start) ..< Int(end) : 0 ..< 0
''')
    return _edit(source, "        self.range = Int(rangeStart) ..< Int(rangeEnd)\n",
                 "        self.range = rangeStart >= 0 ? Int(rangeStart) ..< Int(rangeEnd) : 0 ..< 0\n")


def _text_layout(source: str) -> str:
    source = _edit(source, """        if let attributedString = self.attributedString {
            var range = NSRange()
            let _ = attributedString.attribute(NSAttributedString.Key(rawValue: name), at: index, effectiveRange: &range)
""", """        // AORUS_CONTENT_SAFETY: hit testing can resolve to the end of the string.
        if let attributedString = self.attributedString, index >= 0 && index < attributedString.length {
            var range = NSRange()
            let _ = attributedString.attribute(NSAttributedString.Key(rawValue: name), at: index, effectiveRange: &range)
""", count=3)
    return _edit(source, "                if let attributedString = attributedString, embeddedItem.range.location < attributedString.length {\n",
                 "                if let attributedString = attributedString, embeddedItem.range.location >= 0, embeddedItem.range.location < attributedString.length {\n")


def _untrusted_image(source: str) -> str:
    return _edit(source, """    if size.width <= 0.0 || size.height <= 0.0 {
        return nil
    }
    guard let source = untrustedImageSource(data), let header = untrustedImageHeader(source: source) else {
        return nil
    }
    let actualScale = scale ?? deviceScale
""", """    // AORUS_CONTENT_SAFETY: reject invalid destination geometry before bitmap allocation.
    let actualScale = scale ?? deviceScale
    guard size.width.isFinite, size.height.isFinite, actualScale.isFinite,
          size.width > 0, size.height > 0, actualScale > 0,
          size.width * actualScale <= CGFloat(untrustedImageMaxSide),
          size.height * actualScale <= CGFloat(untrustedImageMaxSide),
          let source = untrustedImageSource(data), let header = untrustedImageHeader(source: source) else {
        return nil
    }
""")


_GZIP_DECODE = '''// AORUS_CONTENT_SAFETY: all exits after initialization release the inflater.
NSData * _Nullable TGGUnzipData(NSData *data, uint sizeLimit)
{
    if (!TGIsGzippedData(data) || data.length > UINT_MAX) {
        return nil;
    }

    z_stream stream = {0};
    stream.avail_in = (uInt)data.length;
    stream.next_in = (Bytef *)data.bytes;
    if (inflateInit2(&stream, 47) != Z_OK) {
        return nil;
    }

    NSMutableData *output = [NSMutableData data];
    uint8_t chunk[16384];
    int status;
    do {
        // One extra byte distinguishes an exact limit from output which exceeds it.
        NSUInteger remaining = sizeLimit == 0 ? sizeof(chunk) : (NSUInteger)sizeLimit - output.length + 1;
        const uInt capacity = (uInt)MIN(sizeof(chunk), remaining);
        stream.next_out = chunk;
        stream.avail_out = capacity;
        status = inflate(&stream, Z_NO_FLUSH);
        const NSUInteger produced = capacity - stream.avail_out;
        if ((sizeLimit != 0 && produced > (NSUInteger)sizeLimit - output.length) ||
            (status != Z_OK && status != Z_STREAM_END) ||
            (status == Z_OK && stream.avail_in == 0 && stream.avail_out != 0)) {
            status = Z_DATA_ERROR;
            break;
        }
        [output appendBytes:chunk length:produced];
    } while (status == Z_OK);

    inflateEnd(&stream);
    return status == Z_STREAM_END ? output : nil;
}
'''


def _gzip(source: str) -> str:
    prefix, anchor, _ = source.partition("NSData * _Nullable TGGUnzipData(NSData *data, uint sizeLimit)\n")
    if not anchor:
        raise RuntimeError("Content safety: missing shared gzip inflater")
    return prefix.replace("#import <zlib.h>\n", "#import <zlib.h>\n#import <limits.h>\n") + _GZIP_DECODE


def _webp(source: str) -> str:
    source = _edit(source, '#import "webp/decode.h"\n', '#import "webp/decode.h"\n#include <string.h>\n')
    start = "+ (UIImage * _Nullable)convertFromWebP:(NSData * _Nonnull)imgData {"
    end = "+ (NSData * _Nullable)convertToWebP:"
    prefix, anchor, rest = source.partition(start)
    if not anchor:
        raise RuntimeError("Content safety: missing native WebP decode")
    _, anchor, suffix = rest.partition(end)
    if not anchor:
        raise RuntimeError("Content safety: missing native WebP encode")
    return prefix + '''// AORUS_CONTENT_SAFETY: check the bitmap budget before allocating or decoding.
+ (UIImage * _Nullable)convertFromWebP:(NSData * _Nonnull)imgData {
    int width = 0, height = 0;
    if (imgData.length == 0 || imgData.length > 64 * 1024 * 1024 ||
        !WebPGetInfo(imgData.bytes, imgData.length, &width, &height) ||
        width <= 0 || height <= 0 || width > 8192 || height > 8192 ||
        (size_t)width * (size_t)height > 16 * 1024 * 1024) {
        return nil;
    }

    const size_t bytesPerRow = ((size_t)width * 4 + 31) & ~(size_t)31;
    CGColorSpaceRef colorSpace = CGColorSpaceCreateDeviceRGB();
    if (colorSpace == NULL) {
        return nil;
    }
    const CGBitmapInfo bitmapInfo = (CGBitmapInfo)kCGImageAlphaPremultipliedFirst | kCGBitmapByteOrder32Host;
    CGContextRef context = CGBitmapContextCreate(NULL, width, height, 8, bytesPerRow, colorSpace, bitmapInfo);
    CGColorSpaceRelease(colorSpace);
    if (context == NULL) {
        return nil;
    }

    uint8_t *pixels = CGBitmapContextGetData(context);
    if (pixels == NULL || WebPDecodeBGRAInto(imgData.bytes, imgData.length, pixels, bytesPerRow * (size_t)height, (int)bytesPerRow) == NULL) {
        CGContextRelease(context);
        return nil;
    }

    for (int y = 0; y < height; y++) {
        uint32_t *row = (uint32_t *)(pixels + (size_t)y * bytesPerRow);
        for (int x = 0; x < width; x++) {
            uint32_t color = row[x];
            uint32_t a = color >> 24;
            uint32_t r = ((color >> 16) & 0xff) * a;
            uint32_t g = ((color >> 8) & 0xff) * a;
            uint32_t b = (color & 0xff) * a;
            r = (r + 1 + (r >> 8)) >> 8;
            g = (g + 1 + (g >> 8)) >> 8;
            b = (b + 1 + (b >> 8)) >> 8;
            row[x] = (a << 24) | (r << 16) | (g << 8) | b;
        }
        memset(row + width, 0, bytesPerRow - (size_t)width * 4);
    }

    CGImageRef bitmap = CGBitmapContextCreateImage(context);
    CGContextRelease(context);
    if (bitmap == NULL) {
        return nil;
    }
    UIImage *result = [[UIImage alloc] initWithCGImage:bitmap scale:1.0 orientation:UIImageOrientationUp];
    CGImageRelease(bitmap);
    return result;
}

''' + anchor + suffix


def _ajpeg(source: str) -> str:
    prefix, anchor, rest = source.partition("public func imageFromAJpeg(data: Data) -> (UIImage, UIImage)? {")
    if not anchor:
        raise RuntimeError("Content safety: missing alpha-JPEG reader")
    _, anchor, suffix = rest.partition("public func chatMessageStickerResource(")
    if not anchor:
        raise RuntimeError("Content safety: missing sticker resource entry")
    masks = re.compile(r"(?m)^([ \t]*)let mask = CGImage\(maskWidth: cgImageAlpha\.width, [^\n]+\)\n"
                       r"[ \t]*\n[ \t]*c\.draw\(cgImage\.masking\(mask!\)!, in: ([^\n]+)\)$")
    suffix, count = masks.subn(lambda m: (
        f"{m[1]}if let maskedImage = aorusMaskedAJpeg(cgImage, alpha: cgImageAlpha) {{\n"
        f"{m[1]}    c.draw(maskedImage, in: {m[2]})\n"
        f"{m[1]}}}"
    ), suffix)
    if count != 5:
        raise RuntimeError(f"Content safety: expected 5 protected sticker mask consumers, got {count}")
    return prefix + '''// AORUS_CONTENT_SAFETY: validate both JPEG slices before reading them while keeping
// UIImage(data:)'s native JPEG/grayscale CGImage representation for CGImage(maskWidth:...).
public func imageFromAJpeg(data: Data) -> (UIImage, UIImage)? {
    guard data.count >= 8, data.count <= 8 * 1024 * 1024 else { return nil }
    guard let ranges = data.withUnsafeBytes({ bytes -> (Range<Int>, Range<Int>)? in
        let colorSize = Int(Int32(littleEndian: bytes.loadUnaligned(as: Int32.self)))
        guard colorSize > 0, colorSize <= bytes.count - 8 else { return nil }
        let alphaHeader = colorSize + 4
        let alphaSize = Int(Int32(littleEndian: bytes.loadUnaligned(fromByteOffset: alphaHeader, as: Int32.self)))
        guard alphaSize > 0, alphaSize <= bytes.count - alphaHeader - 4 else { return nil }
        let alphaStart = alphaHeader + 4
        return (4 ..< alphaHeader, alphaStart ..< (alphaStart + alphaSize))
    }) else { return nil }
    let colorData = Data(data.dropFirst(ranges.0.lowerBound).prefix(ranges.0.count))
    let alphaData = Data(data.dropFirst(ranges.1.lowerBound).prefix(ranges.1.count))
    guard let colorSize = untrustedImagePixelSize(colorData), colorSize.width <= 2048, colorSize.height <= 2048,
          untrustedImagePixelSize(alphaData) == colorSize,
          let color = UIImage(data: colorData),
          let alpha = UIImage(data: alphaData),
          let colorCG = color.cgImage,
          let alphaCG = alpha.cgImage,
          colorCG.width == Int(colorSize.width), colorCG.height == Int(colorSize.height),
          colorCG.width == alphaCG.width, colorCG.height == alphaCG.height else { return nil }
    return (color, alpha)
}

private func aorusMaskedAJpeg(_ color: CGImage, alpha: CGImage) -> CGImage? {
    guard let provider = alpha.dataProvider,
          let mask = CGImage(maskWidth: alpha.width, height: alpha.height, bitsPerComponent: alpha.bitsPerComponent,
                             bitsPerPixel: alpha.bitsPerPixel, bytesPerRow: alpha.bytesPerRow, provider: provider,
                             decode: nil, shouldInterpolate: true) else { return nil }
    return color.masking(mask)
}

''' + anchor + suffix


def _lottie(source: str) -> str:
    source = _edit(source, "#include <vector>\n", "#include <algorithm>\n#include <cmath>\n#include <vector>\n")
    start = "        int32_t frameCount = (int32_t)tlottie_frame_count(_instance);\n"
    prefix, anchor, rest = source.partition(start)
    if not anchor:
        raise RuntimeError("Content safety: missing Lottie frame metadata")
    _, anchor, suffix = rest.partition("    }\n    return self;\n")
    if not anchor:
        raise RuntimeError("Content safety: missing Lottie initializer end")
    source = prefix + '''        // AORUS_CONTENT_SAFETY: tlottie validates the composition; check its host-side allocation and integer budgets.
        const uint32_t frameCount = tlottie_frame_count(_instance);
        const float frameRate = tlottie_frame_rate(_instance);
        const uint32_t width = tlottie_width(_instance);
        const uint32_t height = tlottie_height(_instance);
        if (frameCount == 0 || frameCount > 18000 || !std::isfinite(frameRate) ||
            frameRate <= 0.0f || frameRate > 240.0f || width == 0 || height == 0 ||
            width > 8192 || height > 8192 || (uint64_t)width * height > 16 * 1024 * 1024) {
            return nil;
        }
        _frameCount = (int32_t)frameCount;
        _frameRate = MAX(1, (int32_t)frameRate);
        _duration = (double)frameCount / frameRate;
        _dimensions = CGSizeMake(width, height);
''' + anchor + suffix
    source = _edit(source, "    if (_instance == nullptr || width <= 0 || height <= 0) {\n",
                   "    if (_instance == nullptr || index < 0 || buffer == nullptr || width <= 0 || height <= 0 ||\n"
                   "        width > 8192 || height > 8192 || (uint64_t)width * height > 16 * 1024 * 1024 || bytesPerRow < width * 4) {\n")
    source = _edit(source, """        tlottie_render(_instance, (float)index, (uint32_t)width, (uint32_t)height,
                       (uint32_t *)buffer, pixelCount, 1);
""", """        auto pixels = reinterpret_cast<uint32_t *>(buffer);
        if (tlottie_render(_instance, (float)index, (uint32_t)width, (uint32_t)height, pixels, pixelCount, 1) != 0) {
            std::fill_n(pixels, pixelCount, 0);
        }
""")
    return _edit(source, """    tlottie_render(_instance, (float)index, (uint32_t)width, (uint32_t)height,
                   _scratch.data(), pixelCount, 1);
""", """    if (tlottie_render(_instance, (float)index, (uint32_t)width, (uint32_t)height, _scratch.data(), pixelCount, 1) != 0) {
        std::fill_n(_scratch.data(), pixelCount, 0);
    }
""")


def _sticker_source(source: str) -> str:
    signature = "    public init?(queue: Queue, data: Data, complete: Bool, notifyUpdated: @escaping () -> Void) {\n"
    source = _edit(source, signature, signature + '''        // AORUS_CONTENT_SAFETY: the progressive cache may still have a partial header.
        guard data.count >= 20 else { return nil }
''')
    source = _edit(source, "        self.bytesPerRow = bytesPerRow\n", """        guard let minimumBytes = aorusStickerYUVAByteCount(width: width, height: height),
              (1 ... 240).contains(frameRate), (1 ... 18000).contains(frameCount),
              bytesPerRow >= width * 2, bytesPerRow <= width * 4 + 128,
              bytesPerRow * height >= minimumBytes else { return nil }
        self.bytesPerRow = bytesPerRow
""")
    source = _edit(source, "            if self.offset + 4 + Int(frameLength) > dataLength {\n",
                   "            if frameLength <= 0 || Int(frameLength) > dataLength - self.offset - 4 {\n")
    source = _edit(source, """                            compression_decode_buffer(decodeBytes, decodeBufferLength, bytes.advanced(by: self.offset), Int(frameLength), UnsafeMutableRawPointer(scratchBytes), COMPRESSION_LZFSE)
""", """                            guard let expectedYuvaLength = aorusStickerYUVAByteCount(width: self.width, height: self.height),
                                  expectedYuvaLength <= decodeBufferLength else { return }
                            let written = compression_decode_buffer(decodeBytes, decodeBufferLength, bytes.advanced(by: self.offset), Int(frameLength), UnsafeMutableRawPointer(scratchBytes), COMPRESSION_LZFSE)
                            guard written == expectedYuvaLength || written == decodeBufferLength else { return }
                            if written < decodeBufferLength {
                                decodeBytes.advanced(by: written).initialize(repeating: 0, count: decodeBufferLength - written)
                            }
""")
    source = _edit(source, """        if Int64(offset) + Int64(length) > 200 * 1024 * 1024 {
            return .corruptedFile
        }
""", """        let end = Int64(offset) + Int64(length)
        let maximumLength = self.useHardware ? self.width * self.height * 12 + 4096 : self.decodeBuffer.count
        guard Int(offset) >= self.frameCount * 8, Int(length) <= maximumLength,
              end <= 200 * 1024 * 1024, let fileSize = self.file.getSize(), end <= Int64(fileSize) else {
            return .corruptedFile
        }
""")
    source, count = re.subn(r"(?m)^( +)var offset = Int32\(currentSize\)\n\1var length = Int32\((compressedData(?:\.data)?\.count)\)\n",
                            r"\1guard currentSize >= 0, currentSize <= 200 * 1024 * 1024,\n"
                            r"\1      var offset = Int32(exactly: currentSize), var length = Int32(exactly: \2),\n"
                            r"\1      length > 0, Int64(offset) + Int64(length) <= 200 * 1024 * 1024 else { return }\n", source)
    if count != 2:
        raise RuntimeError(f"Content safety: expected two size-bounded sticker cache writes, got {count}")
    direct_signature = "    public init?(queue: Queue, data: Data, width: Int, height: Int, cachePathPrefix: String?, useMetalCache: Bool = false, fitzModifier: EmojiFitzModifier?) {\n"
    source = _edit(source, direct_signature, direct_signature + '''        guard aorusStickerYUVAByteCount(width: width, height: height) != nil,
              let decompressedData = aorusStickerAnimationData(data) else { return nil }
''')
    return _edit(source, "        let decompressedData = TGGUnzipData(data, 8 * 1024 * 1024) ?? data\n", "") + '''
func aorusStickerAnimationData(_ data: Data) -> Data? {
    let limit = 8 * 1024 * 1024
    guard !data.isEmpty, data.count <= limit else { return nil }
    if data.starts(with: [0x1f, 0x8b]) || data.starts(with: [0x78, 0x9c]) {
        return TGGUnzipData(data, UInt32(limit))
    }
    return data
}

func aorusStickerYUVAByteCount(width: Int, height: Int) -> Int? {
    guard (1 ... 2048).contains(width), (1 ... 2048).contains(height) else { return nil }
    let alphaStride = ((width + 1) & ~1) / 2
    return (width * 2 + alphaStride) * height
}
'''


def _direct_sticker(source: str) -> str:
    return _edit(source, "                guard let data = try? Data(contentsOf: URL(fileURLWithPath: path)) else {\n"
                 "                    return\n"
                 "                }\n"
                 "                \n"
                 "                let decompressedData = TGGUnzipData(data, 8 * 1024 * 1024) ?? data\n",
                 """                // AORUS_CONTENT_SAFETY: validate compressed data before passing it on.
                guard let data = try? Data(contentsOf: URL(fileURLWithPath: path), options: .mappedIfSafe),
                      let decompressedData = aorusStickerAnimationData(data) else {
                    return
                }
""")


def _software_renderer(source: str) -> str:
    start = "        assert(bytesPerRow > 0)\n"
    end = "            var image: UIImage?\n"
    prefix, anchor, rest = source.partition(start)
    if not anchor:
        raise RuntimeError("Content safety: missing software frame renderer")
    _, anchor, suffix = rest.partition(end)
    if not anchor:
        raise RuntimeError("Content safety: missing software frame renderer allocation")
    source = prefix + '''        // AORUS_CONTENT_SAFETY: the decoder reads Y, chroma and packed alpha.
        guard let yuvaBytes = aorusStickerYUVAByteCount(width: width, height: height) else {
            Queue.mainQueue().async { completion() }
            return
        }
        let renderAsTemplateImage = self.renderAsTemplateImage
        queue.async { [weak self] in
            let rgbaStride = DeviceGraphicsContextSettings.shared.bytesPerRow(forWidth: width)
            switch type {
            case .argb:
                guard bytesPerRow == rgbaStride, data.count == rgbaStride * height else {
                    Queue.mainQueue().async { completion() }
                    return
                }
            case .yuva:
                guard data.count >= yuvaBytes else {
                    Queue.mainQueue().async { completion() }
                    return
                }
            case .dct:
                break
            }

''' + anchor + suffix
    return _edit(source, """                            if bytesPerRow <= 0 || height <= 0 || width <= 0 || bytesPerRow * height > bytes.count {
                                assert(false)
                                return
                            }
""", "")


def _frame_compression(source: str) -> str:
    source = _edit(source, "    let bytesPerRow = rgbData.count / height\n"
                   "    \n"
                   "    let yuvaPixelsPerAlphaRow = (Int(width) + 1) & (~1)\n"
                   "    assert(yuvaPixelsPerAlphaRow % 2 == 0)\n"
                   "    \n"
                   "    let yuvaLength = Int(width) * Int(height) * 2 + yuvaPixelsPerAlphaRow * Int(height) / 2\n"
                   "    let yuvaFrameData = malloc(yuvaLength)!\n",
                   """    // AORUS_CONTENT_SAFETY: losing a cache frame under memory pressure is recoverable.
    guard let yuvaLength = aorusStickerYUVAByteCount(width: width, height: height),
          rgbData.count % height == 0, rgbData.count / height >= width * 4,
          let yuvaFrameData = malloc(yuvaLength) else { return nil }
    let bytesPerRow = rgbData.count / height
""")
    source = _edit(source, "    let scratchData = malloc(compression_encode_scratch_buffer_size(COMPRESSION_LZFSE))!\n",
                   "    guard let scratchData = malloc(compression_encode_scratch_buffer_size(COMPRESSION_LZFSE)) else { return nil }\n", count=2)
    return _edit(source, "    guard let resultSize = maybeResultSize else {\n",
                 "    guard let resultSize = maybeResultSize, resultSize > 0 else {\n", count=2)


def _yuv(source: str) -> str:
    source = _edit(source, "                uint8_t a1 = (argbRow[(x + 1) * 4 + 0] >> 4) << 4;\n",
                   "                // AORUS_CONTENT_SAFETY: odd widths have no second source pixel in the last pair.\n"
                   "                uint8_t a1 = x + 1 < width ? argbRow[(x + 1) * 4] : 0;\n")
    source = _edit(source, "            uint8_t a1 = (argbRow[(x + 1) * 4 + 0] >> 4) << 4;\n",
                   "            uint8_t a1 = x + 1 < width ? argbRow[(x + 1) * 4] : 0;\n")
    source = _edit(source, "            argbRow[(x + 1) * 4 + 0] = a2 | (a2 >> 4);\n",
                   "            if (x + 1 < width) {\n"
                   "                argbRow[(x + 1) * 4] = a2 | (a2 >> 4);\n"
                   "            }\n")
    return _edit(source, "    uint8_t *tmpData = malloc(bytesPerRow * height);\n",
                 "    uint8_t *tmpData = malloc((size_t)bytesPerRow * (size_t)height);\n"
                 "    if (tmpData == NULL) {\n        return;\n    }\n")


def _video_sticker(source: str) -> str:
    signature = "    public init?(queue: Queue, path: String, isVP9: Bool = true, width: Int, height: Int, cachePathPrefix: String?, unpremultiplyAlpha: Bool = true) {\n"
    source = _edit(source, signature, signature + '''        // AORUS_CONTENT_SAFETY: a sticker must fit the decoder's file and frame budgets.
        let url = URL(fileURLWithPath: path)
        guard aorusStickerYUVAByteCount(width: width, height: height) != nil,
              let fileSize = (try? url.resourceValues(forKeys: [.fileSizeKey]))?.fileSize,
              fileSize > 0, fileSize <= 16 * 1024 * 1024 else { return nil }
''')
    source = _edit(source, "let data = try? Data(contentsOf: URL(fileURLWithPath: path)), let image = WebP.convert(fromWebP: data)",
                   "let data = try? Data(contentsOf: url, options: .mappedIfSafe), let image = WebP.convert(fromWebP: data)")
    source = _edit(source, "maxReadablePts: nil\n", "maxReadablePts: nil, maximumVideoPixels: 2048 * 2048\n", count=2)
    source = _edit(source, "                self.frameRate = min(30, source.frameRate())\n                self.duration = source.duration().seconds\n",
                   "                self.frameRate = min(30, max(1, source.frameRate()))\n"
                   "                let duration = source.duration().seconds\n"
                   "                self.duration = duration.isFinite ? max(0, duration) : 0\n")
    source = _edit(source, "                self.source = nil\n                self.frameRate = 30\n                self.duration = 0.0\n",
                   "                return nil\n")
    source = _edit(source, """                context.withFlippedContext { c in
                    c.draw(image.cgImage!, in: CGRect(origin: CGPoint(), size: context.size))
                }
""", """                guard let image = image.cgImage else { return nil }
                context.withFlippedContext { c in
                    c.draw(image, in: CGRect(origin: CGPoint(), size: context.size))
                }
""")
    start = "                    var frameData = Data(count: self.bytesPerRow * self.height)\n"
    end = "                    self.cache?.storeUncompressedRgbFrame(index: frameIndex, rgbData: frameData)"
    prefix, anchor, rest = source.partition(start)
    if not anchor:
        raise RuntimeError("Content safety: missing video sticker frame")
    _, anchor, suffix = rest.partition(end)
    if not anchor:
        raise RuntimeError("Content safety: missing video sticker cache write")
    source = prefix + '''                    guard let imageBuffer = CMSampleBufferGetImageBuffer(frame.sampleBuffer),
                          !CVPixelBufferIsPlanar(imageBuffer),
                          CVPixelBufferLockBaseAddress(imageBuffer, .readOnly) == kCVReturnSuccess else { return nil }
                    defer { CVPixelBufferUnlockBaseAddress(imageBuffer, .readOnly) }
                    let width = CVPixelBufferGetWidth(imageBuffer)
                    let height = CVPixelBufferGetHeight(imageBuffer)
                    let rowBytes = CVPixelBufferGetBytesPerRow(imageBuffer)
                    guard aorusStickerYUVAByteCount(width: width, height: height) != nil,
                          rowBytes >= width * 4,
                          let pixels = CVPixelBufferGetBaseAddress(imageBuffer) else { return nil }

                    var frameData = Data(count: self.bytesPerRow * self.height)
                    let rendered = frameData.withUnsafeMutableBytes { buffer -> Bool in
                        guard let bytes = buffer.baseAddress else { return false }
                        var input = vImage_Buffer(data: pixels, height: vImagePixelCount(height), width: vImagePixelCount(width), rowBytes: rowBytes)
                        var output = vImage_Buffer(data: bytes, height: vImagePixelCount(self.height), width: vImagePixelCount(self.width), rowBytes: self.bytesPerRow)
                        return vImageScale_ARGB8888(&input, &output, nil, vImage_Flags(kvImageDoNotTile)) == kvImageNoError
                    }
                    guard rendered else { return nil }

''' + anchor + suffix
    source = _edit(source, "                        frameData = Data(bytes: decodeBytes, count: resultLength)\n",
                   "                        if resultLength == decodeBufferLength {\n"
                   "                            frameData = Data(bytes: decodeBytes, count: resultLength)\n"
                   "                        }\n")
    source = _edit(source, "        if frameCount < 0 {\n", "        if frameCount < 0 || frameCount > maximumFrameCount {\n")
    source = _edit(source, """        if Int64(offset) + Int64(length) > 100 * 1024 * 1024 {
            return .corruptedFile
        }
""", """        let end = Int64(offset) + Int64(length)
        guard Int(offset) >= 8 + maximumFrameCount * 8, Int(length) <= self.decodeBuffer.count,
              end <= 100 * 1024 * 1024, let fileSize = self.file.getSize(), end <= Int64(fileSize) else {
            return .corruptedFile
        }
""")
    source = _edit(source, """                var offset = Int32(currentSize)
                var length = Int32(compressedData.count)
""", """                guard currentSize >= 0, currentSize <= 100 * 1024 * 1024,
                      var offset = Int32(exactly: currentSize), var length = Int32(exactly: compressedData.count),
                      length > 0, Int64(offset) + Int64(length) <= 100 * 1024 * 1024 else { return }
""")
    return _edit(source, "        if frameRate < 0 {\n", "        if frameRate < 0 || frameRate > 240 {\n")


def _video_cache(source: str) -> str:
    source = _edit(source, "    let work: () -> Void = {\n",
                   "    let work: () -> Void = {\n"
                   "        // AORUS_CONTENT_SAFETY: rejected sources must release the cache request.\n"
                   "        defer { writer.finish() }\n"
                   "        guard (1 ... 2048).contains(width), (1 ... 2048).contains(height) else { return }\n")
    return _edit(source, "        \n        writer.finish()\n", "")


def _cache_static_sticker(source: str) -> str:
    prefix, anchor, rest = source.partition("private func fetchCachedStickerAJpegRepresentation(")
    if not anchor:
        raise RuntimeError("Content safety: missing sticker thumbnail generator")
    generator, next_anchor, suffix = rest.partition("private func fetchCachedScaledImageRepresentation(")
    if not next_anchor:
        raise RuntimeError("Content safety: missing scaled image generator")
    generator = _edit(generator, """    return Signal({ subscriber in
""", """    return Signal({ subscriber in
        defer { subscriber.putCompletion() }
""")
    generator = _edit(generator, """            } else if let pngImage = UIImage(data: data) {
                image = pngImage
            }
            if let image = image {
                let path = NSTemporaryDirectory()""",
                 """            // AORUS_CONTENT_SAFETY: apply the same pixel budget to the native-format fallback.
            } else if let size = untrustedImagePixelSize(data), size.width <= 2048, size.height <= 2048,
                      let bitmap = decodeUntrustedImage(data, fillingPixelSize: nil) {
                image = UIImage(cgImage: bitmap)
            }
            if let image = image, image.size.width * image.scale <= 2048, image.size.height * image.scale <= 2048 {
                let path = NSTemporaryDirectory()""")
    generator = _edit(generator, "                        let _ = try? finalData.write(to: url, options: [.atomic])\n",
                      "                        guard (try? finalData.write(to: url, options: [.atomic])) != nil else { return EmptyDisposable }\n")
    generator = _edit(generator, "                        subscriber.putCompletion()\n", "")
    return prefix + anchor + generator + next_anchor + suffix


def _dct_cache(source: str) -> str:
    source = _edit(source, "    let height = readUInt32(data: compressedData, offset: offset)\n    offset += 4\n",
                   """    let height = readUInt32(data: compressedData, offset: offset)
    offset += 4
    // AORUS_CONTENT_SAFETY: validate geometry before allocating coefficient planes.
    guard (16 ... 2048).contains(width), (16 ... 2048).contains(height),
          width % 16 == 0, height % 16 == 0 else {
        throw LoadItemError.dataError
    }
""")
    for table in ("Luma", "Chroma", "Delta"):
        source = _edit(source, f"    if offset + Int(dct{table}TableLength) > dataLength {{\n",
                       f"    if dct{table}TableLength == 0 || dct{table}TableLength > 4096 || Int(dct{table}TableLength) > dataLength - offset {{\n")
    source = _edit(source, "    let compressedFrameDataRange = offset ..< (offset + contentLength)\n",
                   "    guard contentLength > 0, contentLength <= dataLength - offset else { throw LoadItemError.dataError }\n"
                   "    let compressedFrameDataRange = offset ..< (offset + contentLength)\n")
    source = _edit(source, "    var frameMapping: [AnimationCacheItemAccessor.FrameInfo] = []\n",
                   "    guard (1 ... 18000).contains(frameCount), frameCount <= (dataLength - offset) / 4 else {\n"
                   "        throw LoadItemError.dataError\n"
                   "    }\n"
                   "    var frameMapping: [AnimationCacheItemAccessor.FrameInfo] = []\n")
    return _edit(source, "        let frameDuration = readFloat32(data: compressedData, offset: offset)\n",
                 "        let frameDuration = readFloat32(data: compressedData, offset: offset)\n"
                 "        guard frameDuration.isFinite, frameDuration > 0 else { throw LoadItemError.dataError }\n")


def _metal_dct_cache(source: str) -> str:
    start = "    private func updateIdctTextures(compressedImage: AnimationCompressor.CompressedImageData) {\n"
    end = "    public func renderIdct(layer: MetalImageLayer, compressedImage: AnimationCompressor.CompressedImageData, completion: @escaping () -> Void) {\n"
    prefix, anchor, rest = source.partition(start)
    if not anchor:
        raise RuntimeError("Content safety: missing Metal sticker cache reader")
    body, anchor, suffix = rest.partition(end)
    if not anchor:
        raise RuntimeError("Content safety: missing Metal sticker renderer")
    payload_start = body.index("        let readBuffer = ReadBuffer(data: compressedImage.data)\n")
    textures_start = body.index("        let compressedTextures: TextureSet\n", payload_start)
    body = body[:payload_start] + '''        // AORUS_CONTENT_SAFETY: validate all plane headers before allocating textures.
        let data = compressedImage.data
        let reader = ReadBuffer(data: data)
        guard data.count >= 16, reader.readInt32() == 0x543ee445, reader.readInt32() == 4 else {
            return false
        }
        let width = Int(reader.readInt32())
        let height = Int(reader.readInt32())
        guard (16 ... 2048).contains(width), (16 ... 2048).contains(height),
              width % 16 == 0, height % 16 == 0 else { return false }

        var planes: [(width: Int, height: Int, stride: Int, data: Data)] = []
        for index in 0 ..< 4 {
            guard reader.offset <= data.count - 16 else { return false }
            let planeWidth = Int(reader.readInt32())
            let planeHeight = Int(reader.readInt32())
            let stride = Int(reader.readInt32())
            let length = Int(reader.readInt32())
            let divisor = index == 1 || index == 2 ? 2 : 1
            guard planeWidth == width / divisor, planeHeight == height / divisor,
                  stride == planeWidth * 4, length > 0, length <= data.count - reader.offset,
                  length <= stride * planeHeight + 1024 else { return false }
            let bytes = Data(data.dropFirst(reader.offset).prefix(length))
            planes.append((planeWidth, planeHeight, stride, bytes))
            reader.skip(length)
        }

''' + body[textures_start:]
    body = _edit(body, "            ) else {\n                return\n            }\n",
                 "            ) else {\n                return false\n            }\n")
    body = _edit(body, "            let planeWidth = Int(readBuffer.readInt32())\n"
                 "            let planeHeight = Int(readBuffer.readInt32())\n"
                 "            let bytesPerRow = Int(readBuffer.readInt32())\n"
                 "            \n"
                 "            let planeSize = Int(readBuffer.readInt32())\n"
                 "            let planeData = readBuffer.readDataNoCopy(length: planeSize)\n",
                 "            let (planeWidth, planeHeight, bytesPerRow, planeData) = planes[i]\n")
    if not body.endswith("        }\n    }\n    \n"):
        raise RuntimeError("Content safety: missing Metal cache reader return")
    body = body[:-len("    }\n    \n")] + "        return true\n    }\n    \n"
    suffix = _edit(suffix, "            self.updateIdctTextures(compressedImage: compressedImage)\n",
                   "            guard self.updateIdctTextures(compressedImage: compressedImage) else {\n"
                   "                DispatchQueue.main.async { completion() }\n"
                   "                return\n"
                   "            }\n")
    return prefix + start.replace(") {", ") -> Bool {") + body + anchor + suffix


def _dct_huffman(source: str) -> str:
    source = _edit(source, "    // Debugging\n    static unsigned int byteno = 0;\n    \n",
                   "    // AORUS_CONTENT_SAFETY: parsing uses only local state.\n")
    source = re.sub(r"(?m)^ +byteno\+\+;\n", "", source)
    exhausted = r"(?m)^( +)endOfFile = true;\n(?:\1//[^\n]*\n)?\1break;\n"
    source, count = re.subn(exhausted, r"\1return true;\n", source)
    if count != 2:
        raise RuntimeError(f"Content safety: expected two incomplete Huffman coefficient checks, found {count}")
    source = _edit(source, "    std::vector<uint8_t> bytes((uint8_t *)blockData.bytes, ((uint8_t *)blockData.bytes) + blockData.length);\n",
                   "    if (width <= 0 || height <= 0 || width % 8 != 0 || height % 8 != 0 || elementsPerRow < width || blockData.length == 0) {\n"
                   "        return;\n"
                   "    }\n"
                   "    std::vector<uint8_t> bytes((uint8_t *)blockData.bytes, ((uint8_t *)blockData.bytes) + blockData.length);\n")
    return _edit(source, """    for (auto blockY = 0; blockY < height; blockY += 8) {
        for (auto blockX = 0; blockX < width; blockX += 8) {
            DctHuffman::readHuffmanBlock(bytes, readPosition, Yzig, data, currentDataLength, 0, huffmanLuminanceDC, huffmanLuminanceAC, previousDC);
""", """    bool exhausted = false;
    for (auto blockY = 0; blockY < height; blockY += 8) {
        for (auto blockX = 0; blockX < width; blockX += 8) {
            if (exhausted || DctHuffman::readHuffmanBlock(bytes, readPosition, Yzig, data, currentDataLength, 0, huffmanLuminanceDC, huffmanLuminanceAC, previousDC)) {
                exhausted = true;
                memset(Yzig, 0, sizeof(Yzig));
            }
""")


def _ffmpeg_reader(source: str) -> str:
    source = _edit(source, """seek: Seek?, maxReadablePts: (streamIndex: Int, pts: Int64, isEnded: Bool)?) {
        self.init(source: source, passthroughDecoder: passthroughDecoder, useHardwareAcceleration: useHardwareAcceleration, skipLoopFilter: skipLoopFilter, selectedStream: selectedStream, seek: seek, maxReadablePts: maxReadablePts, ignoreEditList: false)
""", """seek: Seek?, maxReadablePts: (streamIndex: Int, pts: Int64, isEnded: Bool)?, maximumVideoPixels: Int32? = nil) {
        self.init(source: source, passthroughDecoder: passthroughDecoder, useHardwareAcceleration: useHardwareAcceleration, skipLoopFilter: skipLoopFilter, selectedStream: selectedStream, seek: seek, maxReadablePts: maxReadablePts, ignoreEditList: false, maximumVideoPixels: maximumVideoPixels)
""")
    source = _edit(source, "probeOnlySelectedMediaType: Bool = false) {\n",
                   "probeOnlySelectedMediaType: Bool = false, maximumVideoPixels: Int32? = nil) {\n")
    source = _edit(source, "        if probeOnlySelectedMediaType, case let .mediaType(mediaType) = selectedStream {\n",
                   "        if probeOnlySelectedMediaType || maximumVideoPixels != nil, case let .mediaType(mediaType) = selectedStream {\n")
    source = _edit(source, "        if !avFormatContext.findStreamInfo() {\n",
                   "        // AORUS_CONTENT_SAFETY: probing can itself open a decoder. Apply the limit there too.\n"
                   "        let hasStreamInfo = maximumVideoPixels.map { avFormatContext.findStreamInfo(maximumVideoPixels: $0) } ?? avFormatContext.findStreamInfo()\n"
                   "        if !hasStreamInfo {\n")
    source = _edit(source, "                            let codecContext = FFMpegAVCodecContext(codec: codec)\n",
                   "                            let codecContext = FFMpegAVCodecContext(codec: codec)\n"
                   "                            if let maximumVideoPixels {\n"
                   "                                codecContext.setMaximumVideoPixels(maximumVideoPixels)\n"
                   "                            }\n")
    return _edit(source, "            return Int(stream.info.fps.seconds)\n",
                 "            return Int(exactly: stream.info.fps.seconds.rounded(.towardZero)) ?? 0\n")


def _ffmpeg_format_header(source: str) -> str:
    return _edit(source, "- (bool)findStreamInfo;\n",
                 "- (bool)findStreamInfo;\n"
                 "// AORUS_CONTENT_SAFETY: probe with a caller-provided decoder budget.\n"
                 "- (bool)findStreamInfoWithMaximumVideoPixels:(int32_t)maximumVideoPixels NS_SWIFT_NAME(findStreamInfo(maximumVideoPixels:));\n")


def _ffmpeg_format(source: str) -> str:
    signature = "- (void)discardStreamsNotOfType:(FFMpegAVFormatStreamType)type {\n"
    return _edit(source, signature, '''// AORUS_CONTENT_SAFETY: apply the same allocation limit during probing as playback.
- (bool)findStreamInfoWithMaximumVideoPixels:(int32_t)maximumVideoPixels {
    if (_impl->nb_streams > 16 || maximumVideoPixels <= 0) {
        return false;
    }
    _impl->max_streams = MIN(_impl->max_streams, 16);
    return avformat_find_stream_info_with_max_video_pixels(_impl, maximumVideoPixels) >= 0;
}

''' + signature)


def _ffmpeg_probe_header(source: str) -> str:
    declaration = "int avformat_find_stream_info(AVFormatContext *ic, AVDictionary **options);\n"
    return _edit(source, declaration, declaration + "\n"
                 "/* AORUS_CONTENT_SAFETY: limits codecs created while discovering streams. */\n"
                 "int avformat_find_stream_info_with_max_video_pixels(AVFormatContext *ic, int64_t maximum_video_pixels);\n")


def _ffmpeg_probe(source: str) -> str:
    signature = "int avformat_find_stream_info(AVFormatContext *ic, AVDictionary **options)\n"
    prefix, after = source.split(signature, 1)
    # The upstream function opens codecs at startup, on packets, and on EOF.
    # Streams created during probing cannot receive the caller's options array.
    after = _edit(after, "\n        ret = avcodec_parameters_to_context(avctx, st->codecpar);\n", '''
        if (maximum_video_pixels > 0)
            avctx->max_pixels = FFMIN(avctx->max_pixels, maximum_video_pixels);

        ret = avcodec_parameters_to_context(avctx, st->codecpar);
''')
    after = _edit(after, "        avctx = sti->avctx;\n        if (!sti->avctx_inited) {\n", '''        avctx = sti->avctx;
        if (maximum_video_pixels > 0)
            avctx->max_pixels = FFMIN(avctx->max_pixels, maximum_video_pixels);
        if (!sti->avctx_inited) {
''')
    after = _edit(after, "            AVCodecContext *const avctx = ffstream(st)->avctx;\n            if (!has_codec_parameters(st, NULL)) {\n", '''            AVCodecContext *const avctx = ffstream(st)->avctx;
            if (maximum_video_pixels > 0)
                avctx->max_pixels = FFMIN(avctx->max_pixels, maximum_video_pixels);
            if (!has_codec_parameters(st, NULL)) {
''')
    anchor = "find_stream_info_err:\n"
    end = after.index("\n}\n", after.index(anchor)) + len("\n}\n")
    return prefix + '''/* AORUS_CONTENT_SAFETY: set a per-call budget even for streams found after the header. */
static int find_stream_info(AVFormatContext *ic, AVDictionary **options, int64_t maximum_video_pixels)
''' + after[:end] + '''
int avformat_find_stream_info(AVFormatContext *ic, AVDictionary **options)
{
    return find_stream_info(ic, options, 0);
}

int avformat_find_stream_info_with_max_video_pixels(AVFormatContext *ic, int64_t maximum_video_pixels)
{
    if (maximum_video_pixels <= 0)
        return AVERROR(EINVAL);
    return find_stream_info(ic, NULL, maximum_video_pixels);
}
''' + after[end:]


def _ffmpeg_codec_header(source: str) -> str:
    return _edit(source, "- (void)setSkipLoopFilterToAll;\n",
                 "- (void)setSkipLoopFilterToAll;\n"
                 "// AORUS_CONTENT_SAFETY: prevent oversized decoded video frames.\n"
                 "- (void)setMaximumVideoPixels:(int32_t)maximumVideoPixels NS_SWIFT_NAME(setMaximumVideoPixels(_:));\n")


def _ffmpeg_codec(source: str) -> str:
    signature = "- (void)setSkipLoopFilterToAll {\n"
    return _edit(source, signature, '''// AORUS_CONTENT_SAFETY: the codec enforces this on frames even when their dimensions change.
- (void)setMaximumVideoPixels:(int32_t)maximumVideoPixels {
    if (_impl != NULL && maximumVideoPixels > 0) {
        _impl->max_pixels = MIN(_impl->max_pixels, maximumVideoPixels);
    }
}

''' + signature)


def patch_content_safety(root: Path) -> None:
    ffmpeg = "submodules/FFMpegBinding/"
    (format_library,) = sorted(root.glob("submodules/ffmpeg/Sources/FFMpeg/ffmpeg-*/libavformat"))
    format_library = format_library.relative_to(root).as_posix() + "/"
    for path, patch in (
        (_PROFILE + "PeerInfoHeaderNode.swift", _profile_header),
        (_PROFILE + "PeerInfoProfileItems.swift", _profile_items),
        (_PROFILE + "PeerInfoScreenOpenBio.swift", _profile_bio),
        ("submodules/TelegramCore/Sources/SyncCore/SyncCore_TextEntitiesMessageAttribute.swift", _entity_decoder),
        ("submodules/Display/Source/TextNode.swift", _text_layout),
        ("submodules/Display/Source/UntrustedImageDecoding.swift", _untrusted_image),
        ("submodules/GZip/Sources/GZip.m", _gzip),
        ("submodules/WebPBinding/Sources/UIImage+WebP.m", _webp),
        ("submodules/tlottie/TLottieAnimation.mm", _lottie),
        ("submodules/StickerResources/Sources/StickerResources.swift", _ajpeg),
        (_STICKER + "AnimatedStickerFrameSource.swift", _sticker_source),
        (_STICKER + "DirectAnimatedStickerNode.swift", _direct_sticker),
        (_STICKER + "SoftwareAnimationRenderer.swift", _software_renderer),
        (_STICKER + "FrameCompression.swift", _frame_compression),
        (_STICKER + "VideoStickerFrameSource.swift", _video_sticker),
        ("submodules/TelegramUI/Components/VideoAnimationCache/Sources/VideoAnimationCache.swift", _video_cache),
        ("submodules/TelegramUI/Components/DCTAnimationCacheImpl/Sources/DCTAnimationCacheImpl.swift", _dct_cache),
        ("submodules/AnimationCompression/Sources/CompressedImageRenderer.swift", _metal_dct_cache),
        ("submodules/AnimationCompression/DctHuffman/Sources/DctHuffman.mm", _dct_huffman),
        ("submodules/TelegramUI/Sources/FetchCachedRepresentations.swift", _cache_static_sticker),
        ("submodules/YuvConversion/Sources/YUV.m", _yuv),
        ("submodules/MediaPlayer/Sources/FFMpegFileReader.swift", _ffmpeg_reader),
        (ffmpeg + "Public/FFMpegBinding/FFMpegAVFormatContext.h", _ffmpeg_format_header),
        (ffmpeg + "Sources/FFMpegAVFormatContext.m", _ffmpeg_format),
        (format_library + "avformat.h", _ffmpeg_probe_header),
        (format_library + "demux.c", _ffmpeg_probe),
        (ffmpeg + "Public/FFMpegBinding/FFMpegAVCodecContext.h", _ffmpeg_codec_header),
        (ffmpeg + "Sources/FFMpegAVCodecContext.m", _ffmpeg_codec),
    ):
        _install(root, path, patch)
