package com.nttdocomo.ui;

/**
 * DoJa AudioPresenter stub. play()/stop() are recorded in the oracle trace;
 * completion events are delivered by the Host at frame boundaries according
 * to the configured policy (see Host.audioPolicy).
 */
public class AudioPresenter implements MediaPresenter {
    public static final int AUDIO_PLAYING = 1, AUDIO_COMPLETE = 2, AUDIO_STOPPED = 3;
    public final int port;
    MediaSound sound;
    MediaListener listener;
    public int remaining = -1;   // frames until AUDIO_COMPLETE (-1 = never)
    private AudioPresenter(int port) { this.port = port; }
    private static final AudioPresenter[] ports = new AudioPresenter[16];
    public static synchronized AudioPresenter getAudioPresenter() { return getAudioPresenter(0); }
    public static synchronized AudioPresenter getAudioPresenter(int port) {
        AudioPresenter p = new AudioPresenter(port);
        ports[port & 15] = p;
        fforacle.jvm.Host.registerAudio(p);
        return p;
    }
    public void setSound(MediaSound s) { sound = s; }
    public MediaSound getSound() { return sound; }
    public MediaResource getMediaResource() { return sound; }
    public void setAttribute(int a, int v) { }
    public void setMediaListener(MediaListener l) { listener = l; }
    public MediaListener listener() { return listener; }
    public void play() {
        fforacle.jvm.Host.audioPlay(this);
        if (listener != null) listener.mediaAction(this, AUDIO_PLAYING, 0);
    }
    public void play(int n) { play(); }
    public void stop() {
        boolean was = remaining != -1 || sound != null;
        remaining = -1;
        fforacle.jvm.Host.audioStop(this);
        if (listener != null && was) listener.mediaAction(this, AUDIO_STOPPED, 0);
    }
}
