package com.nttdocomo.ui;

public interface MediaResource {
    void use() throws Exception;
    void unuse();
    void dispose();
}
