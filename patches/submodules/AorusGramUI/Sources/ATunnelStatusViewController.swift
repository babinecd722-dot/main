import AorusFeatureAccess
import AorusGram
import Foundation
import UIKit
import TelegramPresentationData
import AsyncDisplayKit
import SwiftSignalKit
import AnimatedStickerNode
import MediaResources
import Display

// MARK: - Data Model

/// Kept in step with AorusProxyManager.latencyTTL, which stamps the readings.
private let aorusLatencyTTL: TimeInterval = 90

private struct ATunnelServerEntry: Codable, Equatable {
    let region: String
    let available: Bool
    let active: Bool
    let latencyMs: Double?
    let jitterMs: Double?
    let lossCount: Int?
    // Control-plane identity. All optional so a blob written by an older build still
    // decodes and the card falls back to `region`, which is what it used before.
    let id: String?
    let country: String?
    let routeType: String?
    let via: String?
    let measuredAt: Double?
}

private struct ATunnelDiag: Codable, Equatable {
    let servers: [ATunnelServerEntry]
    let callTunnel: Bool
    let updatedAt: Double
    let probing: Bool?
    let routeMode: String?
    let lastError: String?
}

private struct ATunnelProcessBoundState {
    let required: Bool
    let ready: Bool
}

// Cards and diagnostic results must resolve the same destination. Country metadata
// wins over a route identifier, and a transit city is never the destination.
private struct ATunnelDestination {
    let name: String
    let code: String?

    private static let excludedRegions: Set<String> = [
        "XA", "XB", "ZZ", "QO", "EZ", "UN", "AC", "CP", "DG", "EA", "IC", "TA", "SU"
    ]

    static let regions: Set<String> = {
        let codes: [String]
        if #available(iOS 16.0, macOS 13.0, *) {
            codes = Locale.Region.isoRegions.map { $0.identifier }
        } else {
            codes = Locale.isoRegionCodes
        }
        return Set(codes.filter {
            $0.utf8.count == 2
                && $0.utf8.allSatisfy { (65...90).contains($0) }
                && !excludedRegions.contains($0)
        })
    }()

    // Older snapshots used city labels or country names in place of ISO codes.
    private static let legacyLabels: [String: String] = {
        var result = ["FRANKFURT": "DE", "ФРАНКФУРТ": "DE", "HELSINKI": "FI", "ХЕЛЬСИНКИ": "FI",
                      "AMSTERDAM": "NL", "АМСТЕРДАМ": "NL", "MOSCOW": "RU", "МОСКВА": "RU", "США": "US"]
        let sortedRegions = regions.sorted()
        for language in ["en", "ru"] {
            let locale = Locale(identifier: language)
            for code in sortedRegions {
                if let name = locale.localizedString(forRegionCode: code) {
                    let key = name.uppercased()
                    if result[key] == nil {
                        result[key] = code
                    }
                }
            }
        }
        return result
    }()

    private static func resolveCode(_ value: String?) -> String? {
        guard let value, !value.isEmpty, value.utf8.count <= 128 else { return nil }
        let label = value.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        let prefix = String(label.prefix { $0 != "_" && $0 != "-" })
        if prefix == "UK" { return "GB" }
        if regions.contains(prefix) { return prefix }
        if prefix.utf8.count == 3 && prefix.utf8.allSatisfy({ (65...90).contains($0) }) {
            let canonical = Locale(identifier: "en_" + prefix)
            let iso: String?
            if #available(iOS 16.0, macOS 13.0, *) {
                iso = canonical.region?.identifier
            } else {
                iso = canonical.regionCode
            }
            if let iso, regions.contains(iso) { return iso }
        }
        return legacyLabels[label] ?? legacyLabels[prefix]
    }

    init(_ server: ATunnelServerEntry, locale: Locale = Locale(identifier: AorusLang.current.localeIdentifier)) {
        let resolved = Self.resolveCode(server.country) ?? Self.resolveCode(server.id) ?? Self.resolveCode(server.region)
        let base: String
        if let resolved {
            base = locale.localizedString(forRegionCode: resolved)
                ?? Locale(identifier: "en").localizedString(forRegionCode: resolved) ?? resolved
            code = resolved
        } else {
            let label = server.region.trimmingCharacters(in: .whitespacesAndNewlines)
            base = label.isEmpty ? "ATunnel" : label
            code = nil
        }
        let route = server.routeType?.lowercased()
        if (route == "bridge" || route == "relay") && server.via?.lowercased() == "moscow" {
            name = String(format: aorusL("%@ через Москву", "%@ via Moscow"), base)
        } else {
            name = base
        }
    }
}

// MARK: - Duck animation (TGS)
// Same pattern as SubscriptionDuckView — materialize base64 to tmp, feed LocalTgsSource.

private final class ATunnelLocalTgsSource: AnimatedStickerNodeSource {
    let fitzModifier: EmojiFitzModifier? = nil
    let isVideo: Bool = false
    private let path: String
    init(path: String) { self.path = path }
    func cachedDataPath(width: Int, height: Int) -> Signal<(String, Bool), NoError> { .never() }
    func directDataPath(attemptSynchronously: Bool) -> Signal<String?, NoError> { .single(path) }
}

private final class ATunnelDuckView: UIView {
    private let node = DefaultAnimatedStickerNodeImpl()

    init(renderSizePx: Int = 280) {
        super.init(frame: .zero)
        addSubview(node.view)
        if let path = ATunnelDuckView.materialize() {
            node.setup(
                source: ATunnelLocalTgsSource(path: path),
                width: renderSizePx, height: renderSizePx,
                playbackMode: .loop,
                mode: .direct(cachePathPrefix: nil)
            )
            node.visibility = true
        }
    }
    required init?(coder: NSCoder) { fatalError() }

    override func layoutSubviews() {
        super.layoutSubviews()
        node.frame = bounds
        node.updateLayout(size: bounds.size)
    }

    private static func materialize() -> String? {
        let dir = NSTemporaryDirectory() + "aorus_atunnel_anim"
        try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        let path = dir + "/duck.tgs"
        if FileManager.default.fileExists(atPath: path) { return path }
        guard let data = Data(base64Encoded: ATunnelDuckAsset.b64), !data.isEmpty else { return nil }
        try? data.write(to: URL(fileURLWithPath: path))
        return path
    }
}

// MARK: - Embedded duck asset
private enum ATunnelDuckAsset {
    static let b64 = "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"
}

// MARK: - Palette

/// The page's colours. Dark is the page as it was designed, over black; light takes the same
/// roles from the light theme's grouped lists, so in a light app the page is a light page.
private struct ATunnelPalette {
    let isDark: Bool
    let background: UIColor
    let card: UIColor
    let primaryText: UIColor
    let subtitleText: UIColor
    let detailText: UIColor
    let sectionText: UIColor
    let footerText: UIColor
    let inactive: UIColor
    let separator: UIColor
    let grid: UIColor

    init(theme: PresentationTheme) {
        let list = theme.list
        self.isDark = theme.overallDarkAppearance
        if self.isDark {
            self.background = .black
            self.card = UIColor(white: 0.10, alpha: 1.0)
            self.primaryText = .white
            self.subtitleText = UIColor(white: 0.6, alpha: 1)
            self.detailText = UIColor(white: 0.55, alpha: 1)
            self.sectionText = UIColor(white: 0.45, alpha: 1)
            self.footerText = UIColor(white: 0.4, alpha: 1)
            self.inactive = UIColor(white: 0.35, alpha: 1)
            self.separator = UIColor(white: 0.18, alpha: 1)
            self.grid = UIColor.white.withAlphaComponent(0.045)
        } else {
            self.background = list.blocksBackgroundColor
            self.card = list.itemBlocksBackgroundColor
            self.primaryText = list.itemPrimaryTextColor
            self.subtitleText = list.itemSecondaryTextColor
            self.detailText = list.itemSecondaryTextColor
            self.sectionText = list.sectionHeaderTextColor
            self.footerText = list.freeTextColor
            self.inactive = list.disclosureArrowColor
            self.separator = list.itemBlocksSeparatorColor
            self.grid = UIColor.black.withAlphaComponent(0.05)
        }
    }

    var interfaceStyle: UIUserInterfaceStyle {
        return self.isDark ? .dark : .light
    }
}

// MARK: - Flag view (drawn vector flags, no emoji)

private final class FlagView: UIView {
    private enum Recipe {
        case hStripes([UInt32], [CGFloat]? = nil)
        case vStripes([UInt32], [CGFloat]? = nil)
        case nordic(bg: UInt32, cross: UInt32, border: UInt32? = nil)
        case centeredCross(bg: UInt32, cross: UInt32, swiss: Bool = false)
        case jamaica
        case caribbean(stripe: UInt32, triangle: UInt32)
        case syria
        case unionJack
        case usa
        case disc(bg: UInt32, circle: UInt32, offsetX: CGFloat = 0.5)
        case triangleHoist(triangle: UInt32, top: UInt32, bottom: UInt32, mid: UInt32? = nil)
        case crescentStar(bg: UInt32, fg: UInt32, hoistBar: UInt32? = nil)
        case canada
        case brazil
        case eu
        case israel
        case greece
        case chile
        case singapore
        case china
        case vietnam
        case taiwan
        case korea
        case kazakhstan
        case southAfrica
        case portugal
        case panStripe(hoist: UInt32, top: UInt32, mid: UInt32, bottom: UInt32)
        case australia(stars: UInt32)
        case serrated(bg: UInt32, teeth: Int)
    }

    private let recipe: Recipe?

    private static func color(_ rgb: UInt32) -> UIColor {
        UIColor(
            red: CGFloat((rgb >> 16) & 0xff) / 255.0,
            green: CGFloat((rgb >> 8) & 0xff) / 255.0,
            blue: CGFloat(rgb & 0xff) / 255.0,
            alpha: 1.0
        )
    }

    private static func recipe(for code: String) -> Recipe? {
        switch code {
        // Original 9 ATunnel countries (exact crisp colors & proportions)
        case "DE": return .hStripes([0x121212, 0xD6001F, 0xFFCC00])
        case "FI": return .nordic(bg: 0xFFFFFF, cross: 0x003399)
        case "SE": return .nordic(bg: 0x006BA6, cross: 0xFCCC00)
        case "NL": return .hStripes([0xAD1C29, 0xFFFFFF, 0x21458C])
        case "FR": return .vStripes([0x002494, 0xFFFFFF, 0xED2938])
        case "RU": return .hStripes([0xFFFFFF, 0x0038A6, 0xD62B1F])
        case "AT": return .hStripes([0xED2938, 0xFFFFFF, 0xED2938])
        case "PL": return .hStripes([0xFFFFFF, 0xDC143C])
        case "UA": return .hStripes([0x0057B8, 0xFFD700])
        // Europe
        case "GB": return .unionJack
        case "EU": return .eu
        case "CH": return .centeredCross(bg: 0xD52B1E, cross: 0xFFFFFF, swiss: true)
        case "NO": return .nordic(bg: 0xBA0C2F, cross: 0x00205B, border: 0xFFFFFF)
        case "DK": return .nordic(bg: 0xC8102E, cross: 0xFFFFFF)
        case "IS": return .nordic(bg: 0x02529C, cross: 0xDC1E35, border: 0xFFFFFF)
        case "FO": return .nordic(bg: 0xFFFFFF, cross: 0xED2939, border: 0x0065BD)
        case "AX": return .nordic(bg: 0x0053A5, cross: 0xD21034, border: 0xFFCE00)
        case "IT": return .vStripes([0x009246, 0xFFFFFF, 0xCE2B37])
        case "ES": return .hStripes([0xAA151B, 0xF1BF00, 0xAA151B], [0.25, 0.50, 0.25])
        case "BE": return .vStripes([0x121212, 0xFDDA24, 0xEF3340])
        case "IE": return .vStripes([0x169B62, 0xFFFFFF, 0xFF883E])
        case "RO", "TD": return .vStripes([0x002B7F, 0xFCD116, 0xCE1126])
        case "HU": return .hStripes([0xCD2A3E, 0xFFFFFF, 0x436F4D])
        case "BG": return .hStripes([0xFFFFFF, 0x00966E, 0xD62612])
        case "EE": return .hStripes([0x0072CE, 0x121212, 0xFFFFFF])
        case "LV": return .hStripes([0x9E3039, 0xFFFFFF, 0x9E3039], [0.40, 0.20, 0.40])
        case "LT": return .hStripes([0xFDB913, 0x006A44, 0xC1272D])
        case "LU": return .hStripes([0xEF3340, 0xFFFFFF, 0x00A3E0])
        case "CZ": return .triangleHoist(triangle: 0x11457E, top: 0xFFFFFF, bottom: 0xD7141A)
        case "SK": return .hStripes([0xFFFFFF, 0x0B4EA2, 0xEE1C25])
        case "SI": return .hStripes([0xFFFFFF, 0x005CE6, 0xED1C24])
        case "HR": return .hStripes([0xFF0000, 0xFFFFFF, 0x171796])
        case "RS": return .hStripes([0xC6363C, 0x0C4076, 0xFFFFFF])
        case "GR": return .greece
        case "PT": return .portugal
        case "MD": return .vStripes([0x0046AE, 0xFFD200, 0xCC092F])
        case "BY": return .hStripes([0xD22730, 0x007A3D], [0.67, 0.33])
        case "GE": return .centeredCross(bg: 0xFFFFFF, cross: 0xFF0000)
        case "AM": return .hStripes([0xD90012, 0x0033A0, 0xF2A800])
        case "AZ": return .hStripes([0x00B5E2, 0xEF3340, 0x509E2F])
        case "MC", "ID": return .hStripes([0xCE1126, 0xFFFFFF])
        case "MT": return .vStripes([0xFFFFFF, 0xCF142B])
        case "TR": return .crescentStar(bg: 0xE30A17, fg: 0xFFFFFF)
        case "AL": return .disc(bg: 0xE41E20, circle: 0x121212)
        case "CY": return .disc(bg: 0xFFFFFF, circle: 0xD57800)
        // Americas
        case "US": return .usa
        case "CA": return .canada
        case "BR": return .brazil
        case "AR": return .hStripes([0x74ACDF, 0xFFFFFF, 0x74ACDF])
        case "CO": return .hStripes([0xFCD116, 0x003893, 0xCE1126], [0.50, 0.25, 0.25])
        case "VE": return .hStripes([0xFFCC00, 0x00247D, 0xCF142B])
        case "MX": return .vStripes([0x006847, 0xFFFFFF, 0xCE1126])
        case "PE": return .vStripes([0xD91023, 0xFFFFFF, 0xD91023])
        case "CL": return .chile
        case "CR": return .hStripes([0x002B7F, 0xFFFFFF, 0xCE1126, 0xFFFFFF, 0x002B7F], [0.16, 0.16, 0.36, 0.16, 0.16])
        case "BO": return .hStripes([0xD52B1E, 0xF9E300, 0x007934])
        case "CU": return .caribbean(stripe: 0x002A8F, triangle: 0xCF142B)
        case "PR": return .caribbean(stripe: 0xED0000, triangle: 0x0050F0)
        case "JM": return .jamaica
        // Asia-Pacific & MENA
        case "JP": return .disc(bg: 0xFFFFFF, circle: 0xBC002D)
        case "BD": return .disc(bg: 0x006A4E, circle: 0xF42A41, offsetX: 0.45)
        case "PW": return .disc(bg: 0x4AADD6, circle: 0xFFDE00, offsetX: 0.44)
        case "KR": return .korea
        case "SG": return .singapore
        case "HK": return .disc(bg: 0xDE2910, circle: 0xFFFFFF)
        case "TW": return .taiwan
        case "CN": return .china
        case "VN": return .vietnam
        case "TH": return .hStripes([0xA51931, 0xF4F5F8, 0x2D2A4A, 0xF4F5F8, 0xA51931], [0.17, 0.17, 0.32, 0.17, 0.17])
        case "IN": return .hStripes([0xFF9933, 0xFFFFFF, 0x138808])
        case "PK": return .crescentStar(bg: 0x01411C, fg: 0xFFFFFF, hoistBar: 0xFFFFFF)
        case "KZ": return .kazakhstan
        case "UZ": return .hStripes([0x0099B5, 0xFFFFFF, 0x1EB53A])
        case "AE": return .panStripe(hoist: 0xFF0000, top: 0x00732F, mid: 0xFFFFFF, bottom: 0x121212)
        case "KW": return .panStripe(hoist: 0x121212, top: 0x007A3D, mid: 0xFFFFFF, bottom: 0xCE1126)
        case "JO", "PS": return .triangleHoist(triangle: 0xCE1126, top: 0x121212, bottom: 0x007A3D, mid: 0xFFFFFF)
        case "SD": return .triangleHoist(triangle: 0x007229, top: 0xD21034, bottom: 0x121212, mid: 0xFFFFFF)
        case "IL": return .israel
        case "QA": return .serrated(bg: 0x8D1B3D, teeth: 9)
        case "BH": return .serrated(bg: 0xCE1126, teeth: 5)
        case "SY": return .syria
        case "EG", "YE", "IQ": return .hStripes([0xCE1126, 0xFFFFFF, 0x121212])
        case "TN": return .crescentStar(bg: 0xE70013, fg: 0xFFFFFF)
        case "AU": return .australia(stars: 0xFFFFFF)
        case "NZ": return .australia(stars: 0xCC142B)
        case "PH": return .triangleHoist(triangle: 0xFFFFFF, top: 0x0038A8, bottom: 0xCE1126)
        case "SA": return .disc(bg: 0x006C35, circle: 0xFFFFFF)
        // Africa
        case "ZA": return .southAfrica
        case "NG": return .vStripes([0x008751, 0xFFFFFF, 0x008751])
        case "CI": return .vStripes([0xF77F00, 0xFFFFFF, 0x009E60])
        case "GN": return .vStripes([0xCE1126, 0xFCD116, 0x009460])
        case "ML": return .vStripes([0x14B53A, 0xFCD116, 0xCE1126])
        case "SN": return .vStripes([0x00853F, 0xFDEF42, 0xE31B23])
        case "GA": return .hStripes([0x009E60, 0xFCD116, 0x3A75C4])
        case "SL": return .hStripes([0x1EB53A, 0xFFFFFF, 0x0072C6])
        case "GH": return .hStripes([0xCE1126, 0xFCD116, 0x006B3F])
        case "CM": return .vStripes([0x007A5E, 0xCE1126, 0xFCD116])
        case "DZ": return .crescentStar(bg: 0xFFFFFF, fg: 0xD21034, hoistBar: 0x006233)
        default: return nil
        }
    }

    init(regionCode: String?, palette: ATunnelPalette) {
        self.recipe = regionCode.flatMap(Self.recipe(for:))
        super.init(frame: .zero)
        isOpaque = false
        contentMode = .redraw
        layer.cornerRadius = 3
        layer.masksToBounds = true
        if !palette.isDark {
            // A white flag on a white card needs its edge drawn.
            layer.borderWidth = 1.0 / UIScreen.main.scale
            layer.borderColor = palette.separator.cgColor
        } else if recipe == nil {
            layer.borderWidth = 1.0 / UIScreen.main.scale
            layer.borderColor = UIColor.white.withAlphaComponent(0.14).cgColor
        }
        if recipe == nil {
            backgroundColor = palette.isDark ? UIColor(white: 0.20, alpha: 1.0) : UIColor(white: 0.91, alpha: 1.0)
            if let code = regionCode, code.utf8.count == 2 {
                // Any newly added server ISO country not in the vector table renders a crisp
                // 2-letter ISO badge matching the exact 28x20 flag card geometry (never emoji).
                let label = UILabel()
                label.text = code
                let baseFont = Font.semibold(10.5)
                if let rounded = baseFont.fontDescriptor.withDesign(.rounded) {
                    label.font = UIFont(descriptor: rounded, size: 10.5)
                } else {
                    label.font = baseFont
                }
                label.textColor = palette.primaryText
                label.textAlignment = .center
                label.translatesAutoresizingMaskIntoConstraints = false
                addSubview(label)
                NSLayoutConstraint.activate([
                    label.centerXAnchor.constraint(equalTo: centerXAnchor),
                    label.centerYAnchor.constraint(equalTo: centerYAnchor),
                ])
            } else {
                let globe = UIImageView(image: UIImage(
                    systemName: "globe.europe.africa.fill",
                    withConfiguration: UIImage.SymbolConfiguration(pointSize: 13, weight: .medium)
                ))
                globe.tintColor = palette.isDark ? UIColor(white: 0.85, alpha: 1.0) : palette.detailText
                globe.contentMode = .scaleAspectFit
                globe.translatesAutoresizingMaskIntoConstraints = false
                addSubview(globe)
                NSLayoutConstraint.activate([
                    globe.centerXAnchor.constraint(equalTo: centerXAnchor),
                    globe.centerYAnchor.constraint(equalTo: centerYAnchor),
                    globe.widthAnchor.constraint(equalToConstant: 16),
                    globe.heightAnchor.constraint(equalToConstant: 16),
                ])
            }
        }
    }

    required init?(coder: NSCoder) { fatalError() }

    override func draw(_ rect: CGRect) {
        guard let recipe, let ctx = UIGraphicsGetCurrentContext() else { return }
        let drawRect = bounds
        let w = drawRect.width
        let h = drawRect.height

        func fill(_ rgb: UInt32, _ r: CGRect) {
            ctx.setFillColor(Self.color(rgb).cgColor)
            ctx.fill(r)
        }

        func fillStar(cx: CGFloat, cy: CGFloat, radius: CGFloat, rgb: UInt32) {
            let path = CGMutablePath()
            let inner = radius * 0.42
            for i in 0..<10 {
                let angle = -CGFloat.pi / 2.0 + CGFloat(i) * CGFloat.pi / 5.0
                let r = i % 2 == 0 ? radius : inner
                let pt = CGPoint(x: cx + cos(angle) * r, y: cy + sin(angle) * r)
                if i == 0 { path.move(to: pt) } else { path.addLine(to: pt) }
            }
            path.closeSubpath()
            ctx.setFillColor(Self.color(rgb).cgColor)
            ctx.addPath(path)
            ctx.fillPath()
        }

        func fillCrescent(cx: CGFloat, cy: CGFloat, radius: CGFloat, rgb: UInt32) {
            let r2 = radius * 0.80
            let dx = radius * 0.30
            let alpha = acos(CGFloat(0.75))
            let beta = acos(CGFloat(0.5625))
            let path = UIBezierPath()
            path.addArc(withCenter: CGPoint(x: cx, y: cy), radius: radius, startAngle: alpha, endAngle: -alpha, clockwise: true)
            path.addArc(withCenter: CGPoint(x: cx + dx, y: cy), radius: r2, startAngle: -beta, endAngle: beta, clockwise: false)
            path.close()
            Self.color(rgb).setFill()
            path.fill()
        }

        switch recipe {
        case let .hStripes(colors, weights):
            let wts = weights ?? Array(repeating: 1.0 / CGFloat(colors.count), count: colors.count)
            var y: CGFloat = 0
            for (i, rgb) in colors.enumerated() {
                let sh = h * wts[i]
                fill(rgb, CGRect(x: 0, y: y, width: w, height: sh + 0.5))
                y += sh
            }
        case let .vStripes(colors, weights):
            let wts = weights ?? Array(repeating: 1.0 / CGFloat(colors.count), count: colors.count)
            var x: CGFloat = 0
            for (i, rgb) in colors.enumerated() {
                let sw = w * wts[i]
                fill(rgb, CGRect(x: x, y: 0, width: sw + 0.5, height: h))
                x += sw
            }
        case let .nordic(bg, cross, border):
            fill(bg, drawRect)
            let cx = w * 0.34
            let cy = h * 0.50
            if let border {
                let bw = h * 0.34
                fill(border, CGRect(x: 0, y: cy - bw * 0.5, width: w, height: bw))
                fill(border, CGRect(x: cx - bw * 0.5, y: 0, width: bw, height: h))
            }
            let cw = h * (border != nil ? 0.18 : 0.28)
            fill(cross, CGRect(x: 0, y: cy - cw * 0.5, width: w, height: cw))
            fill(cross, CGRect(x: cx - cw * 0.5, y: 0, width: cw, height: h))
        case let .centeredCross(bg, cross, swiss):
            fill(bg, drawRect)
            let thick = h * (swiss ? 0.20 : 0.22)
            if swiss {
                let arm = h * 0.62
                fill(cross, CGRect(x: (w - arm) * 0.5, y: (h - thick) * 0.5, width: arm, height: thick))
                fill(cross, CGRect(x: (w - thick) * 0.5, y: (h - arm) * 0.5, width: thick, height: arm))
            } else {
                fill(cross, CGRect(x: 0, y: (h - thick) * 0.5, width: w, height: thick))
                fill(cross, CGRect(x: (w - thick) * 0.5, y: 0, width: thick, height: h))
            }
        case .syria:
            fill(0x007A3D, drawRect)
            fill(0xFFFFFF, CGRect(x: 0, y: h / 3, width: w, height: h / 3 + 0.5))
            fill(0x121212, CGRect(x: 0, y: h * 2 / 3, width: w, height: h / 3))
            for index in 1...3 {
                fillStar(cx: w * CGFloat(index) / 4, cy: h * 0.5, radius: h * 0.13, rgb: 0xCE1126)
            }
        case let .caribbean(stripe, triangle):
            fill(stripe, drawRect)
            for index in [1, 3] {
                fill(0xFFFFFF, CGRect(x: 0, y: h * CGFloat(index) / 5, width: w, height: h / 5))
            }
            ctx.setFillColor(Self.color(triangle).cgColor)
            ctx.beginPath()
            ctx.move(to: .zero)
            ctx.addLine(to: CGPoint(x: w * 0.54, y: h * 0.5))
            ctx.addLine(to: CGPoint(x: 0, y: h))
            ctx.fillPath()
            fillStar(cx: w * 0.18, cy: h * 0.5, radius: h * 0.16, rgb: 0xFFFFFF)
        case .jamaica:
            fill(0x009B3A, drawRect)
            ctx.setFillColor(Self.color(0x121212).cgColor)
            for side in [CGFloat.zero, w] {
                ctx.beginPath()
                ctx.move(to: CGPoint(x: side, y: 0))
                ctx.addLine(to: CGPoint(x: w * 0.5, y: h * 0.5))
                ctx.addLine(to: CGPoint(x: side, y: h))
                ctx.fillPath()
            }
            ctx.setStrokeColor(Self.color(0xFED100).cgColor)
            ctx.setLineWidth(h * 0.20)
            ctx.move(to: CGPoint(x: 0, y: 0)); ctx.addLine(to: CGPoint(x: w, y: h))
            ctx.move(to: CGPoint(x: w, y: 0)); ctx.addLine(to: CGPoint(x: 0, y: h))
            ctx.strokePath()
        case .unionJack:
            fill(0x012169, drawRect)
            ctx.setStrokeColor(Self.color(0xFFFFFF).cgColor)
            ctx.setLineWidth(h * 0.22)
            ctx.move(to: .zero); ctx.addLine(to: CGPoint(x: w, y: h))
            ctx.move(to: CGPoint(x: w, y: 0)); ctx.addLine(to: CGPoint(x: 0, y: h))
            ctx.strokePath()
            ctx.setStrokeColor(Self.color(0xC8102E).cgColor)
            ctx.setLineWidth(h * 0.10)
            ctx.move(to: .zero); ctx.addLine(to: CGPoint(x: w, y: h))
            ctx.move(to: CGPoint(x: w, y: 0)); ctx.addLine(to: CGPoint(x: 0, y: h))
            ctx.strokePath()
            fill(0xFFFFFF, CGRect(x: 0, y: h * 0.34, width: w, height: h * 0.32))
            fill(0xFFFFFF, CGRect(x: w * 0.39, y: 0, width: w * 0.22, height: h))
            fill(0xC8102E, CGRect(x: 0, y: h * 0.41, width: w, height: h * 0.18))
            fill(0xC8102E, CGRect(x: w * 0.435, y: 0, width: w * 0.13, height: h))
        case .usa:
            let sh = h / 13.0
            for i in 0..<13 {
                fill(i % 2 == 0 ? 0xB22234 : 0xFFFFFF, CGRect(x: 0, y: CGFloat(i) * sh, width: w, height: sh + 0.4))
            }
            let cw = w * 0.44
            let ch = sh * 7.0
            fill(0x3C3B6E, CGRect(x: 0, y: 0, width: cw, height: ch))
            ctx.setFillColor(UIColor.white.cgColor)
            for row in 0..<3 {
                for col in 0..<4 {
                    let sx = cw * (0.16 + CGFloat(col) * 0.225)
                    let sy = ch * (0.22 + CGFloat(row) * 0.28)
                    ctx.fillEllipse(in: CGRect(x: sx - 0.8, y: sy - 0.8, width: 1.6, height: 1.6))
                }
            }
        case let .disc(bg, circle, offsetX):
            fill(bg, drawRect)
            let r = h * 0.30
            ctx.setFillColor(Self.color(circle).cgColor)
            ctx.fillEllipse(in: CGRect(x: w * offsetX - r, y: h * 0.5 - r, width: r * 2, height: r * 2))
        case let .triangleHoist(triangle, top, bottom, mid):
            if let mid {
                let sh = h / 3.0
                fill(top, CGRect(x: 0, y: 0, width: w, height: sh + 0.5))
                fill(mid, CGRect(x: 0, y: sh, width: w, height: sh + 0.5))
                fill(bottom, CGRect(x: 0, y: sh * 2, width: w, height: sh + 0.5))
            } else {
                fill(top, CGRect(x: 0, y: 0, width: w, height: h * 0.5 + 0.5))
                fill(bottom, CGRect(x: 0, y: h * 0.5, width: w, height: h * 0.5 + 0.5))
            }
            ctx.setFillColor(Self.color(triangle).cgColor)
            ctx.beginPath()
            ctx.move(to: .zero)
            ctx.addLine(to: CGPoint(x: w * 0.48, y: h * 0.5))
            ctx.addLine(to: CGPoint(x: 0, y: h))
            ctx.closePath()
            ctx.fillPath()
        case let .crescentStar(bg, fg, hoistBar):
            fill(bg, drawRect)
            var cx = w * 0.44
            if let hoistBar {
                let bw = hoistBar == 0x006233 ? w * 0.50 : w * 0.28
                fill(hoistBar, CGRect(x: 0, y: 0, width: bw, height: h))
                cx = hoistBar == 0x006233 ? w * 0.50 : w * 0.62
            }
            let r = h * 0.27
            fillCrescent(cx: cx, cy: h * 0.5, radius: r, rgb: fg)
            fillStar(cx: cx + r * 0.85, cy: h * 0.5, radius: h * 0.13, rgb: fg)
        case .canada:
            fill(0xFFFFFF, drawRect)
            fill(0xD80621, CGRect(x: 0, y: 0, width: w * 0.26, height: h))
            fill(0xD80621, CGRect(x: w * 0.74, y: 0, width: w * 0.26, height: h))
            fillStar(cx: w * 0.5, cy: h * 0.48, radius: h * 0.28, rgb: 0xD80621)
        case .brazil:
            fill(0x009C3B, drawRect)
            ctx.setFillColor(Self.color(0xFFDF00).cgColor)
            ctx.beginPath()
            ctx.move(to: CGPoint(x: w * 0.5, y: h * 0.14))
            ctx.addLine(to: CGPoint(x: w * 0.86, y: h * 0.5))
            ctx.addLine(to: CGPoint(x: w * 0.5, y: h * 0.86))
            ctx.addLine(to: CGPoint(x: w * 0.14, y: h * 0.5))
            ctx.closePath()
            ctx.fillPath()
            let r = h * 0.22
            ctx.setFillColor(Self.color(0x002776).cgColor)
            ctx.fillEllipse(in: CGRect(x: w * 0.5 - r, y: h * 0.5 - r, width: r * 2, height: r * 2))
        case .eu:
            fill(0x003399, drawRect)
            let ringR = h * 0.32
            for i in 0..<12 {
                let ang = CGFloat(i) * (CGFloat.pi * 2.0 / 12.0) - CGFloat.pi / 2.0
                let sx = w * 0.5 + cos(ang) * ringR
                let sy = h * 0.5 + sin(ang) * ringR
                ctx.setFillColor(Self.color(0xFFCC00).cgColor)
                ctx.fillEllipse(in: CGRect(x: sx - 1.0, y: sy - 1.0, width: 2.0, height: 2.0))
            }
        case .israel:
            fill(0xFFFFFF, drawRect)
            fill(0x0038B8, CGRect(x: 0, y: h * 0.12, width: w, height: h * 0.14))
            fill(0x0038B8, CGRect(x: 0, y: h * 0.74, width: w, height: h * 0.14))
            ctx.setStrokeColor(Self.color(0x0038B8).cgColor)
            ctx.setLineWidth(1.1)
            ctx.setLineJoin(.miter)
            let r = h * 0.19
            for dir: CGFloat in [-1, 1] {
                ctx.beginPath()
                for k in 0..<3 {
                    let ang = dir * CGFloat.pi / 2.0 + CGFloat(k) * (CGFloat.pi * 2.0 / 3.0)
                    let pt = CGPoint(x: w * 0.5 + cos(ang) * r, y: h * 0.5 + sin(ang) * r)
                    if k == 0 { ctx.move(to: pt) } else { ctx.addLine(to: pt) }
                }
                ctx.closePath()
                ctx.strokePath()
            }
        case .greece:
            let sh = h / 9.0
            for i in 0..<9 {
                fill(i % 2 == 0 ? 0x0D5EAF : 0xFFFFFF, CGRect(x: 0, y: CGFloat(i) * sh, width: w, height: sh + 0.4))
            }
            let cs = sh * 5.0
            fill(0x0D5EAF, CGRect(x: 0, y: 0, width: cs, height: cs))
            fill(0xFFFFFF, CGRect(x: 0, y: sh * 2.0, width: cs, height: sh))
            fill(0xFFFFFF, CGRect(x: cs * 0.4, y: 0, width: cs * 0.2, height: cs))
        case .chile:
            fill(0xFFFFFF, CGRect(x: 0, y: 0, width: w, height: h * 0.5 + 0.5))
            fill(0xD52B1E, CGRect(x: 0, y: h * 0.5, width: w, height: h * 0.5 + 0.5))
            fill(0x0039A6, CGRect(x: 0, y: 0, width: h * 0.52, height: h * 0.52))
            fillStar(cx: h * 0.26, cy: h * 0.26, radius: h * 0.16, rgb: 0xFFFFFF)
        case .singapore:
            fill(0xEF3340, CGRect(x: 0, y: 0, width: w, height: h * 0.5 + 0.5))
            fill(0xFFFFFF, CGRect(x: 0, y: h * 0.5, width: w, height: h * 0.5 + 0.5))
            fillCrescent(cx: w * 0.22, cy: h * 0.25, radius: h * 0.17, rgb: 0xFFFFFF)
        case .china:
            fill(0xDE2910, drawRect)
            fillStar(cx: w * 0.22, cy: h * 0.32, radius: h * 0.18, rgb: 0xFFDE00)
        case .vietnam:
            fill(0xDA251D, drawRect)
            fillStar(cx: w * 0.50, cy: h * 0.50, radius: h * 0.28, rgb: 0xFFFF00)
        case .taiwan:
            fill(0xFE0000, drawRect)
            fill(0x000095, CGRect(x: 0, y: 0, width: w * 0.5, height: h * 0.5))
            let r = h * 0.13
            ctx.setFillColor(UIColor.white.cgColor)
            ctx.fillEllipse(in: CGRect(x: w * 0.25 - r, y: h * 0.25 - r, width: r * 2, height: r * 2))
        case .korea:
            fill(0xFFFFFF, drawRect)
            let r = h * 0.27
            let center = CGPoint(x: w * 0.5, y: h * 0.5)
            // UIBezierPath clockwise: true follows screen orientation (pi -> -pi/2 top -> 0).
            let topHalf = UIBezierPath(arcCenter: center, radius: r, startAngle: .pi, endAngle: 0, clockwise: true)
            topHalf.close()
            Self.color(0xCD2E3A).setFill()
            topHalf.fill()
            let bottomHalf = UIBezierPath(arcCenter: center, radius: r, startAngle: 0, endAngle: .pi, clockwise: true)
            bottomHalf.close()
            Self.color(0x0047A0).setFill()
            bottomHalf.fill()
            let halfR = r * 0.5
            ctx.setFillColor(Self.color(0xCD2E3A).cgColor)
            ctx.fillEllipse(in: CGRect(x: center.x - r, y: center.y - halfR, width: r, height: r))
            ctx.setFillColor(Self.color(0x0047A0).cgColor)
            ctx.fillEllipse(in: CGRect(x: center.x, y: center.y - halfR, width: r, height: r))
        case .kazakhstan:
            fill(0x00AFCA, drawRect)
            let r = h * 0.22
            ctx.setFillColor(Self.color(0xFEC50C).cgColor)
            ctx.fillEllipse(in: CGRect(x: w * 0.54 - r, y: h * 0.48 - r, width: r * 2, height: r * 2))
            fill(0xFEC50C, CGRect(x: w * 0.08, y: h * 0.10, width: w * 0.07, height: h * 0.80))
        case .southAfrica:
            fill(0xE03C31, CGRect(x: 0, y: 0, width: w, height: h * 0.5 + 0.5))
            fill(0x001489, CGRect(x: 0, y: h * 0.5, width: w, height: h * 0.5 + 0.5))
            ctx.setStrokeColor(UIColor.white.cgColor)
            ctx.setLineWidth(h * 0.30)
            ctx.move(to: .zero); ctx.addLine(to: CGPoint(x: w * 0.42, y: h * 0.5)); ctx.addLine(to: CGPoint(x: 0, y: h))
            ctx.move(to: CGPoint(x: w * 0.42, y: h * 0.5)); ctx.addLine(to: CGPoint(x: w, y: h * 0.5))
            ctx.strokePath()
            ctx.setStrokeColor(Self.color(0x007749).cgColor)
            ctx.setLineWidth(h * 0.18)
            ctx.move(to: .zero); ctx.addLine(to: CGPoint(x: w * 0.42, y: h * 0.5)); ctx.addLine(to: CGPoint(x: 0, y: h))
            ctx.move(to: CGPoint(x: w * 0.42, y: h * 0.5)); ctx.addLine(to: CGPoint(x: w, y: h * 0.5))
            ctx.strokePath()
            ctx.setFillColor(Self.color(0x121212).cgColor)
            ctx.beginPath()
            ctx.move(to: CGPoint(x: 0, y: h * 0.16))
            ctx.addLine(to: CGPoint(x: w * 0.28, y: h * 0.5))
            ctx.addLine(to: CGPoint(x: 0, y: h * 0.84))
            ctx.closePath()
            ctx.fillPath()
        case .portugal:
            fill(0xFF0000, drawRect)
            fill(0x006600, CGRect(x: 0, y: 0, width: w * 0.40, height: h))
            let r = h * 0.18
            ctx.setFillColor(Self.color(0xFFCC00).cgColor)
            ctx.fillEllipse(in: CGRect(x: w * 0.40 - r, y: h * 0.5 - r, width: r * 2, height: r * 2))
        case let .panStripe(hoist, top, mid, bottom):
            let sh = h / 3.0
            fill(top, CGRect(x: 0, y: 0, width: w, height: sh + 0.5))
            fill(mid, CGRect(x: 0, y: sh, width: w, height: sh + 0.5))
            fill(bottom, CGRect(x: 0, y: sh * 2, width: w, height: sh + 0.5))
            fill(hoist, CGRect(x: 0, y: 0, width: w * 0.26, height: h))
        case let .australia(stars):
            fill(0x012169, drawRect)
            let cw = w * 0.50
            let ch = h * 0.50
            fill(0xFFFFFF, CGRect(x: 0, y: ch * 0.36, width: cw, height: ch * 0.28))
            fill(0xFFFFFF, CGRect(x: cw * 0.39, y: 0, width: cw * 0.22, height: ch))
            fill(0xC8102E, CGRect(x: 0, y: ch * 0.42, width: cw, height: ch * 0.16))
            fill(0xC8102E, CGRect(x: cw * 0.44, y: 0, width: cw * 0.12, height: ch))
            fillStar(cx: w * 0.74, cy: h * 0.30, radius: h * 0.11, rgb: stars)
            fillStar(cx: w * 0.82, cy: h * 0.62, radius: h * 0.10, rgb: stars)
            fillStar(cx: w * 0.64, cy: h * 0.74, radius: h * 0.10, rgb: stars)
        case let .serrated(bg, teeth):
            fill(bg, drawRect)
            ctx.setFillColor(UIColor.white.cgColor)
            ctx.beginPath()
            ctx.move(to: .zero)
            ctx.addLine(to: CGPoint(x: w * 0.28, y: 0))
            let pitch = h / CGFloat(teeth)
            for index in 0 ..< teeth {
                ctx.addLine(to: CGPoint(x: w * 0.41, y: (CGFloat(index) + 0.5) * pitch))
                ctx.addLine(to: CGPoint(x: w * 0.28, y: CGFloat(index + 1) * pitch))
            }
            ctx.addLine(to: CGPoint(x: 0, y: h))
            ctx.fillPath()
        }
    }
}

// MARK: - Diagnostics banner

// Drawn at runtime so the title always follows Telegram's current language and the
// banner stays sharp at every scale. The animation is deliberately layer-only: it
// does not schedule display-link work or redraw the view while it is on screen.
private final class ATunnelDiagnosticsBannerView: UIView {
    private let accent = AorusMaxInterface.isEnabled ? AorusMaxInterface.accent : UIColor(red: 0.48, green: 0.40, blue: 0.97, alpha: 1.0)
    private let accentGlow = CAGradientLayer()
    private let gridContainer = CALayer()
    private let gridMask = CAGradientLayer()
    private let gridLayer = CAShapeLayer()
    private let scanContainer = CALayer()
    private let scanMask = CAGradientLayer()
    private let scanGradient = CAGradientLayer()
    private let scanBloom = CAGradientLayer()
    private let eyebrowLabel = UILabel()
    private let titleLabel = UILabel()
    private let meterView = UIView()
    private let meterBars = (0 ..< 5).map { _ in CALayer() }
    private var animatedWidth: CGFloat = 0
    private var isCompleted = false

    /// Extra vertical depth below the banner where the shimmer and glow fade out volumetrically.
    private let bleedHeight: CGFloat = 62

    /// The banner in another theme; its animation keeps running.
    func update(palette: ATunnelPalette) {
        gridLayer.strokeColor = palette.grid.cgColor
        titleLabel.textColor = palette.primaryText
    }

    init(title: String, palette: ATunnelPalette) {
        super.init(frame: .zero)

        backgroundColor = .clear
        isUserInteractionEnabled = false
        // Keep masksToBounds off so the luminous sweep and soft downward silhouette
        // bleed organically into the sheet below instead of clipping at a hard rectangle.
        layer.masksToBounds = false

        accentGlow.type = .radial
        accentGlow.colors = [
            accent.withAlphaComponent(0.22).cgColor,
            accent.withAlphaComponent(0.08).cgColor,
            UIColor.clear.cgColor
        ]
        accentGlow.locations = [0.0, 0.55, 1.0]
        accentGlow.startPoint = CGPoint(x: 0.5, y: 0.42)
        accentGlow.endPoint = CGPoint(x: 1.0, y: 1.0)
        layer.addSublayer(accentGlow)

        gridLayer.fillColor = UIColor.clear.cgColor
        gridLayer.strokeColor = palette.grid.cgColor
        gridLayer.lineWidth = 0.5
        gridContainer.addSublayer(gridLayer)

        gridMask.colors = [
            UIColor.white.cgColor,
            UIColor.white.withAlphaComponent(0.75).cgColor,
            UIColor.clear.cgColor
        ]
        gridMask.locations = [0.0, 0.62, 1.0]
        gridMask.startPoint = CGPoint(x: 0.5, y: 0.0)
        gridMask.endPoint = CGPoint(x: 0.5, y: 1.0)
        gridContainer.mask = gridMask
        layer.addSublayer(gridContainer)

        scanGradient.colors = [
            UIColor.clear.cgColor,
            accent.withAlphaComponent(0.18).cgColor,
            UIColor.clear.cgColor
        ]
        scanGradient.locations = [0.0, 0.5, 1.0]
        scanGradient.startPoint = CGPoint(x: 0, y: 0.45)
        scanGradient.endPoint = CGPoint(x: 1, y: 0.55)
        scanContainer.addSublayer(scanGradient)

        // Volumetric soft elliptical glow travelling under the sweep so its silhouette
        // spills gently downward beyond the header area.
        scanBloom.type = .radial
        scanBloom.colors = [
            accent.withAlphaComponent(0.20).cgColor,
            accent.withAlphaComponent(0.09).cgColor,
            UIColor.clear.cgColor
        ]
        scanBloom.locations = [0.0, 0.48, 1.0]
        scanBloom.startPoint = CGPoint(x: 0.5, y: 0.36)
        scanBloom.endPoint = CGPoint(x: 1.0, y: 1.0)
        scanContainer.addSublayer(scanBloom)

        scanMask.colors = [
            UIColor.white.cgColor,
            UIColor.white.withAlphaComponent(0.92).cgColor,
            UIColor.white.withAlphaComponent(0.36).cgColor,
            UIColor.clear.cgColor
        ]
        scanMask.locations = [0.0, 0.52, 0.78, 1.0]
        scanMask.startPoint = CGPoint(x: 0.5, y: 0.0)
        scanMask.endPoint = CGPoint(x: 0.5, y: 1.0)
        scanContainer.mask = scanMask
        layer.addSublayer(scanContainer)

        eyebrowLabel.text = "ATUNNEL"
        eyebrowLabel.font = Font.semibold(10.0)
        eyebrowLabel.textColor = accent
        eyebrowLabel.textAlignment = .natural
        eyebrowLabel.translatesAutoresizingMaskIntoConstraints = false
        addSubview(eyebrowLabel)

        titleLabel.text = title
        let baseTitleFont = Font.bold(21.0)
        if let roundedDescriptor = baseTitleFont.fontDescriptor.withDesign(.rounded) {
            titleLabel.font = UIFont(descriptor: roundedDescriptor, size: 21.0)
        } else {
            titleLabel.font = baseTitleFont
        }
        titleLabel.textColor = palette.primaryText
        titleLabel.numberOfLines = 1
        titleLabel.adjustsFontSizeToFitWidth = true
        titleLabel.minimumScaleFactor = 0.76
        titleLabel.textAlignment = .natural
        titleLabel.translatesAutoresizingMaskIntoConstraints = false
        addSubview(titleLabel)

        meterView.translatesAutoresizingMaskIntoConstraints = false
        addSubview(meterView)
        for bar in meterBars {
            bar.backgroundColor = accent.cgColor
            bar.cornerRadius = 2
            meterView.layer.addSublayer(bar)
        }

        NSLayoutConstraint.activate([
            eyebrowLabel.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 20),
            eyebrowLabel.trailingAnchor.constraint(lessThanOrEqualTo: meterView.leadingAnchor, constant: -14),
            eyebrowLabel.bottomAnchor.constraint(equalTo: centerYAnchor, constant: -4),

            titleLabel.leadingAnchor.constraint(equalTo: eyebrowLabel.leadingAnchor),
            titleLabel.trailingAnchor.constraint(lessThanOrEqualTo: meterView.leadingAnchor, constant: -14),
            titleLabel.topAnchor.constraint(equalTo: centerYAnchor, constant: 1),

            meterView.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -20),
            meterView.centerYAnchor.constraint(equalTo: centerYAnchor),
            meterView.widthAnchor.constraint(equalToConstant: 47),
            meterView.heightAnchor.constraint(equalToConstant: 34),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    override func layoutSubviews() {
        super.layoutSubviews()
        let extendedHeight = bounds.height + bleedHeight

        accentGlow.frame = CGRect(x: bounds.width * 0.52, y: -bounds.height * 0.45,
                                  width: bounds.width * 0.68, height: extendedHeight * 1.45)

        let gridFrame = CGRect(x: 0, y: 0, width: bounds.width, height: bounds.height + 24)
        gridContainer.frame = gridFrame
        gridMask.frame = gridContainer.bounds
        gridLayer.frame = gridContainer.bounds

        let gridPath = UIBezierPath()
        let gridStartX = bounds.width * 0.56
        stride(from: gridStartX, through: bounds.width, by: 22).forEach { x in
            gridPath.move(to: CGPoint(x: x, y: 0))
            gridPath.addLine(to: CGPoint(x: x, y: gridFrame.height))
        }
        stride(from: CGFloat(16), through: gridFrame.height, by: 18).forEach { y in
            gridPath.move(to: CGPoint(x: gridStartX, y: y))
            gridPath.addLine(to: CGPoint(x: bounds.width, y: y))
        }
        gridLayer.path = gridPath.cgPath

        scanContainer.frame = CGRect(x: 0, y: 0, width: bounds.width, height: extendedHeight)
        scanMask.frame = scanContainer.bounds

        let sweepWidth = bounds.width * 0.38
        scanGradient.frame = CGRect(x: -sweepWidth, y: 0,
                                    width: sweepWidth, height: bounds.height + 24)
        let bloomWidth = bounds.width * 0.52
        scanBloom.frame = CGRect(x: -sweepWidth - (bloomWidth - sweepWidth) * 0.5,
                                 y: bounds.height * 0.12,
                                 width: bloomWidth,
                                 height: extendedHeight - bounds.height * 0.12)

        let heights: [CGFloat] = [12, 21, 31, 18, 26]
        let barWidth: CGFloat = 5
        let spacing: CGFloat = 5.5
        for (index, bar) in meterBars.enumerated() {
            let height = heights[index]
            bar.frame = CGRect(x: CGFloat(index) * (barWidth + spacing),
                               y: meterView.bounds.height - height,
                               width: barWidth, height: height)
            bar.cornerRadius = barWidth / 2
        }

        if window != nil, abs(animatedWidth - bounds.width) > 0.5 {
            animatedWidth = bounds.width
            stopLayerAnimations()
            if isCompleted {
                applyCompletedAppearance()
            } else {
                startAnimatingIfNeeded()
            }
        }
    }

    override func didMoveToWindow() {
        super.didMoveToWindow()
        if window == nil {
            stopLayerAnimations()
            animatedWidth = 0
        } else if isCompleted {
            applyCompletedAppearance()
        } else {
            startAnimatingIfNeeded()
        }
    }

    func setCompleted(_ completed: Bool) {
        guard isCompleted != completed else { return }
        isCompleted = completed
        stopLayerAnimations()
        if completed {
            applyCompletedAppearance()
        } else {
            scanGradient.opacity = 1
            scanBloom.opacity = 1
            meterBars.forEach { $0.opacity = 1 }
            startAnimatingIfNeeded()
        }
    }

    private func startAnimatingIfNeeded() {
        guard !isCompleted, bounds.width > 0,
              scanGradient.animation(forKey: "aorus.scan") == nil else { return }

        let scan = CABasicAnimation(keyPath: "transform.translation.x")
        scan.fromValue = 0
        scan.toValue = bounds.width * 1.44
        scan.duration = 4.8
        scan.repeatCount = .infinity
        scan.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
        scanGradient.add(scan, forKey: "aorus.scan")
        scanBloom.add(scan, forKey: "aorus.scan")

        for (index, bar) in meterBars.enumerated() {
            let pulse = CAKeyframeAnimation(keyPath: "opacity")
            pulse.values = [0.35, 1.0, 0.55, 0.35]
            pulse.keyTimes = [0.0, 0.3, 0.68, 1.0]
            pulse.duration = 1.8
            pulse.beginTime = CACurrentMediaTime() + Double(index) * 0.11
            pulse.repeatCount = .infinity
            pulse.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            bar.add(pulse, forKey: "aorus.meter")
        }
    }

    private func stopLayerAnimations() {
        scanGradient.removeAnimation(forKey: "aorus.scan")
        scanBloom.removeAnimation(forKey: "aorus.scan")
        meterBars.forEach { $0.removeAnimation(forKey: "aorus.meter") }
    }

    private func applyCompletedAppearance() {
        let opacities: [Float] = [0.50, 0.72, 1.0, 0.68, 0.86]
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        scanGradient.opacity = 0
        scanBloom.opacity = 0
        for (bar, opacity) in zip(meterBars, opacities) {
            bar.opacity = opacity
        }
        CATransaction.commit()
    }
}

// MARK: - Flow View (Phone → ATunnel → Telegram)

private enum ATunnelFlowState { case active, down, unknown }

private final class ATunnelFlowView: UIView {
    private let purple = AorusMaxInterface.isEnabled ? AorusMaxInterface.accent : UIColor(red: 0.48, green: 0.40, blue: 0.97, alpha: 1.0)

    private let leftIcon = UIImageView()
    private let centerBadge = UIView()
    private let centerLabel = UILabel()
    private let rightIcon = UIImageView()

    private let lineLeft  = CAShapeLayer()
    private let lineRight = CAShapeLayer()
    private let arrowLeft  = CAShapeLayer()
    private let arrowRight = CAShapeLayer()
    private let downIndicator = UIView()
    private let downIndicatorIcon = UIImageView()
    private let palette: ATunnelPalette

    var state: ATunnelFlowState = .unknown { didSet { applyState() } }

    init(palette: ATunnelPalette) {
        self.palette = palette
        super.init(frame: .zero)
        setup()
    }
    required init?(coder: NSCoder) { fatalError() }

    private func setup() {
        backgroundColor = .clear

        let cfgPhone = UIImage.SymbolConfiguration(pointSize: 22, weight: .medium)
        leftIcon.image = UIImage(systemName: "iphone", withConfiguration: cfgPhone)
        leftIcon.contentMode = .scaleAspectFit

        // Centre badge: purple circle with "A"
        centerBadge.layer.cornerRadius = 18
        centerBadge.backgroundColor = self.purple
        centerLabel.text = "A"
        centerLabel.font = Font.bold(14.0)
        centerLabel.textColor = .white
        centerLabel.textAlignment = .center
        centerBadge.addSubview(centerLabel)

        // Right: clean Telegram plane logo (single silhouette, no fold crease)
        rightIcon.image = ATunnelFlowView.telegramPlaneImage(box: 30)
        rightIcon.contentMode = .scaleAspectFit

        downIndicator.backgroundColor = .systemRed
        downIndicator.layer.cornerRadius = 9
        downIndicator.layer.borderWidth = 2
        downIndicator.layer.borderColor = palette.card.cgColor
        downIndicator.isHidden = true
        let downConfig = UIImage.SymbolConfiguration(pointSize: 8, weight: .bold)
        downIndicatorIcon.image = UIImage(systemName: "exclamationmark", withConfiguration: downConfig)
        downIndicatorIcon.tintColor = .white
        downIndicatorIcon.contentMode = .scaleAspectFit
        downIndicator.addSubview(downIndicatorIcon)

        [leftIcon, centerBadge, rightIcon, downIndicator].forEach { addSubview($0) }

        for l in [lineLeft, lineRight] {
            l.fillColor = UIColor.clear.cgColor
            l.lineWidth = 1.5
            l.lineDashPattern = [6, 4]
            layer.addSublayer(l)
        }
        for l in [arrowLeft, arrowRight] {
            l.fillColor = UIColor.clear.cgColor
            l.lineWidth = 1.5
            l.lineCap = .round
            layer.addSublayer(l)
        }
        applyState()
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        let h = bounds.height
        let w = bounds.width
        let iconW: CGFloat = 32
        let badgeW: CGFloat = 36
        let cx = w / 2
        let midY = h / 2

        leftIcon.frame  = CGRect(x: 8, y: (h - iconW) / 2, width: iconW, height: iconW)
        centerBadge.frame = CGRect(x: cx - badgeW / 2, y: (h - badgeW) / 2, width: badgeW, height: badgeW)
        centerBadge.layer.cornerRadius = badgeW / 2
        centerLabel.frame = centerBadge.bounds
        rightIcon.frame = CGRect(x: w - 8 - iconW, y: (h - iconW) / 2, width: iconW, height: iconW)
        downIndicator.frame = CGRect(x: centerBadge.frame.maxX - 11, y: centerBadge.frame.minY - 3, width: 18, height: 18)
        downIndicatorIcon.frame = downIndicator.bounds.insetBy(dx: 5, dy: 4)

        let lE = leftIcon.frame.maxX + 6
        let cL = centerBadge.frame.minX - 6
        let cR = centerBadge.frame.maxX + 6
        let rE = rightIcon.frame.minX - 6

        drawLine(lineLeft,  from: CGPoint(x: lE, y: midY), to: CGPoint(x: cL, y: midY))
        drawLine(lineRight, from: CGPoint(x: cR, y: midY), to: CGPoint(x: rE, y: midY))
        drawArrow(arrowLeft,  tip: CGPoint(x: cL, y: midY))
        drawArrow(arrowRight, tip: CGPoint(x: rE, y: midY))

    }

    private func drawLine(_ l: CAShapeLayer, from: CGPoint, to: CGPoint) {
        let p = UIBezierPath(); p.move(to: from); p.addLine(to: to); l.path = p.cgPath
    }

    private func drawArrow(_ l: CAShapeLayer, tip: CGPoint) {
        let s: CGFloat = 6
        let p = UIBezierPath()
        p.move(to: CGPoint(x: tip.x - s, y: tip.y - s / 2))
        p.addLine(to: tip)
        p.addLine(to: CGPoint(x: tip.x - s, y: tip.y + s / 2))
        l.path = p.cgPath
    }

    private func applyState() {
        lineLeft.removeAllAnimations(); lineRight.removeAllAnimations()
        switch state {
        case .active:
            let c = purple.cgColor
            [lineLeft, lineRight].forEach { $0.strokeColor = c; $0.lineDashPattern = [6, 4] }
            [arrowLeft, arrowRight].forEach { $0.strokeColor = c }
            leftIcon.tintColor = purple
            centerBadge.backgroundColor = purple
            centerLabel.textColor = .white
            rightIcon.tintColor = purple
            downIndicator.isHidden = true
            [lineLeft, lineRight].forEach { addFlow($0) }
        case .down:
            let red = UIColor.systemRed
            let c = red.withAlphaComponent(0.82).cgColor
            [lineLeft, lineRight].forEach { $0.strokeColor = c; $0.lineDashPattern = [6, 4] }
            [arrowLeft, arrowRight].forEach { $0.strokeColor = c }
            let icon = palette.isDark ? UIColor(white: 0.46, alpha: 1) : palette.subtitleText
            leftIcon.tintColor = icon
            centerBadge.backgroundColor = palette.isDark ? UIColor(white: 0.20, alpha: 1) : UIColor(rgb: 0xe5e5ea)
            centerLabel.textColor = palette.isDark ? UIColor(white: 0.82, alpha: 1) : palette.subtitleText
            rightIcon.tintColor = icon
            downIndicator.isHidden = false
        case .unknown:
            let c = palette.inactive.cgColor
            [lineLeft, lineRight].forEach { $0.strokeColor = c; $0.lineDashPattern = [6, 4] }
            [arrowLeft, arrowRight].forEach { $0.strokeColor = c }
            leftIcon.tintColor = palette.inactive
            centerBadge.backgroundColor = palette.isDark ? UIColor(white: 0.25, alpha: 1) : UIColor(rgb: 0xebebf0)
            centerLabel.textColor = palette.isDark ? UIColor(white: 0.65, alpha: 1) : palette.inactive
            rightIcon.tintColor = palette.inactive
            downIndicator.isHidden = true
        }
    }

    private func addFlow(_ l: CAShapeLayer) {
        let a = CABasicAnimation(keyPath: "lineDashPhase")
        a.fromValue = 0; a.toValue = -10
        a.duration = 0.6; a.repeatCount = .infinity; a.isRemovedOnCompletion = false
        l.add(a, forKey: "flow")
    }

    // Clean single-silhouette Telegram plane (Font Awesome "telegram-plane", viewBox
    // 448×512). One closed path — no interior fold line — rendered as a template image
    // so the surrounding tintColor drives its colour across flow states.
    static func telegramPlaneImage(box: CGFloat) -> UIImage {
        // Absolute control points derived from the canonical telegram-plane path.
        let path = UIBezierPath()
        path.move(to: CGPoint(x: 446.7, y: 98.6))
        path.addLine(to: CGPoint(x: 379.1, y: 417.4))
        path.addCurve(to: CGPoint(x: 341.8, y: 434.9),
                      controlPoint1: CGPoint(x: 374.0, y: 439.9), controlPoint2: CGPoint(x: 360.7, y: 445.5))
        path.addLine(to: CGPoint(x: 238.8, y: 359.0))
        path.addLine(to: CGPoint(x: 189.1, y: 406.8))
        path.addCurve(to: CGPoint(x: 168.4, y: 416.9),
                      controlPoint1: CGPoint(x: 183.6, y: 412.3), controlPoint2: CGPoint(x: 179.0, y: 416.9))
        path.addLine(to: CGPoint(x: 175.8, y: 312.0))
        path.addLine(to: CGPoint(x: 366.7, y: 139.5))
        path.addCurve(to: CGPoint(x: 353.8, y: 135.4),
                      controlPoint1: CGPoint(x: 375.0, y: 132.1), controlPoint2: CGPoint(x: 364.9, y: 128.0))
        path.addLine(to: CGPoint(x: 117.8, y: 284.0))
        path.addLine(to: CGPoint(x: 16.2, y: 252.2))
        path.addCurve(to: CGPoint(x: 20.8, y: 219.5),
                      controlPoint1: CGPoint(x: -5.9, y: 245.3), controlPoint2: CGPoint(x: -6.3, y: 230.1))
        path.addLine(to: CGPoint(x: 418.2, y: 66.4))
        path.addCurve(to: CGPoint(x: 446.7, y: 98.6),
                      controlPoint1: CGPoint(x: 436.6, y: 59.6), controlPoint2: CGPoint(x: 452.7, y: 70.8))
        path.close()

        // Fit the glyph's tight bounds into a square box (with a hair of padding).
        // boundingBoxOfPath is curve-accurate and excludes control points (some of
        // which sit at negative x), so the plane stays correctly centred.
        let bounds = path.cgPath.boundingBoxOfPath
        let inset: CGFloat = box * 0.07
        let avail = box - inset * 2
        let scale = min(avail / bounds.width, avail / bounds.height)
        let dx = (box - bounds.width * scale) / 2 - bounds.minX * scale
        let dy = (box - bounds.height * scale) / 2 - bounds.minY * scale
        var transform = CGAffineTransform(translationX: dx, y: dy)
        transform = transform.scaledBy(x: scale, y: scale)
        path.apply(transform)

        let renderer = UIGraphicsImageRenderer(size: CGSize(width: box, height: box), format: {
            let f = UIGraphicsImageRendererFormat.preferred()
            f.opaque = false
            return f
        }())
        let img = renderer.image { ctx in
            UIColor.black.setFill()
            path.fill()
        }
        return img.withRenderingMode(.alwaysTemplate)
    }
}

// MARK: - ATunnelStatusViewController

final class ATunnelStatusViewController: UIViewController {

    private var theme: PresentationTheme
    private var palette: ATunnelPalette
    private var themeSubscription: AorusLiveThemeSubscription?
    private let isRu: Bool
    private let purple = AorusMaxInterface.isEnabled ? AorusMaxInterface.accent : UIColor(red: 0.48, green: 0.40, blue: 0.97, alpha: 1.0)

    private let scrollView  = UIScrollView()
    private let contentView = UIView()

    private let duckView       = ATunnelDuckView(renderSizePx: 280)
    private let titleLabel     = UILabel()
    private let subtitleLabel  = UILabel()

    private let serversSectionLabel = UILabel()
    private let serverCardsStack    = UIStackView()

    private let callsSectionLabel = UILabel()
    private let callCard          = UIView()
    private let callPhoneIcon     = UIImageView()
    private let callTitleLabel    = UILabel()
    private let callStatusIcon    = UIImageView()

    private let updatedLabel = UILabel()
    private let diagButton   = UIButton(type: .system)

    private var diag: ATunnelDiag?
    private var lastRenderedServers: [ATunnelServerEntry]?
    private var lastRenderedBypassEnabled: Bool?
    private var lastRenderedRouteMode: AorusRouteMode?
    private var lastRenderedProbing: Bool?
    private var lastRenderedError: String?
    private var diagCooldownUntil: TimeInterval = 0
    private var diagCooldownTimer: Foundation.Timer?
    private var diagButtonTopConstraint: NSLayoutConstraint?
    private var diagButtonHeightConstraint: NSLayoutConstraint?
    private var refreshTimer: Foundation.Timer?
    private var observers: [NSObjectProtocol] = []
    private var serverCardViews: [UIView] = []
    private var didPlayEntrance = false

    init(theme: PresentationTheme, isRu: Bool) {
        self.theme = theme
        self.palette = ATunnelPalette(theme: theme)
        self.isRu  = isRu
        super.init(nibName: nil, bundle: nil)
        title = "ATunnel"
        themeSubscription = AorusLiveTheme.follow({ [weak self] in self?.theme }, { [weak self] presentationData in
            guard let self else { return }
            self.theme = presentationData.theme
            self.palette = ATunnelPalette(theme: presentationData.theme)
            if self.isViewLoaded {
                self.applyTheme()
            }
        })
    }

    deinit {
        stopRefreshTimer()
        diagCooldownTimer?.invalidate()
        let center = NotificationCenter.default
        for observer in observers {
            center.removeObserver(observer)
        }
        observers.removeAll()
    }

    /// The page in another theme. The servers are drawn again from what is known about them,
    /// and the duck keeps going.
    private func applyTheme() {
        overrideUserInterfaceStyle = palette.interfaceStyle
        navigationController?.overrideUserInterfaceStyle = palette.interfaceStyle
        view.backgroundColor = palette.background
        let appearance = UINavigationBarAppearance()
        appearance.configureWithTransparentBackground()
        appearance.titleTextAttributes = [.foregroundColor: palette.primaryText]
        navigationItem.standardAppearance = appearance
        navigationItem.scrollEdgeAppearance = appearance
        titleLabel.textColor = palette.primaryText
        subtitleLabel.textColor = palette.subtitleText
        serversSectionLabel.textColor = palette.sectionText
        callsSectionLabel.textColor = palette.sectionText
        callCard.backgroundColor = palette.card
        callTitleLabel.textColor = palette.primaryText
        updatedLabel.textColor = palette.footerText
        refreshUI(forceRebuild: true)
    }
    required init?(coder: NSCoder) { fatalError() }

    // MARK: - Lifecycle

    override func viewDidLoad() {
        super.viewDidLoad()
        overrideUserInterfaceStyle = palette.interfaceStyle
        // The navigation controller around the page draws the bar and the status bar.
        navigationController?.overrideUserInterfaceStyle = palette.interfaceStyle
        view.backgroundColor = palette.background
        setupNavigationBar()
        setupScrollView()
        setupHeader()
        setupServerSection()
        setupCallSection()
        setupFooter()
        installObservers()
        refreshUI(forceRebuild: true)
    }

    private func installObservers() {
        let center = NotificationCenter.default
        let names: [Notification.Name] = [
            Notification.Name("aorusgram_atunnel_diagnostics_updated"),
            Notification.Name("aorusgram_proxy_config_updated"),
            AorusHybridRoute.didChangeNotification,
            AorusConnectionPreferences.didChangeNotification
        ]
        observers = names.map { name in
            center.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                self?.refreshUI(forceRebuild: false)
            }
        }
    }

    override func viewWillAppear(_ animated: Bool) {
        super.viewWillAppear(animated)
        refreshUI(forceRebuild: false)
        guard !didPlayEntrance else { return }
        let animatable: [UIView] = [duckView, titleLabel, subtitleLabel, serversSectionLabel,
                                    serverCardsStack, callsSectionLabel, callCard, updatedLabel]
        animatable.forEach {
            $0.alpha = 0
            $0.transform = CGAffineTransform(translationX: 0, y: 20)
        }
        // diagButton starts hidden only when ATunnel is off; entrance reveals it if shown
        if !diagButton.isHidden {
            diagButton.alpha = 0
            diagButton.transform = CGAffineTransform(translationX: 0, y: 20)
        }
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        startRefreshTimer()
        requestProbeIfNeeded()
        guard !didPlayEntrance else { return }
        didPlayEntrance = true

        // Duck pops in with spring
        UIView.animate(withDuration: 0.55, delay: 0,
                       usingSpringWithDamping: 0.65, initialSpringVelocity: 0.5,
                       options: .allowUserInteraction) {
            self.duckView.alpha = 1
            self.duckView.transform = .identity
        }
        // Content cascades up
        let rest: [UIView] = [titleLabel, subtitleLabel, serversSectionLabel,
                              serverCardsStack, callsSectionLabel, callCard, updatedLabel]
        for (i, v) in rest.enumerated() {
            UIView.animate(withDuration: 0.45, delay: 0.08 + Double(i) * 0.045,
                           usingSpringWithDamping: 0.82, initialSpringVelocity: 0.4,
                           options: .allowUserInteraction) {
                v.alpha = 1; v.transform = .identity
            }
        }
        // diagButton fades in last only if visible
        if !diagButton.isHidden {
            UIView.animate(withDuration: 0.4, delay: 0.08 + Double(rest.count) * 0.045,
                           options: .allowUserInteraction) {
                self.diagButton.alpha = 1; self.diagButton.transform = .identity
            }
        }
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        stopRefreshTimer()
    }

    // MARK: - Nav bar

    private func setupNavigationBar() {
        navigationItem.leftBarButtonItem = UIBarButtonItem(
            barButtonSystemItem: .close, target: self, action: #selector(closePage))
        let appearance = UINavigationBarAppearance()
        appearance.configureWithTransparentBackground()
        appearance.titleTextAttributes = [.foregroundColor: palette.primaryText]
        navigationItem.standardAppearance = appearance
        navigationItem.scrollEdgeAppearance = appearance
        navigationController?.navigationBar.tintColor = purple
    }

    @objc private func closePage() { dismiss(animated: true) }

    // MARK: - Layout

    private func setupScrollView() {
        scrollView.translatesAutoresizingMaskIntoConstraints = false
        scrollView.alwaysBounceVertical = true
        scrollView.showsVerticalScrollIndicator = false
        view.addSubview(scrollView)
        NSLayoutConstraint.activate([
            scrollView.topAnchor.constraint(equalTo: view.topAnchor),
            scrollView.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            scrollView.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            scrollView.bottomAnchor.constraint(equalTo: view.bottomAnchor),
        ])
        contentView.translatesAutoresizingMaskIntoConstraints = false
        scrollView.addSubview(contentView)
        NSLayoutConstraint.activate([
            contentView.topAnchor.constraint(equalTo: scrollView.topAnchor),
            contentView.leadingAnchor.constraint(equalTo: scrollView.leadingAnchor),
            contentView.trailingAnchor.constraint(equalTo: scrollView.trailingAnchor),
            contentView.bottomAnchor.constraint(equalTo: scrollView.bottomAnchor),
            contentView.widthAnchor.constraint(equalTo: scrollView.widthAnchor),
        ])
    }

    private func setupHeader() {
        // Duck
        duckView.translatesAutoresizingMaskIntoConstraints = false
        contentView.addSubview(duckView)

        // Title
        titleLabel.text = "ATunnel"
        titleLabel.font = Font.bold(26.0)
        titleLabel.textColor = palette.primaryText
        titleLabel.textAlignment = .center
        titleLabel.translatesAutoresizingMaskIntoConstraints = false
        contentView.addSubview(titleLabel)

        // Subtitle
        subtitleLabel.text = aorusL("Скоростная безопасная маршрутизация", "Fast secure routing")
        subtitleLabel.font = Font.regular(15.0)
        subtitleLabel.textColor = palette.subtitleText
        subtitleLabel.textAlignment = .center
        subtitleLabel.numberOfLines = 2
        subtitleLabel.translatesAutoresizingMaskIntoConstraints = false
        contentView.addSubview(subtitleLabel)

        NSLayoutConstraint.activate([
            duckView.topAnchor.constraint(equalTo: contentView.topAnchor, constant: 16),
            duckView.centerXAnchor.constraint(equalTo: contentView.centerXAnchor),
            duckView.widthAnchor.constraint(equalToConstant: 140),
            duckView.heightAnchor.constraint(equalToConstant: 140),

            titleLabel.topAnchor.constraint(equalTo: duckView.bottomAnchor, constant: 12),
            titleLabel.leadingAnchor.constraint(equalTo: contentView.leadingAnchor, constant: 24),
            titleLabel.trailingAnchor.constraint(equalTo: contentView.trailingAnchor, constant: -24),

            subtitleLabel.topAnchor.constraint(equalTo: titleLabel.bottomAnchor, constant: 6),
            subtitleLabel.leadingAnchor.constraint(equalTo: contentView.leadingAnchor, constant: 24),
            subtitleLabel.trailingAnchor.constraint(equalTo: contentView.trailingAnchor, constant: -24),
        ])
    }

    private func setupServerSection() {
        serversSectionLabel.text = aorusL("СЕРВЕРЫ", "SERVERS")
        serversSectionLabel.font = Font.semibold(12.0)
        serversSectionLabel.textColor = palette.sectionText
        serversSectionLabel.translatesAutoresizingMaskIntoConstraints = false
        contentView.addSubview(serversSectionLabel)

        serverCardsStack.axis = .vertical
        serverCardsStack.spacing = 10
        serverCardsStack.translatesAutoresizingMaskIntoConstraints = false
        contentView.addSubview(serverCardsStack)

        NSLayoutConstraint.activate([
            serversSectionLabel.topAnchor.constraint(equalTo: subtitleLabel.bottomAnchor, constant: 28),
            serversSectionLabel.leadingAnchor.constraint(equalTo: contentView.leadingAnchor, constant: 20),
            serversSectionLabel.trailingAnchor.constraint(equalTo: contentView.trailingAnchor, constant: -20),

            serverCardsStack.topAnchor.constraint(equalTo: serversSectionLabel.bottomAnchor, constant: 8),
            serverCardsStack.leadingAnchor.constraint(equalTo: contentView.leadingAnchor, constant: 16),
            serverCardsStack.trailingAnchor.constraint(equalTo: contentView.trailingAnchor, constant: -16),
        ])
    }

    private func setupCallSection() {
        callsSectionLabel.text = aorusL("ЗВОНКИ", "CALLS")
        callsSectionLabel.font = Font.semibold(12.0)
        callsSectionLabel.textColor = palette.sectionText
        callsSectionLabel.translatesAutoresizingMaskIntoConstraints = false
        contentView.addSubview(callsSectionLabel)

        callCard.backgroundColor = palette.card
        callCard.layer.cornerRadius = 14
        callCard.layer.cornerCurve = .continuous
        callCard.translatesAutoresizingMaskIntoConstraints = false
        contentView.addSubview(callCard)

        let cfgPhone = UIImage.SymbolConfiguration(pointSize: 20, weight: .medium)
        callPhoneIcon.image = UIImage(systemName: "phone.fill", withConfiguration: cfgPhone)
        callPhoneIcon.tintColor = purple
        callPhoneIcon.contentMode = .scaleAspectFit
        callPhoneIcon.translatesAutoresizingMaskIntoConstraints = false
        callCard.addSubview(callPhoneIcon)

        callTitleLabel.text = aorusL("Маршрутизация звонков", "Call routing")
        callTitleLabel.font = Font.medium(15.0)
        callTitleLabel.textColor = palette.primaryText
        callTitleLabel.translatesAutoresizingMaskIntoConstraints = false
        callCard.addSubview(callTitleLabel)

        let cfgStatus = UIImage.SymbolConfiguration(pointSize: 22, weight: .medium)
        callStatusIcon.image = UIImage(systemName: "checkmark.circle.fill", withConfiguration: cfgStatus)
        callStatusIcon.tintColor = UIColor(red: 0.20, green: 0.78, blue: 0.35, alpha: 1)
        callStatusIcon.contentMode = .scaleAspectFit
        callStatusIcon.translatesAutoresizingMaskIntoConstraints = false
        callCard.addSubview(callStatusIcon)

        NSLayoutConstraint.activate([
            callsSectionLabel.topAnchor.constraint(equalTo: serverCardsStack.bottomAnchor, constant: 28),
            callsSectionLabel.leadingAnchor.constraint(equalTo: contentView.leadingAnchor, constant: 20),
            callsSectionLabel.trailingAnchor.constraint(equalTo: contentView.trailingAnchor, constant: -20),

            callCard.topAnchor.constraint(equalTo: callsSectionLabel.bottomAnchor, constant: 8),
            callCard.leadingAnchor.constraint(equalTo: contentView.leadingAnchor, constant: 16),
            callCard.trailingAnchor.constraint(equalTo: contentView.trailingAnchor, constant: -16),
            callCard.heightAnchor.constraint(equalToConstant: 56),

            callPhoneIcon.leadingAnchor.constraint(equalTo: callCard.leadingAnchor, constant: 16),
            callPhoneIcon.centerYAnchor.constraint(equalTo: callCard.centerYAnchor),
            callPhoneIcon.widthAnchor.constraint(equalToConstant: 26),
            callPhoneIcon.heightAnchor.constraint(equalToConstant: 26),

            callTitleLabel.leadingAnchor.constraint(equalTo: callPhoneIcon.trailingAnchor, constant: 12),
            callTitleLabel.centerYAnchor.constraint(equalTo: callCard.centerYAnchor),
            callTitleLabel.trailingAnchor.constraint(equalTo: callStatusIcon.leadingAnchor, constant: -8),

            callStatusIcon.trailingAnchor.constraint(equalTo: callCard.trailingAnchor, constant: -16),
            callStatusIcon.centerYAnchor.constraint(equalTo: callCard.centerYAnchor),
            callStatusIcon.widthAnchor.constraint(equalToConstant: 26),
            callStatusIcon.heightAnchor.constraint(equalToConstant: 26),
        ])
    }

    private func setupFooter() {
        updatedLabel.font = Font.regular(13.0)
        updatedLabel.textColor = palette.footerText
        updatedLabel.textAlignment = .center
        updatedLabel.translatesAutoresizingMaskIntoConstraints = false
        contentView.addSubview(updatedLabel)

        diagButton.setTitle(aorusL("Запустить диагностику", "Run diagnostics"), for: .normal)
        diagButton.titleLabel?.font = Font.semibold(16.0)
        diagButton.setTitleColor(purple, for: .normal)
        diagButton.backgroundColor = purple.withAlphaComponent(0.15)
        diagButton.layer.cornerRadius = 14
        diagButton.layer.cornerCurve = .continuous
        diagButton.translatesAutoresizingMaskIntoConstraints = false
        diagButton.addTarget(self, action: #selector(diagButtonTapped), for: .touchUpInside)
        contentView.addSubview(diagButton)

        let topConstraint = diagButton.topAnchor.constraint(equalTo: updatedLabel.bottomAnchor, constant: 12)
        let heightConstraint = diagButton.heightAnchor.constraint(equalToConstant: 50)
        diagButtonTopConstraint = topConstraint
        diagButtonHeightConstraint = heightConstraint

        NSLayoutConstraint.activate([
            updatedLabel.topAnchor.constraint(equalTo: callCard.bottomAnchor, constant: 20),
            updatedLabel.leadingAnchor.constraint(equalTo: contentView.leadingAnchor, constant: 24),
            updatedLabel.trailingAnchor.constraint(equalTo: contentView.trailingAnchor, constant: -24),

            topConstraint,
            diagButton.leadingAnchor.constraint(equalTo: contentView.leadingAnchor, constant: 16),
            diagButton.trailingAnchor.constraint(equalTo: contentView.trailingAnchor, constant: -16),
            heightConstraint,
            diagButton.bottomAnchor.constraint(equalTo: contentView.bottomAnchor, constant: -40),
        ])
    }

    // MARK: - Data

    private func loadData() {
        guard let s = UserDefaults.standard.string(forKey: "aorusgram_atunnel_status"),
              let d = s.data(using: .utf8) else { diag = nil; return }
        diag = try? JSONDecoder().decode(ATunnelDiag.self, from: d)
    }

    private func refreshUI(forceRebuild: Bool) {
        loadData()
        let currentServers = diag?.servers ?? []
        let bypassEnabled = AorusConnectionPreferences.shared.bypassEnabled
        let routeMode = AorusHybridRoute.shared.mode
        let probing = diag?.probing ?? false
        let currentError = diag?.lastError
        let needsRebuild = forceRebuild
            || lastRenderedServers != currentServers
            || lastRenderedBypassEnabled != bypassEnabled
            || lastRenderedRouteMode != routeMode
            || lastRenderedProbing != probing
            || lastRenderedError != currentError
        if needsRebuild {
            lastRenderedServers = currentServers
            lastRenderedBypassEnabled = bypassEnabled
            lastRenderedRouteMode = routeMode
            lastRenderedProbing = probing
            lastRenderedError = currentError
            buildServerCards()
        }
        applyData()
    }

    private func requestProbeIfNeeded() {
        guard AorusConnectionPreferences.shared.bypassEnabled else { return }
        guard diag?.probing != true else { return }
        let servers = diag?.servers ?? []
        let now = Date().timeIntervalSince1970
        let staleOrEmpty = servers.isEmpty || servers.contains { server in
            guard let measuredAt = server.measuredAt else { return true }
            return now - measuredAt > aorusLatencyTTL
        }
        guard staleOrEmpty else { return }
        NotificationCenter.default.post(
            name: NSNotification.Name("aorusgram_request_probe"),
            object: nil,
            userInfo: ["manual": false]
        )
    }

    private func buildServerCards() {
        serverCardsStack.arrangedSubviews.forEach { $0.removeFromSuperview() }
        serverCardViews.removeAll()
        let bypassEnabled = AorusConnectionPreferences.shared.bypassEnabled
        guard bypassEnabled else {
            let card = makeStatusCard(
                iconName: "shield.slash.fill",
                iconColor: palette.inactive,
                showSpinner: false,
                title: aorusL("Технология ATunnel выключена", "ATunnel Technology is disabled"),
                subtitle: aorusL("Включите её в настройках соединения.", "Enable it in Connection Settings.")
            )
            serverCardsStack.addArrangedSubview(card)
            serverCardViews.append(card)
            return
        }
        let servers = diag?.servers ?? []
        if servers.isEmpty {
            let routeMode = AorusHybridRoute.shared.mode
            let isLoading = (diag?.probing == true) || routeMode == .escalating || routeMode == .unknown
            let card: UIView
            if isLoading {
                card = makeStatusCard(
                    iconName: nil,
                    iconColor: purple,
                    showSpinner: true,
                    title: aorusL("Получение серверов…", "Fetching servers…"),
                    subtitle: aorusL("Данные ещё не получены. Подождите немного.", "Data not yet available. Wait a moment.")
                )
            } else {
                card = makeStatusCard(
                    iconName: "exclamationmark.triangle.fill",
                    iconColor: .systemOrange,
                    showSpinner: false,
                    title: aorusL("Серверы не загружены", "Servers not loaded"),
                    subtitle: aorusL("Проверьте интернет или запустите диагностику.", "Check your internet or run diagnostics.")
                )
            }
            serverCardsStack.addArrangedSubview(card)
            serverCardViews.append(card)
            return
        }
        for server in servers {
            let card = makeServerCard(for: server)
            serverCardsStack.addArrangedSubview(card)
            serverCardViews.append(card)
        }
    }

    private func makeStatusCard(
        iconName: String?,
        iconColor: UIColor,
        showSpinner: Bool,
        title: String,
        subtitle: String
    ) -> UIView {
        let card = UIView()
        card.backgroundColor = palette.card
        card.layer.cornerRadius = 16
        card.layer.cornerCurve = .continuous

        let leadingContainer = UIView()
        leadingContainer.backgroundColor = .clear
        leadingContainer.translatesAutoresizingMaskIntoConstraints = false
        card.addSubview(leadingContainer)

        if showSpinner {
            let spinner = ATunnelOrbitSpinnerView(accentColor: iconColor)
            spinner.translatesAutoresizingMaskIntoConstraints = false
            leadingContainer.addSubview(spinner)
            NSLayoutConstraint.activate([
                spinner.centerXAnchor.constraint(equalTo: leadingContainer.centerXAnchor),
                spinner.centerYAnchor.constraint(equalTo: leadingContainer.centerYAnchor),
                spinner.widthAnchor.constraint(equalToConstant: 30),
                spinner.heightAnchor.constraint(equalToConstant: 30),
            ])
        } else if let iconName {
            let cfg = UIImage.SymbolConfiguration(pointSize: 22, weight: .semibold)
            let icon = UIImageView(image: UIImage(systemName: iconName, withConfiguration: cfg))
            icon.tintColor = iconColor
            icon.contentMode = .scaleAspectFit
            icon.translatesAutoresizingMaskIntoConstraints = false
            leadingContainer.addSubview(icon)
            NSLayoutConstraint.activate([
                icon.centerXAnchor.constraint(equalTo: leadingContainer.centerXAnchor),
                icon.centerYAnchor.constraint(equalTo: leadingContainer.centerYAnchor),
                icon.widthAnchor.constraint(equalToConstant: 26),
                icon.heightAnchor.constraint(equalToConstant: 26),
            ])
        }

        let titleLbl = UILabel()
        titleLbl.text = title
        titleLbl.font = Font.semibold(15.0)
        titleLbl.textColor = palette.primaryText
        titleLbl.numberOfLines = 2
        titleLbl.translatesAutoresizingMaskIntoConstraints = false
        card.addSubview(titleLbl)

        let subtitleLbl = UILabel()
        subtitleLbl.text = subtitle
        subtitleLbl.font = Font.regular(13.0)
        subtitleLbl.textColor = palette.detailText
        subtitleLbl.numberOfLines = 3
        subtitleLbl.translatesAutoresizingMaskIntoConstraints = false
        card.addSubview(subtitleLbl)

        NSLayoutConstraint.activate([
            leadingContainer.leadingAnchor.constraint(equalTo: card.leadingAnchor, constant: 16),
            leadingContainer.centerYAnchor.constraint(equalTo: card.centerYAnchor),
            leadingContainer.widthAnchor.constraint(equalToConstant: 32),
            leadingContainer.heightAnchor.constraint(equalToConstant: 32),

            titleLbl.topAnchor.constraint(equalTo: card.topAnchor, constant: 16),
            titleLbl.leadingAnchor.constraint(equalTo: leadingContainer.trailingAnchor, constant: 12),
            titleLbl.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: -16),

            subtitleLbl.topAnchor.constraint(equalTo: titleLbl.bottomAnchor, constant: 4),
            subtitleLbl.leadingAnchor.constraint(equalTo: titleLbl.leadingAnchor),
            subtitleLbl.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: -16),
            subtitleLbl.bottomAnchor.constraint(equalTo: card.bottomAnchor, constant: -16),
        ])

        return card
    }

    private func applyData() {
        applyCallCard()
        applyUpdatedLabel()
        applyDiagButton()
    }

    private func applyCallCard() {
        let on = (diag?.callTunnel == true)
            || (AorusConnectionPreferences.shared.bypassEnabled
                && AorusHybridRoute.shared.mode == .tunnel
                && AorusLocalSOCKS.port != nil)
        let cfg = UIImage.SymbolConfiguration(pointSize: 22, weight: .medium)
        if on {
            callPhoneIcon.tintColor = purple
            callStatusIcon.image = UIImage(systemName: "checkmark.circle.fill", withConfiguration: cfg)
            callStatusIcon.tintColor = UIColor(red: 0.20, green: 0.78, blue: 0.35, alpha: 1)
        } else {
            callPhoneIcon.tintColor = palette.inactive
            callStatusIcon.image = UIImage(systemName: "minus.circle", withConfiguration: cfg)
            callStatusIcon.tintColor = palette.inactive
        }
    }

    private func applyUpdatedLabel() {
        guard let d = diag, d.updatedAt > 0 else {
            updatedLabel.text = aorusL("Обновлено: —", "Updated: —")
            return
        }
        let e = max(0, Date().timeIntervalSince1970 - d.updatedAt)
        let t: String
        if e < 10       { t = aorusL("только что", "just now") }
        else if e < 60  { t = aorusL("%@с назад", "%@s ago").replacingOccurrences(of: "%@", with: "\(Int(e))") }
        else            { t = aorusL("%@м назад", "%@m ago").replacingOccurrences(of: "%@", with: "\(Int(e/60))") }
        updatedLabel.text = (aorusL("Обновлено: ", "Updated: ")) + t
    }

    private func applyDiagButton() {
        let bypassEnabled = AorusConnectionPreferences.shared.bypassEnabled
        let routeMode = AorusHybridRoute.shared.mode
        let probing = (diag?.probing == true) || routeMode == .escalating || routeMode == .unknown
        let isConnected = routeMode == .tunnel && AorusLocalSOCKS.port != nil
        let showButton = bypassEnabled && !probing && !isConnected
        let wasHidden = diagButton.isHidden
        diagButton.isHidden = !showButton
        diagButtonTopConstraint?.constant = showButton ? 12 : 0
        diagButtonHeightConstraint?.constant = showButton ? 50 : 0
        guard showButton else {
            diagButton.isEnabled = false
            return
        }
        let title = aorusL("Запустить диагностику", "Run diagnostics")
        if diagButton.title(for: .normal) != title {
            diagButton.setTitle(title, for: .normal)
        }
        let coolingDown = Date().timeIntervalSince1970 < diagCooldownUntil
        let busy = coolingDown || presentedViewController != nil
        diagButton.isEnabled = !busy
        let targetAlpha: CGFloat = busy ? 0.52 : 1.0
        if wasHidden {
            diagButton.alpha = 0
            UIView.animate(withDuration: 0.35) { self.diagButton.alpha = targetAlpha }
        } else {
            diagButton.alpha = targetAlpha
        }
    }

    private func startDiagCooldown(_ seconds: TimeInterval) {
        diagCooldownUntil = Date().timeIntervalSince1970 + seconds
        diagCooldownTimer?.invalidate()
        diagCooldownTimer = Foundation.Timer.scheduledTimer(withTimeInterval: seconds + 0.1, repeats: false) { [weak self] _ in
            self?.diagCooldownTimer = nil
            self?.applyDiagButton()
        }
    }

    // MARK: - Server card

    private func makeServerCard(for server: ATunnelServerEntry) -> UIView {
        let card = UIView()
        card.backgroundColor = palette.card
        card.layer.cornerRadius = 16
        card.layer.cornerCurve = .continuous

        let destination = ATunnelDestination(server)
        let flag = FlagView(regionCode: destination.code, palette: palette)
        flag.isAccessibilityElement = false
        flag.translatesAutoresizingMaskIntoConstraints = false

        // Region full name
        let regionLabel = UILabel()
        regionLabel.text = destination.name
        regionLabel.numberOfLines = 2
        regionLabel.adjustsFontSizeToFitWidth = true
        regionLabel.minimumScaleFactor = 0.8
        regionLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        regionLabel.font = Font.semibold(16.0)
        regionLabel.textColor = palette.primaryText
        regionLabel.translatesAutoresizingMaskIntoConstraints = false

        // Status badge
        let badge = makeBadge(for: server)
        badge.translatesAutoresizingMaskIntoConstraints = false

        // Flow
        let flow = ATunnelFlowView(palette: palette)
        flow.state = server.available ? .active : .down
        flow.translatesAutoresizingMaskIntoConstraints = false

        // Detail
        let detail = UILabel()
        detail.font = Font.regular(13.0)
        detail.translatesAutoresizingMaskIntoConstraints = false
        // A reading older than its TTL describes a network the phone may have left. Showing
        // it next to a live indicator would present a stale number as current, so the card
        // says it is measuring instead of inventing one.
        let latencyIsFresh: Bool = {
            guard let measuredAt = server.measuredAt else { return server.latencyMs != nil }
            return Date().timeIntervalSince1970 - measuredAt <= aorusLatencyTTL
        }()
        if server.available, let lat = server.latencyMs, latencyIsFresh {
            detail.textColor = palette.detailText
            let ms  = aorusL("мс", "ms")
            let jw  = aorusL("джиттер", "jitter")
            let jit = Int(server.jitterMs ?? 0)
            detail.text = "⚡ \(Int(lat)) \(ms) · \(jw) \(jit) \(ms)"
        } else if server.available {
            detail.textColor = palette.detailText
            detail.text = aorusL("Проверка…", "Checking…")
        } else {
            detail.textColor = .systemRed
            detail.text = aorusL("Сервер недоступен", "Server unavailable")
        }

        [flag, regionLabel, badge, flow, detail].forEach { card.addSubview($0) }

        NSLayoutConstraint.activate([
            card.heightAnchor.constraint(equalToConstant: 148),

            flag.leadingAnchor.constraint(equalTo: card.leadingAnchor, constant: 16),
            flag.topAnchor.constraint(equalTo: card.topAnchor, constant: 18),
            flag.widthAnchor.constraint(equalToConstant: 28),
            flag.heightAnchor.constraint(equalToConstant: 20),

            regionLabel.centerYAnchor.constraint(equalTo: flag.centerYAnchor),
            regionLabel.leadingAnchor.constraint(equalTo: flag.trailingAnchor, constant: 10),
            regionLabel.trailingAnchor.constraint(lessThanOrEqualTo: badge.leadingAnchor, constant: -8),

            badge.centerYAnchor.constraint(equalTo: flag.centerYAnchor),
            badge.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: -16),

            flow.topAnchor.constraint(equalTo: flag.bottomAnchor, constant: 12),
            flow.leadingAnchor.constraint(equalTo: card.leadingAnchor, constant: 16),
            flow.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: -16),
            flow.heightAnchor.constraint(equalToConstant: 52),

            detail.topAnchor.constraint(equalTo: flow.bottomAnchor, constant: 6),
            detail.leadingAnchor.constraint(equalTo: card.leadingAnchor, constant: 16),
            detail.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: -16),
        ])

        return card
    }

    private func makeBadge(for server: ATunnelServerEntry) -> UIView {
        let dot = UIView()
        dot.layer.cornerRadius = 4
        dot.translatesAutoresizingMaskIntoConstraints = false

        let label = UILabel()
        label.font = Font.semibold(11.0)
        label.translatesAutoresizingMaskIntoConstraints = false

        if server.active {
            dot.backgroundColor = UIColor(red: 0.20, green: 0.78, blue: 0.35, alpha: 1)
            label.text = aorusL("АКТИВЕН", "ACTIVE")
            label.textColor = UIColor(red: 0.20, green: 0.78, blue: 0.35, alpha: 1)
        } else if !server.available {
            dot.backgroundColor = .systemRed
            label.text = aorusL("НЕДОСТУПЕН", "DOWN")
            label.textColor = .systemRed
        } else {
            dot.backgroundColor = purple
            label.text = aorusL("ДОСТУПЕН", "READY")
            label.textColor = purple
        }

        let container = UIView()
        container.addSubview(dot); container.addSubview(label)
        NSLayoutConstraint.activate([
            dot.widthAnchor.constraint(equalToConstant: 8),
            dot.heightAnchor.constraint(equalToConstant: 8),
            dot.leadingAnchor.constraint(equalTo: container.leadingAnchor),
            dot.centerYAnchor.constraint(equalTo: container.centerYAnchor),
            label.leadingAnchor.constraint(equalTo: dot.trailingAnchor, constant: 5),
            label.trailingAnchor.constraint(equalTo: container.trailingAnchor),
            label.topAnchor.constraint(equalTo: container.topAnchor),
            label.bottomAnchor.constraint(equalTo: container.bottomAnchor),
        ])
        return container
    }

    // MARK: - Timer

    private func startRefreshTimer() {
        stopRefreshTimer()
        refreshTimer = Foundation.Timer.scheduledTimer(withTimeInterval: 3.0, repeats: true) { [weak self] _ in
            self?.refreshUI(forceRebuild: false)
        }
    }

    private func stopRefreshTimer() { refreshTimer?.invalidate(); refreshTimer = nil }

    // MARK: - Actions

    @objc private func diagButtonTapped() {
        guard presentedViewController == nil,
              Date().timeIntervalSince1970 >= diagCooldownUntil,
              diag?.probing != true else {
            return
        }
        diagButton.isEnabled = false
        diagButton.alpha = 0.52
        let vc = ATunnelDiagnosticsViewController(theme: theme, isRu: isRu)
        vc.onDismiss = { [weak self] in
            guard let self else { return }
            self.loadData()
            let servers = self.diag?.servers ?? []
            let hasReachable = servers.contains(where: { $0.available })
            self.startDiagCooldown(hasReachable ? 5.0 : 15.0)
            self.refreshUI(forceRebuild: true)
        }
        if let sheet = vc.sheetPresentationController {
            if #available(iOS 16.0, *) {
                let presenterWidth = self.view.bounds.width > 0 ? self.view.bounds.width : 390
                let fitDetent = UISheetPresentationController.Detent.custom(
                    identifier: UISheetPresentationController.Detent.Identifier("aorusDiagnosticsFit")
                ) { [weak vc] context in
                    let viewWidth = vc?.view.bounds.width ?? 0
                    let targetWidth = viewWidth > 0 ? viewWidth : presenterWidth
                    let preferred = vc?.preferredSheetHeight(forWidth: targetWidth) ?? 508
                    return min(preferred, context.maximumDetentValue * 0.88)
                }
                sheet.detents = [fitDetent]
            } else {
                sheet.detents = [.medium()]
            }
            sheet.prefersGrabberVisible = true
            sheet.prefersScrollingExpandsWhenScrolledToEdge = false
            sheet.prefersEdgeAttachedInCompactHeight = true
            sheet.preferredCornerRadius = 28
        }
        present(vc, animated: true)
    }
}

// MARK: - ATunnelDiagnosticsViewController

private final class ATunnelDiagnosticsViewController: UIViewController {

    var onDismiss: (() -> Void)?

    private var theme: PresentationTheme
    private var palette: ATunnelPalette
    private var themeSubscription: AorusLiveThemeSubscription?
    private let isRu:  Bool
    private let purple = AorusMaxInterface.isEnabled ? AorusMaxInterface.accent : UIColor(red: 0.48, green: 0.40, blue: 0.97, alpha: 1.0)

    private lazy var diagnosticsBanner = ATunnelDiagnosticsBannerView(
        title: aorusL("Диагностика", "Diagnostics"),
        palette: palette
    )
    private let stepsStack   = UIStackView()
    private let resultCard   = UIView()
    private let resultIcon   = UIImageView()
    private let resultTitle  = UILabel()
    private let resultBody   = UILabel()
    private let closeButton  = UIButton(type: .system)

    private var stepRows: [DiagStepRow] = []

    private var pollTimer: Foundation.Timer?
    private var snapshotActiveRegion: String?
    private var snapshotUpdatedAt: Double = 0
    private var pollElapsed: TimeInterval = 0
    private let pollInterval: TimeInterval = 0.4
    private let pollTimeout:  TimeInterval = 12.0
    private var didStartDiagnostics = false
    private var didNotifyDismiss = false

    private let kStepAnalyze = 0
    private let kStepScan    = 1
    private let kStepSelect  = 2
    private let kStepApply   = 3

    init(theme: PresentationTheme, isRu: Bool) {
        self.theme = theme; self.palette = ATunnelPalette(theme: theme); self.isRu = isRu
        super.init(nibName: nil, bundle: nil)
        modalPresentationStyle = .pageSheet
        themeSubscription = AorusLiveTheme.follow({ [weak self] in self?.theme }, { [weak self] presentationData in
            guard let self else { return }
            self.theme = presentationData.theme
            self.palette = ATunnelPalette(theme: presentationData.theme)
            guard self.isViewLoaded else { return }
            self.view.backgroundColor = self.palette.background
            self.overrideUserInterfaceStyle = self.palette.interfaceStyle
            self.diagnosticsBanner.update(palette: self.palette)
            for row in self.stepRows {
                row.update(palette: self.palette)
            }
            self.resultCard.backgroundColor = self.palette.card
            self.resultTitle.textColor = self.palette.primaryText
            self.resultBody.textColor = self.palette.detailText
        })
    }
    required init?(coder: NSCoder) { fatalError() }

    deinit { pollTimer?.invalidate() }

    override func viewDidLoad() { super.viewDidLoad(); setupUI() }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        guard !didStartDiagnostics else { return }
        didStartDiagnostics = true
        runDiagnostics()
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        pollTimer?.invalidate()
    }

    override func viewDidDisappear(_ animated: Bool) {
        super.viewDidDisappear(animated)
        if isBeingDismissed {
            notifyDismissOnce()
        }
    }

    func preferredSheetHeight(forWidth width: CGFloat) -> CGFloat {
        loadViewIfNeeded()
        let contentWidth = max(280, width - 40)
        let cardFit = resultCard.systemLayoutSizeFitting(
            CGSize(width: contentWidth, height: UIView.layoutFittingCompressedSize.height),
            withHorizontalFittingPriority: .required,
            verticalFittingPriority: .fittingSizeLevel
        ).height
        let cardHeight = max(84, ceil(cardFit))
        // Top inset (10) + banner (94) + gap (8) + 4 steps (4 * 54 = 216)
        // + gap (16) + resultCard + gap (14) + closeButton (50) + bottom breathing room (16).
        return 10 + 94 + 8 + (4 * 54) + 16 + cardHeight + 14 + 50 + 16
    }

    private func notifyDismissOnce() {
        guard !didNotifyDismiss else { return }
        didNotifyDismiss = true
        onDismiss?()
    }

    private func setupUI() {
        view.backgroundColor = palette.background
        view.clipsToBounds = true
        overrideUserInterfaceStyle = palette.interfaceStyle

        diagnosticsBanner.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(diagnosticsBanner)

        stepsStack.axis = .vertical; stepsStack.spacing = 0
        stepsStack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stepsStack)

        let defs: [(String, String)] = [
            (aorusL("Анализ текущего состояния", "Analysing current state"),    "magnifyingglass"),
            (aorusL("Сканирование серверов", "Scanning servers"),           "antenna.radiowaves.left.and.right"),
            (aorusL("Выбор оптимального маршрута", "Selecting optimal route"),    "arrow.triangle.branch"),
            (aorusL("Применение настроек", "Applying configuration"),    "checkmark.shield"),
        ]
        for d in defs {
            let row = DiagStepRow(title: d.0, sfSymbol: d.1, accentColor: purple, palette: palette)
            stepRows.append(row); stepsStack.addArrangedSubview(row)
        }

        resultCard.backgroundColor = palette.card
        resultCard.layer.cornerRadius = 16; resultCard.layer.cornerCurve = .continuous
        resultCard.alpha = 0
        resultCard.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(resultCard)

        resultIcon.contentMode = .scaleAspectFit
        resultIcon.translatesAutoresizingMaskIntoConstraints = false
        resultCard.addSubview(resultIcon)

        resultTitle.font = Font.semibold(16.0)
        resultTitle.textColor = palette.primaryText; resultTitle.numberOfLines = 2
        resultTitle.translatesAutoresizingMaskIntoConstraints = false
        resultCard.addSubview(resultTitle)

        resultBody.font = Font.regular(13.0)
        resultBody.textColor = palette.detailText; resultBody.numberOfLines = 4
        resultBody.translatesAutoresizingMaskIntoConstraints = false
        resultCard.addSubview(resultBody)

        closeButton.setTitle(aorusL("Закрыть", "Close"), for: .normal)
        closeButton.titleLabel?.font = Font.semibold(17.0)
        closeButton.setTitleColor(purple, for: .normal)
        closeButton.backgroundColor = purple.withAlphaComponent(0.15)
        closeButton.layer.cornerRadius = 14; closeButton.layer.cornerCurve = .continuous
        closeButton.alpha = 0
        closeButton.translatesAutoresizingMaskIntoConstraints = false
        closeButton.addTarget(self, action: #selector(closeTapped), for: .touchUpInside)
        view.addSubview(closeButton)

        NSLayoutConstraint.activate([
            diagnosticsBanner.topAnchor.constraint(equalTo: view.topAnchor, constant: 10),
            diagnosticsBanner.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            diagnosticsBanner.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            diagnosticsBanner.heightAnchor.constraint(equalToConstant: 94),

            stepsStack.topAnchor.constraint(equalTo: diagnosticsBanner.bottomAnchor, constant: 8),
            stepsStack.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 20),
            stepsStack.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -20),

            resultCard.topAnchor.constraint(equalTo: stepsStack.bottomAnchor, constant: 16),
            resultCard.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 20),
            resultCard.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -20),
            resultCard.heightAnchor.constraint(greaterThanOrEqualToConstant: 84),

            resultIcon.leadingAnchor.constraint(equalTo: resultCard.leadingAnchor, constant: 16),
            resultIcon.centerYAnchor.constraint(equalTo: resultCard.centerYAnchor),
            resultIcon.widthAnchor.constraint(equalToConstant: 36),
            resultIcon.heightAnchor.constraint(equalToConstant: 36),

            resultTitle.topAnchor.constraint(equalTo: resultCard.topAnchor, constant: 14),
            resultTitle.leadingAnchor.constraint(equalTo: resultIcon.trailingAnchor, constant: 14),
            resultTitle.trailingAnchor.constraint(equalTo: resultCard.trailingAnchor, constant: -16),

            resultBody.topAnchor.constraint(equalTo: resultTitle.bottomAnchor, constant: 4),
            resultBody.leadingAnchor.constraint(equalTo: resultIcon.trailingAnchor, constant: 14),
            resultBody.trailingAnchor.constraint(equalTo: resultCard.trailingAnchor, constant: -16),
            resultBody.bottomAnchor.constraint(equalTo: resultCard.bottomAnchor, constant: -14),

            closeButton.topAnchor.constraint(equalTo: resultCard.bottomAnchor, constant: 14),
            closeButton.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 20),
            closeButton.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -20),
            closeButton.heightAnchor.constraint(equalToConstant: 50),
        ])
    }

    private func runDiagnostics() {
        diagnosticsBanner.setCompleted(false)
        snapshotActiveRegion = currentActiveRegion()
        snapshotUpdatedAt    = currentUpdatedAt()
        stepRows[kStepAnalyze].setState(.running)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in
            guard let self = self else { return }
            let hasInitialServers = !(self.parsedDiag()?.servers.isEmpty ?? true)
            self.stepRows[self.kStepAnalyze].setState(hasInitialServers ? .ok : .warn)
            self.stepRows[self.kStepScan].setState(.running)
            NotificationCenter.default.post(
                name: NSNotification.Name("aorusgram_request_probe"),
                object: nil,
                userInfo: ["manual": true]
            )
            self.startPolling()
        }
    }

    private func startPolling() {
        pollElapsed = 0
        pollTimer?.invalidate()
        pollTimer = Foundation.Timer.scheduledTimer(withTimeInterval: pollInterval, repeats: true) { [weak self] _ in
            self?.pollTick()
        }
    }

    private func pollTick() {
        pollElapsed += pollInterval
        let current = parsedDiag()
        let isStillProbing = current?.probing == true
        let newAt = current?.updatedAt ?? 0
        // Wait for the probe to actually finish rather than exiting on an intermediate
        // provisional write while probing is still in flight.
        if !isStillProbing && newAt > snapshotUpdatedAt + 0.1 && pollElapsed >= 0.8 {
            pollTimer?.invalidate()
            pollTimer = nil
            onProbeFinished()
            return
        }
        if pollElapsed >= max(pollTimeout, 15.0) {
            pollTimer?.invalidate()
            pollTimer = nil
            onProbeFinished()
        }
    }

    private func onProbeFinished() {
        let diagNow = parsedDiag()
        let hasServers = !(diagNow?.servers.isEmpty ?? true)
        stepRows[kStepScan].setState(hasServers ? .ok : .fail)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { [weak self] in
            guard let self = self else { return }
            self.stepRows[self.kStepSelect].setState(.running)
            let newActive = self.currentActiveRegion()
            let serversDown = self.currentServersDown()
            let tunnelBlocked = self.currentTunnelBlocked()
            let connectionFailed = serversDown || tunnelBlocked
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.45) { [weak self] in
                guard let self = self else { return }
                self.stepRows[self.kStepSelect].setState(serversDown ? .fail : .ok)
                self.stepRows[self.kStepApply].setState(.running)
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { [weak self] in
                    guard let self = self else { return }
                    self.stepRows[self.kStepApply].setState(connectionFailed ? .fail : .ok)
                    self.showResult(
                        prev: self.snapshotActiveRegion,
                        new: newActive,
                        serversDown: serversDown,
                        tunnelBlocked: tunnelBlocked
                    )
                }
            }
        }
    }

    private func showResult(prev: String?, new: String?, serversDown: Bool, tunnelBlocked: Bool) {
        diagnosticsBanner.setCompleted(!serversDown && !tunnelBlocked && new != nil)
        let cfg = UIImage.SymbolConfiguration(pointSize: 28, weight: .semibold)
        if tunnelBlocked {
            resultIcon.image = UIImage(systemName: "lock.slash.fill", withConfiguration: cfg)
            resultIcon.tintColor = .systemRed
            resultTitle.text = aorusL("Туннель не подключён", "Tunnel is not connected")
            resultBody.text = aorusL(
                "Сервер отвечает, но защищённый маршрут не установлен.",
                "The server responds, but the protected route is not established."
            )
        } else if serversDown {
            resultIcon.image = UIImage(systemName: "wifi.slash", withConfiguration: cfg)
            resultIcon.tintColor = .systemRed
            resultTitle.text = aorusL("Серверы недоступны", "Servers unreachable")
            resultBody.text  = aorusL("Нет ответа ни от одного сервера. Проверьте интернет.", "No server responded. Check your internet.")
        } else if let n = new, n != prev, let p = prev {
            resultIcon.image = UIImage(systemName: "arrow.triangle.2.circlepath", withConfiguration: cfg)
            resultIcon.tintColor = UIColor(red: 0.20, green: 0.78, blue: 0.35, alpha: 1)
            resultTitle.text = aorusL("Маршрут переключён", "Route switched")
            resultBody.text  = "\(p) → \(n)\n" + (aorusL("Активный сервер обновлён автоматически.", "Active server updated automatically."))
        } else if let active = new {
            resultIcon.image = UIImage(systemName: "checkmark.shield.fill", withConfiguration: cfg)
            resultIcon.tintColor = purple
            resultTitle.text = aorusL("Соединение в норме", "Connection is healthy")
            resultBody.text  = (aorusL("Активен: ", "Active: ")) + active + (aorusL(". Маршрутизация оптимальна.", ". Routing is optimal."))
        } else {
            resultIcon.image = UIImage(systemName: "exclamationmark.triangle.fill", withConfiguration: cfg)
            resultIcon.tintColor = .systemOrange
            resultTitle.text = aorusL("Нет данных", "No data")
            resultBody.text  = aorusL("Данные ещё не получены. Подождите немного.", "Data not yet available. Wait a moment.")
        }
        view.layoutIfNeeded()
        if #available(iOS 16.0, *), let sheet = sheetPresentationController {
            sheet.animateChanges {
                sheet.invalidateDetents()
            }
        }
        UIView.animate(withDuration: 0.4) { self.resultCard.alpha = 1; self.closeButton.alpha = 1 }
    }

    private func parsedDiag() -> ATunnelDiag? {
        guard let s = UserDefaults.standard.string(forKey: "aorusgram_atunnel_status"),
              let d = s.data(using: .utf8) else { return nil }
        return try? JSONDecoder().decode(ATunnelDiag.self, from: d)
    }

    private func currentActiveRegion() -> String? {
        guard let servers = parsedDiag()?.servers else { return nil }
        if let active = servers.first(where: { $0.active }) {
            return ATunnelDestination(active).name
        }
        if AorusLocalSOCKS.port != nil, let available = servers.first(where: { $0.available }) {
            return ATunnelDestination(available).name
        }
        return nil
    }

    private func currentUpdatedAt() -> Double { parsedDiag()?.updatedAt ?? 0 }

    private func currentServersDown() -> Bool {
        guard let servers = parsedDiag()?.servers, !servers.isEmpty else {
            return true
        }
        return !servers.contains(where: { $0.available })
    }

    private func currentTunnelBlocked() -> Bool {
        let state = processBoundTunnelState()
        if state.required && !state.ready {
            return true
        }
        // If servers responded to TCP probes but no local SOCKS inbound is serving yet,
        // the protected REALITY route is not established.
        let hasAvailable = parsedDiag()?.servers.contains(where: { $0.available }) ?? false
        return hasAvailable && !state.ready
    }

    private func processBoundTunnelState() -> ATunnelProcessBoundState {
        guard let store = UserDefaults(suiteName: "ng.session.store") else {
            return ATunnelProcessBoundState(required: false, ready: false)
        }
        let currentPID = ProcessInfo.processInfo.processIdentifier
        let requirement = store.dictionary(forKey: "b4f013e2-54e9-4e4d-b2e1-30edc1e5b7ca")
        let requirementPID = (requirement?["pid"] as? NSNumber)?.int32Value
        let required = requirementPID == currentPID
            && (requirement?["launch"] as? String) == AorusLocalSOCKS.launchID
            && (requirement?["required"] as? NSNumber)?.boolValue == true
        let ready = AorusLocalSOCKS.port != nil
        return ATunnelProcessBoundState(required: required, ready: ready)
    }

    @objc private func closeTapped() {
        closeButton.isEnabled = false
        dismiss(animated: true) { [weak self] in self?.notifyDismissOnce() }
    }
}

// MARK: - DiagStepRow

private final class DiagStepRow: UIView {

    enum State { case idle, running, ok, warn, fail }

    private let iconBg    = UIView()
    private let iconView  = UIImageView()
    private let titleLbl  = UILabel()
    private let indicator = UIActivityIndicatorView(style: .medium)
    private let stateIcon = UIImageView()
    private let sep = UIView()

    /// The row in another theme, in whatever state the check it stands for is in.
    func update(palette: ATunnelPalette) {
        titleLbl.textColor = palette.primaryText
        sep.backgroundColor = palette.separator
    }

    init(title: String, sfSymbol: String, accentColor: UIColor, palette: ATunnelPalette) {
        super.init(frame: .zero)

        iconBg.backgroundColor = accentColor.withAlphaComponent(0.15)
        iconBg.layer.cornerRadius = 10
        iconBg.translatesAutoresizingMaskIntoConstraints = false
        addSubview(iconBg)

        let cfg = UIImage.SymbolConfiguration(pointSize: 15, weight: .medium)
        iconView.image = UIImage(systemName: sfSymbol, withConfiguration: cfg)
        iconView.tintColor = accentColor
        iconView.contentMode = .scaleAspectFit
        iconView.translatesAutoresizingMaskIntoConstraints = false
        iconBg.addSubview(iconView)

        titleLbl.text = title
        titleLbl.font = Font.medium(15.0)
        titleLbl.textColor = palette.primaryText
        titleLbl.translatesAutoresizingMaskIntoConstraints = false
        addSubview(titleLbl)

        indicator.color = accentColor
        indicator.hidesWhenStopped = true
        indicator.translatesAutoresizingMaskIntoConstraints = false
        addSubview(indicator)

        stateIcon.contentMode = .scaleAspectFit
        stateIcon.alpha = 0
        stateIcon.translatesAutoresizingMaskIntoConstraints = false
        addSubview(stateIcon)

        sep.backgroundColor = palette.separator
        sep.translatesAutoresizingMaskIntoConstraints = false
        addSubview(sep)

        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalToConstant: 54),

            iconBg.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 4),
            iconBg.centerYAnchor.constraint(equalTo: centerYAnchor),
            iconBg.widthAnchor.constraint(equalToConstant: 40),
            iconBg.heightAnchor.constraint(equalToConstant: 40),

            iconView.centerXAnchor.constraint(equalTo: iconBg.centerXAnchor),
            iconView.centerYAnchor.constraint(equalTo: iconBg.centerYAnchor),
            iconView.widthAnchor.constraint(equalToConstant: 20),
            iconView.heightAnchor.constraint(equalToConstant: 20),

            titleLbl.leadingAnchor.constraint(equalTo: iconBg.trailingAnchor, constant: 14),
            titleLbl.centerYAnchor.constraint(equalTo: centerYAnchor),
            titleLbl.trailingAnchor.constraint(equalTo: indicator.leadingAnchor, constant: -8),

            indicator.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -4),
            indicator.centerYAnchor.constraint(equalTo: centerYAnchor),
            indicator.widthAnchor.constraint(equalToConstant: 24),
            indicator.heightAnchor.constraint(equalToConstant: 24),

            stateIcon.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -4),
            stateIcon.centerYAnchor.constraint(equalTo: centerYAnchor),
            stateIcon.widthAnchor.constraint(equalToConstant: 24),
            stateIcon.heightAnchor.constraint(equalToConstant: 24),

            sep.leadingAnchor.constraint(equalTo: iconBg.leadingAnchor),
            sep.trailingAnchor.constraint(equalTo: trailingAnchor),
            sep.bottomAnchor.constraint(equalTo: bottomAnchor),
            sep.heightAnchor.constraint(equalToConstant: 0.5),
        ])
        setState(.idle)
    }
    required init?(coder: NSCoder) { fatalError() }

    func setState(_ state: State) {
        let cfg = UIImage.SymbolConfiguration(pointSize: 18, weight: .semibold)
        switch state {
        case .idle:    indicator.stopAnimating(); stateIcon.alpha = 0
        case .running: indicator.startAnimating(); stateIcon.alpha = 0
        case .ok:
            indicator.stopAnimating()
            stateIcon.image = UIImage(systemName: "checkmark.circle.fill", withConfiguration: cfg)
            stateIcon.tintColor = UIColor(red: 0.20, green: 0.78, blue: 0.35, alpha: 1)
            UIView.animate(withDuration: 0.25) { self.stateIcon.alpha = 1 }
        case .warn:
            indicator.stopAnimating()
            stateIcon.image = UIImage(systemName: "exclamationmark.circle.fill", withConfiguration: cfg)
            stateIcon.tintColor = .systemOrange
            UIView.animate(withDuration: 0.25) { self.stateIcon.alpha = 1 }
        case .fail:
            indicator.stopAnimating()
            stateIcon.image = UIImage(systemName: "xmark.circle.fill", withConfiguration: cfg)
            stateIcon.tintColor = .systemRed
            UIView.animate(withDuration: 0.25) { self.stateIcon.alpha = 1 }
        }
    }
}

// MARK: - ATunnelOrbitSpinnerView

/// Sleek dual-orbit loading icon for server provisioning with zero background fill.
/// Uses pure CoreAnimation (no DisplayLink) and restarts cleanly across window/app lifecycle transitions.
private final class ATunnelOrbitSpinnerView: UIView {
    private let trackLayer = CAShapeLayer()
    private let outerArcLayer = CAShapeLayer()
    private let innerArcLayer = CAShapeLayer()
    private let coreDotLayer = CAShapeLayer()
    private var foregroundObserver: NSObjectProtocol?

    init(accentColor: UIColor) {
        super.init(frame: .zero)
        isUserInteractionEnabled = false
        backgroundColor = .clear

        trackLayer.fillColor = UIColor.clear.cgColor
        trackLayer.strokeColor = accentColor.withAlphaComponent(0.18).cgColor
        trackLayer.lineWidth = 1.75
        layer.addSublayer(trackLayer)

        outerArcLayer.fillColor = UIColor.clear.cgColor
        outerArcLayer.strokeColor = accentColor.cgColor
        outerArcLayer.lineWidth = 2.6
        outerArcLayer.lineCap = .round
        layer.addSublayer(outerArcLayer)

        innerArcLayer.fillColor = UIColor.clear.cgColor
        innerArcLayer.strokeColor = accentColor.withAlphaComponent(0.62).cgColor
        innerArcLayer.lineWidth = 2.0
        innerArcLayer.lineCap = .round
        layer.addSublayer(innerArcLayer)

        coreDotLayer.fillColor = accentColor.cgColor
        layer.addSublayer(coreDotLayer)

        foregroundObserver = NotificationCenter.default.addObserver(
            forName: UIApplication.willEnterForegroundNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            self?.syncAnimations()
        }
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    deinit {
        if let foregroundObserver {
            NotificationCenter.default.removeObserver(foregroundObserver)
        }
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        guard bounds.width > 0, bounds.height > 0 else { return }
        let center = CGPoint(x: bounds.midX, y: bounds.midY)
        let outerRadius = min(bounds.width, bounds.height) * 0.5 - 2.0
        let innerRadius = max(3.0, outerRadius - 5.2)
        let dotRadius: CGFloat = 2.6

        trackLayer.frame = bounds
        trackLayer.path = UIBezierPath(
            arcCenter: center,
            radius: outerRadius,
            startAngle: 0,
            endAngle: CGFloat.pi * 2.0,
            clockwise: true
        ).cgPath

        outerArcLayer.frame = bounds
        outerArcLayer.path = UIBezierPath(
            arcCenter: center,
            radius: outerRadius,
            startAngle: -CGFloat.pi * 0.5,
            endAngle: CGFloat.pi * 0.78,
            clockwise: true
        ).cgPath

        innerArcLayer.frame = bounds
        innerArcLayer.path = UIBezierPath(
            arcCenter: center,
            radius: innerRadius,
            startAngle: CGFloat.pi * 0.2,
            endAngle: CGFloat.pi * 0.95,
            clockwise: true
        ).cgPath

        coreDotLayer.frame = bounds
        coreDotLayer.path = UIBezierPath(
            ovalIn: CGRect(
                x: center.x - dotRadius,
                y: center.y - dotRadius,
                width: dotRadius * 2.0,
                height: dotRadius * 2.0
            )
        ).cgPath

        syncAnimations()
    }

    override func didMoveToWindow() {
        super.didMoveToWindow()
        syncAnimations()
    }

    private func syncAnimations() {
        guard window != nil, !UIAccessibility.isReduceMotionEnabled else {
            outerArcLayer.removeAnimation(forKey: "aorusOrbitOuter")
            innerArcLayer.removeAnimation(forKey: "aorusOrbitInner")
            coreDotLayer.removeAnimation(forKey: "aorusOrbitPulse")
            return
        }
        if outerArcLayer.animation(forKey: "aorusOrbitOuter") == nil {
            let spin = CABasicAnimation(keyPath: "transform.rotation.z")
            spin.fromValue = 0.0
            spin.toValue = Double.pi * 2.0
            spin.duration = 0.95
            spin.repeatCount = .infinity
            spin.isRemovedOnCompletion = false
            outerArcLayer.add(spin, forKey: "aorusOrbitOuter")
        }
        if innerArcLayer.animation(forKey: "aorusOrbitInner") == nil {
            let reverseSpin = CABasicAnimation(keyPath: "transform.rotation.z")
            reverseSpin.fromValue = 0.0
            reverseSpin.toValue = -Double.pi * 2.0
            reverseSpin.duration = 1.45
            reverseSpin.repeatCount = .infinity
            reverseSpin.isRemovedOnCompletion = false
            innerArcLayer.add(reverseSpin, forKey: "aorusOrbitInner")
        }
        if coreDotLayer.animation(forKey: "aorusOrbitPulse") == nil {
            let pulse = CABasicAnimation(keyPath: "opacity")
            pulse.fromValue = 0.45
            pulse.toValue = 1.0
            pulse.duration = 0.75
            pulse.autoreverses = true
            pulse.repeatCount = .infinity
            pulse.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            pulse.isRemovedOnCompletion = false
            coreDotLayer.add(pulse, forKey: "aorusOrbitPulse")
        }
    }
}
