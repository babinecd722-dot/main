"""Exercise installed send/payment bindings and the native profile playback state."""
import argparse
from pathlib import Path
import subprocess
import tempfile
from telegram13_list_check import block


def check_refinements(tg, swiftc='swiftc'):
    from composer_controls_check import check_controls
    check_controls(tg, swiftc)
    check_profile_capsule(tg, swiftc)
    check_profile_bar_transition(tg, swiftc)
    music = (tg / 'submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/AorusProfileMusicPlayback.swift').read_text()
    native = (tg / 'submodules/MediaPlayer/Sources/MediaPlayer.swift').read_text()
    geometry_import = '#if canImport(CoreGraphics)\nimport CoreGraphics\n#endif\n'
    fixture = 'import Foundation\n' + geometry_import + block(native, 'public enum MediaPlayerPlaybackStatus:') + block(native, 'public struct MediaPlayerStatus:') + block(music, 'struct AorusProfileMusicVisualState {') + MUSIC_TESTS
    controller = (tg / 'submodules/TelegramUI/Sources/AorusAttachmentDraftController.swift').read_text()
    text = (tg / 'submodules/TextFormat/Sources/ChatTextInputAttributes.swift').read_text()
    core = (tg / 'submodules/TelegramCore/Sources/AorusAttachmentDraft.swift').read_text()
    send = geometry_import + core + '\n' + '\n'.join(block(text, sig) for sig in ('private func trimRangesForChatInputText(', 'public func trimChatInputText(', 'public func breakChatInputText('))
    buttons = (tg / 'submodules/TelegramUI/Components/Chat/ChatTextInputActionButtonsNode/Sources/ChatTextInputActionButtonsNode.swift').read_text()
    fee = block(buttons, '        if let sendPaidMessageStars = interfaceState.sendPaidMessageStars, interfaceState.interfaceState.editMessage == nil {')
    send += SEND_TYPES + block(controller, '    func aorusAttachmentDraftTextMessages()') + block(controller, '    func aorusAttachmentDraftOutgoingMessages(')
    send += '''
    func buttonAmount(draft: AorusAttachmentDraft, text: String) -> Int64 {
        let interfaceState = FeePresentation(draft: draft, text: text)
        var starsAmount: Int64?
''' + fee + '\n        return starsAmount ?? 0\n    }\n}\n' + SEND_TESTS
    node = (tg / 'submodules/TelegramUI/Sources/ChatControllerNode.swift').read_text()
    composer = (tg / 'submodules/TelegramUI/Components/Chat/ChatTextInputPanelNode/Sources/ChatTextInputPanelNode.swift').read_text()
    picker = (tg / 'submodules/MediaPickerUI/Sources/MediaPickerScreen.swift').read_text()
    gallery = block(controller, '    func aorusOpenAttachmentDraft(') + block(controller, '    private func aorusPresentAttachmentDraftPreview(')
    assert 'presentAttachmentMenu' not in gallery and 'aorusOpenAttachmentDraftPreview' in gallery
    # The editor, the send and every save wait for the draft read off the main thread.
    assert 'aorusWhenAttachmentDraftRestored' in block(controller, '    func aorusOpenAttachmentDraft(')
    assert 'aorusWhenAttachmentDraftRestored' in block(controller, '    func aorusSendAttachmentDraft(')
    configure = block(controller, '    func aorusConfigureAttachmentDraftPicker(')
    assert configure.index('aorusWhenAttachmentDraftRestored') < configure.index('aorusCaptureAttachmentDraft'), 'a save never runs before the restore'
    assert configure.index('aorusCommittedAttachmentState') < configure.index('aorusCaptureAttachmentDraft'), 'an unchanged selection is not written again'
    send_callback = block(node, '        self.textInputPanelNode?.sendMessage = ')
    assert send_callback.index('aorusSendAttachmentDraft') < send_callback.index('presentPaidMessageAlertIfNeeded')
    start = node.index('    func sendCurrentMessage(')
    assert 'aorusSendAttachmentDraft' in node[start:node.index('        self.historyNode.justSentTextMessage = true', start)]
    assert 'attachmentDraft?.items.isEmpty == false' in block(composer, '    private func updateActionButtons(')
    assert 'aorusEmptyAttachmentInput ? textFieldMinHeight' in composer
    assert 'let isTallPanel = textFieldHeight >= 70.0' in composer
    assert 'aorusPresentDraftGallery { present(c, a) }' in block(picker, '        fileprivate func openSelectedMedia(')
    assert 'attachmentDraftPreview:' in block(node, '    func openExpandedInput()')
    avatars = (tg / 'submodules/PeerInfoAvatarListNode/Sources/PeerInfoAvatarListNode.swift').read_text()
    highlight_layout = block(avatars, '    public func update(size: CGSize, peer: EnginePeer?, customNode:')
    assert highlight_layout.index('self.rightHighlightNode.frame = ') < highlight_layout.index('self.aorusFadeSideHighlights(size: size)'), 'held edge fade follows the highlight frames'
    fade = block(avatars, '    private func aorusFadeSideHighlights(size: CGSize)')
    assert 'self.bottomShadowNode.frame' in fade and 'layer.mask = nil' in fade, 'held edge fade ends with the page block and leaves stock untouched'
    prepare = block(picker, '    public func aorusPrepareAttachmentDraft(')
    debounce = 'DispatchQueue.main.asyncAfter(deadline: .now() + 0.35, execute: work)'
    assert prepare.count(debounce) == 1, 'draft preparation uses the main queue debounce'
    gate = '''import Foundation
var scheduledDraftWork: [DispatchWorkItem] = []
func runScheduledDraftWork() {
    let pending = scheduledDraftWork
    scheduledDraftWork.removeAll()
    for work in pending where !work.isCancelled {
        work.perform()
    }
}
final class GateView { var isUserInteractionEnabled = true }
final class NativeDraftGate {
    var view = GateView()
    var aorusPresentDraftGallery: (() -> Void)?
    var aorusHasSentAttachmentSelection = false
    var aorusPersistAttachmentDraft: ((@escaping (Bool) -> Void) -> Void)?
    private var aorusWarmWork: DispatchWorkItem?
    private var aorusWarmRunning = false
    private var aorusWarmDirty = false
    private var aorusPersistenceWaiters: [() -> Void] = []
    private var aorusPersistenceFailureWaiters: [() -> Void] = []
    private var aorusAttachmentPersistenceStarted = false
    private var aorusAttachmentPersistenceFinished = false
''' + prepare.replace(debounce, 'scheduledDraftWork.append(work)') + block(picker, '    public func aorusRequestAttachmentPersistence(') + '\n}\n' + GATE_TESTS
    adapter = (tg / 'submodules/MediaPickerUI/Sources/AorusAttachmentDraftPicker.swift').read_text()
    start = adapter.index('        let keys: [String] = items.compactMap')
    end = adapter.index('        let basePath = ', start)
    gate += '''
enum AorusAttachmentDraftError: Error { case unavailable }
struct NativeDraftItem { var uniqueIdentifier: String? }
final class NativeDraftIdentity {
    var aorusAttachmentStableIds: [String: String] = [:]
    var result: [String]?, failed = false
    func prepare(_ keys: [String?]) {
        let items = keys.map { NativeDraftItem(uniqueIdentifier: $0) }
        self.result = nil; self.failed = false
        let completion: (Result<Void, AorusAttachmentDraftError>) -> Void = { _ in self.failed = true }
''' + adapter[start:end] + '''
        self.result = identifiers
    }
}
let identity = NativeDraftIdentity()
identity.prepare(["photo", "video"])
let first = identity.result!
expect(Set(first).count == 2 && first.allSatisfy { UUID(uuidString: $0) != nil }, "draft files have distinct stable UUID identities")
identity.prepare(["video", "photo"])
expect(identity.result == first.reversed().map { $0 }, "warm preparation and final capture retain identities even after reorder")
for keys: [String?] in [[nil], [""], ["photo", "photo"]] {
    identity.prepare(keys)
    expect(identity.failed && identity.result == nil, "incomplete or duplicated native identities never collapse media")
}
identity.aorusAttachmentStableIds["photo"] = "../../elsewhere"
identity.prepare(["photo"])
expect(UUID(uuidString: identity.result![0]) != nil, "untrusted previous identity cannot become a filesystem path")
print("Native media draft identities passed: 6 assertions")
'''
    selected = block(picker, '        fileprivate func openSelectedMedia(')
    assert 'aorusDraftTransitionView?(identifier)' in selected
    assert 'aorusDraftTransitionHost?()' in selected, 'the host lookup must not scroll the original thumbnail back into view'
    host = block(controller, '        controller.aorusDraftTransitionHost = ')
    assert 'activeTransitionHost(id:' in host and 'aorusDraftTransitionView' not in host
    assert 'transitionHost(for: self.chatDisplayNode.view)' in host, 'the native editor must keep its image copy below the editor presentation'
    assert '.window?.rootViewController?.view' not in host, 'using the root itself puts the stretched thumbnail above the entire editor'
    assert '?.window ??' not in selected
    assert 'aorusDraftGalleryClosed' not in selected.split('finishedTransitionOut:')[0]
    legacy = (tg / 'submodules/MediaPickerUI/Sources/LegacyMediaPickerGallery.swift').read_text()
    completed = block(legacy, '    controller.completedTransitionOut = ')
    assert completed.index('legacyController?.dismiss()') < completed.index('finishedTransitionOut()')
    attachment = (tg / 'submodules/AttachmentUI/Sources/AttachmentController.swift').read_text()
    assert attachment.count('aorusRunDismissal {') == 2
    presentation = block(controller, 'present: { [weak self, weak controller] editor, arguments in')
    presentation = presentation.rstrip().removesuffix(',').replace('present: ', 'return ', 1)
    editor_gate = r'''import Foundation
final class UIApplication {
    enum State { case active, inactive, background }
    static let shared = UIApplication()
    var applicationState: State = .active
}
struct PreparedDraft { let revision: String }
final class PreparedPicker {}
final class PreparedView { var window: NSObject? = NSObject() }
final class PreparedChat {
    struct State {
        struct Interface { var attachmentDraft: PreparedDraft? }
        var interfaceState = Interface(attachmentDraft: PreparedDraft(revision: "original"))
    }
    enum Location { enum Window { case root }; case window(Window) }
    var presentationInterfaceState = State()
    var aorusAttachmentPreviewPicker: PreparedPicker?
    var viewIfLoaded: PreparedView? = PreparedView()
    var presentations = 0
    func present(_ editor: Int, in location: Location, with arguments: Int) { presentations += 1 }
    func action(controller: PreparedPicker, draft: PreparedDraft) -> (Int, Int) -> Void {
''' + presentation + r'''
    }
}
var checks = 0
func expect(_ value: Bool, _ message: String) { checks += 1; precondition(value, message) }
for scenario in 0..<7 {
    let chat = PreparedChat(), picker = PreparedPicker(), other = PreparedPicker()
    chat.aorusAttachmentPreviewPicker = picker
    UIApplication.shared.applicationState = scenario == 1 ? .inactive : scenario == 2 ? .background : .active
    let action = chat.action(controller: picker, draft: PreparedDraft(revision: "original"))
    if scenario == 3 { chat.presentationInterfaceState.interfaceState.attachmentDraft = PreparedDraft(revision: "changed") }
    if scenario == 4 { chat.viewIfLoaded?.window = nil }
    if scenario == 5 { chat.aorusAttachmentPreviewPicker = other }
    if scenario == 6 { chat.presentationInterfaceState.interfaceState.attachmentDraft = nil }
    action(0, 0)
    expect(chat.presentations == (scenario < 2 ? 1 : 0), "editor opens only for its current draft and foreground chat")
    if scenario == 5 { expect(chat.aorusAttachmentPreviewPicker === other, "a stale completion cannot release the newer picker") }
    else if scenario >= 2 { expect(chat.aorusAttachmentPreviewPicker == nil, "an aborted preparation releases the pending picker") }
}
print("Native draft prepared editor ownership: \(checks) assertions passed")
'''
    for name, source in [('playback', fixture), ('send', send), ('dismissal', gate), ('editor-ownership', editor_gate)]:
        with tempfile.TemporaryDirectory(prefix='aorus-composer-profile-' + name) as directory:
            work = Path(directory)
            path = work / 'main.swift'
            path.write_text(source)
            subprocess.run([swiftc, '-warnings-as-errors', '-module-cache-path', str(work / 'cache'), str(path), '-o', str(work / 'tests')], check=True)
            subprocess.run([str(work / 'tests')], check=True)
    print('Composer/profile native send, editor, height and playback bindings passed')


def check_profile_capsule(tg: Path, swiftc: str) -> None:
    display = tg / 'submodules/Display/Source'
    transition = (display / 'NavigationBarTransition.swift').read_text()
    layer = (display / 'NavigationBarTransitionLayer.swift').read_text()
    renderer = (tg / 'submodules/TelegramUI/Components/NavigationBarNode/Sources/NavigationBarTransitionRenderer.swift').read_text()
    expansion = (tg / 'submodules/TelegramUI/Components/NavigationExpansionTransition/Sources/NavigationExpansionRendererImpl.swift').read_text()
    source = (tg / 'submodules/TelegramUI/Sources/Chat/ChatExpansionSource.swift').read_text()
    put_back = block(layer, '    func putBack(lingering: Bool) -> Bool {')
    assert put_back.index('self.renderer.aorusCanLinger') < put_back.index('source.holdGlass(true')
    assert 'self.putBack()' in put_back.split('source.holdGlass(true')[0]
    assert 'buttonView.window === window' in source and 'screenView.bounds.contains(center)' in source
    assert 'if sourceLoan.companion != nil, let companionView = sourceLoan.companionView' in expansion

    origin = block(source, '            if side > 0.0, side.isFinite, screenView.bounds.contains(center) {')
    fixture = '''import Foundation
#if canImport(CoreGraphics)
import CoreGraphics
#endif
''' + block(transition, 'public protocol AorusNavigationControlWithScreenLifetime') + '''
class ASDisplayNode {}
final class GhostCapsule: ASDisplayNode, AorusNavigationControlWithScreenLifetime {
    var aorusReturnsAtScreenTransitionEnd = false
}
struct Exclusions { var nodes: [ASDisplayNode] = [] }
struct Renderer {
    var lentNodes: [Int: ASDisplayNode] = [:]
    var bottomExclusions = Exclusions()
''' + block(renderer, '    var aorusCanLinger: Bool {') + block(renderer, '    private static func aorusReturnsWithScreen(') + '''
}
let ghost = GhostCapsule()
for returnsWithScreen in [false, true] {
    ghost.aorusReturnsAtScreenTransitionEnd = returnsWithScreen
    precondition(Renderer(lentNodes: [0: ghost]).aorusCanLinger == !returnsWithScreen)
    precondition(Renderer(bottomExclusions: Exclusions(nodes: [ghost])).aorusCanLinger == !returnsWithScreen)
    precondition(Renderer(lentNodes: [0: ASDisplayNode()]).aorusCanLinger)
}
print("Profile capsule handover: 6 assertions passed")
func capsuleOrigin(center: CGPoint, side: CGFloat) -> CGRect? {
    let screenView = (bounds: CGRect(x: 0, y: 0, width: 390, height: 844), mock: false)
    var companion: CGRect?
''' + origin + '''
    return companion
}
precondition(capsuleOrigin(center: CGPoint(x: 360, y: 80), side: 44)?.minX == 338)
precondition(capsuleOrigin(center: CGPoint(x: 404, y: 80), side: 44) == nil)
precondition(capsuleOrigin(center: CGPoint(x: 360, y: -25), side: 44) == nil)
precondition(capsuleOrigin(center: CGPoint(x: 360, y: 80), side: .infinity) == nil)
precondition(capsuleOrigin(center: CGPoint(x: 360, y: 80), side: 0) == nil)
print("Profile capsule geometry: 5 assertions passed")
'''
    with tempfile.TemporaryDirectory(prefix='aorus-profile-capsule-') as directory:
        work = Path(directory)
        unit = work / 'main.swift'
        unit.write_text(fixture)
        binary = work / 'test'
        subprocess.run([swiftc, '-warnings-as-errors', '-module-cache-path', str(work / 'cache'), str(unit), '-o', str(binary)], check=True)
        subprocess.run([str(binary)], check=True)


def check_profile_bar_transition(tg: Path, swiftc: str) -> None:
    display = tg / 'submodules/Display/Source'
    style = (display / 'NavigationExpansion.swift').read_text()
    coordinator = (display / 'NavigationTransitionCoordinator.swift').read_text()
    container = (display / 'Navigation/NavigationContainer.swift').read_text()
    chat = (tg / 'submodules/TelegramUI/Sources/ChatController.swift').read_text()
    bar_preference = block(chat, '    override public func aorusKeepsNavigationBarWithScreen(').replace('override public func', 'override func', 1)
    assert container.count('let style = navigationTransitionStyle(top: topController, bottom: bottomController, operation:') == 2
    assert container.count('style: style)') == 2, 'both tap and gesture navigation must use the chosen style'
    assert 'self.topTransitionSource = style.morphsNavigationBars ? topTransitionSource : nil' in coordinator
    assert 'self.bottomTransitionSource = style.morphsNavigationBars ? bottomTransitionSource : nil' in coordinator
    assert 'if style.morphsNavigationBars, let topNavigationBar' in coordinator

    fixture = '\n'.join((
        block(style, 'public enum NavigationTransitionStyle'),
        block(style, 'public enum NavigationExpansionOperation'),
        block(style, 'public func navigationTransitionStyle('),
        'extension NavigationTransitionStyle {\n' + block(style, '    var morphsNavigationBars: Bool {') + '\n}',
        '''
public protocol NavigationExpansionRenderer {}
struct Renderer: NavigationExpansionRenderer {}
let defaultNavigationExpansionRenderer: ((Int, Int, NavigationExpansionOperation) -> NavigationExpansionRenderer?)? = { _, _, _ in Renderer() }
public struct ContainerViewLayout {
    enum WidthClass { case compact, regular }
    struct Metrics { var widthClass = WidthClass.compact }
    var metrics = Metrics()
    var presentedInFormSheet = false
}
public class ViewController {
    var expansionRequests = 0
    func aorusKeepsNavigationBarWithScreen(whenPairedWith controller: ViewController) -> Bool { false }
    func navigationExpansionSource(above controller: ViewController, operation: NavigationExpansionOperation) -> Int? { expansionRequests += 1; return 1 }
    func navigationExpansionDestination(below controller: ViewController, operation: NavigationExpansionOperation) -> Int? { expansionRequests += 1; return 1 }
}
protocol PeerInfoScreen {}
final class Profile: ViewController, PeerInfoScreen {}
struct AorusGhostAvatarNavigationNode { var aorusHasCombinedControls: Bool }
struct Item { var customDisplayNode: Any? }
struct ChatInfo { var buttonItem: Item }
final class Chat: ViewController {
    var sideListPanel: Int?
    var sideListOpenFraction: Double = 0
    var isSideListDocked: Bool = false
    var chatInfoNavigationButton: ChatInfo?
''', bar_preference, '''
}
var checks = 0
for operation in [NavigationExpansionOperation.push, .pop, .interactivePop] {
    for combined in [false, true] { for profile in [false, true] { for sideList in [false, true] {
        let chat = Chat()
        chat.chatInfoNavigationButton = ChatInfo(buttonItem: Item(customDisplayNode: AorusGhostAvatarNavigationNode(aorusHasCombinedControls: combined)))
        chat.sideListPanel = sideList ? 1 : nil
        chat.sideListOpenFraction = sideList ? 1 : 0
        let destination = profile ? Profile() : ViewController()
        let style = navigationTransitionStyle(top: destination, bottom: chat, operation: operation, isFlat: false, layout: ContainerViewLayout(), reduceMotion: false)
        if combined && profile && !sideList {
            guard case .slideWithScreenNavigationBars = style else { preconditionFailure("the capsule slides as part of its own screen") }
            precondition(!style.morphsNavigationBars && chat.expansionRequests == 0 && destination.expansionRequests == 0)
        } else {
            guard case .expand = style else { preconditionFailure("other screens retain their normal expansion") }
            precondition(style.morphsNavigationBars && chat.expansionRequests == 1 && destination.expansionRequests == 1)
        }
        checks += 1
    } } }
}
print("Profile capsule navigation ownership: \\(checks) scenarios passed")
'''))
    with tempfile.TemporaryDirectory(prefix='aorus-profile-bar-transition-') as directory:
        work = Path(directory)
        unit = work / 'main.swift'
        unit.write_text(fixture)
        binary = work / 'test'
        subprocess.run([swiftc, '-warnings-as-errors', '-module-cache-path', str(work / 'cache'), str(unit), '-o', str(binary)], check=True)
        subprocess.run([str(binary)], check=True)


MUSIC_TESTS = r'''
var checks = 0
func expect(_ value: Bool, _ message: String) { checks += 1; if !value { fatalError(message) } }
func status(_ time: Double, duration: Double = 120, generation: Double = 100, rate: Double = 1, mode: MediaPlayerPlaybackStatus = .playing) -> MediaPlayerStatus {
    MediaPlayerStatus(generationTimestamp: generation, duration: duration, dimensions: .zero, timestamp: time, baseRate: rate, seekId: 0, status: mode, soundEnabled: true)
}
for rate in [0.5, 1, 2] { for duration in [30.0, 120, 600] {
    var state = AorusProfileMusicVisualState()
    expect(state.trackId == nil && state.phase == 0 && state.progress(now: 100) == 0, "stopped profile has static bars and no fill")
    state.update(trackId: "first", status: status(0, duration: duration, rate: rate))
    state.advance(now: 100); state.advance(now: 100.016)
    expect(state.playing && state.phase > 0, "only active music advances bars")
    expect(abs(state.progress(now: 105) - 5 * rate / duration) < 0.000001, "fill follows native elapsed time and playback speed")
    let phase = state.phase
    state.update(trackId: "first", status: status(10, duration: duration, mode: .paused))
    state.advance(now: 1000)
    expect(state.phase == phase && !state.playing, "pause freezes the current bar shape")
    expect(state.progress(now: 1000) == 10 / duration, "pause freezes the native playhead without wall-clock drift")
    state.update(trackId: "first", status: status(10, duration: duration, generation: 1000, rate: rate))
    state.advance(now: 1000); state.advance(now: 1000.016)
    expect(state.phase > phase && state.phase < phase + 0.1, "resume continues bars without a pause-time jump")
    expect(abs(state.progress(now: 1002) - (10 + 2 * rate) / duration) < 0.000001, "resume continues native progress")
    state.update(trackId: "second", status: status(0, duration: duration, generation: 2000))
    expect(state.phase == 0 && state.progress(now: 2000) == 0, "new track resets bars and progress")
    state.update(trackId: "second", status: status(duration * 0.7, duration: duration, generation: 2000, mode: .paused))
    expect(state.progress(now: 2000) == 0.7, "seeking uses the new native timestamp")
    state.update(trackId: nil, status: nil)
    expect(state.trackId == nil && state.phase == 0 && state.progress(now: 2000) == 0, "closing playback removes fill and restores static bars")
} }
for duration in [0.0, -10, .nan, .infinity] {
    var state = AorusProfileMusicVisualState(); state.update(trackId: 1, status: status(10, duration: duration))
    expect(state.progress(now: 110) == 0, "unavailable or invalid duration never creates invalid layer geometry")
}
var buffering = AorusProfileMusicVisualState()
buffering.update(trackId: 1, status: status(20, mode: .buffering(initial: false, whilePlaying: true, progress: 0, display: true)))
buffering.advance(now: 1000)
expect(!buffering.playing && buffering.phase == 0 && buffering.progress(now: 1000) == 20.0 / 120, "buffering does not pretend audio is already playing")
print("Profile native playback state passed: \(checks) assertions")
'''


SEND_TYPES = r'''
protocol MessageAttribute {}
struct TextEntitiesMessageAttribute: MessageAttribute { let entities: [Int] }
struct OtherAttribute: MessageAttribute {}
typealias MediaId = Int
protocol Media {}
final class TelegramMediaFile: Media { let fileId = 77 }
final class ChatTextInputTextCustomEmojiAttribute: NSObject { let file: TelegramMediaFile? = TelegramMediaFile() }
struct ChatTextInputAttributes { static let customEmoji = NSAttributedString.Key("customEmoji") }
func generateChatInputTextEntities(_ part: NSAttributedString) -> [Int] { part.length == 0 ? [] : [part.length] }
enum EntityTypes { case all }
func generateTextEntities(_ text: String, enabledTypes: EntityTypes, currentEntities: [Int]) -> [Int] { currentEntities }
enum EnqueueMessage {
    case message(text: String, attributes: [MessageAttribute], inlineStickers: [MediaId: Media], mediaReference: Int?, threadId: Int64?, replyToMessageId: Int?, replyToStoryId: Int?, localGroupingKey: Int64?, correlationId: Int64?, bubbleUpEmojiOrStickersets: [Int])
    case forward
}
struct Reply { var subjectModel: Int = 42 }
struct Interface { var replyMessageSubject: Reply? = Reply() }
struct Presentation { var interfaceState = Interface() }
struct FeeInput {
    let inputText: NSAttributedString
    var isEmpty: Bool { self.inputText.length == 0 }
}
struct FeeInterface {
    var editMessage: Int?; var mediaDraftState: Int?; var forwardMessageIds: [Int]?
    let effectiveInputState: FeeInput
    let attachmentDraft: AorusAttachmentDraft?
}
struct FeePanel { var mediaRecordingState: Int? }
struct FeeStars { var value: Int64 = 2 }
enum FeeSubject { case customChatContents, ordinary }
struct FeePresentation {
    var sendPaidMessageStars: FeeStars? = FeeStars()
    var editMessageState: Int?
    var inputTextPanelState = FeePanel()
    var subject = FeeSubject.ordinary
    let interfaceState: FeeInterface
    init(draft: AorusAttachmentDraft, text: String) {
        self.interfaceState = FeeInterface(effectiveInputState: FeeInput(inputText: NSAttributedString(string: text)), attachmentDraft: draft)
    }
}
final class Controller {
    var aorusAttachmentSendTextSeparately = true
    var aorusAttachmentSendCaption: NSAttributedString?
    var aorusAttachmentSendThread: Int64? = 5
    var aorusSendingAttachmentDraft: AorusAttachmentDraft?
    var presentationInterfaceState = Presentation()
'''
SEND_TESTS = r'''
var checks = 0
func expect(_ value: Bool, _ message: String) { checks += 1; if !value { fatalError(message) } }
let controller = Controller()
for count in [1, 2, 3, 10, 100] { for caption in ["", "  \n", "Caption", String(repeating: "a", count: 4097), String(repeating: "Line.\n", count: 1500)] { for above in [false, true] {
    let entries = (0..<count).map { index in AorusAttachmentDraft.Item(source: .library, assetIdentifier: "asset-\(index)", isVideo: index % 2 == 0, duration: 10, thumbnail: nil, adjustments: nil, timer: nil, spoiler: false, price: nil, livePhotoMode: nil) }
    controller.aorusSendingAttachmentDraft = AorusAttachmentDraft(items: entries, grouping: true, captionAbove: above, highQuality: true, forceLivePhoto: false)
    controller.aorusAttachmentSendCaption = NSAttributedString(string: caption)
    let media = (0..<count).map { index in EnqueueMessage.message(text: "Caption", attributes: [TextEntitiesMessageAttribute(entities: [7]), OtherAttribute()], inlineStickers: [:], mediaReference: index, threadId: 5, replyToMessageId: 42, replyToStoryId: nil, localGroupingKey: 123, correlationId: nil, bubbleUpEmojiOrStickersets: []) }
    let textCount = caption.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? 0 : breakChatInputText(trimChatInputText(NSAttributedString(string: caption))).count
    let outgoing = controller.aorusAttachmentDraftOutgoingMessages(media)
    expect(outgoing.count == count + textCount, "queue charges each actual media and text message")
    expect(2 * outgoing.count == 2 * count + 2 * textCount, "two-star price includes all photos/videos and text chunks")
    expect(controller.buttonAmount(draft: controller.aorusSendingAttachmentDraft!, text: caption) == Int64(2 * outgoing.count), "native button amount equals the exact queue charge including long text")
    let sentMedia = outgoing.filter { if case let .message(_, _, _, ref, _, _, _, _, _, _) = $0 { return ref != nil }; return false }
    expect(sentMedia.count == count, "no attachment is lost or counted as plain text")
    for item in sentMedia {
        if case let .message(text, attributes, _, _, thread, reply, _, grouping, _, _) = item {
            expect(text.isEmpty && !attributes.contains { $0 is TextEntitiesMessageAttribute } && attributes.contains { $0 is OtherAttribute }, "caption is sent once; native media attributes remain")
            expect(thread == 5 && reply == 42 && grouping == 123, "albums, thread and reply remain native")
        }
    }
    if textCount > 0, case let .message(_, _, _, reference, _, _, _, _, _, _) = above ? outgoing.first! : outgoing.last! { expect(reference == nil, "caption-above preserves text order") }
} } }
controller.aorusAttachmentSendTextSeparately = false
let gallery = [EnqueueMessage.forward]
expect(controller.aorusAttachmentDraftOutgoingMessages(gallery).count == 1 && controller.aorusAttachmentDraftTextMessages().isEmpty, "ordinary native gallery keeps its caption semantics")
controller.aorusAttachmentSendTextSeparately = true
controller.aorusAttachmentSendCaption = NSAttributedString(string: "Custom emoji", attributes: [ChatTextInputAttributes.customEmoji: ChatTextInputTextCustomEmojiAttribute()])
if case let .message(_, _, stickers, _, _, _, _, _, _, _) = controller.aorusAttachmentDraftTextMessages().first! { expect(stickers[77] != nil, "custom emoji files follow the caption into its native text message") }
print("Media draft native text/media queue passed: \(checks) assertions")
'''




def native_profile_views(tg):
    """The actual paging view, equalizer drawing and themed progress colour for UIKit tests."""
    tint = (tg / 'submodules/AorusGramUI/Sources/UI/GlassMorphism/AorusGlassProfileTint.swift').read_text()
    music = (tg / 'submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/AorusProfileMusicPlayback.swift').read_text()
    adapter = '''
import UIKit
final class AorusProfileMusicPlayback { func updateVisibility() {} }
enum AorusGlassProfileTint {
    static let pageBlendNotification = Notification.Name("ProfilePagingFixture")
    static let settleDuration = 0.3, refreshDuration = 0.25
    static var slide: (base: UIImage, image: UIImage, fraction: CGFloat, direction: CGFloat, trailing: UIImage?)?
    static var page: UIImage?
    static func pageSlide(for peerId: Int64) -> (base: UIImage, image: UIImage, fraction: CGFloat, direction: CGFloat, trailing: UIImage?)? { slide }
    static func pageBackgroundImage(for peerId: Int64) -> UIImage? { page }
}
'''
    return adapter + block(tint, 'public final class AorusProfilePageImageView:') + block(music, 'func aorusProfileMusicProgressColor(') + block(music, 'final class AorusProfileMusicEqualizerView:')

GATE_TESTS = r'''
var checks = 0
func expect(_ value: Bool, _ label: String) { checks += 1; if !value { fatalError(label) } }
let gate = NativeDraftGate()
var calls = 0, callbacks: [(Bool) -> Void] = [], closed = 0
gate.aorusPersistAttachmentDraft = { completion in calls += 1; callbacks.append(completion) }
gate.aorusPrepareAttachmentDraft(); gate.aorusPrepareAttachmentDraft(); gate.aorusPrepareAttachmentDraft()
expect(calls == 0, "rapid native selection updates are debounced")
runScheduledDraftWork()
expect(calls == 1 && gate.view.isUserInteractionEnabled, "one background preparation keeps gallery interaction enabled")
gate.aorusRequestAttachmentPersistence { closed += 1 }
gate.aorusRequestAttachmentPersistence { closed += 1 }
expect(calls == 1 && closed == 0, "dismissal joins a running preparation instead of racing it")
callbacks.removeFirst()(true)
expect(calls == 2 && !gate.view.isUserInteractionEnabled && closed == 0, "latest edits are captured before closing")
callbacks.removeFirst()(true)
expect(closed == 2 && gate.view.isUserInteractionEnabled, "all dismissal waiters run once after save")
gate.aorusRequestAttachmentPersistence { closed += 1 }
expect(calls == 2 && closed == 3, "an already committed selection does not write another draft")
gate.aorusPrepareAttachmentDraft()
runScheduledDraftWork()
expect(calls == 3, "new selection invalidates the previous finished snapshot")
callbacks.removeFirst()(true)
var failed = 0
gate.aorusRequestAttachmentPersistence(completion: { closed += 1 }, failed: { failed += 1 })
callbacks.removeFirst()(false)
expect(closed == 3 && gate.view.isUserInteractionEnabled, "failed final save preserves the gallery and permits retry")
expect(failed == 1, "a failed save tells the caller once, so state held for the picker is released")
gate.aorusRequestAttachmentPersistence { closed += 1 }
callbacks.removeFirst()(true)
expect(closed == 4 && calls == 5 && failed == 1, "retry completes one final dismissal")
gate.aorusPrepareAttachmentDraft()
gate.aorusPresentDraftGallery = {}
runScheduledDraftWork()
expect(calls == 5, "a picker marked as an editor after its restore asked for a save never writes one")
gate.aorusPresentDraftGallery = nil
gate.aorusHasSentAttachmentSelection = true
gate.aorusPrepareAttachmentDraft()
runScheduledDraftWork()
gate.aorusRequestAttachmentPersistence { closed += 1 }
expect(calls == 5 && closed == 5, "sent selection cannot reappear as a prepared draft")
print("Native draft dismissal gate passed: \(checks) assertions")
'''


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('telegram_source', type=Path)
    parser.add_argument('--swiftc', default='swiftc')
    args = parser.parse_args()
    check_refinements(args.telegram_source, args.swiftc)
