"""The problems target is bound from the start of the measured route: a warning discovery or config logs reaches the manifest's problems."""
import pipeline
from cryptobench.shared.log.crypto_log import process_log
from test_rerun_safety import Rerun, manifest_of


def test_a_discovery_warning_reaches_the_manifest_problems(tmp_path, monkeypatch):
    rerun, guided = Rerun(tmp_path, monkeypatch), pipeline.guided

    def warned(context, root, kept):
        process_log.coded("override_matches_nothing: Cipher X matches no entry")
        return guided(context, root, kept)
    monkeypatch.setattr(pipeline, "guided", warned)
    rerun()
    assert "override_matches_nothing: Cipher X matches no entry" in manifest_of(rerun.device)["problems"]
