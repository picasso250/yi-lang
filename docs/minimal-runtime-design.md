# Minimal runtime design — discussion for Neon

Date: 2026-11-29. Design suggestions from the user and 阿翎; not a mandate to implement all of them.

## North star

Epic Bootstrap exists to demonstrate the beauty of self-hosting. Prefer fewer fundamental mechanisms, not fewer syntax symbols at any cost. Preserve readable compiler source, a small trusted seed, standalone native compilation and a byte-identical fixed point. Avoid importing the full C+ roadmap (generics, ownership, all integer widths, general operator overloading) simply to remove a few special cases.

## Keep the useful surface

Keep `str`, `T[]`, string literals, `+`, `==`, `!=`, `new T[]`, `push` and convenient typed indexing if they make the compiler readable. Parser recognition of operators is separate from their implementation. Hard-coded, type-directed lowering of string `+` and equality to ordinary helpers is an acceptable sweet spot; no general operator-overload framework is needed.

## First experiment: byte-defined string equality

Current string comparison in both seeds uses Windows `lstrcmpA`, which ignores bytes after a NUL and has locale-dependent semantics. Prefer equality defined by length and exact bytes, independent of locale. A possible implementation in Epic itself:

```epic
fun str_equal(a: str, b: str): i64 {
    if a.len != b.len {
        ret 0
    }
    let i = 0
    for i < a.len {
        if a.data[i] != b.data[i] {
            ret 0
        }
        i = i + 1
    }
    ret 1
}
```

This is a sketch: decide how to include the helper in every generated program that needs it, and prevent recursive lowering. An assembly helper is also reasonable if Epic-source integration is more complex. Both value-producing and conditional-branch comparison paths, and both Python and Epic compilers, must agree. Test empty strings, identical/different strings, unequal lengths, embedded NUL, and strings made by concatenation or str_new. Keep static literal descriptors, subject to correct address relocation and immutability contract.

## Second experiment: common storage primitives

Current arrays have a 24-byte header (data, len, cap). Element width is statically known: 1 for u8, 8 for other supported element kinds (including references). Neon has already factored push into `_arr_push(arr, value, elem_size)`; this is a good step. Its byte copying is width-parametric, but element stores still support only 1 or 8 bytes. Do not claim arbitrary-width element support.

Consider a small common implementation of allocation, byte copying/comparison and capacity growth. A possible boundary is `reserve(array, needed, element_size)` for capacity growth, leaving typed element stores and indexing to the compiler. Compare with existing `_arr_push`: inlining the store at every call site may increase machine-code size. Retaining a shared push helper over shared reserve may be better. Explore sharing reserve/copy with `_extend_u8`, preserving self-extension and alias behavior. No need to add element_size to the array header when the caller already knows it; no need to add all fixed-width integers. Keep the present process-lifetime allocation contract unless separately decided. Do not introduce free/realloc while old views can alias storage without specifying invalidation.

## Third experiment: implementation in Epic, only when it earns its place

Consider moving byte comparison, string concatenation, copying or array growth from assembly into Epic source where existing facilities suffice. Keep ABI/bootstrap primitives in assembly where needed. Do not introduce a large pointer system, generics, or a hidden runtime language merely to achieve this. Count total trusted code, including the seed and assembly, not just src/*.ep; preserve readable application and compiler code.

## Acceptance and scope

- Mandatory already-agreed feature: non-parameter locals zeroed once on function entry in both compilers, explicit initializers still execute in source order. Add tests for early reads, skipped branches, repeated function calls, loop behavior and preserved parameters. Do not conflate this with let/var or shadowing changes.
- Each experiment should be independently measurable and reversible. Compare source lines by component, executable size, self-compile time, behavior and peak memory where useful; do not claim improvements from line count alone.
- Run stage0 and self-hosted regressions and verify byte-identical gen1/gen2. Fixed point is necessary but does not prove correctness. Review Win64 ABI, overflow, allocation failure and PE assumptions where touched.
- Prefer a small finished artifact to an expanding language feature list. Defer speculative changes if they make the project harder to understand.
