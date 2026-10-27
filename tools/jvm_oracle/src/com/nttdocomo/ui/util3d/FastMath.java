package com.nttdocomo.ui.util3d;

/** Angles in degrees (the game computes 160 / tan(22.5) for its projection).  StrictMath
 * (fdlibm) in double, rounded to float: the oracle's fixed definition of the platform maths
 * (ffd.mobile.field_screen.fm_sin & co. mirror it). */
public final class FastMath {
    public static float sin(float deg) { return (float) StrictMath.sin(Math.toRadians(deg)); }
    public static float cos(float deg) { return (float) StrictMath.cos(Math.toRadians(deg)); }
    public static float tan(float deg) { return (float) StrictMath.tan(Math.toRadians(deg)); }
    public static float sqrt(float v) { return (float) StrictMath.sqrt(v); }
}
