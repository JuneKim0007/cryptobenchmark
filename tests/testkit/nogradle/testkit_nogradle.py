"""The one Gradle guard: the test process (through the plugin) and every Python child it starts (through sitecustomize) refuse to start
gradlew or gradle. It judges the program a call runs: argv[0] or executable=, and each command of a shell script (a shell=True string,
os.system, or `sh -c` / `bash -lc` inside an argv list); a word elsewhere (`git log -- apps/benchmark/gradle`) is no start. Every child's
environment keeps this folder first on PYTHONPATH, even one a test builds or replaces.
Not covered: a Python child started with -I, -E or -S skips PYTHONPATH or site, so it runs unguarded."""
import inspect
import os
import re
import shlex
import subprocess

FOLDER = os.path.dirname(os.path.abspath(__file__))
PROGRAMS = ("gradlew", "gradle")
SHELLS = ("sh", "bash", "zsh", "dash", "ksh")
# words before a command's program that are not the program
PREFIXES = ("exec", "env", "nohup", "time", "command", "builtin")
_COMMANDS = re.compile(r"&&|\|\||[;&|\n(){}]")
_ASSIGNMENT = re.compile(r"^\w+=")
active = True


def _name(word) -> str:
    return os.path.basename(os.fsdecode(word) if isinstance(word, (bytes, os.PathLike)) else str(word))


def _script_starts_gradle(script: str) -> bool:
    for command in _COMMANDS.split(script):
        try:
            words = shlex.split(command)
        except ValueError:
            words = command.split()
        if words and _argv_starts_gradle(words):
            return True
    return False


def _argv_starts_gradle(argv) -> bool:
    argv = list(argv)
    while argv and (_name(argv[0]) in PREFIXES or _ASSIGNMENT.match(str(argv[0]))):
        argv = argv[1:]
    if not argv:
        return False
    program = _name(argv[0])
    if program in PROGRAMS:
        return True
    if program in SHELLS:
        for at, word in enumerate(argv[1:-1], 1):
            if str(word).startswith("-") and "c" in str(word):
                return _script_starts_gradle(str(argv[at + 1]))
    return False


def starts_gradle(args, shell=False, executable=None) -> bool:
    """args as Popen takes them: a shell script when shell, else a program path (str) or an argv list."""
    if executable is not None and _name(executable) in PROGRAMS:
        return True
    if isinstance(args, (str, bytes, os.PathLike)):
        text = os.fsdecode(args)
        return _script_starts_gradle(text) if shell else _name(text) in PROGRAMS
    args = list(args)
    if shell:
        return bool(args) and _script_starts_gradle(os.fsdecode(args[0]) if isinstance(args[0], (bytes, os.PathLike)) else str(args[0]))
    return bool(args) and _argv_starts_gradle(args)


def refuse(args, shell=False, executable=None):
    if active and starts_gradle(args, shell, executable):
        shown = os.fsdecode(args) if isinstance(args, (str, bytes, os.PathLike)) else " ".join(map(str, args))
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
    signature = inspect.signature(real_popen)

    def popen(self, *arguments, **options):
        if active:
            call = signature.bind(self, *arguments, **options)
            given = call.arguments
            refuse(given["args"], given.get("shell", False), given.get("executable"))
            given["env"] = guarded_env(given.get("env"))
            return real_popen(*call.args, **call.kwargs)
        return real_popen(self, *arguments, **options)
    popen._nogradle = True
    subprocess.Popen.__init__ = popen

    real_system = os.system

    def system(command):
        refuse(command, shell=True)
        return real_system(command)
    os.system = system

    def wrap(name):
        real = getattr(os, name)

        def call(path, *arguments, **options):
            argv = next((a for a in arguments if isinstance(a, (list, tuple))), [a for a in arguments if isinstance(a, (str, bytes))])
            refuse([path, *list(argv)[1:]])
            return real(path, *arguments, **options)
        setattr(os, name, call)
    for name in ("execv", "execve", "execvp", "execvpe", "execl", "execle", "execlp", "execlpe", "posix_spawn", "posix_spawnp"):
        if hasattr(os, name):
            wrap(name)
