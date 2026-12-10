"""Tests for collector registry v3 — config schemas & multi-instance support."""

from llamawatch.collectors import CollectorRegistry


def test_manifest_includes_config_schema():
    config = {"widgets": {"enabled": ["logs"], "config": {}}, "backends": []}
    registry = CollectorRegistry(config)
    manifest = registry.get_manifest()
    logs = [w for w in manifest if w["id"] == "logs"][0]
    assert "config_schema" in logs
    assert "icon" in logs
    assert "description" in logs
    assert logs.get("config_required") is True


def test_multi_instance_enabled():
    config = {
        "widgets": {
            "enabled": ["logs", "logs:abc123"],
            "config": {
                "logs": {"sources": []},
                "logs:abc123": {"sources": []},
            },
        },
        "backends": [],
    }
    registry = CollectorRegistry(config)
    enabled = registry.get_enabled()
    logs_instances = [e for e in enabled if e.startswith("logs")]
    assert len(logs_instances) == 2


def test_single_instance_no_duplicate():
    config = {"widgets": {"enabled": ["system", "system:xyz"], "config": {}}, "backends": []}
    registry = CollectorRegistry(config)
    enabled = registry.get_enabled()
    system_instances = [e for e in enabled if e.startswith("system")]
    assert len(system_instances) == 1


def test_manifest_has_icon_for_all_collectors():
    """Every collector with metadata should expose an icon."""
    registry = CollectorRegistry()
    manifest = registry.get_manifest()
    for item in manifest:
        assert "icon" in item, f"Collector {item['id']} missing icon"
        assert "description" in item, f"Collector {item['id']} missing description"
        assert "config_schema" in item, f"Collector {item['id']} missing config_schema"
        assert "multi_instance" in item, f"Collector {item['id']} missing multi_instance"


def test_manifest_logs_is_multi_instance():
    registry = CollectorRegistry()
    manifest = registry.get_manifest()
    logs = [w for w in manifest if w["id"] == "logs"][0]
    assert logs["multi_instance"] is True


def test_manifest_system_is_single_instance():
    registry = CollectorRegistry()
    manifest = registry.get_manifest()
    system = [w for w in manifest if w["id"] == "system"][0]
    assert system["multi_instance"] is False


def test_credentials_required_reaches_manifest():
    import types
    registry = CollectorRegistry()
    registry._collectors["mailbox"] = types.SimpleNamespace(
        WIDGET_ID="mailbox", WIDGET_NAME="Mailbox",
        WIDGET_CREDENTIALS_REQUIRED=True,
        WIDGET_CREDENTIALS_HELP="Add the login to config.local.json",
    )
    item = [w for w in registry.get_manifest() if w["id"] == "mailbox"][0]
    assert item.get("credentials_required") is True
    assert "config.local.json" in item["credentials_help"]


def test_get_enabled_returns_instance_ids_for_multi():
    """get_enabled() should return instance IDs (e.g. 'logs:abc123'), not modules."""
    config = {
        "widgets": {
            "enabled": ["logs", "logs:abc123"],
            "config": {
                "logs": {"sources": []},
                "logs:abc123": {"sources": []},
            },
        },
        "backends": [],
    }
    registry = CollectorRegistry(config)
    enabled = registry.get_enabled()
    assert "logs" in enabled
    assert "logs:abc123" in enabled


def test_get_enabled_strips_invalid_single_instance_duplicates():
    """Single-instance widgets should only appear once even if config has duplicates."""
    config = {
        "widgets": {
            "enabled": ["system", "system:dup1", "network"],
            "config": {},
        },
        "backends": [],
    }
    registry = CollectorRegistry(config)
    enabled = registry.get_enabled()
    assert "system" in enabled
    assert "system:dup1" not in enabled
    assert "network" in enabled
