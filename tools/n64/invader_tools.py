"""Invader's command-line tools and an Ogg Vorbis decoder, in one folder: what
makes Halo PC's maps (pc_prepare.py) and Custom Edition's (ce_prepare.py) Xbox
maps. The ROM Builder's package has them in payload/ce-tools, built by
tools/n64/invader_lite.

Nothing here downloads a tool or looks for one outside the folder given.
"""

import os
from pathlib import Path
import subprocess
import sys

INVADER_TOOLS = ("extract", "convert", "refactor", "bludgeon", "edit", "sound", "build")
# (the first one there is taken: ogg2wav is invader_lite's, for one stream from standard input)
DECODERS = ("ogg2wav", "ffmpeg")
# the names' endings, the first one there taken: Windows programs have .exe; elsewhere a folder may hold this
# system's programs under those names
SUFFIXES = (".exe",) if sys.platform == "win32" else ("", ".exe")


class ToolsError(ValueError):
    """no such folder, or not all of the tools in it"""


def find_tools(folder, purpose="the conversion"):
    """{tool: path} for INVADER_TOOLS, "decoder" and "decoder_kind" (DECODERS)
    in the folder; none of them is run"""
    if folder is None:
        raise ToolsError(f"{purpose} needs its tools folder (Invader's tools and ogg2wav)")
    folder = Path(folder).expanduser().resolve()

    def named(name):
        return next((path for path in (folder / (name + suffix) for suffix in SUFFIXES) if path.is_file()), None)

    tools = {name: named(f"invader-{name}") for name in INVADER_TOOLS}
    missing = [f"invader-{name}{SUFFIXES[0]}" for name, path in tools.items() if path is None]
    kind = next((name for name in DECODERS if named(name)), None)
    if kind is None:
        missing.append(f"{DECODERS[0]}{SUFFIXES[0]}")
    if missing:
        raise ToolsError(f"missing tools for {purpose} in {folder}: " + ", ".join(missing))
    return {**tools, "decoder": named(kind), "decoder_kind": kind}


def tool_command(tools, tool, args):
    """one of INVADER_TOOLS with its arguments"""
    args = [str(arg) for arg in args]
    if tool == "sound" and os.sep == "/":
        # (invader-sound joins the tag's path to the data folder)
        args[-1] = args[-1].replace("\\", "/")
    return [str(tools[tool]), *args]


def decoder_command(tools, destination):
    """the decoder: one Ogg Vorbis stream from standard input to a 16-bit PCM WAV file"""
    if tools["decoder_kind"] == "ogg2wav":
        return [str(tools["decoder"]), str(destination)]
    return [str(tools["decoder"]), "-hide_banner", "-loglevel", "error", "-y", "-i", "pipe:0", "-acodec", "pcm_s16le",
            str(destination)]


def run_tool(command, folder, data=None):
    """the command run in the folder (no console window), its result: output
    and errors kept, data on its standard input"""
    options = {"capture_output": True, "cwd": str(folder)}
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    if data is None:
        options["stdin"] = subprocess.DEVNULL
    else:
        options["input"] = data
    try:
        return subprocess.run(command, **options)
    except OSError as error:
        raise ToolsError(f"{Path(command[0]).name} does not run on this computer: {error}") from error
