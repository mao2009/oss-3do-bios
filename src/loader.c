/* SPDX-License-Identifier: MIT */
#include "loader.h"
#include "xbus.h"
#include "hw.h"
#include "log.h"
#include "util.h"

#define LOADER_MIN_DEST 0x00010000u
#define COMPONENT_PRELUDE 8u
#define MAX_RECORDS LOADER_MAX_COMPONENTS

static int overlaps(uint32_t a, uint32_t alen, uint32_t b, uint32_t blen)
{
    uint32_t aend = a + alen;
    uint32_t bend = b + blen;
    return a < bend && b < aend;
}

/* n + add without wrapping.  Returns 0 and stores the sum, or -1 on
 * overflow (nothing is stored). */
static int checked_add(uint32_t n, uint32_t add, uint32_t *out)
{
    if (n > 0xFFFFFFFFu - add)
        return -1;
    *out = n + add;
    return 0;
}

/* Sector range [first, first+count) inside a disc with `last` as its final
 * addressable block (inclusive).  An unknown end (0) is rejected: not
 * knowing the media size is not a licence to read anywhere (R-34). */
static int loader_disc_range_ok(uint32_t first, uint32_t count, uint32_t last)
{
    uint32_t end;

    if (last == 0 || count == 0)
        return 0;
    if (checked_add(first, count, &end) != 0)
        return 0;
    return first <= last && end - 1 <= last;
}

int component_load(uint32_t table_block, const RomTag *tag, uint32_t dram_size,
                   uint32_t disc_last, LoadSet *set, uint32_t *first_dest)
{
    uint32_t rounded, nblocks, i, off, declared;
    uint32_t staging_cap;
    uint32_t plan_dest[MAX_RECORDS], plan_len[MAX_RECORDS];
    uint32_t plan_src[MAX_RECORDS], plan_count = 0;

    /* The accumulated LoadSet is caller-owned state: reject an already
     * invalid count before touching anything. */
    if (set->count > LOADER_MAX_COMPONENTS) {
        log_str("load: invalid LoadSet count\n");
        return -1;
    }
    if (tag->size == 0) {
        log_str("load: zero size\n");
        return -1;
    }
    if (dram_size <= STAGING_ADDR + LOADER_STACK_RESERVE) {
        log_str("load: DRAM too small for staging\n");
        return -1;
    }
    staging_cap = dram_size - LOADER_STACK_RESERVE - STAGING_ADDR;
    if (tag->size > staging_cap) {
        log_str("load: size beyond staging\n");
        return -1;
    }
    rounded = (tag->size + DISC_BLOCK_SIZE - 1) & ~(DISC_BLOCK_SIZE - 1);
    if (rounded < tag->size || rounded > staging_cap) {
        log_str("load: rounded size beyond staging\n");
        return -1;
    }
    nblocks = rounded / DISC_BLOCK_SIZE;

    /* The staging window must not overlap an already loaded component. */
    for (i = 0; i < set->count; i++) {
        if (overlaps(STAGING_ADDR, rounded, set->ranges[i].dest,
                     set->ranges[i].size)) {
            log_str("load: staging overlaps a loaded component\n");
            return -1;
        }
    }

    {
        uint32_t first;
        if (checked_add(table_block, tag->offset, &first) != 0 ||
            !loader_disc_range_ok(first, nblocks, disc_last)) {
            log_str("load: component outside the disc\n");
            return -1;
        }
        for (i = 0; i < nblocks; i++) {
            int r = xbus_read_block(first + i,
                                    (void *)(uintptr_t)(STAGING_ADDR + i * DISC_BLOCK_SIZE));
            if (r != 0) {
                log_str("load: sector read failed ");
                log_hex(first + i);
                log_str(" err ");
                log_hex((uint32_t)-r);
                log_str("\n");
                return -1;
            }
        }
    }

    declared = be32((void *)(uintptr_t)(STAGING_ADDR + 4));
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

    /* Pass 1: validate every record and build the copy plan. */
    off = COMPONENT_PRELUDE;
    for (;;) {
        uint32_t dest, len;

        if (off + 8 > declared) {
            log_str("load: unterminated record list\n");
            return -1;
        }
        dest = be32((void *)(uintptr_t)(STAGING_ADDR + off));
        len = be32((void *)(uintptr_t)(STAGING_ADDR + off + 4));
        if (dest == 0)
            break;

        if (len < 128 || (dest & 3) || (len & 3)) {
            log_str("load: bad record header\n");
            return -1;
        }
        if (dest < LOADER_MIN_DEST)
            return -1;
        if (dest + len < dest || dest + len > dram_size - LOADER_STACK_RESERVE) {
            log_str("load: record outside usable DRAM\n");
            return -1;
        }
        if (off + 8 + len < off + 8 || off + 8 + len > declared) {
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
        for (i = 0; i < plan_count; i++) {
            if (overlaps(dest, len, plan_dest[i], plan_len[i])) {
                log_str("load: record overlaps another record\n");
                return -1;
            }
        }
        if (plan_count >= MAX_RECORDS) {
            log_str("load: too many components\n");
            return -1;
        }
        plan_dest[plan_count] = dest;
        plan_len[plan_count] = len;
        plan_src[plan_count] = off + 8;
        plan_count++;
        off += 8 + len;
    }

    if (plan_count == 0) {
        log_str("load: empty record list\n");
        return -1;
    }
    /* Existing components plus this plan must fit the fixed ranges array.
     * Checked before pass 2 writes anything. */
    if (plan_count > LOADER_MAX_COMPONENTS - set->count) {
        log_str("load: too many components (cumulative)\n");
        return -1;
    }

    /* Pass 2: apply the plan; nothing above can fail. */
    *first_dest = plan_dest[0];
    for (i = 0; i < plan_count; i++) {
        mem_copy((void *)(uintptr_t)plan_dest[i], (void *)(uintptr_t)(STAGING_ADDR + plan_src[i]),
                 plan_len[i]);
        set->ranges[set->count].dest = plan_dest[i];
        set->ranges[set->count].size = plan_len[i];
        set->count++;
        log_str("load: record dest=");
        log_hex(plan_dest[i]);
        log_str(" len=");
        log_hex(plan_len[i]);
        log_str("\n");
    }
    return 0;
}

void loader_clear_gaps(LoadSet *set, uint32_t dram_size)
{
    uint32_t limit = dram_size - LOADER_STACK_RESERVE;
    uint32_t i, j;

    /* Sort the ranges into ascending address order in place.  The recorded
     * order is therefore not preserved; later users of the set
     * (loader_validate_kernel) must be order-independent. */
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
            mem_set((void *)(uintptr_t)end, 0, next - end);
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
    const uint8_t *h = (const uint8_t *)(uintptr_t)kernel;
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
    /* AIF header: the first four words are the decompressor entry.  The
     * format allows branches, but a non-compressed image may use NOPs or
     * zero there, so only clearly foreign words are rejected.  The one
     * commercial kernel checked uses branches, which is not treated as a
     * requirement for every AIF. */
    {
        int branch = 0;
        for (i = 0; i < 4; i++) {
            uint32_t w = be32(h + i * 4);
            if (w != 0 && w != 0xE1A00000u &&
                (w & 0x0E000000u) != 0x0A000000u) {
                log_str("kernel: unexpected AIF header word\n");
                return -1;
            }
            if ((w & 0x0E000000u) == 0x0A000000u && (w >> 28) != 0xFu)
                branch = 1;
        }
        /* At least one real (conditional) branch must start the image;
         * NOPs and zeros fill the remaining words. */
        if (!branch) {
            log_str("kernel: no AIF entry branch\n");
            return -1;
        }
    }
    if (h[0x10] != 0xEF || h[0x11] != 0x00 || h[0x12] != 0x00 ||
        h[0x13] != 0x11) {
        log_str("kernel: no AIF header\n");
        return -1;
    }
    /* AIF image sizes (RO, RW, ZI) must not overflow the usable DRAM.  The
     * sizes describe the decompressed image, so they are not compared with
     * the loaded record length. */
    {
        uint32_t ro = be32(h + 0x14);
        uint32_t rw = be32(h + 0x18);
        uint32_t zi = be32(h + 0x1C);
        uint32_t end;
        if (ro < 0x100 || (ro & 3u) || (rw & 3u) || (zi & 3u)) {
            log_str("kernel: bad AIF image sizes\n");
            return -1;
        }
        uint32_t total;
        if (checked_add(kernel, ro, &end) != 0 ||
            checked_add(end, rw, &end) != 0 ||
            checked_add(end, zi, &end) != 0 ||
            end > dram_size - LOADER_STACK_RESERVE) {
            log_str("kernel: image size outside DRAM\n");
            return -1;
        }
        total = end - kernel;
        /* The decompressed image must not land on another component
         * (misc, earlier records) or on the staging window.  The kernel's
         * own loaded range is excluded: in-place expansion is legitimate. */
        for (i = 0; i < set->count; i++) {
            if (kernel >= set->ranges[i].dest &&
                kernel < set->ranges[i].dest + set->ranges[i].size)
                continue;
            if (overlaps(kernel, total, set->ranges[i].dest,
                         set->ranges[i].size)) {
                log_str("kernel: image overlaps another component\n");
                return -1;
            }
        }
        if (overlaps(kernel, total, STAGING_ADDR,
                     dram_size - LOADER_STACK_RESERVE - STAGING_ADDR)) {
            log_str("kernel: image overlaps staging\n");
            return -1;
        }
    }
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
