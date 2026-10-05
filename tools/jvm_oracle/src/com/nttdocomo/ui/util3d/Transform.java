package com.nttdocomo.ui.util3d;

/** 4x4 row-major matrix (only the arithmetic the game asks for). */
public class Transform {
    public final float[] m = new float[16];
    public Transform() { setIdentity(); }
    public void setIdentity() { java.util.Arrays.fill(m, 0f); m[0] = m[5] = m[10] = m[15] = 1f; }
    public void set(int i, float v) { m[i] = v; }
    public float get(int i) { return m[i]; }
    public void set(Transform t) { System.arraycopy(t.m, 0, m, 0, 16); }
    public void multiply(Transform t) {
        float[] r = new float[16];
        for (int i = 0; i < 4; i++) for (int j = 0; j < 4; j++) {
            float s = 0; for (int k = 0; k < 4; k++) s += m[i * 4 + k] * t.m[k * 4 + j]; r[i * 4 + j] = s;
        }
        System.arraycopy(r, 0, m, 0, 16);
    }
    public void transpose() {
        for (int i = 0; i < 4; i++) for (int j = i + 1; j < 4; j++) { float t = m[i * 4 + j]; m[i * 4 + j] = m[j * 4 + i]; m[j * 4 + i] = t; }
    }
    public void translate(float x, float y, float z) { Transform t = new Transform(); t.m[3] = x; t.m[7] = y; t.m[11] = z; multiply(t); }
    public void scale(float x, float y, float z) { Transform t = new Transform(); t.m[0] = x; t.m[5] = y; t.m[10] = z; multiply(t); }
    public void lookAt(Vector3D pos, Vector3D look, Vector3D up) {
        Vector3D f = new Vector3D(look.x - pos.x, look.y - pos.y, look.z - pos.z); f.normalize();
        Vector3D s = new Vector3D(f.x, f.y, f.z); s.cross(up); s.normalize();
        Vector3D u = new Vector3D(s.x, s.y, s.z); u.cross(f);
        setIdentity();
        m[0] = s.x; m[1] = s.y; m[2] = s.z; m[3] = -s.dot(pos);
        m[4] = u.x; m[5] = u.y; m[6] = u.z; m[7] = -u.dot(pos);
        m[8] = -f.x; m[9] = -f.y; m[10] = -f.z; m[11] = f.dot(pos);
    }
}
