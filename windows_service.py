"""
Runs Eclipse as a Windows Service: auto-starts on boot, restarts on crash (once
configured via `sc failure`, see INSTALL_WINDOWS.txt), no console window, and stays
up across logouts -- unlike `python app.py`, which dies the moment whoever started it
logs out.

Uses waitress instead of Flask's dev server -- gunicorn (the usual production choice)
needs fork(), which doesn't exist on Windows, so it simply won't run here. waitress is
pure Python, no C extensions, and is the standard choice for serving Flask on Windows.

Importing `app` (below) is enough to fully wire the Flask app AND start its in-process
scheduler -- app.py registers every route and calls scheduler.start() at module level,
gated only behind `if __name__ == "__main__"` for the dev-server .run() call itself.
This wrapper never touches that gate; it drives the same `app.app` object with waitress.

Install / start / stop / remove -- run from an elevated (Administrator) prompt, with
the venv active so `pywin32`'s postinstall has registered the pywin32 COM/service
hooks:
    python windows_service.py install
    python windows_service.py start
    python windows_service.py stop
    python windows_service.py remove
Or run in the foreground for testing, no service registration:
    python windows_service.py debug
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import servicemanager
import win32event
import win32service
import win32serviceutil


class EclipseService(win32serviceutil.ServiceFramework):
    _svc_name_ = "Eclipse"
    _svc_display_name_ = "Eclipse PHI Masking Service"
    _svc_description_ = (
        "Discovers and masks PHI/PII in MySQL databases. "
        "Web UI at http://<this-machine>:5050 -- see Windows Services to start/stop."
    )

    def __init__(self, args):
        win32serviceutil.ServiceFramework.__init__(self, args)
        self.stop_event = win32event.CreateEvent(None, 0, 0, None)
        self.server = None

    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        if self.server:
            self.server.close()  # unblocks server.run() in SvcDoRun, lets it exit cleanly
        win32event.SetEvent(self.stop_event)

    def SvcDoRun(self):
        servicemanager.LogMsg(
            servicemanager.EVENTLOG_INFORMATION_TYPE,
            servicemanager.PYS_SERVICE_STARTED,
            (self._svc_name_, ""),
        )
        try:
            self._run_server()
        except Exception as e:
            servicemanager.LogErrorMsg(f"Eclipse service crashed: {e}")
            raise

    def _run_server(self):
        import waitress

        import app as eclipse_app  # noqa: F401 -- import wires routes + starts the scheduler

        host = os.environ.get("ECLIPSE_HOST", "0.0.0.0")
        port = int(os.environ.get("ECLIPSE_PORT", "5050"))

        self.server = waitress.create_server(eclipse_app.app, host=host, port=port, threads=8)
        servicemanager.LogInfoMsg(f"Eclipse listening on {host}:{port}")
        self.server.run()  # blocks until self.server.close() is called from SvcStop


if __name__ == "__main__":
    if len(sys.argv) == 1:
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(EclipseService)
        servicemanager.StartServiceCtrlDispatcher()
    else:
        win32serviceutil.HandleCommandLine(EclipseService)
