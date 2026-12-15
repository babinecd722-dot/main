import Foundation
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

/// Owned by the signed-in application context. Both scene launch and a running
/// application's openURL path arrive here before Telegram's generic URL handler.
final class AorusShareHandoff {
    private let waiting = MetaDisposable()
    private var activeType: String?
    private var lastConsumed: String?

    deinit {
        waiting.dispose()
    }

    func handle(_ url: URL, in app: AuthorizedApplicationContext) -> Bool {
        guard url.scheme?.lowercased() == "aorusgram", url.host?.lowercased() == "handoff" else { return false }
        // Never forward malformed or expired tickets to a browser or a link preview.
        guard let packet = AorusSharePacket(url: url), packet.pasteboardType != activeType,
              packet.pasteboardType != lastConsumed else { return true }
        activeType = packet.pasteboardType
        whenUnlocked(app) { [weak self, weak app] in
            guard let self, let app else { return }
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
        _ = provider.loadDataRepresentation(forTypeIdentifier: type) { [weak self, weak app] data, _ in
            let items = data.flatMap { try? packet.decode($0) }
            DispatchQueue.main.async { [weak self, weak app] in
                guard let self, let app, self.activeType == type else { return }
                self.whenUnlocked(app) { [weak self, weak app] in
                    guard let self, let app, self.activeType == type else { return }
                    guard let items, board.changeCount == revision, packet.expires > Date() else {
                        self.failed(in: app)
                        return
                    }
                    self.activeType = nil
                    self.lastConsumed = type
                    if board.contains(pasteboardTypes: [type]) { board.items = [] }
                    self.present(items, in: app)
                }
            }
        }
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
        let subject = ShareControllerSubject.fromExternal(items.count, { peers, threads, stars, caption, account, silent in
            guard let first = peers.first else { return .fail(.generic) }
            let signals: [MTSignal] = items.map { item in
                if item.kind == .text, let text = String(data: item.data, encoding: .utf8) {
                    return MTSignal.single(["text": text])
                }
                let ext = (item.name as NSString).pathExtension
                let mime = UTType(filenameExtension: ext)?.preferredMIMEType ?? "application/octet-stream"
                let input: [String: Any] = ["data": item.data, "fileName": item.name,
                                            "mimeType": mime, "treatAsFile": item.kind != .photo]
                return MTSignal.single(input)
            }
            let state = account.stateManager
            return preparedShareItems(postbox: state.postbox, network: state.network, to: first, dataItems: signals)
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
                    |> map { ShareControllerExternalStatus.progress($0) }
                    |> then(.single(.done))
                }
            }
        })
        let screen = context.sharedContext.makeShareScreen(context: context,
            params: ShareControllerParams(subject: subject, fromForeignApp: true, externalShare: false))
        screen.presentationArguments = ViewControllerPresentationArguments(presentationAnimation: .modalSheet)
        app.mainWindow.present(screen, on: .root, blockInteraction: false, completion: {})
    }
}
