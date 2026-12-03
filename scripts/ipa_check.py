#!/usr/bin/env python3
"""Validate the release IPA before it is uploaded, on the runner that built it."""
import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import struct
import zipfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ipa", type=Path)
    parser.add_argument("--build", required=True)
    args = parser.parse_args()
    with zipfile.ZipFile(args.ipa) as archive:
        source_extensions = {".swift", ".m", ".mm", ".c", ".cc", ".cpp", ".h", ".swiftinterface", ".swiftmodule"}
        for entry in archive.namelist():
            if not entry.startswith("Payload/"):
                continue
            path = Path(entry)
            if (path.suffix.lower() in source_extensions
                or any(part.endswith(".dSYM") for part in path.parts)
                or entry.endswith((".js.map", ".css.map"))):
                raise RuntimeError(f"IPA contains a source or debug artifact: {entry}")
        if archive.testzip() is not None:
            raise RuntimeError("IPA CRC verification failed")
        plists = [name for name in archive.namelist() if name.startswith("Payload/") and name.count("/") == 2 and name.endswith("/Info.plist")]
        if len(plists) != 1:
            raise RuntimeError("IPA must contain one application")
        info = plistlib.loads(archive.read(plists[0]))
        if info["CFBundleIdentifier"] != "com.aorusgram" or str(info["CFBundleVersion"]) != args.build:
            raise RuntimeError("IPA identity or build number does not match this build")
        app_root = plists[0].rsplit("/", 1)[0]
        font = app_root + "/Benzin-Bold.ttf"
        expected_font = Path(__file__).resolve().parent.parent / "AorusGram/Resources/Fonts/Benzin-Bold.ttf"
        if font not in archive.namelist() or archive.read(font) != expected_font.read_bytes():
            raise RuntimeError("IPA must embed the attached Benzin Bold in the main bundle")
        # The AorusGram settings logo, for each theme: a missing one costs no build error, only
        # an empty space at the top of the screen.
        for logo in ("aorusgram_logo_dark", "aorusgram_logo_light"):
            bundled = app_root + "/" + logo + ".tgs"
            expected_logo = Path(__file__).resolve().parent.parent / "AorusGram/Animations" / (logo + ".tgs")
            if bundled not in archive.namelist() or archive.read(bundled) != expected_logo.read_bytes():
                raise RuntimeError("IPA must embed the settings logo " + logo + ".tgs in the main bundle")
        # The MAXimal interface's own resources (patches/assets/max): a missing one costs no build
        # error, only a tab with no animation, a chat with no wallpaper or an alert with no icon.
        for resource in (
            "AorusMaxTabChats.json", "AorusMaxTabCalls.json", "AorusMaxTabContacts.json",
            "AorusMaxTabProfile.json", "AorusMaxRecordLock.json", "AorusMaxRecordPause.json",
            "AorusMaxSafeModeLock.json", "AorusMaxDigitalId.json", "AorusMaxStringsRu.json", "AorusMaxStringsEn.json",
            "AorusMaxWallpaperDark.jpg", "AorusMaxWallpaperLight.jpg", "AorusMaxAppIconPreview.png",
            "AorusMaxSentMessage.aiff", "AorusMaxMessageIn.m4a", "AorusMaxVoStart.m4a",
            "AorusMaxDialTone.m4a", "AorusMaxReconnect.m4a", "AorusMaxBusy.m4a", "AorusMaxCallEnd.m4a",
            "MaxIcon@2x.png", "MaxIcon@3x.png",
        ):
            if app_root + "/" + resource not in archive.namelist():
                raise RuntimeError("IPA must embed the MAXimal interface's " + resource + " in the main bundle")
        executable = app_root + "/" + info["CFBundleExecutable"]
        with archive.open(executable) as file:
            header = file.read(8)
        if len(header) != 8 or struct.unpack("<II", header) != (0xfeedfacf, 0x100000c):
            raise RuntimeError("IPA application is not a native arm64 Mach-O")
    with args.ipa.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    print("Release IPA verified: " + json.dumps({"build": args.build, "version": info["CFBundleShortVersionString"], "bundle": info["CFBundleIdentifier"], "architecture": "arm64", "crc": "passed", "bytes": args.ipa.stat().st_size, "sha256": digest}))


if __name__ == "__main__":
    main()
