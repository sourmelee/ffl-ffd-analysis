package com.nttdocomo.ui.graphics3d;

public class Primitive extends DrawableObject3D {
    private final int[] vertices, texcoords;
    private Texture texture;
    public Primitive(int type, int param, int count) {
        int per = type == 3 ? 4 : type == 2 ? 3 : type == 1 ? 2 : 1;   // points/lines/triangles/quads
        vertices = new int[Math.max(1, count) * per * 3];
        texcoords = new int[Math.max(1, count) * per * 2];
    }
    public int[] getVertexArray() { return vertices; }
    public int[] getTextureCoordArray() { return texcoords; }
    public void setTexture(Texture t) { texture = t; }
}
