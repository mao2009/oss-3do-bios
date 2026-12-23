/* SPDX-License-Identifier: MIT */
/* Host unit tests for the pure disc-format parsers. */
#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "disc_parse.h"

static void put_be32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v >> 24);
    p[1] = (uint8_t)(v >> 16);
    p[2] = (uint8_t)(v >> 8);
    p[3] = (uint8_t)v;
}

static void test_label(void)
{
    uint8_t sec[2048];

    memset(sec, 0, sizeof(sec));
    sec[0] = 1;
    memset(sec + 1, 0x5A, 5);
    assert(disc_label_valid(sec) == 1);

    sec[0] = 0;
    assert(disc_label_valid(sec) == 0);
    sec[0] = 1;
    sec[3] = 0x59;
    assert(disc_label_valid(sec) == 0);
    sec[3] = 0x5A;
    assert(disc_label_valid(sec) == 1);
}

static void test_romtags(void)
{
    uint8_t sec[2048];
    RomTag tags[8];
    int n;

    memset(sec, 0, sizeof(sec));
    sec[0] = 0x0F;
    sec[1] = 0x07;
    sec[2] = 24;
    sec[3] = 225;
    put_be32(sec + 8, 5);
    put_be32(sec + 12, 115520);
    /* Terminator is all zero, already present. */
    n = romtag_parse(sec, tags, 8);
    assert(n == 1);
    assert(tags[0].subsystem == 0x0F);
    assert(tags[0].type == 0x07);
    assert(tags[0].version == 24 && tags[0].revision == 225);
    assert(tags[0].offset == 5 && tags[0].size == 115520);

    /* Exact capacity: one entry and then the terminator, max_tags 1. */
    n = romtag_parse(sec, tags, 1);
    assert(n == 1);

    /* A full sector with no terminator is an error. */
    memset(sec, 1, sizeof(sec));
    n = romtag_parse(sec, tags, 8);
    assert(n == -1);

    /* Empty table. */
    memset(sec, 0, sizeof(sec));
    n = romtag_parse(sec, tags, 8);
    assert(n == 0);

    /* Exact capacity: one entry followed by the terminator, max_tags 1. */
    sec[0] = 0x0F;
    put_be32(sec + 8, 3);
    n = romtag_parse(sec, tags, 1);
    assert(n == 1);
    assert(tags[0].offset == 3);

    /* Capacity exceeded: two entries, max_tags 1. */
    sec[32] = 0x0F;
    n = romtag_parse(sec, tags, 1);
    assert(n == -1);

    /* No terminator: all 64 entries present, max_tags 8. */
    memset(sec, 1, sizeof(sec));
    n = romtag_parse(sec, tags, 8);
    assert(n == -1);
}

static void test_range(void)
{
    /* Known media: track 1 starts at block 10, last block 100. */
    assert(disc_range_valid(10, 1, 10, 100) == 1);   /* track start */
    assert(disc_range_valid(10, 91, 10, 100) == 1);  /* last == end */
    assert(disc_range_valid(100, 1, 10, 100) == 1);  /* end block */
    assert(disc_range_valid(9, 1, 10, 100) == 0);    /* below track start */
    assert(disc_range_valid(101, 1, 10, 100) == 0);  /* end + 1 */
    assert(disc_range_valid(10, 92, 10, 100) == 0);  /* last == end + 1 */
    assert(disc_range_valid(10, 0, 10, 100) == 0);   /* count 0 */
    assert(disc_range_valid(10, 1, 10, 0) == 0);     /* unknown end */
    assert(disc_range_valid(10, 1, 10, 1) == 0);     /* first past end */

    /* Block 0 is addressable when the track starts there. */
    assert(disc_range_valid(0, 1, 0, 100) == 1);
    assert(disc_range_valid(0, 101, 0, 100) == 1);
    assert(disc_range_valid(0, 102, 0, 100) == 0);

    /* first + count - 1 wrapping the address space is rejected. */
    assert(disc_range_valid(0xFFFFFFFFu, 1, 0, 0xFFFFFFFFu) == 1);
    assert(disc_range_valid(0xFFFFFFFFu, 2, 0, 0xFFFFFFFFu) == 0);
    assert(disc_range_valid(0xFFFFFF00u, 0x101, 0, 0xFFFFFFFFu) == 0);
}

int main(void)
{
    test_label();
    test_romtags();
    test_range();
    printf("disc_parse tests: PASS\n");
    return 0;
}
