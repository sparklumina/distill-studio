"""Reference implementations behind the default preset scripts.

``presets/scripts/*.sh`` are thin shell entry points; the behaviour lives in
the modules of this package so it can be imported, tested and reused by the
adapters. Each module exposes a ``main(argv) -> int`` function and runs with
``python -m distill_studio_pipeline.scripts.<module>``.

Exit codes are shared with the engine CLI: 0 ok, 1 execution failure,
2 usage or configuration error, 3 gate not passed, 4 environment gap.
"""
