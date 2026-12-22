"""Desktop window hosting the shared HyperFlux web interface."""

import json
import threading
from pathlib import Path

from PySide6.QtCore import QProcess, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineScript,
    QWebEngineSettings,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtNetwork import QTcpSocket
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QMainWindow,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from hyperflux.desktop.migration import migration_script as build_migration_script
from hyperflux.desktop.model_switcher import LocalModels
from hyperflux.desktop.process_tree import descendant_pids, terminate_pid, wait_for_exit
from hyperflux.desktop.runtime_assets import save_config, vision_file_for
from hyperflux.desktop.update_bar import UpdateBar
from hyperflux.desktop.files import DesktopFiles
from hyperflux.desktop.image_helper import ImageHelper
from hyperflux.desktop.performance import MemoryRelease, Performance
from hyperflux.desktop.vision import VisionInstaller
from hyperflux.search.bridge import load_or_create_token
from hyperflux.paths import (
    DESKTOP_LOGO,
    KOBOLD_LOG_PATH,
    WEB_INTERFACE,
    documents_directory,
    user_data_directory,
)


def apply_page_settings(page):
    """Settings the web interface needs. Shared with the smoke test so it checks the same setup."""
    attributes = QWebEngineSettings.WebAttribute
    settings = page.settings()
    settings.setAttribute(attributes.LocalStorageEnabled, True)
    # The page is a local file that calls KoboldCpp (5001) and the bridge (5002).
    settings.setAttribute(attributes.LocalContentCanAccessRemoteUrls, True)
    # Must be set explicitly alongside the line above: otherwise Qt blocks the
    # page's own local files (logo images, KaTeX script, styles, and fonts).
    settings.setAttribute(attributes.LocalContentCanAccessFileUrls, True)
    # Lets the Copy buttons write to the clipboard (writing only, no reading).
    settings.setAttribute(attributes.JavascriptCanAccessClipboard, True)


def open_in_browser(url):
    """A link from the page, in the user's own browser. Only web and email links: an answer could
    contain a file: or program link."""
    if url.scheme().lower() in ("http", "https", "mailto"):
        QDesktopServices.openUrl(url)


class HyperFluxPage(QWebEnginePage):
    """The HyperFlux page never leaves itself: a link always opens in the normal browser."""

    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        if is_main_frame and url.scheme().lower() not in ("file", "about", "blob", "data"):
            open_in_browser(url)
            return False
        return super().acceptNavigationRequest(url, navigation_type, is_main_frame)


class HyperFluxWindow(QMainWindow):
    service_error = Signal(str)
    run_question = Signal(str, str, str, object)  # command, folder, input, [answer]: asked on the window's thread
    speed_restart_requested = Signal()  # the page changed how the server should start

    def __init__(self, runtime_config=None, check_updates=False):
        super().__init__()
        self.runtime_config = runtime_config
        self._kobold_process = None
        self._search_server = None
        self._search_thread = None
        self._shutting_down = False
        self._restarting_kobold = False
        self._loading_next = False  # the old server is stopped and the next one hasn't started yet
        self._kobold_alive = False
        self.local_models = None
        self.vision = None
        self.image_helper = None
        self.performance = None
        self._helper_process = None
        self._helper_timer = None
        self._check_updates = check_updates
        self.setWindowTitle("HyperFlux AI")
        self.resize(1360, 900)
        self.setMinimumSize(900, 620)

        icon_path = DESKTOP_LOGO
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))

        app_data = user_data_directory()
        profile_path = app_data / "desktop_web_profile"
        cache_path = app_data / "desktop_web_cache"
        profile_path.mkdir(parents=True, exist_ok=True)
        cache_path.mkdir(parents=True, exist_ok=True)

        self.profile = QWebEngineProfile("HyperFluxDesktop", self)
        self.profile.setPersistentStoragePath(str(profile_path))
        self.profile.setCachePath(str(cache_path))
        self.profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.AllowPersistentCookies
        )
        # Qt drops downloads unless someone accepts them (used by "Export chat").
        self.profile.downloadRequested.connect(self._save_download)

        self.page = HyperFluxPage(self.profile, self)
        self.run_question.connect(self._ask_to_run, Qt.ConnectionType.BlockingQueuedConnection)
        apply_page_settings(self.page)
        self.page.newWindowRequested.connect(self._open_external_link)

        try:
            migration_script = build_migration_script()
        except (OSError, UnicodeError, ValueError, TypeError) as error:
            QMessageBox.warning(
                self,
                "Saved desktop data could not be imported",
                f"The previous desktop settings or chats could not be imported:\n{error}",
            )
            migration_script = None
        if migration_script is not None:
            script = QWebEngineScript()
            script.setName("HyperFlux legacy desktop data migration")
            script.setInjectionPoint(
                QWebEngineScript.InjectionPoint.DocumentCreation
            )
            script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            script.setRunsOnSubFrames(False)
            script.setSourceCode(migration_script)
            self.page.scripts().insert(script)

        # Lets this page (and no website) read live KoboldCpp logs from the bridge.
        token_script = QWebEngineScript()
        token_script.setName("HyperFlux bridge token")
        token_script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        token_script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        token_script.setRunsOnSubFrames(False)
        token_script.setSourceCode(
            f"window.HYPERFLUX_BRIDGE_TOKEN = {json.dumps(load_or_create_token())};"
        )
        self.page.scripts().insert(token_script)

        self.view = QWebEngineView(self)
        self.view.setPage(self.page)
        self.view.loadFinished.connect(self._page_loaded)
        # Update bar (hidden unless a newer release is found) above the web interface.
        self.update_bar = UpdateBar(self)
        self.update_bar.install_started.connect(self._close_for_update)
        central = QWidget(self)
        column = QVBoxLayout(central)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.update_bar)
        column.addWidget(self.view, 1)
        self.setCentralWidget(central)
        if check_updates:
            self.update_bar.check_in_background()
            # Left open for days, it still notices new releases (each check is throttled).
            self._update_timer = QTimer(self)
            self._update_timer.timeout.connect(self.update_bar.check_in_background)
            self._update_timer.start(30 * 60 * 1000)

        html_path = WEB_INTERFACE
        if not html_path.is_file():
            QMessageBox.critical(
                self,
                "HyperFlux interface unavailable",
                f"Could not find the web interface:\n{html_path}",
            )
            return
        self.view.load(QUrl.fromLocalFile(str(html_path)))
        if runtime_config:
            self.service_error.connect(
                lambda message: QMessageBox.critical(self, "Local service failed", message)
            )
            self._start_local_services()

    def _save_download(self, request):
        """Ask where to save a file the page offers (an exported chat)."""
        suggested = documents_directory() / (request.downloadFileName() or "HyperFlux chat.md")
        path, _ = QFileDialog.getSaveFileName(
            self, "Save chat", str(suggested), "Markdown (*.md);;Text (*.txt);;All files (*)"
        )
        if not path:
            request.cancel()
            return
        target = Path(path)
        request.setDownloadDirectory(str(target.parent))
        request.setDownloadFileName(target.name)
        request.accept()

    def _open_external_link(self, request):
        open_in_browser(request.requestedUrl())

    def confirm_run(self, command, folder, stdin_text):
        """Ask before code runs. Called from the bridge's thread; waits for the user's answer."""
        answer = []
        self.run_question.emit(command, folder, stdin_text, answer)
        return answer == [True]

    @Slot(str, str, str, object)
    def _ask_to_run(self, command, folder, stdin_text, answer):
        if self._shutting_down:
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Run this code?")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"Run  {command}  on your PC?")
        box.setInformativeText(
            f"In: {folder}\n" + (f"Input: {stdin_text[:300]}\n" if stdin_text else "")
            + "\nIt runs with your permissions and is stopped after 15 seconds. Only run code you have checked.")
        run = box.addButton("Run", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("Don't run", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        answer.append(box.clickedButton() is run)

    def _page_loaded(self, successful):
        if not successful:
            QMessageBox.critical(
                self,
                "HyperFlux interface failed to load",
                "The desktop window could not load HyperFlux Web.html. "
                "Check that the project files are present and try again.",
            )

    def _start_local_services(self):
        # Speed settings decide how the server is started, so they come first.
        self.performance = Performance(
            has_vision=lambda: vision_file_for(self.runtime_config["model_path"]) is not None,
            can_restart=lambda: self._kobold_process is not None,
            restart=self.speed_restart_requested.emit,
            model=lambda: self.runtime_config["model_path"],
        )
        self.speed_restart_requested.connect(self._restart_kobold)
        model_socket = QTcpSocket(self)
        model_socket.connectToHost("127.0.0.1", 5001)
        model_running = model_socket.waitForConnected(250)
        model_socket.abort()
        if not model_running:
            self._start_kobold()

        # The model picker can switch models only when HyperFlux runs the server itself.
        self.local_models = LocalModels(
            self.runtime_config["model_path"],
            can_switch=lambda: self._kobold_process is not None,
            is_running=self._kobold_running,
            parent=self,
        )
        self.local_models.switch_requested.connect(self._switch_model)
        self.vision = VisionInstaller(
            model_path=lambda: self.runtime_config["model_path"],
            can_restart=lambda: self._kobold_process is not None,
            parent=self,
        )
        self.vision.restart_requested.connect(self._restart_kobold)
        # The image helper: a second, small server that looks at pictures for models that can't.
        self.image_helper = ImageHelper(
            main_model_is_vision=lambda: vision_file_for(self.runtime_config["model_path"]) is not None,
            main_model=lambda: self.runtime_config["model_path"],
            parent=self,
        )
        self.image_helper.start_requested.connect(self._start_helper)
        self.image_helper.stop_requested.connect(self._stop_helper)
        self._helper_timer = QTimer(self)
        self._helper_timer.timeout.connect(self.image_helper.sleep_if_idle)
        self._helper_timer.start(60 * 1000)

        self._search_thread = threading.Thread(
            target=self._run_search_bridge,
            name="HyperFluxSearchBridge",
            daemon=True,
        )
        self._search_thread.start()

    def _start_kobold(self):
        executable = self.runtime_config["kobold_path"]
        model = self.runtime_config["model_path"]
        KOBOLD_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        self._kobold_process = QProcess(self)
        self._kobold_process.setWorkingDirectory(str(user_data_directory()))
        self._kobold_process.setProcessChannelMode(
            QProcess.ProcessChannelMode.MergedChannels
        )
        self._kobold_process.setStandardOutputFile(str(KOBOLD_LOG_PATH))
        self._kobold_process.errorOccurred.connect(self._kobold_error)
        self._kobold_process.finished.connect(self._kobold_finished)
        self._kobold_alive = True
        arguments = ["--model", model, "--port", "5001", "--skiplaunch"]
        vision_file = vision_file_for(model)  # image input, once its file is downloaded
        if vision_file is not None:
            arguments += ["--mmproj", str(vision_file)]
            # This model sees pictures itself, so an image helper would only take memory.
            if self.image_helper is not None:
                self._stop_helper()
        arguments += self.performance.launch_arguments()
        self._kobold_process.start(executable, arguments)
        if self._kobold_process.state() == QProcess.ProcessState.NotRunning:
            self._kobold_alive = False

    def _start_helper(self):
        if self._helper_process is not None and self._helper_process.state() != QProcess.ProcessState.NotRunning:
            return
        arguments = self.image_helper.start_arguments()
        if arguments is None:
            self.image_helper.finish_with_error("The image helper's files are missing. Turn it off and on again to download them.")
            return
        log_path = KOBOLD_LOG_PATH.with_name("kobold-helper.log")
        log_path.parent.mkdir(parents=True, exist_ok=True)
        process = QProcess(self)
        process.setWorkingDirectory(str(user_data_directory()))
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.setStandardOutputFile(str(log_path))
        process.finished.connect(lambda *_: self._helper_finished(process))
        process.errorOccurred.connect(lambda *_: self._helper_finished(process))
        self._helper_process = process
        process.start(self.runtime_config["kobold_path"], arguments)
        if process.state() == QProcess.ProcessState.NotRunning:
            self.image_helper.finish_with_error("The image helper could not start. See kobold-helper.log.")
            self.image_helper.set_running(False)
        else:
            self.image_helper.set_running(True)

    def _helper_finished(self, process):
        if process is self._helper_process and not self._shutting_down:
            self.image_helper.process_exited()

    def _stop_helper(self):
        process = self._helper_process
        self.image_helper.set_running(False)
        if process is None or process.state() == QProcess.ProcessState.NotRunning:
            return
        self._stop_process(process)

    def _kobold_running(self):
        # Read from the bridge thread, so it reads a flag the window thread keeps.
        return self._kobold_alive

    def _switch_model(self, model_path):
        """Stop the server and start it again with another model (model picker)."""
        previous = self.runtime_config["model_path"]
        self.runtime_config = {**self.runtime_config, "model_path": model_path}
        try:
            save_config(model_path, self.runtime_config["kobold_path"])  # used next launch too
        except OSError as error:
            self.service_error.emit(f"The model was switched, but the choice could not be saved: {error}")

        def started():
            failed = self._kobold_process.state() == QProcess.ProcessState.NotRunning
            if failed:
                self.runtime_config = {**self.runtime_config, "model_path": previous}
            self.local_models.finished(model_path, failed=failed, previous_path=previous)

        self._replace_kobold(started)

    def _replace_kobold(self, started=lambda: None):
        """Close the running server, wait until its graphics memory is free (without freezing the
        window), then start one with the current settings."""
        self._loading_next = True
        old_process = self._kobold_process
        self._restarting_kobold = True
        try:
            self._stop_kobold()
        finally:
            self._restarting_kobold = False
        self._kobold_alive = False
        memory = MemoryRelease()
        checks = 0

        def next_step():
            nonlocal checks
            if self._shutting_down:
                return
            checks += 1
            if not memory.done() and checks < 20:  # about 6 s at most
                QTimer.singleShot(300, next_step)
                return
            self._loading_next = False
            if old_process is not None:
                old_process.deleteLater()
            self._start_kobold()
            started()

        next_step()

    def _restart_kobold(self):
        """Reload the same model (e.g. so KoboldCpp picks up the new vision file)."""
        # While another start is waiting, that one will use the new settings.
        if self._kobold_process is None or self._loading_next:
            return
        self._replace_kobold()

    def _kobold_error(self, error):
        # Crashes are reported once, by _kobold_finished.
        if self._shutting_down or self._restarting_kobold or error == QProcess.ProcessError.Crashed:
            return
        if error == QProcess.ProcessError.FailedToStart:
            self._kobold_alive = False
            message = (
                "Could not start KoboldCpp. "
                "Reopen setup and check the selected executable."
            )
        else:
            message = f"KoboldCpp reported an error ({error.name}). See {KOBOLD_LOG_PATH}."
        self.service_error.emit(message)

    def _kobold_finished(self, exit_code, _status):
        if self.sender() is self._kobold_process:  # not an old, replaced process
            self._kobold_alive = False
        if self._shutting_down or self._restarting_kobold:
            return
        if self.sender() is self._kobold_process and self.performance.fall_back():
            self.service_error.emit(
                "The model server stopped with the extra graphics layers (More speed), so HyperFlux "
                "switched GPU layers back to Automatic and is loading the model again."
            )
            QTimer.singleShot(0, self._restart_kobold)
            return
        if exit_code == 0:
            return
        self.service_error.emit(
            f"KoboldCpp stopped unexpectedly (exit code {exit_code}). See {KOBOLD_LOG_PATH}."
        )

    def _stop_kobold(self):
        self._stop_process(self._kobold_process)

    def _stop_process(self, process):
        if process is None or process.state() == QProcess.ProcessState.NotRunning:
            return
        # The real server is a child of the launcher we started. Stop it first so
        # the launcher exits on its own and deletes its unpacked temp folder.
        children = descendant_pids(process.processId())
        for pid in children:
            terminate_pid(pid)
        if not process.waitForFinished(5000):
            process.kill()
            process.waitForFinished(1000)
        wait_for_exit(children)

    def _run_search_bridge(self):
        try:
            from hyperflux.config import Config
            from hyperflux.core.engine import HyperFluxEngine
            from hyperflux.search.bridge import create_search_bridge, search_bridge_is_running

            if search_bridge_is_running(Config.SEARCH_BRIDGE_HOST, Config.SEARCH_BRIDGE_PORT):
                return
            engine = HyperFluxEngine()
            server = create_search_bridge(
                engine,
                Config.SEARCH_BRIDGE_HOST,
                Config.SEARCH_BRIDGE_PORT,
                Config.SEARCH_RESULT_COUNT,
                model_manager=self.local_models,
                vision_manager=self.vision,
                image_helper=self.image_helper,
                performance_manager=self.performance,
                # HyperFlux Code: named files, changed only on the user's click, run only after a yes.
                file_manager=DesktopFiles(confirm_run=self.confirm_run),
                # The page asks about updates (popup, then a sidebar card) through the bridge.
                update_manager=self.update_bar if self._check_updates else None,
            )
            self._search_server = server
            server.serve_forever()
        except OSError as error:
            self.service_error.emit(f"Could not start the local search bridge: {error}")

    def _close_for_update(self):
        # The installer replaces HyperFlux's files, so close (stopping KoboldCpp too).
        self.close()
        QApplication.quit()

    def closeEvent(self, event):
        # Stopping services on purpose must not show "stopped unexpectedly" popups.
        self._shutting_down = True
        if self._search_server is not None:
            self._search_server.shutdown()
            self._search_server.server_close()
        if self._helper_process is not None:
            self._stop_process(self._helper_process)
        self._stop_kobold()
        super().closeEvent(event)
