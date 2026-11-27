from app.main import app
def test_new_feature_routes_are_registered():
    registered = {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    }

    expected = {
        ("GET", "/api/collections"),
        ("GET", "/api/collections/{slug}"),
        ("POST", "/api/wallpapers/{public_id}/views"),
        ("GET", "/api/admin/wallpapers/{public_id}/rights"),
        ("GET", "/api/favorites"),
        ("POST", "/api/favorites/{public_id}"),
        ("DELETE", "/api/favorites/{public_id}"),
        ("POST", "/api/wallpapers/{public_id}/downloads"),
        ("GET", "/api/wallpapers/filters"),
        ("GET", "/api/admin/dashboard"),
        ("GET", "/api/admin/submissions"),
        ("POST", "/api/submissions"),
        ("GET", "/api/submissions/me"),
        ("POST", "/api/newsletter"),
    }

    assert expected.issubset(registered)
