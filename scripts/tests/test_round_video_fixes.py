"""Regression tests for round-video first-frame recovery and attachment-icon bin recovery."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from aorus_content_safety import _lottie
from aorus_round_video_fixes import (
    patch_attachment_icon_recovery,
    patch_camera_legacy_audio_fallback,
    patch_camera_neo_round_video_resilience,
    patch_lottie_play_once_completion,
    patch_round_video_fixes,
    patch_video_message_camera_recovery,
)


class RoundVideoFixesTests(unittest.TestCase):
    def test_tlottie_allows_360fps_binred(self) -> None:
        sample = """#include <vector>
@implementation TLottieAnimation
- (instancetype)initWithData:(NSData *)data {
    if (self) {
        int32_t frameCount = (int32_t)tlottie_frame_count(_instance);
        _frameCount = frameCount;
    }
    return self;
}
- (void)renderFrame {
    if (_instance == nullptr || width <= 0 || height <= 0) {
        return;
    }
        tlottie_render(_instance, (float)index, (uint32_t)width, (uint32_t)height,
                       (uint32_t *)buffer, pixelCount, 1);
    tlottie_render(_instance, (float)index, (uint32_t)width, (uint32_t)height,
                   _scratch.data(), pixelCount, 1);
}
@end
"""
        patched = _lottie(sample)
        self.assertIn("frameRate > 360.0f", patched)
        self.assertNotIn("frameRate > 240.0f", patched)

    def test_all_round_video_patches_apply_and_are_idempotent(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aorus-rv-unit-") as td:
            tg = Path(td)
            fixtures = {
                "submodules/TelegramUI/Components/LottieComponent/Sources/LottieComponent.swift": (
                    "        private var playOnceCompletion: (() -> Void)?\n"
                    "        private func visibilityUpdated() {\n"
                    "            if self.isEffectivelyVisible {\n"
                    "                if self.scheduledPlayOnce {\n"
                    "                    self.playOnce()\n"
                    "                } else {\n"
                    "                }\n"
                    "            }\n"
                    "        }\n"
                    "        public func playOnce(delay: Double = 0.0, force: Bool = false, completion: (() -> Void)? = nil) {\n"
                    "            self.playOnceCompletion = completion\n"
                    "            \n"
                    "            guard let _ = self.animationInstance, let animationFrameRange = self.animationFrameRange else {\n"
                    "                self.scheduledPlayOnce = true\n"
                    "                return\n"
                    "            }\n"
                    "        }\n"
                    "        private func loadAnimation() {\n"
                    "            if self.scheduledPlayOnce && self.isEffectivelyVisible {\n"
                    "                self.scheduledPlayOnce = false\n"
                    "                self.playOnce()\n"
                    "            } else {\n"
                    "                self.updateImage()\n"
                    "            }\n"
                    "        }\n"
                    "        func update() {\n"
                    "            if previousComponent?.content != component.content {\n"
                    "                self.currentContentDisposable?.dispose()\n"
                    "            }\n"
                    "        }\n"
                ),
                "submodules/TelegramUI/Components/Chat/ChatTextInputPanelNode/Sources/ChatTextInputPanelNode.swift": (
                    "    private var audioRecordingRemoveAnimationState: AudioRecordingRemoveAnimationState?\n"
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
                    "        if let mediaRecordingState {\n"
                    "            audioRecordingItemsAlpha = 0.0\n"
                    "        }\n"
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
                    "        if let _ = self.attachmentButtonIcon.image {\n"
                    "            transition.updateFrame(view: self.attachmentButtonIcon, frame: CGRect(origin: CGPoint(x: 0.0, y: attachmentButtonFrame.height - 40.0), size: CGSize(width: 40, height: 40)))\n"
                    "        }\n"
                ),
                "submodules/Camera/CameraNeo/Sources/RoundVideoFrameProcessor.swift": (
                    "import Camera\n"
                    "        let containingBundle = Bundle(for: CameraBundleMarker.self)\n"
                    "        guard let bundleUrl = containingBundle.url(forResource: \"CameraNeoBundle\", withExtension: \"bundle\"),\n"
                    "              let rb = Bundle(url: bundleUrl) else { return nil }\n"
                ),
                "submodules/Camera/CameraNeo/Sources/VideoRecorder.swift": (
                    "    private var thumbnail: UIImage?\n"
                    "    private func prepareWriterIfNeeded(firstVideoFrame: PendingVideoFrame) {\n"
                    "        guard self.assetWriter == nil else {\n"
                    "            return\n"
                    "        }\n"
                    "        try? FileManager.default.removeItem(at: self.url)\n"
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
                    "        }\n"
                    "    }\n"
                    "    private func addAudioInputIfPossible(formatDescription: CMFormatDescription) {\n"
                    "    }\n"
                    "    private func tryStartWriting() {\n"
                    "        guard assetWriter.startWriting() else {\n"
                    "            self.log?(\"writer did not start: \\(assetWriter.error.map { String(describing: $0) } ?? \"no error\")\")\n"
                    "            self.fail()\n"
                    "            return\n"
                    "        }\n"
                    "        assetWriter.startSession(atSourceTime: pendingFirstVideoFrame.presentationTime)\n"
                    "    }\n"
                    "    private func drainPendingAudioBuffers() {\n"
                    "        while true {\n"
                    "            guard audioInput.append(sample.sampleBuffer) else {\n"
                    "                self.log?(\"audio sample not appended: \\(self.assetWriter?.error.map { String(describing: $0) } ?? \"no error\")\")\n"
                    "                self.fail(.audioInitializationError)\n"
                    "                return\n"
                    "            }\n"
                    "        }\n"
                    "    }\n"
                ),
                "submodules/Camera/CameraLegacy/Sources/CameraOutput.swift": (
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
                    "        let outputFileURL = URL(fileURLWithPath: outputFilePath)\n"
                ),
                "submodules/TelegramUI/Components/VideoMessageCameraScreen/Sources/VideoMessageCameraScreen.swift": (
                    "        func startVideoRecording(pressing: Bool) {\n"
                    "        func cancelVideoRecording() {\n"
                    "        if self.isAwaitingFirstRecordedFrame && self.node.results.isEmpty {\n"
                    "        if case .none = self.cameraState.recording, self.node.results.isEmpty {\n"
                    "                    guard let self, self.recordingSegmentId == recordingSegmentId, let controller = self.getController() else {\n                        return\n                    }\n"
                    "        private var recordingStartWatchdogTimer: SwiftSignalKit.Timer?\n"
                    "                    }, error: { [weak self] _ in\n"
                    "                        self?.stopRecordingStartWatchdog()\n"
                    "                        if let self, let controller = self.getController() {\n"
                    "                            controller.isAwaitingFirstRecordedFrame = false\n"
                    "                            controller.completion(nil, nil, nil, nil)\n"
                    "                        }\n"
                    "                    }))\n"
                    "        private let cameraImpl: CameraImpl\n"
                    "            let useModernVideoMessagePipeline = experimentalSettings.useModernVideoMessagePipeline ?? (self.context.getAppConfigValue(\"ios_killswitch_disable_neo_round_camera_v2\") == nil)\n"
                    "        fileprivate func setupCamera() {\n"
                    "        }\n"
                    "    fileprivate var node: Node {\n"
                    "    }\n"
                ),
            }
            for rel, content in fixtures.items():
                p = tg / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")

            patch_round_video_fixes(tg)
            first = {rel: (tg / rel).read_text(encoding="utf-8") for rel in fixtures}

            # Idempotent on replay
            patch_round_video_fixes(tg)
            for rel, snap in first.items():
                self.assertEqual((tg / rel).read_text(encoding="utf-8"), snap, rel)

            self.assertIn("self.playOnce(completion: self.playOnceCompletion)", first["submodules/TelegramUI/Components/LottieComponent/Sources/LottieComponent.swift"])
            self.assertIn("self.aorusRemoveBinAnimationView", first["submodules/TelegramUI/Components/Chat/ChatTextInputPanelNode/Sources/ChatTextInputPanelNode.swift"])
            self.assertIn("getAppBundle().url(forResource: \"CameraNeoBundle\"", first["submodules/Camera/CameraNeo/Sources/RoundVideoFrameProcessor.swift"])
            self.assertIn("aorusRebuildWriterWithPlainMonoAudio", first["submodules/Camera/CameraNeo/Sources/VideoRecorder.swift"])
            self.assertIn("using AAC fallback", first["submodules/Camera/CameraLegacy/Sources/CameraOutput.swift"])
            camera = first["submodules/TelegramUI/Components/VideoMessageCameraScreen/Sources/VideoMessageCameraScreen.swift"]
            self.assertIn("aorusFallbackToLegacyCamera", camera)
            self.assertEqual(camera.count("aorusRecordingClosed = true"), 3)
            self.assertIn("self.recordingStartTime == nil || self.isAwaitingFirstRecordedFrame", camera)
            retry = camera.split("Queue.mainQueue().after(0.25)", 1)[1].split("startRecording.invoke", 1)[0]
            self.assertIn("controller.aorusCanRecord", retry)
            self.assertIn("controller.isAwaitingFirstRecordedFrame", retry)
            self.assertIn("guard self.controller?.aorusCanRecord == true", camera)


if __name__ == "__main__":
    unittest.main()
