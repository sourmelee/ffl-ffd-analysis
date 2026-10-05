package com.nttdocomo.util;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.util.HashMap;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/** DoJa JarInflater stub: reads a whole jar/zip stream into memory. */
public class JarInflater {
    private final HashMap<String, byte[]> entries = new HashMap<>();
    public JarInflater(InputStream in) throws java.io.IOException {
        ZipInputStream z = new ZipInputStream(in);
        ZipEntry e;
        byte[] buf = new byte[8192];
        while ((e = z.getNextEntry()) != null) {
            ByteArrayOutputStream bo = new ByteArrayOutputStream();
            int n;
            while ((n = z.read(buf)) > 0) bo.write(buf, 0, n);
            entries.put(e.getName(), fforacle.jvm.Host.filterResource(bo.toByteArray()));
        }
    }
    public JarInflater(byte[] data) throws java.io.IOException { this(new ByteArrayInputStream(data)); }
    public InputStream getInputStream(String name) {
        byte[] b = entries.get(name);
        return b == null ? null : new ByteArrayInputStream(b);
    }
    public long getSize(String name) { byte[] b = entries.get(name); return b == null ? -1 : b.length; }
    public void close() { }
}
