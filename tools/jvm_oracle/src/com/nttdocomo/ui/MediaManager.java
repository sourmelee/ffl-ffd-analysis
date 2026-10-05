package com.nttdocomo.ui;

import java.io.InputStream;

public final class MediaManager {
    /** Returns an opaque sound; the oracle only records which one is played. */
    public static MediaSound getSound(InputStream in) {
        int n = 0;
        try { while (in.read() >= 0) n++; } catch (java.io.IOException e) { }
        return new fforacle.jvm.Host.Sound(n);
    }
    public static MediaSound getSound(String url) { return new fforacle.jvm.Host.Sound(0); }
}
