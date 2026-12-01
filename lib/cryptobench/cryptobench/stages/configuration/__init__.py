"""The configuration stage: the global.yaml a run reads, its parse-only check, and guide.yaml beside effective.yaml."""
from cryptobench.stages.configuration.guide import write as write_guide

__all__ = ["write_guide"]
