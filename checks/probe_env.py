#!/usr/bin/env python3
"""CoQuill v4 design checks 1 and 11: what is in this session's Python environment?

Standard library only. It installs nothing, changes nothing and sends one web request
(a HEAD request to pypi.org with a 5 second limit). Paths under your home folder are shown as "~".

Run:  python3 probe_env.py
Copy back everything between the two marker lines.
"""
import importlib
import locale
import os
import platform
import shutil
import sys
import tempfile
import time

HOME = os.path.expanduser("~")
OUT = []


def red(value):
    text = str(value)
    if HOME and HOME not in ("/", ""):
        text = text.replace(HOME, "~")
    return text


def item(key, fn):
    try:
        OUT.append((key, red(fn())))
    except Exception as exc:  # noqa: BLE001 - report every failure as a value
        OUT.append((key, "ERROR %s: %s" % (type(exc).__name__, exc)))


def version_of(modname, dist=None):
    try:
        mod = importlib.import_module(modname)
    except Exception as exc:  # noqa: BLE001
        return "NOT IMPORTABLE (%s: %s)" % (type(exc).__name__, exc)
    ver = getattr(mod, "__version__", None)
    if ver is None:
        try:
            from importlib import metadata

            ver = metadata.version(dist or modname)
        except Exception:  # noqa: BLE001
            ver = "version unknown"
    return "ok, %s" % ver


def lxml_version():
    ret = version_of("lxml")
    if ret.startswith("ok"):
        from lxml import etree

        ret += ", etree imports, libxml2 %s" % ".".join(map(str, etree.LIBXML_VERSION))
    return ret


def which_both(*names):
    return "; ".join("%s=%s" % (n, shutil.which(n) or "not found") for n in names)


def timezone():
    parts = ["time.tzname=%s" % (time.tzname,), "strftime=%s" % time.strftime("%Z %z")]
    parts.append("TZ env=%s" % os.environ.get("TZ", "(not set)"))
    try:
        parts.append("/etc/localtime -> %s" % os.path.realpath("/etc/localtime"))
    except OSError:
        pass
    if os.path.isfile("/etc/timezone"):
        parts.append("/etc/timezone=%s" % open("/etc/timezone").read().strip())
    return "; ".join(parts)


def locale_info():
    try:
        current = locale.getlocale()
    except Exception as exc:  # noqa: BLE001
        current = "ERROR %s" % exc
    env = ", ".join("%s=%s" % (k, os.environ.get(k, "-")) for k in ("LANG", "LC_ALL", "LC_CTYPE"))
    return "getlocale=%s; env: %s" % (current, env)


def encodings():
    return (
        "default=%s; preferred=%s; filesystem=%s; stdin=%s; stdout=%s; utf8_mode=%s"
        % (
            sys.getdefaultencoding(),
            locale.getpreferredencoding(False),
            sys.getfilesystemencoding(),
            getattr(sys.stdin, "encoding", None),
            getattr(sys.stdout, "encoding", None),
            sys.flags.utf8_mode,
        )
    )


def writable(path):
    if not os.path.isdir(path):
        return "no such folder"
    try:
        with tempfile.NamedTemporaryFile(dir=path, prefix=".cq_probe_"):
            pass
        return "yes (created and removed a temporary file)"
    except OSError as exc:
        return "NO (%s)" % exc


def network():
    import socket
    import urllib.error
    import urllib.request

    req = urllib.request.Request("https://pypi.org/simple/", method="HEAD")
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return "REACHABLE: HTTP %s in %.1fs" % (resp.status, time.time() - started)
    except urllib.error.HTTPError as exc:
        return "REACHABLE but HTTP %s in %.1fs (a proxy or a block page may be answering)" % (
            exc.code,
            time.time() - started,
        )
    except (urllib.error.URLError, socket.timeout, OSError) as exc:
        return "NOT REACHABLE after %.1fs: %s" % (time.time() - started, getattr(exc, "reason", exc))


def os_name():
    info = platform.platform()
    if os.path.isfile("/etc/os-release"):
        for line in open("/etc/os-release", encoding="utf-8", errors="replace"):
            if line.startswith("PRETTY_NAME="):
                info += " | " + line.split("=", 1)[1].strip().strip('"')
    return info


def main():
    item("python_version", lambda: sys.version.replace("\n", " "))
    item("python_executable", lambda: sys.executable)
    item("os", os_name)
    item("lxml", lxml_version)
    item("docx (python-docx)", lambda: version_of("docx", "python-docx"))
    item("docxtpl", lambda: version_of("docxtpl"))
    item("jinja2", lambda: version_of("jinja2", "Jinja2"))
    item("yaml (PyYAML)", lambda: version_of("yaml", "PyYAML"))
    item("typing_extensions", lambda: version_of("typing_extensions"))
    item("pip", lambda: version_of("pip"))
    item("soffice / libreoffice", lambda: which_both("soffice", "libreoffice"))
    item("pandoc", lambda: which_both("pandoc"))
    item("time_zone", timezone)
    item("locale", locale_info)
    item("encodings", encodings)
    item("working_directory", os.getcwd)
    item("working_directory_writable", lambda: writable(os.getcwd()))
    item("home_writable", lambda: writable(HOME))
    item("temp_dir_writable", lambda: "%s: %s" % (tempfile.gettempdir(), writable(tempfile.gettempdir())))
    item("disk_free_in_cwd_MB", lambda: shutil.disk_usage(os.getcwd()).free // 1_000_000)
    item("proxy_variables_set", lambda: "yes" if any(k.lower().endswith("_proxy") for k in os.environ) else "no")
    item("network_pypi_head", network)

    print("===== CQ-PROBE-ENV BEGIN =====")
    for key, value in OUT:
        print("%s: %s" % (key, value))
    print("===== CQ-PROBE-ENV END =====")


if __name__ == "__main__":
    main()
