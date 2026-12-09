import Foundation
import UIKit
import AppBundle
import Display
import os

// Root-level subscription gate.
//
// ENFORCEMENT MODEL:
//  - Production CI requires a provisioned key. A malformed local build fails closed
//    for protected features instead of silently becoming an unlocked client.
//  - The SERVER is the source of truth. The user reaches the chat list only on an
//    active verdict (trial_active / paid_active).
//  - Offline grace (per spec §12): a cached active license whose active_until has not
//    passed is honoured while offline. Cached-expired → locked. No usable cache and
//    no network → a connection-error lock screen (NOT free access).
//
// LOCK MECHANISM (root-swap-equivalent): a dedicated opaque UIWindow above
// everything. While visible it covers and intercepts all input, so nothing behind it
// (chat list, search, deeplink target, back/swipe) is reachable.
final class LicenseGate {
    static let shared = LicenseGate()
    private static let diagnosticLog = Logger(subsystem: "com.aorusgram", category: "subscription")
    private init() {}

    private enum LockKind: Equatable {
        case none, loading, trial, expired, banned, outdated
        case verification(LicenseCheckFailure)
    }

    private var started = false
    private var lockWindow: UIWindow?
    private var modalWindow: UIWindow?
    private var lockKind: LockKind = .none
    private var telegramUserId: Int64?
    private var bannerShownThisLaunch = false
    private var inFlight = false
    /// When the `/check` in flight left. One that never answers must not block every later
    /// check for the rest of the launch.
    private var inFlightSince: TimeInterval = 0
    private var inFlightGeneration: UInt64 = 0
    private var lastCheckAttempt: (accountId: Int64?, uptime: TimeInterval)?
    /// A check was asked for while another, or a trial request, was on its way: it runs as
    /// soon as that one is done, so the newer question is never simply dropped.
    private var refreshQueued = false
    /// The trial request is on its way; a `/check` waits for it rather than racing it.
    private var bootstrapGeneration: UInt64?
    private var bootstrapInFlight: Bool { bootstrapGeneration != nil }
    /// A defaults change since the lock last swept the feature flags.
    private var defaultsChangedSinceSweep = true
    private var defaultsObserver: NSObjectProtocol?
    private var appliedFeatureAccess: Bool?
    /// Which round of licence traffic is current.
    ///
    /// `inFlight` only stopped a second `refresh()`; it did nothing about the five other
    /// places that write a verdict. A `/check` that left before an activation and arrived
    /// after it was a correctly signed answer to its own older question — and it put the
    /// pre-activation `expired` back, locking a user who had just paid. Every write now
    /// carries the generation it was asked in, and anything from an older one is dropped.
    /// Activation and bootstrap move the generation on. A change of account does not: one
    /// licence covers every account in the client, so the answer still on its way is still
    /// the client's verdict, and the check with the new id is queued behind it.
    private static var licenseGeneration: UInt64 = 0
    /// Starts a new round and returns its number.
    static func beginLicenseGeneration() -> UInt64 {
        licenseGeneration &+= 1
        return licenseGeneration
    }
    /// Whether a verdict asked for in `generation` is still the current answer.
    static func licenseGenerationIsCurrent(_ generation: UInt64) -> Bool {
        return generation == licenseGeneration
    }
    private var lockSweepTimer: Timer?
    /// Fires at the second the current licence stops being valid. See `armExpiryTimer`.
    private var expiryTimer: Timer?
    // When the lock is temporarily hidden so the user can reach the bot to buy, this
    // forces a re-check (and re-lock if still not active) on the next foreground.
    private var pendingRelock = false
    /// The user asked for the trial with no Telegram account signed in yet.
    ///
    /// The trial is the ACCOUNT's, not the installation's. A trial started before sign-in
    /// reached the server with no `telegram_user_id`, so all it could be tied to was the
    /// device hash -- and that is anchored on a keychain item scoped to the signing team
    /// and on the bundle id. Re-signing the app, or changing its bundle id, gave a "new
    /// device" and a fresh trial. So the lock now steps aside for Telegram's own sign-in
    /// (with every AorusGram feature still off), and the trial is requested the moment the
    /// first account id arrives, with that id in the request.
    private var trialAwaitsAccount = false

    // Binding hook: called once the Telegram account id is known (published from
    // AppDelegate after login). De-duped so a re-publish of the same id never
    // triggers a redundant /license/check.
    func setTelegramUserId(_ id: Int64?) {
        guard let id = id, id != 0 else { return }
        guard id != telegramUserId else { return }
        telegramUserId = id
        // Persist so check/bootstrap/activate keep sending the real id across launches. One
        // licence covers every account in the client, so the verdict itself stays.
        LicenseStore.shared.setTelegramUserId(id)
        if trialAwaitsAccount {
            // Signed in from the trial screen: cover the chat list at once and ask for the
            // trial with the account it belongs to.
            trialAwaitsAccount = false
            startTrial(telegramUserId: id, from: nil)
            return
        }
        // A check already on its way is answered first; this one, with the new id, follows it
        // instead of being dropped (`refresh` queues it).
        if started { refresh() }
    }

    private var launchEntitlementsPrepared = false

    /// Loads and verifies the Keychain license snapshot at the very beginning of launch, before
    /// `AppDelegate` reads interface flags (`AorusMaxInterface`, `AorusOldInterface`, `AorusInterfaceV2Run`).
    /// Does not start network traffic, proxy cores, or lock windows yet (`start()` does that later).
    func prepareLaunchEntitlements() {
        guard !launchEntitlementsPrepared else { return }
        launchEntitlementsPrepared = true
        guard LicenseKeyProvider.isProvisioned,
              AorusBuildKeyProvider.isProvisioned,
              AorusEnvGuard.enforceAtGate(), AorusLicenseAccess.isDeviceEligible else {
            UserDefaults.standard.set(true, forKey: "a7f3d9e1-4b82-4c60-9a15-6f8e2d7c1b04")
            aorusInvalidateInterfaceEntitlementCache()
            return
        }
        LicenseStore.shared.load()
        if telegramUserId == nil { telegramUserId = LicenseStore.shared.telegramUserId }
        let initialStatus = LicenseStore.shared.effectiveOfflineStatus()
        let ud = UserDefaults.standard
        if initialStatus.allowsAppAccess {
            ud.set(false, forKey: "a7f3d9e1-4b82-4c60-9a15-6f8e2d7c1b04")
            if let backup = ud.dictionary(forKey: LicenseGate.lockBackupKey) {
                for (k, v) in backup { if let b = v as? Bool { ud.set(b, forKey: k) } }
                ud.removeObject(forKey: LicenseGate.lockBackupKey)
            }
            normalizeRestoredInterfaceFlags(in: ud)
        } else {
            ud.set(true, forKey: "a7f3d9e1-4b82-4c60-9a15-6f8e2d7c1b04")
        }
        ud.synchronize()
        aorusInvalidateInterfaceEntitlementCache()
    }

    // Entry point — called once from AorusGramBootstrap.setup().
    func start() {
        guard !started else { return }
        started = true
        // The theme turned while a licence window is up -- the system appearance, or the night
        // theme at its hour. Each screen redraws itself; the windows and the bars above them
        // are the gate's.
        NotificationCenter.default.addObserver(
            forName: AorusAppearanceRecord.changedNotification, object: nil, queue: .main
        ) { [weak self] _ in
            self?.applyAppearanceToWindows()
        }
        guard LicenseKeyProvider.isProvisioned, AorusBuildKeyProvider.isProvisioned else {
            setFeatureAccess(active: false)
            DispatchQueue.main.async { [weak self] in self?.showVerificationFailure(.configuration) }
            return
        }
        guard AorusEnvGuard.enforceAtGate(), AorusLicenseAccess.isDeviceEligible else {
            setFeatureAccess(active: false)
            DispatchQueue.main.async { [weak self] in self?.showVerificationFailure(.integrity) }
            return
        }
        if !launchEntitlementsPrepared {
            LicenseStore.shared.load()
        }
        if telegramUserId == nil { telegramUserId = LicenseStore.shared.telegramUserId }
        let initialStatus = LicenseStore.shared.effectiveOfflineStatus()
        setFeatureAccess(active: initialStatus.allowsAppAccess)

        NotificationCenter.default.addObserver(self, selector: #selector(didBecomeActive),
                                               name: UIApplication.didBecomeActiveNotification, object: nil)
        // Launched before the device was first unlocked (a push, a background fetch), the
        // keychain could not be read: the licence is unknown, not absent. It is read the
        // moment the device is unlocked, without waiting for the next launch.
        NotificationCenter.default.addObserver(self, selector: #selector(protectedDataDidBecomeAvailable),
                                               name: UIApplication.protectedDataDidBecomeAvailableNotification, object: nil)
        // The offline clock's floor is kept as the app leaves, so a restart while it is away
        // costs only the time after that.
        NotificationCenter.default.addObserver(self, selector: #selector(didEnterBackground),
                                               name: UIApplication.didEnterBackgroundNotification, object: nil)
        for name in [Notification.Name("aorusgram.environmentCompromised"), .aorusMetricSignal] {
            NotificationCenter.default.addObserver(forName: name, object: nil, queue: nil) { [weak self] _ in
                DispatchQueue.main.async { self?.enforceRuntimeIntegrity() }
            }
        }

        // Any signed License endpoint may revoke this build, including activation.
        // Centralizing the transition prevents one UI flow from overlooking 426.
        NotificationCenter.default.addObserver(
            forName: NSNotification.Name("aorusgram.clientOutdated"), object: nil, queue: .main
        ) { [weak self] note in
            guard let self,
                  let response = note.userInfo?["response"] as? LicenseResponse,
                  response.status == .clientOutdated else { return }
            _ = Self.beginLicenseGeneration()
            LicenseStore.shared.save(response: response, telegramUserId: self.telegramUserId)
            self.showOutdated()
        }

        // Key activation deep link (aorusgram://activate?key=…), routed from AppDelegate.
        NotificationCenter.default.addObserver(
            forName: NSNotification.Name("aorusgram.activateKeyDeepLink"), object: nil, queue: .main
        ) { [weak self] note in
            if let key = note.userInfo?["key"] as? String, !key.isEmpty {
                self?.presentActivateConfirm(key: key)
            }
        }

        // "Subscription" button in AorusGram settings opens the management screen.
        NotificationCenter.default.addObserver(
            forName: NSNotification.Name("aorusgram.openSubscriptionManagement"), object: nil, queue: .main
        ) { [weak self] _ in
            self?.openSubscription()
        }

        // Defer so the app's scene/window exists before we draw the overlay.
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            guard !self.enforceRuntimeIntegrity() else { return }
            let cached = initialStatus
            if cached.allowsAppAccess {
                // Valid offline grace — let the app through; confirm with the server.
            } else if cached.isLocked {
                if cached == .clientOutdated {
                    self.showOutdated()
                } else {
                    self.showExpired(banned: cached == .banned)
                }
            } else {
                // Unknown / not_started — cover with a splash until the first verdict.
                self.showLoading()
            }
            self.refresh(automatic: true)
        }
    }

    @objc private func didEnterBackground() {
        guard started else { return }
        LicenseStore.shared.recordElapsedFloor()
    }

    @objc private func protectedDataDidBecomeAvailable() {
        guard started else { return }
        AorusSessionCounter.shared.protectedDataDidBecomeAvailable()
        guard !enforceRuntimeIntegrity() else { return }
        reconsiderAfterUnlock()
    }

    /// The stored verdict could not be read before; now that it can, the gate decides on it
    /// and asks the server. Returns whether it did.
    @discardableResult
    private func reconsiderAfterUnlock() -> Bool {
        guard LicenseStore.shared.recoverAfterUnlock() else { return false }
        if telegramUserId == nil { telegramUserId = LicenseStore.shared.telegramUserId }
        let status = LicenseStore.shared.effectiveOfflineStatus()
        if status.allowsAppAccess {
            hideLock()
        } else if status.isLocked {
            _ = enforceLocalExpiry()
        }
        refresh(automatic: true)
        return true
    }

    @objc private func didBecomeActive() {
        guard started else { return }
        guard !enforceRuntimeIntegrity() else { return }
        if reconsiderAfterUnlock() { return }
        LicenseStore.shared.recordElapsedFloor()
        // The licence can simply have run out while the app was away, and asking the
        // network is throttled to once every half hour. Nothing checked the date itself,
        // so a subscription that expired twenty minutes ago left the client open with
        // every paid feature on until something else happened to move the gate.
        let needsVerdict = enforceLocalExpiry()
        if needsVerdict || pendingRelock || lockWindow != nil
            || LicenseStore.shared.needsRecheck(interval: SubscriptionConfig.recheckInterval) {
            refresh(automatic: true)
        }
    }

    /// Close the client the moment the stored licence stops being valid, without waiting
    /// for the network.
    ///
    /// `effectiveOfflineStatus()` is the same authority `hideLock` consults, so this can
    /// only ever agree with it. What it adds is a MOMENT at which the question is asked:
    /// on returning to the app, and on a timer armed for the exact second the current
    /// licence runs out. Before this the only periodic timer ran after the lock was
    /// already up, so an expiry that happened with the app open was not noticed at all.
    private func enforceLocalExpiry() -> Bool {
        guard started else { return false }
        let cached = LicenseStore.shared.effectiveOfflineStatus()
        guard !cached.allowsAppAccess else {
            armExpiryTimer()
            return false
        }
        setFeatureAccess(active: false)
        switch cached {
        case .networkError:
            showUnconfirmedSubscription()
        case .clientOutdated:
            showOutdated()
        case .banned:
            showExpired(banned: true)
        case .notStarted:
            // Never had a verdict: the first one is on its way, so do not accuse the user
            // of an expiry that has not been established.
            break
        default:
            showExpired(banned: false)
        }
        return true
    }

    /// Fire once at the second the current licence stops being valid.
    private func armExpiryTimer() {
        expiryTimer?.invalidate()
        expiryTimer = nil
        guard let deadline = LicenseStore.shared.secondsUntilOfflineExpiry() else { return }
        // A second past it, so the check runs on the far side of the boundary rather than
        // on it, and never sooner than a second so a stale clock cannot spin the timer.
        // Built and added to the common modes rather than `scheduledTimer`, so it still
        // fires while a list is being dragged — the licence does not pause because the
        // user is scrolling.
        let timer = Timer(timeInterval: max(1.0, deadline + 1.0), repeats: false) { [weak self] _ in
            if let self, self.enforceLocalExpiry() {
                self.refresh(automatic: true)
            }
        }
        RunLoop.main.add(timer, forMode: .common)
        expiryTimer = timer
    }

    // MARK: - Resolution

    @discardableResult
    private func enforceRuntimeIntegrity() -> Bool {
        guard LicenseKeyProvider.isProvisioned, AorusBuildKeyProvider.isProvisioned else {
            showVerificationFailure(.configuration)
            return true
        }
        guard !AorusLicenseAccess.isDeviceEligible else { return false }
        if lockKind != .verification(.integrity) {
            _ = Self.beginLicenseGeneration()
            showVerificationFailure(.integrity)
        }
        return true
    }

    private func refresh(automatic: Bool = false) {
        guard started else { return }
        guard !enforceRuntimeIntegrity() else { return }
        let now = ProcessInfo.processInfo.systemUptime
        // A check that has been on its way for longer than any request may take is given up
        // on: its generation is passed below, so a late answer is dropped.
        if inFlight, now - inFlightSince > SubscriptionConfig.requestWatchdog {
            inFlight = false
            if Self.licenseGenerationIsCurrent(inFlightGeneration) {
                _ = Self.beginLicenseGeneration()
            }
        }
        if automatic {
            guard !inFlight, !bootstrapInFlight else { return }
            if let lastCheckAttempt, lastCheckAttempt.accountId == telegramUserId,
               now - lastCheckAttempt.uptime < SubscriptionConfig.automaticRetryInterval {
                return
            }
        }
        if inFlight, Self.licenseGenerationIsCurrent(inFlightGeneration),
           let lastCheckAttempt, lastCheckAttempt.accountId == telegramUserId {
            return
        }
        guard !inFlight, !bootstrapInFlight else {
            refreshQueued = true
            return
        }
        // Under a stand-in identity the server would be asked about another device, and
        // could answer that this one has no licence. Wait for the device to be unlocked.
        guard DeviceFingerprint.isIdentityAvailable else {
            applyCheckFailure(.deviceIdentity)
            return
        }
        refreshQueued = false
        let uid = telegramUserId
        let generation = Self.beginLicenseGeneration()
        inFlight = true
        inFlightSince = now
        lastCheckAttempt = (uid, now)
        inFlightGeneration = generation
        LicenseAPIClient.shared.check(telegramUserId: uid) { [weak self] result in
            DispatchQueue.main.async {
                guard let self = self else { return }
                // The slot is this check's only while no later one has taken it over.
                if self.inFlightGeneration == generation { self.inFlight = false }
                defer { self.runQueuedRefresh() }
                // An answer to a question that has since been superseded — by an
                // activation or a bootstrap — is not the current verdict, however correctly
                // it is signed.
                guard Self.licenseGenerationIsCurrent(generation) else { return }
                switch result {
                case .success(let response):
                    // A verdict the store refuses to remember is one this screen must not
                    // act on either: an unreadable 2xx and an "active" with no usable dates
                    // are protocol failures, not the server revoking anything.
                    guard LicenseStore.isStorableVerdict(response) else {
                        self.applyCheckFailure(.service)
                        return
                    }
                    LicenseStore.shared.save(response: response, telegramUserId: self.telegramUserId ?? uid)
                    self.apply(status: response.status)
                case .failure(let error):
                    self.applyCheckFailure(error.checkFailure)
                }
            }
        }
    }

    /// After an answer arrives: the check asked for meanwhile goes out now. A superseded
    /// answer frees the slot too, since the check it belonged to is over.
    private func runQueuedRefresh() {
        guard refreshQueued, !inFlight, !bootstrapInFlight else { return }
        refresh()
    }

    /// An activation the server granted, checked before anything says it worked.
    ///
    /// Activation used to save whatever came back and report success: an "active" with no
    /// usable dates was refused by the store, the lock stayed, and the screen said "Done".
    /// Now the verdict must be one the store keeps and must actually open the client; only
    /// then is it reported as a success. The licence is the client's, whichever account was
    /// signed in when the key was entered.
    static func acceptActivation(_ response: LicenseResponse, telegramUserId uid: Int64?) -> Bool {
        guard response.status.allowsAppAccess, LicenseStore.isStorableVerdict(response) else { return false }
        _ = beginLicenseGeneration()
        // Written to the keychain now, or kept in memory and written at the next chance.
        LicenseStore.shared.save(response: response, telegramUserId: shared.telegramUserId ?? uid)
        return AorusLicenseAccess.canUnlock
    }

    // The license just became active. Start the embedded REALITY core immediately;
    // its loopback SOCKS endpoint is hot-applied by TelegramCore without relaunching.
    private func upgradeSystemProxy() {
        AorusRealityManager.shared.startIfAuthorized()
    }

    private func apply(status: LicenseStatus) {
        pendingRelock = false   // the server just gave a definitive verdict
        switch status {
        case .trialActive, .paidActive:
            // Do not cover the login UI with a second readiness screen. The system
            // proxy patch is already fail-closed on its reserved loopback endpoint
            // until AorusRealityManager publishes the live process-bound port.
            hideLock()
            upgradeSystemProxy()
            maybeShowEntryBanner(status: status)
        case .notStarted:
            // Sign-in for the trial is under way: the welcome screen must not come back over
            // Telegram's own sign-in screens.
            if trialAwaitsAccount && telegramUserId == nil { return }
            showTrialWelcome()
        case .expired:
            showExpired(banned: false)
        case .banned:
            showExpired(banned: true)
        case .clientOutdated:
            showOutdated()
        case .networkError:
            applyCheckFailure(.service)
        }
    }

    private func applyCheckFailure(_ failure: LicenseCheckFailure) {
        pendingRelock = false
        if failure == .integrity || failure == .configuration {
            showVerificationFailure(failure)
            return
        }
        let cached = LicenseStore.shared.effectiveOfflineStatus()
        switch cached {
        case .trialActive, .paidActive:
            // Honour valid offline grace without a visual launch wait. Telegram's
            // network layer still cannot fall through to a direct connection.
            hideLock()
        case .expired, .banned:
            showExpired(banned: cached == .banned)
        case .clientOutdated:
            showOutdated()
        default:
            // Nothing granted and nothing known, while the user signs in for the trial: the
            // sign-in screens stay; the trial request itself reports its own failure.
            if trialAwaitsAccount && telegramUserId == nil { return }
            showVerificationFailure(failure)
        }
    }

    // MARK: - Lock screens

    private func showLoading() {
        guard lockKind != .loading else { return }
        lockKind = .loading
        setLockRoot(SubscriptionLoadingController())
    }

    private func showTrialWelcome() {
        setFeatureAccess(active: false)
        let needsAccount = telegramUserId == nil
        if lockKind == .trial, let current = (lockWindow?.rootViewController as? UINavigationController)?.viewControllers.first as? TrialWelcomeController, current.needsAccount == needsAccount {
            return
        }
        lockKind = .trial
        let vc = TrialWelcomeController()
        vc.needsAccount = needsAccount
        vc.onActivateTrial = { [weak self, weak vc] in
            guard let self = self else { return }
            guard let uid = self.telegramUserId else {
                self.revealSignInForTrial()
                return
            }
            self.startTrial(telegramUserId: uid, from: vc)
        }
        vc.onHaveKey = { [weak self] in self?.pushActivateKeyInLock() }
        setLockRoot(vc)
    }

    /// Ask the server for the trial of this Telegram account. From the welcome screen its
    /// button spins; on arriving from sign-in the loading screen covers the app instead.
    private func startTrial(telegramUserId uid: Int64, from vc: TrialWelcomeController?) {
        guard !bootstrapInFlight, !enforceRuntimeIntegrity() else { return }
        // A `/check` already on its way was asked without this request in mind; one asked
        // while this is on its way waits for it (`refresh`).
        let generation = Self.beginLicenseGeneration()
        bootstrapGeneration = generation
        let fromSignIn = vc == nil
        if let vc {
            vc.setLoading(true)
        } else {
            setFeatureAccess(active: false)
            showLoading()
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + SubscriptionConfig.requestWatchdog) { [weak self, weak vc] in
            guard let self, self.bootstrapGeneration == generation else { return }
            self.bootstrapGeneration = nil
            vc?.setLoading(false)
            if Self.licenseGenerationIsCurrent(generation) {
                _ = Self.beginLicenseGeneration()
                if fromSignIn { self.showTrialWelcome() }
                self.presentAlert(SubL10n.errActivateRetry)
            }
            self.runQueuedRefresh()
        }
        LicenseAPIClient.shared.bootstrap(telegramUserId: uid) { [weak self, weak vc] result in
            DispatchQueue.main.async {
                guard let self, self.bootstrapGeneration == generation else { return }
                self.bootstrapGeneration = nil
                vc?.setLoading(false)
                defer { self.runQueuedRefresh() }
                // Superseded by an activation while on its way.
                guard Self.licenseGenerationIsCurrent(generation) else { return }
                switch result {
                case .success(let response):
                    guard LicenseStore.isStorableVerdict(response) else {
                        if fromSignIn { self.showTrialWelcome() }
                        self.presentAlert(SubL10n.errActivateRetry)
                        return
                    }
                    _ = Self.beginLicenseGeneration()
                    LicenseStore.shared.save(response: response, telegramUserId: self.telegramUserId ?? uid)
                    if response.status.allowsAppAccess {
                        self.bannerShownThisLaunch = true
                        self.hideLock()
                        self.upgradeSystemProxy()
                        self.showToast(SubL10n.toastTrialActivated)
                    } else {
                        self.apply(status: response.status)
                    }
                case .failure(let error):
                    // From sign-in the loading screen is up: put the welcome back under the alert.
                    if fromSignIn { self.showTrialWelcome() }
                    self.presentAlert(self.message(for: error))
                }
            }
        }
    }

    /// The trial needs an account: let the user reach Telegram's sign-in. Only the cover
    /// goes -- the feature kill-switch stays engaged, so what is reachable is the sign-in
    /// flow and the plain client it leads to, which the first account id covers again
    /// (`setTelegramUserId`) before anything can be done in it.
    private func revealSignInForTrial() {
        trialAwaitsAccount = true
        setFeatureAccess(active: false)
        lockKind = .none
        guard let window = lockWindow else { return }
        window.isHidden = true
        window.rootViewController = nil
        lockWindow = nil
    }

    private func showExpired(banned: Bool) {
        setFeatureAccess(active: false)
        let kind: LockKind = banned ? .banned : .expired
        guard lockKind != kind else { return }
        lockKind = kind
        let vc = SubscriptionExpiredController()
        if banned {
            vc.titleTextOverride = SubL10n.bannedTitle
            vc.bodyTextOverride = SubL10n.bannedBody
            vc.hidePriceCard = true
            vc.hideFootnote = true
        } else {
            vc.onBuy = { [weak self] in self?.openPurchaseBotFromLock() }
            vc.onEnterKey = { [weak self] in self?.pushActivateKeyInLock() }
        }
        setLockRoot(vc)
    }

    private func showVerificationFailure(_ failure: LicenseCheckFailure) {
        setFeatureAccess(active: false)
        guard lockKind != .verification(failure) else { return }
        lockKind = .verification(failure)
        if failure == .integrity {
            let currentDetection = AorusSessionMetrics.metricFlag
            let recordedThreshold = AorusSessionCounter.shared.isTripped
            Self.diagnosticLog.notice("Local integrity denied (current detection: \(currentDetection, privacy: .public), recorded threshold: \(recordedThreshold, privacy: .public))")
        }
        let vc = SubscriptionExpiredController()
        vc.titleTextOverride = failure == .connection ? SubL10n.noConnTitle : SubL10n.verificationTitle
        vc.bodyTextOverride = SubL10n.verificationMessage(failure)
        if failure != .configuration && failure != .integrity {
            vc.primaryTitleOverride = SubL10n.retry
            vc.onBuy = { [weak self] in
                guard let self, !self.reconsiderAfterUnlock() else { return }
                self.refresh(automatic: failure == .rateLimited)
            }
            if failure == .connection || failure == .service {
                vc.onEnterKey = { [weak self] in self?.pushActivateKeyInLock() }
            }
        }
        vc.hidePriceCard = true
        vc.hideFootnote = true
        setLockRoot(vc)
    }

    private func showUnconfirmedSubscription() {
        if case .verification = lockKind { return }
        showVerificationFailure(.service)
    }

    private func showOutdated() {
        setFeatureAccess(active: false)
        guard lockKind != .outdated else { return }
        lockKind = .outdated
        let vc = ClientOutdatedController()
        vc.onUpdate = { [weak self] in self?.pushUpdateDownloader() }
        vc.onChannel = { [weak self] in self?.openOfficialChannelFromLock() }
        setLockRoot(vc)
    }

    private func pushUpdateDownloader() {
        guard let nav = lockWindow?.rootViewController as? UINavigationController else { return }
        let controller = AorusUpdateDownloadController()
        controller.onReleaseChannel = { [weak self] in self?.openOfficialChannelFromLock() }
        nav.pushViewController(controller, animated: true)
    }

    private func openOfficialChannelFromLock() {
        guard let link = URL(string: SubscriptionConfig.officialChannelLink) else { return }
        UIApplication.shared.open(link)
    }

    private func pushActivateKeyInLock() {
        guard let nav = lockWindow?.rootViewController as? UINavigationController else { return }
        let vc = ActivateKeyController()
        vc.telegramUserId = telegramUserId
        vc.onActivated = { [weak self] _ in
            self?.bannerShownThisLaunch = true
            self?.hideLock()
            self?.upgradeSystemProxy()
            self?.showToast(SubL10n.toastSubActivated)
        }
        nav.pushViewController(vc, animated: true)
    }

    // MARK: - Lock window plumbing

    private func setLockRoot(_ controller: UIViewController) {
        dismissModal()
        ensureWindow()
        if let nav = lockWindow?.rootViewController as? UINavigationController {
            nav.setViewControllers([controller], animated: false)
        } else {
            lockWindow?.rootViewController = makeNav(controller)
        }
        lockWindow?.makeKeyAndVisible()
    }

    private func ensureWindow() {
        if lockWindow != nil { return }
        let window: UIWindow
        if let scene = activeScene() {
            window = UIWindow(windowScene: scene)
        } else {
            window = UIWindow(frame: UIScreen.main.bounds)
        }
        window.windowLevel = UIWindow.Level(rawValue: UIWindow.Level.alert.rawValue + 1)
        window.backgroundColor = SubscriptionStyle.background
        window.overrideUserInterfaceStyle = SubscriptionStyle.interfaceStyle
        lockWindow = window
    }

    private func hideLock() {
        // DEFENSE IN DEPTH — the single authority for lifting the cover.
        //
        // The lock lifts on ONE condition: the signed, device-bound license snapshot
        // says access is allowed. Every legitimate caller (a trial/paid verdict, a key
        // activation) has already written that snapshot to LicenseStore before reaching
        // here, so this never blocks a real unlock. What it does block is every OTHER
        // caller: a UI path that lifts the lock to show the purchase bot, a future edit
        // that forgets the invariant, a replayed notification. None of them can drop the
        // cover or re-enable the client, because none of them can forge the HMAC-signed
        // snapshot. This is why "tap Buy" could never again reveal a working Telegram.
        guard AorusLicenseAccess.canUnlock else {
            // Not actually licensed — keep the cover exactly as it is and make sure the
            // feature kill-switch stays engaged, in case a caller expected a grant.
            setFeatureAccess(active: false)
            return
        }
        lockKind = .none
        setFeatureAccess(active: true)   // access granted → re-enable AorusGram features
        BadgeSnapshotService.shared.licenseDidBecomeActive()
        // The grant has an end. Arm the timer for it now, while the deadline is known.
        armExpiryTimer()
        guard let window = lockWindow else { return }
        window.isHidden = true
        window.rootViewController = nil
        lockWindow = nil
    }

    // Authoritative feature kill-switch. The lock window only covers the UI; the
    // background AorusGram features (ghost mode, deleted-message capture, anti-spam,
    // link protection, aorus-code, phone/device spoof, bypass, the proxy, …) read flat
    // `aorusgram_*` UserDefaults flags and would keep running while the subscription is
    // expired. On every verdict we:
    //   - publish `a7f3d9e1-4b82-4c60-9a15-6f8e2d7c1b04` (AorusGramConfig also gates on it), and
    //   - force EVERY `aorusgram_*` boolean flag OFF while locked — not a hand-written
    //     list (which would silently miss features), but every CFBoolean in the
    //     namespace, so current AND future feature toggles are covered with no holes.
    // The real values are backed up first and restored verbatim on unlock, so a
    // returning subscriber loses nothing. The license flag itself and the license
    // cache mirror (`aorusgram_lic*`) are never touched. Fail-open: only ever engaged
    // when the gate actually locks, so an active / offline-grace user is never hit.
    private static let lockBackupKey = "aorusgram_lock_backup_v1"
    private static let subscriptionBannerKey = "aorusgram_subscription_banner"
    private func setFeatureAccess(active: Bool) {
        let locked = !active
        let ud = UserDefaults.standard
        let lockKey = "a7f3d9e1-4b82-4c60-9a15-6f8e2d7c1b04"
        guard appliedFeatureAccess != active || ud.bool(forKey: lockKey) != locked else { return }
        appliedFeatureAccess = active
        ud.set(locked, forKey: lockKey)
        aorusInvalidateInterfaceEntitlementCache()

        if locked {
            startLockSweep()
            AorusProxyManager.shared.licenseDidLock()
            AorusRealityManager.shared.licenseDidLock()
            // Snapshot the real values ONCE (don't overwrite an existing backup — a
            // repeated locked verdict must not capture the already-zeroed state).
            if ud.object(forKey: LicenseGate.lockBackupKey) == nil {
                var backup: [String: Bool] = [:]
                for (k, v) in aorusBooleanFlags(in: ud) {
                    if let n = v as? NSNumber, CFGetTypeID(n) == CFBooleanGetTypeID() {
                        backup[k] = n.boolValue
                    }
                }
                ud.set(backup, forKey: LicenseGate.lockBackupKey)
            }
            // Force every current aorusgram boolean off (idempotent — corrects any
            // drift and covers feature keys created after the original backup).
            for (k, _) in aorusBooleanFlags(in: ud) { ud.set(false, forKey: k) }
        } else {
            stopLockSweep()
            // Restore the real values captured at lock time, then drop the backup.
            if let backup = ud.dictionary(forKey: LicenseGate.lockBackupKey) {
                for (k, v) in backup { if let b = v as? Bool { ud.set(b, forKey: k) } }
                ud.removeObject(forKey: LicenseGate.lockBackupKey)
            }
            normalizeRestoredInterfaceFlags(in: ud)
            AorusRealityManager.shared.startIfAuthorized()
        }
        ud.synchronize()

        // In-memory side effects (Anti-Screenshot, cached manager state, MAX/plugin theme & icon
        // caches) can't be reverted by a raw key write — listeners react on the main thread.
        aorusInvalidateInterfaceEntitlementCache()
        NotificationCenter.default.post(
            name: NSNotification.Name("aorusgram.licenseLockChanged"),
            object: nil, userInfo: ["locked": locked])
        NotificationCenter.default.post(
            name: NSNotification.Name("aorusgram.pluginAppearanceChanged"),
            object: nil)
        NotificationCenter.default.post(
            name: NSNotification.Name("aorusgram.glassLookChanged"),
            object: nil)
    }

    private func normalizeRestoredInterfaceFlags(in ud: UserDefaults) {
        let maxOn = ud.bool(forKey: "aorusgram_max_interface")
        let oldOn = ud.bool(forKey: "aorusgram_old_interface")
        if maxOn {
            ud.set(false, forKey: "aorusgram_old_interface")
            ud.set(false, forKey: "aorusgram_interface_v2")
        } else if oldOn {
            ud.set(false, forKey: "aorusgram_interface_v2")
        }
    }

    private func aorusBooleanFlags(in ud: UserDefaults) -> [(String, Any)] {
        ud.dictionaryRepresentation().filter { key, value in
            guard key.hasPrefix("aorusgram_"),
                  key != "a7f3d9e1-4b82-4c60-9a15-6f8e2d7c1b04",
                  key != LicenseGate.lockBackupKey,
                  key != "aorusgram_feature_glass_ui",
                  !key.hasPrefix("aorusgram_lic") else {
                return false
            }
            guard let n = value as? NSNumber else { return false }
            return CFGetTypeID(n) == CFBooleanGetTypeID()
        }
    }

    private func startLockSweep() {
        guard lockSweepTimer == nil else { return }
        // The flags only need sweeping after something changed them. Walking every default
        // once a second for as long as the lock lasts cost a full read of the store each time
        // and woke the main thread for nothing.
        defaultsChangedSinceSweep = true
        defaultsObserver = NotificationCenter.default.addObserver(
            forName: UserDefaults.didChangeNotification, object: nil, queue: .main
        ) { [weak self] _ in
            self?.defaultsChangedSinceSweep = true
        }
        lockSweepTimer = Timer.scheduledTimer(withTimeInterval: 1.0, repeats: true) { [weak self] _ in
            guard let self else { return }
            let ud = UserDefaults.standard
            guard !AorusLicenseAccess.canUnlock else { return }
            // A view inspector may hide a window without changing entitlement.
            // Restore the cover without disturbing purchase/activation navigation.
            if self.lockKind != .none, let window = self.lockWindow {
                window.alpha = 1.0
                window.isUserInteractionEnabled = true
                if window.isHidden { window.isHidden = false }
            }
            guard self.defaultsChangedSinceSweep else { return }
            self.defaultsChangedSinceSweep = false
            var tampered = false
            if !ud.bool(forKey: "a7f3d9e1-4b82-4c60-9a15-6f8e2d7c1b04") {
                ud.set(true, forKey: "a7f3d9e1-4b82-4c60-9a15-6f8e2d7c1b04")
                tampered = true
            }
            // Never record values written while locked into lockBackupKey — an attacker editing
            // UserDefaults while locked must not seed forged feature/interface flags for restore.
            for (key, _) in self.aorusBooleanFlags(in: ud) {
                // Written only when it is not already off: a write every second of every
                // flag posted a defaults change each time, and everything listening for
                // settings redrew once a second for as long as the lock lasted.
                if ud.bool(forKey: key) {
                    ud.set(false, forKey: key)
                    tampered = true
                }
            }
            if tampered {
                aorusInvalidateInterfaceEntitlementCache()
            }
        }
    }

    private func stopLockSweep() {
        lockSweepTimer?.invalidate()
        lockSweepTimer = nil
        if let defaultsObserver {
            NotificationCenter.default.removeObserver(defaultsObserver)
            self.defaultsObserver = nil
        }
    }

    private func makeNav(_ root: UIViewController) -> UINavigationController {
        let nav = UINavigationController(rootViewController: root)
        nav.overrideUserInterfaceStyle = SubscriptionStyle.interfaceStyle
        nav.navigationBar.tintColor = SubscriptionStyle.accent
        nav.navigationBar.setBackgroundImage(UIImage(), for: .default)
        nav.navigationBar.shadowImage = UIImage()
        nav.navigationBar.isTranslucent = true
        nav.navigationBar.titleTextAttributes = [.foregroundColor: SubscriptionStyle.primaryText]
        nav.view.backgroundColor = SubscriptionStyle.background
        return nav
    }

    /// Both windows and their bars in the look the app is drawn in now.
    private func applyAppearanceToWindows() {
        for window in [lockWindow, modalWindow].compactMap({ $0 }) {
            window.backgroundColor = SubscriptionStyle.background
            window.overrideUserInterfaceStyle = SubscriptionStyle.interfaceStyle
            guard let nav = window.rootViewController as? UINavigationController else { continue }
            nav.overrideUserInterfaceStyle = SubscriptionStyle.interfaceStyle
            nav.navigationBar.titleTextAttributes = [.foregroundColor: SubscriptionStyle.primaryText]
            nav.view.backgroundColor = SubscriptionStyle.background
            nav.setNeedsStatusBarAppearanceUpdate()
        }
    }

    private func activeScene() -> UIWindowScene? {
        let scenes = UIApplication.shared.connectedScenes
        if let active = scenes.first(where: { $0.activationState == .foregroundActive }) as? UIWindowScene {
            return active
        }
        return scenes.compactMap { $0 as? UIWindowScene }.first
    }

    // MARK: - Entry banner (active license)

    private func maybeShowEntryBanner(status: LicenseStatus) {
        guard !bannerShownThisLaunch else { return }
        bannerShownThisLaunch = true
        // This controls only the informational banner shown on launch. License verdicts,
        // activation feedback and the lock screen remain authoritative and unaffected.
        if let enabled = UserDefaults.standard.object(forKey: LicenseGate.subscriptionBannerKey) as? Bool,
           !enabled {
            return
        }
        let duck: SubscriptionDuck
        let title: String
        switch status {
        case .trialActive: duck = .fire;  title = SubL10n.bannerTrialActive
        case .paidActive:  duck = .boost; title = SubL10n.bannerPaidActive
        default: return
        }
        let subtitle = LicenseStore.shared.daysLeft.map { SubL10n.remaining(days: $0) }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.8) { [weak self] in
            SubscriptionBanner.show(duck: duck, title: title, subtitle: subtitle) {
                self?.presentPurchaseModally()
            }
        }
    }

    /// The AorusGram entry and its Subscription row.
    ///
    /// With a licence that opens the client this is the management screen, a sheet that
    /// closes like any other. Without one the client is not to be used: this used to open
    /// the same management sheet -- "Subscription active", over a client whose features were
    /// all off -- with a close button that led straight back into it. What opens now is the
    /// lock the gate shows for that state, which nothing closes but a key or a purchase.
    private func openSubscription() {
        if AorusLicenseAccess.canUnlock {
            if !AorusLicenseAccess.isAllowed { hideLock() }
            presentPurchaseModally()
            return
        }
        dismissModal()
        guard !enforceRuntimeIntegrity() else { return }
        setFeatureAccess(active: false)
        switch LicenseStore.shared.effectiveOfflineStatus() {
        case .clientOutdated:
            showOutdated()
        case .banned:
            showExpired(banned: true)
        case .trialActive, .paidActive:
            // The licence is valid; it is this device the client refuses (an injected
            // library, a debugger). Telling the user the subscription ended would be false.
            showExpired(banned: true)
        case .expired:
            showExpired(banned: false)
        case .notStarted:
            showLoading()
        case .networkError:
            showUnconfirmedSubscription()
        }
        refresh()
    }

    // MARK: - Active-mode purchase/activate (own window over the running app)
    //
    // Presented in a dedicated full-screen window (same proven mechanism as the lock
    // screens) instead of UIViewController.present on Telegram's custom main window,
    // whose rootViewController-based presentation is unreliable — that was why the
    // banner tap appeared to "do nothing".

    private func presentPurchaseModally() {
        let vc = PurchaseController()
        // Active (not locked): close the sheet and open the bot as a normal chat in
        // AorusGram's main chat list (in-app, never the browser).
        vc.onBuy = { [weak self] in
            self?.dismissModal()
            self?.openPurchaseBotViaScheme()
        }
        vc.onHaveKey = { [weak self] in self?.pushActivateKeyInModal() }
        vc.navigationItem.leftBarButtonItem = UIBarButtonItem(
            barButtonSystemItem: .close, target: self, action: #selector(dismissModalAction))
        setModalRoot(vc)
    }

    private func makeActivateController() -> ActivateKeyController {
        let vc = ActivateKeyController()
        vc.telegramUserId = telegramUserId
        vc.onActivated = { [weak self] _ in
            self?.dismissModal()
            self?.pendingRelock = false
            self?.bannerShownThisLaunch = true
            self?.hideLock()                       // no-op if not locked
            self?.upgradeSystemProxy()
            self?.showToast(SubL10n.toastSubActivated)
        }
        return vc
    }

    // MARK: - Activation confirmation (deep link)

    private func presentActivateConfirm(key: String) {
        let vc = ActivateConfirmController(key: key)
        vc.telegramUserId = telegramUserId
        vc.onActivated = { [weak self] in
            self?.dismissModal()
            self?.pendingRelock = false
            self?.bannerShownThisLaunch = true
            self?.hideLock()
            self?.upgradeSystemProxy()
            self?.showToast(SubL10n.toastSubActivated)
        }
        vc.onClose = { [weak self] in
            self?.dismissModal()
            self?.relockIfNeeded()
        }
        vc.onEnterKeyManually = { [weak self] in
            self?.pushActivateKeyInModal(asRoot: true)
        }
        vc.navigationItem.leftBarButtonItem = UIBarButtonItem(
            barButtonSystemItem: .close, target: self, action: #selector(dismissModalAction))
        setModalRoot(vc)
    }

    // MARK: - Locked purchase

    private func openPurchaseBotFromLock() {
        guard let link = URL(string: SubscriptionConfig.purchaseBotLink) else { return }
        pendingRelock = true
        UIApplication.shared.open(link)
    }

    private func relockIfNeeded() {
        guard pendingRelock else { return }
        pendingRelock = false
        let cached = LicenseStore.shared.effectiveOfflineStatus()
        if !cached.allowsAppAccess {
            showExpired(banned: cached == .banned)
        }
        refresh()
    }

    private func pushActivateKeyInModal(asRoot: Bool = false) {
        let vc = makeActivateController()
        if !asRoot, let nav = modalWindow?.rootViewController as? UINavigationController {
            nav.pushViewController(vc, animated: true)
        } else {
            vc.navigationItem.leftBarButtonItem = UIBarButtonItem(
                barButtonSystemItem: .close, target: self, action: #selector(dismissModalAction))
            setModalRoot(vc)
        }
    }

    private func setModalRoot(_ controller: UIViewController) {
        // Animate only the first appearance of the modal window (e.g. the
        // "Subscription" button opening the management screen). Subsequent root
        // swaps inside an already-visible window are left instant — nav-level
        // pushes handle their own animation.
        let firstShow = (modalWindow == nil)
        ensureModalWindow()
        modalWindow?.rootViewController = makeNav(controller)
        modalWindow?.makeKeyAndVisible()

        guard firstShow, let rootView = modalWindow?.rootViewController?.view else { return }
        rootView.alpha = 0
        rootView.transform = CGAffineTransform(translationX: 0, y: 36)
        UIView.animate(withDuration: 0.5, delay: 0, usingSpringWithDamping: 0.85,
                       initialSpringVelocity: 0.5, options: [.allowUserInteraction]) {
            rootView.alpha = 1
            rootView.transform = .identity
        }
    }

    private func ensureModalWindow() {
        if modalWindow != nil { return }
        let window: UIWindow
        if let scene = activeScene() {
            window = UIWindow(windowScene: scene)
        } else {
            window = UIWindow(frame: UIScreen.main.bounds)
        }
        window.windowLevel = UIWindow.Level(rawValue: UIWindow.Level.alert.rawValue + 1)
        window.backgroundColor = SubscriptionStyle.background
        window.overrideUserInterfaceStyle = SubscriptionStyle.interfaceStyle
        modalWindow = window
    }

    @objc private func dismissModalAction() {
        dismissModal()
        relockIfNeeded()   // no-op unless the lock was lifted for a purchase
    }

    private func dismissModal() {
        guard let window = modalWindow else { return }
        window.isHidden = true
        window.rootViewController = nil
        modalWindow = nil
    }

    private func showToast(_ text: String) {
        SubscriptionBanner.toast(duck: .boost, text: text)
    }

    private func presentAlert(_ message: String) {
        let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "OK", style: .default))
        let presenter = modalWindow?.rootViewController ?? lockWindow?.rootViewController
        var top = presenter
        while let p = top?.presentedViewController { top = p }
        top?.present(alert, animated: true)
    }

    // MARK: - Purchase bot (opened IN-APP, never the browser)

    // AppDelegate (which holds the Telegram context) resolves the bot with Telegram's
    // own internal resolver (openExternalUrl, forceExternal: false), so it never
    // escapes to Safari. Two modes:
    //   - inMainNav == true  → open as a normal chat in the main navigation (active user)
    //   - inMainNav == false → present above the lock window so the bot is the only
    //     reachable screen while the subscription is expired
    private func openPurchaseBot(inMainNav: Bool) {
        guard inMainNav, AorusLicenseAccess.isAllowed else { return }
        NotificationCenter.default.post(
            name: NSNotification.Name("aorusgram.openPurchaseBotInApp"),
            object: nil,
            userInfo: [
                "url": SubscriptionConfig.purchaseBotLink,
                "mainNav": NSNumber(value: inMainNav),
            ])
    }

    // Active flow: open the bot through the app's own aorusgram:// deep link so it
    // resolves inside AorusGram's main chat list. If the scheme can't be opened, fall
    // back to the in-app resolver (openExternalUrl) — never the browser.
    private func openPurchaseBotViaScheme() {
        guard let url = URL(string: SubscriptionConfig.purchaseBotScheme) else {
            openPurchaseBot(inMainNav: true); return
        }
        UIApplication.shared.open(url, options: [:]) { [weak self] success in
            if !success { self?.openPurchaseBot(inMainNav: true) }
        }
    }

    private func message(for error: LicenseError) -> String {
        switch error {
        case .http, .decode, .server: return SubL10n.errActivateRetry
        default: return SubL10n.verificationMessage(error.checkFailure)
        }
    }
}
