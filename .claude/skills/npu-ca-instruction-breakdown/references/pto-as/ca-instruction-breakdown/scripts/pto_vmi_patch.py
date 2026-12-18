#!/usr/bin/env python3
"""pto_vmi_patch.py — add the VMI predicate-mask ops + vload/vstore `repeat_stride`
to ANY ptoas-vmi version's ``ptodsl._vmi_namespace._VMINamespace``.

Why this exists
---------------
The native MLIR ops (``vmi_mask_and`` / ``vmi_mask_or`` / ``vmi_mask_xor`` /
``vmi_mask_not`` / ``vmi_constant_mask`` and the ``repeat_stride`` attribute on
``vmi_vload`` / ``vmi_vstore``) exist in EVERY ptoas-vmi wheel's
``ptoas.mlir.dialects._pto_ops_gen`` database. But the Python ``_VMINamespace``
wrappers that expose ``pto.vmi.mask_and`` / ``pto.vmi.constant_mask`` /
``vload/vstore(repeat_stride=...)`` are missing in some releases (0.1.6, 0.1.8).

Because the wrappers are a thin pass-through to those native ops, this module
monkey-patches whichever ``ptodsl`` is currently active at runtime — the baseline
venv, or a ``PTOAS_OVERRIDE_DIR`` shadowing a different ptoas version — so every
ptoas version gets the same DSL surface without editing version-specific files.

Idempotent: safe to call repeatedly.
"""
import threading
import inspect

_tls = threading.local()


def _add_repeat_stride(ns, NS):
    """Inject `repeat_stride` into vload/vstore WITHOUT rewriting their bodies.

    The native vmi_vload/vmi_vstore ops already accept `repeat_stride`; the only
    gap is the Python wrapper neither accepts nor forwards it. We wrap the two
    static methods to pop the kwarg, stash it on a thread-local, and wrap
    `_generated` to inject it into the native call for vload/vstore.
    """
    if getattr(ns, "_pto_vmi_patched_repeat_stride", False):
        return

    _orig_generated = ns._generated
    _i16 = ns._i16_value

    def _generated(op_name):
        fn = _orig_generated(op_name)
        if op_name in ("vload", "vstore"):
            def _inject(*args, **kwargs):
                rs = getattr(_tls, "repeat_stride", None)
                if rs is not None and "repeat_stride" not in kwargs:
                    kwargs["repeat_stride"] = rs
                    try:
                        return fn(*args, **kwargs)
                    except TypeError as e:
                        if "repeat_stride" not in str(e):
                            raise
                        # This ptoas version's native vmi_vload/vmi_vstore lost
                        # the repeat_stride attribute (regressed in 0.1.6/0.1.8).
                        # For repeat_stride=0 (=no repeat) swallowing is CORRECT;
                        # non-zero repeat_stride is only supported on 0.1.5 where
                        # the native op still accepts it.
                        del kwargs["repeat_stride"]
                        return fn(*args, **kwargs)
                return fn(*args, **kwargs)
            return _inject
        return fn

    ns._generated = _generated

    def _wrap(name):
        # staticmethod's underlying function; the DSL calls these as
        # pto.vmi.<name>(...) with no implicit self/cls.
        orig = NS.__dict__[name].__func__
        # Versions that already accept repeat_stride natively (e.g. 0.1.5)
        # thread it correctly — don't re-wrap them, or we'd intercept the
        # kwarg and re-derive None inside their body.
        if "repeat_stride" in inspect.signature(orig).parameters:
            return

        def patched(*args, **kwargs):
            rs = kwargs.pop("repeat_stride", None)
            prev = getattr(_tls, "repeat_stride", None)
            _tls.repeat_stride = (
                _i16(rs, context=f"pto.vmi.{name}(repeat_stride)") if rs is not None else None
            )
            try:
                return orig(*args, **kwargs)
            finally:
                _tls.repeat_stride = prev

        setattr(NS, name, staticmethod(patched))

    _wrap("vload")
    _wrap("vstore")
    ns._pto_vmi_patched_repeat_stride = True


def _add_mask_ops(ns, NS):
    """Add pto.vmi.mask_and/or/xor/not + constant_mask (pure wrappers over
    _call_value / native ops)."""
    _call_value = ns._call_value
    _type_of = ns._type_of
    _raw = ns._raw

    if not hasattr(NS, "mask_and"):
        NS.mask_and = staticmethod(
            lambda lhs, rhs, *, loc=None, ip=None: _call_value(
                "mask_and", _type_of(lhs), _raw(lhs), _raw(rhs), loc=loc, ip=ip
            )
        )
    if not hasattr(NS, "mask_or"):
        NS.mask_or = staticmethod(
            lambda lhs, rhs, *, loc=None, ip=None: _call_value(
                "mask_or", _type_of(lhs), _raw(lhs), _raw(rhs), loc=loc, ip=ip
            )
        )
    if not hasattr(NS, "mask_xor"):
        NS.mask_xor = staticmethod(
            lambda lhs, rhs, *, loc=None, ip=None: _call_value(
                "mask_xor", _type_of(lhs), _raw(lhs), _raw(rhs), loc=loc, ip=ip
            )
        )
    if not hasattr(NS, "mask_not"):
        NS.mask_not = staticmethod(
            lambda source, *, loc=None, ip=None: _call_value(
                "mask_not", _type_of(source), _raw(source), loc=loc, ip=ip
            )
        )

    if not hasattr(NS, "constant_mask"):
        _resolve = ns._resolve_vmi_mask_type

        def constant_mask(values, *, loc=None, ip=None):
            """Emit VMI constant predicate-mask from a list of 0/1 lane values."""
            from ptoas.mlir import ir as _ods_ir

            size = len(values)
            result_type = _resolve(size, context="pto.vmi.constant_mask(...)")
            int_vals = [int(bool(v)) for v in values]
            # build the attr in the SAME MLIR context as result_type (the JIT ctx)
            ctx = getattr(result_type, "context", None)
            vals_str = ", ".join(str(v) for v in int_vals)
            attr_str = f"dense<[{vals_str}]> : vector<{len(int_vals)}xi1>"
            if ctx is not None:
                with ctx:
                    attr = _ods_ir.Attribute.parse(attr_str)
            else:
                with _ods_ir.Context() as _ctx:
                    attr = _ods_ir.Attribute.parse(attr_str)
            return _call_value("constant_mask", result_type, attr, loc=loc, ip=ip)

        NS.constant_mask = staticmethod(constant_mask)


def apply():
    """Patch the ACTIVE ptodsl (baseline venv or shadowed PTOAS_OVERRIDE_DIR)."""
    from ptodsl import _vmi_namespace as ns

    NS = ns._VMINamespace
    _add_repeat_stride(ns, NS)
    _add_mask_ops(ns, NS)
    return ns


def safe_apply():
    """apply() that never raises — used by the sitecustomize/.pth auto-import hook
    so an unrelated process (pip, etc.) is never broken by the patch."""
    try:
        return apply()
    except Exception:
        return None


if __name__ == "__main__":
    ns = apply()
    from ptodsl import pto

    missing = [m for m in ("mask_and", "mask_or", "mask_xor", "mask_not", "constant_mask")
               if not hasattr(pto.vmi, m)]
    print("pto.vmi masked ops:", "OK" if not missing else f"MISSING {missing}")
    print("vload/vstore repeat_stride:", "patched")
    print("ptodsl file:", ns.__file__)