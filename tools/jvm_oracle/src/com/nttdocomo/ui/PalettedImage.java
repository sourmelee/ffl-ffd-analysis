package com.nttdocomo.ui;

import java.awt.image.BufferedImage;
import java.awt.image.IndexColorModel;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;

/** DoJa PalettedImage stub: index pixels + a mutable Palette (GIF/BMP via ImageIO). */
public class PalettedImage extends Image {
    byte[] index;
    Palette palette;
    int transparentIndex;

    PalettedImage(int w, int h, byte[] idx, int[] pal) {
        width = w; height = h; index = idx; palette = new Palette(pal);
    }

    public static PalettedImage createPalettedImage(byte[] data) {
        try {
            BufferedImage bi = javax.imageio.ImageIO.read(new ByteArrayInputStream(data));
            if (bi == null) throw new IllegalArgumentException("undecodable image");
            int w = bi.getWidth(), h = bi.getHeight();
            byte[] idx = new byte[w * h];
            int[] pal;
            if (bi.getColorModel() instanceof IndexColorModel) {
                IndexColorModel cm = (IndexColorModel) bi.getColorModel();
                pal = new int[cm.getMapSize()];
                for (int i = 0; i < pal.length; i++) pal[i] = cm.getRGB(i) | 0xff000000;
                int[] px = bi.getRaster().getPixels(0, 0, w, h, (int[]) null);
                for (int i = 0; i < w * h; i++) idx[i] = (byte) px[i];
            } else {   // not paletted: build a palette on the fly
                java.util.LinkedHashMap<Integer, Integer> m = new java.util.LinkedHashMap<>();
                for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) {
                    int c = bi.getRGB(x, y) | 0xff000000;
                    Integer k = m.get(c);
                    if (k == null) { k = m.size(); m.put(c, k); }
                    idx[y * w + x] = (byte) (int) k;
                }
                pal = new int[Math.max(1, m.size())];
                for (java.util.Map.Entry<Integer, Integer> e : m.entrySet()) pal[e.getValue()] = e.getKey();
            }
            return new PalettedImage(w, h, idx, pal);
        } catch (java.io.IOException e) {
            throw new IllegalArgumentException(e);
        }
    }
    public static PalettedImage createPalettedImage(InputStream in) throws java.io.IOException {
        ByteArrayOutputStream bo = new ByteArrayOutputStream();
        byte[] b = new byte[4096]; int n;
        while ((n = in.read(b)) > 0) bo.write(b, 0, n);
        return createPalettedImage(bo.toByteArray());
    }
    public static PalettedImage createPalettedImage(int w, int h) {
        return new PalettedImage(w, h, new byte[w * h], new int[256]);
    }
    public Palette getPalette() { return palette; }
    public void setPalette(Palette p) { palette = p; }
    public void setTransparentIndex(int i) { transparentIndex = i; }
    public int getTransparentIndex() { return transparentIndex; }
    @Override public Graphics getGraphics() { throw new UnsupportedOperationException(); }

    @Override int pixel(int x, int y) {
        int i = index[y * width + x] & 0xff;
        if (transparentEnabled && i == transparentIndex) return 0;
        return i < palette.entries.length ? (palette.entries[i] | 0xff000000) : 0xff000000;
    }
}
