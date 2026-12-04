"""Make Python HTTPS trust the OS certificate store (needed behind corporate TLS interception)."""
import truststore


def use_system_trust() -> None:
    """Verify HTTPS against the macOS keychain instead of certifi. Verification stays on."""
    truststore.inject_into_ssl()
