package com.nttdocomo.ui.util3d;

/** Angles in degrees (the game computes 160 / tan(22.5) for its projection). */
public final class FastMath {
    public static float sin(float deg) { return (float) Math.sin(Math.toRadians(deg)); }
    public static float cos(float deg) { return (float) Math.cos(Math.toRadians(deg)); }
    public static float tan(float deg) { return (float) Math.tan(Math.toRadians(deg)); }
    public static float sqrt(float v) { return (float) Math.sqrt(v); }
}
