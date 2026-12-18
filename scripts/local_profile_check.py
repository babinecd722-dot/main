#!/usr/bin/env python3
"""Exercise the real local phone, rating and gift-conversion code."""
import argparse
import ast
import os
from pathlib import Path
import subprocess
import tempfile


def declaration(source, marker):
    start = source.index(marker)
    brace = source.index("{", start)
    depth, end = 1, brace + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


STUBS = r'''
import Foundation
import Dispatch
let testDefaults = UserDefaults(suiteName: "AorusLocalProfileTests")!
public struct PeerId: Equatable { let value: Int64; init(_ value: Int64) { self.value = value }; func toInt64() -> Int64 { value } }
public struct Account { let peerId: PeerId }
public struct TelegramStarRating {
    let level: Int32; let currentLevelStars: Int64; let stars: Int64; let nextLevelStars: Int64?
}
enum AorusFakeStarsStore {
    static var isEnabled = true
    private static let balanceLock = NSRecursiveLock()
    private static let amountKey = "balance"
    private static let keychainAmountAccount = "amount"
    private static var mirror: Data?
    static let changedNotification = Notification.Name("AorusLocalProfileTestsStarsChanged")
    private static func aorusKeychainGet(account: String) -> Data? { mirror }
    private static func aorusKeychainSet(_ data: Data, account: String) { mirror = data }
    static var localRatingData: Data?
    static func saveLocalRatingData(_ data: Data) { localRatingData = data }
    static func recordGiftConversion(accountPeerId: PeerId, peerId: PeerId, amount: Int64, gift: StarGift) {}
    BALANCE_FUNCTIONS
}
enum StarGift { struct Gift { let price: Int64; let convertStars: Int64 }; case generic(Gift), unique }
public struct StarGiftReference { let id: Int64 }
struct AorusStoredGift {
    let instanceId: Int64
    var convertedLocally = false
    var ownerPeerId: Int64 = 0
    var referencePeerId: Int64 = 1
    var gift: StarGift?
    var showInProfile = true
    var pinnedToTop = true
    var pinnedOrder: Int32 = 2
    var collectionIds: [Int32] = [1]
    var collectionOrders: [String: Int32] = ["1":1]
}
enum AorusFakeGiftsStore {
    static var values: [Int64: AorusStoredGift] = [:]
    static func stored(reference: StarGiftReference) -> AorusStoredGift? { values[reference.id] }
    static func update(_ stored: AorusStoredGift) { values[stored.instanceId] = stored }
}
// Telegram's libphonenumber as Phone Spoofing reads it, for two countries: Russian mobile numbers
// are 9 and nine digits, American ones 2-9, two digits, 2-9 and six digits. The real library is
// exercised for every region by client_work_check.py.
enum AorusPhoneNumbering {
    static func region(ofPhone phone: String) -> String? {
        let digits = phone.filter { $0.isASCII && $0.isNumber }
        return digits.hasPrefix("7") ? "RU" : digits.hasPrefix("1") ? "US" : nil
    }
    static func isValid(_ value: String) -> Bool {
        let digits = Array(value.dropFirst())
        guard value.hasPrefix("+"), digits.count == 11, digits.allSatisfy({ $0.isASCII && $0.isNumber }) else { return false }
        return digits[0] == "7" ? digits[1] == "9" : digits[0] == "1" && digits[1] >= "2" && digits[4] >= "2"
    }
    static func mobileNumber(region: String, excluding current: String?) -> String? {
        guard region == "RU" || region == "US" else { return nil }
        while true {
            let value = (region == "RU" ? "+79" : "+1") + (0 ..< (region == "RU" ? 9 : 10)).map { _ in String(Int.random(in: 0 ... 9)) }.joined()
            if value != current && isValid(value) { return value }
        }
    }
}
var checks = 0
func expect(_ value: Bool, _ message: String) { checks += 1; if !value { fatalError(message) } }
let aorusIconPixelStandard: CGFloat = 1.5
enum AorusIconLook {
    struct Look { let look: String; let amount: CGFloat? }
    static var value: Look?
    static func current() -> Look? { value }
    static func set(look: String?, amount: CGFloat? = nil) { value = look.map { Look(look: $0, amount: amount) } }
}
'''

TESTS = r'''
aorusPixelModeChanged(from: "regular", to: "pixel")
expect(AorusIconLook.current()?.look == "pixel" && AorusIconLook.current()?.amount == 1.5, "Pixel preset chooses the standard icon style")
aorusSetPixelIcons(false)
expect(AorusIconLook.current() == nil, "icons switch can leave only the Pixel material")
aorusSetPixelIcons(true)
expect(AorusIconLook.current()?.look == "pixel" && AorusIconLook.current()?.amount == 1.5, "icons switch chooses the same style as the preset")
aorusPixelModeChanged(from: "pixel", to: "regular")
expect(AorusIconLook.current() == nil, "leaving Pixel restores underlying icon style")
AorusIconLook.set(look: "bold", amount: 1)
aorusPixelModeChanged(from: "pixel", to: "clear")
expect(AorusIconLook.current()?.look == "bold", "material change respects a separately chosen icon style")
testDefaults.removePersistentDomain(forName: "AorusLocalProfileTests")
defer { testDefaults.removePersistentDomain(forName: "AorusLocalProfileTests") }
let regular = AorusPhoneSpoofStore.setNumber("+14155552671")
expect(regular == "+14155552671", "regular number retains its native format")
AorusPhoneSpoofStore.setEnabled(true)
AorusPhoneSpoofStore.setAnonymous(true)
let anonymous = AorusPhoneSpoofStore.number
expect(anonymous.hasPrefix("+888") && anonymous.count == 12, "anonymous number has eight digits after 888")
expect(AorusPhoneSpoofStore.anonymousDate > 0, "anonymous sheet has a stable local creation date")
let firstPurchase = AorusPhoneSpoofStore.anonymousPurchaseAmounts
expect(firstPurchase.ton > 0 && firstPurchase.usd > 0, "anonymous purchase has nonzero native amounts")
for _ in 0..<1000 { expect(AorusPhoneSpoofStore.ensureNumber() == anonymous, "profile and contact use the same stable number") }
expect(AorusPhoneSpoofStore.anonymousPurchaseAmounts == firstPurchase, "opening the sheet preserves its purchase")
expect(AorusPhoneSpoofStore.setNumber("+888 1234 5678") == "+88812345678", "formatted anonymous number normalizes")
let editedPurchase = AorusPhoneSpoofStore.anonymousPurchaseAmounts
expect(editedPurchase != firstPurchase, "a different manually entered number has a new purchase")
_ = AorusPhoneSpoofStore.setNumber("+888 1234 5678")
expect(AorusPhoneSpoofStore.anonymousPurchaseAmounts == editedPurchase, "same formatted number retains its purchase")
for invalid in ["", "+888", "+888123456789", "+14155552671", "+888١٢٣٤٥٦٧٨", "888１２３４５６７８"] {
    expect(AorusPhoneSpoofStore.setNumber(invalid) == "+88812345678", "partial or invalid anonymous edit keeps a valid phone")
}
expect(AorusPhoneSpoofStore.anonymousPurchaseAmounts == editedPurchase, "incomplete edits cannot change the purchase")
AorusPhoneSpoofStore.setAnonymous(false)
expect(AorusPhoneSpoofStore.number == regular, "turning anonymous off restores the regular spoof number")
AorusPhoneSpoofStore.setAnonymous(true)
expect(AorusPhoneSpoofStore.number == "+88812345678", "anonymous selection survives a mode round trip")
expect(AorusPhoneSpoofStore.anonymousPurchaseAmounts == editedPurchase, "purchase survives a mode round trip")
for _ in 0..<1000 {
    let previousNumber = AorusPhoneSpoofStore.number
    let previousPurchase = AorusPhoneSpoofStore.anonymousPurchaseAmounts
    let number = AorusPhoneSpoofStore.randomize()
    expect(number.count == 12 && number.hasPrefix("+888") && number.dropFirst().allSatisfy { $0.isASCII && $0.isNumber }, "random anonymous number is valid")
    let purchase = AorusPhoneSpoofStore.anonymousPurchaseAmounts
    expect(number != previousNumber && purchase.ton != previousPurchase.ton, "randomize changes both number and price")
    expect(purchase.ton >= 1000000000000 && purchase.ton <= 100000000000000 && purchase.ton % 10000000 == 0, "TON is stored in nanotons with cent precision")
    expect(purchase.usd >= purchase.ton / 10000000 * 250 / 100 && purchase.usd <= purchase.ton / 10000000 * 650 / 100, "USD cents correspond to the same local TON purchase")
    expect(AorusPhoneSpoofStore.anonymousPurchaseAmounts == purchase, "repeated reads keep the generated price")
}
let savedNumber = AorusPhoneSpoofStore.number
for data in [Data(), Data("{bad json}".utf8), Data("{\"number\":\"+88800000000\",\"ton\":-1,\"usd\":0}".utf8)] {
    testDefaults.set(data, forKey: "aorusgram_phone_spoof_anonymous_purchase")
    let restored = AorusPhoneSpoofStore.anonymousPurchaseAmounts
    expect(restored.ton > 0 && restored.usd > 0 && AorusPhoneSpoofStore.number == savedNumber, "invalid purchase metadata is repaired without changing the number")
    expect(AorusPhoneSpoofStore.anonymousPurchaseAmounts == restored, "repaired metadata remains stable")
}
testDefaults.removeObject(forKey: "aorusgram_phone_spoof_anonymous_purchase")
let migratedPurchase = AorusPhoneSpoofStore.anonymousPurchaseAmounts
expect(migratedPurchase.ton > 0 && AorusPhoneSpoofStore.number == savedNumber, "existing numbers acquire local purchase metadata")
AorusPhoneSpoofStore.setAnonymous(false)
expect(AorusPhoneSpoofStore.number == regular, "a valid typed number stays")
AorusPhoneSpoofStore.setAccountPhone("+7 916 123-45-67")
expect(testDefaults.string(forKey: "aorusgram_phone_spoof_region") == "RU", "the account's number names the country")
AorusPhoneSpoofStore.setAccountPhone(nil)
AorusPhoneSpoofStore.setAccountPhone("")
expect(testDefaults.string(forKey: "aorusgram_phone_spoof_region") == "RU", "an unknown account number keeps the country")
for _ in 0 ..< 200 {
    let previous = AorusPhoneSpoofStore.number
    let drawn = AorusPhoneSpoofStore.randomize()
    expect(drawn != previous && drawn.hasPrefix("+79") && drawn.count == 12, "Randomize draws a new number of the account's country")
    expect(AorusPhoneSpoofStore.number == drawn && AorusPhoneSpoofStore.ensureNumber() == drawn, "a drawn number stays")
}
expect(AorusPhoneSpoofStore.setNumber("+7 (916) 123-45-67") == "+79161234567", "a typed number keeps its digits")
expect(AorusPhoneSpoofStore.number == "+79161234567", "a valid typed number is kept")
expect(AorusPhoneSpoofStore.setNumber("+7 123") == "+7123", "a number being typed is stored as typed")
let repaired = AorusPhoneSpoofStore.number
expect(repaired != "+7123" && repaired.hasPrefix("+79") && repaired.count == 12, "an invalid number is replaced by a valid one")
expect(AorusPhoneSpoofStore.setNumber("  ") == "", "the field can be cleared")
expect(AorusPhoneSpoofStore.number.hasPrefix("+79"), "a cleared number is drawn again")
expect(AorusPhoneSpoofStore.setNumber("+1234567890123456789") == "+123456789012345", "a number has at most 15 digits")
testDefaults.set("SH", forKey: "aorusgram_phone_spoof_region")
let fallback = AorusPhoneSpoofStore.randomize()
expect(AorusPhoneNumbering.isValid(fallback), "a country without mobile numbers falls back to the device's or the United States")
testDefaults.set(true, forKey: "a7f3d9e1-4b82-4c60-9a15-6f8e2d7c1b04")
expect(!AorusPhoneSpoofStore.isEnabled, "existing global disable still disables spoofing")
testDefaults.removeObject(forKey: "a7f3d9e1-4b82-4c60-9a15-6f8e2d7c1b04")

let own = PeerId(1), other = PeerId(2)
for amount in 0...10000 {
    expect(AorusLocalStarRating.points(amount: Int64(amount), operation: .gift) == Int64(amount), "full gift contribution")
    expect(AorusLocalStarRating.points(amount: Int64(amount), operation: .resale) == Int64(amount / 5), "resale contributes twenty percent")
    expect(AorusLocalStarRating.points(amount: Int64(amount), operation: .conversion) == -Int64(amount * 85 / 100), "conversion removes eighty-five percent")
    expect(AorusLocalStarRating.points(amount: Int64(amount), operation: .refund) == -Int64(amount * 10), "refund penalty")
}
for operation in [AorusLocalStarRating.Operation.gift, .upgrade, .resale, .conversion, .refund] {
    expect(AorusLocalStarRating.points(amount: -1, operation: operation) == 0, "negative prices cannot mint points")
    _ = AorusLocalStarRating.points(amount: Int64.max, operation: operation)
}
expect(AorusLocalStarRating.points(amount: Int64.max, operation: .refund) == -Int64.max, "overflow-safe native negative rating")
for (stars, level, lower, upper) in [(Int64(0),0,Int64(0),Int64(1)),(1,1,1,5000),(4999,1,1,5000),(5000,2,5000,12000),(11999,2,5000,12000),(12000,3,12000,19000),(27000,5,27000,36000),(57000,8,57000,69000),(68999,8,57000,69000),(81000,10,81000,94125),(606000,50,606000,619125),(999750,80,999750,1399650),(2000000,82,1959510,2743314)] {
    let value = AorusLocalStarRating.rating(stars: stars)
    expect(value.level == level && value.currentLevelStars == lower && value.nextLevelStars == upper, "native level boundary")
}
// Level 8 is tens of thousands of stars, not millions; the ladder ends at level 100.
expect(AorusLocalStarRating.ladder.count == 101 && zip(AorusLocalStarRating.ladder, AorusLocalStarRating.ladder.dropFirst()).allSatisfy { $0 < $1 }, "one hundred strictly rising levels")
let top = AorusLocalStarRating.rating(stars: 836473002)
expect(top.level == 100 && top.currentLevelStars == 836473002 && top.nextLevelStars == nil, "level 100 is the last")
expect(AorusLocalStarRating.rating(stars: Int64.max).level == 100, "no level past 100")
for stars in [Int64.min, -1, 0, 1, 100, 10000, 1000000000, Int64.max] {
    let value = AorusLocalStarRating.rating(stars: stars)
    if stars >= 0 {
        expect(value.stars >= value.currentLevelStars && (value.nextLevelStars.map { $0 > value.stars } ?? true), "valid rating interval over the full Int64 range")
    } else { expect(value.level == -1 && value.stars < 0 && value.stars != Int64.min, "native red shield avoids abs overflow") }
}
let baseline = TelegramStarRating(level: 2, currentLevelStars: 1200, stars: 1800, nextLevelStars: 3500)
let pinned = AorusLocalStarRating.rating(stars: 2000, baseline: baseline)
expect(pinned.level == 2 && pinned.currentLevelStars == 1200 && pinned.nextLevelStars == 3500, "server interval takes precedence over local thresholds")
expect(AorusLocalStarRating.record(accountPeerId: own, event: "gift-1", amount: 1000, operation: .gift), "first purchase records")
expect(!AorusLocalStarRating.record(accountPeerId: own, event: "gift-1", amount: 1000, operation: .gift), "same purchase cannot count twice")
expect(AorusLocalStarRating.display(accountPeerId: own, baseline: nil)?.stars == 1000, "local purchase appears in native model")
expect(AorusLocalStarRating.display(accountPeerId: other, baseline: nil)?.stars == 0, "accounts have independent ratings")
expect(AorusLocalStarRating.display(accountPeerId: own, baseline: baseline)?.stars == 2800, "real rating remains the baseline")
_ = AorusLocalStarRating.record(accountPeerId: own, event: "refund-1", amount: 200, operation: .refund)
expect(AorusLocalStarRating.display(accountPeerId: own, baseline: nil)?.level == -1, "rating can drop below zero")
let persisted = AorusFakeStarsStore.localRatingData!
AorusFakeStarsStore.isEnabled = false
expect(AorusLocalStarRating.display(accountPeerId: own, baseline: baseline)?.stars == baseline.stars, "disabled Fake Stars restores real rating")
expect(!AorusLocalStarRating.record(accountPeerId: own, event: "disabled", amount: 1000, operation: .gift), "disabled system cannot mutate rating")
AorusFakeStarsStore.isEnabled = true
AorusFakeStarsStore.localRatingData = persisted
expect(AorusLocalStarRating.display(accountPeerId: own, baseline: nil)?.stars == -1000, "saved ledger round trip")
AorusFakeStarsStore.localRatingData = nil
DispatchQueue.concurrentPerform(iterations: 1000) { index in
    _ = AorusLocalStarRating.record(accountPeerId: own, event: "parallel-" + String(index), amount: 1, operation: .gift)
}
expect(AorusLocalStarRating.display(accountPeerId: own, baseline: nil)?.stars == 1000, "concurrent purchases do not lose points")
AorusFakeStarsStore.localRatingData = AorusLocalStarRating.migrating(purchases: [(1,"old-1",1000,false,false),(1,"old-1",1000,false,false),(2,"old-2",500,true,false)])
expect(AorusLocalStarRating.display(accountPeerId: own, baseline: nil)?.stars == 1000, "old purchases migrate without duplication")
expect(AorusLocalStarRating.display(accountPeerId: other, baseline: nil)?.stars == 100, "old resale purchases migrate per account")

AorusFakeStarsStore.setAmount(100)
let gift = AorusStoredGift(instanceId: 5, gift: .generic(StarGift.Gift(price: 100, convertStars: 85)))
AorusFakeGiftsStore.values[5] = gift
let account = Account(peerId: own), reference = StarGiftReference(id: 5)
expect(AorusLocalGiftConversion.convert(account: account, reference: reference), "local gift converts locally")
expect(AorusFakeStarsStore.amount == 185, "conversion credits the native conversion price")
let converted = AorusFakeGiftsStore.values[5]!
expect(converted.convertedLocally && !converted.showInProfile && !converted.pinnedToTop && converted.collectionIds.isEmpty, "converted gift leaves profile and collections")
expect(AorusLocalStarRating.display(accountPeerId: own, baseline: nil)?.stars == 915, "conversion reduces account rating")
DispatchQueue.concurrentPerform(iterations: 100) { _ in _ = AorusLocalGiftConversion.convert(account: account, reference: reference) }
expect(AorusFakeStarsStore.amount == 185 && AorusLocalStarRating.display(accountPeerId: own, baseline: nil)?.stars == 915, "repeated concurrent conversion cannot refund twice")
expect(!AorusLocalGiftConversion.convert(account: account, reference: StarGiftReference(id: 999)), "server gift keeps the native network path")
var foreign = gift; foreign.referencePeerId = 2
AorusFakeGiftsStore.values[5] = foreign
expect(AorusLocalGiftConversion.convert(account: account, reference: reference) && !AorusFakeGiftsStore.values[5]!.convertedLocally, "another account's gift is not converted")
AorusFakeStarsStore.isEnabled = false
AorusFakeGiftsStore.values[5] = gift
expect(AorusLocalGiftConversion.convert(account: account, reference: reference) && !AorusFakeGiftsStore.values[5]!.convertedLocally, "disabled local gift cannot fall through to the server")
AorusFakeStarsStore.isEnabled = true
AorusFakeStarsStore.setAmount(100)
let resultLock = NSLock()
var accepted = 0
DispatchQueue.concurrentPerform(iterations: 500) { _ in
    if AorusFakeStarsStore.spend(1) { resultLock.lock(); accepted += 1; resultLock.unlock() }
}
expect(accepted == 100 && AorusFakeStarsStore.amount == 0, "concurrent spending cannot overspend or lose debits")
DispatchQueue.concurrentPerform(iterations: 500) { _ in AorusFakeStarsStore.credit(1) }
expect(AorusFakeStarsStore.amount == 500, "concurrent conversion credits do not lose balance")
expect(!AorusFakeStarsStore.spend(-1) && !AorusFakeStarsStore.spend(501), "invalid or unaffordable payment cannot mutate balance")
AorusFakeStarsStore.setAmount(Int64.max)
AorusFakeStarsStore.credit(Int64.max)
expect(AorusFakeStarsStore.amount == Int64.max, "balance credit saturates instead of overflowing")
AorusFakeStarsStore.setAmount(-1)
expect(AorusFakeStarsStore.amount == 0, "negative balance is clamped")
AorusFakeStarsStore.setAmount(123)
testDefaults.removeObject(forKey: "balance")
expect(AorusFakeStarsStore.amount == 123, "balance restores its keychain mirror")
print("Local profile tests passed: \(checks) checks")
'''

PURCHASE_TESTS = r'''
testDefaults.removePersistentDomain(forName: "AorusLocalProfileTests")
defer { testDefaults.removePersistentDomain(forName: "AorusLocalProfileTests") }
let own = PeerId(1), other = PeerId(2)
AorusFakeStarsStore.seedLegacyPurchases([AorusStoredStarsTransaction(id: "legacy", amount: 200, date: 1, accountPeerId: 1, peerId: 2, giftData: Data([1]), premiumMonths: nil, text: "", isResale: true, isUpgrade: nil)])
AorusFakeStarsStore.recordPurchase(accountPeerId: own, recipientPeerId: own, amount: 1000, gift: .unique, premiumMonths: nil, text: "", isUpgrade: true)
expect(AorusLocalStarRating.display(accountPeerId: own, baseline: nil)?.stars == 1040, "first upgrade after migration contributes its full price")
AorusFakeStarsStore.recordPurchase(accountPeerId: own, recipientPeerId: other, amount: 500, gift: .unique, premiumMonths: nil, text: "")
expect(AorusLocalStarRating.display(accountPeerId: own, baseline: nil)?.stars == 1140, "resale contributes twenty percent after migration")
DispatchQueue.concurrentPerform(iterations: 50) { _ in
    AorusFakeStarsStore.recordPurchase(accountPeerId: other, recipientPeerId: own, amount: 10, gift: .generic(StarGift.Gift(price: 10, convertStars: 8)), premiumMonths: nil, text: "")
}
expect(AorusLocalStarRating.display(accountPeerId: other, baseline: nil)?.stars == 500, "concurrent purchase storage retains every rating contribution")
expect(AorusFakeStarsStore.purchaseCount == 53, "concurrent purchase storage retains every transaction")
AorusFakeStarsStore.recordPurchase(accountPeerId: own, recipientPeerId: other, amount: 100, gift: nil, premiumMonths: 3, text: "")
expect(AorusLocalStarRating.display(accountPeerId: own, baseline: nil)?.stars == 1240, "Premium gift contributes its price")
AorusFakeStarsStore.recordPurchase(accountPeerId: own, recipientPeerId: other, amount: 100, gift: nil, premiumMonths: nil, text: "")
expect(AorusLocalStarRating.display(accountPeerId: own, baseline: nil)?.stars == 1240, "ordinary Stars payments do not contribute gift rating")
AorusFakeStarsStore.forgetRatingData()
expect(AorusLocalStarRating.display(accountPeerId: own, baseline: nil)?.stars == 1240, "retained history restores upgrades with their full contribution")
print("Purchase and rating integration passed: \(checks) checks")
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("--swiftc", default="swiftc")
    args = parser.parse_args()
    branding = ast.parse((args.repo / "scripts/aorus_branding.py").read_text())
    helper = next(ast.literal_eval(node.value) for node in branding.body if isinstance(node, ast.Assign)
                  and any(isinstance(target, ast.Name) and target.id == "AORUS_ANTI_SEARCH_SWIFT" for target in node.targets))
    phone = declaration(helper, "public enum AorusPhoneSpoofStore").replace("UserDefaults.standard", "testDefaults")
    gifts = next(ast.literal_eval(node.value) for node in branding.body if isinstance(node, ast.Assign)
                 and any(isinstance(target, ast.Name) and target.id == "AORUS_FAKE_GIFTS_STORE_SWIFT" for target in node.targets))
    stars = gifts[gifts.index("public enum AorusFakeStarsStore"):]
    balance = "\n".join(declaration(stars, marker) for marker in ["public static var amount:", "private static func writeAmount", "public static func setAmount", "public static func credit", "public static func spend"])
    stubs = STUBS.replace("BALANCE_FUNCTIONS", balance.replace("UserDefaults.standard", "testDefaults"))
    bubble = (args.repo / "patches/submodules/TelegramUI/Sources/AorusBubbleSettings.swift").read_text()
    pixel = declaration(bubble, "private func aorusSetPixelIcons") + "\n" + declaration(bubble, "private func aorusPixelModeChanged")
    root = args.repo / "patches/submodules/TelegramCore/Sources"
    rating = (root / "AorusLocalStarRating.swift").read_text().replace("import Postbox\n", "")
    conversion = (root / "AorusLocalGiftConversion.swift").read_text().replace("import Postbox\n", "").replace("import SwiftSignalKit\n", "")
    card = declaration(conversion, "    private static func updateCard")
    conversion = conversion.replace(card, "    private static func updateCard(account: Account, stored: AorusStoredGift) {}")
    with tempfile.TemporaryDirectory(prefix="aorus-local-profile-") as directory:
        work = Path(directory)
        source = work / "main.swift"
        source.write_text("\n".join([stubs, pixel, phone, rating, conversion, TESTS]))
        subprocess.run([args.swiftc, "-warnings-as-errors", "-module-cache-path", str(work / "cache"), str(source), "-o", str(work / "tests")], check=True)
        subprocess.run([str(work / "tests")], check=True, env={**os.environ, "XDG_CONFIG_HOME": str(work / "preferences")})
        markers = ["public static var localRatingData:", "public static func saveLocalRatingData", "private static func storedTransactions", "private static func persistTransactions", "private static func storedSpentTotals", "private static func persistSpentTotals", "private static func addingClamped", "private static func utcDay", "private static func storedDailySpending", "private static func persistDailySpending", "public static func recordPurchase"]
        purchase_functions = "\n".join(declaration(stars, marker) for marker in markers).replace("UserDefaults.standard", "testDefaults")
        transaction = declaration(gifts, "public struct AorusStoredStarsTransaction")
        purchase_stubs = STUBS.replace("BALANCE_FUNCTIONS", "")
        purchase_stubs = purchase_stubs.replace("private static var mirror: Data?", "private static var mirrors: [String: Data] = [:]")
        purchase_stubs = purchase_stubs.replace("{ mirror }", "{ mirrors[account] }").replace("{ mirror = data }", "{ mirrors[account] = data }")
        purchase_stubs = purchase_stubs.replace("    static var localRatingData: Data?\n    static func saveLocalRatingData(_ data: Data) { localRatingData = data }", purchase_functions + '''
    private static let purchaseLock = NSRecursiveLock()
    private static let transactionsKey = "transactions"
    private static let spentTotalsKey = "spent"
    private static let dailySpendingKey = "daily"
    private static let keychainTransactionsAccount = "transactions"
    private static let keychainSpentTotalsAccount = "spent"
    private static let keychainDailySpendingAccount = "daily"
    static func seedLegacyPurchases(_ values: [AorusStoredStarsTransaction]) { persistTransactions(values) }
    static var purchaseCount: Int { storedTransactions().count }
    static func forgetRatingData() { testDefaults.removeObject(forKey: "aorusgram_fake_stars_rating_v1"); mirrors.removeValue(forKey: "rating_v1") }
''')
        purchase_stubs = purchase_stubs.replace("enum StarGift { struct Gift", "public enum StarGift: Codable { public struct Gift: Codable")
        source.write_text("\n".join([purchase_stubs, transaction, rating, PURCHASE_TESTS]))
        subprocess.run([args.swiftc, "-warnings-as-errors", "-module-cache-path", str(work / "cache"), str(source), "-o", str(work / "purchases")], check=True)
        subprocess.run([str(work / "purchases")], check=True, env={**os.environ, "XDG_CONFIG_HOME": str(work / "purchase-preferences")})


if __name__ == "__main__":
    main()
