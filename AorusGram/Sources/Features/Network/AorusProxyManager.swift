import Foundation
import CryptoKit
import Network
import Security

// Runtime REALITY provisioner. The Worker authenticates the build with HMAC,
// the device with a persistent P-256 key, and returns a short-lived profile
// signed by the License API's Ed25519 key. No VLESS credential is stored here.

private struct AorusRealityWorkerResponse: Decodable {
    let schema: Int
    let ttl: TimeInterval
    let realityEnvelope: AorusRealityEnvelope
}

private struct ATunnelDiagData: Codable {
    struct Server: Codable {
        let region: String
        let endpointPriority: Int
        let available: Bool
        let active: Bool
        let latencyMs: Int?
        let jitterMs: Int?
        let lossCount: Int
        /// Control-plane identity (`de_direct`, `fi_via_moscow`, …). The UI names and
        /// flags a card from this and `country`, never from priority or address — both
        /// of those change when routes are re-provisioned, and the card would follow.
        /// Optional so a diagnostics blob written by an older build still decodes.
        let id: String?
        let country: String?
        let routeType: String?
        let via: String?
        /// When the latency was taken, so the UI can tell a fresh reading from a stale one
        /// instead of presenting an old number as current.
        let measuredAt: Double?
    }
    let servers: [Server]
    let callTunnel: Bool
    let updatedAt: Double
    /// True while a profile fetch or endpoint latency sweep is actively running.
    let probing: Bool?
    /// Current ATunnel route mode (`escalating`, `tunnel`, `unavailable`, …).
    let routeMode: String?
    /// Safe internal failure code (never IPs, keys, UUIDs, or URLs) when provisioning or tunnel fails.
    let lastError: String?
}

private struct AorusEndpointProbeMetrics {
    let latency: TimeInterval?
    let jitter: TimeInterval?
    let lossCount: Int
}

public final class AorusProxyManager {
    public static let shared = AorusProxyManager()

    private let apiSession: URLSession
    private let stateQueue = DispatchQueue(label: "com.aorusgram.reality.provision", qos: .utility)
    private let probeQueue = DispatchQueue(label: "com.aorusgram.reality.probe", qos: .utility, attributes: .concurrent)
    private let pathQueue = DispatchQueue(label: "com.aorusgram.reality.path", qos: .utility)
    private let pathMonitor = NWPathMonitor()
    private let lock = NSLock()

    private var profile: AorusRealityProfile?
    private var rankedEndpoints: [AorusRealityEndpoint] = []
    private var statuses: [ATunnelDiagData.Server] = []
    private var activeEndpoint: AorusRealityEndpoint?
    private var lastError: String?
    private var inFlight = false
    private var inFlightStartedAt = Date.distantPast
    private var inFlightPathSignature: String?
    private var pendingCompletions: [(Bool) -> Void] = []
    private var generation: UInt64 = 0
    private var currentTask: URLSessionDataTask?
    private var nextRefreshAt = Date.distantPast
    private var lastSuccessfulFetchAt = Date.distantPast
    private var refreshTimer: DispatchSourceTimer?
    private var provisioningRetryWorkItem: DispatchWorkItem?
    private var provisioningRetryGeneration: UInt64 = 0
    private var provisioningRetryAttempt = 0
    private var lastPathSignature: String?
    private var isPathSatisfied = true
    private var isInBackground = false
    private var isProbing = false
    private var pathSettleWork: DispatchWorkItem?
    private var lastDiagnosticRefresh = Date.distantPast
    private var lastManualDiagnosticRefresh = Date.distantPast
    private var probeGeneration: UInt64 = 0
    private var watchdogTimer: DispatchSourceTimer?
    private var penalizedEndpoints: [String: Date] = [:]
    private var lastFailoverAt = Date.distantPast

    private let keyVersion = "1"
    private let pathSettleDelay: TimeInterval = 1.25
    private let diagnosticCooldown: TimeInterval = 20
    private let manualDiagnosticCooldown: TimeInterval = 15
    private let minForcedFetchInterval: TimeInterval = 10
    private let inFlightCoalesceWindow: TimeInterval = 10
    private let minRefreshFloor: TimeInterval = 30
    private let mtprotoUnhealthyKey = "aorusgram_proxy_unhealthy_since"
    private let mtprotoConnectionStateKey = "aorusgram_vless_connection_state"
    private let lastGoodEndpointKey = "aorusgram_reality_last_good_endpoint"
    private let mtprotoUnhealthyThreshold: TimeInterval = 8
    private let mtprotoStallThreshold: TimeInterval = 15
    private let failoverCooldown: TimeInterval = 20
    private let endpointPenaltyDuration: TimeInterval = 300
    private let watchdogInterval: TimeInterval = 5
    private let provisioningRetryDelays: [TimeInterval] = [3, 8, 15, 30, 60, 120, 180]
    /// How long a latency reading stays meaningful. Past this the UI must say it is
    /// measuring rather than present an old number as current.
    static let latencyTTL: TimeInterval = 90
    /// Consecutive health cycles a challenger has to stay better before a performance
    /// switch. One cycle is a single noisy sample of a shared radio; three in a row is a
    /// property of the path. Hard failure of the current endpoint ignores this entirely.
    private let requiredWinningCycles = 3
    /// Endpoints probed at once. Probes *within* one endpoint stay sequential so later probes
    /// do not ride a path the first one warmed. Different endpoints are distinct hosts and run
    /// concurrently so a sweep takes the length of its slowest endpoint rather than their sum.
    private let maxConcurrentEndpointProbes = 4
    private var challengerStreak: [String: Int] = [:]

    private init() {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 15
        configuration.timeoutIntervalForResource = 20
        configuration.waitsForConnectivity = false
        configuration.httpShouldSetCookies = false
        configuration.httpCookieStorage = nil
        configuration.urlCache = nil
        configuration.requestCachePolicy = .reloadIgnoringLocalCacheData
        apiSession = URLSession(
            configuration: configuration,
            delegate: AorusPinnedSessionDelegate.shared,
            delegateQueue: nil
        )

        NotificationCenter.default.addObserver(
            self,
            selector: #selector(onForceProbeRequest(_:)),
            name: NSNotification.Name("aorusgram_request_probe"),
            object: nil
        )
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(onAppDidEnterBackground),
            name: Notification.Name("UIApplicationDidEnterBackgroundNotification"),
            object: nil
        )
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(onAppWillEnterForeground),
            name: Notification.Name("UIApplicationWillEnterForegroundNotification"),
            object: nil
        )
        pathMonitor.pathUpdateHandler = { [weak self] path in self?.pathDidUpdate(path) }
        pathMonitor.start(queue: pathQueue)
        startWatchdog()
        writeDiagnostics()
    }

    private var licenseAllowsReality: Bool {
        guard AorusConnectionPreferences.shared.bypassEnabled,
              AorusLicenseAccess.isAllowed else {
            return false
        }
        return true
    }

    func licenseDidLock() {
        clearProvisioning(stopTunnel: true)
    }

    func recordTunnelError(_ code: String) {
        lock.lock()
        lastError = code
        lock.unlock()
        writeDiagnostics()
    }

    func realityEndpointDidActivate(_ endpoint: AorusRealityEndpoint) {
        lock.lock()
        let didChangeEndpoint = activeEndpoint != endpoint
        activeEndpoint = endpoint
        lastError = nil
        penalizedEndpoints.removeValue(forKey: endpointKey(endpoint))
        if let index = rankedEndpoints.firstIndex(of: endpoint), index != 0 {
            rankedEndpoints.remove(at: index)
            rankedEndpoints.insert(endpoint, at: 0)
        }
        statuses = statuses.map {
            let isSame = Self.statusMatches($0, endpoint: endpoint)
            return ATunnelDiagData.Server(
                region: $0.region,
                endpointPriority: $0.endpointPriority,
                available: isSame ? true : $0.available,
                active: $0.endpointPriority == endpoint.priority && isSame,
                latencyMs: $0.latencyMs,
                jitterMs: $0.jitterMs,
                lossCount: isSame ? 0 : $0.lossCount,
                id: $0.id,
                country: $0.country,
                routeType: $0.routeType,
                via: $0.via,
                measuredAt: $0.measuredAt
            )
        }
        lock.unlock()
        // Which bridge actually carried traffic, so the next cold start can begin with it
        // instead of waiting for a sweep to say the same thing.
        rememberGoodEndpoint(endpoint)
        if didChangeEndpoint {
            resetMTProtoHealthGracePeriod()
        }
        writeDiagnostics()
    }

    func realityEndpointDidFail(_ endpoint: AorusRealityEndpoint) {
        lock.lock()
        penalizedEndpoints[endpointKey(endpoint)] = Date().addingTimeInterval(endpointPenaltyDuration)
        if activeEndpoint == endpoint {
            activeEndpoint = nil
        }
        if let index = rankedEndpoints.firstIndex(of: endpoint) {
            rankedEndpoints.remove(at: index)
            rankedEndpoints.append(endpoint)
        }
        statuses = statuses.map {
            guard $0.endpointPriority == endpoint.priority else { return $0 }
            guard Self.statusMatches($0, endpoint: endpoint) else { return $0 }
            return ATunnelDiagData.Server(
                region: $0.region,
                endpointPriority: $0.endpointPriority,
                available: false,
                active: false,
                latencyMs: $0.latencyMs,
                jitterMs: $0.jitterMs,
                lossCount: $0.lossCount,
                id: $0.id,
                country: $0.country,
                routeType: $0.routeType,
                via: $0.via,
                measuredAt: $0.measuredAt
            )
        }
        lock.unlock()
        writeDiagnostics()
    }

    public func refresh(force: Bool = false, completion: ((Bool) -> Void)? = nil) {
        guard licenseAllowsReality else {
            clearProvisioning(stopTunnel: true)
            DispatchQueue.main.async { completion?(false) }
            return
        }
        guard AorusHybridRoute.shared.allowsTunnelBringUp else {
            DispatchQueue.main.async { completion?(false) }
            return
        }

        let now = Date()
        let deviceHash = DeviceFingerprint.deviceHash()
        lock.lock()
        let validCachedProfile = profile?.isValid(for: deviceHash) == true ? profile : nil
        if let cached = validCachedProfile {
            let freshEnough = !force && now < nextRefreshAt
            let withinForcedThrottle = force && now.timeIntervalSince(lastSuccessfulFetchAt) < minForcedFetchInterval
            if freshEnough || withinForcedThrottle {
                let endpoints = rankedEndpoints
                lock.unlock()
                AorusRealityManager.shared.profileDidVerify()
                AorusRealityManager.shared.apply(profile: cached, rankedEndpoints: endpoints)
                DispatchQueue.main.async { completion?(true) }
                return
            }
        }
        var supersededTask: URLSessionDataTask?
        if inFlight {
            // Coalesce concurrent callers on the same network path instead of cancelling an
            // already healthy in-flight request (which caused 3-5x startup fetch storms).
            // Only supersede when the network path actually changed or the request stalled.
            let samePath = (inFlightPathSignature == lastPathSignature)
            let stillFresh = now.timeIntervalSince(inFlightStartedAt) < inFlightCoalesceWindow
            if !force || (samePath && stillFresh) {
                if let completion {
                    pendingCompletions.append(completion)
                }
                lock.unlock()
                return
            }
            supersededTask = currentTask
            currentTask = nil
        }
        inFlight = true
        inFlightStartedAt = now
        inFlightPathSignature = lastPathSignature
        isProbing = true
        if let completion {
            pendingCompletions.append(completion)
        }
        generation &+= 1
        let requestGeneration = generation
        lock.unlock()
        // Bumping the generation above already made the old response a no-op.
        supersededTask?.cancel()
        AorusHybridRoute.shared.tunnelDidBeginBringUp()
        writeDiagnostics()

        guard let signedRequest = buildSignedRequest() else {
            lock.lock()
            let reason = lastError ?? "sign_failed"
            lock.unlock()
            AorusRealityManager.shared.recordProxyEvent(
                stage: "provisioning_sign_failed",
                errorCode: reason
            )
            // Keychain can be briefly unavailable while the device is unlocking.
            // Keep the subscribed session fail-closed, and retry with bounded backoff.
            handleFetchFailure(generation: requestGeneration, retryAfter: nil, errorCode: reason, transient: true, completion: nil)
            return
        }

        let task = apiSession.dataTask(with: signedRequest) { [weak self] data, response, error in
            guard let self else { return }
            self.lock.lock()
            let current = self.generation == requestGeneration
            self.lock.unlock()
            guard current else { return }

            guard let http = response as? HTTPURLResponse else {
                let code = (error as? URLError).map { "url_error_\($0.code.rawValue)" } ?? "network_error"
                AorusRealityManager.shared.recordProxyEvent(
                    stage: "provisioning_network_error",
                    errorCode: code
                )
                self.handleFetchFailure(generation: requestGeneration, retryAfter: nil, errorCode: code, transient: true, completion: nil)
                return
            }
            if http.statusCode == 401 || http.statusCode == 403 {
                let code = Self.httpErrorCode(statusCode: http.statusCode, data: data)
                AorusRealityManager.shared.recordProxyEvent(
                    stage: "profile_http",
                    errorCode: code,
                    detail: "status=\(http.statusCode)"
                )
                // An authorization rejection invalidates the current tunnel
                // immediately. Retry only to recover from a stale edge/cache;
                // traffic remains fail-closed and no rejected profile is reused.
                self.handleProvisioningRejection(generation: requestGeneration, errorCode: code, completion: nil)
                return
            }

            AorusRealityManager.shared.recordProxyEvent(
                stage: "profile_http",
                detail: "status=\(http.statusCode)"
            )
            guard http.statusCode == 200 else {
                let code = Self.httpErrorCode(statusCode: http.statusCode, data: data)
                if http.statusCode == 408 || http.statusCode == 429 || (500 ... 599).contains(http.statusCode) {
                    let retryAfter = Self.parseRetryAfter(http) ?? (http.statusCode == 429 ? 60 : nil)
                    self.handleFetchFailure(generation: requestGeneration, retryAfter: retryAfter, errorCode: code, transient: true, completion: nil)
                } else {
                    // Unknown client errors must not become a permanent closed-port
                    // state. Discard all tunnel material, then retry from scratch.
                    self.handleProvisioningRejection(generation: requestGeneration, errorCode: code, completion: nil)
                }
                return
            }

            // Never accept malformed control-plane data. A still-valid, previously
            // signed profile may run only until its own signed expiry; otherwise the
            // client stays fail-closed and retries provisioning with bounded backoff.
            guard let data, data.count <= 70_000,
                  let worker = try? JSONDecoder().decode(AorusRealityWorkerResponse.self, from: data),
                  worker.schema == 2,
                  (1 ... 3600).contains(worker.ttl) else {
                AorusRealityManager.shared.recordProxyEvent(
                    stage: "profile_decode_failed",
                    errorCode: "worker_response_invalid"
                )
                self.handleFetchFailure(generation: requestGeneration, retryAfter: nil, errorCode: "worker_response_invalid", transient: false, completion: nil)
                return
            }

            let deviceHash = DeviceFingerprint.deviceHash()
            let decodedProfile: AorusRealityProfile?
            var decodeErrorCode: String?
            switch AorusRealityEnvelopeVerifier.decodeResult(
                worker.realityEnvelope,
                expectedDeviceHash: deviceHash
            ) {
            case let .success(verified):
                decodedProfile = verified
            case let .failure(reason):
                decodeErrorCode = reason
                AorusRealityManager.shared.recordProxyEvent(
                    stage: "profile_decode_failed",
                    errorCode: reason
                )
                decodedProfile = AorusRealityEnvelopeVerifier.decode(
                    worker.realityEnvelope,
                    expectedDeviceHash: deviceHash
                )
            }
            guard let profile = decodedProfile else {
                self.handleFetchFailure(generation: requestGeneration, retryAfter: nil, errorCode: decodeErrorCode ?? "profile_decode_failed", transient: false, completion: nil)
                return
            }

            guard self.licenseAllowsReality else {
                self.clearProvisioning(stopTunnel: true)
                self.finish(generation: requestGeneration, success: false, completion: nil)
                return
            }

            AorusRealityManager.shared.profileDidVerify()
            AorusRealityManager.shared.recordProxyEvent(
                stage: "profile_decoded",
                detail: "endpoints=\(profile.endpoints.count) valid=\(profile.validEndpoints.count)"
            )
            // Start on a provisional order and measure afterwards. Ranking is a measurement,
            // and a measurement costs time — a second on a clean network, several when one
            // bridge is quietly blocked — and for all of it Telegram has no route at all.
            // The order below is the one the control plane signed, with the bridge that last
            // worked on this device in front, so the sweep becomes an improvement rather than
            // a precondition.
            let provisional = self.provisionalOrder(profile.validEndpoints)
            let provisionalCards = self.provisionalStatuses(provisional)
            self.lock.lock()
            let stillCurrent = self.generation == requestGeneration
            if stillCurrent {
                let completedAt = Date()
                self.profile = profile
                self.rankedEndpoints = provisional
                self.statuses = provisionalCards
                self.lastError = nil
                if let currentActive = self.activeEndpoint, !provisional.contains(currentActive) {
                    self.activeEndpoint = nil
                }
                self.lastSuccessfulFetchAt = completedAt
                let remaining = max(1, TimeInterval(profile.expiresAt) - completedAt.timeIntervalSince1970)
                let delay: TimeInterval
                if remaining > 45 {
                    delay = max(self.minRefreshFloor, min(worker.ttl, remaining - 15))
                } else {
                    delay = max(5, min(worker.ttl, remaining - 2))
                }
                self.nextRefreshAt = completedAt.addingTimeInterval(delay)
                self.provisioningRetryGeneration &+= 1
                self.provisioningRetryAttempt = 0
                self.isProbing = true
            }
            let retry = stillCurrent ? self.provisioningRetryWorkItem : nil
            if stillCurrent { self.provisioningRetryWorkItem = nil }
            self.lock.unlock()
            guard stillCurrent else { return }

            retry?.cancel()
            self.scheduleRefresh()
            self.writeDiagnostics()
            AorusRealityManager.shared.recordProxyEvent(
                stage: "provisional_order",
                endpointId: provisional.first?.stableId,
                detail: "endpoints=\(provisional.count)"
            )
            AorusRealityManager.shared.apply(profile: profile, rankedEndpoints: provisional)
            self.finish(generation: requestGeneration, success: true, completion: nil)

            // Now that there is a route, measure every endpoint and refine the order.
            self.rankEndpoints(profile.validEndpoints, defendActive: false) { ranked, statuses, _ in
                guard self.licenseAllowsReality else {
                    self.clearProvisioning(stopTunnel: true)
                    return
                }
                self.lock.lock()
                let unchanged = self.generation == requestGeneration && self.profile == profile
                if unchanged {
                    self.rankedEndpoints = ranked
                    self.statuses = statuses
                    self.isProbing = false
                }
                self.lock.unlock()
                guard unchanged else { return }

                self.writeDiagnostics()
                AorusRealityManager.shared.apply(profile: profile, rankedEndpoints: ranked)
            }
        }
        lock.lock()
        // A newer refresh may have begun while this request was being built; this one is then
        // not the current task and never goes out.
        guard generation == requestGeneration else {
            lock.unlock()
            return
        }
        currentTask = task
        lock.unlock()
        task.resume()
    }

    /// Whether a callback still belongs to the current refresh. Every side effect of a failure
    /// is decided on this: an old refresh's late failure stopped the tunnel a newer one had just
    /// brought up, and cancelled that newer request with it.
    private func isCurrent(_ requestGeneration: UInt64) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        return generation == requestGeneration
    }

    private func handleFetchFailure(
        generation: UInt64,
        retryAfter: TimeInterval?,
        errorCode: String,
        transient: Bool,
        completion: ((Bool) -> Void)?
    ) {
        guard isCurrent(generation) else {
            finish(generation: generation, success: false, completion: completion)
            return
        }
        lock.lock()
        let usable = profile?.isValid(for: DeviceFingerprint.deviceHash()) == true
        let cachedProfile = profile
        let endpoints = rankedEndpoints
        let isFirstTransientAttempt = transient && !usable && provisioningRetryAttempt == 0 && (retryAfter ?? 0) <= 5
        isProbing = false
        lastError = errorCode
        if usable, let cachedProfile {
            let delayIndex = min(provisioningRetryAttempt, provisioningRetryDelays.count - 1)
            let backoff = max(provisioningRetryDelays[delayIndex], retryAfter ?? 0)
            provisioningRetryAttempt = min(provisioningRetryAttempt + 1, provisioningRetryDelays.count - 1)
            let remaining = max(1, TimeInterval(cachedProfile.expiresAt) - Date().timeIntervalSince1970)
            nextRefreshAt = Date().addingTimeInterval(min(backoff, max(5, remaining)))
        }
        lock.unlock()
        if usable, let cachedProfile {
            writeDiagnostics()
            AorusRealityManager.shared.apply(profile: cachedProfile, rankedEndpoints: endpoints)
            scheduleRefresh()
        } else if clearProvisioning(
            stopTunnel: !isFirstTransientAttempt,
            cancelProvisioningRetry: false,
            onlyIfGeneration: generation,
            preserveError: errorCode
        ) {
            scheduleProvisioningRetry(minDelay: retryAfter)
        }
        finish(generation: generation, success: usable, completion: completion)
    }

    /// Handles an authoritative HTTP rejection without weakening fail-closed.
    /// Existing VLESS material is removed immediately; retries can only restore
    /// connectivity after a new authenticated request and signed profile succeed.
    private func handleProvisioningRejection(generation: UInt64, errorCode: String, completion: ((Bool) -> Void)?) {
        // Only the current refresh's rejection clears anything; the check and the clearing
        // happen under one lock, so a refresh started in between is never torn down.
        if clearProvisioning(stopTunnel: true, cancelProvisioningRetry: false, onlyIfGeneration: generation) {
            recordTunnelError(errorCode)
            if licenseAllowsReality {
                scheduleProvisioningRetry()
            }
        }
        finish(generation: generation, success: false, completion: completion)
    }

    private func finish(generation: UInt64, success: Bool, completion: ((Bool) -> Void)?) {
        lock.lock()
        var callbacks: [(Bool) -> Void] = []
        if self.generation == generation {
            inFlight = false
            currentTask = nil
            callbacks = pendingCompletions
            pendingCompletions.removeAll(keepingCapacity: false)
        }
        lock.unlock()
        if let completion {
            callbacks.append(completion)
        }
        guard !callbacks.isEmpty else { return }
        DispatchQueue.main.async {
            for callback in callbacks {
                callback(success)
            }
        }
    }

    /// Returns false, having done nothing, when `onlyIfGeneration` is given and is no longer
    /// the current refresh.
    @discardableResult
    private func clearProvisioning(
        stopTunnel: Bool,
        cancelProvisioningRetry: Bool = true,
        onlyIfGeneration: UInt64? = nil,
        preserveError: String? = nil
    ) -> Bool {
        lock.lock()
        if let onlyIfGeneration, generation != onlyIfGeneration {
            lock.unlock()
            return false
        }
        generation &+= 1
        let task = currentTask
        currentTask = nil
        inFlight = false
        isProbing = false
        let droppedCompletions = pendingCompletions
        pendingCompletions.removeAll(keepingCapacity: false)
        profile = nil
        rankedEndpoints.removeAll(keepingCapacity: false)
        statuses.removeAll(keepingCapacity: false)
        activeEndpoint = nil
        lastError = preserveError
        penalizedEndpoints.removeAll(keepingCapacity: false)
        lastFailoverAt = .distantPast
        nextRefreshAt = .distantPast
        let timer = refreshTimer
        refreshTimer = nil
        let retry: DispatchWorkItem?
        if cancelProvisioningRetry {
            provisioningRetryGeneration &+= 1
            provisioningRetryAttempt = 0
            retry = provisioningRetryWorkItem
            provisioningRetryWorkItem = nil
        } else {
            retry = nil
        }
        lock.unlock()
        task?.cancel()
        timer?.cancel()
        retry?.cancel()
        if !droppedCompletions.isEmpty {
            DispatchQueue.main.async {
                for callback in droppedCompletions {
                    callback(false)
                }
            }
        }
        UserDefaults.standard.set(0, forKey: mtprotoUnhealthyKey)
        UserDefaults.standard.removeObject(forKey: mtprotoConnectionStateKey)
        writeDiagnostics()
        if stopTunnel { AorusRealityManager.shared.licenseDidLock() }
        return true
    }

    /// A clean install has no VLESS profile on disk by design. If the first signed
    /// provisioning request races network startup, keep the subscribed session
    /// fail-closed and retry with bounded backoff. Every attempt re-evaluates the
    /// verified, device-bound license snapshot; revocation/expiry cancels the loop.
    private func scheduleProvisioningRetry() {
        scheduleProvisioningRetry(minDelay: nil)
    }

    private func scheduleProvisioningRetry(minDelay: TimeInterval?) {
        guard licenseAllowsReality else {
            clearProvisioning(stopTunnel: true)
            return
        }

        lock.lock()
        guard isPathSatisfied, !isInBackground else {
            lock.unlock()
            return
        }
        provisioningRetryGeneration &+= 1
        let retryGeneration = provisioningRetryGeneration
        let delayIndex = min(provisioningRetryAttempt, provisioningRetryDelays.count - 1)
        let delay = max(provisioningRetryDelays[delayIndex], minDelay ?? 0)
        provisioningRetryAttempt = min(provisioningRetryAttempt + 1, provisioningRetryDelays.count - 1)
        let previous = provisioningRetryWorkItem
        let work = DispatchWorkItem { [weak self] in
            guard let self else { return }
            self.lock.lock()
            let current = self.provisioningRetryGeneration == retryGeneration
            if current { self.provisioningRetryWorkItem = nil }
            let canRunNow = self.isPathSatisfied && !self.isInBackground
            self.lock.unlock()
            guard current, canRunNow else { return }
            guard self.licenseAllowsReality else {
                self.clearProvisioning(stopTunnel: true)
                return
            }
            self.refresh(force: true)
        }
        provisioningRetryWorkItem = work
        lock.unlock()

        previous?.cancel()
        stateQueue.asyncAfter(deadline: .now() + delay, execute: work)
    }

    private func setSignFailure(_ code: String) -> URLRequest? {
        lock.lock()
        lastError = code
        lock.unlock()
        return nil
    }

    private func buildSignedRequest() -> URLRequest? {
        guard licenseAllowsReality else { return setSignFailure("sign_auth_disabled") }
        guard DeviceFingerprint.isIdentityAvailable else { return setSignFailure("sign_device_unavailable") }
        guard !AorusSessionMetrics.metricFlag, !AorusSessionCounter.shared.isTripped else {
            return setSignFailure("sign_integrity_blocked")
        }
        guard let url = URL(string: Obf.reveal(Obf.url)) else { return setSignFailure("sign_url_invalid") }
        let clockNow = LicenseClock.now()
        let effectiveNow = (clockNow.isFinite && clockNow > 0 && clockNow < 32_503_680_000)
            ? clockNow
            : Date().timeIntervalSince1970
        let timestamp = String(Int64(effectiveNow))
        let nonce = Self.randomHex(16)
        let device = DeviceFingerprint.deviceHash()
        guard let proof = AorusRealityDeviceIdentity.proof(
            timestamp: timestamp,
            nonce: nonce,
            deviceHash: device
        ) else { return setSignFailure("sign_proof_failed") }

        let message = "\(timestamp)\n\(nonce)\n\(device)\n\(keyVersion)"
        guard let signature = Obf.withRevealedBytes(Obf.k, { keyBytes in
            hmacHex(message: message, keyHexBytes: keyBytes)
        }).flatMap({ $0 }) else { return setSignFailure("sign_hmac_failed") }

        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
        request.httpMethod = "GET"
        request.setValue(Obf.reveal(Obf.ua), forHTTPHeaderField: "User-Agent")
        request.setValue(timestamp, forHTTPHeaderField: "X-Aorus-Ts")
        request.setValue(nonce, forHTTPHeaderField: "X-Aorus-Nonce")
        request.setValue(device, forHTTPHeaderField: "X-Aorus-Device")
        request.setValue(keyVersion, forHTTPHeaderField: "X-Aorus-Kv")
        request.setValue(signature, forHTTPHeaderField: "X-Aorus-Sign")
        request.setValue(proof.publicKey, forHTTPHeaderField: "X-Aorus-Device-Key")
        request.setValue(proof.signature, forHTTPHeaderField: "X-Aorus-Device-Proof")
        return request
    }

    private func rankEndpoints(
        _ endpoints: [AorusRealityEndpoint],
        defendActive: Bool = true,
        completion: @escaping ([AorusRealityEndpoint], [ATunnelDiagData.Server], Bool) -> Void
    ) {
        let group = DispatchGroup()
        let resultsLock = NSLock()
        var metricsByEndpoint: [String: AorusEndpointProbeMetrics] = [:]

        let probeSlots = DispatchSemaphore(value: maxConcurrentEndpointProbes)
        // Every enter() happens before the loop is handed off, otherwise notify could fire
        // against a group nothing has entered yet.
        for _ in endpoints {
            group.enter()
        }
        // Waiting for probe slots runs on our own queue so URLSession delegate threads stay free.
        probeQueue.async {
            for endpoint in endpoints {
                probeSlots.wait()
                self.probeEndpoint(endpoint) { metrics in
                    probeSlots.signal()
                    resultsLock.lock()
                    metricsByEndpoint[self.endpointKey(endpoint)] = metrics
                    resultsLock.unlock()
                    group.leave()
                }
            }
        }

        group.notify(queue: stateQueue) {
            self.lock.lock()
            let now = Date()
            self.penalizedEndpoints = self.penalizedEndpoints.filter { $0.value > now }
            let penalties = self.penalizedEndpoints
            let currentActive = self.activeEndpoint
            self.lock.unlock()
            let sorted = endpoints.sorted { left, right in
                let leftPenalized = penalties[self.endpointKey(left)] != nil
                let rightPenalized = penalties[self.endpointKey(right)] != nil
                if leftPenalized != rightPenalized { return !leftPenalized }
                let leftMetrics = metricsByEndpoint[self.endpointKey(left)]
                let rightMetrics = metricsByEndpoint[self.endpointKey(right)]
                switch (leftMetrics?.latency, rightMetrics?.latency) {
                case (.some, .some):
                    let lhs = self.endpointScore(left, metrics: leftMetrics)
                    let rhs = self.endpointScore(right, metrics: rightMetrics)
                    return lhs == rhs ? left.priority < right.priority : lhs < rhs
                case (.some, .none): return true
                case (.none, .some): return false
                case (.none, .none): return left.priority < right.priority
                }
            }
            // Hysteresis: keep a healthy working endpoint unless a challenger beats it
            // decisively across consecutive cycles. Hard failures ignore hysteresis immediately.
            let ranked: [AorusRealityEndpoint]
            var didSwitchChallenger = false
            if defendActive,
               let current = currentActive,
               let currentMetrics = metricsByEndpoint[self.endpointKey(current)],
               let currentLatency = currentMetrics.latency,
               penalties[self.endpointKey(current)] == nil,
               let challenger = sorted.first, challenger != current,
               let challengerLatency = metricsByEndpoint[self.endpointKey(challenger)]?.latency {
                let absoluteGain = currentLatency - challengerLatency
                let relativeGain = currentLatency > 0 ? absoluteGain / currentLatency : 0
                let gainMs = Int((absoluteGain * 1000).rounded())
                let clearlyBetter = absoluteGain >= 0.020 || relativeGain >= 0.15
                self.lock.lock()
                let streak = clearlyBetter ? (self.challengerStreak[self.endpointKey(challenger)] ?? 0) + 1 : 0
                if !clearlyBetter {
                    self.challengerStreak.removeAll(keepingCapacity: true)
                } else {
                    self.challengerStreak = [self.endpointKey(challenger): streak]
                }
                let needed = self.requiredWinningCycles
                self.lock.unlock()
                if clearlyBetter && streak >= needed {
                    AorusRealityManager.shared.recordProxyEvent(
                        stage: "selection_switched",
                        endpointId: challenger.stableId,
                        detail: "gain=\(gainMs)ms cycles=\(streak)/\(needed)"
                    )
                    self.lock.lock()
                    self.challengerStreak.removeAll(keepingCapacity: true)
                    self.lock.unlock()
                    ranked = sorted
                    didSwitchChallenger = true
                } else {
                    AorusRealityManager.shared.recordProxyEvent(
                        stage: "selection_kept",
                        endpointId: current.stableId,
                        detail: clearlyBetter
                            ? "gain=\(gainMs)ms cycles=\(streak)/\(needed)"
                            : "gain=\(gainMs)ms below_threshold"
                    )
                    ranked = [current] + sorted.filter { $0 != current }
                }
            } else {
                // Current endpoint is gone or unmeasurable: no defending, no streak.
                self.lock.lock()
                self.challengerStreak.removeAll(keepingCapacity: true)
                self.lock.unlock()
                ranked = sorted
            }
            let measuredNow = Date().timeIntervalSince1970
            let statuses = endpoints.sorted(by: { $0.priority < $1.priority }).map { endpoint in
                let metrics = metricsByEndpoint[self.endpointKey(endpoint)] ?? AorusEndpointProbeMetrics(
                    latency: nil,
                    jitter: nil,
                    lossCount: 3
                )
                let isPenalized = penalties[self.endpointKey(endpoint)] != nil
                let isActive = (currentActive == endpoint) && !isPenalized
                let reachable = (metrics.latency != nil && !isPenalized) || isActive
                return ATunnelDiagData.Server(
                    region: self.endpointLabel(endpoint),
                    endpointPriority: endpoint.priority,
                    available: reachable,
                    active: isActive,
                    latencyMs: metrics.latency.map { Int(($0 * 1000).rounded()) },
                    jitterMs: metrics.jitter.map { Int(($0 * 1000).rounded()) },
                    lossCount: metrics.lossCount,
                    id: endpoint.id,
                    country: endpoint.country,
                    routeType: endpoint.routeType,
                    via: endpoint.via,
                    measuredAt: measuredNow
                )
            }
            for endpoint in endpoints.sorted(by: { $0.priority < $1.priority }) {
                let available = metricsByEndpoint[self.endpointKey(endpoint)]?.latency != nil
                AorusRealityManager.shared.recordEndpointProbe(
                    priority: endpoint.priority,
                    available: available
                )
            }
            completion(ranked, statuses, didSwitchChallenger)
        }
    }

    /// Fingerprint of an endpoint identity, not the identity itself.
    private func endpointDigest(_ endpoint: AorusRealityEndpoint) -> String {
        let salted = Data("aorus-reality-endpoint-v1\n\(endpoint.stableId)".utf8)
        return SHA256.hash(data: salted).prefix(8).map { String(format: "%02x", $0) }.joined()
    }

    private func rememberGoodEndpoint(_ endpoint: AorusRealityEndpoint) {
        UserDefaults.standard.set(endpointDigest(endpoint), forKey: lastGoodEndpointKey)
    }

    /// The order to try before anything has been measured: penalised bridges last, the one
    /// that last carried traffic on this device first, then the signed priority order.
    private func provisionalOrder(_ endpoints: [AorusRealityEndpoint]) -> [AorusRealityEndpoint] {
        let lastGood = UserDefaults.standard.string(forKey: lastGoodEndpointKey)
        lock.lock()
        let now = Date()
        penalizedEndpoints = penalizedEndpoints.filter { $0.value > now }
        let penalties = penalizedEndpoints
        lock.unlock()
        // Sorted through the offsets because Swift's sort is not stable, and two bridges that
        // tie on every criterion must not swap places from one launch to the next.
        return endpoints.enumerated().sorted { left, right in
            let leftPenalized = penalties[self.endpointKey(left.element)] != nil
            let rightPenalized = penalties[self.endpointKey(right.element)] != nil
            if leftPenalized != rightPenalized { return !leftPenalized }
            if let lastGood {
                let leftKnownGood = self.endpointDigest(left.element) == lastGood
                let rightKnownGood = self.endpointDigest(right.element) == lastGood
                if leftKnownGood != rightKnownGood { return leftKnownGood }
            }
            if left.element.priority != right.element.priority {
                return left.element.priority < right.element.priority
            }
            return left.offset < right.offset
        }.map(\.element)
    }

    /// Cards for an order nothing has measured yet.
    private func provisionalStatuses(_ endpoints: [AorusRealityEndpoint]) -> [ATunnelDiagData.Server] {
        lock.lock()
        let previous = statuses
        let currentActive = activeEndpoint
        lock.unlock()
        return endpoints.sorted(by: { $0.priority < $1.priority }).map { endpoint in
            let known = previous.first { Self.statusMatches($0, endpoint: endpoint) }
            let isActive = currentActive == endpoint
            return ATunnelDiagData.Server(
                region: self.endpointLabel(endpoint),
                endpointPriority: endpoint.priority,
                available: known?.available ?? true,
                active: isActive,
                latencyMs: known?.latencyMs,
                jitterMs: known?.jitterMs,
                lossCount: known?.lossCount ?? 0,
                id: endpoint.id,
                country: endpoint.country,
                routeType: endpoint.routeType,
                via: endpoint.via,
                measuredAt: known?.measuredAt
            )
        }
    }

    /// Measures an endpoint with a warm-up probe followed by timed sequential probes.
    /// A failed probe is recorded as a loss, never as zero.
    private func probeEndpoint(
        _ endpoint: AorusRealityEndpoint,
        sampleCount: Int = 3,
        completion: @escaping (AorusEndpointProbeMetrics) -> Void
    ) {
        var samples: [TimeInterval] = []
        var failures = 0

        func runProbe(_ remaining: Int, isWarmUp: Bool) {
            // Early exit once a majority is arithmetically impossible so dead servers fail fast.
            if !isWarmUp, failures * 2 >= sampleCount {
                self.finishProbe(samples: samples, failures: failures, sampleCount: sampleCount, completion: completion)
                return
            }
            guard remaining > 0 || isWarmUp else {
                self.finishProbe(samples: samples, failures: failures, sampleCount: sampleCount, completion: completion)
                return
            }
            let probeNumber = isWarmUp ? 0 : sampleCount - remaining + 1
            probeLatency(endpoint: endpoint, timeout: 1.5) { latency, family, error in
                AorusRealityManager.shared.recordProxyEvent(
                    stage: "probe",
                    errorCode: error,
                    endpointId: endpoint.stableId,
                    detail: "n=\(probeNumber) warmup=\(isWarmUp) family=\(family) "
                        + (latency.map { "rtt=\(Int(($0 * 1000).rounded()))ms" } ?? "rtt=none")
                )
                if !isWarmUp {
                    if let latency {
                        samples.append(latency)
                    } else {
                        failures += 1
                    }
                }
                // Sequential, so probes never overlap and never share a warmed path.
                self.probeQueue.async {
                    runProbe(isWarmUp ? sampleCount : remaining - 1, isWarmUp: false)
                }
            }
        }
        probeQueue.async { runProbe(sampleCount, isWarmUp: true) }
    }

    /// Median of the successful probes, plus how many were lost.
    private func finishProbe(
        samples: [TimeInterval],
        failures: Int,
        sampleCount: Int,
        completion: @escaping (AorusEndpointProbeMetrics) -> Void
    ) {
        let sorted = samples.sorted()
        guard sorted.count * 2 > sampleCount else {
            AorusRealityManager.shared.recordProxyEvent(
                stage: "probe_unhealthy",
                errorCode: "insufficient_successful_probes",
                detail: "ok=\(sorted.count)/\(sampleCount)"
            )
            completion(AorusEndpointProbeMetrics(latency: nil, jitter: nil, lossCount: max(failures, sampleCount - sorted.count)))
            return
        }
        let median = sorted[sorted.count / 2]
        let jitter = sorted.count > 1 ? (sorted.last ?? median) - (sorted.first ?? median) : 0
        AorusRealityManager.shared.recordProxyEvent(
            stage: "probe_result",
            detail: "median=\(Int((median * 1000).rounded()))ms ok=\(sorted.count)/\(sampleCount)"
        )
        completion(AorusEndpointProbeMetrics(
            latency: median,
            jitter: jitter,
            lossCount: sampleCount - sorted.count
        ))
    }

    private static func addressFamily(of connection: NWConnection) -> String {
        guard case let .hostPort(host, _)? = connection.currentPath?.remoteEndpoint else {
            return "unknown"
        }
        switch host {
        case .ipv4: return "ipv4"
        case .ipv6: return "ipv6"
        case .name: return "name"
        @unknown default: return "unknown"
        }
    }

    private func probeLatency(
        endpoint: AorusRealityEndpoint,
        timeout: TimeInterval,
        completion: @escaping (TimeInterval?, String, String?) -> Void
    ) {
        guard let port = NWEndpoint.Port(rawValue: UInt16(endpoint.port)) else {
            completion(nil, "unknown", "invalid_port")
            return
        }
        let connection = NWConnection(host: NWEndpoint.Host(endpoint.address), port: port, using: .tcp)
        let startedAt = Date()
        let finishLock = NSLock()
        var finished = false
        let finish: (TimeInterval?, String, String?) -> Void = { latency, family, error in
            finishLock.lock()
            guard !finished else { finishLock.unlock(); return }
            finished = true
            finishLock.unlock()
            connection.cancel()
            completion(latency, family, error)
        }
        connection.stateUpdateHandler = { state in
            switch state {
            case .ready:
                finish(Date().timeIntervalSince(startedAt), Self.addressFamily(of: connection), nil)
            case let .failed(error):
                // Errno only: the description can carry the resolved address.
                finish(nil, Self.addressFamily(of: connection), "posix_\(error.errorCode)")
            case .cancelled:
                finish(nil, "unknown", "cancelled")
            default: break
            }
        }
        connection.start(queue: probeQueue)
        probeQueue.asyncAfter(deadline: .now() + timeout) { finish(nil, Self.addressFamily(of: connection), "timeout") }
    }

    private func scheduleRefresh() {
        lock.lock()
        let previous = refreshTimer
        guard !isInBackground, isPathSatisfied else {
            refreshTimer = nil
            lock.unlock()
            previous?.cancel()
            return
        }
        let delay = max(5, nextRefreshAt.timeIntervalSinceNow)
        let timer = DispatchSource.makeTimerSource(queue: stateQueue)
        refreshTimer = timer
        lock.unlock()
        previous?.cancel()
        timer.schedule(deadline: .now() + delay, leeway: .seconds(2))
        timer.setEventHandler { [weak self] in
            guard let self else { return }
            self.lock.lock()
            let canRun = !self.isInBackground && self.isPathSatisfied
            self.lock.unlock()
            guard canRun, self.licenseAllowsReality, AorusHybridRoute.shared.allowsTunnelBringUp else { return }
            AorusRealityManager.shared.recordProxyEvent(stage: "refresh", detail: "reason=ttl")
            self.refresh(force: true)
        }
        timer.resume()
    }

    @objc private func onAppDidEnterBackground() {
        lock.lock()
        isInBackground = true
        let timer = refreshTimer
        refreshTimer = nil
        let retry = provisioningRetryWorkItem
        provisioningRetryWorkItem = nil
        lock.unlock()
        timer?.cancel()
        retry?.cancel()
    }

    @objc private func onAppWillEnterForeground() {
        lock.lock()
        isInBackground = false
        let hasValidProfile = profile?.isValid(for: DeviceFingerprint.deviceHash()) == true
        let needsRefresh = !hasValidProfile || Date() >= nextRefreshAt
        let pathUp = isPathSatisfied
        lock.unlock()
        guard licenseAllowsReality, AorusHybridRoute.shared.allowsTunnelBringUp, pathUp else { return }
        if needsRefresh {
            refresh(force: false)
        } else if !AorusRealityManager.shared.isReadyForAuthorizedTraffic {
            AorusHybridRoute.shared.evaluate(reason: "foreground_recovery", force: true)
            scheduleRefresh()
        } else {
            scheduleRefresh()
        }
    }

    private func pathDidUpdate(_ path: NWPath) {
        let satisfied = path.status == .satisfied
        let signature = [
            satisfied ? "up" : "down",
            path.usesInterfaceType(.wifi) ? "wifi" : "-",
            path.usesInterfaceType(.cellular) ? "cell" : "-",
            path.usesInterfaceType(.other) ? "other" : "-",
            path.availableInterfaces.map(\.name).sorted().joined(separator: ",")
        ].joined(separator: "|")
        lock.lock()
        let isFirstSignature = lastPathSignature == nil
        let changed = lastPathSignature != nil && lastPathSignature != signature
        lastPathSignature = signature
        isPathSatisfied = satisfied
        if changed {
            penalizedEndpoints.removeAll(keepingCapacity: false)
            lastFailoverAt = .distantPast
        }
        let hasRoute = profile?.isValid(for: DeviceFingerprint.deviceHash()) == true
        if satisfied, !hasRoute {
            provisioningRetryAttempt = 0
        }
        let busy = inFlight
        lock.unlock()
        // Never trigger a duplicate network_changed fetch when startup already has a fetch in flight.
        let needsBootstrap = satisfied && !hasRoute && !busy
        guard changed || (isFirstSignature && needsBootstrap) else { return }
        resetMTProtoHealthGracePeriod()

        pathSettleWork?.cancel()
        let work = DispatchWorkItem { [weak self] in
            guard let self, satisfied else { return }
            if !changed {
                self.lock.lock()
                let stillBusy = self.inFlight
                let arrived = self.profile?.isValid(for: DeviceFingerprint.deviceHash()) == true
                self.lock.unlock()
                guard !stillBusy, !arrived else { return }
            }
            AorusHybridRoute.shared.networkDidChange()
        }
        pathSettleWork = work
        pathQueue.asyncAfter(deadline: .now() + pathSettleDelay, execute: work)
    }

    @objc private func onForceProbeRequest(_ note: Notification) {
        let isManual = (note.userInfo?["manual"] as? Bool) == true
        let now = Date()
        lock.lock()
        let busy = inFlight || isProbing
        let cooldown = isManual ? manualDiagnosticCooldown : diagnosticCooldown
        let lastRun = isManual ? lastManualDiagnosticRefresh : lastDiagnosticRefresh
        let allowed = !busy && now.timeIntervalSince(lastRun) >= cooldown
        if allowed {
            if isManual {
                lastManualDiagnosticRefresh = now
                lastDiagnosticRefresh = now
            } else {
                lastDiagnosticRefresh = now
            }
        }
        let hasValidProfile = profile?.isValid(for: DeviceFingerprint.deviceHash()) == true
        let hasStatuses = !statuses.isEmpty
        lock.unlock()
        guard licenseAllowsReality, AorusHybridRoute.shared.allowsTunnelBringUp else {
            writeDiagnostics()
            return
        }
        guard allowed else {
            if !busy {
                writeDiagnostics()
            }
            return
        }
        if !hasValidProfile || !hasStatuses {
            refresh(force: isManual)
        } else {
            reprobeCurrentProfile(reselectEndpoint: false)
        }
    }

    /// Called by the route coordinator when ATunnel is enabled or network changed.
    func beginTunnelEscalation(reason: String) {
        AorusRealityManager.shared.recordProxyEvent(
            stage: "tunnel_escalation_started",
            detail: "reason=\(reason)"
        )
        reprobeCurrentProfile()
    }

    /// "Технология ATunnel" was switched off. Everything of the tunnel goes: the client is stock
    /// Telegram, on the user's own proxy settings, until they say otherwise.
    func bypassDidTurnOff() {
        clearProvisioning(stopTunnel: true)
    }

    /// Re-measures the signed endpoints and hands the result back to the core.
    private func reprobeCurrentProfile(reselectEndpoint: Bool = false) {
        guard licenseAllowsReality else {
            clearProvisioning(stopTunnel: true)
            return
        }
        lock.lock()
        guard let currentProfile = profile,
              currentProfile.isValid(for: DeviceFingerprint.deviceHash()) else {
            lock.unlock()
            // Coalesced fetch: never cancels an already healthy in-flight startup fetch.
            refresh(force: false)
            return
        }
        probeGeneration &+= 1
        let currentProbeGeneration = probeGeneration
        isProbing = true
        lock.unlock()
        writeDiagnostics()

        rankEndpoints(currentProfile.validEndpoints) { [weak self] ranked, statuses, didSwitchChallenger in
            guard let self else { return }
            self.lock.lock()
            let stillCurrent = self.probeGeneration == currentProbeGeneration &&
                self.profile == currentProfile &&
                self.licenseAllowsReality
            if stillCurrent {
                self.rankedEndpoints = ranked
                self.statuses = statuses
                self.isProbing = false
            }
            self.lock.unlock()
            guard stillCurrent else { return }
            self.writeDiagnostics()
            AorusRealityManager.shared.apply(
                profile: currentProfile,
                rankedEndpoints: ranked,
                reselectEndpoint: reselectEndpoint || didSwitchChallenger
            )
        }
    }

    private func startWatchdog() {
        lock.lock()
        guard watchdogTimer == nil else { lock.unlock(); return }
        let timer = DispatchSource.makeTimerSource(queue: stateQueue)
        watchdogTimer = timer
        lock.unlock()
        timer.schedule(deadline: .now() + watchdogInterval, repeating: watchdogInterval, leeway: .seconds(1))
        timer.setEventHandler { [weak self] in self?.watchdogTick() }
        timer.resume()
    }

    /// TCP reachability and a running local Xray core do not prove that REALITY can
    /// carry Telegram traffic. Some filtered networks accept the endpoint's TCP
    /// socket but leave MTProto in `connecting` / `updating` forever without ever
    /// setting Telegram's explicit proxy-issue bit. Treat both a sustained explicit
    /// issue and a sustained handshake stall as endpoint failures.
    private func watchdogTick() {
        guard licenseAllowsReality else { return }
        lock.lock()
        let paused = isInBackground || !isPathSatisfied
        lock.unlock()
        guard !paused else { return }

        let defaults = UserDefaults.standard
        let now = Date()
        let nowTimestamp = now.timeIntervalSince1970
        let explicitUnhealthySince = defaults.double(forKey: mtprotoUnhealthyKey)

        var failureSince: TimeInterval = 0
        var failureThreshold = mtprotoUnhealthyThreshold
        if explicitUnhealthySince > 0 {
            failureSince = explicitUnhealthySince
        }
        if let connection = defaults.dictionary(forKey: mtprotoConnectionStateKey),
           let pid = connection["pid"] as? NSNumber,
           pid.int32Value == ProcessInfo.processInfo.processIdentifier,
           let state = connection["state"] as? String,
           let since = connection["since"] as? NSNumber {
            switch state {
            case "proxy_issue":
                if failureSince == 0 { failureSince = since.doubleValue }
            case "connecting", "updating":
                failureSince = since.doubleValue
                failureThreshold = mtprotoStallThreshold
            default:
                break
            }
        }
        guard failureSince > 0,
              nowTimestamp - failureSince >= failureThreshold else {
            return
        }

        if AorusHybridRoute.shared.mode == .direct {
            resetMTProtoHealthGracePeriod()
            AorusHybridRoute.shared.directRouteDidStall()
            return
        }

        lock.lock()
        guard now.timeIntervalSince(lastFailoverAt) >= failoverCooldown else {
            lock.unlock()
            return
        }
        guard let profile,
              profile.isValid(for: DeviceFingerprint.deviceHash()) else {
            lastFailoverAt = now
            lock.unlock()
            resetMTProtoHealthGracePeriod()
            refresh(force: false)
            return
        }
        let canFailover = profile.validEndpoints.count > 1
            && activeEndpoint != nil
            && AorusConnectionPreferences.shared.autoSwitchEnabled
        if canFailover, let activeEndpoint {
            penalizedEndpoints[endpointKey(activeEndpoint)] = now.addingTimeInterval(endpointPenaltyDuration)
        }
        lastFailoverAt = now
        lock.unlock()

        resetMTProtoHealthGracePeriod()
        guard canFailover else {
            // Single server or auto-switch off: rebuild the local path cleanly so a wedged
            // session recovers instead of staying stuck.
            AorusRealityManager.shared.recordProxyEvent(
                stage: "watchdog_rebuild",
                errorCode: "mtproto_unhealthy",
                detail: "reason=no_alternate"
            )
            if AorusRealityManager.shared.isReadyForAuthorizedTraffic {
                AorusRealityManager.shared.rebuildRoute()
            } else {
                AorusRealityManager.shared.ensureRunning()
            }
            return
        }
        AorusRealityManager.shared.recordProxyEvent(
            stage: "watchdog_failover",
            errorCode: "mtproto_unhealthy",
            detail: "endpoints=\(profile.validEndpoints.count)"
        )
        reprobeCurrentProfile(reselectEndpoint: true)
    }

    private func resetMTProtoHealthGracePeriod() {
        let defaults = UserDefaults.standard
        defaults.set(0, forKey: mtprotoUnhealthyKey)
        guard var connection = defaults.dictionary(forKey: mtprotoConnectionStateKey),
              let pid = connection["pid"] as? NSNumber,
              pid.int32Value == ProcessInfo.processInfo.processIdentifier else {
            return
        }
        let now = Date().timeIntervalSince1970
        connection["since"] = now
        connection["updatedAt"] = now
        defaults.set(connection, forKey: mtprotoConnectionStateKey)
    }

    private func writeDiagnostics() {
        let routeMode = AorusHybridRoute.shared.mode
        let deviceHash = DeviceFingerprint.deviceHash()
        lock.lock()
        let currentStatuses = statuses
        let probingNow = isProbing || inFlight
        let currentError = lastError
        let tunnelEnabled = activeEndpoint != nil &&
            profile?.isValid(for: deviceHash) == true &&
            routeMode == .tunnel
        lock.unlock()
        let diagnostics = ATunnelDiagData(
            servers: currentStatuses,
            callTunnel: tunnelEnabled,
            updatedAt: Date().timeIntervalSince1970,
            probing: probingNow,
            routeMode: routeMode.rawValue,
            lastError: tunnelEnabled ? nil : currentError
        )
        guard let data = try? JSONEncoder().encode(diagnostics),
              let text = String(data: data, encoding: .utf8) else { return }
        UserDefaults.standard.set(text, forKey: "aorusgram_atunnel_status")
        DispatchQueue.main.async {
            NotificationCenter.default.post(
                name: Notification.Name("aorusgram_atunnel_diagnostics_updated"),
                object: nil
            )
        }
    }

    private static func statusMatches(_ server: ATunnelDiagData.Server, endpoint: AorusRealityEndpoint) -> Bool {
        if let serverId = server.id, !serverId.isEmpty,
           let endpointId = endpoint.id, !endpointId.isEmpty {
            return serverId == endpointId
        }
        return server.endpointPriority == endpoint.priority
    }

    private static func httpErrorCode(statusCode: Int, data: Data?) -> String {
        let base = "http_\(statusCode)"
        guard let data, !data.isEmpty, data.count <= 8_192,
              let json = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
            return base
        }
        for key in ["code", "error", "detail", "reason"] {
            guard let raw = json[key] as? String else { continue }
            let slug = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            guard (2 ... 40).contains(slug.count),
                  slug.utf8.allSatisfy({
                    ($0 >= 0x61 && $0 <= 0x7a) || ($0 >= 0x30 && $0 <= 0x39) || $0 == 0x5f || $0 == 0x2d
                  }),
                  slug.utf8.contains(where: { $0 >= 0x61 && $0 <= 0x7a }) else {
                continue
            }
            return "\(base)_\(slug)"
        }
        return base
    }

    private static func parseRetryAfter(_ response: HTTPURLResponse) -> TimeInterval? {
        guard let raw = response.value(forHTTPHeaderField: "Retry-After")?.trimmingCharacters(in: .whitespacesAndNewlines),
              let seconds = TimeInterval(raw), seconds > 0 else {
            return nil
        }
        return min(seconds, 600)
    }

    private func activeEndpointSnapshot() -> AorusRealityEndpoint? {
        lock.lock()
        defer { lock.unlock() }
        return activeEndpoint
    }

    private func endpointKey(_ endpoint: AorusRealityEndpoint) -> String {
        "\(endpoint.address):\(endpoint.port)"
    }

    private func endpointScore(
        _ endpoint: AorusRealityEndpoint,
        metrics: AorusEndpointProbeMetrics?
    ) -> TimeInterval {
        guard let latency = metrics?.latency else { return .greatestFiniteMagnitude }
        let jitter = metrics?.jitter ?? 0
        let lossPenalty = TimeInterval(metrics?.lossCount ?? 3) * 0.5
        let priorityBias = TimeInterval(endpoint.priority) * 0.005
        return latency + jitter + lossPenalty + priorityBias
    }

    private func endpointLabel(_ endpoint: AorusRealityEndpoint) -> String {
        if let region = endpoint.region?.trimmingCharacters(in: .whitespacesAndNewlines), !region.isEmpty {
            return region.uppercased()
        }
        if let country = endpoint.country?.trimmingCharacters(in: .whitespacesAndNewlines), !country.isEmpty {
            return country.uppercased()
        }
        // Priority is a routing preference, not a country. The client can still
        // resolve the ISO prefix of the separately stored endpoint id.
        return "ATunnel \(endpoint.priority)"
    }

    private func hmacHex(message: String, keyHexBytes: [UInt8]) -> String? {
        guard keyHexBytes.count >= 64, keyHexBytes.count.isMultiple(of: 2) else { return nil }
        func nibble(_ byte: UInt8) -> UInt8? {
            switch byte {
            case 48 ... 57: return byte - 48
            case 65 ... 70: return byte - 55
            case 97 ... 102: return byte - 87
            default: return nil
            }
        }
        var raw = [UInt8]()
        raw.reserveCapacity(keyHexBytes.count / 2)
        defer { _ = raw.withUnsafeMutableBytes { $0.initializeMemory(as: UInt8.self, repeating: 0) } }
        for index in stride(from: 0, to: keyHexBytes.count, by: 2) {
            guard let high = nibble(keyHexBytes[index]), let low = nibble(keyHexBytes[index + 1]) else { return nil }
            raw.append((high << 4) | low)
        }
        var keyData = Data(raw)
        defer { _ = keyData.withUnsafeMutableBytes { $0.initializeMemory(as: UInt8.self, repeating: 0) } }
        let mac = HMAC<SHA256>.authenticationCode(for: Data(message.utf8), using: SymmetricKey(data: keyData))
        return mac.map { String(format: "%02x", $0) }.joined()
    }

    private static func randomHex(_ count: Int) -> String {
        var bytes = [UInt8](repeating: 0, count: count)
        guard SecRandomCopyBytes(kSecRandomDefault, count, &bytes) == errSecSuccess else {
            return UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        }
        return bytes.map { String(format: "%02x", $0) }.joined()
    }
}

public extension Notification.Name {
    static let aorusProxyConfigUpdated = Notification.Name("aorusgram_proxy_config_updated")
}

private enum Obf {
    private static let pad: [UInt8] = {
        let s0: [UInt8] = [0x61,0x6f,0x72,0x75,0x73,0x67,0x72,0x61,0x6d,0x3a,0x3a,0x6e]
        let s1: [UInt8] = [0x65,0x74,0x73,0x68,0x69,0x65,0x6c,0x64,0x3a,0x3a,0x76,0x31]
        let s2: [UInt8] = [0x3a,0x3a,0x73,0x68,0x69,0x65,0x6c,0x64,0x2d,0x70,0x61,0x64]
        return Array(SHA256.hash(data: Data(s0 + s1 + s2)))
    }()

    static func reveal(_ bytes: [UInt8]) -> String {
        String(decoding: bytes.indices.map { bytes[$0] ^ pad[$0 % pad.count] }, as: UTF8.self)
    }

    static func withRevealedBytes<Result>(_ bytes: [UInt8], _ body: ([UInt8]) -> Result) -> Result? {
        guard !bytes.isEmpty else { return nil }
        var output = bytes.indices.map { bytes[$0] ^ pad[$0 % pad.count] }
        defer { AorusSecRuntime.zero(&output) }
        return body(output)
    }

    static let k: [UInt8] = [
        /*__AORUS_PROXY_KEY_OBFUSCATED__*/
    ]
    static let url: [UInt8] = [211,201,44,46,187,166,205,62,85,172,132,66,177,58,133,130,177,177,147,204,234,71,96,46,188,77,213,63,242,8,242,192,195,196]
    static let ua: [UInt8] = [250,210,42,43,187,219,144,112,89,243,220,66,224,123,199,215,234,191,174,254,174]
}
