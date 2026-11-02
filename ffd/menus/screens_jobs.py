"""FFD Android menu screens, part 3: the Ability and Job screens (``MenuClass::DrawAbility``,
``DrawJob``) on the GameClass image.

Ability: the member's set abilities (``DrawAbilityWindow``), the learnt list (GameClass
+0x2152c, +0xbe8 rows of it; greyed when already set — ``IsAbilitySetCheck``: bit k − 1 of
+0x1856c), the help line of the ability under the cursor (its class digit, system string
0xE6 + class % 10).  Job: the member's job and level, the job grid (MenuClass +0x370 the jobs,
+0x3c0 their count, +0x788 their animation controllers; 4 / 4 / 5 per row from
``g_JobPos`` 0x319fb4), state 2 the change preview (stat arrows) or the job's ability list
(the job's +0x54 kinds, +0x68 ids, +0x2c points per level; MenuClass +0x6c8 its length).
Spec: ``docs/formats/menu_text.md`` §6.
"""

from __future__ import annotations

from ..text import tokens as T
from .draw import _s32
from .screens import (GREY, L_ROW_H, L_ROWS, L_SCROLL, L_TOP, L_VIEW_H, MN_ANIM_OF, MN_FRAME, MN_SEL_MEMBER,
                      MN_SLIDE_X, MN_STATE, _cdiv, _half)
from .screens_items import GC_MENU_FLAGS, MN_CUR, MN_CUR2, MN_STAT_NEW, MN_STAT_OLD, ItemScreens

GC_LEARNT = 0x2152c                 # the learnt passive abilities (ints)
#: ``g_JobPos`` (.so 0x319fb4): (x, y) of the three rows of the job grid
JOB_ROWS = ((66, 162), (66, 219), (2, 276))
MN_JOB_CUR, MN_JOBS, MN_JOB_N, MN_JOB_ANIMS, MN_JOB_ABIL_N = 0x24, 0x370, 0x3c0, 0x788, 0x6c8
MN_ABIL_HELP = 0x2d0
YELLOW = -0xff01


class JobScreens(ItemScreens):
    """:class:`ffd.menus.screens_items.ItemScreens` plus the Ability and Job screens."""

    def is_ability_set_check(self, k: int) -> int:
        """``IsAbilitySetCheck(k)``: bit k − 1 of +0x1856c."""
        u = _s32(k - 1)
        q = u if u >= 0 else _s32(k + 0x1e)
        return self.mem.u32(self.gc + (q >> 5) * 4 + 0x1856c) >> (u & 0x1f) & 1

    def _master(self, p: int, job: int) -> bool:
        """The member is a master (+0xbc bit 0) at job level 20 in *job*."""
        return bool(self.mem.u8(p + 0xbc) & 1) and self.mem.s8(p + _s32(job) + 0xc4) >= 0x14

    # ------------------------------------------------------------ the Ability screen ---
    def draw_ability(self) -> None:
        """``MenuClass::DrawAbility``."""
        m, t, g = self.mem, self.text, self.g
        sel = self.mi(MN_SEL_MEMBER)
        frame = self.mi(MN_FRAME)
        p = self.party_member_data(sel)
        slide = self.mi(MN_SLIDE_X)
        self.draw_menu_bg()
        self.dl(0x86, slide, 0)
        self.dll(0x87, 0x88)
        t.set_color(-1)
        self.dl(0x89)
        n1 = m.s16(p + 0x2f4)
        if n1 < 1:
            y = 0x50
        else:
            rh = _cdiv(0x48, max(m.u16(p + 0x2f4), 1))
            t.draw_window(g, 0, 0x50, 0x158, _s32(rh * n1 + 4), 0xff)
            y = _s32(rh * n1 + 0x54)
        if m.s16(p + 0x302) > 0:
            t.draw_window(g, 0, y, 0x158, _s32(m.u16(p + 0x302) * 0x2a + 4), 0xff)
        self.draw_widget()
        res = self.draw_ability_window(p, 0, 0x50, self.mi(MN_CUR), False, True, False)
        st = self.mi(MN_STATE)
        if res > 0 and st < 0x16:
            draw, alpha, bob = True, 0xff, True
            if not ((st & 0xFFFFFFFF) < 0x15 and 1 << (st & 0x1f) & 0x100005):
                if self.mu8(0x18) & 1:
                    draw = False
                alpha, bob = (frame & 1) << 7 | 0x40, False
            if draw:
                self.draw_cursor(0x60, _s32(res - 8), 0, alpha, bob, with_alpha=True)
        x7, y8, w6, h5 = self.rect(0x87)
        if not m.u8(p + 0xbc) & 1 and m.s16(p + 0x302) < 1:
            t.set_color(-1)
            t.draw_string_multi_line(g, self.sys_string(0x2c), _s32(x7 + _half(w6)), _s32(y8 + _half(h5)), 0x12, -1)
        else:
            self._learnt_list(x7, y8, h5)
        p2 = self.party_member_data(sel)
        self.draw_member_info_sub(p2, self.anim(self.mi(MN_ANIM_OF + sel * 4)), slide, 0x18)
        if not m.u8(self.gc + GC_MENU_FLAGS) & 3 and self.mi(MN_STATE) in (0x14, 0):
            self.draw_lr(0x86, False)
        self.set_font_size(0xe)
        st = self.mi(MN_STATE)
        if (st - 0x14) & 0xFFFFFFFF < 2:
            x6, y5 = self.lp(0x88, 2), self.lp(0x88, 3)
            self.lp(0x88, 6)
            h19 = self.lp(0x88, 7)
            t.set_color(-1)
            t.draw_string(self.sys_string(self.mi(MN_ABIL_HELP) + 0x46), _s32(x6 + 8), _s32(y5 + _half(h19)), 0x11)
        else:
            if st == 0:
                k = self.mi(MN_CUR)
                n1 = m.s16(p + 0x2f4)
                a = m.s16(p + k * 2 + 0x2f6) if k < n1 else m.s16(p + _s32(k - n1) * 2 + 0x304)
            elif st == 1 and self.mi(MN_CUR2) != 0:
                a = self.gi(GC_LEARNT + _s32(self.mi(MN_CUR2) - 1) * 4)
            else:
                a = 0
            x6, y5, w7, h8 = self.rect(0x88)
            t.set_color(-1)
            desc = b''
            if a >= 1:
                data = self.passive_data(a)
                desc = m.cstr(m.u64(data + 8))
                if not m.u8(data + 0x24) >> 1 & 1:
                    yy = _s32(y5 + h8 - 0x14)
                    t.draw_string(self.sys_string(0x72), _s32(w7 + x6 - 0x34), yy, 0xc)
                    s = self.sys_string(0xe6 + m.u8(data + 0x10) % 10)
                    if len(s) >= 0x40:
                        raise RuntimeError('DrawAbility: __strcat_chk aborts (a 0x40-byte buffer)')
                    t.draw_string(s, _s32(w7 + x6 - 0x1c), yy, 9)
            t.draw_string_multi_line(g, desc, _s32(x6 + 8), _s32(y5 + 8), 9, _s32(w7 - 0x10))
        self.set_font_size(0x10)
        self.draw_player_icon_list()

    def _learnt_list(self, x7: int, y8: int, h5: int) -> None:
        m, t, g = self.mem, self.text, self.g
        adj = self.row_adj
        rh = _cdiv(_s32(h5 - 4), _s32(adj + 5))
        g.set_scissor(0, self.mi(L_TOP), 0x280, self.mi(L_VIEW_H))
        half = _half(rh)
        if adj > -6:
            rhh = self.mi(L_ROW_H)
            k = -1
            yy = _s32(y8 + 2 + (_cdiv(self.mi(L_SCROLL), rhh) * rhh - self.mi(L_SCROLL)))
            while True:
                self.border_window(_s32(x7 + 2), yy, 0xf8, rh, 0xff, 0, 0, False)
                q = _cdiv(self.mi(L_SCROLL), self.mi(L_ROW_H))
                if k + q + 1 < self.mi(L_ROWS):
                    t.set_color(-1)
                    if k + q == -1:
                        t.draw_string(self.sys_string(0x71), _s32(x7 + 0x26), _s32(half + yy), 0x11)
                    else:
                        a = self.gi(GC_LEARNT + _s32(k + q) * 4)
                        data = self.passive_data(a)
                        chk = self.is_ability_set_check(a)
                        self.draw_ability_data(data, _s32(x7 + 0xe), _s32(half + yy), GREY if chk & 1 else -1, 0x11)
                yy = _s32(yy + rh)
                k += 1
                if not k < adj + 5:
                    break
        st = self.mi(MN_STATE)
        if st in (0x15, 1):
            self.draw_cursor(_s32(x7 - 0x12), _s32(y8 + half + self.mi(MN_CUR2) * rh - self.mi(L_SCROLL) - 0x10), 0, 0xff,
                             True, with_alpha=True)
            st = self.mi(MN_STATE)
        if st not in (1, 0x15):
            g.colour = 0x7f
            g.fill_rect(_s32(x7 + 2), _s32(y8 + 2), 0xf8, _s32((adj + 5) * rh))
        g.reset_scissor()

    # ------------------------------------------------------------ the Job screen ---
    def draw_job(self) -> None:
        """``MenuClass::DrawJob``."""
        m, t, g = self.mem, self.text, self.g
        sel = self.mi(MN_SEL_MEMBER)
        p = self.party_member_data(sel)
        frame = self.mi(MN_FRAME)
        slide = self.mi(MN_SLIDE_X)
        jobs = self.ptr(T.GC_JOBS)
        self.draw_menu_bg()
        self.dl(0x41, slide, 0)
        self.dl(0x42)
        if self.mi(MN_STATE) == 2:
            self.dll(0x196, 0x197)
        else:
            self.dl(0x44)
        self.draw_widget()
        m.w64(self.gc + T.GC_MEMBER, p)
        t.set_color(-1)
        t.set_color(-1)
        self.dl(0x47)
        self.dll(0x48, 0x49, slide, 0)
        self.dl(0x4e, slide, 0)
        master = bool(m.u8(p + 0xbc) & 1)
        if not self._master(p, m.u8(p + 0x34)):
            t.set_color(-1)
            self.dll(0x4f, 0x52, slide, 0)
            t.set_color(-1)
            self.dll(0x54, 0x57, slide, 0)
        else:
            t.set_color(YELLOW)
            self.dl(0x53, slide, 0)
        m.w64(self.gc + T.GC_ANIMS, self.anim(self.mi(MN_ANIM_OF + sel * 4)))
        self.dl(0x58, slide, 0)
        self.set_user_value(0, m.s32(self.job_data(m.u8(p + 0x34)) + 0x18))
        self.dl(0x59, slide, 0)
        if master:
            t.set_color(0xe9ffff)
            self.dll(0x4c, 0x4d, slide, 0)
        cur = self.mi(MN_CUR)
        if self.mi(MN_STATE) == 2:
            t.set_color(-1)
            if self.mi(MN_CUR2) == 0:
                self._job_preview(p, jobs)
        j = self.mi(MN_JOBS + _s32(self.mi(MN_CUR)) * 4) if master else m.u8(p + 0x34)
        jd = self.job_data(j)
        lv = m.s8(p + _s32(j) + 0xc4) if m.u8(jd + 0x91) & 1 else 0
        t.set_color(-1)
        if self.mi(MN_STATE) == 0:
            self.set_user_message(0, self.sysmes_ptr(self.mi(MN_JOB_CUR) + 0x6a))
            self.set_user_message(1, self.sysmes_ptr(self.mi(MN_JOB_CUR) + 0x6c))
            rec = 0x198
        else:
            self.set_user_message(0, m.u64(jobs + _s32(j) * 0x98))
            self.set_user_message(1, m.u64(jobs + _s32(j) * 0x98 + 8))
            self.dll(0x5b, 0x5c)
            self.set_user_value(0, j)
            if not self._master(p, j):
                t.set_color(-1)
                self.dll(0x5d, 0x62)
            else:
                t.set_color(YELLOW)
                self.dl(99)
            t.set_color(-1)
            self.dl(0x5a)
            self.set_user_value(0, m.s32(self.job_data(j) + 0x18))
            rec = 100
        self.dl(rec)
        st = self.mi(MN_STATE)
        if st < 2 or st == 10:
            self.draw_lr(0x41, False)
            if not master:
                t.set_color(-1)
                self.dl(0x7b)
            else:
                self._job_grid(p)
        elif st == 2:
            if self.mi(MN_CUR2) == 1:
                self._job_abilities(p, j, lv)
            elif self.mi(MN_CUR2) == 0:
                m.w64(self.gc + T.GC_ANIMS, m.u64(self.mc + 0x7f8))
                m.w64(self.gc + T.GC_ANIMS + 8, m.u64(self.mc + MN_JOB_ANIMS + _s32(self.mi(MN_CUR)) * 8))
                self.dll(0x77, 0x78)
        if self.mi(MN_STATE) == 0:
            x8, y9, w10, h = self.rect(0x44)
            t.set_color(0x80)
            self.gc_fill_rect(x8, y9, w10, h)
            self.dl(0x43)
            self.draw_widget()
            self.border_window(*self.rect(0x45), 0xff, 0, 0, False)
            self.border_window(*self.rect(0x46), 0xff, 0, 0, False)
            t.set_color(-1 if m.u32(p + 0xbc) & 1 else GREY)
            self.dll(0x45, 0x46)
            r = self.mi(MN_JOB_CUR) + 0x45
            cx, cy, ch = self.lp(r, 2), self.lp(r, 3), self.lp(r, 7)
            st0 = self.mi(MN_STATE)
            self.draw_cursor(cx, _s32(cy + _half(ch) - 0x10), 0, 0xff if st0 == 0 else (frame & 1) << 7 | 0x40,
                             st0 == 0, with_alpha=True)
        _ = cur
        self.draw_player_icon_list()

    def _job_preview(self, p: int, jobs: int) -> None:
        """State 2, page 0: the current and the chosen job with their levels, the seven stats
        before (+0x308) and after (+0x33c) with arrows."""
        m, t = self.mem, self.text
        self.set_user_message(0, m.u64(jobs + m.u8(p + 0x34) * 0x98))
        self.dl(0x65)
        cj = self.mi(MN_JOBS + _s32(self.mi(MN_CUR)) * 4)
        self.set_user_message(1, m.u64(jobs + _s32(cj) * 0x98))
        self.dl(0x69)
        if not self._master(p, m.u8(p + 0x34)):
            t.set_color(-1)
            self.dll(0x66, 0x67)
        else:
            t.set_color(YELLOW)
            self.dl(0x68)
        j8 = self.mi(MN_JOBS + _s32(self.mi(MN_CUR)) * 4)
        if not self._master(p, j8):
            t.set_color(-1)
            self.set_user_value(0, self.mi(MN_JOBS + _s32(self.mi(MN_CUR)) * 4))
            self.dll(0x6a, 0x6b)
        else:
            t.set_color(YELLOW)
            self.dl(0x6c)
        t.set_color(-1)
        self.dll(0x6d, 0x73)
        for k in range(7):
            y8 = self.lp(0x6d + k, 3)
            old, new = self.mi(MN_STAT_OLD + 4 * k), self.mi(MN_STAT_NEW + 4 * k)
            self.set_user_value(0, old)
            self.set_user_value(1, new)
            t.set_color(-1)
            self.dl(0x74, 0, y8)
            old, new = self.mi(MN_STAT_OLD + 4 * k), self.mi(MN_STAT_NEW + 4 * k)
            if old < new:
                icon = 0x84
                t.set_color(0x4aff4aff)
            elif new < old:
                icon = 0x85
                t.set_color(-0x1bdc501)
            else:
                icon = 0x83
            self.draw_icon(icon, float(self.lp(0x75, 2)), float(y8), 10, 0, 0xff, -0x100)
            self.dl(0x76, 0, y8)

    def _job_grid(self, p: int) -> None:
        """The learnt jobs (masters): a frame, the job's animation, its level / maximum (or
        "--/--" without levels, the master star 0x87), the hand in state 1."""
        m, t = self.mem, self.text
        k = 0
        while k < self.mi(MN_JOB_N):
            if k < 4:
                row, c = 0, k
            elif k < 8:
                row, c = 1, k - 4
            elif k < 13:
                row, c = 2, k - 8
            else:
                k += 1
                continue
            x9 = _s32(JOB_ROWS[row][0] + c * 0x7f)
            y11 = JOB_ROWS[row][1]
            self.border_window(x9, y11, 0x7f, 0x39, 0xff, 0, 0, False)
            y8 = y11 + 0x1c
            ctrl = m.u64(self.mc + MN_JOB_ANIMS + k * 8)
            m.wf32(ctrl + 0x48, float(_s32(x9 + 0x1e)))
            m.wf32(ctrl + 0x4c, float(y8))
            self.anm_draw(ctrl)
            j = self.mi(MN_JOBS + k * 4)
            if not self._master(p, j):
                if not m.u8(self.job_data(j) + 0x91) & 1:
                    t.draw_string(b'--/--', _s32(x9 + 0x53), y8, 0x12)
                else:
                    lv, mx = m.s8(p + _s32(j) + 0xc4), m.s8(p + _s32(j) + 0xd8)
                    t.set_color(-1 if lv < mx else GREY)
                    t.draw_value_string(lv, _s32(x9 + 0x4c), y8, 0x14)
                    t.set_color(-1)
                    t.draw_string(b'/', _s32(x9 + 0x50), y8, 0x11)
                    t.set_color(GREY if mx > 0x13 else 0xe9ffff)
                    t.draw_value_string(mx, _s32(x9 + 0x70), y8, 0x14)
            else:
                self.draw_icon(0x87, float(_s32(x9 + 0x50)), float(y8), 0x12, 0, 0xff, -0x100)
            if self.mi(MN_STATE) == 1 and k == self.mi(MN_CUR) & 0xFFFFFFFF:
                self.draw_cursor(_s32(x9 - 8), y11 + 0xc, 0, 0xff, True, with_alpha=True)
            k += 1

    def _job_abilities(self, p: int, j: int, lv: int) -> None:
        """State 2, page 1: the job's levels 1..20 (six rows, scrolled): the ability each
        level teaches (+0x54 kind: 1 passive, 2 a spell, 3 with id 1 system string 0x12;
        else system string 0x6f; past the list (+0x6c8) string 0x68), greyed above the
        member's level, the points to the next (+0xec, the job's +0x2c), mastered levels
        (record 0x82) in yellow; the arrows."""
        m, t, g = self.mem, self.text, self.g
        g.set_scissor(0, self.mi(L_TOP), 0x280, self.mi(L_VIEW_H))
        yy, i = 0, 1
        jd = self.ptr(T.GC_JOBS) + _s32(j) * 0x98
        while i != 7:
            sc_, rh = self.mi(L_SCROLL), self.mi(L_ROW_H)
            q = _cdiv(sc_, rh)
            e = _s32(i + q - 1)
            if e > 0x13:
                break
            if e < self.mi(MN_JOB_ABIL_N):
                s = self.sysmes_ptr(0x6f)
                kind = m.s8(jd + e + 0x54)
                if kind != 0:
                    ident = m.s16(jd + e * 2 + 0x68)
                    if kind == 2:
                        s = m.u64(self.magic_data(ident))
                    elif kind == 1:
                        s = m.u64(self.ptr(T.GC_PAS_ABIL) + ident * 0x30)
                    elif kind == 3 and ident == 1:
                        s = self.sysmes_ptr(0x12)
            else:
                s = self.sysmes_ptr(0x68)
            off = _s32(yy + (_cdiv(sc_, rh) * rh - sc_))
            self.set_user_value(0, _s32(i + q))
            self.set_user_message(0, s)
            t.set_color(-1 if e <= lv else GREY)
            self.dll(0x7c, 0x7d, 0, off)
            self.dl(0x7e, 0, off)
            if e < lv:
                t.set_color(YELLOW)
                self.dl(0x82, 0, off)
            else:
                v = m.s16(p + _s32(j) * 2 + 0xec) if _s32(i - lv + q) == 1 else 0
                self.set_user_value(0, v)
                self.set_user_value(1, m.s16(jd + e * 2 + 0x2c))
                self.dll(0x7f, 0x81, 0, off)
            i += 1
            yy += 0x20
        g.reset_scissor()
        self.draw_scroll_cursor()


__all__ = ['JobScreens', 'JOB_ROWS']
