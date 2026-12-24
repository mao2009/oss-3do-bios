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

test: test-host test-rom test-privacy test-biosdevkit-gate test-biosdevkit test-warm-resume-mutation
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

# --- Kanji ROM (official Shinonome path; CR-05/CR-06) ---------------------
# Network-dependent and deliberately NOT a dependency of `all` or `test`:
# the default BIOS build/test path must never break because openlab.jp is
# unreachable.  See docs/KANJI.md for the procedure and expected hashes.
#
# Integration dependency: `kanji-rom` passes `--manifest` to both the
# converter and the builder and `--strict` to the builder; those flags
# land with the builder/converter manifest work, and `verify-kanji-rom`
# needs tools/verify_kanji_rom.py.  On a tree without them these targets
# fail loudly at the converter/builder/verifier step.
SHINONOME_URL ?= http://openlab.jp/efont/dist/shinonome/shinonome-0.9.11p1.tar.bz2
# Optional HTTPS mirror, tried only if the primary download fails.
# (Unverified from the Round-10 dev host: https://openlab.jp returned
# no response there, HTTP responded 200. Set explicitly if you have a
# reachable mirror; the SHA-256 below is enforced either way.)
SHINONOME_URL_HTTPS ?=
# Optional local archive: when set and $(KANJI_ARCHIVE) is absent, the
# tarball is copied from this path instead of downloading (still
# SHA-256-verified before use).
SHINONOME_ARCHIVE_LOCAL ?=
SHINONOME_SHA256 := 95663c95c92ba5765f63ccbdf033eb93b707be01812a989c548db943479c838f
# CR09-01: expected output hashes, ENFORCED by kanji-rom. Changing
# these requires recorded justification (byte range, glyph/license
# impact, independent verification + review) — never edit them merely
# to make a build pass.
EXPECTED_HEX_SHA256 := 9b45714b6445f4d6f5469fc161738f5d9d22fac3fd6e4edaa367bec570a0c764
EXPECTED_ROM_SHA256 := 19b20e8a20158c62d66d0b5e18d3b0b526803a5d43a5c7195ce424ff718a61d2
KANJI_DIR ?= $(BUILD)/kanji-font
KANJI_ARCHIVE := $(KANJI_DIR)/shinonome-0.9.11p1.tar.bz2
KANJI_EXTRACT_DIR := $(KANJI_DIR)/shinonome-0.9.11
KANJI_BDF_FULL := $(KANJI_DIR)/shnmk16.bdf
KANJI_BDF_HALF_ASCII := $(KANJI_DIR)/shnm8x16a.bdf
KANJI_BDF_HALF_KATAKANA := $(KANJI_DIR)/shnm8x16r.bdf
KANJI_MANIFEST := $(KANJI_DIR)/shinonome-0.9.11p1.manifest.json
KANJI_HEX := $(KANJI_DIR)/shinonome.hex
KANJI_ROM := $(KANJI_DIR)/kanji-rom.bin
KANJI_ROM_SIZE := 1048576
KANJI_REPRO_DIR := $(KANJI_DIR)/repro2

$(KANJI_DIR):
	mkdir -p $(KANJI_DIR)

# Download (unless already present), checksum-verify, extract, and stage
# the three BDFs in $(KANJI_DIR).  A curl failure and a checksum mismatch
# are reported distinctly; either aborts the build.
kanji-font: | $(KANJI_DIR)
	@if [ -f "$(KANJI_ARCHIVE)" ]; then \
	    echo "kanji-font: reusing cached $(KANJI_ARCHIVE) (verified below)"; \
	elif [ -n "$(SHINONOME_ARCHIVE_LOCAL)" ]; then \
	    echo "kanji-font: copying local archive $(SHINONOME_ARCHIVE_LOCAL)"; \
	    cp "$(SHINONOME_ARCHIVE_LOCAL)" "$(KANJI_ARCHIVE).tmp" || { \
	        echo "error: kanji font LOCAL COPY failed from $(SHINONOME_ARCHIVE_LOCAL)" >&2; \
	        rm -f "$(KANJI_ARCHIVE).tmp"; exit 1; }; \
	    mv "$(KANJI_ARCHIVE).tmp" "$(KANJI_ARCHIVE)"; \
	else \
	    curl --fail --silent --show-error --max-time 120 \
	        -o "$(KANJI_ARCHIVE).tmp" "$(SHINONOME_URL)" || { \
	        rc=$$?; \
	        if [ -n "$(SHINONOME_URL_HTTPS)" ]; then \
	            echo "warning: primary DOWNLOAD failed (curl exit $$rc); trying HTTPS mirror" >&2; \
	            curl --fail --silent --show-error --max-time 120 \
	                -o "$(KANJI_ARCHIVE).tmp" "$(SHINONOME_URL_HTTPS)" || { \
	                rc2=$$?; \
	                echo "error: kanji font DOWNLOAD failed (primary curl exit $$rc, HTTPS mirror curl exit $$rc2)" >&2; \
	                rm -f "$(KANJI_ARCHIVE).tmp"; exit $$rc2; }; \
	        else \
	            echo "error: kanji font DOWNLOAD failed (curl exit $$rc) from $(SHINONOME_URL)" >&2; \
	            rm -f "$(KANJI_ARCHIVE).tmp"; exit $$rc; \
	        fi; }; \
	    mv "$(KANJI_ARCHIVE).tmp" "$(KANJI_ARCHIVE)"; \
	fi
	@printf '%s  %s\n' '$(SHINONOME_SHA256)' '$(KANJI_ARCHIVE)' | sha256sum -c - || { \
	    echo "error: kanji font CHECKSUM mismatch for $(KANJI_ARCHIVE)" >&2; \
	    echo "error: expected SHA-256 $(SHINONOME_SHA256); delete the file and re-run make kanji-font" >&2; \
	    exit 1; }
	tar -xjf "$(KANJI_ARCHIVE)" -C "$(KANJI_DIR)"
	cp "$(KANJI_EXTRACT_DIR)/bdf/shnmk16.bdf" \
	   "$(KANJI_EXTRACT_DIR)/bdf/shnm8x16a.bdf" \
	   "$(KANJI_EXTRACT_DIR)/bdf/shnm8x16r.bdf" \
	   "$(KANJI_DIR)/"

# Convert + build the official ROM, then enforce size AND the
# expected HEX/ROM SHA-256 values (CR09-01).  Hashes are computed by
# this Makefile with sha256sum, never parsed from builder output.
kanji-rom: kanji-font
	python3 tools/bdf_to_kanji_hex.py \
	    --full $(KANJI_BDF_FULL) \
	    --half-ascii $(KANJI_BDF_HALF_ASCII) \
	    --half-katakana $(KANJI_BDF_HALF_KATAKANA) \
	    --out $(KANJI_HEX) \
	    --manifest $(KANJI_MANIFEST)
	cargo run --release --manifest-path tools/kanji-rom-builder/Cargo.toml -- \
	    --source shinonome --manifest $(KANJI_MANIFEST) --strict \
	    $(KANJI_HEX) $(KANJI_ROM)
	@test "$$(wc -c < "$(KANJI_ROM)" | tr -d ' ')" = "$(KANJI_ROM_SIZE)" || { \
	    echo "error: kanji ROM size mismatch for $(KANJI_ROM) (expected $(KANJI_ROM_SIZE) bytes)" >&2; \
	    exit 1; }
	@printf '%s  %s\n' '$(EXPECTED_HEX_SHA256)' '$(KANJI_HEX)' | sha256sum -c - || { \
	    echo "error: kanji HEX HASH mismatch (expected $(EXPECTED_HEX_SHA256))" >&2; \
	    echo "error: refusing to accept generated HEX; see EXPECTED_HEX_SHA256 note in Makefile" >&2; \
	    exit 1; }
	@printf '%s  %s\n' '$(EXPECTED_ROM_SHA256)' '$(KANJI_ROM)' | sha256sum -c - || { \
	    echo "error: kanji ROM HASH mismatch (expected $(EXPECTED_ROM_SHA256))" >&2; \
	    echo "error: refusing to accept generated ROM; see EXPECTED_ROM_SHA256 note in Makefile" >&2; \
	    exit 1; }
	@echo "kanji-rom: expected HEX+ROM SHA-256 enforced OK"
	sha256sum $(KANJI_HEX) $(KANJI_MANIFEST) $(KANJI_ROM)

# Independent verifier (tools/verify_kanji_rom.py): re-derives the
# expected HEX/ROM content from the BDFs and compares, in strict mode.
verify-kanji-rom: kanji-rom
	python3 tools/verify_kanji_rom.py --strict-shinonome \
	    --bdf-full $(KANJI_BDF_FULL) \
	    --bdf-half-ascii $(KANJI_BDF_HALF_ASCII) \
	    --bdf-half-katakana $(KANJI_BDF_HALF_KATAKANA) \
	    --hex $(KANJI_HEX) \
	    --rom $(KANJI_ROM)

# Reproducibility gate: convert and build a second time into a separate
# directory ($(KANJI_DIR)/repro2, reusing the already-extracted BDFs)
# and require byte-identical HEX and ROM.
kanji-rom-repro: kanji-rom
	@mkdir -p $(KANJI_REPRO_DIR)
	python3 tools/bdf_to_kanji_hex.py \
	    --full $(KANJI_BDF_FULL) \
	    --half-ascii $(KANJI_BDF_HALF_ASCII) \
	    --half-katakana $(KANJI_BDF_HALF_KATAKANA) \
	    --out $(KANJI_REPRO_DIR)/shinonome.hex \
	    --manifest $(KANJI_REPRO_DIR)/shinonome-0.9.11p1.manifest.json
	cargo run --release --manifest-path tools/kanji-rom-builder/Cargo.toml -- \
	    --source shinonome --manifest $(KANJI_REPRO_DIR)/shinonome-0.9.11p1.manifest.json --strict \
	    $(KANJI_REPRO_DIR)/shinonome.hex $(KANJI_REPRO_DIR)/kanji-rom.bin
	@cmp $(KANJI_HEX) $(KANJI_REPRO_DIR)/shinonome.hex || { \
	    echo "error: kanji HEX differs between $(KANJI_DIR) and $(KANJI_REPRO_DIR)" >&2; exit 1; }
	@cmp $(KANJI_ROM) $(KANJI_REPRO_DIR)/kanji-rom.bin || { \
	    echo "error: kanji ROM differs between $(KANJI_DIR) and $(KANJI_REPRO_DIR)" >&2; exit 1; }
	@echo "kanji-rom-repro: PASS ($(KANJI_ROM) and $(KANJI_REPRO_DIR)/kanji-rom.bin are byte-identical)"
	sha256sum $(KANJI_ROM) $(KANJI_REPRO_DIR)/kanji-rom.bin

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

.PHONY: all size disasm clean test test-host test-xbus test-rom test-privacy test-biosdevkit test-biosdevkit-gate test-biosdevkit-strict test-sanitize kanji-font kanji-rom verify-kanji-rom kanji-rom-repro
