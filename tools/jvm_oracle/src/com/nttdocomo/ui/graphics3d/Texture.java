package com.nttdocomo.ui.graphics3d;

public class Texture extends Object3D {
    public final int size;
    public Texture(byte[] data) { size = data == null ? 0 : data.length; }
    public Texture(byte[] data, boolean model) { this(data); }
}
