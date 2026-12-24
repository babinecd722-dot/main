#!/usr/bin/env python3
"""Validate the release IPA before it is uploaded, on the runner that built it."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import plistlib
import struct
import zipfile


def read_application(archive):
    plists = [name for name in archive.namelist() if name.startswith("Payload/") and name.count("/") == 2 and name.endswith("/Info.plist")]
    if len(plists) != 1:
        raise RuntimeError("IPA must contain one application")
    info = plistlib.loads(archive.read(plists[0]))
    app_root = plists[0].rsplit("/", 1)[0]
    executable = info["CFBundleExecutable"]
    if not isinstance(executable, str) or Path(executable).name != executable or executable in ("", ".", ".."):
        raise RuntimeError("IPA has an invalid application executable name")
    executable_entry = app_root + "/" + executable
    if archive.namelist().count(executable_entry) != 1:
        raise RuntimeError("IPA must contain one main executable")
    return app_root, info, executable_entry


SHARE_TYPES = ("public.file-url", "public.data", "public.image", "public.movie",
               "public.audio", "public.text", "public.url", "public.vcard", "com.apple.pkpass")


def share_executable(archive, app_root, info):
    names = archive.namelist()
    prefix = app_root + "/PlugIns/"
    plists = [name for name in names if name.startswith(prefix) and name.endswith(".appex/Info.plist")
              and name[len(prefix):].count("/") == 1]
    if len(plists) != 1:
        raise RuntimeError("Sideload IPA must contain exactly one Share extension")
    share = plistlib.loads(archive.read(plists[0]))
    if (share.get("CFBundleIdentifier") != info["CFBundleIdentifier"] + ".Share"
            or share.get("CFBundlePackageType") != "XPC!"
            or share.get("CFBundleDisplayName", "").lower() != "aorusgram"
            or any(share.get(key) != info[key] for key in ("CFBundleVersion", "CFBundleShortVersionString"))):
        raise RuntimeError("Share extension identity, display name or version mismatch")
    extension = share.get("NSExtension", {})
    attributes = extension.get("NSExtensionAttributes", {})
    if (extension.get("NSExtensionPointIdentifier") != "com.apple.share-services"
            or extension.get("NSExtensionPrincipalClass") != "ShareRootController"
            or "INSendMessageIntent" not in attributes.get("IntentsSupported", [])):
        raise RuntimeError("Missing native Telegram Share controller or messaging intent")
    predicate = attributes.get("NSExtensionActivationRule")
    if not isinstance(predicate, str) or any(f'UTI-CONFORMS-TO "{uti}"' not in predicate for uti in SHARE_TYPES):
        raise RuntimeError("Incomplete Share activation rule")
    name = share.get("CFBundleExecutable")
    if not isinstance(name, str) or Path(name).name != name or name in ("", ".", ".."):
        raise RuntimeError("Invalid Share executable name")
    entry = plists[0].rsplit("/", 1)[0] + "/" + name
    if names.count(entry) != 1:
        raise RuntimeError("Missing or duplicate Share executable")
    with archive.open(entry) as binary:
        if binary.read(16)[12:16] != struct.pack("<I", 2):  # MH_EXECUTE
            raise RuntimeError("Invalid Share Mach-O executable")
    return entry


def verify_native_sharing(info):
    if not any("aorusgram" in entry.get("CFBundleURLSchemes", []) for entry in info.get("CFBundleURLTypes", [])):
        raise RuntimeError("Missing aorusgram URL scheme for sharing")
    for capability in ("PhotoLibrary", "PhotoLibraryAdd", "Camera", "Microphone", "Contacts", "FaceID"):
        key = f"NS{capability}UsageDescription"
        if not info.get(key, "").strip():
            raise RuntimeError(f"Missing {key}")
    if "INSendMessageIntent" not in info.get("NSUserActivityTypes", []):
        raise RuntimeError("Missing host messaging activity")
    if info.get("UIFileSharingEnabled"):
        raise RuntimeError("Share extension must not expose the app's Documents directory")


def verify_share_animations(archive, app_root):
    for name in ("ShareProgress", "ShareDone"):
        entry = f"{app_root}/{name}.tgs"
        if archive.namelist().count(entry) != 1:
            raise RuntimeError(f"Missing or duplicate native share animation: {name}")
        animation = json.loads(gzip.decompress(archive.read(entry)))
        if not animation.get("layers") or animation.get("fr", 0) <= 0 or animation.get("op", 0) <= animation.get("ip", 0):
            raise RuntimeError(f"Empty native share animation: {name}")


def application_binaries(archive, app_root, executable):
    entries = [executable]
    names = archive.namelist()
    if any(name.startswith(app_root + "/PlugIns/") and ".appex/" in name for name in names):
        entries.append(share_executable(archive, app_root, plistlib.loads(archive.read(app_root + "/Info.plist"))))
    for framework in ("TelegramCoreFramework", "TelegramUIFramework"):
        entry = f"{app_root}/Frameworks/{framework}.framework/{framework}"
        count = names.count(entry)
        if count > 1:
            raise RuntimeError(f"IPA has duplicate copies of {framework}")
        if count:
            entries.append(entry)
    return entries


def verify_arm64_executable(file, size):
    header = file.read(32)
    if len(header) != 32 or struct.unpack_from("<II", header) != (0xfeedfacf, 0x100000c):
        raise RuntimeError("IPA application is not a native arm64 Mach-O")
    command_count, command_bytes = struct.unpack_from("<II", header, 16)
    if command_bytes > min(size - len(header), 16 << 20) or command_count > command_bytes // 8:
        raise RuntimeError("Invalid Mach-O load command table")
    commands = file.read(command_bytes)
    if len(commands) != command_bytes:
        raise RuntimeError("Incomplete Mach-O load command table")
    offset = 0
    symbols = None
    for _ in range(command_count):
        if offset + 8 > command_bytes:
            raise RuntimeError("Incomplete Mach-O load command")
        kind, length = struct.unpack_from("<II", commands, offset)
        if length < 8 or length % 8 or offset + length > command_bytes:
            raise RuntimeError("Invalid Mach-O load command length")
        if kind == 2:  # LC_SYMTAB
            if length != 24 or symbols is not None:
                raise RuntimeError("Invalid Mach-O symbol table command")
            start, count, string_start, string_size = struct.unpack_from("<IIII", commands, offset + 8)
            if start + count * 16 > size or string_start + string_size > size:
                raise RuntimeError("Mach-O symbol and string table extends beyond the executable")
            symbols = (start, count, string_start, string_size)
        offset += length
    if offset != command_bytes:
        raise RuntimeError("Invalid Mach-O load command table length")
    if symbols is None:
        return 0
    start, count, string_start, string_size = symbols
    if count == 0:
        return 0
    file.seek(start)
    remaining = count
    marker_string_index = None
    while remaining:
        batch = min(remaining, 4096)
        entries = file.read(batch * 16)
        if len(entries) != batch * 16:
            raise RuntimeError("Incomplete Mach-O symbol table")
        for index, symbol_type in enumerate(entries[4::16]):
            if not symbol_type & 0xE0:  # N_STAB
                continue
            strx, _, section, description, value = struct.unpack_from("<IBBHQ", entries, index * 16)
            # Apple strip may insert this symbol at index zero to avoid an indirect symbol
            # table reference to index zero. It carries no source or debug information.
            if remaining == count and index == 0 and (symbol_type, section, description, value) == (0x3C, 0, 0, 0x05614542):
                marker_string_index = strx
            else:
                raise RuntimeError(f"IPA contains a Mach-O debug symbol of type {symbol_type:#04x}")
        remaining -= batch
    if marker_string_index is not None:
        marker = b"radr://5614542\x00"
        if marker_string_index + len(marker) > string_size:
            raise RuntimeError("Malformed Apple strip marker in Mach-O string table")
        file.seek(string_start + marker_string_index)
        if file.read(len(marker)) != marker:
            raise RuntimeError("IPA contains a Mach-O debug symbol of type 0x3c")
    return count


FORBIDDEN_BINARY_STRINGS: tuple[bytes, ...] = (
    b"license.aorusgram.com",
    b"api.aorusgram.com",
    b"ai.aorusgram.com",
    b"download.aorusgram.com",
    b"plugins.aorusgram.com",
    b"banner.aorusgram.com",
    b"ae648741a012a36c",
    b"3q/xrGVq1Nunte2iV",
    b"Z/Olfhfs1OaJN2JjM",
    b"s/tdAOmUzd8syaTuq",
    b"sCkq5UWXjg+7mKu9l",
    b"aorusgram.environmentCompromised",
    b"X-Aorus-Resp-Sign",
    b"X-Aorus-Build-Sign",
    b"aorusgram::netshield::v1::shield-pad",
    b"AorusEnvGuard",
    b"AorusSeKeyBinder",
    b"AorusSessionCounter",
    b"AorusPinnedSessionDelegate",
    b"LicenseKeyProvider",
    b"AorusBuildKeyProvider",
    b"LicenseResponseVerifier",
    b"/Applications/Cydia.app",
    b"MobileSubstrate.dylib",
    b"gum-js-loop",
)


def scan_binary_for_leaks(binary_name: str, payload: bytes) -> None:
    leaks = [needle.decode("ascii", "replace") for needle in FORBIDDEN_BINARY_STRINGS if needle in payload]
    if leaks:
        raise RuntimeError(f"Release binary {binary_name} leaks forbidden plaintext strings: {', '.join(leaks)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ipa", type=Path)
    parser.add_argument("--build", required=True)
    parser.add_argument("--verify-integrity", action="store_true", help="Verify __DATA_CONST,__aorus_meta seal and Mach-O leak scan")
    parser.add_argument("--seed-file", type=Path, default=None, help="Optional BUILD_OBF_SEED hex file for authenticating __aorus_meta")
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
        app_root, info, executable = read_application(archive)
        if info["CFBundleIdentifier"] != "com.aorusgram" or str(info["CFBundleVersion"]) != args.build:
            raise RuntimeError("IPA identity or build number does not match this build")
        verify_native_sharing(info)
        verify_share_animations(archive, app_root)
        share = share_executable(archive, app_root, info)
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
        for obsolete in ("TabWall.json", "AorusMaxTabWall.json"):
            if app_root + "/" + obsolete in archive.namelist():
                raise RuntimeError("Unexpected animation for the static Wall tab: " + obsolete)
        # The MAXimal interface's own resources (patches/assets/max): a missing one costs no build
        # error, only a tab with no animation, a chat with no wallpaper or an alert with no icon.
        for resource in (
            "AorusMaxTabChats.json", "AorusMaxTabCalls.json", "AorusMaxTabContacts.json",
            "AorusMaxTabProfile.json", "AorusMaxRecordLock.json", "AorusMaxRecordPause.json",
            "AorusMaxSafeModeLock.json", "AorusMaxDigitalId.json", "AorusMaxStringsRu.json", "AorusMaxStringsEn.json",
            "AorusMaxWallpaperDark.jpg", "AorusMaxWallpaperLight.jpg", "AorusMaxAppIconPreview.png",
            "AorusMaxSentMessage.aiff", "AorusMaxMessageIn.m4a", "AorusMaxVoStart.m4a",
            "AorusMaxDialTone.m4a", "AorusMaxReconnect.m4a", "AorusMaxBusy.m4a", "AorusMaxCallEnd.m4a",
            "MaxIcon@2x.png", "MaxIcon@3x.png", "MaxIconIpad.png", "MaxIconIpad@2x.png",
            "MaxIconLargeIpad@2x.png", "MaxIconNotificationIcon.png",
            "MaxIconNotificationIcon@2x.png", "MaxIconNotificationIcon@3x.png",
        ):
            if app_root + "/" + resource not in archive.namelist():
                raise RuntimeError("IPA must embed the MAXimal interface's " + resource + " in the main bundle")
        symbol_counts = {}
        for entry in application_binaries(archive, app_root, executable):
            with archive.open(entry) as file:
                symbol_counts[entry.rsplit("/", 1)[-1]] = verify_arm64_executable(file, archive.getinfo(entry).file_size)
            if args.verify_integrity:
                scan_binary_for_leaks(entry.rsplit("/", 1)[-1], archive.read(entry))
    integrity_summary = None
    if args.verify_integrity:
        from embed_text_integrity import verify_ipa_seal
        seed = bytes.fromhex(args.seed_file.read_text(encoding="utf-8").strip()) if args.seed_file else None
        integrity_summary = verify_ipa_seal(args.ipa, build_seed=seed)
    with args.ipa.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    report = {
        "build": args.build,
        "version": info["CFBundleShortVersionString"],
        "bundle": info["CFBundleIdentifier"],
        "share_extension": share,
        "architecture": "arm64",
        "crc": "passed",
        "symbols": symbol_counts,
        "bytes": args.ipa.stat().st_size,
        "sha256": digest,
    }
    if integrity_summary is not None:
        report["integrity"] = integrity_summary
        report["leak_scan"] = "passed"
    print("Release IPA verified: " + json.dumps(report))


if __name__ == "__main__":
    main()
