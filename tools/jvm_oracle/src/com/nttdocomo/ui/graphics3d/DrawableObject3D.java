package com.nttdocomo.ui.graphics3d;

public abstract class DrawableObject3D extends Object3D {
    protected int blendMode;
    protected float transparency = 1.0f;
    protected boolean perspective;
    public void setBlendMode(int m) { blendMode = m; }
    public void setTransparency(float t) { transparency = t; }
    public void setPerspectiveCorrectionEnabled(boolean b) { perspective = b; }
    /** The display-list view of this object (see fforacle.jvm.GLog). */
    public java.util.Map<String, Object> describe() {
        java.util.Map<String, Object> m = new java.util.LinkedHashMap<>();
        m.put("blend", blendMode);
        m.put("transparency", fforacle.jvm.GLog.f(transparency));
        m.put("perspective", perspective);
        return m;
    }
}
