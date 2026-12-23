/* SPDX-License-Identifier: MIT */
#include "log.h"
#include "hw.h"

/* The log is an ASCII stream with a length word at LOG_ADDR. */
static uint32_t log_len;

void log_reset(void)
{
    log_len = 0;
    REG32(LOG_ADDR) = 0;
}

void log_char(char c)
{
    if (log_len + 1 >= LOG_CAPACITY)
        return;
    REG8(LOG_ADDR + 4 + log_len) = (uint8_t)c;
    log_len++;
    REG32(LOG_ADDR) = log_len;
    /* Debug character channel understood by the emulators. */
    REG32(MADAM_KPRINT) = (uint8_t)c;
}

void log_str(const char *s)
{
    while (*s)
        log_char(*s++);
}

void log_hex(uint32_t v)
{
    static const char digits[] = "0123456789abcdef";
    int shift;
    log_str("0x");
    for (shift = 28; shift >= 0; shift -= 4)
        log_char(digits[(v >> shift) & 0xF]);
}

void log_dec(uint32_t v)
{
    /* Powers of ten table: avoids 64-bit multiply helpers (UMULL) that the
     * ARM60 does not implement. */
    static const uint32_t pow10[10] = {
        1000000000u, 100000000u, 10000000u, 1000000u, 100000u,
        10000u, 1000u, 100u, 10u, 1u,
    };
    int started = 0;
    int i;

    for (i = 0; i < 10; i++) {
        uint32_t d = 0;
        while (v >= pow10[i]) {
            v -= pow10[i];
            d++;
        }
        if (d || started || i == 9) {
            log_char((char)('0' + d));
            started = 1;
        }
    }
}

void log_kv(const char *key, uint32_t value)
{
    log_str(key);
    log_str("=");
    log_dec(value);
    log_str("\n");
}

void log_kvhex(const char *key, uint32_t value)
{
    log_str(key);
    log_str("=");
    log_hex(value);
    log_str("\n");
}
