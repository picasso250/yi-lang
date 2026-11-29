#!/usr/bin/env python3
"""Intent tests for the Yi stage-0 declaration surface."""

from pathlib import Path
import tempfile

from ast_nodes import EmbedNode
from codegen import Emitter
from lexer import LexError, lex
from parser import ParseError, Parser


def parse(source):
    return Parser(lex(source)).parse_program()


def expect_rejected(source):
    try:
        parse(source)
    except (LexError, ParseError):
        return
    raise AssertionError(f"source unexpectedly accepted:\n{source}")


def expect_codegen_rejected(source, message, output):
    emitter = Emitter(output)
    try:
        emitter.emit_program(parse(source))
    except RuntimeError as error:
        assert message in str(error)
    else:
        raise AssertionError(f"source unexpectedly compiled:\n{source}")
    finally:
        emitter.close()


def main():
    program = parse("type Point {\nx: i64\n}\nfun main(): void {\n}\n")
    assert len(program.structs) == 1
    assert program.structs[0].name == "Point"

    expect_rejected("struct Point {\nx: i64\n}\nfun main(): void {\n}\n")
    expect_rejected("type Expr = Lit | Add\nfun main(): void {\n}\n")

    parse("fun choose(x: i64): i64 {\nfor x {\nret x\n}\nret 0\n}\n")
    early = parse('extern "kernel32.dll" fun GetCurrentProcessId(): i64\nfun main(): void {\n}\n')
    assert early.externs[0].library == "kernel32.dll"
    assert early.externs[0].ret_type == "i64"
    expect_rejected('extern "kernel32.dll" fun Sleep(ms: str): void\n')
    expect_rejected('extern "" fun Sleep(ms: i64): void\n')
    expect_rejected("fun main(): void {\nos.Sleep(1)\n}\n")
    expect_rejected("fun main(): void {\nreturn\n}\n")
    expect_rejected("fun main(): void {\nwhile 1 {\n}\n}\n")

    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "main.yi"
        resource = root / "asset.bin"
        resource.write_bytes(b"A\x00B")
        program = Parser(
            lex('fun main(): void {\nlet data = embed("asset.bin")\n}\n'),
            str(source),
        ).parse_program()
        embedded = program.funcs[0].body.stmts[0].value
        assert isinstance(embedded, EmbedNode)
        assert embedded.data == b"A\x00B"
        try:
            Parser(
                lex('fun main(): void {\nlet data = embed("missing.bin")\n}\n'),
                str(source),
            ).parse_program()
        except ParseError as error:
            assert "embed file not found: missing.bin" in str(error)
        else:
            raise AssertionError("missing embed file unexpectedly accepted")
        expect_codegen_rejected(
            'fun main(): void {\nwrite_file("out", "text")\n}\n',
            "write_file expects (str, u8[])",
            root / "invalid-write.asm",
        )
        expect_codegen_rejected(
            'fun main(): void {\nextend("dst", "src")\n}\n',
            "extend expects (u8[], u8[] | str)",
            root / "invalid-extend-dst-str.asm",
        )
        expect_codegen_rejected(
            'fun main(): void {\nlet a = new i64[]\nextend(a, "src")\n}\n',
            "extend expects (u8[], u8[] | str)",
            root / "invalid-extend-dst-i64.asm",
        )
        expect_codegen_rejected(
            'fun main(): void {\nlet a = new u8[]\nlet b = new i64[]\nextend(a, b)\n}\n',
            "extend expects (u8[], u8[] | str)",
            root / "invalid-extend-src-i64.asm",
        )
        expect_codegen_rejected(
            'fun main(): void {\nlet a = new u8[]\nextend(a)\n}\n',
            "extend expects (u8[], u8[] | str)",
            root / "invalid-extend-arity.asm",
        )
    print("stage-0 surface passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
