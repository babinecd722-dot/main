import Foundation

public enum AorusIncomingTextPresentation {
    public static func cleaned(_ text: String) -> String {
        // Avoid applying case changes to codes, links, short strings, or alphabets with
        // variable-length case mappings. This is only a display transformation.
        guard text.utf16.count <= 4096, text.unicodeScalars.allSatisfy({ scalar in
            switch scalar.value {
            case 0x20, 0x21, 0x2C, 0x2E, 0x3F, 0x41...0x5A, 0x61...0x7A, 0x401, 0x410...0x44F, 0x451:
                return true
            default:
                return false
            }
        }) else { return text }
        let words = text.split(whereSeparator: { !$0.isLetter })
        guard words.count >= 3,
              words.allSatisfy({ $0.allSatisfy(\.isUppercase) }),
              words.filter({ $0.count >= 5 && $0.allSatisfy(\.isUppercase) }).count >= 2 else { return text }

        // Keep short initials and acronyms intact. Preserve every UTF-16 position so quote
        // selection continues to address the original message.
        var result = ""
        var cursor = text.startIndex
        for word in words where word.count >= 5 {
            let lower = word.lowercased()
            result += text[cursor..<word.startIndex]
            result += word.startIndex == words[0].startIndex ? lower.prefix(1).uppercased() + lower.dropFirst() : lower
            cursor = word.endIndex
        }
        result += text[cursor...]
        return result
    }
}
