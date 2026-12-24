/* SPDX-License-Identifier: MIT */
/* Decoding of the CLIO DIPIR media-access latches.
 *
 * Each 32-bit DIPIR register holds two 16-bit fields.  A field is either
 * empty, a CURRENT record (a media access for that device is pending) or a
 * BEFORE_RESET record (the device was accessed and a CLIO DIPIR reset
 * converted the pending CURRENT record).  The hardware owns these latches;
 * CPU writes are ignored (docs/DIPIR.md section 3).
 */
#ifndef OSS3DO_DIPIR_H
#define OSS3DO_DIPIR_H

#include <stdint.h>

#define DIPIR_DEVICE_MASK   0x00FFu
#define DIPIR_BEFORE_RESET  0x4000u
#define DIPIR_CURRENT       0x8000u
/* Both 16-bit fields of a 32-bit DIPIR register: the upper field holds the
 * same bits shifted by 16, so a CURRENT in either half blocks FIFO access. */
#define DIPIR_CURRENT_BOTH  (DIPIR_CURRENT | (DIPIR_CURRENT << 16))

/* One 16-bit latch field.
 *
 * A field is empty when both `current` and `before_reset` are 0; in that
 * case `device` may still carry the raw low 8 bits of the latch (e.g. an
 * input of 0x0005 decodes to device=5 with neither flag set).  Callers must
 * gate on `current`/`before_reset` (or on current_count/before_reset_count),
 * never on `device` alone.  This matches the hardware, which keeps the device
 * id in the latch even when no CURRENT/BEFORE_RESET record is active. */
struct dipir_field {
    uint8_t device;       /* device id (raw low 8 bits; meaningful only with a flag) */
    uint8_t current;      /* CURRENT record: media access pending */
    uint8_t before_reset; /* BEFORE_RESET record: access seen before a reset */
};

/* Both DIPIR registers: four fields in hardware order (DIPIR1 low/high,
 * then DIPIR2 low/high). */
struct dipir_latches {
    struct dipir_field field[4];
    uint8_t current_count;
    uint8_t before_reset_count;
    uint8_t current_device[4];
    uint8_t before_reset_device[4];
};

/* Decode both registers.  Never writes to `out` beyond its size. */
void dipir_decode(uint32_t dipir1, uint32_t dipir2, struct dipir_latches *out);

/* True when any field is CURRENT: the CLIO would abort FIFO accesses to
 * that unit until the latch is cleared. */
int dipir_current_pending(uint32_t dipir1, uint32_t dipir2);

/* True when any field records media activity (CURRENT or BEFORE_RESET). */
int dipir_media_activity(uint32_t dipir1, uint32_t dipir2);

#endif
