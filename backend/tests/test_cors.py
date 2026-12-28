from app.core.config import Settings


def test_cors_allow_origins_includes_hostinger_domain_and_dedupes():
    settings = Settings(
        app_url="https://app.example.com",
        cors_origins="https://www.example.com, https://app.example.com/",
    )
    origins = settings.cors_allow_origins
    assert origins[0] == "https://app.example.com"
    assert "https://www.example.com" in origins
    assert "https://mojurocket.com" in origins
    assert "https://www.mojurocket.com" in origins
    assert origins.count("https://app.example.com") == 1
    assert "http://localhost:3000" in origins
