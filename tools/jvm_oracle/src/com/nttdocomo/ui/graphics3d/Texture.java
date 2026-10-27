package com.nttdocomo.ui.graphics3d;

public class Texture extends Object3D {
    public final int size;
    /** The oracle's name for this texture in the display list (set by the harness). */
    public String tag;
    public Texture(byte[] data) { size = data == null ? 0 : data.length; }
    public Texture(byte[] data, boolean model) { this(data); }
    public String tagOf() { return tag != null ? tag : "tex:" + size; }
}
