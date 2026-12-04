import Foundation
import UIKit
import QuartzCore
import Darwin
import Display

private struct AorusPerformanceSnapshot {
    var uptimeSeconds: TimeInterval
    var ramMB: Double
    var cpuPercent: Double
    var fps: Int
    var maxFPS: Int
    var batteryPercent: Int?
    var batteryCharging: Bool
    var rxBytesPerSecond: UInt64
    var txBytesPerSecond: UInt64
    var freeDiskBytes: UInt64
    var thermalState: ProcessInfo.ThermalState
}

private struct AorusPerformanceHUDSettings: Equatable {
    var performanceStatsEnabled: Bool
    var performanceShowUptime: Bool
    var performanceShowRAM: Bool
    var performanceShowCPU: Bool
    var performanceShowFPS: Bool
    var performanceShowBattery: Bool
    var performanceShowNetwork: Bool
    var performanceShowDisk: Bool
    var performanceShowThermal: Bool
    var performanceShowGraph: Bool
    var ramAutoClean: Bool
    var ramCleanInterval: Int

    static var current: AorusPerformanceHUDSettings {
        let d = UserDefaults.standard.dictionary(forKey: "aorusgram_settings_v1") ?? [:]
        let licensed = AorusLicenseAccess.isAllowed
        return AorusPerformanceHUDSettings(
            performanceStatsEnabled: licensed && (d["performanceStatsEnabled"] as? Bool ?? false),
            performanceShowUptime: d["performanceShowUptime"] as? Bool ?? true,
            performanceShowRAM: d["performanceShowRAM"] as? Bool ?? true,
            performanceShowCPU: d["performanceShowCPU"] as? Bool ?? true,
            performanceShowFPS: d["performanceShowFPS"] as? Bool ?? true,
            performanceShowBattery: d["performanceShowBattery"] as? Bool ?? true,
            performanceShowNetwork: d["performanceShowNetwork"] as? Bool ?? true,
            performanceShowDisk: d["performanceShowDisk"] as? Bool ?? true,
            performanceShowThermal: d["performanceShowThermal"] as? Bool ?? true,
            performanceShowGraph: d["performanceShowGraph"] as? Bool ?? true,
            ramAutoClean: licensed && (d["ramAutoClean"] as? Bool ?? false),
            ramCleanInterval: d["ramCleanInterval"] as? Int ?? 60
        )
    }

    var hasVisibleMetric: Bool {
        return performanceStatsEnabled && (
            performanceShowUptime ||
            performanceShowRAM ||
            performanceShowCPU ||
            performanceShowFPS ||
            performanceShowBattery ||
            performanceShowNetwork ||
            performanceShowDisk ||
            performanceShowThermal
        )
    }

    var needsGraphSamples: Bool {
        return performanceStatsEnabled && performanceShowGraph && (performanceShowRAM || performanceShowCPU || performanceShowFPS)
    }

    var needsFPSSampling: Bool {
        return performanceShowFPS || needsGraphSamples
    }
}

private struct AorusPerformanceHUDL10n {
    let performanceUptime: String
    let performanceRAM: String
    let performanceCPU: String
    let performanceFPS: String
    let performanceBattery: String
    let performanceNetwork: String
    let performanceDisk: String
    let performanceThermal: String
    let thermalNominal: String
    let thermalFair: String
    let thermalSerious: String
    let thermalCritical: String

    static var current: AorusPerformanceHUDL10n {
        // Telegram's own language first — the full code, then the collapsed ru/en value —
        // and the device language only when Telegram has none yet.
        let code = (UserDefaults.standard.string(forKey: "aorusgram_lang_code")
            ?? UserDefaults.standard.string(forKey: "aorusgram_lang")
            ?? Locale.preferredLanguages.first
            ?? Locale.current.identifier).lowercased()
        if code.hasPrefix("ru") {
            return AorusPerformanceHUDL10n(
                performanceUptime: "Uptime",
                performanceRAM: "RAM",
                performanceCPU: "CPU",
                performanceFPS: "FPS",
                performanceBattery: "Батарея",
                performanceNetwork: "Сеть",
                performanceDisk: "Диск",
                performanceThermal: "Нагрев",
                thermalNominal: "НОРМ",
                thermalFair: "ТЕПЛО",
                thermalSerious: "ГОРЯЧО",
                thermalCritical: "КРИТ"
            )
        }
        return AorusPerformanceHUDL10n(
            performanceUptime: "Uptime",
            performanceRAM: "RAM",
            performanceCPU: "CPU",
            performanceFPS: "FPS",
            performanceBattery: "Battery",
            performanceNetwork: "Network",
            performanceDisk: "Disk",
            performanceThermal: "Thermal",
            thermalNominal: "OK",
            thermalFair: "WARM",
            thermalSerious: "HOT",
            thermalCritical: "CRIT"
        )
    }
}

private final class AorusPerformanceGraphView: UIView {
    private let ramLayer = CAShapeLayer()
    private let cpuLayer = CAShapeLayer()
    private let fpsLayer = CAShapeLayer()
    private var ramSamples: [CGFloat] = []
    private var cpuSamples: [CGFloat] = []
    private var fpsSamples: [CGFloat] = []
    private let maxSamples = 24

    override init(frame: CGRect) {
        super.init(frame: frame)
        isOpaque = false
        backgroundColor = .clear

        for layer in [ramLayer, cpuLayer, fpsLayer] {
            layer.fillColor = UIColor.clear.cgColor
            layer.lineWidth = 1.0
            layer.lineCap = .round
            layer.lineJoin = .round
            self.layer.addSublayer(layer)
        }
        ramLayer.strokeColor = UIColor(red: 0.22, green: 0.86, blue: 0.78, alpha: 0.95).cgColor
        cpuLayer.strokeColor = UIColor(red: 1.0, green: 0.62, blue: 0.20, alpha: 0.95).cgColor
        fpsLayer.strokeColor = UIColor.white.withAlphaComponent(0.88).cgColor
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    func append(snapshot: AorusPerformanceSnapshot) {
        let ramMax = max(1.0, Double(ProcessInfo.processInfo.physicalMemory) / 1_048_576.0)
        append(&ramSamples, CGFloat(min(1.0, snapshot.ramMB / ramMax)))
        append(&cpuSamples, CGFloat(min(1.0, snapshot.cpuPercent / 100.0)))
        append(&fpsSamples, CGFloat(min(1.0, Double(snapshot.fps) / Double(max(1, snapshot.maxFPS)))))
        setNeedsLayout()
    }

    private func append(_ samples: inout [CGFloat], _ value: CGFloat) {
        samples.append(max(0.0, min(1.0, value)))
        if samples.count > maxSamples {
            samples.removeFirst(samples.count - maxSamples)
        }
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        let rect = bounds.insetBy(dx: 1.0, dy: 2.0)
        ramLayer.frame = bounds
        cpuLayer.frame = bounds
        fpsLayer.frame = bounds
        ramLayer.path = path(samples: ramSamples, rect: rect).cgPath
        cpuLayer.path = path(samples: cpuSamples, rect: rect).cgPath
        fpsLayer.path = path(samples: fpsSamples, rect: rect).cgPath
    }

    private func path(samples: [CGFloat], rect: CGRect) -> UIBezierPath {
        let path = UIBezierPath()
        guard samples.count > 1, rect.width > 1.0, rect.height > 1.0 else { return path }

        let step = rect.width / CGFloat(max(1, samples.count - 1))
        for i in 0 ..< samples.count {
            let x = rect.minX + CGFloat(i) * step
            let y = rect.maxY - samples[i] * rect.height
            if i == 0 {
                path.move(to: CGPoint(x: x, y: y))
            } else {
                path.addLine(to: CGPoint(x: x, y: y))
            }
        }
        return path
    }
}

private final class AorusPerformanceHUDView: UIView {
    private let panelView = UIView()
    private let stackView = UIStackView()
    private let graphView = AorusPerformanceGraphView()
    private var rows: [String: UILabel] = [:]
    private var rowOrder: [String] = []
    private var rowPresentations: [String: RowPresentation] = [:]
    private var graphHeightConstraint: NSLayoutConstraint?
    private var isGraphVisible = false

    override init(frame: CGRect) {
        super.init(frame: frame)
        isUserInteractionEnabled = false
        isOpaque = false
        backgroundColor = .clear

        panelView.translatesAutoresizingMaskIntoConstraints = false
        panelView.isUserInteractionEnabled = false
        panelView.clipsToBounds = true
        panelView.backgroundColor = UIColor(white: 0.20, alpha: 0.58)
        panelView.layer.cornerRadius = 8.0
        panelView.layer.borderWidth = 0.4
        panelView.layer.borderColor = UIColor.white.withAlphaComponent(0.16).cgColor
        addSubview(panelView)

        stackView.axis = .vertical
        stackView.alignment = .fill
        stackView.spacing = 1.0
        stackView.translatesAutoresizingMaskIntoConstraints = false
        panelView.addSubview(stackView)

        graphView.translatesAutoresizingMaskIntoConstraints = false
        graphHeightConstraint = graphView.heightAnchor.constraint(equalToConstant: 0.0)
        graphHeightConstraint?.isActive = true
        stackView.addArrangedSubview(graphView)
        graphView.isHidden = true

        NSLayoutConstraint.activate([
            panelView.leadingAnchor.constraint(equalTo: leadingAnchor),
            panelView.trailingAnchor.constraint(equalTo: trailingAnchor),
            panelView.topAnchor.constraint(equalTo: topAnchor),
            panelView.bottomAnchor.constraint(equalTo: bottomAnchor),

            stackView.leadingAnchor.constraint(equalTo: panelView.leadingAnchor, constant: 7.0),
            stackView.trailingAnchor.constraint(equalTo: panelView.trailingAnchor, constant: -7.0),
            stackView.topAnchor.constraint(equalTo: panelView.topAnchor, constant: 4.0),
            stackView.bottomAnchor.constraint(equalTo: panelView.bottomAnchor, constant: -5.0),
        ])
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    func update(snapshot: AorusPerformanceSnapshot, settings: AorusPerformanceHUDSettings, l10n: AorusPerformanceHUDL10n) {
        var visibleKeys: [String] = []
        if settings.performanceShowUptime {
            setRow("uptime", title: l10n.performanceUptime, value: formatUptime(snapshot.uptimeSeconds), style: .normal)
            visibleKeys.append("uptime")
        }
        if settings.performanceShowRAM {
            setRow("ram", title: l10n.performanceRAM, value: "\(Int(snapshot.ramMB.rounded())) MB", style: .normal)
            visibleKeys.append("ram")
        }
        if settings.performanceShowCPU {
            setRow("cpu", title: l10n.performanceCPU, value: "\(Int(snapshot.cpuPercent.rounded()))%", style: snapshot.cpuPercent >= 85.0 ? .warning : .normal)
            visibleKeys.append("cpu")
        }
        if settings.performanceShowFPS {
            setRow("fps", title: l10n.performanceFPS, value: "\(snapshot.fps)", style: snapshot.fps < 45 ? .warning : .normal)
            visibleKeys.append("fps")
        }
        if settings.performanceShowBattery {
            if let battery = snapshot.batteryPercent {
                setRow("battery", title: l10n.performanceBattery, value: "\(battery)%", style: .normal, trailingSymbolName: snapshot.batteryCharging ? "bolt.fill" : nil)
            } else {
                setRow("battery", title: l10n.performanceBattery, value: "-", style: .normal)
            }
            visibleKeys.append("battery")
        }
        if settings.performanceShowNetwork {
            let down = formatRate(snapshot.rxBytesPerSecond)
            let up = formatRate(snapshot.txBytesPerSecond)
            setRow("network", title: l10n.performanceNetwork, value: "↓\(down) ↑\(up)", style: .normal)
            visibleKeys.append("network")
        }
        if settings.performanceShowDisk {
            setRow("disk", title: l10n.performanceDisk, value: formatDisk(snapshot.freeDiskBytes), style: .normal)
            visibleKeys.append("disk")
        }
        if settings.performanceShowThermal {
            let thermal = thermalText(snapshot.thermalState, l10n: l10n)
            setRow("thermal", title: l10n.performanceThermal, value: thermal.text, style: thermal.style)
            visibleKeys.append("thermal")
        }

        if rowOrder != visibleKeys {
            for key in rowOrder where !visibleKeys.contains(key) {
                if let label = rows.removeValue(forKey: key) {
                    stackView.removeArrangedSubview(label)
                    label.removeFromSuperview()
                }
                rowPresentations.removeValue(forKey: key)
            }
            rowOrder = visibleKeys
            reorderVisibleRows(visibleKeys)
        }

        let graphVisible = settings.needsGraphSamples && !visibleKeys.isEmpty
        if graphVisible != isGraphVisible {
            isGraphVisible = graphVisible
            graphView.isHidden = !graphVisible
            graphHeightConstraint?.constant = graphVisible ? 18.0 : 0.0
            UIView.animate(withDuration: 0.22) {
                self.layoutIfNeeded()
                self.graphView.alpha = graphVisible ? 1.0 : 0.0
            }
        }
        if graphVisible {
            graphView.append(snapshot: snapshot)
        }
    }

    private func reorderVisibleRows(_ visibleKeys: [String]) {
        for key in visibleKeys {
            if let label = rows[key] {
                stackView.removeArrangedSubview(label)
            }
        }
        stackView.removeArrangedSubview(graphView)

        for key in visibleKeys {
            if let label = rows[key] {
                stackView.addArrangedSubview(label)
            }
        }
        stackView.addArrangedSubview(graphView)
    }

    private enum RowStyle: Equatable {
        case normal
        case warning
        case critical
    }

    private struct RowPresentation: Equatable {
        let title: String
        let value: String
        let style: RowStyle
        let symbol: String?
    }

    private func setRow(_ key: String, title: String, value: String, style: RowStyle, trailingSymbolName: String? = nil) {
        let presentation = RowPresentation(title: title, value: value, style: style, symbol: trailingSymbolName)
        guard rowPresentations[key] != presentation else { return }
        rowPresentations[key] = presentation
        let label = rows[key] ?? makeLabel(key)
        let color: UIColor
        switch style {
        case .normal:
            color = .white
        case .warning:
            color = UIColor(red: 1.0, green: 0.75, blue: 0.28, alpha: 1.0)
        case .critical:
            color = UIColor(red: 1.0, green: 0.35, blue: 0.35, alpha: 1.0)
        }
        label.textColor = color
        if let trailingSymbolName = trailingSymbolName,
           let attributedText = attributedRow(title: title, value: value, color: color, trailingSymbolName: trailingSymbolName) {
            label.attributedText = attributedText
        } else {
            label.text = "\(title): \(value)"
        }
    }

    private func attributedRow(title: String, value: String, color: UIColor, trailingSymbolName: String) -> NSAttributedString? {
        let font = Font.with(size: 9.5, weight: .semibold)
        let text = NSMutableAttributedString(string: "\(title): \(value) ", attributes: [
            .font: font,
            .foregroundColor: color,
        ])
        if let image = UIImage(systemName: trailingSymbolName, withConfiguration: UIImage.SymbolConfiguration(pointSize: 10.5, weight: .bold)) {
            let attachment = NSTextAttachment()
            attachment.image = image.withTintColor(color, renderingMode: .alwaysOriginal)
            attachment.bounds = CGRect(x: 0.0, y: -1.0, width: 8.5, height: 10.5)
            text.append(NSAttributedString(attachment: attachment))
            return text
        }
        return nil
    }

    private func makeLabel(_ key: String) -> UILabel {
        let label = UILabel()
        label.numberOfLines = 1
        label.adjustsFontSizeToFitWidth = true
        label.minimumScaleFactor = 0.68
        label.lineBreakMode = .byClipping
        label.font = Font.with(size: 9.5, weight: .semibold)
        label.textColor = .white
        label.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        rows[key] = label

        let insertIndex = max(0, stackView.arrangedSubviews.count - 1)
        stackView.insertArrangedSubview(label, at: insertIndex)
        return label
    }

    private func thermalText(_ state: ProcessInfo.ThermalState, l10n: AorusPerformanceHUDL10n) -> (text: String, style: RowStyle) {
        switch state {
        case .nominal:
            return (l10n.thermalNominal, .normal)
        case .fair:
            return (l10n.thermalFair, .normal)
        case .serious:
            return (l10n.thermalSerious, .warning)
        case .critical:
            return (l10n.thermalCritical, .critical)
        @unknown default:
            return (l10n.thermalNominal, .normal)
        }
    }

    private func formatRate(_ bytes: UInt64) -> String {
        if bytes >= 1024 * 1024 {
            return String(format: "%.1f MB", Double(bytes) / 1024.0 / 1024.0)
        }
        return "\(Int(Double(bytes) / 1024.0)) KB"
    }

    private func formatDisk(_ bytes: UInt64) -> String {
        return String(format: "%.1f GB", Double(bytes) / 1024.0 / 1024.0 / 1024.0)
    }

    private func formatUptime(_ secondsValue: TimeInterval) -> String {
        let seconds = max(0, Int(secondsValue.rounded(.down)))
        let days = seconds / 86400
        let hours = (seconds % 86400) / 3600
        let minutes = (seconds % 3600) / 60
        let secs = seconds % 60
        if days > 0 {
            return String(format: "%dд %d:%02d:%02d", days, hours, minutes, secs)
        }
        if hours > 0 {
            return String(format: "%d:%02d:%02d", hours, minutes, secs)
        }
        return String(format: "%d:%02d", minutes, secs)
    }
}

public final class AorusPerformanceHUDManager {
    public static let shared = AorusPerformanceHUDManager()
    private init() {}

    private var window: UIWindow?
    private weak var hudView: AorusPerformanceHUDView?
    private var statsTimer: Timer?
    private var cleanupTimer: Timer?
    private var cleanupIntervalSeconds: Int?
    private var displayLink: CADisplayLink?
    private var observing = false
    private var frameCount = 0
    private var fpsWindowStart = CACurrentMediaTime()
    private var currentFPS = 0
    private var scheduledHUDRetryCount = 0
    private var hudStartupRetry: DispatchWorkItem?
    private var hudWidthConstraint: NSLayoutConstraint?
    private var isHidingHUD = false
    private var ownsBatteryMonitoring = false
    private var previousNetworkBytes: (interfaces: [String: NetworkBytes], time: TimeInterval)?
    private var previousCPU: (seconds: TimeInterval, time: TimeInterval)?
    private var lastCPU = 0.0
    private var lastNetworkRate: (rx: UInt64, tx: UInt64) = (0, 0)
    private var cachedDisk: (bytes: UInt64, time: TimeInterval)?
    private let samplingQueue = DispatchQueue(label: "aorusgram.corePerformanceSampling", qos: .utility)
    private var samplingInFlight = false
    private var samplingToken = 0

    private func onMain(_ f: @escaping () -> Void) {
        if Thread.isMainThread {
            f()
        } else {
            DispatchQueue.main.async {
                f()
            }
        }
    }

    public func refresh() {
        DispatchQueue.main.async { [weak self] in
            self?._refresh()
        }
    }

    public func restorePersistedHUDAfterLaunch() {
        refresh()
    }

    private func _refresh() {
        if !observing {
            observing = true
            NotificationCenter.default.addObserver(self, selector: #selector(onSettingsChanged),
                                                   name: NSNotification.Name("aorusgram_settings_changed"), object: nil)
            NotificationCenter.default.addObserver(self, selector: #selector(onDidBecomeActive),
                                                   name: UIApplication.didBecomeActiveNotification, object: nil)
            NotificationCenter.default.addObserver(self, selector: #selector(onDidEnterBackground),
                                                   name: UIApplication.didEnterBackgroundNotification, object: nil)
            NotificationCenter.default.addObserver(self, selector: #selector(onOrientationChanged),
                                                   name: UIDevice.orientationDidChangeNotification, object: nil)
            NotificationCenter.default.addObserver(self, selector: #selector(onThermalChanged),
                                                   name: ProcessInfo.thermalStateDidChangeNotification, object: nil)
            NotificationCenter.default.addObserver(self, selector: #selector(onSceneDidActivate),
                                                   name: UIScene.didActivateNotification, object: nil)
        }

        let manager = AorusPerformanceHUDSettings.current
        applyHUD(settings: manager)
        applyCleanup(enabled: manager.ramAutoClean && UIApplication.shared.applicationState != .background, intervalSeconds: manager.ramCleanInterval)
    }

    @objc private func onSettingsChanged() {
        refresh()
    }

    @objc private func onDidBecomeActive() {
        restorePersistedHUDAfterLaunch()
    }

    @objc private func onSceneDidActivate() {
        restorePersistedHUDAfterLaunch()
    }

    @objc private func onDidEnterBackground() {
        onMain { [weak self] in
            guard let self else { return }
            self.resetHUDSampling()
            self.applyCleanup(enabled: false, intervalSeconds: 0)
            self.discardHUDWindow()
        }
    }

    @objc private func onOrientationChanged() {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) { [weak self] in
            self?.layoutHUD()
        }
    }

    @objc private func onThermalChanged() {
        onMain { [weak self] in
            self?.updateSnapshot()
        }
    }

    private func applyHUD(settings: AorusPerformanceHUDSettings) {
        if settings.hasVisibleMetric && UIApplication.shared.applicationState != .background {
            guard ensureHUD() else {
                scheduleHUDStartupRetry()
                return
            }
            if settings.needsFPSSampling {
                startDisplayLink()
            } else {
                stopDisplayLink()
            }
            if statsTimer == nil {
                let timer = Timer(timeInterval: 1.25, repeats: true) { [weak self] _ in
                    self?.updateSnapshot()
                }
                statsTimer = timer
                RunLoop.main.add(timer, forMode: .common)
            }
            updateBatteryMonitoring(settings.performanceShowBattery)
            updateSnapshot()
        } else {
            resetHUDSampling()
            hideHUD()
        }
    }

    private func resetHUDSampling() {
        hudStartupRetry?.cancel()
        hudStartupRetry = nil
        scheduledHUDRetryCount = 0
        if statsTimer != nil {
            samplingQueue.async { [weak self] in
                self?.previousNetworkBytes = nil
                self?.previousCPU = nil
            }
        }
        statsTimer?.invalidate()
        statsTimer = nil
        stopDisplayLink()
        updateBatteryMonitoring(false)
    }

    private func updateBatteryMonitoring(_ enabled: Bool) {
        let device = UIDevice.current
        if enabled && !device.isBatteryMonitoringEnabled {
            device.isBatteryMonitoringEnabled = true
            ownsBatteryMonitoring = true
        } else if !enabled && ownsBatteryMonitoring {
            device.isBatteryMonitoringEnabled = false
            ownsBatteryMonitoring = false
        }
    }

    private func applyCleanup(enabled: Bool, intervalSeconds: Int) {
        // The common boundary for the RAM cleanup timer: a stored value out of range is bounded
        // to 30 seconds … one day before it schedules anything.
        let seconds = min(86_400, max(30, intervalSeconds))
        if !enabled {
            cleanupTimer?.invalidate()
            cleanupTimer = nil
            cleanupIntervalSeconds = nil
            return
        }
        if cleanupTimer != nil, cleanupIntervalSeconds == seconds {
            return
        }
        cleanupTimer?.invalidate()
        let timer = Timer(timeInterval: TimeInterval(seconds), repeats: true) { _ in
            DispatchQueue.global(qos: .utility).async {
                AorusPerformanceHUDManager.performRAMCleanup()
            }
        }
        timer.tolerance = min(15, TimeInterval(seconds) * 0.1)
        cleanupTimer = timer
        cleanupIntervalSeconds = seconds
        RunLoop.main.add(timer, forMode: .common)
    }

    public static func performRAMCleanup() {
        let shared = URLCache.shared
        shared.removeAllCachedResponses()
        if let sessionCache = URLSession.shared.configuration.urlCache, sessionCache !== shared {
            sessionCache.removeAllCachedResponses()
        }
    }

    @discardableResult
    private func ensureHUD() -> Bool {
        if let window = window, !isWindowUsable(window) {
            discardHUDWindow()
        }

        if window == nil {
            guard let window = makeWindow() else {
                return false
            }
            let host = UIViewController()
            host.view.backgroundColor = .clear

            window.backgroundColor = .clear
            window.rootViewController = host
            window.windowLevel = UIWindow.Level(rawValue: UIWindow.Level.alert.rawValue + 1.0)
            window.isUserInteractionEnabled = false
            window.isHidden = false
            self.window = window

            let hud = AorusPerformanceHUDView()
            hud.translatesAutoresizingMaskIntoConstraints = false
            hud.alpha = 0.0
            host.view.addSubview(hud)
            hudView = hud
            let guide = host.view.safeAreaLayoutGuide
            let width = hud.widthAnchor.constraint(equalToConstant: 136.0)
            hudWidthConstraint = width
            NSLayoutConstraint.activate([
                hud.trailingAnchor.constraint(equalTo: guide.trailingAnchor, constant: -8.0),
                hud.topAnchor.constraint(equalTo: guide.topAnchor, constant: 8.0),
                width,
            ])
            layoutHUD()
            UIView.animate(withDuration: 0.18) {
                hud.alpha = 1.0
            }
        } else {
            window?.isHidden = false
            if isHidingHUD {
                isHidingHUD = false
                samplingToken += 1
                UIView.animate(withDuration: 0.16, delay: 0, options: .beginFromCurrentState, animations: {
                    self.hudView?.alpha = 1.0
                })
            }
            layoutHUD()
        }
        hudStartupRetry?.cancel()
        hudStartupRetry = nil
        scheduledHUDRetryCount = 0
        return true
    }

    private func scheduleHUDStartupRetry() {
        guard AorusPerformanceHUDSettings.current.hasVisibleMetric, hudStartupRetry == nil, scheduledHUDRetryCount < 6 else { return }
        let delays: [TimeInterval] = [0.15, 0.35, 0.75, 1.5, 3.0, 6.0]
        let delay = delays[min(scheduledHUDRetryCount, delays.count - 1)]
        scheduledHUDRetryCount += 1
        let retry = DispatchWorkItem { [weak self] in
            guard let self else { return }
            self.hudStartupRetry = nil
            guard AorusPerformanceHUDSettings.current.hasVisibleMetric else { return }
            self._refresh()
        }
        hudStartupRetry = retry
        DispatchQueue.main.asyncAfter(deadline: .now() + delay, execute: retry)
    }

    private func isWindowUsable(_ window: UIWindow) -> Bool {
        guard !window.isHidden else { return false }
        if let scene = window.windowScene {
            return scene.activationState == .foregroundActive
        }
        return true
    }

    private func makeWindow() -> UIWindow? {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let activeScene = scenes.first(where: { scene in
            scene.activationState == .foregroundActive && scene.windows.contains(where: { !$0.isHidden && $0.isKeyWindow })
        }) ?? scenes.first(where: { scene in
            scene.activationState == .foregroundActive && scene.windows.contains(where: { !$0.isHidden })
        }) ?? scenes.first(where: { $0.activationState == .foregroundActive })
        if let scene = activeScene {
            return UIWindow(windowScene: scene)
        }
        return nil
    }

    private func layoutHUD() {
        guard let window, let root = window.rootViewController?.view, let hudWidthConstraint else { return }
        let screenBounds = window.windowScene?.coordinateSpace.bounds ?? UIScreen.main.bounds
        if window.frame != screenBounds { window.frame = screenBounds }
        let availableWidth = max(96.0, root.bounds.width - 16.0)
        let preferredWidth: CGFloat = root.bounds.width > root.bounds.height ? 150.0 : 136.0
        let fixedWidth = min(preferredWidth, availableWidth)
        if hudWidthConstraint.constant != fixedWidth { hudWidthConstraint.constant = fixedWidth }
    }

    private func hideHUD() {
        guard !isHidingHUD else { return }
        guard let hud = hudView else {
            discardHUDWindow()
            return
        }
        guard UIApplication.shared.applicationState != .background else {
            discardHUDWindow()
            return
        }
        isHidingHUD = true
        samplingToken += 1
        let token = samplingToken
        UIView.animate(withDuration: 0.16, animations: {
            hud.alpha = 0.0
        }, completion: { [weak self] _ in
            guard let self, self.samplingToken == token, self.isHidingHUD else { return }
            self.discardHUDWindow()
        })
    }

    private func discardHUDWindow() {
        guard Thread.isMainThread else {
            DispatchQueue.main.async { [weak self] in
                self?.discardHUDWindow()
            }
            return
        }
        samplingToken += 1
        isHidingHUD = false
        hudWidthConstraint = nil
        hudView?.removeFromSuperview()
        window?.isHidden = true
        window?.rootViewController = nil
        window = nil
        hudView = nil
    }

    private func startDisplayLink() {
        guard displayLink == nil else { return }
        frameCount = 0
        fpsWindowStart = CACurrentMediaTime()
        let link = CADisplayLink(target: self, selector: #selector(onDisplayLink(_:)))
        link.add(to: .main, forMode: .common)
        displayLink = link
    }

    private func stopDisplayLink() {
        displayLink?.invalidate()
        displayLink = nil
        currentFPS = 0
    }

    @objc private func onDisplayLink(_ link: CADisplayLink) {
        frameCount += 1
        let now = CACurrentMediaTime()
        let elapsed = now - fpsWindowStart
        if elapsed >= 1.0 {
            currentFPS = Int((Double(frameCount) / elapsed).rounded())
            frameCount = 0
            fpsWindowStart = now
        }
    }

    private func updateSnapshot() {
        guard Thread.isMainThread else {
            DispatchQueue.main.async { [weak self] in
                self?.updateSnapshot()
            }
            return
        }
        guard UIApplication.shared.applicationState != .background else { return }
        let settings = AorusPerformanceHUDSettings.current
        guard settings.hasVisibleMetric else {
            if hudView != nil || window != nil {
                hideHUD()
            }
            return
        }
        guard let hud = hudView else { return }
        guard let root = window?.rootViewController?.view, hud.superview === root else {
            discardHUDWindow()
            return
        }
        guard !samplingInFlight else { return }
        samplingInFlight = true
        let token = samplingToken
        let fps = currentFPS
        let maxFPS = window?.windowScene?.screen.maximumFramesPerSecond ?? UIScreen.main.maximumFramesPerSecond
        let battery = settings.performanceShowBattery ? batteryPercent() : nil
        let charging = settings.performanceShowBattery && (UIDevice.current.batteryState == .charging || UIDevice.current.batteryState == .full)
        samplingQueue.async { [weak self, weak hud] in
            guard let self else { return }
            let snapshot = self.collectSnapshot(settings: settings, fps: fps, maxFPS: maxFPS, battery: battery, charging: charging)
            DispatchQueue.main.async { [weak self, weak hud] in
                guard let self else { return }
                self.samplingInFlight = false
                guard token == self.samplingToken, let hud, self.hudView === hud,
                      UIApplication.shared.applicationState == .active,
                      settings == AorusPerformanceHUDSettings.current else { return }
                hud.update(snapshot: snapshot, settings: settings, l10n: AorusPerformanceHUDL10n.current)
            }
        }
    }

    private func collectSnapshot(settings: AorusPerformanceHUDSettings, fps: Int, maxFPS: Int, battery: Int?, charging: Bool) -> AorusPerformanceSnapshot {
        let needsRAM = settings.performanceShowRAM
        let needsCPU = settings.performanceShowCPU
        if !needsCPU { previousCPU = nil }
        if !settings.performanceShowNetwork { previousNetworkBytes = nil }
        let network: (rx: UInt64, tx: UInt64) = settings.performanceShowNetwork ? networkRate() : (0, 0)
        return AorusPerformanceSnapshot(
            uptimeSeconds: settings.performanceShowUptime ? ProcessInfo.processInfo.systemUptime : 0,
            ramMB: needsRAM ? memoryFootprintMB() : 0.0,
            cpuPercent: needsCPU ? processCPUPercent() : 0.0,
            fps: settings.needsFPSSampling ? fps : 0,
            maxFPS: maxFPS,
            batteryPercent: battery,
            batteryCharging: charging,
            rxBytesPerSecond: network.rx,
            txBytesPerSecond: network.tx,
            freeDiskBytes: settings.performanceShowDisk ? freeDiskBytes() : 0,
            thermalState: settings.performanceShowThermal ? ProcessInfo.processInfo.thermalState : .nominal
        )
    }

    private func memoryFootprintMB() -> Double {
        var info = task_vm_info_data_t()
        var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.stride / MemoryLayout<integer_t>.stride)
        let result = withUnsafeMutablePointer(to: &info) { ptr -> kern_return_t in
            ptr.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { rebound in
                task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), rebound, &count)
            }
        }
        guard result == KERN_SUCCESS else { return 0.0 }
        return Double(info.phys_footprint) / 1024.0 / 1024.0
    }

    private func processCPUPercent() -> Double {
        var usage = rusage()
        guard getrusage(RUSAGE_SELF, &usage) == 0 else { return 0 }
        let seconds = Double(usage.ru_utime.tv_sec) + Double(usage.ru_stime.tv_sec)
        let microseconds = Double(usage.ru_utime.tv_usec) + Double(usage.ru_stime.tv_usec)
        let total = seconds + microseconds / 1_000_000.0
        let now = CACurrentMediaTime()
        guard let previous = previousCPU else {
            previousCPU = (total, now)
            lastCPU = 0
            return lastCPU
        }
        let elapsed = now - previous.time
        guard elapsed >= 0.25 else { return lastCPU }
        previousCPU = (total, now)
        let capacity = elapsed * Double(max(1, ProcessInfo.processInfo.activeProcessorCount))
        lastCPU = min(100.0, max(0.0, (total - previous.seconds) / capacity * 100.0))
        return lastCPU
    }

    private func batteryPercent() -> Int? {
        let level = UIDevice.current.batteryLevel
        guard level >= 0.0 else { return nil }
        return Int((level * 100.0).rounded())
    }

    private struct NetworkBytes {
        let rx: UInt32
        let tx: UInt32

        static func delta(_ current: UInt32, _ previous: UInt32) -> UInt64 {
            if current >= previous {
                return UInt64(current - previous)
            }
            // The kernel's link counters are 32-bit. A decrease elsewhere is a reset.
            if previous > UInt32.max - (UInt32.max / 8), current < UInt32.max / 8 {
                return UInt64(current &- previous)
            }
            return 0
        }
    }

    private func networkRate() -> (rx: UInt64, tx: UInt64) {
        let now = CACurrentMediaTime()
        if let previous = previousNetworkBytes, now - previous.time < 0.25 {
            return lastNetworkRate
        }
        let interfaces = networkTotals()
        defer { previousNetworkBytes = (interfaces, now) }
        guard let previous = previousNetworkBytes else {
            lastNetworkRate = (0, 0)
            return lastNetworkRate
        }
        var rx: UInt64 = 0
        var tx: UInt64 = 0
        for (name, counters) in interfaces {
            guard let before = previous.interfaces[name] else { continue }
            rx += NetworkBytes.delta(counters.rx, before.rx)
            tx += NetworkBytes.delta(counters.tx, before.tx)
        }
        let elapsed = now - previous.time
        lastNetworkRate = (UInt64(Double(rx) / elapsed), UInt64(Double(tx) / elapsed))
        return lastNetworkRate
    }

    private func networkTotals() -> [String: NetworkBytes] {
        var addressList: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&addressList) == 0, let first = addressList else { return [:] }
        defer { freeifaddrs(addressList) }

        var totals: [String: NetworkBytes] = [:]
        var cursor: UnsafeMutablePointer<ifaddrs>? = first
        while let ptr = cursor {
            let interface = ptr.pointee
            cursor = interface.ifa_next
            guard let addr = interface.ifa_addr, addr.pointee.sa_family == UInt8(AF_LINK),
                  let namePointer = interface.ifa_name, let data = interface.ifa_data else { continue }
            let name = String(cString: namePointer)
            // Wi-Fi, Ethernet and cellular uplinks exclude the VPN's second copy of the same bytes.
            guard name.hasPrefix("en") || name.hasPrefix("pdp_ip") else { continue }
            let counters = data.assumingMemoryBound(to: if_data.self).pointee
            totals[name] = NetworkBytes(rx: UInt32(truncatingIfNeeded: counters.ifi_ibytes), tx: UInt32(truncatingIfNeeded: counters.ifi_obytes))
        }
        return totals
    }

    private func freeDiskBytes() -> UInt64 {
        let now = CACurrentMediaTime()
        if let cachedDisk, now - cachedDisk.time < 10.0 { return cachedDisk.bytes }
        let path = NSHomeDirectory()
        guard let attrs = try? FileManager.default.attributesOfFileSystem(forPath: path),
              let free = attrs[.systemFreeSize] as? NSNumber else {
            return 0
        }
        cachedDisk = (free.uint64Value, now)
        return free.uint64Value
    }
}
