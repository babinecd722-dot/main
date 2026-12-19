"""Round-video recording resilience and attachment-button bin animation recovery.

Fixes two user-reported defects on Telegram 13.5:
1. Round-video recording closing immediately after the first camera frame:
   - CameraNeo RoundVideoFrameProcessor bundle lookup fallback (framework -> getAppBundle -> Bundle.main).
   - CameraNeo VideoRecorder: ensure temp dir exists, fallback video color properties when
     AVAssetWriter.canApply rejects raw camera color attachments, retry startWriting once
     with plain mono 48kHz AAC if custom input audio layout fails, and drop transient
     non-fatal audio append mismatches instead of terminating on route changes.
   - CameraLegacy CameraOutput: fall back to standard AAC settings when
     recommendedAudioSettingsForAssetWriter returns nil instead of immediately failing
     with .audioInitializationError right after the first preview frame.
   - VideoMessageCameraScreen: recover automatically from first-frame CameraNeo startup
     errors by switching seamlessly to LegacyCameraImpl (and retrying audio session once
     on .audioInitializationError) instead of aborting the recording.
2. Paperclip attachment icon disappearing permanently after cancelling or deleting an
   unsent round video (or voice note):
   - LottieComponent.View: preserve playOnceCompletion when playOnce() is deferred until
     visibilityUpdated() or loadAnimation() (upstream calls self.playOnce() with default
     completion: nil, wiping the saved completion), and invoke completion immediately if
     content loading fails.
   - ChatTextInputPanelNode: track active remove-bin Lottie views, clean up prior views
     on re-entry, guard with a completion failsafe, and ensure attachmentButtonIcon is
     restored whenever no bin animation is active.
"""
from pathlib import Path


def _replace_once(text: str, anchor: str, replacement: str, label: str) -> str:
    if replacement in text:
        return text
    count = text.count(anchor)
    if count != 1:
        raise RuntimeError(f"RoundVideoFixes: {label}: expected 1 anchor, found {count}")
    return text.replace(anchor, replacement, 1)


def patch_lottie_play_once_completion(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Components/LottieComponent/Sources/LottieComponent.swift"
    if not path.is_file():
        raise RuntimeError("RoundVideoFixes: LottieComponent.swift not found")
    text = path.read_text(encoding="utf-8")
    marker = "// AorusGram: preserve deferred playOnce completion"
    if marker in text:
        print("RoundVideoFixes: LottieComponent already patched")
        return

    text = _replace_once(
        text,
        "        private var playOnceCompletion: (() -> Void)?\n",
        "        " + marker + "\n"
        "        private var playOnceCompletion: (() -> Void)?\n"
        "        private var didFinishContentLoad: Bool = false\n",
        "LottieComponent didFinishContentLoad property",
    )
    text = _replace_once(
        text,
        "        private func visibilityUpdated() {\n"
        "            if self.isEffectivelyVisible {\n"
        "                if self.scheduledPlayOnce {\n"
        "                    self.playOnce()\n"
        "                } else {\n",
        "        private func visibilityUpdated() {\n"
        "            if self.isEffectivelyVisible {\n"
        "                if self.scheduledPlayOnce {\n"
        "                    self.playOnce(completion: self.playOnceCompletion)\n"
        "                } else {\n",
        "LottieComponent visibilityUpdated completion",
    )
    text = _replace_once(
        text,
        "        public func playOnce(delay: Double = 0.0, force: Bool = false, completion: (() -> Void)? = nil) {\n"
        "            self.playOnceCompletion = completion\n"
        "            \n"
        "            guard let _ = self.animationInstance, let animationFrameRange = self.animationFrameRange else {\n"
        "                self.scheduledPlayOnce = true\n"
        "                return\n"
        "            }\n",
        "        public func playOnce(delay: Double = 0.0, force: Bool = false, completion: (() -> Void)? = nil) {\n"
        "            self.playOnceCompletion = completion\n"
        "            \n"
        "            guard let _ = self.animationInstance, let animationFrameRange = self.animationFrameRange else {\n"
        "                if self.didFinishContentLoad {\n"
        "                    let pending = self.playOnceCompletion\n"
        "                    self.playOnceCompletion = nil\n"
        "                    self.scheduledPlayOnce = false\n"
        "                    pending?()\n"
        "                } else {\n"
        "                    self.scheduledPlayOnce = true\n"
        "                }\n"
        "                return\n"
        "            }\n",
        "LottieComponent playOnce failed-load guard",
    )
    text = _replace_once(
        text,
        "            if self.scheduledPlayOnce && self.isEffectivelyVisible {\n"
        "                self.scheduledPlayOnce = false\n"
        "                self.playOnce()\n"
        "            } else {\n"
        "                self.updateImage()\n"
        "            }\n",
        "            self.didFinishContentLoad = true\n"
        "            if self.scheduledPlayOnce {\n"
        "                if self.animationInstance == nil || self.animationFrameRange == nil {\n"
        "                    self.scheduledPlayOnce = false\n"
        "                    let pending = self.playOnceCompletion\n"
        "                    self.playOnceCompletion = nil\n"
        "                    pending?()\n"
        "                } else if self.isEffectivelyVisible {\n"
        "                    self.scheduledPlayOnce = false\n"
        "                    self.playOnce(completion: self.playOnceCompletion)\n"
        "                } else {\n"
        "                    self.updateImage()\n"
        "                }\n"
        "            } else {\n"
        "                self.updateImage()\n"
        "            }\n",
        "LottieComponent loadAnimation completion",
    )
    text = _replace_once(
        text,
        "            if previousComponent?.content != component.content {\n"
        "                self.currentContentDisposable?.dispose()\n",
        "            if previousComponent?.content != component.content {\n"
        "                self.didFinishContentLoad = false\n"
        "                self.currentContentDisposable?.dispose()\n",
        "LottieComponent content reload reset",
    )
    path.write_text(text, encoding="utf-8")
    print("RoundVideoFixes: patched LottieComponent deferred playOnce completion")


def patch_attachment_icon_recovery(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Components/Chat/ChatTextInputPanelNode/Sources/ChatTextInputPanelNode.swift"
    if not path.is_file():
        raise RuntimeError("RoundVideoFixes: ChatTextInputPanelNode.swift not found")
    text = path.read_text(encoding="utf-8")
    marker = "// AorusGram: attachment icon bin-animation recovery"
    if marker in text:
        print("RoundVideoFixes: ChatTextInputPanelNode already patched")
        return

    text = _replace_once(
        text,
        "    private var audioRecordingRemoveAnimationState: AudioRecordingRemoveAnimationState?\n",
        "    private var audioRecordingRemoveAnimationState: AudioRecordingRemoveAnimationState?\n"
        "    " + marker + "\n"
        "    private var aorusRemoveBinAnimationView: UIView?\n"
        "    private func aorusFinishRemoveBinAnimation(restoreIcon: Bool) {\n"
        "        if let activeView = self.aorusRemoveBinAnimationView {\n"
        "            self.aorusRemoveBinAnimationView = nil\n"
        "            activeView.removeFromSuperview()\n"
        "        }\n"
        "        if restoreIcon {\n"
        "            self.attachmentButtonIcon.isHidden = false\n"
        "            self.attachmentButtonIcon.alpha = 1.0\n"
        "            self.attachmentButtonIcon.layer.transform = CATransform3DIdentity\n"
        "        }\n"
        "    }\n",
        "ChatTextInputPanelNode bin animation tracking property",
    )

    preview_old = (
        "            if let dotAnimationView = dotAnimation.view as? LottieComponent.View {\n"
        "                self.attachmentButtonBackground.contentView.addSubview(dotAnimationView)\n"
        "                dotAnimationView.frame = dotAnimationSize.centered(in: self.attachmentButtonBackground.contentView.bounds)\n"
        "                \n"
        "                self.attachmentButtonIcon.isHidden = true\n"
        "                dotAnimationView.playOnce(completion: { [weak self, weak dotAnimationView] in\n"
        "                    guard let self else {\n"
        "                        return\n"
        "                    }\n"
        "                    \n"
        "                    let transition: ComponentTransition = .easeInOut(duration: 0.2)\n"
        "                    \n"
        "                    if let dotAnimationView {\n"
        "                        transition.setAlpha(view: dotAnimationView, alpha: 0.0, completion: { [weak dotAnimationView] _ in\n"
        "                            dotAnimationView?.removeFromSuperview()\n"
        "                        })\n"
        "                        transition.setScale(view: dotAnimationView, scale: 0.001)\n"
        "                    }\n"
        "                    \n"
        "                    self.attachmentButtonIcon.isHidden = false\n"
        "                    transition.animateAlpha(view: self.attachmentButtonIcon, from: 0.0, to: 1.0)\n"
        "                    transition.animateScale(view: self.attachmentButtonIcon, from: 0.001, to: 1.0)\n"
        "                })\n"
        "            }\n"
    )
    preview_new = (
        "            if let dotAnimationView = dotAnimation.view as? LottieComponent.View {\n"
        "                self.aorusFinishRemoveBinAnimation(restoreIcon: false)\n"
        "                self.aorusRemoveBinAnimationView = dotAnimationView\n"
        "                self.attachmentButtonBackground.contentView.addSubview(dotAnimationView)\n"
        "                dotAnimationView.frame = dotAnimationSize.centered(in: self.attachmentButtonBackground.contentView.bounds)\n"
        "                \n"
        "                self.attachmentButtonIcon.isHidden = true\n"
        "                let aorusRestoreAttachmentIcon: () -> Void = { [weak self, weak dotAnimationView] in\n"
        "                    guard let self else {\n"
        "                        dotAnimationView?.removeFromSuperview()\n"
        "                        return\n"
        "                    }\n"
        "                    guard let dotAnimationView, self.aorusRemoveBinAnimationView === dotAnimationView else {\n"
        "                        dotAnimationView?.removeFromSuperview()\n"
        "                        return\n"
        "                    }\n"
        "                    self.aorusRemoveBinAnimationView = nil\n"
        "                    \n"
        "                    let transition: ComponentTransition = .easeInOut(duration: 0.2)\n"
        "                    transition.setAlpha(view: dotAnimationView, alpha: 0.0, completion: { [weak dotAnimationView] _ in\n"
        "                        dotAnimationView?.removeFromSuperview()\n"
        "                    })\n"
        "                    transition.setScale(view: dotAnimationView, scale: 0.001)\n"
        "                    \n"
        "                    self.attachmentButtonIcon.isHidden = false\n"
        "                    self.attachmentButtonIcon.alpha = 1.0\n"
        "                    self.attachmentButtonIcon.layer.transform = CATransform3DIdentity\n"
        "                    transition.animateAlpha(view: self.attachmentButtonIcon, from: 0.0, to: 1.0)\n"
        "                    transition.animateScale(view: self.attachmentButtonIcon, from: 0.001, to: 1.0)\n"
        "                }\n"
        "                dotAnimationView.playOnce(completion: aorusRestoreAttachmentIcon)\n"
        "                Queue.mainQueue().after(2.2, aorusRestoreAttachmentIcon)\n"
        "            }\n"
    )
    text = _replace_once(text, preview_old, preview_new, "ChatTextInputPanelNode previewToAttachButton bin recovery")

    recording_old = (
        "                    if let dotAnimationView = dotAnimation.view as? LottieComponent.View {\n"
        "                        self.attachmentButtonBackground.contentView.addSubview(dotAnimationView)\n"
        "                        dotAnimationView.frame = dotAnimationSize.centered(in: sourceFrame)\n"
        "                        \n"
        "                        transition.updatePosition(layer: dotAnimationView.layer, position: self.attachmentButtonBackground.contentView.bounds.center)\n"
        "                        \n"
        "                        self.attachmentButtonIcon.isHidden = true\n"
        "                        dotAnimationView.playOnce(completion: { [weak self, weak dotAnimationView] in\n"
        "                            guard let self else {\n"
        "                                return\n"
        "                            }\n"
        "                            \n"
        "                            let transition: ComponentTransition = .easeInOut(duration: 0.2)\n"
        "                            \n"
        "                            if let dotAnimationView {\n"
        "                                transition.setAlpha(view: dotAnimationView, alpha: 0.0, completion: { [weak dotAnimationView] _ in\n"
        "                                    dotAnimationView?.removeFromSuperview()\n"
        "                                })\n"
        "                                transition.setScale(view: dotAnimationView, scale: 0.001)\n"
        "                            }\n"
        "                            \n"
        "                            self.attachmentButtonIcon.isHidden = false\n"
        "                            transition.animateAlpha(view: self.attachmentButtonIcon, from: 0.0, to: 1.0)\n"
        "                            transition.animateScale(view: self.attachmentButtonIcon, from: 0.001, to: 1.0)\n"
        "                        })\n"
        "                    }\n"
    )
    recording_new = (
        "                    if let dotAnimationView = dotAnimation.view as? LottieComponent.View {\n"
        "                        self.aorusFinishRemoveBinAnimation(restoreIcon: false)\n"
        "                        self.aorusRemoveBinAnimationView = dotAnimationView\n"
        "                        self.attachmentButtonBackground.contentView.addSubview(dotAnimationView)\n"
        "                        dotAnimationView.frame = dotAnimationSize.centered(in: sourceFrame)\n"
        "                        \n"
        "                        transition.updatePosition(layer: dotAnimationView.layer, position: self.attachmentButtonBackground.contentView.bounds.center)\n"
        "                        \n"
        "                        self.attachmentButtonIcon.isHidden = true\n"
        "                        let aorusRestoreAttachmentIcon: () -> Void = { [weak self, weak dotAnimationView] in\n"
        "                            guard let self else {\n"
        "                                dotAnimationView?.removeFromSuperview()\n"
        "                                return\n"
        "                            }\n"
        "                            guard let dotAnimationView, self.aorusRemoveBinAnimationView === dotAnimationView else {\n"
        "                                dotAnimationView?.removeFromSuperview()\n"
        "                                return\n"
        "                            }\n"
        "                            self.aorusRemoveBinAnimationView = nil\n"
        "                            \n"
        "                            let transition: ComponentTransition = .easeInOut(duration: 0.2)\n"
        "                            transition.setAlpha(view: dotAnimationView, alpha: 0.0, completion: { [weak dotAnimationView] _ in\n"
        "                                dotAnimationView?.removeFromSuperview()\n"
        "                            })\n"
        "                            transition.setScale(view: dotAnimationView, scale: 0.001)\n"
        "                            \n"
        "                            self.attachmentButtonIcon.isHidden = false\n"
        "                            self.attachmentButtonIcon.alpha = 1.0\n"
        "                            self.attachmentButtonIcon.layer.transform = CATransform3DIdentity\n"
        "                            transition.animateAlpha(view: self.attachmentButtonIcon, from: 0.0, to: 1.0)\n"
        "                            transition.animateScale(view: self.attachmentButtonIcon, from: 0.001, to: 1.0)\n"
        "                        }\n"
        "                        dotAnimationView.playOnce(completion: aorusRestoreAttachmentIcon)\n"
        "                        Queue.mainQueue().after(2.2, aorusRestoreAttachmentIcon)\n"
        "                    }\n"
    )
    text = _replace_once(text, recording_old, recording_new, "ChatTextInputPanelNode recordingToAttachButton bin recovery")

    text = _replace_once(
        text,
        "        if let mediaRecordingState {\n"
        "            audioRecordingItemsAlpha = 0.0\n",
        "        if let mediaRecordingState {\n"
        "            self.aorusFinishRemoveBinAnimation(restoreIcon: true)\n"
        "            audioRecordingItemsAlpha = 0.0\n",
        "ChatTextInputPanelNode clear bin animation on new recording",
    )

    text = _replace_once(
        text,
        "        if let _ = self.attachmentButtonIcon.image {\n"
        "            transition.updateFrame(view: self.attachmentButtonIcon, frame: CGRect(origin: CGPoint(x: 0.0, y: attachmentButtonFrame.height - 40.0), size: CGSize(width: 40, height: 40)))\n"
        "        }\n",
        "        if self.aorusRemoveBinAnimationView == nil && self.attachmentButtonIcon.isHidden {\n"
        "            self.attachmentButtonIcon.isHidden = false\n"
        "            self.attachmentButtonIcon.alpha = 1.0\n"
        "            self.attachmentButtonIcon.layer.transform = CATransform3DIdentity\n"
        "        }\n"
        "        if let _ = self.attachmentButtonIcon.image {\n"
        "            transition.updateFrame(view: self.attachmentButtonIcon, frame: CGRect(origin: CGPoint(x: 0.0, y: attachmentButtonFrame.height - 40.0), size: CGSize(width: 40, height: 40)))\n"
        "        }\n",
        "ChatTextInputPanelNode layout visibility guard",
    )

    path.write_text(text, encoding="utf-8")
    print("RoundVideoFixes: patched ChatTextInputPanelNode attachment icon recovery")


def patch_camera_neo_round_video_resilience(tg: Path) -> None:
    processor_path = tg / "submodules/Camera/CameraNeo/Sources/RoundVideoFrameProcessor.swift"
    if not processor_path.is_file():
        raise RuntimeError("RoundVideoFixes: RoundVideoFrameProcessor.swift not found")
    text = processor_path.read_text(encoding="utf-8")
    marker = "// AorusGram: CameraNeoBundle fallback lookup"
    if marker not in text:
        if "import AppBundle\n" not in text:
            text = _replace_once(
                text,
                "import Camera\n",
                "import Camera\nimport AppBundle\n",
                "RoundVideoFrameProcessor AppBundle import",
            )
        text = _replace_once(
            text,
            "        let containingBundle = Bundle(for: CameraBundleMarker.self)\n"
            "        guard let bundleUrl = containingBundle.url(forResource: \"CameraNeoBundle\", withExtension: \"bundle\"),\n",
            "        " + marker + "\n"
            "        let containingBundle = Bundle(for: CameraBundleMarker.self)\n"
            "        let bundleUrl = containingBundle.url(forResource: \"CameraNeoBundle\", withExtension: \"bundle\")\n"
            "            ?? getAppBundle().url(forResource: \"CameraNeoBundle\", withExtension: \"bundle\")\n"
            "            ?? Bundle.main.url(forResource: \"CameraNeoBundle\", withExtension: \"bundle\")\n"
            "        guard let bundleUrl,\n",
            "RoundVideoFrameProcessor CameraNeoBundle lookup",
        )
        processor_path.write_text(text, encoding="utf-8")
        print("RoundVideoFixes: patched RoundVideoFrameProcessor bundle lookup")

    recorder_path = tg / "submodules/Camera/CameraNeo/Sources/VideoRecorder.swift"
    if not recorder_path.is_file():
        raise RuntimeError("RoundVideoFixes: CameraNeo VideoRecorder.swift not found")
    rtext = recorder_path.read_text(encoding="utf-8")
    rmarker = "// AorusGram: CameraNeo first-frame writer resilience"
    if rmarker not in rtext:
        rtext = _replace_once(
            rtext,
            "    private var thumbnail: UIImage?\n",
            "    " + rmarker + "\n"
            "    private var aorusUsedFallbackAudioWriter = false\n"
            "    private var thumbnail: UIImage?\n",
            "CameraNeo VideoRecorder fallback state",
        )
        rtext = _replace_once(
            rtext,
            "    private func prepareWriterIfNeeded(firstVideoFrame: PendingVideoFrame) {\n"
            "        guard self.assetWriter == nil else {\n"
            "            return\n"
            "        }\n"
            "        try? FileManager.default.removeItem(at: self.url)\n",
            "    private func prepareWriterIfNeeded(firstVideoFrame: PendingVideoFrame) {\n"
            "        guard self.assetWriter == nil else {\n"
            "            return\n"
            "        }\n"
            "        try? FileManager.default.createDirectory(at: self.url.deletingLastPathComponent(), withIntermediateDirectories: true)\n"
            "        try? FileManager.default.removeItem(at: self.url)\n",
            "CameraNeo VideoRecorder ensure temp directory",
        )
        rtext = _replace_once(
            rtext,
            "        let videoSettings: [String: Any] = [\n"
            "            AVVideoCodecKey: AVVideoCodecType.h264,\n"
            "            AVVideoWidthKey: RoundVideoFrameProcessor.outputWidth,\n"
            "            AVVideoHeightKey: RoundVideoFrameProcessor.outputHeight,\n"
            "            AVVideoCompressionPropertiesKey: compressionProperties,\n"
            "            AVVideoColorPropertiesKey: RoundVideoFrameProcessor.videoColorProperties(from: firstVideoFrame.source)\n"
            "        ]\n"
            "        guard assetWriter.canApply(outputSettings: videoSettings, forMediaType: .video) else {\n"
            "            self.fail()\n"
            "            return\n"
            "        }\n",
            "        let baseVideoSettings: [String: Any] = [\n"
            "            AVVideoCodecKey: AVVideoCodecType.h264,\n"
            "            AVVideoWidthKey: RoundVideoFrameProcessor.outputWidth,\n"
            "            AVVideoHeightKey: RoundVideoFrameProcessor.outputHeight,\n"
            "            AVVideoCompressionPropertiesKey: compressionProperties\n"
            "        ]\n"
            "        var preferredVideoSettings = baseVideoSettings\n"
            "        preferredVideoSettings[AVVideoColorPropertiesKey] = RoundVideoFrameProcessor.videoColorProperties(from: firstVideoFrame.source)\n"
            "        var standardVideoSettings = baseVideoSettings\n"
            "        standardVideoSettings[AVVideoColorPropertiesKey] = [\n"
            "            AVVideoColorPrimariesKey: AVVideoColorPrimaries_ITU_R_709_2,\n"
            "            AVVideoTransferFunctionKey: AVVideoTransferFunction_ITU_R_709_2,\n"
            "            AVVideoYCbCrMatrixKey: AVVideoYCbCrMatrix_ITU_R_709_2\n"
            "        ]\n"
            "        let videoSettings: [String: Any]\n"
            "        if assetWriter.canApply(outputSettings: preferredVideoSettings, forMediaType: .video) {\n"
            "            videoSettings = preferredVideoSettings\n"
            "        } else if assetWriter.canApply(outputSettings: standardVideoSettings, forMediaType: .video) {\n"
            "            videoSettings = standardVideoSettings\n"
            "        } else if assetWriter.canApply(outputSettings: baseVideoSettings, forMediaType: .video) {\n"
            "            videoSettings = baseVideoSettings\n"
            "        } else {\n"
            "            self.fail()\n"
            "            return\n"
            "        }\n",
            "CameraNeo VideoRecorder color properties fallback",
        )
        rtext = _replace_once(
            rtext,
            "        guard assetWriter.startWriting() else {\n"
            "            self.log?(\"writer did not start: \\(assetWriter.error.map { String(describing: $0) } ?? \"no error\")\")\n"
            "            self.fail()\n"
            "            return\n"
            "        }\n"
            "        assetWriter.startSession(atSourceTime: pendingFirstVideoFrame.presentationTime)\n",
            "        var activeWriter = assetWriter\n"
            "        if !activeWriter.startWriting() {\n"
            "            self.log?(\"writer did not start: \\(activeWriter.error.map { String(describing: $0) } ?? \"no error\")\")\n"
            "            if self.hasAudio && !self.aorusUsedFallbackAudioWriter && self.aorusRebuildWriterWithPlainMonoAudio(firstVideoFrame: pendingFirstVideoFrame),\n"
            "               let retriedWriter = self.assetWriter,\n"
            "               retriedWriter.startWriting() {\n"
            "                activeWriter = retriedWriter\n"
            "            } else {\n"
            "                self.fail()\n"
            "                return\n"
            "            }\n"
            "        }\n"
            "        activeWriter.startSession(atSourceTime: pendingFirstVideoFrame.presentationTime)\n",
            "CameraNeo VideoRecorder startWriting plain-audio retry",
        )
        rtext = _replace_once(
            rtext,
            "    private func addAudioInputIfPossible(formatDescription: CMFormatDescription) {\n",
            "    private func aorusRebuildWriterWithPlainMonoAudio(firstVideoFrame: PendingVideoFrame) -> Bool {\n"
            "        self.aorusUsedFallbackAudioWriter = true\n"
            "        self.assetWriter?.cancelWriting()\n"
            "        self.assetWriter = nil\n"
            "        self.videoInput = nil\n"
            "        self.videoAdaptor = nil\n"
            "        self.audioInput = nil\n"
            "        let savedAudioFormat = self.audioFormatDescription\n"
            "        self.audioFormatDescription = nil\n"
            "        self.prepareWriterIfNeeded(firstVideoFrame: firstVideoFrame)\n"
            "        self.audioFormatDescription = savedAudioFormat\n"
            "        guard let writer = self.assetWriter, writer.status == .unknown else {\n"
            "            return false\n"
            "        }\n"
            "        var layout = AudioChannelLayout()\n"
            "        layout.mChannelLayoutTag = kAudioChannelLayoutTag_Mono\n"
            "        let fallbackSettings: [String: Any] = [\n"
            "            AVFormatIDKey: kAudioFormatMPEG4AAC,\n"
            "            AVEncoderBitRateKey: 64_000,\n"
            "            AVSampleRateKey: 48_000,\n"
            "            AVNumberOfChannelsKey: 1,\n"
            "            AVChannelLayoutKey: Data(bytes: &layout, count: MemoryLayout<AudioChannelLayout>.size)\n"
            "        ]\n"
            "        guard writer.canApply(outputSettings: fallbackSettings, forMediaType: .audio) else {\n"
            "            return false\n"
            "        }\n"
            "        let fallbackInput = AVAssetWriterInput(mediaType: .audio, outputSettings: fallbackSettings)\n"
            "        fallbackInput.expectsMediaDataInRealTime = true\n"
            "        guard writer.canAdd(fallbackInput) else {\n"
            "            return false\n"
            "        }\n"
            "        writer.add(fallbackInput)\n"
            "        self.audioInput = fallbackInput\n"
            "        self.log?(\"rebuilt writer with plain mono 48kHz AAC fallback\")\n"
            "        return true\n"
            "    }\n\n"
            "    private func addAudioInputIfPossible(formatDescription: CMFormatDescription) {\n",
            "CameraNeo VideoRecorder plain-audio rebuild helper",
        )
        rtext = _replace_once(
            rtext,
            "            guard audioInput.append(sample.sampleBuffer) else {\n"
            "                self.log?(\"audio sample not appended: \\(self.assetWriter?.error.map { String(describing: $0) } ?? \"no error\")\")\n"
            "                self.fail(.audioInitializationError)\n"
            "                return\n"
            "            }\n",
            "            guard audioInput.append(sample.sampleBuffer) else {\n"
            "                let writerError = self.assetWriter?.error\n"
            "                let writerFailed = self.assetWriter?.status == .failed || writerError != nil\n"
            "                self.log?(\"audio sample not appended (failed=\\(writerFailed)): \\(writerError.map { String(describing: $0) } ?? \"no error\")\")\n"
            "                if writerFailed {\n"
            "                    self.fail(.audioInitializationError)\n"
            "                    return\n"
            "                }\n"
            "                self.pendingAudioBuffers.removeFirst()\n"
            "                continue\n"
            "            }\n",
            "CameraNeo VideoRecorder non-fatal audio append guard",
        )
        recorder_path.write_text(rtext, encoding="utf-8")
        print("RoundVideoFixes: patched CameraNeo VideoRecorder first-frame resilience")


def patch_camera_legacy_audio_fallback(tg: Path) -> None:
    path = tg / "submodules/Camera/CameraLegacy/Sources/CameraOutput.swift"
    if not path.is_file():
        raise RuntimeError("RoundVideoFixes: CameraLegacy CameraOutput.swift not found")
    text = path.read_text(encoding="utf-8")
    marker = "// AorusGram: AAC fallback when recommendedAudioSettingsForAssetWriter is nil"
    if marker in text:
        print("RoundVideoFixes: CameraLegacy CameraOutput already patched")
        return

    text = _replace_once(
        text,
        "        let audioSettings: [String: Any]\n"
        "        if self.captureMode != nil && !self.hasAudio {\n"
        "            audioSettings = [:]\n"
        "        } else {\n"
        "            audioSettings = self.audioOutput.recommendedAudioSettingsForAssetWriter(writingTo: .mp4) ?? [:]\n"
        "        }\n"
        "        if self.hasAudio && audioSettings.isEmpty {\n"
        "            Logger.shared.log(\"Camera\", \"Audio settings are empty on recording start\")\n"
        "            return .fail(.audioInitializationError)\n"
        "        }\n"
        "        \n"
        "        let outputFileName = NSUUID().uuidString\n"
        "        let outputFilePath = NSTemporaryDirectory() + outputFileName + \".mp4\"\n"
        "        let outputFileURL = URL(fileURLWithPath: outputFilePath)\n",
        "        " + marker + "\n"
        "        var audioSettings: [String: Any]\n"
        "        if self.captureMode != nil && !self.hasAudio {\n"
        "            audioSettings = [:]\n"
        "        } else {\n"
        "            audioSettings = self.audioOutput.recommendedAudioSettingsForAssetWriter(writingTo: .mp4) ?? [:]\n"
        "        }\n"
        "        if self.hasAudio && audioSettings.isEmpty {\n"
        "            Logger.shared.log(\"Camera\", \"Audio settings are empty on recording start, using AAC fallback\")\n"
        "            audioSettings = [\n"
        "                AVFormatIDKey: kAudioFormatMPEG4AAC,\n"
        "                AVEncoderBitRateKey: 64_000,\n"
        "                AVSampleRateKey: 48_000,\n"
        "                AVNumberOfChannelsKey: 1\n"
        "            ]\n"
        "        }\n"
        "        \n"
        "        let outputFileName = NSUUID().uuidString\n"
        "        let outputFilePath = NSTemporaryDirectory() + outputFileName + \".mp4\"\n"
        "        let outputFileURL = URL(fileURLWithPath: outputFilePath)\n"
        "        try? FileManager.default.createDirectory(at: outputFileURL.deletingLastPathComponent(), withIntermediateDirectories: true)\n",
        "CameraLegacy CameraOutput AAC fallback",
    )
    path.write_text(text, encoding="utf-8")
    print("RoundVideoFixes: patched CameraLegacy CameraOutput AAC fallback")


def patch_video_message_camera_recovery(tg: Path) -> None:
    path = tg / "submodules/TelegramUI/Components/VideoMessageCameraScreen/Sources/VideoMessageCameraScreen.swift"
    if not path.is_file():
        raise RuntimeError("RoundVideoFixes: VideoMessageCameraScreen.swift not found")
    text = path.read_text(encoding="utf-8")
    marker = "// AorusGram: first-frame round-video recovery"
    if marker in text:
        print("RoundVideoFixes: VideoMessageCameraScreen already patched")
        return

    text = _replace_once(
        text,
        "        private var recordingStartWatchdogTimer: SwiftSignalKit.Timer?\n",
        "        private var recordingStartWatchdogTimer: SwiftSignalKit.Timer?\n"
        "        private var aorusDidAttemptRecovery = false\n",
        "VideoMessageCameraScreen State recovery flag",
    )
    text = _replace_once(
        text,
        "                    }, error: { [weak self] _ in\n"
        "                        self?.stopRecordingStartWatchdog()\n"
        "                        if let self, let controller = self.getController() {\n"
        "                            controller.isAwaitingFirstRecordedFrame = false\n"
        "                            controller.completion(nil, nil, nil, nil)\n"
        "                        }\n"
        "                    }))\n",
        "                    }, error: { [weak self] recordingError in\n"
        "                        " + marker + "\n"
        "                        guard let self, let controller = self.getController() else {\n"
        "                            return\n"
        "                        }\n"
        "                        guard self.recordingSegmentId == recordingSegmentId else { return }\n"
        "                        self.stopRecordingStartWatchdog()\n"
        "                        guard controller.aorusCanRecord else { return }\n"
        "                        if controller.isAwaitingFirstRecordedFrame && controller.node.results.isEmpty && !self.aorusDidAttemptRecovery {\n"
        "                            self.aorusDidAttemptRecovery = true\n"
        "                            let wasHandsFree: Bool\n"
        "                            if case .handsFree = controller.cameraState.recording {\n"
        "                                wasHandsFree = true\n"
        "                            } else {\n"
        "                                wasHandsFree = false\n"
        "                            }\n"
        "                            if controller.node.cameraImpl is NeoCameraImpl {\n"
        "                                VideoMessageCameraScreen.aorusNeoRoundCameraFailed = true\n"
        "                                Logger.shared.log(\"VideoMessageCamera\", \"CameraNeo recording error (\\(recordingError)), switching to legacy camera\")\n"
        "                                controller.reacquireAudioSession()\n"
        "                                controller.node.aorusFallbackToLegacyCamera(wasHandsFree: wasHandsFree)\n"
        "                                return\n"
        "                            } else if case .audioInitializationError = recordingError {\n"
        "                                Logger.shared.log(\"VideoMessageCamera\", \"Legacy audio init error, reacquiring audio session and retrying once\")\n"
        "                                controller.reacquireAudioSession()\n"
        "                                controller.lastActionTimestamp = nil\n"
        "                                controller.scheduledLock = wasHandsFree\n"
        "                                controller.updateCameraState({ $0.updatedRecording(.none) }, transition: .immediate)\n"
        "                                Queue.mainQueue().after(0.25) { [weak controller] in\n"
        "                                    guard let controller, controller.aorusCanRecord, controller.isAwaitingFirstRecordedFrame, controller.node.results.isEmpty else { return }\n"
        "                                    controller.node.startRecording.invoke(Void())\n"
        "                                }\n"
        "                                return\n"
        "                            }\n"
        "                        }\n"
        "                        controller.isAwaitingFirstRecordedFrame = false\n"
        "                        controller.completion(nil, nil, nil, nil)\n"
        "                    }))\n",
        "VideoMessageCameraScreen startRecording error recovery",
    )
    text = _replace_once(
        text,
        "        private let cameraImpl: CameraImpl\n",
        "        fileprivate var cameraImpl: CameraImpl\n",
        "VideoMessageCameraScreen Node cameraImpl mutability",
    )
    text = _replace_once(
        text,
        "            let useModernVideoMessagePipeline = experimentalSettings.useModernVideoMessagePipeline ?? (self.context.getAppConfigValue(\"ios_killswitch_disable_neo_round_camera_v2\") == nil)\n",
        "            let useModernVideoMessagePipeline = !VideoMessageCameraScreen.aorusNeoRoundCameraFailed && (experimentalSettings.useModernVideoMessagePipeline ?? (self.context.getAppConfigValue(\"ios_killswitch_disable_neo_round_camera_v2\") == nil))\n",
        "VideoMessageCameraScreen sticky neo fallback check",
    )
    text = _replace_once(
        text,
        "        fileprivate func setupCamera() {\n",
        "        fileprivate func aorusFallbackToLegacyCamera(wasHandsFree: Bool) {\n"
        "            self.cameraStateDisposable?.dispose()\n"
        "            self.cameraStateDisposable = nil\n"
        "            self.camera?.stopCapture(invalidate: true)\n"
        "            self.camera = nil\n"
        "            \n"
        "            self.cameraImpl = LegacyCameraImpl.shared\n"
        "            let isDualCameraEnabled = self.cameraImpl.isDualCameraSupported(forRoundVideo: true)\n"
        "            let isFrontPosition = self.cameraState.position == .front\n"
        "            \n"
        "            self.mainPreviewView.removeFromSuperview()\n"
        "            self.additionalPreviewView.removeFromSuperview()\n"
        "            \n"
        "            self.mainPreviewView = self.cameraImpl.makeCameraSimplePreviewView(frame: .zero, main: true, roundVideo: true)\n"
        "            self.additionalPreviewView = self.cameraImpl.makeCameraSimplePreviewView(frame: .zero, main: false, roundVideo: true)\n"
        "            if isDualCameraEnabled {\n"
        "                self.mainPreviewView.resetPlaceholder(front: false)\n"
        "                self.additionalPreviewView.resetPlaceholder(front: true)\n"
        "            } else {\n"
        "                self.mainPreviewView.resetPlaceholder(front: isFrontPosition)\n"
        "            }\n"
        "            self.previewContainerContentView.insertSubview(self.mainPreviewView, belowSubview: self.progressView)\n"
        "            if isDualCameraEnabled {\n"
        "                self.previewContainerContentView.insertSubview(self.additionalPreviewView, belowSubview: self.progressView)\n"
        "            }\n"
        "            \n"
        "            self.cameraState = CameraState(\n"
        "                position: self.cameraState.position,\n"
        "                flashMode: self.cameraState.flashMode,\n"
        "                flashModeDidChange: false,\n"
        "                flashTint: self.cameraState.flashTint,\n"
        "                flashTintSize: self.cameraState.flashTintSize,\n"
        "                recording: .none,\n"
        "                duration: 0.0,\n"
        "                isDualCameraEnabled: isDualCameraEnabled,\n"
        "                isViewOnceEnabled: self.cameraState.isViewOnceEnabled\n"
        "            )\n"
        "            if isDualCameraEnabled {\n"
        "                self.mainPreviewView.removePlaceholder(delay: 0.0)\n"
        "            }\n"
        "            self.withReadyCamera(isFirstTime: true, { [weak self] in\n"
        "                guard let self else {\n"
        "                    return\n"
        "                }\n"
        "                if !isDualCameraEnabled {\n"
        "                    self.mainPreviewView.removePlaceholder(delay: 0.0)\n"
        "                }\n"
        "                self.loadingView.alpha = 0.0\n"
        "                self.additionalPreviewView.removePlaceholder(delay: 0.0)\n"
        "            })\n"
        "            self.controller?.lastActionTimestamp = nil\n"
        "            self.controller?.scheduledLock = wasHandsFree\n"
        "            self.requestUpdateLayout(transition: .immediate)\n"
        "            self.setupCamera()\n"
        "        }\n\n"
        "        fileprivate func setupCamera() {\n"
        "            guard self.controller?.aorusCanRecord == true else { return }\n",
        "VideoMessageCameraScreen Node legacy fallback method",
    )
    text = _replace_once(
        text,
        "    fileprivate var node: Node {\n",
        "    fileprivate static var aorusNeoRoundCameraFailed = false\n"
        "    fileprivate var aorusRecordingClosed = false\n"
        "    fileprivate var aorusCanRecord: Bool { !self.aorusRecordingClosed && !self.didSend && !self.isDismissed }\n\n"
        "    fileprivate var node: Node {\n",
        "VideoMessageCameraScreen static neo fallback flag",
    )
    # The audio session, preview and fallback can all outlive a quick release.
    text = _replace_once(
        text,
        "        if self.isAwaitingFirstRecordedFrame && self.node.results.isEmpty {\n",
        "        if self.node.results.isEmpty && (self.recordingStartTime == nil || self.isAwaitingFirstRecordedFrame) {\n"
        "            self.aorusRecordingClosed = true\n",
        "VideoMessageCameraScreen release before camera activation",
    )
    for anchor, guard in (
        ("        func startVideoRecording(pressing: Bool) {\n",
         "            guard self.getController()?.aorusCanRecord == true else { return }\n"),
        ("        func cancelVideoRecording() {\n",
         "            self.getController()?.aorusRecordingClosed = true\n"),
        ("        if case .none = self.cameraState.recording, self.node.results.isEmpty {\n",
         "            self.aorusRecordingClosed = true\n"),
        ("                    guard let self, self.recordingSegmentId == recordingSegmentId, let controller = self.getController() else {\n                        return\n                    }\n",
         "                    guard controller.aorusCanRecord, controller.isAwaitingFirstRecordedFrame else { return }\n"),
    ):
        text = _replace_once(text, anchor, anchor + guard, "VideoMessageCameraScreen recording lifetime")
    path.write_text(text, encoding="utf-8")
    print("RoundVideoFixes: patched VideoMessageCameraScreen first-frame recovery")


def patch_round_video_fixes(tg: Path) -> None:
    patch_lottie_play_once_completion(tg)
    patch_attachment_icon_recovery(tg)
    patch_camera_neo_round_video_resilience(tg)
    patch_camera_legacy_audio_fallback(tg)
    patch_video_message_camera_recovery(tg)
