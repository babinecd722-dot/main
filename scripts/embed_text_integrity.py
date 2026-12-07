#!/usr/bin/env python3
"""Seal arm64 Mach-O __TEXT,__text and LC_LOAD_DYLIB SHA-256 digests into __DATA_CONST,__aorus_meta.

Runs post-strip (`strip -S -x`) on the unsigned release IPA (or a standalone arm64 Mach-O binary
in CI preflight probes). Sideload re-signers (E-sign, AltStore, SideStore, Sideloadly, TrollStore)
only rewrite LC_CODE_SIGNATURE, Info.plist, and CodeResources — they leave __TEXT,__text and
__DATA_CONST,__aorus_meta untouched, so this check is 100% sideload-safe while detecting static
binary patching, inline hooks, and injected framework dylibs.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import secrets
import struct
import tempfile
import zipfile
from pathlib import Path

from ipa_check import application_binaries, read_application

MH_MAGIC_64 = 0xFEEDFACF
CPU_TYPE_ARM64 = 0x0100000C
LC_SEGMENT_64 = 0x19
DYLIB_LOAD_CMDS = {
    0x0C,        # LC_LOAD_DYLIB
    0x80000018,  # LC_LOAD_WEAK_DYLIB
    0x8000001F,  # LC_REEXPORT_DYLIB
    0x80000023,  # LC_LOAD_UPWARD_DYLIB
}

MAGIC_UNSEALED = b"AORSUNSL"
MAGIC_SEALED = b"AORSMTA2"
SLOT_SIZE = 128

FLAG_SELF_TEXT = 0x01
FLAG_SELF_DYLIB = 0x02
FLAG_MAIN_TEXT = 0x04


def parse_macho_sections(data: bytes) -> dict[str, object]:
    """Parse an arm64 Mach-O binary and compute __TEXT,__text digest, LC_LOAD_DYLIB digest, and meta slot offset."""
    if len(data) < 32:
        raise RuntimeError("Mach-O binary too small")
    magic, cputype, _, _, ncmds, sizeofcmds, _, _ = struct.unpack_from("<IIIIIIII", data, 0)
    if magic != MH_MAGIC_64 or cputype != CPU_TYPE_ARM64:
        raise RuntimeError(f"Expected arm64 Mach-O64, got magic={magic:#x} cputype={cputype:#x}")
    if 32 + sizeofcmds > len(data):
        raise RuntimeError("Mach-O load commands exceed file size")

    text_digest: bytes | None = None
    meta_offset: int | None = None
    meta_size: int = 0
    dylib_names: list[bytes] = []

    offset = 32
    end = 32 + sizeofcmds
    for _ in range(ncmds):
        if offset + 8 > end:
            raise RuntimeError("Truncated Mach-O load command")
        cmd, cmdsize = struct.unpack_from("<II", data, offset)
        if cmdsize < 8 or offset + cmdsize > end:
            raise RuntimeError("Invalid Mach-O load command size")

        if cmd == LC_SEGMENT_64:
            if cmdsize < 72:
                raise RuntimeError("Truncated LC_SEGMENT_64")
            segname = data[offset + 8 : offset + 24].split(b"\x00", 1)[0]
            nsects = struct.unpack_from("<I", data, offset + 64)[0]
            sec_off = offset + 72
            for _ in range(nsects):
                if sec_off + 80 > offset + cmdsize:
                    raise RuntimeError("Truncated section_64")
                sectname = data[sec_off : sec_off + 16].split(b"\x00", 1)[0]
                sec_segname = data[sec_off + 16 : sec_off + 32].split(b"\x00", 1)[0]
                sec_size = struct.unpack_from("<Q", data, sec_off + 40)[0]
                sec_fileoff = struct.unpack_from("<I", data, sec_off + 48)[0]
                if sec_fileoff + sec_size > len(data):
                    raise RuntimeError(f"Section {sec_segname!r},{sectname!r} extends past EOF")
                if segname == b"__TEXT" and sectname == b"__text":
                    text_digest = hashlib.sha256(data[sec_fileoff : sec_fileoff + sec_size]).digest()
                elif segname == b"__DATA_CONST" and sectname == b"__aorus_meta":
                    meta_offset = sec_fileoff
                    meta_size = sec_size
                sec_off += 80
        elif cmd in DYLIB_LOAD_CMDS:
            if cmdsize < 24:
                raise RuntimeError("Truncated dylib_command")
            name_off = struct.unpack_from("<I", data, offset + 8)[0]
            if name_off < cmdsize:
                raw_name = data[offset + name_off : offset + cmdsize].split(b"\x00", 1)[0]
                dylib_names.append(raw_name)

        offset += cmdsize

    if text_digest is None:
        raise RuntimeError("Mach-O missing __TEXT,__text section")

    dylib_names.sort()
    dylib_hasher = hashlib.sha256()
    for name in dylib_names:
        dylib_hasher.update(name)
        dylib_hasher.update(b"\n")
    dylib_digest = dylib_hasher.digest()

    return {
        "text_digest": text_digest,
        "dylib_digest": dylib_digest,
        "dylib_count": len(dylib_names),
        "meta_offset": meta_offset,
        "meta_size": meta_size,
    }


def _mask_digest(tag_byte: bytes, mask_seed: int) -> bytes:
    return hashlib.sha256(b"AORUS_M" + tag_byte + struct.pack("<I", mask_seed & 0xFFFFFFFF)).digest()


def _xor_bytes(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b))


def build_sealed_slot(
    self_text_digest: bytes,
    self_dylib_digest: bytes,
    main_text_digest: bytes,
    build_seed: bytes,
    mask_seed: int | None = None,
) -> bytes:
    assert len(self_text_digest) == 32
    assert len(self_dylib_digest) == 32
    assert len(main_text_digest) == 32
    assert len(build_seed) == 32
    if mask_seed is None:
        mask_seed = int.from_bytes(secrets.token_bytes(4), "little")

    flags = FLAG_SELF_TEXT | FLAG_SELF_DYLIB | FLAG_MAIN_TEXT
    m0 = _mask_digest(b"0", mask_seed)
    m1 = _mask_digest(b"1", mask_seed)
    m2 = _mask_digest(b"2", mask_seed)

    prefix = bytearray()
    prefix.extend(MAGIC_SEALED)
    prefix.extend(struct.pack("<II", flags, mask_seed & 0xFFFFFFFF))
    prefix.extend(_xor_bytes(self_text_digest, m0))
    prefix.extend(_xor_bytes(self_dylib_digest, m1))
    prefix.extend(_xor_bytes(main_text_digest, m2))
    assert len(prefix) == 112

    auth = hashlib.sha256(bytes(prefix) + build_seed).digest()[:16]
    slot = bytes(prefix) + auth
    assert len(slot) == SLOT_SIZE
    return slot


def verify_sealed_slot(
    slot: bytes,
    self_text_digest: bytes,
    self_dylib_digest: bytes,
    main_text_digest: bytes,
    build_seed: bytes | None = None,
) -> None:
    if len(slot) < SLOT_SIZE:
        raise RuntimeError(f"__DATA_CONST,__aorus_meta too small ({len(slot)} bytes)")
    magic = slot[:8]
    if magic != MAGIC_SEALED:
        raise RuntimeError(f"__DATA_CONST,__aorus_meta is not sealed (magic={magic!r})")
    flags, mask_seed = struct.unpack_from("<II", slot, 8)
    expected_flags = FLAG_SELF_TEXT | FLAG_SELF_DYLIB | FLAG_MAIN_TEXT
    if (flags & expected_flags) != expected_flags:
        raise RuntimeError(f"__DATA_CONST,__aorus_meta missing required flags: {flags:#x}")

    got_self_text = _xor_bytes(slot[16:48], _mask_digest(b"0", mask_seed))
    got_self_dylib = _xor_bytes(slot[48:80], _mask_digest(b"1", mask_seed))
    got_main_text = _xor_bytes(slot[80:112], _mask_digest(b"2", mask_seed))

    if got_self_text != self_text_digest:
        raise RuntimeError("__DATA_CONST,__aorus_meta self __TEXT,__text digest mismatch")
    if got_self_dylib != self_dylib_digest:
        raise RuntimeError("__DATA_CONST,__aorus_meta self LC_LOAD_DYLIB digest mismatch")
    if got_main_text != main_text_digest:
        raise RuntimeError("__DATA_CONST,__aorus_meta main executable __TEXT,__text digest mismatch")

    if build_seed is not None:
        expected_auth = hashlib.sha256(slot[:112] + build_seed).digest()[:16]
        if slot[112:128] != expected_auth:
            raise RuntimeError("__DATA_CONST,__aorus_meta build-seed authentication tag mismatch")


def seal_binary_bytes(
    self_data: bytes,
    main_data: bytes,
    build_seed: bytes,
    mask_seed: int | None = None,
) -> bytes:
    self_info = parse_macho_sections(self_data)
    main_info = self_info if self_data is main_data else parse_macho_sections(main_data)
    meta_off = self_info["meta_offset"]
    meta_size = self_info["meta_size"]
    if meta_off is None or meta_size < SLOT_SIZE:
        raise RuntimeError("Target binary does not contain a 128-byte __DATA_CONST,__aorus_meta section")
    current_magic = self_data[meta_off : meta_off + 8]
    if current_magic not in (MAGIC_UNSEALED, MAGIC_SEALED):
        raise RuntimeError(f"Unexpected __DATA_CONST,__aorus_meta magic: {current_magic!r}")

    slot = build_sealed_slot(
        self_text_digest=self_info["text_digest"],
        self_dylib_digest=self_info["dylib_digest"],
        main_text_digest=main_info["text_digest"],
        build_seed=build_seed,
        mask_seed=mask_seed,
    )
    patched = bytearray(self_data)
    patched[meta_off : meta_off + SLOT_SIZE] = slot
    result = bytes(patched)

    # Self-verify immediately after sealing
    verify_sealed_slot(
        result[meta_off : meta_off + SLOT_SIZE],
        self_info["text_digest"],
        self_info["dylib_digest"],
        main_info["text_digest"],
        build_seed=build_seed,
    )
    return result


def seal_ipa(ipa_path: Path, build_seed: bytes) -> dict[str, object]:
    with zipfile.ZipFile(ipa_path, "r") as zin:
        app_root, _, executable = read_application(zin)
        bins = application_binaries(zin, app_root, executable)
        bin_bytes = {entry: zin.read(entry) for entry in bins}

    meta_holders: list[str] = []
    for entry, data in bin_bytes.items():
        info = parse_macho_sections(data)
        if info["meta_offset"] is not None:
            meta_holders.append(entry)

    if len(meta_holders) != 1:
        raise RuntimeError(
            f"Expected exactly 1 Mach-O containing __DATA_CONST,__aorus_meta, found {len(meta_holders)}: {meta_holders}"
        )
    holder = meta_holders[0]
    sealed_bytes = seal_binary_bytes(bin_bytes[holder], bin_bytes[executable], build_seed)

    # Repack IPA atomically preserving every ZipInfo attribute
    tmp_fd, tmp_name = tempfile.mkstemp(prefix="aorus-seal-", suffix=".ipa", dir=str(ipa_path.parent))
    os.close(tmp_fd)
    tmp_path = Path(tmp_name)
    try:
        with zipfile.ZipFile(ipa_path, "r") as zin, zipfile.ZipFile(tmp_path, "w") as zout:
            for item in zin.infolist():
                payload = sealed_bytes if item.filename == holder else zin.read(item.filename)
                zout.writestr(item, payload)
        os.replace(tmp_path, ipa_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()

    return {"holder": holder, "executable": executable, "binaries_scanned": len(bins)}


def verify_ipa_seal(ipa_path: Path, build_seed: bytes | None = None) -> dict[str, object]:
    with zipfile.ZipFile(ipa_path, "r") as zin:
        app_root, _, executable = read_application(zin)
        bins = application_binaries(zin, app_root, executable)
        bin_bytes = {entry: zin.read(entry) for entry in bins}

    main_info = parse_macho_sections(bin_bytes[executable])
    holders = []
    for entry, data in bin_bytes.items():
        info = parse_macho_sections(data)
        if info["meta_offset"] is not None:
            holders.append((entry, data, info))

    if len(holders) != 1:
        raise RuntimeError(
            f"IPA integrity check: expected 1 Mach-O with __DATA_CONST,__aorus_meta, found {len(holders)}"
        )
    holder, data, info = holders[0]
    meta_off = info["meta_offset"]
    verify_sealed_slot(
        data[meta_off : meta_off + SLOT_SIZE],
        info["text_digest"],
        info["dylib_digest"],
        main_info["text_digest"],
        build_seed=build_seed,
    )
    return {
        "holder": holder.rsplit("/", 1)[-1],
        "dylibs": info["dylib_count"],
        "seed_authenticated": build_seed is not None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path, help="Path to unsigned .ipa (or arm64 Mach-O with --binary)")
    parser.add_argument("--seed-file", type=Path, required=True, help="File containing 64-hex-char BUILD_OBF_SEED")
    parser.add_argument("--binary", action="store_true", help="Seal a standalone arm64 Mach-O binary in place")
    args = parser.parse_args()

    seed = bytes.fromhex(args.seed_file.read_text(encoding="utf-8").strip())
    if len(seed) != 32:
        raise RuntimeError("BUILD_OBF_SEED must be 32 bytes (64 hex chars)")

    if args.binary:
        raw = args.target.read_bytes()
        sealed = seal_binary_bytes(raw, raw, seed)
        args.target.write_bytes(sealed)
        print(f"Mach-O integrity sealed (binary): {args.target}")
    else:
        summary = seal_ipa(args.target, seed)
        print(f"IPA integrity sealed: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
