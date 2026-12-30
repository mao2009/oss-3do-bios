# SPDX-License-Identifier: MIT
# oss-3do-bios build
#
# The ARM toolchain is expected as arm-none-eabi-* on PATH.  On the
# development host a user-local toolchain provides it (see TOOLCHAIN below).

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
TEST_BIN6 := $(BUILD)/test_display_timing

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

# The logo timing helper is a pure header; the test exercises the VCNT wrap
# counting contract without hardware.
$(TEST_BIN6): tests/host/test_display_timing.c src/display_timing.h | $(BUILD)
	$(HOSTCC) -std=c11 -Wall -Wextra -Werror -Isrc -O2 \
	    tests/host/test_display_timing.c -o $@

test: test-host test-rom test-privacy test-compare-runs test-homebrew-disc test-biosdevkit-gate test-biosdevkit test-warm-resume-mutation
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
	$(HOSTCC) -std=c11 -Wall -Wextra -Werror -Isrc -O1 -g \
	    -fsanitize=address,undefined -fno-omit-frame-pointer \
	    tests/host/test_display_timing.c -o $(BUILD)/test_display_timing_san
	./$(BUILD)/test_san
	./$(BUILD)/test_mei_san
	./$(BUILD)/test_loader_san
	./$(BUILD)/test_xbus_san
	./$(BUILD)/test_dipir_san
	./$(BUILD)/test_display_timing_san
	./$(BUILD)/fuzz_san

test-warm-resume:
	python3 tools/test_warm_resume_source.py

test-warm-resume-mutation:
	python3 tools/mutate_warm_resume.py

test-compare-runs:
	python3 -m unittest tools/test_compare_runs.py

test-host: $(TEST_BIN) $(TEST_BIN2) $(TEST_BIN3) test-xbus $(TEST_BIN5) $(TEST_BIN6) test-warm-resume test-warm-resume-mutation
	./$(TEST_BIN)
	./$(TEST_BIN2)
	./$(TEST_BIN3)
	./$(TEST_BIN5)
	./$(TEST_BIN6)

test-xbus: $(TEST_BIN4)
	./$(TEST_BIN4)

test-rom: $(TARGET).bin
	python3 tools/check_rom.py $(TARGET).bin

test-privacy:
	python3 tools/privacy_check.py --mode general

# Privacy scanner regression/unit tests (no real denylist).
test-privacy-regression:
	python3 -m unittest tools/test_privacy_check.py

# Strict mode (owner-supplied denylist). Not in `test`.
PRIVACY_HEAD ?= $(shell git rev-parse HEAD)
PRIVACY_BASE ?= $(shell git merge-base origin/main HEAD 2>/dev/null || git rev-parse HEAD~1 2>/dev/null || git rev-parse HEAD)
PRIVACY_METADATA_NOT_APPLICABLE ?=
PRIVACY_METADATA_ARGS := $(if $(filter 1,$(PRIVACY_METADATA_NOT_APPLICABLE)),--metadata-not-applicable,)
PRIVACY_METADATA_FILE_ARGS := $(foreach f,$(PRIVACY_METADATA_FILES),--metadata-file $(f))

test-privacy-strict:
	python3 tools/privacy_check.py --mode strict --head $(PRIVACY_HEAD) --base $(PRIVACY_BASE) $(PRIVACY_METADATA_ARGS) $(PRIVACY_METADATA_FILE_ARGS)

# Release mode (owner-supplied denylist + artifacts manifest). Not in `test`.
test-privacy-release:
	python3 tools/privacy_check.py --mode release --head $(PRIVACY_HEAD) --base $(PRIVACY_BASE) $(PRIVACY_METADATA_ARGS) $(PRIVACY_METADATA_FILE_ARGS) --artifacts-manifest $(PRIVACY_ARTIFACTS_MANIFEST)

# CI-safe: regression tests + general scan + fail-closed probe (no real denylist).
test-privacy-ci: test-privacy-regression
	python3 tools/privacy_check.py --mode general
	@env -u OSS_PRIVACY_DENYLIST python3 tools/privacy_check.py --mode strict --head $(PRIVACY_HEAD) --base $(PRIVACY_BASE) --metadata-not-applicable; rc=$$?; \
	if [ "$$rc" -ne 3 ]; then \
		echo "ERROR: strict mode without denylist must fail closed with exit 3 (got $$rc)"; exit 1; \
	fi; \
	echo "privacy fail-closed probe: OK (exit 3 as expected)"

test-homebrew-disc:
	python3 -m unittest tools/homebrew-kanji/test_make_disc.py -v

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

# --- Kanji ROM (official Shinonome path; CR-05/CR-06, CR10-01/02/03) ----
# Network-dependent and deliberately NOT a dependency of `all` or `test`:
# the default BIOS build/test path must never break because openlab.jp is
# unreachable.  See docs/KANJI.md for the procedure and expected hashes.
#
# Transactional generation (CR10-01): every artifact is produced and
# verified inside a unique staging directory; only after size/hash/
# verifier checks pass is the whole generation published by moving it
# into a content-addressed generations/<rom-sha256>/ directory and
# atomically switching the `current` symlink (rename of a symlink is
# the single commit point; generations are immutable once published).
# A failed run leaves the previous `current` generation untouched.
# Individual file renames alone are NOT claimed as a multi-file
# transaction — the symlink swing is the commit point.
#
# Concurrency (CR10-02): staging/download/extraction use unique
# mktemp names; the archive cache file itself is only ever replaced
# by rename; generations are content-addressed so parallel identical
# builds converge. Last publisher wins the `current` swing, which is
# safe because every published generation is complete and verified.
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
# CR09-01/CR10: expected output hashes, ENFORCED by kanji-rom before
# publication. The ROM hash changes only for the standard synthetic ROM2
# DiscLabel/directory tree in the prefix and free tail; the full JFNT chunk
# remains byte-identical to the previous generated image.
EXPECTED_HEX_SHA256 := 9b45714b6445f4d6f5469fc161738f5d9d22fac3fd6e4edaa367bec570a0c764
EXPECTED_ROM_SHA256 := 87b8aa3a44a6503a2d8ca71985a2d5007e3158e32e4e16090446a8e0f3910c58
KANJI_DIR ?= $(BUILD)/kanji-font
KANJI_ARCHIVE := $(KANJI_DIR)/shinonome-0.9.11p1.tar.bz2
KANJI_GENERATIONS := $(KANJI_DIR)/generations
KANJI_CURRENT := $(KANJI_DIR)/current
KANJI_MANIFEST := $(KANJI_CURRENT)/shinonome-0.9.11p1.manifest.json
KANJI_HEX := $(KANJI_CURRENT)/shinonome.hex
KANJI_ROM := $(KANJI_CURRENT)/kanji-rom.bin
KANJI_BDF_FULL := $(KANJI_DIR)/shnmk16.bdf
KANJI_BDF_HALF_ASCII := $(KANJI_DIR)/shnm8x16a.bdf
KANJI_BDF_HALF_KATAKANA := $(KANJI_DIR)/shnm8x16r.bdf
KANJI_ROM_SIZE := 1048576
KANJI_REPRO_DIR := $(KANJI_DIR)/repro2

$(KANJI_DIR):
	mkdir -p $(KANJI_DIR)

# Acquisition + extraction are staged per-invocation, then the three
# BDFs are published into $(KANJI_DIR) by rename. The cached archive
# is written via a unique temp file + rename and is re-verified with
# SHA-256 on every run before use (download failure, local-copy
# failure, HTTPS-mirror failure and checksum mismatch are distinct).
kanji-font: | $(KANJI_DIR)
	@set -e; \
	stage=$$(mktemp -d "$(KANJI_DIR)/.fontstage.XXXXXXXX"); \
	trap 'rm -rf "$$stage"; [ -n "$${tmp:-}" ] && rm -f "$$tmp"' EXIT; \
	tmp=""; \
	if [ -f "$(KANJI_ARCHIVE)" ]; then \
	    echo "kanji-font: reusing cached $(KANJI_ARCHIVE) via verified copy"; \
	    tmp=$$(mktemp "$(KANJI_DIR)/.archive.XXXXXXXX"); \
	    cp "$(KANJI_ARCHIVE)" "$$tmp"; \
	elif [ -n "$(SHINONOME_ARCHIVE_LOCAL)" ]; then \
	    echo "kanji-font: copying local archive $(SHINONOME_ARCHIVE_LOCAL)"; \
	    tmp=$$(mktemp "$(KANJI_DIR)/.archive.XXXXXXXX"); \
	    cp "$(SHINONOME_ARCHIVE_LOCAL)" "$$tmp" || { \
	        echo "error: kanji font LOCAL COPY failed from $(SHINONOME_ARCHIVE_LOCAL)" >&2; \
	        rm -f "$$tmp"; exit 1; }; \
	else \
	    tmp=$$(mktemp "$(KANJI_DIR)/.archive.XXXXXXXX"); \
	    if curl --fail --silent --show-error --max-time 120 -o "$$tmp" "$(SHINONOME_URL)"; then \
	        :; \
	    else \
	        rc=$$?; \
	        if [ -n "$(SHINONOME_URL_HTTPS)" ] && curl --fail --silent --show-error --max-time 120 -o "$$tmp" "$(SHINONOME_URL_HTTPS)"; then \
	            echo "warning: primary DOWNLOAD failed (curl exit $$rc); HTTPS mirror used" >&2; \
	        else \
	            echo "error: kanji font DOWNLOAD failed (curl exit $$rc) from $(SHINONOME_URL)" >&2; \
	            rm -f "$$tmp"; exit $$rc; \
	        fi; \
	    fi; \
	fi; \
	printf '%s  %s\n' '$(SHINONOME_SHA256)' "$$tmp" | sha256sum -c - || { \
	    echo "error: kanji font CHECKSUM mismatch (temp archive)" >&2; \
	    echo "error: expected SHA-256 $(SHINONOME_SHA256); refusing extraction/publication" >&2; \
	    rm -f "$$tmp"; exit 1; }; \
	tar -xjf "$$tmp" -C "$$stage"; \
	mv -Tf "$$tmp" "$(KANJI_ARCHIVE)"; \
	for f in shnmk16.bdf shnm8x16a.bdf shnm8x16r.bdf; do \
	    cp "$$stage/shinonome-0.9.11/bdf/$$f" "$(KANJI_DIR)/.$$f.tmp.$$$$"; \
	    mv "$(KANJI_DIR)/.$$f.tmp.$$$$" "$(KANJI_DIR)/$$f"; \
	done; \
	python3 -c "import os,sys; fd=os.open(sys.argv[1], os.O_RDONLY); os.fsync(fd); os.close(fd)" "$(KANJI_DIR)"; \
	echo "kanji-font: staged BDFs published to $(KANJI_DIR)"

# Transactional official build (CR10-01/02/03): build+verify in a
# unique staging dir, then publish a complete immutable generation
# and swing `current` atomically. Cargo runs --locked (CR10-03).
kanji-rom: kanji-font
	@set -e; \
	stage=$$(mktemp -d "$(KANJI_DIR)/.stage.XXXXXXXX"); \
	gtmp=""; trap 'rm -rf "$$stage"; [ -n "$${gtmp:-}" ] && rm -rf "$$gtmp"' EXIT; \
	python3 tools/bdf_to_kanji_hex.py \
	    --full $(KANJI_BDF_FULL) \
	    --half-ascii $(KANJI_BDF_HALF_ASCII) \
	    --half-katakana $(KANJI_BDF_HALF_KATAKANA) \
	    --out "$$stage/shinonome.hex" \
	    --manifest "$$stage/shinonome-0.9.11p1.manifest.json"; \
	cargo run --locked --release --manifest-path tools/kanji-rom-builder/Cargo.toml -- \
	    --source shinonome --manifest "$$stage/shinonome-0.9.11p1.manifest.json" --strict \
	    "$$stage/shinonome.hex" "$$stage/kanji-rom.bin"; \
	test "$$(wc -c < "$$stage/kanji-rom.bin" | tr -d ' ')" = "$(KANJI_ROM_SIZE)" || { \
	    echo "error: kanji ROM size mismatch in staging (expected $(KANJI_ROM_SIZE) bytes)" >&2; exit 1; }; \
	printf '%s  %s\n' '$(EXPECTED_HEX_SHA256)' "$$stage/shinonome.hex" | sha256sum -c - || { \
	    echo "error: kanji HEX HASH mismatch (expected $(EXPECTED_HEX_SHA256)); refusing publication" >&2; exit 1; }; \
	printf '%s  %s\n' '$(EXPECTED_ROM_SHA256)' "$$stage/kanji-rom.bin" | sha256sum -c - || { \
	    echo "error: kanji ROM HASH mismatch (expected $(EXPECTED_ROM_SHA256)); refusing publication" >&2; exit 1; }; \
	python3 tools/verify_kanji_rom.py --strict-shinonome \
	    --bdf-full $(KANJI_BDF_FULL) --bdf-half-ascii $(KANJI_BDF_HALF_ASCII) \
	    --bdf-half-katakana $(KANJI_BDF_HALF_KATAKANA) \
	    --hex "$$stage/shinonome.hex" --rom "$$stage/kanji-rom.bin"; \
	rom_sha=$$(sha256sum "$$stage/kanji-rom.bin" | awk '{print $$1}'); \
	gen="$(KANJI_GENERATIONS)/$$rom_sha"; \
	mkdir -p "$(KANJI_GENERATIONS)"; \
	verify_gen() { \
	    _g="$$1"; \
	    for f in shinonome.hex shinonome-0.9.11p1.manifest.json kanji-rom.bin; do \
	        [ -f "$$_g/$$f" ] && [ ! -L "$$_g/$$f" ] || return 1; \
	    done; \
	    cmp -s "$$_g/kanji-rom.bin" "$$stage/kanji-rom.bin" || return 1; \
	    cmp -s "$$_g/shinonome.hex" "$$stage/shinonome.hex" || return 1; \
	    cmp -s "$$_g/shinonome-0.9.11p1.manifest.json" "$$stage/shinonome-0.9.11p1.manifest.json" || return 1; \
	    [ -f "$$_g/generation.json" ] && [ ! -L "$$_g/generation.json" ] || return 1; \
	    GEN_DIR="$$_g" ROM_SHA="$$rom_sha" python3 -c "import hashlib,json,os,sys; g=os.environ['GEN_DIR']; man=json.load(open(g+'/generation.json')); ok=man.get('rom_sha256')==os.environ['ROM_SHA'] and set(man.get('files',{}))=={'kanji-rom.bin','shinonome.hex','shinonome-0.9.11p1.manifest.json'} and all(hashlib.sha256(open(g+'/'+k,'rb').read()).hexdigest()==v for k,v in man['files'].items()); sys.exit(0 if ok else 1)" || return 1; \
	    return 0; \
	}; \
	if [ -e "$$gen" ] && ! verify_gen "$$gen"; then \
	    echo "error: existing generation $$gen failed verification (corrupt/incomplete/foreign); refusing publication, current untouched" >&2; \
	    exit 1; \
	fi; \
	if [ ! -d "$$gen" ]; then \
	    gtmp=$$(mktemp -d "$(KANJI_GENERATIONS)/.gen.XXXXXXXX"); \
	    cp "$$stage/shinonome.hex" "$$gtmp/shinonome.hex"; \
	    cp "$$stage/shinonome-0.9.11p1.manifest.json" "$$gtmp/shinonome-0.9.11p1.manifest.json"; \
	    cp "$$stage/kanji-rom.bin" "$$gtmp/kanji-rom.bin"; \
	    python3 -c "import hashlib,json,sys; [print(f, hashlib.sha256(open(f,'rb').read()).hexdigest()) for f in sys.argv[1:]]" "$$gtmp/shinonome.hex" "$$gtmp/shinonome-0.9.11p1.manifest.json" "$$gtmp/kanji-rom.bin" > "$$gtmp/.hashes.tmp"; \
	    python3 -c "import json,sys; lines=[l.split() for l in open(sys.argv[1]) if l.strip()]; files={p.rsplit('/',1)[-1]: h for p,h in lines}; json.dump({'rom_sha256': files['kanji-rom.bin'], 'files': files, 'rom2_standard_filesystem': True, 'source': 'shinonome'}, open(sys.argv[2],'w'), indent=1, sort_keys=True)" "$$gtmp/.hashes.tmp" "$$gtmp/generation.json"; \
	    rm -f "$$gtmp/.hashes.tmp"; \
	    sync "$$gtmp/shinonome.hex" "$$gtmp/shinonome-0.9.11p1.manifest.json" "$$gtmp/kanji-rom.bin" "$$gtmp/generation.json"; \
	    python3 -c "import os,sys; fd=os.open(sys.argv[1], os.O_RDONLY); os.fsync(fd); os.close(fd)" "$$gtmp"; \
	    if ! mv -T "$$gtmp" "$$gen"; then \
	        if [ -d "$$gen" ] && verify_gen "$$gen"; then \
	            echo "kanji-rom: lost publish race to a verified identical generation; cleaning own temp" >&2; \
	            rm -rf "$$gtmp"; \
	        else \
	            echo "error: generation publish rename failed and existing generation is not verified" >&2; \
	            rm -rf "$$gtmp"; exit 1; \
	        fi; \
	    fi; \
	    python3 -c "import os,sys; fd=os.open(sys.argv[1], os.O_RDONLY); os.fsync(fd); os.close(fd)" "$(KANJI_GENERATIONS)"; \
	fi; \
	ln -sfn "generations/$$rom_sha" "$(KANJI_DIR)/.current.tmp.$$$$"; \
	mv -Tf "$(KANJI_DIR)/.current.tmp.$$$$" "$(KANJI_CURRENT)"; \
	python3 -c "import os,sys; fd=os.open(sys.argv[1], os.O_RDONLY); os.fsync(fd); os.close(fd)" "$(KANJI_DIR)"; \
	echo "kanji-rom: published generation $$rom_sha via $(KANJI_CURRENT)"; \
	sha256sum "$$gen/shinonome.hex" "$$gen/shinonome-0.9.11p1.manifest.json" "$$gen/kanji-rom.bin"

# Independent verifier against the published generation.
verify-kanji-rom: kanji-rom
	python3 tools/verify_kanji_rom.py --strict-shinonome \
	    --bdf-full $(KANJI_BDF_FULL) \
	    --bdf-half-ascii $(KANJI_BDF_HALF_ASCII) \
	    --bdf-half-katakana $(KANJI_BDF_HALF_KATAKANA) \
	    --hex $(KANJI_HEX) \
	    --rom $(KANJI_ROM)

# Reproducibility gate (CR10-02): a second, independent build rooted
# at $(KANJI_REPRO_DIR) (its own staging/generations/current), reusing
# the verified archive via SHINONOME_ARCHIVE_LOCAL, byte-compared
# against the published generation.
kanji-rom-repro: kanji-rom
	@$(MAKE) --no-print-directory kanji-rom \
	    KANJI_DIR=$(KANJI_REPRO_DIR) SHINONOME_ARCHIVE_LOCAL=$(KANJI_ARCHIVE)
	@cmp $(KANJI_HEX) $(KANJI_REPRO_DIR)/current/shinonome.hex || { \
	    echo "error: kanji HEX differs between $(KANJI_DIR) and $(KANJI_REPRO_DIR)" >&2; exit 1; }
	@cmp $(KANJI_ROM) $(KANJI_REPRO_DIR)/current/kanji-rom.bin || { \
	    echo "error: kanji ROM differs between $(KANJI_DIR) and $(KANJI_REPRO_DIR)" >&2; exit 1; }
	@echo "kanji-rom-repro: PASS (independent build byte-identical)"
	sha256sum $(KANJI_ROM) $(KANJI_REPRO_DIR)/current/kanji-rom.bin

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

.PHONY: all size disasm clean test test-host test-xbus test-rom test-privacy test-privacy-regression test-privacy-strict test-privacy-release test-privacy-ci test-compare-runs test-homebrew-disc test-biosdevkit test-biosdevkit-gate test-biosdevkit-strict test-sanitize kanji-font kanji-rom verify-kanji-rom kanji-rom-repro
