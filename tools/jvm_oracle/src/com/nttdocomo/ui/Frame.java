package com.nttdocomo.ui;

/** DoJa Frame stub (FFOracle JVM oracle; clean-room API surface, no DoJa code). */
public abstract class Frame {
    public static final int SOFT_KEY_1 = 0;
    public static final int SOFT_KEY_2 = 1;
    public int getWidth() { return fforacle.jvm.Host.SCREEN_W; }
    public int getHeight() { return fforacle.jvm.Host.SCREEN_H; }
    public void setBackground(int c) { }
    public void setSoftLabel(int key, String label) { fforacle.jvm.Host.softLabel(key, label); }
}
