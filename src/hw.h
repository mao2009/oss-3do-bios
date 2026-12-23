/* SPDX-License-Identifier: MIT */
/* 3DO hardware register definitions used by the boot ROM.
 *
 * Sources: public 3DO hardware documentation as summarised in
 * docs/BOOT.md (our own notes).  Addresses are the ARM (big
 * endian) view.
 */
#ifndef OSS3DO_HW_H
#define OSS3DO_HW_H

#include <stdint.h>

#define REG32(a) (*(volatile uint32_t *)(uintptr_t)(a))
#define REG16(a) (*(volatile uint16_t *)(uintptr_t)(a))
#define REG8(a)  (*(volatile uint8_t  *)(uintptr_t)(a))

/* MADAM - memory and display controller. */
#define MADAM_BASE      0x03300000u
#define MADAM_KPRINT    (MADAM_BASE + 0x000u) /* debug character channel */
#define MADAM_MSYS      (MADAM_BASE + 0x004u) /* memory size / config */
#define MADAM_MCTL      (MADAM_BASE + 0x008u)
#define MADAM_ABORT     (MADAM_BASE + 0x020u) /* abort reason, clear by write 0 */
#define MADAM_VDLHEAD   (MADAM_BASE + 0x580u)

#define MCTL_VSCTXEN    0x00004000u
#define MCTL_CLUTXEN    0x00002000u

/* CLIO - I/O controller. */
#define CLIO_BASE       0x03400000u
#define CLIO_CSTAT      (CLIO_BASE + 0x028u) /* reset reason / control */
#define CLIO_VCNT       (CLIO_BASE + 0x034u) /* scanline counter, mask 0x7FF */
#define CLIO_INTPEND0   (CLIO_BASE + 0x044u)
#define CLIO_INTEN0     (CLIO_BASE + 0x048u)
#define CLIO_INTDIS0    (CLIO_BASE + 0x04Cu)
#define CLIO_INTPEND1   (CLIO_BASE + 0x064u)
#define CLIO_INTEN1     (CLIO_BASE + 0x068u)
#define CLIO_INTDIS1    (CLIO_BASE + 0x06Cu)
#define CLIO_ADBIO      (CLIO_BASE + 0x084u)
#define CLIO_TIM14CNT   (CLIO_BASE + 0x170u)
#define CLIO_TIM14BACK  (CLIO_BASE + 0x174u)
#define CLIO_TIM_SET    (CLIO_BASE + 0x208u)
#define CLIO_TIM_CLR    (CLIO_BASE + 0x20Cu)
#define CLIO_TIM_SLACK  (CLIO_BASE + 0x220u)

#define CSTAT_POWER_ON  0x00000001u
#define CSTAT_DIPRESET  0x00000040u /* DIPIR reset reason */
/* CLIO reset control written to CSTAT.  A soft reset asserts the ARM reset
 * input; the reset entry resumes at BOOT_DIPIR_CONT when it is published. */
#define CLIO_RESET_SOFT        0x00000010u
#define CLIO_RESET_CLEAR_DIPIR 0x00000020u
/* XBUS DIPIR latch bits: CURRENT blocks FIFO access to the selected unit.
 * Each 32-bit DIPIR register holds two 16-bit fields, so both halves count. */
#define XBUS_DIPIR_CURRENT     0x80008000u

#define ADBIO_OTHERROM  0x00000040u
#define ADBIO_ROM2SEL   0x00000004u

/* XBUS / MEI CD-ROM, inside the CLIO aperture. */
#define XBUS_BASE       0x03400400u
#define XBUS_SETEXPCTL  (XBUS_BASE + 0x000u)
#define XBUS_CLREXPCTL  (XBUS_BASE + 0x004u)
#define XBUS_DIPIR1     (XBUS_BASE + 0x010u)
#define XBUS_DIPIR2     (XBUS_BASE + 0x014u)
#define XBUS_SEL        (XBUS_BASE + 0x100u)
#define XBUS_POLL       (XBUS_BASE + 0x140u)
#define XBUS_CMDSTAT    (XBUS_BASE + 0x180u)
#define XBUS_DATA       (XBUS_BASE + 0x1C0u)

#define EXPCTL_CPUHASXBUS 0x00000080u
#define POLL_RESET        0x00000008u
#define POLL_STAT_VALID   0x00000010u
#define POLL_DATA_VALID   0x00000020u
#define POLL_MEDIA        0x00000040u
#define POLL_MEDIA_ACCESS 0x00000080u

/* Low DRAM boot cells shared with the disc operating system. */
#define BOOT_KERNEL_AIF   (*(volatile uint32_t *)0x28u)
#define BOOT_ROMTAGS      (*(volatile uint32_t *)0x2Cu)
#define BOOT_WARM_ENTRY   (*(volatile uint32_t *)0x30u)
#define BOOT_SENTINEL     (*(volatile uint32_t *)0x34u)
#define BOOT_TIMING       (*(volatile uint32_t *)0x38u)
#define BOOT_OVERLAY      (*(volatile uint32_t *)0x3Cu)
#define BOOT_DIPIR_CONT   (*(volatile uint32_t *)0x40u)
#define BOOT_DRAM_SIZE    (*(volatile uint32_t *)0x60u)

#define BOOT_SENTINEL_VALUE 0xB00710ADu

/* Resident areas below 0x10000 (see docs/BOOT.md). */
#define BOOTDATA_ADDR    0x00000100u /* 3 words */
#define LABEL_COPY_ADDR  0x00000120u /* 132 bytes */
#define RESIDENT_ADDR    0x00000200u
#define LOG_ADDR         0x00003000u
#define LOG_CAPACITY     0x00001000u
#define STAGING_ADDR     0x000A0000u

/* Kernel handoff argument selector for the kernel major version. */
#define KERNEL_ABI_OLD   0x100u
#define KERNEL_ABI_NEW   0x101u

#endif
