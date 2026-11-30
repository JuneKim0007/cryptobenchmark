"""The one Gradle guard: the test process (through the plugin) and every Python child it starts (through sitecustomize) refuse a
start of gradlew or gradle, whatever the call (Popen, shell string, os.exec*, posix_spawn); every child's environment keeps this
folder first on PYTHONPATH, even one a test builds or replaces."""
import os
import re
import subprocess

FOLDER = os.path.dirname(os.path.abspath(__file__))
# separators a shell command line splits words on, quotes included
_SHELL_WORDS = re.compile(r"[\s;&|()<>'\"`\[\],]+")
active = True


def starts_gradle(args) -> bool:
    if isinstance(args, (str, bytes, os.PathLike)):
        words = _SHELL_WORDS.split(os.fsdecode(args))
    else:
        words = [os.fsdecode(w) if isinstance(w, (bytes, os.PathLike)) else str(w) for w in args]
    return any(w.endswith("gradlew") or w.endswith("/gradle") or w == "gradle" for w in words)


def refuse(args):
    if active and starts_gradle(args):
        shown = args if isinstance(args, str) else " ".join(map(str, args))
        raise RuntimeError(f"nogradle: a test started Gradle: {shown[:200]}")


def guarded_env(env):
    """env (os.environ when None) with this folder first on PYTHONPATH."""
    env = dict(os.environ if env is None else env)
    entries = [e for e in env.get("PYTHONPATH", "").split(os.pathsep) if e and e != FOLDER]
    env["PYTHONPATH"] = os.pathsep.join([FOLDER, *entries])
    return env


def install():
    """Patches the process once; `active` turns refusing and the env injection off for a test allowed to start Gradle."""
    if getattr(subprocess.Popen.__init__, "_nogradle", False):
        return
    real_popen = subprocess.Popen.__init__

    def popen(self, args, *rest, **options):
        if active:
            refuse(args)
            # a positional env is Popen's 11th argument; tests pass it by name
            options["env"] = guarded_env(options.get("env"))
        return real_popen(self, args, *rest, **options)
    popen._nogradle = True
    subprocess.Popen.__init__ = popen

    def wrap(name):
        real = getattr(os, name)

        def call(*arguments, **options):
            words = []
            for argument in arguments:
                if isinstance(argument, (list, tuple)):
                    words += [str(word) for word in argument]
                elif isinstance(argument, (str, bytes, os.PathLike)):
                    words.append(os.fsdecode(argument))
            refuse(words)
            return real(*arguments, **options)
        setattr(os, name, call)
    for name in ("execv", "execve", "execvp", "execvpe", "execl", "execle", "execlp", "execlpe", "posix_spawn", "posix_spawnp"):
        if hasattr(os, name):
            wrap(name)
