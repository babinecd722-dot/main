"""Verify the original sheets, their dispatch and current timer configurations."""
import hashlib
import re
import subprocess
import tempfile
from pathlib import Path

from aorus_classic_sheets import COPIES, REFERENCE, canonical_dependency
from classic_layout_check import classic_reference_bytes
from swift_call_label_check import match_paren
from swift_protocol_conformance_check import matching_brace, strip_comments


def check_initializer_order(source, rel):
    code = strip_comments(source)
    lazy_properties = re.findall(r'\blazy\s+var\s+(\w+)', code)
    declaration = re.compile(r'^\s*(?:(?:public|private|fileprivate|internal|override|required|convenience)\s+)*init[?!]?\s*\(', re.MULTILINE)
    for match in declaration.finditer(code):
        parameters_end = match_paren(code, match.end() - 1)
        body_start = code.find('{', parameters_end)
        body = code[body_start:matching_brace(code, body_start)]
        super_init = re.search(r'\bsuper\.init\s*\(', body)
        if super_init is None:
            continue
        for name in lazy_properties:
            if re.search(r'\bself\.' + re.escape(name) + r'\b', body[:super_init.start()]):
                raise RuntimeError('Lazy property accessed before super.init: ' + rel + ': ' + name)
        for call in re.finditer(r'\bself\.(\w+)\s*\(', body[:super_init.start()]):
            if call.group(1) != 'init':
                raise RuntimeError('Instance method called before super.init: ' + rel + ': ' + call.group(1))


def check_protocol_constructors(source, protocols, rel):
    code = strip_comments(source)
    concrete_types = set(re.findall(r'\b(?:class|struct|enum)\s+(\w+)', code))
    for call in re.finditer(r'(?<![\w.])([A-Z]\w*)\s*\(', code):
        if call.group(1) in protocols and call.group(1) not in concrete_types:
            raise RuntimeError('Cannot construct a current protocol in a classic sheet: ' + rel + ': ' + call.group(1))


def block(text, marker):
    start = text.index(marker)
    line_start = text.rfind('\n', 0, start) + 1
    indent = re.match(r' *', text[line_start:])[0]
    body = text.index('{\n', start)
    end = text.index('\n' + indent + '}', body) + len(indent) + 2
    return text[line_start:end]


def native_timer_source(tg):
    text = (tg / 'submodules/TelegramUI/Components/ChatTimerScreen/Sources/AorusClassicChatTimerScreen.swift').read_text()
    item = block(text, 'private class AorusClassicTimerPickerItemView:')
    item = item.replace('private class', 'final class').replace('nondigitsCharacterSet', 'aorusClassicTimerNondigits').replace('digitsCharacterSet', 'aorusClassicTimerDigits')
    item = item.replace('Font.regular(24.0)', 'UIFont.systemFont(ofSize: 24.0)').replace('Font.medium(16.0)', 'UIFont.systemFont(ofSize: 16.0, weight: .medium)')
    item = item.replace('viewOnceTimeout', 'aorusClassicTimerViewOnce').replace('floorToScreenPixels(', 'aorusClassicTimerFloor(')
    return '''
private let aorusClassicTimerDigits = CharacterSet(charactersIn: "0123456789")
private let aorusClassicTimerNondigits = CharacterSet(charactersIn: "0123456789").inverted
let aorusClassicTimerViewOnce = Int32.max
private func aorusClassicTimerFloor(_ value: CGFloat) -> CGFloat { floor(value * UIScreen.main.scale) / UIScreen.main.scale }
''' + item


def native_sheet_source(tg):
    source = """
class AorusClassicSheetFixture: UIView {
    let contentBackgroundNode = UIView()
    let dimNode = AorusClassicNodeViewFixture()
}
"""
    for name, rel in (
        ('Timer', COPIES[0]), ('Distance', COPIES[2]), ('Session', COPIES[3]),
    ):
        text = (tg / 'submodules' / rel).read_text()
        method = block(text, 'override func hitTest(')
        source += f'final class AorusClassic{name}HitTestView: AorusClassicSheetFixture {{\n' + method + '\n}\n'
    return source


def native_sticker_source(tg):
    text = (tg / 'submodules/StickerPackPreviewUI/Sources/StickerPackScreen.swift').read_text()
    start = text.index('        self.titleContainer.addSubnode(self.titleNode)')
    end = text.index('        // AorusGram: classic sticker hierarchy', start)
    hierarchy = text[start:end].replace('.addSubnode(', '.addSubview(').replace('AorusOldInterface.isEnabled', 'AorusClassicControlledLook.enabled')
    return """
final class AorusClassicStickerFixture: UIView {
    let actionAreaBackgroundNode = UIView()
    let actionAreaSeparatorNode = UIView()
    let buttonNode = UIButton()
    let titleContainer = UIView()
    let titleNode = UILabel()
    let titleSeparatorNode = UIView()
    let topContainerNode = UIView()
    let cancelButtonNode = UIButton()
    let moreButtonNode = UIButton()
    let bottomContainerNode = UIView()
    func installHierarchy() {
HIERARCHY
    }
}
""".replace('HIERARCHY', hierarchy)


def native_menu_source(tg):
    text = (tg / 'submodules/TelegramUI/Components/LensTransition/Sources/LensTransitionContainer.swift').read_text()
    source = block(text, 'private final class AorusClassicLensContainer:')
    if 'BlurredBackgroundView(color: nil)' not in source:
        raise RuntimeError('Classic menu must use the exported Display background class')
    background = block((tg / 'submodules/Display/Source/NavigationBackgroundView.swift').read_text(), 'open class BlurredBackgroundView:')
    background = background.replace('ContainedViewLayoutTransition', 'AorusClassicMenuFixtureTransition').replace('ControlledTransitionAnimator', 'AorusClassicMenuFixtureAnimator').replace('AorusMaxInterface.isEnabled', 'false')
    source = source.replace('private final class', 'final class').replace('LensTransitionContainerProtocol', 'AorusClassicMenuFixtureProtocol').replace('LensTransitionContainerEffectView', 'UIView').replace('ComponentTransition', 'AorusClassicMenuFixtureTransition')
    effect = block(text, 'public final class LensTransitionContainer:')
    check_initializer_order(effect, 'LensTransitionContainer')
    effect = effect[:effect.index('    public func updateClassicTheme')] + '\n}\n'
    effect = effect.replace('public final class LensTransitionContainer: UIView', 'final class AorusClassicEffectFixture: UIView').replace('GlassBackgroundView', 'AorusClassicFixtureGlassBackgroundView').replace('ContextMenuSourceLease', 'AorusClassicFixtureSourceLease').replace('CrossWindowSourceTake', 'AorusClassicFixtureSourceTake').replace('LiquidMorphTransition', 'AorusClassicFixtureMorph').replace('AorusOldInterface.isEnabled', 'AorusClassicControlledLook.enabled')
    morph_lifting = block(text, 'public protocol LensTransitionMorphLifting:') + '\n' if 'LensTransitionMorphLifting' in effect else ''
    return '''
protocol AorusClassicMenuFixtureProtocol { var contentsView: UIView { get } }
private var sharedIsReduceTransparencyEnabled = UIAccessibility.isReduceTransparencyEnabled
public struct AorusClassicMenuFixtureTransition {
    static let immediate = AorusClassicMenuFixtureTransition()
    var containedViewLayoutTransition: AorusClassicMenuFixtureTransition { self }
    func setFrame(view: UIView, frame: CGRect) { view.frame = frame }
    func setCornerRadius(layer: CALayer, cornerRadius: CGFloat) { layer.cornerRadius = cornerRadius }
    func updateBackgroundColor(layer: CALayer, color: UIColor) { layer.backgroundColor = color.cgColor }
    func updateFrame(view: UIView, frame: CGRect, beginWithCurrentState: Bool) { view.frame = frame }
    func updateFrame(layer: CALayer, frame: CGRect, beginWithCurrentState: Bool) { layer.frame = frame }
    func updateCornerRadius(layer: CALayer, cornerRadius: CGFloat) { layer.cornerRadius = cornerRadius }
}
public struct AorusClassicMenuFixtureAnimator {
    func updateFrame(layer: CALayer, frame: CGRect, completion: (() -> Void)?) { layer.frame = frame; completion?() }
    func updateCornerRadius(layer: CALayer, cornerRadius: CGFloat, completion: (() -> Void)?) { layer.cornerRadius = cornerRadius; completion?() }
}
final class AorusClassicFixtureSourceLease {}
// 13.2 also moves a menu's source into the menu's window while it is open.
final class AorusClassicFixtureSourceTake { final class Claim {} }
final class AorusClassicFixtureMorph { static let isSupported = true }
final class AorusClassicFixtureGlassBackgroundView: UIView {
    // 13.1's container keeps the tint of a layout it defers and lends the glass's blur radius.
    struct TintColor {}
    static var constructions = 0
    let contentView = UIView()
    var nativeBlurRadius: CGFloat?
    override init(frame: CGRect) {
        Self.constructions += 1
        super.init(frame: frame)
        self.addSubview(self.contentView)
    }
    required init?(coder: NSCoder) { fatalError() }
}
''' + morph_lifting + background + '\n' + source + '\n' + effect


def check_classic_sheets(repo: Path, tg: Path, reference: Path | None, swiftc: str):
    checks = 0
    if REFERENCE['commit'] != '29b266d5adb0d3a32b93f5506210fe7d20b8f81f':
        raise RuntimeError('Sheet source must be release-12.0')
    if reference is not None:
        originals = []
        for rel, digest in REFERENCE['files'].items():
            data = (reference / rel).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise RuntimeError('Sheet reference mismatch: ' + rel)
            originals.append(''.join(data.decode().split()))
            checks += 1
        for key, body in REFERENCE['bodies'].items():
            if not any(''.join(body.split()) in source for source in originals):
                raise RuntimeError('Sheet method does not belong to 12.0: ' + key)
            checks += 1
    for rel in COPIES:
        installed = (tg / 'submodules' / rel).read_bytes()
        if (repo / 'patches/submodules' / rel).read_bytes() != classic_reference_bytes(tg / 'submodules' / rel):
            raise RuntimeError('Original sheet not installed: ' + rel)
        check_initializer_order(installed.decode(), rel)
        checks += 1
    for rel in REFERENCE['dependencies']:
        text = (tg / 'submodules' / rel / 'BUILD').read_text()
        deps = text.split('    deps = [', 1)[1].split(']', 1)[0]
        labels = [canonical_dependency(label) for label in re.findall(r'"([^"\n]+)"', deps)]
        if len(labels) != len(set(labels)):
            raise RuntimeError('Duplicate restored sheet dependency: ' + rel)
        checks += 1
    routed = ('ChatTimerScreen', 'LocationDistancePickerScreen', 'RecentSessionScreen', 'AdsInfoScreen', 'QrCodeScreen', 'PremiumBoostLevelsScreen')
    protocols = set()
    for path in (tg / 'submodules').rglob('*.swift'):
        if path.name.startswith('AorusClassic'):
            continue
        text = path.read_text()
        protocols.update(re.findall(r'\bpublic\s+protocol\s+(\w+)', text))
        for name in routed:
            if path.name != name + '.swift' and re.search(r'\b' + name + r'\(', text):
                raise RuntimeError('Constructor bypasses classic dispatch: ' + str(path))
        if re.search(r'\baorusaorus\w*Screen\(', text):
            raise RuntimeError('Sheet dispatch duplicated on replay: ' + str(path))
    for rel in COPIES:
        check_protocol_constructors((tg / 'submodules' / rel).read_text(), protocols, rel)
    native_timer_source(tg)
    timer = (tg / 'submodules/TelegramUI/Components/ChatTimerScreen/Sources/AorusClassicChatTimerScreen.swift').read_text()
    current = (tg / 'submodules/TelegramUI/Components/ChatTimerScreen/Sources/ChatTimerScreen.swift').read_text()
    config = block(current, 'public final class Configuration: Equatable')
    algorithms = '\n'.join(block(timer, 'private func ' + name).replace('private func', 'func') for name in ('aorusFixedValueSelectionIndex', 'aorusSelectedValue', 'aorusMapPickerTimestamp', 'aorusComplete'))
    rounding = block((tg / 'submodules/TelegramStringFormatting/Sources/DateFormat.swift').read_text(), 'public func roundDateToDays(')
    factory = timer[timer.index('public func aorusChatTimerScreen('):]
    # Only the UIKit/Telegram boundary is stubbed. Configuration, selection,
    # transformations, completion guard and construction dispatch are installed code.
    source = '''import Foundation
public class ViewController { public var received: Int32?; public var callback: ((Int32?) -> Void)? }
public final class AccountContext {}
public struct PresentationData {}
public struct PresentationStrings {}
public struct PresentationDateTimeFormat {}
public struct PresentationTheme {}
public struct UIColor {}
public struct Signal<T, E> {}
public enum NoError: Error {}
public enum ChatTimerScreenStyle { case `default`, media }
public enum ChatTimerScreenMode { case sendTimer, autoremove, mute }
enum AorusOldInterface { static var isEnabled = false }
var modernConstructions = 0
var classicConstructions = 0
public final class ChatTimerScreen: ViewController {
CONFIG
    public init(context: AccountContext, updatedPresentationData: (initial: PresentationData, signal: Signal<PresentationData, NoError>)?, style: ChatTimerScreenStyle, mode: ChatTimerScreenMode, currentTime: Int32?, completion: @escaping (Int32) -> Void) { super.init(); modernConstructions += 1; received = currentTime; callback = { if let value = $0 { completion(value) } } }
    public init(context: AccountContext, updatedPresentationData: (initial: PresentationData, signal: Signal<PresentationData, NoError>)?, configuration: Configuration, completion: @escaping (Int32?) -> Void) { super.init(); modernConstructions += 1; received = configuration.currentValue; callback = completion }
}
public final class AorusClassicChatTimerScreen: ViewController {
    public init(context: AccountContext, updatedPresentationData: (initial: PresentationData, signal: Signal<PresentationData, NoError>)?, style: ChatTimerScreenStyle, mode: ChatTimerScreenMode, currentTime: Int32?, completion: @escaping (Int32) -> Void) { super.init(); classicConstructions += 1; received = currentTime; callback = { if let value = $0 { completion(value) } } }
    public init(context: AccountContext, updatedPresentationData: (initial: PresentationData, signal: Signal<PresentationData, NoError>)?, configuration: ChatTimerScreen.Configuration, completion: @escaping (Int32?) -> Void) { super.init(); classicConstructions += 1; received = configuration.currentValue; callback = completion }
}
class AorusClassicTimerCustomPickerView { var row = 0; func selectedRow(inComponent: Int) -> Int { row } }
class AorusClassicTimerDatePickerView { var date = Date(timeIntervalSince1970: 0) }
class InstalledPicker {
    var aorusConfiguration: ChatTimerScreen.Configuration?
    var pickerView: AnyObject?
    var aorusIsCompleting = false
    var aorusConfigurationCompletion: ((Int32?) -> Void)?
ALGORITHMS
}
'''.replace('CONFIG', config).replace('ALGORITHMS', algorithms) + rounding + '\n' + factory
    source += (repo / 'scripts/tests/AorusClassicSheetsTests.swift').read_text()
    with tempfile.TemporaryDirectory(prefix='aorus-classic-sheets-') as directory:
        root = Path(directory)
        unit = root / 'Sheets.swift'
        unit.write_text(source)
        binary = root / 'sheets'
        subprocess.run([swiftc, '-module-cache-path', str(root / 'cache'), str(unit), '-o', str(binary)], check=True)
        subprocess.run([str(binary)], check=True)
    print(f'Classic sheets passed: {checks} source and installation checks; all external constructors use dispatch')
    return checks
