"""Routes package — Blueprint registration for all API endpoints.

Each blueprint module defines a `bp` variable. This module provides
register_blueprints() which imports and registers all blueprints.
"""


def register_blueprints(app):
    """Import and register all API blueprints on the Flask app."""
    from routes.activity import bp as activity_bp
    from routes.ai_quality import bp as ai_quality_bp
    from routes.anidb_mapping import bp as anidb_mapping_bp
    from routes.api_keys import bp as api_keys_bp
    from routes.assistant_access import bp as assistant_access_bp
    from routes.audio import bp as audio_bp
    from routes.automation import bp as automation_bp
    from routes.blacklist import bp as blacklist_bp
    from routes.cleanup import bp as cleanup_bp
    from routes.config import bp as config_bp
    from routes.fansub_prefs import bp as fansub_prefs_bp
    from routes.filter_presets import bp as filter_presets_bp
    from routes.foreign_tracks_preview import bp as foreign_tracks_preview_bp
    from routes.hooks import bp as hooks_bp
    from routes.integrations import bp as integrations_bp
    from routes.languages import bp as languages_bp
    from routes.library import bp as library_bp
    from routes.marketplace import bp as marketplace_bp
    from routes.media import bp as media_bp
    from routes.mediaservers import bp as mediaservers_bp
    from routes.nfo import bp as nfo_bp
    from routes.notifications_mgmt import bp as notifications_mgmt_bp
    from routes.ocr import bp as ocr_bp
    from routes.plugins import bp as plugins_bp
    from routes.post_processing import bp as post_processing_bp
    from routes.profiles import bp as profiles_bp
    from routes.profiles_overrides import bp as profiles_overrides_bp
    from routes.providers import bp as providers_bp
    from routes.providers_keys import bp as providers_keys_bp
    from routes.remux import bp as remux_bp
    from routes.repair import bp as repair_bp
    from routes.repair_audio_cleanup import bp as repair_audio_cleanup_bp
    from routes.repair_stream_sweep import bp as repair_stream_sweep_bp
    from routes.search import bp as search_bp
    from routes.series_audio import bp as series_audio_bp
    from routes.series_settings_overrides import bp as series_settings_overrides_bp
    from routes.spell import bp as spell_bp
    from routes.standalone import bp as standalone_bp
    from routes.subtitle_processor import bp as subtitle_processor_bp
    from routes.subtitles import bp as subtitles_bp
    from routes.sync import bp as sync_bp
    from routes.sync_engines import bp as sync_engines_bp
    from routes.system import bp as system_bp
    from routes.system.scheduler import bp as scheduler_admin_bp
    from routes.tools import bp as tools_bp
    from routes.tracks import bp as tracks_bp
    from routes.translate import bp as translate_bp
    from routes.translation import concurrency_bp as translation_concurrency_bp
    from routes.translation import events_bp as translation_events_bp
    from routes.translation import queue_bp as translation_queue_bp
    from routes.trash import bp as trash_bp
    from routes.video import bp as video_bp
    from routes.video_sync import bp as video_sync_bp
    from routes.wanted import bp as wanted_bp
    from routes.webhooks import bp as webhooks_bp
    from routes.whisper import bp as whisper_bp

    for blueprint in [
        activity_bp,
        assistant_access_bp,
        ai_quality_bp,
        translate_bp,
        providers_bp,
        providers_keys_bp,
        library_bp,
        wanted_bp,
        config_bp,
        webhooks_bp,
        system_bp,
        scheduler_admin_bp,
        profiles_bp,
        profiles_overrides_bp,
        blacklist_bp,
        plugins_bp,
        mediaservers_bp,
        whisper_bp,
        standalone_bp,
        hooks_bp,
        tools_bp,
        search_bp,
        fansub_prefs_bp,
        filter_presets_bp,
        foreign_tracks_preview_bp,
        api_keys_bp,
        notifications_mgmt_bp,
        cleanup_bp,
        repair_bp,
        repair_stream_sweep_bp,
        repair_audio_cleanup_bp,
        automation_bp,
        integrations_bp,
        languages_bp,
        audio_bp,
        spell_bp,
        ocr_bp,
        marketplace_bp,
        video_bp,
        anidb_mapping_bp,
        tracks_bp,
        sync_bp,
        video_sync_bp,
        subtitles_bp,
        remux_bp,
        series_audio_bp,
        series_settings_overrides_bp,
        nfo_bp,
        media_bp,
        subtitle_processor_bp,
        trash_bp,
        translation_events_bp,
        translation_concurrency_bp,
        translation_queue_bp,
        post_processing_bp,
        sync_engines_bp,
    ]:
        app.register_blueprint(blueprint)
