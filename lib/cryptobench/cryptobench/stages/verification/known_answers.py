"""The known answers a --check run checks against: the guide's vectors filled per provider, plus the vectors global.yaml's selection.knownVectors names, resolved against global.yaml."""

from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared import paths
from cryptobench.stages.verification import vectors
from cryptobench.shared.settings import authored
from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.device.capture import platform, read_runtime
from cryptobench.shared.document.dump import dump_yaml
from cryptobench.shared.document.write import write_text


def user_vectors(configuration):
    """selection.knownVectors of global.yaml, against that file; a test set's vectors are read only by --check."""
    return authored.read(configuration).known_vectors


def write_known_answers(effective, capture, configuration):
    runtime = read_runtime(capture)
    document, warnings = vectors.filled(read_yaml(effective), platform(runtime), user_vectors(configuration))
    for line in warnings:
        process_log.coded(line)
    written = paths.Configuration.holding(effective).known_answers
    return write_text(written, dump_yaml(document))
