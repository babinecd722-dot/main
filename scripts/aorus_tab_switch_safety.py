"""Prevent rapid tab switching (especially Chats <-> Wall) from crashing the app.

Root causes fixed:
1. Telegram's non-AppStore build installs `tabBarItemDebugTapAction = { preconditionFailure("debug tap") }`
   on ChatListController, and TabBarController's `debugTapCounter` counts ANY tab taps within 0.4s
   regardless of which tab was tapped. Alternating Chats <-> Wall 5 times (= 10 rapid taps) lands
   tap #10 on Chats and triggers `preconditionFailure("debug tap")`.
2. TabBarController.updateSelectedIndex did not flush prior in-flight 0.1s `TabSelectionTransition`
   entries, allowed `transitionScale` division by zero on zero-height views, and did not bounds-check
   `index` in `itemSelected`.
3. TabBarControllerNode.setCurrentController inserted `currentControllerNode` above `previousNode`
   without verifying `previousNode.supernode === self` (unlike `insertNeighbourController`).
4. A delayed ready callback could select a different tab after removal or reordering.
"""
from pathlib import Path
from aorus_attachment_drafts import edit


CHAT_LIST_DEBUG_OLD = """        if enableDebugActions {
            self.tabBarItemDebugTapAction = {
                preconditionFailure("debug tap")
            }
        }
"""

CHAT_LIST_DEBUG_NEW = """        // AorusGram: never trigger Telegram's intentional debug-tap crash on sideloaded builds.
        let _ = enableDebugActions
"""


def patch_tab_switch_safety(tg: Path) -> None:
    chat_list = tg / "submodules/ChatListUI/Sources/ChatListController.swift"
    s = chat_list.read_text(encoding="utf-8")
    s = edit(
        s,
        CHAT_LIST_DEBUG_OLD,
        CHAT_LIST_DEBUG_NEW,
        "ChatListController debug tap crash trap",
    )
    chat_list.write_text(s, encoding="utf-8")

    tab_controller = tg / "submodules/TabBarUI/Sources/TabBarController.swift"
    s = tab_controller.read_text(encoding="utf-8")
    s = edit(
        s,
        "    private var debugTapCounter: (Double, Int) = (0.0, 0)\n",
        "    private var debugTapCounter: (Double, Int, Int) = (0.0, 0, -1)\n",
        "TabBarController debugTapCounter tracks tab index",
    )
    s = edit(
        s,
        "                // A tap on the bar ends a swipe between tabs where it is.\n"
        "                strongSelf.finishTabSwipeImmediately()\n",
        "                // A tap on the bar ends a swipe between tabs where it is.\n"
        "                strongSelf.finishTabSwipeImmediately()\n"
        "                guard index >= 0 && index < strongSelf.controllers.count else {\n"
        "                    return\n"
        "                }\n",
        "TabBarController itemSelected index bounds guard",
    )
    # Layout and readiness can outlive the tapped tab. A replacement at the same
    # index must not inherit the tap, even if the original controller is still alive.
    s = edit(
        s,
        "                guard index >= 0 && index < strongSelf.controllers.count else {\n"
        "                    return\n"
        "                }\n",
        "                guard index >= 0 && index < strongSelf.controllers.count else {\n"
        "                    return\n"
        "                }\n"
        "                let targetController = strongSelf.controllers[index]\n",
        "TabBarController original tap target",
    )
    s = edit(
        s,
        "                    strongSelf.controllers[index].containerLayoutUpdated(updatedLayout, transition: .immediate)\n",
        "                    targetController.containerLayoutUpdated(updatedLayout, transition: .immediate)\n",
        "TabBarController layout for the tapped controller",
    )
    s = edit(
        s,
        "                strongSelf.pendingControllerDisposable.set((strongSelf.controllers[index].ready.get()\n"
        "                |> deliverOnMainQueue).start(next: { _ in\n"
        "                    if let strongSelf = self {\n",
        "                strongSelf.pendingControllerDisposable.set((targetController.ready.get()\n"
        "                |> filter { $0 }\n"
        "                |> take(1)\n"
        "                |> deliverOnMainQueue).start(next: { [weak targetController] _ in\n"
        "                    if let strongSelf = self, let targetController,\n"
        "                       strongSelf.controllers.indices.contains(index), strongSelf.controllers[index] === targetController {\n",
        "TabBarController ignores stale tab readiness",
    )
    s = edit(
        s,
        "                if strongSelf.debugTapCounter.0 < timestamp - 0.4 {\n"
        "                    strongSelf.debugTapCounter.0 = timestamp\n"
        "                    strongSelf.debugTapCounter.1 = 0\n"
        "                }\n",
        "                if strongSelf.debugTapCounter.0 < timestamp - 0.4 || strongSelf.debugTapCounter.2 != index {\n"
        "                    strongSelf.debugTapCounter.0 = timestamp\n"
        "                    strongSelf.debugTapCounter.1 = 0\n"
        "                    strongSelf.debugTapCounter.2 = index\n"
        "                }\n",
        "TabBarController debugTapCounter resets on tab switch",
    )
    s = edit(
        s,
        "        // A selection made any other way ends a swipe between tabs where it is.\n"
        "        self.finishTabSwipeImmediately()\n",
        "        // A selection made any other way ends a swipe between tabs where it is.\n"
        "        self.finishTabSwipeImmediately()\n"
        "        self.completeTabSelectionTransitions()\n",
        "TabBarController flushes overlapping tab transitions",
    )
    s = edit(
        s,
        "        if let currentView = self.currentController?.view {\n"
        "            transitionScale = (currentView.frame.height - 3.0) / currentView.frame.height\n"
        "        }\n",
        "        if let currentView = self.currentController?.view, currentView.frame.height > 3.0 {\n"
        "            transitionScale = (currentView.frame.height - 3.0) / currentView.frame.height\n"
        "        }\n",
        "TabBarController safe transitionScale height guard",
    )
    tab_controller.write_text(s, encoding="utf-8")

    tab_node = tg / "submodules/TabBarUI/Sources/TabBarContollerNode.swift"
    s = tab_node.read_text(encoding="utf-8")
    s = edit(
        s,
        "                if let previousNode {\n"
        "                    self.insertSubnode(currentControllerNode, aboveSubnode: previousNode)\n"
        "                } else {\n",
        "                if let previousNode, previousNode !== currentControllerNode, previousNode.supernode === self {\n"
        "                    self.insertSubnode(currentControllerNode, aboveSubnode: previousNode)\n"
        "                } else {\n",
        "TabBarControllerNode guards previousNode supernode before insertSubnode",
    )
    tab_node.write_text(s, encoding="utf-8")
    print("TabSwitchSafety: disabled debug-tap crash and hardened rapid tab switching")


def verify_tab_switch_safety(tg: Path) -> list:
    problems = []
    chat_list = (tg / "submodules/ChatListUI/Sources/ChatListController.swift").read_text(encoding="utf-8")
    if 'preconditionFailure("debug tap")' in chat_list:
        problems.append("ChatListController: debug tap preconditionFailure trap is still present")
    if "let _ = enableDebugActions" not in chat_list:
        problems.append("ChatListController: missing debug-tap crash removal marker")

    tab_controller = (tg / "submodules/TabBarUI/Sources/TabBarController.swift").read_text(encoding="utf-8")
    for marker in (
        "private var debugTapCounter: (Double, Int, Int) = (0.0, 0, -1)",
        "guard index >= 0 && index < strongSelf.controllers.count else {",
        "pendingControllerDisposable.set((targetController.ready.get()",
        "strongSelf.controllers.indices.contains(index), strongSelf.controllers[index] === targetController",
        "strongSelf.debugTapCounter.2 != index",
        "self.completeTabSelectionTransitions()",
        "currentView.frame.height > 3.0",
    ):
        if marker not in tab_controller:
            problems.append("TabBarController: missing " + marker)

    tab_node = (tg / "submodules/TabBarUI/Sources/TabBarContollerNode.swift").read_text(encoding="utf-8")
    if "if let previousNode, previousNode !== currentControllerNode, previousNode.supernode === self {" not in tab_node:
        problems.append("TabBarContollerNode: missing previousNode.supernode === self guard")

    return problems
