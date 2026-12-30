"""Compile the installed companion layout and verify navigation/search boundaries."""
from pathlib import Path
import subprocess
import tempfile
from telegram13_list_check import block


def layout_source(tg):
    source = (tg / 'submodules/AorusGramUI/Sources/Features/AI/AorusAIControllers.swift').read_text()
    method = block(source, '    override func containerLayoutUpdated(')
    return '''import Foundation
#if canImport(CoreGraphics)
import CoreGraphics
#endif
struct UIEdgeInsets { var top: CGFloat; var left: CGFloat; var bottom: CGFloat; var right: CGFloat }
class View { var isHidden = false; var frame = CGRect.zero; var enabled = false }
class Table: View {
    var contentInset = UIEdgeInsets(top: 0, left: 0, bottom: 0, right: 0)
    var verticalScrollIndicatorInsets = UIEdgeInsets(top: 0, left: 0, bottom: 0, right: 0)
}
struct ContainerViewLayout { let size: CGSize; let intrinsicInsets: UIEdgeInsets; let safeInsets: UIEdgeInsets; let statusBarHeight: CGFloat?; let navigationHeight: CGFloat; var inputHeight: CGFloat? = nil }
struct ContainedViewLayoutTransition { func updateFrame(view: View, frame: CGRect) { view.frame = frame } }
enum AorusOldInterface { static var isEnabled = false }
class AorusAITopBar: View {
    static func height(statusBarHeight: CGFloat) -> CGFloat { return statusBarHeight + 60.0 }
    static func canGoBack(from controller: AnyObject) -> Bool { return true }
    var updates = 0
    func update(statusBarHeight: CGFloat, leftInset: CGFloat, rightInset: CGFloat, showsBack: Bool) { updates += 1 }
}
class Controller {
    func containerLayoutUpdated(_ layout: ContainerViewLayout, transition: ContainedViewLayoutTransition) {}
    func navigationLayout(layout: ContainerViewLayout) -> (navigationFrame: CGRect, visible: Bool) {
        return (CGRect(x: 0, y: 0, width: layout.size.width, height: layout.navigationHeight), true)
    }
}
class InsetView: View {
    var sideSafeInsets: (left: CGFloat, right: CGFloat) = (0, 0)
    var measurements = 0
    func height(forWidth width: CGFloat) -> CGFloat {
        measurements += 1
        return width < 360 ? 92 : 60
    }
}
class Companion: Controller {
    let garland = View(), flurry = View()
    var winterLayout: ContainerViewLayout?
    let searchField = View(), tableView = Table(), topBar = AorusAITopBar()
    let listHeader = InsetView(), emptyView = InsetView()
''' + method + '''
}
var checks = 0
func expect(_ value: Bool, _ label: String) { checks += 1; if !value { fatalError(label) } }
let owner = Companion()
for old in [false, true] { for width: CGFloat in [320, 390, 844] { for height: CGFloat in [300, 844] {
    for nav: CGFloat in [44, 88, 96] { for bottom: CGFloat in [0, 34] { for side: CGFloat in [0, 47] {
        AorusOldInterface.isEnabled = old
        let statusBar: CGFloat = nav - 44
        var layout = ContainerViewLayout(size: CGSize(width: width, height: height), intrinsicInsets: UIEdgeInsets(top: 0, left: 0, bottom: bottom, right: 0), safeInsets: UIEdgeInsets(top: 0, left: side, bottom: 0, right: side), statusBarHeight: statusBar, navigationHeight: nav)
        owner.flurry.enabled = false
        let previous = owner.listHeader.measurements
        let previousBarUpdates = owner.topBar.updates
        owner.containerLayoutUpdated(layout, transition: ContainedViewLayoutTransition())
        if old {
            expect(owner.searchField.frame.minY - nav == 12, "classic search clears the navigation plate")
            expect(owner.topBar.updates == previousBarUpdates, "the classic interface keeps Telegram's bar")
        } else {
            expect(owner.searchField.frame.minY == statusBar + 60 && owner.topBar.frame.height == statusBar + 60, "search sits under the glass bar of the screen's own")
            expect(owner.topBar.updates == previousBarUpdates + 1 && owner.topBar.frame.width == width, "the glass bar is laid out with the screen")
        }
        expect(owner.tableView.frame.minY == owner.listHeader.frame.maxY && owner.listHeader.frame.minY == owner.searchField.frame.maxY + 12 && owner.tableView.frame.maxY == height, "list never overlays search and reaches the available bottom")
        expect(owner.searchField.frame.minX == 16 + side && owner.searchField.frame.width == max(0, width - 32 - 2 * side) && owner.searchField.frame.height == 38 && owner.listHeader.frame.width == width, "rotation retains search dimensions inside the safe area and remeasures rows")
        expect(owner.listHeader.sideSafeInsets.left == side && owner.listHeader.sideSafeInsets.right == side && owner.emptyView.sideSafeInsets.left == side && owner.emptyView.sideSafeInsets.right == side, "the greeting and the starters keep clear of the notch")
        expect(owner.tableView.frame.minX == 0 && owner.tableView.frame.width == width, "the list itself still runs from edge to edge")
        expect(owner.tableView.contentInset.bottom == bottom + 12 && owner.listHeader.measurements == previous + 1, "safe area and table accessories update on each layout")
        let inactiveTop = owner.searchField.frame.minY
        owner.flurry.enabled = true
        owner.containerLayoutUpdated(layout, transition: ContainedViewLayoutTransition())
        expect(owner.garland.frame.minY == inactiveTop && owner.garland.frame.maxY == owner.searchField.frame.minY, "garland clears the title and search")
        expect(owner.garland.isHidden == (owner.garland.frame.height == 0), "hide decorations when the available height collapses")
        expect(owner.garland.frame.minX >= side && owner.garland.frame.maxX <= width - side, "garland stays inside the safe area")
        expect(owner.flurry.frame == CGRect(origin: .zero, size: layout.size), "home snowfall spans the entire screen")
        expect(owner.listHeader.frame.minY == owner.searchField.frame.maxY + 12 && owner.tableView.frame.minY == owner.listHeader.frame.maxY, "fixed welcome clears search and rows")
        expect(owner.tableView.frame.height >= 0 && owner.tableView.frame.maxY == height, "list remains visible")
        if height > 440 {
            expect(!owner.listHeader.isHidden && owner.listHeader.frame.height == (width < 360 ? 92 : 60), "greeting is measured outside table")
            expect(owner.garland.frame.height == 68, "regular height shows garland")
        }
        layout.inputHeight = height > 440 ? 320 : 132
        owner.containerLayoutUpdated(layout, transition: ContainedViewLayoutTransition())
        expect(owner.tableView.contentInset.bottom == (layout.inputHeight ?? 0) + 12, "last result scrolls above keyboard")
        expect(owner.tableView.frame.minY == owner.listHeader.frame.maxY, "keyboard never overlaps pinned greeting with rows")
    } } }
} } }
print("Telegram 13 companion search layout passed: \\(checks) assertions")
'''


def check_companion_layout(tg, swiftc):
    with tempfile.TemporaryDirectory(prefix='aorus-companion-layout-') as directory:
        work = Path(directory)
        fixture = work / 'Layout.swift'
        fixture.write_text(layout_source(tg))
        subprocess.run([swiftc, '-warnings-as-errors', '-module-cache-path', str(work / 'cache'), str(fixture), '-o', str(work / 'layout')], check=True)
        subprocess.run([str(work / 'layout')], check=True)
