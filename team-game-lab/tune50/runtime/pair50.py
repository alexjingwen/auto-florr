"""Use learned retrieval on supported queries while retaining the shared R49b tower, destination and gesture heads."""

from pathlib import Path
from match50 import Matcher
from policy49 import act
from vision49 import encode, describe, regions
from geometry49 import ensemble


def infer(model, image, start, spec, cfg):
    if not hasattr(model, "tuned"):
        model.gate.load_weights(str(Path(cfg["dir"]) / "motion50.safetensors"))
        model.tuned = True
    source, dest = spec["pair"]
    if spec.get("reference"):
        import reference50

        return reference50.predict(model, image, start, spec, cfg)
    if not hasattr(model, "ui"):
        model.ui = Matcher(Path(cfg["dir"]) / "ui50.npz")
    if source == dest and source not in model.ui.labels:
        return model.infer(image, start, source, dest)
    if not hasattr(model, "evidence"):
        model.evidence = Matcher(Path(cfg["dir"]) / "support-1.npz")
    heat = encode(model.vision, image)
    boxes = regions(image)
    feat = describe(image, heat, 0.16, boxes)
    alt = describe(image, heat, 0.30, boxes)[2]
    pts = ensemble(model.net, model.meta, model.prior, feat, alt, model.strength)
    if source == dest and source in model.ui.labels:
        pts[source] = model.ui.locate(
            feat[0][len(heat) :], feat[1][len(heat) :], source
        )
    if source != dest and source in model.evidence.labels and cfg.get("neighbor"):
        from context50 import PanelMatcher

        pooled = bool(cfg.get("panelEvidence"))
        cache = (cfg["dir"], pooled)
        if getattr(model, "support_config", None) != cache:
            model.neighborhood = PanelMatcher(Path(cfg["dir"]), pooled=pooled)
            model.support_config = cache
        pts.update(
            model.neighborhood.locate(
                image, boxes, feat[0][len(heat) :], feat[1][len(heat) :], [source]
            )
        )
    elif source in model.evidence.labels:
        pts[source] = model.evidence.locate(
            feat[0][len(heat) :], feat[1][len(heat) :], source
        )
    if spec.get("matchedTooltip") and pts.get(source) is not None:
        # Model-verified identity at the pointer supersedes lookalikes elsewhere.
        pts[source] = start
    return act(model.gate, model.meta, pts, start, source, dest)
