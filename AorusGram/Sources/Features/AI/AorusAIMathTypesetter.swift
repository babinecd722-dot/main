import Foundation
import UIKit

/// Maths, drawn.
///
/// What it draws
/// -------------
/// Everything `AorusAIMath` says cannot be set as text and stay honest:
///
///   * a **fraction** — numerator over a rule over denominator, the rule on the maths axis so
///     it lines up with the `=` beside it;
///   * a **root** — the radical sign grown to the height of what is under it, with the bar
///     carried across the whole radicand and the degree tucked into its crook;
///   * a **script** whose parts have no characters of their own — `e^{iπ}`, `a_{fig}` — raised
///     and lowered properly instead of being written `e^(iπ)`;
///   * an **operator with limits** — ∑, ∏, lim — with the limits above and below, not beside;
///   * **delimiters** that grow to what they hold, so a bracket round a fraction is a bracket
///     the height of the fraction;
///   * a **system or a matrix** — its rows stacked and its brace drawn down the side.
///
/// What it does not draw
/// ---------------------
/// Anything that reads correctly as text. ½ is a character. `x²` is a character. `∫₀¹` is
/// three. Those stay text, so they stay selectable and keep the line's height — a drawing is
/// for what a character cannot say.
public enum AorusAIMathTypesetter {

    /// One construct, as an attachment that sits correctly on the surrounding baseline.
    public static func attachment(for atom: AorusAIMath.Atom,
                                  font: UIFont,
                                  color: UIColor) -> NSTextAttachment {
        let plain = AorusAIMath.plainText([atom])
        let keySource = AorusAIMath.latex([atom])
        let metrics = measure([atom], font: font)
        let size = CGSize(width: max(metrics.width.rounded(.up), 1),
                          height: max(metrics.height.rounded(.up), 1))
        let image = cachedImage(key: cacheKey(source: keySource, font: font, color: color), size: size) {
            draw([atom], at: CGPoint(x: 0, y: metrics.ascent), font: font, color: color)
        }
        let attachment = NSTextAttachment()
        attachment.image = image
        // The image is placed by its bottom edge, so the part below the baseline is exactly
        // the negative offset: without this the construct sits on the line, not across it.
        attachment.bounds = CGRect(x: 0, y: -metrics.descent, width: size.width, height: size.height)
        attachment.accessibilityLabel = plain
        return attachment
    }

    /// A whole formula as a picture that can leave the app: saved to the photo library, sent
    /// on, pasted somewhere else.
    public static func image(for atoms: [AorusAIMath.Atom],
                             font: UIFont,
                             color: UIColor,
                             background: UIColor,
                             padding: CGFloat) -> UIImage? {
        guard !atoms.isEmpty else { return nil }
        let metrics = measure(atoms, font: font)
        let size = CGSize(width: max(metrics.width.rounded(.up), 1) + padding * 2.0,
                          height: max(metrics.height.rounded(.up), 1) + padding * 2.0)
        guard size.width < 8192.0, size.height < 8192.0 else { return nil }
        let format = UIGraphicsImageRendererFormat.preferred()
        format.opaque = true
        return UIGraphicsImageRenderer(size: size, format: format).image { context in
            background.withAlphaComponent(1.0).setFill()
            context.fill(CGRect(origin: CGPoint(), size: size))
            draw(atoms, at: CGPoint(x: padding, y: padding + metrics.ascent), font: font, color: color)
        }
    }

    // MARK: - Cache

    private static let images = NSCache<NSString, UIImage>()

    private static func cacheKey(source: String, font: UIFont, color: UIColor) -> NSString? {
        var red: CGFloat = 0
        var green: CGFloat = 0
        var blue: CGFloat = 0
        var alpha: CGFloat = 0
        guard color.getRed(&red, green: &green, blue: &blue, alpha: &alpha) else {
            return nil
        }
        return "\(source)|\(font.fontName)|\(font.pointSize)|\(red),\(green),\(blue),\(alpha)" as NSString
    }

    private static func cachedImage(key: NSString?, size: CGSize, body: () -> Void) -> UIImage {
        if let key = key, let hit = images.object(forKey: key) { return hit }
        let format = UIGraphicsImageRendererFormat.preferred()
        format.opaque = false
        let image = UIGraphicsImageRenderer(size: size, format: format).image { _ in body() }
        if let key = key { images.setObject(image, forKey: key) }
        return image
    }

    // MARK: - Metrics

    private struct Metrics {
        var width: CGFloat
        /// Above the baseline.
        var ascent: CGFloat
        /// Below it.
        var descent: CGFloat

        var height: CGFloat { return ascent + descent }

        static let zero = Metrics(width: 0, ascent: 0, descent: 0)
    }

    private static func smaller(_ font: UIFont, by factor: CGFloat) -> UIFont {
        return font.withSize(max(font.pointSize * factor, 9.0))
    }

    private static func axis(for font: UIFont) -> CGFloat { return font.pointSize * 0.26 }

    private static func gap(for font: UIFont) -> CGFloat { return max(font.pointSize * 0.16, 2.0) }

    private static func padding(for font: UIFont) -> CGFloat { return max(font.pointSize * 0.16, 2.0) }

    private static func rule(for font: UIFont) -> CGFloat {
        return max((font.pointSize * 0.055).rounded(), 1.0)
    }

    private static func superscriptShift(_ font: UIFont) -> CGFloat { return font.pointSize * 0.42 }

    private static func subscriptShift(_ font: UIFont) -> CGFloat { return font.pointSize * 0.16 }

    private static func operatorFont(symbol: String, font: UIFont) -> UIFont {
        let isWord = symbol.first.map { $0.isLetter } ?? false
        return isWord ? font : font.withSize(font.pointSize * 1.45)
    }

    private static func scaledFont(height: CGFloat, font: UIFont, limit: CGFloat) -> UIFont {
        let scale = min(max(height / max(font.lineHeight, 1), 1.0), limit)
        return font.withSize(font.pointSize * scale)
    }

    private static func width(of value: String, font: UIFont) -> CGFloat {
        guard !value.isEmpty else { return 0 }
        return (value as NSString).size(withAttributes: [.font: font]).width
    }

    private static let vectorDelimiters: Set<String> = ["(", ")", "[", "]", "{", "}", "|", "‖"]

    private static func usesVectorDelimiter(_ value: String, height: CGFloat, font: UIFont) -> Bool {
        return vectorDelimiters.contains(value) && height > font.lineHeight * 1.25
    }

    /// A delimiter grown to what it holds. An empty one takes no room at all, which is how
    /// `\left.` is drawn.
    private static func delimiterMetrics(_ value: String, height: CGFloat, font: UIFont) -> Metrics {
        guard !value.isEmpty else { return Metrics.zero }
        let halfH = max(height, font.lineHeight) * 0.5 + padding(for: font) * 0.5
        let ax = axis(for: font)
        if usesVectorDelimiter(value, height: height, font: font) {
            let strokeWidth = max(rule(for: font) * 1.15, 1.2)
            let w: CGFloat
            switch value {
            case "|":
                w = strokeWidth + padding(for: font) * 1.6
            case "‖":
                w = strokeWidth * 2.0 + max(2.5, font.pointSize * 0.16) + padding(for: font) * 1.6
            case "{", "}":
                w = max(font.pointSize * 0.48, min(height * 0.18, font.pointSize * 0.72)) + padding(for: font) * 0.8
            case "(", ")":
                w = max(font.pointSize * 0.38, min(height * 0.16, font.pointSize * 0.62)) + padding(for: font) * 0.8
            default: // "[", "]"
                w = max(font.pointSize * 0.34, min(height * 0.12, font.pointSize * 0.5)) + padding(for: font) * 0.8
            }
            return Metrics(width: w, ascent: halfH + ax, descent: max(halfH - ax, 0))
        }
        let scaled = scaledFont(height: height, font: font, limit: 6.0)
        let scaledHalf = scaled.lineHeight * 0.5
        return Metrics(width: width(of: value, font: scaled) + padding(for: font) * 0.5,
                       ascent: max(scaledHalf + ax, scaled.ascender),
                       descent: max(scaledHalf - ax, -scaled.descender))
    }

    /// Computes vertical shifts (baseline offsets from the base's baseline) for upper and lower
    /// scripts so dual scripts never collide and scripts on tall bases (fractions, matrices,
    /// delimited groups) sit cleanly at the top/bottom corners of the base.
    private static func scriptOffsets(root: Metrics,
                                      raised: Metrics,
                                      lowered: Metrics,
                                      hasUpper: Bool,
                                      hasLower: Bool,
                                      font: UIFont) -> (upperShift: CGFloat, lowerShift: CGFloat) {
        let tallAscent = root.ascent > font.ascender * 1.15
        let tallDescent = root.descent > (-font.descender) * 1.25
        var up: CGFloat = 0
        var down: CGFloat = 0
        if hasUpper {
            let baseUp = tallAscent
                ? max(superscriptShift(font), root.ascent - font.xHeight * 0.35 + raised.descent)
                : max(superscriptShift(font), raised.descent + gap(for: font) * 0.2)
            up = baseUp
        }
        if hasLower {
            let baseDown = tallDescent
                ? max(subscriptShift(font), root.descent - font.xHeight * 0.25 + lowered.ascent)
                : max(subscriptShift(font), lowered.ascent - font.xHeight * 0.35)
            down = baseDown
        }
        if hasUpper && hasLower {
            // Ensure minimum vertical clearance between bottom of superscript and top of subscript.
            let upperBottom = -up + raised.descent
            let lowerTop = down - lowered.ascent
            let minGap = max(font.pointSize * 0.14, 2.0)
            let separation = lowerTop - upperBottom
            if separation < minGap {
                let push = (minGap - separation) * 0.5
                up += push
                down += push
            }
        }
        return (up, down)
    }

    private static func measure(_ atoms: [AorusAIMath.Atom], font: UIFont) -> Metrics {
        guard !atoms.isEmpty else {
            return Metrics(width: 0, ascent: font.ascender, descent: -font.descender)
        }
        var total = Metrics.zero
        for atom in atoms {
            let piece = measure(atom, font: font)
            total.width += piece.width
            total.ascent = max(total.ascent, piece.ascent)
            total.descent = max(total.descent, piece.descent)
        }
        return total
    }

    private static func measure(_ atom: AorusAIMath.Atom, font: UIFont) -> Metrics {
        switch atom {
        case let .text(value):
            return Metrics(width: width(of: value, font: font),
                           ascent: font.ascender, descent: -font.descender)

        case .columnBreak:
            return Metrics(width: font.pointSize * 0.5, ascent: font.ascender, descent: -font.descender)

        case let .fraction(numerator, denominator):
            let inner = smaller(font, by: 0.82)
            let top = measure(numerator, font: inner)
            let bottom = measure(denominator, font: inner)
            let bar = rule(for: font)
            let barGap = max(font.pointSize * 0.08, 1.2)
            let inset = max(font.pointSize * 0.14, 2.0)
            return Metrics(
                width: max(top.width, bottom.width) + 2 * inset,
                ascent: axis(for: font) + bar / 2 + barGap + top.height,
                descent: max(bottom.height + barGap + bar / 2 - axis(for: font), 0)
            )

        case let .radical(degree, body):
            let inside = measure(body, font: font)
            let bar = rule(for: font)
            let clearance = gap(for: font)
            let radWidth = max(font.pointSize * 0.58, min(inside.height * 0.22, font.pointSize * 0.95))
            let indexFont = smaller(font, by: 0.62)
            let index = degree.isEmpty ? Metrics.zero : measure(degree, font: indexFont)
            let indexAdvance = degree.isEmpty ? 0 : max(index.width - radWidth * 0.25, index.width * 0.6)
            let topAscent = inside.ascent + clearance + bar
            let indexBaselineAbove = inside.ascent * 0.45 + clearance
            let indexTopAscent = degree.isEmpty ? 0 : indexBaselineAbove + index.ascent
            return Metrics(
                width: indexAdvance + radWidth + inside.width + padding(for: font),
                ascent: max(topAscent, indexTopAscent),
                descent: inside.descent + bar
            )

        case let .script(base, upper, lower):
            let root = measure(base, font: font)
            let small = smaller(font, by: 0.72)
            let raised = upper.isEmpty ? Metrics.zero : measure(upper, font: small)
            let lowered = lower.isEmpty ? Metrics.zero : measure(lower, font: small)
            let offsets = scriptOffsets(root: root, raised: raised, lowered: lowered,
                                        hasUpper: !upper.isEmpty, hasLower: !lower.isEmpty, font: font)
            return Metrics(
                width: root.width + max(raised.width, lowered.width),
                ascent: max(root.ascent, upper.isEmpty ? 0 : offsets.upperShift + raised.ascent),
                descent: max(root.descent, lower.isEmpty ? 0 : offsets.lowerShift + lowered.descent)
            )

        case let .bigOperator(symbol, upper, lower):
            let big = operatorFont(symbol: symbol, font: font)
            let small = smaller(font, by: 0.7)
            let signWidth = width(of: symbol, font: big)
            let above = upper.isEmpty ? Metrics.zero : measure(upper, font: small)
            let below = lower.isEmpty ? Metrics.zero : measure(lower, font: small)
            let spacing = gap(for: font) * 0.6
            return Metrics(
                width: max(signWidth, max(above.width, below.width)) + 2 * padding(for: font),
                ascent: big.ascender + (upper.isEmpty ? 0 : spacing + above.height),
                descent: -big.descender + (lower.isEmpty ? 0 : spacing + below.height)
            )

        case let .delimited(open, close, body):
            let inside = measure(body, font: font)
            let ax = axis(for: font)
            let symmetricHeight = 2.0 * max(inside.ascent - ax, inside.descent + ax)
            let delimHeight = max(inside.height, symmetricHeight)
            let left = delimiterMetrics(open, height: delimHeight, font: font)
            let right = delimiterMetrics(close, height: delimHeight, font: font)
            return Metrics(
                width: left.width + inside.width + right.width,
                ascent: max(inside.ascent, max(left.ascent, right.ascent)),
                descent: max(inside.descent, max(left.descent, right.descent))
            )

        case let .stack(open, close, rows):
            let layout = stackLayout(rows: rows, open: open, close: close, font: font)
            let left = delimiterMetrics(open, height: layout.height, font: font)
            let right = delimiterMetrics(close, height: layout.height, font: font)
            let ax = axis(for: font)
            let bodyAscent = layout.height / 2 + ax
            let bodyDescent = max(layout.height / 2 - ax, 0)
            let pad = (open.isEmpty && close.isEmpty) ? padding(for: font) * 0.5 : padding(for: font)
            return Metrics(
                width: left.width + layout.width + right.width + pad,
                ascent: max(bodyAscent, max(left.ascent, right.ascent)),
                descent: max(bodyDescent, max(left.descent, right.descent))
            )

        case let .accent(kind, body):
            let inside = measure(body, font: font)
            let bar = rule(for: font)
            let clearance = gap(for: font)
            switch kind {
            case .overline:
                return Metrics(width: inside.width + padding(for: font) * 0.4,
                               ascent: inside.ascent + clearance + bar,
                               descent: inside.descent)
            case .underline:
                return Metrics(width: inside.width + padding(for: font) * 0.4,
                               ascent: inside.ascent,
                               descent: inside.descent + clearance + bar)
            case .boxed:
                let inset = padding(for: font) * 1.4
                return Metrics(width: inside.width + inset * 2 + bar * 2,
                               ascent: inside.ascent + inset + bar,
                               descent: inside.descent + inset + bar)
            case .cancel:
                return Metrics(width: inside.width + padding(for: font) * 0.6,
                               ascent: inside.ascent + bar,
                               descent: inside.descent + bar)
            case .vec, .hat, .tilde:
                let markHeight = max(font.pointSize * 0.24, 3.5)
                return Metrics(width: inside.width + padding(for: font) * 0.4,
                               ascent: inside.ascent + clearance * 0.7 + markHeight,
                               descent: inside.descent)
            }
        }
    }

    private struct StackLayout {
        var width: CGFloat
        var height: CGFloat
        var colWidths: [CGFloat]
        var colGap: CGFloat
        var rowMetrics: [Metrics]
        var cellGrid: [[[AorusAIMath.Atom]]]
        var cellMetrics: [[Metrics]]
        var centerCells: Bool
    }

    private static func splitRowColumns(_ row: [AorusAIMath.Atom]) -> [[AorusAIMath.Atom]] {
        var cols: [[AorusAIMath.Atom]] = []
        var current: [AorusAIMath.Atom] = []
        for atom in row {
            if case .columnBreak = atom {
                cols.append(current)
                current = []
            } else {
                current.append(atom)
            }
        }
        cols.append(current)
        return cols
    }

    private static func stackLayout(rows: [[AorusAIMath.Atom]],
                                    open: String,
                                    close: String,
                                    font: UIFont) -> StackLayout {
        let spacing = gap(for: font) * 0.75
        let isMatrix = !open.isEmpty && !close.isEmpty
        let colGap = font.pointSize * (isMatrix ? 0.75 : 0.45)
        var grid: [[[AorusAIMath.Atom]]] = []
        var cellMetrics: [[Metrics]] = []
        var colWidths: [CGFloat] = []
        var rowMetrics: [Metrics] = []
        var height: CGFloat = 0

        for (offset, row) in rows.enumerated() {
            let cells = splitRowColumns(row)
            grid.append(cells)
            var rowM = Metrics(width: 0, ascent: font.ascender, descent: -font.descender)
            var cMetrics: [Metrics] = []
            for (cIdx, cell) in cells.enumerated() {
                let m = cell.isEmpty
                    ? Metrics(width: 0, ascent: font.ascender, descent: -font.descender)
                    : measure(cell, font: font)
                cMetrics.append(m)
                if cIdx >= colWidths.count {
                    colWidths.append(m.width)
                } else {
                    colWidths[cIdx] = max(colWidths[cIdx], m.width)
                }
                rowM.ascent = max(rowM.ascent, m.ascent)
                rowM.descent = max(rowM.descent, m.descent)
            }
            cellMetrics.append(cMetrics)
            rowMetrics.append(rowM)
            height += rowM.height + (offset == 0 ? 0 : spacing)
        }
        let totalWidth = colWidths.reduce(0, +) + CGFloat(max(colWidths.count - 1, 0)) * colGap
        return StackLayout(width: totalWidth, height: height, colWidths: colWidths,
                           colGap: colGap, rowMetrics: rowMetrics, cellGrid: grid,
                           cellMetrics: cellMetrics, centerCells: isMatrix)
    }

    // MARK: - Drawing

    /// `origin` is the left end of the baseline, in the current context's coordinates.
    private static func draw(_ atoms: [AorusAIMath.Atom], at origin: CGPoint,
                             font: UIFont, color: UIColor) {
        var x = origin.x
        for atom in atoms {
            draw(atom, at: CGPoint(x: x, y: origin.y), font: font, color: color)
            x += measure(atom, font: font).width
        }
    }

    private static func drawDelimiter(_ value: String,
                                      x: CGFloat,
                                      width: CGFloat,
                                      centreY: CGFloat,
                                      height: CGFloat,
                                      font: UIFont,
                                      color: UIColor) {
        guard !value.isEmpty else { return }
        if !usesVectorDelimiter(value, height: height, font: font) {
            let scaled = scaledFont(height: height, font: font, limit: 6.0)
            drawText(value, at: CGPoint(x: x, y: centreY - scaled.lineHeight / 2),
                     font: scaled, color: color)
            return
        }
        guard let ctx = UIGraphicsGetCurrentContext() else { return }
        let halfH = max(height, font.lineHeight) * 0.5 + padding(for: font) * 0.35
        let top = centreY - halfH
        let bottom = centreY + halfH
        let pad = padding(for: font) * 0.4
        let leftX = x + pad
        let rightX = x + width - pad
        let stroke = max(rule(for: font) * 1.15, 1.2)
        ctx.saveGState()
        color.setStroke()
        ctx.setLineWidth(stroke)
        ctx.setLineCap(.round)
        ctx.setLineJoin(.round)

        switch value {
        case "(":
            let path = UIBezierPath()
            path.move(to: CGPoint(x: rightX, y: top))
            path.addQuadCurve(to: CGPoint(x: rightX, y: bottom),
                              controlPoint: CGPoint(x: leftX - (rightX - leftX) * 0.2, y: centreY))
            path.lineWidth = stroke
            path.stroke()
        case ")":
            let path = UIBezierPath()
            path.move(to: CGPoint(x: leftX, y: top))
            path.addQuadCurve(to: CGPoint(x: leftX, y: bottom),
                              controlPoint: CGPoint(x: rightX + (rightX - leftX) * 0.2, y: centreY))
            path.lineWidth = stroke
            path.stroke()
        case "[":
            let path = UIBezierPath()
            path.move(to: CGPoint(x: rightX, y: top))
            path.addLine(to: CGPoint(x: leftX, y: top))
            path.addLine(to: CGPoint(x: leftX, y: bottom))
            path.addLine(to: CGPoint(x: rightX, y: bottom))
            path.lineWidth = stroke
            path.stroke()
        case "]":
            let path = UIBezierPath()
            path.move(to: CGPoint(x: leftX, y: top))
            path.addLine(to: CGPoint(x: rightX, y: top))
            path.addLine(to: CGPoint(x: rightX, y: bottom))
            path.addLine(to: CGPoint(x: leftX, y: bottom))
            path.lineWidth = stroke
            path.stroke()
        case "|":
            let midX = (leftX + rightX) * 0.5
            let path = UIBezierPath()
            path.move(to: CGPoint(x: midX, y: top))
            path.addLine(to: CGPoint(x: midX, y: bottom))
            path.lineWidth = stroke
            path.stroke()
        case "‖":
            let sep = max(2.5, font.pointSize * 0.16) * 0.5
            let midX = (leftX + rightX) * 0.5
            let path = UIBezierPath()
            path.move(to: CGPoint(x: midX - sep, y: top))
            path.addLine(to: CGPoint(x: midX - sep, y: bottom))
            path.move(to: CGPoint(x: midX + sep, y: top))
            path.addLine(to: CGPoint(x: midX + sep, y: bottom))
            path.lineWidth = stroke
            path.stroke()
        case "{":
            let midX = (leftX + rightX) * 0.5
            let curve = min(halfH * 0.28, (rightX - leftX) * 0.9)
            let path = UIBezierPath()
            path.move(to: CGPoint(x: rightX, y: top))
            path.addQuadCurve(to: CGPoint(x: midX, y: top + curve), controlPoint: CGPoint(x: midX, y: top))
            path.addLine(to: CGPoint(x: midX, y: centreY - curve))
            path.addQuadCurve(to: CGPoint(x: leftX, y: centreY), controlPoint: CGPoint(x: midX, y: centreY))
            path.addQuadCurve(to: CGPoint(x: midX, y: centreY + curve), controlPoint: CGPoint(x: midX, y: centreY))
            path.addLine(to: CGPoint(x: midX, y: bottom - curve))
            path.addQuadCurve(to: CGPoint(x: rightX, y: bottom), controlPoint: CGPoint(x: midX, y: bottom))
            path.lineWidth = stroke
            path.stroke()
        case "}":
            let midX = (leftX + rightX) * 0.5
            let curve = min(halfH * 0.28, (rightX - leftX) * 0.9)
            let path = UIBezierPath()
            path.move(to: CGPoint(x: leftX, y: top))
            path.addQuadCurve(to: CGPoint(x: midX, y: top + curve), controlPoint: CGPoint(x: midX, y: top))
            path.addLine(to: CGPoint(x: midX, y: centreY - curve))
            path.addQuadCurve(to: CGPoint(x: rightX, y: centreY), controlPoint: CGPoint(x: midX, y: centreY))
            path.addQuadCurve(to: CGPoint(x: midX, y: centreY + curve), controlPoint: CGPoint(x: midX, y: centreY))
            path.addLine(to: CGPoint(x: midX, y: bottom - curve))
            path.addQuadCurve(to: CGPoint(x: leftX, y: bottom), controlPoint: CGPoint(x: midX, y: bottom))
            path.lineWidth = stroke
            path.stroke()
        default:
            break
        }
        ctx.restoreGState()
    }

    private static func draw(_ atom: AorusAIMath.Atom, at origin: CGPoint,
                             font: UIFont, color: UIColor) {
        switch atom {
        case let .text(value):
            drawText(value, at: CGPoint(x: origin.x, y: origin.y - font.ascender),
                     font: font, color: color)

        case .columnBreak:
            break

        case let .fraction(numerator, denominator):
            let inner = smaller(font, by: 0.82)
            let top = measure(numerator, font: inner)
            let bottom = measure(denominator, font: inner)
            let bar = rule(for: font)
            let barGap = max(font.pointSize * 0.08, 1.2)
            let inset = max(font.pointSize * 0.14, 2.0)
            let content = max(top.width, bottom.width)
            let barY = origin.y - axis(for: font) - bar / 2
            draw(numerator,
                 at: CGPoint(x: origin.x + inset + (content - top.width) / 2,
                             y: barY - barGap - top.descent),
                 font: inner, color: color)
            draw(denominator,
                 at: CGPoint(x: origin.x + inset + (content - bottom.width) / 2,
                             y: barY + bar + barGap + bottom.ascent),
                 font: inner, color: color)
            color.setFill()
            UIRectFill(CGRect(x: origin.x + inset * 0.35, y: barY,
                              width: content + inset * 1.3, height: bar))

        case let .radical(degree, body):
            let inside = measure(body, font: font)
            let bar = rule(for: font)
            let clearance = gap(for: font)
            let radWidth = max(font.pointSize * 0.58, min(inside.height * 0.22, font.pointSize * 0.95))
            let indexFont = smaller(font, by: 0.62)
            let index = degree.isEmpty ? Metrics.zero : measure(degree, font: indexFont)
            let indexAdvance = degree.isEmpty ? 0 : max(index.width - radWidth * 0.25, index.width * 0.6)
            let signX = origin.x + indexAdvance
            let bodyX = signX + radWidth
            let topY = origin.y - inside.ascent - clearance - bar * 0.5
            let bottomY = origin.y + inside.descent + bar * 0.3
            let hookY = origin.y - inside.ascent * 0.22

            if !degree.isEmpty {
                let indexBaselineY = origin.y - inside.ascent * 0.45 - clearance
                draw(degree, at: CGPoint(x: origin.x, y: indexBaselineY), font: indexFont, color: color)
            }
            // Vector radical sign + vinculum meeting at the exact corner `(bodyX, topY)`.
            let path = UIBezierPath()
            path.move(to: CGPoint(x: signX, y: hookY + bar * 1.5))
            path.addLine(to: CGPoint(x: signX + radWidth * 0.22, y: hookY))
            path.addLine(to: CGPoint(x: signX + radWidth * 0.50, y: bottomY))
            path.addLine(to: CGPoint(x: bodyX, y: topY))
            path.addLine(to: CGPoint(x: bodyX + inside.width + padding(for: font) * 0.75, y: topY))
            path.lineWidth = max(bar * 1.1, 1.1)
            path.lineCapStyle = .round
            path.lineJoinStyle = .round
            color.setStroke()
            path.stroke()

            draw(body, at: CGPoint(x: bodyX, y: origin.y), font: font, color: color)

        case let .script(base, upper, lower):
            let root = measure(base, font: font)
            draw(base, at: origin, font: font, color: color)
            let small = smaller(font, by: 0.72)
            let raised = upper.isEmpty ? Metrics.zero : measure(upper, font: small)
            let lowered = lower.isEmpty ? Metrics.zero : measure(lower, font: small)
            let offsets = scriptOffsets(root: root, raised: raised, lowered: lowered,
                                        hasUpper: !upper.isEmpty, hasLower: !lower.isEmpty, font: font)
            let x = origin.x + root.width
            if !upper.isEmpty {
                draw(upper, at: CGPoint(x: x, y: origin.y - offsets.upperShift),
                     font: small, color: color)
            }
            if !lower.isEmpty {
                draw(lower, at: CGPoint(x: x, y: origin.y + offsets.lowerShift),
                     font: small, color: color)
            }

        case let .bigOperator(symbol, upper, lower):
            let big = operatorFont(symbol: symbol, font: font)
            let small = smaller(font, by: 0.7)
            let signWidth = width(of: symbol, font: big)
            let above = upper.isEmpty ? Metrics.zero : measure(upper, font: small)
            let below = lower.isEmpty ? Metrics.zero : measure(lower, font: small)
            let content = max(signWidth, max(above.width, below.width))
            let inset = padding(for: font)
            let spacing = gap(for: font) * 0.6
            drawText(symbol,
                     at: CGPoint(x: origin.x + inset + (content - signWidth) / 2,
                                 y: origin.y - big.ascender),
                     font: big, color: color)
            if !upper.isEmpty {
                draw(upper,
                     at: CGPoint(x: origin.x + inset + (content - above.width) / 2,
                                 y: origin.y - big.ascender - spacing - above.descent),
                     font: small, color: color)
            }
            if !lower.isEmpty {
                draw(lower,
                     at: CGPoint(x: origin.x + inset + (content - below.width) / 2,
                                 y: origin.y - big.descender + spacing + below.ascent),
                     font: small, color: color)
            }

        case let .delimited(open, close, body):
            let inside = measure(body, font: font)
            let ax = axis(for: font)
            let symmetricHeight = 2.0 * max(inside.ascent - ax, inside.descent + ax)
            let delimHeight = max(inside.height, symmetricHeight)
            let left = delimiterMetrics(open, height: delimHeight, font: font)
            let right = delimiterMetrics(close, height: delimHeight, font: font)
            let centre = origin.y - ax
            drawDelimiter(open, x: origin.x, width: left.width, centreY: centre,
                          height: delimHeight, font: font, color: color)
            draw(body, at: CGPoint(x: origin.x + left.width, y: origin.y), font: font, color: color)
            drawDelimiter(close, x: origin.x + left.width + inside.width, width: right.width,
                          centreY: centre, height: delimHeight, font: font, color: color)

        case let .stack(open, close, rows):
            let layout = stackLayout(rows: rows, open: open, close: close, font: font)
            let left = delimiterMetrics(open, height: layout.height, font: font)
            let right = delimiterMetrics(close, height: layout.height, font: font)
            let spacing = gap(for: font) * 0.75
            let ax = axis(for: font)
            let centre = origin.y - ax
            let contentPad = (open.isEmpty && close.isEmpty) ? padding(for: font) * 0.25 : padding(for: font) * 0.5

            drawDelimiter(open, x: origin.x, width: left.width, centreY: centre,
                          height: layout.height, font: font, color: color)

            var y = origin.y - layout.height / 2 - ax
            let baseX = origin.x + left.width + contentPad
            for (rIdx, cells) in layout.cellGrid.enumerated() {
                let rowM = layout.rowMetrics[rIdx]
                var colX = baseX
                for (cIdx, cell) in cells.enumerated() {
                    let colW = layout.colWidths[cIdx]
                    let cellM = layout.cellMetrics[rIdx][cIdx]
                    let alignOffset: CGFloat
                    if layout.centerCells {
                        alignOffset = (colW - cellM.width) * 0.5
                    } else if open.isEmpty && close.isEmpty && layout.colWidths.count == 2 && cIdx == 0 {
                        // In `aligned` (`a &= b`), right-align column 0 so `=` lines up vertically.
                        alignOffset = colW - cellM.width
                    } else {
                        alignOffset = 0
                    }
                    if !cell.isEmpty {
                        draw(cell, at: CGPoint(x: colX + alignOffset, y: y + rowM.ascent),
                             font: font, color: color)
                    }
                    colX += colW + layout.colGap
                }
                y += rowM.height + spacing
            }

            drawDelimiter(close, x: baseX + layout.width + contentPad, width: right.width,
                          centreY: centre, height: layout.height, font: font, color: color)

        case let .accent(kind, body):
            let inside = measure(body, font: font)
            let bar = rule(for: font)
            let clearance = gap(for: font)
            switch kind {
            case .overline:
                let x = origin.x + padding(for: font) * 0.2
                draw(body, at: CGPoint(x: x, y: origin.y), font: font, color: color)
                color.setFill()
                UIRectFill(CGRect(x: x, y: origin.y - inside.ascent - clearance - bar,
                                  width: inside.width, height: bar))
            case .underline:
                let x = origin.x + padding(for: font) * 0.2
                draw(body, at: CGPoint(x: x, y: origin.y), font: font, color: color)
                color.setFill()
                UIRectFill(CGRect(x: x, y: origin.y + inside.descent + clearance,
                                  width: inside.width, height: bar))
            case .boxed:
                let inset = padding(for: font) * 1.4
                let x = origin.x + inset + bar
                draw(body, at: CGPoint(x: x, y: origin.y), font: font, color: color)
                let rect = CGRect(x: origin.x + bar * 0.5,
                                  y: origin.y - inside.ascent - inset - bar * 0.5,
                                  width: inside.width + inset * 2 + bar,
                                  height: inside.height + inset * 2 + bar)
                let path = UIBezierPath(roundedRect: rect, cornerRadius: max(2.0, bar * 1.5))
                path.lineWidth = bar
                color.setStroke()
                path.stroke()
            case .cancel:
                let x = origin.x + padding(for: font) * 0.3
                draw(body, at: CGPoint(x: x, y: origin.y), font: font, color: color)
                let path = UIBezierPath()
                path.move(to: CGPoint(x: x - bar, y: origin.y + inside.descent))
                path.addLine(to: CGPoint(x: x + inside.width + bar, y: origin.y - inside.ascent))
                path.lineWidth = bar
                color.setStroke()
                path.stroke()
            case .vec:
                let x = origin.x + padding(for: font) * 0.2
                draw(body, at: CGPoint(x: x, y: origin.y), font: font, color: color)
                let arrowY = origin.y - inside.ascent - clearance * 0.7 - max(font.pointSize * 0.10, 1.5)
                let head = max(font.pointSize * 0.14, 2.5)
                let path = UIBezierPath()
                path.move(to: CGPoint(x: x, y: arrowY))
                path.addLine(to: CGPoint(x: x + inside.width, y: arrowY))
                path.move(to: CGPoint(x: x + inside.width - head, y: arrowY - head * 0.65))
                path.addLine(to: CGPoint(x: x + inside.width, y: arrowY))
                path.addLine(to: CGPoint(x: x + inside.width - head, y: arrowY + head * 0.65))
                path.lineWidth = bar
                path.lineCapStyle = .round
                path.lineJoinStyle = .round
                color.setStroke()
                path.stroke()
            case .hat:
                let x = origin.x + padding(for: font) * 0.2
                draw(body, at: CGPoint(x: x, y: origin.y), font: font, color: color)
                let baseY = origin.y - inside.ascent - clearance * 0.6
                let peak = max(font.pointSize * 0.20, 3.0)
                let path = UIBezierPath()
                path.move(to: CGPoint(x: x, y: baseY))
                path.addLine(to: CGPoint(x: x + inside.width * 0.5, y: baseY - peak))
                path.addLine(to: CGPoint(x: x + inside.width, y: baseY))
                path.lineWidth = bar
                path.lineCapStyle = .round
                path.lineJoinStyle = .round
                color.setStroke()
                path.stroke()
            case .tilde:
                let x = origin.x + padding(for: font) * 0.2
                draw(body, at: CGPoint(x: x, y: origin.y), font: font, color: color)
                let midY = origin.y - inside.ascent - clearance * 0.7 - max(font.pointSize * 0.10, 1.5)
                let amp = max(font.pointSize * 0.14, 2.2)
                let path = UIBezierPath()
                path.move(to: CGPoint(x: x, y: midY + amp * 0.4))
                path.addCurve(to: CGPoint(x: x + inside.width, y: midY - amp * 0.4),
                              controlPoint1: CGPoint(x: x + inside.width * 0.35, y: midY - amp * 1.4),
                              controlPoint2: CGPoint(x: x + inside.width * 0.65, y: midY + amp * 1.4))
                path.lineWidth = bar
                path.lineCapStyle = .round
                color.setStroke()
                path.stroke()
            }
        }
    }

    private static func drawText(_ value: String, at point: CGPoint, font: UIFont, color: UIColor) {
        guard !value.isEmpty else { return }
        NSAttributedString(string: value, attributes: [.font: font, .foregroundColor: color])
            .draw(at: point)
    }
}
