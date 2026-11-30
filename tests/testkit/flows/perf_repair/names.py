"""The fixture app, the recorded run, the item names and the perf modes perf-repair's flows use."""
from cryptobench.shared import paths
from perfrepair.dto.perf_mode import PerfMode
from perfrepair.result.modes import mode_of

TESTS = paths.code_root() / "apps/perf-repair/tests"
APP = TESTS / "fixtures/app"
RECORDED = TESTS / "fixtures/results/test-api36-00000000"
FOLDER = "fake-api36-00000000"

SHA, SHA_LOST = "MessageDigest|SHA-256|Fast", "MessageDigest|SHA-256|Slow"
GCM, GCM_SLOW = "Cipher|AES/GCM/NoPadding|Fast", "Cipher|AES/GCM/NoPadding|Slow"
HMAC = "Mac|HmacSHA256|Slow"
CONSCRYPT = "org.conscrypt:conscrypt-android:2.5.2"
CALLS = {SHA: 'java.security.MessageDigest.getInstance("SHA-256")', HMAC: 'javax.crypto.Mac.getInstance("HmacSHA256")'}

# what most fixtures measure; generic needs every metric
TIMING = PerfMode(("latency", "throughput"))
LATENCY = mode_of(PerfMode(("latency",)))
LATENCY_ALLOC = mode_of(PerfMode(("latency", "memAlloc")))


class AnyEvidence(PerfMode):
    """Every metric given and none required: a fixture about something else than missing evidence."""

    @property
    def required(self):
        return ()


ANY_EVIDENCE = AnyEvidence()
