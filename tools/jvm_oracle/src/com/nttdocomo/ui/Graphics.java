package com.nttdocomo.ui;

import com.nttdocomo.ui.graphics3d.DrawableObject3D;
import com.nttdocomo.ui.graphics3d.Fog;
import com.nttdocomo.ui.graphics3d.Graphics3D;
import com.nttdocomo.ui.util3d.Transform;
import fforacle.jvm.GLog;

/**
 * DoJa Graphics stub: software rasteriser over an int[] ARGB target. Enough
 * for eyeball screenshots; it is presentation only and never part of a
 * verified contract. 3D calls (Graphics3D) are accepted, not rendered. While
 * {@link GLog#on}, every drawing call is logged (the display list the
 * verified contracts compare).
 */
public class Graphics implements Graphics3D {
    public static final int FLIP_NONE = 0, FLIP_HORIZONTAL = 1, FLIP_VERTICAL = 2, FLIP_ROTATE = 3;

    final int[] px; final int w, h;
    int color = 0xff000000, ox, oy, cx0, cy0, cx1, cy1, flip;
    Font font = Font.getFont(0);
    private java.awt.image.BufferedImage awt;
    /** The image this Graphics draws into (null: the screen). */
    Image owner;

    String tgt() { return owner == null ? "screen" : GLog.img(owner); }
    static void log(Graphics g, String name, Object... a) {
        if (!GLog.on) return;
        Object[] e = new Object[a.length + 2];
        e[0] = g.tgt(); e[1] = name;
        System.arraycopy(a, 0, e, 2, a.length);
        GLog.add(e);
    }

    Graphics(int[] target, int w, int h) { px = target; this.w = w; this.h = h; clearClip(); }
    public static Graphics forBuffer(int[] target, int w, int h) { return new Graphics(target, w, h); }
    Graphics copyState() { return this; }
    public int[] pixels() { return px; }

    public static int getColorOfRGB(int r, int g, int b) { return 0xff000000 | (r & 255) << 16 | (g & 255) << 8 | (b & 255); }
    public static int getColorOfRGB(int r, int g, int b, int a) { return (a & 255) << 24 | (r & 255) << 16 | (g & 255) << 8 | (b & 255); }
    public static int getColorOfName(int name) { return 0xff000000; }

    public void setColor(int c) { log(this, "setColor", c); color = c; }
    public void setFont(Font f) { font = f; }
    public void setOrigin(int x, int y) { log(this, "setOrigin", x, y); ox = x; oy = y; }
    public void setFlipMode(int m) { log(this, "setFlipMode", m); flip = m; }
    public void setClip(int x, int y, int cw, int ch) {
        log(this, "setClip", x, y, cw, ch);
        cx0 = Math.max(0, x + ox); cy0 = Math.max(0, y + oy);
        cx1 = Math.min(w, x + ox + cw); cy1 = Math.min(h, y + oy + ch);
    }
    public void clipRect(int x, int y, int cw, int ch) { log(this, "clipRect", x, y, cw, ch); boolean o = GLog.on; GLog.on = false; setClip(x, y, cw, ch); GLog.on = o; }
    public void clearClip() { log(this, "clearClip"); cx0 = 0; cy0 = 0; cx1 = w; cy1 = h; }
    public void lock() { }
    public void unlock(boolean flush) { }
    public void dispose() { }

    private void put(int x, int y, int c) {
        if (x < cx0 || y < cy0 || x >= cx1 || y >= cy1) return;
        int a = c >>> 24;
        if (a == 0) return;
        int i = y * w + x;
        if (a == 255) { px[i] = c; return; }
        int d = px[i];
        int r = ((c >> 16 & 255) * a + (d >> 16 & 255) * (255 - a)) / 255;
        int g = ((c >> 8 & 255) * a + (d >> 8 & 255) * (255 - a)) / 255;
        int b = ((c & 255) * a + (d & 255) * (255 - a)) / 255;
        px[i] = 0xff000000 | r << 16 | g << 8 | b;
    }
    public void setPixel(int x, int y, int c) { log(this, "setPixel", x, y, c); put(x + ox, y + oy, c | 0xff000000); }
    public void setPixel(int x, int y) { log(this, "setPixel", x, y); put(x + ox, y + oy, color); }
    public void fillRect(int x, int y, int rw, int rh) {
        log(this, "fillRect", x, y, rw, rh);
        for (int j = 0; j < rh; j++) for (int i = 0; i < rw; i++) put(x + ox + i, y + oy + j, color);
    }
    public void clearRect(int x, int y, int rw, int rh) { log(this, "clearRect", x, y, rw, rh); boolean o = GLog.on; GLog.on = false; int c = color; color = 0xffffffff; fillRect(x, y, rw, rh); color = c; GLog.on = o; }
    public void drawRect(int x, int y, int rw, int rh) {
        log(this, "drawRect", x, y, rw, rh);
        boolean o = GLog.on; GLog.on = false;
        drawLine(x, y, x + rw, y); drawLine(x, y + rh, x + rw, y + rh);
        drawLine(x, y, x, y + rh); drawLine(x + rw, y, x + rw, y + rh);
        GLog.on = o;
    }
    public void drawLine(int x0, int y0, int x1, int y1) {
        log(this, "drawLine", x0, y0, x1, y1);
        int dx = Math.abs(x1 - x0), dy = -Math.abs(y1 - y0), sx = x0 < x1 ? 1 : -1, sy = y0 < y1 ? 1 : -1, e = dx + dy;
        while (true) {
            put(x0 + ox, y0 + oy, color);
            if (x0 == x1 && y0 == y1) break;
            int e2 = 2 * e;
            if (e2 >= dy) { e += dy; x0 += sx; }
            if (e2 <= dx) { e += dx; y0 += sy; }
        }
    }
    public void drawString(String s, int x, int y) {
        log(this, "drawString", s, x, y);
        if (s == null || s.isEmpty()) return;
        try {
            if (awt == null) {
                java.awt.image.DirectColorModel cm = new java.awt.image.DirectColorModel(32, 0xff0000, 0xff00, 0xff, 0xff000000);
                java.awt.image.DataBufferInt db = new java.awt.image.DataBufferInt(px, px.length);
                java.awt.image.WritableRaster r = java.awt.image.Raster.createPackedRaster(db, w, h, w, cm.getMasks(), null);
                awt = new java.awt.image.BufferedImage(cm, r, false, null);
            }
            java.awt.Graphics2D g = awt.createGraphics();
            g.setClip(cx0, cy0, cx1 - cx0, cy1 - cy0);
            g.setColor(new java.awt.Color(color, true));
            g.setFont(new java.awt.Font(java.awt.Font.DIALOG, java.awt.Font.PLAIN, 12));
            g.drawString(s, x + ox, y + oy);
            g.dispose();
        } catch (Throwable t) { /* text is cosmetic in the oracle */ }
    }
    public void drawChars(char[] c, int x, int y, int off, int len) { log(this, "drawChars", new String(c, off, len), x, y); boolean o = GLog.on; GLog.on = false; drawString(new String(c, off, len), x, y); GLog.on = o; }

    // Modes 4..7 turn the source region; the transforms follow the game's own quad corners
    // (class_18.method_842 via field_820): 4 = 90 deg counter-clockwise, 6 = 90 deg clockwise,
    // 7 = transpose, 5 = anti-transpose. The footprint of a turned region is bh x bw.
    private void blit(Image img, int dx, int dy, int sx, int sy, int bw, int bh, int dw, int dh) {
        if (img == null || bw <= 0 || bh <= 0 || dw <= 0 || dh <= 0) return;
        int ia = img.alpha;
        boolean turn = flip >= 4 && flip <= 7;
        int fw = turn ? dh : dw, fh = turn ? dw : dh;
        for (int j = 0; j < fh; j++) for (int i = 0; i < fw; i++) {
            int u, v;
            if (!turn) { u = i * bw / dw; v = j * bh / dh; }
            else { u = j * bw / fh; v = i * bh / fw; }
            switch (flip) {
                case FLIP_HORIZONTAL: u = bw - 1 - u; break;
                case FLIP_VERTICAL: v = bh - 1 - v; break;
                case FLIP_ROTATE: u = bw - 1 - u; v = bh - 1 - v; break;
                case 4: u = bw - 1 - u; break;
                case 6: v = bh - 1 - v; break;
                case 7: break;
                case 5: u = bw - 1 - u; v = bh - 1 - v; break;
                default: break;
            }
            int x = sx + u, y = sy + v;
            if (x < 0 || y < 0 || x >= img.width || y >= img.height) continue;
            int c = img.pixel(x, y);
            if ((c >>> 24) == 0) continue;
            if (ia < 255) c = (c & 0xffffff) | ia << 24;
            put(dx + ox + i, dy + oy + j, c);
        }
    }
    public void drawImage(Image img, int x, int y) { log(this, "drawImage", GLog.img(img), GLog.alpha(img), x, y); if (img != null) blit(img, x, y, 0, 0, img.width, img.height, img.width, img.height); }
    public void drawImage(Image img, int dx, int dy, int sx, int sy, int bw, int bh) { log(this, "drawImage", GLog.img(img), GLog.alpha(img), dx, dy, sx, sy, bw, bh); blit(img, dx, dy, sx, sy, bw, bh, bw, bh); }
    public void drawScaledImage(Image img, int dx, int dy, int dw, int dh, int sx, int sy, int sw, int sh) { log(this, "drawScaledImage", GLog.img(img), GLog.alpha(img), dx, dy, dw, dh, sx, sy, sw, sh); blit(img, dx, dy, sx, sy, sw, sh, dw, dh); }
    /** Affine draw; matrix = {m00, m01, m02, m10, m11, m12}, 4096 = 1.0. */
    public void drawImage(Image img, int[] m, int sx, int sy, int bw, int bh) {
        log(this, "drawImageAffine", GLog.img(img), GLog.alpha(img), GLog.is(m), sx, sy, bw, bh);
        if (img == null || m == null || m.length < 6) return;
        double a = m[0] / 4096.0, b = m[1] / 4096.0, c = m[2] / 4096.0, d = m[3] / 4096.0, e = m[4] / 4096.0, f = m[5] / 4096.0;
        double det = a * e - b * d;
        if (Math.abs(det) < 1e-9) return;
        for (int y = cy0; y < cy1; y++) for (int x = cx0; x < cx1; x++) {
            double X = x - ox - c, Y = y - oy - f;
            int u = (int) Math.floor((e * X - b * Y) / det), v = (int) Math.floor((-d * X + a * Y) / det);
            if (u < 0 || v < 0 || u >= bw || v >= bh) continue;
            int col = img.pixel(sx + u, sy + v);
            if ((col >>> 24) == 0) continue;
            if (img.alpha < 255) col = (col & 0xffffff) | img.alpha << 24;
            put(x, y, col);
        }
    }

    // ---- Graphics3D (accepted, not rendered) ----
    public void setTransform(Transform t) { log(this, "setTransform", t == null ? null : GLog.fs(t.m)); }
    public void setPerspectiveView(float a, float b, float c) { log(this, "setPerspectiveView", GLog.f(a), GLog.f(b), GLog.f(c)); }
    public void setFog(Fog f) { log(this, "setFog", f == null ? null : f.describe()); }
    public void renderObject3D(DrawableObject3D o, Transform t) {
        log(this, "renderObject3D", o == null ? null : o.describe(), t == null ? null : GLog.fs(t.m));
    }
    public void flushBuffer() { log(this, "flushBuffer"); }
}
