"""Read-only Windows fallback when CIM is denied. No serial numbers are collected."""
def supplement(result):
    import winreg
    def read(key, name):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as handle:
                return winreg.QueryValueEx(handle, name)[0].strip()
        except (OSError, AttributeError):
            return None
    cpu = read(r'HARDWARE\DESCRIPTION\System\CentralProcessor\0', 'ProcessorNameString')
    model = read(r'HARDWARE\DESCRIPTION\System\BIOS', 'SystemProductName')
    if cpu:
        result['cpu'] = cpu
    if model and model.lower() not in ('system product name','default string','to be filled by o.e.m.'):
        result['model'] = model
    if not result['disks']:
        result['disks'] = physical_disks()
    if not result['gpu']:
        base = r'SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
        for i in range(16):
            name = read(base + '\\%04d' % i, 'DriverDesc')
            if name and name not in result['gpu']:
                result['gpu'].append(name)
    result['warnings'].append('Резервное чтение из реестра Windows. В списке могут быть ранее установленные видеодрайверы.')

def physical_disks():
    """Query physical drives with zero requested access, without opening volumes for writing."""
    import ctypes as c
    from ctypes import wintypes as w
    api = c.WinDLL("kernel32", use_last_error=True)
    open_device = api.CreateFileW
    open_device.argtypes = [w.LPCWSTR,w.DWORD,w.DWORD,c.c_void_p,w.DWORD,w.DWORD,w.HANDLE]
    open_device.restype = w.HANDLE
    control = api.DeviceIoControl
    control.argtypes = [w.HANDLE,w.DWORD,c.c_void_p,w.DWORD,c.c_void_p,w.DWORD,c.POINTER(w.DWORD),c.c_void_p]
    api.CloseHandle.argtypes = [w.HANDLE]
    disks = []
    for i in range(32):
        handle = open_device(r'\\.\PhysicalDrive' + str(i), 0, 3, None, 3, 0, None)
        if handle == w.HANDLE(-1).value:
            continue
        try:
            count = w.DWORD()
            buf = c.create_string_buffer(4096)
            # IOCTL_STORAGE_QUERY_PROPERTY, StorageDeviceProperty
            query = c.create_string_buffer(12)
            model = None
            if control(handle,0x2D1400,query,12,buf,len(buf),c.byref(count),None) and count.value>=20:
                # Skip virtual disks, VHDs and Storage Spaces to avoid double counting.
                if count.value >= 32 and int.from_bytes(buf.raw[28:32],'little') in (14,15,16):
                    continue
                offset = int.from_bytes(buf.raw[16:20],'little')
                if 0 < offset < count.value:
                    model = buf.raw[offset:count.value].split(b'\0')[0].decode('ascii','replace').strip()
            size = None
            # IOCTL_DISK_GET_DRIVE_GEOMETRY_EX
            if control(handle,0x700A0,None,0,buf,len(buf),c.byref(count),None) and count.value>=32:
                size = round(int.from_bytes(buf.raw[24:32],'little') / 1e9,1)
            if model or size:
                disks.append(dict(model=model,size_gb=size,type='unknown',os_media_type=None))
        finally:
            api.CloseHandle(handle)
    return disks
