/* SPDX-License-Identifier: MIT */
/* Host tests for the DIPIR latch decoder and the DIPIR latch decoder.
 *
 * Both are pure functions shared by the firmware (src/xbus.c, src/main.c and
 * the reset entry in src/start.S) and this test, so no MMIO model is needed.
 */
#include <stdio.h>
#include <stdlib.h>

#include "dipir.h"

#define CHECK(cond)                                                          \
    do {                                                                     \
        if (!(cond)) {                                                       \
            fprintf(stderr, "dipir test FAILED at %s:%d: %s\n", __FILE__,    \
                    __LINE__, #cond);                                        \
            exit(1);                                                         \
        }                                                                    \
    } while (0)

static void test_decode_empty(void)
{
    struct dipir_latches latches;

    dipir_decode(0, 0, &latches);
    CHECK(latches.current_count == 0);
    CHECK(latches.before_reset_count == 0);
    CHECK(!dipir_current_pending(0, 0));
    CHECK(!dipir_media_activity(0, 0));
}

static void test_decode_each_field(void)
{
    struct dipir_latches latches;

    /* DIPIR1 low field: CURRENT for device 0x12. */
    dipir_decode(DIPIR_CURRENT | 0x12u, 0, &latches);
    CHECK(latches.current_count == 1);
    CHECK(latches.current_device[0] == 0x12);
    CHECK(dipir_current_pending(DIPIR_CURRENT | 0x12u, 0));

    /* DIPIR1 high field: BEFORE_RESET for device 0x34. */
    dipir_decode((DIPIR_BEFORE_RESET | 0x34u) << 16, 0, &latches);
    CHECK(latches.current_count == 0);
    CHECK(latches.before_reset_count == 1);
    CHECK(latches.before_reset_device[0] == 0x34);
    CHECK(!dipir_current_pending((DIPIR_BEFORE_RESET | 0x34u) << 16, 0));
    CHECK(dipir_media_activity((DIPIR_BEFORE_RESET | 0x34u) << 16, 0));

    /* DIPIR2 high field: CURRENT for device 0x56. */
    dipir_decode(0, (DIPIR_CURRENT | 0x56u) << 16, &latches);
    CHECK(latches.current_count == 1);
    CHECK(latches.current_device[0] == 0x56);
    CHECK(dipir_current_pending(0, (DIPIR_CURRENT | 0x56u) << 16));

    /* Both registers, two devices: the hardware records each device once. */
    dipir_decode(DIPIR_CURRENT | 0x01u,
                 (DIPIR_CURRENT | 0x02u) << 16, &latches);
    CHECK(latches.current_count == 2);
    CHECK(latches.current_device[0] == 0x01);
    CHECK(latches.current_device[1] == 0x02);
}

static void test_decode_reuse_is_deterministic(void)
{
    struct dipir_latches latches;

    /* First decode: two CURRENT devices. */
    dipir_decode(DIPIR_CURRENT | 0x11u,
                 (DIPIR_CURRENT | 0x22u) << 16, &latches);
    CHECK(latches.current_count == 2);
    CHECK(latches.current_device[0] == 0x11);
    CHECK(latches.current_device[1] == 0x22);

    /* Second decode: one CURRENT device.  The stale 0x22 must not remain. */
    dipir_decode(DIPIR_CURRENT | 0x33u, 0, &latches);
    CHECK(latches.current_count == 1);
    CHECK(latches.current_device[0] == 0x33);
    CHECK(latches.current_device[1] == 0);

    /* Empty field with device bits only: neither CURRENT nor BEFORE_RESET. */
    dipir_decode(0x0005u, 0, &latches);
    CHECK(latches.field[0].device == 5);
    CHECK(latches.field[0].current == 0);
    CHECK(latches.field[0].before_reset == 0);
    CHECK(latches.current_count == 0);
    CHECK(latches.before_reset_count == 0);
    CHECK(!dipir_current_pending(0x0005u, 0));
    CHECK(!dipir_media_activity(0x0005u, 0));
}

int main(void)
{
    test_decode_empty();
    test_decode_each_field();
    test_decode_reuse_is_deterministic();
    puts("test_dipir: ok");
    return 0;
}
