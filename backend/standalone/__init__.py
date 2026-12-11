"""Standalone mode package -- folder-watch operation without Sonarr/Radarr.

StandaloneManager is the singleton orchestrator that owns the watcher,
scanner, and metadata resolver. It starts/stops based on standalone_enabled config.

Provides filesystem watching (watcher.py), media file parsing (parser.py),
and directory scanning (scanner.py) for standalone subtitle management.
"""

import logging
import threading
from typing import Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------

_manager: Optional["StandaloneManager"] = None
_manager_lock = threading.Lock()


def get_standalone_manager() -> "StandaloneManager":
    """Get or create the StandaloneManager singleton (double-checked locking)."""
    global _manager
    if _manager is not None:
        return _manager
    with _manager_lock:
        if _manager is not None:
            return _manager
        _manager = StandaloneManager()
        return _manager


def invalidate_standalone_manager() -> None:
    """Stop and reset the StandaloneManager singleton (e.g. after config change).

    Next call to ``get_standalone_manager()`` rebuilds with current config —
    this is the live-reload path used by ``routes/config`` and watched-folder
    CRUD so that toggling ``standalone_enabled``, changing
    ``standalone_debounce_seconds`` or adding/removing folders takes effect
    without a container restart.
    """
    global _manager
    with _manager_lock:
        if _manager is not None:
            _manager.stop()
        _manager = None


def reload_standalone_manager(socketio=None, app=None) -> None:
    """Invalidate the singleton and immediately restart it.

    Used by config-save paths that need a hot-restart (folder added,
    debounce changed, …). If standalone mode is currently disabled and
    no arr fallback applies, ``start()`` becomes a no-op.
    """
    invalidate_standalone_manager()
    try:
        get_standalone_manager().start(socketio=socketio, app=app)
    except Exception as e:
        logger.warning("reload_standalone_manager: start failed: %s", e)


def standalone_scan_tick() -> dict | None:
    """APScheduler tick — runs a full standalone folder scan.

    Module-level + picklable so SQLAlchemyJobStore can persist it.
    No-ops when standalone mode is inactive or no folders are configured.
    """
    try:
        from config import is_standalone_mode

        if not is_standalone_mode():
            logger.debug("standalone_scan_tick: skipped (mode inactive)")
            return None
    except Exception:
        logger.debug("standalone_scan_tick: is_standalone_mode unavailable", exc_info=True)
        return None

    try:
        from standalone.scanner import get_scanner

        scanner = get_scanner()
        summary = scanner.scan_all_folders()
        logger.info("standalone_scan_tick: %s", summary)
        return summary
    except Exception as e:
        logger.error("standalone_scan_tick failed: %s", e, exc_info=True)
        return None


class StandaloneManager:
    """Orchestrates standalone mode: filesystem watching and directory scanning.

    Owns the MediaFileWatcher (via watcher module) and StandaloneScanner.
    Starts/stops based on standalone_enabled config and watched folder list.
    """

    def __init__(self):
        from standalone.scanner import get_scanner

        # Use the module-level singleton so external entry points
        # (POST /scan, /scan/<id>, /series/<id>/scan, scheduled tick) all
        # share the same scanner — and therefore the same _scan_lock.
        self._scanner = get_scanner()
        self._watcher_running = False
        self._socketio = None
        self._app = None

    def start(self, socketio=None, app=None) -> None:
        """Start standalone mode: watcher + initial scan.

        Args:
            socketio: Optional SocketIO instance for WebSocket events.
        """
        self._socketio = socketio
        self._app = app

        try:
            from config import get_settings, is_standalone_mode

            if not is_standalone_mode():
                logger.info(
                    "Standalone mode is disabled (no arr configured and not explicitly enabled)"
                )
                return

            from db.standalone import get_watched_folders

            folders = get_watched_folders(enabled_only=True)
            if not folders:
                logger.info("Standalone mode enabled but no watched folders configured")
                return

            settings = get_settings()
            folder_paths = [f["path"] for f in folders]
            debounce = getattr(settings, "standalone_debounce_seconds", 10)

            # Start filesystem watcher
            from standalone.watcher import start_watcher

            observer = start_watcher(
                folder_paths,
                on_new_file=self._on_new_file,
                debounce_seconds=float(debounce),
            )
            self._watcher_running = observer is not None

            # Run initial scan in background thread
            thread = threading.Thread(target=self._initial_scan, daemon=True)
            thread.start()

            logger.info("Standalone mode started: watching %d folder(s)", len(folder_paths))

        except Exception as e:
            logger.error("Failed to start standalone mode: %s", e)

    def stop(self) -> None:
        """Stop standalone mode: stop watcher."""
        try:
            from standalone.watcher import stop_watcher

            stop_watcher()
        except Exception as e:
            logger.warning("Error stopping standalone watcher: %s", e)
        self._watcher_running = False
        logger.info("Standalone mode stopped")

    def reload(self) -> None:
        """Reload standalone mode with current config (stop + start)."""
        self.stop()
        self.start(socketio=self._socketio)

    def get_status(self) -> dict:
        """Get current standalone mode status.

        Returns:
            Dict with enabled, watcher_running, folders_count, scanner_scanning,
            arr_configured, auto_activated.
        """
        enabled = False
        folders_count = 0
        arr_configured = False
        auto_activated = False

        try:
            from config import (
                get_radarr_instances,
                get_settings,
                get_sonarr_instances,
                is_standalone_mode,
            )

            enabled = is_standalone_mode()
            arr_configured = len(get_sonarr_instances()) > 0 or len(get_radarr_instances()) > 0
            auto_activated = enabled and not getattr(get_settings(), "standalone_enabled", False)
        except Exception:
            logger.debug("Could not determine the standalone mode state", exc_info=True)

        try:
            from db.standalone import get_watched_folders

            folders_count = len(get_watched_folders(enabled_only=True))
        except Exception:
            logger.debug("Could not count the watched folders", exc_info=True)

        return {
            "enabled": enabled,
            "watcher_running": self._watcher_running,
            "folders_count": folders_count,
            "scanner_scanning": self._scanner.is_scanning,
            "arr_configured": arr_configured,
            "auto_activated": auto_activated,
        }

    def _initial_scan(self) -> None:
        """Run an initial full scan of all watched folders (background thread)."""
        ctx = self._app.app_context() if self._app is not None else None
        try:
            if ctx is not None:
                ctx.push()
            summary = self._scanner.scan_all_folders()
            try:
                from events import emit_event

                emit_event("standalone_scan_complete", summary)
            except Exception:
                logger.debug("Could not emit the standalone_scan_complete event", exc_info=True)
            logger.info("Initial standalone scan complete: %s", summary)
        except Exception as e:
            logger.error("Initial standalone scan failed: %s", e)
        finally:
            if ctx is not None:
                ctx.pop()

    def _on_new_file(self, path: str) -> None:
        """Callback for the watcher when a new stable video file is detected.

        Processes the file through the scanner and emits an event.
        """
        ctx = self._app.app_context() if self._app is not None else None
        try:
            if ctx is not None:
                ctx.push()
            result = self._scanner.process_single_file(path)
            try:
                from events import emit_event

                emit_event(
                    "standalone_file_detected",
                    {
                        "path": path,
                        **result,
                    },
                )
            except Exception:
                logger.debug("Could not emit the standalone file event", exc_info=True)
            logger.info(
                "Processed new file: %s (type=%s, wanted=%s)",
                path,
                result.get("type"),
                result.get("wanted"),
            )
        except Exception as e:
            logger.error("Error processing new file via watcher: %s", e)
        finally:
            if ctx is not None:
                ctx.pop()
