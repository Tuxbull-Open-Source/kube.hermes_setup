#!/usr/bin/env python3
"""Exercise the interactive profile-default matrix through real PTYs."""
from __future__ import annotations

import os
import pty
import select
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILES = ROOT / "examples" / "bootstrap-profiles"
TIMEOUT = 20.0
FLAGS = {
    "ansible": ("HERMES_ANSIBLE_SETUP", "HERMES_PROFILE_DEFAULT_ANSIBLE_SETUP"),
    "ssh": ("HERMES_SSH_SETUP", "HERMES_PROFILE_DEFAULT_SSH_SETUP"),
}
LABELS = {"ansible": "Ansible", "ssh": "SSH keys"}


def profile_defaults(profile: Path) -> dict[str, bool]:
    raw: dict[str, str] = {}
    for line in (profile / "defaults.conf").read_text().splitlines():
        if "=" in line:
            name, value = line.split("=", 1)
            raw[name] = value
    result: dict[str, bool] = {}
    for flag, (_, profile_name) in FLAGS.items():
        global_default = {"ansible": "false", "ssh": "true"}[flag]
        value = raw.get(profile_name, global_default)
        if value not in {"true", "false"}:
            raise AssertionError(f"{profile.name}: missing valid {profile_name}")
        result[flag] = value == "true"
    return result


def profile_origins(profile: Path) -> dict[str, str]:
    names = {
        line.split("=", 1)[0]
        for line in (profile / "defaults.conf").read_text().splitlines()
        if "=" in line
    }
    return {
        flag: "selected profile" if profile_name in names else "global fallback"
        for flag, (_, profile_name) in FLAGS.items()
    }


def clean_env(overrides: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    for name in list(env):
        if name.startswith("HERMES_") or name in {
            "MODEL_PROVIDER",
            "MODEL_NAME",
            "DASHBOARD_AUTH_USER",
            "DASHBOARD_AUTH_PASSWORD",
            "WEBUI_HOST",
            "DASHBOARD_HOST",
        }:
            env.pop(name, None)
    env.update(overrides or {})
    return env


def expect(fd: int, transcript: bytearray, needle: str) -> None:
    target = needle.encode()
    deadline = time.monotonic() + TIMEOUT
    while target not in transcript:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AssertionError(
                f"timed out waiting for {needle!r}\n"
                + transcript.decode(errors="replace")[-4000:]
            )
        ready, _, _ = select.select([fd], [], [], remaining)
        if not ready:
            continue
        try:
            chunk = os.read(fd, 65536)
        except OSError:
            chunk = b""
        if not chunk:
            raise AssertionError(
                f"wizard exited before {needle!r}\n"
                + transcript.decode(errors="replace")[-4000:]
            )
        transcript.extend(chunk)


def answer(fd: int, transcript: bytearray, prompt: str, value: str = "") -> None:
    expect(fd, transcript, prompt)
    os.write(fd, (value + "\n").encode())


def bool_suffix(value: bool) -> str:
    return "Y/n" if value else "y/N"


def bool_text(value: bool) -> str:
    return "true" if value else "false"


def read_assignment(path: Path, name: str) -> str:
    for line in path.read_text().splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1]
    raise AssertionError(f"{name} missing from {path}")


def has_assignment(path: Path, name: str) -> bool:
    return any(line.startswith(name + "=") for line in path.read_text().splitlines())


def remove_assignment(path: Path, name: str) -> None:
    path.write_text(
        "\n".join(
            line for line in path.read_text().splitlines() if not line.startswith(name + "=")
        )
        + "\n"
    )
    path.chmod(0o600)


def replace_assignments(path: Path, values: dict[str, str]) -> None:
    lines: list[str] = []
    seen: set[str] = set()
    for line in path.read_text().splitlines():
        name = line.split("=", 1)[0] if "=" in line else ""
        if name in values:
            line = f"{name}={values[name]}"
            seen.add(name)
        lines.append(line)
    for name, value in values.items():
        if name not in seen:
            lines.append(f"{name}={value}")
    path.write_text("\n".join(lines) + "\n")
    path.chmod(0o600)


def drain_pty(fd: int, transcript: bytearray) -> None:
    while True:
        ready, _, _ = select.select([fd], [], [], 0)
        if not ready:
            return
        try:
            chunk = os.read(fd, 65536)
        except OSError:
            return
        if not chunk:
            return
        transcript.extend(chunk)


def terminate_and_reap(pid: int) -> None:
    try:
        waited, _ = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        return
    if waited == pid:
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        try:
            waited, _ = os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            return
        if waited == pid:
            return
        time.sleep(0.05)
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        os.waitpid(pid, 0)
    except ChildProcessError:
        pass


def expected_values(
    defaults: dict[str, bool],
    target: str | None,
    value: bool | None,
    preset: dict[str, bool] | None = None,
) -> dict[str, bool]:
    expected = dict(defaults)
    expected.update(preset or {})
    if target is not None:
        assert value is not None
        expected[target] = value
        if target == "ssh":
            expected["ansible"] = False
    if expected["ansible"]:
        expected["ssh"] = True
    return expected


def expected_origins(
    defaults: dict[str, bool],
    target: str | None,
    value: bool | None,
    preset: dict[str, bool] | None = None,
    reused: bool = False,
    base_origins: dict[str, str] | None = None,
    reused_flags: set[str] | None = None,
) -> tuple[dict[str, str], dict[str, str]]:
    preset_origins = dict(base_origins or {flag: "selected profile" for flag in FLAGS})
    if reused:
        preset_origins = {
            flag: (
                "reused answers"
                if reused_flags is None or flag in reused_flags
                else "current environment"
                if flag in (preset or {})
                else preset_origins[flag]
            )
            for flag in FLAGS
        }
    else:
        for flag in preset or {}:
            preset_origins[flag] = "current environment"
    final_origins = dict(preset_origins)
    if target is not None:
        final_origins[target] = "explicit answer"
        if target == "ssh":
            final_origins["ansible"] = "explicit answer"
    effective = expected_values(defaults, target, value, preset)
    if effective["ansible"]:
        final_origins["ssh"] = "dependency: Ansible"
    return preset_origins, final_origins


def assert_outputs(
    profile: Path,
    case: str,
    config: Path,
    answers: Path,
    expected: dict[str, bool],
    output: str,
    requirements_from_profile: bool = True,
    requirements_marker: str | None = None,
    require_clean_requirement_answer: bool = True,
    preset_origins: dict[str, str] | None = None,
    final_origins: dict[str, str] | None = None,
    preset_values: dict[str, bool] | None = None,
    requirements_expected: bool = True,
) -> None:
    for flag, (setting, _) in FLAGS.items():
        value = bool_text(expected[flag])
        assert read_assignment(config / "hermes.env", setting) == value, (
            f"{profile.name}/{case}: {setting} environment mismatch"
        )
        assert read_assignment(answers, setting) == value, (
            f"{profile.name}/{case}: {setting} answers mismatch"
        )
    ansible_summary = "Ansible:     " + bool_text(expected["ansible"])
    if expected["ansible"]:
        ansible_summary += " (15.1.0)"
    assert ansible_summary in output, f"{profile.name}/{case}: Ansible summary mismatch"
    assert f"SSH keys:    {bool_text(expected['ssh'])}" in output, (
        f"{profile.name}/{case}: SSH summary mismatch"
    )
    if preset_origins is not None:
        assert f"Profile presets ({profile.name}):" in output
        for flag in FLAGS:
            label = LABELS[flag]
            preset_value = (preset_values or expected)[flag]
            assert f"{label}: {bool_text(preset_value)} [{preset_origins[flag]}]" in output, (
                f"{profile.name}/{case}: {flag} preset origin mismatch"
            )
    if final_origins is not None:
        lines = [line.strip() for line in output.splitlines()]
        for flag in FLAGS:
            label = LABELS[flag]
            final_line = [line for line in lines if line.startswith(f"{label}:")][-1]
            assert bool_text(expected[flag]) in final_line
            assert f"[{final_origins[flag]}]" in final_line, (
                f"{profile.name}/{case}: {flag} final origin mismatch"
            )
    requirements = config / "addon-requirements.txt"
    if not requirements_expected:
        assert not requirements.exists(), f"{profile.name}/{case}: unexpected addon requirements"
        assert read_assignment(config / "hermes.env", "HERMES_ADDON_REQUIREMENTS") in {"", "''"}
        assert read_assignment(answers, "HERMES_ADDON_REQUIREMENTS") in {"", "''"}
        assert read_assignment(config / "hermes.env", "HERMES_PROFILE_REQUIREMENTS_SELECTED") == "false"
        assert read_assignment(answers, "HERMES_PROFILE_REQUIREMENTS_SELECTED") == "false"
        return
    assert requirements.is_file(), f"{profile.name}/{case}: addon requirements missing"
    assert read_assignment(config / "hermes.env", "HERMES_ADDON_REQUIREMENTS") == str(requirements)
    answer_requirements_value = read_assignment(answers, "HERMES_ADDON_REQUIREMENTS")
    if requirements_from_profile:
        if require_clean_requirement_answer:
            assert answer_requirements_value in {"", "''"}, (
                f"{profile.name}/{case}: generated requirements path leaked into saved answers"
            )
    else:
        answer_requirements = Path(answer_requirements_value)
        assert answer_requirements.is_file(), f"{profile.name}/{case}: saved requirements path missing"
    requirement_lines = requirements.read_text().splitlines()
    profile_requirements_value = bool_text(requirements_from_profile)
    assert read_assignment(config / "hermes.env", "HERMES_PROFILE_REQUIREMENTS_SELECTED") == profile_requirements_value
    assert read_assignment(answers, "HERMES_PROFILE_REQUIREMENTS_SELECTED") == profile_requirements_value
    if requirements_marker is not None:
        assert requirements_marker in requirement_lines
    ansible_lines = [line for line in requirement_lines if line.startswith("ansible==")]
    if requirements_from_profile and not expected["ansible"]:
        assert not ansible_lines, f"{profile.name}/{case}: disabled Ansible remains in profile requirements"


def run_interactive(
    profile: Path,
    work: Path,
    case: str,
    target: str | None = None,
    value: bool | None = None,
    reused_answers: Path | None = None,
    preset: dict[str, bool] | None = None,
    addon_requirements: Path | None = None,
    requirements_expected: bool = True,
) -> tuple[Path, Path]:
    defaults = profile_defaults(profile)
    base_origins = profile_origins(profile)
    expected = expected_values(defaults, target, value, preset)
    config = work / f"config-{profile.name}-{case}"
    answers = work / f"answers-{profile.name}-{case}"
    prompt_defaults = {**defaults, **(preset or {})}
    if reused_answers is not None:
        answers.write_bytes(reused_answers.read_bytes())
        answers.chmod(0o600)
        reused_flags = {
            flag for flag, (setting, _) in FLAGS.items() if has_assignment(answers, setting)
        }
        prompt_defaults = {
            flag: (
                read_assignment(answers, setting) == "true"
                if flag in reused_flags
                else (preset or {}).get(flag, defaults[flag])
            )
            for flag, (setting, _) in FLAGS.items()
        }
        expected = expected_values(prompt_defaults, target, value)
    else:
        reused_flags = None
    preset_origins, final_origins = expected_origins(
        prompt_defaults if reused_answers is not None else defaults,
        target,
        value,
        preset,
        reused=reused_answers is not None,
        base_origins=base_origins,
        reused_flags=reused_flags,
    )

    pid, fd = pty.fork()
    if pid == 0:
        os.execve(
            str(ROOT / "configure.sh"),
            [
                str(ROOT / "configure.sh"),
                "--no-install",
                "--config-dir",
                str(config),
                "--answers-file",
                str(answers),
            ],
            clean_env(
                {
                    FLAGS[flag][0]: bool_text(setting_value)
                    for flag, setting_value in (preset or {}).items()
                }
                | (
                    {"HERMES_ADDON_REQUIREMENTS": str(addon_requirements)}
                    if addon_requirements is not None
                    else {}
                )
            ),
        )

    transcript = bytearray()
    child_reaped = False
    try:
        if reused_answers is not None:
            answer(fd, transcript, "Reuse existing configuration answers from", "y")
        answer(fd, transcript, "Kubernetes namespace [")
        answer(fd, transcript, "Select profile [", profile.name if reused_answers is None else "")
        answer(fd, transcript, "Hermes model provider [")
        answer(fd, transcript, "Hermes model [")
        answer(fd, transcript, "Hermes Agent container image [")
        answer(fd, transcript, "Hermes WebUI container image [")
        answer(fd, transcript, "Browserless Chromium container image [")
        answer(fd, transcript, "Image pull policy [")
        answer(fd, transcript, "Install Dashboard? [", "n")
        answer(fd, transcript, "Install WebUI? [", "n")
        answer(fd, transcript, "Install Browserless Chromium? [", "n")

        ansible_default = prompt_defaults["ansible"]
        ansible_answer = ""
        if target == "ansible":
            ansible_answer = "y" if value else "n"
        elif target == "ssh":
            ansible_answer = "n"
        if case == "blank":
            answer(
                fd,
                transcript,
                f"Install and configure Ansible? [{bool_suffix(ansible_default)}]:",
                "invalid",
            )
        answer(
            fd,
            transcript,
            f"Install and configure Ansible? [{bool_suffix(ansible_default)}]:",
            ansible_answer,
        )
        selected_ansible = (
            value if target == "ansible" else False if target == "ssh" else ansible_default
        )
        if selected_ansible:
            answer(fd, transcript, "Ansible package version [")
        else:
            ssh_default = prompt_defaults["ssh"]
            ssh_answer = ""
            if target == "ssh":
                ssh_answer = "y" if value else "n"
            answer(
                fd,
                transcript,
                f"Prepare a persistent SSH keypair? [{bool_suffix(ssh_default)}]:",
                ssh_answer,
            )

        answer(fd, transcript, "Install addon Python packages? [y/N]:", "n")
        answer(fd, transcript, "Overwrite existing bootstrap-managed files on the PVC? [y/N]:", "n")

        deadline = time.monotonic() + TIMEOUT
        while True:
            waited, status = os.waitpid(pid, os.WNOHANG)
            if waited == pid:
                child_reaped = True
                drain_pty(fd, transcript)
                if not os.WIFEXITED(status) or os.WEXITSTATUS(status) != 0:
                    raise AssertionError(
                        f"{profile.name}/{case}: wizard exited with status {status}\n"
                        + transcript.decode(errors="replace")[-4000:]
                    )
                break
            if time.monotonic() >= deadline:
                raise AssertionError(f"{profile.name}/{case}: wizard did not exit")
            ready, _, _ = select.select([fd], [], [], 0.1)
            if ready:
                try:
                    transcript.extend(os.read(fd, 65536))
                except OSError:
                    pass
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
        if not child_reaped:
            terminate_and_reap(pid)

    assert_outputs(
        profile,
        case,
        config,
        answers,
        expected,
        transcript.decode(errors="replace"),
        requirements_from_profile=addon_requirements is None,
        requirements_marker="custom-package==1.0" if addon_requirements is not None else None,
        preset_origins=preset_origins,
        final_origins=final_origins,
        preset_values=prompt_defaults,
        requirements_expected=requirements_expected,
    )
    return config, answers


def run_replay(
    profile: Path,
    work: Path,
    case: str,
    source_answers: Path,
    expected: dict[str, bool],
    requirements_from_profile: bool = True,
    requirements_marker: str | None = None,
) -> None:
    answers = work / f"answers-{profile.name}-{case}"
    answers.write_bytes(source_answers.read_bytes())
    answers.chmod(0o600)
    config = work / f"config-{profile.name}-{case}"
    result = subprocess.run(
        [
            str(ROOT / "configure.sh"),
            "--from-answers",
            "--no-install",
            "--config-dir",
            str(config),
            "--answers-file",
            str(answers),
        ],
        cwd=work,
        env=clean_env(),
        text=True,
        capture_output=True,
        timeout=TIMEOUT,
        check=False,
    )
    output = result.stdout + result.stderr
    if result.returncode != 0:
        raise AssertionError(f"{profile.name}/{case}: replay failed\n{output[-4000:]}")
    assert "Rebuilding current_config from" in output
    preset_origins, final_origins = expected_origins(
        expected, None, None, reused=True, base_origins=profile_origins(profile)
    )
    assert_outputs(
        profile,
        case,
        config,
        answers,
        expected,
        output,
        requirements_from_profile=requirements_from_profile,
        requirements_marker=requirements_marker,
        require_clean_requirement_answer=False,
        preset_origins=preset_origins,
        final_origins=final_origins,
        preset_values=expected,
    )


def main() -> None:
    work = Path(os.environ["TEST_TMP_DIR"])
    work.mkdir(parents=True, exist_ok=True)
    profiles = sorted(
        path
        for path in PROFILES.iterdir()
        if (path / "defaults.conf").is_file()
        and not path.name.startswith("global-fallback-test-")
    )
    assert profiles, "no bootstrap profiles discovered"
    cases = 0
    for profile in profiles:
        defaults = profile_defaults(profile)
        custom_requirements = work / f"custom-requirements-{profile.name}.txt"
        custom_requirements.write_text("custom-package==1.0\nansible==99.0.0\n")
        custom_requirements_alias = work / f"-custom-requirements-{profile.name}.txt"
        custom_requirements_alias.symlink_to(custom_requirements)
        relative_custom_requirements = Path(os.path.relpath(custom_requirements_alias, ROOT))
        _, baseline_answers = run_interactive(profile, work, "blank")
        cases += 1
        run_interactive(
            profile,
            work,
            "process-environment",
            preset={"ansible": False, "ssh": False},
        )
        cases += 1
        _, custom_answers = run_interactive(
            profile,
            work,
            "process-addon-requirements",
            preset={"ansible": False},
            addon_requirements=relative_custom_requirements,
        )
        cases += 1
        assert read_assignment(custom_answers, "HERMES_ADDON_REQUIREMENTS") == str(custom_requirements.resolve())
        custom_requirements.write_text("custom-package==2.0\n")
        run_replay(
            profile,
            work,
            "replay-process-addon-requirements",
            custom_answers,
            expected_values(defaults, None, None, {"ansible": False}),
            requirements_from_profile=False,
            requirements_marker="custom-package==2.0",
        )
        cases += 1
        for target in FLAGS:
            for value in (False, True):
                run_interactive(profile, work, f"explicit-{target}-{bool_text(value)}", target, value)
                cases += 1

                saved = work / f"saved-{profile.name}-{target}-{bool_text(value)}"
                saved.write_bytes(baseline_answers.read_bytes())
                replay_expected = expected_values(defaults, target, value)
                replace_assignments(
                    saved,
                    {
                        **{
                            setting: bool_text(replay_expected[flag])
                            for flag, (setting, _) in FLAGS.items()
                        },
                        "HERMES_ANSIBLE_VERSION": (
                            "15.1.0" if replay_expected["ansible"] else ""
                        ),
                        "HERMES_ADDON_REQUIREMENTS": str(
                            work / f"deleted-generated-requirements-{profile.name}-{target}-{bool_text(value)}.txt"
                        ),
                        "HERMES_PROFILE_REQUIREMENTS_SELECTED": "true",
                    },
                )
                run_interactive(
                    profile,
                    work,
                    f"reuse-{target}-{bool_text(value)}",
                    reused_answers=saved,
                )
                cases += 1
                run_replay(
                    profile,
                    work,
                    f"replay-{target}-{bool_text(value)}",
                    saved,
                    replay_expected,
                )
                cases += 1
    fallback_profile: Path | None = None
    try:
        fallback_profile = Path(tempfile.mkdtemp(prefix="global-fallback-test-", dir=PROFILES))
        shutil.copytree(PROFILES / "personal-assistant", fallback_profile, dirs_exist_ok=True)
        defaults_path = fallback_profile / "defaults.conf"
        defaults_path.write_text(
            "\n".join(
                line
                for line in defaults_path.read_text().splitlines()
                if not line.startswith("HERMES_PROFILE_DEFAULT_ADDON_REQUIREMENTS=")
            )
            + "\n"
        )
        run_interactive(
            fallback_profile,
            work,
            "global-fallback",
            requirements_expected=False,
        )
        cases += 1
    finally:
        if fallback_profile is not None and fallback_profile.exists():
            shutil.rmtree(fallback_profile)
    print(f"interactive profile-default matrix passed: {len(profiles)} profiles, {cases} cases")


if __name__ == "__main__":
    main()
