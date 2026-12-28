"""Runs a command as a user without rights, inside another root folder and without a network.

python launch.py <root folder> <user id> <command...>

Google Colab forbids namespaces, so the network is refused with a system call filter: only sockets between programs
on the same machine can be opened. When the command ends, everything it left running ends too.
"""

import ctypes
import os
import resource
import signal
import struct
import sys

X86_64 = 0xC000003E
SOCKET, IO_URING_SETUP = 41, 425
LOCAL = (1, 16)  # AF_UNIX, AF_NETLINK
ALLOW, REFUSE, KILL = 0x7FFF0000, 0x00050000 | 97, 0x80000000  # 97: address family not supported


def main():
    root, user, command = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
    child = os.fork()
    if child == 0:
        os.chroot(root)
        os.chdir("/")
        resource.setrlimit(resource.RLIMIT_NPROC, (512, 512))
        resource.setrlimit(resource.RLIMIT_DATA, (4 << 30, 4 << 30))
        resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 30, 1 << 30))
        os.umask(0o022)
        os.setgroups([])
        os.setgid(user)
        os.setuid(user)
        no_network()
        os.execv(command[0], command)
    code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
    end_all(user)
    sys.exit(code if code >= 0 else 128 - code)


def no_network():
    def load(offset):
        return struct.pack("HBBI", 0x20, 0, 0, offset)

    def jump(value, yes, no, kind=0x15):  # equal, or 0x35: greater or equal
        return struct.pack("HBBI", kind, yes, no, value)

    def answer(value):
        return struct.pack("HBBI", 0x06, 0, 0, value)

    program = [
        load(4),  # which kind of system call table
        jump(X86_64, 1, 0),
        answer(KILL),
        load(0),  # which system call
        jump(0x40000000, 6, 0, 0x35),  # the second table for the same processor
        jump(IO_URING_SETUP, 5, 0),  # could open sockets unseen
        jump(SOCKET, 0, 3),
        load(16),  # its first argument, the address family
        jump(LOCAL[0], 1, 0),
        jump(LOCAL[1], 0, 1),
        answer(ALLOW),
        answer(REFUSE),
    ]
    code = ctypes.create_string_buffer(b"".join(program))

    class Program(ctypes.Structure):
        _fields_ = (("length", ctypes.c_ushort), ("filter", ctypes.c_void_p))

    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
    filled = Program(len(program), ctypes.addressof(code))
    if libc.prctl(38, 1, None, 0, 0) or libc.prctl(22, 2, ctypes.addressof(filled), 0, 0):
        os._exit(125)


def end_all(user: int):
    for entry in filter(str.isdigit, os.listdir("/proc")):
        try:
            if os.stat(f"/proc/{entry}").st_uid == user:
                os.kill(int(entry), signal.SIGKILL)
        except (FileNotFoundError, ProcessLookupError):
            pass


if __name__ == "__main__":
    main()
