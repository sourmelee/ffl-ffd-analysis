package com.nttdocomo.ui;

public abstract class IApplication {
    public static final int LAUNCH_BROWSER = 1;
    private static IApplication current;
    public IApplication() { current = this; }
    public static IApplication getCurrentApp() { return current; }
    public abstract void start();
    public void resume() { }
    public String[] getArgs() { return fforacle.jvm.Host.appArgs(); }
    public String getSourceURL() { return fforacle.jvm.Host.sourceURL(); }
    public void terminate() { fforacle.jvm.Host.terminate(); }
    public void launch(int type, String[] args) { fforacle.jvm.Host.trace("IApplication.launch", type); }
}
