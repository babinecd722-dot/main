import CoreText
import UIKit

/// A one-line viewport. Only the ink moves, so the tab's frame and touch target stay fixed.
public final class AorusPluginTabTitleView: UIView {
    private let ink = CALayer()
    private let track = CAReplicatorLayer()
    private var line: CTLine?
    private var font: UIFont?
    private var text: String?
    private var motionEpoch: CFTimeInterval?
    private var textWidth: CGFloat = 0.0
    private var color: UIColor?
    private var renderedSize: CGSize = .zero
    private var renderedScale: CGFloat = 0.0
    private var renderedScrolling = false
    private var lineChanged = false
    private var isForeground = true

    public override init(frame: CGRect) {
        super.init(frame: frame)
        self.clipsToBounds = true
        self.isUserInteractionEnabled = false
        self.isAccessibilityElement = false
        self.layer.addSublayer(self.ink)
        self.ink.mask = self.track
        NotificationCenter.default.addObserver(self, selector: #selector(pause), name: UIApplication.willResignActiveNotification, object: nil)
        NotificationCenter.default.addObserver(self, selector: #selector(resume), name: UIApplication.didBecomeActiveNotification, object: nil)
        NotificationCenter.default.addObserver(self, selector: #selector(updateMotion), name: UIAccessibility.reduceMotionStatusDidChangeNotification, object: nil)
    }

    public required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    private static func makeLine(_ text: String, font: UIFont) -> CTLine {
        let oneLine = text.components(separatedBy: .newlines).joined(separator: " ")
        let text = NSAttributedString(string: oneLine, attributes: [.font: font, .foregroundColor: UIColor.white])
        return CTLineCreateWithAttributedString(text as CFAttributedString)
    }

    public static func measure(_ text: String, font: UIFont, available: CGFloat) -> CGFloat {
        let width = CGFloat(CTLineGetTypographicBounds(self.makeLine(text, font: font), nil, nil, nil))
        return AorusPluginTabTitleLayout.width(text: width, available: available)
    }

    public func update(text: String, font: UIFont, color: UIColor, available: CGFloat, motionEpoch: CFTimeInterval? = nil) -> CGSize {
        if self.text != text || self.font != font {
            let line = Self.makeLine(text, font: font)
            self.line = line
            self.textWidth = ceil(CGFloat(CTLineGetTypographicBounds(line, nil, nil, nil)))
            self.text = text
            self.font = font
            self.lineChanged = true
            self.setNeedsLayout()
        }
        if self.motionEpoch != motionEpoch {
            self.motionEpoch = motionEpoch
            self.lineChanged = true
            self.setNeedsLayout()
        }
        self.setInk(color)
        return CGSize(width: AorusPluginTabTitleLayout.width(text: self.textWidth, available: available), height: ceil(font.lineHeight))
    }

    public func setInk(_ color: UIColor) {
        guard !AorusRGBColors.sameSource(self.color, color) else { return }
        self.color = color
        self.ink.backgroundColor = AorusRGBColors.resolved(color).cgColor
        AorusRGBColors.animate(self.ink, keyPath: "backgroundColor", colors: [color])
    }

    public override func didMoveToWindow() {
        super.didMoveToWindow()
        if let scene = self.window?.windowScene {
            self.isForeground = scene.activationState == .foregroundActive
        }
        self.synchronize()
    }

    public override func layoutSubviews() {
        super.layoutSubviews()
        self.synchronize()
    }

    @objc private func pause() { self.isForeground = false; self.synchronize() }
    @objc private func resume() { self.isForeground = true; self.synchronize() }
    @objc private func updateMotion() { self.synchronize() }

    private func synchronize() {
        guard let line = self.line, let font = self.font else { return }
        let size = self.bounds.size
        let scale = max(1.0, self.traitCollection.displayScale)
        let cycle = AorusPluginTabTitleLayout.cycle(text: self.textWidth, viewport: size.width)
        let scrolling = cycle != nil && self.window != nil && self.isForeground && !UIAccessibility.isReduceMotionEnabled
        guard self.lineChanged || self.renderedSize != size || self.renderedScale != scale || self.renderedScrolling != scrolling else { return }
        self.lineChanged = false
        self.renderedSize = size
        self.renderedScale = scale
        self.renderedScrolling = scrolling

        CATransaction.begin()
        CATransaction.setDisableActions(true)
        defer { CATransaction.commit() }
        self.ink.frame = self.bounds
        self.track.removeAnimation(forKey: "aorusTabTitleScroll")
        self.track.sublayers?.forEach { $0.removeFromSuperlayer() }
        self.track.frame = CGRect(origin: .zero, size: size)
        self.track.instanceCount = scrolling ? 2 : 1
        guard size.width > 0.0, size.height > 0.0 else { return }

        let displayed: CTLine
        if !scrolling, cycle != nil {
            displayed = CTLineCreateTruncatedLine(line, Double(size.width), .end, Self.makeLine("…", font: font)) ?? line
        } else {
            displayed = line
        }
        let baseline = (size.height - font.lineHeight) * 0.5 + font.ascender
        let text = AorusPluginTabTitleLayer(line: displayed, baseline: baseline)
        text.contentsScale = scale
        text.frame = CGRect(x: 0.0, y: 0.0, width: scrolling ? self.textWidth : size.width, height: size.height)
        self.track.addSublayer(text)
        text.setNeedsDisplay()

        if scrolling, let cycle {
            self.track.instanceTransform = CATransform3DMakeTranslation(-cycle.distance, 0.0, 0.0)
            let scroll = CAKeyframeAnimation(keyPath: "transform.translation.x")
            scroll.values = [0.0, 0.0, cycle.distance]
            scroll.keyTimes = [0.0, NSNumber(value: AorusPluginTabTitleLayout.hold / cycle.duration), 1.0]
            scroll.calculationMode = .linear
            scroll.duration = cycle.duration
            scroll.repeatCount = .infinity
            if let motionEpoch = self.motionEpoch {
                let now = CACurrentMediaTime()
                let phase = AorusPluginTabTitleLayout.phase(elapsed: now - motionEpoch, duration: cycle.duration)
                scroll.beginTime = self.track.convertTime(now, from: nil) - phase
            }
            self.track.add(scroll, forKey: "aorusTabTitleScroll")
        }
    }
}

/// Tiling bounds the backing stores even if a plugin uses the full manifest size for a title.
private final class AorusPluginTabTitleLayer: CATiledLayer {
    private let line: CTLine
    private let baseline: CGFloat

    init(line: CTLine, baseline: CGFloat) {
        self.line = line
        self.baseline = baseline
        super.init()
        self.tileSize = CGSize(width: 512.0, height: 128.0)
    }

    override init(layer: Any) {
        let source = layer as! AorusPluginTabTitleLayer
        self.line = source.line
        self.baseline = source.baseline
        super.init(layer: layer)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }
    override class func fadeDuration() -> CFTimeInterval { 0.0 }

    override func draw(in context: CGContext) {
        context.textMatrix = .identity
        context.translateBy(x: 0.0, y: self.baseline)
        context.scaleBy(x: 1.0, y: -1.0)
        context.textPosition = .zero
        CTLineDraw(self.line, context)
    }
}
