"""The plan's output clear: stale captures stopped before any file goes, exact paths in the perfetto folder, a file the shell keeps a warning."""
from cryptobench.shared import paths
from cryptobench.shared.device.plan import clear_outputs, outputs
from cryptobench.shared.log.problems import kept_in


class Shell:
    """pidof prints pids; rm prints what it could not remove; every shell command recorded."""

    def __init__(self, pids="", kept=""):
        self.pids, self.kept, self.calls = pids, kept, []
        self.files, self.media = "/plan", "/media"
        self.jetpack_trace = str(paths.DeviceDirs(36).jetpack_trace)

    def shell(self, command):
        self.calls.append(command)
        if command.startswith("pidof"):
            return self.pids
        return self.kept if command.startswith("rm -f") else ""


def test_stale_captures_stop_before_their_files_are_removed():
    device = Shell("77\n")
    clear_outputs(device)
    assert [c.split()[0] for c in device.calls] == ["pidof", "kill", "[", "rm"]


def test_the_perfetto_folder_is_named_by_exact_paths_only_so_the_rails_trace_beside_them_stays():
    traces = [path for path in outputs(Shell()) if path.startswith(f"{paths.DeviceDirs.TRACES}/")]
    assert traces == ["/data/misc/perfetto-traces/trace_output.pb"]


def test_below_api_29_jetpacks_capture_is_removed_from_the_scratch_folder():
    device = Shell()
    device.jetpack_trace = str(paths.DeviceDirs(28).jetpack_trace)
    assert "/data/local/tmp/trace_output.pb" in outputs(device)


def test_a_file_the_shell_cannot_remove_is_one_recorded_warning_and_the_clear_goes_on():
    device, problems = Shell(kept="rm: /data/misc/perfetto-traces/trace_output.pb: Permission denied\n"), []
    with kept_in(problems):
        clear_outputs(device, problems=problems)
    assert problems == ["output_kept: rm: /data/misc/perfetto-traces/trace_output.pb: Permission denied"]


def test_a_file_kept_again_by_a_retry_or_a_later_process_is_not_warned_twice(capsys):
    device, problems = Shell(kept="rm: /data/misc/perfetto-traces/trace_output.pb: Permission denied\n"), []
    with kept_in(problems):
        clear_outputs(device, problems=problems)
        clear_outputs(device, ("prepared.yaml",), problems)
    assert problems == ["output_kept: rm: /data/misc/perfetto-traces/trace_output.pb: Permission denied"]
    assert capsys.readouterr().out.count("output_kept") == 1
