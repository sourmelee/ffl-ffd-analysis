package com.nttdocomo.ui.graphics3d;

public class Primitive extends DrawableObject3D {
    private final int[] vertices, texcoords;
    private final int type, param, count;
    private Texture texture;
    public Primitive(int type, int param, int count) {
        this.type = type; this.param = param; this.count = count;
        // DoJa's types: 1 points, 2 lines, 3 triangles, 4 quads, 5 point sprites
        int per = type == 4 ? 4 : type == 3 ? 3 : type == 2 ? 2 : 1;
        vertices = new int[Math.max(1, count) * per * 3];
        texcoords = new int[Math.max(1, count) * per * 2];
    }
    public int[] getVertexArray() { return vertices; }
    public int[] getTextureCoordArray() { return texcoords; }
    public void setTexture(Texture t) { texture = t; }
    @Override public java.util.Map<String, Object> describe() {
        java.util.Map<String, Object> m = super.describe();
        m.put("type", type); m.put("param", param); m.put("count", count);
        m.put("texture", texture == null ? null : texture.tagOf());
        m.put("v", fforacle.jvm.GLog.is(vertices));
        m.put("t", fforacle.jvm.GLog.is(texcoords));
        return m;
    }
}
