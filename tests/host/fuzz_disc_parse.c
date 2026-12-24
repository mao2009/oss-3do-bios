/* SPDX-License-Identifier: MIT */
/* Deterministic fuzz smoke test for the disc-format parsers.
 * Run it under ASan/UBSan (make test-sanitize). */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "disc_parse.h"

static uint32_t rng_state = 0x12345678u;

static uint32_t rnd(void)
{
    rng_state ^= rng_state << 13;
    rng_state ^= rng_state >> 17;
    rng_state ^= rng_state << 5;
    return rng_state;
}

int main(void)
{
    uint8_t sector[2048];
    RomTag tags[64];
    int i;

    for (i = 0; i < 200000; i++) {
        uint32_t j;
        int n;
        /* Mix of random bytes, structured prefixes and edge values. */
        for (j = 0; j < sizeof(sector); j++)
            sector[j] = (uint8_t)rnd();
        if (i & 1)
            sector[0] = 1, sector[1] = 0x5A;
        (void)disc_label_valid(sector);
        n = romtag_parse(sector, tags, (uint32_t)(rnd() % 65));
        if (n < -1 || n > 64) {
            printf("bad count %d\n", n);
            return 1;
        }
        if (n == 0) {
            memset(sector, 0, sizeof(sector));
            if (romtag_parse(sector, tags, 4) != 0)
                return 1;
        }
    }
    printf("fuzz smoke: PASS\n");
    return 0;
}
