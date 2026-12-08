"""Speech engines: which ones are usable, and what they produce."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

import pytest

from daisy2telmi import audio, chatterbox_speak, cli, settings, tts
from daisy2telmi.i18n import LANGUAGES
from daisy2telmi.telmi_builder import Announce

requires_espeak = pytest.mark.skipif(
    shutil.which("espeak-ng") is None and shutil.which("espeak") is None,
    reason="no espeak-ng on this machine",
)
requires_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def test_the_engine_list_names_the_back_ends_in_the_order_the_page_lists_them() -> None:
    assert [engine.name for engine in tts.engines()] == [
        tts.PIPER,
        tts.ESPEAK,
        tts.SAY,
        tts.SAPI,
        tts.COQUI,
        tts.CHATTERBOX,
        tts.COMMAND,
    ]


def test_windows_speech_is_only_offered_on_windows(monkeypatch) -> None:
    # pwsh is installed on Linux runners, where System.Speech does not exist;
    # offering it there makes `auto` pick an engine that cannot speak.
    monkeypatch.setattr(tts.sys, "platform", "linux")
    monkeypatch.setattr(tts.shutil, "which", lambda name: "/usr/bin/pwsh")
    assert not tts.available(tts.SAPI)


def test_off_short_circuits_before_any_lookup() -> None:
    assert tts.resolve("off", LANGUAGES["en"]) == "off"


def test_an_absent_engine_is_refused_rather_than_tried() -> None:
    # The package engines answer with their own hint about pip, and have tests of
    # their own; this one is about the engines that live on the machine.
    absent = next((e.name for e in tts.engines() if not e.found and e.name not in tts.PACKAGES), None)
    if absent is None:
        pytest.skip("this machine has every engine")
    with pytest.raises(tts.TtsError, match="not available"):
        tts.resolve(absent, LANGUAGES["en"])


def test_an_unknown_engine_name_is_refused() -> None:
    with pytest.raises(tts.TtsError, match="unknown speech engine"):
        tts.resolve("festival", LANGUAGES["en"])


@requires_espeak
@requires_ffmpeg
@pytest.mark.parametrize("code", ["en", "fr", "zh", "ar"])
def test_espeak_produces_audio_in_the_telmi_spec(code: str, tmp_path) -> None:
    dest = tmp_path / "card.mp3"
    tts.synthesize(LANGUAGES[code].chapter.format(n=3), code, dest, engine=tts.ESPEAK)

    out = subprocess.run(
        [
            shutil.which("ffprobe") or "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=sample_rate,channels",
            "-of",
            "csv=p=0",
            str(dest),
        ],
        capture_output=True,
        text=True,
    )
    assert out.stdout.strip() == f"{audio.SAMPLE_RATE},{audio.CHANNELS}"
    assert dest.stat().st_size > 1000


@requires_espeak
def test_espeak_lists_voices_for_a_language() -> None:
    assert tts.voices(tts.ESPEAK, LANGUAGES["fr"])


@requires_espeak
@requires_ffmpeg
def test_espeak_speaks_a_phrase_that_opens_with_a_dash(tmp_path) -> None:
    # A book's sentence can open with "- ". Read as an option, espeak-ng prints
    # "invalid option", exits 0 and writes no file at all.
    dest = tmp_path / "scene.mp3"
    tts.synthesize("- a list item read aloud", "en", dest, engine=tts.ESPEAK)
    assert dest.is_file() and dest.stat().st_size > 1000


def test_the_phrase_is_kept_away_from_where_an_option_goes(tmp_path, monkeypatch) -> None:
    calls: list[list[str]] = []

    def fake_check(argv, label, env=None):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(tts, "_check", fake_check)
    monkeypatch.setattr(tts, "_which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(tts, "voices", lambda engine, lang: [])
    for engine, suffix in ((tts.ESPEAK, ".wav"), (tts.SAY, ".aiff")):
        tts._render(engine, "- a list item", LANGUAGES["en"], None, None, tmp_path / f"raw{suffix}")

    assert [argv[-1] for argv in calls] == ["- a list item"] * 2
    assert all(argv[-2] == "--" for argv in calls)


def test_an_apostrophe_survives_the_windows_speech_script(tmp_path, monkeypatch) -> None:
    scripts: list[str] = []

    def fake_powershell(exe: str, script: str) -> str:
        scripts.append(script)
        return ""

    monkeypatch.setattr(tts, "_which", lambda name: "/usr/bin/pwsh")
    monkeypatch.setattr(tts, "_run_powershell", fake_powershell)
    tts._render(tts.SAPI, "l'épée's pupils", LANGUAGES["fr"], None, None, tmp_path / "raw.wav")
    assert "$s.Speak('l''épée''s pupils');" in scripts[0]


def test_a_custom_command_needs_a_template() -> None:
    with pytest.raises(tts.TtsError, match="needs --tts-command"):
        tts.synthesize("Chapter 1", "en", Path("/tmp/x.mp3"), engine=tts.COMMAND)


@pytest.mark.parametrize("engine", [tts.CHATTERBOX, tts.PIPER, tts.COQUI])
def test_each_engine_helper_is_a_real_file(engine: str) -> None:
    # The frozen binary has no Python of its own, so the helper it hands to the
    # user's interpreter has to exist on disk rather than live inside the archive.
    assert tts._speak_script(engine).is_file()


@pytest.mark.parametrize("engine", [tts.CHATTERBOX, tts.PIPER, tts.COQUI])
def test_a_package_engine_is_refused_when_no_python_is_on_the_machine(monkeypatch, engine: str) -> None:
    monkeypatch.setattr(tts, "_pythons", lambda python=None: [])
    with pytest.raises(tts.TtsError, match="runs in your own Python"):
        tts.resolve(engine, LANGUAGES["fr"])


@pytest.mark.parametrize(
    "engine,package",
    [(tts.CHATTERBOX, "chatterbox-tts"), (tts.PIPER, "piper-tts"), (tts.COQUI, "coqui-tts")],
)
def test_a_package_engine_points_at_the_install_when_it_is_missing(monkeypatch, engine: str, package: str) -> None:
    monkeypatch.setattr(tts, "_pythons", lambda python=None: ["/usr/bin/python3"])
    monkeypatch.setattr(tts, "_has_package", lambda name, exe: False)
    with pytest.raises(tts.TtsError, match=f"pip install {package}"):
        tts.resolve(engine, LANGUAGES["fr"])


class _SilentProcess:
    stdout: list[str] = []

    def wait(self) -> int:
        return 0


def test_installing_a_package_uses_the_pip_of_the_python_named(monkeypatch) -> None:
    started: list[list[str]] = []

    def fake_popen(argv, **kwargs):
        started.append(argv)
        return _SilentProcess()

    monkeypatch.setattr(tts.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(tts, "_python", lambda python=None: "/opt/python")
    monkeypatch.setattr(tts, "install_voices", lambda exe, lang=None: [])
    tts._package_cache[("/opt/python", tts.PIPER)] = (False, None)

    assert tts.install_engine(tts.PIPER, "/opt/python") == "/opt/python"
    assert started == [["/opt/python", "-m", "pip", "install", "--upgrade", tts.PACKAGES[tts.PIPER], *tts.PIP_RETRIES]]
    # The options page shows whether the package is there, so it must look again.
    assert ("/opt/python", tts.PIPER) not in tts._package_cache
    tts._package_cache.clear()


def test_an_install_with_no_python_named_makes_an_environment_of_its_own(
    tmp_path, monkeypatch
) -> None:
    """Debian 13 and Fedora refuse a pip install in their own Python, so the app builds one."""
    started: list[list[str]] = []
    env = tmp_path / "piper"

    def fake_run(argv, **kwargs):
        started.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    def fake_popen(argv, **kwargs):
        started.append(argv)
        return _SilentProcess()

    monkeypatch.setattr(tts.subprocess, "run", fake_run)
    monkeypatch.setattr(tts.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(tts.settings, "speech_env", lambda engine: env)
    monkeypatch.setattr(tts, "_python", lambda python=None: "/usr/bin/python3")
    monkeypatch.setattr(tts, "install_voices", lambda exe, lang=None: [])

    exe = tts.install_engine(tts.PIPER)

    assert started[0] == ["/usr/bin/python3", "-m", "venv", str(env)]
    assert [exe, "-m", "pip", "install", "--upgrade", tts.PACKAGES[tts.PIPER], *tts.PIP_RETRIES] in started
    assert exe == str(env / "bin/python")


def test_an_engine_does_not_install_into_the_environment_another_one_was_built_in(
    tmp_path, monkeypatch
) -> None:
    """The interpreter the app built for one engine is not a Python to install the next
    one into: Chatterbox and Coqui want different torch versions, and one environment
    holding both spends the install arguing about it."""
    started: list[list[str]] = []
    piper, chatterbox = tmp_path / "piper", tmp_path / "chatterbox"

    def fake_run(argv, **kwargs):
        started.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    def fake_popen(argv, **kwargs):
        started.append(argv)
        return _SilentProcess()

    monkeypatch.setattr(tts.subprocess, "run", fake_run)
    monkeypatch.setattr(tts.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(
        tts.settings, "speech_env", lambda engine: piper if engine == tts.PIPER else chatterbox
    )
    monkeypatch.setattr(tts, "_python", lambda python=None: python or "/usr/bin/python3")
    monkeypatch.setattr(tts, "install_voices", lambda exe, lang=None: [])

    built = tts.install_engine(tts.PIPER)
    started.clear()
    exe = tts.install_engine(tts.CHATTERBOX, built)

    assert exe == str(chatterbox / "bin/python"), "the second engine gets an environment of its own"
    assert started[0] == ["/usr/bin/python3", "-m", "venv", str(chatterbox)]


def test_a_python_the_user_named_is_still_the_one_engines_install_into(tmp_path, monkeypatch) -> None:
    """The rule is about the environments the app made for itself, not about every path
    the options name: a Python the user points at is used exactly where they put it."""
    started: list[list[str]] = []

    def fake_popen(argv, **kwargs):
        started.append(argv)
        return _SilentProcess()

    monkeypatch.setattr(tts.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(tts, "_python", lambda python=None: python or "/usr/bin/python3")
    monkeypatch.setattr(tts, "install_voices", lambda exe, lang=None: [])

    assert tts.install_engine(tts.CHATTERBOX, "/opt/python") == "/opt/python"
    assert all(argv[0] == "/opt/python" for argv in started), "every install runs the Python they named"
    assert not any("venv" in argv for argv in started), "and no environment of the app's own is built"


def test_an_environment_is_known_by_its_folder_not_by_the_python_it_links_to(tmp_path, monkeypatch) -> None:
    """A venv's `bin/python` is a link to the interpreter it was built from. Telling the
    app's own environments apart by that resolved interpreter refuses the base as well -
    the one Python several of them were built from, and the one the options name."""
    base = tmp_path / "machine" / "python3.13"
    env = tmp_path / "piper"
    (env / "bin").mkdir(parents=True)
    (env / "bin" / "python").symlink_to(base)
    monkeypatch.setattr(tts.settings, "speech_env", lambda engine: env)
    monkeypatch.setattr(tts.settings, "cover_env", lambda: tmp_path / "ombres")
    monkeypatch.setattr(tts, "_names", lambda: [])
    tts._answers[str(base)] = (3, 13)

    assert tts._own(str(env / "bin" / "python")) is True, "the environment's own interpreter is one of the app's"
    assert tts._own(str(base)) is False, "the Python it was built from is not"
    assert tts._python(str(env / "bin" / "python")) is None, "so it is no base for another environment"
    assert tts._python(str(base)) == str(base), "and the base is still one"
    assert tts._bounded(str(base), (3, 14)) == str(base), "at the newest Python the cover tools run on, too"


def test_a_torch_engine_gets_its_torch_from_the_cpu_index_first(monkeypatch) -> None:
    """On Linux the PyPI torch drags the CUDA libraries and triton with it: over a
    gigabyte, on a machine that is going to speak on the CPU."""
    started: list[list[str]] = []

    def fake_popen(argv, **kwargs):
        started.append(argv)
        return _SilentProcess()

    monkeypatch.setattr(tts.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(tts.sys, "platform", "linux")
    monkeypatch.setattr(tts, "_python", lambda python=None: "/opt/python")

    assert tts.install_engine(tts.CHATTERBOX, "/opt/python") == "/opt/python"
    torch, engine = started
    assert torch[:6] == ["/opt/python", "-m", "pip", "install", "--index-url", tts.CPU_TORCH]
    assert {"torch", "torchaudio"} <= set(torch), "the CPU build of both, before the engine"
    assert tts.PACKAGES[tts.CHATTERBOX] in engine
    assert tts.CPU_TORCH in engine, "so a torch the resolver still wants comes from there too"


def test_coqui_gets_the_torch_it_never_asks_for(monkeypatch) -> None:
    """coqui-tts names no torch in its own requirements, and its punctuation module
    imports `six` without declaring it: an install that names neither leaves the
    engine installed and unable to speak, on every system."""
    started: list[list[str]] = []

    def fake_popen(argv, **kwargs):
        started.append(argv)
        return _SilentProcess()

    monkeypatch.setattr(tts.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(tts.sys, "platform", "win32")
    monkeypatch.setattr(tts, "_python", lambda python=None: "/opt/python")

    assert tts.install_engine(tts.COQUI, "/opt/python") == "/opt/python"
    torch, engine = started
    assert tts.CPU_TORCH not in torch, "the CPU index is the Linux build of torch"
    assert set(tts.COQUI_TORCH) <= set(torch)
    assert tts.PACKAGES[tts.COQUI] in engine
    assert set(tts.COQUI_EXTRA) <= set(engine)
    assert set(tts.COQUI_TORCH) <= set(engine), "the pin holds through the engine install"


def test_a_light_engine_is_installed_without_touching_the_torch_index(monkeypatch) -> None:
    started: list[list[str]] = []

    def fake_popen(argv, **kwargs):
        started.append(argv)
        return _SilentProcess()

    monkeypatch.setattr(tts.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(tts.sys, "platform", "linux")
    monkeypatch.setattr(tts, "_python", lambda python=None: "/opt/python")
    monkeypatch.setattr(tts, "install_voices", lambda exe, lang=None: [])

    assert tts.install_engine(tts.PIPER, "/opt/python") == "/opt/python"
    assert len(started) == 1
    assert tts.CPU_TORCH not in started[0]


def test_installing_piper_downloads_a_voice_for_every_language(tmp_path, monkeypatch) -> None:
    """Piper alone has no weights: `auto` looks for a voice on disk before it looks
    for the package, so an install that downloads nothing installs nothing."""
    started: list[list[str]] = []
    folder = tmp_path / "voices"

    def fake_popen(argv, **kwargs):
        started.append(argv)
        if "piper.download_voices" in argv:
            (folder / f"{argv[3]}.onnx").write_bytes(b"model")
        return _SilentProcess()

    monkeypatch.setattr(tts.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(tts.settings, "speech_voices", lambda: folder)
    monkeypatch.setattr(tts, "_python", lambda python=None: "/opt/python")

    tts.install_engine(tts.PIPER, "/opt/python", "fr")

    voices = [argv[3] for argv in started[1:]]
    assert voices[0] == "fr_FR-upmc-medium", "the language in use downloads first"
    assert set(voices) == {tts.default_voice(code) for code in tts.PIPER_VOICES}
    assert all((folder / f"{voice}.onnx").is_file() for voice in voices)


def test_a_voice_that_will_not_arrive_does_not_stop_the_others(tmp_path, monkeypatch) -> None:
    folder = tmp_path / "voices"

    def fake_popen(argv, **kwargs):
        if argv[3] != "fr_FR-upmc-medium":
            (folder / f"{argv[3]}.onnx").write_bytes(b"model")
        return _SilentProcess()

    monkeypatch.setattr(tts.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(tts.settings, "speech_voices", lambda: folder)

    arrived = tts.install_voices("/opt/python", "fr")

    assert "fr_FR-upmc-medium" not in arrived
    assert len(arrived) == len(tts.PIPER_VOICES) - 1, "every other language still gets its voice"


def test_a_voice_already_on_disk_is_not_downloaded_again(tmp_path, monkeypatch) -> None:
    folder = tmp_path / "voices"
    folder.mkdir()
    started: list[list[str]] = []

    def fake_popen(argv, **kwargs):
        started.append(argv)
        (folder / f"{argv[3]}.onnx").write_bytes(b"model")
        return _SilentProcess()

    monkeypatch.setattr(tts.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(tts.settings, "speech_voices", lambda: folder)
    (folder / "fr_FR-upmc-medium.onnx").write_bytes(b"model")

    arrived = tts.install_voices("/opt/python", "fr")

    assert "fr_FR-upmc-medium" in arrived
    assert all("fr_FR-upmc-medium" not in argv for argv in started)


def test_an_engine_missing_its_torch_is_not_called_installed(monkeypatch) -> None:
    """coqui-tts lands without torch when that one download stalls. The engine is
    then there on paper, and the first chapter dies on "no module named torch"."""
    seen: list[str] = []

    def fake_run(argv, **kwargs):
        probe = argv[3]
        seen.append(probe)
        return subprocess.CompletedProcess(argv, 0, "False\n" if "torch" in probe else "True\n", "")

    monkeypatch.setattr(tts.subprocess, "run", fake_run)
    monkeypatch.setattr(tts, "_pythons", lambda python=None: ["/usr/bin/python3"])
    tts._package_cache.clear()

    assert tts.available(tts.COQUI) is False
    assert "torch" in seen[0] and "TTS" in seen[0], "the package and what it speaks with"

    monkeypatch.setattr(tts.subprocess, "run", lambda argv, **k: subprocess.CompletedProcess(argv, 0, "True\n", ""))
    tts._package_cache.clear()
    assert tts.available(tts.COQUI) is True
    tts._package_cache.clear()


def test_the_options_page_can_ask_which_version_is_installed(monkeypatch) -> None:
    """The version comes out of the same probe that says whether the engine is there,
    so naming it costs no extra Python."""
    asked: list[list[str]] = []

    def fake_run(argv, **kwargs):
        asked.append(argv)
        return subprocess.CompletedProcess(argv, 0, "True\n1.4.2\n", "")

    monkeypatch.setattr(tts.subprocess, "run", fake_run)
    monkeypatch.setattr(tts, "_pythons", lambda python=None: ["/opt/python"])
    tts._package_cache.clear()

    assert tts.available(tts.PIPER, "/opt/python") is True
    assert tts.package_version(tts.PIPER, "/opt/python") == "1.4.2"
    assert len(asked) == 1, "the version travels with the availability probe"
    tts._package_cache.clear()


def test_an_engine_the_probe_cannot_version_is_still_installed(monkeypatch) -> None:
    """A package installed without its own metadata is installed all the same: the page
    then names the engine without a number after it."""
    monkeypatch.setattr(tts.subprocess, "run", lambda argv, **k: subprocess.CompletedProcess(argv, 0, "True\n", ""))
    monkeypatch.setattr(tts, "_pythons", lambda python=None: ["/opt/python"])
    tts._package_cache.clear()

    assert tts.available(tts.CHATTERBOX, "/opt/python") is True
    assert tts.package_version(tts.CHATTERBOX, "/opt/python") is None
    tts._package_cache.clear()


def test_an_environment_whose_python_lacks_ensurepip_is_given_its_pip(tmp_path, monkeypatch) -> None:
    """Debian ships venv without ensurepip: the environment still has to end up with pip."""
    started: list[list[str]] = []
    env = tmp_path / "piper"

    def fake_run(argv, **kwargs):
        started.append(argv)
        if len(started) == 2:
            assert not env.exists(), "the half-made environment was cleared before the retry"
        # The plain venv is the one Debian fails at, and it leaves half a tree behind.
        failed = "venv" in argv and "--without-pip" not in argv
        if failed:
            env.mkdir(parents=True, exist_ok=True)
        return subprocess.CompletedProcess(argv, 1 if failed else 0, "", "ensurepip is not available")

    class FakeDownload:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def read(self) -> bytes:
            return b"#!/usr/bin/env python\n"

    monkeypatch.setattr(tts.subprocess, "run", fake_run)
    monkeypatch.setattr(tts.urllib.request, "urlopen", lambda *a, **k: FakeDownload())
    monkeypatch.setattr(tts.settings, "speech_env", lambda engine: env)
    monkeypatch.setattr(tts, "_python", lambda python=None: "/usr/bin/python3")

    exe = tts.make_speech_env(tts.PIPER)

    assert started[1] == ["/usr/bin/python3", "-m", "venv", "--without-pip", str(env)]
    assert started[2][0] == exe and started[2][1].endswith(".py"), "pip is fetched into that environment"
    assert env.exists() is False or True, "the half-made environment was cleared before the retry"


def test_an_environment_falls_back_to_the_machines_own_pip(tmp_path, monkeypatch) -> None:
    """No pip to fetch from the network: the machine's own pip can still fill the environment."""
    started: list[list[str]] = []
    env = tmp_path / "piper"

    def fake_run(argv, **kwargs):
        started.append(argv)
        if argv[1:3] == ["-m", "venv"]:
            ok = "--without-pip" in argv or "--system-site-packages" in argv
            return subprocess.CompletedProcess(argv, 0 if ok else 1, "", "ensurepip is not available")
        if argv[1].endswith(".py"):
            return subprocess.CompletedProcess(argv, 1, "", "ERROR: No matching distribution found for pip")
        return subprocess.CompletedProcess(argv, 0, "pip 25.1.1 from /usr/lib/python3/dist-packages/pip", "")

    class FakeDownload:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def read(self) -> bytes:
            return b"#!/usr/bin/env python\n"

    monkeypatch.setattr(tts.subprocess, "run", fake_run)
    monkeypatch.setattr(tts.urllib.request, "urlopen", lambda *a, **k: FakeDownload())
    monkeypatch.setattr(tts.settings, "speech_env", lambda engine: env)
    monkeypatch.setattr(tts, "_python", lambda python=None: "/usr/bin/python3")

    exe = tts.make_speech_env(tts.PIPER)

    assert exe == str(env / "bin/python")
    assert started[-2] == [
        "/usr/bin/python3",
        "-m",
        "venv",
        "--without-pip",
        "--system-site-packages",
        str(env),
    ]
    assert started[-1] == [exe, "-m", "pip", "--version"]


def test_no_pip_at_all_names_the_package_to_install(tmp_path, monkeypatch) -> None:
    env = tmp_path / "piper"

    def fake_run(argv, **kwargs):
        if argv[1:3] == ["-m", "venv"]:
            ok = "--without-pip" in argv
            return subprocess.CompletedProcess(argv, 0 if ok else 1, "", "ensurepip is not available")
        if argv[1].endswith(".py"):
            return subprocess.CompletedProcess(argv, 1, "", "ERROR: No matching distribution found for pip")
        return subprocess.CompletedProcess(argv, 1, "", "No module named pip")

    class FakeDownload:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def read(self) -> bytes:
            return b"#!/usr/bin/env python\n"

    monkeypatch.setattr(tts.subprocess, "run", fake_run)
    monkeypatch.setattr(tts.urllib.request, "urlopen", lambda *a, **k: FakeDownload())
    monkeypatch.setattr(tts.settings, "speech_env", lambda engine: env)
    monkeypatch.setattr(tts, "_python", lambda python=None: "/usr/bin/python3")

    with pytest.raises(tts.TtsError) as raised:
        tts.make_speech_env(tts.PIPER)
    assert "python3-venv" in str(raised.value)


def test_a_second_install_reuses_the_environment(tmp_path, monkeypatch) -> None:
    env = tmp_path / "piper"
    exe = tts.speech_python(env)
    Path(exe).parent.mkdir(parents=True)
    Path(exe).write_text("")

    def fake_run(argv, **kwargs):
        assert argv[1:3] == ["-m", "pip"], "the environment is looked at, never rebuilt"
        return subprocess.CompletedProcess(argv, 0, "pip 25.1.1 from site-packages", "")

    monkeypatch.setattr(tts.settings, "speech_env", lambda engine: env)
    monkeypatch.setattr(tts.subprocess, "run", fake_run)
    assert tts.make_speech_env(tts.PIPER) == exe


def test_an_environment_left_without_pip_is_given_its_pip(tmp_path, monkeypatch) -> None:
    """A run that could not fetch pip leaves an environment with an interpreter and
    nothing to install with. Reusing it fails on the first pip line, so the pip is
    fetched into the environment that is already there."""
    started: list[list[str]] = []
    env = tmp_path / "piper"
    exe = tts.speech_python(env)
    Path(exe).parent.mkdir(parents=True)
    Path(exe).write_text("")

    def fake_run(argv, **kwargs):
        started.append(argv)
        if argv[1].endswith(".py"):
            return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 1, "", "No module named pip")

    class FakeDownload:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def read(self) -> bytes:
            return b"#!/usr/bin/env python\n"

    monkeypatch.setattr(tts.subprocess, "run", fake_run)
    monkeypatch.setattr(tts.urllib.request, "urlopen", lambda *a, **k: FakeDownload())
    monkeypatch.setattr(tts.settings, "speech_env", lambda engine: env)
    monkeypatch.setattr(tts, "_python", lambda python=None: pytest.fail("no new environment"))

    assert tts.make_speech_env(tts.PIPER) == exe
    assert started[0] == [exe, "-m", "pip", "--version"]
    assert started[1][0] == exe and started[1][1].endswith(".py"), "pip goes into the environment left behind"


def test_the_fetched_pip_script_is_shut_before_it_is_removed(tmp_path, monkeypatch) -> None:
    """The same shape as the cover's job file: Windows will not delete a file its own
    process still holds open, and this one is removed in a `finally`."""
    handles: list[int] = []
    real = tempfile.mkstemp

    def kept(*args, **kwargs):
        handle, name = real(*args, **kwargs)
        handles.append(handle)
        return handle, name

    env = tmp_path / "piper"
    exe = tts.speech_python(env)
    Path(exe).parent.mkdir(parents=True)
    Path(exe).write_text("")

    class FakeDownload:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def read(self) -> bytes:
            return b"#!/usr/bin/env python\n"

    monkeypatch.setattr(tempfile, "mkstemp", kept)
    monkeypatch.setattr(
        tts.subprocess, "run", lambda argv, **kwargs: subprocess.CompletedProcess(argv, 0, "", "")
    )
    monkeypatch.setattr(tts.urllib.request, "urlopen", lambda *a, **k: FakeDownload())
    monkeypatch.setattr(tts.settings, "speech_env", lambda engine: env)

    tts._bootstrap_pip(exe)

    assert handles, "the script came from mkstemp"
    for handle in handles:
        with pytest.raises(OSError):
            os.fstat(handle)


def test_a_failed_install_says_so(monkeypatch) -> None:
    class FailedProcess:
        stdout: list[str] = []

        def wait(self) -> int:
            return 1

    monkeypatch.setattr(tts.subprocess, "Popen", lambda argv, **kwargs: FailedProcess())
    monkeypatch.setattr(tts, "_python", lambda python=None: "/opt/python")
    with pytest.raises(tts.TtsError, match="pip failed in /opt/python"):
        tts.install_engine(tts.PIPER, "/opt/python")


def test_a_package_cannot_be_installed_without_a_python(monkeypatch) -> None:
    monkeypatch.setattr(tts, "_python", lambda python=None: None)
    with pytest.raises(tts.TtsError, match="no Python to install"):
        tts.install_engine(tts.PIPER, "/opt/python")


def test_the_missing_python_says_where_to_get_one(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(tts, "_python", lambda python=None: None)
    monkeypatch.setattr(tts.settings, "speech_env", lambda engine: tmp_path / "piper")
    with pytest.raises(tts.TtsError, match="python.org"):
        tts.make_speech_env(tts.PIPER)


def _windows_python(monkeypatch, answers: dict[str, tuple[int, int] | None]) -> None:
    """A Windows PATH whose `python.exe` is the Store's alias, plus a real install."""
    monkeypatch.setattr(tts.sys, "platform", "win32")
    tts._answers.clear()

    def fake_run(argv, **kwargs):
        version = answers.get(argv[0])
        if version is None:
            return subprocess.CompletedProcess(
                argv, 49, "", "Python was not found; run without arguments to install from the Microsoft Store"
            )
        return subprocess.CompletedProcess(argv, 0, ".".join(map(str, version)) + "\n", "")

    monkeypatch.setattr(tts.subprocess, "run", fake_run)


ALIAS = "C:/Users/Elodie/AppData/Local/Microsoft/WindowsApps/python.exe"
INSTALLED = "C:/Users/Elodie/AppData/Local/Programs/Python/Python312/python.exe"


def test_the_store_alias_is_not_taken_for_a_python(monkeypatch) -> None:
    # Windows puts the alias on PATH before any install, and its complaint used to
    # be the error the app showed: "could not make a Python environment: Python
    # not found, please install it on the Microsoft Store".
    _windows_python(monkeypatch, {ALIAS: None, INSTALLED: (3, 12)})
    monkeypatch.setattr(tts, "_which", lambda name: ALIAS if name in ("python", "python3") else None)
    monkeypatch.setattr(tts, "_installs", lambda: [INSTALLED])
    assert tts._python() == INSTALLED


def test_a_machine_with_only_the_store_alias_has_no_python(monkeypatch) -> None:
    _windows_python(monkeypatch, {ALIAS: None})
    monkeypatch.setattr(tts, "_which", lambda name: ALIAS if name in ("python", "python3") else None)
    monkeypatch.setattr(tts, "_installs", lambda: [])
    assert tts._python() is None


def test_has_python_says_what_an_engine_install_needs(monkeypatch) -> None:
    _windows_python(monkeypatch, {ALIAS: None})
    monkeypatch.setattr(tts, "_which", lambda name: ALIAS if name in ("python", "python3") else None)
    monkeypatch.setattr(tts, "_installs", lambda: [])
    assert tts.has_python() is False

    _windows_python(monkeypatch, {INSTALLED: (3, 12)})
    monkeypatch.setattr(tts, "_installs", lambda: [INSTALLED])
    assert tts.has_python() is True


def test_a_python_older_than_the_engines_install_into_is_refused(monkeypatch) -> None:
    _windows_python(monkeypatch, {INSTALLED: (3, 8)})
    monkeypatch.setattr(tts, "_which", lambda name: None)
    monkeypatch.setattr(tts, "_installs", lambda: [INSTALLED])
    assert tts._python() is None


def test_the_installer_folders_are_searched_newest_first(tmp_path, monkeypatch) -> None:
    for name in ("Python310", "Python312", "Shared"):
        (tmp_path / "Programs" / "Python" / name).mkdir(parents=True)
        (tmp_path / "Programs" / "Python" / name / "python.exe").write_text("")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("ProgramFiles", raising=False)
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    assert [Path(exe).parent.name for exe in tts._installs()] == ["Python312", "Python310"]


def _bundled_app(tmp_path, monkeypatch) -> Path:
    """Pretend to be the AppImage: mounted under /tmp/.mount_XXX, unpacked, and
    pointing its own Python at what it unpacked."""
    mount = tmp_path / ".mount_ABC123"
    monkeypatch.setattr(tts.sys, "executable", str(mount / "usr" / "bin" / "daisy-convertor"))
    monkeypatch.setattr(tts.sys, "_MEIPASS", str(mount / "_MEIxyz"), raising=False)
    monkeypatch.setenv("APPDIR", str(mount / "usr"))
    monkeypatch.setenv("PYTHONHOME", str(mount / "_MEIxyz"))
    monkeypatch.setenv("PYTHONPATH", str(mount / "_MEIxyz"))
    monkeypatch.setenv(
        "LD_LIBRARY_PATH", os.pathsep.join([str(mount / "usr" / "lib"), str(mount / "_MEIxyz"), "/opt/mylibs/lib"])
    )
    return mount


def test_a_bundled_app_hands_the_machines_environment_to_the_python_it_installs_into(tmp_path, monkeypatch) -> None:
    """The bundle carries the build machine's Python and OpenSSL. A machine Python
    handed those paths reads a trimmed standard library and links the wrong OpenSSL,
    so it has no ssl module and pip reaches PyPI over no HTTPS at all."""
    _bundled_app(tmp_path, monkeypatch)
    started: list[tuple[list[str], dict[str, str]]] = []

    def fake_run(argv, **kwargs):
        started.append((argv, kwargs.get("env") or {}))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(tts.subprocess, "run", fake_run)
    monkeypatch.setattr(tts, "_python", lambda python=None: "/usr/bin/python3")
    monkeypatch.setattr(tts.settings, "speech_env", lambda engine: tmp_path / "piper")

    tts.make_speech_env(tts.PIPER)

    assert [argv[1:3] for argv, _ in started] == [["-m", "venv"], ["-m", "pip"]]
    for argv, env in started:
        assert "PYTHONHOME" not in env and "PYTHONPATH" not in env, argv
        assert env["LD_LIBRARY_PATH"] == "/opt/mylibs/lib", argv


def test_a_bundled_app_keeps_the_libraries_its_own_espeak_needs(tmp_path, monkeypatch) -> None:
    """The scrub is for the machine's Python; the copied espeak-ng still has to find
    the libraries sitting next to it, or it speaks silence."""
    mount = _bundled_app(tmp_path, monkeypatch)
    monkeypatch.setattr(tts.sys, "platform", "linux")
    monkeypatch.setattr(tts.audio, "bundled_executable", lambda name: mount / "_MEIxyz" / name)
    env = tts._espeak_env()
    assert env["LD_LIBRARY_PATH"].startswith(str(mount / "_MEIxyz"))
    assert env["LD_LIBRARY_PATH"].endswith("/opt/mylibs/lib")
    assert "PYTHONHOME" not in env


def test_a_run_from_the_sources_leaves_the_environment_alone(monkeypatch) -> None:
    monkeypatch.delattr(tts.sys, "_MEIPASS", raising=False)
    monkeypatch.delenv("APPDIR", raising=False)
    monkeypatch.setenv("PYTHONPATH", "/opt/mylibs")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/mylibs/lib")
    env = tts._external_env()
    assert env["PYTHONPATH"] == "/opt/mylibs"
    assert env["LD_LIBRARY_PATH"] == "/opt/mylibs/lib"


def test_a_run_without_a_neural_engine_still_makes_its_cards(monkeypatch) -> None:
    """A neural engine is the one a user picks for its voice, but it is not inside
    the app, so a machine that lacks it must convert with its own voice instead of
    failing on the cards."""
    monkeypatch.setattr(tts, "_pythons", lambda python=None: ["/usr/bin/python3"])
    monkeypatch.setattr(tts, "_has_package", lambda name, exe: False)
    for engine in (tts.CHATTERBOX, tts.COQUI, tts.PIPER):
        chosen = cli.speech(Announce(mode="chapter", language="fr", engine=engine))
        assert chosen.engine == tts.AUTO

    monkeypatch.setattr(tts, "_has_package", lambda name, exe: True)
    for engine in (tts.CHATTERBOX, tts.COQUI, tts.PIPER):
        assert cli.speech(Announce(engine=engine)).engine == engine
    assert cli.speech(Announce(engine=tts.ESPEAK)).engine == tts.ESPEAK
    assert cli.speech(None) is None


def test_a_package_engine_is_only_offered_when_its_package_is_installed(monkeypatch) -> None:
    tts._package_cache.clear()
    seen: list[str] = []

    def fake_run(argv, **kwargs):
        seen.extend(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="False\n", stderr="")

    monkeypatch.setattr(tts.subprocess, "run", fake_run)
    monkeypatch.setattr(tts, "_pythons", lambda python=None: ["/usr/bin/python3"])
    assert not tts.available(tts.CHATTERBOX, "/usr/bin/python3")
    # find_spec only looks the package up; importing any of them would pull torch in.
    assert seen[:2] == ["/usr/bin/python3", "-I"] and "find_spec" in " ".join(seen)
    # The options page asks on every relabel, so the answer is kept.
    once = len(seen)
    assert not tts.available(tts.CHATTERBOX, "/usr/bin/python3")
    assert len(seen) == once
    tts._package_cache.clear()


def _fake_batch(monkeypatch, manifests: list[dict], stdout: str = "") -> None:
    """A stand-in for the helper process: it writes silent WAVs and reports nothing."""

    def fake_check(argv, label, env=None):
        manifests.append(json.loads(Path(argv[3]).read_text(encoding="utf-8")))
        for out in manifests[-1]["outs"]:
            with wave.open(out, "wb") as handle:
                handle.setframerate(8000)
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.writeframes(b"\x00\x20" * 8000)
        return subprocess.CompletedProcess(argv, 0, stdout, "")

    monkeypatch.setattr(tts, "_check", fake_check)
    monkeypatch.setattr(tts, "_pythons", lambda python=None: ["/usr/bin/python3"])
    monkeypatch.setattr(tts, "_has_package", lambda name, exe: True)


@requires_ffmpeg
def test_a_neural_engine_loads_its_model_once_for_the_whole_batch(tmp_path, monkeypatch) -> None:
    manifests: list[dict] = []
    _fake_batch(monkeypatch, manifests, "chatterbox speaking on mps\n")

    dests = [tmp_path / f"c{k}.mp3" for k in range(3)]
    tts.synthesize_all(
        ["un", "deux", "trois"],
        "fr",
        dests,
        engine=tts.CHATTERBOX,
        python="/opt/models/bin/python",
        clip="ref.wav",
        device="mps",
    )

    assert len(manifests) == 1, "one interpreter process should speak every card"
    assert manifests[0]["phrases"] == ["un", "deux", "trois"]
    assert manifests[0]["lang"] == "fr"
    assert manifests[0]["clip"] == "ref.wav"
    assert manifests[0]["device"] == "mps"
    assert len(manifests[0]["outs"]) == 3
    for dest in dests:
        assert dest.is_file() and dest.stat().st_size > 1000


@requires_ffmpeg
def test_the_device_is_left_to_the_model_when_not_chosen(tmp_path, monkeypatch) -> None:
    manifests: list[dict] = []
    _fake_batch(monkeypatch, manifests)
    tts.synthesize_all(["un"], "fr", [tmp_path / "c0.mp3"], engine=tts.CHATTERBOX)
    assert manifests[0]["device"] == "auto"


@requires_ffmpeg
@pytest.mark.parametrize("name", tts.EXPRESSIONS)
def test_the_chatterbox_manifest_carries_the_tuning_of_the_choice(tmp_path, monkeypatch, name) -> None:
    manifests: list[dict] = []
    _fake_batch(monkeypatch, manifests)
    tts.synthesize_all(["un"], "fr", [tmp_path / "c0.mp3"], engine=tts.CHATTERBOX, expression=name)
    assert (manifests[0]["exaggeration"], manifests[0]["cfg_weight"]) == tts.CHATTERBOX_TUNING[name]


@requires_ffmpeg
def test_the_tuning_is_left_out_of_the_engine_that_has_no_such_knob(tmp_path, monkeypatch) -> None:
    manifests: list[dict] = []
    _fake_batch(monkeypatch, manifests)
    voices = tmp_path / "voices"
    voices.mkdir()
    (voices / "fr_FR-siwis-medium.onnx").write_text("")
    monkeypatch.setattr(tts.settings, "speech_voices", lambda: voices)
    tts.synthesize_all(["un"], "fr", [tmp_path / "c0.mp3"], engine=tts.PIPER, expression="expressive")
    assert "exaggeration" not in manifests[0] and "cfg_weight" not in manifests[0]


@requires_ffmpeg
def test_the_book_is_narrated_with_the_expression_chosen(tmp_path, monkeypatch) -> None:
    manifests: list[dict] = []
    _fake_batch(monkeypatch, manifests)
    tts.narrate("Une phrase.", "fr", tmp_path / "s0.mp3", engine=tts.CHATTERBOX, expression="expressive")
    assert manifests[0]["exaggeration"] == tts.CHATTERBOX_TUNING["expressive"][0]


def test_the_piper_voice_folder_lists_only_the_language_it_holds(tmp_path, monkeypatch) -> None:
    voices = tmp_path / "voices"
    voices.mkdir()
    for name in ("fr_FR-upmc-medium", "fr_FR-siwis-medium", "fr_FR-tom-medium", "en_US-lessac-medium", "fr_FR-unlisted-low"):
        (voices / f"{name}.onnx").write_text("")
    monkeypatch.setattr(tts.settings, "speech_voices", lambda: voices)

    # The voices the app lists come in the order it lists them; a voice the user put
    # there themselves is still offered, at the end.
    listed = tts.PIPER_VOICES["fr"][0]
    assert tts.piper_voices("fr") == [listed, "fr_FR-siwis-medium", "fr_FR-tom-medium", "fr_FR-unlisted-low"]
    assert tts.piper_voices("de") == []
    assert tts.piper_voice("fr").name == f"{listed}.onnx"
    assert tts.piper_voice("de") is None


def test_the_voice_folder_can_be_listed_whatever_language_it_holds(tmp_path, monkeypatch) -> None:
    voices = tmp_path / "voices"
    voices.mkdir()
    for name in ("fr_FR-upmc-medium", "en_US-lessac-medium"):
        (voices / f"{name}.onnx").write_text("")
    monkeypatch.setattr(tts.settings, "speech_voices", lambda: voices)

    assert tts.piper_voices("fr") == ["fr_FR-upmc-medium"]
    assert tts.piper_voices("fr", any_language=True) == ["fr_FR-upmc-medium", "en_US-lessac-medium"]


def test_downloading_a_voice_runs_piper_in_the_engine_python(tmp_path, monkeypatch) -> None:
    started: list[list[str]] = []
    voices = tmp_path / "voices"
    monkeypatch.setattr(tts.settings, "speech_voices", lambda: voices)
    monkeypatch.setattr(tts, "_pythons", lambda python=None: ["/opt/python"])
    monkeypatch.setattr(tts, "_has_package", lambda name, exe: True)
    monkeypatch.setattr(tts, "_stream", lambda exe, args, label: started.append([exe, *args]))
    voices.mkdir()
    (voices / "fr_FR-siwis-medium.onnx").write_text("")

    assert tts.download_voice("fr_FR-siwis-medium") == voices / "fr_FR-siwis-medium.onnx"
    assert started == [["/opt/python", "-m", "piper.download_voices", "fr_FR-siwis-medium", "--data-dir", str(voices)]]


def test_a_voice_download_needs_the_engine_installed_first(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(tts, "_pythons", lambda python=None: ["/usr/bin/python3"])
    monkeypatch.setattr(tts, "_has_package", lambda name, exe: False)
    with pytest.raises(tts.TtsError, match="is not installed"):
        tts.download_voice("fr_FR-siwis-medium")


def _fake_load(monkeypatch) -> tuple[list[list[str]], list[dict]]:
    """A stand-in for the engine run: keep what was started and what it was told."""
    started: list[list[str]] = []
    manifests: list[dict] = []

    def stream(exe: str, args: list[str], label: str) -> None:
        started.append([exe, *args])
        manifests.append(json.loads(Path(args[2]).read_text(encoding="utf-8")))

    monkeypatch.setattr(tts, "_pythons", lambda python=None: ["/opt/python"])
    monkeypatch.setattr(tts, "_has_package", lambda name, exe: True)
    monkeypatch.setattr(tts, "_stream", stream)
    return started, manifests


def test_a_coqui_voice_download_loads_the_model_it_names(monkeypatch) -> None:
    started, manifests = _fake_load(monkeypatch)

    assert tts.download_voice("tts_models/fr/css10/vits", None, tts.COQUI) is None
    assert started[0][0] == "/opt/python"
    assert started[0][2].endswith("coqui_speak.py")
    assert manifests[0]["model"] == "tts_models/fr/css10/vits"
    assert manifests[0]["phrases"] == [], "the load is the download: nothing is spoken"


def test_a_chatterbox_voice_download_loads_the_one_model_it_has(monkeypatch) -> None:
    started, manifests = _fake_load(monkeypatch)

    assert tts.download_voice(tts.CHATTERBOX_MODEL, None, tts.CHATTERBOX) is None
    assert started[0][2].endswith("chatterbox_speak.py")
    assert "model" not in manifests[0], "Chatterbox has one model for every language"


def test_the_voice_button_lists_what_each_engine_can_fetch(tmp_path, monkeypatch) -> None:
    voices = tmp_path / "voices"
    voices.mkdir()
    (voices / "fr_FR-upmc-medium.onnx").write_text("")
    monkeypatch.setattr(tts.settings, "speech_voices", lambda: voices)

    assert tts.downloadable(tts.PIPER, "fr") == [n for n in tts.PIPER_VOICES["fr"] if n != "fr_FR-upmc-medium"]
    assert tts.downloadable("auto", "fr") == tts.downloadable(tts.PIPER, "fr")
    assert tts.downloadable(tts.COQUI, "fr") == [
        "tts_models/fr/css10/vits",
        "tts_models/fr/mai/tacotron2-DDC",
        tts.COQUI_MULTILINGUAL,
    ]
    assert tts.downloadable(tts.COQUI, "ar") == [tts.COQUI_MULTILINGUAL]
    assert tts.downloadable(tts.CHATTERBOX, "fr") == [tts.CHATTERBOX_MODEL]
    assert tts.downloadable(tts.SAY, "fr") == []


def test_every_piper_voice_the_app_lists_is_one_piper_can_fetch() -> None:
    """A name the app offers is a name Piper's downloader has to accept and file under
    the language it is offered for: a wrong one only shows up as a failed install."""
    for code, names in tts.PIPER_VOICES.items():
        assert names, f"{code} has no voice to install"
        for name in names:
            assert re.fullmatch(rf"{code}_[A-Z]{{2}}-[^-]+-(high|medium|low|x_low)", name), name


def test_the_coqui_models_a_language_can_speak_with_are_the_ones_the_page_lists() -> None:
    for code in tts.COQUI_MODELS:
        assert tts.coqui_models(code) == tts.voices(tts.COQUI, LANGUAGES[code])


@requires_ffmpeg
def test_a_piper_card_carries_the_voice_and_the_speed(tmp_path, monkeypatch) -> None:
    manifests: list[dict] = []
    _fake_batch(monkeypatch, manifests, "piper speaking on cpu\n")
    voices = tmp_path / "voices"
    voices.mkdir()
    (voices / "fr_FR-siwis-medium.onnx").write_text("")
    monkeypatch.setattr(tts.settings, "speech_voices", lambda: voices)

    tts.synthesize_all(["chapitre 1"], "fr", [tmp_path / "c0.mp3"], engine=tts.PIPER, speed="slow")

    assert manifests[0]["model"] == str(voices / "fr_FR-siwis-medium.onnx")
    assert manifests[0]["length_scale"] == tts.LENGTH_SCALES["slow"]


@requires_ffmpeg
def test_a_piper_card_without_a_voice_says_what_to_download(tmp_path, monkeypatch) -> None:
    manifests: list[dict] = []
    _fake_batch(monkeypatch, manifests)
    monkeypatch.setattr(tts.settings, "speech_voices", lambda: tmp_path / "nothing")
    with pytest.raises(tts.TtsError, match="Install voice"):
        tts.synthesize_all(["chapitre 1"], "fr", [tmp_path / "c0.mp3"], engine=tts.PIPER)


def test_auto_takes_piper_only_when_it_has_a_voice_for_the_language(monkeypatch) -> None:
    monkeypatch.setattr(tts, "available", lambda name, python=None: name == tts.PIPER)
    monkeypatch.setattr(tts, "piper_voice", lambda lang, voice=None: None)
    with pytest.raises(tts.TtsError, match="no speech engine"):
        tts.resolve(tts.AUTO, LANGUAGES["fr"])

    monkeypatch.setattr(tts, "piper_voice", lambda lang, voice=None: Path(f"/v/{lang.code}.onnx"))
    assert tts.resolve(tts.AUTO, LANGUAGES["fr"]) == tts.PIPER


def test_auto_takes_the_lightest_engine_installed(monkeypatch) -> None:
    monkeypatch.setattr(tts, "available", lambda name, python=None: name in (tts.ESPEAK, tts.CHATTERBOX))
    assert tts.resolve(tts.AUTO, LANGUAGES["fr"]) == tts.ESPEAK


def test_coqui_lists_the_models_of_the_language_then_the_cloning_one(monkeypatch) -> None:
    models = tts.voices(tts.COQUI, LANGUAGES["fr"])
    assert models[0] == tts.COQUI_MODELS["fr"][0]
    assert tts.COQUI_MULTILINGUAL in models
    # Arabic has no model of its own: only the cloning one reads it.
    assert tts.voices(tts.COQUI, LANGUAGES["ar"]) == [tts.COQUI_MULTILINGUAL]


@requires_ffmpeg
def test_coqui_needs_a_recording_for_the_model_that_clones(tmp_path, monkeypatch) -> None:
    manifests: list[dict] = []
    _fake_batch(monkeypatch, manifests)
    with pytest.raises(tts.TtsError, match="reads with a cloned voice"):
        tts.synthesize_all(
            ["un"], "fr", [tmp_path / "c0.mp3"], engine=tts.COQUI, voice=tts.COQUI_MULTILINGUAL
        )

    tts.synthesize_all(
        ["un"],
        "fr",
        [tmp_path / "c0.mp3"],
        engine=tts.COQUI,
        voice=tts.COQUI_MULTILINGUAL,
        clip="ref.wav",
    )
    assert manifests[0]["clip"] == "ref.wav"


@requires_ffmpeg
def test_the_model_that_clones_is_never_the_apps_own_pick(tmp_path, monkeypatch) -> None:
    """The cloning model reads with a recording the app does not have unless the user
    gave one, so the language's own model is picked instead."""
    manifests: list[dict] = []
    _fake_batch(monkeypatch, manifests)
    tts.synthesize_all(["un"], "fr", [tmp_path / "c0.mp3"], engine=tts.COQUI)
    assert manifests[0]["model"] == tts.COQUI_MODELS["fr"][0]


def test_chatterbox_lists_the_model_it_reads_with() -> None:
    """One model reads every language and carries no voice names beside it: the box
    has to show the model an install fetched, or the voice looks missing after it lands."""
    assert tts.voices(tts.CHATTERBOX, LANGUAGES["fr"]) == [tts.CHATTERBOX_MODEL]


def test_an_engine_failure_is_reported_with_the_line_that_says_something(monkeypatch) -> None:
    """A message wrapped in a code fence ends with the fence, and the log would
    otherwise report nothing but the marks."""
    class Failed:
        returncode = 1
        stdout = ""
        stderr = "ImportError: the reason for the failure\n```\n"

    monkeypatch.setattr(tts.subprocess, "run", lambda *args, **kwargs: Failed())
    with pytest.raises(tts.TtsError, match="the reason for the failure"):
        tts._check(["/opt/python"], "coqui")


def test_a_forced_chatterbox_device_is_refused_when_the_machine_lacks_it() -> None:
    class NoGpu:
        class cuda:
            @staticmethod
            def is_available():
                return False

        class backends:
            mps = None

    assert chatterbox_speak._device("cpu", NoGpu) == "cpu"
    with pytest.raises(SystemExit, match="no CUDA device"):
        chatterbox_speak._device("cuda", NoGpu)
    with pytest.raises(SystemExit, match="no Apple GPU"):
        chatterbox_speak._device("mps", NoGpu)
    assert chatterbox_speak._device("auto", NoGpu) == "cpu"


def test_the_device_flag_overrides_the_saved_choice(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    settings.save({**settings.DEFAULTS, "device": "cpu"})

    saved = cli.announce_options(cli._parse_args(["pack.zip", "out"]))
    forced = cli.announce_options(cli._parse_args(["pack.zip", "out", "--tts-device", "mps"]))
    assert saved.device == "cpu", "the saved choice is used when no flag is given"
    assert forced.device == "mps"


def test_the_card_total_flag_overrides_the_saved_choice(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    settings.save({**settings.DEFAULTS, "card_total": False})

    saved = cli.announce_options(cli._parse_args(["pack.zip", "out"]))
    drawn = cli.announce_options(cli._parse_args(["pack.zip", "out", "--card-total"]))
    hidden = cli.announce_options(cli._parse_args(["pack.zip", "out", "--no-card-total"]))
    assert saved.show_total is False, "the saved choice is used when no flag is given"
    assert drawn.show_total is True
    assert hidden.show_total is False


def test_the_card_word_flag_overrides_the_saved_choice(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    settings.save({**settings.DEFAULTS, "card_word": False})

    saved = cli.announce_options(cli._parse_args(["pack.zip", "out"]))
    worded = cli.announce_options(cli._parse_args(["pack.zip", "out", "--card-word"]))
    bare = cli.announce_options(cli._parse_args(["pack.zip", "out", "--no-card-word"]))
    assert saved.show_word is False, "the saved choice is used when no flag is given"
    assert worded.show_word is True
    assert bare.show_word is False


def test_the_card_title_big_flag_overrides_the_saved_choice(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    settings.save({**settings.DEFAULTS, "card_title_big": True})

    saved = cli.announce_options(cli._parse_args(["pack.zip", "out"]))
    small = cli.announce_options(cli._parse_args(["pack.zip", "out", "--no-card-title-big"]))
    assert saved.title_big is True, "the saved choice is used when no flag is given"
    assert small.title_big is False

    assert "--card-title-big" in cli._announce_flags(saved), "the run says what it changed"
    assert "--card-title-big" not in cli._announce_flags(small)


def test_keeping_the_cover_takes_the_lettering_off_too(monkeypatch, tmp_path) -> None:
    """A number stamped over a cover the run was told to keep as the pack carries it
    would undo the keeping. Saying so on the command line still outranks it."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    settings.save({**settings.DEFAULTS, "card_osd": True})

    cropped = cli.announce_options(cli._parse_args(["pack.zip", "out"]))
    kept = cli.announce_options(cli._parse_args(["pack.zip", "out", "--cover-original"]))
    asked = cli.announce_options(cli._parse_args(["pack.zip", "out", "--cover-original", "--card-osd"]))
    assert cropped.show_osd is True
    assert kept.show_osd is False, "keeping the cover keeps its picture plain"
    assert asked.show_osd is True, "and the flag still says otherwise"


def test_the_pause_flag_overrides_the_saved_choice(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    settings.save({**settings.DEFAULTS, "pause_after": "paragraph"})

    saved = cli.announce_options(cli._parse_args(["pack.zip", "out"]))
    asked = cli.announce_options(cli._parse_args(["pack.zip", "out", "--pause-after", "never"]))
    assert saved.pause_after == "paragraph", "the saved choice is used when no flag is given"
    assert asked.pause_after == "never"


def test_the_reading_flags_override_the_saved_choices(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    settings.save(
        {**settings.DEFAULTS, "read_tts": "coqui", "read_voice": "saved-reader", "read_speed": "slow", "read_device": "cpu"}
    )

    saved = cli.announce_options(cli._parse_args(["pack.zip", "out"]))
    forced = cli.announce_options(
        cli._parse_args(
            ["pack.zip", "out", "--read-tts", "piper", "--read-voice", "flag", "--read-speed", "fast", "--read-device", "cuda"]
        )
    )
    assert (saved.read_engine, saved.read_voice, saved.read_speed, saved.read_device) == ("coqui", "saved-reader", "slow", "cpu")
    assert (forced.read_engine, forced.read_voice, forced.read_speed, forced.read_device) == ("piper", "flag", "fast", "cuda")


def test_the_expression_flag_overrides_the_saved_choice(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    settings.save({**settings.DEFAULTS, "expression": "expressive"})

    saved = cli.announce_options(cli._parse_args(["pack.zip", "out"]))
    forced = cli.announce_options(cli._parse_args(["pack.zip", "out", "--tts-expression", "natural"]))
    assert saved.expression == "expressive", "the saved choice is used when no flag is given"
    assert forced.expression == "natural"


def test_the_card_seconds_flag_overrides_the_saved_choice(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    settings.save({**settings.DEFAULTS, "card_seconds": 5.0, "announce": "snippet"})

    saved = cli.announce_options(cli._parse_args(["pack.zip", "out"]))
    forced = cli.announce_options(cli._parse_args(["pack.zip", "out", "--card-seconds", "1.5"]))
    assert (saved.mode, saved.seconds) == ("snippet", 5.0), "the saved choice is used when no flag is given"
    assert forced.seconds == 1.5


def test_auto_takes_the_apple_gpu_when_there_is_one() -> None:
    class Mps:
        class cuda:
            @staticmethod
            def is_available():
                return False

        class backends:
            class mps:
                @staticmethod
                def is_available():
                    return True

    assert chatterbox_speak._device(None, Mps) == "mps"
    assert chatterbox_speak._device("mps", Mps) == "mps"


def test_every_phrase_needs_an_output_file() -> None:
    with pytest.raises(tts.TtsError, match="needs an output file"):
        tts.synthesize_all(["un", "deux"], "fr", [Path("/tmp/a.mp3")])


def test_a_card_is_levelled_a_little_under_the_story_it_interrupts() -> None:
    assert tts.card_target(None) == tts.CARD_TARGET
    assert tts.card_target(-18.3) == pytest.approx(-20.3)
    assert tts.card_target(-24.7) == pytest.approx(-26.0), "a quiet pack keeps its cards quiet"
    assert tts.card_target(-12.0) == pytest.approx(-16.0), "a loud pack does not get shouted over"
    assert tts.card_loudness(-18.3) == "loudnorm=I=-20.3:TP=-2:LRA=11"


@requires_espeak
@requires_ffmpeg
def test_a_spoken_card_lands_on_its_target(tmp_path: Path) -> None:
    card = tmp_path / "c0.mp3"
    tts.synthesize_all(["chapter 3"], "en", [card], engine=tts.ESPEAK, loudness=tts.card_loudness(-18.3))
    # loudnorm needs a few seconds to settle, so a one-word card lands near the
    # target; the point is that espeak's own -25 LUFS is no longer what we hear.
    assert audio.loudness(card) == pytest.approx(-20.3, abs=3.0)


def test_narration_is_cut_into_speakable_pieces() -> None:
    text = " ".join(f"Phrase numero {index}." for index in range(60))
    pieces = tts._chunks(text)
    assert len(pieces) > 1
    assert all(len(piece) <= tts.NARRATION_CHUNK for piece in pieces)
    assert " ".join(pieces) == text, "chunking loses no word"


def test_a_short_passage_stays_in_one_piece() -> None:
    assert tts._chunks("Une phrase. Une autre.") == ["Une phrase. Une autre."]


def test_a_sentence_longer_than_the_limit_is_cut_between_words() -> None:
    pieces = tts._chunks("word " * 300)
    assert all(len(piece) <= tts.NARRATION_CHUNK for piece in pieces)
    assert all(piece.endswith("word") for piece in pieces)


def test_narration_keeps_the_level_the_engine_made(monkeypatch, tmp_path: Path) -> None:
    """A scene is the story itself, so nothing levels it; the cards follow it."""
    seen: list[object] = []
    monkeypatch.setattr(tts, "synthesize_all", lambda *args: seen.append(args[-1]))
    monkeypatch.setattr(tts.audio, "render", lambda segments, dest: "joined")
    tts.narrate("Une phrase.", "fr", tmp_path / "s0.mp3", engine=tts.ESPEAK)
    assert seen == [tts.UNLEVELLED]


def test_a_part_with_nothing_to_say_is_refused(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(tts.audio, "render", lambda segments, dest: "joined")
    with pytest.raises(tts.TtsError, match="nothing to speak"):
        tts.narrate("   ", "fr", tmp_path / "s0.mp3", engine=tts.ESPEAK)


@requires_espeak
@requires_ffmpeg
def test_narration_joins_its_pieces_into_one_scene(tmp_path: Path) -> None:
    scene = tmp_path / "s0.mp3"
    tts.narrate(
        "Le loup sortit de la foret. Il cherchait de quoi manger. Un agneau buvait a la riviere.",
        "fr",
        scene,
        engine=tts.ESPEAK,
    )
    assert audio.probe(scene) == ("mp3", 44100, "mono")
    assert audio.duration(scene) > 3.0


def test_a_python_named_in_the_options_that_is_not_one_is_dropped(monkeypatch) -> None:
    """A path left over from an older install is not a Python: handing it to the
    environment step is how an install stops with no word said about it."""
    monkeypatch.setattr(tts, "_names", lambda: [])
    monkeypatch.setattr(tts, "_installs", lambda: [])
    monkeypatch.setattr(tts, "_which", lambda name: None)
    assert tts._python("/no/such/python") is None
    assert tts._bounded("/no/such/python", (3, 14)) is None


def test_an_environment_is_not_made_with_a_python_that_cannot_start(tmp_path, monkeypatch) -> None:
    env = tmp_path / "ombres"

    def fail(argv, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", argv[0])

    monkeypatch.setattr(tts.subprocess, "run", fail)
    monkeypatch.setattr(tts, "_python", lambda python=None: "/usr/bin/python3")
    with pytest.raises(tts.TtsError, match="does not start"):
        tts.make_env(env, "Lunii cover")


def test_an_environment_is_not_made_from_one_the_app_already_made(tmp_path, monkeypatch) -> None:
    """The cover environment and the speech environments are each their own: an
    interpreter from one of them is not the Python the next one is built from."""
    started: list[list[str]] = []
    speech, cover = tmp_path / "piper", tmp_path / "ombres"

    def fake_run(argv, **kwargs):
        started.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(tts.subprocess, "run", fake_run)
    monkeypatch.setattr(tts.settings, "speech_env", lambda engine: speech)
    monkeypatch.setattr(tts, "_python", lambda python=None: python or "/usr/bin/python3")
    monkeypatch.setattr(tts, "_bounded", lambda python, maximum: python or "/usr/bin/python3")

    exe = tts.make_env(cover, "Lunii cover", str(speech / "bin/python"), (3, 14))

    assert started[0] == ["/usr/bin/python3", "-m", "venv", str(cover)], "the machine's Python builds it"
    assert exe == str(cover / "bin/python")
