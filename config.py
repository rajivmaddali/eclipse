import os
import yaml


def load_config(path=None):
    if path is None:
        path = os.path.join(os.path.dirname(__file__), "config.yaml")

    with open(path, "r") as f:
        cfg = yaml.safe_load(f)

    _validate(cfg)
    return cfg


def _validate(cfg):
    cfg.setdefault("scan", {})
    cfg["scan"].setdefault("sample_size", 50)
    cfg["scan"].setdefault("confidence_threshold", 0.5)

    cfg.setdefault("mask", {})
    cfg["mask"].setdefault("batch_size", 500)
