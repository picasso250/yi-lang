"""
Yi stage-0 — minimal deterministic static Linux x86-64 ELF64 writer (pure Python).
Mirrors src/elf.yi: writes ExeImage directly to a runnable Linux ELF executable
with zero libc, zero dynamic linker, and zero external tools.
"""

from __future__ import annotations

import os
import struct

from asm import ExeImage


BASE_VA = 0x400000
HEADER_PAD = 0x100
TEXT_VA = BASE_VA + HEADER_PAD
PAGE_SIZE = 0x1000


def _align(value: int, alignment: int) -> int:
    return ((value + alignment - 1) // alignment) * alignment


def _symbol_va(sym, data_va: int) -> int:
    if sym.section == 1:
        return TEXT_VA + sym.offset
    if sym.section == 2:
        return data_va + sym.offset
    raise RuntimeError(f"elf: symbol has no section: {sym.name}")


def _patch_relocs(image: ExeImage, data_va: int) -> None:
    for reloc in image.relocs:
        sym = image.symbols[reloc.symbol_index]
        if sym.external:
            raise RuntimeError(f"elf: extern DLL symbol not supported on linux target: {sym.name}")
        target = _symbol_va(sym, data_va)
        source_va = TEXT_VA if reloc.section == 1 else data_va
        buf = image.text if reloc.section == 1 else image.data
        if reloc.kind in (1, 2):
            if reloc.offset < 0 or reloc.offset + 4 > len(buf):
                raise RuntimeError("elf: rel32 offset out of bounds")
            struct.pack_into("<I", buf, reloc.offset, (target + reloc.addend - (source_va + reloc.offset + 4)) & 0xFFFFFFFF)
        elif reloc.kind == 3:
            if reloc.offset < 0 or reloc.offset + 8 > len(buf):
                raise RuntimeError("elf: abs64 offset out of bounds")
            struct.pack_into("<Q", buf, reloc.offset, (target + reloc.addend) & 0xFFFFFFFFFFFFFFFF)
        else:
            raise RuntimeError(f"elf: unknown relocation kind: {reloc.kind}")


def elf_build_exe(image: ExeImage) -> bytes:
    text_end = HEADER_PAD + len(image.text)
    data_off = _align(text_end, PAGE_SIZE)
    data_va = BASE_VA + data_off
    _patch_relocs(image, data_va)

    out = bytearray()
    # Elf64_Ehdr (64 bytes)
    out.extend(b"\x7fELF\x02\x01\x01" + b"\x00" * 9)
    out.extend(struct.pack(
        "<HHIQQQIHHHHHH",
        2,                                  # e_type: ET_EXEC
        0x3E,                               # e_machine: EM_X86_64
        1,                                  # e_version: EV_CURRENT
        TEXT_VA + image.entry_offset,       # e_entry
        64,                                 # e_phoff
        0,                                  # e_shoff
        0,                                  # e_flags
        64,                                 # e_ehsize
        56,                                 # e_phentsize
        2,                                  # e_phnum
        0,                                  # e_shentsize
        0,                                  # e_shnum
        0,                                  # e_shstrndx
    ))
    # Segment 0: PT_LOAD (PF_R | PF_X = 5) covering headers + .text
    out.extend(struct.pack(
        "<IIQQQQQQ",
        1,          # p_type: PT_LOAD
        5,          # p_flags: PF_R | PF_X
        0,          # p_offset
        BASE_VA,    # p_vaddr
        BASE_VA,    # p_paddr
        text_end,   # p_filesz
        text_end,   # p_memsz
        PAGE_SIZE,  # p_align
    ))
    # Segment 1: PT_LOAD (PF_R | PF_W = 6) covering .data
    out.extend(struct.pack(
        "<IIQQQQQQ",
        1,                # p_type: PT_LOAD
        6,                # p_flags: PF_R | PF_W
        data_off,         # p_offset
        data_va,          # p_vaddr
        data_va,          # p_paddr
        len(image.data),  # p_filesz
        len(image.data),  # p_memsz
        PAGE_SIZE,        # p_align
    ))
    # Pad headers to HEADER_PAD (0x100)
    out.extend(b"\x00" * (HEADER_PAD - len(out)))
    out.extend(image.text)
    out.extend(b"\x00" * (data_off - len(out)))
    out.extend(image.data)
    return bytes(out)


def elf_write_exe(path: str, image: ExeImage) -> int:
    data = elf_build_exe(image)
    with open(path, "wb") as f:
        f.write(data)
    try:
        os.chmod(path, 0o755)
    except OSError:
        pass
    return len(data)
