"""Compiler stage notifications and console-free native tool execution."""
import subprocess
import sys

on_stage = None


def stage(name):
    if on_stage is not None:
        on_stage(name)


def run_tool(args, **options):
    options.setdefault("creationflags", getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if on_stage is not None:
        options.setdefault("stdout", sys.stdout)
        options.setdefault("stderr", sys.stderr)
        options.setdefault("stdin", subprocess.DEVNULL)
    return subprocess.run(args, **options)
