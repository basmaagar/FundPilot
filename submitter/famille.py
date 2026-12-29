"""L'agent et tout ce qu'il lance (le pilote de Playwright, le navigateur et ses processus), tués ensemble et d'un seul coup.

Windows : un « job object ». Chaque descendant y naît, et TerminateJobObject les arrête tous, même ceux dont le parent est déjà mort ; `taskkill /T`, qui
remonte les liens de parenté, en laisse parfois quand la machine est chargée. Ailleurs : un groupe de processus."""
import os
import signal
import subprocess

SUSPENDU = 0x4                                               # CREATE_SUSPENDED : rien n'est lancé avant d'être dans le job


def _api():
    import ctypes
    from ctypes import wintypes as w
    k, n = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("ntdll")
    k.CreateJobObjectW.restype, k.CreateJobObjectW.argtypes = w.HANDLE, (w.LPVOID, w.LPCWSTR)
    k.AssignProcessToJobObject.argtypes, k.TerminateJobObject.argtypes, k.CloseHandle.argtypes = (w.HANDLE, w.HANDLE), (w.HANDLE, w.UINT), (w.HANDLE,)
    n.NtResumeProcess.argtypes = (w.HANDLE,)
    return k, n


class Famille:
    """subprocess.Popen(cmd, **kw), plus `tuer()`."""

    def __init__(self, cmd, **kw):
        self.job = None
        if os.name != "nt":
            self.proc = subprocess.Popen(cmd, start_new_session=True, **kw)
            return
        self.k, n = _api()
        self.proc = subprocess.Popen(cmd, creationflags=SUSPENDU, **kw)
        try:
            job = self.k.CreateJobObjectW(None, None)
            if job and self.k.AssignProcessToJobObject(job, int(self.proc._handle)):
                self.job = job
            elif job:
                self.k.CloseHandle(job)
        finally:
            if n.NtResumeProcess(int(self.proc._handle)):       # il ne partirait jamais
                self.proc.kill()

    def tuer(self):
        if os.name != "nt":
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            return
        autour = self._descendants()                          # relevés avant : après, les liens de parenté sont perdus
        if not (self.job and self.k.TerminateJobObject(self.job, 1)):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)], capture_output=True)
        for p in autour:                                      # identity_helper.exe : un auxiliaire que Windows lance pour Edge hors du job
            try:
                p.kill()
            except Exception:                                 # déjà mort
                pass

    def _descendants(self):
        try:
            import psutil                                     # facultatif
            return psutil.Process(self.proc.pid).children(recursive=True)
        except Exception:
            return []

    def __del__(self):
        if self.job:
            self.k.CloseHandle(self.job)                      # ne tue personne : seul tuer() le fait
            self.job = None
