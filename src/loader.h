/* SPDX-License-Identifier: MIT */
/* Loading of disc OS components described by the RomTag table. */
#ifndef OSS3DO_LOADER_H
#define OSS3DO_LOADER_H

#include <stdint.h>
#include "disc.h"

#define LOADER_MAX_COMPONENTS 8

typedef struct {
    uint32_t dest;
    uint32_t size;
} LoadedRange;

typedef struct {
    LoadedRange ranges[LOADER_MAX_COMPONENTS];
    uint32_t count;
} LoadSet;

/* Read one component, validate its executable list and copy every record to
 * its mastered destination.  first_dest receives the first record address. */
int component_load(uint32_t first_block, const RomTag *tag, uint32_t dram_size,
                   LoadSet *set, uint32_t *first_dest);

/* Zero the gaps between loaded components in ascending address order. */
void loader_clear_gaps(LoadSet *set);

#endif
