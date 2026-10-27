package com.nttdocomo.ui.graphics3d;

public class Fog extends Object3D {
    int mode, color;
    float near, far;
    public Fog() { }
    public void setMode(int m) { mode = m; }
    public void setLinear(float near, float far) { this.near = near; this.far = far; }
    public void setColor(int c) { color = c; }
    /** The display-list view (mode, linear near / far as float bits, colour). */
    public java.util.List<Object> describe() {
        return new java.util.ArrayList<>(java.util.Arrays.asList(mode, fforacle.jvm.GLog.f(near),
                fforacle.jvm.GLog.f(far), color));
    }
}
