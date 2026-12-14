"""Detached helper: attach to a console, answer known prompts, wait for a pattern, save the screen.

usage: console_reader.py <pid in console> <out.json> <pattern> <timeout s> [<prompt regex>=<keys> ...]
keys: comma list of enter|down|up|esc|y|n|1|2 (sent once per prompt match).
Run with DETACHED_PROCESS: AttachConsole needs a process without a console.
"""
from __future__ import annotations

import ctypes
import json
import re
import sys
import time
from ctypes import wintypes

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                 wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
kernel32.GetConsoleWindow.restype = wintypes.HWND
VK = {"enter": 0x0D, "down": 0x28, "up": 0x26, "esc": 0x1B, "f2": 0x71, "right": 0x27}


class COORD(ctypes.Structure):
    _fields_ = [("X", wintypes.SHORT), ("Y", wintypes.SHORT)]


class SMALL_RECT(ctypes.Structure):
    _fields_ = [("Left", wintypes.SHORT), ("Top", wintypes.SHORT), ("Right", wintypes.SHORT), ("Bottom", wintypes.SHORT)]


class CSBI(ctypes.Structure):
    _fields_ = [("dwSize", COORD), ("dwCursorPosition", COORD), ("wAttributes", wintypes.WORD),
                ("srWindow", SMALL_RECT), ("dwMaximumWindowSize", COORD)]


class KEY(ctypes.Structure):
    _fields_ = [("bKeyDown", wintypes.BOOL), ("wRepeatCount", wintypes.WORD), ("wVirtualKeyCode", wintypes.WORD),
                ("wVirtualScanCode", wintypes.WORD), ("UnicodeChar", wintypes.WCHAR), ("dwControlKeyState", wintypes.DWORD)]


class _EV(ctypes.Union):
    _fields_ = [("KeyEvent", KEY), ("_pad", ctypes.c_byte * 16)]


class REC(ctypes.Structure):
    _fields_ = [("EventType", wintypes.WORD), ("Event", _EV)]


def screen(conout) -> str:
    info = CSBI()
    kernel32.GetConsoleScreenBufferInfo(conout, ctypes.byref(info))
    width, rows = info.dwSize.X, []
    for row in range(info.srWindow.Top, info.srWindow.Bottom + 1):
        buffer = ctypes.create_unicode_buffer(width + 1)
        read = wintypes.DWORD(0)
        kernel32.ReadConsoleOutputCharacterW(conout, buffer, width, COORD(0, row), ctypes.byref(read))
        rows.append(buffer.value[: read.value].rstrip())
    return "\n".join(rows)


def press(conin, name: str) -> None:
    vk = VK.get(name, user32.VkKeyScanW(name) & 0xFF)
    char = {"enter": "\r", "esc": "\x1b"}.get(name, name if len(name) == 1 else "\0")
    records = []
    for down in (True, False):
        r = REC()
        r.EventType = 1
        r.Event.KeyEvent.bKeyDown = down
        r.Event.KeyEvent.wRepeatCount = 1
        r.Event.KeyEvent.wVirtualKeyCode = vk
        r.Event.KeyEvent.wVirtualScanCode = user32.MapVirtualKeyW(vk, 0)
        r.Event.KeyEvent.UnicodeChar = char
        records.append(r)
    array = (REC * 2)(*records)
    kernel32.WriteConsoleInputW(conin, array, 2, ctypes.byref(wintypes.DWORD(0)))
    time.sleep(0.4)


def main() -> int:
    pid, out, pattern, timeout = int(sys.argv[1]), sys.argv[2], re.compile(sys.argv[3]), float(sys.argv[4])
    after = [arg.split("=", 1)[1] for arg in sys.argv[5:] if arg.startswith("--after=")]
    answers = [tuple(arg.rsplit("=", 1)) for arg in sys.argv[5:] if not arg.startswith("--after=")]
    result: dict = {"pid": pid, "pattern": pattern.pattern, "found": False, "answered": [], "screens": []}
    try:
        kernel32.FreeConsole()
        if not kernel32.AttachConsole(pid):
            result["error"] = f"AttachConsole failed {ctypes.get_last_error()}"
            return 1
        rw, share = 0x80000000 | 0x40000000, 0x1 | 0x2
        conin = kernel32.CreateFileW("CONIN$", rw, share, None, 3, 0, None)
        conout = kernel32.CreateFileW("CONOUT$", rw, share, None, 3, 0, None)
        result["hwnd"] = int(kernel32.GetConsoleWindow() or 0)
        used: set[int] = set()
        end = time.time() + timeout
        text = ""
        while time.time() < end:
            text = screen(conout)
            match = pattern.search(text)
            if match:
                result.update(found=True, match=match.group(0))
                break
            for index, (prompt, keys) in enumerate(answers):
                if index not in used and re.search(prompt, text):
                    used.add(index)
                    result["answered"].append(prompt)
                    result["screens"].append(text)
                    for key in keys.split(","):
                        press(conin, key)
            time.sleep(0.5)
        time.sleep(1.5)  # let the frame settle before the caller's screenshot
        result["screen"] = screen(conout)
        if after:  # also on a miss: the baseline run must show the same screens
            result["screens_after"] = []
            for key in after[0].split(","):
                press(conin, key)
                time.sleep(2)
                result["screens_after"].append({"key": key, "screen": screen(conout)})
            result["screen_after"] = result["screens_after"][-1]["screen"]
        return 0
    except Exception as exc:  # recorded, never raised: the caller reads the file
        result["error"] = f"{type(exc).__name__}: {exc}"
        return 1
    finally:
        with open(out, "w", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=1)
        kernel32.FreeConsole()


if __name__ == "__main__":
    raise SystemExit(main())
