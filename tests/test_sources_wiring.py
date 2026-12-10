import ssl

from jobapp.main import create_app


def test_sources_registered_and_http_verifies_tls(settings, engine):
    app = create_app(settings, engine=engine)
    assert app.state.portals == ["naukri", "workday", "linkedin", "careers", "linkedin_posts"]
    http = app.state.apify_http
    assert http._transport._pool._ssl_context.verify_mode == ssl.CERT_REQUIRED
    assert http._transport._pool._ssl_context.check_hostname is True
