#!/usr/bin/env python3
"""Smooth cached and high-bitrate phone video playback in UniversalMediaPlayer.

Fixes five compounding causes of jerky/stuttering playback on phone-recorded
videos once cached on disk (where clearing cache made the video play smoothly
once while streaming, then stutter again once cached):

  1. ChunkMediaPlayerDirectFetchSourceImpl.updateReadIfNeeded() never reset
     `currentAudioPtsSecondsAdvanced` / `currentVideoPtsSecondsAdvanced` after
     calling `reportStateIfNeeded()`. On a cached 60fps phone video, the 10s
     lookahead loop fired `reportStateIfNeeded()` on EVERY SINGLE PACKET
     (~1,000+ main-thread dispatches & sharedDataQueue lock contentions in a
     burst), freezing frame delivery.
  2. FFMpegLookaheadReader_readPacketCallback routed every 64KB read of an
     already-cached video through `mediaBox.resourceData(...)` with
     `attemptSynchronously: false`, blocking on a DispatchSemaphore across
     MediaBox's serial queue + allocating Data per chunk. Keeping a lazy
     direct `MediaBoxFileReader` reads cached videos via `pread` directly
     (supporting both plain and encrypted MediaBox files).
  3. FFMpegFileReader.Source.Resource called `mediaBox.internal_readResourceData`
     on every 64KB packet, which opened/fstat'd/touched-cleanup/closed a new
     file descriptor on every single read (~50+ times/sec across video + audio).
     Caching a single `MediaBoxFileReader` per reader eliminates FD thrashing.
  4. ChunkMediaPlayerDirectFetchSourceImpl passed `size: resource.size` instead
     of `size: resourceSize` to the audio stream (breaking audio when
     `resource.size == 0` and resolved from cache) and only prefetched 2 MB
     ahead (~1.3s on high-bitrate phone footage); bumped to 4 MB.
  5. ChunkMediaPlayerV2 never cleared `videoStarvationBackoff` /
     `audioStarvationBackoff` when a directReader reported more buffered data,
     leaving the renderer paused for up to 1.0s in exponential backoff.
"""
from __future__ import annotations

from pathlib import Path


def _patch_direct_fetch_source(tg: Path) -> None:
    path = tg / "submodules/MediaPlayer/Sources/ChunkMediaPlayerDirectFetchSourceImpl.swift"
    if not path.is_file():
        raise RuntimeError(f"VideoPlayback: missing {path}")
    t = path.read_text(encoding="utf-8")
    sentinel = "// AorusGram: smooth cached video playback v1"
    if sentinel in t:
        print("VideoPlayback: ChunkMediaPlayerDirectFetchSourceImpl already patched")
        return

    # 1) Fast direct pread path in FFMpegLookaheadReader_readPacketCallback when complete file is cached.
    old_cb = (
        "    let readCount = min(256 * 1024, Int64(bufferSize), context.params.size - context.readingOffset)\n"
        "    let requestRange: Range<Int64> = context.readingOffset ..< (context.readingOffset + readCount)\n"
    )
    new_cb = (
        "    " + sentinel + "\n"
        "    let readCount = min(256 * 1024, Int64(bufferSize), context.params.size - context.readingOffset)\n"
        "    if let aorusReadCount = context.readCompleteCached(at: context.readingOffset, into: buffer, count: Int(readCount)) {\n"
        "        context.setReadingOffset(offset: context.readingOffset + Int64(aorusReadCount))\n"
        "        return Int32(aorusReadCount)\n"
        "    }\n"
        "    let requestRange: Range<Int64> = context.readingOffset ..< (context.readingOffset + readCount)\n"
    )
    if old_cb not in t:
        raise RuntimeError("VideoPlayback: readPacketCallback anchor not found")
    t = t.replace(old_cb, new_cb, 1)

    # 2) Store lazy complete-file reader closure on FFMpegLookaheadReader + helper method.
    old_prop = "    var currentTimestamp: Double?\n"
    new_prop = (
        "    var currentTimestamp: Double?\n"
        "    private var aorusCompleteReader: ((Int64, UnsafeMutablePointer<UInt8>, Int) -> Int?)?\n"
        "    private var aorusNextCompleteReaderProbe: TimeInterval = 0.0\n"
        "\n"
        "    func readCompleteCached(at offset: Int64, into buffer: UnsafeMutablePointer<UInt8>, count: Int) -> Int? {\n"
        "        guard count > 0 else { return nil }\n"
        "        if self.aorusCompleteReader == nil {\n"
        "            let now = ProcessInfo.processInfo.systemUptime\n"
        "            guard now >= self.aorusNextCompleteReaderProbe else { return nil }\n"
        "            self.aorusNextCompleteReaderProbe = now + 0.25\n"
        "            self.aorusCompleteReader = self.params.openCompleteReader()\n"
        "        }\n"
        "        return self.aorusCompleteReader?(offset, buffer, count)\n"
        "    }\n"
    )
    if old_prop not in t:
        raise RuntimeError("VideoPlayback: currentTimestamp anchor not found")
    t = t.replace(old_prop, new_prop, 1)

    # 3) Raise streaming prefetch lookahead from 2 MB to 4 MB for high-bitrate phone video.
    old_prefetch = (
        "                if !range(currentFetchRange, fullyContains: readRange) {\n"
        "                    let fetchEnd = readEnd + min(2 * 1024 * 1024, size - readEnd)\n"
        "                    self.setFetchRange(range: currentFetchRange.lowerBound ..< max(currentFetchRange.upperBound, fetchEnd))\n"
        "                }\n"
        "            } else {\n"
        "                let fetchEnd = offset + min(2 * 1024 * 1024, size - offset)\n"
        "                self.setFetchRange(range: offset ..< fetchEnd)\n"
        "            }\n"
    )
    new_prefetch = (
        "                if !range(currentFetchRange, fullyContains: readRange) {\n"
        "                    let fetchEnd = readEnd + min(4 * 1024 * 1024, size - readEnd)\n"
        "                    self.setFetchRange(range: currentFetchRange.lowerBound ..< max(currentFetchRange.upperBound, fetchEnd))\n"
        "                }\n"
        "            } else {\n"
        "                let fetchEnd = offset + min(4 * 1024 * 1024, size - offset)\n"
        "                self.setFetchRange(range: offset ..< fetchEnd)\n"
        "            }\n"
    )
    if old_prefetch not in t:
        raise RuntimeError("VideoPlayback: prefetch range anchor not found")
    t = t.replace(old_prefetch, new_prefetch, 1)

    # 4) Fix unreset PTS counters that flooded main thread & dataQueue with 1,000+ updates on cached videos.
    old_report = (
        "            if min(currentAudioPtsSecondsAdvanced, currentVideoPtsSecondsAdvanced) >= 0.1 {\n"
        "                self.reportStateIfNeeded()\n"
        "            }\n"
    )
    new_report = (
        "            let aorusAdvanced = (self.audioStream != nil && self.videoStream != nil)\n"
        "                ? min(currentAudioPtsSecondsAdvanced, currentVideoPtsSecondsAdvanced)\n"
        "                : max(currentAudioPtsSecondsAdvanced, currentVideoPtsSecondsAdvanced)\n"
        "            let aorusThreshold: Double = self.reportedState?.maxReadablePts == nil ? 0.1 : 0.5\n"
        "            let aorusFurthestAdvance = max(currentAudioPtsSecondsAdvanced, currentVideoPtsSecondsAdvanced)\n"
        "            if aorusAdvanced >= aorusThreshold || aorusFurthestAdvance >= aorusThreshold * 2.0 {\n"
        "                currentAudioPtsSecondsAdvanced = 0.0\n"
        "                currentVideoPtsSecondsAdvanced = 0.0\n"
        "                self.reportStateIfNeeded()\n"
        "            }\n"
    )
    if old_report not in t:
        raise RuntimeError("VideoPlayback: reportStateIfNeeded threshold anchor not found")
    t = t.replace(old_report, new_report, 1)

    # 5) Thread `openCompleteReader` into FFMpegLookaheadThread.Params and FFMpegLookahead.
    old_params_decl = (
        "        let isDataCachedInRange: (Range<Int64>) -> Bool\n"
        "        let size: Int64\n"
    )
    new_params_decl = (
        "        let isDataCachedInRange: (Range<Int64>) -> Bool\n"
        "        let openCompleteReader: () -> ((Int64, UnsafeMutablePointer<UInt8>, Int) -> Int?)?\n"
        "        let size: Int64\n"
    )
    if old_params_decl not in t:
        raise RuntimeError("VideoPlayback: Params fields anchor not found")
    t = t.replace(old_params_decl, new_params_decl, 1)

    old_params_init = (
        "            isDataCachedInRange: @escaping (Range<Int64>) -> Bool,\n"
        "            size: Int64,\n"
    )
    new_params_init = (
        "            isDataCachedInRange: @escaping (Range<Int64>) -> Bool,\n"
        "            openCompleteReader: @escaping () -> ((Int64, UnsafeMutablePointer<UInt8>, Int) -> Int?)? = { nil },\n"
        "            size: Int64,\n"
    )
    if old_params_init not in t:
        raise RuntimeError("VideoPlayback: Params init anchor not found")
    t = t.replace(old_params_init, new_params_init, 1)

    old_params_assign = (
        "            self.isDataCachedInRange = isDataCachedInRange\n"
        "            self.size = size\n"
    )
    new_params_assign = (
        "            self.isDataCachedInRange = isDataCachedInRange\n"
        "            self.openCompleteReader = openCompleteReader\n"
        "            self.size = size\n"
    )
    if old_params_assign not in t:
        raise RuntimeError("VideoPlayback: Params assign anchor not found")
    t = t.replace(old_params_assign, new_params_assign, 1)

    old_lookahead_init = (
        "        isDataCachedInRange: @escaping (Range<Int64>) -> Bool,\n"
        "        size: Int64\n"
    )
    new_lookahead_init = (
        "        isDataCachedInRange: @escaping (Range<Int64>) -> Bool,\n"
        "        openCompleteReader: @escaping () -> ((Int64, UnsafeMutablePointer<UInt8>, Int) -> Int?)? = { nil },\n"
        "        size: Int64\n"
    )
    if old_lookahead_init not in t:
        raise RuntimeError("VideoPlayback: FFMpegLookahead init anchor not found")
    t = t.replace(old_lookahead_init, new_lookahead_init, 1)

    old_lookahead_pass = (
        "                isDataCachedInRange: isDataCachedInRange,\n"
        "                size: size,\n"
    )
    new_lookahead_pass = (
        "                isDataCachedInRange: isDataCachedInRange,\n"
        "                openCompleteReader: openCompleteReader,\n"
        "                size: size,\n"
    )
    if old_lookahead_pass not in t:
        raise RuntimeError("VideoPlayback: FFMpegLookahead pass anchor not found")
    t = t.replace(old_lookahead_pass, new_lookahead_pass, 1)

    # 6) Fix audio stream size (`resourceSize` instead of `resource.size`), enable
    #    synchronous cached range fallback, and provide `openCompleteReader`.
    old_audio_stream = (
        "                            audio: state.audio.flatMap { media -> ChunkMediaPlayerPartsState.DirectReader.Stream? in\n"
        "                                guard let maxReadablePts = state.maxReadablePts else {\n"
        "                                    return nil\n"
        "                                }\n"
        "                                return ChunkMediaPlayerPartsState.DirectReader.Stream(\n"
        "                                    mediaBox: resource.postbox.mediaBox,\n"
        "                                    resource: resource.reference.resource,\n"
        "                                    size: resource.size,\n"
    )
    new_audio_stream = (
        "                            audio: state.audio.flatMap { media -> ChunkMediaPlayerPartsState.DirectReader.Stream? in\n"
        "                                guard let maxReadablePts = state.maxReadablePts else {\n"
        "                                    return nil\n"
        "                                }\n"
        "                                return ChunkMediaPlayerPartsState.DirectReader.Stream(\n"
        "                                    mediaBox: resource.postbox.mediaBox,\n"
        "                                    resource: resource.reference.resource,\n"
        "                                    size: resourceSize,\n"
    )
    if old_audio_stream not in t:
        raise RuntimeError("VideoPlayback: audio stream size anchor not found")
    t = t.replace(old_audio_stream, new_audio_stream, 1)

    old_callsite = (
        "            getDataInRange: { range, completion in\n"
        "                return resource.postbox.mediaBox.resourceData(resource.reference.resource, size: resourceSize, in: range, mode: .complete).start(next: { result, isComplete in\n"
        "                    completion(isComplete ? result : nil)\n"
        "                })\n"
        "            },\n"
        "            isDataCachedInRange: { range in\n"
        "                return resource.postbox.mediaBox.internal_resourceDataIsCached(\n"
        "                    id: resource.reference.resource.id,\n"
        "                    size: resourceSize,\n"
        "                    in: range\n"
        "                )\n"
        "            },\n"
        "            size: resourceSize\n"
    )
    new_callsite = (
        "            getDataInRange: { range, completion in\n"
        "                return resource.postbox.mediaBox.resourceData(resource.reference.resource, size: resourceSize, in: range, mode: .complete, attemptSynchronously: true).start(next: { result, isComplete in\n"
        "                    completion(isComplete ? result : nil)\n"
        "                })\n"
        "            },\n"
        "            isDataCachedInRange: { range in\n"
        "                return resource.postbox.mediaBox.internal_resourceDataIsCached(\n"
        "                    id: resource.reference.resource.id,\n"
        "                    size: resourceSize,\n"
        "                    in: range\n"
        "                )\n"
        "            },\n"
        "            openCompleteReader: {\n"
        "                guard let completePath = resource.postbox.mediaBox.completedResourceStoragePath(resource.reference.resource),\n"
        "                      case let .reader(reader) = resource.postbox.mediaBox.contentReader(path: completePath) else {\n"
        "                    return nil\n"
        "                }\n"
        "                return { offset, buffer, count in\n"
        "                    let completeSize = reader.contentSize\n"
        "                    let clampedOffset = min(completeSize, max(0, offset))\n"
        "                    let clampedCount = Int(min(Int64(count), completeSize - clampedOffset))\n"
        "                    guard clampedCount > 0 else { return nil }\n"
        "                    let n = reader.read(buffer, count: clampedCount, at: clampedOffset)\n"
        "                    return n > 0 ? n : nil\n"
        "                }\n"
        "            },\n"
        "            size: resourceSize\n"
    )
    if old_callsite not in t:
        raise RuntimeError("VideoPlayback: FFMpegLookahead callsite anchor not found")
    t = t.replace(old_callsite, new_callsite, 1)

    path.write_text(t, encoding="utf-8")
    print("VideoPlayback: patched ChunkMediaPlayerDirectFetchSourceImpl (direct cached pread + PTS flood fix + 4MB prefetch)")


def _patch_ffmpeg_file_reader(tg: Path) -> None:
    path = tg / "submodules/MediaPlayer/Sources/FFMpegFileReader.swift"
    if not path.is_file():
        raise RuntimeError(f"VideoPlayback: missing {path}")
    t = path.read_text(encoding="utf-8")
    sentinel = "// AorusGram: cached MediaBoxFileReader reuse v1"
    if sentinel in t:
        print("VideoPlayback: FFMpegFileReader already patched")
        return

    old_read = (
        "        let doRead: (Range<Int64>) -> Void = { range in\n"
        "            let maxCount = max(0, Int(readCount) - bufferOffset)\n"
        "            if maxCount > 0, let count = resource.mediaBox.internal_readResourceData(id: resource.resource.id, size: resource.resourceSize, in: range, into: buffer.advanced(by: bufferOffset), maxCount: maxCount) {\n"
        "                bufferOffset += count\n"
        "                resource.readingPosition += Int64(count)\n"
        "            }\n"
        "        }\n"
    )
    new_read = (
        "        " + sentinel + "\n"
        "        let doRead: (Range<Int64>) -> Void = { range in\n"
        "            let maxCount = max(0, Int(readCount) - bufferOffset)\n"
        "            guard maxCount > 0 else { return }\n"
        "            if resource.aorusCompleteReader == nil,\n"
        "               let completePath = resource.mediaBox.completedResourceStoragePath(resource.resource),\n"
        "               case let .reader(reader) = resource.mediaBox.contentReader(path: completePath) {\n"
        "                resource.aorusCompleteReader = reader\n"
        "            }\n"
        "            if let reader = resource.aorusCompleteReader {\n"
        "                let completeSize = reader.contentSize\n"
        "                let clippedLower = min(completeSize, max(0, range.lowerBound))\n"
        "                let clippedUpper = min(completeSize, max(0, range.upperBound))\n"
        "                let count = Int(min(Int64(maxCount), clippedUpper - clippedLower))\n"
        "                if count > 0 {\n"
        "                    let result = reader.read(buffer.advanced(by: bufferOffset), count: count, at: clippedLower)\n"
        "                    if result > 0 {\n"
        "                        bufferOffset += result\n"
        "                        resource.readingPosition += Int64(result)\n"
        "                        return\n"
        "                    }\n"
        "                }\n"
        "            }\n"
        "            if let count = resource.mediaBox.internal_readResourceData(id: resource.resource.id, size: resource.resourceSize, in: range, into: buffer.advanced(by: bufferOffset), maxCount: maxCount) {\n"
        "                bufferOffset += count\n"
        "                resource.readingPosition += Int64(count)\n"
        "            }\n"
        "        }\n"
    )
    if old_read not in t:
        raise RuntimeError("VideoPlayback: FFMpegFileReader doRead anchor not found")
    t = t.replace(old_read, new_read, 1)

    old_res = "            var readingPosition: Int64 = 0\n"
    new_res = (
        "            var readingPosition: Int64 = 0\n"
        "            var aorusCompleteReader: MediaBoxFileReader?\n"
    )
    if old_res not in t:
        raise RuntimeError("VideoPlayback: FFMpegFileReader Resource anchor not found")
    t = t.replace(old_res, new_res, 1)

    path.write_text(t, encoding="utf-8")
    print("VideoPlayback: patched FFMpegFileReader (reuse open MediaBoxFileReader for cached videos)")


def _patch_chunk_media_player_v2(tg: Path) -> None:
    path = tg / "submodules/MediaPlayer/Sources/ChunkMediaPlayerV2.swift"
    if not path.is_file():
        raise RuntimeError(f"VideoPlayback: missing {path}")
    t = path.read_text(encoding="utf-8")
    sentinel = "// AorusGram: reset starvation backoff when directReader advances v1"
    if sentinel in t:
        print("VideoPlayback: ChunkMediaPlayerV2 already patched")
        return

    old_state_prop = "    private var audioRearmNotBefore: Double = 0.0\n"
    new_state_prop = (
        "    private var audioRearmNotBefore: Double = 0.0\n"
        "    private var aorusLastDirectAvailableUntil: Double = -1.0\n"
        "    private var aorusLastDirectBufferedUntilEnd: Bool = false\n"
    )
    if old_state_prop not in t:
        raise RuntimeError("VideoPlayback: ChunkMediaPlayerV2 property anchor not found")
    t = t.replace(old_state_prop, new_state_prop, 1)

    old_direct = (
        "                playableDuration = max(0.0, directReader.availableUntilPosition - timestampSeconds)\n"
        "                if directReader.bufferedUntilEnd {\n"
        "                    isBuffering = false\n"
        "                } else {\n"
        "                    isBuffering = playableDuration < 1.0\n"
        "                }\n"
    )
    new_direct = (
        "                " + sentinel + "\n"
        "                let aorusAdvanced = directReader.availableUntilPosition > self.aorusLastDirectAvailableUntil + 0.05 || (directReader.bufferedUntilEnd && !self.aorusLastDirectBufferedUntilEnd)\n"
        "                if aorusAdvanced {\n"
        "                    self.aorusLastDirectAvailableUntil = directReader.availableUntilPosition\n"
        "                    self.aorusLastDirectBufferedUntilEnd = directReader.bufferedUntilEnd\n"
        "                    if self.videoStarvationBackoff > 0.0 || self.audioStarvationBackoff > 0.0 {\n"
        "                        self.resetMediaDataStarvation()\n"
        "                    }\n"
        "                }\n"
        "                playableDuration = max(0.0, directReader.availableUntilPosition - timestampSeconds)\n"
        "                if directReader.bufferedUntilEnd {\n"
        "                    isBuffering = false\n"
        "                } else {\n"
        "                    isBuffering = playableDuration < 1.0\n"
        "                }\n"
    )
    if old_direct not in t:
        raise RuntimeError("VideoPlayback: ChunkMediaPlayerV2 directReader anchor not found")
    t = t.replace(old_direct, new_direct, 1)

    # Also reset cached direct progress tracking whenever a new seek begins.
    old_seek = "        self.seekId += 1\n"
    new_seek = (
        "        self.seekId += 1\n"
        "        self.aorusLastDirectAvailableUntil = -1.0\n"
        "        self.aorusLastDirectBufferedUntilEnd = false\n"
    )
    if old_seek not in t:
        raise RuntimeError("VideoPlayback: ChunkMediaPlayerV2 seekId anchor not found")
    t = t.replace(old_seek, new_seek, 1)

    path.write_text(t, encoding="utf-8")
    print("VideoPlayback: patched ChunkMediaPlayerV2 (clear starvation backoff on directReader advance)")


def patch_video_playback_smoothness(tg: Path) -> None:
    _patch_direct_fetch_source(tg)
    _patch_ffmpeg_file_reader(tg)
    _patch_chunk_media_player_v2(tg)
