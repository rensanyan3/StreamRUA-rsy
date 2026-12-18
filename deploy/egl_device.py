"""Choose the first working EGL device, including Mesa when DRM is unavailable."""
import ctypes as ct
lib=ct.CDLL('libEGL.so.1')
ptr=ct.c_void_p
lib.eglGetProcAddress.restype=ptr
def proc(name,result,*args):
    return ct.CFUNCTYPE(result,*args)(lib.eglGetProcAddress(name))
query=proc(b'eglQueryDevicesEXT',ct.c_uint,ct.c_int,ptr,ptr)
get=proc(b'eglGetPlatformDisplayEXT',ptr,ct.c_uint,ptr,ptr)
devices=(ptr*32)()
n=ct.c_int()
query(32,devices,ct.byref(n))
for i in range(n.value):
    display=ptr(get(0x313F,devices[i],None))
    if display and lib.eglInitialize(display,None,None):
        lib.eglTerminate(display)
        print(i)
        break
else:
    raise SystemExit("No usable EGL device for WSL2.")
