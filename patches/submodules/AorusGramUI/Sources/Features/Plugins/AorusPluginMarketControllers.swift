import Foundation
import UIKit
import Display
import AccountContext
import TelegramPresentationData
import AorusGram

// The plugin Market: the catalog under the Plugins | Market switch, the full-height sheet a
// plugin opens into, what installing, updating and removing one does, and the author's own
// list of what they published.
//
// Everything Telegram-shaped these screens need — its glass, a person's avatar and name, the
// badge roster, opening a profile — comes through `AorusPluginMarketHost`
// (AorusPluginMarketHost.swift), which `AorusPluginMarketBridge.swift` implements. That keeps
// this file UIKit and our own types only, so the preflight type-checks it against the SDK
// rather than leaving it to Bazel.

// MARK: - Words

/// Every string the Market screens show, in one place, through the shared table.
enum AorusPluginMarketText {
    static var market: String { aorusL("Маркет", "Market") }
    static var myPlugins: String { aorusL("Мои плагины", "My Plugins") }
    static var loading: String { aorusL("Загрузка…", "Loading…") }
    static func updateAvailable(_ value: String) -> String { aorusL("Доступно обновление · %@", "Update available · %@").replacingOccurrences(of: "%@", with: value) }
    static var loadFailed: String { aorusL("Не удалось загрузить Маркет", "Couldn't load the Market") }
    static var checkConnection: String { aorusL("Проверьте подключение и попробуйте ещё раз.", "Check your connection and try again.") }
    static var tryAgain: String { aorusL("Повторить", "Try Again") }
    static var empty: String { aorusL("В Маркете пока пусто", "The Market is empty for now") }
    static var install: String { aorusL("Установить", "Install") }
    static var update: String { aorusL("Обновить", "Update") }
    static var delete: String { aorusL("Удалить", "Delete") }
    static var open: String { aorusL("Открыть", "Open") }
    static var installed: String { aorusL("Установлен", "Installed") }
    static var yours: String { aorusL("Ваш", "Yours") }
    static var description: String { aorusL("Описание", "Description") }
    static var more: String { aorusL("ещё", "more") }
    static var author: String { aorusL("Автор", "Author") }
    static var permissions: String { aorusL("Разрешения", "Permissions") }
    static var noPermissions: String { aorusL("Дополнительные разрешения не требуются", "No additional permissions are required") }
    static func version(_ value: String) -> String { aorusL("Версия %@", "Version %@").replacingOccurrences(of: "%@", with: value) }
    static func updated(_ value: String) -> String { aorusL("Обновлён %@", "Updated %@").replacingOccurrences(of: "%@", with: value) }
    static var installedOff: String { aorusL("Установлен и выключен. Включите его в «Плагинах», когда будете готовы.", "Installed and switched off. Turn it on in Plugins when you're ready.") }
    static func updatedOff(_ value: String) -> String { aorusL("Обновлён до %@. Плагин выключен, чтобы вы проверили, что может новая версия.", "Updated to %@. The plugin is off so you can review what the new version may do.").replacingOccurrences(of: "%@", with: value) }
    static func installedVersion(_ value: String) -> String { aorusL("Установлена версия %@", "Version %@ is installed").replacingOccurrences(of: "%@", with: value) }
    static var ownPlugin: String { aorusL("Это ваш плагин. Изменить его и опубликовать новую версию можно в «Моих плагинах».", "This is your plugin. Change it and publish a new version from My Plugins.") }
    static var manageInMarket: String { aorusL("Управление в Маркете", "Manage in Market") }
    static var deletePlugin: String { aorusL("Удалить плагин", "Delete plugin") }
    static func deleteFromMarket(_ name: String) -> String { aorusL("Все версии «%@» будут удалены из Маркета вместе с иконкой. Копия на этом телефоне останется.", "Every version of “%@” will be removed from the Market along with its icon. The copy on this phone stays.").replacingOccurrences(of: "%@", with: name) }
    static var pluginDeleted: String { aorusL("Плагин удалён", "Plugin deleted") }
    static var deleting: String { aorusL("Удаление…", "Deleting…") }
    static var updating: String { aorusL("Обновление…", "Updating…") }
    static var integrityFailed: String { aorusL("Загруженный код не совпадает с одобренным в Маркете. Попробуйте позже.", "The downloaded code doesn't match the version the Market approved. Try again later.") }
    static var turnOn: String { aorusL("Включить", "Turn On") }
    static var deleteConfirm: String { aorusL("Удалить плагин?", "Delete the plugin?") }
    static var installFailed: String { aorusL("Не удалось установить", "Couldn't install") }
    static func userId(_ value: Int64) -> String { aorusL("Пользователь %@", "User %@").replacingOccurrences(of: "%@", with: String(value)) }
    static var commandsTitle: String { aorusL("Команды в чате", "Chat commands") }
    static var commandsBody: String { aorusL("Разрешает добавлять команды, которые вы вводите в поле сообщения.", "Allows commands you type in the message field.") }
    static var clipboardTitle: String { aorusL("Буфер обмена", "Clipboard") }
    static var clipboardBody: String { aorusL("Разрешает читать и изменять содержимое буфера обмена.", "Allows reading and changing the clipboard.") }
    static var fileSharingTitle: String { aorusL("Выбор файлов и «Поделиться»", "File picker and sharing") }
    static var fileSharingBody: String { aorusL("Разрешает открывать системное окно выбора файлов и меню «Поделиться».", "Allows opening the system file picker and the share sheet.") }
    static var sendFilesTitle: String { aorusL("Отправка файлов", "Send files") }
    static var sendFilesBody: String { aorusL("Разрешает отправлять файлы плагина документами от текущего аккаунта.", "Allows sending the plugin's files as documents from the current account.") }
    static var appearanceTitle: String { aorusL("Оформление и интерфейс", "Appearance and interface") }
    static var appearanceBody: String { aorusL("Разрешает менять оформление и иконки приложения, открывать его экраны и добавлять вкладки в нижнюю панель. Также позволяет устанавливать и экспортировать плагины.", "Allows changing the app's appearance and icons, opening its screens and adding tabs to the bottom bar. Also allows installing and exporting plugins.") }
    static var pluginScreensTitle: String { aorusL("Вкладки и экраны плагина", "Plugin tabs and screens") }
    static var pluginScreensBody: String { aorusL("Разрешает плагину показывать собственные вкладки и экраны из нативных элементов.", "Allows the plugin to show its own tabs and screens built from native controls.") }
    static var commandRepliesTitle: String { aorusL("Ответы на команды", "Command replies") }
    static var commandRepliesBody: String { aorusL("Разрешает команде отвечать в том чате, где её ввели. Отправлять другие сообщения это разрешение не даёт.", "Allows a command to reply in the chat where it was typed. It does not allow sending other messages.") }
    static var webSocketTitle: String { aorusL("Подключения WebSocket", "WebSocket connections") }
    static var webSocketBody: String { aorusL("Разрешает держать открытыми до двух подключений WebSocket одновременно.", "Allows keeping up to two WebSocket connections open at a time.") }
    static func published(_ value: String) -> String { aorusL("Опубликован · %@", "Published · %@").replacingOccurrences(of: "%@", with: value) }
    static var underReview: String { aorusL("Ваш плагин на модерации", "Your plugin is under review") }
    static var rejected: String { aorusL("Плагин отклонён", "Plugin rejected") }
    static var takenDown: String { aorusL("Плагин снят с публикации", "Plugin taken down") }
    static var banned: String { aorusL("Публикация недоступна: автор заблокирован", "Publishing unavailable: author is banned") }
    static var codeOnlyOnDevice: String { aorusL("Код этой версии есть только на устройстве, с которого её опубликовали.", "The code of this version is only on the device it was published from.") }
    static var noConnection: String { aorusL("Нет соединения с Маркетом.", "No connection to the Market.") }
    static var serverUnavailable: String { aorusL("Маркет не ответил. Попробуйте позже.", "The Market didn't answer. Try again later.") }
    static var unavailable: String { aorusL("Маркет недоступен для этой лицензии.", "The Market isn't available for this licence.") }
    static var tooLarge: String { aorusL("Код больше 512 КБ.", "The code is larger than 512 KB.") }
    static func codeRejected(_ value: String) -> String { aorusL("Код не принят: %@", "The code wasn't accepted: %@").replacingOccurrences(of: "%@", with: value) }

    /// What went wrong, in words, for any error the Market paths can end in.
    static func message(for error: Error) -> String {
        guard let error = error as? AorusPluginMarketError else { return error.localizedDescription }
        switch error {
        case .network: return noConnection
        case .authorBanned: return banned
        case .unauthorized, .unavailable: return unavailable
        case .tooLarge: return tooLarge
        case .integrity: return integrityFailed
        case let .invalidSource(reason): return codeRejected(reason.isEmpty ? "invalid_source" : reason)
        case .notFound: return serverUnavailable
        case .versionExists, .notOwner, .invalid, .server, .malformedResponse: return serverUnavailable
        }
    }
}

// MARK: - Install state

/// Where a catalog card stands against what is installed here.
enum AorusPluginMarketInstallState {
    case notInstalled
    case installed(AorusPluginManifest)
    case updatable(AorusPluginManifest)
    case own(AorusPluginManifest)

    static func of(_ card: AorusPluginMarketCard) -> AorusPluginMarketInstallState {
        guard let manifest = AorusPluginStore.shared.plugin(marketId: card.id), let link = manifest.market else { return .notInstalled }
        if link.isOwn { return .own(manifest) }
        return AorusPluginSemVer.isNewer(card.version, than: link.version) ? .updatable(manifest) : .installed(manifest)
    }
}

/// The last catalog loaded, so the plugins list can say which installed plugins have updates
/// without asking the network itself.
final class AorusPluginMarketCatalog {
    static let shared = AorusPluginMarketCatalog()
    /// Posted on the main queue, with the Market id under "id", when the author has taken one
    /// of their plugins out of the Market.
    static let removedNotification = Notification.Name("aorusgram.plugins.market.removed")
    private(set) var cards: [AorusPluginMarketCard] = []

    func store(_ cards: [AorusPluginMarketCard]) {
        self.cards = cards
    }

    func remove(id: String) {
        cards.removeAll { $0.id == id }
        NotificationCenter.default.post(name: Self.removedNotification, object: nil, userInfo: ["id": id])
    }

    func card(id: String) -> AorusPluginMarketCard? {
        return cards.first { $0.id == id }
    }
}

// MARK: - Installing

/// What installing, updating and removing a Market plugin does to the plugins here.
///
/// An installed plugin arrives switched off, under the Market's name, description and
/// version, and turning it on shows the same permission review as any other plugin. An
/// update replaces the code, which switches the plugin off and revokes what it was allowed —
/// new code never inherits grants — and the person is offered the review again.
enum AorusPluginMarketInstaller {
    static func install(_ card: AorusPluginMarketCard, completion: @escaping (Result<AorusPluginManifest, Error>) -> Void) {
        AorusPluginMarketClient.shared.source(id: card.id, version: card.version) { result in
            switch result {
            case let .failure(error):
                completion(.failure(error))
            case let .success(source):
                // Only the code the Market reviewed is installed, byte for byte.
                guard card.matches(source: source) else {
                    completion(.failure(AorusPluginMarketError.integrity))
                    return
                }
                var manifest = AorusPluginManifest(
                    name: card.name,
                    summary: card.description,
                    version: card.version,
                    accent: accent(for: card.id),
                    isEnabled: false
                )
                manifest.market = AorusPluginMarketLink(id: card.id, version: card.version, authorId: card.authorId, isOwn: false, hasIcon: card.hasIcon)
                do {
                    try AorusPluginStore.shared.save(AorusPluginRecord(manifest: manifest, source: source))
                    AorusPluginMarketClient.shared.recordInstalledDownload(id: card.id)
                    completion(.success(AorusPluginStore.shared.manifest(id: manifest.id) ?? manifest))
                } catch {
                    completion(.failure(error))
                }
            }
        }
    }

    /// The new version in place of the old. `wasEnabled` says whether to offer the review.
    static func update(_ manifest: AorusPluginManifest, to card: AorusPluginMarketCard, completion: @escaping (Result<(manifest: AorusPluginManifest, wasEnabled: Bool), Error>) -> Void) {
        AorusPluginMarketClient.shared.source(id: card.id, version: card.version) { result in
            switch result {
            case let .failure(error):
                completion(.failure(error))
            case let .success(source):
                guard card.matches(source: source) else {
                    completion(.failure(AorusPluginMarketError.integrity))
                    return
                }
                guard var record = AorusPluginStore.shared.load(id: manifest.id) else {
                    completion(.failure(AorusPluginStoreError.notFound))
                    return
                }
                let wasEnabled = record.manifest.isEnabled
                AorusPluginRuntimeManager.shared.stop(id: manifest.id)
                record.source = source
                record.manifest.name = card.name
                record.manifest.summary = card.description
                record.manifest.version = card.version
                record.manifest.market = AorusPluginMarketLink(id: card.id, version: card.version, authorId: card.authorId, isOwn: false, hasIcon: card.hasIcon)
                do {
                    try AorusPluginStore.shared.save(record)
                    AorusPluginMarketClient.shared.recordInstalledDownload(id: card.id)
                    completion(.success((AorusPluginStore.shared.manifest(id: manifest.id) ?? record.manifest, wasEnabled)))
                } catch {
                    completion(.failure(error))
                }
            }
        }
    }

    static func remove(_ manifest: AorusPluginManifest) {
        AorusPluginRuntimeManager.shared.stop(id: manifest.id)
        try? AorusPluginStore.shared.delete(id: manifest.id)
    }

    /// A tile colour of its own for every Market plugin, the same one on every phone.
    static func accent(for id: String) -> String {
        let palette = AorusPluginAccent.all
        var hash: UInt32 = 5381
        for byte in id.utf8 { hash = (hash &* 33) &+ UInt32(byte) }
        return palette[Int(hash % UInt32(palette.count))]
    }
}

// MARK: - Drawing

enum AorusPluginMarketDrawing {
    static func color(_ hex: String) -> UIColor {
        guard let value = UInt32(AorusPluginAccent.normalized(hex), radix: 16) else { return .systemPurple }
        return UIColor(red: CGFloat((value >> 16) & 0xff) / 255, green: CGFloat((value >> 8) & 0xff) / 255, blue: CGFloat(value & 0xff) / 255, alpha: 1)
    }

    private static let placeholders = NSCache<NSString, UIImage>()

    /// The picture for a plugin that has none of its own. Not a letter on a colour — that reads
    /// as a contact with no photo — but a tile of its own: the plugin's colour as a diagonal
    /// gradient lit from the top corner, a large puzzle piece pressed faintly into it, and the
    /// puzzle piece itself in the middle, so a plugin without an icon still looks finished.
    static func placeholder(id: String, side: CGFloat) -> UIImage {
        let key = "\(id)|\(Int(side))" as NSString
        if let cached = placeholders.object(forKey: key) { return cached }
        let base = color(AorusPluginMarketInstaller.accent(for: id))
        var hue: CGFloat = 0, saturation: CGFloat = 0, brightness: CGFloat = 0, alpha: CGFloat = 0
        base.getHue(&hue, saturation: &saturation, brightness: &brightness, alpha: &alpha)
        func shifted(_ amount: CGFloat, saturation delta: CGFloat, brightness lift: CGFloat) -> UIColor {
            var shiftedHue = hue + amount
            if shiftedHue < 0 { shiftedHue += 1 }
            if shiftedHue > 1 { shiftedHue -= 1 }
            return UIColor(hue: shiftedHue, saturation: min(1, max(0, saturation + delta)), brightness: min(1, max(0, brightness + lift)), alpha: 1)
        }
        let format = UIGraphicsImageRendererFormat()
        format.opaque = false
        let image = UIGraphicsImageRenderer(size: CGSize(width: side, height: side), format: format).image { renderer in
            let context = renderer.cgContext
            let space = CGColorSpaceCreateDeviceRGB()
            let colors = [shifted(-0.035, saturation: -0.14, brightness: 0.16), base, shifted(0.045, saturation: 0.06, brightness: -0.2)]
            if let gradient = CGGradient(colorsSpace: space, colors: colors.map { $0.cgColor } as CFArray, locations: [0, 0.55, 1]) {
                context.drawLinearGradient(gradient, start: .zero, end: CGPoint(x: side, y: side), options: [])
            }
            // Light from the top corner, the way the system draws its own tiles.
            if let glow = CGGradient(colorsSpace: space, colors: [UIColor.white.withAlphaComponent(0.34).cgColor, UIColor.white.withAlphaComponent(0).cgColor] as CFArray, locations: [0, 1]) {
                context.drawRadialGradient(glow, startCenter: CGPoint(x: side * 0.22, y: side * 0.12), startRadius: 0, endCenter: CGPoint(x: side * 0.22, y: side * 0.12), endRadius: side * 0.85, options: [])
            }
            let symbol = "puzzlepiece.extension.fill"
            // The watermark: the same piece, much larger, turned a little and barely there.
            if let mark = UIImage(systemName: symbol, withConfiguration: UIImage.SymbolConfiguration(pointSize: side * 0.78, weight: .bold))?
                .withTintColor(UIColor.white.withAlphaComponent(0.13), renderingMode: .alwaysOriginal) {
                context.saveGState()
                context.translateBy(x: side * 0.74, y: side * 0.76)
                context.rotate(by: -0.26)
                mark.draw(in: CGRect(x: -mark.size.width / 2, y: -mark.size.height / 2, width: mark.size.width, height: mark.size.height))
                context.restoreGState()
            }
            if let glyph = UIImage(systemName: symbol, withConfiguration: UIImage.SymbolConfiguration(pointSize: side * 0.36, weight: .semibold))?
                .withTintColor(.white, renderingMode: .alwaysOriginal) {
                context.saveGState()
                context.setShadow(offset: CGSize(width: 0, height: side * 0.018), blur: side * 0.06, color: UIColor.black.withAlphaComponent(0.2).cgColor)
                glyph.draw(in: CGRect(x: (side - glyph.size.width) / 2, y: (side - glyph.size.height) / 2, width: glyph.size.width, height: glyph.size.height))
                context.restoreGState()
            }
        }
        placeholders.setObject(image, forKey: key)
        return image
    }

    /// The average colour of a picture, for the header wash behind a plugin's icon.
    static func averageColor(of image: UIImage) -> UIColor? {
        guard let cgImage = image.cgImage else { return nil }
        var pixel = [UInt8](repeating: 0, count: 4)
        guard let context = CGContext(data: &pixel, width: 1, height: 1, bitsPerComponent: 8, bytesPerRow: 4,
                                      space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        context.interpolationQuality = .medium
        context.draw(cgImage, in: CGRect(x: 0, y: 0, width: 1, height: 1))
        guard pixel[3] > 0 else { return nil }
        return UIColor(red: CGFloat(pixel[0]) / 255, green: CGFloat(pixel[1]) / 255, blue: CGFloat(pixel[2]) / 255, alpha: 1)
    }

    /// A glyph tile the size of a settings row's, for a permission.
    static func permissionTile(symbol: String, color: UIColor, side: CGFloat = 30) -> UIImage? {
        let configuration = UIImage.SymbolConfiguration(pointSize: side * 0.55, weight: .semibold)
        let glyph = UIImage(systemName: symbol, withConfiguration: configuration) ?? UIImage(systemName: AorusPluginIcon.fallback, withConfiguration: configuration)
        let format = UIGraphicsImageRendererFormat()
        format.opaque = false
        return UIGraphicsImageRenderer(size: CGSize(width: side, height: side), format: format).image { context in
            UIBezierPath(roundedRect: CGRect(x: 0, y: 0, width: side, height: side), cornerRadius: side * 0.27).addClip()
            context.cgContext.setFillColor(color.cgColor)
            context.cgContext.fill(CGRect(x: 0, y: 0, width: side, height: side))
            guard let glyph else { return }
            let size = glyph.size
            glyph.withTintColor(.white, renderingMode: .alwaysOriginal).draw(in: CGRect(x: (side - size.width) / 2, y: (side - size.height) / 2, width: size.width, height: size.height))
        }
    }

    /// How a Market permission key is shown: a glyph, a colour, a title and what it allows.
    static func permission(_ key: String) -> (symbol: String, color: UIColor, title: String, body: String)? {
        switch key {
        case "plugin.perm.commands":
            return ("command", .systemIndigo, AorusPluginMarketText.commandsTitle, AorusPluginMarketText.commandsBody)
        case "plugin.perm.clipboard":
            return ("doc.on.clipboard", .systemGray, AorusPluginMarketText.clipboardTitle, AorusPluginMarketText.clipboardBody)
        // Newer keys that cover part of a local grant, or share one with an older key, have
        // words of their own: a card never shows two rows under one name.
        case "plugin.perm.dialogs":
            return ("square.and.arrow.up.fill", .systemBlue, AorusPluginMarketText.fileSharingTitle, AorusPluginMarketText.fileSharingBody)
        case "plugin.perm.send_messages":
            return ("doc.fill", .systemBlue, AorusPluginMarketText.sendFilesTitle, AorusPluginMarketText.sendFilesBody)
        case "plugin.perm.app_customization":
            return ("paintbrush.fill", .systemPink, AorusPluginMarketText.appearanceTitle, AorusPluginMarketText.appearanceBody)
        case "plugin.perm.custom_ui":
            return ("rectangle.stack.fill", .systemTeal, AorusPluginMarketText.pluginScreensTitle, AorusPluginMarketText.pluginScreensBody)
        case "plugin.perm.outgoing_messages":
            return ("arrowshape.turn.up.left.fill", .systemOrange, AorusPluginMarketText.commandRepliesTitle, AorusPluginMarketText.commandRepliesBody)
        case "plugin.perm.websocket":
            return ("arrow.left.arrow.right", .systemGreen, AorusPluginMarketText.webSocketTitle, AorusPluginMarketText.webSocketBody)
        default:
            break
        }
        guard let local = AorusPluginMarketPermission.local(key) else { return nil }
        let style: (symbol: String, color: UIColor)
        switch local {
        case .sendMessages: style = ("paperplane.fill", .systemBlue)
        case .outgoingMessages: style = ("text.bubble.fill", .systemOrange)
        case .incomingMessages: style = ("tray.full.fill", .systemTeal)
        case .messageHistory: style = ("clock.fill", .systemPurple)
        case .network: style = ("globe", .systemBlue)
        case .mtproto: style = ("antenna.radiowaves.left.and.right", .systemPurple)
        case .screenEffects: style = ("sparkles", .systemPink)
        case .accountSwitching: style = ("person.2.fill", .systemGreen)
        case .connectionControl: style = ("network", .systemGreen)
        case .appCustomization: style = ("slider.horizontal.3", .systemGray)
        case .artificialIntelligence: style = ("brain.head.profile", .systemPurple)
        case .inAppBrowser: style = ("safari.fill", .systemBlue)
        case .customUI: style = ("square.grid.2x2.fill", .systemTeal)
        case .contextMenu: style = ("list.bullet", .systemOrange)
        default: style = (AorusPluginIcon.fallback, .systemGray)
        }
        return (style.symbol, style.color, permissionTitle(local), permissionSummary(local))
    }
}

// MARK: - The Plugins | Market switch

/// The two-segment glass switch that stands where the screen's title was: Telegram's own glass
/// capsule, the same height as the buttons beside it, with a lens on the segment that is on.
///
/// It is held and dragged the way Telegram's tab bar is: a finger on the switch lifts the lens
/// over the segment under it, the lens follows the finger with a selection tick on every segment it
/// reaches, and letting go picks the segment under the lens, which settles there with a spring.
/// A tap is the same gesture without the drag.
final class AorusPluginModeSwitch: UIControl {
    private static let height: CGFloat = 40
    private static let inset: CGFloat = 4
    /// How much the lens and the segment under it grow while held.
    private static let liftedLensScale: CGFloat = 1.1
    private static let liftedContentScale: CGFloat = 1.08

    private final class SegmentLabel: UILabel {
        var activate: (() -> Bool)?

        override func accessibilityActivate() -> Bool {
            return activate?() ?? false
        }
    }

    private struct SegmentContent {
        let container: UIView
        let icon: UIImageView
        let label: SegmentLabel
    }

    private struct Segment {
        let regular: SegmentContent
        let selected: SegmentContent
    }

    /// A held finger: where the lens and the finger started, where the lens is now, and the
    /// segment under it.
    private struct Drag {
        let startCenter: CGFloat
        let startLocation: CGFloat
        var center: CGFloat
        var hovered: Int
        var followsFinger = false
    }

    private let glass: UIView & AorusPluginGlassBackground
    private let lens = UIView()
    private let selectedContent = UIView()
    private let lensMask = UIView()
    private var glassLayout: (size: CGSize, isDark: Bool)?
    private var segments: [Segment] = []
    private var theme: PresentationTheme
    private var drag: Drag?
    private let feedback = UISelectionFeedbackGenerator()
    private(set) var selectedIndex = 0
    var onChange: ((Int) -> Void)?

    init(host: AorusPluginMarketHost, items: [(title: String, symbol: String)], theme: PresentationTheme) {
        self.glass = host.makeGlassBackground()
        self.theme = theme
        super.init(frame: .zero)
        glass.isUserInteractionEnabled = false
        addSubview(glass)
        lens.isUserInteractionEnabled = false
        lens.layer.shadowColor = UIColor.black.cgColor
        lens.layer.shadowOffset = CGSize(width: 0, height: 2)
        lens.layer.shadowRadius = 8
        lens.layer.shadowOpacity = 0
        addSubview(lens)
        selectedContent.isUserInteractionEnabled = false
        selectedContent.accessibilityElementsHidden = true
        lensMask.backgroundColor = .white
        selectedContent.mask = lensMask
        for (index, item) in items.enumerated() {
            func makeContent() -> SegmentContent {
                let container = UIView()
                container.isUserInteractionEnabled = false
                let icon = UIImageView(image: UIImage(systemName: item.symbol, withConfiguration: UIImage.SymbolConfiguration(pointSize: 14, weight: .semibold)))
                icon.contentMode = .center
                let label = SegmentLabel()
                label.text = item.title
                label.font = aorusUIFont(15, .semibold)
                container.addSubview(icon)
                container.addSubview(label)
                return SegmentContent(container: container, icon: icon, label: label)
            }
            let regular = makeContent()
            let selected = makeContent()
            regular.label.activate = { [weak self] in
                guard let self else { return false }
                self.selectFromUser(index)
                return true
            }
            addSubview(regular.container)
            selectedContent.addSubview(selected.container)
            segments.append(Segment(regular: regular, selected: selected))
        }
        addSubview(selectedContent)
        isAccessibilityElement = false
        let press = UILongPressGestureRecognizer(target: self, action: #selector(pressed(_:)))
        press.minimumPressDuration = 0
        press.allowableMovement = .greatestFiniteMagnitude
        addGestureRecognizer(press)
        applyColors()
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    private func segmentWidth(_ index: Int) -> CGFloat {
        let label = segments[index].regular.label
        return ceil(label.intrinsicContentSize.width) + 18 + 6 + 28
    }

    override var intrinsicContentSize: CGSize {
        let width = segments.indices.reduce(Self.inset * 2) { $0 + segmentWidth($1) }
        return CGSize(width: width, height: Self.height)
    }

    override func sizeThatFits(_ size: CGSize) -> CGSize {
        return intrinsicContentSize
    }

    /// The capsule, and each segment's frame in it.
    private func layoutFrames() -> (capsule: CGRect, segments: [CGRect]) {
        let size = intrinsicContentSize
        let capsule = CGRect(origin: CGPoint(x: floor((bounds.width - size.width) / 2), y: floor((bounds.height - size.height) / 2)), size: size)
        var frames: [CGRect] = []
        var x = capsule.minX + Self.inset
        for index in segments.indices {
            let width = segmentWidth(index)
            frames.append(CGRect(x: x, y: capsule.minY, width: width, height: size.height))
            x += width
        }
        return (capsule, frames)
    }

    /// The segment whose span holds `x`; past either end, the one at that end.
    private func segmentIndex(at x: CGFloat, in frames: [CGRect]) -> Int {
        for (index, frame) in frames.enumerated() where x < frame.maxX {
            return index
        }
        return max(0, frames.count - 1)
    }

    /// The presentation frame moves between the centers and widths of the two segments.
    /// A mask over the selected copy gives each letter and glyph the color under the lens.
    private func lensGeometry(at x: CGFloat, in frames: [CGRect]) -> (center: CGFloat, width: CGFloat) {
        guard let first = frames.first, let last = frames.last else { return (0, 0) }
        let center = min(max(x, first.midX), last.midX)
        for (left, right) in zip(frames, frames.dropFirst()) where center <= right.midX {
            let fraction = (center - left.midX) / max(1, right.midX - left.midX)
            return (center, left.width + (right.width - left.width) * fraction)
        }
        return (center, last.width)
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        let (capsule, frames) = layoutFrames()
        let isDark = theme.aorusGlassListTheme.overallDarkAppearance
        glass.frame = capsule
        if glassLayout?.size != capsule.size || glassLayout?.isDark != isDark {
            glassLayout = (capsule.size, isDark)
            glass.updateGlass(size: capsule.size, cornerRadius: capsule.height / 2, isDark: isDark)
        }
        selectedContent.frame = bounds
        guard frames.indices.contains(selectedIndex) else { return }
        let geometry = lensGeometry(at: drag?.center ?? frames[selectedIndex].midX, in: frames)
        for (index, segment) in segments.enumerated() {
            let frame = frames[index]
            let labelWidth = ceil(segment.regular.label.intrinsicContentSize.width)
            let start = (frame.width - (18 + 6 + labelWidth)) / 2
            let influence = max(0, 1 - abs(frame.midX - geometry.center) / max(1, (frame.width + geometry.width) / 2))
            let scale = drag == nil ? 1 : 1 + (Self.liftedContentScale - 1) * influence
            for content in [segment.regular, segment.selected] {
                content.container.bounds = CGRect(origin: .zero, size: frame.size)
                content.container.center = CGPoint(x: frame.midX, y: frame.midY)
                content.icon.frame = CGRect(x: start, y: 0, width: 18, height: frame.height)
                content.label.frame = CGRect(x: start + 24, y: 0, width: labelWidth, height: frame.height)
                content.container.transform = CGAffineTransform(scaleX: scale, y: scale)
            }
        }
        let lensHeight = capsule.height - Self.inset * 2
        let transform = drag == nil ? CGAffineTransform.identity : CGAffineTransform(scaleX: Self.liftedLensScale, y: Self.liftedLensScale)
        for view in [lens, lensMask] {
            view.bounds = CGRect(origin: .zero, size: CGSize(width: geometry.width, height: lensHeight))
            view.center = CGPoint(x: geometry.center, y: capsule.midY)
            view.layer.cornerRadius = lensHeight / 2
            view.transform = transform
        }
        lens.layer.shadowOpacity = drag != nil ? (isDark ? 0.32 : 0.14) : 0
    }

    func update(theme: PresentationTheme) {
        self.theme = theme
        applyColors()
        setNeedsLayout()
    }

    private func applyColors() {
        let glassTheme = theme.aorusGlassListTheme
        let palette = glassTheme.list
        lens.backgroundColor = palette.itemPrimaryTextColor.withAlphaComponent(glassTheme.overallDarkAppearance ? 0.14 : 0.08)
        for (index, segment) in segments.enumerated() {
            segment.regular.icon.tintColor = palette.itemPrimaryTextColor
            segment.regular.label.textColor = palette.itemPrimaryTextColor
            segment.selected.icon.tintColor = palette.itemAccentColor
            segment.selected.label.textColor = palette.itemAccentColor
            segment.regular.label.accessibilityTraits = index == selectedIndex ? [.button, .selected] : [.button]
            segment.regular.label.isAccessibilityElement = true
        }
    }

    private func animateChanges(_ changes: @escaping () -> Void) {
        if UIAccessibility.isReduceMotionEnabled {
            changes()
            return
        }
        UIView.animate(withDuration: 0.42, delay: 0, usingSpringWithDamping: 0.78, initialSpringVelocity: 0.4, options: [.beginFromCurrentState, .allowUserInteraction], animations: changes)
    }

    func setSelectedIndex(_ index: Int, animated: Bool) {
        guard index != selectedIndex, segments.indices.contains(index) else { return }
        selectedIndex = index
        let changes = {
            self.applyColors()
            self.setNeedsLayout()
            self.layoutIfNeeded()
        }
        if animated {
            animateChanges(changes)
        } else {
            changes()
        }
    }

    private func selectFromUser(_ index: Int) {
        let changed = index != selectedIndex
        drag = nil
        selectedIndex = index
        animateChanges {
            self.applyColors()
            self.setNeedsLayout()
            self.layoutIfNeeded()
        }
        if changed {
            onChange?(index)
            sendActions(for: .valueChanged)
        }
    }

    @objc private func pressed(_ recognizer: UILongPressGestureRecognizer) {
        let frames = layoutFrames().segments
        guard !frames.isEmpty else { return }
        let x = recognizer.location(in: self).x
        switch recognizer.state {
        case .began:
            let index = segmentIndex(at: x, in: frames)
            feedback.prepare()
            if index != selectedIndex {
                feedback.selectionChanged()
            }
            drag = Drag(startCenter: frames[index].midX, startLocation: x, center: frames[index].midX, hovered: index)
            animateChanges {
                self.applyColors()
                self.setNeedsLayout()
                self.layoutIfNeeded()
            }
        case .changed:
            guard var current = drag else { return }
            if !current.followsFinger {
                current.followsFinger = true
                lens.layer.removeAllAnimations()
                lensMask.layer.removeAllAnimations()
                for segment in segments {
                    segment.regular.container.layer.removeAllAnimations()
                    segment.selected.container.layer.removeAllAnimations()
                }
            }
            current.center = current.startCenter + (x - current.startLocation)
            let hovered = segmentIndex(at: current.center, in: frames)
            let reachedAnother = hovered != current.hovered
            current.hovered = hovered
            drag = current
            if reachedAnother {
                feedback.selectionChanged()
                feedback.prepare()
            }
            // There is no queued animation between touch samples. The lens follows this point.
            setNeedsLayout()
            layoutIfNeeded()
        case .ended:
            guard let current = drag else { return }
            selectFromUser(segmentIndex(at: current.startCenter + (x - current.startLocation), in: frames))
        case .cancelled, .failed:
            guard drag != nil else { return }
            drag = nil
            animateChanges {
                self.applyColors()
                self.setNeedsLayout()
                self.layoutIfNeeded()
            }
        default:
            break
        }
    }
}

// MARK: - Ratings

enum AorusPluginMarketStatsText {
    static var likes: String { aorusL("Нравится", "Likes") }
    static var dislikes: String { aorusL("Не нравится", "Dislikes") }
    static var downloads: String { aorusL("Скачивания", "Downloads") }

    /// 950, 1,2K, 3,4M — short enough for a row, in the reader's own number format.
    static func count(_ value: Int) -> String {
        return value.formatted(.number.notation(.compactName))
    }
}

/// A plugin's totals on its row in the catalog: likes, dislikes and downloads, each a small
/// glyph and a figure, read as one line.
final class AorusPluginMarketStatsView: UIView {
    private static let symbols = ["hand.thumbsup.fill", "hand.thumbsdown.fill", "arrow.down.circle.fill"]
    private let items: [(icon: UIImageView, label: UILabel)] = AorusPluginMarketStatsView.symbols.map { symbol -> (icon: UIImageView, label: UILabel) in
        let icon = UIImageView(image: UIImage(systemName: symbol, withConfiguration: UIImage.SymbolConfiguration(pointSize: 10, weight: .semibold)))
        icon.contentMode = .center
        let label = UILabel()
        label.font = aorusDigitsFont(12, .medium)
        return (icon, label)
    }

    override init(frame: CGRect) {
        super.init(frame: frame)
        isUserInteractionEnabled = false
        isAccessibilityElement = true
        for item in items {
            addSubview(item.icon)
            addSubview(item.label)
        }
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override var intrinsicContentSize: CGSize {
        var width: CGFloat = 0
        for (index, item) in items.enumerated() {
            width += 13 + 3 + ceil(item.label.intrinsicContentSize.width) + (index < items.count - 1 ? 12 : 0)
        }
        return CGSize(width: width, height: 16)
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        var x: CGFloat = 0
        for item in items {
            item.icon.frame = CGRect(x: x, y: 0, width: 13, height: bounds.height)
            let labelWidth = ceil(item.label.intrinsicContentSize.width)
            item.label.frame = CGRect(x: x + 16, y: 0, width: labelWidth, height: bounds.height)
            x += 16 + labelWidth + 12
        }
    }

    func update(stats: AorusPluginMarketStats, theme: PresentationTheme) {
        let counts = [stats.likes, stats.dislikes, stats.downloads]
        let color = theme.aorusGlassListTheme.list.itemSecondaryTextColor
        for (index, item) in items.enumerated() {
            item.icon.tintColor = color.withAlphaComponent(0.8)
            item.label.textColor = color
            item.label.text = AorusPluginMarketStatsText.count(counts[index])
        }
        accessibilityLabel = [
            AorusPluginMarketStatsText.likes + ": " + String(stats.likes),
            AorusPluginMarketStatsText.dislikes + ": " + String(stats.dislikes),
            AorusPluginMarketStatsText.downloads + ": " + String(stats.downloads),
        ].joined(separator: ", ")
        invalidateIntrinsicContentSize()
        setNeedsLayout()
    }
}

/// A figure that rolls to its next value: the old one slides out and fades as the new one
/// comes in from the side the count is moving towards, up for more and down for fewer.
final class AorusPluginRollingCountView: UIView {
    private var label = UILabel()
    private(set) var value: Int?
    var font: UIFont = aorusDigitsFont(17, .semibold) { didSet { label.font = font; invalidateIntrinsicContentSize() } }
    var textColor: UIColor = .black { didSet { label.textColor = textColor } }

    override init(frame: CGRect) {
        super.init(frame: frame)
        clipsToBounds = false
        isUserInteractionEnabled = false
        label.font = font
        label.textAlignment = .center
        addSubview(label)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override var intrinsicContentSize: CGSize {
        let size = label.intrinsicContentSize
        return CGSize(width: ceil(size.width), height: ceil(font.lineHeight))
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        // Bounds and centre, not frame: the label coming in may be moving right now.
        label.bounds = CGRect(origin: .zero, size: bounds.size)
        label.center = CGPoint(x: bounds.midX, y: bounds.midY)
    }

    func set(_ value: Int, animated: Bool) {
        guard value != self.value else { return }
        let previous = self.value
        self.value = value
        let text = AorusPluginMarketStatsText.count(value)
        guard animated, let previous, window != nil, label.text != text else {
            label.text = text
            invalidateIntrinsicContentSize()
            return
        }
        let outgoing = label
        let incoming = UILabel()
        incoming.font = font
        incoming.textColor = textColor
        incoming.textAlignment = .center
        incoming.text = text
        label = incoming
        addSubview(incoming)
        incoming.bounds = CGRect(origin: .zero, size: bounds.size)
        incoming.center = CGPoint(x: bounds.midX, y: bounds.midY)
        invalidateIntrinsicContentSize()
        let offset = max(bounds.height, font.lineHeight) * 0.75 * (value > previous ? 1 : -1)
        incoming.transform = CGAffineTransform(translationX: 0, y: offset)
        incoming.alpha = 0
        UIView.animate(withDuration: 0.42, delay: 0, usingSpringWithDamping: 0.78, initialSpringVelocity: 0, options: [.beginFromCurrentState, .allowUserInteraction], animations: {
            incoming.transform = .identity
            incoming.alpha = 1
            outgoing.transform = CGAffineTransform(translationX: 0, y: -offset)
            outgoing.alpha = 0
        }, completion: { _ in outgoing.removeFromSuperview() })
    }
}

/// One cell of a plugin's rating strip: a glyph and a figure over a caption. Like and dislike
/// are buttons whose chosen state fills the glyph and tints the cell; downloads only reads.
final class AorusPluginMarketRatingSegment: UIControl {
    private let content = UIView()
    private let selection = UIView()
    private let icon = UIImageView()
    let count = AorusPluginRollingCountView()
    private let caption = UILabel()
    private let symbol: String
    private let chosenSymbol: String
    /// The way the glyph leans as it is chosen: a thumb up tips up, a thumb down tips down.
    private let lean: CGFloat
    private(set) var isChosen = false
    private var theme: PresentationTheme?

    init(symbol: String, chosenSymbol: String, caption: String, lean: CGFloat, interactive: Bool) {
        self.symbol = symbol
        self.chosenSymbol = chosenSymbol
        self.lean = lean
        super.init(frame: .zero)
        isUserInteractionEnabled = interactive
        isAccessibilityElement = true
        accessibilityTraits = interactive ? .button : .staticText
        accessibilityLabel = caption
        content.isUserInteractionEnabled = false
        addSubview(content)
        selection.isUserInteractionEnabled = false
        selection.alpha = 0
        selection.layer.cornerCurve = .continuous
        content.addSubview(selection)
        icon.contentMode = .center
        content.addSubview(icon)
        content.addSubview(count)
        self.caption.text = caption
        self.caption.font = aorusUIFont(12)
        self.caption.textAlignment = .center
        self.caption.adjustsFontSizeToFitWidth = true
        self.caption.minimumScaleFactor = 0.8
        content.addSubview(self.caption)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override func layoutSubviews() {
        super.layoutSubviews()
        let local = CGRect(origin: .zero, size: bounds.size)
        content.bounds = local
        content.center = CGPoint(x: bounds.midX, y: bounds.midY)
        let selected = local.insetBy(dx: 5, dy: 5)
        selection.bounds = CGRect(origin: .zero, size: selected.size)
        selection.center = CGPoint(x: selected.midX, y: selected.midY)
        selection.layer.cornerRadius = min(16, selected.height / 2)
        let countSize = count.intrinsicContentSize
        let iconSide: CGFloat = 20
        let rowWidth = iconSide + 5 + countSize.width
        let captionHeight = ceil(caption.font.lineHeight)
        let rowHeight = max(iconSide, countSize.height)
        let top = floor((local.height - rowHeight - 2 - captionHeight) / 2)
        let left = floor((local.width - rowWidth) / 2)
        icon.bounds = CGRect(x: 0, y: 0, width: iconSide, height: iconSide)
        icon.center = CGPoint(x: left + iconSide / 2, y: top + rowHeight / 2)
        count.frame = CGRect(x: left + iconSide + 5, y: top + (rowHeight - countSize.height) / 2, width: countSize.width, height: countSize.height)
        caption.frame = CGRect(x: 6, y: top + rowHeight + 2, width: local.width - 12, height: captionHeight)
    }

    override var isHighlighted: Bool {
        didSet {
            guard isHighlighted != oldValue else { return }
            let pressed = isHighlighted
            UIView.animate(withDuration: pressed ? 0.1 : 0.45, delay: 0, usingSpringWithDamping: pressed ? 1 : 0.55, initialSpringVelocity: 0, options: [.beginFromCurrentState, .allowUserInteraction], animations: {
                self.content.transform = pressed ? CGAffineTransform(scaleX: 0.92, y: 0.92) : .identity
                self.content.alpha = pressed ? 0.75 : 1
            }, completion: nil)
        }
    }

    func update(value: Int, chosen: Bool, theme: PresentationTheme, animated: Bool) {
        let themeChanged = self.theme !== theme
        self.theme = theme
        let accent = theme.aorusGlassListTheme.list.itemAccentColor
        let wasChosen = isChosen
        isChosen = chosen
        let animated = animated && window != nil
        count.set(value, animated: animated)
        setNeedsLayout()
        caption.textColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor
        accessibilityValue = String(value)
        accessibilityTraits = isUserInteractionEnabled ? (chosen ? [.button, .selected] : .button) : .staticText
        selection.backgroundColor = accent.withAlphaComponent(theme.aorusGlassListTheme.overallDarkAppearance ? 0.2 : 0.12)
        let colors = {
            self.icon.tintColor = chosen ? accent : theme.aorusGlassListTheme.list.itemSecondaryTextColor
            self.count.textColor = chosen ? accent : theme.aorusGlassListTheme.list.itemPrimaryTextColor
        }
        guard animated, wasChosen != chosen else {
            icon.image = image(chosen: chosen)
            colors()
            if !animated || themeChanged {
                selection.layer.removeAllAnimations()
                selection.alpha = chosen ? 1 : 0
                selection.transform = .identity
            }
            return
        }
        icon.image = image(chosen: chosen)
        UIView.transition(with: icon, duration: 0.2, options: [.transitionCrossDissolve, .beginFromCurrentState, .allowUserInteraction], animations: colors, completion: nil)
        if chosen {
            selection.transform = CGAffineTransform(scaleX: 0.86, y: 0.86)
            UIView.animate(withDuration: 0.5, delay: 0, usingSpringWithDamping: 0.62, initialSpringVelocity: 0, options: [.beginFromCurrentState, .allowUserInteraction], animations: {
                self.selection.alpha = 1
                self.selection.transform = .identity
            }, completion: nil)
            springChosenGlyph()
            spreadRing(color: accent)
        } else {
            UIView.animate(withDuration: 0.22, delay: 0, options: [.beginFromCurrentState, .allowUserInteraction, .curveEaseOut], animations: {
                self.selection.alpha = 0
                self.selection.transform = CGAffineTransform(scaleX: 0.92, y: 0.92)
            }, completion: { _ in
                if !self.isChosen { self.selection.transform = .identity }
            })
            settleUnchosenGlyph()
        }
    }

    private func image(chosen: Bool) -> UIImage? {
        UIImage(systemName: chosen ? chosenSymbol : symbol, withConfiguration: UIImage.SymbolConfiguration(pointSize: 17, weight: .semibold))
    }

    /// The glyph is pressed in, then springs past its size leaning the way it points.
    private func springChosenGlyph() {
        let animation = CAKeyframeAnimation(keyPath: "transform")
        let lean = self.lean
        animation.values = [
            CATransform3DIdentity,
            CATransform3DRotate(CATransform3DMakeScale(0.72, 0.72, 1), lean * 0.4, 0, 0, 1),
            CATransform3DRotate(CATransform3DMakeScale(1.28, 1.28, 1), lean, 0, 0, 1),
            CATransform3DRotate(CATransform3DMakeScale(0.94, 0.94, 1), -lean * 0.15, 0, 0, 1),
            CATransform3DIdentity,
        ].map { NSValue(caTransform3D: $0) }
        animation.keyTimes = [0, 0.16, 0.48, 0.76, 1]
        animation.timingFunctions = [
            CAMediaTimingFunction(name: .easeOut), CAMediaTimingFunction(name: .easeOut),
            CAMediaTimingFunction(name: .easeInEaseOut), CAMediaTimingFunction(name: .easeInEaseOut),
        ]
        animation.duration = 0.56
        icon.layer.add(animation, forKey: "aorus.rating.pop")
    }

    private func settleUnchosenGlyph() {
        let animation = CAKeyframeAnimation(keyPath: "transform.scale")
        animation.values = [1, 0.82, 1.04, 1]
        animation.keyTimes = [0, 0.35, 0.75, 1]
        animation.duration = 0.32
        animation.timingFunction = CAMediaTimingFunction(name: .easeOut)
        icon.layer.add(animation, forKey: "aorus.rating.pop")
    }

    /// A ring that spreads from the glyph and fades: the touch, answered.
    private func spreadRing(color: UIColor) {
        let ring = CAShapeLayer()
        let side: CGFloat = 40
        ring.bounds = CGRect(x: 0, y: 0, width: side, height: side)
        ring.position = icon.center
        ring.path = UIBezierPath(ovalIn: ring.bounds.insetBy(dx: 2, dy: 2)).cgPath
        ring.fillColor = UIColor.clear.cgColor
        ring.strokeColor = color.cgColor
        ring.lineWidth = 2
        ring.opacity = 0
        content.layer.insertSublayer(ring, below: icon.layer)
        let scale = CABasicAnimation(keyPath: "transform.scale")
        scale.fromValue = 0.35
        scale.toValue = 1.15
        let fade = CAKeyframeAnimation(keyPath: "opacity")
        fade.values = [0, 0.55, 0]
        fade.keyTimes = [0, 0.25, 1]
        let width = CABasicAnimation(keyPath: "lineWidth")
        width.fromValue = 3
        width.toValue = 0.5
        let group = CAAnimationGroup()
        group.animations = [scale, fade, width]
        group.duration = 0.5
        group.timingFunction = CAMediaTimingFunction(name: .easeOut)
        CATransaction.begin()
        CATransaction.setCompletionBlock { ring.removeFromSuperlayer() }
        ring.add(group, forKey: "aorus.rating.burst")
        CATransaction.commit()
    }
}

/// A plugin's rating on its page: likes and dislikes to choose from and the downloads beside
/// them, three cells of one rounded strip. A choice shows at once — the glyph fills and springs,
/// the figure rolls — and the strip answers a rejected vote by shaking as it puts the choice back.
final class AorusPluginMarketRatingView: UIView {
    private let background = AorusUIKitSurfaceView()
    private let separators = [UIView(), UIView()]
    private let segments: [AorusPluginMarketRatingSegment] = [
        AorusPluginMarketRatingSegment(symbol: "hand.thumbsup", chosenSymbol: "hand.thumbsup.fill", caption: AorusPluginMarketStatsText.likes, lean: -0.32, interactive: true),
        AorusPluginMarketRatingSegment(symbol: "hand.thumbsdown", chosenSymbol: "hand.thumbsdown.fill", caption: AorusPluginMarketStatsText.dislikes, lean: 0.32, interactive: true),
        AorusPluginMarketRatingSegment(symbol: "arrow.down.circle", chosenSymbol: "arrow.down.circle.fill", caption: AorusPluginMarketStatsText.downloads, lean: 0, interactive: false),
    ]
    private let feedback = UIImpactFeedbackGenerator(style: .light)
    var onVote: ((AorusPluginMarketVote) -> Void)?

    override init(frame: CGRect) {
        super.init(frame: frame)
        // The radius of the page's own cards below it.
        background.layer.cornerCurve = .continuous
        background.isUserInteractionEnabled = false
        addSubview(background)
        separators.forEach(addSubview)
        for segment in segments {
            addSubview(segment)
            segment.addTarget(self, action: #selector(touchDown), for: .touchDown)
            segment.addTarget(self, action: #selector(tapped(_:)), for: .touchUpInside)
        }
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override var intrinsicContentSize: CGSize { CGSize(width: UIView.noIntrinsicMetric, height: 64) }

    override func layoutSubviews() {
        super.layoutSubviews()
        background.frame = bounds
        let width = bounds.width / CGFloat(segments.count)
        for (index, segment) in segments.enumerated() {
            segment.frame = CGRect(x: floor(CGFloat(index) * width), y: 0, width: floor(CGFloat(index + 1) * width) - floor(CGFloat(index) * width), height: bounds.height)
        }
        let pixel = 1 / max(1, window?.screen.scale ?? UIScreen.main.scale)
        for (index, separator) in separators.enumerated() {
            separator.frame = CGRect(x: floor(CGFloat(index + 1) * width), y: 16, width: pixel, height: bounds.height - 32)
        }
    }

    func update(stats: AorusPluginMarketStats, vote: AorusPluginMarketVote, theme: PresentationTheme, animated: Bool) {
        aorusConfigureSurface(background, theme: theme)
        separators.forEach { $0.backgroundColor = theme.aorusGlassListTheme.list.itemBlocksSeparatorColor }
        segments[0].update(value: stats.likes, chosen: vote == .like, theme: theme, animated: animated)
        segments[1].update(value: stats.dislikes, chosen: vote == .dislike, theme: theme, animated: animated)
        segments[2].update(value: stats.downloads, chosen: false, theme: theme, animated: animated)
        setNeedsLayout()
        if animated && window != nil {
            UIView.animate(withDuration: 0.3, delay: 0, options: [.beginFromCurrentState, .allowUserInteraction], animations: { self.layoutIfNeeded() }, completion: nil)
        }
    }

    /// A vote the Market did not take: a short shake and a warning tap while the strip returns.
    func reject() {
        UINotificationFeedbackGenerator().notificationOccurred(.error)
        let shake = CAKeyframeAnimation(keyPath: "transform.translation.x")
        shake.values = [0, -9, 8, -6, 4, -2, 0]
        shake.keyTimes = [0, 0.14, 0.32, 0.5, 0.68, 0.84, 1]
        shake.duration = 0.46
        shake.timingFunction = CAMediaTimingFunction(name: .easeOut)
        layer.add(shake, forKey: "aorus.rating.reject")
    }

    @objc private func touchDown() { feedback.prepare() }

    @objc private func tapped(_ segment: AorusPluginMarketRatingSegment) {
        guard let index = segments.firstIndex(of: segment), index < 2 else { return }
        feedback.impactOccurred()
        onVote?(index == 0 ? .like : .dislike)
    }
}

private extension AorusPluginMarketSort {
    var title: String {
        switch self {
        case .newest: return aorusL("По обновлению", "Recently updated")
        case .name: return aorusL("По названию", "Name")
        case .popularity: return aorusL("По популярности", "Popularity")
        case .likes: return aorusL("По лайкам", "Likes")
        case .dislikes: return aorusL("По дизлайкам", "Dislikes")
        case .downloads: return aorusL("По скачиваниям", "Downloads")
        }
    }
}

// MARK: - The catalog

/// The search line over the catalog: a capsule in the rows' own block colour with a leading
/// magnifier, the height of the order button beside it.
///
/// Not a `UISearchBar`. The system lays its field out itself and has changed the shape between
/// releases: built against iOS 26 the field is taller than the bar it is given and spills out of
/// it, under the navigation bar at the top and over the first row at the bottom. Every frame
/// here is this view's own, so the line is the same on every system.
final class AorusPluginMarketSearchField: UIView, UITextFieldDelegate {
    static let height: CGFloat = 40

    let textField = UITextField()
    private let nativeBackground = AorusUIKitSurfaceView()
    var onChange: ((String) -> Void)?
    private let iconView = UIImageView(image: UIImage(systemName: "magnifyingglass", withConfiguration: UIImage.SymbolConfiguration(pointSize: 15, weight: .medium)))
    private let placeholder: String

    var text: String { textField.text ?? "" }

    init(theme: PresentationTheme, placeholder: String) {
        self.placeholder = placeholder
        super.init(frame: .zero)
        backgroundColor = .clear
        overrideUserInterfaceStyle = theme.aorusGlassListTheme.overallDarkAppearance ? .dark : .light
        nativeBackground.isUserInteractionEnabled = false
        nativeBackground.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        addSubview(nativeBackground)
        aorusConfigureSurface(nativeBackground, theme: theme, isCapsule: true, legacyCornerRadius: Self.height / 2)
        // The magnifier is the field's own leading view, so a touch on it, as anywhere on the
        // capsule, is a touch on the field.
        iconView.tintColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor
        iconView.contentMode = .center
        iconView.frame = CGRect(x: 10, y: 0, width: 24, height: Self.height)
        let leading = UIView(frame: CGRect(x: 0, y: 0, width: 38, height: Self.height))
        leading.isUserInteractionEnabled = false
        leading.addSubview(iconView)
        textField.leftView = leading
        textField.leftViewMode = .always
        textField.font = aorusUIFont(17)
        textField.textColor = theme.aorusGlassListTheme.list.itemPrimaryTextColor
        textField.tintColor = theme.aorusGlassListTheme.list.itemAccentColor
        textField.keyboardAppearance = theme.aorusGlassListTheme.overallDarkAppearance ? .dark : .light
        textField.attributedPlaceholder = NSAttributedString(string: placeholder, attributes: [
            .foregroundColor: theme.aorusGlassListTheme.list.itemPlaceholderTextColor,
            .font: aorusUIFont(17),
        ])
        textField.returnKeyType = .search
        textField.clearButtonMode = .whileEditing
        textField.autocorrectionType = .no
        textField.autocapitalizationType = .none
        textField.delegate = self
        textField.addTarget(self, action: #selector(changed), for: .editingChanged)
        addSubview(textField)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override func layoutSubviews() {
        super.layoutSubviews()
        nativeBackground.frame = bounds
        textField.frame = CGRect(x: 0, y: 0, width: max(0, bounds.width - 6), height: bounds.height)
    }

    /// The same field in another theme, with what was typed in it kept.
    func update(theme: PresentationTheme) {
        overrideUserInterfaceStyle = theme.aorusGlassListTheme.overallDarkAppearance ? .dark : .light
        aorusConfigureSurface(nativeBackground, theme: theme, isCapsule: true, legacyCornerRadius: Self.height / 2)
        iconView.tintColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor
        textField.textColor = theme.aorusGlassListTheme.list.itemPrimaryTextColor
        textField.tintColor = theme.aorusGlassListTheme.list.itemAccentColor
        textField.keyboardAppearance = theme.aorusGlassListTheme.overallDarkAppearance ? .dark : .light
        textField.attributedPlaceholder = NSAttributedString(string: placeholder, attributes: [
            .foregroundColor: theme.aorusGlassListTheme.list.itemPlaceholderTextColor,
            .font: aorusUIFont(17),
        ])
    }

    @objc private func changed() { onChange?(text) }

    func textFieldShouldReturn(_ textField: UITextField) -> Bool {
        textField.resignFirstResponder()
        return false
    }

    // The clear button empties the field without an editing-changed event of its own.
    func textFieldShouldClear(_ textField: UITextField) -> Bool {
        DispatchQueue.main.async { [weak self] in self?.changed() }
        return true
    }
}

/// One order of the catalog in the order button's menu.
struct AorusPluginMarketSortOption {
    let title: String
    let isSelected: Bool
    let select: () -> Void
}

/// The order button beside the search field: its lens, the accent it fills with while the order
/// is not the usual one, and the funnel, in one view that stays where it is. The menu it opens is
/// Telegram's own, anchored to it, as the filter in a chat's search is: UIKit's menu lifted the
/// glyph out of its lens and flew it to the menu, leaving the lens behind.
final class AorusPluginFilterControl: UIView {
    let button = UIButton(type: .custom)
    private let surface = AorusUIKitSurfaceView()
    private let fill = UIView()
    private let glyphView = UIImageView()
    private var isActive = false
    private var hasState = false

    override init(frame: CGRect) {
        super.init(frame: frame)
        isOpaque = false
        backgroundColor = .clear
        for view in [surface, fill, glyphView] as [UIView] {
            view.isUserInteractionEnabled = false
            addSubview(view)
        }
        fill.alpha = 0.0
        fill.layer.cornerCurve = .continuous
        glyphView.contentMode = .center
        button.addTarget(self, action: #selector(pressedDown), for: [.touchDown, .touchDragEnter])
        button.addTarget(self, action: #selector(released), for: [.touchUpInside, .touchUpOutside, .touchCancel, .touchDragExit])
        addSubview(button)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override func layoutSubviews() {
        super.layoutSubviews()
        surface.frame = bounds
        fill.frame = bounds
        fill.layer.cornerRadius = bounds.height / 2
        glyphView.frame = bounds
        button.frame = bounds
    }

    /// The control in `theme`, filled while `active`. A change of state crossfades: the accent
    /// over the lens and the funnel into its other shape, together.
    func update(theme: PresentationTheme, active: Bool, image: UIImage, animated: Bool) {
        let palette = theme.aorusGlassListTheme
        overrideUserInterfaceStyle = palette.overallDarkAppearance ? .dark : .light
        aorusConfigureSurface(surface, theme: theme, isCapsule: true,
                              legacyCornerRadius: AorusPluginMarketSearchField.height / 2)
        fill.backgroundColor = palette.list.itemAccentColor
        let ink = aorusPluginFilterInk(theme, active: active)
        let glyph = image.withRenderingMode(.alwaysTemplate)
        let changed = hasState && active != isActive
        isActive = active
        hasState = true
        guard animated, changed, window != nil else {
            surface.isHidden = active
            fill.alpha = active ? 1.0 : 0.0
            glyphView.image = glyph
            glyphView.tintColor = ink
            return
        }
        // The lens is glass, and glass is shown or hidden rather than faded: the accent fades over
        // it, and it goes once the accent covers it, or comes back before the accent fades.
        if !active {
            surface.isHidden = false
        }
        UIView.transition(with: glyphView, duration: 0.22, options: [.transitionCrossDissolve, .beginFromCurrentState, .allowUserInteraction], animations: {
            self.glyphView.image = glyph
            self.glyphView.tintColor = ink
        })
        UIView.animate(withDuration: 0.22, delay: 0.0, options: [.curveEaseInOut, .beginFromCurrentState, .allowUserInteraction], animations: {
            self.fill.alpha = active ? 1.0 : 0.0
        }, completion: { _ in
            if self.isActive == active {
                self.surface.isHidden = active
            }
        })
    }

    @objc private func pressedDown() {
        setPressed(true)
    }

    @objc private func released() {
        setPressed(false)
    }

    private func setPressed(_ pressed: Bool) {
        UIView.animate(withDuration: pressed ? 0.08 : 0.25, delay: 0.0, options: [.beginFromCurrentState, .allowUserInteraction], animations: {
            self.glyphView.alpha = pressed ? 0.5 : 1.0
        })
    }
}

/// The Market tab: the author's own plugins when there are any, then every approved plugin,
/// each with its icon, its name and a button that says what installing it would do.
final class AorusPluginMarketView: UIView, UITableViewDataSource, UITableViewDelegate {
    private enum Phase {
        case loading
        case failed(String)
        case loaded
    }

    private var theme: PresentationTheme
    private let tableView = AorusGroupedTableView(frame: .zero, style: aorusPluginTableStyle())
    private let refresh = UIRefreshControl()
    private let spinner = UIActivityIndicatorView(style: .medium)
    private let messageView = UIStackView()
    private let messageTitle = UILabel()
    private let messageBody = UILabel()
    private let retryButton = UIButton(type: .system)
    private var cards: [AorusPluginMarketCard] = []
    private var visibleCards: [AorusPluginMarketCard] = []
    private static let sortKey = "aorusgram.market.sort"
    private var sort = AorusPluginMarketSort(rawValue: UserDefaults.standard.string(forKey: AorusPluginMarketView.sortKey) ?? "") ?? .newest
    private let searchField: AorusPluginMarketSearchField
    private let filterControl = AorusPluginFilterControl(frame: .zero)
    private let filterHeader = UIView()
    private var filterHeaderInsets: UIEdgeInsets?
    private let noResults = UILabel()
    private var statsObserver: NSObjectProtocol?
    private var reloadGeneration = 0
    private var reloadResponsesRemaining = 0
    private var owned: [AorusPluginMarketOwnedPlugin] = []
    private var phase: Phase = .loading
    private var busy: Set<String> = []
    private var removedObserver: NSObjectProtocol?
    private var storeObserver: NSObjectProtocol?
    private var hasLoaded = false

    var onOpen: ((AorusPluginMarketCard) -> Void)?
    var onOpenMine: (([AorusPluginMarketOwnedPlugin]) -> Void)?
    var onError: ((String) -> Void)?
    /// Opens the order menu from the button: the host presents Telegram's menu anchored to it.
    var onSortMenu: ((UIView, [AorusPluginMarketSortOption]) -> Void)?

    init(theme: PresentationTheme) {
        self.theme = theme
        self.searchField = AorusPluginMarketSearchField(theme: theme, placeholder: aorusL("Название плагина", "Plugin name"))
        super.init(frame: .zero)
        backgroundColor = aorusPluginPageColor(theme)
        aorusConfigureTable(tableView, theme: theme)
        tableView.separatorColor = theme.aorusGlassListTheme.list.itemBlocksSeparatorColor
        tableView.dataSource = self
        tableView.delegate = self
        tableView.register(AorusPluginMarketCell.self, forCellReuseIdentifier: "card")
        tableView.rowHeight = UITableView.automaticDimension
        tableView.estimatedRowHeight = 84
        // The gaps between the search line and the sections are this list's own, not the
        // grouped style's defaults, which differ between releases.
        tableView.estimatedSectionHeaderHeight = 0
        tableView.estimatedSectionFooterHeight = 0
        tableView.sectionHeaderTopPadding = 0
        refresh.addTarget(self, action: #selector(reload), for: .valueChanged)
        tableView.refreshControl = refresh
        addSubview(tableView)
        // One line over the list: the search field, and beside it the order the plugins are
        // listed in, a round glyph that fills while the order is not the usual one.
        searchField.onChange = { [weak self] _ in self?.applyFilters() }
        filterControl.button.accessibilityLabel = aorusL("Фильтры", "Filters")
        filterControl.button.addTarget(self, action: #selector(openSortMenu), for: .touchUpInside)
        filterHeader.addSubview(searchField)
        filterHeader.addSubview(filterControl)
        noResults.text = aorusL("Ничего не найдено", "Nothing found")
        noResults.font = aorusUIFont(16)
        noResults.textColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor
        noResults.textAlignment = .center
        noResults.isHidden = true
        tableView.addSubview(noResults)
        updateFilters()
        tableView.keyboardDismissMode = .onDrag
        statsObserver = NotificationCenter.default.addObserver(forName: AorusPluginMarketClient.statsChangedNotification, object: nil, queue: .main) { [weak self] note in
            guard let self, let id = note.userInfo?["id"] as? String, let stats = note.userInfo?["stats"] as? AorusPluginMarketStats else { return }
            for index in self.cards.indices where self.cards[index].id == id { self.cards[index].stats = stats }
            if var card = AorusPluginMarketCatalog.shared.card(id: id) {
                card.stats = stats
                AorusPluginMarketCatalog.shared.store(AorusPluginMarketCatalog.shared.cards.map { $0.id == id ? card : $0 })
            }
            switch self.sort {
            case .newest, .name:
                // The order does not depend on the totals: the rows change where they stand.
                for index in self.visibleCards.indices where self.visibleCards[index].id == id { self.visibleCards[index].stats = stats }
                self.refreshVisibleRows()
            case .popularity, .likes, .dislikes, .downloads:
                self.applyFilters()
            }
        }

        spinner.color = theme.aorusGlassListTheme.list.itemSecondaryTextColor
        spinner.hidesWhenStopped = true
        addSubview(spinner)

        messageTitle.font = aorusUIFont(20, .semibold)
        messageTitle.textColor = theme.aorusGlassListTheme.list.itemPrimaryTextColor
        messageTitle.textAlignment = .center
        messageTitle.numberOfLines = 0
        messageBody.font = aorusUIFont(15)
        messageBody.textColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor
        messageBody.textAlignment = .center
        messageBody.numberOfLines = 0
        retryButton.setTitle(AorusPluginMarketText.tryAgain, for: .normal)
        retryButton.titleLabel?.font = aorusUIFont(17, .semibold)
        retryButton.tintColor = theme.aorusGlassListTheme.list.itemAccentColor
        retryButton.addTarget(self, action: #selector(reload), for: .touchUpInside)
        messageView.axis = .vertical
        messageView.spacing = 10
        messageView.alignment = .center
        [messageTitle, messageBody, retryButton].forEach(messageView.addArrangedSubview)
        messageView.isHidden = true
        addSubview(messageView)

        storeObserver = NotificationCenter.default.addObserver(forName: AorusPluginStore.changedNotification, object: nil, queue: .main) { [weak self] _ in
            self?.refreshVisibleRows()
        }
        removedObserver = NotificationCenter.default.addObserver(forName: AorusPluginMarketCatalog.removedNotification, object: nil, queue: .main) { [weak self] note in
            guard let self, let id = note.userInfo?["id"] as? String else { return }
            self.removeCard(id: id)
            self.reload()
        }
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    deinit {
        if let statsObserver { NotificationCenter.default.removeObserver(statsObserver) }
        if let storeObserver { NotificationCenter.default.removeObserver(storeObserver) }
        if let removedObserver { NotificationCenter.default.removeObserver(removedObserver) }
    }

    /// The Market in another theme: the list keeps where it is scrolled to, what is typed in the
    /// search and the order it is sorted in.
    func update(theme: PresentationTheme) {
        self.theme = theme
        backgroundColor = aorusPluginPageColor(theme)
        aorusConfigureTable(tableView, theme: theme)
        tableView.separatorColor = theme.aorusGlassListTheme.list.itemBlocksSeparatorColor
        searchField.update(theme: theme)
        noResults.textColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor
        spinner.color = theme.aorusGlassListTheme.list.itemSecondaryTextColor
        messageTitle.textColor = theme.aorusGlassListTheme.list.itemPrimaryTextColor
        messageBody.textColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor
        retryButton.tintColor = theme.aorusGlassListTheme.list.itemAccentColor
        updateFilters()
        tableView.reloadData()
    }

    /// Brings the rows on screen up to date where they are: a pill changes what it says with a
    /// crossfade of its own, instead of the whole list being reloaded under it mid-animation.
    private func refreshVisibleRows() {
        for case let cell as AorusPluginMarketCell in tableView.visibleCells {
            guard let indexPath = tableView.indexPath(for: cell), !(showsMine && indexPath.section == 0), indexPath.row < visibleCards.count else { continue }
            let card = visibleCards[indexPath.row]
            cell.configure(card: card, state: AorusPluginMarketInstallState.of(card), busy: busy.contains(card.id), theme: theme)
        }
    }

    /// A card that left the Market while the list was open.
    private func removeCard(id: String) {
        guard let index = cards.firstIndex(where: { $0.id == id }) else { return }
        cards.remove(at: index)
        owned.removeAll { $0.id == id }
        applyFilters()
    }

    func setInsets(top: CGFloat, bottom: CGFloat, sideInsets: UIEdgeInsets?) {
        tableView.nativeSideInsets = sideInsets
        tableView.contentInset = UIEdgeInsets(top: 0, left: 0, bottom: bottom, right: 0)
        tableView.scrollIndicatorInsets = tableView.contentInset
        setNeedsLayout()
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        tableView.frame = tableView.frameForLayout(bounds)
        // The search line lines up with the cards under it, and starts clear of the band the
        // navigation bar's edge fades over: that band covers the top of this list, so a field
        // placed at the very top showed only its lower part.
        let columnWidth = tableView.bounds.width
        let insets = tableView.nativePanes != nil ? UIEdgeInsets.zero : tableView.layoutMargins
        if filterHeader.frame.width != columnWidth || filterHeaderInsets != insets || tableView.tableHeaderView == nil {
            filterHeaderInsets = insets
            let side = AorusPluginMarketSearchField.height
            let top = Self.searchTopInset
            filterHeader.frame = CGRect(x: 0, y: 0, width: columnWidth, height: top + side + Self.searchBottomInset)
            filterControl.frame = CGRect(x: columnWidth - insets.right - side, y: top, width: side, height: side)
            searchField.frame = CGRect(x: insets.left, y: top, width: max(0, filterControl.frame.minX - 8 - insets.left), height: side)
            tableView.tableHeaderView = filterHeader
        }
        noResults.frame = CGRect(x: 24, y: filterHeader.frame.maxY + 36, width: max(0, columnWidth - 48), height: 24)
        spinner.center = CGPoint(x: bounds.midX, y: bounds.midY - 40)
        let width = min(bounds.width - 64, 360)
        let height = messageView.systemLayoutSizeFitting(CGSize(width: width, height: UIView.layoutFittingCompressedSize.height)).height
        messageView.frame = CGRect(x: (bounds.width - width) / 2, y: max(40, bounds.midY - height / 2 - 40), width: width, height: height)
    }

    /// Loads the first time the tab is shown; later visits keep what they have and refresh
    /// quietly.
    func appear() {
        guard reloadResponsesRemaining == 0 else { return }
        if !hasLoaded {
            hasLoaded = true
            phase = .loading
            render()
        }
        reload()
    }

    @objc func reload() {
        reloadGeneration += 1
        let generation = reloadGeneration
        reloadResponsesRemaining = 2
        AorusPluginMarketClient.shared.catalog { [weak self] result in
            guard let self, self.reloadGeneration == generation else { return }
            self.reloadResponsesRemaining -= 1
            self.refresh.endRefreshing()
            switch result {
            case let .success(cards):
                self.cards = cards.sorted { $0.updatedAt > $1.updatedAt }
                AorusPluginMarketCatalog.shared.store(cards)
                self.phase = .loaded
            case let .failure(error):
                if self.cards.isEmpty {
                    self.phase = .failed(error == .network ? AorusPluginMarketText.checkConnection : AorusPluginMarketText.message(for: error))
                }
            }
            self.render()
        }
        // The author's own plugins. Nothing is shown when there are none, and nothing when the
        // licence cannot ask: the row exists only for someone who has published.
        AorusPluginMarketClient.shared.mine { [weak self] result in
            guard let self, self.reloadGeneration == generation else { return }
            self.reloadResponsesRemaining -= 1
            if case let .success(owned) = result {
                self.owned = owned
                if case .loaded = self.phase {
                    self.render()
                }
            }
        }
    }

    private func render() {
        visibleCards = sort.apply(to: cards, query: searchField.text)
        updateNoResults()
        switch phase {
        case .loading:
            spinner.startAnimating()
            messageView.isHidden = true
            tableView.isHidden = true
        case let .failed(message):
            spinner.stopAnimating()
            tableView.isHidden = true
            messageTitle.text = AorusPluginMarketText.loadFailed
            messageBody.text = message
            retryButton.isHidden = false
            messageView.isHidden = false
        case .loaded:
            spinner.stopAnimating()
            tableView.isHidden = false
            if cards.isEmpty && owned.isEmpty {
                messageTitle.text = AorusPluginMarketText.empty
                messageBody.text = nil
                retryButton.isHidden = true
                messageView.isHidden = false
            } else {
                messageView.isHidden = true
            }
            tableView.reloadData()
        }
        setNeedsLayout()
    }

    // MARK: Table

    private var showsMine: Bool { !owned.isEmpty }

    func numberOfSections(in tableView: UITableView) -> Int { showsMine ? 2 : 1 }

    func tableView(_ tableView: UITableView, numberOfRowsInSection section: Int) -> Int {
        if showsMine && section == 0 { return 1 }
        return visibleCards.count
    }

    func tableView(_ tableView: UITableView, cellForRowAt indexPath: IndexPath) -> UITableViewCell {
        if showsMine && indexPath.section == 0 {
            let cell = AorusGroupedTableCell(style: .value1, reuseIdentifier: nil)
            aorusApplyAppFont(to: cell)
            cell.backgroundColor = theme.aorusGlassListTheme.list.itemBlocksBackgroundColor
            cell.textLabel?.text = AorusPluginMarketText.myPlugins
            cell.textLabel?.textColor = theme.aorusGlassListTheme.list.itemPrimaryTextColor
            cell.detailTextLabel?.text = String(owned.count)
            cell.detailTextLabel?.textColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor
            cell.imageView?.image = AorusPluginMarketDrawing.permissionTile(symbol: "person.crop.circle.fill", color: theme.aorusGlassListTheme.list.itemAccentColor)
            cell.accessoryType = .disclosureIndicator
            return cell
        }
        let cell = tableView.dequeueReusableCell(withIdentifier: "card", for: indexPath) as! AorusPluginMarketCell
        let card = visibleCards[indexPath.row]
        cell.configure(card: card, state: AorusPluginMarketInstallState.of(card), busy: busy.contains(card.id), theme: theme)
        cell.onAction = { [weak self] in self?.performQuickAction(card) }
        return cell
    }

    func tableView(_ tableView: UITableView, didSelectRowAt indexPath: IndexPath) {
        tableView.deselectRow(at: indexPath, animated: true)
        if showsMine && indexPath.section == 0 {
            onOpenMine?(owned)
            return
        }
        searchField.textField.resignFirstResponder()
        onOpen?(visibleCards[indexPath.row])
    }

    // Section gaps of this list's own: the first card sits the search line's own spacing
    // under it, and the catalog the standard grouped gap under the author's row.
    private static let searchTopInset: CGFloat = 24
    private static let searchBottomInset: CGFloat = 16
    private static let sectionGap: CGFloat = 28

    func tableView(_ tableView: UITableView, heightForHeaderInSection section: Int) -> CGFloat {
        return section == 0 ? .leastNormalMagnitude : Self.sectionGap
    }

    func tableView(_ tableView: UITableView, viewForHeaderInSection section: Int) -> UIView? { nil }

    func tableView(_ tableView: UITableView, heightForFooterInSection section: Int) -> CGFloat {
        return section == numberOfSections(in: tableView) - 1 ? 20 : .leastNormalMagnitude
    }

    func tableView(_ tableView: UITableView, viewForFooterInSection section: Int) -> UIView? { nil }

    private func applyFilters() {
        visibleCards = sort.apply(to: cards, query: searchField.text)
        updateNoResults()
        tableView.reloadData()
    }

    /// Shown only when a search leaves nothing of a catalog that has plugins in it.
    private func updateNoResults() {
        let searching = !searchField.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        noResults.isHidden = !(searching && visibleCards.isEmpty && !cards.isEmpty)
    }

    /// The order button: a round block beside the field, filled with the accent while the order
    /// is not the usual one, so a list in another order never passes for the usual one.
    private func updateFilters(animated: Bool = false) {
        let changed = sort != .newest
        filterControl.update(theme: theme, active: changed,
                             image: AorusGlyphs.filter(size: 20.0, lineWidth: 2.0, filled: changed),
                             animated: animated)
        filterControl.button.accessibilityValue = sort.title
    }

    @objc private func openSortMenu() {
        let options = AorusPluginMarketSort.allCases.map { choice in
            AorusPluginMarketSortOption(title: choice.title, isSelected: choice == sort, select: { [weak self] in
                self?.select(choice)
            })
        }
        onSortMenu?(filterControl, options)
    }

    private func select(_ choice: AorusPluginMarketSort) {
        guard sort != choice else { return }
        sort = choice
        UserDefaults.standard.set(choice.rawValue, forKey: AorusPluginMarketView.sortKey)
        UISelectionFeedbackGenerator().selectionChanged()
        updateFilters(animated: true)
        applyFilters()
    }

    /// The pill on a row: installs or updates without opening the sheet, and opens the sheet
    /// for anything that deserves a second look — removing, or a plugin of one's own.
    private func performQuickAction(_ card: AorusPluginMarketCard) {
        switch AorusPluginMarketInstallState.of(card) {
        case .notInstalled:
            busy.insert(card.id)
            refreshVisibleRows()
            AorusPluginMarketInstaller.install(card) { [weak self] result in
                guard let self else { return }
                self.busy.remove(card.id)
                self.refreshVisibleRows()
                if case let .failure(error) = result {
                    self.onError?(AorusPluginMarketText.message(for: error))
                } else {
                    UINotificationFeedbackGenerator().notificationOccurred(.success)
                }
            }
        case .updatable, .installed, .own:
            onOpen?(card)
        }
    }
}

/// A filled or tinted pill for Install, Update, Delete and Open.
///
/// A custom button, not a system one: a system button fades and slides its title every time the
/// title changes, and that is the jump that showed between Install and Delete. Here a change of
/// what the pill says is one crossfade of title and colour together, working is the title
/// giving way to a spinner in the same place, and pressing dims and shrinks it a little, the
/// way the system's own filled buttons answer a touch.
final class AorusPluginPillButton: AorusInsetButton {
    struct Style: Equatable {
        let title: String
        let foreground: UIColor
        let background: UIColor
    }

    private let spinner = UIActivityIndicatorView(style: .medium)
    private(set) var style: Style?

    override init(frame: CGRect) {
        super.init(frame: frame)
        spinner.hidesWhenStopped = true
        spinner.isUserInteractionEnabled = false
        spinner.alpha = 0
        addSubview(spinner)
        titleLabel?.lineBreakMode = .byTruncatingTail
        layer.cornerCurve = .continuous
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override var isHighlighted: Bool {
        didSet {
            guard isHighlighted != oldValue else { return }
            let pressed = isHighlighted
            UIView.animate(withDuration: pressed ? 0.08 : 0.24, delay: 0, options: [.beginFromCurrentState, .allowUserInteraction], animations: {
                self.alpha = pressed ? 0.7 : 1
                self.transform = pressed ? CGAffineTransform(scaleX: 0.97, y: 0.97) : .identity
            }, completion: nil)
        }
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        // Size is only known here, and changes with localization and Dynamic Type.
        layer.cornerRadius = min(bounds.width, bounds.height) / 2
        clipsToBounds = true
        spinner.center = CGPoint(x: bounds.midX, y: bounds.midY)
    }

    func apply(_ style: Style, animated: Bool) {
        guard style != self.style else { return }
        self.style = style
        spinner.color = style.foreground
        let change = {
            self.setTitle(style.title, for: .normal)
            self.setTitleColor(style.foreground, for: .normal)
            self.backgroundColor = style.background
        }
        if animated, window != nil {
            UIView.transition(with: self, duration: 0.28, options: [.transitionCrossDissolve, .beginFromCurrentState, .allowUserInteraction], animations: change, completion: nil)
        } else {
            UIView.performWithoutAnimation {
                change()
                self.layoutIfNeeded()
            }
        }
    }

    var isWorking = false {
        didSet {
            guard isWorking != oldValue else { return }
            let working = isWorking
            isUserInteractionEnabled = !working
            if working { spinner.startAnimating() }
            UIView.animate(withDuration: 0.2, delay: 0, options: [.beginFromCurrentState], animations: {
                self.titleLabel?.alpha = working ? 0 : 1
                self.spinner.alpha = working ? 1 : 0
            }, completion: { _ in
                if !self.isWorking { self.spinner.stopAnimating() }
            })
        }
    }
}

/// A round button on Telegram's own glass holding one glyph: the plugins list's "+" and the
/// Market sheet's close button. A press shrinks it a little and lets it spring back, the way
/// the system's glass buttons answer a touch.
final class AorusPluginGlassCircleButton: UIControl {
    private let content = UIView()
    private let glass: UIView & AorusPluginGlassBackground
    private let glyph = UIImageView()
    private var isDark: Bool
    private var isCollapsed = false

    init(glass: UIView & AorusPluginGlassBackground, symbol: String, pointSize: CGFloat, weight: UIImage.SymbolWeight, tint: UIColor, isDark: Bool, shadow: Bool) {
        self.glass = glass
        self.isDark = isDark
        super.init(frame: .zero)
        // Pressed and put away are drawn by scaling what the button holds, never the button
        // itself: a view with a transform has no frame of its own, and a screen that lays the
        // button out by its frame while it is scaled leaves it that much larger once it is not.
        content.isUserInteractionEnabled = false
        addSubview(content)
        glass.isUserInteractionEnabled = false
        content.addSubview(glass)
        glyph.image = UIImage(systemName: symbol, withConfiguration: UIImage.SymbolConfiguration(pointSize: pointSize, weight: weight))?.withRenderingMode(.alwaysTemplate)
        glyph.tintColor = tint
        glyph.contentMode = .center
        glyph.isUserInteractionEnabled = false
        content.addSubview(glyph)
        if shadow {
            content.layer.shadowColor = UIColor.black.cgColor
            content.layer.shadowOpacity = isDark ? 0.32 : 0.12
            content.layer.shadowRadius = 14
            content.layer.shadowOffset = CGSize(width: 0, height: 5)
        }
        isAccessibilityElement = true
        accessibilityTraits = .button
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override func layoutSubviews() {
        super.layoutSubviews()
        let local = CGRect(origin: .zero, size: bounds.size)
        // Bounds and centre, not frame: the content may be scaled right now.
        content.bounds = local
        content.center = CGPoint(x: bounds.midX, y: bounds.midY)
        glass.frame = local
        glass.updateGlass(size: local.size, cornerRadius: local.height / 2, isDark: isDark)
        glyph.frame = local
        if content.layer.shadowOpacity > 0 { content.layer.shadowPath = UIBezierPath(ovalIn: local).cgPath }
    }

    /// The button in another theme: its glyph, its glass and the shadow under it.
    func update(tint: UIColor, isDark: Bool) {
        self.isDark = isDark
        glyph.tintColor = tint
        if content.layer.shadowOpacity > 0 { content.layer.shadowOpacity = isDark ? 0.32 : 0.12 }
        setNeedsLayout()
    }

    /// Puts the button away, shrinking and fading where it stands, or brings it back.
    func setCollapsed(_ collapsed: Bool, animated: Bool) {
        isCollapsed = collapsed
        isUserInteractionEnabled = !collapsed
        let changes = {
            self.alpha = collapsed ? 0 : 1
            self.content.transform = collapsed ? CGAffineTransform(scaleX: 0.6, y: 0.6) : .identity
        }
        if animated {
            UIView.animate(withDuration: collapsed ? 0.18 : 0.42, delay: 0, usingSpringWithDamping: collapsed ? 1 : 0.7, initialSpringVelocity: 0, options: [.beginFromCurrentState, .allowUserInteraction], animations: changes, completion: nil)
        } else {
            changes()
        }
    }

    override var isHighlighted: Bool {
        didSet {
            guard isHighlighted != oldValue else { return }
            let pressed = isHighlighted
            let rest: CGAffineTransform = isCollapsed ? CGAffineTransform(scaleX: 0.6, y: 0.6) : .identity
            UIView.animate(withDuration: pressed ? 0.12 : 0.45, delay: 0, usingSpringWithDamping: pressed ? 1 : 0.55, initialSpringVelocity: 0, options: [.beginFromCurrentState, .allowUserInteraction], animations: {
                self.content.transform = pressed ? CGAffineTransform(scaleX: 0.9, y: 0.9) : rest
                self.glyph.alpha = pressed ? 0.7 : 1
            }, completion: nil)
        }
    }
}

final class AorusPluginMarketCell: AorusGroupedTableCell {
    private let icon = UIImageView()
    private let nameLabel = UILabel()
    private let summaryLabel = UILabel()
    private let statsView = AorusPluginMarketStatsView()
    private let actionButton = AorusPluginPillButton()
    private var representedId: String?
    var onAction: (() -> Void)?

    override init(style: UITableViewCell.CellStyle, reuseIdentifier: String?) {
        super.init(style: style, reuseIdentifier: reuseIdentifier)
        icon.layer.cornerRadius = 13
        icon.layer.cornerCurve = .continuous
        icon.clipsToBounds = true
        icon.contentMode = .scaleAspectFill
        nameLabel.font = aorusUIFont(17, .semibold)
        summaryLabel.font = aorusUIFont(14)
        summaryLabel.numberOfLines = 2
        actionButton.titleLabel?.font = aorusUIFont(14, .bold)
        actionButton.aorusContentInsets = UIEdgeInsets(top: 6, left: 14, bottom: 6, right: 14)
        actionButton.layer.cornerRadius = 15
        actionButton.addTarget(self, action: #selector(actionTapped), for: .touchUpInside)
        [icon, nameLabel, statsView, summaryLabel, actionButton].forEach {
            $0.translatesAutoresizingMaskIntoConstraints = false
            contentView.addSubview($0)
        }
        NSLayoutConstraint.activate([
            icon.leadingAnchor.constraint(equalTo: contentView.leadingAnchor, constant: 14),
            icon.centerYAnchor.constraint(equalTo: contentView.centerYAnchor),
            icon.widthAnchor.constraint(equalToConstant: 56),
            icon.heightAnchor.constraint(equalToConstant: 56),
            icon.topAnchor.constraint(greaterThanOrEqualTo: contentView.topAnchor, constant: 12),
            icon.bottomAnchor.constraint(lessThanOrEqualTo: contentView.bottomAnchor, constant: -12),
            nameLabel.leadingAnchor.constraint(equalTo: icon.trailingAnchor, constant: 12),
            nameLabel.topAnchor.constraint(equalTo: contentView.topAnchor, constant: 14),
            nameLabel.trailingAnchor.constraint(lessThanOrEqualTo: actionButton.leadingAnchor, constant: -10),
            summaryLabel.leadingAnchor.constraint(equalTo: nameLabel.leadingAnchor),
            summaryLabel.topAnchor.constraint(equalTo: nameLabel.bottomAnchor, constant: 2),
            summaryLabel.trailingAnchor.constraint(lessThanOrEqualTo: actionButton.leadingAnchor, constant: -10),
            // The totals under what the plugin does, as the line a row ends on.
            statsView.leadingAnchor.constraint(equalTo: nameLabel.leadingAnchor),
            statsView.topAnchor.constraint(equalTo: summaryLabel.bottomAnchor, constant: 6),
            statsView.trailingAnchor.constraint(lessThanOrEqualTo: actionButton.leadingAnchor, constant: -10),
            statsView.bottomAnchor.constraint(lessThanOrEqualTo: contentView.bottomAnchor, constant: -14),
            actionButton.trailingAnchor.constraint(equalTo: contentView.trailingAnchor, constant: -14),
            actionButton.centerYAnchor.constraint(equalTo: contentView.centerYAnchor),
            actionButton.heightAnchor.constraint(equalToConstant: 30),
            actionButton.widthAnchor.constraint(greaterThanOrEqualToConstant: 76),
        ])
        actionButton.setContentCompressionResistancePriority(.required, for: .horizontal)
        actionButton.setContentHuggingPriority(.required, for: .horizontal)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    func configure(card: AorusPluginMarketCard, state: AorusPluginMarketInstallState, busy: Bool, theme: PresentationTheme) {
        // The same card again — after an install, an update, a removal — changes in place and
        // animates; a reused cell showing another card takes its new look at once.
        let sameCard = representedId == card.id
        representedId = card.id
        backgroundColor = theme.aorusGlassListTheme.list.itemBlocksBackgroundColor
        nameLabel.text = card.name
        nameLabel.textColor = theme.aorusGlassListTheme.list.itemPrimaryTextColor
        statsView.update(stats: card.stats, theme: theme)
        summaryLabel.text = card.description
        summaryLabel.textColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor
        let accent = theme.aorusGlassListTheme.list.itemAccentColor
        let title: String
        var filled = false
        switch state {
        case .notInstalled:
            title = AorusPluginMarketText.install
            filled = true
        case .updatable:
            title = AorusPluginMarketText.update
            filled = true
        case .installed:
            title = AorusPluginMarketText.installed
        case .own:
            title = AorusPluginMarketText.yours
        }
        actionButton.apply(AorusPluginPillButton.Style(
            title: title,
            foreground: filled ? .white : accent,
            background: filled ? accent : accent.withAlphaComponent(0.12)
        ), animated: sameCard)
        actionButton.isWorking = busy
        if sameCard, icon.image != nil { return }
        if let cached = AorusPluginMarketClient.shared.cachedIcon(id: card.id) {
            icon.image = cached
        } else {
            icon.image = AorusPluginMarketDrawing.placeholder(id: card.id, side: 112)
            if card.hasIcon {
                AorusPluginMarketClient.shared.icon(id: card.id) { [weak self] image in
                    guard let self, self.representedId == card.id, let image else { return }
                    UIView.transition(with: self.icon, duration: 0.2, options: .transitionCrossDissolve, animations: { self.icon.image = image })
                }
            }
        }
    }

    @objc private func actionTapped() { onAction?() }
}

// MARK: - A plugin's page

/// The sheet a plugin opens into: nearly the whole screen, with the top of the page behind it
/// still showing. A large header with the icon and name, the description that opens up when it
/// is long, who published it, what it may do, and one button that stays at the bottom however
/// far the page is scrolled.
final class AorusPluginMarketDetailController: UIViewController, UIScrollViewDelegate {
    private var card: AorusPluginMarketCard
    private var theme: PresentationTheme
    private var themeSubscription: AorusLiveThemeSubscription?
    /// The plugin's icon once it has come, and the colour the header is washed with from it, so
    /// the sheet drawn again in another theme does not start from the placeholder.
    private var loadedIcon: UIImage?
    private var iconWash: UIColor?
    private var isDescriptionExpanded = false
    private let host: AorusPluginMarketHost
    /// Opens a plugin of one's own in its Appearance, after the sheet has closed.
    var onOpenOwn: ((AorusPluginManifest) -> Void)?
    /// Asks for the permission review of an updated plugin.
    var onReviewAndEnable: ((AorusPluginManifest) -> Void)?

    private let scrollView = UIScrollView()
    private let content = UIStackView()
    private let headerWash = CAGradientLayer()
    private let iconView = UIImageView()
    private let nameLabel = UILabel()
    private let metaLabel = UILabel()
    private let ratingView = AorusPluginMarketRatingView()
    private var statsObserver: NSObjectProtocol?
    /// The vote this device has on the Market, and the one shown: a choice is drawn the moment
    /// it is made and sent behind it, and only the latest choice is sent once the one before
    /// it has been answered.
    private var confirmedVote = AorusPluginMarketVote.none
    private var chosenVote = AorusPluginMarketVote.none
    private var voteInFlight = false
    private var restoreCaption: DispatchWorkItem?
    private let descriptionLabel = UILabel()
    private let moreButton = UIButton(type: .system)
    private let bottomBar = UIVisualEffectView(effect: UIBlurEffect(style: .systemChromeMaterial))
    private let primaryButton = AorusPluginPillButton()
    private let secondaryButton = AorusPluginPillButton()
    private let captionLabel = UILabel()
    private var closeButton: AorusPluginGlassCircleButton?
    private var authorAvatar: (UIView & AorusPluginMarketAvatar)?
    private let authorName = UILabel()
    private let authorUsername = UILabel()
    private let authorBadge = UIImageView()
    private var isWorking = false

    init(card: AorusPluginMarketCard, theme: PresentationTheme, host: AorusPluginMarketHost) {
        self.card = card
        self.theme = theme
        self.host = host
        super.init(nibName: nil, bundle: nil)
        modalPresentationStyle = .pageSheet
        sheetPresentationController?.detents = [.large()]
        sheetPresentationController?.prefersGrabberVisible = true
        sheetPresentationController?.preferredCornerRadius = 28
        themeSubscription = AorusLiveTheme.follow({ [weak self] in self?.theme }, { [weak self] presentationData in
            self?.updateTheme(presentationData.theme)
        })
    }

    /// The sheet in another theme. Its sections are built again in the new colours, scrolled
    /// where they were and with the description as open as it was; the bar, the close button
    /// and the rating are recoloured where they stand.
    private func updateTheme(_ theme: PresentationTheme) {
        self.theme = theme
        guard isViewLoaded else { return }
        overrideUserInterfaceStyle = theme.aorusGlassListTheme.overallDarkAppearance ? .dark : .light
        view.backgroundColor = aorusPluginPageColor(theme)
        updateHeaderWash()
        let offset = scrollView.contentOffset
        for section in content.arrangedSubviews {
            content.removeArrangedSubview(section)
            section.removeFromSuperview()
        }
        buildHeader()
        buildDescription()
        buildAuthor()
        buildPermissions()
        captionLabel.textColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor
        closeButton?.update(tint: theme.aorusGlassListTheme.list.itemPrimaryTextColor.withAlphaComponent(0.72), isDark: theme.aorusGlassListTheme.overallDarkAppearance)
        applyState()
        updateRating(animated: false)
        view.layoutIfNeeded()
        scrollView.contentOffset = offset
    }

    private func updateHeaderWash() {
        if let iconWash {
            headerWash.colors = [iconWash.withAlphaComponent(0.38).cgColor, aorusPluginPageColor(theme).withAlphaComponent(0).cgColor]
        } else {
            headerWash.colors = [theme.aorusGlassListTheme.list.itemAccentColor.withAlphaComponent(0.22).cgColor, aorusPluginPageColor(theme).withAlphaComponent(0).cgColor]
        }
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override func viewDidLoad() {
        super.viewDidLoad()
        overrideUserInterfaceStyle = theme.aorusGlassListTheme.overallDarkAppearance ? .dark : .light
        view.backgroundColor = aorusPluginPageColor(theme)

        updateHeaderWash()
        headerWash.locations = [0, 1]
        view.layer.addSublayer(headerWash)

        scrollView.alwaysBounceVertical = true
        // No scroll bar, as no plugin screen has one: the page is a sheet, not a document.
        scrollView.showsVerticalScrollIndicator = false
        scrollView.showsHorizontalScrollIndicator = false
        scrollView.delegate = self
        scrollView.contentInsetAdjustmentBehavior = .never
        view.addSubview(scrollView)
        content.axis = .vertical
        content.spacing = 0
        content.alignment = .fill
        scrollView.addSubview(content)

        buildHeader()
        buildDescription()
        buildAuthor()
        buildPermissions()
        buildBottomBar()
        buildCloseButton()
        applyState()
        confirmedVote = AorusPluginMarketClient.shared.confirmedVote(id: card.id)
        chosenVote = confirmedVote
        ratingView.onVote = { [weak self] choice in self?.choose(choice) }
        updateRating(animated: false)
        statsObserver = NotificationCenter.default.addObserver(forName: AorusPluginMarketClient.statsChangedNotification, object: nil, queue: .main) { [weak self] note in
            guard let self, note.userInfo?["id"] as? String == self.card.id, let stats = note.userInfo?["stats"] as? AorusPluginMarketStats else { return }
            self.card.stats = stats
            self.confirmedVote = AorusPluginMarketClient.shared.confirmedVote(id: self.card.id)
            self.updateRating(animated: true)
        }
        AorusPluginMarketClient.shared.card(id: card.id) { [weak self] result in
            guard let self, case let .success(card) = result else { return }
            self.card.stats = card.stats
            self.updateRating(animated: true)
        }
    }

    deinit {
        restoreCaption?.cancel()
        if let statsObserver { NotificationCenter.default.removeObserver(statsObserver) }
    }

    /// The Market's totals with this device's choice already counted in them.
    private func updateRating(animated: Bool) {
        ratingView.update(stats: card.stats.moving(vote: confirmedVote, to: chosenVote), vote: chosenVote, theme: theme, animated: animated)
    }

    private func choose(_ choice: AorusPluginMarketVote) {
        chosenVote = chosenVote.toggling(choice)
        updateRating(animated: true)
        sendVote()
    }

    private func sendVote() {
        guard !voteInFlight, chosenVote != confirmedVote else { return }
        let vote = chosenVote
        voteInFlight = true
        AorusPluginMarketClient.shared.vote(id: card.id, vote: vote) { [weak self] result in
            guard let self else { return }
            self.voteInFlight = false
            switch result {
            case let .success(stats):
                self.card.stats = stats
                self.confirmedVote = vote
                self.updateRating(animated: true)
                // Changed again while that one was on its way: the latest choice goes next.
                self.sendVote()
            case let .failure(error):
                self.chosenVote = self.confirmedVote
                self.updateRating(animated: true)
                self.ratingView.reject()
                self.flashCaption(AorusPluginMarketText.message(for: error))
            }
        }
    }

    /// A short word under the button, where the sheet says how things stand, that gives the
    /// line back to what it said before after a few seconds.
    private func flashCaption(_ text: String) {
        restoreCaption?.cancel()
        let previous = restoreCaption == nil ? captionLabel.text : flashedCaptionBase
        flashedCaptionBase = previous
        applyState(caption: text, animated: true)
        let restore = DispatchWorkItem { [weak self] in
            guard let self else { return }
            self.restoreCaption = nil
            let base = self.flashedCaptionBase
            self.flashedCaptionBase = nil
            guard self.captionLabel.text == text else { return }
            self.applyState(caption: base, animated: true)
        }
        restoreCaption = restore
        DispatchQueue.main.asyncAfter(deadline: .now() + 3.5, execute: restore)
    }
    private var flashedCaptionBase: String?

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        let bounds = view.bounds
        let barContent: CGFloat = captionLabel.text?.isEmpty == false ? 104 : 80
        bottomBar.clipsToBounds = true
        let barHeight = barContent + view.safeAreaInsets.bottom
        bottomBar.frame = CGRect(x: 0, y: bounds.height - barHeight, width: bounds.width, height: barHeight)
        let buttonWidth = min(bounds.width - 40, 420)
        let buttonX = (bounds.width - buttonWidth) / 2
        // Delete beside Update slides in from the edge and out to it, rather than appearing
        // with a width of nothing: the primary button gives it room in the same animation.
        let secondaryWidth: CGFloat = 104
        if showsSecondary {
            primaryButton.frame = CGRect(x: buttonX, y: 14, width: buttonWidth - secondaryWidth - 10, height: 52)
            secondaryButton.frame = CGRect(x: primaryButton.frame.maxX + 10, y: 14, width: secondaryWidth, height: 52)
        } else {
            primaryButton.frame = CGRect(x: buttonX, y: 14, width: buttonWidth, height: 52)
            secondaryButton.frame = CGRect(x: buttonX + buttonWidth + 10, y: 14, width: secondaryWidth, height: 52)
        }
        captionLabel.frame = CGRect(x: buttonX, y: primaryButton.frame.maxY + 8, width: buttonWidth, height: 36)

        scrollView.frame = bounds
        let width = min(bounds.width, 640)
        let fitted = content.systemLayoutSizeFitting(CGSize(width: width, height: UIView.layoutFittingCompressedSize.height), withHorizontalFittingPriority: .required, verticalFittingPriority: .fittingSizeLevel)
        content.frame = CGRect(x: (bounds.width - width) / 2, y: 0, width: width, height: fitted.height)
        scrollView.contentSize = CGSize(width: bounds.width, height: fitted.height + barHeight + 12)
        closeButton?.frame = CGRect(x: bounds.width - 16 - 30, y: 16, width: 30, height: 30)
        updateWash()
    }

    func scrollViewDidScroll(_ scrollView: UIScrollView) {
        updateWash()
    }

    private func updateWash() {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        headerWash.frame = CGRect(x: 0, y: -scrollView.contentOffset.y - 200, width: view.bounds.width, height: 560)
        CATransaction.commit()
    }

    // MARK: Building

    private func padded(_ view: UIView, top: CGFloat = 0, bottom: CGFloat = 0, sides: CGFloat = 20) -> UIView {
        let container = UIView()
        view.translatesAutoresizingMaskIntoConstraints = false
        container.addSubview(view)
        NSLayoutConstraint.activate([
            view.leadingAnchor.constraint(equalTo: container.leadingAnchor, constant: sides),
            view.trailingAnchor.constraint(equalTo: container.trailingAnchor, constant: -sides),
            view.topAnchor.constraint(equalTo: container.topAnchor, constant: top),
            view.bottomAnchor.constraint(equalTo: container.bottomAnchor, constant: -bottom),
        ])
        return container
    }

    private func sectionTitle(_ text: String) -> UIView {
        let label = UILabel()
        label.text = text.uppercased()
        label.font = aorusUIFont(13, .semibold)
        label.textColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor
        return padded(label, top: 26, bottom: 8, sides: 36)
    }

    private func cardView(_ inner: UIView) -> UIView {
        let background = AorusUIKitSurfaceView()
        aorusConfigureSurface(background, theme: theme)
        background.layer.cornerCurve = .continuous
        inner.translatesAutoresizingMaskIntoConstraints = false
        background.addSubview(inner)
        NSLayoutConstraint.activate([
            inner.leadingAnchor.constraint(equalTo: background.leadingAnchor, constant: 16),
            inner.trailingAnchor.constraint(equalTo: background.trailingAnchor, constant: -16),
            inner.topAnchor.constraint(equalTo: background.topAnchor, constant: 14),
            inner.bottomAnchor.constraint(equalTo: background.bottomAnchor, constant: -14),
        ])
        return padded(background, sides: 16)
    }

    private func buildHeader() {
        let header = UIStackView()
        header.axis = .vertical
        header.alignment = .center
        header.spacing = 14
        iconView.layer.cornerRadius = 30
        iconView.layer.cornerCurve = .continuous
        iconView.clipsToBounds = true
        iconView.contentMode = .scaleAspectFill
        iconView.image = loadedIcon ?? AorusPluginMarketDrawing.placeholder(id: card.id, side: 256)
        iconView.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            iconView.widthAnchor.constraint(equalToConstant: 124),
            iconView.heightAnchor.constraint(equalToConstant: 124),
        ])
        let shadow = UIView()
        shadow.layer.shadowColor = UIColor.black.cgColor
        shadow.layer.shadowOpacity = theme.aorusGlassListTheme.overallDarkAppearance ? 0.45 : 0.18
        shadow.layer.shadowRadius = 18
        shadow.layer.shadowOffset = CGSize(width: 0, height: 10)
        shadow.translatesAutoresizingMaskIntoConstraints = false
        shadow.addSubview(iconView)
        NSLayoutConstraint.activate([
            iconView.leadingAnchor.constraint(equalTo: shadow.leadingAnchor),
            iconView.trailingAnchor.constraint(equalTo: shadow.trailingAnchor),
            iconView.topAnchor.constraint(equalTo: shadow.topAnchor),
            iconView.bottomAnchor.constraint(equalTo: shadow.bottomAnchor),
        ])
        nameLabel.text = card.name
        nameLabel.font = aorusUIFont(28, .bold)
        nameLabel.textColor = theme.aorusGlassListTheme.list.itemPrimaryTextColor
        nameLabel.textAlignment = .center
        nameLabel.numberOfLines = 2
        let formatter = DateFormatter()
        formatter.dateStyle = .medium
        formatter.timeStyle = .none
        formatter.locale = Locale(identifier: AorusLang.current.rawValue)
        var meta = AorusPluginMarketText.version(card.version)
        if card.updatedAt.timeIntervalSince1970 > 0 {
            meta += " · " + AorusPluginMarketText.updated(formatter.string(from: card.updatedAt))
        }
        metaLabel.text = meta
        metaLabel.font = aorusUIFont(15)
        metaLabel.textColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor
        metaLabel.textAlignment = .center
        metaLabel.numberOfLines = 0
        header.addArrangedSubview(shadow)
        header.setCustomSpacing(18, after: shadow)
        header.addArrangedSubview(nameLabel)
        header.setCustomSpacing(4, after: nameLabel)
        header.addArrangedSubview(metaLabel)
        header.setCustomSpacing(20, after: metaLabel)
        header.addArrangedSubview(ratingView)
        ratingView.translatesAutoresizingMaskIntoConstraints = false
        let ratingWidth = ratingView.widthAnchor.constraint(equalTo: header.widthAnchor)
        ratingWidth.priority = .defaultHigh
        NSLayoutConstraint.activate([
            ratingWidth,
            ratingView.widthAnchor.constraint(lessThanOrEqualToConstant: 440),
            ratingView.heightAnchor.constraint(equalToConstant: 64),
        ])
        content.addArrangedSubview(padded(header, top: 44, bottom: 4, sides: 24))

        if card.hasIcon, loadedIcon == nil {
            AorusPluginMarketClient.shared.icon(id: card.id) { [weak self] image in
                guard let self, let image else { return }
                self.loadedIcon = image
                UIView.transition(with: self.iconView, duration: 0.25, options: .transitionCrossDissolve, animations: { self.iconView.image = image })
                if let average = AorusPluginMarketDrawing.averageColor(of: image) {
                    self.iconWash = average
                    self.updateHeaderWash()
                }
            }
        }
    }

    private func buildDescription() {
        guard !card.description.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
        content.addArrangedSubview(sectionTitle(AorusPluginMarketText.description))
        let stack = UIStackView()
        stack.axis = .vertical
        stack.alignment = .leading
        stack.spacing = 4
        descriptionLabel.text = card.description
        descriptionLabel.font = aorusUIFont(16)
        descriptionLabel.textColor = theme.aorusGlassListTheme.list.itemPrimaryTextColor
        descriptionLabel.numberOfLines = 5
        moreButton.setTitle(AorusPluginMarketText.more, for: .normal)
        moreButton.titleLabel?.font = aorusUIFont(16, .semibold)
        moreButton.tintColor = theme.aorusGlassListTheme.list.itemAccentColor
        moreButton.addTarget(self, action: #selector(expandDescription), for: .touchUpInside)
        // Only when five lines really do cut the text off.
        let measured = (card.description as NSString).boundingRect(
            with: CGSize(width: min(UIScreen.main.bounds.width, 640) - 64, height: .greatestFiniteMagnitude),
            options: [.usesLineFragmentOrigin, .usesFontLeading],
            attributes: [.font: descriptionLabel.font as Any],
            context: nil
        )
        moreButton.isHidden = measured.height <= descriptionLabel.font.lineHeight * 5 + 1
        if isDescriptionExpanded {
            descriptionLabel.numberOfLines = 0
            moreButton.isHidden = true
        }
        stack.addArrangedSubview(descriptionLabel)
        stack.addArrangedSubview(moreButton)
        descriptionLabel.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
        content.addArrangedSubview(cardView(stack))
    }

    @objc private func expandDescription() {
        isDescriptionExpanded = true
        UIView.animate(withDuration: 0.3, delay: 0, options: [.curveEaseInOut], animations: {
            self.descriptionLabel.numberOfLines = 0
            self.moreButton.isHidden = true
            self.view.setNeedsLayout()
            self.view.layoutIfNeeded()
        })
    }

    private func buildAuthor() {
        guard let telegramId = card.authorId else { return }
        content.addArrangedSubview(sectionTitle(AorusPluginMarketText.author))
        let row = UIControl()
        let avatar = host.makeAvatarView(size: 44)
        authorAvatar = avatar
        avatar.isUserInteractionEnabled = false
        authorName.text = AorusPluginMarketText.userId(telegramId)
        authorName.font = aorusUIFont(17, .semibold)
        authorName.textColor = theme.aorusGlassListTheme.list.itemPrimaryTextColor
        authorUsername.font = aorusUIFont(14)
        authorUsername.textColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor
        authorBadge.contentMode = .scaleAspectFit
        authorBadge.image = host.badge(telegramId: telegramId, height: 18, accent: theme.aorusGlassListTheme.list.itemAccentColor)
        authorBadge.isHidden = authorBadge.image == nil
        let chevron = UIImageView(image: UIImage(systemName: "chevron.right", withConfiguration: UIImage.SymbolConfiguration(pointSize: 14, weight: .semibold)))
        chevron.tintColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor.withAlphaComponent(0.6)
        let nameLine = UIStackView(arrangedSubviews: [authorName, authorBadge])
        nameLine.axis = .horizontal
        nameLine.spacing = 5
        nameLine.alignment = .center
        let texts = UIStackView(arrangedSubviews: [nameLine, authorUsername])
        texts.axis = .vertical
        texts.spacing = 1
        texts.isUserInteractionEnabled = false
        [avatar, texts, chevron].forEach {
            $0.translatesAutoresizingMaskIntoConstraints = false
            row.addSubview($0)
        }
        NSLayoutConstraint.activate([
            avatar.leadingAnchor.constraint(equalTo: row.leadingAnchor),
            avatar.topAnchor.constraint(equalTo: row.topAnchor),
            avatar.bottomAnchor.constraint(equalTo: row.bottomAnchor),
            avatar.widthAnchor.constraint(equalToConstant: 44),
            avatar.heightAnchor.constraint(equalToConstant: 44),
            texts.leadingAnchor.constraint(equalTo: avatar.trailingAnchor, constant: 12),
            texts.centerYAnchor.constraint(equalTo: row.centerYAnchor),
            texts.trailingAnchor.constraint(lessThanOrEqualTo: chevron.leadingAnchor, constant: -8),
            chevron.trailingAnchor.constraint(equalTo: row.trailingAnchor),
            chevron.centerYAnchor.constraint(equalTo: row.centerYAnchor),
            authorBadge.heightAnchor.constraint(equalToConstant: 18),
        ])
        row.addTarget(self, action: #selector(openAuthor), for: .touchUpInside)
        row.accessibilityLabel = AorusPluginMarketText.author
        content.addArrangedSubview(cardView(row))
        avatar.show(author: nil, fallbackName: authorName.text ?? "")
        host.loadAuthor(telegramId: telegramId) { [weak self] author in
            guard let self else { return }
            self.authorAvatar?.show(author: author, fallbackName: author?.name ?? AorusPluginMarketText.userId(telegramId))
            if let author {
                self.authorName.text = author.name
                self.authorUsername.text = author.username.map { "@" + $0 }
            }
            self.view.setNeedsLayout()
        }
    }

    @objc private func openAuthor() {
        guard let telegramId = card.authorId else { return }
        host.openProfile(telegramId: telegramId, dismissing: self)
    }

    private func buildPermissions() {
        content.addArrangedSubview(sectionTitle(AorusPluginMarketText.permissions))
        let stack = UIStackView()
        stack.axis = .vertical
        stack.spacing = 14
        let rows = card.permissions.compactMap(AorusPluginMarketDrawing.permission)
        if rows.isEmpty {
            let label = UILabel()
            label.text = AorusPluginMarketText.noPermissions
            label.font = aorusUIFont(16)
            label.textColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor
            label.numberOfLines = 0
            stack.addArrangedSubview(label)
        }
        for item in rows {
            let tile = UIImageView(image: AorusPluginMarketDrawing.permissionTile(symbol: item.symbol, color: item.color))
            tile.setContentHuggingPriority(.required, for: .horizontal)
            let title = UILabel()
            title.text = item.title
            title.font = aorusUIFont(16, .semibold)
            title.textColor = theme.aorusGlassListTheme.list.itemPrimaryTextColor
            title.numberOfLines = 0
            let body = UILabel()
            body.text = item.body
            body.font = aorusUIFont(14)
            body.textColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor
            body.numberOfLines = 0
            let texts = UIStackView(arrangedSubviews: [title, body])
            texts.axis = .vertical
            texts.spacing = 2
            let row = UIStackView(arrangedSubviews: [tile, texts])
            row.axis = .horizontal
            row.alignment = .top
            row.spacing = 12
            stack.addArrangedSubview(row)
        }
        content.addArrangedSubview(cardView(stack))
        let spacer = UIView()
        spacer.heightAnchor.constraint(equalToConstant: 24).isActive = true
        content.addArrangedSubview(spacer)
    }

    private func buildBottomBar() {
        view.addSubview(bottomBar)
        primaryButton.titleLabel?.font = aorusUIFont(17, .semibold)
        primaryButton.layer.cornerRadius = 26
        primaryButton.addTarget(self, action: #selector(primaryTapped), for: .touchUpInside)
        secondaryButton.titleLabel?.font = aorusUIFont(17, .semibold)
        secondaryButton.layer.cornerRadius = 26
        secondaryButton.alpha = 0
        secondaryButton.addTarget(self, action: #selector(deleteTapped), for: .touchUpInside)
        captionLabel.font = aorusUIFont(13)
        captionLabel.textColor = theme.aorusGlassListTheme.list.itemSecondaryTextColor
        captionLabel.textAlignment = .center
        captionLabel.numberOfLines = 2
        [primaryButton, secondaryButton, captionLabel].forEach(bottomBar.contentView.addSubview)
    }

    private func buildCloseButton() {
        // Telegram's own glass, round, with the cross drawn at the weight of the sheet's other
        // controls — not a flat grey disc that showed the header through its edge.
        let button = AorusPluginGlassCircleButton(
            glass: host.makeGlassBackground(),
            symbol: "xmark",
            pointSize: 12,
            weight: .bold,
            tint: theme.aorusGlassListTheme.list.itemPrimaryTextColor.withAlphaComponent(0.72),
            isDark: theme.aorusGlassListTheme.overallDarkAppearance,
            shadow: false
        )
        button.accessibilityLabel = aorusL("Закрыть", "Close")
        button.addTarget(self, action: #selector(closeTapped), for: .touchUpInside)
        view.addSubview(button)
        closeButton = button
    }

    @objc private func closeTapped() { dismiss(animated: true) }

    // MARK: State

    /// Whether Delete stands beside the primary button: an installed plugin with an update.
    private var showsSecondary = false

    /// Draws the buttons for where the plugin stands now. The first time, as it is; after an
    /// install, an update or a removal, as one movement: the primary button crossfades to what
    /// it says now, Delete slides in beside it or out, and the caption and the bar's height
    /// follow in the same spring.
    private func applyState(caption: String? = nil, animated: Bool = false) {
        let accent = theme.aorusGlassListTheme.list.itemAccentColor
        let destructive = theme.aorusGlassListTheme.list.itemDestructiveColor
        let filled = { (title: String) in AorusPluginPillButton.Style(title: title, foreground: .white, background: accent) }
        let tinted = { (title: String) in AorusPluginPillButton.Style(title: title, foreground: destructive, background: destructive.withAlphaComponent(0.12)) }
        let primary: AorusPluginPillButton.Style
        let secondary: Bool
        let text: String?
        switch AorusPluginMarketInstallState.of(card) {
        case .notInstalled:
            primary = filled(AorusPluginMarketText.install)
            secondary = false
            text = caption
        case let .updatable(manifest):
            primary = filled(AorusPluginMarketText.update)
            secondary = true
            text = caption ?? AorusPluginMarketText.installedVersion(manifest.market?.version ?? manifest.version)
        case .installed:
            primary = tinted(AorusPluginMarketText.delete)
            secondary = false
            text = caption
        case .own:
            primary = filled(AorusPluginMarketText.open)
            secondary = false
            text = caption ?? AorusPluginMarketText.ownPlugin
        }
        secondaryButton.apply(tinted(AorusPluginMarketText.delete), animated: false)
        primaryButton.apply(primary, animated: animated)
        showsSecondary = secondary
        if animated, captionLabel.text != text {
            UIView.transition(with: captionLabel, duration: 0.25, options: [.transitionCrossDissolve, .beginFromCurrentState], animations: {
                self.captionLabel.text = text
            }, completion: nil)
        } else {
            captionLabel.text = text
        }
        guard animated, view.window != nil else {
            secondaryButton.alpha = secondary ? 1 : 0
            view.setNeedsLayout()
            return
        }
        UIView.animate(withDuration: 0.42, delay: 0, usingSpringWithDamping: 0.86, initialSpringVelocity: 0, options: [.beginFromCurrentState, .allowUserInteraction], animations: {
            self.secondaryButton.alpha = secondary ? 1 : 0
            self.view.setNeedsLayout()
            self.view.layoutIfNeeded()
        }, completion: nil)
    }

    private func setWorking(_ working: Bool) {
        isWorking = working
        primaryButton.isWorking = working
        secondaryButton.isEnabled = !working
    }

    @objc private func primaryTapped() {
        guard !isWorking else { return }
        switch AorusPluginMarketInstallState.of(card) {
        case .notInstalled:
            setWorking(true)
            AorusPluginMarketInstaller.install(card) { [weak self] result in
                guard let self else { return }
                self.setWorking(false)
                switch result {
                case .success:
                    UINotificationFeedbackGenerator().notificationOccurred(.success)
                    self.applyState(caption: AorusPluginMarketText.installedOff, animated: true)
                case let .failure(error):
                    self.showError(AorusPluginMarketText.installFailed, AorusPluginMarketText.message(for: error))
                }
            }
        case let .updatable(manifest):
            setWorking(true)
            AorusPluginMarketInstaller.update(manifest, to: card) { [weak self] result in
                guard let self else { return }
                self.setWorking(false)
                switch result {
                case let .success(updated):
                    UINotificationFeedbackGenerator().notificationOccurred(.success)
                    self.applyState(caption: AorusPluginMarketText.updatedOff(self.card.version), animated: true)
                    if updated.wasEnabled {
                        self.offerReenable(updated.manifest)
                    }
                case let .failure(error):
                    self.showError(AorusPluginMarketText.installFailed, AorusPluginMarketText.message(for: error))
                }
            }
        case let .installed(manifest):
            confirmDelete(manifest)
        case let .own(manifest):
            let open = onOpenOwn
            dismiss(animated: true) { open?(manifest) }
        }
    }

    @objc private func deleteTapped() {
        switch AorusPluginMarketInstallState.of(card) {
        case let .updatable(manifest), let .installed(manifest):
            confirmDelete(manifest)
        default:
            break
        }
    }

    private func confirmDelete(_ manifest: AorusPluginManifest) {
        let alert = UIAlertController(title: AorusPluginMarketText.deleteConfirm, message: manifest.name, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: aorusL("Отмена", "Cancel"), style: .cancel))
        alert.addAction(UIAlertAction(title: AorusPluginMarketText.delete, style: .destructive) { [weak self] _ in
            AorusPluginMarketInstaller.remove(manifest)
            self?.applyState(animated: true)
        })
        present(alert, animated: true)
    }

    /// The updated plugin was on before. Offer to turn it back on through the same review any
    /// plugin gets, from the list under this sheet.
    private func offerReenable(_ manifest: AorusPluginManifest) {
        let alert = UIAlertController(title: card.name, message: AorusPluginMarketText.updatedOff(card.version), preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: aorusL("Отмена", "Cancel"), style: .cancel))
        alert.addAction(UIAlertAction(title: AorusPluginMarketText.turnOn, style: .default) { [weak self] _ in
            guard let self else { return }
            let review = self.onReviewAndEnable
            self.dismiss(animated: true) { review?(manifest) }
        })
        present(alert, animated: true)
    }

    private func showError(_ title: String, _ message: String) {
        let alert = UIAlertController(title: title, message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "OK", style: .default))
        present(alert, animated: true)
    }
}

// MARK: - My plugins

/// Everything this licence published, one row per plugin with where each version stands:
/// live, waiting for a moderator, rejected with the moderator's reason, or taken down. A row
/// opens the plugin's Appearance, where the description, version and code are changed and the
/// next version is published from.
final class AorusPluginMarketMineController: ViewController, UITableViewDataSource, UITableViewDelegate {
    private var presentationData: PresentationData
    private var themeSubscription: AorusLiveThemeSubscription?
    private let tableView = AorusGroupedTableView(frame: .zero, style: aorusPluginTableStyle())
    private var owned: [AorusPluginMarketOwnedPlugin]
    private let banner = UILabel()
    private var storeObserver: NSObjectProtocol?
    /// Opens the author's working copy of a plugin, making one from the live version when this
    /// phone has none.
    var openWorkingCopy: ((AorusPluginMarketOwnedPlugin) -> Void)?

    init(presentationData: PresentationData, owned: [AorusPluginMarketOwnedPlugin]) {
        self.presentationData = presentationData
        self.owned = owned
        super.init(navigationBarPresentationData: NavigationBarPresentationData(presentationData: presentationData))
        title = AorusPluginMarketText.myPlugins
        statusBar.statusBarStyle = presentationData.theme.rootController.statusBarStyle.style
        themeSubscription = AorusLiveTheme.follow({ [weak self] in self?.presentationData.theme }, { [weak self] presentationData in
            self?.updatePresentationData(presentationData)
        })
    }

    private func updatePresentationData(_ presentationData: PresentationData) {
        self.presentationData = presentationData
        aorusUpdateChrome(presentationData)
        guard isNodeLoaded else { return }
        let theme = presentationData.theme
        displayNode.backgroundColor = aorusPluginPageColor(theme)
        aorusConfigureTable(tableView, theme: theme)
        tableView.separatorColor = theme.aorusGlassListTheme.list.itemBlocksSeparatorColor
        banner.textColor = theme.aorusGlassListTheme.list.itemDestructiveColor
        tableView.reloadData()
    }

    required init(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    deinit {
        if let storeObserver { NotificationCenter.default.removeObserver(storeObserver) }
    }

    override func loadDisplayNode() {
        displayNode = ViewControllerTracingNode()
        let theme = presentationData.theme
        displayNode.backgroundColor = aorusPluginPageColor(theme)
        aorusConfigureTable(tableView, theme: theme)
        tableView.separatorColor = theme.aorusGlassListTheme.list.itemBlocksSeparatorColor
        tableView.dataSource = self
        tableView.delegate = self
        tableView.register(AorusPluginMarketMineCell.self, forCellReuseIdentifier: "mine")
        tableView.rowHeight = UITableView.automaticDimension
        tableView.estimatedRowHeight = 88
        let refresh = UIRefreshControl()
        refresh.addTarget(self, action: #selector(reload(_:)), for: .valueChanged)
        tableView.refreshControl = refresh
        displayNode.view.addSubview(tableView)
        storeObserver = NotificationCenter.default.addObserver(forName: AorusPluginStore.changedNotification, object: nil, queue: .main) { [weak self] _ in
            self?.tableView.reloadData()
        }
        displayNodeDidLoad()
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        reload(nil)
    }

    override func containerLayoutUpdated(_ layout: ContainerViewLayout, transition: ContainedViewLayoutTransition) {
        super.containerLayoutUpdated(layout, transition: transition)
        let top = navigationLayout(layout: layout).navigationFrame.maxY
        aorusConfigureTableLayout(tableView, layout: layout)
        transition.updateFrame(view: tableView, frame: tableView.frameForLayout(CGRect(x: 0, y: top, width: layout.size.width, height: layout.size.height - top)))
        tableView.contentInset.bottom = layout.intrinsicInsets.bottom
    }

    @objc private func reload(_ sender: UIRefreshControl?) {
        AorusPluginMarketClient.shared.mine { [weak self] result in
            guard let self else { return }
            sender?.endRefreshing()
            switch result {
            case let .success(owned):
                let hadPlugins = !self.owned.isEmpty
                self.owned = owned
                self.tableView.tableHeaderView = nil
                // The last of them deleted: My Plugins only exists for someone who has some.
                if owned.isEmpty, hadPlugins, let navigation = self.navigationController as? NavigationController,
                   navigation.viewControllers.last === self {
                    _ = navigation.popViewController(animated: true)
                    return
                }
            case let .failure(error):
                if error == .authorBanned { self.showBanner(AorusPluginMarketText.banned) }
            }
            self.tableView.reloadData()
        }
    }

    private func showBanner(_ text: String) {
        banner.text = text
        banner.font = aorusUIFont(15, .semibold)
        banner.textColor = presentationData.theme.aorusGlassListTheme.list.itemDestructiveColor
        banner.textAlignment = .center
        banner.numberOfLines = 0
        banner.frame = CGRect(x: 0, y: 0, width: tableView.bounds.width, height: 64)
        tableView.tableHeaderView = banner
    }

    func numberOfSections(in tableView: UITableView) -> Int { 1 }
    func tableView(_ tableView: UITableView, numberOfRowsInSection section: Int) -> Int { owned.count }

    func tableView(_ tableView: UITableView, cellForRowAt indexPath: IndexPath) -> UITableViewCell {
        let cell = tableView.dequeueReusableCell(withIdentifier: "mine", for: indexPath) as! AorusPluginMarketMineCell
        cell.configure(owned[indexPath.row], theme: presentationData.theme)
        return cell
    }

    func tableView(_ tableView: UITableView, didSelectRowAt indexPath: IndexPath) {
        tableView.deselectRow(at: indexPath, animated: true)
        openWorkingCopy?(owned[indexPath.row])
    }
}

final class AorusPluginMarketMineCell: AorusGroupedTableCell {
    private let icon = UIImageView()
    private let nameLabel = UILabel()
    private let statusStack = UIStackView()
    private var representedId: String?

    override init(style: UITableViewCell.CellStyle, reuseIdentifier: String?) {
        super.init(style: style, reuseIdentifier: reuseIdentifier)
        icon.layer.cornerRadius = 11
        icon.layer.cornerCurve = .continuous
        icon.clipsToBounds = true
        nameLabel.font = aorusUIFont(17, .semibold)
        statusStack.axis = .vertical
        statusStack.spacing = 2
        [icon, nameLabel, statusStack].forEach {
            $0.translatesAutoresizingMaskIntoConstraints = false
            contentView.addSubview($0)
        }
        NSLayoutConstraint.activate([
            icon.leadingAnchor.constraint(equalTo: contentView.leadingAnchor, constant: 14),
            icon.topAnchor.constraint(equalTo: contentView.topAnchor, constant: 14),
            icon.widthAnchor.constraint(equalToConstant: 48),
            icon.heightAnchor.constraint(equalToConstant: 48),
            icon.bottomAnchor.constraint(lessThanOrEqualTo: contentView.bottomAnchor, constant: -14),
            nameLabel.leadingAnchor.constraint(equalTo: icon.trailingAnchor, constant: 12),
            nameLabel.topAnchor.constraint(equalTo: contentView.topAnchor, constant: 14),
            nameLabel.trailingAnchor.constraint(lessThanOrEqualTo: contentView.trailingAnchor, constant: -14),
            statusStack.leadingAnchor.constraint(equalTo: nameLabel.leadingAnchor),
            statusStack.topAnchor.constraint(equalTo: nameLabel.bottomAnchor, constant: 4),
            statusStack.trailingAnchor.constraint(lessThanOrEqualTo: contentView.trailingAnchor, constant: -14),
            statusStack.bottomAnchor.constraint(lessThanOrEqualTo: contentView.bottomAnchor, constant: -14),
        ])
        accessoryType = .disclosureIndicator
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    func configure(_ plugin: AorusPluginMarketOwnedPlugin, theme: PresentationTheme) {
        representedId = plugin.id
        backgroundColor = theme.aorusGlassListTheme.list.itemBlocksBackgroundColor
        nameLabel.text = plugin.newest.name
        nameLabel.textColor = theme.aorusGlassListTheme.list.itemPrimaryTextColor
        statusStack.arrangedSubviews.forEach { $0.removeFromSuperview() }
        func line(_ text: String, _ color: UIColor) {
            let label = UILabel()
            label.text = text
            label.font = aorusUIFont(14, .medium)
            label.textColor = color
            label.numberOfLines = 0
            statusStack.addArrangedSubview(label)
        }
        if let live = plugin.live {
            line(AorusPluginMarketText.published(live.version), .systemGreen)
        }
        if let pending = plugin.pending {
            line(AorusPluginMarketText.underReview + " · " + pending.version, .systemOrange)
        }
        if let rejected = plugin.rejected, rejected.version != plugin.live?.version {
            let reason = rejected.reason.isEmpty ? "" : " — " + rejected.reason
            line(AorusPluginMarketText.rejected + " · " + rejected.version + reason, theme.aorusGlassListTheme.list.itemDestructiveColor)
        }
        if plugin.live == nil, let takenDown = plugin.takenDown {
            let reason = takenDown.reason.isEmpty ? "" : " — " + takenDown.reason
            line(AorusPluginMarketText.takenDown + reason, theme.aorusGlassListTheme.list.itemSecondaryTextColor)
        }
        icon.image = AorusPluginMarketClient.shared.cachedIcon(id: plugin.id) ?? AorusPluginMarketDrawing.placeholder(id: plugin.id, side: 96)
        AorusPluginMarketClient.shared.icon(id: plugin.id) { [weak self] image in
            guard let self, self.representedId == plugin.id, let image else { return }
            self.icon.image = image
        }
    }
}
