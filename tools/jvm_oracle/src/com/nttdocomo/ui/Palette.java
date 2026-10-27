package com.nttdocomo.ui;

public class Palette {
    int[] entries;
    public Palette(int n) { entries = new int[n]; }
    Palette() { entries = new int[0]; }   // for the oracle's object writes
    Palette(int[] e) { entries = e; }
    public int getEntryCount() { return entries.length; }
    public int getEntry(int i) { return entries[i]; }
    public void setEntry(int i, int color) { if (i >= 0 && i < entries.length) entries[i] = color | 0xff000000; }
}
