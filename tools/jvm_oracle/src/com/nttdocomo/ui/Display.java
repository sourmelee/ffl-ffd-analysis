package com.nttdocomo.ui;

public final class Display {
    public static final int KEY_PRESSED_EVENT = 0;
    public static final int KEY_RELEASED_EVENT = 1;
    private static Frame current;
    public static void setCurrent(Frame f) { current = f; fforacle.jvm.Host.trace("Display.setCurrent", 0); }
    public static Frame getCurrent() { return current; }
    public static int getWidth() { return fforacle.jvm.Host.SCREEN_W; }
    public static int getHeight() { return fforacle.jvm.Host.SCREEN_H; }
}
