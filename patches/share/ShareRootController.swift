import UIKit
import UniformTypeIdentifiers

private enum ShareInput {
    typealias Item = AorusSharePacket.Item
    typealias Completion = (Result<Item, Error>) -> Void

    static func filename(_ suggested: String?, type: UTType) -> String {
        var name = ((suggested ?? "") as NSString).lastPathComponent
        name = name.components(separatedBy: .controlCharacters).joined().replacingOccurrences(of: "\\", with: "_")
        if ["", ".", "..", "/"].contains(name) { name = "file" }
        if (name as NSString).pathExtension.isEmpty, let ext = type.preferredFilenameExtension {
            name += "." + ext
        }
        return name
    }

    // Open provider URLs only inside their completion, while iOS grants access.
    static func file(_ url: URL, type: UTType, suggested: String?, kind: AorusSharePacket.Kind) throws -> Item {
        guard url.isFileURL else { throw AorusSharePacket.Failure.unsupported }
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        guard try url.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile == true else {
            throw AorusSharePacket.Failure.unsupported
        }
        let data = try Data(contentsOf: url, options: .alwaysMapped)
        let fileKind: AorusSharePacket.Kind = type.conforms(to: .archive) ? .file : kind
        return Item(name: filename(suggested ?? url.lastPathComponent, type: type), kind: fileKind, data: data)
    }

    static func load(_ provider: NSItemProvider, completion: @escaping Completion) {
        let types = provider.registeredTypeIdentifiers.compactMap { UTType($0) }
        // Files and third-party providers can offer an image preview alongside
        // the archive. Never send that preview in place of the document.
        let archive = types.first { $0.conforms(to: .archive) }
        let image = archive == nil ? types.first { $0.conforms(to: .image) } : nil
        let movie = archive == nil ? types.first { $0.conforms(to: .movie) } : nil
        let kind: AorusSharePacket.Kind = movie != nil ? .video : (image != nil ? .photo : .file)
        if provider.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) {
            provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { value, _ in
                if let url = value as? URL, url.isFileURL,
                   let item = try? file(url, type: UTType(filenameExtension: url.pathExtension) ?? .data,
                                        suggested: url.lastPathComponent, kind: kind) {
                    completion(.success(item))
                } else {
                    loadRepresentation(provider, types: types, image: image, movie: movie, completion: completion)
                }
            }
        } else {
            loadRepresentation(provider, types: types, image: image, movie: movie, completion: completion)
        }
    }

    static func loadRepresentation(_ provider: NSItemProvider, types: [UTType], image: UTType?,
                                   movie: UTType?, completion: @escaping Completion) {
        let fileType = types.first { $0.conforms(to: .archive) }
            ?? types.first { $0.conforms(to: .data) && !$0.conforms(to: .url) && !$0.conforms(to: .text) && !$0.conforms(to: .propertyList) }
        let type = movie ?? image ?? fileType
        let namedDocument = !((provider.suggestedName ?? "") as NSString).pathExtension.isEmpty
        if type == nil, !types.contains(.fileURL), types.contains(.url) {
            provider.loadItem(forTypeIdentifier: UTType.url.identifier, options: nil) { value, error in
                guard let url = value as? URL, !url.isFileURL else {
                    completion(.failure(error ?? AorusSharePacket.Failure.invalid))
                    return
                }
                completion(.success(Item(name: "link.txt", kind: .text, data: Data(url.absoluteString.utf8))))
            }
            return
        }
        if type == nil, !namedDocument, !types.contains(.fileURL),
           provider.canLoadObject(ofClass: NSString.self) {
            _ = provider.loadObject(ofClass: NSString.self) { value, error in
                guard let text = value as? String, !text.isEmpty else {
                    completion(.failure(error ?? AorusSharePacket.Failure.invalid))
                    return
                }
                completion(.success(Item(name: "text.txt", kind: .text, data: Data(text.utf8))))
            }
            return
        }
        guard let chosen = type ?? types.first(where: { !$0.conforms(to: .url) }) else {
            completion(.failure(AorusSharePacket.Failure.unsupported))
            return
        }
        let kind: AorusSharePacket.Kind = chosen.conforms(to: .movie) ? .video : (chosen.conforms(to: .image) ? .photo : .file)
        _ = provider.loadFileRepresentation(forTypeIdentifier: chosen.identifier) { url, _ in
            if let url, let item = try? file(url, type: chosen, suggested: provider.suggestedName, kind: kind) {
                completion(.success(item))
                return
            }
            _ = provider.loadDataRepresentation(forTypeIdentifier: chosen.identifier) { data, error in
                if let data {
                    completion(.success(Item(name: filename(provider.suggestedName, type: chosen), kind: kind, data: data)))
                } else if kind == .photo && provider.canLoadObject(ofClass: UIImage.self) {
                    _ = provider.loadObject(ofClass: UIImage.self) { value, error in
                        guard let bytes = (value as? UIImage)?.pngData() else {
                            completion(.failure(error ?? AorusSharePacket.Failure.invalid))
                            return
                        }
                        completion(.success(Item(name: "image.png", kind: .photo, data: bytes)))
                    }
                } else {
                    completion(.failure(error ?? AorusSharePacket.Failure.unsupported))
                }
            }
        }
    }
}

@objc(ShareRootController)
final class ShareRootController: UIViewController {
    private let message = UILabel()
    private let spinner = UIActivityIndicatorView(style: .large)
    private let progress = UIProgressView(progressViewStyle: .default)
    private let retry = UIButton(type: .system)
    private let russian = Locale.preferredLanguages.first?.hasPrefix("ru") == true
    private var started = false
    private var cancelled = false
    private var pending: AorusSharePacket?
    private var changeCount: Int?
    private var prepared: [AorusSharePacket.Item] = []
    private var preparation: Progress?
    private let processing = DispatchQueue(label: "Aorusgram.Share.Preparation", qos: .userInitiated)

    deinit {
        preparation?.cancel()
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        message.textAlignment = .center
        message.numberOfLines = 0
        message.font = UIFontMetrics(forTextStyle: .headline).scaledFont(for: .monospacedDigitSystemFont(ofSize: 17, weight: .semibold))
        message.adjustsFontForContentSizeCategory = true
        let cancel = UIButton(type: .close)
        cancel.accessibilityLabel = russian ? "Закрыть" : "Close"
        cancel.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(cancel)
        cancel.addTarget(self, action: #selector(close), for: .touchUpInside)
        retry.setTitle(russian ? "Повторить" : "Retry", for: .normal)
        retry.addTarget(self, action: #selector(begin), for: .touchUpInside)
        retry.isHidden = true
        progress.isHidden = true
        let stack = UIStackView(arrangedSubviews: [spinner, message, progress, retry])
        stack.axis = .vertical
        stack.spacing = 20
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        let margins = view.safeAreaLayoutGuide
        NSLayoutConstraint.activate([
            cancel.leadingAnchor.constraint(equalTo: margins.leadingAnchor, constant: 12),
            cancel.topAnchor.constraint(equalTo: margins.topAnchor, constant: 8),
            cancel.widthAnchor.constraint(equalToConstant: 44),
            cancel.heightAnchor.constraint(equalToConstant: 44),
            stack.leadingAnchor.constraint(equalTo: margins.leadingAnchor, constant: 24),
            stack.trailingAnchor.constraint(equalTo: margins.trailingAnchor, constant: -24),
            stack.centerYAnchor.constraint(equalTo: margins.centerYAnchor, constant: 24)
        ])
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        if !started { begin() }
    }

    @objc private func begin() {
        started = true
        progress.isHidden = true
        progress.progress = 0
        spinner.startAnimating()
        retry.isHidden = true
        message.text = russian ? "Подготовка…" : "Preparing…"
        if let pending, pending.expires > Date(), changeCount == UIPasteboard.general.changeCount {
            openHost(pending)
            return
        }
        let inputs = extensionContext?.inputItems.compactMap { $0 as? NSExtensionItem } ?? []
        let providers = inputs.flatMap { $0.attachments ?? [] }
        guard !providers.isEmpty else { failed(); return }
        prepared.removeAll(keepingCapacity: true)
        prepared.reserveCapacity(providers.count)
        read(providers[...])
    }

    private func read(_ remaining: ArraySlice<NSItemProvider>) {
        guard !cancelled else { return }
        if let provider = remaining.first {
            if remaining.count + prepared.count > 1 {
                let count = remaining.count + prepared.count
                message.text = russian ? "Подготовка • \(prepared.count + 1) из \(count)" : "Preparing • \(prepared.count + 1) of \(count)"
            }
            ShareInput.load(provider) { [weak self, processing] result in
                processing.async { [weak self] in
                    let next = result.map(AorusSharePhoto.prepare)
                    DispatchQueue.main.async { [weak self] in
                        guard let self, !self.cancelled else { return }
                        switch next {
                        case let .success(item):
                            self.prepared.append(item)
                            self.read(remaining.dropFirst())
                        case .failure: self.failed()
                        }
                    }
                }
            }
            return
        }
        let items = prepared
        prepared = []
        let job = Progress(totalUnitCount: 0)
        preparation = job
        processing.async { [weak self] in
            let packet = AorusSharePacket()
            let data = try? packet.encode(items, progress: job) { [weak self] percent in
                DispatchQueue.main.async { [weak self] in
                    guard let self, self.preparation === job, !job.isCancelled else { return }
                    self.progress.isHidden = false
                    self.progress.setProgress(Float(percent) / 100, animated: true)
                    self.message.text = self.russian ? "Подготовка • \(percent)%" : "Preparing • \(percent)%"
                }
            }
            DispatchQueue.main.async { [weak self] in
                guard let self, !self.cancelled else { return }
                self.preparation = nil
                guard let data, packet.expires > Date() else { self.failed(); return }
                let board = UIPasteboard.general
                board.setItems([[packet.pasteboardType: data]], options: [.localOnly: true, .expirationDate: packet.expires])
                guard board.contains(pasteboardTypes: [packet.pasteboardType]) else { self.failed(); return }
                self.pending = packet
                self.changeCount = board.changeCount
                self.openHost(packet)
            }
        }
    }

    // Follow Telegram's responder chain. Wait for the OS to report success before
    // completing the extension request, including when the host starts cold.
    private func openHost(_ packet: AorusSharePacket) {
        progress.isHidden = true
        message.text = russian ? "Открытие Aorusgram…" : "Opening Aorusgram…"
        let done: (Bool) -> Void = { [weak self] opened in
            DispatchQueue.main.async { [weak self] in
                guard let self, !self.cancelled else { return }
                if opened {
                    self.extensionContext?.completeRequest(returningItems: nil, completionHandler: nil)
                } else {
                    self.failed()
                }
            }
        }
        var responder: UIResponder? = self
        while let current = responder {
            if let app = current as? UIApplication {
                app.open(packet.url, options: [:], completionHandler: done)
                return
            }
            responder = current.next
        }
        guard let context = extensionContext else { failed(); return }
        context.open(packet.url, completionHandler: done)
    }

    private func failed() {
        prepared = []
        progress.isHidden = true
        spinner.stopAnimating()
        message.text = russian ? "Не удалось передать вложения в Aorusgram. Повторите попытку или прикрепите файл в чате." : "Could not share to Aorusgram. Try again or attach the file in the chat."
        retry.isHidden = false
    }

    @objc private func close() {
        cancelled = true
        preparation?.cancel()
        prepared = []
        let board = UIPasteboard.general
        if let pending, board.changeCount == changeCount, board.contains(pasteboardTypes: [pending.pasteboardType]) {
            board.items = []
        }
        extensionContext?.cancelRequest(withError: CocoaError(.userCancelled))
    }
}
