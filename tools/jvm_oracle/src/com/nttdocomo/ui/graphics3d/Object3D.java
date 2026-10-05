package com.nttdocomo.ui.graphics3d;

public abstract class Object3D {
    public static final int TYPE_TEXTURE = 1;
    /** The game only creates textures through this factory. */
    public static Object3D createInstance(byte[] data) { return new Texture(data); }
    public void dispose() { }
}
