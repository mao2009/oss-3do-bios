# SPDX-License-Identifier: MIT
# oss-3do-bios build
#
# The ARM toolchain is expected as arm-none-eabi-* on PATH.  On this host a
# user-local toolchain lives in ~/.local/arm-toolchain/usr/bin.

# The ARM toolchain is taken from PATH by default.  Override with
#   make TOOLCHAIN=/path/to/bin CROSS=arm-none-eabi-
TOOLCHAIN ?=
CROSS     ?= arm-none-eabi-
ifeq ($(TOOLCHAIN),)
ARM_BIN   :=
else
ARM_BIN   := $(TOOLCHAIN)/
endif
CC        := $(ARM_BIN)$(CROSS)gcc
AS        := $(ARM_BIN)$(CROSS)gcc
OBJCOPY   := $(ARM_BIN)$(CROSS)objcopy
OBJDUMP   := $(ARM_BIN)$(CROSS)objdump
NM        := $(ARM_BIN)$(CROSS)nm
SIZE      := $(ARM_BIN)$(CROSS)size

BUILD     := build
TARGET    := $(BUILD)/oss-3do-bios
ROM_SIZE  := 1048576

ARCHFLAGS := -march=armv4 -marm -mno-thumb-interwork -mbig-endian \
             -mfloat-abi=soft -mno-unaligned-access

CFLAGS    := $(ARCHFLAGS) -O2 -g -std=c11 -ffreestanding -fno-builtin \
             -fno-pic -fno-stack-protector -fno-common -Wall -Wextra \
             -Wno-unused-parameter -Wno-array-bounds -MMD -MP -Isrc
ASFLAGS   := $(ARCHFLAGS) -g -Isrc
LDFLAGS   := -nostdlib -nostartfiles -Wl,-T,ld/rom.ld -Wl,--build-id=none \
             -Wl,-Map,$(TARGET).map

CSRC := $(wildcard src/*.c)
SOBJ := $(patsubst src/%.c,$(BUILD)/%.o,$(CSRC)) $(BUILD)/start.o $(BUILD)/resident.o $(BUILD)/romtags.o

all: $(TARGET).bin $(TARGET).sha256

# Host-side unit tests (no cross toolchain needed).
HOSTCC ?= cc
TEST_BIN := $(BUILD)/test_disc_parse
TEST_BIN2 := $(BUILD)/test_mei_reply
TEST_BIN3 := $(BUILD)/test_loader
TEST_BIN4 := $(BUILD)/test_xbus
TEST_BIN5 := $(BUILD)/test_dipir

$(TEST_BIN): tests/host/test_disc_parse.c src/disc_parse.c src/disc_parse.h src/util.h | $(BUILD)
	$(HOSTCC) -std=c11 -Wall -Wextra -Werror -Isrc -O2 \
	    tests/host/test_disc_parse.c src/disc_parse.c -o $@

$(TEST_BIN2): tests/host/test_mei_reply.c src/mei_reply.c src/mei_reply.h | $(BUILD)
	$(HOSTCC) -std=c11 -Wall -Wextra -Werror -Isrc -O2 \
	    tests/host/test_mei_reply.c src/mei_reply.c -o $@

# The loader is firmware code; the test supplies its hardware stubs.
$(TEST_BIN3): tests/host/test_loader.c src/loader.c src/loader.h src/hw.h src/xbus.h src/log.h src/util.h | $(BUILD)
	$(HOSTCC) -std=c11 -Wall -Wextra -Werror -Isrc -O2 \
	    tests/host/test_loader.c src/loader.c -o $@

# The XBUS driver is firmware code; the test maps a fake MMIO page and
# includes src/xbus.c with the MMIO accessors overridden.
$(TEST_BIN4): tests/host/test_xbus.c src/xbus.c src/xbus.h src/mei_reply.c src/mei_reply.h src/hw.h src/log.h src/dipir.c src/dipir.h | $(BUILD)
	$(HOSTCC) -std=c11 -Wall -Wextra -Werror -Isrc -O2 \
	    tests/host/test_xbus.c src/mei_reply.c src/dipir.c -o $@

# The DIPIR decoder and warm-reset classifier are pure functions shared with
# the firmware and the reset entry.
$(TEST_BIN5): tests/host/test_dipir.c src/dipir.c src/dipir.h | $(BUILD)
	$(HOSTCC) -std=c11 -Wall -Wextra -Werror -Isrc -O2 \
	    tests/host/test_dipir.c src/dipir.c -o $@

test: test-host test-rom test-privacy test-compare-runs test-biosdevkit-gate test-biosdevkit test-warm-resume-mutation
test-sanitize: | $(BUILD)
	$(HOSTCC) -std=c11 -Wall -Wextra -Werror -Isrc -O1 -g \
	    -fsanitize=address,undefined -fno-omit-frame-pointer \
	    tests/host/test_disc_parse.c src/disc_parse.c -o $(BUILD)/test_san
	$(HOSTCC) -std=c11 -Wall -Wextra -Werror -Isrc -O1 -g \
	    -fsanitize=address,undefined -fno-omit-frame-pointer \
	    tests/host/test_mei_reply.c src/mei_reply.c -o $(BUILD)/test_mei_san
	$(HOSTCC) -std=c11 -Wall -Wextra -Werror -Isrc -O1 -g \
	    -fsanitize=address,undefined -fno-omit-frame-pointer \
	    tests/host/fuzz_disc_parse.c src/disc_parse.c -o $(BUILD)/fuzz_san
	$(HOSTCC) -std=c11 -Wall -Wextra -Werror -Isrc -O1 -g \
	    -fsanitize=address,undefined -fno-omit-frame-pointer \
	    tests/host/test_loader.c src/loader.c -o $(BUILD)/test_loader_san
	$(HOSTCC) -std=c11 -Wall -Wextra -Werror -Isrc -O1 -g \
	    -fsanitize=address,undefined -fno-omit-frame-pointer \
	    tests/host/test_xbus.c src/mei_reply.c src/dipir.c -o $(BUILD)/test_xbus_san
	$(HOSTCC) -std=c11 -Wall -Wextra -Werror -Isrc -O1 -g \
	    -fsanitize=address,undefined -fno-omit-frame-pointer \
	    tests/host/test_dipir.c src/dipir.c -o $(BUILD)/test_dipir_san
	./$(BUILD)/test_san
	./$(BUILD)/test_mei_san
	./$(BUILD)/test_loader_san
	./$(BUILD)/test_xbus_san
	./$(BUILD)/test_dipir_san
	./$(BUILD)/fuzz_san

test-warm-resume:
	python3 tools/test_warm_resume_source.py

test-warm-resume-mutation:
	python3 tools/mutate_warm_resume.py

test-compare-runs:
	python3 -m unittest tools/test_compare_runs.py

test-host: $(TEST_BIN) $(TEST_BIN2) $(TEST_BIN3) test-xbus $(TEST_BIN5) test-warm-resume test-warm-resume-mutation
	./$(TEST_BIN)
	./$(TEST_BIN2)
	./$(TEST_BIN3)
	./$(TEST_BIN5)

test-xbus: $(TEST_BIN4)
	./$(TEST_BIN4)

test-rom: $(TARGET).bin
	python3 tools/check_rom.py $(TARGET).bin

test-privacy:
	python3 tools/privacy_check.py

# BiosDevKit quality gate.  test-biosdevkit is REQUIRED: an absent tool is a
# failure (CI, release and normal `make test`).  A developer without the tool
# must ask for optional mode explicitly:
#
#   make test-biosdevkit BIOSDEVKIT_MODE=optional
#
# BIOSDEVKIT_SOURCE selects a source checkout to verify against the pin;
# test-biosdevkit-strict always requires one and a clean checkout.
BIOSDEVKIT ?=
BIOSDEVKIT_SOURCE ?=
# CI always runs the strict gate (fixed source SHA, clean checkout, exact
# validator and ROM identity).  Locally, required is the default.
BIOSDEVKIT_MODE ?= $(if $(CI),strict,required)
BIOSDEVKIT_TIMEOUT ?= 60
export BIOSDEVKIT
BIOSDEVKIT_GATE_ARGS := --mode $(BIOSDEVKIT_MODE) --timeout $(BIOSDEVKIT_TIMEOUT)
ifneq ($(BIOSDEVKIT_SOURCE),)
BIOSDEVKIT_GATE_ARGS += --source $(BIOSDEVKIT_SOURCE)
endif

test-biosdevkit-gate:
	python3 -m unittest tools/test_biosdevkit_gate.py

test-biosdevkit: $(TARGET).bin $(TARGET).elf
	python3 tools/biosdevkit_gate.py --rom $(TARGET).bin --elf $(TARGET).elf \
	    $(BIOSDEVKIT_GATE_ARGS)

test-biosdevkit-strict: $(TARGET).bin $(TARGET).elf
	python3 tools/biosdevkit_gate.py --rom $(TARGET).bin --elf $(TARGET).elf \
	    --mode strict \
	    $(if $(BIOSDEVKIT_SOURCE),--source $(BIOSDEVKIT_SOURCE),) \
	    $(if $(BIOSDEVKIT),--biosdevkit $(BIOSDEVKIT),)

-include $(SOBJ:.o=.d) $(BUILD)/test_disc_parse.d $(BUILD)/test_mei_reply.d $(BUILD)/test_loader.d

$(BUILD):
	mkdir -p $(BUILD)

$(BUILD)/%.o: src/%.c | $(BUILD)
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD)/start.o: src/start.S | $(BUILD)
	$(AS) $(ASFLAGS) -c $< -o $@

$(BUILD)/resident.o: src/resident.S | $(BUILD)
	$(AS) $(ASFLAGS) -c $< -o $@

$(BUILD)/romtags.o: src/romtags.S | $(BUILD)
	$(AS) $(ASFLAGS) -c $< -o $@

$(TARGET).elf: $(SOBJ) ld/rom.ld
	$(CC) $(ARCHFLAGS) $(LDFLAGS) -o $@ $(SOBJ)

$(TARGET).bin: $(TARGET).elf tools/pad_rom.py tools/check_isa.py
	$(OBJCOPY) -O binary $< $@.raw
	@python3 tools/pad_rom.py $@.raw $@ $(ROM_SIZE)
	@python3 tools/check_isa.py $(OBJDUMP) $<

$(TARGET).sha256: $(TARGET).bin
	sha256sum $< > $@
	@cat $@

size: $(TARGET).elf
	$(SIZE) $<

disasm: $(TARGET).elf
	$(OBJDUMP) -d $<

clean:
	rm -rf $(BUILD)

.PHONY: all size disasm clean test test-host test-xbus test-rom test-privacy test-compare-runs test-biosdevkit test-biosdevkit-gate test-biosdevkit-strict test-sanitize
