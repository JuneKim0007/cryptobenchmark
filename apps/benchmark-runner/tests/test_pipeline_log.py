"""A rerun's publish moves the earlier unit's crypto.log aside with it."""
from cryptobench.shared.paths import UNIT_CRYPTO_LOG
from cryptobench.shared.results import layout


def test_a_rerun_moves_the_earlier_crypto_log_aside_with_its_unit(tmp_path):
    (tmp_path / "manifest.yaml").write_text("schemaVersion: 1\n")
    (tmp_path / UNIT_CRYPTO_LOG).write_text("earlier run\n")
    stage = tmp_path.parent / f"{tmp_path.name}-stage"
    (stage / "configuration").mkdir(parents=True)
    layout.publish(stage, tmp_path, "overwrite")
    [aside] = (tmp_path / "superseded").iterdir()
    assert (aside / UNIT_CRYPTO_LOG).read_text() == "earlier run\n" and not (tmp_path / UNIT_CRYPTO_LOG).exists()
