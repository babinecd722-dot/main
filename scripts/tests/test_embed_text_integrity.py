#!/usr/bin/env python3
"""Unit test for scripts/embed_text_integrity.py and scripts/ipa_check.py leak/seal checks."""
from __future__ import annotations

import hashlib
import plistlib
import struct
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import embed_text_integrity as eti  # noqa: E402
import ipa_check  # noqa: E402


def _make_fake_arm64_macho(text_bytes: bytes, dylibs: list[bytes], include_meta: bool) -> bytes:
    """Build a minimal valid arm64 Mach-O64 with __TEXT,__text, optional __DATA_CONST,__aorus_meta, and LC_LOAD_DYLIBs."""
    cmds = bytearray()
    ncmds = 0

    # Reserve header + commands space up to offset 0x1000
    data_start = 0x1000
    body = bytearray()

    text_off = data_start + len(body)
    body.extend(text_bytes)
    while len(body) % 16:
        body.append(0)

    meta_off = data_start + len(body)
    if include_meta:
        body.extend(eti.MAGIC_UNSEALED + b"\x00" * (eti.SLOT_SIZE - 8))

    # LC_SEGMENT_64 __TEXT with 1 section (__text)
    seg_text = bytearray(72 + 80)
    struct.pack_into("<II", seg_text, 0, eti.LC_SEGMENT_64, len(seg_text))
    seg_text[8:14] = b"__TEXT"
    struct.pack_into("<I", seg_text, 64, 1)
    seg_text[72 : 72 + 6] = b"__text"
    seg_text[72 + 16 : 72 + 22] = b"__TEXT"
    struct.pack_into("<Q", seg_text, 72 + 40, len(text_bytes))
    struct.pack_into("<I", seg_text, 72 + 48, text_off)
    cmds.extend(seg_text)
    ncmds += 1

    if include_meta:
        seg_dc = bytearray(72 + 80)
        struct.pack_into("<II", seg_dc, 0, eti.LC_SEGMENT_64, len(seg_dc))
        seg_dc[8:20] = b"__DATA_CONST"
        struct.pack_into("<I", seg_dc, 64, 1)
        seg_dc[72 : 72 + 12] = b"__aorus_meta"
        seg_dc[72 + 16 : 72 + 28] = b"__DATA_CONST"
        struct.pack_into("<Q", seg_dc, 72 + 40, eti.SLOT_SIZE)
        struct.pack_into("<I", seg_dc, 72 + 48, meta_off)
        cmds.extend(seg_dc)
        ncmds += 1

    for dylib in dylibs:
        raw = dylib + b"\x00"
        cmdsize = 24 + len(raw)
        if cmdsize % 8:
            cmdsize += 8 - (cmdsize % 8)
        dc = bytearray(cmdsize)
        struct.pack_into("<IIIIII", dc, 0, 0x0C, cmdsize, 24, 0, 0, 0)
        dc[24 : 24 + len(raw)] = raw
        cmds.extend(dc)
        ncmds += 1

    header = struct.pack(
        "<IIIIIIII",
        eti.MH_MAGIC_64,
        eti.CPU_TYPE_ARM64,
        0,
        2,
        ncmds,
        len(cmds),
        0,
        0,
    )
    assert len(header) + len(cmds) <= data_start
    pad = b"\x00" * (data_start - len(header) - len(cmds))
    return bytes(header) + bytes(cmds) + pad + bytes(body)


def main() -> int:
    seed = hashlib.sha256(b"test-seed").digest()
    main_bin = _make_fake_arm64_macho(b"\xC0\x03\x5F\xD6" * 32, [b"/usr/lib/libSystem.B.dylib"], include_meta=False)
    ui_bin = _make_fake_arm64_macho(
        b"\x1F\x20\x03\xD5" * 48,
        [b"/System/Library/Frameworks/UIKit.framework/UIKit", b"/usr/lib/libSystem.B.dylib"],
        include_meta=True,
    )

    with tempfile.TemporaryDirectory() as tmp:
        ipa = Path(tmp) / "test.ipa"
        info_plist = plistlib.dumps({
            "CFBundleIdentifier": "com.aorusgram",
            "CFBundleExecutable": "Telegram",
            "CFBundleVersion": "99",
            "CFBundleShortVersionString": "1.0",
        })
        with zipfile.ZipFile(ipa, "w") as z:
            z.writestr("Payload/AorusGram.app/Info.plist", info_plist)
            z.writestr("Payload/AorusGram.app/Telegram", main_bin)
            z.writestr("Payload/AorusGram.app/Frameworks/TelegramUIFramework.framework/TelegramUIFramework", ui_bin)

        # Unsealed IPA must fail verification
        try:
            eti.verify_ipa_seal(ipa, build_seed=seed)
            raise AssertionError("Unsealed IPA should have failed verification")
        except RuntimeError:
            pass

        # Seal IPA and verify it passes with matching seed
        res = eti.seal_ipa(ipa, seed)
        assert res["holder"].endswith("TelegramUIFramework")
        ver = eti.verify_ipa_seal(ipa, build_seed=seed)
        assert ver["holder"] == "TelegramUIFramework"
        assert ver["dylibs"] == 2
        assert ver["seed_authenticated"] is True

        # Wrong seed must fail authentication tag
        try:
            eti.verify_ipa_seal(ipa, build_seed=b"\xFF" * 32)
            raise AssertionError("Wrong seed should have failed verification")
        except RuntimeError:
            pass

        # Flip 1 byte in main executable __TEXT,__text and verify tamper detection!
        tampered_ipa = Path(tmp) / "tampered.ipa"
        with zipfile.ZipFile(ipa, "r") as zin, zipfile.ZipFile(tampered_ipa, "w") as zout:
            for item in zin.infolist():
                payload = bytearray(zin.read(item.filename))
                if item.filename.endswith("/Telegram"):
                    payload[0x1000] ^= 0x01
                zout.writestr(item, bytes(payload))
        try:
            eti.verify_ipa_seal(tampered_ipa, build_seed=seed)
            raise AssertionError("Tampered __TEXT,__text should have failed verification")
        except RuntimeError:
            pass

        # Leak scanner catches plaintext URLs & passes clean binary
        ipa_check.scan_binary_for_leaks("clean", ui_bin)
        try:
            ipa_check.scan_binary_for_leaks("leaky", ui_bin + b"https://license.aorusgram.com")
            raise AssertionError("Leak scanner should have caught license.aorusgram.com")
        except RuntimeError:
            pass

    print("test_embed_text_integrity: ALL PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
