"""Exercise the installed AorusAI row fitting with real UIKit and TextKit."""
from pathlib import Path
from telegram13_list_check import block


def ai_message_layout_test_source(tg: Path) -> str:
    ai = tg / 'submodules/AorusGramUI/Sources/Features/AI'
    controller = (ai / 'AorusAIControllers.swift').read_text()
    mentions = (ai / 'AorusAIMention.swift').read_text()
    assert 'assistantRowHeights[id] = newHeight' in controller
    assert 'view.invalidateMessageHeight()' in block(controller, '    func applyIncremental(message:')
    text = '\n'.join(block(mentions, sig) for sig in (
        '    static func make() -> AorusAIMentionTextView',
        '    func fitMessageHeight(width:', '    func invalidateMessageHeight()'
    )).replace('AorusAIMentionTextView', 'AorusAIMessageLayoutText')
    cell = '\n'.join(block(controller, sig) for sig in (
        '    private func fitAssistantText(for width:',
        '    func fittingAssistantHeight(for width:',
        '    override func systemLayoutSizeFitting('
    ))
    height_delegate = block(controller, '    func tableView(_ tableView: UITableView, heightForRowAt indexPath: IndexPath)')
    return '''import UIKit

private final class AorusAIMessageLayoutText: UITextView {
    private var messageHeightConstraint: NSLayoutConstraint?
    private var measuredMessageWidth: CGFloat?
''' + text + '''
}

private final class AorusAIMessageLayoutCell: UITableViewCell {
    private enum Slot {
        case text(AorusAIMessageLayoutText)
        case quote(AorusAIMessageLayoutText)
        case code, table, separator
    }
    private let contentStack = UIStackView()
    private let contentInsets = UIEdgeInsets(top: 12, left: 20, bottom: 12, right: 20)
    let messageText = AorusAIMessageLayoutText.make()
    let configuredMessageId: UUID? = UUID()
    private let isUserMessage = false
    private var slots: [Slot] = []

    override init(style: UITableViewCell.CellStyle, reuseIdentifier: String?) {
        super.init(style: style, reuseIdentifier: reuseIdentifier)
        messageText.isScrollEnabled = false
        messageText.textContainerInset = .zero
        messageText.textContainer.lineFragmentPadding = 0
        messageText.font = .systemFont(ofSize: 16.5)
        let trail = UILabel()
        trail.text = "Работал 26 с"
        trail.font = .systemFont(ofSize: 13)
        contentStack.axis = .vertical
        contentStack.spacing = 7
        contentStack.addArrangedSubview(trail)
        let bubble = UIView()
        contentStack.addArrangedSubview(bubble)
        bubble.addSubview(messageText)
        contentView.addSubview(contentStack)
        contentStack.translatesAutoresizingMaskIntoConstraints = false
        messageText.translatesAutoresizingMaskIntoConstraints = false
        let bottom = contentStack.bottomAnchor.constraint(lessThanOrEqualTo: contentView.bottomAnchor, constant: -12)
        bottom.priority = .defaultHigh
        NSLayoutConstraint.activate([
            contentStack.topAnchor.constraint(equalTo: contentView.topAnchor, constant: 12),
            contentStack.leadingAnchor.constraint(equalTo: contentView.leadingAnchor, constant: 20),
            contentStack.trailingAnchor.constraint(equalTo: contentView.trailingAnchor, constant: -20),
            bottom,
            messageText.topAnchor.constraint(equalTo: bubble.topAnchor),
            messageText.bottomAnchor.constraint(equalTo: bubble.bottomAnchor),
            messageText.leadingAnchor.constraint(equalTo: bubble.leadingAnchor),
            messageText.trailingAnchor.constraint(equalTo: bubble.trailingAnchor)
        ])
        slots = [.text(messageText)]
    }

    required init?(coder: NSCoder) { fatalError() }

    func setAnswer(_ answer: String) {
        messageText.attributedText = NSAttributedString(string: answer, attributes: [.font: UIFont.systemFont(ofSize: 16.5)])
        messageText.invalidateMessageHeight()
    }
''' + cell + '''
}

@MainActor private final class AorusAIMessageLayoutTable: NSObject, UITableViewDataSource, UITableViewDelegate {
    struct Message { let id: UUID }
    struct Conversation { let messages: [Message] }
    let assistant = AorusAIMessageLayoutCell(style: .default, reuseIdentifier: nil)
    private let next = UITableViewCell(style: .default, reuseIdentifier: nil)
    let table = UITableView(frame: .zero, style: .plain)
    var rowMeasurementWidth: CGFloat = 0
    var assistantRowHeights: [UUID: CGFloat] = [:]
    lazy var conversation = Conversation(messages: [Message(id: assistant.configuredMessageId!), Message(id: UUID())])

    override init() {
        super.init()
        table.separatorStyle = .none
        table.estimatedRowHeight = 100
        table.rowHeight = UITableView.automaticDimension
        table.dataSource = self
        table.delegate = self
    }

    func tableView(_ tableView: UITableView, numberOfRowsInSection section: Int) -> Int { 2 }

    func tableView(_ tableView: UITableView, cellForRowAt indexPath: IndexPath) -> UITableViewCell {
        indexPath.row == 0 ? assistant : next
    }
''' + height_delegate + r'''
}

@MainActor func runAIMessageLayoutRegression(window: UIWindow) -> Int {
    let row = IndexPath(row: 0, section: 0)
    let next = IndexPath(row: 1, section: 0)
    var checks = 0
    func expect(_ condition: Bool, _ label: String) { checks += 1; precondition(condition, label) }
    let short = "Gamarjoba 🌿"
    let long = short + "\n" + String(repeating: "ქართული, русский и English on several lines.\n", count: 7)
    for width: CGFloat in [320, 390, 768] {
        let probe = AorusAIMessageLayoutTable()
        let table = probe.table
        table.frame = CGRect(x: 0, y: 0, width: width, height: 800)
        window.addSubview(table)
        defer { table.removeFromSuperview() }
        probe.rowMeasurementWidth = width
        probe.assistant.setAnswer(short)
        table.reloadData()
        table.layoutIfNeeded()
        let original = probe.assistant.fittingAssistantHeight(for: width)!
        for answer in [long, short, long] {
            probe.assistant.setAnswer(answer)
            let height = probe.assistant.fittingAssistantHeight(for: width)!
            probe.assistantRowHeights[probe.assistant.configuredMessageId!] = height
            UIView.performWithoutAnimation {
                table.beginUpdates()
                table.endUpdates()
                table.layoutIfNeeded()
            }
            probe.assistant.contentView.layoutIfNeeded()
            let textView = probe.assistant.messageText
            let textHeight = textView.sizeThatFits(CGSize(width: width - 40, height: .greatestFiniteMagnitude)).height
            expect(abs(table.rectForRow(at: row).height - height) < 1, "the table publishes the current height immediately")
            expect(textView.bounds.height >= textHeight - 0.5, "the whole answer fits in its text view")
            expect(table.rectForRow(at: next).minY >= table.rectForRow(at: row).maxY - 0.5, "the next message stays below the answer")
            expect(answer == short ? abs(height - original) < 1 : height > original + 80, "a row grows and shrinks with the text")
        }
        let narrow = probe.assistant.fittingAssistantHeight(for: 100)!
        expect(narrow > probe.assistant.fittingAssistantHeight(for: width)!, "a width change remeasures the current text")
    }
    print("AI companion message layout: \(checks) UIKit assertions passed")
    return checks
}
'''
