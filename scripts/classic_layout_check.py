"""Verify the provenance and installation of 12.0 layout bodies and geometry."""
import hashlib
import json
import re
from pathlib import Path

import classic_layout_reference


def classic_reference_bytes(path: Path) -> bytes:
    data = path.read_bytes()
    if path.name in ("AorusClassicQrCodeScreen.swift", "AorusClassicChatThemeNodes.swift"):
        # The only source adaptation to the pinned 12.0 renderer is the new
        # required Lottie parameter and its import. Verify every other byte.
        data = data.replace(b"DefaultAnimatedStickerNodeImpl(lottieSettings: .init(backend: .rlottie))",
                            b"DefaultAnimatedStickerNodeImpl()")
        data = data.replace(b"import LottieSettings\n", b"")
    if path.name == "AorusClassicChatThemeNodes.swift":
        data = data.replace(b"neighbors: ListViewItemNeighbors", b"previousItem: ListViewItem?, nextItem: ListViewItem?")
        data = data.replace(b"    var neighborDescriptor: AnyEquatable { return .noNeighborInfluence }\n", b"")
    if path.name == "AorusClassicCaptureControlsComponent.swift":
        # Telegram 13.2's shutter blob takes no test flag and cannot fail to initialise, and the
        # camera module declares the shutter's 96-point size itself.
        data = data.replace(b"self.blobView = ShutterBlobView()\n", b"self.blobView = ShutterBlobView(test: false)\n")
        data = data.replace(b"// maximumShutterSize: the camera module's own, 96 x 96 as in 12.0\n",
                            b"private let maximumShutterSize = CGSize(width: 96.0, height: 96.0)\n")
    if path.name == "AorusClassicChatListHeader.swift":
        # Telegram 13.2's story list hands the peer menu an optional gesture.
        data = data.replace(b"    var storyContextPeerAction: ((ContextExtractedContentContainingNode, ContextGesture?, EnginePeer) -> Void)?\n",
                            b"    var storyContextPeerAction: ((ContextExtractedContentContainingNode, ContextGesture, EnginePeer) -> Void)?\n")
    if path.name == "AorusClassicPeerInfoNavigation.swift":
        data = data.replace(b", lottieSettings: .init(backend: .rlottie))", b")")
        data = data.replace(b"import LottieSettings\n", b"")
    return data


def check_classic_layout(repo: Path, tg: Path, reference: Path | None = None) -> int:
    manifest = json.loads((repo / "scripts/classic_geometry.json").read_text())
    if manifest["commit"] != "29b266d5adb0d3a32b93f5506210fe7d20b8f81f":
        raise RuntimeError("Geometry reference is not Telegram iOS 12.0")
    checks = 0
    for rel, digest in manifest["files"].items():
        if reference is not None:
            if hashlib.sha256((reference / rel).read_bytes()).hexdigest() != digest:
                raise RuntimeError(f"Geometry reference mismatch: {rel}")
            checks += 1
    for binding in manifest["bindings"]:
        source = (tg / binding["path"]).read_text()
        # The 13.2 form of a line Telegram reworded holds the same 12.0 value (`alternatives`);
        # a line 13.2 no longer has at all is marked `absent_in`.
        installed = [form for form in [binding] + binding.get("alternatives", []) if source.count(form["replacement"] + "\n") == form.get("count", 1)]
        if not installed:
            if binding.get("absent_in") and binding["new"].strip().split(" = ")[0] not in source:
                checks += 1
                continue
            raise RuntimeError(f"Classic geometry was not installed once: {binding['path']}: {binding['replacement']}")
        if reference is not None and binding["old"] + "\n" not in (reference / binding["path"]).read_text():
            raise RuntimeError(f"Geometry value does not come from 12.0: {binding['path']}")
        checks += 1

    assets = json.loads((repo / "patches/assets/classic-12.0.json").read_text())
    for name, digest in assets["layout_bodies"].items():
        body = getattr(classic_layout_reference, name)
        if hashlib.sha256(body.strip().encode()).hexdigest() != digest:
            raise RuntimeError(f"Official layout body was altered: {name}")
        if reference is not None:
            matches = [rel for rel in assets["files"] if rel.endswith(".swift") and body.strip() in "\n".join(line.rstrip() for line in (reference / rel).read_text().splitlines())]
            if len(matches) != 1:
                raise RuntimeError(f"Layout body does not come from one reference file: {name}: {matches}")
        checks += 1

    # Values restored line by line: each one installed, and with the reference at hand, each
    # 12.0 line read from the file the manifest names, at the digest it names.
    values = json.loads((repo / "scripts/classic_values.json").read_text())
    if values["commit"] != "29b266d5adb0d3a32b93f5506210fe7d20b8f81f":
        raise RuntimeError("Classic values do not come from Telegram iOS 12.0")
    for entry in values["values"]:
        source = (tg / entry["path"]).read_text()
        if entry["replacement"] not in source:
            raise RuntimeError(f"Classic value was not installed: {entry['path']}: {entry['new'].strip()}")
        if reference is not None:
            ref = reference / entry["reference"]
            if hashlib.sha256(ref.read_bytes()).hexdigest() != entry["reference_sha256"]:
                raise RuntimeError(f"Classic value reference mismatch: {entry['reference']}")
            if entry["form"] == "added-term":
                # A constant 12.9.2 added: 12.0 has no value of that name at all.
                if re.search(r"\b" + entry["term"] + r"\b", ref.read_text()):
                    raise RuntimeError(f"Classic term exists in 12.0: {entry['reference']}: {entry['term']}")
            elif entry["old"] not in ref.read_text().split("\n"):
                raise RuntimeError(f"Classic value does not come from 12.0: {entry['reference']}: {entry['old'].strip()}")
        checks += 1

    for source in (repo / "patches/submodules").rglob("AorusClassic*.swift"):
        rel = source.relative_to(repo / "patches")
        if classic_reference_bytes(tg / rel) != source.read_bytes():
            raise RuntimeError(f"Classic renderer was not installed: {rel}")
        checks += 1

    controller = (tg / "submodules/Display/Source/ViewController.swift").read_text()
    if "get { return self.aorusRequestedGlassStyle && (self.aorusUsesNativeNavigationBar || !AorusOldInterface.isEnabled) }" not in controller:
        raise RuntimeError("Classic controllers must keep glass disabled unless they opt into native navigation")
    if "return !self.aorusUsesNativeNavigationBar && AorusOldInterface.isEnabled" not in controller:
        raise RuntimeError("Classic navigation height must respect the per-screen native appearance")
    panel = (tg / "submodules/AttachmentUI/Sources/AttachmentPanel.swift").read_text()
    start = panel.index("    func updateViews(transition: ComponentTransition) {")
    end = panel.index("\n        var buttons = self.buttons", start)
    classic = panel[start:end]
    if "self.scrollNode.view.addSubview(buttonView)" not in classic or "self.itemsContainer.addSubview(buttonView)" in classic:
        raise RuntimeError("Classic attachment buttons are detached from the visible scroll view")
    editor = (tg / "submodules/TelegramUI/Components/MediaEditorScreen/Sources/MediaEditorScreen.swift").read_text()
    if "self.buttonsBackgroundView" not in editor:
        # Telegram 13.2: the editor's bottom bar is MediaEditorBottomControls, not drawn in 12.0's form.
        if "self.previewContainerView.layer.cornerRadius = AorusOldInterface.isEnabled ? 12.0 : 30.0" not in editor:
            raise RuntimeError("The classic editor preview lost 12.0's corners")
        return checks + 1
    if "if !AorusOldInterface.isEnabled && self.buttonsBackgroundView.superview == nil" not in editor:
        raise RuntimeError("The classic editor still installs the modern tool background")
    for name in ("draw", "text", "sticker", "rotate", "flip", "tools"):
        if f"self.addSubview({name}ButtonView)" not in editor:
            raise RuntimeError(f"Classic editor tool is detached: {name}")
        checks += 1
    if editor.count("minSize: AorusOldInterface.isEnabled ? CGSize(width: 30.0, height: 30.0)") != 6:
        raise RuntimeError("Classic editor tools do not use their original minimum size")
    if editor.count("containerSize: AorusOldInterface.isEnabled ? CGSize(width: 40.0, height: 40.0)") != 6:
        raise RuntimeError("Classic editor tools do not use their original container size")
    return checks + 6
