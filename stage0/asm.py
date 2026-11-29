"""
Yi stage-0 — private x86-64 NASM-subset assembler (pure Python).
Mirrors src/asm.yi: accepts code emitted by stage0/codegen.py and runtime/*.asm.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import struct


REGS: dict[str, tuple[int, int]] = {
    "rax": (0, 64), "eax": (0, 32), "al": (0, 8),
    "rcx": (1, 64), "ecx": (1, 32), "cl": (1, 8),
    "rdx": (2, 64), "edx": (2, 32), "dl": (2, 8),
    "rbx": (3, 64), "ebx": (3, 32), "bl": (3, 8),
    "rsp": (4, 64), "esp": (4, 32),
    "rbp": (5, 64), "ebp": (5, 32),
    "rsi": (6, 64), "esi": (6, 32),
    "rdi": (7, 64), "edi": (7, 32),
    "r8":  (8, 64), "r8d":  (8, 32), "r8b":  (8, 8),
    "r9":  (9, 64), "r9d":  (9, 32), "r9b":  (9, 8),
    "r10": (10, 64), "r10d": (10, 32), "r10b": (10, 8),
    "r11": (11, 64), "r11d": (11, 32), "r11b": (11, 8),
}

ALU_EXT = {"add": 0, "or": 1, "and": 4, "sub": 5, "xor": 6, "cmp": 7}
ALU_LOAD_OP = {"add": 0x03, "or": 0x0B, "and": 0x23, "sub": 0x2B, "xor": 0x33, "cmp": 0x3B}
ALU_STORE_OP = {"add": 0x01, "or": 0x09, "and": 0x21, "sub": 0x29, "xor": 0x31, "cmp": 0x39}
JUMP_CC = {"je": 0x84, "jz": 0x84, "jne": 0x85, "jnz": 0x85, "jns": 0x89, "jl": 0x8C, "jge": 0x8D, "jle": 0x8E, "jg": 0x8F}
SET_CC = {"sete": 0x94, "setne": 0x95, "setl": 0x9C, "setge": 0x9D, "setle": 0x9E, "setg": 0x9F}
SCALE_BITS = {1: 0, 2: 1, 4: 2, 8: 3}


@dataclass
class AsmSymbol:
    name: str
    section: int = 0
    offset: int = 0
    external: bool = False
    defined: bool = False


@dataclass
class AsmReloc:
    section: int
    offset: int
    kind: int          # 1 = rel32 branch/call, 2 = rel32 RIP mem, 3 = abs64 dq
    symbol_index: int
    addend: int = 0


@dataclass
class AsmOperand:
    kind: int = 0      # 0 = empty, 1 = reg, 2 = imm, 3 = mem, 4 = symbol
    width: int = 0
    reg: int = -1
    imm: int = 0
    symbol: str = ""
    base: int = -1
    index: int = -1
    scale: int = 1
    disp: int = 0


@dataclass
class ExeImage:
    text: bytearray = field(default_factory=bytearray)
    data: bytearray = field(default_factory=bytearray)
    symbols: list[AsmSymbol] = field(default_factory=list)
    symbol_map: dict[str, int] = field(default_factory=dict)
    relocs: list[AsmReloc] = field(default_factory=list)
    entry_offset: int = 0
    section: int = 0   # 1 = .text, 2 = .data
    scope: str = ""


def _parse_int(text: str) -> int | None:
    if not text:
        return None
    try:
        return int(text, 0)
    except ValueError:
        return None


def _qualify(image: ExeImage, name: str) -> str:
    return f"{image.scope}{name}" if name.startswith(".") else name


def _buf(image: ExeImage) -> bytearray:
    if image.section == 1:
        return image.text
    if image.section == 2:
        return image.data
    raise RuntimeError("assembler: bytes outside a section")


def _emit_u8(image: ExeImage, v: int) -> None:
    _buf(image).append(v & 0xFF)


def _emit_u32(image: ExeImage, v: int) -> None:
    _buf(image).extend(struct.pack("<I", v & 0xFFFFFFFF))


def _emit_u64(image: ExeImage, v: int) -> None:
    _buf(image).extend(struct.pack("<Q", v & 0xFFFFFFFFFFFFFFFF))


def _intern(image: ExeImage, name: str) -> int:
    idx = image.symbol_map.get(name)
    if idx is not None:
        return idx
    idx = len(image.symbols)
    image.symbols.append(AsmSymbol(name=name))
    image.symbol_map[name] = idx
    return idx


def _define(image: ExeImage, raw_name: str) -> None:
    name = _qualify(image, raw_name)
    sym = image.symbols[_intern(image, name)]
    if sym.defined and not sym.external:
        raise RuntimeError(f"assembler: duplicate symbol: {name}")
    sym.section = image.section
    sym.offset = len(_buf(image))
    sym.external = False
    sym.defined = True
    if raw_name and not raw_name.startswith("."):
        image.scope = raw_name
    if name == "_start":
        image.entry_offset = sym.offset


def _extern(image: ExeImage, name: str) -> None:
    sym = image.symbols[_intern(image, name)]
    if not sym.defined:
        sym.external = True
        sym.defined = True


def _reloc(image: ExeImage, kind: int, symbol: str, addend: int = 0) -> None:
    image.relocs.append(AsmReloc(
        section=image.section,
        offset=len(_buf(image)),
        kind=kind,
        symbol_index=_intern(image, symbol),
        addend=addend,
    ))


def _parse_mem(image: ExeImage, text: str, width: int) -> AsmOperand:
    op = AsmOperand(kind=3, width=width)
    compact = "".join(text.split())
    start = compact.find("[")
    stop = compact.find("]")
    if start < 0 or stop <= start:
        raise RuntimeError(f"assembler: bad memory operand: {text}")
    body = compact[start + 1:stop]
    if body.startswith("rel"):
        body = body[3:]
    pos = 0
    sign = 1
    while pos < len(body):
        if body[pos] == "+":
            sign = 1
            pos += 1
        elif body[pos] == "-":
            sign = -1
            pos += 1
        end = pos
        while end < len(body) and body[end] not in "+-":
            end += 1
        term = body[pos:end]
        if "*" in term:
            rn, sc = term.split("*", 1)
            if rn not in REGS or sign < 0:
                raise RuntimeError(f"assembler: bad index operand: {text}")
            op.index = REGS[rn][0]
            op.scale = int(sc, 0)
        elif term in REGS:
            reg_id = REGS[term][0]
            if op.base < 0:
                op.base = reg_id
            else:
                op.index = reg_id
                op.scale = 1
        elif (num := _parse_int(term)) is not None:
            op.disp += sign * num
        else:
            if op.symbol or sign < 0:
                raise RuntimeError(f"assembler: bad symbol operand: {text}")
            op.symbol = _qualify(image, term)
        pos = end
    return op


def _parse_operand(image: ExeImage, raw: str) -> AsmOperand:
    text = raw.strip()
    width = 0
    for prefix, w in (("byte ", 8), ("dword ", 32), ("qword ", 64)):
        if text.startswith(prefix):
            width = w
            text = text[len(prefix):].strip()
            break
    if "[" in text:
        return _parse_mem(image, text, width)
    if text in REGS:
        reg, rwidth = REGS[text]
        return AsmOperand(kind=1, width=rwidth, reg=reg)
    if (num := _parse_int(text)) is not None:
        return AsmOperand(kind=2, imm=num)
    return AsmOperand(kind=4, symbol=_qualify(image, text))


def _rex_bits(width: int, reg: int, index: int, base: int) -> int:
    rex = 0x40
    if width == 64:
        rex |= 8
    if reg >= 8:
        rex |= 4
    if index >= 8:
        rex |= 2
    if base >= 8:
        rex |= 1
    return rex


def _emit_rex(image: ExeImage, rex: int, force: bool = False) -> None:
    if rex != 0x40 or force:
        _emit_u8(image, rex)


def _force_rex8(op: AsmOperand) -> bool:
    return op.kind == 1 and op.width == 8 and op.reg >= 4


def _emit_modrm(image: ExeImage, mod: int, reg: int, rm: int) -> None:
    _emit_u8(image, (mod << 6) | ((reg & 7) << 3) | (rm & 7))


def _emit_rm(image: ExeImage, reg_field: int, op: AsmOperand) -> None:
    if op.kind == 1:
        _emit_modrm(image, 3, reg_field, op.reg)
        return
    if op.kind != 3:
        raise RuntimeError("assembler: expected register or memory operand")
    if op.symbol:
        if op.base >= 0 or op.index >= 0:
            raise RuntimeError("assembler: symbol plus register is unsupported")
        _emit_modrm(image, 0, reg_field, 5)
        _reloc(image, 2, op.symbol, op.disp)
        _emit_u32(image, 0)
        return
    base = op.base
    if base < 0:
        raise RuntimeError("assembler: memory operand has no base")
    need_sib = op.index >= 0 or (base & 7) == 4
    if op.disp == 0 and (base & 7) != 5:
        mod = 0
    elif -128 <= op.disp <= 127:
        mod = 1
    else:
        mod = 2
    if need_sib:
        _emit_modrm(image, mod, reg_field, 4)
        index = op.index if op.index >= 0 else 4
        scale = SCALE_BITS.get(op.scale)
        if scale is None:
            raise RuntimeError(f"assembler: bad memory scale: {op.scale}")
        _emit_u8(image, (scale << 6) | ((index & 7) << 3) | (base & 7))
    else:
        _emit_modrm(image, mod, reg_field, base)
    if mod == 1:
        _emit_u8(image, op.disp)
    elif mod == 2 or (mod == 0 and (base & 7) == 5):
        _emit_u32(image, op.disp)


def _emit_opcode_rm(image: ExeImage, opcode: int, reg: int, rm: AsmOperand) -> None:
    base = rm.base if rm.kind == 3 else rm.reg
    index = rm.index if rm.kind == 3 else -1
    _emit_rex(image, _rex_bits(rm.width, reg, index, base), _force_rex8(rm))
    _emit_u8(image, opcode)
    _emit_rm(image, reg, rm)


def _eff_width(a: AsmOperand, b: AsmOperand) -> int:
    return a.width or b.width or 64


def _emit_mov(image: ExeImage, dst: AsmOperand, src: AsmOperand) -> None:
    width = _eff_width(dst, src)
    if dst.kind == 1 and src.kind == 2:
        _emit_rex(image, _rex_bits(width, 0, -1, dst.reg), _force_rex8(dst))
        if width == 8:
            _emit_u8(image, 0xB0 + (dst.reg & 7))
            _emit_u8(image, src.imm)
        elif width == 32:
            _emit_u8(image, 0xB8 + (dst.reg & 7))
            _emit_u32(image, src.imm)
        else:
            _emit_u8(image, 0xB8 + (dst.reg & 7))
            _emit_u64(image, src.imm)
        return
    if dst.kind == 1 and src.kind in (1, 3):
        src.width = width
        _emit_opcode_rm(image, 0x8A if width == 8 else 0x8B, dst.reg, src)
        return
    if dst.kind == 3 and src.kind == 1:
        _emit_rex(image, _rex_bits(width, src.reg, dst.index, dst.base), _force_rex8(src))
        _emit_u8(image, 0x88 if width == 8 else 0x89)
        _emit_rm(image, src.reg, dst)
        return
    if dst.kind == 3 and src.kind == 2:
        reloc_count = len(image.relocs)
        dst.width = width
        _emit_opcode_rm(image, 0xC6 if width == 8 else 0xC7, 0, dst)
        if len(image.relocs) > reloc_count:
            image.relocs[reloc_count].addend -= 1 if width == 8 else 4
        if width == 8:
            _emit_u8(image, src.imm)
        else:
            _emit_u32(image, src.imm)
        return
    raise RuntimeError("assembler: unsupported mov operands")


def _emit_alu(image: ExeImage, name: str, dst: AsmOperand, src: AsmOperand) -> None:
    width = _eff_width(dst, src)
    if src.kind == 2 and dst.kind in (1, 3):
        if width == 8:
            opcode = 0x80
        elif -128 <= src.imm <= 127:
            opcode = 0x83
        else:
            opcode = 0x81
        reloc_count = len(image.relocs)
        dst.width = width
        _emit_opcode_rm(image, opcode, ALU_EXT[name], dst)
        if len(image.relocs) > reloc_count:
            image.relocs[reloc_count].addend -= 1 if opcode in (0x80, 0x83) else 4
        if opcode in (0x80, 0x83):
            _emit_u8(image, src.imm)
        else:
            _emit_u32(image, src.imm)
        return
    if dst.kind == 1 and src.kind in (1, 3):
        src.width = width
        opcode = ALU_LOAD_OP[name] - (1 if width == 8 else 0)
        _emit_opcode_rm(image, opcode, dst.reg, src)
        return
    if dst.kind == 3 and src.kind == 1:
        _emit_rex(image, _rex_bits(width, src.reg, dst.index, dst.base), _force_rex8(src))
        opcode = ALU_STORE_OP[name] - (1 if width == 8 else 0)
        _emit_u8(image, opcode)
        _emit_rm(image, src.reg, dst)
        return
    raise RuntimeError(f"assembler: unsupported {name} operands")


def _emit_instruction(image: ExeImage, name: str, a: AsmOperand, b: AsmOperand) -> None:
    count = (1 if a.kind else 0) + (1 if b.kind else 0)
    if name == "mov" and count == 2:
        _emit_mov(image, a, b)
    elif name == "lea" and count == 2:
        if a.kind != 1 or b.kind != 3:
            raise RuntimeError("assembler: unsupported lea operands")
        b.width = a.width
        _emit_opcode_rm(image, 0x8D, a.reg, b)
    elif name == "movzx" and count == 2:
        if a.kind != 1 or b.kind not in (1, 3):
            raise RuntimeError("assembler: unsupported movzx operands")
        base = b.base if b.kind == 3 else b.reg
        index = b.index if b.kind == 3 else -1
        _emit_rex(image, _rex_bits(a.width, a.reg, index, base), _force_rex8(b))
        _emit_u8(image, 0x0F)
        _emit_u8(image, 0xB6)
        _emit_rm(image, a.reg, b)
    elif name in ALU_EXT and count == 2:
        _emit_alu(image, name, a, b)
    elif name == "test" and count == 2:
        width = _eff_width(a, b)
        if a.kind not in (1, 3) or b.kind != 1:
            raise RuntimeError("assembler: unsupported test operands")
        base = a.base if a.kind == 3 else a.reg
        _emit_rex(image, _rex_bits(width, b.reg, a.index, base), _force_rex8(b))
        _emit_u8(image, 0x84 if width == 8 else 0x85)
        _emit_rm(image, b.reg, a)
    elif name == "imul" and count == 2:
        if a.kind != 1:
            raise RuntimeError("assembler: unsupported imul destination")
        if b.kind == 2:
            _emit_rex(image, _rex_bits(a.width, a.reg, -1, a.reg))
            if -128 <= b.imm <= 127:
                _emit_u8(image, 0x6B)
                _emit_modrm(image, 3, a.reg, a.reg)
                _emit_u8(image, b.imm)
            else:
                _emit_u8(image, 0x69)
                _emit_modrm(image, 3, a.reg, a.reg)
                _emit_u32(image, b.imm)
        elif b.kind in (1, 3):
            base = b.base if b.kind == 3 else b.reg
            _emit_rex(image, _rex_bits(a.width, a.reg, b.index, base))
            _emit_u8(image, 0x0F)
            _emit_u8(image, 0xAF)
            _emit_rm(image, a.reg, b)
        else:
            raise RuntimeError("assembler: unsupported imul operands")
    elif name == "call" and count == 1:
        if a.kind != 4:
            raise RuntimeError("assembler: call target must be a symbol")
        _emit_u8(image, 0xE8)
        _reloc(image, 1, a.symbol)
        _emit_u32(image, 0)
    elif name == "jmp" or name in JUMP_CC:
        if a.kind != 4:
            raise RuntimeError("assembler: jump target must be a label")
        if name == "jmp":
            _emit_u8(image, 0xE9)
        else:
            _emit_u8(image, 0x0F)
            _emit_u8(image, JUMP_CC[name])
        _reloc(image, 1, a.symbol)
        _emit_u32(image, 0)
    elif name in SET_CC and count == 1:
        if a.kind != 1 or a.width != 8:
            raise RuntimeError(f"assembler: unsupported {name}")
        _emit_rex(image, _rex_bits(8, 0, -1, a.reg), _force_rex8(a))
        _emit_u8(image, 0x0F)
        _emit_u8(image, SET_CC[name])
        _emit_modrm(image, 3, 0, a.reg)
    elif name in ("shl", "shr", "sar") and count == 2:
        if b.kind != 1 or b.reg != 1 or b.width != 8:
            raise RuntimeError("assembler: shift count must be cl")
        ext = {"shl": 4, "shr": 5, "sar": 7}[name]
        _emit_opcode_rm(image, 0xD3, ext, a)
    elif name in ("inc", "dec") and count == 1:
        a.width = a.width or 64
        _emit_opcode_rm(image, 0xFF, 0 if name == "inc" else 1, a)
    elif name in ("div", "idiv", "neg") and count == 1:
        ext = {"neg": 3, "div": 6, "idiv": 7}[name]
        _emit_opcode_rm(image, 0xF7, ext, a)
    elif name in ("push", "pop") and count == 1 and a.kind == 1:
        if a.reg >= 8:
            _emit_u8(image, 0x41)
        _emit_u8(image, (0x50 if name == "push" else 0x58) + (a.reg & 7))
    elif name == "ret" and count == 0:
        _emit_u8(image, 0xC3)
    elif name == "cqo" and count == 0:
        _emit_u8(image, 0x48)
        _emit_u8(image, 0x99)
    elif name == "syscall" and count == 0:
        _emit_u8(image, 0x0F)
        _emit_u8(image, 0x05)
    elif name == "rep" and count == 1 and a.kind == 4 and a.symbol == "stosd":
        _emit_u8(image, 0xF3)
        _emit_u8(image, 0xAB)
    else:
        raise RuntimeError(f"assembler: unsupported instruction: {name}")


def _emit_data_value(image: ExeImage, width: int, raw: str) -> None:
    text = raw.strip()
    num = _parse_int(text)
    if num is not None:
        if width == 1:
            _emit_u8(image, num)
        elif width == 4:
            _emit_u32(image, num)
        else:
            _emit_u64(image, num)
        return
    if width != 8:
        raise RuntimeError(f"assembler: symbol data value must be dq: {text}")
    _reloc(image, 3, _qualify(image, text))
    _emit_u64(image, 0)


def _parse_data(image: ExeImage, line: str) -> bool:
    parts = line.split(None, 1)
    name = parts[0]
    args = parts[1].strip() if len(parts) > 1 else ""
    if name == "times":
        tparts = args.split(None, 2)
        if len(tparts) != 3 or tparts[1] not in ("db", "dd", "dq"):
            raise RuntimeError(f"assembler: bad times directive: {line}")
        count = int(tparts[0], 0)
        width = {"db": 1, "dd": 4, "dq": 8}[tparts[1]]
        for _ in range(count):
            _emit_data_value(image, width, tparts[2])
        return True
    width = {"db": 1, "dd": 4, "dq": 8}.get(name, 0)
    if not width:
        return False
    for item in args.split(","):
        _emit_data_value(image, width, item)
    return True


def assemble_text(src: str) -> ExeImage:
    image = ExeImage()
    for raw in src.splitlines():
        line = raw.split(";", 1)[0].strip()
        if not line or line.startswith("global ") or line == "default rel":
            continue
        if line.startswith("extern "):
            _extern(image, line[7:].strip())
            continue
        if line == "section .text":
            image.section = 1
            image.scope = ""
            continue
        if line == "section .data":
            image.section = 2
            image.scope = ""
            continue
        if line.endswith(":"):
            _define(image, line[:-1].strip())
            continue
        if _parse_data(image, line):
            continue
        if image.section != 1:
            raise RuntimeError(f"assembler: instruction outside .text: {line}")
        parts = line.split(None, 1)
        name = parts[0]
        args = parts[1].strip() if len(parts) > 1 else ""
        if not args:
            a, b = AsmOperand(), AsmOperand()
        elif "," in args:
            left, right = args.split(",", 1)
            a, b = _parse_operand(image, left), _parse_operand(image, right)
        else:
            a, b = _parse_operand(image, args), AsmOperand()
        _emit_instruction(image, name, a, b)

    for reloc in image.relocs:
        sym = image.symbols[reloc.symbol_index]
        if not sym.defined:
            raise RuntimeError(f"assembler: undefined symbol: {sym.name}")
    return image
