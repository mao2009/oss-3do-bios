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

#endif
