#!/usr/bin/env python3
"""Unit test for scripts/obfuscate_release_tree.py against the real AorusGram sources & AorusSecCore C runtime."""
from __future__ import annotations

import ctypes
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import obfuscate_release_tree as obf  # noqa: E402


def _inject_dummy_ci_secrets(tg: Path) -> None:
    """Simulate CI secret injection done by aorus_branding.py before obfuscate_release_tree.py runs."""
    def patch_file(rel: str, marker: str, key_bytes: bytes, pad: bytes) -> None:
        p = tg / rel
        text = p.read_text(encoding="utf-8")
        enc = ", ".join(f"0x{(b ^ pad[i % len(pad)]):02x}" for i, b in enumerate(key_bytes))
        assert marker in text, f"Missing marker {marker} in {rel}"
        p.write_text(text.replace(marker, enc, 1), encoding="utf-8")

    patch_file(
        "submodules/AorusGram/Sources/Features/Subscription/LicenseKeyProvider.swift",
        "/*__AORUS_LICENSE_KEY_OBFUSCATED__*/",
        b"0123456789abcdef0123456789abcdef",
        bytes([0x5A, 0xC3, 0x19, 0x7E, 0x2B, 0xF0, 0x8D, 0x44, 0x16, 0xA9, 0x6C, 0xD1, 0x3F, 0x82, 0xE5, 0x70]),
    )
    patch_file(
        "submodules/AorusGram/Sources/Features/Subscription/AorusBuildKeyProvider.swift",
        "/*__AORUS_BUILD_POLICY_KEY_OBFUSCATED__*/",
        b"fedcba9876543210fedcba9876543210",
        bytes([0x8D, 0x31, 0xE7, 0x54, 0xA2, 0x0B, 0x69, 0xCF, 0x17, 0xB8, 0x43, 0xF1, 0x5C, 0x96, 0x2E, 0x7A]),
    )
    patch_file(
        "submodules/AorusGram/Sources/Features/Network/AorusProxyManager.swift",
        "/*__AORUS_PROXY_KEY_OBFUSCATED__*/",
        b"proxy-secret-test-key-32-bytes!!",
        hashlib.sha256(b"aorusgram::netshield::v1::shield-pad").digest(),
    )


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        tg = Path(tmp) / "tg"
        shutil.copytree(ROOT / "AorusGram/Sources", tg / "submodules/AorusGram/Sources")
        shutil.copytree(ROOT / "patches/submodules/AorusSecCore", tg / "submodules/AorusSecCore")
        _inject_dummy_ci_secrets(tg)

        seed = bytes.fromhex("a1b2c3d4e5f60718293a4b5c6d7e8f90112233445566778899aabbccddeeff00")
        os.environ["AORUS_OBF_DETERMINISTIC"] = "1"
        stats = obf.obfuscate_tree(tg, seed, require_sealed=True)
        assert stats["literals_encrypted"] >= 25, f"Too few literals encrypted: {stats}"
        assert stats["symbols_renamed"] >= 100, f"Too few symbols renamed: {stats}"
        assert stats["require_sealed"] is True

        # 1. Verify patched AorusSecCore.c compiles to a shared library and decrypts blobs matching Python!
        compiler = shutil.which("clang") or shutil.which("cc") or shutil.which("gcc")
        assert compiler, "No C compiler found"
        so_path = Path(tmp) / ("libsec.dylib" if sys.platform == "darwin" else "libsec.so")
        cmd = [
            compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-shared", "-fPIC",
            f"-I{tg / 'submodules/AorusSecCore/PublicHeaders'}",
            str(tg / "submodules/AorusSecCore/Sources/AorusSecCore.c"),
            "-o", str(so_path),
        ]
        if sys.platform == "darwin":
            cmd.extend(["-framework", "Foundation", "-framework", "Security", "-lobjc"])
        subprocess.run(cmd, check=True)

        lib = ctypes.CDLL(str(so_path))
        lib.aorus_sec_decode_blob.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_uint64, ctypes.c_char_p]
        lib.aorus_sec_decode_blob.restype = None

        def decode(arr_str: str, nonce_hex: str) -> bytes:
            encoded = bytes(int(x.strip(), 0) for x in arr_str.split(",") if x.strip())
            output = ctypes.create_string_buffer(len(encoded))
            lib.aorus_sec_decode_blob(encoded, len(encoded), int(nonce_hex, 16), output)
            return output.raw

        # Verify SubscriptionConfig's 4 split pubkey shards decrypt via C back to exact Ed25519 pubkey!
        sub_cfg = (tg / "submodules/AorusGram/Sources/Features/Subscription/SubscriptionConfig.swift").read_text(encoding="utf-8")
        decode_bytes_calls = re.findall(r"decodeBytes\(\[([^\]]+)\],\s*nonce:\s*0x([0-9a-fA-F]+)\)", sub_cfg)
        assert len(decode_bytes_calls) == 4, f"Expected 4 pubkey shards, got {len(decode_bytes_calls)}"
        reassembled = bytearray()
        for arr_str, nonce_hex in decode_bytes_calls:
            reassembled.extend(decode(arr_str, nonce_hex))
        assert reassembled.hex() == "ae648741a012a36c991fdf4680742c68bdf1722c1693b3781c4daa08a8c49196", (
            f"Pubkey roundtrip mismatch: {reassembled.hex()}"
        )

        subscription = tg / "submodules/AorusGram/Sources/Features/Subscription"
        for provider, expected in (
            ("LicenseKeyProvider.swift", b"0123456789abcdef0123456789abcdef"),
            ("AorusBuildKeyProvider.swift", b"fedcba9876543210fedcba9876543210"),
        ):
            source = (subscription / provider).read_text(encoding="utf-8")
            encoded = re.search(r"obfuscated:\s*\[UInt8\]\s*=\s*\[([^\]]+)\]", source)
            nonce = re.search(r"blobNonce:\s*UInt64\s*=\s*0x([0-9a-fA-F]+)", source)
            assert encoded and nonce, provider
            assert decode(encoded.group(1), nonce.group(1)) == expected, provider
        assert "static let sendsBuildHeaders = false" in (subscription / "AorusBuildKeyProvider.swift").read_text()

        fingerprint = (subscription / "DeviceFingerprint.swift").read_text(encoding="utf-8")
        salt = re.findall(r"decodeBytes\(\[([^\]]+)\],\s*nonce:\s*0x([0-9a-fA-F]+)\)", fingerprint)
        assert len(salt) == 1
        assert hashlib.sha256(decode(*salt[0])).hexdigest() == "4cab783110fe9bebd44dc89153303533c819e4ad9d148e2b26f1628cd4d3be25"

        # 2. Scan ALL obfuscated Swift files (stripping comments) for ZERO forbidden plaintext leaks!
        forbidden = [
            "license.aorusgram.com",
            "api.aorusgram.com",
            "ai.aorusgram.com",
            "download.aorusgram.com",
            "plugins.aorusgram.com",
            "banner.aorusgram.com",
            "ae648741a012a36c",
            "3q/xrGVq1Nunte2iV",
            "Z/Olfhfs1OaJN2JjM",
            "s/tdAOmUzd8syaTuq",
            "sCkq5UWXjg+7mKu9l",
            "aorusgram.environmentCompromised",
            "X-Aorus-Resp-Sign",
            "X-Aorus-Build-Sign",
            "com.aorusgram.license",
            "com.aorusgram.63bf8b51",
            "com.aorusgram.reality.device-key.v1",
            "AorusEnvGuard",
            "AorusSeKeyBinder",
            "AorusSessionCounter",
            "AorusPinnedSessionDelegate",
            "LicenseKeyProvider",
            "AorusBuildKeyProvider",
            "LicenseResponseVerifier",
            "LicenseAPIClient",
            "LicenseStore",
            "DeviceFingerprint",
            "SubscriptionConfig",
        ]
        for sf in sorted((tg / "submodules/AorusGram/Sources").rglob("*.swift")):
            tokens = obf._tokenize_swift(sf.read_text(encoding="utf-8"))
            code_only = "".join(t for k, t in tokens if k != "comment")
            for needle in forbidden:
                assert needle not in code_only, f"LEAK of {needle!r} in {sf.relative_to(tg)}"

        print(f"test_obfuscate_release_tree: ALL PASSED ({stats['literals_encrypted']} literals, {stats['symbols_renamed']} symbol refs)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
