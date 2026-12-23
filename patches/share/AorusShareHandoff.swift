import Foundation
import AVFoundation
import UIKit
import UniformTypeIdentifiers
import Display
import SwiftSignalKit
import AccountContext
import AppLock
import ShareItems
import MtProtoKit
import TelegramCore
import TelegramAccountAuxiliaryMethods
import TelegramPresentationData
import UndoUI

/// ShareItems normally averages files and returns "preparing" while any item
/// hasn't emitted its first part. A small PDF must not hide a ZIP's progress.
private struct AorusShareUpload {
    let weights: [Double]
    let showsProgress: Bool

    init(items: [AorusSharePacket.Item]) {
        let sizes = items.map { $0.kind == .text ? 0.0 : Double($0.data.count) }
        let total = sizes.reduce(0, +)
        // Telegram's document threshold, applied to all bytes in this transfer.
        self.showsProgress = total > 1.5 * 1024 * 1024 || items.contains { $0.kind == .photo || $0.kind == .video }
        self.weights = sizes.map { $0 / max(total, 1) }
    }

    func aggregate(_ states: [PreparedShareItems]) -> PreparedShareItems {
        var finished = true
        var progress = 0.0
        var hasProgress = false
        for (state, weight) in zip(states, self.weights) {
            switch state {
            case .preparing:
                finished = false
            case let .progress(value):
                finished = false
                if value.isFinite {
                    hasProgress = true
                    progress += min(1, max(0, Double(value))) * weight
                }
            case .done:
                progress += weight
            case let .userInteractionRequired(value):
                return .userInteractionRequired(value)
            }
        }
        if finished {
            var result: [PreparedShareItemContent] = []
            for state in states {
                guard case let .done(contents) = state, !contents.isEmpty else { return .done([]) }
                result.append(contentsOf: contents)
            }
            return .done(result)
        }
        if self.showsProgress && (hasProgress || progress > 0) {
            return .progress(Float(progress))
        }
        return .preparing(self.showsProgress)
    }
}

/// Owned by the signed-in application context. Both scene launch and a running
/// application's openURL path arrive here before Telegram's generic URL handler.
final class AorusShareHandoff {
    private let waiting = MetaDisposable()
    private var activeType: String?
    private var reception: Progress?
    private var lastConsumed: String?
    private let processing = Queue(name: "Aorusgram.Share.Receive", qos: .userInitiated)

    deinit {
        reception?.cancel()
        waiting.dispose()
    }

    func handle(_ url: URL, in app: AuthorizedApplicationContext) -> Bool {
        guard url.scheme?.lowercased() == "aorusgram", url.host?.lowercased() == "handoff" else { return false }
        // Never forward malformed or expired tickets to a browser or a link preview.
        guard let packet = AorusSharePacket(url: url), packet.pasteboardType != activeType,
              packet.pasteboardType != lastConsumed else { return true }
        reception?.cancel()
        reception = nil
        activeType = packet.pasteboardType
        whenUnlocked(app) { [weak self, weak app] in
            guard let self, let app, self.activeType == packet.pasteboardType else { return }
            self.receive(packet, in: app)
        }
        return true
    }

    private func whenUnlocked(_ app: AuthorizedApplicationContext, perform: @escaping () -> Void) {
        guard let lock = app.context.sharedContext.appLockContext as? AppLockContextImpl else { return }
        waiting.set((combineLatest(app.isReady.get(), lock.isCurrentlyLocked)
        |> filter { ready, locked in ready && !locked }
        |> take(1)
        |> deliverOnMainQueue).start(next: { _ in perform() }))
    }

    private func receive(_ packet: AorusSharePacket, in app: AuthorizedApplicationContext) {
        let board = UIPasteboard.general
        let type = packet.pasteboardType
        let revision = board.changeCount
        guard packet.expires > Date(), board.contains(pasteboardTypes: [type]),
              let provider = board.itemProviders.first(where: { $0.registeredTypeIdentifiers.contains(type) }) else {
            failed(in: app)
            return
        }
        let job = Progress(totalUnitCount: 1)
        self.reception = job
        let request = provider.loadDataRepresentation(forTypeIdentifier: type) { [weak self, weak app, processing] data, _ in
            guard !job.isCancelled else { return }
            processing.async { [weak self, weak app] in
                guard !job.isCancelled else { return }
                let items = data.flatMap { try? packet.decode($0, progress: job) }
                DispatchQueue.main.async { [weak self, weak app] in
                    guard let self, let app, self.reception === job, self.activeType == type else { return }
                    self.reception = nil
                    self.whenUnlocked(app) { [weak self, weak app] in
                        guard let self, let app, self.activeType == type else { return }
                        guard let items, packet.expires > Date() else {
                            self.failed(in: app)
                            return
                        }
                        self.activeType = nil
                        self.lastConsumed = type
                        if board.changeCount == revision && board.contains(pasteboardTypes: [type]) {
                            board.items = []
                        }
                        self.present(items, in: app)
                    }
                }
            }
        }
        job.addChild(request, withPendingUnitCount: 1)
    }

    private func failed(in app: AuthorizedApplicationContext) {
        activeType = nil
        let shared = app.context.sharedContext
        let message = Locale.preferredLanguages.first?.hasPrefix("ru") == true
            ? "Не удалось получить вложения. Повторите «Поделиться» и разрешите вставку, если iOS спросит."
            : "Could not receive attachments. Share again and allow paste if prompted by iOS."
        shared.presentGlobalController(UndoOverlayController(presentationData: shared.currentPresentationData.with { $0 },
            content: .info(title: nil, text: message, timeout: nil, customUndoText: nil),
            elevatedLayout: false, action: { _ in return false }), nil)
    }

    private func present(_ items: [AorusSharePacket.Item], in app: AuthorizedApplicationContext) {
        let context = app.context
        // Data is local until Telegram invokes this callback after recipient selection and Send.
        let subject = ShareControllerSubject.fromExternal(items.count, { [processing] peers, threads, stars, caption, account, silent in
            guard let first = peers.first else { return .fail(.generic) }
            let state = account.stateManager
            var temporaryVideoURLs: [URL] = []
            let cleanupTempVideos = {
                for url in temporaryVideoURLs {
                    try? FileManager.default.removeItem(at: url)
                }
                temporaryVideoURLs.removeAll()
            }
            let prepared = deferred { () -> Signal<PreparedShareItems, PreparedShareItemError> in
                let upload = AorusShareUpload(items: items)
                let signals: [MTSignal] = items.map { item in
                    if let size = item.preparedPhoto {
                        let dimensions = CGSize(width: CGFloat(size.width), height: CGFloat(size.height))
                        let input: [String: Any] = ["scaledImageData": item.data,
                                                    "scaledImageDimensions": NSValue(cgSize: dimensions)]
                        return MTSignal.single(input)
                    }
                    if item.kind == .text, let text = String(data: item.data, encoding: .utf8) {
                        return MTSignal.single(["text": text])
                    }
                    let ext = (item.name as NSString).pathExtension
                    if item.kind == .video {
                        let fileExt = ext.isEmpty ? "mp4" : ext
                        let tempURL = FileManager.default.temporaryDirectory
                            .appendingPathComponent("aorus_share_\(UUID().uuidString).\(fileExt)")
                        if (try? item.data.write(to: tempURL, options: [.withoutOverwriting, .completeFileProtection])) != nil {
                            let asset = AVURLAsset(url: tempURL)
                            // Corrupt, audio-only or mislabeled files cannot go through
                            // Telegram's video converter. Keep the original document.
                            if asset.isPlayable, asset.duration.seconds.isFinite, asset.duration.seconds > 0,
                               !asset.tracks(withMediaType: .video).isEmpty {
                                temporaryVideoURLs.append(tempURL)
                                return MTSignal.single(["video": asset])
                            }
                            try? FileManager.default.removeItem(at: tempURL)
                        }
                    }
                    let mime = UTType(filenameExtension: ext)?.preferredMIMEType ?? "application/octet-stream"
                    let input: [String: Any] = ["data": item.data, "fileName": item.name,
                                                "mimeType": mime, "treatAsFile": item.kind != .photo]
                    return MTSignal.single(input)
                }
                let transfers = signals.map { signal in
                    preparedShareItems(postbox: state.postbox, network: state.network, to: first, dataItems: [signal])
                }
                // Decide the native status before the first network callback, including
                // uploads that finish in one part. Send one ordered batch after all finish.
                let updates = combineLatest(queue: processing, transfers) |> map { upload.aggregate($0) }
                return .single(.preparing(upload.showsProgress)) |> then(updates)
            }
            return prepared
            |> runOn(processing)
            |> distinctUntilChanged(isEqual: { lhs, rhs in
                switch (lhs, rhs) {
                case (.preparing, .preparing): return true
                case let (.progress(a), .progress(b)): return Int(a * 1000) == Int(b * 1000)
                default: return false
                }
            })
            |> mapError { error -> ShareControllerError in
                switch error {
                case .generic: return .generic
                case let .fileTooBig(size): return .fileTooBig(size)
                }
            }
            |> mapToSignal { step -> Signal<ShareControllerExternalStatus, ShareControllerError> in
                switch step {
                case let .preparing(long): return .single(.preparing(long))
                case let .progress(progress): return .single(.progress(progress))
                case .userInteractionRequired: return .fail(.generic)
                case let .done(contents):
                    guard !contents.isEmpty else { return .fail(.generic) }
                    return sentShareItems(accountPeerId: account.accountPeerId, postbox: state.postbox,
                        network: state.network, stateManager: state,
                        auxiliaryMethods: makeTelegramAccountAuxiliaryMethods(uploadInBackground: nil),
                        to: peers, threadIds: threads, requireStars: stars, items: contents,
                        silently: silent, additionalText: caption)
                    |> mapError { _ -> ShareControllerError in .generic }
                    // Upload is complete at this point. Keep the native progress animation
                    // running even for a one-part upload with no intermediate samples.
                    // Only a successful send below may transition the sheet to Done.
                    |> map { _ in ShareControllerExternalStatus.progress(1.0) }
                    |> then(.single(.done))
                }
            }
            |> afterDisposed {
                processing.async { cleanupTempVideos() }
            }
        })
        let screen = context.sharedContext.makeShareScreen(context: context,
            params: ShareControllerParams(subject: subject, fromForeignApp: true, externalShare: false))
        screen.presentationArguments = ViewControllerPresentationArguments(presentationAnimation: .modalSheet)
        app.mainWindow.present(screen, on: .root, blockInteraction: false, completion: {})
    }
}
