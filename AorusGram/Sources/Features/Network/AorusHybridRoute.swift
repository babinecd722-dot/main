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
    /// Telegram stays fail-open on its own route rather than on a closed loopback port.
    case unavailable
}

/// Coordinates ATunnel lifecycle at app start, on toggle changes, and on network transitions.
///
/// The invariant that matters: `tunnelIsRequired` (`required`) is true ONLY while a proven
/// local inbound actually exists (`mode == .tunnel`). While ATunnel is connecting (`.escalating`)
/// or when every endpoint is temporarily down (`.unavailable`), `required` is false so Telegram
/// is never stranded on a closed loopback port; the moment a server passes end-to-end preflight
/// and publishes its live local SOCKS5 port, `mode` moves to `.tunnel` and all MTProto traffic,
/// mini-app WebViews, and calls route through ATunnel.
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

    /// The single input Telegram's MTProto override and call proxy take from this class:
    /// true ONLY once a local inbound has been proven end to end.
    var tunnelIsRequired: Bool {
        return self.mode == .tunnel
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
        if self.mode == .unavailable || self.mode == .unknown {
            self.setMode(.escalating, reason: "provisioning_active")
        }
    }

    /// A local inbound is up and proven end to end. This is the only path to `required: true`.
    func tunnelDidActivate() {
        self.setMode(.tunnel, reason: "endpoint_published")
    }

    /// Every signed endpoint failed. The retry ladder keeps running, and Telegram is released
    /// from the closed loopback port in the meantime.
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
        // During initial cold-start escalation (`.unknown` -> `.escalating`), do not overwrite the
        // process-bound requirement to `false` before the first bring-up resolves — otherwise
        // Telegram opens a direct MTProto session on the user's real IP before ATunnel connects.
        if !(previous == .unknown && next == .escalating) {
            AorusRealityManager.shared.routeModeDidChange()
        }
        DispatchQueue.main.async {
            NotificationCenter.default.post(name: Self.didChangeNotification, object: nil)
        }
    }

    // MARK: - Preferences

    private func startObservingPreferences() {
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
        self.setMode(.escalating, reason: "bypass_enabled")
        self.evaluate(reason: "bypass_enabled", force: true)
    }
}
