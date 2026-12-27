/* SPDX-License-Identifier: MIT */
/* Host tests for the component loader: the cumulative LoadSet bound
 * (R-30), the AIF expansion-conflict checks (R-41) and the AIF header
 * validation (R-38/R-46).
 *
 * The loader runs against absolute DRAM addresses, so the test maps a fake
 * DRAM window at the real addresses and provides a sector-read stub backed
 * by an in-memory disc image.
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>

#include "loader.h"
#include "hw.h"
#include "xbus.h"

#define DRAM_SIZE  0x00200000u
#define MAP_BASE   0x00010000u
#define MAP_LEN    (DRAM_SIZE - MAP_BASE)
#define DISC_BYTES (4u * 1024u * 1024u)
#define TABLE_BLK  1000u
#define REC_LEN    128u
#define DISC_LAST  0x00080000u

static uint8_t *disc_image;

/* ---- stubs for the firmware-side dependencies ------------------------- */

int xbus_read_block(uint32_t block, void *dst)
{
    uint32_t off = block * DISC_BLOCK_SIZE;
    if (off > DISC_BYTES - DISC_BLOCK_SIZE)
        return -1;
    memcpy(dst, disc_image + off, DISC_BLOCK_SIZE);
    return 0;
}

/* Stub: logo polling is a no-op in this host test. */
void display_logo_poll(void) {}


void log_str(const char *s) { (void)s; }
void log_hex(uint32_t v) { (void)v; }
void log_char(char c) { (void)c; }
void log_dec(uint32_t v) { (void)v; }
void log_reset(void) {}
void log_kv(const char *k, uint32_t v) { (void)k; (void)v; }
void log_kvhex(const char *k, uint32_t v) { (void)k; (void)v; }

uint32_t udivmod32(uint32_t n, uint32_t d, uint32_t *rem)
{
    /* Same contract as the boot ROM assembly for a zero divisor. */
    if (d == 0) {
        if (rem)
            *rem = n;
        return 0;
    }
    *rem = n % d;
    return n / d;
}

/* ---- helpers --------------------------------------------------------- */

static void put_be32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v >> 24);
    p[1] = (uint8_t)(v >> 16);
    p[2] = (uint8_t)(v >> 8);
    p[3] = (uint8_t)v;
}

/* Build a component with `nrec` records at table block + offset 0.
 * Record i lands at 0x40000 + i * 0x4000 so that records from different
 * components never overlap.  Returns the RomTag. */
static RomTag make_component(uint32_t base_dest, uint32_t nrec)
{
    RomTag tag;
    uint8_t *sec;
    uint32_t declared, off, i;

    memset(&tag, 0, sizeof(tag));
    tag.type = 0x10;
    tag.offset = 0;
    tag.size = 2048;

    sec = disc_image + TABLE_BLK * DISC_BLOCK_SIZE;
    memset(sec, 0, DISC_BLOCK_SIZE);
    declared = 8 + nrec * (8 + REC_LEN) + 8;
    put_be32(sec + 4, declared);
    off = 8;
    for (i = 0; i < nrec; i++) {
        put_be32(sec + off, base_dest + i * 0x4000u);
        put_be32(sec + off + 4, REC_LEN);
        off += 8 + REC_LEN;
    }
    put_be32(sec + off, 0);
    put_be32(sec + off + 4, 0);
    return tag;
}

static void reset_dram(void)
{
    memset((void *)(uintptr_t)MAP_BASE, 0xAA, MAP_LEN);
}

static int all_pattern(uint32_t addr, uint32_t len, uint8_t pat)
{
    const uint8_t *p = (const uint8_t *)(uintptr_t)addr;
    uint32_t i;
    for (i = 0; i < len; i++)
        if (p[i] != pat)
            return 0;
    return 1;
}

static void check(int cond, const char *what)
{
    if (!cond) {
        fprintf(stderr, "loader test FAILED: %s\n", what);
        exit(1);
    }
}

/* ---- tests ----------------------------------------------------------- */

static void test_below_limit(void)
{
    LoadSet set;
    RomTag tag = make_component(0x40000u, 1);
    uint32_t first = 0;

    memset(&set, 0, sizeof(set));
    set.count = LOADER_MAX_COMPONENTS - 1;
    reset_dram();
    check(component_load(TABLE_BLK, &tag, DRAM_SIZE, DISC_LAST, &set, &first) == 0,
          "below limit loads");
    check(set.count == LOADER_MAX_COMPONENTS, "count reaches the limit");
    check(first == 0x40000u, "first destination");
}

static void test_exact_limit(void)
{
    LoadSet set;
    RomTag tag = make_component(0x40000u, 2);
    uint32_t first = 0;

    memset(&set, 0, sizeof(set));
    set.count = LOADER_MAX_COMPONENTS - 2;
    reset_dram();
    check(component_load(TABLE_BLK, &tag, DRAM_SIZE, DISC_LAST, &set, &first) == 0,
          "exactly at the limit loads");
    check(set.count == LOADER_MAX_COMPONENTS, "count is exactly the limit");
}

static void test_over_limit(void)
{
    LoadSet set, before;
    RomTag tag = make_component(0x40000u, 1);
    uint32_t first = 0;

    memset(&set, 0, sizeof(set));
    set.count = LOADER_MAX_COMPONENTS;
    before = set;
    reset_dram();
    check(component_load(TABLE_BLK, &tag, DRAM_SIZE, DISC_LAST, &set, &first) == -1,
          "one over the limit is rejected");
    check(memcmp(&set, &before, sizeof(set)) == 0, "LoadSet unchanged");
    check(all_pattern(0x40000u, REC_LEN, 0xAA), "destination unchanged");
    check(first == 0, "first destination untouched");
}

static void test_invalid_count(void)
{
    LoadSet set, before;
    RomTag tag = make_component(0x40000u, 1);
    uint32_t first = 0;

    memset(&set, 0, sizeof(set));
    set.count = LOADER_MAX_COMPONENTS + 1;
    before = set;
    reset_dram();
    check(component_load(TABLE_BLK, &tag, DRAM_SIZE, DISC_LAST, &set, &first) == -1,
          "invalid existing count is rejected");
    check(memcmp(&set, &before, sizeof(set)) == 0, "LoadSet unchanged");
    check(all_pattern(0x40000u, REC_LEN, 0xAA), "destination unchanged");

    /* A count that is merely huge must not be trusted either. */
    set.count = 0xFFFFFFFFu;
    check(component_load(TABLE_BLK, &tag, DRAM_SIZE, DISC_LAST, &set, &first) == -1,
          "huge existing count is rejected");
}

static void test_cumulative_misc_os(void)
{
    LoadSet set;
    RomTag misc = make_component(0x40000u, 4);
    RomTag os, os2;
    uint32_t first = 0;

    memset(&set, 0, sizeof(set));
    reset_dram();
    check(component_load(TABLE_BLK, &misc, DRAM_SIZE, DISC_LAST, &set, &first) == 0,
          "misc loads");
    check(set.count == 4, "misc count");

    os = make_component(0x80000u, 4);
    check(component_load(TABLE_BLK, &os, DRAM_SIZE, DISC_LAST, &set, &first) == 0,
          "os fills the remaining capacity");
    check(set.count == LOADER_MAX_COMPONENTS, "misc + os is exactly full");

    /* misc 4 + os 5 would overflow the ranges array. */
    os2 = make_component(0x80000u, 5);
    set.count = 4;
    reset_dram();
    check(component_load(TABLE_BLK, &os2, DRAM_SIZE, DISC_LAST, &set, &first) == -1,
          "misc + os over the limit is rejected");
    check(set.count == 4, "count unchanged after the rejected plan");
    check(all_pattern(0x80000u, REC_LEN, 0xAA), "os destination unchanged");
}

static void test_disc_range(void)
{
    LoadSet set;
    RomTag tag = make_component(0x40000u, 1);
    uint32_t first = 0;

    memset(&set, 0, sizeof(set));
    reset_dram();
    /* One sector read at TABLE_BLK needs TABLE_BLK <= last. */
    check(component_load(TABLE_BLK, &tag, DRAM_SIZE, TABLE_BLK, &set,
                          &first) == 0, "in-range read with known end");
    set.count = 0;
    reset_dram();
    check(component_load(TABLE_BLK, &tag, DRAM_SIZE, TABLE_BLK - 1, &set,
                          &first) == -1, "out-of-range read with known end");
    check(set.count == 0, "no component recorded on disc range failure");

    /* Unknown media end is rejected, not treated as unbounded. */
    check(component_load(TABLE_BLK, &tag, DRAM_SIZE, 0, &set, &first) == -1,
          "unknown disc end is rejected");
    check(set.count == 0, "no component recorded with unknown disc end");

    /* first + count - 1 wrapping is rejected before any read.  The tag is
     * 640 blocks (the whole staging capacity) at the top of the address
     * space, so the final block wraps. */
    tag.size = 0x140000u;
    check(component_load(0xFFFFFD81u, &tag, DRAM_SIZE, 0xFFFFFFFFu, &set,
                          &first) == -1, "wrapping sector range rejected");
    check(set.count == 0, "no component recorded on a wrapping range");
}

static void put_branch(uint8_t *h, uint32_t i)
{
    put_be32(h + i * 4, 0xEA000000u);
}

/* A synthetic AIF + 3DO header accepted by loader_validate_kernel, with one
 * mutation per rejection check. */
static void test_kernel_aif(void)
{
    const uint32_t k = 0x20000u;
    uint8_t *h = (uint8_t *)(uintptr_t)k;
    LoadSet set;
    uint32_t i;

    memset(&set, 0, sizeof(set));
    set.count = 1;
    set.ranges[0].dest = k;
    set.ranges[0].size = 0x400;

    memset(h, 0, 0x400);
    for (i = 0; i < 4; i++)
        put_branch(h, i);
    put_be32(h + 0x10, 0xEF000011u);
    put_be32(h + 0x14, 0x200u); /* RO */
    put_be32(h + 0x18, 0x100u); /* RW */
    put_be32(h + 0x1C, 0x100u); /* ZI */
    h[0x94] = 23;
    memcpy(h + 0xC0, "Test", 4);

    check(loader_validate_kernel(k, &set, DRAM_SIZE) == 0,
          "valid AIF kernel accepted");

    /* An empty kernel name at +0xC0 is permitted; it is not used for boot. */
    memset(h + 0xC0, 0, 32);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == 0,
          "empty AIF kernel name accepted");
    memcpy(h + 0xC0, "Test", 4);

    /* Characterization: the 32-byte AIF name is not used for boot. */
    memset(h + 0xC0, 'A', 32);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == 0,
          "max-length non-NUL-terminated AIF kernel name accepted");
    for (i = 0; i < 32; i++)
        h[0xC0 + i] = (uint8_t)(0x80u + i);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == 0,
          "non-ASCII AIF kernel name accepted");
    memset(h + 0xC0, 'X', 32);
    h[0xC0] = 0;
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == 0,
          "first-byte-zero AIF kernel name accepted");
    memset(h + 0xC0, 0, 32);
    memcpy(h + 0xC0, "Test", 4);

    put_be32(h + 4, 0x10000000u);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "non-branch AIF word rejected");
    put_branch(h, 1);

    put_be32(h + 0x10, 0xEF000012u);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "missing SWI OS_Exit rejected");
    put_be32(h + 0x10, 0xEF000011u);

    put_be32(h + 0x14, 0x80u);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "RO smaller than the headers rejected");
    put_be32(h + 0x14, 0x200u);

    put_be32(h + 0x14, 0xFFFFFFF0u);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "overflowing RO rejected");
    put_be32(h + 0x14, 0x200u);

    put_be32(h + 0x1C, 0xFFFFFFF0u);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "overflowing ZI rejected");
    put_be32(h + 0x1C, 0x100u);

    /* NOP and zero are allowed in the AIF header words (R-46). */
    put_be32(h + 0, 0xE1A00000u);
    put_be32(h + 4, 0);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == 0,
          "NOP/zero AIF header words accepted");
    put_branch(h, 0);
    put_branch(h, 1);

    /* A branch with the reserved NV condition (0xF) is not a valid ARMv3
     * branch, even though bits 27:25 look like a branch. */
    put_be32(h + 8, 0xFB000000u);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "NV-condition AIF branch rejected");
    put_branch(h, 2);

    /* Normal conditional branches (BNE, BEQ) remain accepted. */
    put_be32(h + 0, 0x1A000000u);
    put_be32(h + 4, 0x0A000000u);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == 0,
          "conditional AIF branches accepted");
    put_branch(h, 0);
    put_branch(h, 1);

    /* At least one real branch is still required: NOPs and zeros alone
     * are not an entry point. */
    put_be32(h + 0, 0xE1A00000u);
    put_be32(h + 4, 0);
    put_be32(h + 8, 0xE1A00000u);
    put_be32(h + 12, 0);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "AIF without any branch rejected");
    for (i = 0; i < 4; i++)
        put_branch(h, i);

    /* A foreign word is still rejected. */
    put_be32(h + 8, 0xFFFFFFFFu);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "foreign AIF header word rejected");
    put_branch(h, 2);

    /* The decompressed image must not overlap another component (R-41).
     * The kernel's own range is smaller than the expansion, so the second
     * range is disjoint from it but inside the expanded image. */
    set.ranges[0].size = 0x200;
    set.count = 2;
    set.ranges[1].dest = 0x20300;
    set.ranges[1].size = 0x100;
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "expanded image overlapping another component rejected");
    set.count = 1;

    /* In-place expansion over the kernel's own loaded range is accepted. */
    set.ranges[0].size = 0x400;
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == 0,
          "in-place expansion accepted");

    /* Expansion reaching the staging window is rejected. */
    set.ranges[0].dest = 0x90000u;
    set.ranges[0].size = 0x1000;
    {
        uint8_t *h2 = (uint8_t *)(uintptr_t)0x90000u;
        memset(h2, 0, 0x1000);
        for (i = 0; i < 4; i++)
            put_branch(h2, i);
        put_be32(h2 + 0x10, 0xEF000011u);
        put_be32(h2 + 0x14, 0x20000u);
        h2[0x94] = 23;
        memcpy(h2 + 0xC0, "Test", 4);
        check(loader_validate_kernel(0x90000u, &set, DRAM_SIZE) == -1,
              "expansion into staging rejected");
    }
    set.ranges[0].dest = k;
    set.ranges[0].size = 0x400;

    /* Not covered by any loaded component. */
    set.ranges[0].size = 0x80;
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "kernel outside the loaded components rejected");
}

/* RO/RW/ZI expansion boundaries and malformed LoadSet inputs. */
static void test_kernel_expansion(void)
{
    const uint32_t k = 0x20000u;
    const uint32_t usable = DRAM_SIZE - LOADER_STACK_RESERVE;
    uint8_t *h = (uint8_t *)(uintptr_t)k;
    LoadSet set;
    uint32_t i;

    memset(h, 0, 0x400);
    for (i = 0; i < 4; i++)
        put_branch(h, i);
    put_be32(h + 0x10, 0xEF000011u);
    put_be32(h + 0x14, 0x200u);
    put_be32(h + 0x18, 0);
    put_be32(h + 0x1C, 0x100u);
    h[0x94] = 23;
    memcpy(h + 0xC0, "Test", 4);

    memset(&set, 0, sizeof(set));
    set.count = 1;
    set.ranges[0].dest = k;
    set.ranges[0].size = 0x400;

    /* RW overflow is rejected just like RO and ZI. */
    put_be32(h + 0x18, 0xFFFFFFF0u);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "overflowing RW rejected");
    put_be32(h + 0x18, 0);

    /* An image ending exactly at the staging window is accepted; four
     * bytes more is rejected. */
    put_be32(h + 0x1C, 0x80000u - 0x200u);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == 0,
          "image ending exactly at staging accepted");
    put_be32(h + 0x1C, 0x80000u - 0x200u + 4u);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "image one block past staging rejected");

    /* An image crossing into the stack reserve is rejected. */
    put_be32(h + 0x1C, 0);
    put_be32(h + 0x18, usable + 4u - k - 0x200u);
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "image into the stack reserve rejected");
    put_be32(h + 0x18, 0);
    put_be32(h + 0x1C, 0x100u);

    /* A kernel in the resident page is not a valid address. */
    check(loader_validate_kernel(0x1000u, &set, DRAM_SIZE) == -1,
          "kernel in the resident page rejected");

    /* Malformed LoadSets are rejected before indexing: too many ranges,
     * a range wrapping the address space, a range in the resident page
     * and overlapping ranges. */
    set.count = LOADER_MAX_COMPONENTS + 1;
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "oversized LoadSet rejected");

    set.count = 1;
    set.ranges[0].dest = usable - 0x1000u;
    set.ranges[0].size = 0x2000u;
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "wrapping LoadSet range rejected");

    set.ranges[0].dest = 0x200u;
    set.ranges[0].size = 0x1000u;
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "resident LoadSet range rejected");

    set.count = 2;
    set.ranges[0].dest = k;
    set.ranges[0].size = 0x400;
    set.ranges[1].dest = k + 0x200u;
    set.ranges[1].size = 0x100u;
    check(loader_validate_kernel(k, &set, DRAM_SIZE) == -1,
          "overlapping LoadSet ranges rejected");
}

/* Gap clearing stays inside usable DRAM and tolerates a malformed set. */
static void test_clear_gaps(void)
{
    const uint32_t limit = DRAM_SIZE - LOADER_STACK_RESERVE;
    LoadSet set;

    memset(&set, 0, sizeof(set));
    set.count = 2;
    set.ranges[0].dest = 0x60000u;
    set.ranges[0].size = 0x1000u;
    set.ranges[1].dest = 0x40000u;
    set.ranges[1].size = 0x1000u;

    memset((void *)(uintptr_t)0x40000u, 0xAA, 0x30000);
    loader_clear_gaps(&set, DRAM_SIZE);
    check(set.ranges[0].dest == 0x40000u, "ranges sorted ascending");
    check(all_pattern(0x40000u, 0x1000u, 0xAA), "first range untouched");
    check(all_pattern(0x41000u, 0x1F000u, 0x00), "gap cleared");
    check(all_pattern(0x60000u, 0x1000u, 0xAA), "second range untouched");

    /* The reserved exception stacks above the usable limit stay intact. */
    memset((void *)(uintptr_t)(limit - 0x1000u), 0xAA, 0x2000);
    set.count = 2;
    set.ranges[0].dest = limit - 0x2000u;
    set.ranges[0].size = 0x1000u;
    set.ranges[1].dest = limit;
    set.ranges[1].size = 0;
    loader_clear_gaps(&set, DRAM_SIZE);
    check(all_pattern(limit - 0x1000u, 0x1000u, 0x00), "gap up to limit cleared");
    check(all_pattern(limit, 0x1000u, 0xAA), "stack reserve untouched");

    /* A malformed set is ignored instead of writing out of bounds. */
    memset((void *)(uintptr_t)0x40000u, 0xAA, 0x1000);
    set.count = LOADER_MAX_COMPONENTS + 1;
    loader_clear_gaps(&set, DRAM_SIZE);
    set.count = 1;
    set.ranges[0].dest = 0x40000u;
    set.ranges[0].size = 0xFFFFFFF0u;
    loader_clear_gaps(&set, DRAM_SIZE);
    check(all_pattern(0x40000u, 0x1000u, 0xAA), "invalid set leaves memory alone");
}

int main(void)
{
    void *p;

    disc_image = calloc(1, DISC_BYTES);
    if (!disc_image) {
        fprintf(stderr, "out of memory\n");
        return 1;
    }
    p = mmap((void *)(uintptr_t)MAP_BASE, MAP_LEN, PROT_READ | PROT_WRITE,
             MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0);
    if (p != (void *)(uintptr_t)MAP_BASE) {
        perror("mmap fake DRAM");
        return 1;
    }

    test_below_limit();
    test_exact_limit();
    test_over_limit();
    test_invalid_count();
    test_cumulative_misc_os();
    test_disc_range();
    test_kernel_aif();
    test_kernel_expansion();
    test_clear_gaps();

    printf("loader tests: PASS\n");
    return 0;
}
