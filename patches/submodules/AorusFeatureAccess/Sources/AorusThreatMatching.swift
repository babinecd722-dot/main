import Foundation

public struct AorusThreatMatching {
    private static let latinSubstitutions: [Character: Character] = [
        "0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "6": "b", "7": "t", "8": "b", "9": "g",
        "@": "a", "$": "s", "а": "a", "в": "b", "е": "e", "к": "k", "м": "m", "н": "h",
        "о": "o", "р": "p", "с": "c", "т": "t", "у": "y", "х": "x", "і": "i", "ѕ": "s",
        "ԁ": "d", "ј": "j", "ԛ": "q"
    ]

    private let phrases: Patterns
    private let latinTokens: Patterns

    public init(phrases: [String], latinTokens: [String]) {
        self.phrases = Patterns(phrases) { pattern in
            Self.words(in: pattern.folding(options: [.caseInsensitive, .diacriticInsensitive, .widthInsensitive], locale: nil)).joined()
        }
        self.latinTokens = Patterns(latinTokens) { $0 }
    }

    public func phrase(in normalizedText: String) -> String? {
        return phrases.match(in: Self.words(in: normalizedText))
    }

    public func foldedLatinToken(in normalizedText: String) -> String? {
        let folded = String(normalizedText.map { Self.latinSubstitutions[$0] ?? $0 })
        return latinTokens.match(in: Self.words(in: folded))
    }

    private static func words(in text: String) -> [Substring] {
        return text.split(whereSeparator: { !$0.isLetter && !$0.isNumber })
    }

    private struct Patterns {
        private let matches: [String: String]
        private let longestMatch: Int

        init(_ patterns: [String], key: (String) -> String) {
            var matches: [String: String] = [:]
            var longestMatch = 0
            for pattern in patterns {
                let folded = key(pattern)
                if !folded.isEmpty, matches[folded] == nil {
                    matches[folded] = pattern
                    longestMatch = max(longestMatch, folded.utf8.count)
                }
            }
            self.matches = matches
            self.longestMatch = longestMatch
        }

        func match(in words: [Substring]) -> String? {
            for start in words.indices {
                var candidate = ""
                var length = 0
                for word in words[start..<min(start + 8, words.count)] {
                    length += word.utf8.count
                    guard length <= longestMatch else { break }
                    candidate += word
                    if let match = matches[candidate] { return match }
                }
            }
            return nil
        }
    }
}
