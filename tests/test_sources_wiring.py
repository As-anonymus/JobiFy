import ssl

from jobapp.main import create_app


def test_sources_registered_and_http_verifies_tls(settings, engine):
    app = create_app(settings, engine=engine)
    assert app.state.portals == ["naukri", "workday", "greenhouse", "instahyre", "linkedin", "careers", "linkedin_posts", "indeed"]
    http = app.state.apify_http
    assert http._transport._pool._ssl_context.verify_mode == ssl.CERT_REQUIRED
    assert http._transport._pool._ssl_context.check_hostname is True


def test_linkedin_stays_a_source_not_a_browser_scan_adapter(settings, engine):
    app = create_app(settings, engine=engine)
    assert app.state.portals.count("linkedin") == 1
    assert "linkedin" in app.state.portals[2:]  # still scheduled with the Apify sources


def test_scan_schedule_unchanged_by_linkedin_settings(session):
    from jobapp import scanner
    from jobapp.models import PortalSettings, ensure_defaults

    ensure_defaults(session)
    assert session.get(PortalSettings, "linkedin") is not None
    # discovery keeps the shared (Naukri) hours, not LinkedIn's apply settings
    assert scanner._hours(session, "linkedin").portal == scanner.HOURS_PORTAL
