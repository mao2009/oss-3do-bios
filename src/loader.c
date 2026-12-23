/* SPDX-License-Identifier: MIT */
#include "loader.h"
#include "xbus.h"
#include "hw.h"
#include "log.h"
#include "util.h"

#define LOADER_MIN_DEST 0x00010000u
#define COMPONENT_PRELUDE 8u
#define MAX_RECORD 0x1000000u /* sanity cap before the dram bounds check */

static int overlaps(uint32_t a, uint32_t alen, uint32_t b, uint32_t blen)
{
    uint32_t aend = a + alen;
    uint32_t bend = b + blen;
    return a < bend && b < aend;
}

int component_load(uint32_t first_block, const RomTag *tag, uint32_t dram_size,
                   LoadSet *set, uint32_t *first_dest)
{
    uint32_t rounded, nblocks, i, off, declared;

    if (tag->size == 0) {
        log_str("load: zero size\n");
        return -1;
    }
    if (tag->size > dram_size - STAGING_ADDR) {
        log_str("load: size beyond staging\n");
        return -1;
    }
    rounded = (tag->size + DISC_BLOCK_SIZE - 1) & ~(DISC_BLOCK_SIZE - 1);
    if (rounded > dram_size - STAGING_ADDR) {
        log_str("load: rounded size beyond staging\n");
        return -1;
    }
    nblocks = rounded / DISC_BLOCK_SIZE;

    for (i = 0; i < nblocks; i++) {
        int r = xbus_read_block(first_block + 1 + tag->offset + i,
                                (void *)(STAGING_ADDR + i * DISC_BLOCK_SIZE));
        if (r != 0) {
            log_str("load: sector read failed ");
            log_hex(first_block + 1 + tag->offset + i);
            log_str(" err ");
            log_hex((uint32_t)-r);
            log_str("\n");
            return -1;
        }
    }

    declared = be32((void *)(STAGING_ADDR + 4));
    log_str("load: tag ");
    log_hex(tag->type);
    log_str(" declared=");
    log_hex(declared);
    log_str(" size=");
    log_hex(tag->size);
    log_str("\n");
    if (declared < COMPONENT_PRELUDE || declared > tag->size) {
        log_str("load: bad component length\n");
        return -1;
    }

    off = COMPONENT_PRELUDE;
    *first_dest = 0;
    for (;;) {
        uint32_t dest, len;

        if (off + 8 > declared) {
            log_str("load: unterminated record list\n");
            return -1;
        }
        dest = be32((void *)(STAGING_ADDR + off));
        len = be32((void *)(STAGING_ADDR + off + 4));
        if (dest == 0)
            break;

        if (len < 128 || len > MAX_RECORD || (dest & 3) || (len & 3)) {
            log_str("load: bad record header\n");
            return -1;
        }
        if (dest < LOADER_MIN_DEST || dest + len < dest ||
            dest + len > dram_size - LOADER_STACK_RESERVE) {
            log_str("load: record outside DRAM\n");
            return -1;
        }
        if (off + 8 + len > declared) {
            log_str("load: record beyond component\n");
            return -1;
        }
        if (overlaps(dest, len, STAGING_ADDR, rounded)) {
            log_str("load: record overlaps staging\n");
            return -1;
        }
        for (i = 0; i < set->count; i++) {
            if (overlaps(dest, len, set->ranges[i].dest, set->ranges[i].size)) {
                log_str("load: record overlaps earlier component\n");
                return -1;
            }
        }
        if (set->count >= LOADER_MAX_COMPONENTS) {
            log_str("load: too many components\n");
            return -1;
        }

        mem_copy((void *)dest, (void *)(STAGING_ADDR + off + 8), len);
        set->ranges[set->count].dest = dest;
        set->ranges[set->count].size = len;
        set->count++;
        if (*first_dest == 0)
            *first_dest = dest;

        log_str("load: record dest=");
        log_hex(dest);
        log_str(" len=");
        log_hex(len);
        log_str("\n");

        off += 8 + len;
    }

    if (*first_dest == 0) {
        log_str("load: empty record list\n");
        return -1;
    }
    return 0;
}

void loader_clear_gaps(LoadSet *set, uint32_t dram_size)
{
    uint32_t limit = dram_size - LOADER_STACK_RESERVE;
    uint32_t i, j;

    /* Ascending address order, without changing the recorded order. */
    for (i = 0; i + 1 < set->count; i++) {
        for (j = 0; j + 1 < set->count - i; j++) {
            if (set->ranges[j].dest > set->ranges[j + 1].dest) {
                LoadedRange t = set->ranges[j];
                set->ranges[j] = set->ranges[j + 1];
                set->ranges[j + 1] = t;
            }
        }
    }
    for (i = 0; i + 1 < set->count; i++) {
        uint32_t end = set->ranges[i].dest + set->ranges[i].size;
        uint32_t next = set->ranges[i + 1].dest;
        if (next > limit)
            next = limit;
        if (next > end) {
            mem_set((void *)end, 0, next - end);
            log_str("load: cleared gap ");
            log_hex(end);
            log_str("..");
            log_hex(next);
            log_str("\n");
        }
    }
}

int loader_validate_kernel(uint32_t kernel, const LoadSet *set,
                           uint32_t dram_size)
{
    const uint8_t *h = (const uint8_t *)kernel;
    uint32_t i, covered = 0;

    if (kernel < LOADER_MIN_DEST || (kernel & 3u) || kernel >= dram_size) {
        log_str("kernel: bad address\n");
        return -1;
    }
    for (i = 0; i < set->count; i++) {
        if (kernel >= set->ranges[i].dest &&
            kernel + 0x100u <= set->ranges[i].dest + set->ranges[i].size)
            covered = 1;
    }
    if (!covered) {
        log_str("kernel: not inside a loaded component\n");
        return -1;
    }
    /* AIF header: four branch/zero words, then SWI OS_Exit. */
    if (h[0x10] != 0xEF || h[0x11] != 0x00 || h[0x12] != 0x00 ||
        h[0x13] != 0x11) {
        log_str("kernel: no AIF header\n");
        return -1;
    }
    /* 3DO header follows the 128-byte AIF header: version, revision, name. */
    if (kernel + 0x80u + 0x40u > dram_size) {
        log_str("kernel: truncated 3DO header\n");
        return -1;
    }
    if (h[0x94] == 0) {
        log_str("kernel: invalid major version\n");
        return -1;
    }
    {
        const uint8_t *name = h + 0xC0;
        uint32_t n = 0;
        while (n < 32 && name[n] >= 0x20 && name[n] < 0x7F)
            n++;
        if (n == 0) {
            log_str("kernel: missing name\n");
            return -1;
        }
    }
    log_str("kernel: header valid\n");
    return 0;
}
