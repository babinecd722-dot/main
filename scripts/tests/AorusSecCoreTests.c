#if !defined(__APPLE__) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif
#include "AorusSecCore.h"

#include <arpa/inet.h>
#include <assert.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

static void hex_encode(const uint8_t *buf, size_t len, char *out) {
    static const char *hex = "0123456789abcdef";
    for (size_t i = 0; i < len; ++i) {
        out[i * 2] = hex[buf[i] >> 4];
        out[i * 2 + 1] = hex[buf[i] & 0x0F];
    }
    out[len * 2] = '\0';
}

static void test_sha256(void) {
    uint8_t digest[32];
    char hex[65];

    /* SHA256("") */
    aorus_sec_sha256((const uint8_t *)"", 0, digest);
    hex_encode(digest, 32, hex);
    assert(strcmp(hex, "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855") == 0);

    /* SHA256("abc") */
    aorus_sec_sha256((const uint8_t *)"abc", 3, digest);
    hex_encode(digest, 32, hex);
    assert(strcmp(hex, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad") == 0);

    /* Multi-block (>64 bytes) */
    const char *long_msg = "abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopqabcdbcdecdefdefgefghfghighijhijk";
    aorus_sec_sha256((const uint8_t *)long_msg, strlen(long_msg), digest);
    hex_encode(digest, 32, hex);
    assert(strlen(hex) == 64);
}

static void test_zero_and_blob(void) {
    uint8_t secret[48];
    for (size_t i = 0; i < sizeof(secret); ++i) {
        secret[i] = (uint8_t)(0xA0u + (i & 0x3Fu));
    }
    aorus_sec_zero(secret, sizeof(secret));
    for (size_t i = 0; i < sizeof(secret); ++i) {
        assert(secret[i] == 0);
    }

    /* Decode is involutive (XOR with deterministic CTR keystream) */
    const char *plain = "https://license.aorusgram.com/v1/heartbeat?check=1";
    size_t n = strlen(plain);
    uint8_t enc[128] = {0};
    uint8_t dec[128] = {0};
    uint64_t nonce = 0x1122334455667788ULL;
    aorus_sec_decode_blob((const uint8_t *)plain, n, nonce, enc);
    assert(memcmp(enc, plain, n) != 0);
    aorus_sec_decode_blob(enc, n, nonce, dec);
    assert(memcmp(dec, plain, n) == 0);

    /* Different nonce yields different ciphertext */
    uint8_t enc2[128] = {0};
    aorus_sec_decode_blob((const uint8_t *)plain, n, nonce ^ 1ULL, enc2);
    assert(memcmp(enc, enc2, n) != 0);
}

static void test_fs_and_port(void) {
    assert(aorus_sec_raw_exists("/tmp") == 1);
    assert(aorus_sec_raw_exists("/nonexistent_aorus_path_987654321") == 0);
    assert(aorus_sec_raw_is_symlink("/nonexistent_aorus_path_987654321") == 0);

    /* Bind an ephemeral loopback listener, verify probe detects open port, then closed port */
    int srv = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    assert(srv >= 0);
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = 0;
    assert(bind(srv, (struct sockaddr *)&addr, sizeof(addr)) == 0);
    assert(listen(srv, 4) == 0);
    socklen_t alen = sizeof(addr);
    assert(getsockname(srv, (struct sockaddr *)&addr, &alen) == 0);
    uint16_t port = ntohs(addr.sin_port);

    assert(aorus_sec_probe_loopback_port(port, 200) == 1);
    close(srv);
    /* Closed port should return 0 quickly */
    assert(aorus_sec_probe_loopback_port(port, 100) == 0);
}

static void test_capabilities_and_latch(void) {
    /* Verify unsealed dev build reports 0 integrity errors and is_sealed == 0 */
    assert(aorus_sec_is_sealed() == 0);
    assert(aorus_sec_verify_integrity() == 0);

    /* Clean capability tokens across all 4 cloned evaluators */
    uint64_t ch = 0xDEADBEEFCAFE1234ULL;
    uint64_t t0 = aorus_sec_cap_k0(ch, 1, 1);
    uint64_t t1 = aorus_sec_cap_k1(ch, 1, 1);
    uint64_t t2 = aorus_sec_cap_k2(ch, 1, 1);
    uint64_t t3 = aorus_sec_cap_k3(ch, 1, 1);
    assert(t0 == t1 && t1 == t2 && t2 == t3);
    assert(aorus_sec_verify_cap(ch, 1, t0) == 1);
    assert(aorus_sec_verify_cap(ch, 2, t0) == 0);
    assert(aorus_sec_verify_cap(ch ^ 1ULL, 1, t0) == 0);

    /* caller_ok == 0 must perturb token so verification fails */
    uint64_t bad = aorus_sec_cap_k0(ch, 1, 0);
    assert(bad != t0);
    assert(aorus_sec_verify_cap(ch, 1, bad) == 0);

    /* Once external fault is latched, even caller_ok == 1 fails verification */
    aorus_sec_latch_external(0x00010000u);
    assert(aorus_sec_fault_latch() != 0);
    uint64_t poisoned = aorus_sec_cap_k1(ch, 1, 1);
    assert(poisoned != t0);
    assert(aorus_sec_verify_cap(ch, 1, poisoned) == 0);
    assert(aorus_sec_verify_cap(ch, 1, t0) == 0);
}

int main(void) {
    test_sha256();
    test_zero_and_blob();
    test_capabilities_and_latch();
    /* Run port test last since open loopback port intentionally sets fault latch */
    test_fs_and_port();
    printf("AorusSecCoreTests: ALL PASSED\n");
    return 0;
}
