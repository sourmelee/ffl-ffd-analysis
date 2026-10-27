package com.nttdocomo.ui;

/**
 * DoJa Image stub: a mutable ARGB image (createImage) or the base of
 * PalettedImage. Pixels are kept as int[] so the oracle can screenshot.
 */
public class Image {
    protected int width, height;
    protected int[] argb;               // null for paletted images
    protected int alpha = 255;
    /** The last value the game passed to setAlpha (the display list shows it unclamped). */
    protected int alphaSet = 255;
    protected boolean transparentEnabled;
    protected int transparentColor;
    private Graphics graphics;
    boolean disposed;
    /** The oracle's name for this image in the display list (set by the harness). */
    public String tag;

    public static String tagOf(Image im) {
        if (im == null) return null;
        return im.tag != null ? im.tag : "img:" + im.width + "x" + im.height;
    }
    public static int alphaOf(Image im) { return im == null ? 255 : im.alphaSet; }

    protected Image() { }
    Image(int w, int h) { width = w; height = h; argb = new int[w * h]; java.util.Arrays.fill(argb, 0xffffffff); }

    public static Image createImage(int w, int h) { return new Image(w, h); }
    public static Image createImage(int w, int h, int[] data, int off) {
        Image im = new Image(w, h);
        System.arraycopy(data, off, im.argb, 0, w * h);
        return im;
    }
    public Graphics getGraphics() {
        if (argb == null) throw new UnsupportedOperationException("paletted image has no Graphics");
        if (graphics == null) { graphics = new Graphics(argb, width, height); graphics.owner = this; }
        return graphics.copyState();
    }
    public int getWidth() { return width; }
    public int getHeight() { return height; }
    public void setAlpha(int a) { alphaSet = a; alpha = Math.max(0, Math.min(255, a)); }
    public int getAlpha() { return alpha; }
    public void setTransparentColor(int c) {
        fforacle.jvm.GLog.add(tagOf(this), "setTransparentColor", c);
        transparentColor = c | 0xff000000;
    }
    public void setTransparentEnabled(boolean b) {
        fforacle.jvm.GLog.add(tagOf(this), "setTransparentEnabled", b);
        transparentEnabled = b;
    }
    public void dispose() { disposed = true; }

    /** ARGB of pixel (x, y) with transparency applied (alpha 0 = skip). */
    int pixel(int x, int y) {
        int c = argb[y * width + x];
        if (transparentEnabled && (c | 0xff000000) == transparentColor) return 0;
        return c | 0xff000000;
    }
    int[] raw() { return argb; }
    /** Oracle access to a mutable image's pixels. */
    public static int[] argbOf(Image im) { return im.argb; }
}
