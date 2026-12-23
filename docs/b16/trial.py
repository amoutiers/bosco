"""B16 finite-operation study. No change to the installed spec vocabulary."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SCHEMA = (HERE.parents[1]/"schemas/specs.cue").read_text()


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True).encode()


def pilot(name, states, terminal, rows):
    scenarios, edges = [], []
    for sid, start, event, end, result in rows:
        scenarios.append(dict(id=sid, title=event, given=start, when=event, then=[result]))
        edges.append({"id": "edge-" + sid[3:], "from": start, "event": event, "to": end, "scenario": sid})
    feature = dict(type="feature", id=name, owner="lead", summary="Finite operation " + name,
                   scenarios=scenarios, done_when=["Check the selected paths."])
    graph = dict(id=name, states=states.split(), initial=states.split()[0],
                 terminal=terminal.split(), edges=edges)
    return feature, graph


CATALOG = pilot("catalog", "selecting rejected", "rejected", [
    ("SC-01", "selecting", "unsupported-anchor", "rejected", "Reject without preparing or adding entries."),
])
CROPS = pilot("crops", "pending partial restored rejected published", "restored rejected published", [
    ("SC-06", "pending", "wrong-digest", "rejected", "Reject the manifest before publication."),
    ("SC-07", "pending", "first-write-failure", "partial", "Leave the crop and journal for recovery."),
    ("SC-08", "partial", "recover", "restored", "Restore the original files and remove the journal."),
    ("SC-09", "pending", "approved-apply", "published", "Publish the preview and clear the journal."),
])


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def closure(seed, arcs):
    seen = set(seed)
    while True:
        more = {b for a, b in arcs if a in seen} - seen
        if not more:
            return seen
        seen.update(more)


def check(feature, graph):
    states, ends = set(graph["states"]), set(graph["terminal"])
    initial, edges = graph["initial"], graph["edges"]
    ids = {s["id"] for s in feature["scenarios"]}
    require(len(states) == len(graph["states"]), "duplicate state")
    require(len(ends) == len(graph["terminal"]), "duplicate terminal")
    require(initial in states and ends and ends <= states, "unknown boundary")
    require(len({e["id"] for e in edges}) == len(edges), "duplicate edge")
    arcs = set()
    for e in edges:
        a, b = e["from"], e["to"]
        require({a, b} <= states, "unknown endpoint")
        require(e["scenario"] in ids, "unknown scenario")
        require(a not in ends, "terminal restart")
        arcs.add((a, b))
    require(closure([initial], arcs) == states, "unreachable")
    require(closure(ends, {(b, a) for a, b in arcs}) == states, "no exit")


def trace(graph, rows):
    # Complete snapshot streams only. No claim about invisible self transitions.
    attempts = {}
    arcs = {(e["from"], e["to"]) for e in graph["edges"]}
    for attempt, seq, state in sorted(rows):
        if attempt in attempts:
            last, old = attempts[attempt]
            require(seq > last, "duplicate sequence")
            require(old == state or (old, state) in arcs, "illegal change")
        else:
            require(state == graph["initial"], "bad start")
        attempts[attempt] = seq, state
    require(attempts and all(s in graph["terminal"] for _, s in attempts.values()), "incomplete")


def mutations(g):
    for reason, edit in [
        ("duplicate state", lambda x: x["states"].append(x["initial"])),
        ("duplicate terminal", lambda x: x["terminal"].append(x["terminal"][0])),
        ("duplicate edge", lambda x: x["edges"].append(x["edges"][0])),
        ("unknown boundary", lambda x: x.update(initial="absent")),
        ("unknown endpoint", lambda x: x["edges"][0].update(to="absent")),
        ("unknown scenario", lambda x: x["edges"][0].update(scenario="SC-99")),
        ("terminal restart", lambda x: x["edges"][0].update({"from": x["terminal"][0]})),
        ("unreachable", lambda x: x["states"].append("isolated")),
    ]:
        bad = deepcopy(g)
        edit(bad)
        yield reason, bad
    loop = deepcopy(g)
    loop["states"].append("retry")
    for start in (g["initial"], "retry"):
        loop["edges"].append(dict(g["edges"][0], **{"from": start, "to": "retry", "id": "via-"+start}))
    yield "no exit", deepcopy(loop)
    loop["edges"].append(dict(g["edges"][0], **{"from": "retry", "id": "exit"}))
    yield None, loop


def expect(reason, fn, *args):
    try:
        fn(*args)
    except ValueError as exc:
        if str(exc) != reason:
            raise
    else:
        require(reason is None, "missed " + str(reason))


def trial(folder, feature, graph):
    name = feature["id"]
    path = name + ".feature.cue"
    def vet(kind, obj):
        subprocess.run(["cue", "vet", "-c", folder/"specs.cue", folder/"forms.cue",
                        "-d", "#"+kind+"Spec", "json:", "-"], input=encode(obj), check=True)

    vet("Feature", feature)
    for mode in ("embedded", "separate"):
        for reason, g in [(None, graph), *mutations(graph)]:
            if mode == "embedded":
                spec = dict(feature, workflows=[g])
                vet("Feature", spec)
                selected = spec["workflows"][0]
                size = len(encode(spec))
            else:
                spec = dict(type="workflow", feature=path, graph=g)
                vet("Workflow", spec)
                require(spec["feature"] == path, "broken reference")
                selected = spec["graph"]
                size = len(encode(feature)) + len(encode(spec))
            expect(reason, check, feature, selected)
            if g is graph:
                removed = dict(feature, scenarios=feature["scenarios"][1:])
                expect("unknown scenario", check, removed, selected)
                # Prose drift is outside structural validation.
                drift = deepcopy(feature)
                drift["scenarios"][0]["then"] = ["Publish despite rejection."]
                vet("Feature", drift)
                check(drift, selected)
                # Omit an entire branch while keeping its scenario.
                if name == "crops":
                    smaller = deepcopy(selected)
                    smaller["edges"].pop()
                    for key in ("states", "terminal"):
                        smaller[key].remove("published")
                    check(feature, smaller)
                    expect("illegal change", trace, smaller, [("c", 1, "pending"), ("c", 2, "published")])
                print(name, mode, "baseline", len(encode(feature)), "total", size, "edges", len(g["edges"]))


with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    (folder/"forms.cue").write_bytes((HERE/"forms.cue").read_bytes())
    marker = "#FeatureSpec: {"
    require(SCHEMA.count(marker) == 1, "feature definition changed")
    (folder/"specs.cue").write_text(SCHEMA.replace(marker, marker+"\n workflows?: [...#Graph]"))
    for feature, graph in (CATALOG, CROPS):
        trial(folder, feature, graph)

snapshots = [("a", 2, "rejected"), ("a", 0, "selecting"), ("a", 1, "selecting"), ("a", 3, "rejected")]
trace(CATALOG[1], snapshots)
expect("illegal change", trace, CATALOG[1], snapshots+[("a", 4, "selecting")])
expect("duplicate sequence", trace, CATALOG[1], snapshots+snapshots[:1])
trace(CROPS[1], [("a", 1, "pending"), ("a", 2, "partial"), ("a", 3, "restored"),
                 ("b", 1, "pending"), ("b", 2, "rejected"), ("c", 1, "pending"), ("c", 2, "published")])
expect("illegal change", trace, CROPS[1], [("a", 1, "pending"), ("a", 2, "restored")])
print("Graph controls and synthetic trace checks passed")
