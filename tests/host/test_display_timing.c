/* SPDX-License-Identifier: MIT */
/* Host unit tests for the pure logo timing helper. */
#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "display_timing.h"

static void test_targets(void)
{
    assert(logo_timing_target_frames(0) == 60);
    assert(logo_timing_target_frames(1) == 50);
}

static void test_poll_before_begin(void)
{
    LogoTiming t;

    memset(&t, 0, sizeof(t));
    assert(logo_timing_poll(&t, 0) == 0);
    assert(logo_timing_poll(&t, 100) == 0);
    assert(t.started == 0);
    assert(t.frames == 0);
}

static void test_same_vcnt_no_frames(void)
{
    LogoTiming t;

    logo_timing_begin(&t, 123, 0);
    assert(t.started == 1);
    assert(t.expired == 0);
    assert(t.frames == 0);
    assert(t.target_frames == 60);

    assert(logo_timing_poll(&t, 123) == 0);
    assert(t.frames == 0);
    assert(logo_timing_poll(&t, 123) == 0);
    assert(t.frames == 0);
}

static void test_one_wrap_increments(void)
{
    LogoTiming t;

    logo_timing_begin(&t, 100, 0);
    assert(logo_timing_poll(&t, 100) == 0);
    assert(t.frames == 0);

    /* VCNT went backwards: one field wrap. */
    assert(logo_timing_poll(&t, 5) == 0);
    assert(t.frames == 1);
    assert(t.last_vcnt == 5);
}

static void test_repeated_same_vcnt_no_double_count(void)
{
    LogoTiming t;

    logo_timing_begin(&t, 100, 0);
    assert(logo_timing_poll(&t, 5) == 0); /* wrap -> 1 */
    assert(t.frames == 1);
    assert(logo_timing_poll(&t, 5) == 0); /* same, no wrap */
    assert(t.frames == 1);
    assert(logo_timing_poll(&t, 5) == 0);
    assert(t.frames == 1);
}

static void test_expiry_exact_ntsc(void)
{
    LogoTiming t;
    uint32_t i;

    logo_timing_begin(&t, 200, 0);
    for (i = 1; i < 60; i++) {
        /* Each poll presents a VCNT lower than last_vcnt to count one wrap. */
        uint32_t v = 200 - i;
        assert(logo_timing_poll(&t, v) == 0);
        assert(t.frames == i);
    }
    assert(t.frames == 59);
    /* 60th wrap reaches the target. */
    assert(logo_timing_poll(&t, 200 - 60) == 1);
    assert(t.frames == 60);
}

static void test_expiry_exact_pal(void)
{
    LogoTiming t;
    uint32_t i;

    logo_timing_begin(&t, 200, 1);
    assert(t.target_frames == 50);
    for (i = 1; i < 50; i++) {
        uint32_t v = 200 - i;
        assert(logo_timing_poll(&t, v) == 0);
        assert(t.frames == i);
    }
    assert(t.frames == 49);
    /* 50th wrap reaches the target. */
    assert(logo_timing_poll(&t, 200 - 50) == 1);
    assert(t.frames == 50);
}

static void test_mark_expired_stops_poll(void)
{
    LogoTiming t;
    uint32_t i;

    logo_timing_begin(&t, 200, 0);
    for (i = 1; i <= 60; i++)
        (void)logo_timing_poll(&t, 200 - i);
    assert(t.frames >= 60);
    assert(logo_timing_poll(&t, 0) == 1);
    logo_timing_mark_expired(&t);
    assert(t.expired == 1);
    /* After expiry, poll is a no-op even if another wrap occurs. */
    assert(logo_timing_poll(&t, 200) == 0);
}

static void test_realistic_progression_wrap_only(void)
{
    LogoTiming t;

    logo_timing_begin(&t, 200, 0);
    assert(logo_timing_poll(&t, 210) == 0);
    assert(t.frames == 0);
    assert(logo_timing_poll(&t, 250) == 0);
    assert(t.frames == 0);
    assert(logo_timing_poll(&t, 260) == 0);
    assert(t.frames == 0);
    /* Wrap: VCNT restarted from a lower value. */
    assert(logo_timing_poll(&t, 5) == 0);
    assert(t.frames == 1);
    /* No wrap: VCNT is increasing within the next field. */
    assert(logo_timing_poll(&t, 100) == 0);
    assert(t.frames == 1);
    /* Second wrap. */
    assert(logo_timing_poll(&t, 2) == 0);
    assert(t.frames == 2);
}

static void test_rebegin_after_expiry(void)
{
    LogoTiming t;
    uint32_t i;

    logo_timing_begin(&t, 200, 0);
    for (i = 1; i <= 60; i++)
        (void)logo_timing_poll(&t, 200 - i);
    assert(t.frames >= 60);
    logo_timing_mark_expired(&t);
    assert(t.expired == 1);

    /* Re-begin (PAL this time): state resets and counting starts fresh. */
    logo_timing_begin(&t, 100, 1);
    assert(t.frames == 0);
    assert(t.expired == 0);
    assert(t.started == 1);
    assert(t.target_frames == 50);

    assert(logo_timing_poll(&t, 100) == 0);
    assert(t.frames == 0);
    assert(logo_timing_poll(&t, 50) == 0);
    assert(t.frames == 1);
}

static void test_rebegin_midcount_resets(void)
{
    LogoTiming t;
    uint32_t i;

    logo_timing_begin(&t, 200, 0);
    for (i = 1; i <= 30; i++)
        (void)logo_timing_poll(&t, 200 - i);
    assert(t.frames == 30);

    /* Re-begin with a different timing target resets the counter. */
    logo_timing_begin(&t, 50, 1);
    assert(t.frames == 0);
    assert(t.expired == 0);
    assert(t.started == 1);
    assert(t.target_frames == 50);
}

static void test_natural_expiry_poll_contract(void)
{
    LogoTiming t;
    uint32_t i;

    logo_timing_begin(&t, 200, 0);
    for (i = 1; i < 60; i++) {
        assert(logo_timing_poll(&t, 200 - i) == 0);
    }
    /* 60th wrap: reached, returns 1 but not marked expired by the header. */
    assert(logo_timing_poll(&t, 200 - 60) == 1);
    assert(t.frames == 60);
    assert(t.expired == 0);

    /* Further wrap poll: still returns 1 and frame count advances (raw header
     * contract; the display layer marks expired after blanking). */
    assert(logo_timing_poll(&t, 200 - 61) == 1);
    assert(t.frames == 61);
    assert(t.expired == 0);
}

static void test_wrap_from_max(void)
{
    LogoTiming t;

    logo_timing_begin(&t, 0x7FFu, 0);
    assert(logo_timing_poll(&t, 0x7FFu) == 0);
    assert(t.frames == 0);
    assert(logo_timing_poll(&t, 0) == 0);
    assert(t.frames == 1);
}

int main(void)
{
    test_targets();
    test_poll_before_begin();
    test_same_vcnt_no_frames();
    test_one_wrap_increments();
    test_repeated_same_vcnt_no_double_count();
    test_expiry_exact_ntsc();
    test_expiry_exact_pal();
    test_mark_expired_stops_poll();
    test_realistic_progression_wrap_only();
    test_rebegin_after_expiry();
    test_rebegin_midcount_resets();
    test_natural_expiry_poll_contract();
    test_wrap_from_max();
    printf("ok\n");
    return 0;
}
