#define __STDC_WANT_LIB_EXT1__ 1
#if !defined(__APPLE__) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif

#include "AorusSecCore.h"

#include <stdatomic.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

#if defined(__APPLE__)
#include <TargetConditionals.h>
#include <arpa/inet.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <mach-o/dyld.h>
#include <mach-o/loader.h>
#include <mach-o/nlist.h>
#include <mach/mach.h>
#include <netinet/in.h>
#include <objc/message.h>
#include <objc/runtime.h>
#include <poll.h>
#include <pthread.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysctl.h>
#include <unistd.h>
#if defined(__has_feature)
#if __has_feature(ptrauth_calls)
#include <ptrauth.h>
#endif
#endif
#else
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

/* -------------------------------------------------------------------------- */
/* Build-time polymorphic seed & seal enforcement                             */
/* Patched per release build by scripts/obfuscate_release_tree.py.            */
/* -------------------------------------------------------------------------- */

/*__AORUS_SEC_SEED_BEGIN__*/
#define AORUS_SEC_REQUIRE_SEALED 0

static const uint8_t kSeedS0[8] = {0x91, 0x4E, 0xC3, 0x17, 0x8A, 0x2D, 0xF5, 0x60};
static const uint8_t kMaskS0[8] = {0x3A, 0x71, 0x19, 0xE2, 0x45, 0x9C, 0x08, 0xB3};
static const uint8_t kSeedS1[8] = {0x52, 0xB8, 0x0F, 0x74, 0xE1, 0x39, 0x6C, 0xA4};
static const uint8_t kMaskS1[8] = {0xC7, 0x20, 0x5B, 0x8E, 0x13, 0x64, 0xDF, 0x49};
static const uint8_t kSeedS2[8] = {0xD6, 0x1B, 0x83, 0x4F, 0x22, 0xE9, 0x70, 0x5C};
static const uint8_t kMaskS2[8] = {0x61, 0xA4, 0x38, 0x9D, 0xF0, 0x17, 0xC2, 0x85};
static const uint8_t kSeedS3[8] = {0x3E, 0x95, 0x48, 0xD1, 0x6B, 0x0A, 0xB7, 0x24};
static const uint8_t kMaskS3[8] = {0x84, 0x5F, 0xE2, 0x16, 0x99, 0xCD, 0x30, 0x7B};
/*__AORUS_SEC_SEED_END__*/

static void sec_reconstruct_build_seed(uint8_t out[32]) {
    for (size_t i = 0; i < 8; ++i) {
        out[i]      = (uint8_t)((kSeedS0[i] | kMaskS0[i]) - (kSeedS0[i] & kMaskS0[i]));
        out[i + 8]  = (uint8_t)((kSeedS1[i] | kMaskS1[i]) - (kSeedS1[i] & kMaskS1[i]));
        out[i + 16] = (uint8_t)((kSeedS2[i] | kMaskS2[i]) - (kSeedS2[i] & kMaskS2[i]));
        out[i + 24] = (uint8_t)((kSeedS3[i] | kMaskS3[i]) - (kSeedS3[i] & kMaskS3[i]));
    }
}

/* -------------------------------------------------------------------------- */
/* Sealed integrity metadata slot in __DATA_CONST,__aorus_meta (128 bytes)    */
/*                                                                            */
/* Layout:                                                                    */
/*   [0..7]    Magic: "AORSUNSL" (unsealed) or "AORSMTA2" (sealed by CI)      */
/*   [8..11]   Flags LE: bit0=self_text, bit1=self_dylib, bit2=main_text      */
/*   [12..15]  Mask seed LE (random 32-bit value per build)                   */
/*   [16..47]  self __TEXT,__text SHA-256 XOR SHA256("AORUS_M0" || mask_le)   */
/*   [48..79]  self LC_LOAD_DYLIB SHA-256 XOR SHA256("AORUS_M1" || mask_le)   */
/*   [80..111] main __TEXT,__text SHA-256 XOR SHA256("AORUS_M2" || mask_le)   */
/*   [112..127] Truncated SHA256(slot[0..111] || build_seed[0..31])[0..15]    */
/* -------------------------------------------------------------------------- */

#if defined(__APPLE__)
__attribute__((used, aligned(8), section("__DATA_CONST,__aorus_meta")))
#else
__attribute__((used, aligned(8)))
#endif
static const volatile uint8_t g_aorus_meta_slot[128] = {
    'A', 'O', 'R', 'S', 'U', 'N', 'S', 'L',
    0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0
};

/* Atomic fault latch shared across all native probes. */
static atomic_uint_fast32_t g_fault_latch = 0;
static atomic_uint_fast32_t g_dyld_hit = 0;

/* -------------------------------------------------------------------------- */
/* Secure memory zeroing                                                      */
/* -------------------------------------------------------------------------- */

void aorus_sec_zero(void *ptr, size_t len) {
    if (!ptr || len == 0) {
        return;
    }
#if defined(__APPLE__) && defined(__STDC_LIB_EXT1__)
    (void)memset_s(ptr, len, 0, len);
#else
    volatile uint8_t *p = (volatile uint8_t *)ptr;
    while (len--) {
        *p++ = 0;
    }
#endif
}

/* -------------------------------------------------------------------------- */
/* Standalone C SHA-256 (immune to CryptoKit / CommonCrypto hooking)          */
/* -------------------------------------------------------------------------- */

typedef struct {
    uint32_t state[8];
    uint64_t bitlen;
    uint8_t buf[64];
    size_t buflen;
} sec_sha256_ctx;

static const uint32_t kSha256K[64] = {
    0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u,
    0x3956c25bu, 0x59f111f1u, 0x923f82a4u, 0xab1c5ed5u,
    0xd807aa98u, 0x12835b01u, 0x243185beu, 0x550c7dc3u,
    0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u, 0xc19bf174u,
    0xe49b69c1u, 0xefbe4786u, 0x0fc19dc6u, 0x240ca1ccu,
    0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau,
    0x983e5152u, 0xa831c66du, 0xb00327c8u, 0xbf597fc7u,
    0xc6e00bf3u, 0xd5a79147u, 0x06ca6351u, 0x14292967u,
    0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfcu, 0x53380d13u,
    0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u,
    0xa2bfe8a1u, 0xa81a664bu, 0xc24b8b70u, 0xc76c51a3u,
    0xd192e819u, 0xd6990624u, 0xf40e3585u, 0x106aa070u,
    0x19a4c116u, 0x1e376c08u, 0x2748774cu, 0x34b0bcb5u,
    0x391c0cb3u, 0x4ed8aa4au, 0x5b9cca4fu, 0x682e6ff3u,
    0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u,
    0x90befffau, 0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u
};

static inline uint32_t sec_rotr32(uint32_t x, uint32_t n) {
    return (x >> n) | (x << (32u - n));
}

static inline uint64_t sec_rotl64(uint64_t x, uint32_t n) {
    return (x << n) | (x >> (64u - n));
}

static void sec_sha256_transform(sec_sha256_ctx *ctx, const uint8_t block[64]) {
    uint32_t w[64];
    for (int i = 0; i < 16; ++i) {
        w[i] = ((uint32_t)block[i * 4] << 24) |
               ((uint32_t)block[i * 4 + 1] << 16) |
               ((uint32_t)block[i * 4 + 2] << 8) |
               ((uint32_t)block[i * 4 + 3]);
    }
    for (int i = 16; i < 64; ++i) {
        uint32_t s0 = sec_rotr32(w[i - 15], 7) ^ sec_rotr32(w[i - 15], 18) ^ (w[i - 15] >> 3);
        uint32_t s1 = sec_rotr32(w[i - 2], 17) ^ sec_rotr32(w[i - 2], 19) ^ (w[i - 2] >> 10);
        w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }

    uint32_t a = ctx->state[0], b = ctx->state[1], c = ctx->state[2], d = ctx->state[3];
    uint32_t e = ctx->state[4], f = ctx->state[5], g = ctx->state[6], h = ctx->state[7];

    for (int i = 0; i < 64; ++i) {
        uint32_t s1 = sec_rotr32(e, 6) ^ sec_rotr32(e, 11) ^ sec_rotr32(e, 25);
        uint32_t ch = (e & f) ^ ((~e) & g);
        uint32_t temp1 = h + s1 + ch + kSha256K[i] + w[i];
        uint32_t s0 = sec_rotr32(a, 2) ^ sec_rotr32(a, 13) ^ sec_rotr32(a, 22);
        uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
        uint32_t temp2 = s0 + maj;

        h = g; g = f; f = e; e = d + temp1;
        d = c; c = b; b = a; a = temp1 + temp2;
    }

    ctx->state[0] += a; ctx->state[1] += b; ctx->state[2] += c; ctx->state[3] += d;
    ctx->state[4] += e; ctx->state[5] += f; ctx->state[6] += g; ctx->state[7] += h;
}

static void sec_sha256_init(sec_sha256_ctx *ctx) {
    ctx->state[0] = 0x6a09e667u; ctx->state[1] = 0xbb67ae85u;
    ctx->state[2] = 0x3c6ef372u; ctx->state[3] = 0xa54ff53au;
    ctx->state[4] = 0x510e527fu; ctx->state[5] = 0x9b05688cu;
    ctx->state[6] = 0x1f83d9abu; ctx->state[7] = 0x5be0cd19u;
    ctx->bitlen = 0;
    ctx->buflen = 0;
}

static void sec_sha256_update(sec_sha256_ctx *ctx, const uint8_t *data, size_t len) {
    if (!data || len == 0) {
        return;
    }
    ctx->bitlen += (uint64_t)len * 8ULL;
    if (ctx->buflen > 0) {
        size_t take = 64 - ctx->buflen;
        if (take > len) {
            take = len;
        }
        memcpy(ctx->buf + ctx->buflen, data, take);
        ctx->buflen += take;
        if (ctx->buflen < 64) {
            return;
        }
        sec_sha256_transform(ctx, ctx->buf);
        ctx->buflen = 0;
        data += take;
        len -= take;
    }
    while (len >= 64) {
        sec_sha256_transform(ctx, data);
        data += 64;
        len -= 64;
    }
    if (len != 0) {
        memcpy(ctx->buf, data, len);
        ctx->buflen = len;
    }
}

static void sec_sha256_final(sec_sha256_ctx *ctx, uint8_t out[32]) {
    ctx->buf[ctx->buflen++] = 0x80u;
    if (ctx->buflen > 56) {
        memset(ctx->buf + ctx->buflen, 0, 64 - ctx->buflen);
        sec_sha256_transform(ctx, ctx->buf);
        ctx->buflen = 0;
    }
    memset(ctx->buf + ctx->buflen, 0, 56 - ctx->buflen);
    for (int i = 0; i < 8; ++i) {
        ctx->buf[56 + i] = (uint8_t)(ctx->bitlen >> (56 - i * 8));
    }
    sec_sha256_transform(ctx, ctx->buf);
    for (int i = 0; i < 8; ++i) {
        out[i * 4]     = (uint8_t)(ctx->state[i] >> 24);
        out[i * 4 + 1] = (uint8_t)(ctx->state[i] >> 16);
        out[i * 4 + 2] = (uint8_t)(ctx->state[i] >> 8);
        out[i * 4 + 3] = (uint8_t)(ctx->state[i]);
    }
    aorus_sec_zero(ctx, sizeof(*ctx));
}

void aorus_sec_sha256(const uint8_t *data, size_t len, uint8_t out_digest[32]) {
    sec_sha256_ctx ctx;
    sec_sha256_init(&ctx);
    sec_sha256_update(&ctx, data, len);
    sec_sha256_final(&ctx, out_digest);
}

static int sec_ct_equal(const uint8_t *a, const uint8_t *b, size_t n) {
    uint8_t diff = 0;
    for (size_t i = 0; i < n; ++i) {
        diff |= (uint8_t)(a[i] ^ b[i]);
    }
    return diff == 0;
}

/* -------------------------------------------------------------------------- */
/* Polymorphic SHA-256 CTR blob decoder                                       */
/* Keystream block(counter) = SHA256(build_seed[32] || nonce_le[8] || ctr[4]) */
/* -------------------------------------------------------------------------- */

void aorus_sec_decode_blob(const uint8_t *enc, size_t len, uint64_t nonce, uint8_t *out) {
    if (!enc || !out || len == 0) {
        return;
    }
    uint8_t seed[32];
    sec_reconstruct_build_seed(seed);

    uint8_t input[44];
    memcpy(input, seed, 32);
    for (int i = 0; i < 8; ++i) {
        input[32 + i] = (uint8_t)(nonce >> (i * 8));
    }

    uint8_t ks[32];
    uint32_t ctr = 0;
    size_t off = 0;
    while (off < len) {
        input[40] = (uint8_t)(ctr & 0xFFu);
        input[41] = (uint8_t)((ctr >> 8) & 0xFFu);
        input[42] = (uint8_t)((ctr >> 16) & 0xFFu);
        input[43] = (uint8_t)((ctr >> 24) & 0xFFu);
        aorus_sec_sha256(input, sizeof(input), ks);
        size_t chunk = len - off;
        if (chunk > 32) {
            chunk = 32;
        }
        for (size_t j = 0; j < chunk; ++j) {
            uint8_t x = enc[off + j];
            uint8_t k = ks[j];
            /* MBA XOR: (x | k) - (x & k) */
            out[off + j] = (uint8_t)((x | k) - (x & k));
        }
        off += chunk;
        ctr += 1;
    }

    aorus_sec_zero(ks, sizeof(ks));
    aorus_sec_zero(input, sizeof(input));
    aorus_sec_zero(seed, sizeof(seed));
}

/* -------------------------------------------------------------------------- */
/* Internal XOR-encoded strings (zero plaintext indicators in __cstring)      */
/* -------------------------------------------------------------------------- */

#if defined(__APPLE__) && (!defined(TARGET_OS_SIMULATOR) || !TARGET_OS_SIMULATOR)
static void sec_decode_cstr(const uint8_t *enc, size_t len, uint8_t key, char *out, size_t cap) {
    if (!out || cap == 0) {
        return;
    }
    size_t n = len < (cap - 1) ? len : (cap - 1);
    for (size_t i = 0; i < n; ++i) {
        uint8_t k = (uint8_t)(key ^ (uint8_t)(i * 0x1Du + 0x37u));
        out[i] = (char)(enc[i] ^ k);
    }
    out[n] = '\0';
}

static int sec_ascii_tolower(int c) {
    return (c >= 'A' && c <= 'Z') ? (c + ('a' - 'A')) : c;
}

static int sec_strcasestr_ascii(const char *haystack, const char *needle) {
    if (!haystack || !needle || !*needle) {
        return 0;
    }
    size_t nlen = strlen(needle);
    for (const char *p = haystack; *p; ++p) {
        size_t j = 0;
        while (j < nlen && p[j] && sec_ascii_tolower((unsigned char)p[j]) == sec_ascii_tolower((unsigned char)needle[j])) {
            ++j;
        }
        if (j == nlen) {
            return 1;
        }
    }
    return 0;
}
#endif

/* -------------------------------------------------------------------------- */
/* Inline ARM64 Darwin raw syscalls (bypass libc / fishhook / Frida hooks)    */
/* -------------------------------------------------------------------------- */

#if defined(__APPLE__) && defined(__aarch64__) && (!defined(TARGET_OS_SIMULATOR) || !TARGET_OS_SIMULATOR)
#define AORUS_HAVE_ARM64_SYSCALL 1

static inline long sec_syscall4(long num, long a0, long a1, long a2, long a3) {
    register long x0 __asm__("x0") = a0;
    register long x1 __asm__("x1") = a1;
    register long x2 __asm__("x2") = a2;
    register long x3 __asm__("x3") = a3;
    register long x16 __asm__("x16") = num;
    uint64_t carry = 0;
    __asm__ volatile(
        "svc #0x80\n"
        "cset %[c], cs\n"
        : "+r"(x0), "+r"(x1), [c] "=&r"(carry)
        : "r"(x2), "r"(x3), "r"(x16)
        : "memory", "cc");
    return carry ? -1L : x0;
}

static inline long sec_syscall6(long num, long a0, long a1, long a2, long a3, long a4, long a5) {
    register long x0 __asm__("x0") = a0;
    register long x1 __asm__("x1") = a1;
    register long x2 __asm__("x2") = a2;
    register long x3 __asm__("x3") = a3;
    register long x4 __asm__("x4") = a4;
    register long x5 __asm__("x5") = a5;
    register long x16 __asm__("x16") = num;
    uint64_t carry = 0;
    __asm__ volatile(
        "svc #0x80\n"
        "cset %[c], cs\n"
        : "+r"(x0), "+r"(x1), [c] "=&r"(carry)
        : "r"(x2), "r"(x3), "r"(x4), "r"(x5), "r"(x16)
        : "memory", "cc");
    return carry ? -1L : x0;
}
#else
#define AORUS_HAVE_ARM64_SYSCALL 0
#endif

/* -------------------------------------------------------------------------- */
/* Anti-debug & raw filesystem syscalls                                       */
/* -------------------------------------------------------------------------- */

void aorus_sec_deny_attach(void) {
#if AORUS_HAVE_ARM64_SYSCALL
    (void)sec_syscall4(SYS_ptrace, 31L /* PT_DENY_ATTACH */, 0L, 0L, 0L);
#elif defined(__APPLE__) && (!defined(TARGET_OS_SIMULATOR) || !TARGET_OS_SIMULATOR)
    typedef int (*ptrace_fn)(int, pid_t, caddr_t, int);
    static const uint8_t kPtraceEnc[] = {0xE2, 0x85, 0xA6, 0x4A, 0x6D, 0x08}; /* ptrace */
    char sym[16];
    sec_decode_cstr(kPtraceEnc, sizeof(kPtraceEnc), 0xA5u, sym, sizeof(sym));
    void *fn = dlsym(RTLD_DEFAULT, sym);
    aorus_sec_zero(sym, sizeof(sym));
    if (fn) {
        ((ptrace_fn)fn)(31, 0, NULL, 0);
    }
#endif
}

int aorus_sec_raw_exists(const char *path) {
    if (!path || !*path) {
        return 0;
    }
#if AORUS_HAVE_ARM64_SYSCALL
    if (sec_syscall4(SYS_access, (long)path, (long)F_OK, 0L, 0L) == 0L) {
        return 1;
    }
    struct stat st;
    if (sec_syscall4(SYS_stat64, (long)path, (long)&st, 0L, 0L) == 0L) {
        return 1;
    }
    return 0;
#else
    if (access(path, F_OK) == 0) {
        return 1;
    }
    struct stat st;
    return stat(path, &st) == 0 ? 1 : 0;
#endif
}

int aorus_sec_raw_is_symlink(const char *path) {
    if (!path || !*path) {
        return 0;
    }
    struct stat st;
#if AORUS_HAVE_ARM64_SYSCALL
    if (sec_syscall4(SYS_lstat64, (long)path, (long)&st, 0L, 0L) != 0L) {
        return 0;
    }
#else
    if (lstat(path, &st) != 0) {
        return 0;
    }
#endif
    return S_ISLNK(st.st_mode) ? 1 : 0;
}

uint32_t aorus_sec_probe_trace(void) {
    uint32_t flags = 0;
#if defined(__APPLE__) && (!defined(TARGET_OS_SIMULATOR) || !TARGET_OS_SIMULATOR)
    /* 1. Raw sysctl KERN_PROC_PID -> P_TRACED */
    struct kinfo_proc info;
    memset(&info, 0, sizeof(info));
    size_t size = sizeof(info);
    int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_PID, getpid()};
#if AORUS_HAVE_ARM64_SYSCALL
    long rc = sec_syscall6(SYS_sysctl, (long)mib, 4L, (long)&info, (long)&size, 0L, 0L);
#else
    long rc = (long)sysctl(mib, 4, &info, &size, NULL, 0);
#endif
    if (rc == 0L && (info.kp_proc.p_flag & P_TRACED) != 0) {
        flags |= AORUS_TRACE_SYSCTL;
    }

    /* 2. Mach EXC_MASK_BREAKPOINT exception ports (debugger / Frida trap handler) */
    exception_mask_t masks[EXC_TYPES_COUNT];
    mach_msg_type_number_t count = EXC_TYPES_COUNT;
    exception_handler_t ports[EXC_TYPES_COUNT];
    exception_behavior_t behaviors[EXC_TYPES_COUNT];
    thread_state_flavor_t flavors[EXC_TYPES_COUNT];
    kern_return_t kr = task_get_exception_ports(
        mach_task_self(), EXC_MASK_BREAKPOINT, masks, &count, ports, behaviors, flavors);
    if (kr == KERN_SUCCESS) {
        for (mach_msg_type_number_t i = 0; i < count; ++i) {
            if (MACH_PORT_VALID(ports[i])) {
                flags |= AORUS_TRACE_EXC_PORT;
                mach_port_deallocate(mach_task_self(), ports[i]);
            }
        }
    }

    /* 3. ARM64 hardware breakpoint / watchpoint debug registers */
#if defined(__aarch64__)
    arm_debug_state64_t dbg;
    memset(&dbg, 0, sizeof(dbg));
    mach_msg_type_number_t dbg_count = ARM_DEBUG_STATE64_COUNT;
    mach_port_t thread = mach_thread_self();
    kr = thread_get_state(thread, ARM_DEBUG_STATE64, (thread_state_t)&dbg, &dbg_count);
    mach_port_deallocate(mach_task_self(), thread);
    if (kr == KERN_SUCCESS) {
        for (int i = 0; i < 16; ++i) {
            if ((dbg.__bcr[i] & 1ULL) != 0 || (dbg.__wcr[i] & 1ULL) != 0) {
                flags |= AORUS_TRACE_HW_DEBUG;
                break;
            }
        }
    }
#endif
#endif
    // A crash handler can own an exception port on an otherwise clean process.
    if ((flags & (AORUS_TRACE_SYSCTL | AORUS_TRACE_HW_DEBUG)) == 0) {
        return 0;
    }
    atomic_fetch_or(&g_fault_latch, flags);
    return flags;
}

/* -------------------------------------------------------------------------- */
/* Non-blocking loopback TCP probe (O_NONBLOCK + poll)                        */
/* -------------------------------------------------------------------------- */

int aorus_sec_probe_loopback_port(uint16_t port, int timeout_ms) {
    if (port == 0) {
        return 0;
    }
    if (timeout_ms <= 0 || timeout_ms > 2000) {
        timeout_ms = 150;
    }
    int fd = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (fd < 0) {
        return 0;
    }
    int flags = fcntl(fd, F_GETFL, 0);
    if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0) {
        close(fd);
        return 0;
    }
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons(port);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);

    int rc = connect(fd, (struct sockaddr *)&addr, sizeof(addr));
    int is_open = 0;
    if (rc == 0) {
        is_open = 1;
    } else if (errno == EINPROGRESS) {
        struct pollfd pfd;
        pfd.fd = fd;
        pfd.events = POLLOUT;
        pfd.revents = 0;
        int prc = poll(&pfd, 1, timeout_ms);
        if (prc > 0 && (pfd.revents & (POLLOUT | POLLERR | POLLHUP)) != 0) {
            int so_err = 0;
            socklen_t slen = (socklen_t)sizeof(so_err);
            if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &so_err, &slen) == 0 && so_err == 0) {
                is_open = 1;
            }
        }
    }
    close(fd);
    if (is_open) {
        atomic_fetch_or(&g_fault_latch, 1u << 16);
    }
    return is_open;
}

/* -------------------------------------------------------------------------- */
/* Live dyld add-image hook, Frida thread scanner, env var check              */
/* -------------------------------------------------------------------------- */

#if defined(__APPLE__)
/* Encoded with key 0x6B: out[i] = plain[i] ^ (0x6B ^ (i * 0x1D + 0x37)) */
typedef struct {
    const uint8_t *bytes;
    size_t len;
} sec_enc_str;

/* Dylib suspect substrings (lowercase) */
static const uint8_t kSus0[]  = {0x3A, 0x4D, 0x73, 0x81, 0xA1}; /* frida */
static const uint8_t kSus1[]  = {0x3A, 0x4D, 0x73, 0x81, 0xA1, 0x8E, 0xE9, 0x08, 0x10, 0x30, 0x57, 0x69}; /* frida-gadget */
static const uint8_t kSus2[]  = {0x3F, 0x46, 0x74, 0x8F, 0xA5, 0xC0, 0xFA}; /* cynject */
static const uint8_t kSus3[]  = {0x2F, 0x4A, 0x78, 0x96, 0xB4, 0xD1, 0xEF, 0x1D, 0x11}; /* substrate */
static const uint8_t kSus4[]  = {0x2F, 0x4A, 0x78, 0x96, 0xB4, 0xCA, 0xFA, 0x1C, 0x00, 0x32}; /* substitute */
static const uint8_t kSus5[]  = {0x3F, 0x46, 0x79, 0x97, 0xA9, 0xD3, 0xFA}; /* cycript */
static const uint8_t kSus6[]  = {0x30, 0x56, 0x78, 0x8D, 0xAF, 0xCC, 0xE5, 0x0C, 0x06}; /* libhooker */
static const uint8_t kSus7[]  = {0x39, 0x53, 0x76, 0x80, 0xAB, 0xCA, 0xFA}; /* ellekit */
static const uint8_t kSus8[]  = {0x28, 0x48, 0x7F, 0x84, 0xAB, 0xCA, 0xE0, 0x03, 0x11, 0x34, 0x46}; /* tweakinject */
static const uint8_t kSus9[]  = {0x3E, 0x53, 0x7B, 0x86, 0xAB, 0xC9, 0xEF, 0x0A, 0x1F}; /* blackjack */
static const uint8_t kSus10[] = {0x2E, 0x50, 0x79, 0x8E, 0xA5, 0xD7, 0xEC, 0x06, 0x1B, 0x23, 0x41, 0x69, 0x8A, 0xBA, 0xD6}; /* rocketbootstrap */
static const uint8_t kSus11[] = {0x2F, 0x57, 0x7B, 0x81, 0xAF, 0xD4, 0xA0, 0x0D, 0x0D, 0x3B, 0x5B, 0x7F}; /* shadow.dylib */
static const uint8_t kSus12[] = {0x3A, 0x53, 0x7F, 0x9D, 0xEE, 0xC5, 0xFC, 0x08, 0x19, 0x32, 0x45, 0x72, 0x8A, 0xB0, 0x89}; /* flex.framework/ */
static const uint8_t kSus13[] = {0x73, 0x59, 0x76, 0x80, 0xB8, 0x8D, 0xEA, 0x10, 0x18, 0x3E, 0x50}; /* /flex.dylib */
static const uint8_t kSus14[] = {0x3A, 0x53, 0x7F, 0x9D, 0xAC, 0xCC, 0xEF, 0x0D, 0x11, 0x25}; /* flexloader */
static const uint8_t kSus15[] = {0x30, 0x50, 0x75, 0x8E, 0xA9, 0xCD, 0xFD, 0x0C, 0x06, 0x21, 0x57, 0x6F}; /* lookinserver */

static const sec_enc_str kDylibSuspects[] = {
    {kSus0, sizeof(kSus0)},   {kSus1, sizeof(kSus1)},   {kSus2, sizeof(kSus2)},   {kSus3, sizeof(kSus3)},
    {kSus4, sizeof(kSus4)},   {kSus5, sizeof(kSus5)},   {kSus6, sizeof(kSus6)},   {kSus7, sizeof(kSus7)},
    {kSus8, sizeof(kSus8)},   {kSus9, sizeof(kSus9)},   {kSus10, sizeof(kSus10)}, {kSus11, sizeof(kSus11)},
    {kSus12, sizeof(kSus12)}, {kSus13, sizeof(kSus13)}, {kSus14, sizeof(kSus14)}, {kSus15, sizeof(kSus15)},
};

/* Frida thread names (encoded with key 0x6B) */
static const uint8_t kThr0[] = {0x3B, 0x4A, 0x77, 0xC8, 0xAA, 0xD0, 0xA3, 0x05, 0x1B, 0x38, 0x42}; /* gum-js-loop */
static const uint8_t kThr1[] = {0x3B, 0x52, 0x7B, 0x8C, 0xAE}; /* gmain */
static const uint8_t kThr2[] = {0x3B, 0x5B, 0x78, 0x90, 0xB3}; /* gdbus */
static const uint8_t kThr3[] = {0x2C, 0x50, 0x75, 0x89, 0xED, 0xC5, 0xFC, 0x00, 0x10, 0x36}; /* pool-frida */
static const uint8_t kThr4[] = {0x3A, 0x4D, 0x73, 0x81, 0xA1, 0x8E, 0xE9, 0x08, 0x10, 0x30, 0x57, 0x69}; /* frida-gadget */

static const sec_enc_str kFridaThreads[] = {
    {kThr0, sizeof(kThr0)}, {kThr1, sizeof(kThr1)}, {kThr2, sizeof(kThr2)},
    {kThr3, sizeof(kThr3)}, {kThr4, sizeof(kThr4)},
};

/* DYLD injection env vars (encoded with key 0x6B) */
static const uint8_t kEnv0[] = {0x18, 0x66, 0x56, 0xA1, 0x9F, 0xEA, 0xC0, 0x3A, 0x31, 0x05, 0x66, 0x42, 0xB4, 0x92, 0xE4, 0xD3, 0x2D, 0x1D, 0x63, 0x70, 0x43}; /* DYLD_INSERT_LIBRARIES */
static const uint8_t kEnv1[] = {0x18, 0x66, 0x56, 0xA1, 0x9F, 0xEF, 0xC7, 0x2B, 0x26, 0x16, 0x60, 0x44, 0xA7, 0x8B, 0xE7, 0xD5, 0x24}; /* DYLD_LIBRARY_PATH */
static const uint8_t kEnv2[] = {0x18, 0x66, 0x56, 0xA1, 0x9F, 0xE5, 0xDC, 0x28, 0x39, 0x12, 0x65, 0x52, 0xAA, 0x90, 0xF9, 0xD1, 0x2D, 0x1B, 0x62}; /* DYLD_FRAMEWORK_PATH */

static const sec_enc_str kDyldEnvVars[] = {
    {kEnv0, sizeof(kEnv0)}, {kEnv1, sizeof(kEnv1)}, {kEnv2, sizeof(kEnv2)},
};

/* System library prefixes (encoded with key 0x6B) */
static const uint8_t kSys0[] = {0x73, 0x6C, 0x63, 0x96, 0xB4, 0xC6, 0xE3, 0x46}; /* /System/ */
static const uint8_t kSys1[] = {0x73, 0x4A, 0x69, 0x97, 0xEF, 0xCF, 0xE7, 0x0B, 0x5B}; /* /usr/lib/ */
static const uint8_t kSys2[] = {0x73, 0x4F, 0x68, 0x8C, 0xB6, 0xC2, 0xFA, 0x0C, 0x5B, 0x27, 0x40, 0x78, 0x9A, 0xB4, 0xC9, 0xF5, 0x43}; /* /private/preboot/ */
static const uint8_t kSys3[] = {0x73, 0x7B, 0x7F, 0x93, 0xA5, 0xCF, 0xE1, 0x19, 0x11, 0x25, 0x1D}; /* /Developer/ */

static const sec_enc_str kSysPrefixes[] = {
    {kSys0, sizeof(kSys0)}, {kSys1, sizeof(kSys1)}, {kSys2, sizeof(kSys2)}, {kSys3, sizeof(kSys3)},
};

static int sec_is_system_path(const char *path) {
    if (!path) {
        return 0;
    }
    char buf[32];
    for (size_t i = 0; i < sizeof(kSysPrefixes) / sizeof(kSysPrefixes[0]); ++i) {
        sec_decode_cstr(kSysPrefixes[i].bytes, kSysPrefixes[i].len, 0x6Bu, buf, sizeof(buf));
        size_t plen = strlen(buf);
        int match = (strncmp(path, buf, plen) == 0);
        aorus_sec_zero(buf, sizeof(buf));
        if (match) {
            return 1;
        }
    }
    return 0;
}

/* LiveContainer host markers (encoded with key 0x6B) */
static const uint8_t kLcEnv[] = {0x10, 0x7C, 0x45, 0xAD, 0x8F, 0xEE, 0xCB, 0x36, 0x24, 0x16, 0x66, 0x55}; /* LC_HOME_PATH */
static const uint8_t kLcShared[] = {0x73, 0x79, 0x68, 0x84, 0xAD, 0xC6, 0xF9, 0x06, 0x06, 0x3C, 0x41, 0x32, 0xB4, 0xB2, 0xD0, 0xE4, 0x2F, 0x20, 0x44, 0x41, 0x71, 0x9A, 0xB0, 0xDC, 0xF6, 0x34, 0x2A, 0x4C, 0x7A, 0x8E, 0x92, 0xFF, 0xDA, 0xED, 0x1B, 0x28, 0x45, 0x74, 0x81, 0xBB, 0xBF, 0x98}; /* /Frameworks/LiveContainerShared.framework/ */
static const uint8_t kLcLiveProcess[] = {0x73, 0x6F, 0x76, 0x90, 0xA7, 0xEA, 0xE0, 0x1A, 0x5B, 0x1B, 0x5B, 0x6B, 0x9D, 0x8B, 0xD4, 0xEE, 0x0F, 0x2A, 0x59, 0x46, 0x3E, 0x92, 0xAE, 0xC9, 0xE1, 0x1F, 0x6D}; /* /PlugIns/LiveProcess.appex/ */
static const uint8_t kLcHostSubstrate[] = {0x73, 0x79, 0x68, 0x84, 0xAD, 0xC6, 0xF9, 0x06, 0x06, 0x3C, 0x41, 0x32, 0xBB, 0xA2, 0xC2, 0xE8, 0x0D, 0x1C, 0x5F, 0x57, 0x63, 0x87, 0xAC, 0xD8, 0xF0, 0x02, 0x6C, 0x4B, 0x7A, 0x8A, 0x9B, 0xB4, 0xCB, 0xF0, 0x08, 0x2E, 0x0F}; /* /Frameworks/CydiaSubstrate.framework/ */

static int sec_is_livecontainer_process(void) {
    char env_key[24];
    sec_decode_cstr(kLcEnv, sizeof(kLcEnv), 0x6Bu, env_key, sizeof(env_key));
    const char *val = getenv(env_key);
    aorus_sec_zero(env_key, sizeof(env_key));
    return (val != NULL && val[0] != '\0') ? 1 : 0;
}

static int sec_get_livecontainer_bundle_prefix(char *out, size_t out_cap) {
    if (!out || out_cap < 2 || !sec_is_livecontainer_process()) {
        return 0;
    }
    char m_shared[64];
    char m_appex[64];
    sec_decode_cstr(kLcShared, sizeof(kLcShared), 0x6Bu, m_shared, sizeof(m_shared));
    sec_decode_cstr(kLcLiveProcess, sizeof(kLcLiveProcess), 0x6Bu, m_appex, sizeof(m_appex));

    int found = 0;
    uint32_t icount = _dyld_image_count();
    for (uint32_t i = 0; i < icount; ++i) {
        const char *img = _dyld_get_image_name(i);
        if (!img) {
            continue;
        }
        const char *hit = strstr(img, m_shared);
        if (!hit) {
            hit = strstr(img, m_appex);
        }
        if (hit && hit > img) {
            size_t plen = (size_t)(hit - img);
            if (plen < out_cap) {
                memcpy(out, img, plen);
                out[plen] = '\0';
                found = 1;
                break;
            }
        }
    }
    aorus_sec_zero(m_shared, sizeof(m_shared));
    aorus_sec_zero(m_appex, sizeof(m_appex));
    if (!found) {
        const char *img0 = _dyld_get_image_name(0);
        if (img0) {
            const char *slash = strrchr(img0, '/');
            if (slash && slash > img0 + 4 && memcmp(slash - 4, ".app", 4) == 0) {
                size_t plen = (size_t)(slash - img0);
                if (plen < out_cap) {
                    memcpy(out, img0, plen);
                    out[plen] = '\0';
                    found = 1;
                }
            }
        }
    }
    return found;
}

static int sec_is_livecontainer_host_substrate(const char *path) {
    if (!path || !sec_is_livecontainer_process()) {
        return 0;
    }
    char prefix[512];
    if (!sec_get_livecontainer_bundle_prefix(prefix, sizeof(prefix))) {
        return 0;
    }
    size_t plen = strlen(prefix);
    char sub[64];
    sec_decode_cstr(kLcHostSubstrate, sizeof(kLcHostSubstrate), 0x6Bu, sub, sizeof(sub));
    size_t slen = strlen(sub);
    int match = (strncmp(path, prefix, plen) == 0 && strncmp(path + plen, sub, slen) == 0);
    aorus_sec_zero(prefix, sizeof(prefix));
    aorus_sec_zero(sub, sizeof(sub));
    return match;
}

static int sec_name_matches_suspect(const char *name) {
    if (!name || !*name) {
        return 0;
    }
    if (sec_is_livecontainer_host_substrate(name)) {
        return 0;
    }
    char buf[32];
    for (size_t i = 0; i < sizeof(kDylibSuspects) / sizeof(kDylibSuspects[0]); ++i) {
        sec_decode_cstr(kDylibSuspects[i].bytes, kDylibSuspects[i].len, 0x6Bu, buf, sizeof(buf));
        int hit = sec_strcasestr_ascii(name, buf);
        aorus_sec_zero(buf, sizeof(buf));
        if (hit) {
            return 1;
        }
    }
    return 0;
}

static void sec_dyld_image_added(const struct mach_header *mh, intptr_t vmaddr_slide) {
    (void)vmaddr_slide;
    if (!mh) {
        return;
    }
    Dl_info info;
    if (dladdr((const void *)mh, &info) != 0 && info.dli_fname != NULL) {
        if (sec_name_matches_suspect(info.dli_fname)) {
            atomic_store(&g_dyld_hit, 1u);
            atomic_fetch_or(&g_fault_latch, 1u << 8);
        }
    }
}

static pthread_once_t g_bootstrap_once = PTHREAD_ONCE_INIT;

static void sec_bootstrap_impl(void) {
#if !defined(TARGET_OS_SIMULATOR) || !TARGET_OS_SIMULATOR
    _dyld_register_func_for_add_image(sec_dyld_image_added);
#endif
}
#endif /* __APPLE__ */

void aorus_sec_bootstrap(void) {
#if defined(__APPLE__)
    pthread_once(&g_bootstrap_once, sec_bootstrap_impl);
#endif
}

uint32_t aorus_sec_probe_runtime_env(void) {
    uint32_t flags = 0;
#if defined(__APPLE__) && (!defined(TARGET_OS_SIMULATOR) || !TARGET_OS_SIMULATOR)
    aorus_sec_bootstrap();
    if (atomic_load(&g_dyld_hit) != 0) {
        flags |= AORUS_ENV_DYLD_LATCH;
    }

    /* Check DYLD_* injection env vars */
    char envbuf[32];
    for (size_t i = 0; i < sizeof(kDyldEnvVars) / sizeof(kDyldEnvVars[0]); ++i) {
        sec_decode_cstr(kDyldEnvVars[i].bytes, kDyldEnvVars[i].len, 0x6Bu, envbuf, sizeof(envbuf));
        const char *val = getenv(envbuf);
        aorus_sec_zero(envbuf, sizeof(envbuf));
        if (val != NULL && val[0] != '\0') {
            flags |= AORUS_ENV_ENV_VAR;
            break;
        }
    }

    /* Scan active Mach threads for Frida / GLib thread names */
    thread_act_array_t threads = NULL;
    mach_msg_type_number_t thread_count = 0;
    if (task_threads(mach_task_self(), &threads, &thread_count) == KERN_SUCCESS && threads != NULL) {
        char tname[128];
        char pat[32];
        for (mach_msg_type_number_t i = 0; i < thread_count; ++i) {
            pthread_t pt = pthread_from_mach_thread_np(threads[i]);
            if (pt != NULL) {
                memset(tname, 0, sizeof(tname));
                if (pthread_getname_np(pt, tname, sizeof(tname)) == 0 && tname[0] != '\0') {
                    for (size_t k = 0; k < sizeof(kFridaThreads) / sizeof(kFridaThreads[0]); ++k) {
                        sec_decode_cstr(kFridaThreads[k].bytes, kFridaThreads[k].len, 0x6Bu, pat, sizeof(pat));
                        int hit = sec_strcasestr_ascii(tname, pat);
                        aorus_sec_zero(pat, sizeof(pat));
                        if (hit) {
                            flags |= AORUS_ENV_FRIDA_THREAD;
                            break;
                        }
                    }
                }
            }
            mach_port_deallocate(mach_task_self(), threads[i]);
        }
        vm_deallocate(mach_task_self(), (vm_address_t)threads, thread_count * sizeof(thread_t));
    }
#endif
    if (flags != 0) {
        atomic_fetch_or(&g_fault_latch, flags << 8);
    }
    return flags;
}

/* -------------------------------------------------------------------------- */
/* ARM64 inline-hook prologue scanner + GOT fishhook + ObjC IMP verification  */
/* -------------------------------------------------------------------------- */

#if defined(__APPLE__) && (!defined(TARGET_OS_SIMULATOR) || !TARGET_OS_SIMULATOR)
static const void *sec_strip_ptr(const void *p) {
    if (!p) {
        return NULL;
    }
#if defined(__has_feature)
#if __has_feature(ptrauth_calls)
    p = ptrauth_strip((void *)p, ptrauth_key_function_pointer);
#endif
#endif
#if defined(__aarch64__)
    /* Strip upper 16 PAC/TBI tag bits even when compiled as plain arm64 */
    p = (const void *)((uintptr_t)p & (uintptr_t)0x0000FFFFFFFFFFFFULL);
#endif
    return p;
}

static const uint8_t kLcSwiftUI[] = {0x73, 0x79, 0x68, 0x84, 0xAD, 0xC6, 0xF9, 0x06, 0x06, 0x3C, 0x41, 0x32, 0xB4, 0xB2, 0xD0, 0xE4, 0x2F, 0x20, 0x44, 0x41, 0x71, 0x9A, 0xB0, 0xDC, 0xF6, 0x34, 0x35, 0x44, 0x6E, 0x9F, 0xA3, 0x98, 0x92, 0xF9, 0x08, 0x24, 0x4D, 0x66, 0x99, 0xA6, 0xA6, 0xDC, 0xBD}; /* /Frameworks/LiveContainerSwiftUI.framework/ */
static const uint8_t kLcSideStore[] = {0x73, 0x79, 0x68, 0x84, 0xAD, 0xC6, 0xF9, 0x06, 0x06, 0x3C, 0x41, 0x32, 0xAB, 0xB2, 0xC2, 0xE4, 0x3F, 0x3B, 0x45, 0x47, 0x75, 0xA0, 0xAB, 0xC9, 0xF4, 0x08, 0x30, 0x59, 0x26, 0x8D, 0x84, 0xB0, 0xD1, 0xFA, 0x0D, 0x2A, 0x52, 0x68, 0xC1}; /* /Frameworks/SideStoreSupport.framework/ */
static const uint8_t kLcTweakLoaderFw[] = {0x73, 0x79, 0x68, 0x84, 0xAD, 0xC6, 0xF9, 0x06, 0x06, 0x3C, 0x41, 0x32, 0xAC, 0xAC, 0xC3, 0xE0, 0x07, 0x03, 0x45, 0x54, 0x74, 0x96, 0xAC, 0x97, 0xE0, 0x1E, 0x2E, 0x44, 0x6A}; /* /Frameworks/TweakLoader.dylib */
static const uint8_t kLcTweakLoaderRel[] = {0x73, 0x6B, 0x6D, 0x80, 0xA1, 0xC8, 0xFD, 0x46, 0x20, 0x20, 0x57, 0x7C, 0x93, 0x97, 0xC9, 0xE0, 0x08, 0x2A, 0x58, 0x1B, 0x74, 0x8A, 0xB2, 0xD0, 0xE6}; /* /Tweaks/TweakLoader.dylib */

static const sec_enc_str kLcHostMarkers[] = {
    {kLcShared, sizeof(kLcShared)},
    {kLcSwiftUI, sizeof(kLcSwiftUI)},
    {kLcSideStore, sizeof(kLcSideStore)},
    {kLcTweakLoaderFw, sizeof(kLcTweakLoaderFw)},
    {kLcLiveProcess, sizeof(kLcLiveProcess)},
};

static int sec_is_livecontainer_host_image(const char *path) {
    if (!path || !sec_is_livecontainer_process()) {
        return 0;
    }
    char buf[64];
    for (size_t i = 0; i < sizeof(kLcHostMarkers) / sizeof(kLcHostMarkers[0]); ++i) {
        sec_decode_cstr(kLcHostMarkers[i].bytes, kLcHostMarkers[i].len, 0x6Bu, buf, sizeof(buf));
        int hit = (strstr(path, buf) != NULL);
        aorus_sec_zero(buf, sizeof(buf));
        if (hit) {
            return 1;
        }
    }
    sec_decode_cstr(kLcTweakLoaderRel, sizeof(kLcTweakLoaderRel), 0x6Bu, buf, sizeof(buf));
    size_t plen = strlen(path);
    size_t slen = strlen(buf);
    int tail_match = (plen >= slen && strcmp(path + (plen - slen), buf) == 0);
    aorus_sec_zero(buf, sizeof(buf));
    if (tail_match) {
        return 1;
    }
    char prefix[512];
    if (sec_get_livecontainer_bundle_prefix(prefix, sizeof(prefix))) {
        size_t bplen = strlen(prefix);
        int is_host_bin = (strncmp(path, prefix, bplen) == 0 && path[bplen] == '/' &&
                           strchr(path + bplen + 1, '/') == NULL);
        aorus_sec_zero(prefix, sizeof(prefix));
        if (is_host_bin) {
            return 1;
        }
    }
    return 0;
}

#if defined(__aarch64__)
static int sec_read_local_code(const void *source, void *destination, size_t length) {
    vm_size_t copied = 0;
    return vm_read_overwrite(mach_task_self(), (vm_address_t)(uintptr_t)source,
                            (vm_size_t)length, (vm_address_t)(uintptr_t)destination,
                            &copied) == KERN_SUCCESS && copied == length;
}

static int sec_target_is_external_hook(const void *target_raw) {
    const void *target = sec_strip_ptr(target_raw);
    if (!target) {
        return 0;
    }
    Dl_info dst_info;
    if (dladdr(target, &dst_info) == 0 || !dst_info.dli_fname) {
        return 1;
    }
    return (sec_is_system_path(dst_info.dli_fname) || sec_is_livecontainer_host_image(dst_info.dli_fname)) ? 0 : 1;
}
#endif

static int sec_is_arm64_trampoline(const void *fn_raw) {
#if defined(__aarch64__)
    if (!fn_raw) {
        return 0;
    }
    const void *fn = sec_strip_ptr(fn_raw);
    if (!fn) {
        return 0;
    }
    const uint8_t *code = fn;
    uint32_t i0;
    if (!sec_read_local_code(code, &i0, sizeof(i0))) {
        return 0;
    }

    /* BRK #imm (software breakpoint) */
    if ((i0 & 0xFFE0001Fu) == 0xD4200000u) {
        return 1;
    }
    /* LDR x16/x17, [pc, #imm19] ; BR x16/x17 (Frida / Substrate / ElleKit / Dobby)
     * Verify the branch target actually leaves Apple system libraries so legitimate
     * dyld shared-cache stubs/branch islands never false-positive. */
    const uint32_t literal_kind = i0 & 0xFF00001Fu;
    if (literal_kind == 0x58000010u || literal_kind == 0x58000011u) {
        uint32_t i1;
        if (!sec_read_local_code(code + sizeof(i0), &i1, sizeof(i1)) ||
            i1 != (literal_kind == 0x58000010u ? 0xD61F0200u : 0xD61F0220u)) {
            return 0;
        }
        int32_t imm19 = (int32_t)((i0 >> 5) & 0x7FFFFu);
        if (imm19 & 0x40000) {
            imm19 |= (int32_t)0xFFF80000u;
        }
        if (imm19 >= -4096 && imm19 <= 4096) {
            const void *target;
            const uintptr_t literal_address = (uintptr_t)fn + (uintptr_t)((intptr_t)imm19 * 4);
            if (!sec_read_local_code((const void *)literal_address, &target, sizeof(target))) {
                return 0;
            }
            return sec_target_is_external_hook(target);
        }
        return 0;
    }
    /* ADRP x16/x17, #page ; ADD x16/x17, x16/x17, #imm12 ; BR x16/x17
     * Apple's dyld shared cache uses this exact sequence for re-export branch islands;
     * only flag if the resolved destination leaves Apple system libraries. */
    const uint32_t page_kind = i0 & 0x9F00001Fu;
    if (page_kind == 0x90000010u || page_kind == 0x90000011u) {
        uint32_t tail[2];
        if (!sec_read_local_code(code + sizeof(i0), tail, sizeof(tail))) {
            return 0;
        }
        const uint32_t add = page_kind == 0x90000010u ? 0x91000210u : 0x91000231u;
        const uint32_t branch = page_kind == 0x90000010u ? 0xD61F0200u : 0xD61F0220u;
        if ((tail[0] & 0xFFC003FFu) != add || tail[1] != branch) {
            return 0;
        }
        uint32_t immlo = (i0 >> 29) & 0x3u;
        uint32_t immhi = (i0 >> 5) & 0x7FFFFu;
        int32_t imm21 = (int32_t)((immhi << 2) | immlo);
        if (imm21 & 0x100000) {
            imm21 |= (int32_t)0xFFE00000u;
        }
        uintptr_t page = ((uintptr_t)fn & ~(uintptr_t)0xFFFULL) + (uintptr_t)((intptr_t)imm21 * 4096);
        uintptr_t off12 = (uintptr_t)((tail[0] >> 10) & 0xFFFu);
        return sec_target_is_external_hook((const void *)(page + off12));
    }
    /* Unconditional immediate B #imm leaving the symbol's own library */
    if ((i0 & 0xFC000000u) == 0x14000000u) {
        int32_t imm26 = (int32_t)(i0 & 0x03FFFFFFu);
        if (imm26 & 0x02000000) {
            imm26 |= (int32_t)0xFC000000u;
        }
        const void *target = (const uint8_t *)fn + ((intptr_t)imm26 * 4);
        Dl_info src_info, dst_info;
        if (dladdr(fn, &src_info) != 0 && dladdr(target, &dst_info) != 0) {
            if (dst_info.dli_fname && !sec_is_system_path(dst_info.dli_fname) &&
                !sec_is_livecontainer_host_image(dst_info.dli_fname) &&
                src_info.dli_fbase != dst_info.dli_fbase) {
                return 1;
            }
        }
    }
#else
    (void)fn_raw;
#endif
    return 0;
}

/* Watched critical C symbol names (encoded with key 0x6B) */
static const uint8_t kSym0[] = {0x2C, 0x4B, 0x68, 0x84, 0xA3, 0xC6}; /* ptrace */
static const uint8_t kSym1[] = {0x2F, 0x46, 0x69, 0x86, 0xB4, 0xCF}; /* sysctl */
static const uint8_t kSym2[] = {0x38, 0x53, 0x7B, 0x81, 0xA4, 0xD1}; /* dladdr */
static const uint8_t kSym3[] = {0x0F, 0x5A, 0x79, 0xB1, 0xB2, 0xD6, 0xFD, 0x1D, 0x31, 0x21, 0x53, 0x71, 0x8D, 0xBA, 0xD2, 0xE4, 0x3B, 0x26, 0x5E, 0x5D, 0x55, 0x81, 0xAC, 0xD6, 0xF6}; /* SecTrustEvaluateWithError */
static const uint8_t kSym4[] = {0x0F, 0x5A, 0x79, 0xAC, 0xB4, 0xC6, 0xE3, 0x2A, 0x1B, 0x27, 0x4B, 0x50, 0x99, 0xAF, 0xC5, 0xE9, 0x05, 0x21, 0x4D}; /* SecItemCopyMatching */
static const uint8_t kSym5[] = {0x03, 0x5B, 0x63, 0x89, 0xA4, 0xFC, 0xE7, 0x04, 0x15, 0x30, 0x57, 0x42, 0x9B, 0xB4, 0xD3, 0xEF, 0x18}; /* _dyld_image_count */

static const sec_enc_str kWatchedSyms[] = {
    {kSym0, sizeof(kSym0)}, {kSym1, sizeof(kSym1)}, {kSym2, sizeof(kSym2)},
    {kSym3, sizeof(kSym3)}, {kSym4, sizeof(kSym4)}, {kSym5, sizeof(kSym5)},
};

static int sec_check_self_got_fishhook(void) {
    Dl_info self_info;
    if (dladdr((const void *)&aorus_sec_probe_hooks, &self_info) == 0 || !self_info.dli_fbase) {
        return 0;
    }
    const struct mach_header_64 *hdr = (const struct mach_header_64 *)self_info.dli_fbase;
    if (hdr->magic != MH_MAGIC_64) {
        return 0;
    }
    const void *main_base = (const void *)_dyld_get_image_header(0);

    intptr_t slide = 0;
    bool found_slide = false;
    uint32_t icount = _dyld_image_count();
    for (uint32_t i = 0; i < icount; ++i) {
        if ((const void *)_dyld_get_image_header(i) == self_info.dli_fbase) {
            slide = _dyld_get_image_vmaddr_slide(i);
            found_slide = true;
            break;
        }
    }
    if (!found_slide) {
        return 0;
    }

    const struct symtab_command *symtab = NULL;
    const struct dysymtab_command *dysymtab = NULL;
    const struct segment_command_64 *linkedit = NULL;
    const uint8_t *cursor = (const uint8_t *)(hdr + 1);
    for (uint32_t i = 0; i < hdr->ncmds; ++i) {
        const struct load_command *lc = (const struct load_command *)cursor;
        if (lc->cmdsize < sizeof(struct load_command)) {
            return 0;
        }
        if (lc->cmd == LC_SYMTAB) {
            symtab = (const struct symtab_command *)lc;
        } else if (lc->cmd == LC_DYSYMTAB) {
            dysymtab = (const struct dysymtab_command *)lc;
        } else if (lc->cmd == LC_SEGMENT_64) {
            const struct segment_command_64 *seg = (const struct segment_command_64 *)lc;
            if (strncmp(seg->segname, "__LINKEDIT", 16) == 0) {
                linkedit = seg;
            }
        }
        cursor += lc->cmdsize;
    }
    if (!symtab || !dysymtab || !linkedit || dysymtab->nindirectsyms == 0) {
        return 0;
    }

    uintptr_t linkedit_base = (uintptr_t)(linkedit->vmaddr + (uint64_t)slide - linkedit->fileoff);
    const struct nlist_64 *syms = (const struct nlist_64 *)(linkedit_base + symtab->symoff);
    const char *strtab = (const char *)(linkedit_base + symtab->stroff);
    const uint32_t *indirect_syms = (const uint32_t *)(linkedit_base + dysymtab->indirectsymoff);

    char sym_buf[40];
    cursor = (const uint8_t *)(hdr + 1);
    for (uint32_t i = 0; i < hdr->ncmds; ++i) {
        const struct load_command *lc = (const struct load_command *)cursor;
        if (lc->cmd == LC_SEGMENT_64) {
            const struct segment_command_64 *seg = (const struct segment_command_64 *)lc;
            const struct section_64 *sects = (const struct section_64 *)(seg + 1);
            for (uint32_t s = 0; s < seg->nsects; ++s) {
                uint32_t stype = sects[s].flags & SECTION_TYPE;
                if (stype != S_LAZY_SYMBOL_POINTERS && stype != S_NON_LAZY_SYMBOL_POINTERS) {
                    continue;
                }
                uint32_t count = (uint32_t)(sects[s].size / sizeof(void *));
                uint32_t idx_base = sects[s].reserved1;
                void **ptrs = (void **)(uintptr_t)(sects[s].addr + (uint64_t)slide);
                for (uint32_t k = 0; k < count; ++k) {
                    if (idx_base + k >= dysymtab->nindirectsyms) {
                        break;
                    }
                    uint32_t sym_idx = indirect_syms[idx_base + k];
                    if ((sym_idx & (INDIRECT_SYMBOL_LOCAL | INDIRECT_SYMBOL_ABS)) != 0 || sym_idx >= symtab->nsyms) {
                        continue;
                    }
                    uint32_t strx = syms[sym_idx].n_un.n_strx;
                    if (strx == 0 || strx >= symtab->strsize) {
                        continue;
                    }
                    const char *sname = strtab + strx;
                    if (sname[0] == '_') {
                        sname += 1;
                    }
                    size_t matched_idx = (size_t)-1;
                    for (size_t w = 0; w < sizeof(kWatchedSyms) / sizeof(kWatchedSyms[0]); ++w) {
                        sec_decode_cstr(kWatchedSyms[w].bytes, kWatchedSyms[w].len, 0x6Bu, sym_buf, sizeof(sym_buf));
                        int eq = (strcmp(sname, sym_buf) == 0);
                        aorus_sec_zero(sym_buf, sizeof(sym_buf));
                        if (eq) {
                            matched_idx = w;
                            break;
                        }
                    }
                    if (matched_idx == (size_t)-1) {
                        continue;
                    }
                    const void *target = sec_strip_ptr(ptrs[k]);
                    if (!target) {
                        continue;
                    }
                    Dl_info tinfo;
                    if (dladdr(target, &tinfo) == 0 || !tinfo.dli_fname) {
                        /* Unresolved lazy stub / dyld chained fixup sentinel — do not false-positive */
                        continue;
                    }
                    /* Allow Apple system shared cache, Developer tools, our own stub helper, or
                     * LiveContainer host-bundle rebinds of Keychain/dyld isolation symbols. */
                    bool lc_allowed = (matched_idx == 2 || matched_idx == 4 || matched_idx == 5) &&
                                      sec_is_livecontainer_host_image(tinfo.dli_fname);
                    if (!sec_is_system_path(tinfo.dli_fname) &&
                        !lc_allowed &&
                        tinfo.dli_fbase != self_info.dli_fbase &&
                        tinfo.dli_fbase != main_base) {
                        return 1;
                    }
                }
            }
        }
        cursor += lc->cmdsize;
    }
    return 0;
}
#endif

uint32_t aorus_sec_probe_hooks(void) {
    uint32_t flags = 0;
#if defined(__APPLE__) && (!defined(TARGET_OS_SIMULATOR) || !TARGET_OS_SIMULATOR)
    char sym_buf[40];
    for (size_t i = 0; i < sizeof(kWatchedSyms) / sizeof(kWatchedSyms[0]); ++i) {
        sec_decode_cstr(kWatchedSyms[i].bytes, kWatchedSyms[i].len, 0x6Bu, sym_buf, sizeof(sym_buf));
        void *addr = dlsym(RTLD_DEFAULT, sym_buf);
        aorus_sec_zero(sym_buf, sizeof(sym_buf));
        if (!addr) {
            continue;
        }
        if (i == 2 || i == 4 || i == 5) {
            Dl_info ainfo;
            if (dladdr(sec_strip_ptr(addr), &ainfo) != 0 && sec_is_livecontainer_host_image(ainfo.dli_fname)) {
                continue;
            }
        }
        if (sec_is_arm64_trampoline(addr)) {
            flags |= AORUS_HOOK_PROLOGUE;
            break;
        }
    }
    if (sec_check_self_got_fishhook()) {
        flags |= AORUS_HOOK_GOT;
    }
#endif
    if (flags != 0) {
        atomic_fetch_or(&g_fault_latch, flags << 4);
    }
    return flags;
}

int aorus_sec_verify_objc_imp_in_app(const char *class_name, const char *selector_name) {
#if defined(__APPLE__) && (!defined(TARGET_OS_SIMULATOR) || !TARGET_OS_SIMULATOR)
    if (!class_name || !selector_name) {
        return 1;
    }
    Class cls = objc_getClass(class_name);
    if (!cls) {
        return 1;
    }
    SEL sel = sel_registerName(selector_name);
    Method m = class_getInstanceMethod(cls, sel);
    if (!m) {
        return 1;
    }
    IMP imp = method_getImplementation(m);
    if (!imp) {
        atomic_fetch_or(&g_fault_latch, AORUS_HOOK_OBJC_IMP << 4);
        return 0;
    }
    const void *imp_ptr = sec_strip_ptr((const void *)imp);
    // Swift can emit a legitimate ObjC forwarding thunk. Its instructions are
    // covered by the image seal; here only verify where the runtime points.
    Dl_info imp_info, self_info;
    if (dladdr(imp_ptr, &imp_info) == 0 || dladdr((const void *)&aorus_sec_verify_objc_imp_in_app, &self_info) == 0) {
        atomic_fetch_or(&g_fault_latch, AORUS_HOOK_OBJC_IMP << 4);
        return 0;
    }
    const void *main_base = (const void *)_dyld_get_image_header(0);
    if (imp_info.dli_fbase != self_info.dli_fbase && imp_info.dli_fbase != main_base) {
        atomic_fetch_or(&g_fault_latch, AORUS_HOOK_OBJC_IMP << 4);
        return 0;
    }
    return 1;
#else
    (void)class_name;
    (void)selector_name;
    return 1;
#endif
}

/* -------------------------------------------------------------------------- */
/* Sealed Mach-O __TEXT,__text + LC_LOAD_DYLIB integrity verification         */
/* -------------------------------------------------------------------------- */

#if defined(__APPLE__) && (!defined(TARGET_OS_SIMULATOR) || !TARGET_OS_SIMULATOR)
static uint32_t sec_read_u32_le(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static void sec_meta_mask_digest(uint8_t tag_digit, uint32_t mask_seed, uint8_t out[32]) {
    uint8_t pre[12] = {'A', 'O', 'R', 'U', 'S', '_', 'M', tag_digit, 0, 0, 0, 0};
    pre[8]  = (uint8_t)(mask_seed & 0xFFu);
    pre[9]  = (uint8_t)((mask_seed >> 8) & 0xFFu);
    pre[10] = (uint8_t)((mask_seed >> 16) & 0xFFu);
    pre[11] = (uint8_t)((mask_seed >> 24) & 0xFFu);
    aorus_sec_sha256(pre, sizeof(pre), out);
    aorus_sec_zero(pre, sizeof(pre));
}
#endif

static int sec_slot_is_sealed_copy(uint8_t snap[128]) {
    for (size_t i = 0; i < 128; ++i) {
        snap[i] = g_aorus_meta_slot[i];
    }
    /* Compare against "AORSMTA2" without plaintext magic in __cstring */
    static const uint8_t kSealedEnc[8] = {
        'A' ^ 0x5Au, 'O' ^ 0x5Bu, 'R' ^ 0x5Cu, 'S' ^ 0x5Du,
        'M' ^ 0x5Eu, 'T' ^ 0x5Fu, 'A' ^ 0x60u, '2' ^ 0x61u
    };
    uint8_t diff = 0;
    for (size_t i = 0; i < 8; ++i) {
        diff |= (uint8_t)(snap[i] ^ (uint8_t)(kSealedEnc[i] ^ (uint8_t)(0x5Au + i)));
    }
    return diff == 0;
}

int aorus_sec_is_sealed(void) {
    uint8_t snap[128];
    int sealed = sec_slot_is_sealed_copy(snap);
    aorus_sec_zero(snap, sizeof(snap));
    return sealed;
}

#if defined(__APPLE__) && (!defined(TARGET_OS_SIMULATOR) || !TARGET_OS_SIMULATOR)
static int sec_hash_image_text(const struct mach_header_64 *hdr, uint8_t out[32]) {
    if (!hdr || hdr->magic != MH_MAGIC_64) {
        return 0;
    }
    const uint8_t *cursor = (const uint8_t *)(hdr + 1);
    for (uint32_t i = 0; i < hdr->ncmds; ++i) {
        const struct load_command *lc = (const struct load_command *)cursor;
        if (lc->cmdsize < sizeof(struct load_command)) {
            return 0;
        }
        if (lc->cmd == LC_SEGMENT_64) {
            const struct segment_command_64 *seg = (const struct segment_command_64 *)lc;
            if (strncmp(seg->segname, "__TEXT", 16) == 0) {
                const struct section_64 *sects = (const struct section_64 *)(seg + 1);
                for (uint32_t s = 0; s < seg->nsects; ++s) {
                    if (strncmp(sects[s].sectname, "__text", 16) == 0) {
                        if (sects[s].addr < seg->vmaddr || sects[s].size == 0) {
                            return 0;
                        }
                        const uint8_t *start = (const uint8_t *)hdr + (uintptr_t)(sects[s].addr - seg->vmaddr);
                        aorus_sec_sha256(start, (size_t)sects[s].size, out);
                        return 1;
                    }
                }
            }
        }
        cursor += lc->cmdsize;
    }
    return 0;
}

static int sec_cmp_cstr_ptr(const void *a, const void *b) {
    const char *sa = *(const char *const *)a;
    const char *sb = *(const char *const *)b;
    return strcmp(sa, sb);
}

static int sec_hash_image_dylibs(const struct mach_header_64 *hdr, uint8_t out[32]) {
    if (!hdr || hdr->magic != MH_MAGIC_64) {
        return 0;
    }
    const char *names[512];
    size_t count = 0;
    const uint8_t *cursor = (const uint8_t *)(hdr + 1);
    for (uint32_t i = 0; i < hdr->ncmds; ++i) {
        const struct load_command *lc = (const struct load_command *)cursor;
        if (lc->cmdsize < sizeof(struct load_command)) {
            return 0;
        }
        if (lc->cmd == LC_LOAD_DYLIB || lc->cmd == LC_LOAD_WEAK_DYLIB ||
            lc->cmd == LC_REEXPORT_DYLIB || lc->cmd == LC_LOAD_UPWARD_DYLIB) {
            const struct dylib_command *dc = (const struct dylib_command *)lc;
            uint32_t off = dc->dylib.name.offset;
            if (off < lc->cmdsize && count < 512) {
                names[count++] = (const char *)(cursor + off);
            }
        }
        cursor += lc->cmdsize;
    }
    if (count > 1) {
        qsort(names, count, sizeof(names[0]), sec_cmp_cstr_ptr);
    }
    sec_sha256_ctx ctx;
    sec_sha256_init(&ctx);
    const uint8_t nl = '\n';
    for (size_t i = 0; i < count; ++i) {
        sec_sha256_update(&ctx, (const uint8_t *)names[i], strlen(names[i]));
        sec_sha256_update(&ctx, &nl, 1);
    }
    sec_sha256_final(&ctx, out);
    return 1;
}

static int sec_is_aorus_main_executable(const struct mach_header_64 *main_hdr, const struct mach_header_64 *self_hdr) {
    if (!main_hdr || main_hdr->magic != MH_MAGIC_64) {
        return 0;
    }
    if (main_hdr == self_hdr) {
        return 1;
    }
    if (main_hdr->filetype != MH_EXECUTE) {
        return 0;
    }
    /* Encoded "/TelegramUIFramework" with key 0x6B */
    static const uint8_t kMainDylibSuffix[] = {
        0x73, 0x6B, 0x7F, 0x89, 0xA5, 0xC4, 0xFC, 0x08, 0x19, 0x02,
        0x7B, 0x5B, 0x8A, 0xBA, 0xCB, 0xE4, 0x1B, 0x20, 0x58, 0x5E
    };
    char suffix[32];
    sec_decode_cstr(kMainDylibSuffix, sizeof(kMainDylibSuffix), 0x6Bu, suffix, sizeof(suffix));
    size_t slen = strlen(suffix);
    int matched = 0;

    const uint8_t *cursor = (const uint8_t *)(main_hdr + 1);
    for (uint32_t i = 0; i < main_hdr->ncmds; ++i) {
        const struct load_command *lc = (const struct load_command *)cursor;
        if (lc->cmdsize < sizeof(struct load_command)) {
            break;
        }
        if (lc->cmd == LC_LOAD_DYLIB || lc->cmd == LC_LOAD_WEAK_DYLIB ||
            lc->cmd == LC_REEXPORT_DYLIB || lc->cmd == LC_LOAD_UPWARD_DYLIB) {
            const struct dylib_command *dc = (const struct dylib_command *)lc;
            uint32_t off = dc->dylib.name.offset;
            if (off < lc->cmdsize) {
                const char *dname = (const char *)(cursor + off);
                size_t dlen = strnlen(dname, lc->cmdsize - off);
                if (dlen >= slen && memcmp(dname + (dlen - slen), suffix, slen) == 0) {
                    matched = 1;
                    break;
                }
            }
        }
        cursor += lc->cmdsize;
    }
    aorus_sec_zero(suffix, sizeof(suffix));
    return matched;
}
#endif

uint32_t aorus_sec_verify_integrity(void) {
    uint8_t snap[128];
    int sealed = sec_slot_is_sealed_copy(snap);
    if (!sealed) {
        aorus_sec_zero(snap, sizeof(snap));
#if AORUS_SEC_REQUIRE_SEALED && (!defined(TARGET_OS_SIMULATOR) || !TARGET_OS_SIMULATOR)
        atomic_fetch_or(&g_fault_latch, AORUS_INT_META_CORRUPT << 12);
        return AORUS_INT_META_CORRUPT;
#else
        return 0;
#endif
    }

    uint32_t errs = 0;
    /* Authenticate metadata slot itself against per-build seed */
    uint8_t seed[32];
    sec_reconstruct_build_seed(seed);
    sec_sha256_ctx auth_ctx;
    sec_sha256_init(&auth_ctx);
    sec_sha256_update(&auth_ctx, snap, 112);
    sec_sha256_update(&auth_ctx, seed, 32);
    uint8_t auth_digest[32];
    sec_sha256_final(&auth_ctx, auth_digest);
    aorus_sec_zero(seed, sizeof(seed));

    if (!sec_ct_equal(auth_digest, snap + 112, 16)) {
        errs |= AORUS_INT_META_CORRUPT;
    }
    aorus_sec_zero(auth_digest, sizeof(auth_digest));

#if defined(__APPLE__) && (!defined(TARGET_OS_SIMULATOR) || !TARGET_OS_SIMULATOR)
    uint32_t sflags = sec_read_u32_le(snap + 8);
    uint32_t mask_seed = sec_read_u32_le(snap + 12);

    Dl_info self_info;
    const struct mach_header_64 *self_hdr = NULL;
    if (dladdr((const void *)&aorus_sec_verify_integrity, &self_info) != 0 && self_info.dli_fbase) {
        self_hdr = (const struct mach_header_64 *)self_info.dli_fbase;
    }

    uint8_t expected[32] = {0}, actual[32] = {0}, mask[32] = {0};

    if (sflags & 0x01u) {
        sec_meta_mask_digest('0', mask_seed, mask);
        for (size_t i = 0; i < 32; ++i) {
            expected[i] = (uint8_t)(snap[16 + i] ^ mask[i]);
        }
        if (!self_hdr || !sec_hash_image_text(self_hdr, actual) || !sec_ct_equal(expected, actual, 32)) {
            errs |= AORUS_INT_SELF_TEXT;
        }
    }

    if (sflags & 0x02u) {
        sec_meta_mask_digest('1', mask_seed, mask);
        for (size_t i = 0; i < 32; ++i) {
            expected[i] = (uint8_t)(snap[48 + i] ^ mask[i]);
        }
        if (!self_hdr || !sec_hash_image_dylibs(self_hdr, actual) || !sec_ct_equal(expected, actual, 32)) {
            errs |= AORUS_INT_SELF_DYLIB;
        }
    }

    if ((sflags & 0x04u) && !sec_is_livecontainer_process()) {
        const struct mach_header_64 *main_hdr = (const struct mach_header_64 *)_dyld_get_image_header(0);
        if (sec_is_aorus_main_executable(main_hdr, self_hdr)) {
            sec_meta_mask_digest('2', mask_seed, mask);
            for (size_t i = 0; i < 32; ++i) {
                expected[i] = (uint8_t)(snap[80 + i] ^ mask[i]);
            }
            if (!sec_hash_image_text(main_hdr, actual) || !sec_ct_equal(expected, actual, 32)) {
                errs |= AORUS_INT_MAIN_TEXT;
            }
        }
    }

    aorus_sec_zero(expected, sizeof(expected));
    aorus_sec_zero(actual, sizeof(actual));
    aorus_sec_zero(mask, sizeof(mask));
#endif

    aorus_sec_zero(snap, sizeof(snap));
    if (errs != 0) {
        atomic_fetch_or(&g_fault_latch, errs << 12);
    }
    return errs;
}

uint32_t aorus_sec_fault_latch(void) {
    return (uint32_t)atomic_load(&g_fault_latch);
}

void aorus_sec_latch_external(uint32_t bits) {
    if (bits != 0) {
        atomic_fetch_or(&g_fault_latch, bits);
    }
}

/* -------------------------------------------------------------------------- */
/* Distributed MBA + Control-Flow-Flattened Capability Evaluators (4 clones)  */
/* -------------------------------------------------------------------------- */

static inline uint64_t mba_add64(uint64_t x, uint64_t y) {
    return (x ^ y) + ((x & y) << 1);
}

static inline uint64_t mba_xor64(uint64_t x, uint64_t y) {
    return (x | y) - (x & y);
}

static uint64_t sec_cap_seed_key(void) {
    uint8_t seed[32];
    sec_reconstruct_build_seed(seed);
    uint64_t k = 0x517CC1B727220A95ULL;
    for (int i = 0; i < 4; ++i) {
        uint64_t w = 0;
        for (int b = 0; b < 8; ++b) {
            w |= ((uint64_t)seed[i * 8 + b]) << (b * 8);
        }
        k = mba_xor64(sec_rotl64(k, 13), mba_add64(w, 0x9E3779B97F4A7C15ULL * (uint64_t)(i + 1)));
    }
    aorus_sec_zero(seed, sizeof(seed));
    return k;
}

static uint64_t sec_cap_expected_clean(uint64_t challenge, uint32_t cap_id) {
    uint64_t k = sec_cap_seed_key();
    uint64_t x = mba_xor64(challenge, ((uint64_t)cap_id << 32) | (uint64_t)(cap_id ^ 0xA5C3917Eu));
    x = mba_add64(sec_rotl64(x, 19), k);
    x ^= (x >> 30);
    x *= 0xBF58476D1CE4E5B9ULL;
    x ^= (x >> 27);
    x *= 0x94D049BB133111EBULL;
    x ^= (x >> 31);
    return mba_xor64(x, sec_rotl64(k, 7));
}

static uint64_t sec_cap_eval_cff(uint64_t challenge, uint32_t cap_id, uint32_t caller_ok, uint32_t salt_state) {
    volatile uint32_t state = salt_state ^ 0x13572468u;
    uint64_t acc = 0;
    uint32_t fault = 0;
    uint64_t key = 0;

    while (state != (salt_state ^ 0xDEADBEEFu)) {
        uint32_t s = state ^ salt_state;
        switch (s) {
            case 0x13572468u:
                fault = (uint32_t)atomic_load(&g_fault_latch);
                if (atomic_load(&g_dyld_hit) != 0) {
                    fault |= (1u << 8);
                }
                state = salt_state ^ 0x24681357u;
                break;
            case 0x24681357u:
                key = sec_cap_seed_key();
                acc = mba_xor64(challenge, ((uint64_t)cap_id << 32) | (uint64_t)(cap_id ^ 0xA5C3917Eu));
                state = salt_state ^ 0x35792468u;
                break;
            case 0x35792468u:
                acc = mba_add64(sec_rotl64(acc, 19), key);
                acc ^= (acc >> 30);
                acc *= 0xBF58476D1CE4E5B9ULL;
                state = salt_state ^ 0x468A3579u;
                break;
            case 0x468A3579u:
                acc ^= (acc >> 27);
                acc *= 0x94D049BB133111EBULL;
                acc ^= (acc >> 31);
                acc = mba_xor64(acc, sec_rotl64(key, 7));
                /* Perturb token non-obviously if caller is disallowed or native latch tripped. */
                if (caller_ok == 0 || fault != 0) {
                    uint64_t poison = ((uint64_t)(fault | (caller_ok == 0 ? 0x80000000u : 0u)) * 0xD6E8FEB86659FD93ULL) | 1ULL;
                    acc = mba_xor64(acc, poison);
                }
                state = salt_state ^ 0xDEADBEEFu;
                break;
            default:
                acc ^= 0xCAFEBABE12345678ULL;
                state = salt_state ^ 0xDEADBEEFu;
                break;
        }
    }
    return acc;
}

__attribute__((noinline))
uint64_t aorus_sec_cap_k0(uint64_t challenge, uint32_t cap_id, uint32_t caller_ok) {
    return sec_cap_eval_cff(challenge, cap_id, caller_ok, 0x11A2B3C4u);
}

__attribute__((noinline))
uint64_t aorus_sec_cap_k1(uint64_t challenge, uint32_t cap_id, uint32_t caller_ok) {
    return sec_cap_eval_cff(challenge, cap_id, caller_ok, 0x22B3C4D5u);
}

__attribute__((noinline))
uint64_t aorus_sec_cap_k2(uint64_t challenge, uint32_t cap_id, uint32_t caller_ok) {
    return sec_cap_eval_cff(challenge, cap_id, caller_ok, 0x33C4D5E6u);
}

__attribute__((noinline))
uint64_t aorus_sec_cap_k3(uint64_t challenge, uint32_t cap_id, uint32_t caller_ok) {
    return sec_cap_eval_cff(challenge, cap_id, caller_ok, 0x44D5E6F7u);
}

__attribute__((noinline))
int aorus_sec_verify_cap(uint64_t challenge, uint32_t cap_id, uint64_t token) {
    uint64_t expected = sec_cap_expected_clean(challenge, cap_id);
    uint64_t diff = mba_xor64(expected, token);
    uint32_t fault = (uint32_t)atomic_load(&g_fault_latch);
    return (diff == 0ULL && fault == 0u) ? 1 : 0;
}
