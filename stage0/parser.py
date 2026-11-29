"""
Epic stage-0 — recursive-descent parser
Consumes tokens from lexer, produces AST dataclass nodes.
"""

from ast_nodes import *
from pathlib import Path


class ParseError(Exception):
    def __init__(self, msg, line=None):
        prefix = f"Parse error line {line}: " if line else "Parse error: "
        super().__init__(prefix + msg)


class Parser:
    def __init__(self, tokens, source_path=""):
        self.tokens = tokens
        self.pos = 0
        self.loop_depth = 0
        self.source_path = source_path

    def read_embed(self, path, line):
        resolved = Path(path)
        if not resolved.is_absolute():
            base = Path(self.source_path).resolve().parent if self.source_path else Path.cwd()
            resolved = base / resolved
        if not resolved.is_file():
            raise ParseError(f"embed file not found: {path}", line)
        try:
            return resolved.read_bytes()
        except OSError as error:
            raise ParseError(f"cannot read embed file {path}: {error}", line) from error

    def peek(self):
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return ("EOF", None, -1)

    def peek_kind(self, kind):
        return self.peek()[0] == kind

    def advance(self):
        t = self.peek()
        self.pos += 1
        return t

    def expect(self, kind):
        t = self.advance()
        if t[0] != kind:
            raise ParseError(f"Expected {kind}, got {t[0]}('{t[1]}')", t[2])
        return t

    def check(self, kind):
        if self.peek_kind(kind):
            return self.advance()
        return None

    def skip_newlines(self):
        while self.peek_kind("NEWLINE"):
            self.advance()

    def expect_stmt_end(self):
        if self.check("NEWLINE"):
            self.skip_newlines()
            return
        t = self.peek()
        raise ParseError("Expected end of line", t[2])

    # ── program ───────────────────────────────────────────────────────

    def parse_program(self):
        funcs = []
        structs = []
        externs = []
        self.skip_newlines()
        while self.peek()[0] in ("FUN", "TYPE", "EXTERN"):
            if self.peek_kind("FUN"):
                funcs.append(self.parse_fn_def())
            elif self.peek_kind("EXTERN"):
                externs.append(self.parse_extern_def())
            else:
                structs.append(self.parse_struct_def())
            self.skip_newlines()
        if self.peek()[0] != "EOF":
            t = self.peek()
            raise ParseError(f"Unexpected token {t[0]}('{t[1]}')", t[2])
        return ProgramNode(funcs=funcs, structs=structs, externs=externs)

    # ── fun definition ─────────────────────────────────────────────────

    def parse_struct_def(self):
        self.expect("TYPE")
        name = self.expect("ID")
        self.expect("LBRACE")
        self.skip_newlines()
        fields = []
        while not self.peek_kind("RBRACE"):
            fname = self.expect("ID")
            self.expect("COLON")
            ftype = self.parse_type()
            self.expect_stmt_end()
            fields.append(StructField(name=fname[1], type=ftype))
        self.expect("RBRACE")
        return StructDefNode(name=name[1], fields=fields)

    def parse_fn_def(self):
        self.expect("FUN")
        name = self.expect("ID")
        self.expect("LPAREN")
        params = self.parse_params()
        self.expect("RPAREN")
        self.expect("COLON")
        ret_type = self.parse_type()
        body = self.parse_block()
        return FunDefNode(
            name=name[1],
            params=params,
            ret_type=ret_type,
            body=body,
            line=name[2],
        )

    def parse_extern_def(self):
        self.expect("EXTERN")
        library = self.expect("STRING")[1]
        self.expect("FUN")
        name = self.expect("ID")[1]
        self.expect("LPAREN")
        params = self.parse_params(max_params=64)
        self.expect("RPAREN")
        self.expect("COLON")
        ret_type = self.parse_type()
        self.expect_stmt_end()
        if not library or "\x00" in library:
            raise ParseError("extern requires a nonempty DLL name without NUL")
        if ret_type not in ("i64", "void") or any(param.type != "i64" for param in params):
            raise ParseError("v0 extern ABI supports only i64 parameters and i64/void results")
        return ExternDefNode(library=library, name=name, params=params, ret_type=ret_type)

    def parse_params(self, max_params=4):
        params = []
        if not self.peek_kind("ID"):
            return params
        while True:
            pname = self.expect("ID")
            self.expect("COLON")
            ptype = self.parse_type()
            params.append(Param(name=pname[1], type=ptype))
            if len(params) > max_params:
                raise ParseError("functions may have at most 4 parameters in v0", pname[2])
            if not self.check("COMMA"):
                break
        return params

    def parse_type(self):
        t = self.advance()
        if t[0] == "ID":
            typ = t[1]
            while self.check("LBRACKET"):
                self.expect("RBRACKET")
                typ = f"{typ}[]"
            return typ
        raise ParseError(f"Expected type, got {t[0]}({t[1]})", t[2])

    # ── block ─────────────────────────────────────────────────────────

    def parse_block(self):
        self.expect("LBRACE")
        self.skip_newlines()
        stmts = []
        while not self.peek_kind("RBRACE"):
            if self.peek()[0] == "EOF":
                raise ParseError("Unexpected end of file in block")
            stmts.append(self.parse_stmt())
            self.skip_newlines()
        self.expect("RBRACE")
        return BlockNode(stmts=stmts)

    # ── statements ────────────────────────────────────────────────────

    EXPR_FIRST = {"NUMBER", "STRING", "ID", "LPAREN"}

    def _skip_balanced_brackets(self, i):
        depth = 1
        i += 1
        while i < len(self.tokens) and depth > 0:
            kind = self.tokens[i][0]
            if kind == "LBRACKET":
                depth += 1
            elif kind == "RBRACKET":
                depth -= 1
            i += 1
        return i

    def _assignment_operator_pos(self):
        """Return ASSIGN position for ID (.ID | [expr])* =, or None."""
        if not self.peek_kind("ID"):
            return None

        i = self.pos + 1
        while i < len(self.tokens):
            kind = self.tokens[i][0]
            if kind == "DOT":
                if i + 1 >= len(self.tokens) or self.tokens[i + 1][0] != "ID":
                    return None
                i += 2
            elif kind == "LBRACKET":
                i = self._skip_balanced_brackets(i)
            elif kind == "ASSIGN":
                return i
            else:
                return None
        return None

    def _is_assignment(self):
        return self._assignment_operator_pos() is not None

    def parse_stmt(self):
        t = self.peek()
        if t[0] == "RET":
            return self.parse_ret_stmt()
        if t[0] == "LET":
            return self.parse_let_stmt()
        if t[0] == "IF":
            return self.parse_if_stmt()
        if t[0] == "FOR":
            return self.parse_for_stmt()
        if t[0] == "BREAK":
            return self.parse_break_stmt()
        if t[0] == "CONTINUE":
            return self.parse_continue_stmt()
        if t[0] == "ID":
            if self._is_assignment():
                return self.parse_assign_stmt()
        if t[0] in self.EXPR_FIRST:
            return self.parse_expr_stmt()
        raise ParseError(f"Unexpected token {t[0]} in statement", t[2])

    def parse_ret_stmt(self):
        line = self.peek()[2]
        self.expect("RET")
        expr = None
        if not self.peek_kind("NEWLINE"):
            expr = self.parse_expr()
        self.expect_stmt_end()
        return ReturnNode(expr=expr, line=line)

    def parse_let_stmt(self):
        self.expect("LET")
        name = self.expect("ID")
        typ = None
        if self.peek_kind("COLON"):
            raise ParseError("let type annotations are not supported in v0", self.peek()[2])
        value = None
        if self.check("ASSIGN"):
            value = self.parse_expr()
        self.expect_stmt_end()
        return LetNode(name=name[1], var_type=typ, value=value)

    def parse_assign_stmt(self):
        name = self.expect("ID")
        # Build LHS chain: .field | [index]
        lhs = VarNode(name=name[1])
        while True:
            if self.check("DOT"):
                field = self.expect("ID")
                lhs = FieldAccessNode(object=lhs, field=field[1])
            elif self.check("LBRACKET"):
                index = self.parse_expr()
                self.expect("RBRACKET")
                lhs = SubscriptNode(base=lhs, index=index)
            else:
                break
        self.expect("ASSIGN")
        value = self.parse_expr()
        self.expect_stmt_end()
        if isinstance(lhs, VarNode):
            return AssignNode(name=lhs.name, value=value)
        elif isinstance(lhs, FieldAccessNode):
            return FieldSetNode(object=lhs.object, field=lhs.field, value=value)
        elif isinstance(lhs, SubscriptNode):
            return SubscriptAssignNode(base=lhs.base, index=lhs.index, value=value)
        raise ParseError(f"Invalid assignment target: {type(lhs).__name__}")

    def parse_if_stmt(self):
        self.expect("IF")
        cond = self.parse_expr()
        then_block = self.parse_block()
        else_block = None
        self.skip_newlines()
        if self.check("ELSE"):
            self.skip_newlines()
            if self.peek_kind("IF"):
                else_block = BlockNode(stmts=[self.parse_if_stmt()])
            else:
                else_block = self.parse_block()
        return IfNode(cond=cond, then_block=then_block, else_block=else_block)

    def parse_for_stmt(self):
        self.expect("FOR")
        cond = self.parse_expr()
        self.loop_depth += 1
        body = self.parse_block()
        self.loop_depth -= 1
        return WhileNode(cond=cond, body=body)

    def parse_break_stmt(self):
        t = self.expect("BREAK")
        if self.loop_depth == 0:
            raise ParseError("break outside loop", t[2])
        self.expect_stmt_end()
        return BreakNode(line=t[2])

    def parse_continue_stmt(self):
        t = self.expect("CONTINUE")
        if self.loop_depth == 0:
            raise ParseError("continue outside loop", t[2])
        self.expect_stmt_end()
        return ContinueNode(line=t[2])

    def parse_expr_stmt(self):
        expr = self.parse_expr()
        self.expect_stmt_end()
        return ExprStmtNode(expr=expr)

    # ── expressions ───────────────────────────────────────────────────

    def parse_expr(self):
        return self.parse_logic_or()

    def parse_logic_or(self):
        left = self.parse_logic_and()
        while self.check("OR"):
            right = self.parse_logic_and()
            left = BinaryNode(op="||", left=left, right=right)
        return left

    def parse_logic_and(self):
        left = self.parse_bit_or()
        while self.check("AND"):
            right = self.parse_bit_or()
            left = BinaryNode(op="&&", left=left, right=right)
        return left

    def parse_bit_or(self):
        left = self.parse_bit_and()
        while self.check("BIT_OR"):
            left = BinaryNode(op="|", left=left, right=self.parse_bit_and())
        return left

    def parse_bit_and(self):
        left = self.parse_equality()
        while self.check("AMPERSAND"):
            left = BinaryNode(op="&", left=left, right=self.parse_equality())
        return left

    # Token kind → operator string
    OP_MAP = {
        "PLUS": "+", "MINUS": "-", "STAR": "*", "SLASH": "/", "PERCENT": "%",
        "EQEQ": "==", "NEQ": "!=", "LT": "<", "GT": ">",
        "LTE": "<=", "GTE": ">=", "AND": "&&", "OR": "||",
        "BIT_OR": "|", "AMPERSAND": "&", "SHL": "<<", "SHR": ">>",
    }

    def parse_equality(self):
        left = self.parse_comparison()
        while op := self.check("EQEQ") or self.check("NEQ"):
            left = BinaryNode(op=self.OP_MAP[op[0]], left=left, right=self.parse_comparison())
        return left

    def parse_comparison(self):
        left = self.parse_shift()
        while op := (self.check("LT") or self.check("GT")
                     or self.check("LTE") or self.check("GTE")):
            left = BinaryNode(op=self.OP_MAP[op[0]], left=left, right=self.parse_shift())
        return left

    def parse_shift(self):
        left = self.parse_term()
        while op := self.check("SHL") or self.check("SHR"):
            left = BinaryNode(op=self.OP_MAP[op[0]], left=left, right=self.parse_term())
        return left

    def parse_term(self):
        left = self.parse_factor()
        while op := self.check("PLUS") or self.check("MINUS"):
            left = BinaryNode(op=self.OP_MAP[op[0]], left=left, right=self.parse_factor())
        return left

    def parse_factor(self):
        left = self.parse_primary()
        while op := (self.check("STAR") or self.check("SLASH") or self.check("PERCENT")):
            left = BinaryNode(op=self.OP_MAP[op[0]], left=left, right=self.parse_primary())
        return left

    def parse_primary(self):
        if self.peek_kind("NEW"):
            self.expect("NEW")
            t = self.advance()
            if t[0] != "ID":
                raise ParseError(f"Expected type after new, got {t[0]}", t[2])
            elem = t[1]
            if self.check("LBRACKET"):
                count = None
                if not self.peek_kind("RBRACKET"):
                    count = self.parse_expr()
                self.expect("RBRACKET")
                return NewArrayNode(elem_type=elem, count=count)
            return NewNode(struct_name=elem)
        if self.peek_kind("NUMBER"):
            t = self.advance()
            return LiteralNode(value=t[1])
        if self.peek_kind("CHAR"):
            t = self.advance()
            return LiteralNode(value=t[1])
        if self.peek_kind("STRING"):
            t = self.advance()
            return StringNode(value=t[1])
        if self.peek_kind("ID"):
            t = self.advance()
            name = t[1]
            if self.check("LPAREN"):
                if name == "embed":
                    path = self.expect("STRING")
                    self.expect("RPAREN")
                    node = EmbedNode(
                        path=path[1],
                        data=self.read_embed(path[1], path[2]),
                    )
                else:
                    args = self.parse_args()
                    self.expect("RPAREN")
                    node = CallNode(name=name, args=args)
            else:
                node = VarNode(name=name)
            # Postfix: .field and [index]
            while True:
                if self.check("DOT"):
                    field = self.expect("ID")
                    if self.check("LPAREN"):
                        args = self.parse_args()
                        self.expect("RPAREN")
                        raise ParseError("method calls are not supported in v0", field[2])
                    else:
                        node = FieldAccessNode(object=node, field=field[1])
                elif self.check("LBRACKET"):
                    index = self.parse_expr()
                    self.expect("RBRACKET")
                    node = SubscriptNode(base=node, index=index)
                else:
                    break
            return node
        if self.check("LPAREN"):
            expr = self.parse_expr()
            self.expect("RPAREN")
            return expr
        t = self.peek()
        raise ParseError(f"Unexpected token {t[0]}('{t[1]}')", t[2])

    def parse_args(self):
        args = []
        if not self.peek_kind("RPAREN"):
            args.append(self.parse_expr())
            while self.check("COMMA"):
                args.append(self.parse_expr())
        return args
