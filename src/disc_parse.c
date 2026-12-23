/* SPDX-License-Identifier: MIT */
#include "disc_parse.h"
#include "util.h"

int disc_label_valid(const uint8_t *sector)
{
    int i;

    if (sector[0] != 1)
        return 0;
    for (i = 1; i <= 5; i++)
        if (sector[i] != 0x5A)
            return 0;
    return 1;
}

int romtag_parse(const uint8_t *sector, RomTag *tags, uint32_t max_tags)
{
    uint32_t i, n = 0;

    for (i = 0; i + ROMTAG_ENTRY_BYTES <= 2048u && n < max_tags; i += ROMTAG_ENTRY_BYTES) {
        const uint8_t *e = sector + i;
        if (e[0] == 0)
            return (int)n;
        tags[n].subsystem = e[0];
        tags[n].type = e[1];
        tags[n].version = e[2];
        tags[n].revision = e[3];
        tags[n].flags = e[4];
        tags[n].type_specific = e[5];
        tags[n].offset = be32(e + 8);
        tags[n].size = be32(e + 12);
        n++;
    }
    /* Either the sector is full or max_tags was reached without a zero
     * subsystem entry. */
    return -1;
}
