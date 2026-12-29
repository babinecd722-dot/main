import Foundation
import Network

/// Which route this process has decided to carry MTProto and calls over.
public enum AorusRouteMode: String, Equatable {
    /// Nothing has been decided yet in this process.
    case unknown
    /// Direct route without ATunnel (kept for state compatibility; ATunnel active mode escalates directly).
    case direct
    /// ATunnel is enabled; the signed profile and endpoint verification are on their way.
    case escalating
    /// A local inbound is up and proven end to end, and MTProto + calls are pinned to it.
    case tunnel
    /// ATunnel is off, unauthorized, or no ATunnel server could be brought up.
    case unavailable
}

/// Coordinates ATunnel lifecycle at app start, on toggle changes, and on network transitions.
///
/// The user's authorized selection controls routing even during startup, retries and outages.
/// Mode describes readiness only. Until verification publishes a port, Telegram must wait.
///
/// When "Технология ATunnel" (`bypassEnabled`) is ON, ATunnel always brings up and maintains
/// the tunnel (even if plain TCP to Telegram port 443 succeeds, because DPI networks commonly
/// allow TCP SYN/ACK while throttling MTProto or blocking UDP calls). When OFF, the core is
/// stood down completely and the client behaves like stock Telegram.
public final class AorusHybridRoute {
    public static let shared = AorusHybridRoute()

    /// Posted on the main queue after the mode changes.
    public static let didChangeNotification = Notification.Name("aorusgram_hybrid_route_changed")

    /// Repeated path or bootstrap callbacks within a short window share the same bring-up.
    private let evaluationCooldown: TimeInterval = 5.0

    private let stateQueue = DispatchQueue(label: "com.aorusgram.route", qos: .userInitiated)
    private let lock = NSLock()
    private var currentMode: AorusRouteMode = .unknown
    private var lastEvaluationAt: TimeInterval = 0
    private var preferencesObserver: NSObjectProtocol?

    private init() {}

    public var mode: AorusRouteMode {
        self.lock.lock()
        defer { self.lock.unlock() }
        return self.currentMode
    }

    /// What callers read when asking whether ATunnel or direct has an established route.
    public var isRouteEstablished: Bool {
        switch self.mode {
        case .direct, .tunnel:
            return true
        case .unknown, .escalating, .unavailable:
            return false
        }
    }

    /// Losing a bridge must never grant permission to open a direct session.
    var tunnelIsRequired: Bool {
        return AorusRealityManager.shared.tunnelIsAuthorized
    }

    /// Whether provisioning and endpoint bring-up may run.
    var allowsTunnelBringUp: Bool {
        guard AorusConnectionPreferences.shared.bypassEnabled,
              !AorusUserVPNStore.shared.isActive else {
            return false
        }
        return true
    }

    // MARK: - Decision points

    /// Entry point for app start, preference toggles, and network changes.
    public func evaluate(reason: String, force: Bool = false) {
        self.stateQueue.async { [weak self] in
            self?.beginEvaluation(reason: reason, force: force)
        }
    }

    /// Called after a real physical network change (`NWPathMonitor` settled).
    func networkDidChange() {
        self.evaluate(reason: "network_changed", force: true)
    }

    /// Called by the MTProto watchdog if traffic stalls while not yet on `.tunnel`.
    func directRouteDidStall() {
        AorusRealityManager.shared.recordProxyEvent(
            stage: "route_direct_stalled",
            errorCode: "mtproto_unhealthy_on_direct"
        )
        self.evaluate(reason: "direct_stalled", force: true)
    }

    /// A provisioning fetch or retry started while ATunnel is enabled: show connecting
    /// instead of remaining stuck on `.unavailable` during an active fetch.
    func tunnelDidBeginBringUp() {
        guard self.allowsTunnelBringUp, AorusRealityManager.shared.tunnelIsAuthorized else { return }
        if !AorusRealityManager.shared.isReadyForAuthorizedTraffic {
            self.setMode(.escalating, reason: "provisioning_active")
        }
    }

    /// A local inbound is up and proven end to end.
    func tunnelDidActivate() {
        self.setMode(.tunnel, reason: "endpoint_published")
    }

    /// No live port while the retry ladder runs. Keep the authorized route pinned.
    func tunnelDidExhaustEndpoints() {
        switch self.mode {
        case .escalating, .tunnel, .unknown:
            self.setMode(.unavailable, reason: "all_endpoints_failed")
        case .direct, .unavailable:
            break
        }
    }

    /// The core was stopped; there is no live tunnel to point Telegram at.
    func tunnelDidStandDown() {
        guard self.mode != .direct else { return }
        self.setMode(.unavailable, reason: "core_stopped")
    }

    /// The tunnel is off for reasons outside the route decision — license lock, or the user
    /// turning "Технология ATunnel" off.
    func standDown(reason: String) {
        self.setMode(.unavailable, reason: reason)
    }

    // MARK: - Evaluation

    private func beginEvaluation(reason: String, force: Bool) {
        self.startObservingPreferences()
        // If the user's own imported VPN owns the core, ATunnel stays out of the way.
        guard !AorusUserVPNStore.shared.isActive else {
            return
        }
        guard AorusConnectionPreferences.shared.bypassEnabled else {
            self.setMode(.unavailable, reason: "bypass_disabled")
            AorusRealityManager.shared.standDownForDirectRoute()
            return
        }
        guard AorusRealityManager.shared.tunnelIsAuthorized else {
            self.setMode(.unavailable, reason: "tunnel_not_authorized")
            return
        }

        let now = Date().timeIntervalSince1970
        let tunnelReady = AorusRealityManager.shared.isReadyForAuthorizedTraffic
        self.lock.lock()
        let current = self.currentMode
        let withinCooldown = !force && (now - self.lastEvaluationAt < self.evaluationCooldown)
        // Redundant bootstrap / license recheck calls must never disturb an already healthy tunnel.
        if current == .tunnel,
           tunnelReady,
           reason != "network_changed" && reason != "user_bypass_toggle" && reason != "diagnostics_refresh" && reason != "direct_stalled" {
            self.lock.unlock()
            return
        }
        if withinCooldown && (current == .escalating || current == .tunnel) {
            self.lock.unlock()
            return
        }
        self.lastEvaluationAt = now
        self.lock.unlock()

        if current != .tunnel {
            self.setMode(.escalating, reason: reason)
        }
        AorusProxyManager.shared.beginTunnelEscalation(reason: reason)
    }

    private func setMode(_ next: AorusRouteMode, reason: String) {
        self.lock.lock()
        let previous = self.currentMode
        guard previous != next else {
            self.lock.unlock()
            return
        }
        self.currentMode = next
        self.lock.unlock()
        AorusRealityManager.shared.recordProxyEvent(
            stage: "route_mode_changed",
            detail: "mode=\(next.rawValue) reason=\(reason)"
        )
        // Order matters at activation: `publishEndpoint` writes the live port before calling
        // `tunnelDidActivate()`, so an observer woken here always finds a live inbound.
        AorusRealityManager.shared.routeModeDidChange()
        DispatchQueue.main.async {
            NotificationCenter.default.post(name: Self.didChangeNotification, object: nil)
        }
    }

    // MARK: - Preferences

    func startObservingPreferences() {
        self.lock.lock()
        guard self.preferencesObserver == nil else {
            self.lock.unlock()
            return
        }
        let observer = NotificationCenter.default.addObserver(
            forName: AorusConnectionPreferences.didChangeNotification,
            object: nil,
            queue: nil
        ) { [weak self] _ in
            self?.preferencesDidChange()
        }
        self.preferencesObserver = observer
        self.lock.unlock()
    }

    private func preferencesDidChange() {
        guard AorusConnectionPreferences.shared.bypassEnabled else {
            self.standDown(reason: "bypass_disabled")
            AorusProxyManager.shared.bypassDidTurnOff()
            return
        }
        guard !AorusUserVPNStore.shared.isActive else { return }
        // Auto-switch preferences also notify here. Keep an already verified route live.
        guard !AorusRealityManager.shared.isReadyForAuthorizedTraffic else { return }
        AorusRealityManager.shared.routeModeDidChange()
        self.evaluate(reason: "bypass_enabled", force: true)
    }
}
