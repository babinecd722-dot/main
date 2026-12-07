#ifndef AORUS_SEC_CORE_H
#define AORUS_SEC_CORE_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Bitmask returned by aorus_sec_probe_trace() */
#define AORUS_TRACE_SYSCTL      (1u << 0)
#define AORUS_TRACE_EXC_PORT    (1u << 1)
#define AORUS_TRACE_HW_DEBUG    (1u << 2)

/* Bitmask returned by aorus_sec_probe_hooks() */
#define AORUS_HOOK_PROLOGUE     (1u << 0)
#define AORUS_HOOK_GOT          (1u << 1)
#define AORUS_HOOK_OBJC_IMP     (1u << 2)

/* Bitmask returned by aorus_sec_probe_runtime_env() */
#define AORUS_ENV_DYLD_LATCH    (1u << 0)
#define AORUS_ENV_FRIDA_THREAD  (1u << 1)
#define AORUS_ENV_ENV_VAR       (1u << 2)

/* Bitmask returned by aorus_sec_verify_integrity() (0 = clean or unsealed dev build) */
#define AORUS_INT_META_CORRUPT  (1u << 0)
#define AORUS_INT_SELF_TEXT     (1u << 1)
#define AORUS_INT_SELF_DYLIB    (1u << 2)
#define AORUS_INT_MAIN_TEXT     (1u << 3)

/* Install one-time live _dyld_register_func_for_add_image monitor. */
void aorus_sec_bootstrap(void);

/* Invoke PT_DENY_ATTACH via inline ARM64 svc #0x80 (fallback on non-arm64). */
void aorus_sec_deny_attach(void);

/* Raw syscall file existence probe (access + stat64 via inline svc #0x80). Returns 1 if exists, 0 otherwise. */
int aorus_sec_raw_exists(const char *path);

/* Raw syscall symlink probe (lstat64 via inline svc #0x80). Returns 1 if symlink, 0 otherwise. */
int aorus_sec_raw_is_symlink(const char *path);

/* Multi-layer anti-debug check (raw sysctl P_TRACED, Mach EXC_MASK_BREAKPOINT, ARM64 debug regs). */
uint32_t aorus_sec_probe_trace(void);

/* ARM64 inline-hook prologue scanner + Mach-O GOT fishhook verifier + ObjC IMP check. */
uint32_t aorus_sec_probe_hooks(void);

/* Verify that a specific ObjC class/selector IMP lives in the app/self Mach-O image (1 = ok, 0 = hooked). */
int aorus_sec_verify_objc_imp_in_app(const char *class_name, const char *selector_name);

/* Live dyld add-image latch + Frida thread name scan + DYLD_* env check. */
uint32_t aorus_sec_probe_runtime_env(void);

/* Non-blocking O_NONBLOCK + poll() loopback TCP port probe. Returns 1 if port is open/listening. */
int aorus_sec_probe_loopback_port(uint16_t port, int timeout_ms);

/* Verify sealed __TEXT,__text & LC_LOAD_DYLIB SHA-256 digests stored in __DATA_CONST,__aorus_meta. */
uint32_t aorus_sec_verify_integrity(void);

/* Returns 1 if __DATA_CONST,__aorus_meta was sealed by embed_text_integrity.py, 0 on unsealed dev builds. */
int aorus_sec_is_sealed(void);

/* Latched process-wide security fault bitmask (non-zero once any native check trips). */
uint32_t aorus_sec_fault_latch(void);

/* Record an external tamper evidence bit into the native atomic latch. */
void aorus_sec_latch_external(uint32_t bits);

/* Securely wipe memory (memset_s on Apple, volatile barrier fallback elsewhere). */
void aorus_sec_zero(void *ptr, size_t len);

/* Polymorphic SHA-256 CTR stream decoder (per-build seed + per-blob 64-bit nonce). */
void aorus_sec_decode_blob(const uint8_t *enc, size_t len, uint64_t nonce, uint8_t *out);

/* Standalone C SHA-256 (immune to CryptoKit / CommonCrypto hooking). */
void aorus_sec_sha256(const uint8_t *data, size_t len, uint8_t out_digest[32]);

/* Distributed MBA/CFF capability token evaluators (4 distinct clones). */
uint64_t aorus_sec_cap_k0(uint64_t challenge, uint32_t cap_id, uint32_t caller_ok);
uint64_t aorus_sec_cap_k1(uint64_t challenge, uint32_t cap_id, uint32_t caller_ok);
uint64_t aorus_sec_cap_k2(uint64_t challenge, uint32_t cap_id, uint32_t caller_ok);
uint64_t aorus_sec_cap_k3(uint64_t challenge, uint32_t cap_id, uint32_t caller_ok);

/* Verify a capability token returned by aorus_sec_cap_k{0..3}. Returns 1 if valid and untampered. */
int aorus_sec_verify_cap(uint64_t challenge, uint32_t cap_id, uint64_t token);

#ifdef __cplusplus
}
#endif

#endif /* AORUS_SEC_CORE_H */
