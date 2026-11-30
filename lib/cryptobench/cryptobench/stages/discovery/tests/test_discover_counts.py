"""probe_counted from the capture; catalogue_identified from the effective entries, the unnamed ones listed in unidentified.yaml."""
import yaml

from cryptobench.stages.discovery import discover


def test_the_counts_and_the_unidentified_list(tmp_path, capsys):
    capture = tmp_path / "probe.yaml"
    capture.write_text(yaml.safe_dump({"providers": [{"name": "SUN", "version": "17", "origin": "platform", "services": [{}, {}]},
                                                     {"name": "BC", "version": "1.78", "origin": "bundled", "services": [{}]}]}))
    effective = tmp_path / "effective.yaml"
    effective.write_text(yaml.safe_dump({"providers": {"SUN": {"MessageDigest": {"SHA-256": {}}, "Cipher": {"NoSuchAlgorithm": {}}}}}))
    discover.counted(capture, effective, tmp_path)
    out = capsys.readouterr().out.splitlines()
    assert out == ["probe_counted: 2 providers (1 bundled: BC 1.78), 3 services",
                   f"catalogue_identified: 1 identified, 1 not in catalogues; listed in {tmp_path / 'unidentified.yaml'}"]
    listed = yaml.safe_load((tmp_path / "unidentified.yaml").read_text())
    assert listed == {"schemaVersion": 1, "entries": [{"provider": "SUN", "type": "Cipher", "name": "NoSuchAlgorithm"}]}
