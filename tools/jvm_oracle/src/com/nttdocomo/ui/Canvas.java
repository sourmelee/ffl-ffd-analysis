package com.nttdocomo.ui;

/**
 * DoJa Canvas stub. {@link #getKeypadState()} is the frame boundary of the
 * game's main loop: the oracle parks the game thread there between frames.
 */
public abstract class Canvas extends Frame {
    private Graphics screen;
    public Canvas() { screen = fforacle.jvm.Host.screenGraphics(); }
    public Graphics getGraphics() { return screen; }
    public int getKeypadState() { return fforacle.jvm.Host.frameBoundary(this); }
    public int getKeypadState(int group) { return group == 0 ? getKeypadState() : 0; }
    public void repaint() { }
    public void repaint(int x, int y, int w, int h) { }
    public abstract void paint(Graphics g);
    public void processEvent(int type, int param) { }
}
