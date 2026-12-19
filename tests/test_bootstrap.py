#!/usr/bin/env python3
"""End-to-end launcher and runtime execution tests."""
import argparse
import io
import zipfile
import http.server
import os
import shutil
import subprocess
import tempfile
import threading
import time
import winreg
from pathlib import Path
from streaming_zip import normalize


class Server(http.server.ThreadingHTTPServer):
    allow_reuse_address = True


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        server = self.server
        if self.path == "/1KB.ini":
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{server.server_port}/manifest.ini")
            self.end_headers()
            return
        if self.path == "/manifest.ini":
            output = io.BytesIO()
            with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('application.exe', server.application)
            server.package = normalize(output.getvalue())
            body = (
                f"version={server.version}\n"
                f"download=http://localhost:{server.server_port}/application-{server.version}.zip\n"
                f"updates={server.updates}\n"
            ).encode()
        elif self.path.startswith("/application-") and self.path.endswith(".zip"):
            server.application_requests += 1
            if server.fail_application:
                self.send_response(503)
                self.end_headers()
                return
            body = server.package
        elif self.path == "/runtime.exe":
            server.runtime_requests += 1
            body = server.runtime
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def cleanup_test_integrations():
    uninstall = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    marker = "\\Temp\\1KB.exe runtime "
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, uninstall, 0, winreg.KEY_READ | winreg.KEY_WRITE) as parent:
        doomed = []
        index = 0
        while True:
            try:
                name = winreg.EnumKey(parent, index)
            except OSError:
                break
            index += 1
            try:
                with winreg.OpenKey(parent, name) as key:
                    location = winreg.QueryValueEx(key, "InstallLocation")[0]
                    display = winreg.QueryValueEx(key, "DisplayName")[0]
                if marker.lower() in location.lower() and display in ("capture-runtime", "capture-gui"):
                    doomed.append(name)
            except OSError:
                pass
        for name in doomed:
            winreg.DeleteKey(parent, name)
    programs = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    for name in ("capture-runtime.lnk", "capture-gui.lnk"):
        (programs / name).unlink(missing_ok=True)


def wait_for(predicate, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def check_empty_manager_stays_open(builder, root):
    local = root / "empty-manager"
    local.mkdir()
    env = os.environ.copy()
    env["LOCALAPPDATA"] = str(local)
    env["TMP"] = str(local)
    process = subprocess.Popen(
        [str(builder)], env=env, creationflags=subprocess.CREATE_NEW_CONSOLE,
    )
    try:
        time.sleep(2)
        assert process.poll() is None, "empty manager exited instead of waiting at New App"
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=5)
    assert (local / "1kb").is_dir()


def build_launcher(builder, application, local, app_id):
    env = os.environ.copy()
    env["LOCALAPPDATA"] = str(local)
    env["TMP"] = str(local)
    result = subprocess.run(
        [str(builder), str(application)], env=env, input=f"{app_id}\n\n\nq\n",
        capture_output=True, text=True, errors="replace", timeout=60,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    records = list((local / "1kb").rglob("app.ini"))
    assert len(records) == 1, (result.stdout, result.stderr, records)
    launcher = records[0].parent / f"{application.stem}.exe"
    assert launcher.exists() and launcher.stat().st_size <= 1024
    assert "console_mode=" not in records[0].read_text()
    assert "1kb=" not in records[0].read_text()
    return launcher, env


def rebuild_with_settings(builder, application, local, app_id, *settings):
    launcher, env = build_launcher(builder, application, local, app_id)
    record = next((local / "1kb").rglob("app.ini"))
    with record.open("a") as config:
        for setting in settings:
            config.write(setting + "\n")
    result = subprocess.run(
        [str(builder), str(application)], env=env, input="3\n\nq\nq\n",
        capture_output=True, text=True, errors="replace", timeout=120,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    return launcher


def check_conventional_icons(builder, authored, largest, no_icon, root, app_id):
    authored_local = root / "authored-icons"
    authored_local.mkdir()
    launcher = rebuild_with_settings(builder, authored, authored_local, app_id, "1kb=no")
    largest_local = root / "largest-icon"
    largest_local.mkdir()
    old_style = rebuild_with_settings(builder, largest, largest_local, app_id, "1kb=no")
    fallback_local = root / "icon-fallback"
    fallback_local.mkdir()
    fallback = rebuild_with_settings(builder, no_icon, fallback_local, app_id, "1kb=no")
    removed_local = root / "icons-removed"
    removed_local.mkdir()
    removed = rebuild_with_settings(builder, authored, removed_local, app_id, "1kb=no", "remove_icon=yes")
    subprocess.run([
        "py", "-3", str(Path(__file__).with_name("conventional_icon_test.py")),
        "--authored", str(authored), "--launcher", str(launcher),
        "--fallback", str(fallback), "--removed", str(removed),
    ], check=True, timeout=60)
    print(f"conventional fixture bytes before/after: {old_style.stat().st_size}/{launcher.stat().st_size}")


def check_github_identity_casing(builder, application, root):
    launchers = []
    for index, spelling in enumerate(("gh:1KB-exe/1KB", "gh:1kb-exe/1kb", "gh:1Kb-Exe/1kB")):
        local = root / f"github-{index}"
        local.mkdir()
        env = os.environ.copy()
        env["LOCALAPPDATA"] = str(local)
        env["TMP"] = str(local)
        result = subprocess.run(
            [str(builder), str(application)], env=env, input=f"{spelling}\n\n\nq\n",
            capture_output=True, text=True, errors="replace", timeout=60,
        )
        assert result.returncode == 0, (result.stdout, result.stderr)
        record = local / "1kb" / "1kb-exe" / "1kb" / "app.ini"
        assert record.exists()
        assert "app_id=gh:1kb-exe/1kb\n" in record.read_text()
        assert "gh:1kb-exe/1kb" in result.stdout
        launcher = record.parent / f"{application.stem}.exe"
        launchers.append(launcher.read_bytes())
    assert launchers[0] == launchers[1] == launchers[2]
    assert launchers[0][:8] == b"MZ\x00\xc0PE\0\0" and launchers[0][-1] == 0

    # The builder reads the completed file back and checks all eight secret
    # bytes. For short private identities the last one is in the DOS header.
    local = root / "github-private"
    local.mkdir()
    env.update(LOCALAPPDATA=str(local), TMP=str(local))
    result = subprocess.run(
        [str(builder), str(application)], env=env, input="gh:sample/private\n7\nyes\n8\n\nq\n",
        capture_output=True, text=True, errors="replace", timeout=60,
    )
    launcher = local / "1kb" / "sample" / "private" / f"{application.stem}.exe"
    assert result.returncode == 0 and launcher.exists(), (result.stdout, result.stderr)
    private = launcher.read_bytes()
    body = private[3]
    assert 0 < body < 63
    # One guard + encoded body + eight secret bytes + trailer, less two in DOS.
    assert len(private) == len(launchers[0]) + body + 7
    assert private[-body-8] == 0


def build_conventional_launcher(builder, application, runtime, local, app_id, server):
    launcher, env = build_launcher(builder, application, local, app_id)
    print(f"tiny launcher bytes: {launcher.stat().st_size}")
    application_bytes = application.read_bytes()
    application_pe = int.from_bytes(application_bytes[0x3c:0x40], "little")
    console = int.from_bytes(application_bytes[application_pe + 92:application_pe + 94], "little") == 3
    tiny_row, save_row = (5, 8) if console else (4, 7)
    result = subprocess.run(
        [str(builder), str(application)], env=env,
        input=f"2\n{tiny_row}\nno\n{save_row}\n\nq\nq\n", capture_output=True,
        text=True, errors="replace", timeout=60,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    config = next((local / "1kb").rglob("app.ini"))
    assert config.read_text().count("1kb=no\n") == 1
    data = launcher.read_bytes()
    pe_offset = int.from_bytes(data[0x3c:0x40], "little")
    sections = int.from_bytes(data[pe_offset + 6:pe_offset + 8], "little")
    characteristics = int.from_bytes(data[pe_offset + 22:pe_offset + 24], "little")
    optional = pe_offset + 24
    dll_characteristics = int.from_bytes(data[optional + 70:optional + 72], "little")
    assert data[:2] == b"MZ" and data[pe_offset:pe_offset + 4] == b"PE\0\0"
    assert pe_offset >= 0x40 and sections > 0
    assert characteristics & 2
    assert dll_characteristics & 0x40 and dll_characteristics & 0x100
    assert int.from_bytes(data[optional + 68:optional + 70], "little") == (3 if console else 2)
    assert "1KB.exe conventional application launcher".encode("utf-16-le") in data
    product_version = (Path(__file__).parents[1] / "VERSION").read_text().strip()
    assert product_version.encode("utf-16-le") in data
    assert b"requestedExecutionLevel" in data and len(data) > 1024

    # A valid stable runtime is used directly without a signature sidecar or
    # any fallback to the tiny runtime location.
    stable_dir = local / "1KB"
    stable_dir.mkdir(exist_ok=True)
    stable = stable_dir / "1KB-runtime.exe"
    shutil.copy2(runtime, stable)
    (stable_dir / "last-runtime-update-check.txt").write_text("1\n")
    output = local / "conventional-output.txt"
    env["BOOTSTRAP_TEST_OUTPUT"] = str(output)
    launched = subprocess.run([str(launcher), "conventional launch"], env=env, timeout=40)
    assert launched.returncode == 37 and output.exists()
    assert "conventional launch" in output.read_text(encoding="utf-16-le")
    assert not (stable_dir / "1KB-runtime.sig").exists()
    assert not (local / "r").exists()
    time.sleep(1)  # let the launcher's no-op runtime-update worker release its mutex

    # Runtime self-update uses the existing helper handoff, but targets the
    # LocalAppData stable file rather than %TMP%\\r.
    (stable_dir / "last-runtime-update-check.txt").unlink(missing_ok=True)
    server.runtime = runtime.read_bytes() + b"CONVENTIONAL-UPDATE"
    before = server.runtime_requests
    update_env = env.copy()
    update_env["ONEKB_RUNTIME_TEST_UPDATE"] = f"http://localhost:{server.server_port}/runtime.exe"
    assert subprocess.run([str(stable)], env=update_env, timeout=40).returncode == 0
    updated = wait_for(lambda: stable.exists() and stable.read_bytes().endswith(b"CONVENTIONAL-UPDATE"))
    assert updated, (server.runtime_requests, [path.name for path in stable_dir.iterdir()])
    assert server.runtime_requests == before + 1
    assert not (local / "r").exists()
    return launcher


def detach_console_launcher(builder, application, local):
    env = os.environ.copy()
    env["LOCALAPPDATA"] = str(local)
    env["TMP"] = str(local)
    # Open the remembered app, edit Console behavior, then save and rebuild.
    result = subprocess.run(
        [str(builder), str(application)], env=env,
        input="2\n4\ndetached\n8\n\nq\nq\n", capture_output=True,
        text=True, errors="replace", timeout=60,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    records = list((local / "1kb").rglob("app.ini"))
    assert len(records) == 1
    assert "console_mode=detached\n" in records[0].read_text()
    return records[0].parent / f"{application.stem}.exe", env


def change_release_to_gui(builder, old_application, gui_application, local):
    env = os.environ.copy()
    env["LOCALAPPDATA"] = str(local)
    env["TMP"] = str(local)
    result = subprocess.run(
        [str(builder), str(old_application)], env=env,
        input=f"2\n2\n{gui_application}\n7\n\nq\nq\n",
        capture_output=True, text=True, errors="replace", timeout=60,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    records = list((local / "1kb").rglob("app.ini"))
    assert len(records) == 1
    text = records[0].read_text()
    assert f"release={gui_application.resolve()}\n" in text
    assert "console_mode=" not in text


def prepare_runtime(local, runtime):
    shutil.copy2(runtime, local / "r")
    (local / "1kb").mkdir(exist_ok=True)
    (local / "1kb" / "last-runtime-update-check.txt").write_text("1\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--builder", required=True)
    parser.add_argument("--capture-runtime", required=True)
    parser.add_argument("--gui-runtime", required=True)
    parser.add_argument("--no-icon-runtime", required=True)
    parser.add_argument("--authored-icons", required=True)
    parser.add_argument("--largest-icon", required=True)
    parser.add_argument("--test-runtime", required=True)
    args = parser.parse_args()
    cleanup_test_integrations()
    builder = Path(args.builder).resolve()
    capture = Path(args.capture_runtime).resolve()
    gui = Path(args.gui_runtime).resolve()
    no_icon = Path(args.no_icon_runtime).resolve()
    authored = Path(args.authored_icons).resolve()
    largest = Path(args.largest_icon).resolve()
    runtime = Path(args.test_runtime).resolve()

    server = Server(("127.0.0.1", 0), Handler)
    server.application = capture.read_bytes()
    server.application_requests = 0
    server.runtime_requests = 0
    server.fail_application = False
    server.version = "1.2.3"
    server.updates = "background"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory(prefix="1KB.exe runtime ") as temporary:
            root = Path(temporary)
            app_id = f"http://localhost:{server.server_port}/1KB.ini#capture-runtime"

            # Explorer-style first launch must wait at New App rather than
            # treating the new console's initial resize event as cancellation.
            check_empty_manager_stays_open(builder, root)

            # Concurrent recovery-cache runtimes must atomically promote a valid
            # canonical runtime without sharing a fixed download destination.
            recovery = root / "recovery"
            recovery.mkdir()
            recovery_env = os.environ.copy()
            recovery_env["LOCALAPPDATA"] = str(recovery)
            recovery_env["TMP"] = str(recovery)
            candidates = [recovery / "cache-a.exe", recovery / "cache-b.exe"]
            processes = []
            for index, candidate in enumerate(candidates):
                shutil.copy2(runtime, candidate)
                env = recovery_env.copy()
                env["ONEKB_RUNTIME_TEST_OUTPUT"] = str(recovery / f"recovery-{index}.exe")
                processes.append(subprocess.Popen([str(candidate)], env=env))
            assert all(process.wait(timeout=40) == 43 for process in processes)
            canonical = recovery / "r"
            assert canonical.read_bytes() == runtime.read_bytes()

            # Display casing never changes GitHub identity, storage, or launcher bytes.
            check_github_identity_casing(builder, capture, root)

            # Conventional launchers retain the standard Windows icon sizes,
            # retain the template fallback, and can remove all icon resources.
            check_conventional_icons(builder, authored, largest, no_icon, root, app_id)

            # The non-default mode persists explicitly and produces an ordinary,
            # protected PE with honest launcher resources rather than Crinkler output.
            conventional_local = root / "conventional"
            conventional_local.mkdir()
            conventional_launcher = build_conventional_launcher(
                builder, capture, runtime, conventional_local, app_id, server
            )
            print(f"conventional launcher bytes: {conventional_launcher.stat().st_size}")

            # A console launcher must install, forward argv and runtime state,
            # preserve standard handles, and return the application's exit code.
            local = root / "console"
            local.mkdir()
            launcher, env = build_launcher(builder, capture, local, app_id)
            prepare_runtime(local, runtime)
            output = root / "console-output.txt"
            env["BOOTSTRAP_TEST_OUTPUT"] = str(output)
            first = subprocess.run([str(launcher), "first install"], env=env, timeout=40)
            assert first.returncode == 37 and output.exists()
            text = output.read_text(encoding="utf-16-le")
            assert f"ONEKB_PATH={launcher.resolve()}\n" in text
            assert "ONEKB_VERSION=1.2.3\n" in text and "first install" in text
            assert "STARTUPFLAGS=384\n" in text
            currents = list(local.rglob("current.txt"))
            assert len(currents) == 1 and currents[0].read_text() == "1.2.3\n"
            current = currents[0]

            # A background update must atomically advance the installed version.
            server.version = "2.0.0"
            server.updates = "restart"
            server.application = capture.read_bytes() + b"VERSION-2"
            # Keep this update worker from spending its mutex hold on the
            # unrelated runtime self-update check during a long test run.
            (local / "1kb" / "last-runtime-update-check.txt").touch()
            output.unlink()
            second = subprocess.run([str(launcher), "background update"], env=env, timeout=40)
            assert second.returncode == 37 and wait_for(output.exists)
            assert wait_for(lambda: current.exists() and current.read_text() == "2.0.0\n")
            # current.txt is committed just before the detached worker releases
            # its update mutex; do not turn that intentional overlap into a race.
            time.sleep(0.5)

            # Restart mode downloads while the app is running, stops it only for
            # mutation, and starts the new current version with the original argv.
            server.version = "2.1.0"
            server.updates = "restart"
            server.application = capture.read_bytes() + b"VERSION-2.1"
            wait_file = root / "keep-running"
            wait_file.write_text("1")
            env["BOOTSTRAP_TEST_WAIT_FILE"] = str(wait_file)
            output.unlink()
            restarting = subprocess.Popen([str(launcher), "restart update"], env=env)
            try:
                updated = wait_for(lambda: output.exists() and "ONEKB_VERSION=2.1.0\n" in output.read_text(encoding="utf-16-le"), 30)
            finally:
                wait_file.unlink(missing_ok=True)
            exit_code = restarting.wait(timeout=40)
            assert updated, (current.read_text(), exit_code)
            assert exit_code == 37
            assert current.read_text() == "2.1.0\n"
            env.pop("BOOTSTRAP_TEST_WAIT_FILE")

            # A failed payload download must leave the working version active.
            server.version = "3.0.0"
            server.fail_application = True
            before = server.application_requests
            output.unlink()
            failed = subprocess.run([str(launcher), "failed update"], env=env, timeout=40)
            assert failed.returncode == 37 and wait_for(output.exists)
            assert wait_for(lambda: server.application_requests > before)
            assert current.read_text() == "2.1.0\n"
            server.fail_application = False

            # Detached console mode persists its non-default value and uses
            # the GUI core: it returns immediately while Windows gives the
            # console application a separate console.
            detached_local = root / "detached-console"
            detached_local.mkdir()
            detached_launcher, detached_env = build_launcher(
                builder, capture, detached_local, app_id
            )
            detached_launcher, detached_env = detach_console_launcher(
                builder, capture, detached_local
            )
            assert detached_launcher.stat().st_size <= 1024
            prepare_runtime(detached_local, runtime)
            detached_output = root / "detached-output.txt"
            detached_env["BOOTSTRAP_TEST_OUTPUT"] = str(detached_output)
            detached_run = subprocess.run(
                [str(detached_launcher), "detached console"],
                env=detached_env, timeout=40,
            )
            assert detached_run.returncode == 0
            assert wait_for(detached_output.exists)
            assert "STARTUPFLAGS=128\n" in detached_output.read_text(
                encoding="utf-16-le"
            )
            change_release_to_gui(builder, capture, gui, detached_local)

            # The iconless console core is a distinct tiny executable and must
            # perform the same real install and handoff.
            iconless_local = root / "iconless"
            iconless_local.mkdir()
            iconless_launcher, iconless_env = build_launcher(builder, no_icon, iconless_local, app_id)
            prepare_runtime(iconless_local, runtime)
            iconless_output = root / "iconless-output.txt"
            iconless_env["BOOTSTRAP_TEST_OUTPUT"] = str(iconless_output)
            server.version = "2.0.0"
            iconless_run = subprocess.run([str(iconless_launcher), "iconless"], env=iconless_env, timeout=40)
            assert iconless_run.returncode == 37 and iconless_output.exists()

            # GUI launchers use the GUI core and detach while still forwarding
            # the launcher path and arguments to the application.
            gui_local = root / "gui"
            gui_local.mkdir()
            gui_launcher, gui_env = build_launcher(builder, gui, gui_local, app_id)
            prepare_runtime(gui_local, runtime)
            gui_output = root / "gui-output.txt"
            gui_env["BOOTSTRAP_TEST_OUTPUT"] = str(gui_output)
            gui_run = subprocess.run([str(gui_launcher), "gui handoff"], env=gui_env, timeout=40)
            assert gui_run.returncode == 0 and wait_for(gui_output.exists)
            gui_text = gui_output.read_text(encoding="utf-16-le")
            assert f"ONEKB_PATH={gui_launcher.resolve()}\n" in gui_text
            assert "gui handoff" in gui_text and "STARTUPFLAGS=128\n" in gui_text

        print("PASS attached/detached console, iconless, and GUI launcher/runtime execution and updates")
    finally:
        cleanup_test_integrations()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
