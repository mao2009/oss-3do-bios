/* SPDX-License-Identifier: MIT */
#include "mei_reply.h"

/*
 * Observed MEI reply lengths (opcode, payload, drive status):
 *   0x02/0x09/0x10 : 2   (status at 1)
 *   0x80           : 4   (0xAA, 0x55, status)
 *   0x82           : 10  (8 payload bytes, status)
 *   0x83           : 12  (10 persona bytes, status)
 *   0x85           : 8   (total MSF, 0, 0, status)
 *   0x8B           : 8
 *   0x8C           : 10
 *   0x8D           : 8
 *
 * 0x82, 0x8B, 0x8D, 0x8C and 0x10 were measured on the reference emulator;
 * the other rows are the protocol's tagged-status shape and are marked
 * unverified.
 */
int mei_reply_spec(uint32_t opcode, MeiReplySpec *spec)
{
    switch (opcode) {
    case 0x02: spec->length = 2;  spec->status_index = 1;  spec->length_verified = 0; return 0;
    case 0x09: spec->length = 2;  spec->status_index = 1;  spec->length_verified = 0; return 0;
    case 0x10: spec->length = 2;  spec->status_index = 1;  spec->length_verified = 1; return 0;
    case 0x80: spec->length = 4;  spec->status_index = 3;  spec->length_verified = 0; return 0;
    case 0x82: spec->length = 10; spec->status_index = 9;  spec->length_verified = 1; return 0;
    case 0x83: spec->length = 12; spec->status_index = 11; spec->length_verified = 0; return 0;
    case 0x85: spec->length = 8;  spec->status_index = 7;  spec->length_verified = 0; return 0;
    case 0x8B: spec->length = 8;  spec->status_index = 7;  spec->length_verified = 1; return 0;
    case 0x8C: spec->length = 10; spec->status_index = 9;  spec->length_verified = 1; return 0;
    case 0x8D: spec->length = 8;  spec->status_index = 7;  spec->length_verified = 1; return 0;
    default: return -1;
    }
}

int mei_reply_parse(uint32_t opcode, const uint8_t *bytes, uint32_t len,
                    uint32_t *status)
{
    MeiReplySpec spec;

    if (len == 0)
        return -1;
    if (bytes[0] != (uint8_t)opcode)
        return -1;
    if (mei_reply_spec(opcode, &spec) == 0) {
        if (len < spec.length)
            return -1;
        *status = bytes[spec.status_index];
        return 0;
    }
    /* Unknown opcode: the tagged protocol still ends with a status byte. */
    *status = bytes[len - 1];
    return 0;
}
