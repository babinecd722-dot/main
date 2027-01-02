#!/usr/bin/env python3
"""Exercise the client's launch patches, reload pipeline and Mach thread sampler."""
import argparse
import importlib.util
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


def declaration(source, marker):
    start = source.index(marker)
    brace = source.index("{", start)
    depth = 1
    end = brace + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


def check_license_refresh(repo, swiftc, work):
    source = (repo / "AorusGram/Sources/Features/Subscription/LicenseGate.swift").read_text()
    models = repo / "AorusGram/Sources/Features/Subscription/LicenseModels.swift"
    methods = "\n".join(declaration(source, marker) for marker in (
        "private func refresh(automatic:", "private func runQueuedRefresh()", "private func didBecomeActive()",
        "private func applyCheckFailure(_ failure:",
    )).replace("private func refresh(", "func refresh(", 1)
    methods = methods.replace("private func didBecomeActive()", "func didBecomeActive()", 1)
    methods = methods.replace("ProcessInfo.processInfo.systemUptime", "fixtureUptime")
    methods = methods.replace("DispatchQueue.main.async {", "enqueueFixtureCompletion {")
    fixture = work / "LicenseRefresh.swift"
    fixture.write_text('''
import Foundation
var fixtureUptime: TimeInterval = 100
var fixtureCompletions: [() -> Void] = []
func enqueueFixtureCompletion(_ completion: @escaping () -> Void) {
    fixtureCompletions.append(completion)
}
enum SubscriptionConfig {
    static let requestWatchdog: TimeInterval = 55
    static let automaticRetryInterval: TimeInterval = 60
    static let recheckInterval: TimeInterval = 1800
}
enum DeviceFingerprint { static var isIdentityAvailable = true }
final class LicenseStore {
    static let shared = LicenseStore()
    var status: LicenseStatus = .notStarted
    var savedAccount: Int64?
    static func isStorableVerdict(_ response: LicenseResponse) -> Bool { true }
    func save(response: LicenseResponse, telegramUserId: Int64?) { savedAccount = telegramUserId }
    func recordElapsedFloor() {}
    func needsRecheck(interval: TimeInterval) -> Bool { false }
    func effectiveOfflineStatus() -> LicenseStatus { status }
}
final class LicenseAPIClient {
    static let shared = LicenseAPIClient()
    var accounts: [Int64?] = []
    var completion: ((Result<LicenseResponse, LicenseError>) -> Void)?
    func check(telegramUserId: Int64?, completion: @escaping (Result<LicenseResponse, LicenseError>) -> Void) {
        accounts.append(telegramUserId)
        self.completion = completion
    }
    func complete(_ result: Result<LicenseResponse, LicenseError>) {
        let callback = completion
        completion = nil
        callback?(result)
        while !fixtureCompletions.isEmpty {
            let completion = fixtureCompletions.removeFirst()
            completion()
        }
    }
    func finish(_ error: LicenseError = .network) { complete(.failure(error)) }
}
final class Gate {
    var started = true
    var integrityEligible = true
    var inFlight = false
    var inFlightSince: TimeInterval = 0
    var lastCheckAttempt: (accountId: Int64?, uptime: TimeInterval)?
    var inFlightGeneration: UInt64 = 0
    var refreshQueued = false
    var bootstrapInFlight = false
    var telegramUserId: Int64? = 1
    var pendingRelock = false
    var trialAwaitsAccount = false
    var lockWindow: String?
    var expired = false
    var failure: LicenseCheckFailure?
    var cachedUnlocks = 0
    static var generation: UInt64 = 0
    static func beginLicenseGeneration() -> UInt64 { generation += 1; return generation }
    static func licenseGenerationIsCurrent(_ value: UInt64) -> Bool { value == generation }
    func enforceRuntimeIntegrity() -> Bool { !integrityEligible }
    func reconsiderAfterUnlock() -> Bool { false }
    func enforceLocalExpiry() -> Bool { expired }
    func showVerificationFailure(_ reason: LicenseCheckFailure) { failure = reason }
    func hideLock() { cachedUnlocks += 1 }
    func showExpired(banned: Bool) {}
    func showOutdated() {}
    func apply(status: LicenseStatus) {}
''' + methods + '''
}
@main struct LicenseRefreshTests {
static func main() {
let gate = Gate(), api = LicenseAPIClient.shared
gate.integrityEligible = false
gate.refresh(automatic: true)
precondition(api.accounts.isEmpty)
gate.integrityEligible = true
DeviceFingerprint.isIdentityAvailable = false
gate.refresh(automatic: true)
precondition(api.accounts.isEmpty)
precondition(gate.failure == .deviceIdentity)
DeviceFingerprint.isIdentityAvailable = true
gate.refresh(automatic: true)
gate.refresh(automatic: true)
precondition(api.accounts == [1] && !gate.refreshQueued)
gate.refresh()
gate.refresh()
precondition(!gate.refreshQueued && api.accounts == [1], "manual taps share an identical request")
api.finish(.responseAuthentication)
precondition(gate.failure == .responseAuthentication)
fixtureUptime += 59
gate.refresh(automatic: true)
precondition(api.accounts == [1])
fixtureUptime += 1
gate.refresh(automatic: true)
precondition(api.accounts == [1, 1])
gate.telegramUserId = 2
gate.refresh()
precondition(gate.refreshQueued && api.accounts == [1, 1])
api.complete(.success(LicenseResponse(json: ["status": "not_started"])))
precondition(LicenseStore.shared.savedAccount == 2, "an older successful check retains the selected account")
precondition(api.accounts == [1, 1, 2])
api.finish()
gate.refresh()
precondition(api.accounts == [1, 1, 2, 2])
api.finish()
gate.expired = true
gate.pendingRelock = true
for _ in 0..<4 {
    gate.didBecomeActive()
    fixtureUptime += 10
}
precondition(api.accounts == [1, 1, 2, 2] && !gate.refreshQueued)
fixtureUptime += 20
gate.didBecomeActive()
gate.didBecomeActive()
precondition(api.accounts == [1, 1, 2, 2, 2] && !gate.refreshQueued)
api.finish()
let lastCount = api.accounts.count
gate.refresh()
let originalCallback = api.completion!
fixtureUptime += 45
gate.refresh()
precondition(api.accounts.count == lastCount + 1, "a clock-corrected request is not superseded halfway through")
fixtureUptime += 11
gate.refresh(automatic: true)
precondition(api.accounts.count == lastCount + 1, "automatic throttle still applies after timing out a request")
LicenseStore.shared.savedAccount = nil
originalCallback(.success(LicenseResponse(json: ["status": "not_started"])))
api.finish()
precondition(LicenseStore.shared.savedAccount == nil, "the expired answer cannot apply during the throttle interval")
fixtureUptime += 4
gate.refresh(automatic: true)
precondition(api.accounts.count == lastCount + 2, "an abandoned check can be replaced after the full deadline and throttle")
LicenseStore.shared.status = .paidActive
api.finish(.responseAuthentication)
precondition(gate.cachedUnlocks == 1, "a rejected online proof cannot discard a valid offline grant")
gate.refresh()
api.finish(.deviceIntegrity)
precondition(gate.failure == .integrity && gate.cachedUnlocks == 1, "a local integrity refusal never opens the cached grant")
}}
''')
    binary = work / "license-refresh"
    subprocess.run([swiftc, "-warnings-as-errors", "-module-cache-path", str(work / "cache"),
                    str(models), str(fixture), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], check=True, timeout=10)
    print("License lifecycle passed: typed failures, offline grants, request coalescing and clock retry deadline", flush=True)


def check_integrity_launch_evidence(repo, swiftc, work):
    sources = repo / "AorusGram/Sources"
    counter = (sources / "Security/AorusTamperAccumulator.swift").read_text()
    guard = (sources / "Features/Subscription/AorusEnvGuard.swift").read_text()
    fixture = work / "IntegrityLaunchEvidence.swift"
    fixture.write_text('''
import Foundation
typealias CFDictionary = [String: Any]
typealias CFTypeRef = Any
let kSecClass = "class", kSecClassGenericPassword = "generic"
let kSecAttrService = "service", kSecAttrAccount = "account"
let kSecReturnData = "return", kSecMatchLimit = "limit", kSecMatchLimitOne = "one"
let kSecValueData = "value", kSecAttrAccessible = "accessible"
let kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly = "device"
let errSecSuccess = 0, errSecItemNotFound = -1, errSecDuplicateItem = -2, unavailable = -3
var stored: Data?
var keychainAvailable = true
func SecItemCopyMatching(_ query: CFDictionary, _ result: inout CFTypeRef?) -> Int {
    guard keychainAvailable else { return unavailable }
    guard let stored else { return errSecItemNotFound }
    result = stored
    return errSecSuccess
}
func SecItemUpdate(_ query: CFDictionary, _ update: CFDictionary) -> Int {
    guard keychainAvailable else { return unavailable }
    guard stored != nil else { return errSecItemNotFound }
    stored = update[kSecValueData] as? Data
    return errSecSuccess
}
func SecItemAdd(_ item: CFDictionary, _ result: UnsafeMutableRawPointer?) -> Int {
    guard keychainAvailable else { return unavailable }
    guard stored == nil else { return errSecDuplicateItem }
    stored = item[kSecValueData] as? Data
    return errSecSuccess
}
@discardableResult
func SecItemDelete(_ query: CFDictionary) -> Int {
    guard keychainAvailable else { return unavailable }
    if (query[kSecAttrAccount] as? String) == "v2" {
        stored = nil
    }
    return errSecSuccess
}
''' + counter.replace("import Security\n", "") + '''
extension AorusSessionCounter {
    static func newLaunch() -> AorusSessionCounter { AorusSessionCounter() }
}
let launch = AorusSessionCounter.newLaunch()
DispatchQueue.concurrentPerform(iterations: 64) { _ in launch.increment() }
precondition(stored == Data([1]) && !launch.isTripped)

keychainAvailable = false
let second = AorusSessionCounter.newLaunch()
for _ in 0..<4 { second.increment() }
precondition(stored == Data([1]) && !second.isTripped)
keychainAvailable = true
second.protectedDataDidBecomeAvailable()
second.increment()
precondition(stored == Data([2]) && !second.isTripped)

let third = AorusSessionCounter.newLaunch()
precondition(!third.isTripped)
third.increment()
precondition(stored == Data([3]) && third.isTripped)
precondition(AorusSessionCounter.newLaunch().isTripped)

enum Probe {
    static let injectEnv = "AORUS_TEST_INTEGRITY_ENV"
    static func s(_ key: String) -> String { key }
''' + declaration(guard, "private static func probeInjectEnv()").replace("private static", "static", 1) + '''
}
unsetenv(Probe.injectEnv)
precondition(!Probe.probeInjectEnv())
setenv(Probe.injectEnv, "", 1)
precondition(!Probe.probeInjectEnv())
setenv(Probe.injectEnv, "value", 1)
precondition(Probe.probeInjectEnv())
''')
    executable = work / "integrity-launch-evidence"
    subprocess.run([swiftc, "-warnings-as-errors", "-module-cache-path", str(work / "cache"),
                    str(fixture), "-o", str(executable)], check=True)
    subprocess.run([str(executable)], check=True, timeout=10)
    print("Integrity evidence passed: concurrent launch deduplication, Keychain retry and empty environment handling", flush=True)


RELOAD_TEST = r'''
import Foundation
#if os(Linux)
import Glibc
#else
import Darwin
#endif
var checks = 0
let checkLock = NSLock()
func expect(_ value: Bool, _ message: String) { checkLock.lock(); checks += 1; checkLock.unlock(); if !value { fatalError(message) } }
enum AorusPluginPermission: Hashable {
    case appCustomization
    static func requestedBySource(_ source: String) -> Set<Self> {
        expect(!Thread.isMainThread, "permission analysis belongs off main")
        return [.appCustomization]
    }
}
struct Manifest { let id: String; var isEnabled: Bool }
struct AorusPluginRecord { var manifest: Manifest; let source: String }
struct PermissionState { let sourceDigest: String; let granted: Set<AorusPluginPermission> }
final class AorusPluginStore {
    static let shared = AorusPluginStore()
    let mutex = NSLock()
    var rows: [AorusPluginRecord] = []
    var present: Set<String> = []
    var hidden = false
    var readable = true
    var version = 0
    var reads = 0
    var generation: Int { mutex.lock(); defer { mutex.unlock() }; return version }
    func install(_ records: [AorusPluginRecord]) {
        mutex.lock(); rows = records; present = Set(records.map { $0.manifest.id }); version += 1; hidden = false; mutex.unlock()
    }
    func list() -> [Manifest] {
        expect(!Thread.isMainThread, "manifest enumeration belongs off main")
        mutex.lock(); reads += 1; let values = hidden ? [] : rows.map { $0.manifest }; mutex.unlock()
        Thread.sleep(forTimeInterval: 0.2)
        return values
    }
    func load(id: String) -> AorusPluginRecord? {
        expect(!Thread.isMainThread, "source reads belong off main")
        mutex.lock(); defer { mutex.unlock() }; return rows.first { $0.manifest.id == id }
    }
    func permissionState(for id: String) -> PermissionState {
        expect(!Thread.isMainThread, "grants belong off main")
        let source = load(id: id)!.source
        return PermissionState(sourceDigest: source == "invalid" ? "old" : source, granted: [.appCustomization])
    }
    static func sourceDigest(_ source: String) -> String {
        expect(!Thread.isMainThread, "source hashing belongs off main")
        return source
    }
    func contains(id: String) -> Bool {
        expect(!Thread.isMainThread, "existence checks belong off main")
        mutex.lock(); defer { mutex.unlock() }; return present.contains(id)
    }
    func isReadable(id: String) -> Bool { expect(!Thread.isMainThread, "readability checks belong off main"); return readable }
    func updateManifest(_ manifest: Manifest) throws {
        mutex.lock(); defer { mutex.unlock() }
        if let index = rows.firstIndex(where: { $0.manifest.id == manifest.id }) { rows[index].manifest = manifest; version += 1 }
    }
}
enum AorusPluginEntitlement { static var isAllowed = true }
final class UIApplication { enum State { case active, background }; static let shared = UIApplication(); var isProtectedDataAvailable = true; var applicationState = State.active }
final class AorusPluginTelegramHost {}
final class Sandbox { let manifest: Manifest; init(_ manifest: Manifest) { self.manifest = manifest }; func stop() {} }
final class Manager {
    let lock = NSLock()
    let reloadQueue = DispatchQueue(label: "aorusgram.pluginReload", qos: .utility)
    var reloadSequence = 0
    let host = AorusPluginTelegramHost()
    var sandboxes: [String: Sandbox] = [:]
    var appearanceLayers: [String: Int] = [:]
    var iconLayers: [String: Int] = [:]
    struct FailedStart { let digest: String; let message: String; let isFinal: Bool; let attempts: Int; var retryAt: TimeInterval }
    var failedStarts: [String: FailedStart] = [:]
    var starts: [String] = []
    var stops = 0
    var releases: [String] = []
    func currentHost() -> AorusPluginTelegramHost? { host }
    func stopAll() { stops += 1; sandboxes.removeAll() }
    func publishAppearance() {}
    func publishIcons() {}
    func releaseResources(of ids: [String]) { releases += ids }
    func start(record: AorusPluginRecord, host: AorusPluginTelegramHost, permissions: Set<AorusPluginPermission>) {
        expect(Thread.isMainThread, "snapshot application belongs to main")
        expect(permissions.contains(.appCustomization), "prepared grants reach the run")
        starts.append(record.source); sandboxes[record.manifest.id] = Sandbox(record.manifest)
    }
__METHODS__
}
func waitUntil(_ predicate: () -> Bool) {
    let end = Date().addingTimeInterval(5)
    while !predicate() && Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.01)) }
    expect(predicate(), "asynchronous reload completed")
}
func drain(_ manager: Manager) {
    final class Done { var value = false }
    let done = Done()
    manager.reloadQueue.async { DispatchQueue.main.async { done.value = true } }
    waitUntil { done.value }
}
let store = AorusPluginStore.shared
let first = AorusPluginRecord(manifest: Manifest(id: "one", isEnabled: true), source: "first")
store.install([first])
let manager = Manager()
let start = Date()
manager.reloadAutostart()
expect(Date().timeIntervalSince(start) < 0.1, "disk work does not block the caller")
waitUntil { manager.starts.count == 1 }
expect(manager.starts == ["first"], "enabled plugin starts")
manager.reloadAutostart(startingMissingOnly: true)
drain(manager)
expect(manager.starts.count == 1, "foreground preserves a running plugin")
manager.sandboxes.removeAll()
manager.reloadAutostart(); manager.reloadAutostart()
drain(manager)
expect(manager.starts.count == 2, "superseded snapshot cannot start a second run")
manager.sandboxes.removeAll()
manager.reloadAutostart()
store.install([AorusPluginRecord(manifest: first.manifest, source: "second")])
waitUntil { manager.starts.last == "second" }
expect(!manager.starts.dropFirst(2).contains("first"), "changed generation cannot apply old code")
store.mutex.lock(); store.hidden = true; store.mutex.unlock()
manager.reloadAutostart(startingMissingOnly: true); drain(manager)
expect(manager.sandboxes["one"] != nil, "temporary unreadability preserves the run")
store.install([])
manager.reloadAutostart(); drain(manager)
expect(manager.sandboxes.isEmpty && manager.releases.contains("one"), "deleted plugin is retired")
store.install([AorusPluginRecord(manifest: first.manifest, source: "invalid")])
manager.reloadAutostart(); drain(manager)
store.mutex.lock(); let disabled = !store.rows[0].manifest.isEnabled; store.mutex.unlock()
expect(disabled, "stale permissions disable readable code")
store.install([first]); manager.failedStarts["one"] = Manager.FailedStart(digest: "first", message: "SyntaxError", isFinal: true, attempts: 1, retryAt: 0)
let previousStarts = manager.starts.count
manager.reloadAutostart(startingMissingOnly: true); drain(manager)
expect(manager.starts.count == previousStarts, "failed unchanged source is not restarted on foreground")
manager.failedStarts["one"] = Manager.FailedStart(digest: "first", message: "not ready", isFinal: false, attempts: 1, retryAt: Date.timeIntervalSinceReferenceDate + 600)
manager.reloadAutostart(startingMissingOnly: true); drain(manager)
expect(manager.starts.count == previousStarts, "a transient failure waits out its delay")
manager.failedStarts["one"] = Manager.FailedStart(digest: "first", message: "not ready", isFinal: false, attempts: 1, retryAt: Date.timeIntervalSinceReferenceDate - 1)
manager.reloadAutostart(startingMissingOnly: true); drain(manager)
expect(manager.starts.count == previousStarts + 1, "a transient failure is retried on foreground once its delay is over")
manager.sandboxes.removeAll()
UIApplication.shared.isProtectedDataAvailable = false
let previousReads = store.reads
manager.reloadAutostart(); drain(manager)
expect(store.reads == previousReads, "protected data is not read while unavailable")
UIApplication.shared.isProtectedDataAvailable = true
AorusPluginEntitlement.isAllowed = false
manager.reloadAutostart(); drain(manager)
expect(manager.stops == 1, "current entitlement is respected")
print("Client reload pipeline passed: \(checks) assertions")
// Use the HUD's actual scheduling and discard methods with inert metric/UI sinks.
// Kernel metrics are tested separately on macOS; these probes exercise queue ownership.
enum AorusLicenseAccess { static let isAllowed = true }
final class AorusGramManager { static let shared = AorusGramManager(); var performanceStatsEnabled = true }
enum AorusL10n { static let current = "test" }
final class UIDevice { enum BatteryState { case charging, full, unknown }; static let current = UIDevice(); var batteryState = BatteryState.full }
final class RootView {}
final class Controller { let view = RootView() }
final class Window { var rootViewController: Controller? = Controller(); var isHidden = false }
final class HUD {
    var superview: RootView?
    var updates = 0
    func removeFromSuperview() { superview = nil }
    func update(snapshot: Int, settings: AorusGramManager, l10n: String) { expect(Thread.isMainThread, "HUD draws on main"); updates += 1 }
}
final class HUDProbe {
    var window: Window? = Window()
    var hudView: HUD?
    let samplingQueue = DispatchQueue(label: "aorusgram.performanceSampling", qos: .utility)
    var samplingInFlight = false
    var samplingToken = 0
    var currentFPS = 60
    let gate = DispatchSemaphore(value: 0)
    let mutex = NSLock()
    var samples = 0
    func attach() -> HUD { let hud = HUD(); window = Window(); hud.superview = window!.rootViewController!.view; hudView = hud; return hud }
    func layoutHUD() {}
    func batteryPercent() -> Int? { expect(Thread.isMainThread, "battery state belongs to main"); return 80 }
    func collectSnapshot(fps: Int, battery: Int?, charging: Bool) -> Int {
        expect(!Thread.isMainThread, "kernel sampling belongs off main")
        expect(fps == 60 && battery == 80 && charging, "UI state is captured before sampling")
        mutex.lock(); samples += 1; mutex.unlock()
        expect(gate.wait(timeout: .now() + 5) == .success, "metric probe was released")
        return 1
    }
__HUD_METHODS__
}
let probe = HUDProbe()
let oldHUD = probe.attach()
probe.updateSnapshot(); probe.updateSnapshot()
waitUntil { probe.mutex.lock(); defer { probe.mutex.unlock() }; return probe.samples == 1 }
expect(probe.samplingInFlight, "concurrent samples are coalesced")
probe.discardHUDWindow()
let newHUD = probe.attach()
probe.gate.signal()
waitUntil { !probe.samplingInFlight }
expect(oldHUD.updates == 0 && newHUD.updates == 0, "a background or detached HUD drops old metrics")
probe.updateSnapshot(); probe.gate.signal()
waitUntil { newHUD.updates == 1 }
expect(probe.samples == 2, "sampling resumes for the current HUD")
UIApplication.shared.applicationState = .background
probe.updateSnapshot()
expect(!probe.samplingInFlight && probe.samples == 2, "background does not schedule kernel sampling")
print("HUD scheduling passed; total lifecycle assertions: \(checks)")
'''

MACH_TEST = r'''
import Foundation
import Darwin
import QuartzCore
final class Sampler {
    private var previousCPU: (seconds: TimeInterval, time: TimeInterval)?
    private var lastCPU = 0.0
__METHOD__
}
let port = mach_thread_self()
defer { mach_port_deallocate(mach_task_self_, port) }
func references() -> mach_port_urefs_t {
    var count: mach_port_urefs_t = 0
    precondition(mach_port_get_refs(mach_task_self_, port, mach_port_right_t(MACH_PORT_RIGHT_SEND), &count) == KERN_SUCCESS)
    return count
}
let before = references()
let sampler = Sampler()
for _ in 0..<1200 {
    let value = sampler.processCPUPercent()
    precondition(value.isFinite && value >= 0 && value <= 100)
}
let after = references()
precondition(after == before, "CPU sampling leaked Mach thread rights: \(before) -> \(after)")
print("Mach sampler passed: 1200 samples, thread send rights unchanged")
'''

VOICE_AND_NETWORK_TEST = r'''
var transcript = AorusDictationTranscript()
transcript.update("first phrase", start: 0, end: 1)
transcript.update("", start: nil, end: nil)
transcript.update("first", start: 0, end: 1.1)
precondition(transcript.text == "first phrase", "pausing and truncating do not erase speech")
transcript.update("second phrase", start: 2, end: 3)
precondition(transcript.text == "first phrase second phrase", "a new speech segment preserves the previous one")
transcript.advance()
transcript.update(" third phrase ", start: 0, end: 1)
precondition(transcript.text == "first phrase second phrase third phrase", "a new recognition request starts after the saved result")
transcript.advance()
precondition(transcript.text == "first phrase second phrase third phrase", "finishing does not duplicate the last segment")
var russian = AorusDictationTranscript()
let russianLocale = Locale(identifier: "ru_RU")
russian.update("Привет Анна как дела", start: 0, end: 2.4)
russian.update("Привет, Анна, как дела?", start: 0, end: 2.4, isFinal: true)
precondition(russian.finalizedText(locale: russianLocale) == "Привет, Анна, как дела?", "preserve Apple's commas and question mark")
russian.advance()
russian.update("У меня всё хорошо", start: 0, end: 1.5)
russian.update("У меня.", start: 0, end: 0.5, isFinal: true)
precondition(russian.finalizedText(locale: russianLocale) == "Привет, Анна, как дела? У меня всё хорошо.", "keep speech when a late result covers less audio")
var revised = AorusDictationTranscript()
revised.update("Пожалуйста позвони мне", start: 0, end: 2)
revised.update("Пожалуйста, позвони.", start: 0, end: 2, isFinal: true)
precondition(revised.finalizedText(locale: russianLocale) == "Пожалуйста, позвони.", "allow the final result to correct an earlier guess")
var japanese = AorusDictationTranscript()
japanese.update("今日は", start: 0, end: 1)
japanese.advance()
japanese.update("いい天気です", start: 0, end: 1)
precondition(japanese.finalizedText(locale: Locale(identifier: "ja_JP")) == "今日はいい天気です。")
var link = AorusDictationTranscript()
link.update("See my notes at example.com", start: 0, end: 2)
precondition(link.finalizedText(locale: Locale(identifier: "en_US")) == "See my notes at example.com")
precondition(NetworkBytes.delta(45, 12) == 33, "ordinary packet rate")
precondition(NetworkBytes.delta(6, UInt32.max - 4) == 11, "32-bit byte counter wraps")
precondition(NetworkBytes.delta(3, 500_000) == 0, "a reset does not become a throughput spike")
print("Dictation pauses and HUD network counters passed")
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("--swiftc", default="swiftc")
    args = parser.parse_args()
    repo = args.repo.resolve()
    sys.path.insert(0, str(repo / "scripts"))
    spec = importlib.util.spec_from_file_location("aorus_branding", repo / "scripts/aorus_branding.py")
    branding = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(branding)
    runtime = (repo / "patches/submodules/AorusGramUI/Sources/Features/Plugins/AorusPluginRuntime.swift").read_text()
    hud = (repo / "patches/submodules/AorusGramUI/Sources/Features/UI/AorusPerformanceHUDManager.swift").read_text()
    core_hud = (repo / "AorusGram/Sources/Features/UI/AorusPerformanceHUDManager.swift").read_text()
    voice = (repo / "patches/submodules/AorusGramUI/Sources/UI/Messaging/AorusVoiceToText.swift").read_text()
    controllers = (repo / "patches/submodules/AorusGramUI/Sources/Features/Plugins/AorusPluginControllers.swift").read_text()
    toolbar = (repo / "patches/submodules/TelegramUI/Components/Chat/ChatTextInputPanelNode/Sources/AorusInputToolbar.swift").read_text()
    assert "rightBarButtonItems = [export, clear]" in controllers
    assert '"Plugins_Console.log", from: self, anchor: navigationItem.rightBarButtonItems?.first' in controllers
    assert "Image(systemName:" not in toolbar
    assert 'private var aorusCodeToolbarIcon:' in toolbar and 'private var aorusTranslateToolbarIcon:' in toolbar
    assert "samplingQueue.async" in declaration(hud, "private func updateSnapshot()")
    assert "samplingToken += 1" in declaration(hud, "private func discardHUDWindow()")
    from verify_aorus_branding import drawn_own_icon_names
    with tempfile.TemporaryDirectory(prefix="aorus-icon-routes-") as directory:
        tree = Path(directory)
        panel = tree / "submodules/TelegramUI/Components/Chat/ChatTextInputPanelNode/Sources"
        panel.mkdir(parents=True)
        helper = panel / "AorusToolbarIcon.swift"
        helper_source = (repo / "patches/submodules/TelegramUI/Components/Chat/ChatTextInputPanelNode/Sources/AorusToolbarIcon.swift").read_text()
        helper.write_text(helper_source)
        toolbar_file = panel / "AorusInputToolbar.swift"
        toolbar_file.write_text(toolbar)
        renderer_file = tree / "submodules/Display/Source/AorusPluginIconValues.swift"
        renderer_file.parent.mkdir(parents=True)
        renderer_source = (repo / "patches/submodules/Display/Source/AorusPluginIconValues.swift").read_text()
        renderer_file.write_text(renderer_source)
        (panel / "Dictation.swift").write_text('AorusPluginIconValues.symbol("waveform", pointSize: 20, named: "AorusGram/Input/Dictation")')
        core_icons = (repo / "AorusGram/Sources/Features/Plugins/AorusPluginIcons.swift").read_text()
        import re
        expected = set(re.findall(r'"(AorusGram/Input/[^"\n]+)"', core_icons))
        assert expected <= drawn_own_icon_names(tree), "every input icon reaches the renderer"
        helper.write_text(helper_source.replace('return AorusPluginIconValues.symbol(name,', 'return UIImage(systemName: name,'))
        assert "AorusGram/Input/Formatting/bold" not in drawn_own_icon_names(tree), "bypassing the renderer is detected"
        helper.write_text(helper_source.replace('aorusToolbarSymbolImage(name, size: size, weight: weight)', 'otherImage(name)'))
        assert "AorusGram/Input/Formatting/bold" not in drawn_own_icon_names(tree), "disconnected SwiftUI image helper is detected"
        helper.unlink()
        assert "AorusGram/Input/Formatting/bold" not in drawn_own_icon_names(tree), "missing injected helper is detected"
        helper.write_text(helper_source)
        toolbar_file.write_text(toolbar.replace("AorusToolbarSymbol(name: systemName)", "Image(systemName: systemName)"))
        assert "AorusGram/Input/Formatting/bold" not in drawn_own_icon_names(tree), "format buttons bypassing the helper are detected"
        toolbar_file.write_text(toolbar)
        renderer_file.write_text(renderer_source.replace("guard let image = own(original, named: name)", "guard let image = original"))
        assert "AorusGram/Input/Dictation" not in drawn_own_icon_names(tree), "named symbols bypassing own are detected"
        renderer_file.write_text(renderer_source)
        assert expected <= drawn_own_icon_names(tree), "restored routes pass"
    print("Input icon routes passed: 7 integration assertions", flush=True)
    with tempfile.TemporaryDirectory(prefix="aorus-client-lifecycle-") as directory:
        work = Path(directory)
        check_license_refresh(repo, args.swiftc, work)
        check_integrity_launch_evidence(repo, args.swiftc, work)
        launch = work / "Telegram/Telegram-iOS/Base.lproj/LaunchScreen.xib"
        launch.parent.mkdir(parents=True)
        for colour in ['<color key="backgroundColor" systemColor="systemBackgroundColor"/>', '<color key="backgroundColor" red="0.95" green="0.95" blue="0.96" alpha="1"/>']:
            launch.write_text('<document><device appearance="light"/><objects><view>' + colour + '</view></objects></document>')
            branding.patch_launch_screen(work)
            root = ET.parse(launch).getroot()
            value = root.find("./objects/view/color").attrib
            assert value == {"key": "backgroundColor", "systemColor": "systemBackgroundColor"}, value
            assert root.find("./resources/systemColor[@name='systemBackgroundColor']") is not None
            first = launch.read_bytes(); branding.patch_launch_screen(work); assert launch.read_bytes() == first
        delegate = work / "submodules/TelegramUI/Sources/AppDelegate.swift"
        delegate.parent.mkdir(parents=True)
        delegate.write_text('''        if let traitCollection = window.rootViewController?.traitCollection {
            hostView.containerView.backgroundColor = UIColor.white
        }
        self.window = window
        self.nativeWindow = window
        
        hostView.containerView.layer.addSublayer(MetalEngine.shared.rootLayer)
        guard let appGroupUrl = maybeAppGroupUrl else {
            self.mainWindow?.presentNative(UIAlertController(title: nil, message: "Error 2", preferredStyle: .alert))
            return true
        }
        self.mainWindow?.hostView.containerView.backgroundColor = presentationData.theme.chatList.backgroundColor
''')
        branding.patch_app_delegate_launch_fixes(work)
        value = delegate.read_text()
        assert "UIColor { $0.userInterfaceStyle == .dark ? .black : .white }" in value
        assert "window.backgroundColor = aorusLaunchColor" in value and "hostView.containerView.backgroundColor = aorusLaunchColor" in value
        assert "UIColor.white" not in value and "self.window?.makeKeyAndVisible()" in value
        assert "presentationData.theme.chatList.backgroundColor" in value
        assert value.count("AorusgramGroupFallback") == 1 and "Error 2" not in value
        branding.patch_app_delegate_launch_fixes(work); assert delegate.read_text() == value
        print("Launch colours and console/toolbar integration passed", flush=True)
        methods = "\n".join(declaration(runtime, marker) for marker in ["private struct PreparedAutostart", "public func reloadAutostart(", "private func applyAutostart("])
        source = work / "Reload.swift"
        hud_methods = "\n".join(declaration(hud, marker).replace("private func", "func", 1) for marker in ["private func updateSnapshot()", "private func discardHUDWindow()"])
        source.write_text(RELOAD_TEST.replace("__METHODS__", methods).replace("__HUD_METHODS__", hud_methods))
        executable = work / "reload-tests"
        subprocess.run([args.swiftc, "-module-cache-path", str(work / "cache"), str(source), "-o", str(executable)], check=True)
        subprocess.run([str(executable)], check=True, timeout=30)
        start = voice.index("struct AorusDictationTranscript {")
        end = voice.index("\npublic final class AorusVoiceSession", start)
        transcript = voice[start:end]
        network_bytes = declaration(core_hud, "private struct NetworkBytes").replace("private struct", "struct", 1)
        source.write_text("import Foundation\n" + transcript + "\n" + network_bytes + "\n" + VOICE_AND_NETWORK_TEST)
        subprocess.run([args.swiftc, "-module-cache-path", str(work / "cache"), str(source), "-o", str(executable)], check=True)
        subprocess.run([str(executable)], check=True, timeout=30)
        if platform.system() == "Darwin":
            for implementation in [hud, core_hud]:
                source.write_text(MACH_TEST.replace("__METHOD__", declaration(implementation, "private func processCPUPercent()" ).replace("private func", "func", 1)))
                subprocess.run([args.swiftc, "-module-cache-path", str(work / "cache"), str(source), "-o", str(executable)], check=True)
                subprocess.run([str(executable)], check=True, timeout=60)
        else:
            print("Mach sampler requires macOS; executed by the iOS workflow", flush=True)


if __name__ == "__main__":
    main()
