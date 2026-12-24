/* SPDX-License-Identifier: MIT */
/* 3DO CD-ROM disc discovery and label/RomTag parsing. */
#ifndef OSS3DO_DISC_H
#define OSS3DO_DISC_H

#include <stdint.h>
#include "disc_parse.h"

#define DISC_LABEL_SIZE DISC_LABEL_BYTES
#define DISC_BLOCK_SIZE 2048u

/* Poll the drive until it reports ready.  Returns 0 on success. */
int disc_wait_ready(void);

/* Read disc/session/TOC information and return track 1's first frame. */
int disc_track_start(uint32_t *first_block);

/* Probe for a valid volume label.  Copies the 132-byte label. */
int disc_find_label(uint32_t first_block, uint8_t label[DISC_LABEL_SIZE],
                    uint32_t *label_block);

/* Last addressable block from the disc information reply (0 if unknown). */
uint32_t disc_last_block(void);

/* First block of track 1 for the current media (0 if unknown). */
uint32_t disc_first_block(void);

/* Whether track/disc information for the current media has been read. */
int disc_media_known(void);

/* Forget track/disc information, e.g. after a media change. */
void disc_invalidate_media(void);

/* Is [first, first + count) inside the current media?  Rejects the range
 * when the disc end is unknown. */
int disc_range_ok(uint32_t first, uint32_t count);

/* Read the RomTag table that follows the volume label (label block + 1). */
int disc_read_romtags(uint32_t table_block, RomTag *tags, uint32_t max_tags,
                      uint32_t *count);

#endif
