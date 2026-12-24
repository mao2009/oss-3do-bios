/* SPDX-License-Identifier: MIT */
/* Minimal early boot log written to a fixed DRAM buffer.
 *
 * The buffer survives until the disc OS reuses low memory, so a RAM dump
 * taken from the emulator shows the boot progress even when no console is
 * available.
 */
#ifndef OSS3DO_LOG_H
#define OSS3DO_LOG_H

#include <stdint.h>

void log_reset(void);
void log_char(char c);
void log_str(const char *s);
void log_hex(uint32_t v);
void log_dec(uint32_t v);
void log_kv(const char *key, uint32_t value);
void log_kvhex(const char *key, uint32_t value);

#endif
