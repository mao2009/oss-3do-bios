/* SPDX-License-Identifier: MIT */
/* Pure disc-format parsing helpers (no hardware access, host testable). */
#ifndef OSS3DO_DISC_PARSE_H
#define OSS3DO_DISC_PARSE_H

#include <stdint.h>

#define DISC_LABEL_BYTES 132u
#define ROMTAG_ENTRY_BYTES 32u

typedef struct {
    uint8_t  subsystem;
    uint8_t  type;
    uint8_t  version;
    uint8_t  revision;
    uint8_t  flags;
    uint8_t  type_specific;
    uint32_t offset; /* sectors relative to the RomTag block */
    uint32_t size;   /* bytes, includes the trailing signature */
} RomTag;

/* A volume label is valid when it is record type 1 with five 0x5A sync
 * bytes. */
int disc_label_valid(const uint8_t *sector);

/* Parse a RomTag sector.  Returns the number of entries, or a negative
 * value when the table does not terminate inside the sector. */
int romtag_parse(const uint8_t *sector, RomTag *tags, uint32_t max_tags);

/* Validate the block range [first, first + count) against the media:
 * track_start is track 1's first block and disc_end is the last
 * addressable block (inclusive, 0 when unknown).  Rejects an empty range,
 * an unknown disc end, a first block below the track start or past the
 * disc end, and a range whose final block wraps around.
 *
 * Defined here (rather than in disc_parse.c) so every firmware and host
 * test translation unit gets the one definition without extra link
 * inputs: the loader host test links loader.c alone. */
static inline int disc_range_valid(uint32_t first, uint32_t count,
                                   uint32_t track_start, uint32_t disc_end)
{
    uint32_t last;

    /* An unknown disc end (0) is not a licence to read anywhere, and an
     * empty range addresses nothing. */
    if (count == 0 || disc_end == 0)
        return 0;
    /* Track 1's start is a lower bound: the disc may begin earlier, but
     * boot data is only valid from the track start. */
    if (first < track_start || first > disc_end)
        return 0;
    /* Reject a range whose final block wraps around the address space. */
    if (count - 1 > 0xFFFFFFFFu - first)
        return 0;
    last = first + count - 1;
    return last <= disc_end;
}

#endif
