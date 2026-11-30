"""Every Python child a test starts imports this first (the guard keeps its folder first on PYTHONPATH): it refuses Gradle. It shadows
any distro or venv sitecustomize for test children only."""
import testkit_nogradle

testkit_nogradle.install()
