package com.nttdocomo.ui.util3d;

public class Vector3D {
    public float x, y, z;
    public Vector3D() { }
    public Vector3D(float x, float y, float z) { set(x, y, z); }
    public void set(float x, float y, float z) { this.x = x; this.y = y; this.z = z; }
    public void set(Vector3D v) { set(v.x, v.y, v.z); }
    public float getX() { return x; }
    public float getY() { return y; }
    public float getZ() { return z; }
    public void normalize() {
        float l = (float) Math.sqrt(x * x + y * y + z * z);
        if (l != 0) { x /= l; y /= l; z /= l; }
    }
    public void cross(Vector3D v) {
        float nx = y * v.z - z * v.y, ny = z * v.x - x * v.z, nz = x * v.y - y * v.x;
        set(nx, ny, nz);
    }
    public float dot(Vector3D v) { return x * v.x + y * v.y + z * v.z; }
}
