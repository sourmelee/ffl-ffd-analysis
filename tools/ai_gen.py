"""Random battle scripts over the whole BSC op set, for ``tools/action_oracle.py`` kind ``ai``
(the original ``BattleScriptExec`` vs ``ffd.battle.bsc_exec``).  Pure generator: returns code
bytes; jump / IF targets always land on instruction boundaries (or the terminator)."""
from __future__ import annotations

import struct


def w(v):
    return struct.pack('>h', v)


def wu(v):
    return struct.pack('>H', v & 0xFFFF)


def l(v):
    return struct.pack('>i', v)


PARAM_GET = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23,
             24, 25, 26, 27, 50, 51, 52, 53, 54, 55, 56, 100, 101, 102, 103, 110, 111, 112, 200, 205,
             243, 250, 260, 281, 28, 99, 113, 300]
PARAM_SET = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 15, 17, 21, 22, 27, 53, 54, 100, 101, 102,
             103, 200, 210, 243, 51, 55, 60]
OTHER = [1, 2, 3, 4, 5, 0x32, 0x33, 0x34, 100, 0x65, 0x66, 0x67, 0x68, 0x69, 7, 200]


class Gen:
    def __init__(self, r, ids, allow_color=True):
        self.r = r
        self.ids = ids                        # {'party': [...member ids], 'mons': [...], 'items': [...]}
        self.allow_color = allow_color
        self.used_color = False

    def pick(self, *c):
        return self.r.choice(c)

    # ------------------------------------------------------------ operands
    def vbank_key(self, write=False):
        r = self.r
        b = self.pick(0, 1, 2, 2, 3, 3, 4, 5, 6) if not write else self.pick(1, 2, 2, 3, 3, 3, 4, 6)
        if b == 0:
            k = self.pick(0, 1, 5, 50, 100, -3, r.randint(-1000, 1000))
        elif b == 1:
            k = r.randint(0, 15)
        elif b == 2:
            k = r.choice(PARAM_SET if write else PARAM_GET)
        elif b == 3:
            k = r.randint(0, 31) if r.random() < 0.7 else r.randint(0, 127)
        elif b == 4:
            iid = self.pick(0x1000, *self.ids['items'])
            k = (iid << 16) | (0 if write else self.pick(0, 1, 2))
        elif b == 5:
            lo = r.randint(0, 20)
            k = (lo << 16) | self.pick(lo + r.randint(0, 30), max(0, lo - 3))
        else:
            k = r.choice(OTHER if not write else [1, 2, 3, 4, 5, 0x33, 100, 7])
        return b, k

    def fbank_key(self):
        r = self.r
        b = self.pick(0, 1, 1, 2, 2, 5, 5, 3)
        if b == 0:
            k = r.randint(0, 15)
        elif b == 1:
            k = self.pick(0x1000, 0x2000, 0x3000) | r.randint(0, 31) if r.random() < 0.8 else 0x8000 | r.randint(0, 4)
        elif b == 2:
            k = r.randint(0, 127)
        elif b == 5:
            k = self.pick(0, 0x1000) | self.pick(0, 1, 2, 3, 4, 5, 6, 7, 9, 10, 12, 14) if r.random() < 0.8 else 0x8000 | r.randint(0, 4)
        else:
            k = r.randint(0, 100)
        return b, k

    def search(self):
        r = self.r
        kind = self.pick(0, 1, 2, 2, 3)
        if kind == 1:
            ident = r.choice(self.ids['party'] + [99])
        elif kind == 2:
            ident = r.choice(self.ids['mons'] + [999])
        elif kind == 3:
            ident = r.randint(-1, 4)
        else:
            ident = 0
        ind = 1 if r.random() < 0.1 else 0
        if ind:
            ident = r.randint(0, 31)
        return kind, ind, ident

    # --------------------------------------------------------------- ops
    def op(self):
        """One instruction as (bytes, jump_slot) — jump_slot = byte offset of a rel s16 the
        linker fills (IF else-target / JMP), or None."""
        r = self.r
        t = self.pick('flag', 'calc', 'calc', 'if', 'if', 'if', 'target', 'target', 'select', 'select',
                      'msg', 'wait', 'pres', 'pres', 'action', 'action', 'rand_action', 'attack',
                      'mods', 'role', 'status', 'tsave', 'jmp', 'evstart', 'show', 'misc', 'misc', 'join')
        if t == 'join':                             # JOIN_PARTY: party ids 0..4, roster 5..8, unknown 9
            return bytes([0x3d, r.randint(0, 9)]), None
        if t == 'flag':
            b, k = self.fbank_key()
            return bytes([7, b]) + wu(k) + bytes([self.pick(0, 1, 2, 3)]), None
        if t == 'calc':
            db, dk = self.vbank_key(write=True)
            sb, sk = self.vbank_key()
            return bytes([8, db]) + l(dk) + bytes([self.pick(0, 1, 2, 3, 4, 5, 6, 7, 8, 9), sb]) + l(sk), None
        if t == 'if':
            sub = self.pick(0, 1, 1, 2, 3, 4, 5, 6)
            if sub == 0:
                b, k = self.fbank_key()
                body = bytes([9, 0, b]) + wu(k) + bytes([self.pick(0, 1), self.pick(0, 0, 1)])
            elif sub == 1:
                ab, ak = self.vbank_key()
                bb, bk = self.vbank_key()
                body = bytes([9, 1, ab]) + l(ak) + bytes([self.pick(0, 1, 2, 3, 4, 5, 6), bb]) + l(bk)
            elif sub == 2:
                mask = self.pick(0x80, 0x40, 0xc0, 0x2000, 1, 0xffffffff, r.getrandbits(32))
                body = bytes([9, 2, r.randint(0, 10)]) + struct.pack('>I', mask) + bytes([self.pick(0, 1, 2, 3), self.pick(0, 0, 1)])
            elif sub == 3:
                body = bytes([9, 3, self.pick(0, 1, 2, 3)]) + w(self.pick(0, 1, 2, 5, -1, r.randint(0, 20)))
            elif sub == 4:
                kind, ind, ident = self.search()
                body = bytes([9, 4, kind, ind]) + w(ident)
            elif sub == 5:
                body = bytes([9, 5, self.pick(0, 1, 2)]) + w(r.randint(0, 50))
            else:
                body = bytes([9, 9])
            return body + b'\0\0', len(body)
        if t == 'jmp':
            return bytes([1]) + b'\0\0', 1
        if t == 'target':
            return bytes([0x0a, self.pick(0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 0xfa, 0xfb, 0xfc, 0xfd, 0xfe, 0xff)]), None
        if t == 'select':
            kind, ind, ident = self.search()
            return bytes([0x0b, kind, ind]) + w(ident), None
        if t == 'role':
            kind, ind, ident = self.search()
            return bytes([0x1e, self.pick(0, 1), kind, ind]) + w(ident), None
        if t == 'msg':
            return self.pick(bytes([0x0c]) + w(r.randint(0, 5)) + bytes([self.pick(0, 1)]), bytes([0x0d]),
                             bytes([0x0e]), bytes([0x0f]) + w(r.randint(0, 5)), bytes([0x10]), bytes([0x11])), None
        if t == 'wait':
            return self.pick(bytes([2, r.randint(0, 5)]), bytes([0x1c]), bytes([0x52]),
                             bytes([0x1a, self.pick(0, 1, 2, 3)])), None
        if t == 'pres':
            c = [bytes([3, 1]), bytes([4]), bytes([5, 2]), bytes([6]), bytes([0x15, self.pick(0xff, 3), self.pick(0, 1)]),
                 bytes([0x17, 0]), bytes([0x19, self.pick(0, 1, 2, 3)]),
                 bytes([0x1d, 1]) + w(7) + bytes([2]), bytes([0x32, 1, 2, 3]), bytes([0x33]),
                 bytes([0x50, self.pick(0, 1, 2, 3, 5)]) + w(r.randint(-20, 20)) + w(r.randint(-20, 20)) + bytes([4]),
                 bytes([0x51, 0, 0, 0]), bytes([0x53, self.pick(0, 1, 2, 3)]) + w(r.randint(-9, 9)) + w(r.randint(-9, 9)),
                 bytes([0x66, 3]) + w(9) + bytes([1]), bytes([0x67]), bytes([0xe6, self.pick(0xff, 2)]),
                 bytes([0xf7]), bytes([0x38]) + w(self.pick(0, 3)) + bytes([1, 2]),
                 bytes([0x1b, self.pick(0, 1), self.pick(0, 1), 3]) + w(5) + bytes([1, self.pick(2, 0xff)])]
            if self.allow_color:
                c += [bytes([0x16, self.pick(0, 1), self.pick(0, 1, 2), r.randint(0, 26)]),
                      bytes([0x18, self.pick(0, 1, 2), r.randint(0, 26), 3, 4, 5, self.pick(0, 1)]),
                      bytes([0xd2, 0, r.randint(0, 26), 1, 2, 0])]
            b = r.choice(c)
            if b[0] in (0x18, 0x16, 0xd2):
                self.used_color = True
            return b, None
        if t == 'action':
            typ = self.pick(0, 0, 1, 1, 2, 3, 5)
            return bytes([0x64, typ]) + w(r.randint(0, 20) if typ != 5 else -1), None
        if t == 'rand_action':
            n = self.pick(0, 1, 2, 3, 9)
            body = bytes([0x65, n])
            for _ in range(n):
                body += bytes([self.pick(0, 1, 10, 50, 255), self.pick(0, 1, 2)]) + w(r.randint(0, 20))
            return body, None
        if t == 'attack':
            sub = self.pick(0, 1, 2, 3, 4, 5)
            head = bytes([0x6e, sub, self.pick(0, 1), self.pick(0, 1), self.pick(0, 0, 1)]) + w(self.pick(100, 50, 200, r.randint(0, 31)))
            if sub == 0:
                return head + bytes([r.randint(0, 8), r.randint(0, 8)]) + w(self.pick(0, 0x40, 0x1ff)), None
            if sub in (1, 2):
                return head + bytes([self.pick(0, 1)]) + w(r.randint(0, 40)) + bytes([r.randint(0, 8), r.randint(0, 8)]) + w(self.pick(0, 0x10)), None
            if sub == 3:
                return head + w(self.pick(0, 1, r.randint(1, 20))), None
            if sub == 4:
                bank, key = self.vbank_key()
                return head + bytes([self.pick(0, 1, 2), 0xfe, 3, bank]) + l(key), None
            return head + w(self.pick(1, 2, 0)), None
        if t == 'mods':
            return self.pick(bytes([0x6f, self.pick(0, 1)]) + w(r.randint(0, 200)), bytes([0x70]),
                             bytes([0x71, r.randint(0, 8), r.randint(0, 8)]) + w(r.randint(0, 0x1fff)), bytes([0x72])), None
        if t == 'status':
            return bytes([0x37, r.randint(0, 10)]) + struct.pack('>I', self.pick(0x80, 0x40, 1, 0x2000, r.getrandbits(32))) + bytes([self.pick(0, 1, 2)]), None
        if t == 'tsave':
            op = self.pick(0x47, 0x48)             # (LOAD 8 reads hooks_off/hook0_done as its count)
            return bytes([op, self.pick(0, 1, 8, 9) if op == 0x47 else self.pick(0, 1, 2, 9)]), None
        if t == 'evstart':
            return bytes([self.pick(0xfa, 0xfb, 0xfc), self.pick(0, 1, 2, 3, 4)]), None
        if t == 'show':
            return bytes([self.pick(0xdc, 0xdd), self.pick(0, 1, 2, 3, 4)]), None
        # misc: command, clear command, open menu, play action, damage phase / apply, phase ops
        if r.random() < 0.15:
            return self.pick(bytes([0x34, r.randint(0, 40), r.randint(0, 3)]),
                             bytes([0x36, self.pick(0, 0, 1), r.randint(0, 3), r.randint(0, 3)]) + w(r.randint(0, 99)) + bytes([r.randint(0, 3)]),
                             bytes([0xf3])), None
        return self.pick(bytes([0x69]), bytes([0x68, self.pick(1, 2, 5)]), bytes([0xfd]), bytes([0x3c]),
                         bytes([0xf5]), bytes([0xf6]), bytes([0xf0]), bytes([0xf2]), bytes([0xf1]),
                         bytes([0x35]) + w(3) + bytes([1, self.pick(0, 1)])), None

    def script(self, n):
        """``n`` random instructions + a terminator, jumps linked to instruction boundaries."""
        items = [self.op() for _ in range(n)]
        term = self.pick(b'\xff', b'\xff', b'\x00', b'\xfe', bytes([0x64, 0, 0, 1]) + b'\xff')
        offs, pos = [], 0
        for b, _j in items:
            offs.append(pos)
            pos += len(b)
        ends = offs + [pos]
        code = bytearray()
        for i, (b, j) in enumerate(items):
            b = bytearray(b)
            if j is not None:
                tgt = self.r.choice(ends[i + 1:])       # forward only: always terminates
                rel = tgt - (offs[i] + j)
                b[j:j + 2] = w(rel)
            code += b
        return bytes(code + term)
