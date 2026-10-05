package javax.microedition.io;

import java.io.DataInputStream;
import java.io.DataOutputStream;

/**
 * CLDC Connector stub: scratchpad:/// and resource:/// are served by the
 * oracle Host from the user's own files; network URLs fail (offline).
 */
public final class Connector {
    public static final int READ = 1, WRITE = 2, READ_WRITE = 3;
    public static Connection open(String url) throws java.io.IOException { return open(url, READ_WRITE, false); }
    public static Connection open(String url, int mode) throws java.io.IOException { return open(url, mode, false); }
    public static Connection open(String url, int mode, boolean timeouts) throws java.io.IOException {
        fforacle.jvm.Host.trace("Connector.open " + url, mode);
        throw new java.io.IOException("offline (FFOracle JVM oracle)");
    }
    public static DataInputStream openDataInputStream(String url) throws java.io.IOException {
        return new DataInputStream(fforacle.jvm.Host.openInput(url));
    }
    public static java.io.InputStream openInputStream(String url) throws java.io.IOException { return openDataInputStream(url); }
    public static DataOutputStream openDataOutputStream(String url) throws java.io.IOException {
        return new DataOutputStream(fforacle.jvm.Host.openOutput(url));
    }
    public static java.io.OutputStream openOutputStream(String url) throws java.io.IOException { return openDataOutputStream(url); }
}
