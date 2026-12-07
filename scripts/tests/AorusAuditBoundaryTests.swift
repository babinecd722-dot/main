import Foundation

@main
private enum AorusAuditBoundaryTests {
    static func main() {
        let matcher = AorusThreatMatching(
            phrases: ["dox", "swatting", "i know where you live", "убью тебя"],
            latinTokens: ["dox", "swat", "swatting", "iknowwhereyoulive"]
        )
        for word in ["paradox", "orthodox", "swatch", "botswana", "swatch maker"] {
            precondition(matcher.phrase(in: word) == nil)
            precondition(matcher.foldedLatinToken(in: word) == nil)
        }
        precondition(matcher.phrase(in: "they said, i know where you live.") == "i know where you live")
        precondition(matcher.foldedLatinToken(in: "d.о.x!") == "dox")
        precondition(matcher.foldedLatinToken(in: "d0x") == "dox")
        precondition(matcher.foldedLatinToken(in: "s w a t") == "swat")
        precondition(matcher.phrase(in: "убью тебя!") == "убью тебя")

        for text in ["USDT NASA API", "PASSWORD ABC123 HERE", "HTTP://EXAMPLE.COM", "NASA ТЕСТ", "Ça RESTE ÉCRIT"] {
            precondition(AorusIncomingTextPresentation.cleaned(text) == text)
        }
        let original = "PLEASE REMEMBER NASA"
        let cleaned = AorusIncomingTextPresentation.cleaned(original)
        precondition(cleaned == "Please remember NASA" && cleaned.utf16.count == original.utf16.count)
        precondition(AorusIncomingTextPresentation.cleaned("ПРИВЕТ БОЛЬШОЙ МИР!") == "Привет большой МИР!")

        let credentials = AorusLocalSOCKS.credentials
        precondition(Data(base64Encoded: credentials.password)?.count == 32)
        precondition(AorusLocalSOCKS.authenticationRequest == Data(
            [1, UInt8(credentials.username.utf8.count)] + credentials.username.utf8
                + [UInt8(credentials.password.utf8.count)] + credentials.password.utf8
        ))
        precondition(AorusLocalSOCKS.port == nil)
        AorusLocalSOCKS.publish(port: 10_801)
        precondition(AorusLocalSOCKS.port == 10_801)
        AorusLocalSOCKS.publish(port: nil)
        precondition(AorusLocalSOCKS.port == nil)
        print("Threat matching, display-only text adjustment and process-local SOCKS credentials verified")
    }
}
