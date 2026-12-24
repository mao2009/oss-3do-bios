/* SPDX-License-Identifier: MIT */
#include "dipir.h"

static void decode_field(uint32_t raw, struct dipir_field *out)
{
    out->current = (raw & DIPIR_CURRENT) != 0;
    out->before_reset = (raw & DIPIR_BEFORE_RESET) != 0;
    out->device = (uint8_t)(raw & DIPIR_DEVICE_MASK);
}

void dipir_decode(uint32_t dipir1, uint32_t dipir2, struct dipir_latches *out)
{
    uint32_t raw[4];
    uint32_t i;

    raw[0] = dipir1 & 0xFFFFu;
    raw[1] = (dipir1 >> 16) & 0xFFFFu;
    raw[2] = dipir2 & 0xFFFFu;
    raw[3] = (dipir2 >> 16) & 0xFFFFu;

    out->current_count = 0;
    out->before_reset_count = 0;
    /* Deterministic reuse: clear the device-id arrays so a previously decoded
     * (larger) result cannot leak into a smaller one.  Only `count` entries
     * are valid, but zeroing makes reuse safe regardless. */
    for (i = 0; i < 4; i++) {
        out->current_device[i] = 0;
        out->before_reset_device[i] = 0;
    }
    for (i = 0; i < 4; i++) {
        decode_field(raw[i], &out->field[i]);
        if (out->field[i].current)
            out->current_device[out->current_count++] = out->field[i].device;
        if (out->field[i].before_reset)
            out->before_reset_device[out->before_reset_count++] =
                out->field[i].device;
    }
}

int dipir_current_pending(uint32_t dipir1, uint32_t dipir2)
{
    /* A CURRENT record can sit in either half of either register. */
    return ((dipir1 & DIPIR_CURRENT_BOTH) != 0) ||
           ((dipir2 & DIPIR_CURRENT_BOTH) != 0);
}

int dipir_media_activity(uint32_t dipir1, uint32_t dipir2)
{
    const uint32_t activity = DIPIR_CURRENT | DIPIR_BEFORE_RESET;

    return ((dipir1 & (activity | (activity << 16))) != 0) ||
           ((dipir2 & (activity | (activity << 16))) != 0);
}
