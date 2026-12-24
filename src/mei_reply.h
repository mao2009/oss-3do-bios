/* SPDX-License-Identifier: MIT */
/* Formal MEI CD-ROM reply framing (pure logic, host testable).
 *
 * Reply layout is opcode, payload, drive status.  Lengths are the observed
 * protocol lengths; the status byte is the last byte of the frame, never
 * "the last non-zero byte" (a status of zero is valid).
 */
#ifndef OSS3DO_MEI_REPLY_H
#define OSS3DO_MEI_REPLY_H

#include <stdint.h>

typedef struct {
    uint32_t length;       /* total bytes including opcode and status */
    uint32_t status_index; /* index of the drive status byte */
    uint8_t  length_verified; /* 1 when observed from a reference run */
} MeiReplySpec;

/* Fill spec for an opcode.  Returns 0 when known, -1 otherwise. */
int mei_reply_spec(uint32_t opcode, MeiReplySpec *spec);

/* Validate a reply byte stream against the opcode and extract the drive
 * status byte.  Returns 0 on success, -1 for an opcode mismatch or a short
 * frame.  For an unknown opcode the last received byte is the status. */
int mei_reply_parse(uint32_t opcode, const uint8_t *bytes, uint32_t len,
                    uint32_t *status);

#endif
