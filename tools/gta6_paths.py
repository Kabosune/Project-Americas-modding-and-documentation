#!/usr/bin/env python3
"""Shared path conventions for the GTA VI tools (AGENTS.md "Paths").

Every tool accepts:
  --game-dir  game install root (default: env GTA6_DIR, else D:\\Games\\GTA6)
  --out       output location   (default: D:\\GTA6-work\\<tool_name>[\\...])

and an archive positional that may be omitted, in which case it resolves to
<game-dir>\\<default file> (e.g. audio.rpf).

Usage from a sibling tool (tools are run as `python tools/x.py`, so tools/ is
on sys.path):

    import gta6_paths
    ap = argparse.ArgumentParser(...)
    gta6_paths.add_path_args(ap, "my_tool")
    ap.add_argument("rpf", nargs="?", help=gta6_paths.archive_help("audio.rpf"))
    args = ap.parse_args()
    rpf = gta6_paths.resolve_archive(args.rpf, args.game_dir, "audio.rpf")
    out = gta6_paths.ensure_out_dir(args.out, args.game_dir)

The game directory is read-only: `check_out_path` / `ensure_out_dir` refuse
any output location inside it.

Stdlib only. Running this file directly prints the resolved defaults.
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Optional

GAME_DIR_ENV = "GTA6_DIR"
FALLBACK_GAME_DIR = r"D:\Games\GTA6"
WORK_ROOT = r"D:\GTA6-work"


def default_game_dir() -> str:
    """Game install root: env GTA6_DIR if set and non-empty, else D:\\Games\\GTA6."""
    return os.environ.get(GAME_DIR_ENV) or FALLBACK_GAME_DIR


def default_out_dir(tool_name: str, *parts: str) -> str:
    """Default output location for a tool: D:\\GTA6-work\\<tool_name>[\\<parts>...]."""
    return os.path.join(WORK_ROOT, tool_name, *parts)


def archive_help(default_rel: str, what: str = "archive") -> str:
    """Standard help text for an optional archive positional."""
    return f"Path to {what} (default: <game-dir>\\{default_rel})"


def add_game_dir_arg(parser: argparse.ArgumentParser, *, suppress: bool = False) -> None:
    """Add --game-dir.

    suppress=True gives the option a SUPPRESS default, for use on subparsers when
    the top-level parser also has --game-dir: the option then works both before
    and after the subcommand without the subparser clobbering the top-level value.
    """
    parser.add_argument(
        "--game-dir",
        dest="game_dir",
        default=argparse.SUPPRESS if suppress else default_game_dir(),
        help=f"Game install root (default: env {GAME_DIR_ENV}, else {FALLBACK_GAME_DIR})",
    )


def add_out_arg(
    parser: argparse.ArgumentParser,
    tool_name: str,
    *parts: str,
    flags: tuple = ("--out",),
    default: Optional[str] = "__auto__",
    optional_value: bool = False,
    help_text: Optional[str] = None,
) -> None:
    """Add an output-location option (default D:\\GTA6-work\\<tool_name>[\\<parts>]).

    default=None   -> option defaults to None (caller decides, e.g. stdout).
    optional_value -> the flag may be given bare (`--out`) to mean the default
                      location, while omitting it entirely yields None
                      (for "only write files when asked" options).
    """
    auto = default_out_dir(tool_name, *parts)
    text = help_text or "Output location"
    if optional_value:
        parser.add_argument(
            *flags, nargs="?", const=auto, default=None, metavar="PATH",
            help=f"{text} (bare flag: {auto})",
        )
    else:
        dflt = auto if default == "__auto__" else default
        suffix = f" (default: {dflt})" if dflt else ""
        parser.add_argument(*flags, default=dflt, metavar="PATH", help=f"{text}{suffix}")


def add_path_args(
    parser: argparse.ArgumentParser,
    tool_name: str,
    *parts: str,
    out: bool = True,
    suppress_game_dir: bool = False,
    out_help: Optional[str] = None,
) -> None:
    """Add --game-dir and (if out=True) --out with the standard defaults."""
    add_game_dir_arg(parser, suppress=suppress_game_dir)
    if out:
        add_out_arg(parser, tool_name, *parts, help_text=out_help)


def resolve_archive(args_path: Optional[str], game_dir: Optional[str], default_rel: str) -> str:
    """Resolve an archive path argument.

    - None/empty            -> <game_dir>\\<default_rel>
    - an existing path      -> unchanged
    - a relative path that does not exist here but does under <game_dir>
                            -> <game_dir>\\<args_path>   (e.g. `data.rpf`)
    - otherwise             -> unchanged (the caller's open() reports the error)
    """
    gd = game_dir or default_game_dir()
    if not args_path:
        return os.path.join(gd, default_rel)
    if not os.path.isabs(args_path) and not os.path.exists(args_path):
        cand = os.path.join(gd, args_path)
        if os.path.exists(cand):
            return cand
    return args_path


def _is_within(path: str, root: str) -> bool:
    p = os.path.normcase(os.path.abspath(path))
    r = os.path.normcase(os.path.abspath(root))
    try:
        return os.path.commonpath([p, r]) == r
    except ValueError:  # different drives
        return False


def check_out_path(path: str, game_dir: Optional[str] = None) -> str:
    """Exit with an error if `path` lies inside the (read-only) game directory."""
    gd = game_dir or default_game_dir()
    if path and _is_within(path, gd):
        sys.exit(f"error: refusing to write inside the read-only game directory: {path}")
    return path


def ensure_out_dir(path: str, game_dir: Optional[str] = None) -> str:
    """check_out_path(path) then create the directory. Returns path."""
    check_out_path(path, game_dir)
    os.makedirs(path, exist_ok=True)
    return path


def ensure_parent_dir(file_path: str, game_dir: Optional[str] = None) -> str:
    """check_out_path(file_path) then create its parent directory. Returns file_path."""
    check_out_path(file_path, game_dir)
    parent = os.path.dirname(os.path.abspath(file_path))
    os.makedirs(parent, exist_ok=True)
    return file_path


def main() -> int:
    ap = argparse.ArgumentParser(description="Print the resolved GTA VI tool path defaults (AGENTS.md conventions)")
    add_path_args(ap, "<tool>")
    args = ap.parse_args()
    print(f"game_dir     = {args.game_dir}  (exists={os.path.isdir(args.game_dir)})")
    print(f"out_default  = {args.out}")
    print(f"work_root    = {WORK_ROOT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
