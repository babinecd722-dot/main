#!/usr/bin/env python3
"""Run the actual pixel renderer on bitmap fixtures and type-check UIKit on macOS."""
import argparse
from pathlib import Path
import platform
import re
import json
import os
import plistlib
import subprocess
import tempfile
import time


def annotate_failure(title, detail):
    if os.environ.get("GITHUB_ACTIONS"):
        for offset in range(0, len(detail), 3000):
            message = detail[offset:offset + 3000].replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
            print(f"::error title={title} {offset // 3000 + 1}::" + message, flush=True)


def uikit_progress(message):
    # A hosted runner can disconnect before the final job log is archived.
    prefix = "::notice title=UIKit preflight::" if os.environ.get("GITHUB_ACTIONS") else ""
    print(prefix + message, flush=True)


def simulator_inventory(kind):
    args = ["xcrun", "simctl", "list", kind]
    if kind == "devices":
        args.append("available")
    uikit_progress(f"Reading CoreSimulator {kind}")
    raw = subprocess.check_output([*args, "--json"], text=True, timeout=180)
    return json.loads(raw)[kind]


def checked_compile(command, **kwargs):
    """Retain SDK errors so a failed simulator preflight can annotate its cause."""
    result = subprocess.run(command, capture_output=True, text=True, **kwargs)
    if result.stdout:
        print(result.stdout, end="", flush=True)
    if result.stderr:
        print(result.stderr, end="", flush=True)
    result.check_returncode()
    return result


def compile_uikit_app(compiler, swift_sources, native_objects, swift_object, executable, env):
    # One frontend and one named output. Keep assertions enabled and avoid the
    # driver's per-source temporary files when mixing Swift and native objects.
    uikit_progress(f"Compiling {len(swift_sources)} Swift fixtures into {swift_object.name}")
    checked_compile(compiler + [
        "-parse-as-library", "-whole-module-optimization", "-Onone", "-emit-object",
        "-module-name", "UIKitRegression", *map(str, swift_sources), "-o", str(swift_object),
    ], env=env, timeout=900)
    objects = [swift_object, *map(Path, native_objects)]
    for obj in objects:
        if not obj.is_file() or not obj.stat().st_size:
            raise RuntimeError(f"Missing or empty UIKit object before linking: {obj.name}")

    uikit_progress(f"Linking UIKit regression app from {len(objects)} objects")
    checked_compile(compiler + ["-emit-executable", *map(str, objects), "-o", str(executable)],
                    env=env, timeout=180)
    if not executable.is_file() or not executable.stat().st_size:
        raise RuntimeError("Missing or empty UIKit executable before signing")
    uikit_progress("UIKit regression app linked")


def delete_uikit_simulator(device_id: str) -> None:
    """Best-effort teardown of a device created by this check only."""
    for action in ("shutdown", "delete"):
        try:
            result = subprocess.run(["xcrun", "simctl", action, device_id],
                                    capture_output=True, text=True, timeout=30)
            if action == "delete" and result.returncode:
                print("Could not delete owned UIKit simulator: " + result.stderr, flush=True)
        except (OSError, subprocess.TimeoutExpired) as failure:
            print(f"UIKit simulator {action}: {failure}", flush=True)


def uikit_devices(devices, sdk_version):
    """Prefer a standard iPhone on the SDK runtime, then a different compatible image."""
    sdk = tuple(map(int, sdk_version.split(".")[:2]))
    candidates = []
    for runtime, items in devices.items():
        # iOS-27-2-iPhone19-4 is a device-specific image, not iOS 27.2.19.4.
        match = re.search(r"\.iOS-(\d+)-(\d+)(?:-\d+)?(.*)$", runtime)
        if not match:
            continue
        version = (int(match[1]), int(match[2]))
        if version[0] < sdk[0]:
            continue  # Exercise the native compositor of the target iOS generation.
        for item in items:
            if not item.get("isAvailable") or not item["name"].startswith("iPhone"):
                continue
            # Even the generic runtime can list a Duo first. Select a standard
            # phone for these single-window tests when one is available.
            standard = re.fullmatch(r"iPhone [0-9]+", item["name"]) is not None
            duo = item["name"] == "iPhone Duo" or item.get("deviceTypeIdentifier", "").endswith(".iPhone-Duo")
            rank = (duo, bool(match[3]), version != sdk, version > sdk,
                    -version[0], -version[1], not standard, item["name"])
            candidates.append((rank, dict(item, aorusRuntime=runtime)))
    if not candidates:
        raise RuntimeError(f"No available iPhone simulator for iOS {sdk[0]} or later")
    ordered = [item for _, item in sorted(candidates, key=lambda pair: pair[0])]
    first = ordered[0]
    alternate = next((item for item in ordered
                      if item["aorusRuntime"] != first["aorusRuntime"]
                      and re.search(r"\.iOS-[\d-]+$", item["aorusRuntime"])), first)
    return first, alternate


def prepare_uikit_simulator(name, selected, app, bundle_id):
    """Retry infrastructure failures only, before any UIKit test can start."""
    for attempt, device in enumerate(selected):
        runtime = device["aorusRuntime"]
        device_type = device["deviceTypeIdentifier"]
        uikit_progress(f"Creating simulator {attempt + 1} on {runtime}, {device_type}")
        device_id = None
        ready = False
        try:
            device_id = subprocess.check_output(
                ["xcrun", "simctl", "create", f"{name}-{attempt}", device_type, runtime],
                text=True, timeout=240
            ).strip()
            if not device_id:
                raise RuntimeError("simctl create returned an empty device id")
            uikit_progress("Booting owned UIKit simulator " + device_id)
            # Run 944 completed every UIKit assertion after "Data Migration Failed".
            # Run 945 reported the same text but actually shut down. Check this
            # device's live state, allowing CoreSimulator time to answer on cold boot.
            checked_compile(["xcrun", "simctl", "bootstatus", device_id, "-b"], timeout=360)
            devices = json.loads(subprocess.check_output(
                ["xcrun", "simctl", "list", "devices", "--json"], text=True, timeout=420
            ))["devices"]
            state = next((item["state"] for item in devices.get(runtime, [])
                          if item["udid"] == device_id), "missing")
            if state != "Booted":
                raise RuntimeError(f"UIKit simulator state after boot: {state}")
            uikit_progress("Installing UIKit test application")
            checked_compile(["xcrun", "simctl", "install", device_id, str(app)], timeout=360)
            container = checked_compile(
                ["xcrun", "simctl", "get_app_container", device_id, bundle_id, "data"], timeout=120
            ).stdout.strip()
            if not container:
                raise RuntimeError("UIKit test data container is missing")
            ready = True
            return device_id, container
        except (RuntimeError, subprocess.TimeoutExpired, subprocess.CalledProcessError) as failure:
            if isinstance(failure, subprocess.CalledProcessError):
                # A bundle or signing error must still fail immediately.
                detail = (failure.stdout or "") + (failure.stderr or "")
                if "Data Migration Failed" not in detail and "current state: Shutdown" not in detail:
                    raise
            if attempt:
                raise
            print(f"UIKit simulator setup failed ({failure}). Retrying on a fresh device.", flush=True)
        finally:
            if device_id and not ready:
                delete_uikit_simulator(device_id)


def simulator_failure_diagnostics(device_id: str, since: float) -> None:
    """Preserve the test process's native failure before uninstalling its bundle."""
    roots = [Path.home() / "Library/Logs/DiagnosticReports",
             Path.home() / "Library/Developer/CoreSimulator/Devices" / device_id
             / "data/Library/Logs/CrashReporter"]
    for root in roots:
        if not root.is_dir():
            continue
        reports = []
        for path in root.iterdir():
            if path.suffix not in (".ips", ".crash") or not any(
                    name in path.name for name in ("uikit-icon-tests", "PluginIconTests")):
                continue
            try:
                if path.stat().st_mtime >= since:
                    reports.append(path)
            except OSError:
                continue
        for path in sorted(reports, key=lambda value: value.name)[-3:]:
            try:
                print("UIKit simulator crash report: " + path.name, flush=True)
                report = path.read_text(errors="replace")[:24000]
                print(report, flush=True)
                annotate_failure("UIKit simulator crash", path.name + "\n" + report[:14000])
            except OSError as failure:
                print("Cannot read UIKit crash report: " + str(failure), flush=True)
    try:
        result = subprocess.run([
            "xcrun", "simctl", "spawn", device_id, "log", "show", "--last", "3m",
            "--style", "compact", "--predicate", 'process == "uikit-icon-tests"',
        ], capture_output=True, text=True, timeout=15, check=False)
        print("UIKit simulator process log:\n" + result.stdout[-24000:]
              + result.stderr[-2000:], flush=True)
    except (OSError, subprocess.TimeoutExpired) as failure:
        print("Cannot collect UIKit simulator process log: " + str(failure), flush=True)

FUNCTIONS = ["Pixels", "PixelGrid", "PixelAxes", "PixelStamp", "connectedParts", "squaredDistances",
             "pixelated", "pixelFloorDivide", "pixelModulo", "pixelBounds", "pixelThin",
             "pixelPartsTouching", "pixelShape", "pixelShapeBlocks", "pixelJoinParts", "PixelQueue",
             "pixelStamps", "pixelPalette"]
APP_BUNDLE = """
import UIKit
enum AorusMaxInterface { static var isEnabled = false }
public protocol AppBundleImageResolver: AnyObject {
    func resolveBundleImage(named: String, original: UIImage) -> UIImage?
}
public func setAppBundleImageResolver(_ resolver: AppBundleImageResolver?) {}
public func getAppBundle() -> Bundle { Bundle.main }
public extension UIImage {
    convenience init?(bundleImageName: String) {
        if bundleImageName == "Components/AppBadge", let url = Bundle.main.url(forResource: "AppBadge@3x", withExtension: "png"), let image = UIImage(contentsOfFile: url.path), let bitmap = image.cgImage {
            self.init(cgImage: bitmap, scale: 3, orientation: .up)
        } else { self.init() }
    }
}
public func generateImage(_ size: CGSize, opaque: Bool = false, scale: CGFloat? = nil, rotatedContext: (CGSize, CGContext) -> Void) -> UIImage? {
    UIGraphicsBeginImageContextWithOptions(size, opaque, scale ?? 0)
    defer { UIGraphicsEndImageContext() }
    guard let context = UIGraphicsGetCurrentContext() else { return nil }
    rotatedContext(size, context)
    return UIGraphicsGetImageFromCurrentImageContext()
}

"""
TESTS = r"""
    static func tests() {
        var checks = 0
        func expect(_ value: Bool, _ label: String) {
            checks += 1
            if !value { fatalError(label) }
        }
        let width = 96, height = 96
        func fixture(_ ink: (Int, Int) -> (UInt8, UInt8, UInt8, UInt8)) -> Pixels {
            var bytes: [UInt8] = []
            for y in 0..<height { for x in 0..<width {
                let value = ink(x,y); bytes += [value.0,value.1,value.2,value.3]
            } }
            return Pixels(width: width, height: height, data: bytes)
        }
        let ring = fixture { x,y in
            let r = (x-48)*(x-48)+(y-48)*(y-48)
            return r >= 25*25 && r <= 30*30 ? (0,0,0,255) : (0,0,0,0)
        }
        let diagonal = fixture { x,y in abs(x-y) <= 2 && x>10 && x<86 ? (0,0,0,255) : (0,0,0,0) }
        let colours = fixture { x,y in
            guard x>=16 && x<80 && y>=24 && y<72 else { return (0,0,0,0) }
            return x<48 ? (255,0,0,255) : (0,0,255,255)
        }
        let dots = fixture { x,y in
            for center in [20,48,76] where (x-center)*(x-center)+(y-48)*(y-48)<=4*4 { return (0,0,0,255) }
            return (0,0,0,0)
        }
        let transparent = fixture { _,_ in (0,0,0,0) }
        let faded = fixture { x,y in x>20 && x<70 && y>20 && y<70 ? (64,0,0,128) : (0,0,0,0) }
        for source in [ring,diagonal,colours,dots,transparent,faded] {
            expect(pixelated(source,cell:1).data == source.data,"one-pixel grid preserves original")
            for cell in 2...8 {
                let result = pixelated(source,cell:cell)
                expect(result.data.count == source.data.count,"canvas dimensions")
                expect(result.data == pixelated(source,cell:cell).data,"deterministic rendering")
                for index in stride(from:0,to:result.data.count,by:4) {
                    expect(result.data[index] <= result.data[index+3] && result.data[index+1] <= result.data[index+3] && result.data[index+2] <= result.data[index+3],"premultiplied colour")
                }
            }
        }
        for cell in 2...8 {
            let output = pixelated(ring,cell:cell)
            let mask = (0..<width*height).map { output.data[$0*4+3]>0 }
            expect(connectedParts(mask,width:width,height:height,diagonal:true).count == 1,"ring remains connected")
            expect(output.data[(48*width+48)*4+3] == 0,"ring keeps its hole")
            let stroke = pixelated(diagonal,cell:cell)
            expect(connectedParts((0..<width*height).map { stroke.data[$0*4+3]>0 },width:width,height:height,diagonal:true).count == 1,"diagonal stroke stays connected")
            let dotOutput = pixelated(dots,cell:cell)
            expect(connectedParts((0..<width*height).map { dotOutput.data[$0*4+3]>0 },width:width,height:height,diagonal:true).count == 3,"separate dots stay separate")
            let colored = pixelated(colours,cell:cell)
            expect(colored.data[(48*width+30)*4] > colored.data[(48*width+30)*4+2],"left half remains red")
            expect(colored.data[(48*width+66)*4+2] > colored.data[(48*width+66)*4],"right half remains blue")
            expect(pixelated(transparent,cell:cell).data.allSatisfy { $0 == 0 },"empty image stays empty")
        }
        var gradientBytes: [UInt8] = []
        for y in 0..<32 { for x in 0..<32 {
            gradientBytes += [UInt8(x*255/31), UInt8(y*255/31), 127, 255]
        } }
        let gradient = Pixels(width:32, height:32, data:gradientBytes)
        for cell in 2...8 {
            let output = pixelated(gradient,cell:cell)
            expect(output.width == 32 && output.height == 32,"gradient canvas")
            expect(output.data[(16*32+16)*4+3] > 0,"gradient remains visible")
            expect(output.data[(16*32+24)*4] > output.data[(16*32+8)*4],"gradient keeps horizontal colours")
            expect(output.data[(24*32+16)*4+1] > output.data[(8*32+16)*4+1],"gradient keeps vertical colours")
        }
        print("Pixel renderer passed: \(checks) assertions")
    }
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--swiftc", default="swiftc")
    parser.add_argument("--telegram-source", type=Path, help="Branded Telegram tree for native navigation and composer regressions")
    args = parser.parse_args()
    source = (args.repo / "patches/submodules/Display/Source/AorusPluginIconValues.swift").read_text()
    toolbar_source = (args.repo / "patches/submodules/TelegramUI/Components/Chat/ChatTextInputPanelNode/Sources/AorusToolbarIcon.swift").read_text().replace("import Display\n", "").replace("import AppBundle\n", "")
    parts = []
    for name in FUNCTIONS:
        match = re.search(r"    private (?:static func|struct) " + name + r"\b", source)
        if not match:
            raise ValueError("Pixel renderer declaration is missing: " + name)
        end = source.index("\n    }", match.start()) + 6
        parts.append(source[match.start():end])
    with tempfile.TemporaryDirectory(prefix="aorus-pixel-check-") as directory:
        work = Path(directory)
        test = work / "PixelTests.swift"
        test.write_text("import Foundation\nenum PixelTests {\n" + "\n".join(parts) + TESTS + "\n}\nPixelTests.tests()\n")
        common = [args.swiftc, "-module-cache-path", str(work / "cache")]
        subprocess.run(common + ["-warnings-as-errors", str(test), "-o", str(work / "pixel-tests")], check=True)
        subprocess.run([str(work / "pixel-tests")], check=True)
        if platform.system() == "Darwin":
            if args.telegram_source is None:
                raise RuntimeError("--telegram-source is required for the native UIKit navigation regressions")
            from aorus_navigation_icons import navigation_test_source
            navigation = work / "NativeNavigationIcons.swift"
            navigation.write_text(navigation_test_source(args.telegram_source))
            from aorus_native_theme import native_theme_test_source
            theme = work / "NativeTheme.swift"
            theme.write_text(native_theme_test_source(args.telegram_source, args.repo))
            from tab_bar_uikit_fixtures import tab_preview_test_source
            tabs = work / "NativeTabPreview.swift"
            tabs.write_text(tab_preview_test_source(args.telegram_source))
            from avatar_crossfade_fixtures import avatar_dismiss_test_source
            avatar_dismiss = work / "NativeAvatarDismiss.swift"
            avatar_dismiss.write_text(avatar_dismiss_test_source(args.telegram_source))
            from profile_transition_fixtures import profile_transition_test_source
            profile_transition = work / "NativeProfileTransition.swift"
            profile_transition.write_text(profile_transition_test_source(args.telegram_source))
            from ai_share_preview_fixtures import share_preview_test_source
            share_preview = work / "NativeAISharePreview.swift"
            share_preview.write_text(share_preview_test_source(args.repo))
            from ai_message_layout_fixtures import ai_message_layout_test_source
            ai_message_layout = work / "NativeAIMessageLayout.swift"
            ai_message_layout.write_text(ai_message_layout_test_source(args.telegram_source))
            from username_input_fixtures import username_keyboard_source, classic_interaction_source
            username_keyboard = work / "NativeUsernameKeyboard.swift"
            username_keyboard.write_text(username_keyboard_source(args.repo))
            classic_interaction = work / "NativeClassicInteraction.swift"
            classic_interaction.write_text(classic_interaction_source(args.telegram_source))
            from light_surface_fixtures import light_surface_test_source
            light_page = work / "NativeLightPage.swift"
            light_page.write_text(light_surface_test_source(args.telegram_source))
            tab_model = args.repo / "patches/submodules/Display/Source/AorusTabBarLayout.swift"
            tab_identity = args.repo / "patches/submodules/Display/Source/AorusTabBarIdentity.swift"
            from interface_controls_fixtures import interface_controls_source
            interface_controls = work / "InterfaceControls.swift"
            interface_controls.write_text(interface_controls_source(args.repo, args.telegram_source))
            personal_badge = work / "AorusPersonalBadge.swift"
            personal_badge.write_text((args.repo / "patches/submodules/Display/Source/AorusPersonalBadge.swift").read_text().replace("import AppBundle\n", ""))
            personal_name = args.repo / "patches/submodules/Display/Source/AorusPersonalBadgeName.swift"
            swipe_row = args.repo / "patches/submodules/AorusGramUI/Sources/UI/AorusSwipeDeleteRow.swift"
            grouped_table = args.repo / "patches/submodules/AorusGramUI/Sources/UI/AorusGroupedTableView.swift"
            entitlement = args.repo / "patches/submodules/AorusFeatureAccess/Sources/AorusProtectedAccess.swift"
            stub = work / "AppBundle.swift"
            stub.write_text(APP_BUNDLE)
            renderer = work / "AorusPluginIconValues.swift"
            renderer.write_text(source.replace("import AppBundle\n", ""))
            swiftui = args.repo / "patches/submodules/Display/Source/AorusSystemSymbol.swift"
            rgb = args.repo / "patches/submodules/Display/Source/AorusRGBColors.swift"
            from message_details_check import native_bitmap_source, native_rgb_quote_source
            bubbles = work / "NativeBubblePainter.swift"
            bubbles.write_text(native_bitmap_source(args.telegram_source))
            quotes = work / "NativeQuotePainter.swift"
            quotes.write_text(native_rgb_quote_source(args.telegram_source))
            from round_video_uikit_fixtures import badge_source, objc_source
            badges = work / "NativeBadgeMetrics.swift"
            badges.write_text(badge_source(args.telegram_source))
            native_editor = work / "NativeRoundEditor.m"
            native_editor.write_text(objc_source(args.telegram_source))
            from classic_components_check import native_hit_test_source
            classic = work / "NativeClassicInput.swift"
            classic.write_text(native_hit_test_source(args.telegram_source))
            countdown = args.repo / "patches/submodules/Display/Source/AorusRoundVideoCountdownView.swift"
            sdk = subprocess.check_output(["xcrun", "--sdk", "iphoneos", "--show-sdk-path"], text=True).strip()
            subprocess.run(common + ["-typecheck", "-sdk", sdk, "-target", "arm64-apple-ios15.0", str(stub), str(renderer), str(swiftui), str(rgb), str(countdown), str(badges)], check=True)
            print("Icon resolver UIKit SDK type-check passed", flush=True)
            # Exercise Objective-C dispatch and all three UIKit initializers, rather than
            # trusting a type-check to establish that method exchange actually runs.
            devices = simulator_inventory("devices")
            sdk_version = subprocess.check_output(
                ["xcrun", "--sdk", "iphonesimulator", "--show-sdk-version"], text=True
            ).strip()
            selected = uikit_devices(devices, sdk_version)
            if any(not item.get("deviceTypeIdentifier") for item in selected):
                types = simulator_inventory("devicetypes")
                for item in selected:
                    if not item.get("deviceTypeIdentifier"):
                        item["deviceTypeIdentifier"] = next(t["identifier"] for t in types if t["name"] == item["name"])
            # Never shut down a shared simulator from the runner's device list.
            device_id = None
            try:
                simulator_sdk = subprocess.check_output(["xcrun", "--sdk", "iphonesimulator", "--show-sdk-path"], text=True).strip()
                app = work / "PluginIconTests.app"
                app.mkdir()
                executable = app / "uikit-icon-tests"
                bundle_id = "org.aorusgram.PluginIconTests"
                (app / "Info.plist").write_bytes(plistlib.dumps({
                    "CFBundleIdentifier": bundle_id, "CFBundleExecutable": executable.name,
                    "CFBundleName": "PluginIconTests", "CFBundlePackageType": "APPL",
                    "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1",
                    "MinimumOSVersion": "15.0", "LSRequiresIPhoneOS": True,
                    "UIDeviceFamily": [1, 2], "UILaunchScreen": {},
                    # iOS 27 requires the scene lifecycle of an application built with its SDK.
                    "UIApplicationSceneManifest": {
                        "UIApplicationSupportsMultipleScenes": False,
                        "UISceneConfigurations": {"UIWindowSceneSessionRoleApplication": [
                            {"UISceneConfigurationName": "Default", "UISceneDelegateClassName": "AorusPluginIconsTestScene"},
                        ]},
                    },
                }))
                (app / "Benzin-Bold.ttf").write_bytes((args.repo / "AorusGram/Resources/Fonts/Benzin-Bold.ttf").read_bytes())
                (app / "AppBadge@3x.png").write_bytes((args.repo / "patches/assets/AppBadge@3x.png").read_bytes())
                simulator_environment = dict(os.environ, SDKROOT=simulator_sdk)
                toolbar = work / "ToolbarIcons.swift"
                toolbar.write_text(toolbar_source)
                editor_object = work / "NativeRoundEditor.o"
                subprocess.run(["xcrun", "clang", "-fobjc-arc", "-Werror", "-isysroot", simulator_sdk, "-target", platform.machine() + "-apple-ios15.0-simulator", "-c", str(native_editor), "-o", str(editor_object)], check=True)
                from draft_transition_fixtures import objc_source as draft_transition_source
                signal_root = args.telegram_source / "submodules/SSignalKit/SSignalKit/Source"
                signal_objects = []
                for signal_source in sorted((signal_root / "SSignalKit").glob("*.m")):
                    signal_object = work / ("SSignalKit-" + signal_source.stem + ".o")
                    subprocess.run(["xcrun", "clang", "-fobjc-arc", "-Wno-deprecated-declarations", "-I", str(signal_root), "-isysroot", simulator_sdk, "-target", platform.machine() + "-apple-ios15.0-simulator", "-c", str(signal_source), "-o", str(signal_object)], check=True)
                    signal_objects.append(str(signal_object))
                draft_transition = work / "NativeDraftTransition.m"
                draft_transition.write_text(draft_transition_source(args.telegram_source))
                draft_transition_object = work / "NativeDraftTransition.o"
                subprocess.run(["xcrun", "clang", "-fobjc-arc", "-Werror", "-I", str(signal_root), "-isysroot", simulator_sdk, "-target", platform.machine() + "-apple-ios15.0-simulator", "-c", str(draft_transition), "-o", str(draft_transition_object)], check=True)
                tests = args.repo / "scripts/tests"
                swift_sources = [
                    stub, renderer, swiftui, toolbar, navigation, theme, tabs, avatar_dismiss,
                    profile_transition, share_preview, ai_message_layout, username_keyboard,
                    classic_interaction, light_page, tab_model, tab_identity, rgb, bubbles,
                    quotes, countdown, badges, classic,
                    tests / "AorusClassicUIKitTests.swift",
                    tests / "AorusMediaDraftUIKitTests.swift",
                    tests / "AorusBadgeMetricsTests.swift",
                    tests / "AorusRoundVideoUIKitTests.swift",
                    tests / "AorusBubbleBitmapUIKitTests.swift",
                    tests / "AorusRGBUIKitTests.swift",
                    tests / "AorusPluginIconsUIKitTests.swift",
                    interface_controls, personal_badge, personal_name, swipe_row, grouped_table,
                    entitlement, tests / "AorusInterfaceControlsUIKitTests.swift",
                ]
                compile_uikit_app(
                    common + ["-sdk", simulator_sdk, "-target", platform.machine() + "-apple-ios15.0-simulator"],
                    swift_sources, [editor_object, draft_transition_object, *signal_objects],
                    work / "UIKitRegression.o", executable, simulator_environment,
                )
                subprocess.run(["codesign", "--force", "--sign", "-", str(app)], check=True)
                device_id, data_container = prepare_uikit_simulator(
                    "AorusUIKit-" + work.name, selected, app, bundle_id
                )
                completion_path = Path(data_container) / "Documents/uikit-tests-completed.json"
                uikit_progress("Running UIKit assertions")
                launched_at = time.time()
                try:
                    # UIKit's screen configuration requires a real application launch;
                    # simctl spawn of a command-line tool can wait indefinitely on it.
                    for attempt in range(2):
                        completion_path.unlink(missing_ok=True)
                        try:
                            result = subprocess.run(["xcrun", "simctl", "launch", "--console", "--terminate-running-process", device_id, bundle_id], capture_output=True, text=True, timeout=120)
                            break
                        except subprocess.TimeoutExpired as failure:
                            outputs = [output.decode(errors="replace") if isinstance(output, bytes) else output for output in [failure.stdout, failure.stderr] if output]
                            for output in outputs:
                                print(output, flush=True)
                            # Simulator processes share the host kernel; a sample identifies the
                            # exact UIKit call that failed to return instead of hiding the timeout.
                            processes = subprocess.run(["pgrep", "-f", executable.name], capture_output=True, text=True)
                            for pid in processes.stdout.split():
                                subprocess.run(["sample", pid, "1", "1"], timeout=15, check=False)
                            # A freshly booted simulator sometimes never starts the application:
                            # its first line, printed before any assertion, never arrives. Only
                            # that case is launched once more; a test that started and hung fails.
                            started = any("UIKit icons: starting" in output for output in outputs)
                            if started or attempt == 1:
                                raise
                            print("The simulator did not start the UIKit test application; launching it again", flush=True)
                            subprocess.run(["xcrun", "simctl", "terminate", device_id, bundle_id], timeout=30, check=False)
                    print(result.stdout, end="", flush=True)
                    print(result.stderr, end="", flush=True)
                    print("UIKit simulator launcher exit status: " + str(result.returncode), flush=True)
                    result.check_returncode()
                    # simctl can disconnect its console when the last test hides its window.
                    # The marker is atomic and written only after every awaited assertion returns.
                    deadline = time.monotonic() + 15.0
                    while not completion_path.exists() and time.monotonic() < deadline:
                        time.sleep(0.2)
                    if not completion_path.exists():
                        failure_path = Path(data_container) / "Documents/uikit-controls-failure.txt"
                        failure_detail = failure_path.read_text() if failure_path.exists() else ""
                        # A running process here distinguishes a layout hang from
                        # an assertion exit, even if simctl drops its console.
                        processes = subprocess.run(["pgrep", "-f", executable.name], capture_output=True, text=True)
                        for pid in processes.stdout.split():
                            try:
                                stack = subprocess.run(["sample", pid, "1", "1"], capture_output=True, text=True, timeout=15, check=False)
                                detail = (stack.stdout + stack.stderr)[:14000]
                                print("UIKit unfinished process sample:\n" + detail, flush=True)
                                annotate_failure("UIKit live process", detail)
                            except (OSError, subprocess.TimeoutExpired) as sample_failure:
                                print("Cannot sample UIKit process: " + str(sample_failure), flush=True)
                        raise RuntimeError("The UIKit application exited without completing its assertions\n" + failure_detail + "\n" + (result.stdout + result.stderr)[-16000:])
                    completion = json.loads(completion_path.read_text())
                    if completion.get("completed") is not True or completion.get("checks", 0) <= 0 or completion.get("themeChecks", 0) <= 0:
                        raise RuntimeError("The UIKit application wrote an incomplete assertion result")
                    print("UIKit icon resolver verified: " + str(completion["checks"]) + " assertions; native theme: " + str(completion["themeChecks"]), flush=True)
                except Exception as failure:
                    annotate_failure("UIKit application failure", str(failure)[-16000:])
                    simulator_failure_diagnostics(device_id, launched_at)
                    raise
                finally:
                    try:
                        subprocess.run(["xcrun", "simctl", "uninstall", device_id, bundle_id], timeout=30, check=False)
                    except subprocess.TimeoutExpired:
                        print("UIKit uninstall timed out. Removing the owned simulator.", flush=True)
            finally:
                if device_id is not None:
                    delete_uikit_simulator(device_id)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        if os.environ.get("GITHUB_ACTIONS"):
            details = getattr(error, "stderr", None) or str(error)
            if isinstance(details, bytes):
                details = details.decode(errors="replace")
            annotate_failure("UIKit regression", details[-16000:])
            if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
                with open(summary, "a") as report:
                    report.write("## UIKit regression failure\n\n````text\n" + details[-16000:] + "\n````\n")
        raise
