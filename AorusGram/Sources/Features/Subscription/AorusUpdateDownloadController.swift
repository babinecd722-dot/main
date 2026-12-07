import CryptoKit
import Foundation
import UIKit

private final class AorusUpdateDownloader: NSObject, URLSessionDownloadDelegate, URLSessionTaskDelegate {
    enum Failure: Error, Equatable { case invalidManifest, unverifiedRelease, unavailable, invalidFile, cancelled }

    var onRelease: ((AorusUpdateRelease) -> Void)?
    var onProgress: ((Double, Int64) -> Void)?
    var onComplete: ((Result<URL, Failure>) -> Void)?

    private let allowedHost = "download.aorusgram.com"
    private let maximumManifestSize = 2 * 1024 * 1024
    private let maximumIPASize: Int64 = 768 * 1024 * 1024
    private var release: AorusUpdateRelease?
    private var lastSampleTime = Date()
    private var lastSampleBytes: Int64 = 0
    private var smoothedBytesPerSecond: Double = 0
    private var cancelled = false
    private var isCancelled: Bool {
        stateLock.lock()
        defer { stateLock.unlock() }
        return cancelled
    }
    private var finished = false
    private let stateLock = NSLock()

    private var session: URLSession?

    private func makeSession() -> URLSession {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 30
        configuration.timeoutIntervalForResource = 60 * 30
        configuration.httpShouldSetCookies = false
        configuration.urlCache = nil
        return URLSession(configuration: configuration, delegate: self, delegateQueue: nil)
    }

    func start() {
        stateLock.lock()
        guard session == nil, !cancelled, !finished else {
            stateLock.unlock()
            return
        }
        let session = makeSession()
        self.session = session
        stateLock.unlock()
        guard let url = URL(string: SubscriptionConfig.updateManifestURL), isAllowed(url) else {
            finish(.failure(.invalidManifest)); return
        }
        var request = URLRequest(url: url)
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue(SubscriptionConfig.userAgent, forHTTPHeaderField: "User-Agent")
        session.dataTask(with: request) { [weak self] data, response, error in
            guard let self else { return }
            guard !self.isCancelled else { return }
            guard error == nil,
                  let http = response as? HTTPURLResponse,
                  http.statusCode == 200,
                  let data,
                  !data.isEmpty,
                  data.count <= self.maximumManifestSize else {
                self.finish(.failure(.invalidManifest)); return
            }
            guard Self.verifyManifest(data, signature: http.value(forHTTPHeaderField: "X-Aorus-Update-Signature")),
                  let release = AorusUpdateManifestParser.newestRelease(
                    in: data, allowedHost: self.allowedHost, maximumSize: self.maximumIPASize
                  ), release.sha256 != nil,
                  let installed = (Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String).flatMap(Int.init),
                  release.build > installed else {
                self.finish(.failure(.unverifiedRelease)); return
            }
            self.release = release
            DispatchQueue.main.async {
                guard !self.isCancelled else { return }
                self.onRelease?(release)
            }
            self.beginDownload(release, in: session)
        }.resume()
    }

    private static func verifyManifest(_ data: Data, signature: String?) -> Bool {
        guard let signature, signature.utf8.count == 128,
              let key = try? Curve25519.Signing.PublicKey(
                rawRepresentation: LicenseCrypto.hexDecode(SubscriptionConfig.responseSigningPublicKeyHex)
              ) else { return false }
        let message = Data(("AorusGram update manifest v1\n" + LicenseCrypto.sha256Hex(data)).utf8)
        return key.isValidSignature(LicenseCrypto.hexDecode(signature), for: message)
    }

    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        AorusPinnedSessionDelegate.shared.urlSession(session, didReceive: challenge, completionHandler: completionHandler)
    }

    func cancel() {
        stateLock.lock()
        cancelled = true
        let session = self.session
        self.session = nil
        stateLock.unlock()
        session?.invalidateAndCancel()
    }

    private func beginDownload(_ release: AorusUpdateRelease, in session: URLSession) {
        guard !isCancelled else { return }
        var request = URLRequest(url: release.url)
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue(SubscriptionConfig.userAgent, forHTTPHeaderField: "User-Agent")
        let task = session.downloadTask(with: request)
        lastSampleTime = Date()
        lastSampleBytes = 0
        smoothedBytesPerSecond = 0
        task.resume()
    }

    func urlSession(_ session: URLSession,
                    task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(request.url.map(isAllowed) == true ? request : nil)
    }

    func urlSession(_ session: URLSession,
                    downloadTask: URLSessionDownloadTask,
                    didWriteData bytesWritten: Int64,
                    totalBytesWritten: Int64,
                    totalBytesExpectedToWrite: Int64) {
        let expected = release?.size ?? (totalBytesExpectedToWrite > 0 ? totalBytesExpectedToWrite : 0)
        if totalBytesWritten > maximumIPASize || (expected > 0 && expected > maximumIPASize) {
            downloadTask.cancel()
            finish(.failure(.invalidFile))
            return
        }
        let now = Date()
        let interval = now.timeIntervalSince(lastSampleTime)
        if interval >= 0.25 {
            let instant = Double(totalBytesWritten - lastSampleBytes) / interval
            smoothedBytesPerSecond = smoothedBytesPerSecond == 0
                ? instant
                : smoothedBytesPerSecond * 0.72 + instant * 0.28
            lastSampleTime = now
            lastSampleBytes = totalBytesWritten
        }
        let progress = expected > 0 ? min(1, Double(totalBytesWritten) / Double(expected)) : 0
        let bytesPerSecond = max(0, Int64(smoothedBytesPerSecond))
        DispatchQueue.main.async {
            guard !self.isCancelled else { return }
            self.onProgress?(progress, bytesPerSecond)
        }
    }

    func urlSession(_ session: URLSession,
                    downloadTask: URLSessionDownloadTask,
                    didFinishDownloadingTo location: URL) {
        guard !isCancelled, let release, let expectedHash = release.sha256,
              let http = downloadTask.response as? HTTPURLResponse, http.statusCode == 200 else {
            if !isCancelled { finish(.failure(.invalidFile)) }
            return
        }
        do {
            let values = try location.resourceValues(forKeys: [.fileSizeKey])
            guard let fileSize = values.fileSize,
                  fileSize > 4,
                  Int64(fileSize) <= maximumIPASize,
                  release.size == nil || Int64(fileSize) == release.size else {
                finish(.failure(.invalidFile)); return
            }
            let handle = try FileHandle(forReadingFrom: location)
            defer { try? handle.close() }
            guard let signature = try handle.read(upToCount: 4), signature == Data([0x50, 0x4b, 0x03, 0x04]) else {
                finish(.failure(.invalidFile)); return
            }
            var hash = SHA256()
            hash.update(data: signature)
            while let chunk = try handle.read(upToCount: 1024 * 1024), !chunk.isEmpty {
                guard !isCancelled else { return }
                hash.update(data: chunk)
            }
            guard LicenseCrypto.hexEncode(Data(hash.finalize())) == expectedHash else {
                finish(.failure(.invalidFile)); return
            }

            let documents = try FileManager.default.url(
                for: .documentDirectory, in: .userDomainMask, appropriateFor: nil, create: true
            )
            let downloads = documents.appendingPathComponent("Downloads", isDirectory: true)
            try FileManager.default.createDirectory(
                at: downloads,
                withIntermediateDirectories: true,
                attributes: [.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication]
            )
            let safeVersion = release.version.filter { $0.isLetter || $0.isNumber || $0 == "." || $0 == "-" }
            let target = downloads.appendingPathComponent("AorusGram-\(safeVersion).ipa")
            if FileManager.default.fileExists(atPath: target.path) {
                try FileManager.default.removeItem(at: target)
            }
            try FileManager.default.moveItem(at: location, to: target)
            try FileManager.default.setAttributes(
                [.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication],
                ofItemAtPath: target.path
            )
            var targetValues = URLResourceValues()
            targetValues.isExcludedFromBackup = true
            var protectedTarget = target
            try protectedTarget.setResourceValues(targetValues)
            finish(.success(target))
        } catch {
            finish(.failure(.invalidFile))
        }
    }

    func urlSession(_ session: URLSession,
                    task: URLSessionTask,
                    didCompleteWithError error: Error?) {
        guard let error else { return }
        if isCancelled || (error as? URLError)?.code == .cancelled { return }
        finish(.failure(.unavailable))
    }

    private func isAllowed(_ url: URL) -> Bool {
        url.scheme?.lowercased() == "https"
            && url.host?.lowercased() == allowedHost
            && (url.port == nil || url.port == 443)
            && url.user == nil
            && url.password == nil
    }

    private func finish(_ result: Result<URL, Failure>) {
        stateLock.lock()
        guard !finished, !cancelled else {
            stateLock.unlock()
            return
        }
        finished = true
        let session = self.session
        self.session = nil
        stateLock.unlock()
        session?.finishTasksAndInvalidate()
        DispatchQueue.main.async {
            guard !self.isCancelled else { return }
            self.onComplete?(result)
        }
    }
}

private final class RGBProgressView: UIView {
    private let track = CALayer()
    private let gradient = CAGradientLayer()
    private let maskLayer = CALayer()
    private var progress: CGFloat = 0

    override init(frame: CGRect) {
        super.init(frame: frame)
        track.backgroundColor = SubscriptionStyle.primaryText.withAlphaComponent(0.12).cgColor
        layer.addSublayer(track)
        gradient.colors = [
            UIColor.systemRed.cgColor, UIColor.systemPink.cgColor,
            UIColor.systemPurple.cgColor, UIColor.systemBlue.cgColor,
            UIColor.systemTeal.cgColor, UIColor.systemGreen.cgColor,
            UIColor.systemYellow.cgColor, UIColor.systemRed.cgColor,
        ]
        gradient.startPoint = CGPoint(x: 0, y: 0.5)
        gradient.endPoint = CGPoint(x: 1, y: 0.5)
        gradient.mask = maskLayer
        layer.addSublayer(gradient)
    }

    // The track is a layer, which keeps the colour it was given: drawn again in the look the
    // screen has turned to.
    override func traitCollectionDidChange(_ previousTraitCollection: UITraitCollection?) {
        super.traitCollectionDidChange(previousTraitCollection)
        track.backgroundColor = SubscriptionStyle.primaryText.withAlphaComponent(0.12).cgColor
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override func layoutSubviews() {
        super.layoutSubviews()
        track.frame = bounds
        gradient.frame = bounds
        track.cornerRadius = bounds.height / 2
        gradient.cornerRadius = bounds.height / 2
        maskLayer.backgroundColor = UIColor.white.cgColor
        maskLayer.cornerRadius = bounds.height / 2
        maskLayer.frame = CGRect(x: 0, y: 0, width: bounds.width * progress, height: bounds.height)
    }

    func setProgress(_ value: Double, animated: Bool) {
        progress = CGFloat(max(0, min(1, value)))
        let changes = {
            self.maskLayer.frame.size.width = self.bounds.width * self.progress
        }
        if animated {
            CATransaction.begin()
            CATransaction.setAnimationDuration(0.2)
            changes()
            CATransaction.commit()
        } else {
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            changes()
            CATransaction.commit()
        }
    }
}

final class AorusUpdateDownloadController: SubscriptionBaseController {
    private var downloader: AorusUpdateDownloader?
    var onReleaseChannel: (() -> Void)?
    private let progress = RGBProgressView()
    private let statusLabel = SubscriptionStyle.body(SubL10n.checkingUpdate)
    private let speedLabel = SubscriptionStyle.body("", size: 14)
    private let completionIcon = UIImageView()
    private let openButton = SubscriptionStyle.primaryButton(SubL10n.openInFiles)
    private var downloadedURL: URL?

    override func viewDidLoad() {
        super.viewDidLoad()
        title = SubL10n.updateTitle
        navigationItem.rightBarButtonItem = UIBarButtonItem(
            barButtonSystemItem: .close, target: self, action: #selector(closeTapped)
        )

        completionIcon.tintColor = SubscriptionStyle.success
        completionIcon.contentMode = .scaleAspectFit
        completionIcon.translatesAutoresizingMaskIntoConstraints = false
        completionIcon.heightAnchor.constraint(equalToConstant: 72).isActive = true
        addContent(completionIcon)
        completionIcon.isHidden = true

        addContent(SubscriptionStyle.title(SubL10n.preparingUpdate))
        addContent(statusLabel)
        addSpacing(14)
        progress.translatesAutoresizingMaskIntoConstraints = false
        progress.heightAnchor.constraint(equalToConstant: 6).isActive = true
        addContent(progress)
        addContent(speedLabel)

        openButton.isHidden = true
        openButton.addTarget(self, action: #selector(openTapped), for: .touchUpInside)
        addBottomButton(openButton)

        startDownload()
    }

    private func startDownload() {
        downloader?.cancel()
        let downloader = AorusUpdateDownloader()
        self.downloader = downloader
        downloader.onRelease = { [weak self] release in
            guard let self else { return }
            self.statusLabel.text = SubL10n.downloadingVersion(release.version)
        }
        downloader.onProgress = { [weak self] value, bytesPerSecond in
            guard let self else { return }
            self.progress.setProgress(value, animated: true)
            self.speedLabel.text = Self.speedText(bytesPerSecond)
        }
        downloader.onComplete = { [weak self] result in
            self?.handle(result)
        }
        downloader.start()
    }

    deinit { downloader?.cancel() }

    private func handle(_ result: Result<URL, AorusUpdateDownloader.Failure>) {
        switch result {
        case .success(let url):
            downloadedURL = url
            progress.setProgress(1, animated: true)
            speedLabel.text = nil
            statusLabel.text = SubL10n.downloadComplete
            completionIcon.image = UIImage(systemName: "checkmark.circle.fill")
            completionIcon.isHidden = false
            completionIcon.transform = CGAffineTransform(scaleX: 0.45, y: 0.45)
            completionIcon.alpha = 0
            openButton.isHidden = false
            UIView.animate(withDuration: 0.5, delay: 0, usingSpringWithDamping: 0.68,
                           initialSpringVelocity: 0.6, options: [.allowUserInteraction]) {
                self.completionIcon.transform = .identity
                self.completionIcon.alpha = 1
            }
            UINotificationFeedbackGenerator().notificationOccurred(.success)
        case .failure(let failure):
            statusLabel.text = SubL10n.updateFailed
            speedLabel.text = nil
            let needsChannel = failure == .unverifiedRelease
            let action = SubscriptionStyle.primaryButton(needsChannel ? SubL10n.openChannel : SubL10n.retry)
            action.addTarget(self, action: needsChannel ? #selector(channelTapped) : #selector(retryTapped), for: .touchUpInside)
            buttonStack.arrangedSubviews.forEach { $0.removeFromSuperview() }
            addBottomButton(action)
            UINotificationFeedbackGenerator().notificationOccurred(.error)
        }
    }

    @objc private func channelTapped() { onReleaseChannel?() }

    @objc private func retryTapped() {
        buttonStack.arrangedSubviews.forEach { $0.removeFromSuperview() }
        addBottomButton(openButton)
        openButton.isHidden = true
        completionIcon.isHidden = true
        progress.setProgress(0, animated: false)
        statusLabel.text = SubL10n.checkingUpdate
        startDownload()
    }

    @objc private func closeTapped() {
        downloader?.cancel()
        navigationController?.popViewController(animated: true)
    }

    @objc private func openTapped() {
        guard let url = downloadedURL else { return }
        let picker = UIDocumentPickerViewController(forExporting: [url], asCopy: true)
        picker.modalPresentationStyle = .formSheet
        present(picker, animated: true)
    }

    private static func speedText(_ bytesPerSecond: Int64) -> String {
        guard bytesPerSecond > 0 else { return SubL10n.connecting }
        let formatter = ByteCountFormatter()
        formatter.allowedUnits = [.useKB, .useMB]
        formatter.countStyle = .file
        return SubL10n.downloadSpeed(formatter.string(fromByteCount: bytesPerSecond))
    }
}
