from app import diagram


def _n(i):
    return {"id": i, "label": f"N{i}", "sub": "", "kind": "move", "url": f"/nodes/{i}", "cls": "",
            "starred": False, "sps": 0, "rate_cls": "nodata", "title": f"N{i}"}


def test_layout_orders_edges_left_to_right_and_survives_cycles():
    nodes = [_n(i) for i in range(1, 6)]
    edges = [{"src": 1, "dst": 2, "kind": "link", "cls": ""}, {"src": 2, "dst": 3, "kind": "link", "cls": ""}, {"src": 1, "dst": 4, "kind": "link", "cls": ""}, {"src": 3, "dst": 1, "kind": "link", "cls": ""}]  # 3->1 is a cycle
    g = diagram.layout(nodes, edges)
    x = {n["id"]: n["x"] for n in g["nodes"]}
    assert x[1] < x[2] < x[3] and x[1] < x[4]
    assert len(g["edges"]) == 4
    # no two boxes overlap
    boxes = [(n["x"], n["y"], n["x"] + n["w"], n["y"] + n["h"]) for n in g["nodes"]]
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]
    svg = str(diagram.render(g, "test"))
    assert svg.startswith("<svg") and "N5" in svg


def test_empty_layout():
    g = diagram.layout([], [])
    assert g["nodes"] == [] and g["edges"] == []
