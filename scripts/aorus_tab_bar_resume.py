"""Settle interrupted gestures and restore the appropriate tab bar on resume."""
from pathlib import Path
from aorus_attachment_drafts import edit


SETTLE = '''        /// AorusGram: a finger on the bar lifts the lens over the tab under it. When the app is sent
        /// away with the lens still up -- a swipe home begun on the bar -- it is put down at once,
        /// while the app still runs, rather than left to an animation that would end in the
        /// background.
        public func aorusSettleLens() {
            guard self.selectionGestureState != nil else {
                return
            }
            self.selectionGestureState = nil
            self.state?.updated(transition: .immediate, isLocal: true)
        }

'''

REBUILD = '''    // The capsule can be left half lifted when a swipe home starts on the bar.
    // Rebuild it under the old icons. Interface 2.0 can refresh its flat backdrop in place.
    private func aorusRebuildAfterBackground() {
        guard !self.aorusIsPreview, let layoutResult = self.layoutResult else {
            return
        }
        if AorusOldInterface.isEnabled {
            guard let previous = self.aorusClassicTabBar, previous.supernode === self else {
                return
            }
            self.aorusClassicTabBar = nil
            self.aorusClassicSeparator = nil
            let _ = self.updateImpl(params: layoutResult.params, transition: .immediate)
            if let current = self.aorusClassicTabBar, current !== previous {
                self.insertSubnode(current, belowSubnode: previous)
            }
            // The classic bar draws its animated icon off the main thread.
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.35, execute: { [weak previous] in
                previous?.removeFromSupernode()
            })
            return
        }
        guard let previous = self.tabBarView.view, previous.superview === self.view else {
            return
        }
        // An open search keeps its field and its keyboard: that bar is left as it is.
        if self.currentController?.tabBarSearchState?.isActive == true {
            return
        }
        self.tabBarView = ComponentView()
        let _ = self.updateImpl(params: layoutResult.params, transition: .immediate)
        if let current = self.tabBarView.view, current !== previous {
            self.view.insertSubview(current, belowSubview: previous)
        }
        // The new bar's animated icons are drawn on the main queue after the pass that asked for
        // them, and its glass with the frame after that.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.15, execute: { [weak previous] in
            previous?.removeFromSuperview()
        })
    }

'''

OBSERVERS = '''        let aorusCenter = NotificationCenter.default
        self.aorusLifecycleObservers = [
            aorusCenter.addObserver(forName: UIApplication.willResignActiveNotification, object: nil, queue: .main) { [weak self] _ in
                (self?.tabBarView.view as? TabBarComponent.View)?.aorusSettleLens()
            },
            aorusCenter.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { [weak self] _ in
                self?.aorusWasInBackground = true
            },
            aorusCenter.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in
                guard let self, self.aorusWasInBackground else {
                    return
                }
                self.aorusWasInBackground = false
                self.aorusRebuildAfterBackground()
            }
        ]
'''


def _patch_interrupted_navigation(tg: Path) -> None:
    # UIKit does not guarantee a final gesture callback before a scene is suspended.
    # Keep ownership with the native cancellation paths, including card/vertical pops.
    path = tg / 'submodules/Display/Source/Navigation/NavigationContainer.swift'
    s = path.read_text()
    s = edit(s, '        super.didLoad()\n', '''        super.didLoad()
        for name in [UIApplication.willResignActiveNotification, UIApplication.didEnterBackgroundNotification] {
            NotificationCenter.default.addObserver(self, selector: #selector(self.aorusInterruptPop(_:)), name: name, object: nil)
        }
''', 'navigation interruption observers')
    anchor = '    @objc private func panGesture(_ recognizer: UIPanGestureRecognizer) {'
    s = edit(s, anchor, '''    @objc private func aorusInterruptPop(_ notification: Notification) {
        guard let interrupted = self.interactivePop?.transition else { return }
        // End on the original screen. A committed transition has already released interactivePop.
        self.interactivePopEnded(translation: 0.0, velocity: 0.0, isCancelled: true)
        if let pan = self.panRecognizer, pan.state == .began || pan.state == .changed {
            pan.cancel()
        }
        // Finish the native cancellation while the display clock still runs.
        // Never force-complete a new transition started by a lifecycle callback.
        if self.state.transition === interrupted, self.interactivePop == nil {
            interrupted.coordinator.performCompletion(completion: {})
        }
    }

''' + anchor, 'release interrupted interactive navigation')
    s = edit(s, '''        case .ended, .cancelled:
            self.interactivePopEnded(translation: translation.x, velocity: velocity.x, isCancelled: recognizer.state == .cancelled, translationY: translation.y)''',
             '''        case .ended, .cancelled, .failed:
            guard self.interactivePop?.isVertical != true else { return }
            self.interactivePopEnded(translation: translation.x, velocity: velocity.x, isCancelled: recognizer.state != .ended, translationY: translation.y)''',
             'handle failed interactive navigation')
    # An old cancellation must not end a different transition started during resume.
    s = edit(s, '''[weak self] in
                    guard let strongSelf = self, let transition = strongSelf.state.transition else {''',
             '''[weak self, weak transition] in
                    // A previous cancellation cannot dismiss a new transition.
                    guard let strongSelf = self, let transition, strongSelf.state.transition === transition else {''',
             'guard both swipe cancellation completions', count=2)
    path.write_text(s)

    path = tg / 'submodules/TabBarUI/Sources/TabBarController.swift'
    s = path.read_text()
    s = edit(s, '        super.init(navigationBarPresentationData: nil)\n', '''        super.init(navigationBarPresentationData: nil)
        for name in [UIApplication.willResignActiveNotification, UIApplication.didEnterBackgroundNotification] {
            NotificationCenter.default.addObserver(self, selector: #selector(self.aorusInterruptTabs(_:)), name: name, object: nil)
        }
''', 'tab interruption observers')
    anchor = '    @objc private func tabSwipeGesture(_ recognizer: InteractiveTransitionGestureRecognizer) {'
    s = edit(s, anchor, '''    @objc private func aorusInterruptTabs(_ notification: Notification) {
        // Going home need not call viewWillDisappear. Do not replay a pending tap on return.
        self.pendingControllerDisposable.set(nil)
        self.finishTabSwipeImmediately()
        self.completeTabSelectionTransitions()
    }

''' + anchor, 'finish interrupted tab transitions')
    s = edit(s, '        case .cancelled:\n            self.endTabSwipe(velocity: 0.0, cancelled: true)',
             '        case .cancelled, .failed:\n            self.endTabSwipe(velocity: 0.0, cancelled: true)',
             'failed tab swipe')
    path.write_text(s)


def patch_tab_bar_resume(tg: Path) -> None:
    _patch_interrupted_navigation(tg)
    path = tg / 'submodules/TelegramUI/Components/TabBarComponent/Sources/TabBarComponent.swift'
    s = path.read_text()
    s = edit(s, '        public func frameForItem(at index: Int) -> CGRect? {\n', SETTLE + '        public func frameForItem(at index: Int) -> CGRect? {\n', 'glass bar settles its lens')
    path.write_text(s)

    path = tg / 'submodules/TabBarUI/Sources/TabBarContollerNode.swift'
    s = path.read_text()
    s = edit(s, '    private let tabBarView = ComponentView<Empty>()\n', '    private var tabBarView = ComponentView<Empty>()\n', 'replaceable glass bar')
    s = edit(s, '    private var aorusSettingsObserver: NSObjectProtocol?\n', '    private var aorusSettingsObserver: NSObjectProtocol?\n    private var aorusLifecycleObservers: [NSObjectProtocol] = []\n    private var aorusWasInBackground = false\n', 'tab bar lifecycle state')
    s = edit(s, '''            self.updateTheme(self.aorusBaseTheme)
        }
''', '''            self.updateTheme(self.aorusBaseTheme)
        }
''' + OBSERVERS, 'tab bar lifecycle observers')
    s = edit(s, '        if let observer = self.aorusSettingsObserver { NotificationCenter.default.removeObserver(observer) }\n', '        if let observer = self.aorusSettingsObserver { NotificationCenter.default.removeObserver(observer) }\n        self.aorusLifecycleObservers.forEach { NotificationCenter.default.removeObserver($0) }\n', 'tab bar lifecycle observers removed')
    s = edit(s, '    func updateTheme(_ theme: PresentationTheme) {\n', REBUILD + '    func updateTheme(_ theme: PresentationTheme) {\n', 'tab bar rebuilt after the background')
    path.write_text(s)


def verify_tab_bar_resume(tg: Path) -> list:
    problems = []
    native = (tg / 'submodules/TelegramUI/Components/TabBarComponent/Sources/TabBarComponent.swift').read_text()
    if 'public func aorusSettleLens()' not in native:
        problems.append('TabBarComponent: the lens is not settled before the app goes away')
    controller = (tg / 'submodules/TabBarUI/Sources/TabBarContollerNode.swift').read_text()
    for marker in ('private var tabBarView = ComponentView<Empty>()', 'private func aorusRebuildAfterBackground()', 'self.aorusRebuildAfterBackground()', 'aorusSettleLens()', 'UIApplication.didEnterBackgroundNotification', 'self.aorusLifecycleObservers.forEach'):
        if marker not in controller:
            problems.append('TabBarContollerNode: missing ' + marker)
    return problems
