"""
Yi stage-0 — minimal deterministic AMD64 PE32+ writer (pure Python).
Mirrors src/pe.yi: writes ExeImage directly to a Windows .exe without external linkers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import struct

from asm import ExeImage


IMAGE_BASE = 0x140000000
SECTION_ALIGN = 0x1000
FILE_ALIGN = 0x200
HEADERS_SIZE = 0x400
TEXT_RVA = 0x1000

DOS_STUB = bytes.fromhex(
    "4d5a780001000000040000000000000000000000000000004000000000000000"
    "0000000000000000000000000000000000000000000000000000000078000000"
    "0e1fba0e00b409cd21b8014ccd21546869732070726f6772616d2063616e6e"
    "6f742062652072756e20696e20444f53206d6f64652e240000"
)

RUNTIME_KERNEL32 = {
    "ExitProcess", "GetStdHandle", "WriteFile", "CreateFileA",
    "ReadFile", "SetFilePointer", "CloseHandle", "GetFileSize",
    "GetCommandLineA", "HeapAlloc", "GetProcessHeap",
}


@dataclass
class PeImport:
    name: str
    dll: str
    thunk_offset: int = 0
    hint_offset: int = 0
    iat_offset: int = 0


@dataclass
class PeDll:
    name: str
    items: list[PeImport] = field(default_factory=list)
    ilt_offset: int = 0
    iat_offset: int = 0
    name_offset: int = 0


def _align(value: int, alignment: int) -> int:
    return ((value + alignment - 1) // alignment) * alignment


def _pad(buf: bytearray, alignment: int, fill: int) -> None:
    target = _align(len(buf), alignment)
    if target > len(buf):
        buf.extend(bytes([fill]) * (target - len(buf)))


def _collect_imports(image: ExeImage, externs) -> list[PeImport]:
    declared = {decl.name: decl.library for decl in externs}
    seen: set[str] = set()
    imports: list[PeImport] = []
    for reloc in image.relocs:
        sym = image.symbols[reloc.symbol_index]
        if sym.external and sym.name not in seen:
            dll = declared.get(sym.name) or ("KERNEL32.dll" if sym.name in RUNTIME_KERNEL32 else "")
            if not dll:
                raise RuntimeError(f"pe: unknown external symbol: {sym.name}")
            seen.add(sym.name)
            imports.append(PeImport(name=sym.name, dll=dll))
    return imports


def _group_dlls(imports: list[PeImport]) -> list[PeDll]:
    groups: list[PeDll] = []
    by_name: dict[str, PeDll] = {}
    for item in imports:
        group = by_name.get(item.dll)
        if group is None:
            group = PeDll(name=item.dll)
            by_name[item.dll] = group
            groups.append(group)
        group.items.append(item)
    return groups


def _add_thunks(image: ExeImage, imports: list[PeImport]) -> None:
    _pad(image.text, 16, 0xCC)
    for item in imports:
        item.thunk_offset = len(image.text)
        image.text.extend(b"\xFF\x25\x00\x00\x00\x00" + b"\x00" * 10)


def _build_idata(dlls: list[PeDll], rdata_rva: int) -> bytearray:
    out = bytearray((len(dlls) + 1) * 20)
    for group in dlls:
        group.ilt_offset = len(out)
        out.extend(bytes((len(group.items) + 1) * 8))
    for group in dlls:
        group.iat_offset = len(out)
        for item in group.items:
            item.iat_offset = len(out)
            out.extend(bytes(8))
        out.extend(bytes(8))
    for group in dlls:
        for item in group.items:
            item.hint_offset = len(out)
            out.extend(b"\x00\x00" + item.name.encode("ascii") + b"\x00")
            if len(out) & 1:
                out.append(0)
        group.name_offset = len(out)
        out.extend(group.name.encode("ascii") + b"\x00")

    for i, group in enumerate(dlls):
        struct.pack_into("<I", out, i * 20, rdata_rva + group.ilt_offset)
        struct.pack_into("<I", out, i * 20 + 12, rdata_rva + group.name_offset)
        struct.pack_into("<I", out, i * 20 + 16, rdata_rva + group.iat_offset)
        for j, item in enumerate(group.items):
            hint_rva = rdata_rva + item.hint_offset
            struct.pack_into("<Q", out, group.ilt_offset + j * 8, hint_rva)
            struct.pack_into("<Q", out, group.iat_offset + j * 8, hint_rva)
    return out


def _patch_relocs(image: ExeImage, imports: list[PeImport], rdata_rva: int, data_rva: int) -> None:
    import_map = {item.name: item for item in imports}
    for item in imports:
        disp = rdata_rva + item.iat_offset - (TEXT_RVA + item.thunk_offset + 6)
        struct.pack_into("<i", image.text, item.thunk_offset + 2, disp)

    for reloc in image.relocs:
        sym = image.symbols[reloc.symbol_index]
        if sym.external:
            target = TEXT_RVA + import_map[sym.name].thunk_offset
        elif sym.section == 1:
            target = TEXT_RVA + sym.offset
        elif sym.section == 2:
            target = data_rva + sym.offset
        else:
            raise RuntimeError(f"pe: symbol has no section: {sym.name}")

        out = image.data if reloc.section == 2 else image.text
        src_rva = data_rva if reloc.section == 2 else TEXT_RVA
        if reloc.kind in (1, 2):
            disp = target + reloc.addend - (src_rva + reloc.offset + 4)
            struct.pack_into("<i", out, reloc.offset, disp)
        elif reloc.kind == 3:
            struct.pack_into("<Q", out, reloc.offset, IMAGE_BASE + target + reloc.addend)
        else:
            raise RuntimeError(f"pe: unknown relocation kind: {reloc.kind}")


def pe_build_exe(image: ExeImage, externs) -> bytes:
    imports = _collect_imports(image, externs)
    dlls = _group_dlls(imports)
    _add_thunks(image, imports)

    rdata_rva = _align(TEXT_RVA + len(image.text), SECTION_ALIGN)
    rdata = _build_idata(dlls, rdata_rva)
    data_rva = _align(rdata_rva + len(rdata), SECTION_ALIGN)
    _patch_relocs(image, imports, rdata_rva, data_rva)

    sections = [
        (".text",  TEXT_RVA,  len(image.text), 0x60000020),
        (".rdata", rdata_rva, len(rdata),      0x40000040),
        (".data",  data_rva,  len(image.data), 0xC0000040),
    ]
    text_raw = _align(len(image.text), FILE_ALIGN)
    rdata_raw = _align(len(rdata), FILE_ALIGN)
    data_raw = _align(len(image.data), FILE_ALIGN)
    image_size = _align(data_rva + len(image.data), SECTION_ALIGN)

    out = bytearray(DOS_STUB)
    out.extend(b"PE\x00\x00")
    out.extend(struct.pack("<HHIIIHH", 0x8664, 3, 0, 0, 0, 240, 0x0022))
    out.extend(struct.pack("<HBB", 0x020B, 0, 0))
    out.extend(struct.pack("<III", text_raw, rdata_raw + data_raw, 0))
    out.extend(struct.pack("<II", TEXT_RVA + image.entry_offset, TEXT_RVA))
    out.extend(struct.pack("<Q", IMAGE_BASE))
    out.extend(struct.pack("<II", SECTION_ALIGN, FILE_ALIGN))
    out.extend(struct.pack("<HHHHHH", 6, 0, 0, 0, 6, 0))
    out.extend(struct.pack("<IIII", 0, image_size, HEADERS_SIZE, 0))
    out.extend(struct.pack("<HH", 3, 0x0100))  # WINDOWS_CUI, NX_COMPAT (fixed base)
    out.extend(struct.pack("<QQQQ", 0x100000, 0x1000, 0x100000, 0x1000))
    out.extend(struct.pack("<II", 0, 16))

    iat_start = dlls[0].iat_offset if dlls else 0
    iat_end = (dlls[-1].iat_offset + (len(dlls[-1].items) + 1) * 8) if dlls else 0
    for i in range(16):
        if i == 1:
            out.extend(struct.pack("<II", rdata_rva, (len(dlls) + 1) * 20))
        elif i == 12:
            out.extend(struct.pack("<II", rdata_rva + iat_start, iat_end - iat_start))
        else:
            out.extend(struct.pack("<II", 0, 0))

    raw_offset = HEADERS_SIZE
    for name, rva, vsize, flags in sections:
        raw_size = _align(vsize, FILE_ALIGN)
        out.extend(struct.pack("<8sIIIIIIHHI", name.encode("ascii").ljust(8, b"\x00"),
                               vsize, rva, raw_size, raw_offset, 0, 0, 0, 0, flags))
        raw_offset += raw_size
    out.extend(bytes(HEADERS_SIZE - len(out)))

    out.extend(image.text)
    _pad(out, FILE_ALIGN, 0xCC)
    out.extend(rdata)
    _pad(out, FILE_ALIGN, 0)
    out.extend(image.data)
    _pad(out, FILE_ALIGN, 0)
    return bytes(out)


def pe_write_exe(path: str, image: ExeImage, externs) -> int:
    data = pe_build_exe(image, externs)
    with open(path, "wb") as f:
        f.write(data)
    return len(data)
