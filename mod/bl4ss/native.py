"""
Native pieces: the game's "client ready" setter (called for Player 2 when it travels) and the login check (patched so
it answers for Player 2 too).

A local split-screen player has no online ID, so the game's ready query for it retries forever and never calls the
setter; the player's arrival in the world then waits forever. Calling the setter for that player completes the arrival
through the game's own code path.

Locating, strongest first:
1. Signature scan of the main executable section: exactly one hit for the setter and exactly one for the approval
   check that reads the same flag, with the same flag offset.
2. The known address — only on the pinned build (PE TimeDateStamp + SizeOfImage) and only if the bytes there still
   match the setter's signature. A last resort: it keeps this build working if a scan ever
   misfires, and still refuses on any other build.
3. Otherwise nothing: the mod logs why and leaves arrival alone.

The login check. The game's "is this local player logged in?" function answers only for local user 0: for any other
user it jumps straight to "not logged in". On PC Player 2 is local user 1 with no account of its own, so the game
keeps refusing Player 2 things that need a logged-in player (its new character never loads into the world, and
choices on the new-character screens are held). Removing that one jump (2 bytes, a `jne` turned into two NOPs) makes
Player 2 get the same answer as Player 1, without changing whose account or save folder Player 2 uses. The function
is found by its full byte pattern (exactly one hit in the code section), the bytes are checked again right before
writing, and the original two bytes are put back when the mod is disabled.
"""

from __future__ import annotations

import ctypes
import re
import struct
from ctypes import wintypes
from dataclasses import dataclass

from unrealsdk import logging

LOG_PREFIX = "[BL4SS]"

# push rsi; push rdi; push rbx; sub rsp,30h; mov rax,[rip+?]; xor rax,rsp; mov [rsp+28h],rax;
# cmp byte [rcx+FLAG],0; jne ?; mov rsi,rcx; mov byte [rcx+FLAG],1; call ?
SIG_SETTER = re.compile(
    rb"\x56\x57\x53\x48\x83\xEC\x30\x48\x8B\x05....\x48\x31\xE0\x48\x89\x44\x24\x28"
    rb"\x80\xB9(....)\x00\x0F\x85....\x48\x89\xCE\xC6\x81(....)\x01\xE8",
    re.S,
)
# cmp byte [rsi+FLAG],0; jne ?; mov rax,[rsi+PLAYERSTATE]; test rax,rax; je ?; test byte [rax+?],8
SIG_APPROVAL = re.compile(rb"\x80\xBE(....)\x00\x75.\x48\x8B\x86(....)\x48\x85\xC0\x74.\xF6\x80....\x08", re.S)

# sub rsp,28h; xor eax,eax; test edx,edx; jne +?; mov rcx,[rcx+?]; test rcx,rcx; je ?; mov rax,[rcx]; call [rax+8];
# movzx eax,al; inc eax; add rsp,28h; ret. The jne (bytes 8-9) is the "only local user 0" test.
SIG_LOGIN = re.compile(
    rb"\x48\x83\xEC\x28\x31\xC0\x85\xD2(\x75.|\x90\x90)\x48\x8B\x89....\x48\x85\xC9\x74.\x48\x8B\x01\xFF\x50\x08"
    rb"\x0F\xB6\xC0\xFF\xC0\x48\x83\xC4\x28\xC3",
    re.S,
)
LOGIN_JNE_OFFSET = 8
NOP2 = b"\x90\x90"

# Build 25234898 (Steam), verified in game.
PIN_TIMESTAMP = 0x6A9858AE
PIN_SIZE_OF_IMAGE = 0x309B6000
PINNED_SETTER_RVA = 0x041E846C
PINNED_FLAG_OFFSET = 0x32C1

IMAGE_SCN_MEM_EXECUTE = 0x20000000
CHUNK = 16 << 20
OVERLAP = 0x100

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, wintypes.LPCVOID, wintypes.LPVOID,
                                   ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
_k32.ReadProcessMemory.restype = wintypes.BOOL
_k32.GetCurrentProcess.restype = wintypes.HANDLE
_k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
_k32.GetModuleHandleW.restype = wintypes.HMODULE
_k32.VirtualProtect.argtypes = [wintypes.LPVOID, ctypes.c_size_t, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
_k32.VirtualProtect.restype = wintypes.BOOL
_k32.FlushInstructionCache.argtypes = [wintypes.HANDLE, wintypes.LPCVOID, ctypes.c_size_t]
_k32.FlushInstructionCache.restype = wintypes.BOOL
_PROCESS = _k32.GetCurrentProcess()
BASE = int(_k32.GetModuleHandleW(None))


@dataclass(frozen=True)
class Setter:
    address: int
    flag_offset: int
    how: str  # "signature" or "pinned"


def read(address: int, size: int) -> bytes | None:
    """Reads our own process memory; None instead of a crash if any page is unreadable."""
    buf = ctypes.create_string_buffer(size)
    got = ctypes.c_size_t(0)
    if not _k32.ReadProcessMemory(_PROCESS, ctypes.c_void_p(address), buf, size, ctypes.byref(got)):
        return None
    return buf.raw[:got.value]


def _pe_info() -> tuple[int, int, list[tuple[str, int, int, int]]]:
    header = read(BASE, 0x1000) or b""
    pe = struct.unpack_from("<I", header, 0x3C)[0]
    timestamp = struct.unpack_from("<I", header, pe + 8)[0]
    n_sections = struct.unpack_from("<H", header, pe + 6)[0]
    optional_size = struct.unpack_from("<H", header, pe + 20)[0]
    size_of_image = struct.unpack_from("<I", header, pe + 24 + 56)[0]
    sections = []
    for i in range(n_sections):
        entry = pe + 24 + optional_size + i * 40
        name = header[entry:entry + 8].rstrip(b"\0").decode("ascii", "replace")
        virtual_size, virtual_address = struct.unpack_from("<II", header, entry + 8)
        characteristics = struct.unpack_from("<I", header, entry + 36)[0]
        sections.append((name, virtual_address, virtual_size, characteristics))
    return timestamp, size_of_image, sections


def _scan(section_rva: int, section_size: int) -> tuple[list[tuple[int, int]], list[tuple[int, int]], list[int]]:
    setter_hits: list[tuple[int, int]] = []
    approval_hits: list[tuple[int, int]] = []
    login_hits: list[int] = []
    pos = 0
    while pos < section_size:
        data = read(BASE + section_rva + pos, min(CHUNK + OVERLAP, section_size - pos))
        if data:
            limit = min(CHUNK, len(data))  # matches starting in the overlap belong to the next chunk
            for m in SIG_SETTER.finditer(data):
                if m.start() < limit and m.group(1) == m.group(2):
                    setter_hits.append((section_rva + pos + m.start(), struct.unpack("<I", m.group(1))[0]))
            for m in SIG_APPROVAL.finditer(data):
                if m.start() < limit:
                    approval_hits.append((section_rva + pos + m.start(), struct.unpack("<I", m.group(1))[0]))
            for m in SIG_LOGIN.finditer(data):
                if m.start() < limit:
                    login_hits.append(section_rva + pos + m.start())
        pos += CHUNK
    return setter_hits, approval_hits, login_hits


_login_rva: int | None = None


def locate() -> Setter | None:
    global _login_rva
    timestamp, size_of_image, sections = _pe_info()
    pinned = timestamp == PIN_TIMESTAMP and size_of_image == PIN_SIZE_OF_IMAGE
    code = next(((va, vs) for _n, va, vs, ch in sections if ch & IMAGE_SCN_MEM_EXECUTE), None)
    if code is not None:
        setter_hits, approval_hits, login_hits = _scan(*code)
        if len(login_hits) == 1:
            _login_rva = login_hits[0]
            logging.info(f"{LOG_PREFIX} login check located by signature (+{_login_rva:#x})")
        else:
            logging.warning(f"{LOG_PREFIX} login check signature: {len(login_hits)} hits (need exactly 1)")
        if len(setter_hits) == 1 and len(approval_hits) == 1 and setter_hits[0][1] == approval_hits[0][1]:
            rva, flag = setter_hits[0]
            logging.info(f"{LOG_PREFIX} ready setter located by signature (+{rva:#x}, flag {flag:#x})")
            return Setter(BASE + rva, flag, "signature")
        logging.warning(f"{LOG_PREFIX} signature scan: {len(setter_hits)} setter / {len(approval_hits)} approval hits")
    if pinned:
        m = SIG_SETTER.match(read(BASE + PINNED_SETTER_RVA, 0x40) or b"")
        if m and m.group(1) == m.group(2) and struct.unpack("<I", m.group(1))[0] == PINNED_FLAG_OFFSET:
            logging.info(f"{LOG_PREFIX} ready setter located by pinned address (+{PINNED_SETTER_RVA:#x})")
            return Setter(BASE + PINNED_SETTER_RVA, PINNED_FLAG_OFFSET, "pinned")
    logging.error(
        f"{LOG_PREFIX} could not locate the ready setter safely (build TimeDateStamp {timestamp:#x}). "
        "Player 2 will not be able to spawn in the world on this game version.",
    )
    return None


_setter: Setter | None = None
_located = False


def setter() -> Setter | None:
    """The located setter, scanning once per game session."""
    global _setter, _located
    if not _located:
        _setter = locate()
        _located = True
    return _setter


def is_ready(controller_address: int) -> bool | None:
    found = setter()
    if found is None:
        return None
    value = read(controller_address + found.flag_offset, 1)
    return None if value is None else value != b"\x00"


def mark_ready(controller_address: int) -> bool:
    """Calls the setter for this controller. True if the flag reads set afterwards."""
    found = setter()
    if found is None:
        return False
    ctypes.CFUNCTYPE(None, ctypes.c_void_p)(found.address)(ctypes.c_void_p(controller_address))
    return bool(is_ready(controller_address))


# region Login check


_login_original: bytes | None = None  # the two bytes we replaced, while the patch is on


def _write_code(address: int, data: bytes) -> None:
    old = wintypes.DWORD(0)
    if not _k32.VirtualProtect(address, len(data), 0x40, ctypes.byref(old)):  # PAGE_EXECUTE_READWRITE
        raise OSError(f"VirtualProtect failed ({ctypes.get_last_error()})")
    try:
        ctypes.memmove(address, data, len(data))
    finally:
        _k32.VirtualProtect(address, len(data), old.value, ctypes.byref(old))
        _k32.FlushInstructionCache(_PROCESS, address, len(data))


def login_patch_on() -> bool:
    """Makes the login check answer for every local player. True if it's on (now or already)."""
    global _login_original
    setter()  # the one scan also finds the login check
    if _login_rva is None:
        return False
    site = BASE + _login_rva + LOGIN_JNE_OFFSET
    current = read(BASE + _login_rva, 0x40) or b""
    if not SIG_LOGIN.match(current):
        logging.error(f"{LOG_PREFIX} login check changed since the scan; not patching")
        return False
    jump = current[LOGIN_JNE_OFFSET:LOGIN_JNE_OFFSET + 2]
    if jump == NOP2:
        return True  # already on (a hot reload, or another copy)
    _write_code(site, NOP2)
    _login_original = jump
    logging.info(f"{LOG_PREFIX} login check now answers for Player 2 too")
    return True


def login_patch_off() -> None:
    """Puts the original two bytes back, if we changed them."""
    global _login_original
    if _login_rva is None or _login_original is None:
        return
    site = BASE + _login_rva + LOGIN_JNE_OFFSET
    if read(site, 2) == NOP2:
        _write_code(site, _login_original)
        logging.info(f"{LOG_PREFIX} login check restored")
    _login_original = None


# endregion
