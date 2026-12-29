import Foundation
import UIKit

// AorusGram: the glass has to survive the app switcher.
//
// The report: with Interface 2.0 on, leave the app and look at its card in the switcher, and
// the panes are there with no material in them. Open the app and the material is back.
//
// Why it happens
// --------------
// A pane is a live backdrop. On iOS 26 it is `UIVisualEffectView(effect: UIGlassEffect)`, and
// below it Telegram's `LegacyGlassView` over a private backdrop layer. Neither of them holds
// what it shows: they read the pixels behind them, in the render server, every frame they are
// drawn. The card in the switcher is one picture of the app, and by the time it is taken that
// reading has stopped.
//
// What is done about it
// ---------------------
// The screen is photographed while the material is still being drawn — on `willResignActive`,
// the last moment the app is still rendering — and each pane is given the piece of that
// photograph that covers it, placed exactly where it was taken from. It all comes down again on
// `didBecomeActive`.
//
// `drawHierarchy(in:afterScreenUpdates:)` is the capture: it asks the render server for the
// frame rather than re-running the layer tree in process, which is the difference that decides
// whether a backdrop is in it at all. (`layer.render(in:)` is the one that cannot — that is
// written down elsewhere in this fork and it cost a day to learn. Telegram takes its own
// locked-window cover with `drawHierarchy` for the same reason.)
//
// The photograph is an EXACT copy: same pixels, same scale, same place, nothing filtered.
// That is what makes it safe. Laid back over the region it came from it cannot be told apart
// from what was there — the row titles it inevitably contains land precisely on the real ones
// and disappear into them. It can only add: the one thing it holds that the card would
// otherwise lose is the material.
//
// (An earlier version blurred the photograph, on the theory that a blur would stand in for the
// material if the capture came back without it. On screen that theory was a smear across the
// whole app, which is exactly what it was. Nothing is filtered now.)
//
// When a pane moves after the picture is taken
// --------------------------------------------
// It does: a profile header re-lays itself out on the way out, and a copy left at the old place
// is the band of the wrong size that came back as a report. An earlier version answered that by
// dropping such copies — which threw away the very panes the whole thing exists for.
//
// The window's photograph is kept for as long as the copies are up, so a pane that has moved is
// re-cut from it at its new place instead. The copy follows the pane; it is never stretched,
// never left behind, and never thrown away for moving.
//
// Each photograph goes INSIDE its own pane, underneath that pane's own content, so nothing is
// covered that the pane was not already covering, and nothing is ever added above anything — a
// passcode cover, when one is put up, is the window's own and stays over everything.
//
// Taken on the way out, shown only once out
// -----------------------------------------
// `willResignActive` is not only the way to the switcher. Control Center, the notification
// shade, a Face ID prompt and the system's own panels — the microphone modes a group call opens
// among them — all send it while the app stays on screen underneath, still drawing its glass
// live. Pictures put up at that moment sat over live panes for as long as the panel was open:
// frozen while the call behind them moved on, and square where the pane is a capsule, since an
// iOS 26 glass pane is shaped by its corner configuration and not by its layer's radius. That
// was the square panel behind the microphone modes.
//
// So the photograph is still taken there, while there is material to take, but the pictures
// wait out of sight. They are shown when the app actually goes to the background, which is
// before the switcher's picture of it is taken, and an app that only went inactive under a
// panel gets them taken down again, never having shown them. Each one is also cut to the shape
// its pane is drawn in, whichever of the two ways that shape was given.
public enum AorusGlassSnapshot {
    /// One pane, the picture standing in for its material, and the photograph that picture was
    /// cut from — kept so the cut can be made again if the pane moves.
    private final class Frozen {
        weak var pane: UIView?
        weak var window: UIWindow?
        let host: UIView
        let picture: UIImageView
        /// The whole window's photograph. Needed only until the app is in the background, for
        /// re-cuts; held after that it was a full-screen image kept for as long as the app was
        /// away, on top of the pictures themselves.
        var source: UIImage?
        var rect: CGRect

        init(pane: UIView, window: UIWindow, host: UIView, picture: UIImageView,
             source: UIImage, rect: CGRect) {
            self.pane = pane
            self.window = window
            self.host = host
            self.picture = picture
            self.source = source
            self.rect = rect
        }
    }

    private static var frozen: [Frozen] = []
    private static var isInstalled = false
    private static var generation: Int = 0

    /// Called once, from the bootstrap.
    public static func install() {
        guard !self.isInstalled else { return }
        self.isInstalled = true
        let center = NotificationCenter.default
        // `willResignActive`, not `didEnterBackground`: the app is still drawing here, which is
        // the whole point. It also covers the switcher reached by a swipe, which the app can
        // enter without ever going to the background.
        center.addObserver(forName: UIApplication.willResignActiveNotification, object: nil, queue: .main) { _ in
            self.freeze()
        }
        // The going-away transition moves things. Every copy is re-cut at its pane's new place
        // before the picture the switcher shows is taken, and only now shown: until here the
        // app may merely be under a system panel, with its own glass still live.
        center.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { _ in
            guard !self.frozen.isEmpty else { return }
            self.generation &+= 1 // Supersede any queued re-cut before releasing its sources.
            self.refit()
            self.reveal()
            // The last re-cut is done: the photographs have served their purpose.
            self.releaseSources()
        }
        // Under memory pressure everything goes at once, pictures and photographs: they only
        // dress the app switcher's card, the panes draw their material live again on return,
        // and a picture still up held memory the system was asking for back.
        center.addObserver(forName: UIApplication.didReceiveMemoryWarningNotification, object: nil, queue: .main) { _ in
            self.thaw()
        }
        // Live again the moment the app is on its way back, not only once it is active: a
        // passcode or Face ID prompt on return can keep it inactive for a while, and the
        // copies from before it left are pictures of a screen that has since moved on.
        for name in [
            UIApplication.willEnterForegroundNotification,
            UIApplication.didBecomeActiveNotification,
            UIScene.willEnterForegroundNotification,
            UIScene.didActivateNotification,
        ] {
            center.addObserver(forName: name, object: nil, queue: .main) { _ in
                self.thaw()
            }
        }
    }

    // MARK: - Freezing

    private static func freeze() {
        guard self.frozen.isEmpty else { return }
        guard UIApplication.shared.applicationState != .background else { return }
        // Nothing to preserve when there is no glass to begin with. Interface 2.0 is one way to
        // have some; the fork's own glass switch is the other. The first is read by its key, the
        // way the patched Telegram code reads it, because the switch itself lives in the UI
        // module and this runs from the core one — but the entitlement behind it is asked the
        // same way every feature asks it, since a stored key on its own has never been
        // permission to do anything in this fork.
        let interfaceV2 = AorusLicenseAccess.isAllowed
            && UserDefaults.standard.bool(forKey: "aorusgram_interface_v2")
        guard interfaceV2 || AorusGramConfig.isEnabled(.glassUI) else { return }
        // Under the capture protection the switcher's card is the protection's branding, never
        // the app: a photograph would be taken for nothing, and of a canvas capture leaves blank.
        guard !AntiScreenshotManager.shared.protectsCapture else { return }

        self.generation &+= 1
        let token = self.generation

        // This runs on the main thread as the app leaves the screen, and also under Control
        // Center, a notification or Face ID, so it is held to a budget: a few panes and a
        // couple of screens' worth of pixels in all, and no second window once the first has
        // taken its time.
        let deadline = CACurrentMediaTime() + Self.timeBudget
        var budget = Budget()
        for window in self.windows() {
            if CACurrentMediaTime() >= deadline { break }
            // Spent panes stop everything: nothing more can be added, so no further window is
            // captured. `capture` drives a full synchronous render pass with no interruption of
            // its own, so the one sure way not to pay for it is not to start it.
            if budget.panes >= Self.paneLimit { break }
            var panes: [UIView] = []
            self.collectPanes(in: window, into: &panes, deadline: deadline)
            guard !panes.isEmpty else { continue }
            // Skip synchronous rendering of video and GPU surfaces, including standalone
            // AVPlayerLayer sublayers which have no corresponding UIView.
            guard self.canCapture(window.layer, deadline: deadline) else { continue }
            // Spent area, measured against this window: not a single one of its panes could be
            // kept, so its capture would be pure cost. Skip it rather than render it.
            let windowArea = window.bounds.width * window.bounds.height
            if windowArea > 0.0, budget.points >= windowArea * Self.areaLimit { continue }
            guard CACurrentMediaTime() < deadline, let frame = self.capture(window: window) else { continue }
            for pane in panes {
                guard budget.panes < Self.paneLimit, CACurrentMediaTime() < deadline else { break }
                self.freeze(pane: pane, from: frame, in: window, budget: &budget)
            }
        }
        guard !self.frozen.isEmpty else { return }
        // The first re-cut, a turn of the run loop after the capture: the layout pass that the
        // screen going inactive sets off has run by then.
        DispatchQueue.main.async {
            guard self.generation == token else { return }
            self.refit()
        }
    }

    /// What one freeze may spend.
    private struct Budget {
        var panes = 0
        var points: CGFloat = 0.0
    }
    private static let paneLimit = 24
    /// In screens' worth of area: the pictures together cover at most this much.
    private static let areaLimit: CGFloat = 2.0
    private static let timeBudget: CFTimeInterval = 0.045

    private static func freeze(pane: UIView, from capture: UIImage, in window: UIWindow, budget: inout Budget) {
        let host = self.contentView(of: pane)
        let rect = self.rect(of: pane, in: window)
        guard rect.width >= 1.0, rect.height >= 1.0 else { return }
        let area = rect.width * rect.height
        guard budget.points + area <= window.bounds.width * window.bounds.height * Self.areaLimit else { return }
        guard let cropped = self.crop(capture, to: rect) else { return }
        budget.panes += 1
        budget.points += area

        let picture = UIImageView(image: cropped)
        picture.isUserInteractionEnabled = false
        // Exactly where it was taken from, at exactly the size it was taken at. Scaling is the
        // one thing that would make the copy differ from the original, so there is none: the
        // picture's frame is the rect it was cut at.
        picture.frame = host.convert(rect, from: window)
        picture.contentMode = .scaleToFill
        // Out of sight until the app is in the background; see `reveal()`.
        picture.isHidden = true
        self.applyShape(of: pane, to: picture)
        host.insertSubview(picture, at: 0)
        self.frozen.append(Frozen(pane: pane, window: window, host: host, picture: picture,
                                  source: capture, rect: rect))
    }

    /// Re-cuts every copy at its pane's current place, and drops the ones whose pane has gone.
    private static func refit() {
        var kept: [Frozen] = []
        for entry in self.frozen {
            guard let pane = entry.pane, let window = entry.window, pane.window === window,
                  entry.picture.superview != nil else {
                entry.picture.image = nil
                entry.picture.removeFromSuperview()
                continue
            }
            let rect = self.rect(of: pane, in: window)
            guard rect.width >= 1.0, rect.height >= 1.0 else {
                entry.picture.image = nil
                entry.picture.removeFromSuperview()
                continue
            }
            if !rect.equalTo(entry.rect), let source = entry.source {
                guard let cropped = self.crop(source, to: rect) else {
                    entry.picture.image = nil
                    entry.picture.removeFromSuperview()
                    continue
                }
                entry.picture.image = cropped
                entry.rect = rect
            }
            // The frame is set every time, moved pane or not: the view it lives in may have been
            // laid out again even when the pane's place on screen has not changed.
            entry.picture.frame = entry.host.convert(rect, from: window)
            self.applyShape(of: pane, to: entry.picture)
            kept.append(entry)
        }
        self.frozen = kept
    }

    private static func releaseSources() {
        for entry in self.frozen {
            entry.source = nil
        }
    }

    /// Where a pane is, in its window, clipped to what is on screen.
    private static func rect(of pane: UIView, in window: UIWindow) -> CGRect {
        return pane.convert(pane.bounds, to: window).intersection(window.bounds)
    }

    /// Where a stand-in goes: under the pane's content, over the pane's material.
    ///
    /// For an effect view that is `contentView`, which is the only place UIKit allows anything
    /// to be put and is exactly the right one. Telegram's legacy pane has no content of its own:
    /// it is one backdrop layer in a clipping view, and a picture added to it lands over it.
    private static func contentView(of pane: UIView) -> UIView {
        if let effect = pane as? UIVisualEffectView {
            return effect.contentView
        }
        return pane
    }

    /// The corners the pane is cut to, given to the picture as well.
    ///
    /// A pane is shaped one of two ways. Telegram's own glass rounds its layer; glass given a
    /// corner configuration on iOS 26 — a capsule, or corners of their own — leaves the layer's
    /// radius at zero and is shaped by the configuration alone. Reading only the layer made
    /// every picture of that second kind a rectangle.
    private static func applyShape(of pane: UIView, to picture: UIImageView) {
        picture.layer.cornerCurve = pane.layer.cornerCurve
        picture.layer.cornerRadius = pane.layer.cornerRadius
        picture.layer.maskedCorners = pane.layer.maskedCorners
        picture.layer.masksToBounds = pane.layer.cornerRadius > 0.0
        #if compiler(>=6.2)
        if #available(iOS 26.0, *), pane.layer.cornerRadius <= 0.0 {
            picture.cornerConfiguration = pane.cornerConfiguration
            picture.clipsToBounds = true
        }
        #endif
    }

    /// Puts the pictures up, once the app is in the background.
    private static func reveal() {
        for entry in self.frozen {
            entry.picture.isHidden = false
        }
    }

    // MARK: - Thawing

    private static func thaw() {
        self.generation &+= 1
        let entries = self.frozen
        self.frozen = []
        for entry in entries {
            entry.picture.image = nil
            entry.picture.removeFromSuperview()
        }
    }

    private static let mediaLayerClasses: [AnyClass] = [
        "AVSampleBufferDisplayLayer", "AVPlayerLayer", "AVCaptureVideoPreviewLayer",
        "CAMetalLayer", "CAEAGLLayer"
    ].compactMap { NSClassFromString($0) }

    private static func canCapture(_ layer: CALayer, deadline: CFTimeInterval) -> Bool {
        guard CACurrentMediaTime() < deadline else { return false }
        if layer.isHidden || layer.opacity <= 0.01 { return true }
        for mediaClass in self.mediaLayerClasses where layer.isKind(of: mediaClass) {
            return false
        }
        for child in layer.sublayers ?? [] {
            if !self.canCapture(child, deadline: deadline) { return false }
        }
        return true
    }

    // MARK: - Finding the panes

    private static func windows() -> [UIWindow] {
        var result: [UIWindow] = []
        for scene in UIApplication.shared.connectedScenes {
            guard let windowScene = scene as? UIWindowScene else { continue }
            guard windowScene.activationState != .background else { continue }
            for window in windowScene.windows where !window.isHidden && window.alpha > 0.01 {
                guard window.bounds.width > 1.0, window.bounds.height > 1.0 else { continue }
                result.append(window)
            }
        }
        return result
    }

    /// Every pane in a window, outermost first.
    ///
    /// A pane's own subtree is not searched: on iOS 26 a `GlassBackgroundView` HOLDS the effect
    /// view that does the work, and freezing both would put two copies where one belongs. A
    /// `UIGlassContainerEffect` is different: it only groups the real glass effects below it, so
    /// it is deliberately skipped and its subtree remains searchable. `LegacyGlassView` is a
    /// pane in its own right on older systems.
    private static func collectPanes(in view: UIView, into result: inout [UIView], deadline: CFTimeInterval) {
        for subview in view.subviews {
            guard result.count < Self.paneLimit, CACurrentMediaTime() < deadline else { return }
            if subview.isHidden || subview.alpha <= 0.02 { continue }
            let size = subview.bounds.size
            if self.isPane(subview) {
                // A hairline or a pane with no area is not worth a picture.
                if size.width >= 16.0, size.height >= 16.0 {
                    result.append(subview)
                }
                continue
            }
            if size.width <= 0.0 || size.height <= 0.0 { continue }
            self.collectPanes(in: subview, into: &result, deadline: deadline)
        }
    }

    /// Telegram's pre-iOS-26 pane. It is a plain view over a private backdrop layer, so there is
    /// no type here to test against — but it is Telegram's own class, and its name is as good a
    /// handle as an import would be. Nothing is called on it: it is only asked whether it is the
    /// view a picture belongs in.
    private static let legacyPaneName = "LegacyGlassView"
    private static let containerEffectName = "UIGlassContainerEffect"

    private static func isPane(_ view: UIView) -> Bool {
        if let effect = view as? UIVisualEffectView {
            guard let current = effect.effect else { return false }
            // The iOS 26 container is only a grouping effect. Its nested glass effects draw
            // the material and must be discovered separately by collectPanes.
            if String(describing: type(of: current)) == self.containerEffectName {
                return false
            }
            return true
        }
        return String(describing: type(of: view)) == self.legacyPaneName
    }

    // MARK: - Pictures

    /// The window exactly as it is on screen, material included.
    private static func capture(window: UIWindow) -> UIImage? {
        let format = UIGraphicsImageRendererFormat.preferred()
        format.opaque = false
        // The screen's own scale, which `preferred()` already carries. A copy taken at fewer
        // pixels than the screen has would be soft where the original is sharp, and softness is
        // the one thing that would give the copy away.
        let renderer = UIGraphicsImageRenderer(bounds: window.bounds, format: format)
        var drawn = false
        let image = renderer.image { _ in
            // The last committed frame already contains the glass that was on screen.
            // Waiting for a new frame blocks UIKit while it starts the exit transition.
            drawn = window.drawHierarchy(in: window.bounds, afterScreenUpdates: false)
        }
        return drawn ? image : nil
    }

    /// The piece of the photograph under `rect`, as a picture of its own.
    ///
    /// Copied out rather than cut: `cropping(to:)` hands back a view into the photograph's own
    /// pixels, so every picture held the whole window's photograph in memory for as long as it
    /// was up, and letting go of the photograph freed nothing. The copy is drawn in the
    /// photograph's own format — its colour range and scale — so it stays the exact copy the
    /// rest of this depends on.
    private static func crop(_ image: UIImage, to rect: CGRect) -> UIImage? {
        guard let source = image.cgImage else { return nil }
        let scale = image.scale
        let pixels = CGRect(x: rect.minX * scale, y: rect.minY * scale,
                            width: rect.width * scale, height: rect.height * scale).integral
        let bounds = CGRect(x: 0.0, y: 0.0, width: CGFloat(source.width), height: CGFloat(source.height))
        let clamped = pixels.intersection(bounds)
        guard clamped.width >= 1.0, clamped.height >= 1.0 else { return nil }
        guard let region = source.cropping(to: clamped) else { return nil }
        let format = image.imageRendererFormat
        format.scale = scale
        format.opaque = false
        let size = CGSize(width: clamped.width / scale, height: clamped.height / scale)
        let copy = UIGraphicsImageRenderer(size: size, format: format).image { _ in
            UIImage(cgImage: region, scale: scale, orientation: .up).draw(in: CGRect(origin: .zero, size: size))
        }
        return copy
    }
}
