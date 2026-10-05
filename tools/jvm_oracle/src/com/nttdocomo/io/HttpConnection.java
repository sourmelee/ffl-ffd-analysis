package com.nttdocomo.io;

public interface HttpConnection extends javax.microedition.io.Connection {
    void connect() throws java.io.IOException;
    long getLength();
    java.io.InputStream openInputStream() throws java.io.IOException;
    java.io.OutputStream openOutputStream() throws java.io.IOException;
    void setRequestMethod(String m) throws java.io.IOException;
    void setRequestProperty(String k, String v) throws java.io.IOException;
}
