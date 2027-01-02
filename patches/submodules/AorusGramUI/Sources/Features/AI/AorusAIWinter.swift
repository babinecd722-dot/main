import UIKit
import Display
import SwiftSignalKit
import Postbox
import TelegramCore
import TelegramPresentationData
import AccountContext
import ComponentFlow
import AppBundle
import StickerResources
import AorusGram

struct AorusAIOrnament: Codable {
    let id: String
    let file: TelegramMediaFile?
    let title: String

    static var originals: [Self] {
        let names = [
            ("Noel", "Колпак", "Santa hat"), ("Fir", "Ёлка", "Tree"), ("Aurora", "Аврора", "Aurora"),
            ("Chime", "Колокольчики", "Bells"), ("Candy", "Леденец", "Candy cane"), ("Surprise", "Подарок", "Present"),
            ("Crystal", "Снежинка", "Snowflake"), ("Heart", "Сердце", "Heart"), ("Ginger", "Пряник", "Gingerbread"),
            ("Moon", "Месяц", "Moon"), ("Year2027", "2027", "2027"), ("Mitten", "Варежка", "Mitten")
        ]
        return names.map { Self(id: $0.0, file: nil, title: aorusAILocalized($0.1, $0.2)) }
    }

    func restoredOriginal(in catalog: [Self]) -> Self? {
        let key = id == "Snowman" ? "Year2027" : id
        return catalog.first { $0.id == key }
    }

    static func gift(_ gift: StarGift, id: String) -> Self? {
        switch gift {
        case let .generic(generic):
            return Self(id: id, file: generic.file, title: generic.title ?? aorusAILocalized("Подарок", "Gift"))
        case let .unique(unique):
            for attribute in unique.attributes {
                if case let .model(_, file, _, _) = attribute {
                    return Self(id: id, file: file, title: "\(unique.title) #\(unique.number)")
                }
            }
            return nil
        }
    }

    static func received(_ entry: ProfileGiftsContext.State.StarGift) -> Self? {
        let key: String
        switch entry.reference {
        case let .peer(peer, id)?: key = "p:\(peer.toInt64()):\(id)"
        case let .message(message)?: key = "m:\(message.peerId.toInt64()):\(message.namespace):\(message.id)"
        case let .slug(slug)?: key = "s:\(slug)"
        case nil:
            switch entry.gift {
            case let .unique(gift): key = "u:\(gift.id)"
            case let .generic(gift): key = "g:\(gift.id):\(entry.date)"
            }
        }
        return gift(entry.gift, id: key)
    }
}

struct AorusAIWinterSelection {
    static let limit = 4
    private(set) var items: [AorusAIOrnament] = []

    init(_ saved: [AorusAIOrnament]) {
        for item in saved where !contains(item) {
            items.append(item)
            if items.count == Self.limit { break }
        }
    }

    func contains(_ item: AorusAIOrnament) -> Bool {
        items.contains { $0.id == item.id }
    }

    mutating func toggle(_ item: AorusAIOrnament) {
        if let index = items.firstIndex(where: { $0.id == item.id }) {
            items.remove(at: index)
        } else {
            if items.count == Self.limit { items.removeFirst() }
            items.append(item)
        }
    }
}

enum AorusAIWinter {
    static func enabled(_ account: Int64) -> Bool {
        (UserDefaults.standard.object(forKey: "ai.winter.enabled.\(account)") as? Bool) ?? true
    }

    static func setEnabled(_ enabled: Bool, account: Int64) {
        UserDefaults.standard.set(enabled, forKey: "ai.winter.enabled.\(account)")
    }

    static func selection(_ account: Int64) -> AorusAIWinterSelection {
        let catalog = AorusAIOrnament.originals
        guard let data = UserDefaults.standard.data(forKey: "ai.winter.toys.\(account)"),
              let saved = try? JSONDecoder().decode([AorusAIOrnament].self, from: data) else {
            return AorusAIWinterSelection(Array(catalog.prefix(4)))
        }
        return AorusAIWinterSelection(saved.compactMap { item in
            if item.file != nil {
                return item.id.hasPrefix("local:") && !AorusFakeGiftsStore.isEnabled ? nil : item
            }
            return item.restoredOriginal(in: catalog)
        })
    }

    static func save(_ selection: AorusAIWinterSelection, account: Int64) {
        if let data = try? JSONEncoder().encode(selection.items) {
            UserDefaults.standard.set(data, forKey: "ai.winter.toys.\(account)")
        }
    }

    static func icon(enabled: Bool) -> UIImage? {
        let size = CGSize(width: 24, height: 24)
        let symbol = UIImage(systemName: "snowflake", withConfiguration: UIImage.SymbolConfiguration(pointSize: 18, weight: .medium))
        return UIGraphicsImageRenderer(size: size).image { renderer in
            symbol?.draw(in: CGRect(x: 1, y: 1, width: 22, height: 22))
            if !enabled {
                let ctx = renderer.cgContext
                ctx.setLineCap(.round)
                for width: CGFloat in [5, 2] {
                    ctx.setBlendMode(width == 5 ? .clear : .normal)
                    ctx.setStrokeColor(UIColor.black.cgColor)
                    ctx.setLineWidth(width)
                    ctx.strokeLineSegments(between: [CGPoint(x: 2, y: 2), CGPoint(x: 22, y: 22)])
                }
            }
        }.withRenderingMode(.alwaysTemplate)
    }
}

/// Screen-local snowfall. Its controller determines the clipping area and stacking order.
final class AorusAIFlurry: UIView {
    var enabled = false { didSet { if enabled != oldValue { refresh() } } }
    var visible = false { didSet { if visible != oldValue { refresh() } } }
    var dark = false { didSet { if dark != oldValue { restart() } } }
    var onMotion: ((Bool) -> Void)?
    private var emitter: CAEmitterLayer?
    private var active = false
    private var field = CGSize.zero

    override init(frame: CGRect) {
        super.init(frame: frame)
        clipsToBounds = true
        isUserInteractionEnabled = false
        accessibilityElementsHidden = true
        for name in [UIApplication.willResignActiveNotification, UIApplication.didEnterBackgroundNotification] {
            NotificationCenter.default.addObserver(self, selector: #selector(pause), name: name, object: nil)
        }
        NotificationCenter.default.addObserver(self, selector: #selector(resume), name: UIApplication.didBecomeActiveNotification, object: nil)
        for name in [UIAccessibility.reduceMotionStatusDidChangeNotification, ProcessInfo.thermalStateDidChangeNotification, Notification.Name.NSProcessInfoPowerStateDidChange] {
            NotificationCenter.default.addObserver(self, selector: #selector(budgetChanged), name: name, object: nil)
        }
    }

    required init?(coder: NSCoder) { fatalError() }

    @objc private func pause() { active = false; refresh() }
    @objc private func resume() { active = true; refresh() }
    @objc private func budgetChanged() {
        DispatchQueue.main.async { [weak self] in self?.restart() }
    }

    override func didMoveToWindow() {
        super.didMoveToWindow()
        active = window != nil && UIApplication.shared.applicationState == .active
        refresh()
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        // Clip a taller field as the keyboard comes up or the composer grows.
        // Reseeding it for each text line would make all the flakes jump.
        if field.width != bounds.width || field.height < bounds.height || bounds.isEmpty {
            field = bounds.size
            restart()
        }
    }

    private func restart() {
        emitter?.removeFromSuperlayer()
        emitter = nil
        refresh()
    }

    private func refresh() {
        let runs = active && enabled && visible && window != nil && !bounds.isEmpty
            && !UIAccessibility.isReduceMotionEnabled && ProcessInfo.processInfo.thermalState != .critical
        if runs {
            if emitter == nil {
                field = bounds.size
                emitter = AorusPluginEffectsRenderer.shared.makeCompanionSnow(in: self, dark: dark)
            }
        } else {
            emitter?.removeFromSuperlayer()
            emitter = nil
        }
        onMotion?(runs)
    }
}

/// One material and two independent 44-point tap targets.
final class AorusAIWinterActions: UIView {
    private let glass = AorusAIGlassView(interactive: true)
    let toggle = UIButton(type: .system)
    let compose = UIButton(type: .system)
    private var dark = false

    override init(frame: CGRect) {
        super.init(frame: frame)
        addSubview(glass)
        glass.contentView.addSubview(toggle)
        glass.contentView.addSubview(compose)
        toggle.accessibilityLabel = aorusAILocalized("Новогодняя атмосфера", "Winter atmosphere")
        compose.accessibilityLabel = aorusAILocalized("Новый диалог", "New chat")
    }

    required init?(coder: NSCoder) { fatalError() }

    func configure(theme: PresentationTheme) {
        dark = theme.overallDarkAppearance
        tintColor = AorusAIPalette.resolve(theme).label
        let image = AorusMaxInterface.isEnabled ? AorusMaxInterface.headerButtonImage(.compose, dark: dark) : nil
        compose.setImage(image?.withRenderingMode(.alwaysOriginal) ?? UIImage(systemName: "square.and.pencil", withConfiguration: UIImage.SymbolConfiguration(pointSize: 17, weight: .semibold)), for: .normal)
        setNeedsLayout()
    }

    func update(enabled: Bool) {
        toggle.setImage(AorusAIWinter.icon(enabled: enabled), for: .normal)
        toggle.accessibilityValue = enabled ? aorusAILocalized("Включено", "On") : aorusAILocalized("Выключено", "Off")
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        glass.frame = bounds
        glass.update(size: bounds.size, cornerRadius: bounds.height / 2, isDark: dark, transition: .immediate)
        toggle.frame = CGRect(x: 0, y: 0, width: bounds.midX, height: bounds.height)
        compose.frame = toggle.frame.offsetBy(dx: bounds.midX, dy: 0)
    }
}

/// Telegram's cached first-frame representation keeps animated gifts still and transparent.
private func ornamentView(_ item: AorusAIOrnament, context: AccountContext) -> UIView {
    let artwork: UIView
    if let file = item.file {
        let view = TransformImageView(frame: .zero)
        let size = CGSize(width: 64, height: 64)
        if file.isAnimatedSticker || file.isVideoSticker {
            view.setSignal(chatMessageAnimatedSticker(postbox: context.account.postbox, userLocation: .other,
                file: file, small: false, size: CGSize(width: 192, height: 192), fetched: true))
        } else {
            view.setSignal(chatMessageSticker(postbox: context.account.postbox, userLocation: .other,
                file: file, small: false, fetched: true))
        }
        view.asyncLayout()(TransformImageArguments(corners: ImageCorners(), imageSize: size, boundingSize: size,
            intrinsicInsets: .zero, resizeMode: .fill(.clear)))()
        artwork = view
    } else {
        let icon = UIImageView(image: UIImage(bundleImageName: "Components/AorusWinter" + item.id))
        icon.contentMode = .scaleAspectFit
        artwork = icon
    }
    artwork.isUserInteractionEnabled = false
    artwork.accessibilityElementsHidden = true
    return artwork
}

// Evaluate only when the still image changes. Transparent margins vary between gifts.
enum AorusAIThreadAnchors {
    static let resolution = 48

    static func points(rgba: UnsafeRawBufferPointer) -> [CGPoint] {
        let n = resolution
        guard rgba.count == n * n * 4 else { return [] }
        return [n / 2 - 4, n / 2 + 4].compactMap { target in
            var bestScore = Int.max
            var best: CGPoint?
            for y in 0..<n {
                if y >= bestScore { break }
                for x in 0..<n where rgba[(y * n + x) * 4 + 3] >= 150 {
                    let score = y + 3 * abs(x - target)
                    if score < bestScore {
                        bestScore = score
                        best = CGPoint(x: (CGFloat(x) + 0.5) / CGFloat(n), y: (CGFloat(y) + 0.5) / CGFloat(n))
                    }
                }
            }
            return best
        }
    }
}

extension AorusAIThreadAnchors {
    static func points(in source: CGImage?) -> [CGPoint] {
        guard let source = source else { return [] }
        let n = resolution
        // Explicit RGBA byte order keeps alpha at offset 3 on arm64 and Intel.
        let format = CGBitmapInfo.byteOrder32Big.rawValue | CGImageAlphaInfo.premultipliedLast.rawValue
        guard let bitmap = CGContext(data: nil, width: n, height: n, bitsPerComponent: 8, bytesPerRow: n * 4,
                                     space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: format) else { return [] }
        let area = CGRect(x: 0, y: 0, width: n, height: n)
        bitmap.setBlendMode(.copy)
        bitmap.draw(source, in: area)
        guard let data = bitmap.data else { return [] }
        return withExtendedLifetime(bitmap) {
            points(rgba: UnsafeRawBufferPointer(start: data, count: n * n * 4))
        }
    }
}

private final class AorusAIPendant: UIView {
    private let artwork: UIView
    private static let headroom: CGFloat = 3
    private static let drop: CGFloat = 6
    private var anchors: [CGPoint] = []

    init(artwork: UIView) {
        self.artwork = artwork
        super.init(frame: .zero)
        isUserInteractionEnabled = false
        isOpaque = false
        contentMode = .redraw
        addSubview(artwork)
        if let gift = artwork as? TransformImageView {
            gift.imageUpdated = { [weak self] image in self?.attach(to: image) }
            attach(to: gift.image)
        } else {
            attach(to: (artwork as? UIImageView)?.image)
        }
    }

    required init?(coder: NSCoder) { fatalError() }

    private func attach(to image: UIImage?) {
        anchors = AorusAIThreadAnchors.points(in: image?.cgImage)
        setNeedsDisplay()
    }

    func place(at pivot: CGPoint, side: CGFloat) {
        // Leave space above the pivot for the two turns around the cable.
        let height = Self.headroom + Self.drop + side
        bounds = CGRect(x: 0, y: 0, width: side, height: height)
        layer.anchorPoint = CGPoint(x: 0.5, y: Self.headroom / height)
        layer.position = pivot
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        artwork.frame = CGRect(x: 0, y: Self.headroom + Self.drop, width: bounds.width, height: bounds.width)
    }

    // UIView caches these strokes. Only the parent transform animates during sway.
    override func draw(_ rect: CGRect) {
        guard anchors.count == 2, let ctx = UIGraphicsGetCurrentContext() else { return }
        ctx.translateBy(x: bounds.midX, y: Self.headroom)
        ctx.setLineCap(.round)

        func cord(_ path: CGPath, front: Bool, wrap: Bool = false) {
            func stroke(_ width: CGFloat, _ rgb: UInt32, _ x: CGFloat, _ y: CGFloat, twisted: Bool = false) {
                ctx.saveGState()
                ctx.translateBy(x: x, y: y)
                ctx.setLineWidth(width)
                ctx.setStrokeColor(red: CGFloat(rgb >> 16) / 255, green: CGFloat((rgb >> 8) & 255) / 255,
                                   blue: CGFloat(rgb & 255) / 255, alpha: 1)
                if twisted { ctx.setLineDash(phase: 0, lengths: [0.86, 1.08]) }
                ctx.addPath(path)
                ctx.strokePath()
                ctx.restoreGState()
            }
            stroke(1.62, 0x583021, 0.11, 0.17)
            stroke(1.22, front ? 0xd28b52 : 0xb57450, 0, 0)
            stroke(0.81, front ? 0xffe4ac : 0xf3c988, -0.13, -0.06)
            stroke(0.44, 0xfffdee, -0.27, -0.09, twisted: !wrap)
        }

        for index in anchors.indices.reversed() {
            let sign: CGFloat = index == 0 ? -1 : 1
            let end = CGPoint(x: (anchors[index].x - 0.5) * bounds.width,
                              y: Self.drop + anchors[index].y * bounds.width)
            let strand = CGMutablePath()
            strand.move(to: CGPoint(x: sign * 0.46, y: 0.6))
            strand.addCurve(to: end,
                            control1: CGPoint(x: sign * 1.05, y: end.y * 0.29),
                            control2: CGPoint(x: end.x * 0.88 + sign * 0.48, y: end.y * 0.68))
            cord(strand, front: index == 0)
        }
        for offset: CGFloat in [-0.7, 0.7] {
            let turn = CGMutablePath()
            turn.move(to: CGPoint(x: offset + 0.22, y: -1))
            turn.addQuadCurve(to: CGPoint(x: offset - 0.22, y: 1.22),
                              control: CGPoint(x: offset - 0.58, y: -0.1))
            cord(turn, front: true, wrap: true)
        }
    }
}

// The cable, light centres and suspension points use the same two parabolas.
struct AorusAIGarlandGeometry {
    let size: CGSize
    let insets: UIEdgeInsets

    var depth: CGFloat { min(16, size.height * 0.16) }
    private var safeWidth: CGFloat { max(0, size.width - insets.left - insets.right) }

    var side: CGFloat {
        // Top edge 6 pt, cord drop 6 pt, and 6 pt for swing and search clearance.
        max(0, min(64, floor(size.height - depth - 18), safeWidth / 6))
    }

    func point(_ fraction: CGFloat) -> CGPoint {
        let t = fraction < 0.5 ? fraction * 2 : (fraction - 0.5) * 2
        return CGPoint(x: size.width * fraction, y: 6 + 4 * t * (1 - t) * depth)
    }

    func pivot(index: Int, count: Int) -> CGPoint {
        guard count > 0, size.width > 0 else { return .zero }
        let x = insets.left + (CGFloat(index) + 0.5) * safeWidth / CGFloat(count)
        return point(x / size.width)
    }

    var bulbRadius: CGFloat { min(4, max(3, size.height / 23)) }

    // Space the lights between knots, including when a single gift hangs at the peak.
    func lights(ornamentCount: Int) -> [CGPoint] {
        guard size.width > 0 else { return [] }
        let spacing = bulbRadius * 8
        var result: [CGPoint] = []
        var start: CGFloat = 0
        for index in 0...ornamentCount {
            let end = index == ornamentCount ? size.width : pivot(index: index, count: ornamentCount).x
            let span = end - start
            let count = Int((span / spacing).rounded())
            if count > 0 {
                for slot in 0..<count {
                    let x = start + span * (CGFloat(slot) + 0.5) / CGFloat(count)
                    result.append(point(x / size.width))
                }
            }
            start = end
        }
        return result
    }
}

final class AorusAIGarland: UIControl {
    var ornamentInsets: UIEdgeInsets = .zero {
        didSet {
            if oldValue != ornamentInsets {
                setNeedsLayout()
                setNeedsDisplay()
            }
        }
    }
    private var pendants: [AorusAIPendant] = []
    private var ids: [String] = []
    private var moving = false
    override var isHidden: Bool {
        didSet {
            if oldValue != isHidden { updateMotion(moving) }
        }
    }
    private var cableColor: UIColor {
        dark ? UIColor(red: 1, green: 0.84, blue: 0.48, alpha: 1) : UIColor(red: 0.72, green: 0.44, blue: 0.18, alpha: 1)
    }
    var dark = false {
        didSet {
            if oldValue != dark {
                setNeedsDisplay()
            }
        }
    }

    override init(frame: CGRect) {
        super.init(frame: frame)
        isOpaque = false
        contentMode = .redraw
        isAccessibilityElement = true
        accessibilityTraits = .button
        accessibilityLabel = aorusAILocalized("Подарки на гирлянде", "Garland gifts")
    }

    required init?(coder: NSCoder) { fatalError() }

    func show(_ items: [AorusAIOrnament], context: AccountContext) {
        let newIds = items.map { $0.id }
        guard newIds != ids else { return }
        if newIds.count != ids.count { setNeedsDisplay() }
        ids = newIds
        accessibilityValue = items.map { $0.title }.joined(separator: ", ")
        pendants.forEach { $0.removeFromSuperview() }
        pendants = items.map { item in
            let holder = AorusAIPendant(artwork: ornamentView(item, context: context))
            addSubview(holder)
            return holder
        }
        updateMotion(moving)
        setNeedsLayout()
    }

    func updateMotion(_ enabled: Bool) {
        moving = enabled
        for (i, holder) in pendants.enumerated() {
            let key = "winter.sway"
            if !enabled || isHidden { holder.layer.removeAnimation(forKey: key); continue }
            guard holder.layer.animation(forKey: key) == nil else { continue }
            let sway = CABasicAnimation(keyPath: "transform.rotation.z")
            sway.fromValue = -0.115
            sway.toValue = 0.115
            sway.autoreverses = true
            sway.repeatCount = .infinity
            sway.duration = 1.45 + Double(i % 3) * 0.22
            sway.timeOffset = Double(i) * 0.82
            sway.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            holder.layer.add(sway, forKey: key)
        }
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        let geometry = AorusAIGarlandGeometry(size: bounds.size, insets: ornamentInsets)
        for (i, holder) in pendants.enumerated() {
            holder.place(at: geometry.pivot(index: i, count: pendants.count), side: geometry.side)
        }
    }

    override func draw(_ rect: CGRect) {
        guard let ctx = UIGraphicsGetCurrentContext() else { return }
        let geometry = AorusAIGarlandGeometry(size: bounds.size, insets: ornamentInsets)
        let cable = UIBezierPath()
        cable.move(to: geometry.point(0))
        for i in 0..<2 {
            let t = CGFloat(i) * 0.5
            cable.addQuadCurve(to: geometry.point(t + 0.5), controlPoint: CGPoint(x: (t + 0.25) * bounds.width, y: 6 + geometry.depth * 2))
        }
        cable.lineWidth = 1.65
        cableColor.setStroke()
        cable.stroke()
        let bulbs: [UIColor] = [.systemPink, .systemOrange, .systemMint, .systemTeal, .systemPurple]
        let radius = geometry.bulbRadius
        for (i, p) in geometry.lights(ornamentCount: pendants.count).enumerated() {
            let color = bulbs[i % bulbs.count]
            ctx.saveGState()
            ctx.setShadow(offset: .zero, blur: 5, color: color.cgColor)
            ctx.setFillColor(color.cgColor)
            ctx.fillEllipse(in: CGRect(x: p.x - radius, y: p.y - radius, width: radius * 2, height: radius * 2))
            ctx.restoreGState()
            ctx.setFillColor(UIColor.white.withAlphaComponent(0.82).cgColor)
            ctx.fillEllipse(in: CGRect(x: p.x - 1.8, y: p.y - 2, width: 2.4, height: 2.4))
        }
    }
}

private final class AorusAIToyCell: UICollectionViewCell {
    private var art: UIView?

    override init(frame: CGRect) {
        super.init(frame: frame)
        isAccessibilityElement = true
        contentView.backgroundColor = UIColor(white: 0.075, alpha: 1)
        contentView.layer.cornerRadius = 15
        contentView.layer.cornerCurve = .continuous
        contentView.layer.borderColor = UIColor.white.cgColor
    }

    required init?(coder: NSCoder) { fatalError() }

    func show(_ item: AorusAIOrnament, selected: Bool, context: AccountContext) {
        art?.removeFromSuperview()
        let view = ornamentView(item, context: context)
        art = view
        contentView.addSubview(view)
        accessibilityLabel = item.title
        mark(selected)
        setNeedsLayout()
    }

    func mark(_ selected: Bool) {
        contentView.layer.borderWidth = selected ? 2 : 0
        accessibilityTraits = selected ? [.button, .selected] : .button
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        let size = min(72, contentView.bounds.width * 0.58)
        art?.frame = CGRect(x: (bounds.width - size) / 2, y: (bounds.height - size) / 2, width: size, height: size)
    }

    override func prepareForReuse() {
        super.prepareForReuse()
        art?.removeFromSuperview()
        art = nil
    }
}

private final class AorusAIToyHeader: UICollectionReusableView {
    let title = UILabel()
    let detail = UILabel()

    override init(frame: CGRect) {
        super.init(frame: frame)
        for label in [title, detail] {
            label.textAlignment = .center
            label.adjustsFontSizeToFitWidth = true
            label.minimumScaleFactor = 0.72
            addSubview(label)
        }
        title.accessibilityTraits = .header
        title.font = aorusUIFont(22, .bold)
        title.textColor = .white
        detail.font = aorusUIFont(14, .regular)
        detail.textColor = .secondaryLabel
    }

    required init?(coder: NSCoder) { fatalError() }

    override func layoutSubviews() {
        super.layoutSubviews()
        let compact = bounds.height <= 62
        let width = max(0, bounds.width - 16)
        title.frame = CGRect(x: 8, y: compact ? 12 : 16, width: width, height: compact ? 25 : 30)
        detail.frame = CGRect(x: 8, y: compact ? 37 : 48, width: width, height: 20)
    }
}

enum AorusAIToyLayout {
    static func sheet(in bounds: CGRect, topInset: CGFloat, expanded: Bool, lift: CGFloat = 0) -> CGRect {
        let half = floor(bounds.height * 0.5)
        let maximum = max(half, bounds.height - topInset - 8)
        let height = bounds.width > bounds.height ? half : (expanded ? maximum : min(maximum, half + max(0, lift)))
        return CGRect(x: bounds.minX, y: bounds.maxY - height, width: bounds.width, height: height)
    }

    static func side(width: CGFloat, height: CGFloat, landscape: Bool) -> CGFloat {
        let target = landscape ? min(110, max(68, height - 8)) : 146
        let columns = max(3, Int(ceil((width + 5) / (target + 5))))
        return max(1, floor((width + 5) / CGFloat(columns)) - 5)
    }
}

final class AorusAIGarlandSheet: UIViewController, UICollectionViewDataSource, UICollectionViewDelegateFlowLayout {
    private let context: AccountContext
    private let originals = AorusAIOrnament.originals
    private let closeButton = UIButton(type: .close)
    private let heading = AorusAIToyHeader(frame: .zero)
    private var received: [AorusAIOrnament] = []
    private var local: [AorusAIOrnament] = []
    private var selection: AorusAIWinterSelection
    private let changed: (AorusAIWinterSelection) -> Void
    private let flow = UICollectionViewFlowLayout()
    private lazy var grid = UICollectionView(frame: .zero, collectionViewLayout: flow)
    private let disposable = MetaDisposable()
    private var gifts: ProfileGiftsContext?
    private var more = false
    private var loading = true
    private var localReady = false
    private var giftCount: Int { received.count + local.count }

    init(context: AccountContext, selection: AorusAIWinterSelection, changed: @escaping (AorusAIWinterSelection) -> Void) {
        self.context = context
        self.selection = selection
        self.changed = changed
        super.init(nibName: nil, bundle: nil)
        overrideUserInterfaceStyle = .dark
    }

    required init?(coder: NSCoder) { fatalError() }
    deinit { disposable.dispose() }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .black
        grid.backgroundColor = .black
        grid.alwaysBounceVertical = true
        grid.contentInsetAdjustmentBehavior = .never
        flow.minimumInteritemSpacing = 5
        flow.minimumLineSpacing = 5
        grid.dataSource = self
        grid.delegate = self
        grid.register(AorusAIToyCell.self, forCellWithReuseIdentifier: "toy")
        grid.register(AorusAIToyHeader.self, forSupplementaryViewOfKind: UICollectionView.elementKindSectionHeader, withReuseIdentifier: "header")
        view.addSubview(grid)
        heading.title.text = aorusAILocalized("На гирлянде", "On the garland")
        heading.detail.text = aorusAILocalized("Можно повесить до 4 украшений", "Choose up to 4 decorations")
        view.addSubview(heading)
        closeButton.accessibilityLabel = aorusAILocalized("Закрыть", "Close")
        closeButton.addTarget(self, action: #selector(closeSheet), for: .touchUpInside)
        view.addSubview(closeButton)

        let gifts = ProfileGiftsContext(account: context.account, peerId: context.account.peerId)
        self.gifts = gifts
        disposable.set((gifts.state |> deliverOnMainQueue).start(next: { [weak self] state in
            guard let self else { return }
            switch state.dataState {
            case .loading:
                self.loading = true
                self.more = false
                return
            case let .ready(canLoadMore, _):
                self.loading = false
                self.more = canLoadMore
            }
            self.received = state.gifts.compactMap(AorusAIOrnament.received)
            self.refreshGifts()
        }))
        let includesLocal = AorusFakeGiftsStore.isEnabled
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let local: [AorusAIOrnament] = includesLocal ? AorusFakeGiftsStore.ownProfileGifts().compactMap { stored in
                guard let gift = stored.gift else { return nil }
                return AorusAIOrnament.gift(gift, id: "local:\(stored.instanceId)")
            } : []
            DispatchQueue.main.async { [weak self] in
                self?.local = local
                self?.localReady = true
                self?.refreshGifts()
            }
        }
    }

    @objc private func closeSheet() {
        dismiss(animated: true)
    }

    override func accessibilityPerformEscape() -> Bool {
        closeSheet()
        return true
    }

    private func refreshGifts() {
        // Cached data can arrive before the first collection layout. Avoid a
        // section batch update with counts that UIKit has not yet recorded.
        grid.reloadData()
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        let available = view.bounds.inset(by: view.safeAreaInsets)
        let container = presentationController?.containerView?.bounds ?? view.window?.bounds ?? view.bounds
        let landscape = container.width > container.height
        let headerHeight: CGFloat = landscape ? 62 : 82
        let width = max(0, available.width - 30)
        let height = max(0, available.height - headerHeight)
        closeButton.frame = CGRect(x: available.maxX - 52, y: available.minY + 10, width: 44, height: 44)
        heading.frame = CGRect(x: available.minX + 52, y: available.minY, width: max(0, available.width - 104), height: headerHeight)
        grid.frame = CGRect(x: available.minX + 15, y: available.minY + headerHeight, width: width, height: height)
        let side = AorusAIToyLayout.side(width: width, height: height, landscape: landscape)
        if flow.itemSize.width != side {
            flow.itemSize = CGSize(width: side, height: side)
        }
    }

    func numberOfSections(in collectionView: UICollectionView) -> Int { 2 }

    func collectionView(_ collectionView: UICollectionView, numberOfItemsInSection section: Int) -> Int {
        section == 0 ? originals.count : giftCount
    }

    private func item(_ path: IndexPath) -> AorusAIOrnament {
        if path.section == 0 { return originals[path.item] }
        if path.item < local.count { return local[path.item] }
        return received[path.item - local.count]
    }

    func collectionView(_ collectionView: UICollectionView, cellForItemAt indexPath: IndexPath) -> UICollectionViewCell {
        let cell = collectionView.dequeueReusableCell(withReuseIdentifier: "toy", for: indexPath) as! AorusAIToyCell
        let toy = item(indexPath)
        cell.show(toy, selected: selection.contains(toy), context: context)
        return cell
    }

    func collectionView(_ collectionView: UICollectionView, willDisplay cell: UICollectionViewCell, forItemAt indexPath: IndexPath) {
        if indexPath.section == 1, indexPath.item >= giftCount - 6, more {
            more = false
            DispatchQueue.main.async { [weak self] in
                self?.gifts?.loadMore()
            }
        }
    }

    func collectionView(_ collectionView: UICollectionView, didSelectItemAt indexPath: IndexPath) {
        collectionView.deselectItem(at: indexPath, animated: false)
        selection.toggle(item(indexPath))
        for path in collectionView.indexPathsForVisibleItems {
            (collectionView.cellForItem(at: path) as? AorusAIToyCell)?.mark(selection.contains(item(path)))
        }
        changed(selection)
        UISelectionFeedbackGenerator().selectionChanged()
    }

    func collectionView(_ collectionView: UICollectionView, layout collectionViewLayout: UICollectionViewLayout, referenceSizeForHeaderInSection section: Int) -> CGSize {
        section == 0 ? .zero : CGSize(width: collectionView.bounds.width, height: giftCount == 0 ? 84 : 58)
    }

    func collectionView(_ collectionView: UICollectionView, viewForSupplementaryElementOfKind kind: String, at indexPath: IndexPath) -> UICollectionReusableView {
        let header = collectionView.dequeueReusableSupplementaryView(ofKind: kind, withReuseIdentifier: "header", for: indexPath) as! AorusAIToyHeader
        header.title.text = aorusAILocalized("Мои подарки", "My gifts")
        header.detail.text = giftCount > 0 ? nil : (loading || !localReady ? aorusAILocalized("Загрузка…", "Loading…") : aorusAILocalized("Пока нет подарков", "No gifts yet"))
        return header
    }
}
