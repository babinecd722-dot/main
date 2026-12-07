#!/usr/bin/env python3
"""Post-preflight, pre-build polymorphic release obfuscator for AorusGram.

Runs strictly on the ephemeral `telegram-ios/` build tree right AFTER all source
preflights (`verify_aorus_branding.py`, `feature_access_check.py`, prelude
stripping) and RIGHT BEFORE `Make.py build`. The git repository stays clean and
human-readable.

What it performs per release build:
  1. Generates a fresh 256-bit random `BUILD_OBF_SEED` (unless `--seed` is given
     for deterministic testing), patches `AorusSecCore.c` with 4 XOR-split seed
     shards, and enables `#define AORUS_SEC_REQUIRE_SEALED 1`.
  2. Polymorphically encrypts every sensitive literal (API URLs, split-shard
     Ed25519 pubkey, SPKI pins, HTTP security headers, security Notification
     names, Keychain identifiers, lock mirror keys) with SHA-256 CTR using
     `BUILD_OBF_SEED` + a unique random 64-bit nonce per literal, decoded via
     `AorusSecRuntime.decodeString` / `AorusSecRuntime.decodeBytes` (C/ARM64
     `aorus_sec_decode_blob`).
  3. Re-seals build-injected HMAC secrets (`LicenseKeyProvider`,
     `AorusBuildKeyProvider`, `AorusProxyManager.Obf`), `DeviceFingerprint.appSalt`,
     `AorusEnvGuard`, and `AorusTamperGuard` with per-build polymorphic blobs
     (eliminating adjacent static XOR `pad` arrays completely).
  4. Performs token-aware Swift renaming of strictly internal security types
     across `submodules/AorusGram/Sources/` to random per-build neutral
     identifiers (preserving ObjC selectors and Codable property keys).
  5. Scrubs descriptive `fatalError("...")` / `preconditionFailure("...")`
     messages across AorusGram Swift modules.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import secrets
import struct
import sys
from pathlib import Path

# Strictly internal security types inside `submodules/AorusGram/Sources/`.
# Never include `public` types referenced by TelegramUI or AorusGramUI.
INTERNAL_SECURITY_TYPES: tuple[str, ...] = (
    "LicenseStore",
    "LicenseAPIClient",
    "LicenseKeyProvider",
    "AorusBuildKeyProvider",
    "LicenseResponseVerifier",
    "LicenseCrypto",
    "LicenseElapsedFloor",
    "LicenseClock",
    "AorusEnvGuard",
    "AorusPinnedSessionDelegate",
    "DeviceFingerprint",
    "AorusSeKeyBinder",
    "AorusSessionCounter",
    "SubscriptionConfig",
    "AorusSecRuntime",
)

# Exact Swift string literals to encrypt whenever they appear in safe value
# expression positions across `submodules/AorusGram/Sources/`.
PROTECTED_LITERALS: frozenset[str] = frozenset({
    # API endpoints & hosts
    "https://license.aorusgram.com",
    "https://download.aorusgram.com/apps.json",
    "https://ai.aorusgram.com",
    "https://plugins.aorusgram.com",
    "https://banner.aorusgram.com",
    "license.aorusgram.com",
    "api.aorusgram.com",
    "ai.aorusgram.com",
    "download.aorusgram.com",
    "plugins.aorusgram.com",
    "banner.aorusgram.com",
    # TLS SPKI pins
    "Z/Olfhfs1OaJN2JjMhd4P2+AzcWrz5oY3PUQbx+RUno=",
    "s/tdAOmUzd8syaTuqfgGvFcn6DzA5Cmb+Vby1ST+U3Y=",
    "sCkq5UWXjg+7mKu9lMhhYF5bGLsy7VI/UNW3tccdR7w=",
    "3q/xrGVq1Nunte2iV/hnis5DNCAPkT5RwJsRej6w4s0=",
    # Security / signing HTTP headers
    "X-Aorus-Resp-Sign",
    "X-Aorus-Resp-Ts",
    "X-Aorus-Build-Sign",
    "X-Aorus-Build",
    "X-Aorus-Sign",
    "X-Aorus-Ts",
    "X-Aorus-Nonce",
    "X-Aorus-Device",
    "X-Aorus-Kv",
    # Security notifications
    "aorusgram.environmentCompromised",
    "aorusgram.licenseLockChanged",
    "aorusgram.clientOutdated",
    "aorusgram.activateKeyDeepLink",
    "aorusgram.openSubscriptionManagement",
    # Keychain services / tags / lock mirror key
    "com.aorusgram.license",
    "com.aorusgram.license.persist",
    "com.aorusgram.63bf8b51",
    "com.aorusgram.device",
    "com.aorusgram.reality.device-key.v1",
    "com.aorusgram.secretpin",
    "a7f3d9e1-4b82-4c60-9a15-6f8e2d7c1b04",
})


def ctr_encrypt(raw: bytes, seed: bytes, nonce: int) -> bytes:
    """Matches `aorus_sec_decode_blob` in AorusSecCore.c byte-for-byte."""
    assert len(seed) == 32
    nonce_le = struct.pack("<Q", nonce & 0xFFFFFFFFFFFFFFFF)
    out = bytearray(len(raw))
    ctr = 0
    off = 0
    while off < len(raw):
        ks = hashlib.sha256(seed + nonce_le + struct.pack("<I", ctr)).digest()
        chunk = min(32, len(raw) - off)
        for j in range(chunk):
            out[off + j] = raw[off + j] ^ ks[j]
        off += chunk
        ctr += 1
    return bytes(out)


class RNG:
    """Deterministic when seeded (tests), CSPRNG otherwise (release builds)."""

    def __init__(self, seed_bytes: bytes | None = None):
        if seed_bytes is None:
            self._deterministic = False
            self._state = b""
            self._counter = 0
        else:
            self._deterministic = True
            self._state = hashlib.sha256(b"aorus-obf-rng:" + seed_bytes).digest()
            self._counter = 0

    def randbytes(self, n: int) -> bytes:
        if not self._deterministic:
            return os.urandom(n)
        out = bytearray()
        while len(out) < n:
            out.extend(hashlib.sha256(self._state + struct.pack("<Q", self._counter)).digest())
            self._counter += 1
        return bytes(out[:n])

    def randu64(self) -> int:
        val = struct.unpack("<Q", self.randbytes(8))[0]
        return val if val != 0 else 1


def fmt_swift_bytes(data: bytes) -> str:
    return "[" + ", ".join(f"0x{b:02x}" for b in data) + "]"


def swift_decode_string_expr(plain: str, seed: bytes, rng: RNG) -> str:
    nonce = rng.randu64()
    enc = ctr_encrypt(plain.encode("utf-8"), seed, nonce)
    return f"AorusSecRuntime.decodeString({fmt_swift_bytes(enc)}, nonce: 0x{nonce:016x})"


def swift_decode_bytes_expr(raw: bytes, seed: bytes, rng: RNG) -> str:
    nonce = rng.randu64()
    enc = ctr_encrypt(raw, seed, nonce)
    return f"AorusSecRuntime.decodeBytes({fmt_swift_bytes(enc)}, nonce: 0x{nonce:016x})"


def patch_sec_core_seed(sec_core_c: Path, seed: bytes, rng: RNG, require_sealed: bool) -> None:
    text = sec_core_c.read_text(encoding="utf-8")
    begin = "/*__AORUS_SEC_SEED_BEGIN__*/"
    end = "/*__AORUS_SEC_SEED_END__*/"
    if begin not in text or end not in text:
        raise RuntimeError(f"AorusSecCore seed markers missing in {sec_core_c}")

    lines = [begin, f"#define AORUS_SEC_REQUIRE_SEALED {1 if require_sealed else 0}", ""]
    for idx in range(4):
        shard = seed[idx * 8 : (idx + 1) * 8]
        mask = rng.randbytes(8)
        xored = bytes(a ^ b for a, b in zip(shard, mask))
        lines.append(f"static const uint8_t kSeedS{idx}[8] = {{{', '.join(f'0x{b:02X}' for b in xored)}}};")
        lines.append(f"static const uint8_t kMaskS{idx}[8] = {{{', '.join(f'0x{b:02X}' for b in mask)}}};")
    lines.append(end)

    pattern = re.compile(re.escape(begin) + r".*?" + re.escape(end), re.S)
    new_text, count = pattern.subn("\n".join(lines), text, count=1)
    if count != 1:
        raise RuntimeError("Failed to patch AorusSecCore seed block")
    sec_core_c.write_text(new_text, encoding="utf-8")


def _parse_int_array(body: str) -> bytes:
    cleaned = re.sub(r"//[^\n]*", "", body)
    cleaned = re.sub(r"/\*.*?\*/", "", cleaned, flags=re.S)
    tokens = [tok.strip() for tok in cleaned.split(",") if tok.strip()]
    return bytes(int(tok, 0) for tok in tokens)


def _reseal_subscription_config(path: Path, seed: bytes, rng: RNG) -> None:
    """Split Ed25519 public key into 4 encrypted 8-byte binary shards (zero 64-byte hex in binary)."""
    text = path.read_text(encoding="utf-8")
    m = re.search(r'static let responseSigningPublicKeyHex\s*=\s*"([0-9a-fA-F]{64})"', text)
    if not m:
        raise RuntimeError("SubscriptionConfig: responseSigningPublicKeyHex literal not found")
    raw_key = bytes.fromhex(m.group(1))
    assert len(raw_key) == 32
    shard_exprs = []
    for i in range(4):
        shard = raw_key[i * 8 : (i + 1) * 8]
        shard_exprs.append(swift_decode_bytes_expr(shard, seed, rng))
    replacement = (
        "static let responseSigningPublicKeyHex: String = {\n"
        f"        let s0: [UInt8] = {shard_exprs[0]}\n"
        f"        let s1: [UInt8] = {shard_exprs[1]}\n"
        f"        let s2: [UInt8] = {shard_exprs[2]}\n"
        f"        let s3: [UInt8] = {shard_exprs[3]}\n"
        "        let all = s0 + s1 + s2 + s3\n"
        "        return all.map { String(format: \"%02x\", $0) }.joined()\n"
        "    }()"
    )
    text = text[: m.start()] + replacement + text[m.end() :]
    path.write_text(text, encoding="utf-8")


def _reseal_hmac_provider(path: Path, seed: bytes, rng: RNG, method_name: str) -> None:
    """Re-seal LicenseKeyProvider or AorusBuildKeyProvider using per-build polymorphic CTR."""
    text = path.read_text(encoding="utf-8")
    pad_m = re.search(r"private static let pad:\s*\[UInt8\]\s*=\s*\[(.*?)\]", text, re.S)
    obf_m = re.search(r"private static let obfuscated:\s*\[UInt8\]\s*=\s*\[(.*?)\]", text, re.S)
    if not pad_m or not obf_m:
        raise RuntimeError(f"{path.name}: pad/obfuscated arrays not found")
    pad = _parse_int_array(pad_m.group(1))
    obf = _parse_int_array(obf_m.group(1))
    if not obf:
        # Unprovisioned local test: leave empty safely.
        return
    raw_key = bytes(b ^ pad[i % len(pad)] for i, b in enumerate(obf))
    nonce = rng.randu64()
    re_enc = ctr_encrypt(raw_key, seed, nonce)

    # Remove static `pad` declaration and replace `obfuscated` + XOR loop with AorusSecRuntime.decodeBytes
    text = text[: pad_m.start()] + text[pad_m.end() :]
    obf_m2 = re.search(r"private static let obfuscated:\s*\[UInt8\]\s*=\s*\[(.*?)\]", text, re.S)
    assert obf_m2 is not None
    new_decl = (
        f"private static let obfuscated: [UInt8] = {fmt_swift_bytes(re_enc)}\n"
        f"    private static let blobNonce: UInt64 = 0x{nonce:016x}"
    )
    text = text[: obf_m2.start()] + new_decl + text[obf_m2.end() :]

    xor_loop_re = re.compile(
        r"var bytes = obfuscated\.enumerated\(\)\.map\s*\{\s*index,\s*byte in\s*byte \^ pad\[index % pad\.count\]\s*\}",
        re.S,
    )
    new_text, count = xor_loop_re.subn("var bytes = AorusSecRuntime.decodeBytes(obfuscated, nonce: blobNonce)", text, count=1)
    if count != 1:
        raise RuntimeError(f"{path.name}: failed to rewrite XOR decode loop in {method_name}")
    path.write_text(new_text, encoding="utf-8")


def _reseal_proxy_obf(path: Path, seed: bytes, rng: RNG) -> None:
    """Re-seal AorusProxyManager's `private enum Obf` (k, url, ua) eliminating static SHA256 pad."""
    text = path.read_text(encoding="utf-8")
    obf_m = re.search(r"private enum Obf\s*\{(.*?)\n\}\s*$", text, re.S)
    if not obf_m:
        raise RuntimeError("AorusProxyManager.swift: `private enum Obf` not found")
    body = obf_m.group(1)

    # Recompute the original deterministic pad used by aorus_branding.py
    orig_pad = hashlib.sha256(b"aorusgram::netshield::v1::shield-pad").digest()

    def extract_field(name: str) -> bytes:
        fm = re.search(rf"static let {name}:\s*\[UInt8\]\s*=\s*\[(.*?)\]", body, re.S)
        if not fm:
            raise RuntimeError(f"AorusProxyManager.Obf.{name} not found")
        enc = _parse_int_array(fm.group(1))
        return bytes(b ^ orig_pad[i % len(orig_pad)] for i, b in enumerate(enc))

    raw_k = extract_field("k")
    raw_url = extract_field("url")
    raw_ua = extract_field("ua")

    k_nonce = rng.randu64()
    url_nonce = rng.randu64()
    ua_nonce = rng.randu64()
    enc_k = ctr_encrypt(raw_k, seed, k_nonce) if raw_k else b""
    enc_url = ctr_encrypt(raw_url, seed, url_nonce)
    enc_ua = ctr_encrypt(raw_ua, seed, ua_nonce)

    new_obf = (
        "private enum Obf {\n"
        "    struct Blob { let bytes: [UInt8]; let nonce: UInt64; var isEmpty: Bool { bytes.isEmpty } }\n"
        "    static func reveal(_ blob: Blob) -> String {\n"
        "        AorusSecRuntime.decodeString(blob.bytes, nonce: blob.nonce)\n"
        "    }\n"
        "    static func withRevealedBytes<Result>(_ blob: Blob, _ body: ([UInt8]) -> Result) -> Result? {\n"
        "        guard !blob.bytes.isEmpty else { return nil }\n"
        "        var output = AorusSecRuntime.decodeBytes(blob.bytes, nonce: blob.nonce)\n"
        "        defer { AorusSecRuntime.zero(&output) }\n"
        "        return body(output)\n"
        "    }\n"
        f"    static let k = Blob(bytes: {fmt_swift_bytes(enc_k)}, nonce: 0x{k_nonce:016x})\n"
        f"    static let url = Blob(bytes: {fmt_swift_bytes(enc_url)}, nonce: 0x{url_nonce:016x})\n"
        f"    static let ua = Blob(bytes: {fmt_swift_bytes(enc_ua)}, nonce: 0x{ua_nonce:016x})\n"
        "}\n"
    )
    text = text[: obf_m.start()] + new_obf
    path.write_text(text, encoding="utf-8")


def _reseal_device_salt(path: Path, seed: bytes, rng: RNG) -> None:
    """Re-seal DeviceFingerprint.appSalt() eliminating its static XOR pad."""
    text = path.read_text(encoding="utf-8")
    m = re.search(
        r"private static func appSalt\(\) -> Data \{\s*"
        r"let pad:\s*\[UInt8\]\s*=\s*\[(.*?)\]\s*"
        r"let obfuscated:\s*\[UInt8\]\s*=\s*\[(.*?)\].*?return Data\(out\)\s*\}",
        text,
        re.S,
    )
    if not m:
        raise RuntimeError("DeviceFingerprint.appSalt() not found")
    pad = _parse_int_array(m.group(1))
    obf = _parse_int_array(m.group(2))
    raw = bytes(b ^ pad[i % len(pad)] for i, b in enumerate(obf))
    replacement = (
        "private static func appSalt() -> Data {\n"
        f"        var out = {swift_decode_bytes_expr(raw, seed, rng)}\n"
        "        let data = Data(out)\n"
        "        AorusSecRuntime.zero(&out)\n"
        "        return data\n"
        "    }"
    )
    text = text[: m.start()] + replacement + text[m.end() :]
    path.write_text(text, encoding="utf-8")


def _reseal_guard_xor_table(path: Path, seed: bytes, rng: RNG) -> None:
    """Re-seal AorusEnvGuard.swift or AorusTamperGuard.swift removing static `pad` arrays."""
    text = path.read_text(encoding="utf-8")
    pad_m = re.search(r"private static let pad:\s*\[UInt8\]\s*=\s*\[(.*?)\]", text, re.S)
    if not pad_m:
        raise RuntimeError(f"{path.name}: static pad not found")
    pad = _parse_int_array(pad_m.group(1))

    # Replace `private static let pad = [...]` with a nonce-tagged blob struct
    text = text[: pad_m.start()] + "private struct EncBlob { let b: [UInt8]; let n: UInt64 }" + text[pad_m.end() :]

    # Replace `private static func s(_ b: [UInt8]) -> String { ... }`
    s_re = re.compile(
        r"private static func s\(_ b:\s*\[UInt8\]\)\s*->\s*String\s*\{.*?\n    \}",
        re.S,
    )
    text, s_count = s_re.subn(
        "private static func s(_ blob: EncBlob) -> String {\n"
        "        AorusSecRuntime.decodeString(blob.b, nonce: blob.n)\n"
        "    }",
        text,
        count=1,
    )
    if s_count != 1:
        raise RuntimeError(f"{path.name}: failed to rewrite decode helper s(_:)")

    # Re-encode every `private static let <name>: [[UInt8]] = [ [0x..], ... ]`
    def repl_list(match: re.Match[str]) -> str:
        name = match.group(1)
        inner = match.group(2)
        entries = re.findall(r"\[([^\[\]]+)\]", inner)
        out_lines = [f"    private static let {name}: [EncBlob] = ["]
        for entry in entries:
            enc_old = _parse_int_array(entry)
            plain = bytes(b ^ pad[i % len(pad)] for i, b in enumerate(enc_old))
            nonce = rng.randu64()
            enc_new = ctr_encrypt(plain, seed, nonce)
            out_lines.append(f"        EncBlob(b: {fmt_swift_bytes(enc_new)}, n: 0x{nonce:016x}),")
        out_lines.append("    ]")
        return "\n".join(out_lines)

    text = re.sub(
        r"    private static let (\w+):\s*\[\[UInt8\]\]\s*=\s*\[(.*?)\n    \]",
        repl_list,
        text,
        flags=re.S,
    )

    # Re-encode every `private static let <name>: [UInt8] = [0x..]`
    def repl_single(match: re.Match[str]) -> str:
        name = match.group(1)
        enc_old = _parse_int_array(match.group(2))
        plain = bytes(b ^ pad[i % len(pad)] for i, b in enumerate(enc_old))
        nonce = rng.randu64()
        enc_new = ctr_encrypt(plain, seed, nonce)
        return f"    private static let {name} = EncBlob(b: {fmt_swift_bytes(enc_new)}, n: 0x{nonce:016x})"

    text = re.sub(
        r"    private static let (\w+):\s*\[UInt8\]\s*=\s*\[([^\[\]]+)\]",
        repl_single,
        text,
    )

    # Also re-seal `aorusMetricSignal` in AorusTamperGuard.swift if present
    sig_re = re.compile(
        r"let b:\s*\[UInt8\]\s*=\s*\[([^\]]+)\]\s*"
        r"let m:\s*\[UInt8\]\s*=\s*\[([^\]]+)\]\s*"
        r"return Notification\.Name\(String\(bytes:\s*zip\(b,\s*m\)\.map\s*\{\s*\$0 \^ \$1\s*\},\s*encoding:\s*\.utf8\)!\)",
        re.S,
    )
    sig_m = sig_re.search(text)
    if sig_m:
        b_arr = _parse_int_array(sig_m.group(1))
        m_arr = _parse_int_array(sig_m.group(2))
        plain_name = bytes(x ^ y for x, y in zip(b_arr, m_arr)).decode("utf-8")
        expr = swift_decode_string_expr(plain_name, seed, rng)
        text = text[: sig_m.start()] + f"return Notification.Name({expr})" + text[sig_m.end() :]

    path.write_text(text, encoding="utf-8")


# --------------------------------------------------------------------------- #
# Swift-aware lexer for safe literal encryption, symbol renaming & scrubbing  #
# --------------------------------------------------------------------------- #

def _tokenize_swift(src: str) -> list[tuple[str, str]]:
    """Minimal Swift lexer distinguishing comments, strings, identifiers, and other text."""
    tokens: list[tuple[str, str]] = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        # Line comment
        if ch == "/" and nxt == "/":
            end = src.find("\n", i)
            end = n if end < 0 else end
            tokens.append(("comment", src[i:end]))
            i = end
            continue
        # Nested block comment
        if ch == "/" and nxt == "*":
            depth = 1
            j = i + 2
            while j < n - 1 and depth > 0:
                if src[j] == "/" and src[j + 1] == "*":
                    depth += 1
                    j += 2
                elif src[j] == "*" and src[j + 1] == "/":
                    depth -= 1
                    j += 2
                else:
                    j += 1
            tokens.append(("comment", src[i:j]))
            i = j
            continue
        # Raw string literal #"..."# or #"""..."""# (leave untouched)
        if ch == "#" and nxt == '"':
            hashes = 0
            while i + hashes < n and src[i + hashes] == "#":
                hashes += 1
            if i + hashes < n and src[i + hashes] == '"':
                triple = src[i + hashes : i + hashes + 3] == '"""'
                delim = ('"""' if triple else '"') + "#" * hashes
                j = i + hashes + (3 if triple else 1)
                end = src.find(delim, j)
                end = n if end < 0 else end + len(delim)
                tokens.append(("rawstring", src[i:end]))
                i = end
                continue
        # Multiline string literal """...""" (leave untouched)
        if src[i : i + 3] == '"""':
            j = i + 3
            while j < n:
                if src[j] == "\\":
                    j += 2
                    continue
                if src[j : j + 3] == '"""':
                    j += 3
                    break
                j += 1
            tokens.append(("rawstring", src[i:j]))
            i = j
            continue
        # Single-line string literal "..."
        if ch == '"':
            j = i + 1
            has_interp = False
            while j < n:
                c = src[j]
                if c == "\\":
                    if j + 1 < n and src[j + 1] == "(":
                        has_interp = True
                        # Skip balanced parens inside interpolation
                        depth = 1
                        k = j + 2
                        while k < n and depth > 0:
                            if src[k] == "(":
                                depth += 1
                            elif src[k] == ")":
                                depth -= 1
                            elif src[k] == '"':
                                k += 1
                                while k < n and src[k] != '"':
                                    if src[k] == "\\":
                                        k += 2
                                    else:
                                        k += 1
                            k += 1
                        j = k
                        continue
                    j += 2
                    continue
                if c == '"':
                    j += 1
                    break
                j += 1
            tokens.append(("interpstring" if has_interp else "string", src[i:j]))
            i = j
            continue
        # Backtick-escaped identifier
        if ch == "`":
            end = src.find("`", i + 1)
            if end > i:
                tokens.append(("other", src[i : end + 1]))
                i = end + 1
                continue
        # Identifier
        if ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            tokens.append(("ident", src[i:j]))
            i = j
            continue
        # Whitespace
        if ch.isspace():
            j = i + 1
            while j < n and src[j].isspace():
                j += 1
            tokens.append(("ws", src[i:j]))
            i = j
            continue
        tokens.append(("punct", ch))
        i += 1
    return tokens


def _prev_sig(tokens: list[tuple[str, str]], idx: int) -> tuple[str, str] | None:
    k = idx - 1
    while k >= 0:
        if tokens[k][0] not in ("ws", "comment"):
            return tokens[k]
        k -= 1
    return None


def _next_sig(tokens: list[tuple[str, str]], idx: int) -> tuple[str, str] | None:
    k = idx + 1
    while k < len(tokens):
        if tokens[k][0] not in ("ws", "comment"):
            return tokens[k]
        k += 1
    return None


def _unescape_simple_swift_string(tok: str) -> str | None:
    inner = tok[1:-1]
    if "\\" in inner:
        return None
    return inner


def encrypt_protected_literals_in_file(path: Path, seed: bytes, rng: RNG) -> int:
    src = path.read_text(encoding="utf-8")
    tokens = _tokenize_swift(src)
    replaced = 0
    out: list[str] = []
    for idx, (kind, text) in enumerate(tokens):
        if kind == "string":
            val = _unescape_simple_swift_string(text)
            if val is not None and val in PROTECTED_LITERALS:
                prev = _prev_sig(tokens, idx)
                # Never replace string literals used in `case "..."` patterns
                if prev is not None and prev == ("ident", "case"):
                    out.append(text)
                    continue
                out.append(swift_decode_string_expr(val, seed, rng))
                replaced += 1
                continue
        out.append(text)
    if replaced:
        path.write_text("".join(out), encoding="utf-8")
    return replaced


def build_symbol_map(rng: RNG) -> dict[str, str]:
    """Generate unique, neutral, per-build Swift type names for internal security types."""
    mapping: dict[str, str] = {}
    used: set[str] = set()
    prefixes = ("AGState", "AGCore", "AGStore", "AGFlow", "AGCache", "AGNode", "AGTask", "AGSync")
    for idx, sym in enumerate(INTERNAL_SECURITY_TYPES):
        while True:
            suffix = rng.randbytes(4).hex().upper()
            cand = f"{prefixes[idx % len(prefixes)]}_{suffix}"
            if cand not in used:
                used.add(cand)
                mapping[sym] = cand
                break
    return mapping


def rename_internal_symbols_in_file(path: Path, mapping: dict[str, str]) -> int:
    src = path.read_text(encoding="utf-8")
    tokens = _tokenize_swift(src)
    replaced = 0
    out: list[str] = []
    for idx, (kind, text) in enumerate(tokens):
        if kind == "ident" and text in mapping:
            prev = _prev_sig(tokens, idx)
            # Never rename member access `.LicenseStore` or parameter labels `LicenseStore:`
            if prev is not None and prev == ("punct", "."):
                out.append(text)
                continue
            nxt = _next_sig(tokens, idx)
            # Keep `foo: Type` valid (prev is `:` -> rename Type), skip `label: value` (nxt is `:` AND prev is `(` or `,`)
            if nxt == ("punct", ":") and prev in (("punct", "("), ("punct", ",")):
                out.append(text)
                continue
            out.append(mapping[text])
            replaced += 1
            continue
        out.append(text)
    if replaced:
        path.write_text("".join(out), encoding="utf-8")
    return replaced


def scrub_fatal_messages_in_file(path: Path) -> int:
    """Strip descriptive string arguments from fatalError("...") / preconditionFailure("...")."""
    src = path.read_text(encoding="utf-8")
    tokens = _tokenize_swift(src)
    scrubbed = 0
    out: list[str] = []
    i = 0
    n = len(tokens)
    while i < n:
        kind, text = tokens[i]
        if kind == "ident" and text in ("fatalError", "preconditionFailure"):
            prev = _prev_sig(tokens, i)
            if prev != ("punct", ".") and prev != ("ident", "func"):
                # Look ahead for `( "simple literal" )`
                j = i + 1
                while j < n and tokens[j][0] == "ws":
                    j += 1
                if j < n and tokens[j] == ("punct", "("):
                    k = j + 1
                    while k < n and tokens[k][0] in ("ws", "comment"):
                        k += 1
                    if k < n and tokens[k][0] in ("string", "interpstring"):
                        m = k + 1
                        while m < n and tokens[m][0] in ("ws", "comment"):
                            m += 1
                        if m < n and tokens[m] == ("punct", ")"):
                            out.append(f"{text}()")
                            scrubbed += 1
                            i = m + 1
                            continue
        out.append(text)
        i += 1
    if scrubbed:
        path.write_text("".join(out), encoding="utf-8")
    return scrubbed


def obfuscate_tree(tg_root: Path, seed: bytes, require_sealed: bool = True) -> dict[str, object]:
    rng = RNG(seed_bytes=seed if os.environ.get("AORUS_OBF_DETERMINISTIC") == "1" else None)

    sec_core_c = tg_root / "submodules/AorusSecCore/Sources/AorusSecCore.c"
    aorus_gram_src = tg_root / "submodules/AorusGram/Sources"
    if not sec_core_c.is_file():
        raise RuntimeError(f"Missing {sec_core_c}")
    if not aorus_gram_src.is_dir():
        raise RuntimeError(f"Missing {aorus_gram_src}")

    # 1. Inject per-build seed shards & enforce sealing in AorusSecCore.c
    patch_sec_core_seed(sec_core_c, seed, rng, require_sealed=require_sealed)

    # 2. Structural re-sealing of key providers, pubkey shards, salts, and runtime guards
    _reseal_subscription_config(aorus_gram_src / "Features/Subscription/SubscriptionConfig.swift", seed, rng)
    _reseal_hmac_provider(aorus_gram_src / "Features/Subscription/LicenseKeyProvider.swift", seed, rng, "withLicenseHmacKey")
    _reseal_hmac_provider(aorus_gram_src / "Features/Subscription/AorusBuildKeyProvider.swift", seed, rng, "withKey")
    _reseal_proxy_obf(aorus_gram_src / "Features/Network/AorusProxyManager.swift", seed, rng)
    _reseal_device_salt(aorus_gram_src / "Features/Subscription/DeviceFingerprint.swift", seed, rng)
    _reseal_guard_xor_table(aorus_gram_src / "Features/Subscription/AorusEnvGuard.swift", seed, rng)
    _reseal_guard_xor_table(aorus_gram_src / "Security/AorusTamperGuard.swift", seed, rng)

    # 3. Encrypt all remaining protected literals across AorusGram/Sources
    swift_files = sorted(aorus_gram_src.rglob("*.swift"))
    literal_count = 0
    for sf in swift_files:
        if sf.name == "AorusSecRuntime.swift":
            continue
        literal_count += encrypt_protected_literals_in_file(sf, seed, rng)

    # 4. Token-aware renaming of strictly internal security types across AorusGram/Sources
    symbol_map = build_symbol_map(rng)
    rename_count = 0
    for sf in swift_files:
        rename_count += rename_internal_symbols_in_file(sf, symbol_map)

    # 5. Scrub descriptive fatalError/preconditionFailure messages in Aorus modules
    scrub_count = 0
    for mod in ("AorusGram", "AorusFeatureAccess", "AorusBadge", "AorusGramUI"):
        mod_dir = tg_root / "submodules" / mod / "Sources"
        if mod_dir.is_dir():
            for sf in sorted(mod_dir.rglob("*.swift")):
                scrub_count += scrub_fatal_messages_in_file(sf)

    return {
        "literals_encrypted": literal_count,
        "symbols_renamed": rename_count,
        "renamed_types": len(symbol_map),
        "fatal_scrubbed": scrub_count,
        "require_sealed": require_sealed,
        "symbol_map": symbol_map,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tg_root", type=Path, help="Path to ephemeral telegram-ios checkout")
    parser.add_argument("--seed", default="", help="Optional 64-hex-char seed (for deterministic tests)")
    parser.add_argument("--seed-out", type=Path, default=None, help="Write build seed hex (0600) for embed_text_integrity.py")
    parser.add_argument("--no-require-sealed", action="store_true", help="Leave AORUS_SEC_REQUIRE_SEALED=0 (tests)")
    args = parser.parse_args()

    if args.seed:
        seed = bytes.fromhex(args.seed)
        if len(seed) != 32:
            raise ValueError("--seed must be 64 hex chars (32 bytes)")
    else:
        seed = secrets.token_bytes(32)

    stats = obfuscate_tree(args.tg_root, seed, require_sealed=not args.no_require_sealed)

    if args.seed_out is not None:
        args.seed_out.parent.mkdir(parents=True, exist_ok=True)
        args.seed_out.write_text(seed.hex() + "\n", encoding="utf-8")
        os.chmod(args.seed_out, 0o600)

    print(
        "Release obfuscation complete: "
        f"literals_encrypted={stats['literals_encrypted']}, "
        f"symbols_renamed={stats['symbols_renamed']} ({stats['renamed_types']} types), "
        f"fatal_scrubbed={stats['fatal_scrubbed']}, "
        f"require_sealed={stats['require_sealed']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
