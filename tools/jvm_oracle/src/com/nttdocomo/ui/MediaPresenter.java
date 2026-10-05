package com.nttdocomo.ui;

public interface MediaPresenter {
    void play();
    void stop();
    void setMediaListener(MediaListener l);
    MediaResource getMediaResource();
    void setAttribute(int attr, int value);
}
