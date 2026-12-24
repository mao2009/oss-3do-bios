/* SPDX-License-Identifier: MIT */
/* Host unit tests for the MEI reply framing. */
#include <assert.h>
#include <stdio.h>

#include "mei_reply.h"

int main(void)
{
    MeiReplySpec spec;
    uint32_t status = 0xdead;

    /* Known opcodes have explicit lengths and status positions. */
    assert(mei_reply_spec(0x82, &spec) == 0);
    assert(spec.length == 10 && spec.status_index == 9);
    assert(mei_reply_spec(0x8B, &spec) == 0);
    assert(spec.length == 8 && spec.status_index == 7);
    assert(mei_reply_spec(0x10, &spec) == 0);
    assert(spec.length == 2 && spec.status_index == 1);
    assert(mei_reply_spec(0x77, &spec) == -1);

    /* A zero status is valid: the last byte is the status, not the last
     * non-zero byte. */
    {
        uint8_t reply[10] = { 0x82, 0, 0, 0, 0, 0, 0, 0, 0, 0 };
        assert(mei_reply_parse(0x82, reply, sizeof(reply), &status) == 0);
        assert(status == 0);
    }
    /* Non-zero payload with a zero status. */
    {
        uint8_t reply[10] = { 0x82, 0xAA, 0x55, 1, 2, 3, 4, 5, 6, 0 };
        assert(mei_reply_parse(0x82, reply, sizeof(reply), &status) == 0);
        assert(status == 0);
    }
    /* Error status is reported. */
    {
        uint8_t reply[2] = { 0x10, 0x13 };
        assert(mei_reply_parse(0x10, reply, sizeof(reply), &status) == 0);
        assert(status == 0x13);
    }
    /* Opcode mismatch and short frame are rejected. */
    {
        uint8_t reply[2] = { 0x11, 0xE3 };
        assert(mei_reply_parse(0x10, reply, sizeof(reply), &status) == -1);
        assert(mei_reply_parse(0x10, reply, 1, &status) == -1);
        assert(mei_reply_parse(0x8B, reply, sizeof(reply), &status) == -1);
    }
    /* Unknown opcode: the final byte is the status. */
    {
        uint8_t reply[3] = { 0x77, 0x12, 0xE3 };
        assert(mei_reply_parse(0x77, reply, sizeof(reply), &status) == 0);
        assert(status == 0xE3);
    }
    printf("mei_reply tests: PASS\n");
    return 0;
}
