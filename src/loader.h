/* SPDX-License-Identifier: MIT */
/* Loading of disc OS components described by the RomTag table. */
#ifndef OSS3DO_LOADER_H
#define OSS3DO_LOADER_H

#include <stdint.h>
#include "disc.h"

#define LOADER_MAX_COMPONENTS 8
/* Banked exception stacks live at the top of DRAM (see start.S). */
#define LOADER_STACK_RESERVE 0x00014000u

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
int component_load(uint32_t table_block, const RomTag *tag, uint32_t dram_size,
                   uint32_t disc_last, LoadSet *set, uint32_t *first_dest);

/* Zero the gaps between loaded components in ascending address order,
 * without touching the reserved stack area at the top of DRAM. */
void loader_clear_gaps(LoadSet *set, uint32_t dram_size);

/* Validate the kernel's AIF and 3DO headers before handoff. */
int loader_validate_kernel(uint32_t kernel, const LoadSet *set,
                           uint32_t dram_size);

#endif
