/* SPDX-License-Identifier: MIT */
/* 3DO CD-ROM disc discovery and label/RomTag parsing. */
#ifndef OSS3DO_DISC_H
#define OSS3DO_DISC_H

#include <stdint.h>

#define DISC_LABEL_SIZE 132u
#define DISC_BLOCK_SIZE 2048u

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

/* Poll the drive until it reports ready.  Returns 0 on success. */
int disc_wait_ready(void);

/* Read disc/session/TOC information and return track 1's first frame. */
int disc_track_start(uint32_t *first_block);

/* Probe for a valid volume label.  Copies the 132-byte label. */
int disc_find_label(uint32_t first_block, uint8_t label[DISC_LABEL_SIZE],
                    uint32_t *label_block);

/* Read the RomTag table that follows the volume label. */
int disc_read_romtags(uint32_t first_block, RomTag *tags, uint32_t max_tags,
                      uint32_t *count);

#endif
