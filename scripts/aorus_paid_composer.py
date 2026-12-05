"""Keep the measured and painted composer geometry aligned with the paid send capsule."""
from pathlib import Path
from aorus_attachment_drafts import edit


def patch_paid_composer(tg: Path) -> None:
    path = tg / 'submodules/TelegramUI/Components/Chat/ChatTextInputPanelNode/Sources/ChatTextInputPanelNode.swift'
    source = path.read_text()
    if 'chatTextInputActionControlsWidth(isAgentLayout: isAgentLayout, agentTextRightReserve: self.agentTextRightReserve, sendButtonShown: sendButtonShown && !AorusOldInterface.isEnabled, sendButtonWidth: sendActionButtonsSize.width)' in source:
        # Telegram 13.5 already passes sendActionButtonsSize.width directly into chatTextInputActionControlsWidth.
        pass
    elif '(sendButtonShown && !AorusOldInterface.isEnabled ? effectiveActionButtonsSize.width : 0.0))' in source or '(sendButtonShown && !AorusOldInterface.isEnabled ? sendActionButtonsSize.width : 0.0))' in source:
        # Telegram 13.2: the agent composer reserves its own width ahead of this choice.
        source = edit(source,
            '(sendButtonShown && !AorusOldInterface.isEnabled ? effectiveActionButtonsSize.width : 0.0))',
            '(sendButtonShown && !AorusOldInterface.isEnabled ? sendActionButtonsSize.width : 0.0))',
            'caption and accessory controls reserve the same paid capsule')
    else:
        source = edit(source,
            'actionControlsWidth: sendButtonShown && !AorusOldInterface.isEnabled ? effectiveActionButtonsSize.width : 0.0)',
            'actionControlsWidth: sendButtonShown && !AorusOldInterface.isEnabled ? sendActionButtonsSize.width : 0.0)',
            'caption and accessory controls reserve the same paid capsule')
    source = edit(source,
        'sendActionControlsWidth: AorusOldInterface.isEnabled ? 0.0 : sendActionButtonsSize.width, maxHeight:',
        'sendActionControlsWidth: sendButtonIsLaidOut ? sendActionButtonsSize.width : 0.0, maxHeight:',
        'measure the actual visible send control')
    anchor = '        var textFieldInsets = self.textFieldInsets(metrics: metrics, bottomInset: bottomInset)\n'
    source = edit(source, anchor, anchor + '''        if AorusOldInterface.isEnabled && sendButtonIsLaidOut {
            textFieldInsets.right += max(0.0, sendActionButtonsSize.width - 39.0)
        }
''', 'classic field makes room for the entire paid capsule')
    start = source.index('    private func calculateTextFieldMetrics(')
    end = source.index('\n    private func ', start + 1)
    method = source[start:end]
    method = edit(method,
        '        let textFieldInsets = self.textFieldInsets(metrics: metrics, bottomInset: bottomInset)\n',
        '''        var textFieldInsets = self.textFieldInsets(metrics: metrics, bottomInset: bottomInset)
        if AorusOldInterface.isEnabled {
            textFieldInsets.right += max(0.0, sendActionControlsWidth - 39.0)
        }
''', 'classic measured width matches the laid out field')
    method = edit(method, 'actionControlsWidth: sendActionControlsWidth)', 'actionControlsWidth: AorusOldInterface.isEnabled ? 0.0 : sendActionControlsWidth)', 'classic send slot is outside the field')
    source = source[:start] + method + source[end:]
    source = edit(source,
        'CGPoint(x: textInputContainerBackgroundFrame.maxX + 40.5 - sendActionButtonsSize.width,',
        'CGPoint(x: textInputContainerBackgroundFrame.maxX + 1.5,',
        'classic send capsule begins beside the field at every width')
    source = edit(source,
        '        // The send button sits inside the input container in every layout (at its trailing end), on its glass, so that\n'
        '        // it goes with the glass as that gives under a finger (a drag on a voice draft\'s trim handles, a tap in the\n'
        '        // text). Except where it is live glass of its own (bubble-free mode, outside the agent layout): live glass in a\n'
        '        // glass\'s content renders nothing, so that one stays on the panel\'s glass, as it was.\n'
        '        let sendActionButtonsInField = isAgentLayout || !self.sendActionButtons.usesSendButtonGlass(interfaceState: interfaceState)\n',
        '        // Agent send follows the input glass. The classic slot and a separate glass send\n'
        '        // button sit on the panel so they can draw and receive taps outside the field.\n'
        '        let sendActionButtonsInField = isAgentLayout || (!AorusOldInterface.isEnabled && !self.sendActionButtons.usesSendButtonGlass(interfaceState: interfaceState))\n',
        'classic and MAX send outside the field receives touches')
    path.write_text(source)
