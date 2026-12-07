import Foundation
import UIKit
import AorusGram

/// The live view tree, as a plugin can read and change it.
///
/// The selector language is the small one the contract describes: a class name, `>` for a
/// direct child, and `[attr=value]` to narrow. It is matched against `UIView` only — a node
/// in Telegram's display hierarchy that has no view is not something a plugin can point at,
/// and pretending otherwise would mean a selector that matches nothing for reasons nobody
/// can see.
///
/// What can be changed is a whitelist, and stays one. A plugin that could set any property
/// on any view could set `frame` on the message list and leave somebody with an app that
/// draws nothing and no way to find out why.
enum AorusPluginViewTree {
    private static let maximumMatches = 64
    private static let maximumDepth = 40

    private struct Step {
        let className: String
        let attribute: (name: String, value: String)?
        let directChild: Bool
    }

    /// `ChatHeaderTitleNode > UIImageView[name=pin]` becomes two steps, the second a direct
    /// child of the first.
    private static func parse(_ selector: String) -> [Step]? {
        let trimmed = selector.trimmingCharacters(in: .whitespaces)
        guard !trimmed.isEmpty, trimmed.count <= 256 else { return nil }
        var steps: [Step] = []
        var directChild = false
        // Split on `>` first, then on whitespace inside each part, so both forms of descent
        // are one pass.
        for chunk in trimmed.components(separatedBy: ">") {
            let parts = chunk.split(whereSeparator: { $0 == " " || $0 == "\t" }).map(String.init)
            guard !parts.isEmpty else { return nil }
            for (index, part) in parts.enumerated() {
                var name = part
                var attribute: (name: String, value: String)?
                if let open = part.firstIndex(of: "["), part.hasSuffix("]") {
                    name = String(part[part.startIndex ..< open])
                    let inner = String(part[part.index(after: open) ..< part.index(before: part.endIndex)])
                    guard let equals = inner.firstIndex(of: "=") else { return nil }
                    attribute = (
                        name: String(inner[inner.startIndex ..< equals]),
                        value: String(inner[inner.index(after: equals)...])
                    )
                }
                guard !name.isEmpty, name.count <= 64,
                      name.allSatisfy({ $0.isLetter || $0.isNumber || $0 == "_" }) else { return nil }
                // Only the first part after a `>` is the direct child; the rest of that
                // chunk is ordinary descent again.
                steps.append(Step(className: name, attribute: attribute, directChild: directChild && index == 0))
            }
            directChild = true
        }
        return steps.isEmpty ? nil : steps
    }

    private static func matches(_ view: UIView, _ step: Step) -> Bool {
        let name = String(describing: type(of: view))
        guard name == step.className || name.hasSuffix("." + step.className) else { return false }
        guard let attribute = step.attribute else { return true }
        switch attribute.name {
        case "name", "accessibilityIdentifier":
            return view.accessibilityIdentifier == attribute.value
        case "label", "accessibilityLabel":
            return view.accessibilityLabel == attribute.value
        case "tag":
            return String(view.tag) == attribute.value
        case "text":
            return (view as? UILabel)?.text == attribute.value
        case "hidden":
            return String(view.isHidden) == attribute.value
        default:
            return false
        }
    }

    private static func resolve(_ selector: String) -> [UIView] {
        guard let steps = parse(selector) else { return [] }
        // Every scene's windows, not the deprecated flat list.
        var frontier: [UIView] = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.flatMap { $0.windows }.filter { !$0.isHidden }
        for (index, step) in steps.enumerated() {
            var next: [UIView] = []
            for view in frontier {
                // The first step is matched against the windows themselves as well as their
                // contents, so `UIWindow` is a selector that means something.
                if index == 0, matches(view, step) {
                    next.append(view)
                }
                collect(in: view, step: step, depth: 0, into: &next)
                if next.count >= maximumMatches { break }
            }
            frontier = Array(next.prefix(maximumMatches))
            if frontier.isEmpty { return [] }
        }
        return frontier
    }

    private static func collect(in view: UIView, step: Step, depth: Int, into result: inout [UIView]) {
        guard depth < maximumDepth, result.count < maximumMatches else { return }
        for subview in view.subviews {
            if matches(subview, step) {
                result.append(subview)
                if result.count >= maximumMatches { return }
            }
            // A direct-child step does not descend past the children it was given.
            if !step.directChild {
                collect(in: subview, step: step, depth: depth + 1, into: &result)
            }
        }
    }

    static func query(selector: String) -> [[String: Any]] {
        return resolve(selector).map { view in
            var item: [String: Any] = [
                "class": String(describing: type(of: view)),
                "hidden": NSNumber(value: view.isHidden),
                "alpha": NSNumber(value: Double(view.alpha)),
                "width": NSNumber(value: Double(view.bounds.width)),
                "height": NSNumber(value: Double(view.bounds.height)),
                "children": NSNumber(value: view.subviews.count),
            ]
            if let identifier = view.accessibilityIdentifier { item["name"] = identifier }
            if let label = (view as? UILabel)?.text { item["text"] = label }
            return item
        }
    }

    /// The whitelist from the contract, and nothing else. A property this does not know is
    /// ignored rather than refused: a plugin written against a later build should do less
    /// here, not fail here.
    static func mutate(selector: String, patch: [String: Any]) -> Int {
        let views = resolve(selector)
        for view in views {
            if let hidden = patch["hidden"] as? NSNumber { view.isHidden = hidden.boolValue }
            if let alpha = patch["alpha"] as? NSNumber {
                view.alpha = CGFloat(min(1.0, max(0.0, alpha.doubleValue)))
            }
            if let text = patch["text"] as? String, let label = view as? UILabel {
                label.text = String(text.prefix(512))
            }
            if let hex = patch["color"] as? String, let color = AorusPluginOverlay.normalizedColor(hex).flatMap(uiColor) {
                // On a label the colour anybody means is the text; on anything else it is
                // the background, which is the rule the contract states.
                if let label = view as? UILabel { label.textColor = color } else { view.backgroundColor = color }
            }
            if let radius = patch["cornerRadius"] as? NSNumber {
                view.layer.cornerRadius = CGFloat(min(200.0, max(0.0, radius.doubleValue)))
                view.layer.masksToBounds = view.layer.cornerRadius > 0.0
            }
            if let border = patch["border"] as? NSNumber {
                view.layer.borderWidth = CGFloat(min(20.0, max(0.0, border.doubleValue)))
            }
            if let hex = patch["borderColor"] as? String, let color = AorusPluginOverlay.normalizedColor(hex).flatMap(uiColor) {
                view.layer.borderColor = color.cgColor
            }
            if let enabled = patch["userInteractionEnabled"] as? NSNumber {
                view.isUserInteractionEnabled = enabled.boolValue
            }
        }
        return views.count
    }

    private static func uiColor(_ hex: String) -> UIColor? {
        guard let value = UInt32(hex, radix: 16) else { return nil }
        return UIColor(
            red: CGFloat((value >> 16) & 0xff) / 255.0,
            green: CGFloat((value >> 8) & 0xff) / 255.0,
            blue: CGFloat(value & 0xff) / 255.0,
            alpha: 1.0
        )
    }
}

/// The five places a plugin can get between the app and what it was about to do.
///
/// The chain is the one the contract describes — every `before`, then at most one `replace`,
/// then the original, then every `after` — with one deliberate difference: it does not block.
///
/// A plugin's code runs on its own queue in its own virtual machine, and these sites are
/// reached on the main thread in the middle of handling a tap. Asking a plugin a question
/// and waiting for the answer would mean blocking the main thread on a queue that may itself
/// be waiting on the main thread, which is a deadlock with a person holding a phone at the
/// other end of it. So the chain runs asynchronously and the original is performed when it
/// finishes, a few milliseconds later than it otherwise would have been. Nobody can see
/// those milliseconds; everybody would see the deadlock.
///
/// A site nobody has hooked costs one dictionary lookup and then calls straight through,
/// synchronously, exactly as before.
public final class AorusPluginHookBroker {
    public static let shared = AorusPluginHookBroker()

    /// The catalogue, which `hook.list()` answers with.
    public static let sites: [String] = [
        "chat.openMessage",
        "chat.startEdit",
        "chat.openPeer",
        "chat.openMessageContextMenu",
        "chat.updateMessageReaction",
    ]

    private let lock = NSLock()
    /// site -> mode -> plugin ids, in registration order.
    private var registrations: [String: [String: [String]]] = [:]
    /// Sites whose chain is running right now. A handler that reaches the same site again
    /// runs the original and nothing else, which is the recursion guard the contract asks
    /// for and also the only thing that terminates.
    private var running = Set<String>()

    private init() {}

    func define(pluginId: String, site: String, mode: String, enabled: Bool) {
        guard Self.sites.contains(site), ["before", "after", "replace"].contains(mode) else { return }
        lock.lock()
        var bySite = registrations[site] ?? [:]
        var ids = bySite[mode] ?? []
        ids.removeAll { $0 == pluginId }
        if enabled { ids.append(pluginId) }
        bySite[mode] = ids
        registrations[site] = bySite
        lock.unlock()
    }

    public func removePlugin(_ pluginId: String) {
        lock.lock()
        for (site, var bySite) in registrations {
            for (mode, var ids) in bySite {
                ids.removeAll { $0 == pluginId }
                bySite[mode] = ids
            }
            registrations[site] = bySite
        }
        lock.unlock()
    }

    private func ids(_ site: String, _ mode: String) -> [String] {
        lock.lock(); defer { lock.unlock() }
        return registrations[site]?[mode] ?? []
    }

    /// Whether anything at all is registered for this site. The fast path out.
    public func isHooked(_ site: String) -> Bool {
        lock.lock(); defer { lock.unlock() }
        guard let bySite = registrations[site] else { return false }
        return bySite.values.contains { !$0.isEmpty }
    }

    /// Runs the chain around `original`.
    ///
    /// `original` is called exactly once unless a plugin cancelled or replaced it, and never
    /// more than once whatever the plugins do.
    public func run(site: String, args: [String: Any], original: @escaping () -> Void) {
        lock.lock()
        let reentrant = running.contains(site)
        lock.unlock()
        guard !reentrant, isHooked(site) else {
            original()
            return
        }
        lock.lock(); running.insert(site); lock.unlock()

        let before = ids(site, "before")
        let replace = ids(site, "replace").last
        let after = ids(site, "after")
        var payload = args
        payload["site"] = site

        let manager = AorusPluginRuntimeManager.shared
        // Every `before` is asked at once and given a deadline. One plugin that is slow
        // should not hold up the tap for everybody; one that is broken should not hold it up
        // at all, which is what the deadline is for.
        manager.askHooks(pluginIds: before, mode: "before", payload: payload) { [weak self] answers in
            guard let self else { return }
            let cancelled = answers.contains { ($0["cancel"] as? NSNumber)?.boolValue == true }
            let finish = {
                self.lock.lock(); self.running.remove(site); self.lock.unlock()
                if !after.isEmpty {
                    manager.askHooks(pluginIds: after, mode: "after", payload: payload) { _ in }
                }
            }
            if cancelled {
                finish()
                return
            }
            if let replace {
                // The replacing plugin's handler is the action. Nothing else runs.
                manager.askHooks(pluginIds: [replace], mode: "replace", payload: payload) { _ in finish() }
                return
            }
            original()
            finish()
        }
    }
}

/// Exposes selected UIKit values without giving plugins access to the Objective-C runtime.
enum AorusPluginObjCBridge {
    private struct Handle {
        let className: String
        let isClass: Bool
    }

    private static let handleLock = NSLock()
    private static var handles: [String: [String: Handle]] = [:]

    static func clear(pluginId: String) {
        handleLock.lock()
        handles.removeValue(forKey: pluginId)
        handleLock.unlock()
    }

    private static func issueHandle(pluginId: String, name: String, isClass: Bool) -> [String: Any] {
        handleLock.lock()
        defer { handleLock.unlock() }
        var owned = handles[pluginId] ?? [:]
        if let existing = owned.first(where: { $0.value.className == name && $0.value.isClass == isClass }) {
            return ["handle": existing.key, "class": name, "isClass": isClass]
        }
        let token = "objc-" + UUID().uuidString
        owned[token] = Handle(className: name, isClass: isClass)
        handles[pluginId] = owned
        return ["handle": token, "class": name, "isClass": isClass]
    }

    private static func ownedHandle(pluginId: String, token: String) -> Handle? {
        handleLock.lock()
        defer { handleLock.unlock() }
        return handles[pluginId]?[token]
    }

    static func perform(pluginId: String, action: String, payload: [String: Any]) -> Result<[String: Any], Error> {
        switch action {
        case "objc.cls", "objc.inst":
            guard let name = payload["className"] as? String, AorusPluginObjCDenylist.isAllowedClass(name) else {
                return .failure(AorusPluginRequestError("Class is not available to plugins"))
            }
            return .success(issueHandle(pluginId: pluginId, name: name, isClass: action == "objc.cls"))

        case "objc.call", "objc.get", "objc.ivar":
            let isCall = action == "objc.call"
            guard let token = payload[isCall ? "receiver" : "object"] as? String,
                  let handle = ownedHandle(pluginId: pluginId, token: token),
                  let name = payload[isCall ? "selector" : "name"] as? String,
                  !isCall || (payload["args"] as? [Any])?.isEmpty == true else {
                return .failure(AorusPluginRequestError("Invalid runtime handle or arguments"))
            }
            if isCall && handle.isClass && AorusPluginObjCDenylist.singletonSelector(for: handle.className) == name {
                return .success(issueHandle(pluginId: pluginId, name: handle.className, isClass: false))
            }
            guard !handle.isClass, let value = readValue(className: handle.className, name: name) else {
                return .failure(AorusPluginRequestError("Property is not available to plugins"))
            }
            return .success(["ok": true, "value": value])

        default:
            return .failure(AorusPluginRequestError("Runtime writes and arbitrary calls are unavailable"))
        }
    }

    private static func readValue(className: String, name: String) -> Any? {
        guard AorusPluginObjCDenylist.isReadable(className: className, name: name) else { return nil }
        switch (className, name) {
        case ("UIDevice", "model"): return UIDevice.current.model
        case ("UIDevice", "systemName"): return UIDevice.current.systemName
        case ("UIDevice", "systemVersion"): return UIDevice.current.systemVersion
        case ("UIDevice", "userInterfaceIdiom"): return UIDevice.current.userInterfaceIdiom.rawValue
        case ("UIDevice", "name"): return UIDevice.current.name
        case ("UIDevice", "orientation"): return UIDevice.current.orientation.rawValue
        case ("UIScreen", "scale"): return UIScreen.main.scale
        case ("UIScreen", "bounds"):
            let bounds = UIScreen.main.bounds
            return ["x": bounds.origin.x, "y": bounds.origin.y, "width": bounds.width, "height": bounds.height]
        case ("UIScreen", "nativeScale"): return UIScreen.main.nativeScale
        case ("UIScreen", "nativeBounds"):
            let bounds = UIScreen.main.nativeBounds
            return ["x": bounds.origin.x, "y": bounds.origin.y, "width": bounds.width, "height": bounds.height]
        case ("UIScreen", "maximumFramesPerSecond"): return UIScreen.main.maximumFramesPerSecond
        case ("UIScreen", "brightness"): return Double(UIScreen.main.brightness)
        case ("UIApplication", "preferredContentSizeCategory"):
            return UIApplication.shared.preferredContentSizeCategory.rawValue
        case ("UIApplication", "applicationState"):
            return UIApplication.shared.applicationState.rawValue
        case ("UIApplication", "userInterfaceLayoutDirection"):
            return UIApplication.shared.userInterfaceLayoutDirection.rawValue
        default: return nil
        }
    }
}
