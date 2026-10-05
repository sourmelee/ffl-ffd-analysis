package com.nttdocomo.ui;

/**
 * DoJa Font stub with a fixed 12-pixel metric: half-width characters (ASCII,
 * half-width katakana) are 6 px, everything else 12 px. Line breaking and
 * string widths feed the game's text layout, so this metric is part of the
 * harness contract (documented in docs/development/jvm_oracle.md).
 */
public final class Font {
    private final int type;
    private Font(int type) { this.type = type; }
    public static Font getFont(int type) { return new Font(type); }
    public static Font getDefaultFont() { return new Font(0); }
    public int getHeight() { return 12; }
    public int getAscent() { return 10; }
    public int getDescent() { return 2; }
    public static int charWidth(char c) {
        if (c < 0x80) return 6;
        if (c >= 0xff61 && c <= 0xff9f) return 6;   // half-width katakana
        return 12;
    }
    public int stringWidth(String s) { return getBBoxWidth(s); }
    public int getBBoxWidth(String s) {
        int w = 0;
        for (int i = 0; i < s.length(); i++) w += charWidth(s.charAt(i));
        return w;
    }
    /** Index of the first character that does not fit in {@code width}. */
    public int getLineBreak(String s, int off, int len, int width) {
        int w = 0, i = off, end = off + len;
        while (i < end) {
            int cw = charWidth(s.charAt(i));
            if (w + cw > width) break;
            w += cw; i++;
        }
        if (i == off && i < end) i++;   // always make progress
        return i;
    }
}
