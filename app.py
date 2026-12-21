"""Start-up file of the packaged Mod Check (see packaging/build-linux.sh)."""
import os
import sys

if getattr(sys, "frozen", False):
    # The bundle's libraries are for the bundle only: ssh and the browser need the system's own.
    original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
    os.environ.pop("LD_LIBRARY_PATH", None)
    if original:
        os.environ["LD_LIBRARY_PATH"] = original
    # Each distribution keeps its certificates somewhere else.
    import certifi
    system = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem")
    os.environ.setdefault("SSL_CERT_FILE", next((p for p in system if os.path.exists(p)), certifi.where()))

import gui


def selftest():
    """Run by the build on other Linux systems: the window starts and HTTPS works."""
    import homestead, local, minecraft, modcheck, settings, update
    for module in (settings, modcheck, minecraft, homestead, local, update):
        module.selftest()
    minecraft.modrinth("project/fabric-api")
    app = gui.QApplication(["modcheck"])
    gui.Window().show()
    app.processEvents()
    print(f"window and HTTPS OK on {app.platformName()}", flush=True)
    os._exit(0)


if __name__ == "__main__":
    selftest() if sys.argv[1:] == ["--selftest"] else gui.run()
