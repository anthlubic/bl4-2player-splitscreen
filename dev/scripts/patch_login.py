# Dev bridge script: let the "is this local player logged in?" check answer for every local player, not only #0.
# The function (fingerprinted) starts: sub rsp,28h / xor eax,eax / test edx,edx / jne +17h / ...; the jne returns
# "not logged in" for any LocalUserNum other than 0. NOP-ing it makes player 2 get the same answer as player 1.
# Set RESTORE = True before running to put the original bytes back.
import ctypes
import sys

RESTORE = globals().get("RESTORE", False)
FINGERPRINT = bytes.fromhex("4883ec2831c085d27517488b89880100004885c9740b488b01ff50080fb6c0ffc04883c428c3")
JNE_AT = 8
b = sys.modules["bl4ss"]
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.VirtualProtect.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)]
k32.FlushInstructionCache.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
addr = b.native.BASE + 0x1239C68
now = b.native.read(addr, len(FINGERPRINT))
patched = bytearray(FINGERPRINT)
patched[JNE_AT:JNE_AT + 2] = b"\x90\x90"


def write(at, data):
    old = ctypes.c_uint32(0)
    if not k32.VirtualProtect(at, len(data), 0x40, ctypes.byref(old)):
        raise OSError(ctypes.get_last_error())
    ctypes.memmove(at, data, len(data))
    k32.VirtualProtect(at, len(data), old.value, ctypes.byref(old))
    k32.FlushInstructionCache(k32.GetCurrentProcess(), at, len(data))


if RESTORE:
    if now == bytes(patched):
        write(addr + JNE_AT, FINGERPRINT[JNE_AT:JNE_AT + 2])
        print("restored original login check")
    else:
        print("not patched; nothing to restore")
elif now == FINGERPRINT:
    write(addr + JNE_AT, b"\x90\x90")
    print("login check now answers for every local player")
elif now == bytes(patched):
    print("already patched")
else:
    print("bytes don't match the known function; not touching it:", now.hex() if now else None)
