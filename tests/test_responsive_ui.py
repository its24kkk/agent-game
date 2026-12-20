"""Configuration-level layout checks (not a substitute for browser rendering)."""

from fastapi.testclient import TestClient


def test_responsive_layout_configuration():
    import app

    with TestClient(app.create_web_app()) as client:
        response = client.get("/config")
    assert response.status_code == 200
    config = response.json()
    components = {
        c["props"]["elem_id"]: c
        for c in config["components"]
        if c.get("props", {}).get("elem_id")
    }

    def find(node, component_id):
        if node["id"] == component_id:
            return node
        for child in node.get("children", []):
            result = find(child, component_id)
            if result is not None:
                return result
        return None

    def subtree(name):
        return find(config["layout"], components[name]["id"])

    def contains(parent, child):
        return find(subtree(parent), components[child]["id"]) is not None

    assert [x["id"] for x in subtree("play-workspace")["children"]] == [
        components[name]["id"] for name in ("notebook-col", "story-col", "status-col")
    ]
    assert all(
        components[name]["props"]["min_width"] == 0
        for name in ("notebook-col", "story-col", "status-col")
    )
    assert contains("story-col", "story-transcript")
    assert contains("story-col", "composer")
    assert contains("confirm-panel", "selected-steps")
    assert contains("confirm-panel", "confirm-buttons")
    assert contains("deferred-panel", "deferred-steps")
    assert contains("deferred-panel", "deferred-buttons")
    assert not components["confirm-panel"]["props"]["visible"]
    assert not components["deferred-panel"]["props"]["visible"]
    nav = components["compact-nav"]["props"]["value"]
    assert 'aria-controls="notebook-col"' in nav
    assert 'aria-controls="status-col"' in nav

    css = config["css"]
    assert "max-height: 47%" not in css
    assert "grid-template-columns:minmax(0, 1fr)" in css
    assert "#play-workspace[data-side=player] #notebook-col" in css
    assert "#play-workspace[data-side=info] #status-col" in css
    assert "workspace.dataset.side = side" in config["js"]
